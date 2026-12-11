/**
 * One deck:
 *
 *   source -> srcGain -> trim -> user EQ -> user filter -> auto EQ -> auto HP -+-> dry ---------+-> mix -> fader -> xfade -> music bus
 *                 |                                                         +-> echo send -> delay (feedback) -+
 *                 +-> kick tap (low-pass) -> beat lock                      +-> reverb send -> engine reverb
 *
 * User controls and transition automation use separate nodes so the auto-mixer never fights the knobs.
 */

import { api } from "../api";
import { Store } from "../store";
import type { DeckId, TrackDetail } from "../types";
import type { Engine } from "./engine";

export const KILL_DB = -40;

export type StemMode = "auto" | "full" | "drums" | "bass" | "vocal" | "inst";

export interface DeckState {
  id: DeckId;
  track: TrackDetail | null;
  loading: boolean;
  error: string | null;
  playing: boolean;
  duration: number;
  rate: number; // playbackRate, 1 = native tempo
  cue: number;
  eq: { high: number; mid: number; low: number }; // -1 (kill) .. 0 .. +1 (+6 dB)
  filter: number; // -1 low-pass .. 0 off .. +1 high-pass
  gain: number; // trim, 0..1.5
  volume: number; // channel fader 0..1
  peaks: Float32Array[] | null;
  loadedAt: number;
  loop: { start: number; end: number } | null;
  hotCues: (number | null)[];
  fx: { echo: boolean; wash: boolean; roll: boolean; freeze: boolean; sweep: boolean };
  rollBeats?: number | null;
  slip?: boolean;
  stem?: StemMode;
  stemEffective?: "full" | "drums" | "bass" | "vocal" | "inst";
  fading?: "in" | "out" | null;
  autoPitch?: boolean;
  pitchModeLabel?: string | null;
}

export function eqToDb(v: number): number {
  return v >= 0 ? v * 6 : -Math.pow(-v, 1.5) * -KILL_DB;
}

interface Segment {
  ctx: number; // context time this segment starts
  pos: number; // track position at that time
  rate: number;
}

export class Deck {
  readonly store: Store<DeckState>;
  buffer: AudioBuffer | null = null;
  private source: AudioBufferSourceNode | null = null;
  private segments: Segment[] = [{ ctx: 0, pos: 0, rate: 1 }];
  private rollSlip: number | null = null; // where the track would be without the roll (slip mode)
  onEnded: (() => void) | null = null;

  readonly srcGain: GainNode;
  readonly tap: BiquadFilterNode; // low-passed signal for kick detection
  // user chain
  readonly trim: GainNode;
  readonly eqLow: BiquadFilterNode;
  readonly eqMid: BiquadFilterNode;
  readonly eqHigh: BiquadFilterNode;
  readonly hp: BiquadFilterNode;
  readonly lp: BiquadFilterNode;
  // transition automation chain
  readonly autoLow: BiquadFilterNode;
  readonly autoMid: BiquadFilterNode; // transition-only mid lane: lets a mix swap melodies without touching the user's EQ
  readonly autoHigh: BiquadFilterNode;
  readonly autoHP: BiquadFilterNode;
  readonly dry: GainNode;
  readonly echoSend: GainNode;
  readonly echoDelay: DelayNode;
  readonly echoFeedback: GainNode;
  readonly reverbSend: GainNode;
  readonly mix: GainNode; // transition volume
  readonly fader: GainNode;
  readonly xfade: GainNode;

  private loadToken = 0;
  private fadeTimer: number | null = null;
  private fadeToken = 0;
  private lastSoloEaseAt = -Infinity;
  private slipOrigin: { ctx: number; pos: number; rate: number; paused?: boolean } | null = null;
  /** Seconds this track has actually played (pauses left out), for the learning signal. */
  private activeTotal = 0;
  private activeFrom: number | null = null;
  private sweepRaf: number | null = null;

  constructor(readonly id: DeckId, private engine: Engine) {
    const ctx = engine.ctx;
    this.srcGain = new GainNode(ctx, { gain: 1 });
    this.tap = new BiquadFilterNode(ctx, { type: "lowpass", frequency: 140, Q: 0.7 });
    this.trim = new GainNode(ctx, { gain: 1 });
    this.eqLow = new BiquadFilterNode(ctx, { type: "lowshelf", frequency: 220 });
    this.eqMid = new BiquadFilterNode(ctx, { type: "peaking", frequency: 1000, Q: 0.7 });
    this.eqHigh = new BiquadFilterNode(ctx, { type: "highshelf", frequency: 3500 });
    this.hp = new BiquadFilterNode(ctx, { type: "highpass", frequency: 10, Q: 0.9 });
    this.lp = new BiquadFilterNode(ctx, { type: "lowpass", frequency: 22000, Q: 0.9 });
    this.autoLow = new BiquadFilterNode(ctx, { type: "lowshelf", frequency: 220 });
    this.autoMid = new BiquadFilterNode(ctx, { type: "peaking", frequency: 900, Q: 0.6 });
    this.autoHigh = new BiquadFilterNode(ctx, { type: "highshelf", frequency: 3500 });
    this.autoHP = new BiquadFilterNode(ctx, { type: "highpass", frequency: 10, Q: 1.2 });
    this.dry = new GainNode(ctx, { gain: 1 });
    this.echoSend = new GainNode(ctx, { gain: 0 });
    this.echoDelay = new DelayNode(ctx, { maxDelayTime: 4, delayTime: 0.5 });
    this.echoFeedback = new GainNode(ctx, { gain: 0 });
    this.reverbSend = new GainNode(ctx, { gain: 0 });
    this.mix = new GainNode(ctx, { gain: 1 });
    this.fader = new GainNode(ctx, { gain: 1 });
    this.xfade = new GainNode(ctx, { gain: Math.SQRT1_2 });

    this.srcGain.connect(this.trim);
    this.srcGain.connect(this.tap);
    this.trim.connect(this.eqLow).connect(this.eqMid).connect(this.eqHigh).connect(this.hp).connect(this.lp)
      .connect(this.autoLow).connect(this.autoMid).connect(this.autoHigh).connect(this.autoHP);
    this.autoHP.connect(this.dry).connect(this.mix);
    this.autoHP.connect(this.echoSend).connect(this.echoDelay);
    this.echoDelay.connect(this.echoFeedback).connect(this.echoDelay);
    this.echoDelay.connect(this.mix);
    this.autoHP.connect(this.reverbSend).connect(engine.reverb);
    this.mix.connect(this.fader).connect(this.xfade).connect(engine.musicBus);

    this.store = new Store<DeckState>({
      id, track: null, loading: false, error: null, playing: false, duration: 0, rate: 1, cue: 0,
      eq: { high: 0, mid: 0, low: 0 }, filter: 0, gain: 1, volume: 1, peaks: null, loadedAt: 0, loop: null,
      hotCues: [null, null, null, null],
      fx: { echo: false, wash: false, roll: false, freeze: false, sweep: false },
      rollBeats: null,
      slip: false,
      stem: "auto",
      stemEffective: "full",
      fading: null,
      autoPitch: true,
      pitchModeLabel: null,
    });
  }

  get state(): DeckState {
    return this.store.get();
  }

  get track(): TrackDetail | null {
    return this.state.track;
  }

  get playing(): boolean {
    return this.state.playing;
  }

  get rate(): number {
    return this.state.rate;
  }

  /** Effective tempo right now (native BPM x pitch). */
  get bpm(): number {
    return (this.track?.bpm ?? 0) * this.rate;
  }

  get beatPeriod(): number {
    return this.track?.beat_period || 60 / (this.track?.bpm || 120);
  }

  private get seg(): Segment {
    return this.segments[this.segments.length - 1];
  }

  private anchor(ctx: number, pos: number, rate = this.state.rate, reset = false): void {
    if (reset) this.segments = [];
    this.segments.push({ ctx, pos, rate });
    if (this.segments.length > 32) this.segments.shift();
  }

  /** Track position without loop wrapping (where the needle would be in slip mode). */
  rawPosition(at = this.engine.now): number {
    let s = this.seg;
    for (let i = this.segments.length - 1; i > 0 && this.segments[i].ctx > at; i--) s = this.segments[i - 1];
    if (!this.state.playing || at < s.ctx) return s.pos;
    return Math.max(0, s.pos + (at - s.ctx) * s.rate);
  }

  /** Seconds the loaded track has really played, not counting pauses. */
  playedSeconds(): number {
    const live = this.activeFrom !== null ? Math.max(0, this.engine.now - this.activeFrom) : 0;
    return this.activeTotal + live;
  }

  private stopClock(): void {
    if (this.activeFrom !== null) this.activeTotal += Math.max(0, this.engine.now - this.activeFrom);
    this.activeFrom = null;
  }

  /** Where slip mode says the track should be: frozen while paused, moving while playing. */
  private slipTarget(): number {
    const o = this.slipOrigin;
    if (!o) return this.position();
    if (o.paused || !this.state.playing) return o.pos;
    return o.pos + Math.max(0, this.engine.now - o.ctx) * o.rate;
  }

  /** Playhead in track seconds at context time `at` (handles tempo changes and loops). */
  position(at = this.engine.now): number {
    const raw = this.rawPosition(at);
    const loop = this.state.loop;
    if (loop && raw >= loop.end) return loop.start + ((raw - loop.start) % (loop.end - loop.start));
    return raw;
  }

  /** Context time at which the playhead reaches `pos` (assuming the rate holds). */
  timeAt(pos: number): number {
    return this.seg.ctx + (pos - this.seg.pos) / this.state.rate;
  }

  barLength(): number {
    return (4 * this.beatPeriod) / this.state.rate;
  }

  /** Beat phase 0..1 at a track position (0 = on the beat). */
  beatPhase(pos: number): number {
    const t = this.track;
    if (!t) return 0;
    const x = (pos - t.first_beat) / this.beatPeriod;
    return x - Math.floor(x);
  }

  /** Next bar boundary at or after `pos` on this track's grid. */
  nextDownbeat(pos: number): number {
    const t = this.track;
    if (!t) return pos;
    const bar = 4 * this.beatPeriod;
    const n = Math.ceil((pos - t.first_downbeat) / bar - 1e-6);
    return t.first_downbeat + Math.max(0, n) * bar;
  }

  private buildDefaultHotCues(detail: TrackDetail): (number | null)[] {
    const inCue = Math.max(0, detail.first_downbeat || 0);
    const dropCue = detail.intro_end && detail.intro_end > inCue + 1 ? detail.intro_end : null;
    let peakCue: number | null = null;
    const bars = detail.energy_bars;
    if (bars && bars.length > 0) {
      let bestIdx = 0;
      for (let i = 1; i < bars.length; i++) {
        if (bars[i] > bars[bestIdx]) bestIdx = i;
      }
      const barDur = 4 * (detail.beat_period || 60 / (detail.bpm || 120));
      const candidate = inCue + bestIdx * barDur;
      if (candidate > 0 && candidate < detail.duration - 4) peakCue = candidate;
    }
    const outCue = detail.outro_start && detail.outro_start > 0 && detail.outro_start < detail.duration - 2 ? detail.outro_start : null;
    return [inCue, dropCue, peakCue, outCue];
  }

  async load(trackId: number): Promise<TrackDetail> {
    this.cancelFade();
    this.stop();
    this.resetAutomation();
    this.lastSoloEaseAt = -Infinity;
    this.activeTotal = 0;
    this.activeFrom = null;
    const token = ++this.loadToken;
    this.store.set({ loading: true, error: null, pitchModeLabel: null });
    try {
      const [detail, buf] = await Promise.all([
        api.track(trackId),
        fetch(api.audioUrl(trackId)).then(async (r) => {
          if (!r.ok) throw new Error(`audio ${r.status}`);
          return this.engine.ctx.decodeAudioData(await r.arrayBuffer());
        }),
      ]);
      // A newer load started meanwhile (the next pick changed): this one must not win the deck.
      if (token !== this.loadToken) throw new Error("load superseded");
      this.buffer = buf;
      this.resetAutomation();
      this.setGain(computeAutoGain(buf, detail.loudness_db));
      this.applyStemProfile("full");
      if (this.state.stem && this.state.stem !== "auto") this.store.set({ stem: "auto" });
      this.anchor(this.engine.now, detail.first_downbeat || 0, 1, true);
      const hotCues =
        Array.isArray(detail.hot_cues) && detail.hot_cues.length === 4
          ? [...detail.hot_cues]
          : this.buildDefaultHotCues(detail);
      this.store.set({
        track: detail, loading: false, duration: buf.duration, rate: 1, cue: detail.first_downbeat || 0,
        peaks: computePeaks(buf, 4000), loadedAt: Date.now(), loop: null, hotCues,
        pitchModeLabel: null,
      });
      return detail;
    } catch (e) {
      if (token === this.loadToken) this.store.set({ loading: false, error: (e as Error).message });
      throw e;
    }
  }

  /** Use an already-decoded buffer (offline pre-listen decks share the live decks' audio). */
  useBuffer(buf: AudioBuffer, detail: TrackDetail, rate = 1): void {
    this.buffer = buf;
    this.setGain(computeAutoGain(buf, detail.loudness_db));
    this.applyStemProfile("full");
    if (this.state.stem && this.state.stem !== "auto") this.store.set({ stem: "auto" });
    this.anchor(this.engine.now, detail.first_downbeat || 0, rate, true);
    const hotCues =
      Array.isArray(detail.hot_cues) && detail.hot_cues.length === 4
        ? [...detail.hot_cues]
        : this.buildDefaultHotCues(detail);
    this.store.set({
      track: detail, duration: buf.duration, rate, cue: detail.first_downbeat || 0, loop: null,
      hotCues, pitchModeLabel: null,
    });
  }

  /** Swap in a corrected beat grid (after a GRID fix) without reloading audio. */
  updateTrack(detail: TrackDetail): void {
    if (this.track?.id === detail.id) this.store.set({ track: detail });
  }

  /** Start at context time `at` from track position `offset`. */
  play(at = this.engine.now, offset = this.position()): void {
    if (!this.buffer) return;
    this.killSource();
    const start = Math.max(at, this.engine.now);
    const src = new AudioBufferSourceNode(this.engine.ctx, { buffer: this.buffer, playbackRate: this.state.rate });
    src.connect(this.srcGain);
    this.applyLoop(src);
    this.srcGain.gain.cancelScheduledValues(start);
    this.srcGain.gain.setValueAtTime(1, start);
    src.start(start, Math.max(0, offset));
    this.source = src;
    this.anchor(start, offset, this.state.rate, true);
    if (this.slipOrigin?.paused) this.slipOrigin = { ...this.slipOrigin, ctx: start, paused: false };
    // Settle the old source's clock (a scheduled one that never started adds nothing), then time this one.
    this.stopClock();
    this.activeFrom = start;
    this.store.set({ playing: true });
    this.armEnded();
  }

  /** AUTO MATCH play: sync tempo, then start on the other deck's next downbeat, bar-aligned. */
  playSynced(other: Deck): void {
    if (!other.playing || !other.track || !this.track) return this.play();
    this.syncTempo(other);
    const otherPos = other.position(this.engine.now + 0.15);
    const at = other.timeAt(other.nextDownbeat(otherPos));
    this.play(at, this.nextDownbeat(Math.max(0, this.position() - 0.05)));
  }

  pause(): void {
    const wasFading = this.cancelFade();
    if (!this.state.playing) {
      if (wasFading) this.resetAutomation();
      return;
    }
    let pos = this.position();
    if (this.rollSlip !== null) {
      // A held ROLL must not outlive the pause: land where the track would have been.
      this.rollSlip = null;
      pos = this.rawPosition();
      if (this.source) this.source.loop = false;
      this.store.set({ loop: null, fx: { ...this.state.fx, roll: false }, rollBeats: null });
    }
    if (this.slipOrigin && !this.slipOrigin.paused) {
      this.slipOrigin = { ...this.slipOrigin, pos: this.slipTarget(), ctx: this.engine.now, paused: true };
    }
    this.killSource();
    this.anchor(this.engine.now, pos, this.state.rate, true);
    this.stopClock();
    if (wasFading) this.resetAutomation();
    this.store.set({ playing: false });
  }

  stop(): void {
    if (this.source) this.source.loop = false;
    this.slipOrigin = null;
    if (this.sweepRaf !== null) {
      cancelAnimationFrame(this.sweepRaf);
      this.sweepRaf = null;
    }
    this.store.set({ loop: null, fx: { echo: false, wash: false, roll: false, freeze: false, sweep: false }, rollBeats: null });
    this.pause();
    this.anchor(this.engine.now, this.track?.first_downbeat ?? 0, this.state.rate, true);
  }

  toggle(): void {
    if (this.state.playing) this.pause();
    else this.play();
  }

  seek(pos: number): void {
    pos = Math.min(Math.max(0, pos), this.state.duration);
    if (this.state.playing) this.play(this.engine.now, pos);
    else {
      this.anchor(this.engine.now, pos, this.state.rate, true);
      this.store.set({});
    }
  }

  /** Classic CDJ cue: while stopped, set cue here; while playing, jump back to cue and stop. */
  cue(): void {
    if (this.state.playing) {
      this.pause();
      this.anchor(this.engine.now, this.state.cue, this.state.rate, true);
      this.store.set({});
    } else {
      const snapped = this.nextDownbeat(Math.max(0, this.position() - 0.05));
      this.anchor(this.engine.now, snapped, this.state.rate, true);
      this.store.set({ cue: snapped });
    }
  }

  triggerHotCue(index: number, setMode = false): void {
    if (index < 0 || index > 3 || !this.buffer) return;
    const existing = this.state.hotCues[index];
    if (setMode || existing === null || existing === undefined) {
      const snapped = Math.max(
        0,
        Math.min(this.state.duration - 0.25, this.nextDownbeat(Math.max(0, this.position() - 0.5 * this.beatPeriod))),
      );
      const next = [...this.state.hotCues];
      next[index] = snapped;
      this.store.set({ hotCues: next });
      if (this.state.track) {
        api.saveHotCues(this.state.track.id, next).catch(() => {});
      }
      return;
    }
    this.seek(existing);
    if (!this.state.playing) this.store.set({ cue: existing });
  }

  clearHotCue(index: number): void {
    if (index < 0 || index > 3) return;
    const next = [...this.state.hotCues];
    next[index] = null;
    this.store.set({ hotCues: next });
    if (this.state.track) {
      api.saveHotCues(this.state.track.id, next).catch(() => {});
    }
  }

  jumpBars(bars: number): void {
    if (!this.buffer) return;
    const delta = bars * 4 * this.beatPeriod;
    const target = Math.max(0, Math.min(this.state.duration - 0.25, this.position() + delta));
    this.seek(target);
  }

  setRate(rate: number, at = this.engine.now): void {
    rate = Math.min(1.16, Math.max(0.84, rate));
    if (this.state.playing) {
      const pos = this.rawPosition(at);
      this.segments = this.segments.filter((s) => s.ctx < at);
      this.anchor(at, pos, rate);
      this.source?.playbackRate.cancelScheduledValues(at);
      this.source?.playbackRate.setValueAtTime(rate, at);
    }
    if (this.state.rate !== rate) this.store.set({ rate });
  }

  /** Compute target playback rate to align ownBpm with targetBpm across [0.5, 1, 2], falling back to [0.75, 1.3333]. */
  smartPitchRatio(targetBpm: number, ownBpm: number): number {
    if (!targetBpm || !ownBpm || !isFinite(targetBpm) || !isFinite(ownBpm)) return 1;
    let best = Infinity;
    for (const m of [0.5, 1, 2]) {
      const r = targetBpm / (ownBpm * m);
      if (Math.abs(r - 1) < Math.abs(best - 1)) best = r;
    }
    if (Math.abs(best - 1) > 0.16) {
      for (const m of [0.75, 1.3333]) {
        const r = targetBpm / (ownBpm * m);
        if (Math.abs(r - 1) < Math.abs(best - 1)) best = r;
      }
    }
    return Math.min(1.16, Math.max(0.84, best));
  }

  /** Linearly ramp playbackRate from current rate at startCtx to targetRate at endCtx and keep position anchors synced. */
  rampRate(targetRate: number, startCtx: number, endCtx: number): void {
    const rate = Math.min(1.16, Math.max(0.84, targetRate));
    if (!this.state.playing) {
      if (this.state.rate !== rate) this.store.set({ rate });
      return;
    }
    const tStart = Math.max(this.engine.now, startCtx);
    const tEnd = Math.max(tStart, endCtx);
    if (tEnd <= tStart + 0.005) {
      this.setRate(rate, tStart);
      return;
    }
    const r0 = this.state.rate;
    const pos0 = this.rawPosition(tStart);
    this.segments = this.segments.filter((s) => s.ctx < tStart);
    const avgRate = (r0 + rate) * 0.5;
    const posEnd = pos0 + (tEnd - tStart) * avgRate;
    this.anchor(tStart, pos0, avgRate);
    this.anchor(tEnd, posEnd, rate);
    const pr = this.source?.playbackRate;
    if (pr) {
      pr.cancelScheduledValues(tStart);
      pr.setValueAtTime(r0, tStart);
      pr.linearRampToValueAtTime(rate, tEnd);
    }
    this.store.set({ rate });
  }

  private static classifyPitchMode(targetBpm: number, ownBpm: number, targetRate: number): string {
    if (!targetBpm || !ownBpm) return "LOCKED";
    const ratio1x = targetBpm / ownBpm;
    if (Math.abs(ratio1x - 1) <= 0.16) return Math.abs(targetRate - 1) > 0.08 ? "BRIDGE" : "LOCKED";
    if (Math.abs(targetBpm / (ownBpm * 0.5) - 1) <= 0.16) return "2X-TIME";
    if (Math.abs(targetBpm / (ownBpm * 2) - 1) <= 0.16) return "HALF-TIME";
    return "BRIDGE";
  }

  /** Smoothly align this deck's tempo to `other` using half/double/triplet bridging within +-16%. */
  syncSmartPitch(other: Deck, glideSec = 0.6): void {
    if (!this.track || !other.track) return;
    const targetRate = this.smartPitchRatio(other.bpm, this.track.bpm);
    const label = Deck.classifyPitchMode(other.bpm, this.track.bpm, targetRate);
    const now = this.engine.now;
    this.rampRate(targetRate, now, now + (this.playing ? Math.max(0, glideSec) : 0));
    if (this.state.pitchModeLabel !== label) this.store.set({ pitchModeLabel: label });
  }

  setAutoPitch(on: boolean, other?: Deck): void {
    if (this.state.autoPitch !== on || (!on && this.state.pitchModeLabel)) {
      this.store.set({ autoPitch: on, ...(on ? {} : { pitchModeLabel: null }) });
    }
    if (on && other?.track) this.syncSmartPitch(other);
  }

  /** Keep follower deck auto-pitched to leader outside transitions, and ease solo decks gently toward 1.0x. */
  static syncAutoPitchDecks(a: Deck, b: Deck, liveId: DeckId | null, transitionRunning: boolean): void {
    if (transitionRunning) return;
    const playingCount = (a.playing ? 1 : 0) + (b.playing ? 1 : 0);

    if (playingCount === 1) {
      const solo = a.playing ? a : b;
      if ((solo.state.autoPitch ?? true) && Math.abs(solo.rate - 1) > 0.005) {
        const now = solo.engine.now;
        if (now - solo.lastSoloEaseAt >= 0.95) {
          solo.lastSoloEaseAt = now;
          const delta = Math.sign(1 - solo.rate) * Math.min(Math.abs(1 - solo.rate), 0.0015);
          if (Math.abs(delta) > 0.0008) {
            solo.rampRate(solo.rate + delta, now, now + 0.95);
            if (solo.state.pitchModeLabel !== null) solo.store.set({ pitchModeLabel: null });
          }
        }
      }
    }

    if (!a.track || !b.track) {
      for (const d of [a, b]) {
        if (d.state.pitchModeLabel !== null) d.store.set({ pitchModeLabel: null });
      }
      return;
    }

    const leader =
      liveId === "A" && a.playing ? a
      : liveId === "B" && b.playing ? b
      : a.playing && !b.playing ? a
      : b.playing && !a.playing ? b
      : liveId === "A" ? a
      : liveId === "B" ? b
      : a;
    const follower = leader === a ? b : a;
    if (leader.state.pitchModeLabel !== null) leader.store.set({ pitchModeLabel: null });
    if ((follower.state.autoPitch ?? true) === false) return;

    const target = follower.smartPitchRatio(leader.bpm, follower.track!.bpm);
    const label = Deck.classifyPitchMode(leader.bpm, follower.track!.bpm, target);
    if (Math.abs(target - follower.rate) > 0.0008) {
      follower.syncSmartPitch(leader, follower.playing ? 0.6 : 0);
    } else if (follower.state.pitchModeLabel !== label) {
      follower.store.set({ pitchModeLabel: label });
    }
  }

  /** Tempo sync to another deck (allowing half/double time). */
  syncTempo(other: Deck): void {
    if (!this.track || !other.track) return;
    let r = other.bpm / this.track.bpm;
    for (const m of [0.5, 2]) if (Math.abs(other.bpm / (this.track.bpm * m) - 1) < Math.abs(r - 1)) r = other.bpm / (this.track.bpm * m);
    if (Math.abs(r - 1) <= 0.16) this.setRate(r);
  }

  /** SYNC button: tempo, and if both are playing, beat phase too (jump by the phase difference). */
  sync(other: Deck): void {
    this.syncTempo(other);
    if (!this.playing || !other.playing || !this.track || !other.track) return;
    const now = this.engine.now + 0.05;
    let d = other.beatPhase(other.position(now)) - this.beatPhase(this.position(now));
    d -= Math.round(d);
    if (Math.abs(d) > 0.01) this.seek(this.position(now) + d * this.beatPeriod);
  }

  /** Move the beat grid (GRID buttons). Saved to the library so the fix sticks. */
  async shiftGrid(shiftS: number): Promise<void> {
    if (!this.track) return;
    this.updateTrack(await api.grid(this.track.id, shiftS, "user"));
  }

  setEq(band: "high" | "mid" | "low", v: number): void {
    const node = band === "high" ? this.eqHigh : band === "mid" ? this.eqMid : this.eqLow;
    node.gain.setTargetAtTime(eqToDb(v), this.engine.now, 0.01);
    this.store.set({ eq: { ...this.state.eq, [band]: v } });
  }

  setFilter(v: number): void {
    const t = this.engine.now;
    const lpHz = v < 0 ? 22000 * Math.pow(200 / 22000, -v) : 22000;
    const hpHz = v > 0 ? 10 * Math.pow(6000 / 10, v) : 10;
    this.lp.frequency.setTargetAtTime(lpHz, t, 0.02);
    this.hp.frequency.setTargetAtTime(hpHz, t, 0.02);
    this.store.set({ filter: v });
  }

  setGain(v: number): void {
    this.trim.gain.setTargetAtTime(v, this.engine.now, 0.01);
    this.store.set({ gain: v });
  }

  setVolume(v: number): void {
    this.fader.gain.setTargetAtTime(v * v, this.engine.now, 0.01);
    this.store.set({ volume: v });
  }

  /** Vocal density (0..1) at the current bar from precomputed vocal_bars. */
  vocalDensityNow(): number {
    const t = this.track;
    if (!t || !t.vocal_bars?.length) return 0.3;
    const barDur = 4 * this.beatPeriod;
    const idx = Math.max(0, Math.min(t.vocal_bars.length - 1, Math.floor((this.position() - (t.first_downbeat || 0)) / Math.max(0.1, barDur))));
    return t.vocal_bars[idx] ?? 0.3;
  }

  /** Apply an effective stem EQ/filter curve if it differs from the current effective state. */
  applyStemProfile(eff: "full" | "drums" | "bass" | "vocal" | "inst"): void {
    if (this.state.stemEffective === eff) return;
    if (eff === "drums") {
      this.setEq("low", 0.35);
      this.setEq("mid", -0.95);
      this.setEq("high", 0.3);
      this.setFilter(0);
    } else if (eff === "bass") {
      this.setEq("low", 0.55);
      this.setEq("mid", -0.85);
      this.setEq("high", -1);
      this.setFilter(-0.68);
    } else if (eff === "vocal") {
      this.setEq("low", -1);
      this.setEq("mid", 0.45);
      this.setEq("high", -0.35);
      this.setFilter(0.45);
    } else if (eff === "inst") {
      this.setEq("low", 0.25);
      this.setEq("mid", -0.68);
      this.setEq("high", 0.1);
      this.setFilter(0);
    } else {
      this.setEq("low", 0);
      this.setEq("mid", 0);
      this.setEq("high", 0);
      this.setFilter(0);
    }
    this.store.set({ stemEffective: eff });
  }

  /**
   * Live Stem / Acapella / Instrumental Mode (works on Local, Audius, YouTube & TikTok tracks):
   * - "auto": Automatically isolates/carves vocals when both decks play together
   * - "vocal": Isolates the vocal hook (cuts sub-bass -40 dB, 320 Hz HPF, boosts vocal presence)
   * - "inst": Carves out the vocal pocket (-0.68 mid EQ @ 1 kHz, +0.25 sub-bass) so another song's vocal sits cleanly on top
   * - "full": Normal full-spectrum playback
   */
  setStemMode(mode: StemMode): void {
    this.store.set({ stem: mode });
    this.applyStemProfile(mode === "auto" ? "full" : mode);
  }

  /** Coordinate auto-stems across both decks when playing simultaneously outside an auto-transition. */
  static syncAutoStems(a: Deck, b: Deck, autoTransitionRunning = false): void {
    const bothPlaying = a.playing && b.playing && !!a.track && !!b.track;
    if (!bothPlaying || autoTransitionRunning) {
      for (const d of [a, b]) {
        if ((d.state.stem ?? "auto") === "auto") d.applyStemProfile("full");
      }
      return;
    }
    const va = a.vocalDensityNow();
    const vb = b.vocalDensityNow();
    let effA: "full" | "vocal" | "inst" = "full";
    let effB: "full" | "vocal" | "inst" = "full";
    if (va >= 0.5 && vb >= 0.5) {
      if (va >= vb) {
        effA = "vocal";
        effB = "inst";
      } else {
        effA = "inst";
        effB = "vocal";
      }
    } else if (va >= 0.48 && vb < 0.48) {
      effA = "full";
      effB = "inst";
    } else if (vb >= 0.48 && va < 0.48) {
      effB = "full";
      effA = "inst";
    }
    if ((a.state.stem ?? "auto") === "auto") a.applyStemProfile(effA);
    if ((b.state.stem ?? "auto") === "auto") b.applyStemProfile(effB);
  }

  // ---------------------------------------------------------------- loops

  toggleSlip(): void {
    const next = !(this.state.slip ?? false);
    this.store.set({ slip: next });
    if (next && this.state.loop && !this.slipOrigin && this.rollSlip === null) {
      // SLIP switched on inside a loop: the track keeps moving underneath from here.
      this.slipOrigin = { ctx: this.engine.now, pos: this.position(), rate: this.state.rate, paused: !this.playing };
    } else if (!next && this.slipOrigin) {
      const target = this.slipTarget();
      this.slipOrigin = null;
      this.clearLoop();
      this.seek(target);
    }
  }

  /** Loop a beat-exact region (seamless because it is a whole number of beats on the grid). */
  setLoop(start: number, end: number): void {
    this.store.set({ loop: { start, end } });
    if (this.source) this.applyLoop(this.source);
  }

  /** LOOP button: loop `bars` bars from the bar the playhead is in; press again to release. */
  loopBars(bars: number): void {
    const t = this.track;
    if (!t) return;
    if (this.state.loop) return this.clearLoop();
    const pos = this.position();
    if (this.state.slip && this.playing && !this.slipOrigin) {
      this.slipOrigin = { ctx: this.engine.now, pos, rate: this.state.rate, paused: false };
    }
    const bar = 4 * this.beatPeriod;
    const start = t.first_downbeat + Math.floor((pos - t.first_downbeat) / bar) * bar;
    this.setLoop(Math.max(0, start), Math.min(this.state.duration, start + bars * bar));
  }

  clearLoop(): void {
    if (!this.state.loop) return;
    if (this.state.playing) this.anchor(this.engine.now, this.position());
    if (this.source) this.source.loop = false;
    this.store.set({ loop: null });
    if (this.slipOrigin) {
      const target = this.slipTarget();
      this.slipOrigin = null;
      this.seek(target);
    }
  }

  private applyLoop(src: AudioBufferSourceNode): void {
    const loop = this.state.loop;
    src.loop = !!loop;
    if (loop) {
      src.loopStart = loop.start;
      src.loopEnd = loop.end;
    }
  }

  // ---------------------------------------------------------------- FX (manual, hold to engage)

  /** ECHO: 3/4-beat delay on the send, tail rings out after release. */
  fxEcho(on: boolean): void {
    const t = this.engine.now;
    if (on) this.echoDelay.delayTime.setValueAtTime((this.beatPeriod * 0.75) / this.rate, t);
    this.echoSend.gain.setTargetAtTime(on ? 0.7 : 0, t, 0.03);
    this.echoFeedback.gain.setTargetAtTime(on ? 0.5 : 0.35, t, 0.05);
    if (!on) this.echoFeedback.gain.setTargetAtTime(0, t + (this.beatPeriod * 8) / this.rate, 0.5);
    this.store.set({ fx: { ...this.state.fx, echo: on } });
  }

  /** WASH: send into the reverb. */
  fxWash(on: boolean): void {
    this.reverbSend.gain.setTargetAtTime(on ? 0.9 : 0, this.engine.now, on ? 0.15 : 0.4);
    this.store.set({ fx: { ...this.state.fx, wash: on } });
  }

  /** ROLL: stutter the next 1/4 beat while held; on release the track carries on where it would have been. */
  fxRoll(on: boolean, beats = 0.25): void {
    const t = this.track;
    if (!t || !this.playing) return;
    if (on) {
      const q = beats * this.beatPeriod;
      const pos = this.position(this.engine.now + 0.02);
      const start = t.first_beat + Math.ceil((pos - t.first_beat) / q) * q;
      this.rollSlip = 0;
      this.setLoop(start, start + q);
    } else if (this.rollSlip !== null) {
      this.rollSlip = null;
      const slip = this.rawPosition();
      this.store.set({ loop: null });
      this.seek(slip);
    }
    this.store.set({ fx: { ...this.state.fx, roll: on }, rollBeats: on ? beats : null });
  }

  /** ECHO FREEZE: latch a 1/2-beat echo loop and mute dry signal while frozen. */
  fxEchoFreeze(on: boolean): void {
    const t = this.engine.now;
    if (on) {
      this.echoDelay.delayTime.setValueAtTime((this.beatPeriod * 0.5) / this.rate, t);
      this.echoSend.gain.setTargetAtTime(0.85, t, 0.02);
      this.echoFeedback.gain.setTargetAtTime(0.94, t, 0.02);
      this.dry.gain.setTargetAtTime(0, t, 0.025);
    } else {
      this.dry.gain.setTargetAtTime(1, t, 0.03);
      this.echoSend.gain.setTargetAtTime(this.state.fx.echo ? 0.7 : 0, t, 0.04);
      this.echoFeedback.gain.setTargetAtTime(this.state.fx.echo ? 0.5 : 0.35, t, 0.05);
      if (!this.state.fx.echo) this.echoFeedback.gain.setTargetAtTime(0, t + (this.beatPeriod * 6) / this.rate, 0.4);
    }
    this.store.set({ fx: { ...this.state.fx, freeze: on } });
  }

  /** FILTER SWEEP / RISER: smooth 2-bar sweep from deep LP (-0.85) up to airy HP (+0.9) while held. */
  fxSweep(on: boolean): void {
    if (this.sweepRaf !== null) {
      cancelAnimationFrame(this.sweepRaf);
      this.sweepRaf = null;
    }
    const t = this.engine.now;
    if (on) {
      this.reverbSend.gain.setTargetAtTime(0.45, t, 0.08);
      const durMs = Math.min(4000, Math.max(1200, ((8 * this.beatPeriod) / this.rate) * 1000));
      const startMs = performance.now();
      const step = (nowMs: number) => {
        const u = Math.min(1, (nowMs - startMs) / durMs);
        this.setFilter(-0.85 + u * 1.75);
        if (u < 1 && this.state.fx.sweep) {
          this.sweepRaf = requestAnimationFrame(step);
        } else {
          this.sweepRaf = null;
        }
      };
      this.store.set({ fx: { ...this.state.fx, sweep: true } });
      this.setFilter(-0.85);
      this.sweepRaf = requestAnimationFrame(step);
    } else {
      this.setFilter(0);
      if (!this.state.fx.wash) this.reverbSend.gain.setTargetAtTime(0, t, 0.15);
      this.store.set({ fx: { ...this.state.fx, sweep: false } });
    }
  }

  /** BRAKE: turntable stop over `beats`, then pause and restore the pitch. */
  brake(beats = 2): void {
    if (!this.source || !this.playing) return;
    const t = this.engine.now;
    const dur = (beats * this.beatPeriod) / this.rate;
    this.scheduleBrake(t, dur);
    const rate = this.rate;
    setTimeout(() => {
      this.pause();
      this.setRate(rate);
    }, dur * 1000 + 30);
  }

  // ---------------------------------------------------------------- scheduled FX (transitions)

  scheduleBrake(at: number, dur: number): void {
    const pr = this.source?.playbackRate;
    if (!pr) return;
    pr.setValueAtTime(this.rate, at);
    pr.linearRampToValueAtTime(0.001, at + dur);
    this.srcGain.gain.setValueAtTime(1, at + dur * 0.8);
    this.srcGain.gain.linearRampToValueAtTime(0, at + dur);
  }

  /**
   * Loop roll over one bar starting at `at`: 2 beats of 1/2-beat repeats, then 1/4, then 1/8,
   * all sample-accurate (each repeat is its own scheduled slice of the buffer).
   */
  scheduleRoll(at: number): void {
    if (!this.buffer || !this.track) return;
    const ctx = this.engine.ctx;
    const beat = this.beatPeriod; // track seconds
    const beatCtx = beat / this.rate;
    const pos = this.position(at);
    const slice = this.track.first_beat + Math.floor((pos - this.track.first_beat) / beat) * beat;
    this.srcGain.gain.setValueAtTime(1, at - 0.002);
    this.srcGain.gain.linearRampToValueAtTime(0, at);
    const pattern: [number, number][] = [[0.5, 2], [0.25, 1], [0.125, 1]]; // [size in beats, length in beats]
    let t = at;
    for (const [size, len] of pattern) {
      for (let i = 0; i < len / size; i++) {
        const src = new AudioBufferSourceNode(ctx, { buffer: this.buffer, playbackRate: this.rate });
        src.connect(this.trim);
        src.start(t, slice, size * beat);
        src.onended = () => src.disconnect();
        t += size * beatCtx;
      }
    }
  }

  /**
   * Hot-cue jump at context time `at` to track position `pos`, sample-accurate: the new source
   * starts exactly as the old one stops. Used for "run it back" and skip-the-dull-part edits.
   */
  scheduleJump(at: number, pos: number): void {
    if (!this.buffer || !this.playing) return;
    const old = this.source;
    const src = new AudioBufferSourceNode(this.engine.ctx, { buffer: this.buffer, playbackRate: this.rate });
    src.connect(this.srcGain);
    src.start(at, Math.max(0, pos));
    this.srcGain.gain.setValueAtTime(1, at); // un-mute after a rewind lead-in
    if (old) {
      old.onended = null;
      try {
        old.stop(at);
      } catch {
        /* already stopped */
      }
      const o = old;
      setTimeout(() => o.disconnect(), Math.max(0, (at - this.engine.now) * 1000) + 200);
    }
    this.source = src;
    this.anchor(at, pos);
    this.armEnded();
  }

  /** One-off slice of this deck's track (tease stabs), through this deck's EQ and faders. */
  scheduleSlice(at: number, pos: number, durTrack: number): void {
    if (!this.buffer) return;
    const src = new AudioBufferSourceNode(this.engine.ctx, { buffer: this.buffer, playbackRate: this.rate });
    const env = new GainNode(this.engine.ctx, { gain: 0 });
    src.connect(env).connect(this.trim);
    const end = at + durTrack / this.rate;
    env.gain.setValueAtTime(0, at);
    env.gain.linearRampToValueAtTime(1, at + 0.004);
    env.gain.setValueAtTime(1, end - 0.012);
    env.gain.linearRampToValueAtTime(0, end);
    src.start(at, Math.max(0, pos), durTrack + 0.05);
    src.onended = () => {
      src.disconnect();
      env.disconnect();
    };
  }

  /** Rewind: the last `beats` of audio played backwards, fast, over `dur` seconds; the track itself goes quiet. */
  scheduleRewind(at: number, dur: number, beats = 2): void {
    if (!this.buffer) return;
    const ctx = this.engine.ctx;
    const pos = this.position(at);
    const lenS = (beats * this.beatPeriod);
    const start = Math.max(0, pos - lenS);
    const rate = this.buffer.sampleRate;
    const n = Math.floor(lenS * rate);
    const rev = ctx.createBuffer(this.buffer.numberOfChannels, n, rate);
    const s0 = Math.floor(start * rate);
    for (let c = 0; c < this.buffer.numberOfChannels; c++) {
      const src = this.buffer.getChannelData(c).subarray(s0, s0 + n);
      const dst = rev.getChannelData(c);
      for (let i = 0; i < src.length; i++) dst[i] = src[src.length - 1 - i];
    }
    const node = new AudioBufferSourceNode(ctx, { buffer: rev, playbackRate: lenS / dur });
    node.playbackRate.setValueAtTime(lenS / dur * 0.6, at);
    node.playbackRate.linearRampToValueAtTime(lenS / dur * 1.6, at + dur);
    const env = new GainNode(ctx, { gain: 1 });
    env.gain.setValueAtTime(1, at + dur * 0.7);
    env.gain.linearRampToValueAtTime(0, at + dur);
    node.connect(env).connect(this.trim);
    this.srcGain.gain.setValueAtTime(1, at);
    this.srcGain.gain.linearRampToValueAtTime(0, at + 0.01);
    node.start(at);
    node.stop(at + dur + 0.02);
    node.onended = () => {
      node.disconnect();
      env.disconnect();
    };
  }

  resetAutomation(at = this.engine.now): void {
    for (const p of [this.autoLow.gain, this.autoMid.gain, this.autoHigh.gain]) {
      p.cancelScheduledValues(at);
      p.setValueAtTime(0, at);
    }
    for (const [p, v] of [[this.autoHP.frequency, 10], [this.mix.gain, 1], [this.dry.gain, 1],
      [this.echoSend.gain, 0], [this.echoFeedback.gain, 0], [this.reverbSend.gain, 0], [this.srcGain.gain, 1]] as const) {
      p.cancelScheduledValues(at);
      p.setValueAtTime(v, at);
    }
  }

  private cancelFade(): boolean {
    this.fadeToken++;
    if (this.fadeTimer !== null) {
      window.clearTimeout(this.fadeTimer);
      this.fadeTimer = null;
    }
    const wasFading = !!this.state.fading;
    if (wasFading) this.store.set({ fading: null });
    return wasFading;
  }

  smartFadeOut(bars = 4): void {
    if (!this.track || !this.state.playing || this.state.fading === "out") return;
    this.cancelFade();
    this.resetAutomation();
    const t0 = Math.max(this.engine.now, this.timeAt(this.nextDownbeat(this.position(this.engine.now + 0.08))));
    const bar = this.barLength();
    const dur = bars * bar;
    const end = t0 + dur;
    const echoPeak = t0 + Math.max(bar * 0.5, dur - bar * 0.75);

    this.echoDelay.delayTime.setValueAtTime(Math.min(3.9, (bar / 4) * 0.75), t0);
    this.autoLow.gain.setValueAtTime(0, t0);
    this.autoLow.gain.linearRampToValueAtTime(-24, t0 + Math.min(dur, bar * 1.5));
    this.autoHigh.gain.setValueAtTime(0, t0);
    this.autoHigh.gain.linearRampToValueAtTime(-10, end);
    this.autoHP.frequency.setValueAtTime(10, t0);
    this.autoHP.frequency.exponentialRampToValueAtTime(1600, end);
    this.echoSend.gain.setValueAtTime(0, t0);
    this.echoSend.gain.linearRampToValueAtTime(0.65, echoPeak);
    this.echoSend.gain.linearRampToValueAtTime(0, end);
    this.echoFeedback.gain.setValueAtTime(0.45, t0);
    this.echoFeedback.gain.linearRampToValueAtTime(0, end);
    this.reverbSend.gain.setValueAtTime(0, t0);
    this.reverbSend.gain.linearRampToValueAtTime(0.55, echoPeak);
    this.reverbSend.gain.linearRampToValueAtTime(0, end);
    this.mix.gain.setValueAtTime(1, t0);
    this.mix.gain.linearRampToValueAtTime(0.6, t0 + dur * 0.45);
    this.mix.gain.linearRampToValueAtTime(0.001, end);

    this.store.set({ fading: "out" });
    const token = this.fadeToken;
    const ms = Math.max(50, (end - this.engine.now) * 1000 + 80);
    this.fadeTimer = window.setTimeout(() => {
      if (this.fadeToken !== token || this.state.fading !== "out") return;
      this.fadeTimer = null;
      this.pause();
    }, ms);
  }

  smartFadeIn(other?: Deck, bars = 4): void {
    if (!this.track || this.state.playing) return;
    this.cancelFade();
    this.resetAutomation();
    this.mix.gain.setValueAtTime(0.01, this.engine.now);
    if (other?.playing) this.playSynced(other);
    else this.play();
    if (!this.state.playing) {
      this.resetAutomation();
      return;
    }

    const t0 = this.seg.ctx;
    const bar = this.barLength();
    const dur = bars * bar;
    const end = t0 + dur;
    this.mix.gain.cancelScheduledValues(t0);
    this.mix.gain.setValueAtTime(0.01, t0);
    this.mix.gain.linearRampToValueAtTime(0.6, t0 + dur * 0.5);
    this.mix.gain.linearRampToValueAtTime(1, end);
    this.autoLow.gain.setValueAtTime(-18, t0);
    this.autoLow.gain.setValueAtTime(-18, t0 + Math.min(dur, bar * 2));
    this.autoLow.gain.linearRampToValueAtTime(0, t0 + Math.min(dur, bar * 3));
    this.autoHP.frequency.setValueAtTime(280, t0);
    this.autoHP.frequency.exponentialRampToValueAtTime(10, end);

    this.store.set({ fading: "in" });
    const token = this.fadeToken;
    const ms = Math.max(50, (end - this.engine.now) * 1000 + 60);
    this.fadeTimer = window.setTimeout(() => {
      if (this.fadeToken !== token) return;
      this.fadeTimer = null;
      this.resetAutomation();
      this.store.set({ fading: null });
    }, ms);
  }

  private killSource(): void {
    if (this.source) {
      this.source.onended = null;
      try {
        this.source.stop();
      } catch {
        /* not started */
      }
      this.source.disconnect();
      this.source = null;
    }
  }

  private armEnded(): void {
    const src = this.source;
    if (!src) return;
    src.onended = () => {
      if (this.source !== src) return;
      this.source = null;
      const wasFading = this.cancelFade();
      this.anchor(this.engine.now, this.state.duration, this.state.rate, true);
      this.stopClock();
      if (wasFading) this.resetAutomation();
      this.store.set({ playing: false });
      this.onEnded?.();
    };
  }
}

/** Peak per bucket for wavesurfer (mono mixdown). */
export function computePeaks(buf: AudioBuffer, buckets: number): Float32Array[] {
  const chans = Array.from({ length: buf.numberOfChannels }, (_, i) => buf.getChannelData(i));
  const len = buf.length;
  const size = Math.max(1, Math.floor(len / buckets));
  const out = new Float32Array(buckets);
  for (let b = 0; b < buckets; b++) {
    let peak = 0;
    const start = b * size;
    const end = Math.min(len, start + size);
    for (let i = start; i < end; i += 4) {
      let s = 0;
      for (const c of chans) s += c[i];
      s = Math.abs(s / chans.length);
      if (s > peak) peak = s;
    }
    out[b] = peak;
  }
  return [out];
}

/**
 * Compute linear trim gain to bring a track to -14.0 dBFS target RMS.
 * Uses backend `loudness_db` (p75 RMS) when present, or scans the decoded AudioBuffer directly.
 */
export function computeAutoGain(buf: AudioBuffer, loudnessDb?: number | null): number {
  const TARGET_DB = -14.0;
  let measuredDb: number | null =
    loudnessDb !== null && loudnessDb !== undefined && Number.isFinite(loudnessDb) ? loudnessDb : null;
  if (measuredDb === null) {
    const chans = Array.from({ length: buf.numberOfChannels }, (_, i) => buf.getChannelData(i));
    const len = buf.length;
    const win = Math.max(1, Math.floor(buf.sampleRate * 0.5));
    const dbSamples: number[] = [];
    for (let start = 0; start < len; start += win) {
      const end = Math.min(len, start + win);
      let sumSq = 0;
      let count = 0;
      for (let i = start; i < end; i += 16) {
        let s = 0;
        for (const c of chans) s += c[i];
        s /= chans.length;
        sumSq += s * s;
        count++;
      }
      if (count > 0) {
        const rms = Math.sqrt(sumSq / count);
        const db = 20 * Math.log10(rms + 1e-9);
        if (db > -60) dbSamples.push(db);
      }
    }
    if (dbSamples.length > 0) {
      dbSamples.sort((a, b) => a - b);
      measuredDb = dbSamples[Math.min(dbSamples.length - 1, Math.floor(dbSamples.length * 0.75))];
    }
  }
  if (measuredDb === null) return 1;
  const linear = Math.pow(10, (TARGET_DB - measuredDb) / 20);
  return Math.max(0.45, Math.min(1.35, linear));
}
