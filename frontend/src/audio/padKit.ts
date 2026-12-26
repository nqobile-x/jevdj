/**
 * Plays the soundboard's real sounds (made by the backend's pad kit, some from the owner's FL Studio).
 * Every pad has several versions and never plays the same one twice in a row. Build-ups finish exactly on
 * a downbeat, drums and stabs follow the song's key, and percussion locks to its beat.
 */

import { api } from "../api";
import type { PadClip } from "../types";
import type { Deck } from "./deck";
import type { Engine } from "./engine";
import type { SoundPadId } from "./soundboard";

export type Moment = "pre_mix" | "peak_phrase" | "drop_hit";

export interface PadHit {
  at: number; // context time of the next grid point
  beat: number; // seconds per beat of the live song, as it is playing
  live: Deck | null;
  moment?: Moment;
  landAt?: number; // where a build-up should end, when AUTO knows (the mix point)
  piano: boolean;
}

/** Pitch class (0 = C) of a Camelot key's root. */
export function rootOf(camelot: string | null | undefined): number | null {
  const m = /^(\d{1,2})([AB])$/.exec(camelot ?? "");
  if (!m) return null;
  const steps = Number(m[1]) - 8;
  return (((m[2] === "A" ? 9 : 0) + steps * 7) % 12 + 12) % 12;
}

/** Shortest way in semitones from one pitch class to another. */
export function shiftTo(from: number, to: number): number {
  return ((((to - from + 6) % 12) + 12) % 12) - 6;
}

const semis = (n: number) => 2 ** (n / 12);

/** [beat, semitones above the root, level] */
const LOG_LINES: [number, number, number][][] = [
  [[0, 0, 1], [0.75, 0, 0.8], [1.5, 3, 0.95], [2, 0, 0.9], [2.75, -2, 1], [3.5, 0, 0.85]],
  [[0, 0, 1], [0.5, 0, 0.7], [1.25, 7, 0.85], [1.75, 5, 0.9], [2.5, 3, 0.95], [3.25, 0, 1]],
  [[0, 0, 1], [1, 0, 0.75], [1.25, 0, 0.75], [1.5, 0, 0.8], [2.25, 3, 0.95], [3, -2, 0.95], [3.5, 0, 1]],
];
/** [beat, which clip, level]: clips are 0/2 bells, 1/3 congas */
const PERC_LINES: [number, number, number][][] = [
  [[0, 0, 0.8], [0.75, 1, 0.9], [1.5, 0, 0.7], [2, 3, 0.9], [2.5, 1, 0.8], [3, 0, 0.7], [3.25, 3, 0.8], [3.75, 1, 1]],
  [[0, 1, 1], [0.5, 3, 0.7], [0.75, 3, 0.8], [1.5, 1, 0.9], [2.25, 2, 0.6], [2.5, 1, 0.9], [3, 3, 0.8], [3.5, 3, 0.9], [3.75, 1, 1]],
];
const STAB_LINES: number[][] = [[0], [0, 0.75, 1.5], [0, 1.5]];
/** [beat, speed, level] of a short scratch */
const SCRATCH_LINES: [number, number, number][][] = [
  [[0, 1.4, 0.8], [0.25, 0.9, 0.8], [0.5, 1.6, 0.9], [1, 1.1, 1]],
  [[0, 1, 0.9], [0.5, 1.5, 0.8], [0.75, 1.5, 0.8], [1, 0.8, 1], [1.5, 1.7, 0.9]],
];

const GAIN: Partial<Record<SoundPadId, number>> = {
  air_horn: 0.8, dub_siren: 0.75, whistle: 0.9, laser: 0.75, sub_drop: 1, riser: 0.85, crash: 0.8, scratch: 1,
  shout: 1.25, reverse: 0.85, stab: 0.9, synth_drop: 0.85, crowd: 0.7,
};
/** These get the soundboard's echo; the rest stay dry so the mix keeps its punch. */
const ECHO = new Set<SoundPadId>(["air_horn", "whistle", "laser", "shout", "stab", "scratch"]);
const KEEP = 40;

export class PadKit {
  private clips: Partial<Record<SoundPadId, PadClip[]>> = {};
  private ready = new Map<string, AudioBuffer>();
  private loading = new Set<string>();
  private last = new Map<string, number>();
  private line = 0;
  private building: { src: AudioBufferSourceNode; gain: GainNode }[] = [];

  constructor(private engine: Engine, private wet: AudioNode) {
    void this.load();
  }

  private async load(tries = 5): Promise<void> {
    try {
      this.clips = (await api.padKit()).pads;
      for (const list of Object.values(this.clips)) for (const c of list.slice(0, 2)) await this.fetch(c);
      for (const pad of ["claps", "perc", "scratch"] as const) for (const c of this.clips[pad] ?? []) await this.fetch(c);
    } catch {
      if (tries > 0) window.setTimeout(() => void this.load(tries - 1), 8000);
    }
  }

  private async fetch(c: PadClip): Promise<void> {
    if (this.ready.has(c.url) || this.loading.has(c.url)) return;
    this.loading.add(c.url);
    try {
      const r = await fetch(c.url);
      if (!r.ok) return;
      this.ready.set(c.url, await this.engine.ctx.decodeAudioData(await r.arrayBuffer()));
      while (this.ready.size > KEEP) this.ready.delete(this.ready.keys().next().value!);
    } catch {
      /* the pad falls back to its built-in sound */
    } finally {
      this.loading.delete(c.url);
    }
  }

  has(pad: SoundPadId): boolean {
    return !!this.clips[pad]?.length;
  }

  /** A version that suits the moment and is not the one that just played. */
  private pick(pad: SoundPadId, moment?: Moment): { clip: PadClip; buffer: AudioBuffer } | null {
    const all = this.clips[pad] ?? [];
    const suits = moment ? all.filter((c) => !c.when || c.when.includes(moment)) : all;
    const pool = suits.length ? suits : all;
    const fresh = pool.filter((c) => this.ready.has(c.url));
    const usable = fresh.length ? fresh : all.filter((c) => this.ready.has(c.url));
    if (!usable.length) {
      for (const c of pool.slice(0, 2)) void this.fetch(c);
      return null;
    }
    const oldest = [...usable].sort((a, b) => (this.last.get(a.url) ?? 0) - (this.last.get(b.url) ?? 0));
    const among = oldest.slice(0, Math.max(1, Math.ceil(oldest.length / 2)));
    const clip = among[Math.floor(Math.random() * among.length)];
    this.last.set(clip.url, performance.now());
    // Have another version waiting for the next press.
    const next = pool.filter((c) => !this.ready.has(c.url));
    if (next.length) void this.fetch(next[Math.floor(Math.random() * next.length)]);
    const buffer = this.ready.get(clip.url)!;
    this.ready.delete(clip.url); // re-insert: most recently used last
    this.ready.set(clip.url, buffer);
    return { clip, buffer };
  }

  private one(buffer: AudioBuffer, at: number, level: number, to: AudioNode, rate = 1, offset = 0): { src: AudioBufferSourceNode; gain: GainNode } {
    const src = new AudioBufferSourceNode(this.engine.ctx, { buffer, playbackRate: rate });
    const gain = new GainNode(this.engine.ctx, { gain: level });
    src.connect(gain).connect(to);
    src.start(Math.max(at, this.engine.now), offset);
    src.onended = () => { src.disconnect(); gain.disconnect(); };
    return { src, gain };
  }

  /** The downbeat a build-up ends on: the mix point if AUTO gave one, else the first one far enough away. */
  private landing(h: PadHit, minBeats: number): number {
    const now = this.engine.now;
    if (h.landAt && h.landAt - now > 1) return h.landAt;
    if (h.live?.playing && h.live.track) {
      const from = h.live.position() + minBeats * h.live.beatPeriod;
      const t = h.live.timeAt(h.live.nextDownbeat(from));
      if (t > now + 0.3) return t;
    }
    return h.at + Math.max(4, minBeats) * h.beat;
  }

  /** Sweep whose last sample lands on `end`. */
  private sweepInto(buffer: AudioBuffer, end: number, level: number): void {
    for (const b of this.building) { // a second press replaces the first build-up
      b.gain.gain.setTargetAtTime(0, this.engine.now, 0.03);
      try { b.src.stop(this.engine.now + 0.2); } catch { /* already over */ }
    }
    const start = Math.max(this.engine.now + 0.01, end - buffer.duration);
    const b = this.one(buffer, start, 0, this.engine.master, 1, Math.max(0, buffer.duration - (end - start)));
    b.gain.gain.setValueAtTime(0, start);
    b.gain.gain.linearRampToValueAtTime(level, start + 0.08);
    this.building = [b];
  }

  private crashOn(at: number, level: number): void {
    const c = this.pick("crash");
    if (c) this.building.push(this.one(c.buffer, at, level, this.engine.master));
  }

  /** Play a pad. Returns what it played, or null when its sounds are not here (yet). */
  play(pad: SoundPadId, h: PadHit): string | null {
    const out = ECHO.has(pad) ? this.wet : this.engine.master;
    const level = GAIN[pad] ?? 0.85;
    const root = rootOf(h.live?.track?.camelot);
    const line = this.line++;

    if (pad === "perc") {
      const set = (this.clips.perc ?? []).map((c) => this.ready.get(c.url));
      if (!set.length || set.some((b) => !b)) return null;
      for (const [b, i, v] of PERC_LINES[h.piano ? 1 : line % 2]) this.one(set[i % set.length]!, h.at + b * h.beat, v * 0.6, out);
      return h.piano ? "congas" : "bells";
    }
    if (pad === "scratch") {
      const needle = this.clips.scratch?.find((c) => c.name === "needle");
      const short = needle && this.ready.get(needle.url);
      if (short && line % 2) {
        for (const [b, rate, v] of SCRATCH_LINES[(line >> 1) % SCRATCH_LINES.length]) this.one(short, h.at + b * h.beat, v * 0.95, out, rate);
        return "wicka-wicka";
      }
    }
    const got = this.pick(pad, h.moment);
    if (!got) return null;
    const { clip, buffer } = got;

    switch (pad) {
      case "riser":
      case "reverse": {
        const end = this.landing(h, pad === "riser" ? 6 : 3);
        this.sweepInto(buffer, end, level);
        this.crashOn(end, pad === "riser" ? 0.7 : 0.45);
        break;
      }
      case "claps": {
        const end = this.landing(h, 4);
        const beats = Math.min(8, Math.max(2, Math.round((end - h.at) / h.beat)));
        for (let left = beats; left > 0.01;) {
          const v = 0.45 + 0.5 * (1 - left / beats);
          this.one(buffer, end - left * h.beat, v, this.engine.master, 1 + 0.12 * (1 - left / beats));
          left -= left > beats / 2 ? 1 : left > 1 ? 0.5 : 0.25; // every beat, then twice as fast, then a roll
        }
        this.building = [];
        this.crashOn(end, 0.55);
        break;
      }
      case "log_drum": {
        const tune = root === null ? 0 : shiftTo(0, root);
        for (const [b, up, v] of LOG_LINES[line % LOG_LINES.length]) {
          this.one(buffer, h.at + b * h.beat, v * 0.85, this.engine.master, semis(tune + up));
        }
        break;
      }
      case "stab": {
        const rate = root === null || clip.root == null ? 1 : semis(shiftTo(clip.root, root));
        for (const b of STAB_LINES[line % STAB_LINES.length]) this.one(buffer, h.at + b * h.beat, level, out, rate);
        break;
      }
      default:
        this.one(buffer, h.at, level, out);
        if (h.moment === "drop_hit" && pad === "shout") this.crashOn(h.at, 0.45);
    }
    return clip.name;
  }
}
