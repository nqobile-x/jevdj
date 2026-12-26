/**
 * Records the master output to a 24-bit PCM WAV (lossless). An AudioWorklet taps the float
 * signal; samples are packed to 24-bit on the main thread. Every few seconds the packed audio moves
 * into a Blob, which the browser can keep on disk, so an hour-long set does not sit in memory.
 *
 * The file also carries a small "nqdj" chunk listing the mixes in it. Players skip it; NQ DJ reads it
 * back to learn how that set was mixed (readTape).
 */

import type { Engine } from "./engine";

const WORKLET = `
class TapProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size = 8192; this.fill = 0; this.bufs = null; this.on = true;
    this.port.onmessage = (e) => { if (e.data === "stop") { this.flush(); this.port.postMessage("done"); this.on = false; } };
  }
  flush() {
    if (this.bufs && this.fill > 0) {
      const out = this.bufs.map((b) => b.slice(0, this.fill));
      this.port.postMessage(out, out.map((b) => b.buffer));
    }
    this.fill = 0;
  }
  process(inputs) {
    const input = inputs[0];
    if (!this.on) return false;
    if (!input || input.length === 0) return true;
    if (!this.bufs) this.bufs = [new Float32Array(this.size), new Float32Array(this.size)];
    const n = input[0].length;
    for (let c = 0; c < 2; c++) this.bufs[c].set(input[Math.min(c, input.length - 1)], this.fill);
    this.fill += n;
    if (this.fill + n > this.size) this.flush();
    return true;
  }
}
registerProcessor("nqdj-tap", TapProcessor);
`;

const CHUNKS_PER_BLOB = 100; // about 19 s, 5 MB
const TAPE_ID = "nqdj";

/** What a recording remembers about its mixes, so it can teach them later. */
export interface MixTape {
  v: number;
  id: string;
  mixes: { style: string; genre: string | null; title: string | null; artist: string | null }[];
  params: Record<string, Record<string, number>>;
}

export class MixRecorder {
  private node: AudioWorkletNode | null = null;
  private chunks: Uint8Array[] = []; // the last few seconds
  private saved: Blob[] = []; // everything before them
  private frames = 0;
  private loaded = false;
  private onDone: (() => void) | null = null;
  startedAt = 0;

  constructor(private engine: Engine) {}

  get recording(): boolean {
    return this.node !== null;
  }

  get seconds(): number {
    return this.frames / this.engine.ctx.sampleRate;
  }

  get bytes(): number {
    return this.frames * 6;
  }

  async start(): Promise<void> {
    if (this.node) return;
    const ctx = this.engine.ctx;
    if (!this.loaded) {
      const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
      await ctx.audioWorklet.addModule(url);
      URL.revokeObjectURL(url);
      this.loaded = true;
    }
    this.chunks = [];
    this.saved = [];
    this.frames = 0;
    const node = new AudioWorkletNode(ctx, "nqdj-tap", {
      numberOfInputs: 1, numberOfOutputs: 0, channelCount: 2, channelCountMode: "explicit",
    });
    node.port.onmessage = (e: MessageEvent<Float32Array[] | "done">) => {
      if (e.data === "done") this.onDone?.(); // the worklet has sent its last chunk
      else this.push(e.data);
    };
    this.engine.output.connect(node);
    this.node = node;
    this.startedAt = Date.now();
  }

  private push([l, r]: Float32Array[]): void {
    const n = l.length;
    const out = new Uint8Array(n * 6);
    let o = 0;
    for (let i = 0; i < n; i++) {
      for (const s of [l[i], r[i]]) {
        const v = Math.max(-1, Math.min(1, s));
        const x = Math.round(v < 0 ? v * 0x800000 : v * 0x7fffff);
        out[o++] = x & 0xff;
        out[o++] = (x >> 8) & 0xff;
        out[o++] = (x >> 16) & 0xff;
      }
    }
    this.chunks.push(out);
    if (this.chunks.length >= CHUNKS_PER_BLOB) this.pack();
    this.frames += n;
  }

  private pack(): void {
    this.saved.push(new Blob(this.chunks as BlobPart[]));
    this.chunks = [];
  }

  /** Stop and return the WAV file, with the list of its mixes inside when there is one. */
  async stop(tape?: MixTape | null): Promise<Blob | null> {
    const node = this.node;
    if (!node) return null;
    // Wait for the worklet's "done" marker. Resolving on the next message of any kind (as before)
    // could be an ordinary chunk already in flight, which cut the last ~0.2 s off the recording.
    await new Promise<void>((resolve) => {
      this.onDone = resolve;
      node.port.postMessage("stop");
      setTimeout(resolve, 1000);
    });
    this.onDone = null;
    this.engine.output.disconnect(node);
    this.node = null;
    this.pack();
    const extra = tape?.mixes.length ? tapeChunk(tape) : null;
    const blob = new Blob(
      [wavHeader(this.frames, this.engine.ctx.sampleRate, extra?.byteLength ?? 0), ...this.saved, ...(extra ? [extra] : [])],
      { type: "audio/wav" });
    this.saved = [];
    return blob;
  }
}

function tapeChunk(tape: MixTape): ArrayBuffer {
  const json = new TextEncoder().encode(JSON.stringify(tape));
  const buf = new ArrayBuffer(8 + json.length + (json.length % 2)); // chunks start on even bytes
  const bytes = new Uint8Array(buf);
  bytes.set(new TextEncoder().encode(TAPE_ID), 0);
  new DataView(buf).setUint32(4, json.length, true);
  bytes.set(json, 8);
  return buf;
}

/** The list of mixes inside a recording made here, or null for any other file. Never loads the audio. */
export async function readTape(file: Blob): Promise<MixTape | null> {
  const text = async (from: number, to: number) => new TextDecoder().decode(await file.slice(from, to).arrayBuffer());
  if ((await text(0, 4)) !== "RIFF" || (await text(8, 12)) !== "WAVE") return null;
  for (let at = 12; at + 8 <= file.size;) {
    const id = await text(at, at + 4);
    const size = new DataView(await file.slice(at + 4, at + 8).arrayBuffer()).getUint32(0, true);
    if (id === TAPE_ID) {
      if (size > 2_000_000) return null;
      try {
        const tape = JSON.parse(await text(at + 8, at + 8 + size)) as MixTape;
        return tape.id && Array.isArray(tape.mixes) ? tape : null;
      } catch {
        return null;
      }
    }
    at += 8 + size + (size % 2);
  }
  return null;
}

function wavHeader(frames: number, sampleRate: number, extraBytes = 0): ArrayBuffer {
  const channels = 2;
  const bytesPerSample = 3;
  const dataSize = frames * channels * bytesPerSample;
  const buf = new ArrayBuffer(44);
  const v = new DataView(buf);
  const str = (o: number, s: string) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF");
  v.setUint32(4, 36 + dataSize + extraBytes, true);
  str(8, "WAVE");
  str(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, channels, true);
  v.setUint32(24, sampleRate, true);
  v.setUint32(28, sampleRate * channels * bytesPerSample, true);
  v.setUint16(32, channels * bytesPerSample, true);
  v.setUint16(34, 24, true);
  str(36, "data");
  v.setUint32(40, dataSize, true);
  return buf;
}
