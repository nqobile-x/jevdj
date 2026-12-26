/**
 * Hands-free listening: records one thing the listener says and stops by itself when they do.
 * Used by the conversation mode in AskDJ, so nobody has to hold a button while a mix is playing.
 */

const POLL_MS = 50;
const CALIBRATE_MS = 400; // how loud the room (and the ducked music) is before anyone talks
const SPEECH_MS = 180; // this much sound above the room counts as talking, a clap does not
const END_SILENCE_MS = 1000; // a pause this long means they are done
const GIVE_UP_MS = 12_000; // nobody talked: end the conversation instead of listening forever
const MAX_MS = 20_000;
const FLOOR = 0.012; // quietest level that can be a voice at normal mic gain
const OVER_ROOM = 2.2; // how much louder than the room a voice is

export type GateState = "calibrating" | "waiting" | "talking" | "done" | "nobody";

/** Decides from loudness alone when someone starts and stops talking. No audio or DOM in here. */
export class VoiceGate {
  private start: number | null = null;
  private last = 0;
  private room: number[] = [];
  private threshold = FLOOR;
  private loudMs = 0;
  private quietMs = 0;
  state: GateState = "calibrating";

  push(level: number, now: number): GateState {
    if (this.start === null) this.start = this.last = now;
    const dt = now - this.last;
    const age = now - this.start;
    this.last = now;
    if (this.state === "calibrating") {
      this.room.push(level);
      if (age >= CALIBRATE_MS) {
        const sorted = [...this.room].sort((a, b) => a - b);
        // The quiet half of the room: someone who starts talking straight away does not raise the bar.
        this.threshold = Math.max(FLOOR, sorted[Math.floor(sorted.length / 4)] * OVER_ROOM);
        this.state = "waiting";
      }
      return this.state;
    }
    const loud = level > this.threshold;
    if (this.state === "waiting") {
      this.loudMs = loud ? this.loudMs + dt : Math.max(0, this.loudMs - dt);
      if (this.loudMs >= SPEECH_MS) this.state = "talking";
      else if (age >= GIVE_UP_MS) this.state = "nobody";
    } else if (this.state === "talking") {
      this.quietMs = loud ? 0 : this.quietMs + dt;
      if (this.quietMs >= END_SILENCE_MS || age >= MAX_MS) this.state = "done";
    }
    return this.state;
  }
}

/** Record one utterance from an open microphone. Resolves null when nobody talked or `signal` stopped it. */
export async function listenOnce(stream: MediaStream, signal: AbortSignal): Promise<Blob | null> {
  if (signal.aborted) return null;
  const ctx = new AudioContext();
  const analyser = new AnalyserNode(ctx, { fftSize: 1024 });
  const source = ctx.createMediaStreamSource(stream);
  // Voices live between about 150 Hz and 3.5 kHz: kick and bass from the speakers must not trigger it.
  const low = new BiquadFilterNode(ctx, { type: "highpass", frequency: 180 });
  const high = new BiquadFilterNode(ctx, { type: "lowpass", frequency: 3500 });
  source.connect(low).connect(high).connect(analyser);
  await ctx.resume().catch(() => undefined);

  const recorder = new MediaRecorder(stream);
  const chunks: Blob[] = [];
  recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  recorder.start();

  const gate = new VoiceGate();
  const buf = new Float32Array(analyser.fftSize);
  const heard = await new Promise<boolean>((resolve) => {
    const finish = (ok: boolean) => {
      clearInterval(timer);
      signal.removeEventListener("abort", stop);
      resolve(ok);
    };
    const stop = () => finish(false);
    const timer = window.setInterval(() => {
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += v * v;
      const state = gate.push(Math.sqrt(sum / buf.length), performance.now());
      if (state === "done") finish(true);
      else if (state === "nobody") finish(false);
    }, POLL_MS);
    signal.addEventListener("abort", stop);
  });

  const blob = await new Promise<Blob>((resolve) => {
    recorder.onstop = () => resolve(new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
    if (recorder.state === "inactive") resolve(new Blob(chunks));
    else recorder.stop();
  });
  void ctx.close();
  return heard ? blob : null;
}
