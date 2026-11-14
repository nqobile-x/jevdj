/**
 * Master audio graph.
 *
 *   deck A ─┐
 *           ├─> musicBus (voice ducking) ─> master ─> safety limiter ─> analyser ─> monitor (volume) ─> speakers
 *   deck B ─┘                                  ^                          └─> recorder tap
 *   DJ voice ──────────────────────────────────┘
 *
 * Everything runs in 32-bit float. The limiter only acts above -0.3 dBFS, so a mix at sane levels
 * passes through untouched and lossless sources stay lossless until the output device.
 */

export const DUCK_DB = -8;

/**
 * SOUND profiles: tune the output for what you are listening on. They sit after the recorder tap,
 * so recordings are always the untouched master. FLAT bypasses the tone stage completely
 * (bit-for-bit the 32-bit float master: lossless sources stay lossless to the output device).
 */
export type SoundProfile = "flat" | "headphones" | "small" | "big" | "night";
export const SOUND_PROFILES: { id: SoundProfile; label: string; tip: string }[] = [
  { id: "flat", label: "FLAT", tip: "Lossless: no processing at all. Best on studio monitors, a DAC or a good hi-fi" },
  { id: "headphones", label: "PHONES", tip: "Headphones / earbuds: a little sub warmth and air, as they roll off at both ends" },
  { id: "small", label: "LAPTOP", tip: "Laptop, phone and small Bluetooth speakers: removes sub-bass they cannot play (cleaner, louder), adds warmth and presence" },
  { id: "big", label: "BIG", tip: "PA, party speakers, car: deeper lows and crisp highs for big rooms" },
  { id: "night", label: "NIGHT", tip: "Late night: softer bass and highs so it does not carry through walls" },
];
// [high-pass Hz, low shelf Hz, dB, mid peak Hz, dB, high shelf Hz, dB]
const TONE: Record<Exclude<SoundProfile, "flat">, [number, number, number, number, number, number, number]> = {
  headphones: [18, 85, 2.5, 3000, 0, 10000, 1.5],
  small: [105, 230, 3, 2800, 2, 9000, 2.5],
  big: [28, 70, 4, 400, -1, 9500, 2],
  night: [35, 120, -5, 1200, 0, 8000, -2.5],
};

export class Engine {
  readonly ctx: BaseAudioContext; // AudioContext live, OfflineAudioContext for pre-listening
  readonly musicBus: GainNode;
  readonly master: GainNode;
  readonly limiter: DynamicsCompressorNode;
  readonly analyser: AnalyserNode;
  /** Speaker volume. Sits after the recorder tap and the VU meter, so recordings stay at full level. */
  readonly monitor: GainNode;
  private tone: { hp: BiquadFilterNode; low: BiquadFilterNode; mid: BiquadFilterNode; high: BiquadFilterNode; guard: DynamicsCompressorNode } | null = null;
  private sound: SoundProfile = "flat";
  readonly output: AudioNode;
  /** Shared reverb (decks send into it) for wash-outs. */
  readonly reverb: ConvolverNode;
  private noise: AudioBuffer;

  constructor(sampleRateOrCtx: number | BaseAudioContext = 44100) {
    this.ctx = typeof sampleRateOrCtx === "number"
      ? new AudioContext({ latencyHint: "playback", sampleRate: sampleRateOrCtx })
      : sampleRateOrCtx;
    this.musicBus = new GainNode(this.ctx, { gain: 1 });
    this.master = new GainNode(this.ctx, { gain: 0.9 });
    this.limiter = new DynamicsCompressorNode(this.ctx, {
      threshold: -0.3, knee: 0, ratio: 20, attack: 0.001, release: 0.08,
    });
    this.analyser = new AnalyserNode(this.ctx, { fftSize: 2048, smoothingTimeConstant: 0.6 });
    this.monitor = new GainNode(this.ctx, { gain: 1 });
    this.musicBus.connect(this.master).connect(this.limiter).connect(this.analyser).connect(this.monitor).connect(this.ctx.destination);
    this.output = this.analyser;

    this.reverb = new ConvolverNode(this.ctx, { buffer: impulse(this.ctx, 3.2, 2.2) });
    this.reverb.connect(new GainNode(this.ctx, { gain: 0.7 })).connect(this.musicBus);
    this.noise = noiseBuffer(this.ctx, 2);
  }

  /** Noise riser: band-passed white noise sweeping up over `seconds`, cut dead at the end. */
  riser(at: number, seconds: number, level = 0.22): void {
    const src = new AudioBufferSourceNode(this.ctx, { buffer: this.noise, loop: true });
    const bp = new BiquadFilterNode(this.ctx, { type: "bandpass", frequency: 300, Q: 1.8 });
    const g = new GainNode(this.ctx, { gain: 0 });
    src.connect(bp).connect(g).connect(this.musicBus);
    bp.frequency.setValueAtTime(300, at);
    bp.frequency.exponentialRampToValueAtTime(9000, at + seconds);
    g.gain.setValueAtTime(0, at);
    g.gain.linearRampToValueAtTime(level, at + seconds * 0.95);
    g.gain.setValueAtTime(level, at + seconds - 0.01);
    g.gain.linearRampToValueAtTime(0, at + seconds);
    src.start(at);
    src.stop(at + seconds + 0.05);
    src.onended = () => src.disconnect();
  }

  async resume(): Promise<void> {
    if (this.ctx instanceof AudioContext && this.ctx.state !== "running") await this.ctx.resume();
  }

  get now(): number {
    return this.ctx.currentTime;
  }

  /** Output tuning for the device you are listening on (see SOUND_PROFILES). */
  setSound(profile: SoundProfile): void {
    if (profile === this.sound) return;
    const ctx = this.ctx;
    if (profile === "flat") {
      if (this.tone) {
        this.analyser.disconnect(this.tone.hp);
        this.tone.guard.disconnect();
      }
      this.analyser.connect(this.monitor);
      this.sound = "flat";
      return;
    }
    if (!this.tone) {
      // Built on first use. The guard catches the extra level an EQ boost can add (it is idle below -1 dBFS).
      this.tone = {
        hp: new BiquadFilterNode(ctx, { type: "highpass", frequency: 20, Q: 0.707 }),
        low: new BiquadFilterNode(ctx, { type: "lowshelf", frequency: 100 }),
        mid: new BiquadFilterNode(ctx, { type: "peaking", frequency: 2500, Q: 0.8 }),
        high: new BiquadFilterNode(ctx, { type: "highshelf", frequency: 9000 }),
        guard: new DynamicsCompressorNode(ctx, { threshold: -1, knee: 0, ratio: 20, attack: 0.001, release: 0.1 }),
      };
      this.tone.hp.connect(this.tone.low).connect(this.tone.mid).connect(this.tone.high).connect(this.tone.guard);
    }
    const [hp, lowF, lowG, midF, midG, highF, highG] = TONE[profile];
    const t = this.now;
    const set = (p: AudioParam, v: number) => p.setTargetAtTime(v, t, 0.03);
    set(this.tone.hp.frequency, hp);
    set(this.tone.low.frequency, lowF);
    set(this.tone.low.gain, lowG);
    set(this.tone.mid.frequency, midF);
    set(this.tone.mid.gain, midG);
    set(this.tone.high.frequency, highF);
    set(this.tone.high.gain, highG);
    if (this.sound === "flat") {
      this.analyser.disconnect(this.monitor);
      this.analyser.connect(this.tone.hp);
      this.tone.guard.connect(this.monitor);
    }
    this.sound = profile;
  }

  /** Speaker volume 0..1 (squared, so the slider feels even). */
  setVolume(v: number): void {
    const x = Math.min(1, Math.max(0, v));
    this.monitor.gain.setTargetAtTime(x * x, this.now, 0.015);
  }

  /** Drop the music by DUCK_DB for `seconds`, starting at `at` (context time). */
  duck(at: number, seconds: number, fade = 0.25): void {
    const g = this.musicBus.gain;
    const low = Math.pow(10, DUCK_DB / 20);
    g.cancelScheduledValues(at);
    g.setValueAtTime(g.value, at);
    g.linearRampToValueAtTime(low, at + fade);
    g.setValueAtTime(low, at + fade + seconds);
    g.linearRampToValueAtTime(1, at + fade * 2 + seconds);
  }

  duckOn(): void {
    const t = this.now;
    this.musicBus.gain.cancelScheduledValues(t);
    this.musicBus.gain.setTargetAtTime(Math.pow(10, DUCK_DB / 20), t, 0.08);
  }

  duckOff(): void {
    const t = this.now;
    this.musicBus.gain.cancelScheduledValues(t);
    this.musicBus.gain.setTargetAtTime(1, t, 0.15);
  }

  /** Peak level of the master output, 0..1, for the VU meter. */
  level(buf = new Float32Array(1024)): number {
    this.analyser.getFloatTimeDomainData(buf);
    let peak = 0;
    for (let i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i]));
    return peak;
  }
}

/** Synthetic stereo reverb impulse: decaying noise, a bit darker at the tail. */
function impulse(ctx: BaseAudioContext, seconds: number, decay: number): AudioBuffer {
  const len = Math.floor(ctx.sampleRate * seconds);
  const buf = ctx.createBuffer(2, len, ctx.sampleRate);
  for (let c = 0; c < 2; c++) {
    const d = buf.getChannelData(c);
    let lp = 0;
    for (let i = 0; i < len; i++) {
      const t = i / len;
      lp += ((Math.random() * 2 - 1) - lp) * (0.9 - 0.7 * t);
      d[i] = lp * Math.pow(1 - t, decay);
    }
  }
  return buf;
}

function noiseBuffer(ctx: BaseAudioContext, seconds: number): AudioBuffer {
  const buf = ctx.createBuffer(1, Math.floor(ctx.sampleRate * seconds), ctx.sampleRate);
  const d = buf.getChannelData(0);
  for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  return buf;
}
