/**
 * The performer: what NQ DJ does with its hands while a song plays, between the mixes.
 *
 * It reads the song ahead (where the phrases turn, how the energy moves, where the singing is), picks a
 * move that suits that exact moment, and schedules it on the beat grid. Every move ends on "the one" with
 * the song back where it belongs, so it can get wild without ever losing the beat.
 *
 * It only touches the deck's automation lane, never the listener's own EQ, filter or faders.
 */

import type { Flair, Mashup, TrackDetail } from "../types";
import type { Deck } from "./deck";
import type { Engine } from "./engine";

export type MoveId =
  | "bass_drop" | "filter_build" | "roll_build" | "breath" | "echo_throw" | "hook_chop" | "vocal_layer" | "run_back" | "mashup";

export const MOVE_LABEL: Record<MoveId, string> = {
  bass_drop: "BASS DROP", filter_build: "FILTER BUILD", roll_build: "ROLL BUILD", breath: "THE BREATH",
  echo_throw: "ECHO THROW", hook_chop: "HOOK CHOP", vocal_layer: "VOCAL ON TOP", run_back: "RUN IT BACK", mashup: "VOCAL MASHUP",
};

/** Bars before the phrase turn a move starts, and bars after it that it still needs. */
const LEAD: Record<MoveId, number> = {
  bass_drop: 1, filter_build: 4, roll_build: 1, breath: 0.5, echo_throw: 0.25, hook_chop: 0, vocal_layer: 0, run_back: 0.25, mashup: 0.25,
};
const TAIL: Record<MoveId, number> = {
  bass_drop: 0, filter_build: 0, roll_build: 0, breath: 0, echo_throw: 1, hook_chop: 2, vocal_layer: 4, run_back: 1, mashup: 8,
};
const GENTLE: ReadonlySet<MoveId> = new Set(["bass_drop", "filter_build", "echo_throw"]);

/** Another song's voice (and this song without its singer, if needed), decoded and ready to land. */
export interface ReadyMashup extends Mashup {
  trackId: number;
  voice: AudioBuffer;
  bed: AudioBuffer | null;
}

export type Mood = "gentle" | "creative" | "turnt";
/** Bars between two moves: long enough for the groove to settle again. */
export const EVERY: Record<Mood, number> = { gentle: 32, creative: 16, turnt: 8 };
/** Moves in one song. A DJ picks the best moments and lets the rest of the record play. */
export const PER_SONG: Record<Mood, number> = { gentle: 1, creative: 3, turnt: 6 };
/** Bars a new song plays untouched after it takes over. */
const SETTLE: Record<Mood, number> = { gentle: 24, creative: 16, turnt: 8 };
/** A turn that scores lower than this is not worth a move. */
const WORTH = 0.9;
/** Bars that must be left before the next mix: the mix gets a clean run-up. */
const CLEAR_OF_MIX = 8;
const PHRASE = 8;
const SOFT = /ambient|classical|acoustic|folk|jazz|ballad|gospel|worship|soundtrack|spoken|lo-?fi|chill|blues|country|singer/i;

export interface Move {
  id: MoveId;
  bar: number; // the phrase turn it lands on
  reason: string;
  clips?: ReadyMashup;
}

export function moodFor(flair: Flair, phase: string, genre: string | null | undefined): Mood {
  const mood: Mood = flair === "smooth" ? "gentle" : flair === "turnt" ? "turnt" : flair === "creative" ? "creative"
    : phase === "warm-up" || phase === "cool-down" ? "gentle" : "creative"; // going wild is the listener's call: TURNT
  return SOFT.test(genre ?? "") ? "gentle" : mood;
}

const mean = (xs: number[] | undefined, from: number, to: number): number => {
  const part = (xs ?? []).slice(Math.max(0, from), Math.max(0, to));
  return part.length ? part.reduce((a, b) => a + b, 0) / part.length : 0;
};

/** Which bar of every eight the song turns on. Not always the first: a pick-up bar shifts the whole song. */
export function phraseOffset(t: TrackDetail): number {
  const e = t.energy_bars ?? [];
  let best = 0;
  let bestScore = -1;
  for (let off = 0; off < PHRASE; off++) {
    let sum = 0;
    let n = 0;
    for (let i = off || PHRASE; i + 2 <= e.length; i += PHRASE) {
      sum += Math.abs(mean(e, i, i + 2) - mean(e, i - 2, i));
      n++;
    }
    const score = n ? sum / n + (off === 0 ? 0.03 : 0) : 0; // the first downbeat wins a near tie
    if (score > bestScore) [best, bestScore] = [off, score];
  }
  return best;
}

export interface Moment {
  track: TrackDetail;
  bar: number;
  mood: Mood;
  /** The song waiting on the other deck, when its voice fits over this one (key and tempo checked). */
  layer: string | null;
  recent: MoveId[];
  ranBack: boolean;
  learned: (id: MoveId) => number;
}

/** Every move that makes musical sense at this phrase turn, with how much it fits. */
export function options(m: Moment): { move: Move; weight: number }[] {
  const { track: t, bar } = m;
  const before = mean(t.energy_bars, bar - 4, bar);
  const after = mean(t.energy_bars, bar, bar + 4);
  const rise = after - before;
  const sungBefore = mean(t.vocal_bars, bar - 2, bar);
  const sungAfter = mean(t.vocal_bars, bar, bar + 4);
  const out: { move: Move; weight: number }[] = [];
  const add = (id: MoveId, weight: number, reason: string) => {
    if (weight <= 0 || (m.mood === "gentle" && !GENTLE.has(id))) return;
    const age = m.recent.indexOf(id); // 0 = the last one played
    const fresh = age === 0 ? 0.08 : age === 1 ? 0.4 : age === 2 ? 0.7 : 1;
    out.push({ move: { id, bar, reason }, weight: weight * fresh * Math.max(0.15, 1 + m.learned(id)) });
  };
  if (after > 0.5 && rise > 0.08) add("filter_build", 1 + 2.5 * rise, "the song lifts here, so build into it");
  if (after > 0.5 && rise > 0) add("roll_build", 0.9 + 1.5 * rise, "energy is rising, roll into the turn");
  if (before > 0.45 && after > 0.5) add("bass_drop", 1.1, "groove is locked: pull the bass, then give it back");
  if (after > 0.6 && rise > -0.1) add("breath", 0.8, "half a bar of nothing makes the next bar hit harder");
  if (sungBefore > 0.45) add("echo_throw", 0.9 + (sungAfter < sungBefore ? 0.5 : 0), "throw the last word into the echo");
  if (sungAfter > 0.45 && after > 0.45) add("hook_chop", 1, "strong vocal here: chop it up");
  if (m.layer && sungAfter < 0.4) add("vocal_layer", 1.9, `no singing here, so ${m.layer} sings over it`);
  if (!m.ranBack && bar >= 24 && mean(t.energy_bars, bar - PHRASE, bar) > 0.65 && mean(t.vocal_bars, bar - PHRASE, bar) > 0.4) {
    add("run_back", m.mood === "turnt" ? 0.8 : 0.4, "that hook deserves a second play");
  }
  return out;
}

export function choose(m: Moment, rnd: () => number = Math.random): Move | null {
  const opts = options(m);
  let r = rnd() * opts.reduce((s, o) => s + o.weight, 0);
  for (const o of opts) if ((r -= o.weight) <= 0) return o.move;
  return opts.length ? opts[opts.length - 1].move : null;
}

/** How much a phrase turn asks for a move: a lift, a full groove, a singer who just finished. */
export function turnScore(t: TrackDetail, bar: number): number {
  const before = mean(t.energy_bars, bar - 4, bar);
  const after = mean(t.energy_bars, bar, bar + 4);
  const freed = mean(t.vocal_bars, bar - 2, bar) - mean(t.vocal_bars, bar, bar + 2);
  return after + 2.5 * Math.max(0, after - before) - 1.5 * Math.max(0, before - after) + 0.4 * Math.max(0, freed)
    + (after > 0.45 ? 0.3 : 0);
}

/** The best turns between two bars, never closer together than the mood allows, in playing order. */
export function bestTurns(t: TrackDetail, offset: number, from: number, to: number, mood: Mood, most: number): number[] {
  const turns: { bar: number; score: number }[] = [];
  for (let bar = offset; bar <= to; bar += PHRASE) if (bar >= from) turns.push({ bar, score: turnScore(t, bar) });
  const out: number[] = [];
  for (const { bar, score } of turns.sort((a, b) => b.score - a.score || a.bar - b.bar)) {
    if (out.length >= most || score < WORTH) break;
    if (out.every((x) => Math.abs(x - bar) >= EVERY[mood])) out.push(bar);
  }
  return out.sort((a, b) => a - b);
}

/** Track second at which a bar starts. */
export function barTime(t: TrackDetail, bar: number): number {
  const known = t.downbeats?.[bar];
  return known ?? (t.first_downbeat || 0) + bar * 4 * (t.beat_period || 60 / (t.bpm || 120));
}

export function barAt(t: TrackDetail, pos: number): number {
  const guess = Math.floor((pos - barTime(t, 0)) / (4 * (t.beat_period || 60 / (t.bpm || 120))));
  for (let b = Math.max(0, guess - 2); b <= guess + 2; b++) if (barTime(t, b + 1) > pos + 0.01) return b;
  return Math.max(0, guess);
}

// [beat it plays on, beat of the bar it is taken from, length in beats]
const CHOPS: [number, number, number][][] = [
  [[0, 0, 1], [1, 0, 1], [2, 0, 0.5], [2.5, 0, 0.5], [3, 1, 0.5], [3.5, 1, 0.5],
    [4, 0, 1], [5, 0, 0.5], [5.5, 0, 0.5], [6, 0, 0.25], [6.25, 0, 0.25], [6.5, 0, 0.25], [6.75, 0, 0.25], [7, 3, 1]],
  [[0, 0, 0.75], [0.75, 0, 0.75], [1.5, 0, 0.5], [2, 2, 1], [3, 2, 0.5], [3.5, 2, 0.5],
    [4, 0, 0.75], [4.75, 0, 0.75], [5.5, 0, 0.5], [6, 2, 0.5], [6.5, 2, 0.5], [7, 2, 0.25], [7.25, 2, 0.25], [7.5, 2, 0.25], [7.75, 2, 0.25]],
  [[0, 0, 2], [2, 0, 1], [3, 0, 0.5], [3.5, 0, 0.5], [4, 4, 2], [6, 4, 0.5], [6.5, 4, 0.5], [7, 4, 0.5], [7.5, 4, 0.5]],
];

/** Puts a move on the deck's timeline. `one` is the context time of the phrase turn. Returns when it is over. */
export function perform(engine: Engine, deck: Deck, move: Move, one: number, rnd: () => number = Math.random): number {
  const t = deck.track!;
  const bar = deck.barLength();
  const beat = bar / 4;
  const start = Math.max(engine.now + 0.01, one - LEAD[move.id] * bar);
  const echo = (from: number, to: number, level: number) => {
    deck.echoDelay.delayTime.setValueAtTime(0.75 * beat, from);
    deck.echoSend.gain.setValueAtTime(0, from);
    deck.echoSend.gain.linearRampToValueAtTime(level, from + 0.02);
    deck.echoSend.gain.setValueAtTime(level, to - 0.02);
    deck.echoSend.gain.linearRampToValueAtTime(0, to);
    deck.echoFeedback.gain.setValueAtTime(0.5, from);
    deck.echoFeedback.gain.setValueAtTime(0.5, to + 2 * beat);
    deck.echoFeedback.gain.linearRampToValueAtTime(0, to + 4 * beat);
  };
  const mute = (from: number, to: number) => {
    const g = deck.srcGain.gain;
    g.setValueAtTime(1, from - 0.004);
    g.linearRampToValueAtTime(0, from);
    g.setValueAtTime(0, to - 0.004);
    g.linearRampToValueAtTime(1, to);
  };

  switch (move.id) {
    case "bass_drop": {
      const g = deck.autoLow.gain;
      g.setValueAtTime(0, start);
      g.linearRampToValueAtTime(-26, start + 0.04);
      g.setValueAtTime(-26, one - 0.006);
      g.linearRampToValueAtTime(0, one);
      break;
    }
    case "filter_build": {
      const f = deck.autoHP.frequency;
      f.setValueAtTime(20, start);
      f.exponentialRampToValueAtTime(700, one - 0.13);
      f.exponentialRampToValueAtTime(10, one - 0.1);
      // Opening a high-pass thumps: a tiny gap hides it, and the drop lands harder for it.
      const g = deck.mix.gain;
      g.setValueAtTime(1, one - 0.135);
      g.linearRampToValueAtTime(0, one - 0.13);
      g.setValueAtTime(0, one - 0.005);
      g.linearRampToValueAtTime(1, one);
      engine.riser(start, Math.max(0.5, one - start), 0.09);
      break;
    }
    case "roll_build":
      deck.mix.gain.setValueAtTime(0.55, start); // swell into the turn: repeats are louder than the song
      deck.mix.gain.linearRampToValueAtTime(0.85, one - 0.004);
      deck.mix.gain.linearRampToValueAtTime(1, one);
      deck.scheduleRoll(start); // mutes the song under the roll ...
      deck.srcGain.gain.setValueAtTime(0, one - 0.004);
      deck.srcGain.gain.linearRampToValueAtTime(1, one); // ... and hands back on the one
      break;
    case "breath":
      echo(start - beat / 2, start, 0.5);
      mute(start, one);
      break;
    case "echo_throw":
      echo(start, one, 0.65);
      break;
    case "hook_chop": {
      const home = barTime(t, move.bar);
      mute(one, one + 2 * bar);
      for (const [at, from, len] of CHOPS[Math.floor(rnd() * CHOPS.length) % CHOPS.length]) {
        deck.scheduleSlice(one + at * beat, home + from * deck.beatPeriod, len * deck.beatPeriod);
      }
      break;
    }
    case "run_back":
      echo(start, one, 0.6);
      deck.scheduleJump(one, barTime(t, move.bar - PHRASE));
      break;
    case "mashup":
      echo(start, one, 0.4); // the clips themselves: performMashup()
      break;
    case "vocal_layer":
      break; // the sampler sings it (it cuts the voice out of the other song)
  }
  return one + TAIL[move.id] * bar;
}

/**
 * The mashup: the guest's first two bars get chopped up on the beat, then the verse rides out over this
 * song's groove. If someone was singing here, the instrumental takes over the deck for those bars.
 * Returns the sources so a mix or a pause can stop them.
 */
export function performMashup(engine: Engine, deck: Deck, m: ReadyMashup, one: number, rnd: () => number = Math.random): AudioBufferSourceNode[] {
  const ctx = engine.ctx;
  const bar = deck.barLength();
  const beat = bar / 4;
  const own = deck.beatPeriod; // a beat in clip seconds: the clips are at the song's own tempo
  const end = one + m.bars * bar;
  const made: AudioBufferSourceNode[] = [];
  const bus = new GainNode(ctx, { gain: 1 });
  bus.connect(deck.trim); // same channel strip as the song: faders and EQ still rule
  const throwIn = new GainNode(ctx, { gain: 0 });
  const delay = new DelayNode(ctx, { maxDelayTime: 2, delayTime: Math.min(1.9, 0.75 * beat) });
  const back = new GainNode(ctx, { gain: 0.45 });
  bus.connect(throwIn).connect(delay).connect(deck.trim);
  delay.connect(back).connect(delay);
  const play = (buf: AudioBuffer, at: number, from: number, len: number, to: AudioNode, fade = 0.006) => {
    const src = new AudioBufferSourceNode(ctx, { buffer: buf, playbackRate: deck.rate });
    const env = new GainNode(ctx, { gain: 0 });
    src.connect(env).connect(to);
    const stop = at + len / deck.rate;
    env.gain.setValueAtTime(0, at);
    env.gain.linearRampToValueAtTime(1, at + fade);
    env.gain.setValueAtTime(1, stop - fade);
    env.gain.linearRampToValueAtTime(0, stop);
    src.start(at, from, len + 0.02);
    src.onended = () => { src.disconnect(); env.disconnect(); };
    made.push(src);
    return src;
  };
  for (const [at, from, len] of CHOPS[Math.floor(rnd() * CHOPS.length) % CHOPS.length]) {
    play(m.voice, one + at * beat, m.pre + from * own, len * own, bus);
  }
  const verse = m.pre + 8 * own;
  const last = play(m.voice, one + 2 * bar, verse, m.voice.duration - verse, bus);
  throwIn.gain.setValueAtTime(0, end - beat);
  throwIn.gain.linearRampToValueAtTime(0.6, end - beat + 0.02);
  throwIn.gain.setValueAtTime(0.6, end);
  back.gain.setValueAtTime(0.45, end + 2 * beat);
  back.gain.linearRampToValueAtTime(0, end + 4 * beat);
  last.addEventListener("ended", () => window.setTimeout(() => {
    for (const n of [bus, throwIn, delay, back]) n.disconnect();
  }, 6000));
  if (m.bed) {
    play(m.bed, one, 0, m.bed.duration, deck.trim, 0.012);
    const g = deck.srcGain.gain;
    g.setValueAtTime(1, one);
    g.linearRampToValueAtTime(0, one + 0.012);
    g.setValueAtTime(0, end - 0.012);
    g.linearRampToValueAtTime(1, end);
  }
  return made;
}

/** Distance on the Camelot wheel: 0 same key, 1 neighbour, 2+ clash. */
export function keyDistance(a?: string | null, b?: string | null): number {
  const pa = /^(\d+)([AB])$/.exec(a ?? "");
  const pb = /^(\d+)([AB])$/.exec(b ?? "");
  if (!pa || !pb) return 9;
  const d = Math.abs(Number(pa[1]) - Number(pb[1]));
  return Math.min(d, 12 - d) + (pa[2] === pb[2] ? 0 : 1);
}

/** The other song's title if its voice would sit well over this one, else null. */
export function layerFor(live: Deck, other: Deck): string | null {
  const a = live.track;
  const b = other.track;
  if (!a || !b || !other.buffer || other.playing || !b.bpm) return null;
  if (!(b.vocal_bars ?? []).some((v) => v > 0.55) || keyDistance(a.camelot, b.camelot) > 1) return null;
  const ratio = live.bpm / b.bpm;
  return [0.5, 1, 2].some((m) => Math.abs(ratio * m - 1) < 0.06) ? b.title : null;
}

export interface PerformerHooks {
  /** A move is about to happen: show it, log it. */
  onMove(move: Move, deck: Deck, mood: Mood): void;
  /** Sing the other song's hook over this one, on the next beat. */
  layer(reason: string): void;
  /** A sound pad (the listener's or the DJ's) went off moments ago: leave it the space. */
  padBusy(): boolean;
  /** A hit on the drop that a build led into. */
  accent(deck: Deck): void;
}

/** Runs the moves while AUTO plays. Call tick() often; it schedules just ahead of time. */
export class Performer {
  private trackId: number | null = null;
  private offset = 0;
  private decided = -1; // the phrase turn that was last thought about
  private pending: Move | null = null;
  private lastBar = -99;
  private endsAt = -1;
  private recent: MoveId[] = [];
  private ranBack = false;
  private made = 0; // moves in this song so far
  private startBar = 0; // where this song took over
  private rate = 0;
  private rateSince = -99;
  private timers: number[] = [];
  private touched: Deck | null = null;
  private mashes = new Map<number, ReadyMashup>(); // by the song they were made for
  private voices: AudioBufferSourceNode[] = [];
  private singing: { one: number; pos: number; end: number; rate: number } | null = null;
  learned: Partial<Record<MoveId, number>> = {};

  constructor(private engine: Engine, private hooks: PerformerHooks) {}

  /** A move is running or about to: the auto sampler stays quiet so they do not pile up. */
  get busy(): boolean {
    return this.pending !== null || this.engine.now < this.endsAt + 1;
  }

  /** Nothing of its own just happened or is coming up: a pad has the moment to itself. */
  hasRoom(live: Deck, mixOutS: number, flair: Flair, phase: string): boolean {
    const t = live.track;
    if (!t || t.id !== this.trackId || this.busy) return false;
    const bar = barAt(t, live.position());
    const gap = moodFor(flair, phase, t.genre) === "turnt" ? 4 : PHRASE;
    if (bar - this.startBar < PHRASE || bar - this.lastBar < gap) return false;
    return !this.turns(t, bar, mixOutS, moodFor(flair, phase, t.genre)).some((b) => b - bar <= gap);
  }

  /** The turns still worth playing in this song. */
  private turns(t: TrackDetail, bar: number, mixOutS: number, mood: Mood): number[] {
    const last = barAt(t, mixOutS) - CLEAR_OF_MIX;
    const from = Math.max(bar + 1, this.startBar + SETTLE[mood], this.lastBar + EVERY[mood]);
    return bestTurns(t, this.offset, from, last, mood, PER_SONG[mood] - this.made);
  }

  /** Another song's voice is ready for a song on the decks: it lands on its own phrase turn. */
  offer(m: ReadyMashup): void {
    this.mashes.set(m.trackId, m);
  }

  tick(live: Deck, other: Deck, mixOutS: number, flair: Flair, phase: string): void {
    const t = live.track;
    if (!t || !live.playing || !t.energy_bars?.length || !(t.beat_period || t.bpm)) return;
    if (t.id !== this.trackId) {
      this.cancel();
      this.trackId = t.id;
      this.offset = phraseOffset(t);
      this.decided = -1;
      this.ranBack = false;
      for (const id of this.mashes.keys()) if (id !== t.id && id !== other.track?.id) this.mashes.delete(id);
      this.made = 0;
      this.startBar = barAt(t, live.position());
      this.lastBar = -99;
    }
    // The guest sings on this song's grid: if the listener jumps or bends the tempo, it bows out.
    const v = this.singing;
    if (v && this.engine.now > v.one + 0.1) {
      const lost = Math.abs(live.position() - (v.pos + (this.engine.now - v.one) * v.rate)) > 0.12;
      if (this.engine.now > v.end) this.singing = null;
      else if (lost || live.rate !== v.rate) this.cancel();
    }
    // Hands off while the listener is on this deck, or its tempo is still moving.
    const s = live.state;
    if (live.rate !== this.rate) [this.rate, this.rateSince] = [live.rate, this.engine.now];
    if (s.loop || s.slip || s.fx.echo || s.fx.wash || s.fx.roll || s.fx.freeze || s.fx.sweep || s.fading
      || other.playing || this.engine.now - this.rateSince < live.barLength() + 0.4) {
      this.pending = null;
      return;
    }
    const bar = barAt(t, live.position());
    const turn = bar + 1 + ((this.offset - (bar + 1)) % PHRASE + PHRASE) % PHRASE;
    const mood = moodFor(flair, phase, t.genre);
    if (!this.pending && turn !== this.decided && turn - bar <= 5) {
      this.decided = turn;
      const room = (mixOutS - barTime(t, turn)) / (4 * live.beatPeriod);
      const mash = this.mashes.get(t.id);
      if (mash && turn === mash.bar) {
        this.mashes.delete(t.id);
        if (room >= CLEAR_OF_MIX + mash.bars) {
          this.pending = {
            id: "mashup", bar: turn, clips: mash,
            reason: `${mash.artist} - ${mash.title} on top${mash.bed ? ", this singer steps aside" : ""}`
              + ` (${mash.real_voice ? "real acapella" : "voice split from the song"})`,
          };
        }
      } else if (!this.hooks.padBusy() && this.turns(t, bar, mixOutS, mood)[0] === turn) {
        const move = choose({
          track: t, bar: turn, mood, layer: flair === "turnt" ? layerFor(live, other) : null, recent: this.recent, ranBack: this.ranBack,
          learned: (id) => this.learned[id] ?? 0,
        });
        if (move && room >= CLEAR_OF_MIX + TAIL[move.id]) this.pending = move;
      }
    }
    const m = this.pending;
    if (!m) return;
    const one = live.timeAt(barTime(t, m.bar));
    const start = one - LEAD[m.id] * live.barLength();
    if (start - this.engine.now > 1.4) return; // scheduled late on purpose: a pause or a seek stays harmless
    this.pending = null;
    if (start < this.engine.now - 0.1) return; // the listener jumped, or the tab slept: skip it
    this.touched = live;
    this.endsAt = perform(this.engine, live, m, one);
    if (m.clips) {
      this.voices = performMashup(this.engine, live, m.clips, one);
      this.singing = { one, pos: barTime(t, m.bar), end: this.endsAt - 0.1, rate: live.rate };
    }
    this.made += 1;
    this.lastBar = m.id === "mashup" ? m.bar + TAIL.mashup : m.id === "run_back" ? m.bar - PHRASE : m.bar;
    if (m.id === "run_back") {
      this.ranBack = true;
      this.decided = m.bar - PHRASE;
    }
    this.recent = [m.id, ...this.recent].slice(0, 4);
    const at = (when: number, fn: () => void) =>
      this.timers.push(window.setTimeout(() => { if (live.playing) fn(); }, Math.max(0, (when - this.engine.now) * 1000)));
    const beat = live.barLength() / 4;
    if (m.id === "vocal_layer") at(one - Math.min(0.2, beat / 2), () => this.hooks.layer(m.reason));
    else if (mood === "turnt" && (m.id === "filter_build" || m.id === "roll_build")) {
      at(one - Math.min(0.2, beat / 2), () => this.hooks.accent(live));
    }
    this.hooks.onMove(m, live, mood);
  }

  /** Stop at once and leave the deck clean (a mix starts, the music pauses, AUTO goes off). */
  cancel(): void {
    for (const id of this.timers) clearTimeout(id);
    this.timers = [];
    this.pending = null;
    for (const v of this.voices) {
      try { v.stop(); } catch { /* already over */ }
    }
    this.voices = [];
    this.singing = null;
    if (this.touched && this.engine.now < this.endsAt + 3) this.touched.resetAutomation();
    this.touched = null;
    this.endsAt = -1;
  }
}
