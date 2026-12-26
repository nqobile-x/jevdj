/**
 * Auto mode: asks the backend brain for the next track and transition, preloads the idle deck,
 * schedules the beat-aligned transition, then repeats forever. Handles user overrides
 * (veto, pick another, mix now, manual next) and the optional DJ voice.
 */

import { api } from "../api";
import { Store } from "../store";
import { barAt, MOVE_LABEL, phraseOffset, moodFor, type MoveId, Performer } from "./performer";
import type { AlbumSessionStatus, DeckId, Flair, MixStyle, NextResponse, TrackSummary, TransitionPlan, TransitionStyle, Vibe, VoiceLine } from "../types";
import type { Deck } from "./deck";
import type { Engine } from "./engine";
import { prelisten, type PrelistenReport } from "./prelisten";
import type { Soundboard } from "./soundboard";
import { STYLE_BARS, runPlan, scheduleTransition, syncRate, type ScheduledTransition } from "./transitions";

type Status = "off" | "starting" | "choosing" | "loading" | "ready" | "mixing" | "error";

export interface AutoState {
  enabled: boolean;
  status: Status;
  message: string;
  live: DeckId | null;
  next: NextResponse | null;
  nextManual: boolean;
  plan: TransitionPlan | null;
  scheduled: ScheduledTransition | null;
  barsToMix: number | null;
  mixProgress: number | null; // 0..1 while mixing
  vibe: Vibe;
  mixStyle: MixStyle;
  flair: Flair;
  manualMix: boolean; // a MIX button transition is running (auto off)
  lastMix: { style: TransitionStyle; into: string; rated: 1 | -1 | null } | null;
  editArmed: { at_s: number; to_s: number } | null;
  ears: { status: "listening" | "done" | "skipped"; report?: PrelistenReport; switchedFrom?: string | null } | null;
  voiceOn: boolean;
  fm: boolean; // NQ FM radio mode: a line on every track, with station idents
  voiceLine: VoiceLine | null;
  lastVoice: VoiceLine | null;
  history: number[];
  move: LiveMove | null;
  album: AlbumSessionStatus | null;
}

const LOOKAHEAD_S = 4; // schedule the transition this far ahead of the mix point
const TICK_MS = 100;
const STALL_MS = 60_000; // a pick / load that has made no progress for this long is treated as hung
const PAUSED_MSG = "paused - press play to carry on";

/** How often a song gets a guest voice, by mood. */
const MASHUP_CHANCE = { gentle: 0, creative: 0.6, turnt: 0.8 };

/** The last thing NQ DJ did to the song by itself (see performer.ts). */
export interface LiveMove { id: MoveId; label: string; reason: string; rated: 1 | -1 | null }

export class AutoDJ {
  readonly store = new Store<AutoState>({
    enabled: false, status: "off", message: "", live: null, next: null, nextManual: false, plan: null,
    scheduled: null, barsToMix: null, mixProgress: null, vibe: "auto", mixStyle: "auto", flair: "auto", manualMix: false, lastMix: null, editArmed: null, ears: null, voiceOn: true, voiceLine: null,
    lastVoice: null, history: [], fm: false, album: null, move: null,
  });
  private performer: Performer;
  private mashFor: number[] = []; // songs a mashup was already considered for
  private timer: number | null = null;
  private finishTimer: number | null = null;
  private pendingFinish: (() => void) | null = null; // completes the transition in flight, if any
  private pausedDecks: DeckId[] = []; // what media/headphone pause stopped, so play brings back the same
  private manualFinish: ((early: boolean, cancel?: boolean) => void) | null = null;
  private manualToken = 0; // bumped when the decks are replaced, so a MIX still thinking can't land later // lands a MIX button transition early, if one runs
  private busy = false;
  private excluded: number[] = [];
  private tracksSinceVoice = 0;
  private voiceEvery = 4 + Math.floor(Math.random() * 3);
  private generation = 0; // bumps on every re-plan so stale async results are ignored
  private ramping = false; // outgoing deck is being ramped toward the incoming tempo
  private startedAt: Record<DeckId, number> = { A: 0, B: 0 }; // where each deck's track started playing
  private statusSince = Date.now();
  private preMixFxFired = false;
  private lastPhraseBar = -1;
  private fmLines = 0;
  private inflight = 0; // picks / loads / plans in progress (the watchdogs leave those alone)

  constructor(private engine: Engine, private decks: Record<DeckId, Deck>, private soundboard?: Soundboard) {
    for (const d of Object.values(decks)) d.onEnded = () => this.onDeckEnded(d);
    this.performer = new Performer(engine, {
      onMove: (m, deck) => {
        this.store.set({ move: { id: m.id, label: MOVE_LABEL[m.id], reason: m.reason, rated: null } });
        void api.soundboardLog(`move:${m.id}`, MOVE_LABEL[m.id], "jev", m.reason, "auto", deck.track?.id ?? null).catch(() => undefined);
      },
      layer: (reason) => this.soundboard?.trigger("live_mashup", "jev", reason),
      padBusy: () => this.soundboard?.justHit(8) ?? false,
      accent: (deck) => this.soundboard?.accent(deck),
    });
    void api.samplerStatus().then((r) => {
      for (const id of Object.keys(MOVE_LABEL) as MoveId[]) this.performer.learned[id] = r.sampler?.[`move:${id}`]?.bonus ?? 0;
    }).catch(() => undefined);
  }

  /** A few times a set: have another song's voice ready to sing over this one. */
  private async prepareMashup(deck: Deck, mixOutS: number): Promise<void> {
    const t = deck.track!;
    const s = this.s;
    if (s.flair !== "turnt") return; // the listener found them too much for a normal set: TURNT only
    const mood = moodFor(s.flair, s.next?.phase ?? "build", t.genre); // soft music still goes without
    if (Math.random() >= MASHUP_CHANCE[mood]) return;
    const after = deck.playing ? barAt(t, deck.position()) + Math.ceil(60 / Math.max(1, deck.barLength())) : 24;
    const out = Math.min(mixOutS, t.outro_start || Infinity, deck.state.duration - 30);
    const still = () => deck.track?.id === t.id;
    // Never the song on the other deck, or the one queued next: that would give the game away.
    const other = deck === this.decks.A ? this.decks.B : this.decks.A;
    const next = [other.track?.id, s.next?.track.id].find((id) => id && id !== t.id) ?? 0;
    try {
      let m = await api.mashupPrepare(t.id, after, Math.max(0, barAt(t, out) - 14), next);
      while (m.status === "preparing" && still()) {
        await new Promise((r) => window.setTimeout(r, 3000));
        m = await api.mashupStatus(t.id);
      }
      if (m.status !== "ready" || !still()) return;
      const [voice, bed] = await Promise.all([m.voice_url, m.bed_url].map((u) => (u ? this.clip(u) : null)));
      if (voice && still()) this.performer.offer({ ...m, trackId: t.id, voice, bed });
    } catch {
      /* no mashup this time: the song plays on */
    }
  }

  private async clip(url: string): Promise<AudioBuffer> {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`clip ${r.status}`);
    return this.engine.ctx.decodeAudioData(await r.arrayBuffer());
  }

  get s(): AutoState {
    return this.store.get();
  }

  private setStatus(status: Status, extra: Partial<AutoState> = {}): void {
    this.statusSince = Date.now();
    this.store.set({ status, ...extra });
  }

  private liveDeck(): Deck | null {
    return this.s.live ? this.decks[this.s.live] : null;
  }

  private idleDeck(): Deck {
    return this.s.live === "A" ? this.decks.B : this.decks.A;
  }

  /** The live deck has a track but was paused part-way (by the listener), not played out. */
  private livePaused(): boolean {
    const live = this.liveDeck();
    return !!live?.track && !live.playing && !live.state.loading && live.position() < live.state.duration - 0.5;
  }

  setAlbum(album: AlbumSessionStatus | null): void {
    this.store.set({ album });
  }

  async startAlbumPlayback(trackId: number): Promise<void> {
    await this.engine.resume();
    const gen = ++this.generation;
    this.manualToken++; // a MIX still waiting for its plan must not start once the album plays
    this.manualFinish?.(false, true); // a MIX button blend must not land on top of the album later
    if (this.s.manualMix) this.store.set({ manualMix: false, scheduled: null, mixProgress: null });
    this.setStatus("loading", { enabled: true, live: null, next: null, plan: null, message: "loading album..." });
    if (this.timer === null) this.timer = window.setInterval(() => this.tick(), TICK_MS);
    const deck = this.decks.A;
    this.decks.B.stop();
    this.decks.B.resetAutomation();
    this.inflight++;
    try {
      await api.startSet(this.s.vibe).catch(() => undefined);
      await deck.load(trackId);
      if (gen !== this.generation) return;
      deck.resetAutomation();
      deck.setRate(1);
      deck.play(this.engine.now + 0.08, 0);
      this.startedAt[deck.id] = 0;
      this.store.set({ enabled: true, live: deck.id, history: [] });
      await this.onTrackStarted(deck, "album", "album");
    } catch (e) {
      if (gen === this.generation) this.fail(e);
    } finally {
      this.inflight--;
    }
  }

  /** Mix length and flair live on the server (they survive a page reload): show what it is using. */
  applyServerSettings(h: { mix_style?: MixStyle; flair?: Flair }): void {
    const patch: Partial<AutoState> = {};
    if (h.mix_style) patch.mixStyle = h.mix_style;
    if (h.flair) patch.flair = h.flair;
    this.store.set(patch);
  }

  // ---------------------------------------------------------------- control

  async enable(): Promise<void> {
    await this.engine.resume();
    this.setStatus("starting", { enabled: true, message: "" });
    if (this.timer === null) this.timer = window.setInterval(() => this.tick(), TICK_MS);
    this.inflight++;
    try {
      // Both decks sounding (a manual blend is running): the louder one is the one to follow.
      const playing = (["A", "B"] as DeckId[]).filter((id) => this.decks[id].playing);
      const live = playing.length === 2
        ? (this.decks.A.mix.gain.value >= this.decks.B.mix.gain.value ? "A" : "B")
        : playing[0] ?? null;
      if (!live) {
        await api.startSet(this.s.vibe);
        this.store.set({ history: [] });
        await this.startFresh();
      } else {
        this.store.set({ live });
        await this.prepareNext();
      }
    } catch (e) {
      this.fail(e);
    } finally {
      this.inflight--;
    }
  }

  disable(): void {
    this.generation++;
    this.performer.cancel();
    if (this.timer !== null) clearInterval(this.timer);
    if (this.finishTimer !== null) clearTimeout(this.finishTimer);
    this.timer = null;
    this.finishTimer = null;
    this.ramping = false;
    // Switched off mid-transition: the blend is already scheduled on the audio clock, so let it
    // land, then stop the outgoing deck. Before, that deck kept running, faded to silence, until
    // its track ended.
    const sched = this.s.scheduled;
    const out = this.liveDeck();
    if (this.s.status === "mixing" && sched && out) {
      const inc = this.idleDeck();
      window.setTimeout(() => {
        if (!inc.playing || this.s.status === "mixing") return;
        out.stop();
        out.resetAutomation();
      }, Math.max(0, (sched.end - this.engine.now) * 1000) + 60);
    }
    // live: null - with AUTO off the decks are the listener's; a stale "live" deck pointed the
    // master BPM, the key match and MIX IN at whichever deck AUTO used last.
    this.setStatus("off", {
      enabled: false, live: null, next: null, plan: null, barsToMix: null, scheduled: null, mixProgress: null, message: "",
    });
  }

  async setFlair(flair: Flair): Promise<void> {
    this.store.set({ flair });
    await api.setFlair(flair).catch(() => undefined);
    await this.replan();
  }

  /** 🔥 / 👎 on the last transition: NQ DJ learns which moves you like (bounded, resettable). */
  async rate(value: 1 | -1): Promise<void> {
    const last = this.s.lastMix;
    if (!last) return;
    this.store.set({ lastMix: { ...last, rated: value } });
    await api.feedback(value, last.style, `into ${last.into}`).catch(() => undefined);
  }

  /** 🔥 / 👎 on the last live move: it plays that one more, or less. */
  async rateMove(value: 1 | -1): Promise<void> {
    const m = this.s.move;
    if (!m) return;
    this.store.set({ move: { ...m, rated: value } });
    const r = await api.samplerFeedback(value, `move:${m.id}`, m.reason).catch(() => null);
    if (r) this.performer.learned[m.id] = r.sampler?.[`move:${m.id}`]?.bonus ?? 0;
  }

  async setMixStyle(mixStyle: MixStyle): Promise<void> {
    this.store.set({ mixStyle });
    await api.setMixStyle(mixStyle).catch(() => undefined);
    // Re-plan so the new play length applies to the current track straight away.
    if (this.s.enabled && this.s.status === "ready" && this.s.next && !this.s.nextManual) {
      const live = this.liveDeck();
      if (live?.track) {
        const plan = await api.transition(live.track.id, this.s.next.track.id, this.startedAt[live.id]).catch(() => null);
        if (plan && this.s.status === "ready") {
          this.store.set({ plan });
          void this.earsCheck(this.generation);
        }
      }
    }
  }

  /** MIX button (auto off): blend from the playing deck into the other one now, in the chosen style.
   *  "auto": NQ DJ picks the move for this pair (same brain as AUTO mode). Returns the style used. */
  async manualMix(choice: TransitionStyle | "auto"): Promise<TransitionStyle | null> {
    const out = this.decks.A.playing && !this.decks.B.playing ? this.decks.A
      : this.decks.B.playing && !this.decks.A.playing ? this.decks.B : null;
    if (!out?.track || this.s.manualMix || this.s.enabled) return null;
    const inc = out === this.decks.A ? this.decks.B : this.decks.A;
    if (!inc.track) return null;
    this.store.set({ manualMix: true }); // lock the button while NQ DJ thinks
    const token = ++this.manualToken;
    const plan = await api.transition(out.track.id, inc.track.id, null).catch(() => null);
    if (token !== this.manualToken) return null; // an album took over the decks meanwhile
    if (!out.playing || !inc.track) {
      this.store.set({ manualMix: false });
      return null;
    }
    const style: TransitionStyle = choice === "auto" ? (plan?.style ?? "long_blend") : choice;
    const bars = choice === "auto" && plan?.bars ? plan.bars : STYLE_BARS[style];
    const mixOut = out.nextDownbeat(out.position(this.engine.now + 0.6));
    const mixIn = Math.abs(inc.position() - inc.state.cue) < 0.5 && plan?.mix_in_s != null
      ? plan.mix_in_s
      : inc.nextDownbeat(Math.max(0, inc.position() - 0.05));
    const sched = scheduleTransition(this.engine, out, inc, style, bars, mixOut, mixIn);
    this.store.set({ manualMix: true, scheduled: sched, mixProgress: 0 });
    const prog = window.setInterval(() => {
      const p = (this.engine.now - sched.t0) / (sched.end - sched.t0);
      this.store.set({ mixProgress: Math.min(1, Math.max(0, p)) });
    }, 100);
    const incTrackId = inc.track.id;
    const incTitle = inc.track.title ?? "";
    const outTrackId = out.track.id;
    const land = (early: boolean, cancel = false) => {
      if (this.manualFinish !== land) return; // already landed
      this.manualFinish = null;
      window.clearTimeout(timer);
      clearInterval(prog);
      if (cancel) {
        // The decks are being replaced (an album starts): drop the blend, report nothing.
        this.store.set({ manualMix: false, scheduled: null, mixProgress: null });
        return;
      }
      const outPlayed = out.playedSeconds();
      out.stop();
      out.resetAutomation();
      if (early) inc.resetAutomation(); // cut short: the incoming deck must not keep a half-done fade or bass cut
      this.store.set({
        manualMix: false,
        scheduled: null,
        mixProgress: null,
        lastMix: { style, into: incTitle, rated: null },
      });
      void api.played(incTrackId, style, "user", { track_id: outTrackId, played_s: outPlayed }).catch(() => undefined);
      void api.override("manual_mix", incTrackId, `manual ${choice === "auto" ? `auto: ${style}` : style}`)
        .catch(() => undefined);
    };
    this.manualFinish = land;
    const timer = window.setTimeout(() => land(false), Math.max(0, (sched.end - this.engine.now) * 1000) + 60);
    return style;
  }

  /**
   * Media keys / headphones pause: stop the whole booth. A blend in progress is landed first, so
   * its completion timer can't start the incoming deck again behind the pause.
   */
  pauseAll(): void {
    if (this.s.status === "mixing" && this.pendingFinish) {
      this.pendingFinish();
      // Landed early: the new live deck must not resume with the blend's fade or bass cut still on.
      const live = this.s.live ? this.decks[this.s.live] : null;
      live?.resetAutomation();
    }
    this.manualFinish?.(true);
    const playing = (["A", "B"] as DeckId[]).filter((id) => this.decks[id].playing);
    if (!playing.length) return;
    this.pausedDecks = playing;
    for (const id of playing) this.decks[id].pause();
  }

  /** Media keys / headphones play: bring back what pause stopped; never toggles a deck that already plays. */
  resumeAll(fallback: DeckId): void {
    if (this.decks.A.playing || this.decks.B.playing) return;
    const ids = this.pausedDecks.length ? this.pausedDecks : [this.s.live ?? fallback];
    this.pausedDecks = [];
    for (const id of ids) if (this.decks[id].track) this.decks[id].play();
  }

  async setVibe(vibe: Vibe): Promise<void> {
    this.store.set({ vibe });
    await api.setVibe(vibe).catch(() => undefined);
  }

  setVoice(on: boolean): void {
    this.store.set(on ? { voiceOn: true } : { voiceOn: false, fm: false }); // no radio without a voice
  }

  /** NQ FM: radio-station mode. NQ DJ talks on every track and drops a station ident every third. */
  setFm(on: boolean): void {
    this.store.set(on ? { fm: true, voiceOn: true } : { fm: false });
    if (on && this.s.status === "ready" && this.s.next && !this.s.voiceLine) this.prefetchVoice(this.s.next.track);
  }

  /** Say a ready-made line right now (voice-mode answers, greetings), ducking the music. Resolves when it has been said. */
  async say(line: VoiceLine): Promise<void> {
    await this.engine.resume();
    this.store.set({ lastVoice: { ...line } });
    await speak(this.engine, line, this.engine.now + 0.05);
  }

  /** Something the DJ decided by itself (reading the room): said on the mic when the voice is on. */
  private announce(text: string): void {
    if (!this.s.voiceOn) return;
    void api.say(text).then((line) => this.say(line)).catch(() => undefined);
  }

  /** Reject the planned next track and ask again. */
  async veto(action: "veto" | "pick_another" = "veto"): Promise<void> {
    const next = this.s.next;
    if (!next || this.s.status === "mixing") return;
    this.excluded.push(next.track.id);
    // Logging the override must never block the re-pick.
    const res = await api.override(action, next.track.id, action === "veto" ? "user vetoed this pick" : "user asked for another option")
      .catch(() => undefined);
    void api.boothEvent({ kind: "skip" }).catch(() => undefined);
    if (res?.say) this.announce(res.say);
    await this.prepareNext();
  }

  /** Instant crowd-pleaser: 2-beat vinyl spinback + dub siren + jump back to the drop/hook! */
  reloadLive(): boolean {
    const deck = this.liveDeck() ?? (this.decks.A.playing ? this.decks.A : this.decks.B.playing ? this.decks.B : null);
    if (!deck?.track || !deck.playing) return false;
    this.performer.cancel();
    const now = this.engine.now;
    const beat = deck.barLength() / 4;
    const pos = deck.position(now);
    const introHook = Math.max(deck.track.first_downbeat || 0, deck.track.intro_end || 0);
    const target = pos > introHook + 4 * deck.barLength() ? introHook : Math.max(0, pos - 8 * deck.barLength());
    const spinDur = Math.max(0.25, Math.min(0.9, 2 * beat));
    deck.scheduleRewind(now + 0.02, spinDur, 2);
    deck.scheduleJump(now + spinDur + 0.04, target);
    this.soundboard?.trigger("dub_siren", "user", "wheel up reload");
    void api.boothEvent({ kind: "reload" }).catch(() => undefined);
    return true;
  }

  /** The listener steered the set ("more amapiano", "darker"): re-pick the lined-up track under the new request.
   * A track the listener chose themselves stays put. */
  async steer(): Promise<void> {
    if (!this.s.enabled || !this.s.next || this.s.nextManual || this.s.status === "mixing") return;
    await this.prepareNext();
  }

  /** The source changed (library <-> Audius / YouTube station): re-pick the next track from the new pool. */
  async replan(): Promise<void> {
    if (!this.s.enabled || this.s.status === "mixing" || !this.liveDeck()?.track) return;
    await this.prepareNext();
  }

  /** Spotify-DJ style: take the set in a new direction (genre or energy), announced on the mic. */
  async switchItUp(): Promise<void> {
    if (!this.liveDeck()?.track || this.s.status === "mixing") return;
    if (this.s.next) this.excluded.push(this.s.next.track.id);
    await this.prepareNext(true);
  }

  /** Start the transition on the next downbeat instead of waiting for the outro. */
  async mixNow(): Promise<void> {
    const live = this.liveDeck();
    const plan = this.s.plan;
    if (!live || !plan || this.s.status !== "ready") return;
    const pos = live.position(this.engine.now + 1.2);
    const mixOut = live.nextDownbeat(pos);
    this.store.set({ plan: { ...plan, mix_out_s: mixOut } });
    void api.override("mix_now", live.track?.id ?? null, `mixed early at ${mixOut.toFixed(1)}s`)
      .then((res) => { if (res.say) this.announce(res.say); })
      .catch(() => undefined);
    this.startTransition(true);
  }

  /** Execute a 16-bar beat-synced Smart Fade now (AUTO ready, manual two-deck pair, or solo fade-out). */
  async smartFadeNow(): Promise<TransitionStyle | null> {
    if (this.s.enabled && this.s.status === "ready" && this.s.plan) {
      this.store.set({ plan: { ...this.s.plan, style: "smart_fade", bars: 16 } });
      await this.mixNow();
      return "smart_fade";
    }
    if (!this.s.enabled) {
      const playing = (["A", "B"] as DeckId[]).filter((id) => this.decks[id].playing && this.decks[id].track);
      if (playing.length === 1) {
        const other = playing[0] === "A" ? this.decks.B : this.decks.A;
        if (other.track) return await this.manualMix("smart_fade");
      }
    }
    const playingDeck = this.decks.A.playing ? this.decks.A : this.decks.B.playing ? this.decks.B : null;
    if (playingDeck) playingDeck.smartFadeOut(4);
    return null;
  }

  /** Disable AUTO and fade out any currently playing deck(s) cleanly over `bars` bars. */
  smartFadeOutActive(bars = 4): boolean {
    if (this.s.enabled) this.disable();
    const playing = ([this.decks.A, this.decks.B] as Deck[]).filter((d) => d.playing);
    if (playing.length === 0) return false;
    for (const d of playing) d.smartFadeOut(bars);
    return true;
  }

  /** Trigger a 16-bar adaptive Smart Transition now, or fall back to Smart Fade if only one deck is active. */
  async smartTransitionNow(): Promise<TransitionStyle | null> {
    if (this.s.enabled && this.s.status === "ready" && this.s.plan) {
      this.store.set({ plan: { ...this.s.plan, style: "smart_transition", bars: 16 } });
      await this.mixNow();
      return "smart_transition";
    }
    const playing = (["A", "B"] as DeckId[]).filter((id) => this.decks[id].playing && this.decks[id].track);
    if (!this.s.enabled && playing.length === 1) {
      const other = playing[0] === "A" ? this.decks.B : this.decks.A;
      if (other.track) return await this.manualMix("smart_transition");
    }
    if (this.s.status === "mixing" || this.s.manualMix) return null;
    const stoppedWithTrack = ([this.decks.A, this.decks.B] as Deck[]).find((d) => !d.playing && !!d.track);
    const playingDeck = this.decks.A.playing ? this.decks.A : this.decks.B.playing ? this.decks.B : null;
    if (stoppedWithTrack && playingDeck) stoppedWithTrack.smartFadeIn(playingDeck, 4);
    else if (playingDeck) playingDeck.smartFadeOut(4);
    return null;
  }

  /** User dropped a track to play next while auto mode runs. */
  async manualNext(trackId: number): Promise<void> {
    this.inflight++;
    try {
      await this.manualNextInner(trackId);
    } finally {
      this.inflight--;
    }
  }

  private async manualNextInner(trackId: number): Promise<void> {
    if (this.s.status === "mixing") return;
    const gen = ++this.generation;
    const live = this.liveDeck();
    const inc = this.idleDeck();
    try {
      this.setStatus("loading", { message: "loading your pick", nextManual: true });
      await api.override("manual_next", trackId, "user picked the next track");
      const detail = await inc.load(trackId);
      if (gen !== this.generation) return;
      const plan = live?.track ? await api.transition(live.track.id, trackId, this.startedAt[live.id]) : null;
      if (gen !== this.generation) return;
      const next: NextResponse = {
        track: detail, source: "rules", confidence: null, reason: "picked by you", fallback: null,
        decision_ids: [], phase: this.s.next?.phase ?? "build", candidates: 0,
      };
      this.setStatus("ready", { next, plan, message: "" });
      void this.earsCheck(gen);
      this.prefetchVoice(detail);
    } catch (e) {
      this.fail(e);
    }
  }

  /** Smoothly mix into a chosen track right now (works whether AUTO is on or off).
   *  Uses NQ DJ's transition brain + pre-listen loudness/beat alignment so songs are never thrown in raw! */
  async mixInTrack(trackId: number): Promise<string | null> {
    await this.engine.resume();
    if (this.s.status === "mixing") return null;
    if (this.timer === null) this.timer = window.setInterval(() => this.tick(), TICK_MS);
    // The deck that is really playing. (A remembered "live" deck that has since stopped must not
    // win: the track would be started raw on top of the deck that is actually playing.)
    const playing = (["A", "B"] as DeckId[]).filter((id) => this.decks[id].playing && this.decks[id].track);
    const liveId = this.s.live && playing.includes(this.s.live) ? this.s.live : playing[0] ?? null;
    if (!liveId) {
      // Nothing playing yet: start this track cleanly on Deck A and turn on AUTO so the set keeps flowing
      const gen = ++this.generation;
      this.setStatus("loading", { enabled: true, live: null, message: "starting your track..." });
      const deck = this.decks.A;
      let detail: Awaited<ReturnType<Deck["load"]>>;
      this.inflight++;
      try {
        await api.startSet(this.s.vibe).catch(() => undefined);
        detail = await deck.load(trackId);
      } catch (e) {
        if (gen === this.generation) this.fail(e);
        throw e;
      } finally {
        this.inflight--;
      }
      if (gen !== this.generation) return null;
      deck.resetAutomation();
      deck.play(this.engine.now + 0.08, detail.first_downbeat || 0);
      this.startedAt[deck.id] = detail.first_downbeat || 0;
      const next: NextResponse = {
        track: detail, source: "rules", confidence: null, reason: "started by you", fallback: null,
        decision_ids: [], phase: "build", candidates: 0,
      };
      this.store.set({ enabled: true, live: deck.id, next });
      await this.onTrackStarted(deck, "opener", "user");
      return "OPENER";
    }
    if (this.decks[liveId].track?.id === trackId) return null;
    this.store.set({ enabled: true, live: liveId });
    await this.manualNext(trackId);
    if (this.s.status === "ready" && this.s.plan) {
      const out = this.liveDeck();
      const inc = this.idleDeck();
      if (out?.buffer && out.track && inc.buffer && inc.track) {
        try {
          const checked = await prelisten({
            outBuf: out.buffer, outTrack: out.track, outRate: out.rate,
            inBuf: inc.buffer, inTrack: inc.track, plan: this.s.plan,
          });
          if (checked.report.inGain !== 1) {
            inc.setGain(Math.min(1.5, Math.max(0.3, inc.state.gain * checked.report.inGain)));
          }
          this.store.set({ plan: checked.plan, ears: { status: "done", report: checked.report } });
        } catch {
          /* prelisten optional */
        }
      }
      const usedStyle = this.s.plan.style;
      await this.mixNow();
      return usedStyle;
    }
    return null;
  }

  // ---------------------------------------------------------------- flow

  private async startFresh(): Promise<void> {
    this.inflight++;
    try {
      await this.startFreshInner();
    } finally {
      this.inflight--;
    }
  }

  private async startFreshInner(): Promise<void> {
    const gen = ++this.generation;
    this.setStatus("choosing", { message: "picking an opener" });
    const next = await api.next({ current_id: null, history: this.s.history, vibe: this.s.vibe });
    if (gen !== this.generation) return;
    const deck = this.decks.A.playing ? this.decks.B : this.decks.A;
    this.setStatus("loading", { message: `loading ${next.track.title}` });
    const detail = await deck.load(next.track.id);
    if (gen !== this.generation) return;
    deck.resetAutomation();
    const isAlbum = !!this.s.album?.active;
    if (isAlbum) deck.setRate(1);
    const rawHookStart = Math.max(detail.first_downbeat || 0, (detail.intro_end || 0) - 2 * deck.barLength());
    const startPos = isAlbum
      ? 0
      : this.s.mixStyle === "sample"
        ? (detail.duration > 16 ? Math.min(detail.duration - 12, rawHookStart) : rawHookStart)
        : (detail.first_downbeat || 0);
    deck.play(this.engine.now + 0.1, startPos);
    this.startedAt[deck.id] = startPos;
    this.store.set({ live: deck.id, next });
    if (this.s.voiceOn && !(isAlbum && this.s.album?.mode === "purist")) {
      // Like Spotify's DJ: say hello over the opening bars.
      api.voiceLine(null, detail.id, isAlbum ? "album_intro" : "intro").then((line) => {
        const at = this.engine.now + 2 * deck.barLength();
        void speak(this.engine, line, at);
        setTimeout(() => this.store.set({ lastVoice: { ...line } }), 2 * deck.barLength() * 1000);
      }).catch(() => undefined);
    }
    await this.onTrackStarted(deck, null, next.source);
  }

  private async onTrackStarted(deck: Deck, transition: string | null, source: string | null): Promise<void> {
    const id = deck.track!.id;
    const prevId = this.s.history.length ? this.s.history[this.s.history.length - 1] : null;
    this.store.set({ history: [...this.s.history, id].slice(-60) });
    this.excluded = [];
    // How long the previous track really played (pauses left out), so the learning is honest.
    const other = this.decks[deck.id === "A" ? "B" : "A"];
    const prevPlayed = prevId !== null && other.track?.id === prevId
      ? { track_id: prevId, played_s: other.playedSeconds() } : null;
    await api.played(id, transition, source, prevPlayed).catch(() => undefined);
    const puristAlbum = !!this.s.album?.active && this.s.album.mode === "purist";
    if (!puristAlbum) {
      void api.checkProactive({ current_id: id, previous_id: prevId, speak: this.s.voiceOn })
        .then((p) => {
          if (p.should_speak && p.text) {
            if (p.audio && this.s.voiceOn) {
              void speak(this.engine, p.audio, this.engine.now + 1.2);
            }
            this.store.set({ lastVoice: p.audio ?? { text: p.text, source: "proactive", audio_url: null } });
          }
        })
        .catch(() => undefined);
    }
    await this.prepareNext();
  }

  private async prepareNext(switchUp = false): Promise<void> {
    this.inflight++;
    try {
      await this.prepareNextInner(switchUp);
    } finally {
      this.inflight--;
    }
  }

  private async prepareNextInner(switchUp = false): Promise<void> {
    const live = this.liveDeck();
    if (!live?.track || !this.s.enabled) return;
    const gen = ++this.generation;
    const inc = this.idleDeck();
    this.ramping = false; // a new plan cancels any tempo ramp in progress
    try {
      this.setStatus("choosing", {
        message: switchUp ? "switching it up" : "NQ DJ is choosing",
        next: null, plan: null, nextManual: false, voiceLine: null,
      });
      const next = await api.next({
        current_id: live.track.id, history: this.s.history, vibe: this.s.vibe, exclude: this.excluded, switch: switchUp,
      });
      if (gen !== this.generation) return;
      this.setStatus("loading", { next, message: "planning transition" });
      const LOAD_LIMIT_MS = 45_000; // a track that won't load in time is skipped: the music must not stall
      const loaded = Promise.race([
        inc.load(next.track.id),
        new Promise<never>((_, reject) => setTimeout(() => reject(new Error("load timeout")), LOAD_LIMIT_MS)),
      ]);
      let plan: TransitionPlan;
      try {
        [plan] = await Promise.all([api.transition(live.track.id, next.track.id, this.startedAt[live.id]), loaded]);
      } catch (e) {
        if (gen !== this.generation) return;
        if ((e as Error).message === "load timeout" || /audio/.test((e as Error).message)) {
          this.excluded.push(next.track.id);
          this.store.set({ message: `couldn't load ${next.track.title}, picking another` });
          void this.prepareNext();
          return;
        }
        throw e;
      }
      if (gen !== this.generation) return;
      // Ensure mix_out_s has not already passed while loading/analysing the next track
      const minMixOut = live.position() + 4 * live.barLength() * live.rate;
      if (plan.mix_out_s < minMixOut && minMixOut < live.state.duration - 8) {
        plan = { ...plan, mix_out_s: live.nextDownbeat(minMixOut) };
      }
      // Keep auto-gain trim computed on load so loudness stays matched at -14 dBFS
      this.preMixFxFired = false;
      this.lastPhraseBar = -1;
      this.setStatus("ready", { plan, message: "" });
      void this.earsCheck(gen);
      this.prefetchVoice(next.track, switchUp ? "switch" : "next", switchUp);
    } catch (e) {
      if (gen === this.generation) this.fail(e);
    }
  }

  private prefetchVoice(track: TrackSummary, mode: "next" | "switch" = "next", force = false): void {
    if (this.s.album?.active && this.s.album.mode === "purist") return;
    const fm = this.s.fm;
    if (!this.s.voiceOn || (!force && !fm && this.tracksSinceVoice + 1 < this.voiceEvery)) return;
    const live = this.liveDeck();
    const kind = fm && !force && ++this.fmLines % 3 === 0 ? "ident" : mode;
    api.voiceLine(live?.track?.id ?? null, track.id, kind)
      .then((line) => this.store.set({ voiceLine: line }))
      .catch(() => undefined);
  }

  private tick(): void {
    const live = this.liveDeck();
    const s = this.s;
    if (!s.enabled) return;

    // A pick / load / plan is in progress: leave it alone. Restarting it on a timer (as before)
    // threw the work away and began again, forever, whenever one step took longer than the timer:
    // a slow brain reply, a big file, a streamed track.
    const working = this.inflight > 0 && Date.now() - this.statusSince < STALL_MS;

    // Watchdog 1: the live deck is silent and no transition is running.
    if (!live || (!live.playing && s.status !== "mixing")) {
      this.performer.cancel(); // a pause must not leave a build or a mute hanging
      if (working) return;
      const inc = this.idleDeck();
      if (live && inc.playing) {
        this.store.set({ live: inc.id }); // the music moved to the other deck: follow it
        void this.prepareNext();
      } else if (this.livePaused()) {
        // The listener paused the music. Wait for them - do not start another track over it.
        if (s.message !== PAUSED_MSG) this.store.set({ message: PAUSED_MSG, barsToMix: null });
      } else if (Date.now() - this.statusSince > 2500) {
        void this.startFresh().catch((e) => this.fail(e));
      }
      return;
    }
    if (s.message === PAUSED_MSG) this.store.set({ message: "" });

    // Watchdog 2: Check transition completion directly against Web Audio clock (immune to background tab throttling)
    if (s.status === "mixing" && s.scheduled) {
      const p = (this.engine.now - s.scheduled.t0) / Math.max(0.1, s.scheduled.end - s.scheduled.t0);
      this.store.set({ mixProgress: Math.min(1, Math.max(0, p)), barsToMix: null });
      if (this.engine.now >= s.scheduled.end + 0.05 && s.plan) {
        const inc = this.idleDeck();
        this.finishTransition(live, inc, s.plan);
      }
      return;
    }

    // Watchdog 3: If stuck in choosing/error while live deck is playing, retry before the track runs out
    if (!working && (s.status === "choosing" || s.status === "error") && Date.now() - this.statusSince > 15_000) {
      void this.prepareNext();
      return;
    }

    if (s.editArmed && live.playing && s.status === "ready") {
      const edit = s.editArmed;
      const pos = live.position();
      const planOut = s.plan?.mix_out_s ?? Infinity;
      if (planOut >= edit.at_s && planOut < edit.to_s) {
        this.store.set({ editArmed: null }); // the next mix-out sits inside the skipped part: keep it
      } else if (pos > edit.at_s) {
        this.store.set({ editArmed: null });
      } else if ((edit.at_s - pos) / live.rate < 2) {
        live.scheduleJump(live.timeAt(edit.at_s), edit.to_s);
        this.store.set({ editArmed: null, message: "edit: skipped the quiet part" });
      }
    }
    if (live.playing && live.track && !s.album?.active && !s.editArmed) {
      // The show starts before the next song is lined up: until there is a plan, stay clear of the outro.
      const mixOut = s.plan?.mix_out_s ?? Math.min(live.track.outro_start || Infinity, live.state.duration - 30);
      // The next song's guest is found while this one still plays: searching and cutting takes a minute.
      for (const d of [live, this.idleDeck()]) {
        if (!d.track || d.state.loading || this.mashFor.includes(d.track.id)) continue;
        // Wait a moment to know what plays next, so the guest is somebody else.
        if (d === live && (this.idleDeck().track?.id ?? live.track.id) === live.track.id && live.position() < 40) continue;
        this.mashFor = [...this.mashFor, d.track.id].slice(-20);
        void this.prepareMashup(d, d === live ? mixOut : Infinity);
      }
      this.performer.tick(live, this.idleDeck(), mixOut, s.flair, s.next?.phase ?? "build");
    }
    if (s.status === "ready" && s.plan && live.playing) {
      const pos = live.position();
      const barLen = live.barLength() * live.rate;
      const barsToMix = Math.max(0, (s.plan.mix_out_s - pos) / barLen);
      this.store.set({ barsToMix });
      if (!this.preMixFxFired && barsToMix <= 4.2 && barsToMix >= 2.5) {
        this.preMixFxFired = true;
        this.soundboard?.maybeAutoTrigger({
          barsToMix,
          phase: s.next?.phase ?? "build",
          flair: s.flair,
          style: s.plan.style,
          moment: "pre_mix",
          landAt: live.timeAt(s.plan.mix_out_s),
        });
      }
      // One pad on a phrase turn, where the song itself leaves room and no live move is near.
      const phraseBar = live.track ? barAt(live.track, pos) : 0;
      const onTurn = live.track ? (phraseBar - phraseOffset(live.track)) % 8 === 0 : false;
      if (onTurn && phraseBar !== this.lastPhraseBar && barsToMix > 12
        && this.performer.hasRoom(live, s.plan.mix_out_s, s.flair, s.next?.phase ?? "build")) {
        this.lastPhraseBar = phraseBar;
        this.soundboard?.maybeAutoTrigger({
          barsToMix,
          phase: s.next?.phase ?? "build",
          flair: s.flair,
          style: s.plan.style,
          moment: "peak_phrase",
        });
      }
      const secondsLeft = (s.plan.mix_out_s - pos) / live.rate;
      const ramp = s.plan.tempo_ramp;
      if (ramp && !this.ramping && secondsLeft <= ramp.bars * live.barLength() + LOOKAHEAD_S + 1) {
        this.startRamp(live, ramp.out_rate, ramp.bars);
      }
      if (secondsLeft <= LOOKAHEAD_S) this.startTransition(secondsLeft < 0.3);
    }
  }

  private startTransition(forceSoon: boolean): void {
    const out = this.liveDeck();
    const inc = this.idleDeck();
    const plan = this.s.plan;
    if (!out?.track || !inc.track || !plan || this.busy || this.s.status === "mixing") return;
    this.busy = true;
    this.performer.cancel();
    try {
      let sched: ScheduledTransition;
      let mixOut = plan.mix_out_s;
      if (this.s.album?.active) {
        const xf = Math.max(0, this.s.album.crossfade_s || 0);
        const t0 = Math.max(this.engine.now + 0.05, out.timeAt(mixOut));
        const end = t0 + Math.max(0.05, xf);
        inc.setRate(1);
        inc.resetAutomation();
        out.resetAutomation(t0);
        if (xf > 0) {
          out.mix.gain.setValueAtTime(1, t0);
          out.mix.gain.linearRampToValueAtTime(0, end);
          inc.mix.gain.setValueAtTime(0, t0);
          inc.mix.gain.linearRampToValueAtTime(1, end);
        } else {
          out.mix.gain.setValueAtTime(1, t0);
          out.mix.gain.linearRampToValueAtTime(0, t0 + 0.02);
          inc.mix.gain.setValueAtTime(1, t0);
        }
        inc.play(t0, 0);
        sched = { style: plan.style, t0, bar: out.barLength(), bars: 1, inStart: t0, end };
        this.startedAt[inc.id] = 0;
      } else {
        if (forceSoon || out.timeAt(mixOut) < this.engine.now + 0.25) {
          // Missed it (tab was busy): take the next downbeat that is still safely in the future.
          mixOut = out.nextDownbeat(out.position(this.engine.now + 0.5));
        }
        sched = runPlan(this.engine, out, inc, plan, mixOut, !forceSoon);
        this.startedAt[inc.id] = plan.mix_in_s;
      }
      this.setStatus("mixing", { scheduled: sched, mixProgress: 0, barsToMix: 0 });
      this.scheduleVoice(sched);
      if (this.finishTimer !== null) clearTimeout(this.finishTimer);
      const waitMs = Math.max(0, (sched.end - this.engine.now) * 1000) + 60;
      this.pendingFinish = () => this.finishTransition(out, inc, plan);
      this.finishTimer = window.setTimeout(() => this.finishTransition(out, inc, plan), waitMs);
    } finally {
      this.busy = false;
    }
  }

  private finishTransition(out: Deck, inc: Deck, plan: TransitionPlan): void {
    if (this.s.status !== "mixing") return; // guard against double-call from timer + tick watchdog
    this.pendingFinish = null;
    if (this.finishTimer !== null) {
      clearTimeout(this.finishTimer);
      this.finishTimer = null;
    }
    this.ramping = false;
    const earsScore = this.s.ears?.report?.score ?? 8.2;
    this.store.set({
      lastMix: { style: plan.style, into: inc.track?.title ?? "", rated: null },
      ears: null,
      editArmed: plan.edit ? { at_s: plan.edit.at_s, to_s: plan.edit.to_s } : null,
    });
    if (!this.s.album?.active) {
      void api.boothEvent({ kind: "mix_landed", score: earsScore, style: plan.style, detail: inc.track?.title ?? "" }).catch(() => undefined);
    }
    out.stop();
    out.resetAutomation();
    // Safety guarantee: if incoming deck stopped or wasn't playing yet, start it immediately so music never dies
    if (!inc.playing && inc.buffer) {
      inc.play(this.engine.now, Math.max(0, plan.mix_in_s));
    }
    const source = this.s.nextManual ? "user" : this.s.next?.source ?? null;
    this.setStatus("choosing", { live: inc.id, scheduled: null, mixProgress: null });
    this.soundboard?.maybeAutoTrigger({
      barsToMix: 0,
      phase: this.s.next?.phase ?? "build",
      flair: this.s.flair,
      style: plan.style,
      moment: "drop_hit",
    });
    this.easeTempoHome(inc);
    void this.onTrackStarted(inc, plan.style, source);
  }

  /**
   * NQ DJ's ears: pre-listen the planned mix offline, line up the beats, match loudness, and if it
   * still sounds wrong, try alternative plans and keep the best. Runs in the background while the
   * current track plays; if time runs out the mix just goes ahead with the current plan.
   */
  private async earsCheck(gen: number): Promise<void> {
    if (this.s.album?.active) return;
    const out = this.liveDeck();
    const inc = this.idleDeck();
    const plan0 = this.s.plan;
    if (!out?.track || !inc.track || !out.buffer || !inc.buffer || !plan0) return;
    const secondsLeft = () => (this.s.plan ? (this.s.plan.mix_out_s - out.position()) / out.rate : 0);
    if (secondsLeft() < 12) {
      this.store.set({ ears: { status: "skipped" } });
      return;
    }
    this.store.set({ ears: { status: "listening" } });
    const input = (plan: TransitionPlan) => ({
      outBuf: out.buffer!, outTrack: out.track!, outRate: out.rate, inBuf: inc.buffer!, inTrack: inc.track!, plan,
    });
    try {
      let best = await prelisten(input(plan0));
      let switchedFrom: string | null = null;
      if (gen !== this.generation) return;
      if (best.report.score < 6 && secondsLeft() > 25) {
        // Doesn't sound right: ask for other ways to do this mix and listen to those too.
        const alts = await api.alternatives(out.track.id, inc.track.id, this.startedAt[out.id], [plan0.style]).catch(() => []);
        for (const alt of alts) {
          if (gen !== this.generation || secondsLeft() < 12) break;
          const tried = await prelisten(input(alt));
          if (tried.report.score > best.report.score + 0.5) {
            best = tried;
            switchedFrom = plan0.style;
          }
        }
      }
      if (gen !== this.generation || this.s.status !== "ready") return;
      const { plan, report } = best;
      if (report.inGain !== 1) inc.setGain(Math.min(1.5, Math.max(0.3, inc.state.gain * report.inGain)));
      this.store.set({ plan, ears: { status: "done", report, switchedFrom } });
      void api.prelistenLog({
        score: report.score, style: plan.style, issues: report.issues, fixes: report.fixes,
        beat_error_ms: report.beatErrorMs, switched_from: switchedFrom, render_ms: report.renderMs,
        from_id: out.track.id, to_id: inc.track.id, key_consonance: report.keyConsonance,
      }).catch(() => undefined);
    } catch (e) {
      if (gen === this.generation) this.store.set({ ears: { status: "skipped" } });
      console.warn("pre-listen failed", e);
    }
  }

  /** Tempo bridge: step the outgoing deck toward the meeting tempo, one beat at a time. */
  private startRamp(deck: Deck, target: number, bars: number): void {
    this.ramping = true;
    const start = deck.rate;
    const beats = Math.max(4, bars * 4);
    let i = 0;
    const step = () => {
      if (!this.ramping || deck !== this.liveDeck() || this.s.status !== "ready") return;
      i++;
      deck.setRate(start + ((target - start) * i) / beats);
      if (i < beats) setTimeout(step, (deck.barLength() / 4) * 1000);
    };
    step();
  }

  /** Drift the new track back to its native tempo over ~32 bars so the set doesn't lock to one BPM. */
  private easeTempoHome(deck: Deck): void {
    const step = () => {
      if (deck !== this.liveDeck() || !deck.playing || this.s.status === "mixing" || this.ramping) return;
      const r = deck.rate;
      if (Math.abs(r - 1) < 0.0005) {
        deck.setRate(1);
        return;
      }
      deck.setRate(r + Math.sign(1 - r) * Math.min(0.002, Math.abs(1 - r)));
      setTimeout(step, deck.barLength() * 1000);
    };
    setTimeout(step, deck.barLength() * 4000);
  }

  private scheduleVoice(sched: ScheduledTransition): void {
    const line = this.s.voiceLine;
    this.tracksSinceVoice++;
    if (!line || !this.s.voiceOn) return;
    this.tracksSinceVoice = 0;
    this.voiceEvery = 4 + Math.floor(Math.random() * 3);
    // Speak over the intro of the new track: 2 bars after it comes in.
    const at = Math.max(sched.inStart, sched.t0) + 2 * sched.bar;
    void speak(this.engine, line, at);
    this.store.set({ voiceLine: null });
    // The mascot starts talking when the line actually plays.
    setTimeout(() => this.store.set({ lastVoice: { ...line } }), Math.max(0, (at - this.engine.now) * 1000));
  }

  private onDeckEnded(deck: Deck): void {
    // Safety net: never leave silence. If the live deck ran out without a transition, go now.
    if (!this.s.enabled || deck.id !== this.s.live) return;
    const inc = this.idleDeck();
    if (this.s.status === "mixing" && this.s.plan) {
      // Outgoing track finished slightly before sched.end: complete the transition immediately
      this.finishTransition(deck, inc, this.s.plan);
      return;
    }
    if (inc.track && inc.buffer) {
      inc.resetAutomation();
      const isAlbum = !!this.s.album?.active;
      inc.setRate(isAlbum ? 1 : syncRate(deck, inc));
      const startOffset = isAlbum ? 0 : (this.s.plan?.mix_in_s ?? inc.track.first_downbeat ?? 0);
      inc.play(this.engine.now + 0.05, startOffset);
      this.startedAt[inc.id] = startOffset;
      this.store.set({ live: inc.id });
      void this.onTrackStarted(inc, "emergency_cut", this.s.next?.source ?? "rules");
    } else {
      void this.startFresh().catch((e) => this.fail(e));
    }
  }

  private fail(e: unknown): void {
    const raw = e instanceof Error ? e.message : String(e);
    if (/album complete/i.test(raw)) {
      this.setStatus("ready", { next: null, plan: null, barsToMix: null, message: "Album finished" });
      return;
    }
    const isWarming = /warming up|409/i.test(raw);
    const msg = isWarming ? "warming up station - preparing next track..." : raw;
    this.setStatus(isWarming ? "choosing" : "error", { message: msg });
    const delay = isWarming ? 4000 : 2500;
    setTimeout(() => {
      if (this.s.enabled && (this.s.status === "error" || (this.s.status === "choosing" && this.s.message === msg))) {
        if (this.liveDeck()?.playing || this.livePaused()) void this.prepareNext();
        else void this.startFresh().catch((err) => this.fail(err));
      }
    }, delay);
  }
}

/** Play a DJ voice line at context time `at`, ducking the music by 8 dB while it speaks. Resolves when it ends. */
async function speak(engine: Engine, line: VoiceLine, at: number): Promise<void> {
  if (line.audio_url) {
    try {
      const buf = await engine.ctx.decodeAudioData(await (await fetch(`/api${line.audio_url}`)).arrayBuffer());
      const src = new AudioBufferSourceNode(engine.ctx, { buffer: buf });
      src.connect(engine.master);
      const start = Math.max(at, engine.now + 0.05);
      engine.duck(start - 0.25, buf.duration);
      const ended = new Promise<void>((resolve) => {
        src.onended = () => resolve();
        setTimeout(resolve, (start - engine.now + buf.duration + 1) * 1000); // a paused audio context never ends it
      });
      src.start(start);
      return await ended;
    } catch {
      /* fall through to browser speech */
    }
  }
  if (line.silent || !("speechSynthesis" in window)) return;
  const delay = Math.max(0, (at - engine.now) * 1000);
  return new Promise<void>((resolve) => setTimeout(() => {
    const u = new SpeechSynthesisUtterance(line.text);
    const voices = speechSynthesis.getVoices();
    u.voice = voices.find((v) => v.lang === "en-ZA") ?? voices.find((v) => v.lang.startsWith("en-GB")) ?? null;
    u.rate = 1.02;
    u.onstart = () => engine.duckOn();
    u.onend = u.onerror = () => {
      engine.duckOff();
      resolve();
    };
    speechSynthesis.speak(u);
  }, delay));
}
