import { useEffect, useRef, useState } from "react";

export type MascotMood = "sleep" | "idle" | "thinking" | "mixing" | "talking" | "listening";

interface Props {
  mood: MascotMood;
  bpm: number;
  line: string | null;
  crossfader: number; // 0..1, hands follow it while mixing
  analyser: AnalyserNode; // master output: the avatar reacts to what you actually hear
  onAir: boolean; // NQ FM (radio) mode
  name: string; // who NQ DJ is playing for
}

const CUSTOM = ["/mascot.svg", "/mascot.png", "/mascot.gif", "/mascot.webp"];
const BANDS = [2, 4, 8, 16, 32, 64, 128, 256]; // FFT bin edges: sub, bass, low-mid ... air (7 bars)
const VISOR = { x: 39, y: 48, w: 42, h: 16 };

/**
 * NQ DJ, the DJ in the booth between the decks - driven by the real audio, not a canned loop:
 * the visor is a live spectrum of the master output, the halo pumps with the kick, the mouth
 * follows the voice when NQ DJ talks, and the eyes show what it is doing (thinking, listening
 * to you, asleep). Drop your own art at frontend/public/mascot.(svg|png|gif|webp) to replace it.
 */
export function Mascot({ mood, bpm, line, crossfader, analyser, onAir, name }: Props) {
  const [custom, setCustom] = useState<string | null>(null);
  const bars = useRef<(SVGRectElement | null)[]>([]);
  const halo = useRef<SVGCircleElement>(null);
  const mouth = useRef<SVGRectElement>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      for (const url of CUSTOM) {
        const ok = await new Promise<boolean>((res) => {
          const img = new Image();
          img.onload = () => res(img.naturalWidth > 0);
          img.onerror = () => res(false);
          img.src = url;
        });
        if (ok && alive) return setCustom(url);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Audio-reactive parts are written straight to the SVG (no React re-render per frame).
  const live = mood !== "sleep" && !custom;
  useEffect(() => {
    if (!live) return;
    const data = new Uint8Array(analyser.frequencyBinCount);
    const smooth = new Float32Array(BANDS.length - 1);
    let bass = 0;
    let talk = 0;
    let raf = 0;
    const frame = () => {
      analyser.getByteFrequencyData(data);
      for (let b = 0; b < BANDS.length - 1; b++) {
        let sum = 0;
        for (let i = BANDS[b]; i < BANDS[b + 1]; i++) sum += data[i];
        const v = Math.min(1, (sum / (BANDS[b + 1] - BANDS[b]) / 255) * (1 + b * 0.12));
        smooth[b] = v > smooth[b] ? v : smooth[b] * 0.86 + v * 0.14; // fast attack, slow release
        const h = 1.5 + smooth[b] * (VISOR.h - 3);
        const el = bars.current[b];
        if (el) {
          el.setAttribute("height", h.toFixed(1));
          el.setAttribute("y", (VISOR.y + VISOR.h / 2 - h / 2).toFixed(1));
        }
      }
      const kick = (data[1] + data[2] + data[3] + data[4]) / (4 * 255);
      bass = kick > bass ? kick : bass * 0.9;
      if (halo.current) {
        halo.current.setAttribute("r", (36 + bass * 9).toFixed(1));
        halo.current.setAttribute("opacity", (0.08 + bass * 0.5).toFixed(2));
      }
      if (mouth.current) {
        let voice = 0;
        for (let i = 14; i < 90; i++) voice += data[i];
        voice = voice / (76 * 255);
        talk = talk * 0.55 + voice * 0.45;
        const h = mood === "talking" ? 2 + Math.min(1, talk * 2.4) * 9 : 3;
        mouth.current.setAttribute("height", h.toFixed(1));
        mouth.current.setAttribute("y", (74.5 - h / 2).toFixed(1));
      }
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [analyser, live, mood]);

  const beat = bpm > 0 ? 60 / bpm : 0.5;
  const style = { ["--beat" as string]: `${beat}s`, ["--xf" as string]: `${(crossfader - 0.5) * 24}deg` };
  const spectrum = mood === "idle" || mood === "mixing"; // music is the story: visor shows the spectrum
  const barW = VISOR.w / (BANDS.length - 1);

  return (
    <div className={`booth mood-${mood} ${onAir ? "on-air" : ""}`} style={style}>
      {onAir && <div className="air-badge" title="Radio mode: NQ DJ talks every track and drops station idents">ON AIR · NQ FM</div>}
      {line && mood === "talking" && <div className="bubble">{line}</div>}
      {mood === "thinking" && <div className="bubble think"><i /><i /><i /></div>}
      {mood === "listening" && <div className="bubble listen">I'm listening{name ? `, ${name}` : ""}...</div>}
      <div className="mascot mascot-v2">
        {custom ? (
          <img src={custom} alt="NQ DJ" className="mascot-img" draggable={false} />
        ) : (
          <svg viewBox="0 0 120 120" className="mascot-svg" role="img" aria-label={`NQ DJ avatar, ${mood}`}>
            <defs>
              <linearGradient id="visor" x1="0" x2="1">
                <stop offset="0" stopColor="#ffb000" />
                <stop offset="1" stopColor="#00e5ff" />
              </linearGradient>
              <radialGradient id="halo-fill">
                <stop offset="0.55" stopColor="#00e5ff" stopOpacity="0" />
                <stop offset="0.8" stopColor="#00e5ff" stopOpacity="0.9" />
                <stop offset="1" stopColor="#ffb000" stopOpacity="0" />
              </radialGradient>
              <clipPath id="visor-clip"><rect x={VISOR.x} y={VISOR.y} width={VISOR.w} height={VISOR.h} rx="7" /></clipPath>
            </defs>
            {/* halo: pumps with the kick drum */}
            <circle ref={halo} className="halo" cx="60" cy="58" r="36" fill="url(#halo-fill)" opacity="0.08" />
            {/* headphone band */}
            <path d="M22 58 C22 18, 98 18, 98 58" fill="none" stroke="#2a3038" strokeWidth="7" strokeLinecap="round" />
            {/* head */}
            <rect x="30" y="30" width="60" height="56" rx="18" fill="#161b22" stroke="#39414c" strokeWidth="2" />
            {/* brand plate */}
            <text x="60" y="41.5" textAnchor="middle" className="mascot-tag">NQ</text>
            {/* visor */}
            <rect x="37" y="46" width="46" height="20" rx="10" fill="#07090c" stroke="url(#visor)" strokeWidth="2" />
            <g clipPath="url(#visor-clip)" className="spectrum" opacity={spectrum ? 1 : 0}>
              {Array.from({ length: BANDS.length - 1 }, (_, i) => (
                <rect
                  key={i} ref={(el) => { bars.current[i] = el; }}
                  x={VISOR.x + i * barW + 1} y={VISOR.y + VISOR.h / 2 - 1} width={barW - 2} height="2" rx="1"
                  fill={i < 3 ? "#ffb000" : i < 5 ? "#39ff88" : "#00e5ff"}
                />
              ))}
            </g>
            <g className="eyes" opacity={spectrum ? 0 : 1}>
              <circle className="eye" cx="50" cy="56" r={mood === "listening" ? 5 : 4} fill="#ffb000" />
              <circle className="eye" cx="70" cy="56" r={mood === "listening" ? 5 : 4} fill="#00e5ff" />
            </g>
            {/* mouth: follows the voice while talking */}
            <rect ref={mouth} className="mouth" x="52" y="73" width="16" height="3" rx="1.5" fill="#e8edf2" />
            {/* ear cups */}
            <rect x="14" y="48" width="14" height="24" rx="6" fill="#ffb000" />
            <rect x="92" y="48" width="14" height="24" rx="6" fill="#00e5ff" />
            {/* antenna: green = on the decks, red = on air / listening */}
            <line x1="60" y1="30" x2="60" y2="20" stroke="#39414c" strokeWidth="2" />
            <circle className="antenna" cx="60" cy="17" r="3.5" fill={onAir || mood === "listening" ? "#ff3b4d" : "#39ff88"} />
            {mood === "listening" && <circle className="ring" cx="60" cy="17" r="6" fill="none" stroke="#ff3b4d" strokeWidth="1.5" />}
          </svg>
        )}
      </div>
      <div className="hands">
        <span className="hand left" />
        <span className="hand right" />
      </div>
      <div className="booth-desk">
        <span className="jog a" />
        <span className="booth-name">NQ DJ</span>
        <span className="jog b" />
      </div>
    </div>
  );
}
