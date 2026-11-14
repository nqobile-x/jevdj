/**
 * Smart DJ Soundboard & Stem/Chunk Mashup Sampler.
 *
 * 1. Trending SA & International Club FX Pads (synthesised sample-accurately in 32-bit float):
 *    - AIR HORN ("Prrr-papa-pa!" pitch-bent saw/square stack + dub delay)
 *    - DUB SIREN (Reggae/Amapiano LFO square/triangle siren through dub echo)
 *    - LOG DRUM (Signature SA Amapiano pitch-envelope sub-percussion slam)
 *    - WHISTLE (SA Kasi/Festival trill whistle)
 *    - LASER ZAP (Downward exponential FM synth laser)
 *    - SUB DROP (808/festival sub-bass boom 110 Hz -> 28 Hz)
 *    - YEBO! / EISH! (Vocal hype chop / crowd chant formant burst)
 *    - REWIND FX (Quick vinyl spin-back scratch sound)
 *
 * 2. Smart Chunk / Live Mashup Pads (beat-locked to the live deck):
 *    - VOCAL STAB: Slices the loudest vocal hook bar from the incoming/other deck (mid-band isolated)
 *      and stabs it rhythmically over the live track's beat grid!
 *    - DRUM CHUNK: Slices the peak percussive bar from the incoming/other deck and overlays a
 *      syncopated 1/2 + 1/4 beat stutter chunk.
 *
 * 3. AUTO SOUNDBOARD Mode:
 *    - When AUTO FX is ON, NQ DJ automatically fires tasteful, phrase-aligned soundboard hits and
 *      smart chunks from the incoming track (4 bars before a mix, on big drops, and during transitions)
 *      and logs every move to the AI Panel!
 */

import { api } from "../api";
import { Store } from "../store";
import type { DeckId, SamplerBankItem, SamplerMode, TrackDetail } from "../types";
import { type Deck, eqToDb } from "./deck";
import type { Engine } from "./engine";

export type SoundPadId =
  | "air_horn"
  | "dub_siren"
  | "log_drum"
  | "whistle"
  | "laser"
  | "sub_drop"
  | "vocal_chunk"
  | "beat_chunk"
  | "live_mashup"
  | "song_adlib";

export type AdlibStyle = "shout" | "chant" | "chop" | "echo" | "stutter";

interface AdlibSlice {
  startSec: number;
  beats: number;
  style: AdlibStyle;
  score: number;
}

export interface SoundPadMeta {
  id: SoundPadId;
  label: string;
  short: string;
  key: string; // keyboard shortcut 1..9, 0
  kind: "fx" | "chunk";
  color: "amber" | "cyan" | "green" | "yellow";
  tip: string;
}

export const SOUND_PADS: SoundPadMeta[] = [
  { id: "air_horn", label: "AIR HORN", short: "HORN", key: "1", kind: "fx", color: "amber", tip: "Classic triple club air horn [Key 1]" },
  { id: "dub_siren", label: "DUB SIREN", short: "SIREN", key: "2", kind: "fx", color: "cyan", tip: "Sound-system LFO dub siren [Key 2]" },
  { id: "log_drum", label: "LOG DRUM", short: "LOG", key: "3", kind: "fx", color: "amber", tip: "SA Amapiano log drum bass knock [Key 3]" },
  { id: "whistle", label: "WHISTLE", short: "WHSTL", key: "4", kind: "fx", color: "yellow", tip: "SA festival hype whistle trill [Key 4]" },
  { id: "laser", label: "LASER ZAP", short: "LASER", key: "5", kind: "fx", color: "cyan", tip: "Peak-hour dub laser zap [Key 5]" },
  { id: "sub_drop", label: "808 DROP", short: "808", key: "6", kind: "fx", color: "amber", tip: "Deep 808 sub-bass impact drop [Key 6]" },
  { id: "vocal_chunk", label: "VOCAL CHUNK", short: "VOX", key: "7", kind: "chunk", color: "green", tip: "Smart Chunk: slices the best vocal hook from the other deck on-beat [Key 7]" },
  { id: "beat_chunk", label: "BEAT MASH", short: "BEAT", key: "8", kind: "chunk", color: "green", tip: "Smart Chunk: stutters the peak drum bar from the other deck on-beat [Key 8]" },
  { id: "live_mashup", label: "4-BAR MASHUP", short: "MASH", key: "9", kind: "chunk", color: "green", tip: "Smart Mashup: overlays a 4-bar vocal acapella from the other deck over the live instrumental [Key 9]" },
  { id: "song_adlib", label: "SMART AD-LIB", short: "AD-LIB", key: "0", kind: "chunk", color: "green", tip: "Smart Ad-Lib: extracts & center-isolates vocal ad-libs from the active song [Key 0]" },
];

export const SAMPLER_MODES: { id: SamplerMode; label: string; tip: string }[] = [
  { id: "auto", label: "AUTO", tip: "Smart mode: adapts slice style (shot, loop, stutter, chop) to moment and learned DJ taste" },
  { id: "shot", label: "SHOT", tip: "Clean punchy 1-shot hit or shout" },
  { id: "loop", label: "LOOP", tip: "Tight rhythmic bar loop groove" },
  { id: "stutter", label: "STUTTER", tip: "Accelerating build stutter pickups" },
  { id: "chop", label: "CHOP", tip: "Syncopated call-and-response rhythm chops" },
];

export interface SoundboardState {
  autoEnabled: boolean;
  samplerMode: SamplerMode;
  activePad: SoundPadId | null;
  lastTriggered: {
    id: SoundPadId;
    label: string;
    at: number;
    source: "user" | "jev";
    reason: string;
    mode: SamplerMode;
    rated: 1 | -1 | null;
  } | null;
  lastAdlib: {
    padLabel: string;
    trackTitle: string;
    style: string;
    sliceSec: number;
    mode: SamplerMode;
    trackId?: number;
  } | null;
  capturedSample: {
    trackId: number;
    trackTitle: string;
    sliceSec: number;
    pad: SoundPadId;
    mode: SamplerMode;
  } | null;
  learnedWeights: Record<string, number>;
  bankCount: number;
  bank: SamplerBankItem[];
}

export class Soundboard {
  readonly store = new Store<SoundboardState>({
    autoEnabled: true,
    samplerMode: "auto",
    activePad: null,
    lastTriggered: null,
    lastAdlib: null,
    capturedSample: null,
    learnedWeights: {},
    bankCount: 0,
    bank: [],
  });

  private fxBus: GainNode;
  private delay: DelayNode;
  private delayFb: GainNode;
  private delayWet: GainNode;
  private clearTimer: number | null = null;
  private lastAutoAt = 0;
  private adlibCache = new Map<number, AdlibSlice[]>();
  private songBufferCache = new Map<number, { track: TrackDetail; buffer: AudioBuffer }>();
  private loadingPromises = new Map<number, Promise<{ track: TrackDetail; buffer: AudioBuffer } | null>>();
  private loadingTrackId: number | null = null;
  private pinnedSampleTrackId: number | null = null;
  private adlibCursor = 0;
  private voxCursor = 0;
  private beatCursor = 0;
  private mashCursor = 0;

  constructor(private engine: Engine, private decks: Record<DeckId, Deck>) {
    const ctx = engine.ctx;
    this.fxBus = new GainNode(ctx, { gain: 0.78 });
    this.delay = new DelayNode(ctx, { maxDelayTime: 2.0, delayTime: 0.375 });
    this.delayFb = new GainNode(ctx, { gain: 0.36 });
    this.delayWet = new GainNode(ctx, { gain: 0.28 });
    const delayHp = new BiquadFilterNode(ctx, { type: "highpass", frequency: 320 });

    this.fxBus.connect(engine.master);
    this.fxBus.connect(this.delay);
    this.delay.connect(delayHp).connect(this.delayFb).connect(this.delay);
    delayHp.connect(this.delayWet).connect(engine.master);
  }

  get state(): SoundboardState {
    return this.store.get();
  }

  setAuto(on: boolean): void {
    this.store.set({ autoEnabled: on });
  }

  setSamplerMode(mode: SamplerMode): void {
    this.store.set({ samplerMode: mode });
  }

  async syncLearning(): Promise<void> {
    const res = await api.samplerStatus().catch(() => null);
    if (!res) return;
    this.applyLearned(res.sampler, res.bank);
  }

  async preloadSongSample(trackId: number): Promise<{ track: TrackDetail; buffer: AudioBuffer } | null> {
    if (this.decks.A.buffer && this.decks.A.track?.id === trackId) {
      return { track: this.decks.A.track, buffer: this.decks.A.buffer };
    }
    if (this.decks.B.buffer && this.decks.B.track?.id === trackId) {
      return { track: this.decks.B.track, buffer: this.decks.B.buffer };
    }
    const existing = this.songBufferCache.get(trackId);
    if (existing) {
      this.songBufferCache.delete(trackId);
      this.songBufferCache.set(trackId, existing);
      return existing;
    }
    const inflight = this.loadingPromises.get(trackId);
    if (inflight) return inflight;

    this.loadingTrackId = trackId;
    const p = (async (): Promise<{ track: TrackDetail; buffer: AudioBuffer } | null> => {
      try {
        const [track, res] = await Promise.all([api.track(trackId), fetch(api.audioUrl(trackId))]);
        if (!res.ok) return null;
        const arr = await res.arrayBuffer();
        const buffer = await this.engine.ctx.decodeAudioData(arr);
        while (this.songBufferCache.size >= 6) {
          const oldestKey = this.songBufferCache.keys().next().value;
          if (oldestKey === undefined) break;
          this.songBufferCache.delete(oldestKey);
        }
        const entry = { track, buffer };
        this.songBufferCache.set(trackId, entry);
        return entry;
      } catch {
        return null;
      } finally {
        this.loadingPromises.delete(trackId);
        if (this.loadingTrackId === trackId) this.loadingTrackId = null;
      }
    })();

    this.loadingPromises.set(trackId, p);
    return p;
  }

  applyLearned(sampler?: Record<string, { bonus: number }>, bank?: SamplerBankItem[] | number): void {
    const patch: Partial<SoundboardState> = {};
    if (sampler) {
      const weights: Record<string, number> = {};
      for (const [k, v] of Object.entries(sampler)) {
        weights[k] = v.bonus;
      }
      patch.learnedWeights = weights;
    }
    if (Array.isArray(bank)) {
      patch.bank = bank;
      patch.bankCount = bank.length;
      if (bank.length > 0 && bank[0].track_id) {
        void this.preloadSongSample(bank[0].track_id);
      }
    } else if (typeof bank === "number") {
      patch.bankCount = bank;
    }
    if (Object.keys(patch).length > 0) {
      this.store.set(patch);
    }
  }

  async rateLast(value: 1 | -1): Promise<void> {
    const last = this.state.lastTriggered;
    if (!last || last.rated === value) return;
    const mode = last.mode === "auto" ? this.resolveMode(last.id) : last.mode;
    const note = `${last.source} (${last.reason})`;
    try {
      const r1 = await api.samplerFeedback(value, last.id, note);
      const r2 = await api.samplerFeedback(value, `mode:${mode}`, note);
      this.applyLearned(r2.sampler ?? r1.sampler);
      const cur = this.store.get().lastTriggered;
      if (cur && cur.at === last.at && cur.id === last.id) {
        this.store.set({ lastTriggered: { ...cur, rated: value } });
      }
    } catch {
      // Keep UI smooth if backend feedback logging fails momentarily
    }
  }

  resolveMode(pad: SoundPadId, moment?: "pre_mix" | "peak_phrase" | "drop_hit"): Exclude<SamplerMode, "auto"> {
    if (this.state.samplerMode !== "auto") return this.state.samplerMode;
    const w = this.state.learnedWeights;
    const mw = (m: Exclude<SamplerMode, "auto">) => w[`mode:${m}`] ?? 0;

    if (moment === "pre_mix") {
      const alt: Exclude<SamplerMode, "auto"> = mw("chop") >= mw("loop") ? "chop" : "loop";
      return mw(alt) - mw("stutter") > 0.15 ? alt : "stutter";
    }

    if (moment === "peak_phrase") {
      const base: Exclude<SamplerMode, "auto"> =
        pad === "beat_chunk" || pad === "song_adlib"
          ? "chop"
          : pad === "live_mashup" || pad === "vocal_chunk"
            ? "loop"
            : "shot";
      if (base === "shot") return "shot";
      let best: Exclude<SamplerMode, "auto"> = base;
      for (const candidate of ["shot", "loop", "stutter", "chop"] as const) {
        if (mw(candidate) - mw(best) > 0.2) best = candidate;
      }
      return best;
    }

    const base: Exclude<SamplerMode, "auto"> =
      pad === "vocal_chunk" || pad === "song_adlib"
        ? "stutter"
        : pad === "beat_chunk"
          ? "chop"
          : pad === "live_mashup"
            ? "loop"
            : "shot";
    if (base === "shot") return "shot";
    let best: Exclude<SamplerMode, "auto"> = base;
    for (const candidate of ["shot", "loop", "stutter", "chop"] as const) {
      if (mw(candidate) - mw(best) > 0.22) best = candidate;
    }
    return best;
  }

  private deckAsSource(d: Deck | null): { track: TrackDetail; buffer: AudioBuffer; beatPeriod: number; rate: number } | null {
    if (!d?.buffer || !d.track) return null;
    return {
      track: d.track,
      buffer: d.buffer,
      beatPeriod: d.beatPeriod > 0 ? d.beatPeriod : d.track.beat_period || 0.5,
      rate: d.rate || 1,
    };
  }

  private cachedAsSource(entry: { track: TrackDetail; buffer: AudioBuffer }): {
    track: TrackDetail;
    buffer: AudioBuffer;
    beatPeriod: number;
    rate: number;
  } {
    return {
      track: entry.track,
      buffer: entry.buffer,
      beatPeriod: entry.track.beat_period > 0 ? entry.track.beat_period : entry.track.bpm > 0 ? 60 / entry.track.bpm : 0.5,
      rate: 1,
    };
  }

  private resolveSampleSource(live: Deck | null): {
    track: TrackDetail;
    buffer: AudioBuffer;
    beatPeriod: number;
    rate: number;
  } | null {
    if (this.pinnedSampleTrackId !== null) {
      const pinnedId = this.pinnedSampleTrackId;
      if (this.decks.A.track?.id === pinnedId && this.decks.A.buffer) return this.deckAsSource(this.decks.A);
      if (this.decks.B.track?.id === pinnedId && this.decks.B.buffer) return this.deckAsSource(this.decks.B);
      const cachedPinned = this.songBufferCache.get(pinnedId);
      if (cachedPinned) return this.cachedAsSource(cachedPinned);
    }

    const oppDeck = live
      ? live.id === "A" ? this.decks.B : this.decks.A
      : this.decks.B.buffer && this.decks.B.track ? this.decks.B : this.decks.A;
    const oppSrc = this.deckAsSource(oppDeck);
    if (oppSrc && (!live || oppDeck !== live)) return oppSrc;

    const capId = this.state.capturedSample?.trackId;
    if (capId !== undefined) {
      const cachedCap = this.songBufferCache.get(capId);
      if (cachedCap) return this.cachedAsSource(cachedCap);
    }

    if (this.songBufferCache.size > 0) {
      const entries = [...this.songBufferCache.values()];
      const alt = live?.track ? entries.find((e) => e.track.id !== live.track!.id) : entries[0];
      return this.cachedAsSource(alt ?? entries[0]);
    }

    return this.deckAsSource(live);
  }

  private playSynthFallbackForPad(pad: SoundPadId, at: number): void {
    const live = this.liveDeck();
    const beat = live?.beatPeriod ? live.beatPeriod / live.rate : 0.5;
    if (pad === "beat_chunk") this.playLogDrum(at, beat);
    else if (pad === "live_mashup") this.playDubSiren(at, beat);
    else this.playWhistle(at, beat);
  }

  private async sampleSongForPad(pad: SoundPadId, source: "user" | "jev", fallbackAt: number): Promise<void> {
    const live = this.liveDeck();
    const pick = await api.samplerPick({
      current_id: live?.track?.id ?? null,
      mode: this.state.samplerMode,
    }).catch(() => null);
    const loaded = pick ? await this.preloadSongSample(pick.track_id) : null;
    if (!loaded || !pick) {
      this.playSynthFallbackForPad(pad, fallbackAt);
      return;
    }
    const mode: Exclude<SamplerMode, "auto"> =
      this.state.samplerMode === "auto"
        ? pick.best_mode === "auto" ? "chop" : pick.best_mode
        : this.state.samplerMode;
    this.store.set({
      capturedSample: {
        trackId: loaded.track.id,
        trackTitle: loaded.track.title || pick.title,
        sliceSec: pick.slice_s,
        pad,
        mode,
      },
    });
    this.pinnedSampleTrackId = loaded.track.id;
    try {
      this.trigger(pad, source, `smart song sample from '${loaded.track.title || pick.title}'`, "peak_phrase");
    } finally {
      this.pinnedSampleTrackId = null;
    }
  }

  /** Pick a compatible crate track (or specified trackId), load its audio buffer, and fire a smart song sample of its hook. */
  async sampleSong(trackId?: number, source: "user" | "jev" = "user"): Promise<void> {
    await this.engine.resume();
    const live = this.liveDeck();
    const pick = await api.samplerPick({
      current_id: live?.track?.id ?? null,
      track_id: trackId ?? null,
      mode: this.state.samplerMode,
    }).catch(() => null);
    if (!pick) {
      if (this.resolveSampleSource(live)) this.captureLiveSample(source);
      else this.trigger("log_drum", source, "captured synth sample");
      return;
    }
    const loaded = await this.preloadSongSample(pick.track_id);
    if (!loaded) {
      if (this.resolveSampleSource(live)) this.captureLiveSample(source);
      else this.trigger("log_drum", source, "captured synth sample");
      return;
    }
    const mode: Exclude<SamplerMode, "auto"> =
      this.state.samplerMode === "auto"
        ? pick.best_mode === "auto" ? "chop" : pick.best_mode
        : this.state.samplerMode;
    const validPads: SoundPadId[] = ["vocal_chunk", "beat_chunk", "live_mashup", "song_adlib"];
    const pad: SoundPadId = validPads.includes(pick.best_pad as SoundPadId)
      ? (pick.best_pad as SoundPadId)
      : "vocal_chunk";

    this.store.set({
      capturedSample: {
        trackId: loaded.track.id,
        trackTitle: loaded.track.title || pick.title,
        sliceSec: pick.slice_s,
        pad,
        mode,
      },
    });
    this.pinnedSampleTrackId = loaded.track.id;
    try {
      this.trigger(pad, source, `smart song sample from '${loaded.track.title || pick.title}'`, "peak_phrase");
    } finally {
      this.pinnedSampleTrackId = null;
    }
  }

  /** Capture a live hook from the incoming deck, cached crate sample, or live deck away from the playhead. */
  captureLiveSample(source: "user" | "jev" = "user"): void {
    const live = this.liveDeck();
    const src = this.resolveSampleSource(live);
    if (!src) {
      if (this.loadingTrackId === null) {
        void this.sampleSong(undefined, source);
      } else {
        this.trigger("log_drum", source, "captured synth sample");
      }
      return;
    }

    const track = src.track;
    const downbeats = track.downbeats?.length ? track.downbeats : [track.first_downbeat || 0];
    const energies = track.energy_bars ?? [];
    const vocals = track.vocal_bars ?? [];
    const avoidPos = live?.playing && live.track?.id === track.id ? live.position() : null;

    const chosenBar = this.pickRankedBar(
      downbeats,
      (i) => {
        const e = energies[i] ?? 0.5;
        const v = vocals[i] ?? 0.3;
        return Math.max(v * 1.25 + e * 0.35, e * 1.15);
      },
      2,
      1,
      avoidPos,
      4.0,
      4,
      this.adlibCursor + this.voxCursor,
    );

    const sliceSec = Math.round((downbeats[chosenBar] ?? track.first_downbeat ?? 0) * 10) / 10;
    const vAtBar = vocals[chosenBar] ?? 0.3;
    const pad: SoundPadId = vAtBar >= 0.6 ? "song_adlib" : vAtBar >= 0.42 ? "vocal_chunk" : "beat_chunk";
    const mode = this.resolveMode(pad, "peak_phrase");

    this.store.set({
      capturedSample: {
        trackId: track.id,
        trackTitle: track.title || "Track",
        sliceSec,
        pad,
        mode,
      },
    });
    this.pinnedSampleTrackId = track.id;
    try {
      this.trigger(pad, source, "captured live sample", "peak_phrase");
    } finally {
      this.pinnedSampleTrackId = null;
    }
  }

  private liveDeck(): Deck | null {
    if (this.decks.A.playing && !this.decks.B.playing) return this.decks.A;
    if (this.decks.B.playing && !this.decks.A.playing) return this.decks.B;
    return this.decks.A.playing ? this.decks.A : this.decks.B.playing ? this.decks.B : null;
  }

  private otherDeck(live: Deck | null): Deck | null {
    if (!live) return this.decks.B.track ? this.decks.B : this.decks.A.track ? this.decks.A : null;
    const other = live.id === "A" ? this.decks.B : this.decks.A;
    return other.buffer && other.track ? other : live.buffer && live.track ? live : null;
  }

  /** Trigger any soundboard pad or smart chunk (quantized to the beat grid when a deck is playing). */
  trigger(
    id: SoundPadId,
    source: "user" | "jev" = "user",
    reason?: string,
    moment?: "pre_mix" | "peak_phrase" | "drop_hit",
  ): void {
    void this.engine.resume();
    const meta = SOUND_PADS.find((p) => p.id === id) ?? SOUND_PADS[0];
    const mode = this.resolveMode(id, moment);
    const live = this.liveDeck();
    const beat = live?.beatPeriod ? live.beatPeriod / live.rate : 0.5;
    this.delay.delayTime.setTargetAtTime(Math.min(1.5, beat * 0.75), this.engine.now, 0.02);

    // Quantize to the next 1/2 beat if triggered by NQ DJ, or immediate/tight-grid for user
    let at = this.engine.now + 0.015;
    if (live?.playing && live.track) {
      const pos = live.position();
      const sub = live.beatPeriod * (source === "jev" ? 1 : 0.25);
      const nextGrid = live.track.first_beat + Math.ceil((pos - live.track.first_beat) / sub) * sub;
      const gridTime = live.timeAt(nextGrid);
      if (gridTime > this.engine.now && gridTime - this.engine.now < 0.45) {
        at = gridTime;
      }
    }

    let sliceMeta: { trackId: number; sliceSec: number } | null = null;
    switch (id) {
      case "air_horn":
        this.playAirHorn(at, beat);
        break;
      case "dub_siren":
        this.playDubSiren(at, beat);
        break;
      case "log_drum":
        this.playLogDrum(at, beat);
        break;
      case "whistle":
        this.playWhistle(at, beat);
        break;
      case "laser":
        this.playLaser(at, beat);
        break;
      case "sub_drop":
        this.playSubDrop(at, beat);
        break;
      case "vocal_chunk":
        sliceMeta = this.playSmartChunk(at, "vocal", mode, source);
        break;
      case "beat_chunk":
        sliceMeta = this.playSmartChunk(at, "beat", mode, source);
        break;
      case "live_mashup":
        sliceMeta = this.playLiveMashup(at, mode, source);
        break;
      case "song_adlib":
        sliceMeta = this.playSongAdlib(at, mode, source);
        break;
    }

    const logReason = reason ?? (source === "user" ? "manual soundboard hit" : "auto phrase hype");
    this.store.set({
      activePad: id,
      lastTriggered: {
        id,
        label: meta.label,
        at: Date.now(),
        source,
        reason: logReason,
        mode,
        rated: null,
      },
    });
    if (this.clearTimer) window.clearTimeout(this.clearTimer);
    this.clearTimer = window.setTimeout(() => {
      if (this.store.get().activePad === id) this.store.set({ activePad: null });
    }, 950);

    void api.soundboardLog(
      id,
      meta.label,
      source,
      logReason,
      mode,
      sliceMeta?.trackId ?? null,
      sliceMeta?.sliceSec ?? null,
    ).catch(() => undefined);
  }

  private pickWeightedPad(
    candidates: { id: SoundPadId; reason: string; baseWeight?: number }[],
  ): { id: SoundPadId; reason: string } | null {
    const weights = this.state.learnedWeights;
    const eligible = candidates.filter((c) => (weights[c.id] ?? 0) >= -0.25);
    if (eligible.length === 0) return null;
    const rotCursor = this.adlibCursor + this.voxCursor + this.beatCursor;
    const scored = eligible.map((c, idx) => {
      const bonus = weights[c.id] ?? 0;
      const base = c.baseWeight ?? 1.0;
      const rot = idx === rotCursor % eligible.length ? 0.08 : 0;
      return { ...c, score: Math.max(0.05, base + bonus * 1.4 + rot + Math.random() * 0.25) };
    });
    scored.sort((a, b) => b.score - a.score);
    return { id: scored[0].id, reason: scored[0].reason };
  }

  /**
   * Called by AutoDJ on phrase boundaries / pre-mix windows so NQ DJ performs smart live mashups
   * and soundboard hype without overwhelming the track.
   */
  maybeAutoTrigger(opts: {
    barsToMix: number | null;
    phase: string;
    flair: string;
    style?: string | null;
    moment: "pre_mix" | "drop_hit" | "peak_phrase";
  }): void {
    const effFlair = opts.flair === "auto"
      ? (opts.phase === "warm-up" || opts.phase === "cool-down" ? "smooth" : opts.phase === "peak" ? "turnt" : "creative")
      : opts.flair;
    if (!this.state.autoEnabled || effFlair === "smooth") return;
    const now = Date.now();
    const minCooldownMs = effFlair === "turnt" ? 16_000 : 26_000;
    if (now - this.lastAutoAt < minCooldownMs) return;

    const live = this.liveDeck();
    const other = this.otherDeck(live);
    const genre = `${live?.track?.genre ?? ""} ${other?.track?.genre ?? ""}`.toLowerCase();
    const isPiano = /amapiano|piano|afro|3-step|house|gqom/i.test(genre);

    const candidates: { id: SoundPadId; reason: string; baseWeight?: number }[] = [];

    if (opts.moment === "pre_mix") {
      // 4 bars before the transition: tease a smart ad-lib, vocal/beat chunk, or 4-bar mashup from the incoming track
      if (other && other !== live && other.buffer) {
        const title = other.track?.title ?? "next track";
        const hasVocals = (other.track?.vocal_bars ?? []).some((v) => v > 0.55);
        if (hasVocals) {
          candidates.push(
            { id: "live_mashup", reason: `smart 4-bar acapella mashup from incoming '${title}' (4 bars to mix)`, baseWeight: effFlair === "turnt" ? 1.25 : 0.95 },
            { id: "song_adlib", reason: `smart vocal ad-lib tease from '${title}' (4 bars to mix)`, baseWeight: 1.05 },
            { id: "vocal_chunk", reason: `smart chunk tease from incoming '${title}' (4 bars to mix)`, baseWeight: 1.0 },
            { id: "beat_chunk", reason: `smart beat tease from incoming '${title}' (4 bars to mix)`, baseWeight: 0.85 },
          );
        } else {
          candidates.push(
            { id: "beat_chunk", reason: `smart beat chunk tease from incoming '${title}' (4 bars to mix)`, baseWeight: 1.15 },
            { id: isPiano ? "log_drum" : "dub_siren", reason: isPiano ? "amapiano log drum roll-in before transition" : "dub siren build before transition", baseWeight: 0.9 },
          );
        }
      } else if (isPiano) {
        candidates.push(
          { id: "log_drum", reason: "amapiano log drum roll-in before transition", baseWeight: 1.1 },
          { id: "whistle", reason: "whistle build before transition", baseWeight: 0.85 },
        );
      } else {
        candidates.push(
          { id: "dub_siren", reason: "dub siren build before transition", baseWeight: 1.1 },
          { id: "laser", reason: "laser riser before transition", baseWeight: 0.85 },
        );
      }
    } else if (opts.moment === "drop_hit") {
      // Right as a high-energy transition lands on the drop
      if (opts.style === "siren_spin" || opts.style === "rewind") {
        candidates.push(
          { id: "air_horn", reason: `club air horn on ${opts.style.replace("_", " ")} drop`, baseWeight: 1.2 },
          { id: "sub_drop", reason: "808 sub impact on spin drop", baseWeight: 0.9 },
        );
      } else if (opts.style === "log_drum_swap") {
        candidates.push(
          { id: "whistle", reason: "festival whistle on log drum swap drop", baseWeight: 1.2 },
          { id: "log_drum", reason: "amapiano log drum drop impact", baseWeight: 1.0 },
        );
      } else if (opts.phase === "peak") {
        candidates.push(
          { id: isPiano ? "whistle" : "air_horn", reason: `peak-hour drop hype (${opts.phase})`, baseWeight: 1.15 },
          { id: "sub_drop", reason: `peak sub drop (${opts.phase})`, baseWeight: 0.95 },
        );
      } else {
        candidates.push(
          { id: "sub_drop", reason: "808 sub impact on the drop", baseWeight: 1.15 },
          { id: isPiano ? "log_drum" : "laser", reason: "groove drop accent", baseWeight: 0.9 },
        );
      }
    } else {
      // Mid-track peak phrase: fire a center-isolated ad-lib or vocal chunk from the active crate
      if (other && other.buffer) {
        const title = other.track?.title ?? "active track";
        candidates.push(
          { id: "song_adlib", reason: `smart song ad-lib overlay from '${title}'`, baseWeight: 1.1 },
          { id: "vocal_chunk", reason: `live vocal mashup chunk from '${title}'`, baseWeight: 1.05 },
          { id: "beat_chunk", reason: `live beat chop overlay from '${title}'`, baseWeight: 0.9 },
          { id: isPiano ? "log_drum" : "laser", reason: "phrase boundary energy accent", baseWeight: 0.8 },
        );
      } else {
        candidates.push(
          { id: isPiano ? "log_drum" : "laser", reason: "phrase boundary energy accent", baseWeight: 1.1 },
          { id: "whistle", reason: "phrase boundary whistle accent", baseWeight: 0.9 },
        );
      }
    }

    const pick = this.pickWeightedPad(candidates);
    if (!pick) return;

    this.lastAutoAt = now;
    this.trigger(pick.id, "jev", pick.reason, opts.moment);
  }

  // ---------------------------------------------------------------- Synth FX

  /** Classic "Prrr-papa-pa!" triple club air horn with detuned sawtooth harmonics. */
  private playAirHorn(at: number, beat: number): void {
    const step = Math.min(0.14, Math.max(0.09, beat * 0.24));
    const bursts: [number, number][] = [
      [0, step * 0.82],
      [step, step * 0.82],
      [step * 2, step * 3.8],
    ];
    const freqs = [480, 605, 720, 960]; // horn chord cluster

    for (const [offset, dur] of bursts) {
      const t0 = at + offset;
      const g = new GainNode(this.engine.ctx, { gain: 0 });
      const bp = new BiquadFilterNode(this.engine.ctx, { type: "bandpass", frequency: 1350, Q: 1.4 });
      bp.connect(g).connect(this.fxBus);

      g.gain.setValueAtTime(0, t0);
      g.gain.linearRampToValueAtTime(0.32, t0 + 0.012);
      g.gain.setValueAtTime(0.32, t0 + dur * 0.78);
      g.gain.exponentialRampToValueAtTime(0.001, t0 + dur);

      for (const f of freqs) {
        const osc = new OscillatorNode(this.engine.ctx, { type: "sawtooth", frequency: f * 0.94 });
        osc.frequency.setValueAtTime(f * 0.94, t0);
        osc.frequency.exponentialRampToValueAtTime(f, t0 + 0.028);
        osc.connect(bp);
        osc.start(t0);
        osc.stop(t0 + dur + 0.02);
        osc.onended = () => osc.disconnect();
      }
    }
  }

  /** Jamaica / Mzansi sound-system LFO dub siren. */
  private playDubSiren(at: number, beat: number): void {
    const ctx = this.engine.ctx;
    const dur = Math.min(2.2, Math.max(1.2, beat * 3));
    const carrier = new OscillatorNode(ctx, { type: "square", frequency: 660 });
    const lfo = new OscillatorNode(ctx, { type: "triangle", frequency: 4.5 / Math.max(0.35, beat) });
    const lfoGain = new GainNode(ctx, { gain: 240 });
    const bp = new BiquadFilterNode(ctx, { type: "bandpass", frequency: 1100, Q: 2.2 });
    const env = new GainNode(ctx, { gain: 0 });

    lfo.connect(lfoGain).connect(carrier.frequency);
    carrier.connect(bp).connect(env).connect(this.fxBus);

    env.gain.setValueAtTime(0, at);
    env.gain.linearRampToValueAtTime(0.26, at + 0.03);
    env.gain.setValueAtTime(0.26, at + dur * 0.75);
    env.gain.exponentialRampToValueAtTime(0.001, at + dur);

    lfo.start(at);
    carrier.start(at);
    lfo.stop(at + dur + 0.02);
    carrier.stop(at + dur + 0.02);
    carrier.onended = () => {
      lfo.disconnect();
      carrier.disconnect();
      env.disconnect();
    };
  }

  /** Signature SA Amapiano log drum syncopated pattern (woody FM knock + sub body). */
  private playLogDrum(at: number, beat: number): void {
    const ctx = this.engine.ctx;
    // Syncopated 1-bar Amapiano log drum fill (in beats)
    const pattern: [number, number, number][] = [
      [0, 110, 0.42],
      [0.75, 110, 0.38],
      [1.5, 130.8, 0.44],
      [2.0, 98.0, 0.46],
      [2.75, 82.4, 0.50],
    ];
    for (const [bOff, pitch, vel] of pattern) {
      const t0 = at + bOff * beat;
      const dur = Math.min(0.38, beat * 0.68);
      const sub = new OscillatorNode(ctx, { type: "sine", frequency: pitch * 2.6 });
      const wood = new OscillatorNode(ctx, { type: "triangle", frequency: pitch * 4.2 });
      const woodGain = new GainNode(ctx, { gain: 0 });
      const env = new GainNode(ctx, { gain: 0 });

      // Pitch drop gives that signature woody Amapiano log-drum knock
      sub.frequency.setValueAtTime(pitch * 2.6, t0);
      sub.frequency.exponentialRampToValueAtTime(pitch, t0 + 0.042);
      sub.frequency.exponentialRampToValueAtTime(pitch * 0.72, t0 + dur);

      wood.frequency.setValueAtTime(pitch * 4.2, t0);
      wood.frequency.exponentialRampToValueAtTime(pitch * 1.5, t0 + 0.035);

      woodGain.gain.setValueAtTime(vel * 0.55, t0);
      woodGain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.06);

      env.gain.setValueAtTime(0, t0);
      env.gain.linearRampToValueAtTime(vel, t0 + 0.006);
      env.gain.exponentialRampToValueAtTime(0.001, t0 + dur);

      sub.connect(env);
      wood.connect(woodGain).connect(env);
      env.connect(this.engine.master); // direct to master for clean sub punch

      sub.start(t0);
      wood.start(t0);
      sub.stop(t0 + dur + 0.02);
      wood.stop(t0 + dur + 0.02);
      sub.onended = () => {
        sub.disconnect();
        wood.disconnect();
        env.disconnect();
      };
    }
  }

  /** SA Kasi / Amapiano whistle trill (high sine + rapid FM pea trill). */
  private playWhistle(at: number, beat: number): void {
    const ctx = this.engine.ctx;
    const dur = Math.min(1.1, Math.max(0.65, beat * 1.5));
    const osc = new OscillatorNode(ctx, { type: "sine", frequency: 2750 });
    const trill = new OscillatorNode(ctx, { type: "sine", frequency: 28 });
    const trillGain = new GainNode(ctx, { gain: 95 });
    const env = new GainNode(ctx, { gain: 0 });

    osc.frequency.setValueAtTime(2600, at);
    osc.frequency.linearRampToValueAtTime(2920, at + dur * 0.25);
    osc.frequency.setValueAtTime(2860, at + dur * 0.8);
    osc.frequency.linearRampToValueAtTime(2400, at + dur);

    trill.connect(trillGain).connect(osc.frequency);
    osc.connect(env).connect(this.fxBus);

    env.gain.setValueAtTime(0, at);
    env.gain.linearRampToValueAtTime(0.22, at + 0.025);
    env.gain.setValueAtTime(0.22, at + dur * 0.8);
    env.gain.exponentialRampToValueAtTime(0.001, at + dur);

    trill.start(at);
    osc.start(at);
    trill.stop(at + dur + 0.02);
    osc.stop(at + dur + 0.02);
    osc.onended = () => {
      trill.disconnect();
      osc.disconnect();
      env.disconnect();
    };
  }

  /** Fast downward FM synth laser zap (3 rapid stabs). */
  private playLaser(at: number, beat: number): void {
    const ctx = this.engine.ctx;
    const step = beat * 0.25;
    for (let i = 0; i < 3; i++) {
      const t0 = at + i * step;
      const dur = Math.min(0.24, step * 0.9);
      const osc = new OscillatorNode(ctx, { type: "sawtooth", frequency: 3400 });
      const lp = new BiquadFilterNode(ctx, { type: "lowpass", frequency: 4500, Q: 4.0 });
      const env = new GainNode(ctx, { gain: 0 });

      osc.frequency.setValueAtTime(3400 - i * 300, t0);
      osc.frequency.exponentialRampToValueAtTime(110, t0 + dur);

      env.gain.setValueAtTime(0, t0);
      env.gain.linearRampToValueAtTime(0.26, t0 + 0.005);
      env.gain.exponentialRampToValueAtTime(0.001, t0 + dur);

      osc.connect(lp).connect(env).connect(this.fxBus);
      osc.start(t0);
      osc.stop(t0 + dur + 0.02);
      osc.onended = () => {
        osc.disconnect();
        env.disconnect();
      };
    }
  }

  /** Deep 808 sub-bass impact drop. */
  private playSubDrop(at: number, beat: number): void {
    const ctx = this.engine.ctx;
    const dur = Math.min(1.8, Math.max(1.0, beat * 2.5));
    const osc = new OscillatorNode(ctx, { type: "sine", frequency: 120 });
    const env = new GainNode(ctx, { gain: 0 });

    osc.frequency.setValueAtTime(125, at);
    osc.frequency.exponentialRampToValueAtTime(32, at + dur);

    env.gain.setValueAtTime(0, at);
    env.gain.linearRampToValueAtTime(0.55, at + 0.015);
    env.gain.exponentialRampToValueAtTime(0.001, at + dur);

    osc.connect(env).connect(this.engine.master);
    osc.start(at);
    osc.stop(at + dur + 0.02);
    osc.onended = () => {
      osc.disconnect();
      env.disconnect();
    };
  }

  // ---------------------------------------------------------------- Pro DSP Helpers

  /** Locks playbackRate across [0.5, 1, 2] tempo multipliers so half/double-time tracks sync cleanly. */
  private syncPlaybackRate(live: Deck | null, srcBpm: number): number {
    if (!live || !live.playing || !live.bpm || !srcBpm) return 1;
    let bestRate = live.bpm / srcBpm;
    let bestDist = Math.abs(bestRate - 1);
    for (const mult of [0.5, 1, 2]) {
      const candidate = live.bpm / (srcBpm * mult);
      const dist = Math.abs(candidate - 1);
      if (dist < bestDist) {
        bestDist = dist;
        bestRate = candidate;
      }
    }
    return Math.min(1.16, Math.max(0.84, bestRate));
  }

  /** Circular distance on the Camelot harmonic wheel (0 = exact, 1 = compatible, 2+ = distant). */
  private camelotDistance(keyA?: string | null, keyB?: string | null): number {
    if (!keyA || !keyB) return 1;
    const mA = /^(\d{1,2})([AB])$/i.exec(keyA.trim());
    const mB = /^(\d{1,2})([AB])$/i.exec(keyB.trim());
    if (!mA || !mB) return 1;
    const numA = parseInt(mA[1], 10);
    const numB = parseInt(mB[1], 10);
    const letA = mA[2].toUpperCase();
    const letB = mB[2].toUpperCase();
    if (numA === numB && letA === letB) return 0;
    if (numA === numB && letA !== letB) return 1;
    const diff = Math.abs(numA - numB);
    const wheelDist = Math.min(diff, 12 - diff);
    return letA === letB ? wheelDist : wheelDist + 1;
  }

  /**
   * Extracts a normalized, de-clicked stereo AudioBuffer slice:
   * - "mid_vocal": Mid/Side center vocal extraction with subtle stereo body & target RMS 0.22
   * - "transient_beat": Stereo punch with transient attack emphasis & target RMS 0.24
   */
  private extractProcessedSlice(
    buffer: AudioBuffer,
    startSec: number,
    durSec: number,
    mode: "mid_vocal" | "transient_beat",
  ): AudioBuffer {
    const sr = buffer.sampleRate;
    const clampedStart = Math.max(0, Math.min(Math.max(0, buffer.duration - 0.12), startSec));
    const s0 = Math.floor(clampedStart * sr);
    const len = Math.max(256, Math.min(buffer.length - s0, Math.floor(durSec * sr)));
    const out = this.engine.ctx.createBuffer(2, len, sr);
    const outL = out.getChannelData(0);
    const outR = out.getChannelData(1);
    const inL = buffer.getChannelData(0);
    const inR = buffer.numberOfChannels > 1 ? buffer.getChannelData(1) : inL;
    const isStereo = buffer.numberOfChannels > 1;

    let sqSum = 0;
    let slowEnv = 0.02;
    for (let i = 0; i < len; i++) {
      const ls = inL[s0 + i];
      const rs = inR[s0 + i];
      let lOut: number;
      let rOut: number;

      if (mode === "mid_vocal") {
        const mid = 0.5 * (ls + rs);
        const side = isStereo ? 0.5 * (ls - rs) : 0;
        const iso = mid - 0.38 * side;
        lOut = iso + 0.12 * side;
        rOut = iso - 0.12 * side;
      } else {
        const mid = 0.5 * (ls + rs);
        const absMid = Math.abs(mid);
        slowEnv = 0.992 * slowEnv + 0.008 * absMid;
        const tBoost = absMid > slowEnv * 1.35 ? 1.18 : 1.0;
        lOut = ls * tBoost;
        rOut = rs * tBoost;
      }

      outL[i] = lOut;
      outR[i] = rOut;
      sqSum += lOut * lOut + rOut * rOut;
    }

    const rms = Math.sqrt(sqSum / Math.max(1, len * 2));
    const targetRms = mode === "mid_vocal" ? 0.22 : 0.24;
    const maxGain = mode === "mid_vocal" ? 2.2 : 2.0;
    const normGain = rms > 1e-4 ? Math.min(maxGain, Math.max(0.65, targetRms / rms)) : 1.0;

    const fadeSec = mode === "mid_vocal" ? 0.006 : 0.004;
    const fadeSamples = Math.min(Math.floor(len / 4), Math.max(8, Math.floor(sr * fadeSec)));

    for (let i = 0; i < len; i++) {
      let envFade = 1;
      if (i < fadeSamples) {
        envFade = 0.5 * (1 - Math.cos((Math.PI * i) / fadeSamples));
      } else if (i >= len - fadeSamples) {
        const rem = len - 1 - i;
        envFade = 0.5 * (1 - Math.cos((Math.PI * rem) / fadeSamples));
      }
      outL[i] = Math.tanh(outL[i] * normGain * 1.15) * envFade;
      outR[i] = Math.tanh(outR[i] * normGain * 1.15) * envFade;
    }

    return out;
  }

  /** Carves a temporary EQ pocket relative to the deck's real knob baseline and restores smoothly. */
  private schedulePocketDuck(
    param: AudioParam,
    baseDb: number,
    at: number,
    durCtx: number,
    dipDb: number,
    rampIn = 0.04,
    rampOut = 0.14,
  ): void {
    param.cancelScheduledValues(at);
    param.setValueAtTime(baseDb, at);
    param.linearRampToValueAtTime(baseDb + dipDb, at + rampIn);
    param.setValueAtTime(baseDb + dipDb, Math.max(at + rampIn + 0.02, at + durCtx - rampOut));
    param.linearRampToValueAtTime(baseDb, at + durCtx + 0.06);
  }

  /** Picks one of the top-N scored bars while avoiding the live playhead if self-slicing. */
  private pickRankedBar(
    downbeats: number[],
    scoreFn: (barIdx: number) => number,
    maxEndOffset: number,
    step: number,
    avoidPosSec: number | null,
    avoidMarginSec: number,
    topN: number,
    cursor: number,
  ): number {
    const scored: { idx: number; score: number }[] = [];
    const safeLimit = Math.min(downbeats.length - maxEndOffset, 120);
    for (let i = 4; i < safeLimit; i += step) {
      const tStart = downbeats[i] ?? 0;
      if (avoidPosSec !== null && Math.abs(tStart - avoidPosSec) < avoidMarginSec) continue;
      scored.push({ idx: i, score: scoreFn(i) });
    }
    if (scored.length === 0) {
      for (let i = 4; i < safeLimit; i += step) {
        scored.push({ idx: i, score: scoreFn(i) });
      }
    }
    scored.sort((a, b) => b.score - a.score);
    const pool = scored.slice(0, Math.min(topN, scored.length));
    if (pool.length === 0) return Math.min(16, Math.max(0, Math.floor(downbeats.length / 3)));
    return pool[cursor % pool.length].idx;
  }

  // ---------------------------------------------------------------- Smart Chunk / Live Mashup

  /**
   * Smart Vocal Hook (Pad 7) & Beat Mash / Log-Drum Roll (Pad 8):
   * Rotates through top-ranked hooks away from the live playhead, locks half/double-time BPM,
   * isolates Mid/Side center vocals or transient-punched drums, ducks competing live EQ bands,
   * and cycles 3 musical chop patterns per pad.
   */
  private playSmartChunk(
    at: number,
    kind: "vocal" | "beat",
    samplerMode: Exclude<SamplerMode, "auto"> = "chop",
    source: "user" | "jev" = "user",
  ): { trackId: number; sliceSec: number } | null {
    const live = this.liveDeck();
    const src = this.resolveSampleSource(live);
    const padId: SoundPadId = kind === "vocal" ? "vocal_chunk" : "beat_chunk";
    if (!src) {
      if (this.loadingTrackId === null) {
        void this.sampleSongForPad(padId, source, at);
      } else {
        this.playSynthFallbackForPad(padId, at);
      }
      return null;
    }

    const ctx = this.engine.ctx;
    const { track, buffer, beatPeriod, rate: srcRate } = src;
    const downbeats = track.downbeats?.length ? track.downbeats : [track.first_downbeat || 0];
    const energies = track.energy_bars ?? [];
    const vocals = track.vocal_bars ?? [];
    const avoidPos = live?.playing && live.track?.id === track.id ? live.position() : null;

    const cursorIdx = kind === "vocal" ? this.voxCursor++ : this.beatCursor++;
    const chosenBar = this.pickRankedBar(
      downbeats,
      (i) => {
        const e = energies[i] ?? 0.5;
        const v = vocals[i] ?? 0.3;
        return kind === "vocal" ? v * 1.3 + e * 0.4 : e * (1.15 - v * 0.65);
      },
      2,
      1,
      avoidPos,
      4.0,
      4,
      cursorIdx,
    );

    const sliceStart = downbeats[chosenBar] ?? track.first_downbeat ?? 0;
    const srcBeat = beatPeriod > 0 ? beatPeriod : 0.5;
    const barDur = 4 * srcBeat;
    const rate = live && live.playing && live.track
      ? this.syncPlaybackRate(live, track.bpm || 120)
      : srcRate;
    const liveBeat = live && live.playing ? live.beatPeriod / live.rate : srcBeat / rate;

    const sliceBuf = this.extractProcessedSlice(
      buffer,
      sliceStart,
      barDur + 0.14,
      kind === "vocal" ? "mid_vocal" : "transient_beat",
    );

    // [offsetBeats, sliceBeatOff, durBeats, pitchMult]
    const voxRoutines: { name: string; hits: [number, number, number, number][] }[] = [
      {
        name: "STUTTER HOOK",
        hits: [
          [0, 0, 0.48, 1.0],
          [0.5, 0, 0.48, 1.0],
          [1.0, 0, 0.72, 1.0],
          [1.75, 1.0, 0.48, 1.0],
          [2.25, 2.0, 1.25, 1.03],
        ],
      },
      {
        name: "CALL & RESPONSE",
        hits: [
          [0, 0, 0.96, 1.0],
          [1.5, 1.0, 0.48, 1.0],
          [2.0, 2.0, 0.96, 1.0],
          [3.25, 2.5, 0.75, 1.03],
        ],
      },
      {
        name: "TRIPLET HYPE",
        hits: [
          [0, 0, 0.32, 1.0],
          [0.33, 0, 0.32, 1.0],
          [0.67, 0, 0.32, 1.0],
          [1.0, 1.0, 0.96, 1.0],
          [2.0, 2.0, 1.45, 1.03],
        ],
      },
    ];

    const beatRoutines: { name: string; hits: [number, number, number, number][] }[] = [
      {
        name: "SGIJA ROLL",
        hits: [
          [0, 0, 0.48, 1.0],
          [0.5, 0.5, 0.48, 1.0],
          [1.0, 1.0, 0.48, 1.0],
          [1.5, 1.5, 0.48, 1.0],
          [2.0, 2.0, 0.48, 1.0],
          [2.5, 2.5, 0.48, 1.0],
          [3.0, 3.0, 0.23, 1.02],
          [3.25, 3.0, 0.23, 1.04],
          [3.5, 3.0, 0.23, 1.07],
          [3.75, 3.0, 0.23, 1.1],
        ],
      },
      {
        name: "SYNCOPATED CHOP",
        hits: [
          [0, 0, 0.72, 1.0],
          [0.75, 0.5, 0.72, 1.0],
          [1.5, 1.5, 0.48, 1.0],
          [2.0, 2.0, 0.72, 1.0],
          [2.75, 2.5, 0.48, 1.03],
          [3.25, 3.0, 0.23, 1.05],
          [3.5, 3.0, 0.23, 1.08],
          [3.75, 3.5, 0.24, 1.0],
        ],
      },
      {
        name: "BUILD STUTTER",
        hits: [
          [0, 0, 0.95, 1.0],
          [1.0, 1.0, 0.95, 1.0],
          [2.0, 2.0, 0.48, 1.0],
          [2.5, 2.0, 0.48, 1.02],
          [3.0, 3.0, 0.23, 1.04],
          [3.25, 3.0, 0.23, 1.06],
          [3.5, 3.0, 0.12, 1.08],
          [3.625, 3.0, 0.12, 1.1],
          [3.75, 3.0, 0.12, 1.12],
          [3.875, 3.0, 0.12, 1.14],
        ],
      },
    ];

    const shotRoutine: { name: string; hits: [number, number, number, number][] } =
      kind === "vocal"
        ? { name: "VOCAL SHOT", hits: [[0, 0, 1.35, 1.0]] }
        : { name: "PERC SHOT", hits: [[0, 0, 0.95, 1.0]] };

    const loopRoutine: { name: string; hits: [number, number, number, number][] } = {
      name: kind === "vocal" ? "VOCAL LOOP" : "GROOVE LOOP",
      hits: [
        [0, 0, 1.92, 1.0],
        [2.0, 2.0, 1.92, 1.0],
        [4.0, 0, 1.92, 1.0],
        [6.0, 2.0, 1.92, 1.0],
      ],
    };

    let routine: { name: string; hits: [number, number, number, number][] };
    if (samplerMode === "shot") {
      routine = shotRoutine;
    } else if (samplerMode === "loop") {
      routine = loopRoutine;
    } else if (samplerMode === "stutter") {
      const pool = kind === "vocal" ? [voxRoutines[0], voxRoutines[2]] : [beatRoutines[2], beatRoutines[0]];
      routine = pool[cursorIdx % pool.length];
    } else {
      const pool = kind === "vocal" ? [voxRoutines[1], voxRoutines[0]] : [beatRoutines[1], beatRoutines[0]];
      routine = pool[cursorIdx % pool.length];
    }

    const totalCtxDur = Math.max(...routine.hits.map(([bOff, _s, durB]) => (bOff + durB) * liveBeat));

    const nodesToDisconnect: AudioNode[] = [];
    let chainIn: AudioNode;

    if (kind === "vocal") {
      const hp = new BiquadFilterNode(ctx, { type: "highpass", frequency: 260, Q: 0.8 });
      const presence = new BiquadFilterNode(ctx, { type: "peaking", frequency: 1650, Q: 1.2, gain: 3.5 });
      const lp = new BiquadFilterNode(ctx, { type: "lowpass", frequency: 5600, Q: 0.8 });
      const delaySend = new GainNode(ctx, { gain: 0.32 });
      hp.connect(presence).connect(lp);
      lp.connect(this.fxBus);
      lp.connect(delaySend).connect(this.delay);
      chainIn = hp;
      nodesToDisconnect.push(hp, presence, lp, delaySend);

      if (live && live.playing) {
        const baseMidDb = eqToDb(live.store.get().eq.mid);
        this.schedulePocketDuck(live.eqMid.gain, baseMidDb, at, totalCtxDur, -4.0, 0.04, 0.14);
      }
    } else {
      const hp = new BiquadFilterNode(ctx, { type: "highpass", frequency: 90, Q: 0.7 });
      const punch = new BiquadFilterNode(ctx, { type: "peaking", frequency: 125, Q: 1.1, gain: 3.2 });
      const snap = new BiquadFilterNode(ctx, { type: "peaking", frequency: 3400, Q: 1.2, gain: 2.5 });
      hp.connect(punch).connect(snap).connect(this.fxBus);
      chainIn = hp;
      nodesToDisconnect.push(hp, punch, snap);

      if (live && live.playing) {
        const baseLowDb = eqToDb(live.store.get().eq.low);
        this.schedulePocketDuck(live.eqLow.gain, baseLowDb, at, totalCtxDur, -5.0, 0.03, 0.1);
      }
    }

    for (const [idx, [bOff, sliceBeatOff, durBeats, pitchMult]] of routine.hits.entries()) {
      const t0 = at + bOff * liveBeat;
      const durCtx = Math.max(0.06, durBeats * liveBeat);
      const durTrack = Math.max(0.05, durBeats * srcBeat);
      const offsetBuf = Math.max(0, Math.min(Math.max(0, sliceBuf.duration - durTrack - 0.01), sliceBeatOff * srcBeat));

      const src = new AudioBufferSourceNode(ctx, { buffer: sliceBuf, playbackRate: rate * pitchMult });
      const env = new GainNode(ctx, { gain: 0 });
      src.connect(env).connect(chainIn);

      env.gain.setValueAtTime(0, t0);
      env.gain.linearRampToValueAtTime(0.92, t0 + 0.006);
      env.gain.setValueAtTime(0.92, Math.max(t0 + 0.01, t0 + durCtx - 0.016));
      env.gain.linearRampToValueAtTime(0, t0 + durCtx);

      src.start(t0, offsetBuf, Math.min(sliceBuf.duration - offsetBuf, durTrack + 0.02));
      const isLast = idx === routine.hits.length - 1;
      src.onended = () => {
        src.disconnect();
        env.disconnect();
        if (isLast) {
          window.setTimeout(() => {
            for (const n of nodesToDisconnect) n.disconnect();
          }, 1600);
        }
      };
    }

    const sliceSec = Math.round(sliceStart * 10) / 10;
    this.store.set({
      lastAdlib: {
        padLabel: kind === "vocal" ? "VOX" : "BEAT",
        trackTitle: track.title || "Track",
        style: routine.name,
        sliceSec,
        mode: samplerMode,
        trackId: track.id,
      },
    });
    return { trackId: track.id, sliceSec };
  }

  /**
   * 4-Bar Live Acapella + Instrumental Mashup (Pad 9):
   * Ranks and rotates top 4-bar vocal windows, isolates center vocals via Mid/Side DSP,
   * tightens EQ focus for harmonic key distance, carves a -6.5 dB live mid pocket,
   * and swells a dub-delay throw on the final 2 beats so the mashup melts back into the groove.
   */
  private playLiveMashup(
    at: number,
    samplerMode: Exclude<SamplerMode, "auto"> = "loop",
    source: "user" | "jev" = "user",
  ): { trackId: number; sliceSec: number } | null {
    const live = this.liveDeck();
    const src = this.resolveSampleSource(live);
    if (!src) {
      if (this.loadingTrackId === null) {
        void this.sampleSongForPad("live_mashup", source, at);
      } else {
        this.playSynthFallbackForPad("live_mashup", at);
      }
      return null;
    }

    const ctx = this.engine.ctx;
    const { track, buffer, beatPeriod, rate: srcRate } = src;
    const downbeats = track.downbeats?.length ? track.downbeats : [track.first_downbeat || 0];
    const energies = track.energy_bars ?? [];
    const vocals = track.vocal_bars ?? [];
    const avoidPos = live?.playing && live.track?.id === track.id ? live.position() : null;

    const chosenBar = this.pickRankedBar(
      downbeats,
      (i) => {
        const vAvg = ((vocals[i] ?? 0) + (vocals[i + 1] ?? 0) + (vocals[i + 2] ?? 0) + (vocals[i + 3] ?? 0)) / 4;
        const eAvg = ((energies[i] ?? 0) + (energies[i + 1] ?? 0) + (energies[i + 2] ?? 0) + (energies[i + 3] ?? 0)) / 4;
        return vAvg * 1.35 + eAvg * 0.35;
      },
      5,
      4,
      avoidPos,
      8.0,
      3,
      this.mashCursor++,
    );

    const sliceStart = downbeats[chosenBar] ?? track.first_downbeat ?? 0;
    const srcBeat = beatPeriod > 0 ? beatPeriod : 0.5;
    const rate = live && live.playing && live.track
      ? this.syncPlaybackRate(live, track.bpm || 120)
      : srcRate;
    const liveBeat = live && live.playing ? live.beatPeriod / live.rate : srcBeat / rate;
    const liveBar = live && live.playing ? live.barLength() : (4 * srcBeat) / rate;
    const effectiveDurCtx = samplerMode === "shot" ? liveBar : 4 * liveBar;
    const durTrack = 16 * srcBeat;

    const mashBuf = this.extractProcessedSlice(buffer, sliceStart, durTrack + 0.15, "mid_vocal");
    const keyDist = this.camelotDistance(live?.track?.camelot, track.camelot);
    const harmonicMatch = keyDist <= 1;
    const mashStyle =
      samplerMode === "shot"
        ? harmonicMatch ? "HARMONIC SHOT" : "VOCAL SHOT"
        : samplerMode === "stutter"
          ? "STUTTER MASHUP"
          : samplerMode === "chop"
            ? "CHOP MASHUP"
            : harmonicMatch ? "HARMONIC ACAPELLA" : "FOCUSED MASHUP";

    const hp = new BiquadFilterNode(ctx, { type: "highpass", frequency: harmonicMatch ? 270 : 360, Q: 0.85 });
    const presence = new BiquadFilterNode(ctx, {
      type: "peaking",
      frequency: harmonicMatch ? 1600 : 1450,
      Q: harmonicMatch ? 1.0 : 1.3,
      gain: harmonicMatch ? 3.2 : 3.8,
    });
    const lp = new BiquadFilterNode(ctx, { type: "lowpass", frequency: harmonicMatch ? 5400 : 4100, Q: 0.85 });
    const postGain = new GainNode(ctx, { gain: 1.0 });

    // Beat-synced dub delay send swelling on final 2 beats for a seamless exit tail
    const mashDelaySend = new GainNode(ctx, { gain: 0.12 });
    const mashDelay = new DelayNode(ctx, { maxDelayTime: 2.0, delayTime: Math.min(1.5, 0.75 * liveBeat) });
    const mashDelayLp = new BiquadFilterNode(ctx, { type: "lowpass", frequency: 2400, Q: 0.7 });
    const mashDelayFb = new GainNode(ctx, { gain: 0.38 });

    hp.connect(presence).connect(lp).connect(postGain);
    postGain.connect(this.fxBus);
    postGain.connect(mashDelaySend).connect(mashDelay).connect(mashDelayLp);
    mashDelayLp.connect(mashDelayFb).connect(mashDelay);
    mashDelayLp.connect(this.fxBus);

    const exitStart = at + Math.max(0.1, effectiveDurCtx - 2 * liveBeat);
    mashDelaySend.gain.setValueAtTime(0.12, at);
    mashDelaySend.gain.setValueAtTime(0.12, exitStart);
    mashDelaySend.gain.linearRampToValueAtTime(0.48, at + effectiveDurCtx - 0.05);
    mashDelaySend.gain.setValueAtTime(0, at + effectiveDurCtx + 0.02);

    if (live && live.playing && live.store.get().stemEffective !== "inst") {
      const baseMidDb = eqToDb(live.store.get().eq.mid);
      this.schedulePocketDuck(live.eqMid.gain, baseMidDb, at, effectiveDurCtx, -6.5, 0.12, 0.25);
    }

    // [offsetBeats, bufBeatOff, durBeats, peakGain]
    const slices: [number, number, number, number][] =
      samplerMode === "shot"
        ? [[0, 0, 4, 0.95]]
        : samplerMode === "stutter"
          ? [
              [0, 0, 0.24, 0.8],
              [0.25, 0, 0.24, 0.86],
              [0.5, 0, 0.24, 0.92],
              [0.75, 0, 0.24, 0.96],
              [1.0, 1.0, 15.0, 0.94],
            ]
          : samplerMode === "chop"
            ? [
                [0, 0, 1.9, 0.94],
                [2.0, 4.0, 1.9, 0.94],
                [4.0, 8.0, 1.9, 0.94],
                [6.0, 12.0, 1.9, 0.96],
                [8.0, 0, 3.85, 0.92],
                [12.0, 12.0, 3.85, 0.94],
              ]
            : [[0, 0, 16, 0.94]];

    const fadeIn = samplerMode === "loop" ? 0.08 : 0.015;
    const fadeOut = samplerMode === "loop" ? 0.25 : 0.025;

    for (const [idx, [bOff, bufBeatOff, durBeats, peakGain]] of slices.entries()) {
      const t0 = at + bOff * liveBeat;
      const durCtx = Math.max(0.08, durBeats * liveBeat);
      const bufOffSec = Math.max(0, Math.min(Math.max(0, mashBuf.duration - 0.1), bufBeatOff * srcBeat));
      const clipDurTrack = Math.min(mashBuf.duration - bufOffSec, durBeats * srcBeat + 0.05);

      const src = new AudioBufferSourceNode(ctx, { buffer: mashBuf, playbackRate: rate });
      const env = new GainNode(ctx, { gain: 0 });
      src.connect(env).connect(hp);

      env.gain.setValueAtTime(0, t0);
      env.gain.linearRampToValueAtTime(peakGain, t0 + fadeIn);
      env.gain.setValueAtTime(peakGain, Math.max(t0 + fadeIn + 0.01, t0 + durCtx - fadeOut));
      env.gain.linearRampToValueAtTime(0, t0 + durCtx);

      src.start(t0, bufOffSec, clipDurTrack);
      const isLast = idx === slices.length - 1;
      src.onended = () => {
        src.disconnect();
        env.disconnect();
        if (isLast) {
          window.setTimeout(() => {
            hp.disconnect();
            presence.disconnect();
            lp.disconnect();
            postGain.disconnect();
            mashDelaySend.disconnect();
            mashDelay.disconnect();
            mashDelayLp.disconnect();
            mashDelayFb.disconnect();
          }, 2200);
        }
      };
    }

    const sliceSec = Math.round(sliceStart * 10) / 10;
    this.store.set({
      lastAdlib: {
        padLabel: "MASH",
        trackTitle: track.title || "Track",
        style: mashStyle,
        sliceSec,
        mode: samplerMode,
        trackId: track.id,
      },
    });
    return { trackId: track.id, sliceSec };
  }

  /**
   * Scans sub-beat windows (beats 0, 1, 2, 3) across high-vocal bars using Mid/Side vocal
   * dominance, transient crest factor, high-frequency presence, and onset sample alignment
   * to capture punchy shouts/chants even on off-beat pickups. Cached by track ID.
   */
  private extractSongAdlibs(buffer: AudioBuffer, track: TrackDetail): AdlibSlice[] {
    const cached = this.adlibCache.get(track.id);
    if (cached) return cached;

    const sr = buffer.sampleRate;
    const ch0 = buffer.getChannelData(0);
    const ch1 = buffer.numberOfChannels > 1 ? buffer.getChannelData(1) : ch0;
    const isStereo = buffer.numberOfChannels > 1;
    const beatDur = track.beat_period > 0 ? track.beat_period : 0.5;
    const barDur = 4 * beatDur;

    const candidates: { start: number; idx: number }[] = [];
    if (track.downbeats?.length && track.downbeats.length > 8) {
      const lo = Math.max(2, Math.floor(track.downbeats.length * 0.12));
      const hi = Math.min(track.downbeats.length - 1, Math.ceil(track.downbeats.length * 0.88));
      for (let i = lo; i < hi; i++) {
        candidates.push({ start: track.downbeats[i], idx: i });
      }
    } else {
      const first = track.first_downbeat || track.first_beat || 0;
      const usableDur = buffer.duration - first - 1;
      const tMin = first + usableDur * 0.12;
      const tMax = first + usableDur * 0.88 - barDur;
      for (let t = Math.max(first + barDur * 2, tMin), idx = 2; t < tMax; t += barDur, idx++) {
        candidates.push({ start: t, idx });
      }
    }

    const subWinSec = Math.min(beatDur * 0.92, Math.max(0.28, beatDur));
    const subSamples = Math.max(256, Math.floor(subWinSec * sr));
    const stride = 4;
    const vocals = track.vocal_bars ?? [];
    const energies = track.energy_bars ?? [];
    const scored: { startSec: number; score: number }[] = [];

    for (const c of candidates) {
      let bestSubScore = -1;
      let bestSubS0 = -1;
      let bestSubPeak = 0;

      for (let beat = 0; beat < 4; beat++) {
        const subStart = c.start + beat * beatDur;
        const s0 = Math.floor(subStart * sr);
        if (s0 < 0 || s0 + subSamples >= ch0.length) continue;

        let midSq = 0;
        let sideSq = 0;
        let hfSq = 0;
        let peak = 0;
        let prevM = 0;
        let count = 0;

        for (let i = s0; i < s0 + subSamples; i += stride) {
          const l = ch0[i];
          const r = ch1[i];
          const m = 0.5 * (l + r);
          const side = isStereo ? 0.5 * (l - r) : 0;
          const absM = Math.abs(m);
          if (absM > peak) peak = absM;
          const dm = m - prevM;
          prevM = m;
          midSq += m * m;
          sideSq += side * side;
          hfSq += dm * dm;
          count++;
        }
        if (!count) continue;

        const midRms = Math.sqrt(midSq / count);
        const sideRms = Math.sqrt(sideSq / count);
        if (midRms < 0.015) continue;

        const midRatio = midRms / (sideRms + 0.004);
        const midNorm = Math.min(1.5, midRatio / 2.2);
        const crest = Math.min(8, peak / (midRms + 0.005));
        const hfRatio = Math.min(1.0, Math.sqrt(hfSq / count) / (midRms + 0.005));
        const vocalWeight = vocals[c.idx] ?? 0.4;
        const energyWeight = energies[c.idx] ?? 0.5;
        const score =
          vocalWeight * 2.1 +
          midNorm * 1.45 +
          (crest / 8) * 0.75 +
          hfRatio * 0.55 +
          energyWeight * 0.35;

        if (score > bestSubScore) {
          bestSubScore = score;
          bestSubS0 = s0;
          bestSubPeak = peak;
        }
      }

      if (bestSubS0 >= 0 && bestSubPeak > 0) {
        // Snap start to the first sample frame reaching 25% of the sub-beat peak minus 12ms pre-roll
        const thresh = bestSubPeak * 0.25;
        let onsetSample = bestSubS0;
        const endSearch = Math.min(ch0.length - 1, bestSubS0 + subSamples);
        for (let i = bestSubS0; i < endSearch; i += 2) {
          const m = 0.5 * (ch0[i] + ch1[i]);
          if (Math.abs(m) >= thresh) {
            onsetSample = Math.max(bestSubS0, i - Math.floor(0.012 * sr));
            break;
          }
        }
        scored.push({ startSec: onsetSample / sr, score: bestSubScore });
      }
    }

    scored.sort((a, b) => b.score - a.score);
    const styles: AdlibStyle[] = ["shout", "chant", "chop", "echo", "stutter"];
    const picks: AdlibSlice[] = [];
    for (const cand of scored) {
      if (picks.some((p) => Math.abs(p.startSec - cand.startSec) < 7.0)) continue;
      const style = styles[picks.length % styles.length];
      picks.push({
        startSec: cand.startSec,
        beats: style === "chant" ? 2 : style === "shout" ? 1 : 2,
        style,
        score: cand.score,
      });
      if (picks.length >= 8) break;
    }

    if (picks.length === 0) {
      picks.push({
        startSec: Math.min(Math.max(0, buffer.duration * 0.25), Math.max(0, buffer.duration - barDur)),
        beats: 1.5,
        style: "shout",
        score: 0.5,
      });
    }

    if (this.adlibCache.size >= 24) {
      const oldest = this.adlibCache.keys().next().value;
      if (oldest !== undefined) this.adlibCache.delete(oldest);
    }
    this.adlibCache.set(track.id, picks);
    return picks;
  }

  /**
   * Center-isolates & RMS-normalizes the best sub-beat vocal ad-lib from the active/other deck,
   * half/double-time syncs it to the beat grid, and performs SHOUT / CHANT / CHOP / ECHO / STUTTER.
   */
  private playSongAdlib(
    at: number,
    samplerMode: Exclude<SamplerMode, "auto"> = "stutter",
    source: "user" | "jev" = "user",
  ): { trackId: number; sliceSec: number } | null {
    const live = this.liveDeck();
    const src = this.resolveSampleSource(live);
    if (!src) {
      if (this.loadingTrackId === null) {
        void this.sampleSongForPad("song_adlib", source, at);
      } else {
        this.playSynthFallbackForPad("song_adlib", at);
      }
      return null;
    }

    const { track, buffer, beatPeriod, rate: srcRate } = src;
    const allSlices = this.extractSongAdlibs(buffer, track);
    let pool = allSlices;
    if (live?.playing && live.track?.id === track.id) {
      const pos = live.position();
      const safe = allSlices.filter((s) => Math.abs(s.startSec - pos) > 4.0);
      if (safe.length > 0) pool = safe;
    }
    const slice = pool[this.adlibCursor++ % pool.length];

    const ctx = this.engine.ctx;
    const srcBeat = beatPeriod > 0 ? beatPeriod : 0.5;
    const rate = live && live.playing && live.track
      ? this.syncPlaybackRate(live, track.bpm || 120)
      : srcRate;
    const liveBeat = live && live.playing ? live.beatPeriod / live.rate : srcBeat / rate;

    const sliceDurSec = Math.min(2.6, Math.max(0.6, slice.beats * srcBeat + 0.15));
    const isolated = this.extractProcessedSlice(buffer, slice.startSec, sliceDurSec, "mid_vocal");

    const hp = new BiquadFilterNode(ctx, { type: "highpass", frequency: 310, Q: 0.85 });
    const presence = new BiquadFilterNode(ctx, { type: "peaking", frequency: 1650, Q: 1.0, gain: 4.0 });
    const lp = new BiquadFilterNode(ctx, { type: "lowpass", frequency: 4800, Q: 0.85 });
    hp.connect(presence).connect(lp);

    const delayBoost = new GainNode(ctx, {
      gain: samplerMode === "loop" || samplerMode === "stutter" || samplerMode === "shot" ? 0.5 : 0.28,
    });
    lp.connect(this.fxBus);
    lp.connect(delayBoost).connect(this.delay);

    // Performance patterns shaped by active sampler mode: [offsetBeats, clipOffsetBeats, durBeats, gain, pitchMult]
    let hits: [number, number, number, number, number][];
    let styleLabel: string;
    if (samplerMode === "shot") {
      hits = [[0, 0, Math.min(1.5, Math.max(0.8, slice.beats)), 0.96, 1.0]];
      styleLabel = "SHOUT";
    } else if (samplerMode === "loop") {
      hits = [
        [0, 0, 0.95, 0.94, 1.0],
        [2.0, 0, 0.95, 0.9, 1.0],
        [4.0, 0, 0.95, 0.94, 1.0],
        [6.0, 0, 0.95, 0.84, 1.0],
      ];
      styleLabel = "ECHO LOOP";
    } else if (samplerMode === "chop") {
      hits = [
        [0, 0, 0.48, 0.92, 1.0],
        [0.5, 0, 0.24, 0.88, 1.0],
        [0.75, 0, 0.24, 0.92, 1.02],
        [1.0, 0.25, 0.9, 0.96, 1.0],
      ];
      styleLabel = "CHOP";
    } else {
      hits = [
        [0, 0, 0.24, 0.72, 1.0],
        [0.25, 0, 0.24, 0.82, 1.02],
        [0.5, 0, 0.24, 0.9, 1.04],
        [0.75, 0, 1.1, 0.98, 1.0],
      ];
      styleLabel = "STUTTER";
    }

    const totalCtxDur = Math.max(...hits.map(([bOff, _c, durB]) => (bOff + durB) * liveBeat));

    if (live && live.playing) {
      const baseMidDb = eqToDb(live.store.get().eq.mid);
      this.schedulePocketDuck(live.eqMid.gain, baseMidDb, at, totalCtxDur, -4.5, 0.04, 0.1);
    }

    for (const [idx, [bOff, clipOffBeats, durBeats, peakGain, pitchMult]] of hits.entries()) {
      const t0 = at + bOff * liveBeat;
      const durCtx = Math.max(0.08, durBeats * liveBeat);
      const clipOff = Math.max(0, Math.min(isolated.duration - 0.08, clipOffBeats * srcBeat));
      const clipDur = Math.min(isolated.duration - clipOff, durBeats * srcBeat + 0.03);

      const src = new AudioBufferSourceNode(ctx, { buffer: isolated, playbackRate: rate * pitchMult });
      const env = new GainNode(ctx, { gain: 0 });
      src.connect(env).connect(hp);

      env.gain.setValueAtTime(0, t0);
      env.gain.linearRampToValueAtTime(peakGain, t0 + 0.01);
      env.gain.setValueAtTime(peakGain, Math.max(t0 + 0.02, t0 + durCtx - 0.022));
      env.gain.linearRampToValueAtTime(0, t0 + durCtx);

      src.start(t0, clipOff, clipDur);
      const isLast = idx === hits.length - 1;
      src.onended = () => {
        src.disconnect();
        env.disconnect();
        if (isLast) {
          window.setTimeout(() => {
            hp.disconnect();
            presence.disconnect();
            lp.disconnect();
            delayBoost.disconnect();
          }, 1600);
        }
      };
    }

    const sliceSec = Math.round(slice.startSec * 10) / 10;
    this.store.set({
      lastAdlib: {
        padLabel: "AD-LIB",
        trackTitle: track.title || "Track",
        style: styleLabel,
        sliceSec,
        mode: samplerMode,
        trackId: track.id,
      },
    });
    return { trackId: track.id, sliceSec };
  }
}
