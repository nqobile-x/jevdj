import { useEffect, useRef, useState, type ReactNode } from "react";
import { onFrame } from "../frames";
import { api } from "../api";
import type { AutoState } from "../audio/autodj";
import type { Deck } from "../audio/deck";
import type { Engine } from "../audio/engine";
import type { DeckId, TransitionStyle, VideoFxMode, VideoQuality, VideoStatus } from "../types";

interface Props {
  decks: Record<DeckId, Deck>;
  engine: Engine;
  auto: AutoState;
  crossfader: number;
  videoReadyTick: number;
  dj?: ReactNode; // NQ DJ on screen (the avatar), shown when DJ CAM is on
  onError?: (msg: string) => void;
}

type Fx = Exclude<VideoFxMode, "auto">;

const FX_MODES: { id: VideoFxMode; label: string; tip: string }[] = [
  { id: "auto", label: "AUTO FX", tip: "Matches the visual transition to NQ DJ's audio transition style" },
  { id: "fade", label: "FADE", tip: "Clean cross-dissolve: the new video fades in over the old one, no grey dip" },
  { id: "wipe", label: "WIPE", tip: "Neon-edged wipe that slides the new video across" },
  { id: "flash", label: "FLASH", tip: "Hard cut that lands on the next kick, with a strobe flash" },
  { id: "zoom", label: "ZOOM", tip: "Iris opens from the centre while the new video settles in" },
  { id: "split", label: "SPLIT", tip: "Both videos side by side through the blend" },
  { id: "glitch", label: "GLITCH", tip: "Bass-driven slice and shake glitch for spinbacks and brakes" },
  { id: "blur", label: "BLUR", tip: "Focus pull: the old video melts out of focus as the new one sharpens in" },
  { id: "push", label: "PUSH", tip: "The new video pushes the old one off the screen" },
  { id: "spin", label: "SPIN", tip: "The new video spins and grows in from the centre" },
  { id: "strobe", label: "STROBE", tip: "Flicks between both videos on every kick through the blend, then lands" },
  { id: "blinds", label: "BLINDS", tip: "Venetian-blind bars open the new video in, in time with the mix" },
];

const QUALITIES: { q: VideoQuality; label: string; tip: string }[] = [
  { q: 480, label: "480p", tip: "Data saver: about 10 MB per music video" },
  { q: 720, label: "720p HD", tip: "HD: about 25 MB per music video" },
  { q: 1080, label: "1080p FHD", tip: "Full HD: about 50 MB per music video" },
  { q: 1440, label: "1440p QHD", tip: "Quad HD (VP9): about 110 MB per music video - needs a strong connection" },
  { q: 2160, label: "4K", tip: "4K (VP9): about 250 MB per music video - big screens and fibre only" },
];

const PREF_Q = "nqdj.videoQuality";
const PREF_DJ = "nqdj.videoDjCam";
const PREF_OFFSETS = "nqdj.videoNudges"; // per track and video; replaces videoOffsets from before sound matching
const CAPTION_MS = 7000;
const TITLE_MS = 8000;
const DEMO_MS = 1800; // how long a pressed FX button shows its effect

function fxForAudioStyle(style?: TransitionStyle | null): Fx {
  if (!style) return "fade";
  if (style === "quick_cut") return "flash";
  if (style === "double_drop" || style === "chop") return "strobe";
  if (style === "filter_fade" || style === "breakdown_bridge") return "zoom";
  if (style === "word_play" || style === "stem_mashup") return "split";
  if (style === "tease") return "push";
  if (style === "loop_roll") return "spin";
  if (style === "brake" || style === "rewind" || style === "siren_spin") return "glitch";
  if (style === "log_drum_swap") return "blinds";
  if (style === "smart_transition") return "wipe";
  if (style === "drum_bridge" || style === "echo_out" || style === "wash_out") return "blur";
  return "fade";
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const smooth = (x: number) => { const t = clamp(x, 0, 1); return t * t * (3 - 2 * t); };

function loadOffsets(): Record<string, number> {
  try { return JSON.parse(localStorage.getItem(PREF_OFFSETS) || "{}") as Record<string, number>; } catch { return {}; }
}

/** Where the song sits in its video right now (the server matched them by sound). */
function matchedOffset(st: VideoStatus | null, pos: number): number {
  let off = 0;
  for (const [from, o] of st?.sync ?? []) if (from === 0 || pos >= from) off = o;
  return off;
}

const nudgeKey = (st: VideoStatus | null) => (st ? `${st.track_id}:${st.video_id ?? ""}` : "");

/** One deck's picture. Holds the current video and quietly preloads an HD copy, swapping only once it can play. */
function DeckVideo({ url, register, onDims }: {
  url: string | null;
  register: (main: HTMLVideoElement | null, pending: HTMLVideoElement | null) => void;
  onDims: (w: number, h: number) => void;
}) {
  const [shown, setShown] = useState<string | null>(url);
  const main = useRef<HTMLVideoElement | null>(null);
  const pending = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    if (!url) setShown(null);
    else if (!shown) setShown(url);
  }, [url, shown]);

  const next = url && url !== shown ? url : null;
  useEffect(() => { register(main.current, next ? pending.current : null); });
  // Keyed by URL: when the preloaded copy is promoted, React keeps that same element (no reload, no black frame).
  return (
    <>
      {[shown, next].filter((u): u is string => !!u).map((u) => (
        <video
          key={u}
          ref={(el) => { if (u === shown) main.current = el; else pending.current = el; }}
          className={u === shown ? "video-el" : "video-el video-pending"}
          src={u} muted playsInline preload="auto"
          onLoadedMetadata={(e) => {
            const v = e.currentTarget;
            v.classList.toggle("portrait", v.videoHeight > v.videoWidth); // phone videos: letterbox, don't crop
            if (u === shown) onDims(v.videoWidth, v.videoHeight);
          }}
          onLoadedData={u === next ? (e) => { setShown(u); onDims(e.currentTarget.videoWidth, e.currentTarget.videoHeight); } : undefined}
        />
      ))}
    </>
  );
}

export function VideoStage({ decks, engine, auto, crossfader, videoReadyTick, dj }: Props) {
  const [linkXfade, setLinkXfade] = useState(true);
  const [videoXfade, setVideoXfade] = useState(0);
  const [fxMode, setFxMode] = useState<VideoFxMode>("auto");
  const [fxIntensity, setFxIntensity] = useState(0.75);
  const [blackout, setBlackout] = useState(false);
  const [cinema, setCinema] = useState(false);
  const [quality, setQuality] = useState<VideoQuality>(() => (Number(localStorage.getItem(PREF_Q)) || 720) as VideoQuality);
  const [djCam, setDjCam] = useState(() => localStorage.getItem(PREF_DJ) !== "0");
  const [offsets, setOffsets] = useState<Record<string, number>>(loadOffsets);
  const [vStatus, setVStatus] = useState<Record<DeckId, VideoStatus | null>>({ A: null, B: null });
  const [dims, setDims] = useState<Record<DeckId, { w: number; h: number } | null>>({ A: null, B: null });
  const [caption, setCaption] = useState<string | null>(null);
  const [titleCard, setTitleCard] = useState<{ artist: string; title: string; meta: string; key: number } | null>(null);

  const viewport = useRef<HTMLDivElement>(null);
  const layers = useRef<Record<DeckId, HTMLDivElement | null>>({ A: null, B: null });
  const els = useRef<Record<DeckId, { main: HTMLVideoElement | null; pending: HTMLVideoElement | null }>>({
    A: { main: null, pending: null }, B: { main: null, pending: null },
  });
  const edge = useRef<HTMLDivElement>(null);
  const flash = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const trackAId = decks.A.track?.id ?? null;
  const trackBId = decks.B.track?.id ?? null;
  const demo = useRef<{ fx: Fx; at: number } | null>(null); // a pressed FX button plays once, right away
  const activeFx: Fx = fxMode === "auto" ? fxForAudioStyle(auto.plan?.style) : fxMode;

  // Everything the frame loop reads lives in a ref, so the loop never restarts and React never re-renders per frame.
  const live = useRef({ auto, crossfader, linkXfade, videoXfade, activeFx, fxIntensity, blackout, vStatus, offsets, trackAId, trackBId });
  live.current = { auto, crossfader, linkXfade, videoXfade, activeFx, fxIntensity, blackout, vStatus, offsets, trackAId, trackBId };

  useEffect(() => { localStorage.setItem(PREF_Q, String(quality)); }, [quality]);
  useEffect(() => { localStorage.setItem(PREF_DJ, djCam ? "1" : "0"); }, [djCam]);
  useEffect(() => { localStorage.setItem(PREF_OFFSETS, JSON.stringify(offsets)); }, [offsets]);

  // Fetch (or upgrade to) the music video at the chosen quality whenever a deck loads a track.
  useEffect(() => {
    let alive = true;
    const ensure = async (id: DeckId, tid: number | null) => {
      if (!tid) {
        if (alive) setVStatus((s) => ({ ...s, [id]: null }));
        return;
      }
      try {
        let st = await api.videoStatus(tid, quality);
        if (alive) setVStatus((s) => ({ ...s, [id]: st }));
        const needsFetch = (!st.ready && !st.preparing) || (st.ready && st.quality != null && st.quality !== quality && !st.upgrading);
        if (needsFetch) {
          st = await api.prepareVideo(tid, quality);
          if (alive) setVStatus((s) => ({ ...s, [id]: st }));
        }
      } catch {
        /* the visualizer covers a missing video */
      }
    };
    void ensure("A", trackAId);
    void ensure("B", trackBId);
    return () => { alive = false; };
  }, [trackAId, trackBId, videoReadyTick, quality]);

  useEffect(() => {
    if (!cinema) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setCinema(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cinema]);

  // DJ on screen: the latest voice line as a caption, and a music-TV title card on each new track.
  const voiceText = auto.lastVoice?.text ?? null;
  useEffect(() => {
    if (!voiceText) return;
    setCaption(voiceText);
    const t = window.setTimeout(() => setCaption(null), CAPTION_MS);
    return () => window.clearTimeout(t);
  }, [voiceText]);

  const liveDeckId: DeckId = auto.live ?? (decks.B.playing && !decks.A.playing ? "B" : "A");
  const liveTrack = decks[liveDeckId].track;
  useEffect(() => {
    if (!liveTrack) return;
    setTitleCard({
      artist: liveTrack.artist, title: liveTrack.title, key: liveTrack.id,
      meta: [liveTrack.genre, liveTrack.bpm ? `${liveTrack.bpm.toFixed(0)} BPM` : "", liveTrack.camelot].filter(Boolean).join(" · "),
    });
    const t = window.setTimeout(() => setTitleCard(null), TITLE_MS);
    return () => window.clearTimeout(t);
  }, [liveTrack?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // The frame loop: blend, beat FX, audio-locked sync, visualizer. Writes straight to the DOM.
  useEffect(() => {
    let shownMix = 0; // smoothed 0 = A .. 1 = B (AutoDJ reports progress every 100 ms: we glide between)
    const inVideo: Record<DeckId, boolean> = { A: true, B: true }; // the song is at a part the video has
    let established: DeckId = "A"; // the deck the picture is resting on; the other one comes in over it
    let bassSmooth = 0;
    let bassAvg = 0;
    let cutAt: number | null = null; // FLASH: when the cut fired
    let crossedAt: number | null = null;
    let strobeShow = false; // STROBE: which video the last kick showed
    let lastDraw = 0;
    let bins = new Uint8Array(engine.analyser.frequencyBinCount);

    const sync = (deck: Deck, el: HTMLVideoElement | null, offset: number) => {
      if (!el) return;
      if (!deck.track) { if (!el.paused) el.pause(); return; }
      const rate = clamp(deck.rate || 1, 0.5, 2);
      const target = deck.position() + offset;
      if (el.readyState >= 1 && isFinite(target)) {
        const dur = el.duration || target + 1;
        const want = clamp(target, 0, Math.max(0, dur - 0.05));
        const drift = el.currentTime - want;
        if (Math.abs(drift) > 0.6 || target < 0 || target > dur) {
          if (Math.abs(drift) > 0.05) el.currentTime = want; // big jump (cue, loop, seek): snap
          el.playbackRate = rate;
        } else if (Math.abs(drift) > 0.035) {
          // Small drift: lean the speed for a moment instead of a visible jump.
          el.playbackRate = rate * (1 - clamp(drift * 0.6, -0.08, 0.08));
        } else if (Math.abs(el.playbackRate - rate) > 0.002) {
          el.playbackRate = rate;
        }
      }
      const shouldPlay = deck.playing && target >= 0 && target < (el.duration || Infinity);
      if (shouldPlay && el.paused) void el.play().catch(() => undefined);
      else if (!shouldPlay && !el.paused) el.pause();
    };

    const drawVisualizer = (now: number, bass: number, mix: number) => {
      const cvs = canvasRef.current;
      if (!cvs || now - lastDraw < 33) return; // 30 fps is plenty for the fallback
      lastDraw = now;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.max(320, Math.round(cvs.clientWidth * dpr));
      const h = Math.max(180, Math.round(cvs.clientHeight * dpr));
      if (cvs.width !== w || cvs.height !== h) { cvs.width = w; cvs.height = h; }
      const ctx = cvs.getContext("2d");
      if (!ctx) return;
      const { fxIntensity } = live.current;
      const isB = mix > 0.5;
      const accent = isB ? "0, 229, 255" : "255, 176, 0";
      const grad = ctx.createRadialGradient(w / 2, h / 2, 10, w / 2, h / 2, w * 0.6);
      grad.addColorStop(0, `rgba(${accent}, ${0.1 + bass * 0.3})`);
      grad.addColorStop(1, "rgba(5, 7, 9, 1)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);
      const bars = 64;
      const bw = w / bars;
      for (let i = 0; i < bars; i++) {
        const v = (bins[Math.floor((i / bars) * Math.min(160, bins.length))] || 0) / 255;
        const bh = Math.max(2 * dpr, v * h * 0.42 * (0.6 + fxIntensity * 0.7));
        ctx.fillStyle = i % 2 === 0 ? `rgb(${accent})` : "rgba(237, 242, 247, 0.32)";
        ctx.fillRect(i * bw + dpr, h - bh - 14 * dpr, Math.max(dpr, bw - 2 * dpr), bh);
      }
      ctx.beginPath();
      ctx.arc(w / 2, h * 0.45, (40 + bass * 46 * fxIntensity) * dpr, 0, Math.PI * 2);
      ctx.strokeStyle = `rgb(${accent})`;
      ctx.lineWidth = 2.5 * dpr;
      ctx.stroke();
    };

    const tick = (now: number) => {
      const L = live.current;
      const A = L.auto;

      // 1) Where the blend is (0 = A, 1 = B).
      let target = L.crossfader;
      if (!L.linkXfade) target = L.videoXfade;
      else if (A.enabled || A.manualMix) {
        if (A.status === "mixing" && A.mixProgress !== null && A.live) target = A.live === "A" ? A.mixProgress : 1 - A.mixProgress;
        else if (A.live) target = A.live === "A" ? 0 : 1;
      }
      shownMix += (target - shownMix) * 0.22;
      if (Math.abs(target - shownMix) < 0.002) shownMix = target;
      if (shownMix <= 0.01) established = "A";
      else if (shownMix >= 0.99) established = "B";
      let top: DeckId = established === "A" ? "B" : "A";
      let base: DeckId = established;
      let w = top === "B" ? shownMix : 1 - shownMix; // how far the incoming deck has come in
      // A pressed FX button brings the current picture back in with that effect. A real blend always wins.
      if (demo.current && (now - demo.current.at > DEMO_MS || (w > 0.01 && w < 0.99))) {
        demo.current = null;
        cutAt = crossedAt = null;
      }
      const demoFx = demo.current?.fx ?? null;
      if (demoFx) {
        [top, base] = [base, top];
        w = clamp((now - demo.current!.at) / DEMO_MS, 0, 1);
      }

      // 2) Bass energy, and a kick detector for beat-landed cuts.
      if (bins.length !== engine.analyser.frequencyBinCount) bins = new Uint8Array(engine.analyser.frequencyBinCount);
      engine.analyser.getByteFrequencyData(bins);
      let sum = 0;
      const nb = Math.min(8, bins.length);
      for (let i = 0; i < nb; i++) sum += bins[i];
      const bass = nb ? sum / (nb * 255) : 0;
      bassSmooth += (bass - bassSmooth) * 0.35;
      bassAvg += (bass - bassAvg) * 0.04;
      const kick = bass > bassAvg * 1.25 && bass > 0.35;

      // 3) Keep every video locked to its deck's audio.
      for (const id of ["A", "B"] as DeckId[]) {
        const st = L.vStatus[id];
        const off = matchedOffset(st, decks[id].position()) + (L.offsets[nudgeKey(st)] ?? 0);
        const el = els.current[id].main;
        const at = decks[id].position() + off;
        inVideo[id] = at >= -0.05 && (!el || !(el.duration > 0) || at <= el.duration);
        sync(decks[id], els.current[id].main, off);
        sync(decks[id], els.current[id].pending, off);
      }

      // 4) Blend the two layers. The incoming deck always sits on top, so nothing dips to grey.
      const fx = demoFx ?? L.activeFx;
      const k = L.fxIntensity;
      const hasVid = (id: DeckId) => !!L.vStatus[id]?.ready && inVideo[id]; // else the visualizer
      const zoomBeat = 1 + bassSmooth * 0.04 * k;
      const topEl = layers.current[top];
      const baseEl = layers.current[base];
      const mid = w > 0.02 && w < 0.98;
      let topOpacity = smooth(w);
      let topClip = "none";
      let topTransform = `scale(${zoomBeat.toFixed(4)})`;
      let topFilter = "none";
      let baseTransform = `scale(${zoomBeat.toFixed(4)})`;
      let baseFilter = "none";
      const sw = smooth(w);
      let edgePos: number | null = null;

      if (fx === "flash") {
        if (w >= 0.5) {
          crossedAt ??= now;
          if (cutAt === null && (kick || now - crossedAt > 450)) {
            cutAt = now;
            if (flash.current) flash.current.style.opacity = String(0.55 + 0.35 * k);
          }
        } else { crossedAt = null; cutAt = null; }
        topOpacity = cutAt !== null || w >= 0.98 ? 1 : 0;
      } else if (fx === "wipe") {
        topOpacity = w > 0.01 ? 1 : 0;
        const pct = (1 - w) * 100;
        topClip = top === "B" ? `inset(0 0 0 ${pct.toFixed(2)}%)` : `inset(0 ${pct.toFixed(2)}% 0 0)`;
        if (mid) edgePos = top === "B" ? pct : 100 - pct;
      } else if (fx === "zoom") {
        topOpacity = w > 0.01 ? 1 : 0;
        topClip = `circle(${(smooth(w) * 75).toFixed(2)}% at 50% 50%)`;
        topTransform = `scale(${(zoomBeat + (1 - smooth(w)) * 0.18).toFixed(4)})`;
      } else if (fx === "split") {
        topOpacity = w > 0.01 ? 1 : 0;
        const half = mid ? 50 : (1 - w) * 100;
        topClip = top === "B" ? `inset(0 0 0 ${half.toFixed(2)}%)` : `inset(0 ${half.toFixed(2)}% 0 0)`;
        if (mid) edgePos = 50;
      } else if (fx === "glitch") {
        topOpacity = smooth(w);
        if (mid) {
          const jx = (bassSmooth - 0.3) * 18 * k * (Math.random() > 0.5 ? 1 : -1);
          topTransform = `scale(${(zoomBeat + 0.03).toFixed(4)}) translateX(${jx.toFixed(1)}px)`;
          if (kick || Math.random() < 0.08 * k) {
            const y = Math.random() * 80;
            topClip = `inset(${y.toFixed(1)}% 0 ${(100 - y - 8 - Math.random() * 20).toFixed(1)}% 0)`;
            topOpacity = 1;
          }
          topFilter = `saturate(${(1 + bassSmooth * k).toFixed(2)}) hue-rotate(${(bassSmooth * 40 * k).toFixed(0)}deg)`;
        }
      } else if (fx === "blur") {
        topOpacity = sw;
        topFilter = `blur(${((1 - sw) * 14 * k).toFixed(1)}px)`;
        baseFilter = `blur(${(sw * 14 * k).toFixed(1)}px)`;
      } else if (fx === "push") {
        topOpacity = w > 0.01 ? 1 : 0;
        const dir = top === "B" ? 1 : -1;
        topTransform = `translateX(${(dir * (1 - sw) * 100).toFixed(2)}%) scale(${zoomBeat.toFixed(4)})`;
        baseTransform = `translateX(${(-dir * sw * 100).toFixed(2)}%) scale(${zoomBeat.toFixed(4)})`;
      } else if (fx === "spin") {
        topOpacity = Math.min(1, sw * 1.6);
        topTransform = `rotate(${((1 - sw) * -120 * k).toFixed(1)}deg) scale(${(0.25 + 0.75 * sw + bassSmooth * 0.04 * k).toFixed(4)})`;
        baseTransform = `scale(${(zoomBeat + sw * 0.12).toFixed(4)})`;
      } else if (fx === "strobe") {
        if (!mid) strobeShow = w >= 0.5;
        else if (kick) strobeShow = Math.random() < 0.35 + w * 0.6; // leans to the new video as the blend goes on
        topOpacity = w >= 0.92 ? 1 : strobeShow ? 1 : 0;
        if (mid && kick && flash.current) flash.current.style.opacity = String(0.18 * k);
      } else if (fx === "blinds") {
        topOpacity = w > 0.01 ? 1 : 0;
        const n = 8, h = 100 / n, open = sw * h;
        const pts: string[] = [];
        for (let b = 0; b < n; b++) {
          const y0 = (b * h).toFixed(2), y1 = (b * h + open).toFixed(2);
          pts.push(`0% ${y0}%, 100% ${y0}%, 100% ${y1}%, 0% ${y1}%, 0% ${y0}%`);
        }
        topClip = w >= 0.99 ? "none" : `polygon(evenodd, ${pts.join(", ")})`;
      }
      // An incoming deck with no video shows the visualizer: fade the outgoing picture away instead.
      const baseOpacity = demoFx ? 0 : hasVid(top) ? 1 : 1 - smooth(w); // the demo plays over the visualizer

      if (topEl) {
        topEl.style.zIndex = "2";
        topEl.style.opacity = L.blackout ? "0" : topOpacity.toFixed(3);
        topEl.style.clipPath = topClip;
        topEl.style.transform = topTransform;
        topEl.style.filter = topFilter;
      }
      if (baseEl) {
        baseEl.style.zIndex = "1";
        baseEl.style.opacity = L.blackout ? "0" : baseOpacity.toFixed(3);
        baseEl.style.clipPath = "none";
        baseEl.style.transform = baseTransform;
        baseEl.style.filter = baseFilter;
      }
      if (edge.current) {
        edge.current.style.opacity = edgePos !== null && !L.blackout ? "1" : "0";
        if (edgePos !== null) edge.current.style.left = `${edgePos.toFixed(2)}%`;
      }
      if (flash.current) {
        const f = Number(flash.current.style.opacity || 0);
        if (f > 0.01) flash.current.style.opacity = (f * 0.86).toFixed(3);
        else if (f) flash.current.style.opacity = "0";
      }

      // 5) Visualizer under the videos when a deck has none.
      const dominant: DeckId = shownMix > 0.5 ? "B" : "A";
      if (demoFx || !hasVid(dominant) || !hasVid(top)) drawVisualizer(now, bassSmooth, shownMix);

    };
    return onFrame(tick, 60);
  }, [decks, engine]);

  const pressFx = (id: VideoFxMode) => {
    setFxMode(id);
    demo.current = { fx: id === "auto" ? fxForAudioStyle(auto.plan?.style) : id, at: performance.now() };
  };

  const nudge = (id: DeckId, delta: number) => {
    const key = nudgeKey(vStatus[id]);
    if (!key) return;
    setOffsets((o) => {
      const v = Math.round(((o[key] ?? 0) + delta) * 100) / 100;
      const next = { ...o };
      if (Math.abs(v) < 0.001) delete next[key];
      else next[key] = clamp(v, -30, 30);
      return next;
    });
  };

  const register = (id: DeckId) => (main: HTMLVideoElement | null, pending: HTMLVideoElement | null) => {
    els.current[id] = { main, pending };
  };

  const badge = (id: DeckId) => {
    const st = vStatus[id];
    const tid = id === "A" ? trackAId : trackBId;
    if (!tid) return { cls: "", text: "EMPTY" };
    if (st?.ready) {
      // Show what is really on screen: a 1080p request can land on a source that only has 480p.
      const d = dims[id];
      const real = d ? Math.min(d.w, d.h) : null;
      const q = st.has_local_video ? "OWN FILE" : real ? `${real}p` : st.quality ? `${st.quality}p` : "MV";
      if (st.upgrading) return { cls: "ok", text: `${q} · GETTING ${st.requested_quality}p...` };
      const capped = real && !st.has_local_video && real < Math.min(quality, st.quality ?? quality) * 0.9;
      return { cls: "ok", text: capped ? `${q} (SOURCE MAX)` : `${q} READY` };
    }
    if (st?.preparing) return { cls: "busy", text: "FETCHING MV..." };
    return { cls: "", text: "VISUALIZER" };
  };

  const next = auto.next?.track;
  const upNext = next && auto.barsToMix !== null && auto.barsToMix <= 16 && auto.status !== "mixing" ? next : null;
  const offsetOf = (id: DeckId) => offsets[nudgeKey(vStatus[id])] ?? 0;

  return (
    <section className={`video-stage panel ${cinema ? "cinema" : ""}`}>
      <div className="video-viewport" ref={viewport}>
        <canvas ref={canvasRef} className="video-fallback-canvas" />
        {(["A", "B"] as DeckId[]).map((id) => (
          <div key={id} className="video-layer" ref={(el) => { layers.current[id] = el; }}>
            <DeckVideo url={vStatus[id]?.ready ? vStatus[id]?.video_url ?? null : null} register={register(id)}
              onDims={(w, h) => setDims((d) => ({ ...d, [id]: { w, h } }))} />
          </div>
        ))}
        <div className="video-edge" ref={edge} />
        <div className="video-flash" ref={flash} />

        {blackout && (
          <div className="video-blackout">
            <span className="logo">NQ<span>DJ</span></span>
            <span className="mono dim small">VIDEO BLACKOUT ACTIVE</span>
          </div>
        )}

        {djCam && !blackout && (
          <>
            <div className="video-bug" aria-hidden="true">NQ<span>DJ</span>{auto.fm && <em>ON AIR</em>}</div>
            {titleCard && (
              <div className="video-title-card" key={titleCard.key}>
                <span className="vt-tag">NOW MIXING</span>
                <span className="vt-artist">{titleCard.artist}</span>
                <span className="vt-title">{titleCard.title}</span>
                {titleCard.meta && <span className="vt-meta mono">{titleCard.meta}</span>}
              </div>
            )}
            {upNext && (
              <div className="video-up-next">
                <span className="vt-tag">UP NEXT</span>
                <span className="ellipsis">{upNext.artist} - {upNext.title}</span>
                <span className="mono">{auto.barsToMix} BARS</span>
              </div>
            )}
            {dj && <div className="video-dj">{dj}</div>}
            {caption && (
              <div className="video-caption" key={caption}>
                <span className="vc-who">NQ DJ</span>
                {caption}
              </div>
            )}
          </>
        )}

        <div className="video-hud">
          <div className="video-hud-left">
            <span className="tag">VIDEO MIX</span>
            <span className="mono small">{activeFx.toUpperCase()} FX</span>
            {auto.status === "mixing" && auto.plan && <span className="tag amber">{auto.plan.style.replace(/_/g, " ").toUpperCase()}</span>}
          </div>
          <div className="video-hud-center ellipsis">
            {liveTrack ? `${liveTrack.artist} - ${liveTrack.title}` : "Load a track or start AUTO to mix music videos"}
          </div>
          <div className="video-hud-right">
            <button type="button" className={`btn tiny ${cinema ? "on" : ""}`} onClick={() => setCinema((v) => !v)}
              title={cinema ? "Exit Cinema View (Esc)" : "Full-screen Cinema / OBS view"}>
              {cinema ? "EXIT CINEMA" : "CINEMA"}
            </button>
          </div>
        </div>
      </div>

      <div className="video-controls">
        <div className="video-monitors">
          {(["A", "B"] as DeckId[]).map((id) => {
            const b = badge(id);
            const off = offsetOf(id);
            return (
              <span key={id} className="v-deck">
                <span className={`v-badge ${b.cls}`}>DECK {id}: {b.text}</span>
                {vStatus[id]?.ready && (
                  <span className="v-sync" title="Matched to the song by sound. Nudge the picture if it still runs ahead or behind. Saved per video.">
                    <button type="button" className="btn tiny" onClick={() => nudge(id, -0.25)} aria-label={`Deck ${id} video earlier`}>-</button>
                    <span className="mono small">{off === 0 ? "SYNC" : `${off > 0 ? "+" : ""}${off.toFixed(2)}s`}</span>
                    <button type="button" className="btn tiny" onClick={() => nudge(id, 0.25)} aria-label={`Deck ${id} video later`}>+</button>
                  </span>
                )}
              </span>
            );
          })}
        </div>

        <label className="v-xfade mono small" title={QUALITIES.map((x) => `${x.label}: ${x.tip}`).join("\n")}>
          QUALITY
          <select className="sound-select" value={quality} aria-label="Music video quality"
            onChange={(e) => { setQuality(Number(e.target.value) as VideoQuality); e.currentTarget.blur(); }}>
            {QUALITIES.map((x) => <option key={x.q} value={x.q}>{x.label}</option>)}
          </select>
        </label>

        <button type="button" className={`btn tiny ${linkXfade ? "on" : "warn"}`} onClick={() => setLinkXfade((v) => !v)}
          title={linkXfade ? "Video crossfader follows the audio mix" : "Video crossfader is independent from the audio"}>
          {linkXfade ? "LINK XFADE: ON" : "LINK XFADE: MANUAL"}
        </button>
        {!linkXfade && (
          <label className="v-xfade mono small">
            V-XFADE
            <input type="range" min={0} max={1} step={0.01} value={videoXfade} onChange={(e) => setVideoXfade(Number(e.target.value))} />
          </label>
        )}

        <div className="seg" role="group" aria-label="Video transition FX">
          {FX_MODES.map((m) => (
            <button key={m.id} type="button" className={`seg-btn ${fxMode === m.id ? "on" : ""}`} title={`${m.tip}. Press to see it now; it also plays in the next mix`}
              aria-pressed={fxMode === m.id} onClick={() => pressFx(m.id)}>
              {m.label}
            </button>
          ))}
        </div>

        <label className="v-xfade mono small" title="Beat-reactive zoom and FX intensity">
          FX {Math.round(fxIntensity * 100)}%
          <input type="range" min={0} max={1} step={0.05} value={fxIntensity} onChange={(e) => setFxIntensity(Number(e.target.value))} />
        </label>

        <button type="button" className={`btn tiny ${djCam ? "on" : ""}`} onClick={() => setDjCam((v) => !v)}
          title="DJ CAM: NQ DJ on screen - avatar, voice captions, track title cards and up-next countdown">
          DJ CAM: {djCam ? "ON" : "OFF"}
        </button>
        <button type="button" className={`btn tiny ${blackout ? "warn on" : ""}`} onClick={() => setBlackout((v) => !v)} title="Instant stage blackout">
          BLACKOUT
        </button>
      </div>
    </section>
  );
}
