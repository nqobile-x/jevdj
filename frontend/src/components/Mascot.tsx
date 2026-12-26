import { useEffect, useRef, useState } from "react";
import { onFrame } from "../frames";

import type { BoothMomentum } from "../types";
import type { Mascot3D, MascotState } from "./mascot3d";

export type MascotMood = "sleep" | "idle" | "thinking" | "mixing" | "talking" | "listening" | "hype";

interface Props {
  mood: MascotMood;
  bpm: number;
  line: string | null;
  crossfader: number; // 0..1, the head leans toward the live deck
  analyser: AnalyserNode; // master output: the avatar reacts to what you actually hear
  onAir: boolean; // NQ FM (radio) mode
  name: string; // who NQ DJ is playing for
  momentum?: BoothMomentum | null;
  barsToMix?: number | null;
  genre?: string | null; // colours the light behind him
}

/** Light behind the avatar for each scene; anything else gets the booth amber. */
const SCENE_LIGHT: [RegExp, string][] = [
  [/gqom|techno|hard|metal|drill|gabber/i, "#ff3b4d"],
  [/r&b|soul|jazz|blues|gospel/i, "#ff7a45"],
  [/deep|afro house|progressive|trance|ambient|synth/i, "#00e5ff"],
  [/afrobeat|highlife|reggae|dancehall|soca|dub/i, "#39ff88"],
  [/latin|salsa|cumbia|samba|brazil|baile|kizomba|flamenco/i, "#ffe14d"],
  [/drum|jungle|garage|breakbeat|electro|house/i, "#4db8ff"],
];
const lightFor = (genre?: string | null) => SCENE_LIGHT.find(([re]) => genre && re.test(genre))?.[1] ?? "#ffb000";

const CUSTOM = ["/mascot.svg", "/mascot.png", "/mascot.gif", "/mascot.webp"];
const BANDS = [2, 4, 8, 16, 32, 64, 128, 256]; // FFT bin edges: sub, bass, low-mid ... air (7 bars)
const PLATE = { x: 44, y: 99, w: 32, h: 12 }; // chest plate: live spectrum while music plays

// Fur and markings. Gold fur sits next to the amber deck colour; the dark is the booth's own.
const FUR = "#e9a63b";
const FUR_DARK = "#c98422";
const CREAM = "#f6e4c0";
const INK = "#1c130b";
const SPOTS: [number, number, number][] = [
  [46, 41, 1.6], [53, 37, 1.3], [67, 37, 1.3], [74, 41, 1.6], [60, 35, 1.2], [40, 50, 1.4], [80, 50, 1.4],
  [38, 60, 1.2], [82, 60, 1.2], [42, 97, 1.8], [78, 97, 1.8], [36, 106, 1.6], [84, 106, 1.6], [50, 115, 1.4], [70, 115, 1.4],
];
const TAIL_SPOTS: [number, number][] = [[95, 104], [100, 96], [104, 87], [106, 78]];

/**
 * Nqobo, the cheetah in the booth between the decks. Driven by the real audio, not a canned loop:
 * the chest plate is a live spectrum of the master output, the halo pumps with the kick, the mouth
 * follows the voice when NQ DJ talks, music notes rise when the energy is up, the tail sways on the
 * beat and flicks through a transition, the eyes blink, look around while thinking and close for a
 * nap when nothing plays. Drop your own art at frontend/public/mascot.(svg|png|gif|webp) to replace it.
 */
export function Mascot({ mood, bpm, line, crossfader, analyser, onAir, name, momentum, barsToMix, genre }: Props) {
  const [custom, setCustom] = useState<string | null>(null);
  const [solid, setSolid] = useState(true); // 3D; false when this machine cannot draw it (the flat Nqobo steps in)
  const canvas = useRef<HTMLCanvasElement>(null);
  const state = useRef<MascotState>(null!);
  state.current = {
    mood, bpm, crossfader, onAir, accent: lightFor(genre),
    calm: typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches,
  };
  const bars = useRef<(SVGRectElement | null)[]>([]);
  const halo = useRef<SVGCircleElement>(null);
  const mouth = useRef<SVGEllipseElement>(null);
  const notes = useRef<SVGGElement>(null);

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

  // The 3D avatar loads on its own after the booth is up, and draws at 30 fps (6 while he naps).
  useEffect(() => {
    if (!solid || custom) return;
    let nqobo: Mascot3D | null = null;
    let stop = () => {};
    let gone = false;
    const lost = () => setSolid(false);
    const el = canvas.current;
    import("./mascot3d").then((m) => {
      if (gone || !el) return;
      nqobo = new m.Mascot3D(el);
      el.addEventListener("webglcontextlost", lost);
      const data = new Uint8Array(analyser.frequencyBinCount);
      let napFrame = 0;
      stop = onFrame((t) => {
        if (state.current.mood === "sleep" && ++napFrame % 5) return;
        analyser.getByteFrequencyData(data);
        nqobo?.draw(t, data, state.current);
      });
    }).catch(() => { if (!gone) setSolid(false); });
    return () => {
      gone = true;
      stop();
      el?.removeEventListener("webglcontextlost", lost);
      nqobo?.dispose();
    };
  }, [analyser, custom, solid]);

  // Audio-reactive parts are written straight to the SVG (no React re-render per frame).
  const live = mood !== "sleep" && !custom && !solid;
  useEffect(() => {
    if (!live) return;
    const data = new Uint8Array(analyser.frequencyBinCount);
    const smooth = new Float32Array(BANDS.length - 1);
    let bass = 0;
    let talk = 0;
    let energy = 0;
    return onFrame(() => {
      analyser.getByteFrequencyData(data);
      let total = 0;
      for (let b = 0; b < BANDS.length - 1; b++) {
        let sum = 0;
        for (let i = BANDS[b]; i < BANDS[b + 1]; i++) sum += data[i];
        const v = Math.min(1, (sum / (BANDS[b + 1] - BANDS[b]) / 255) * (1 + b * 0.12));
        smooth[b] = v > smooth[b] ? v : smooth[b] * 0.74 + v * 0.26; // fast attack, slow release
        total += smooth[b];
        const h = 1.5 + smooth[b] * (PLATE.h - 3);
        const el = bars.current[b];
        if (el) {
          el.setAttribute("height", h.toFixed(1));
          el.setAttribute("y", (PLATE.y + PLATE.h - 1.5 - h).toFixed(1));
        }
      }
      const kick = (data[1] + data[2] + data[3] + data[4]) / (4 * 255);
      bass = kick > bass ? kick : bass * 0.81;
      if (halo.current) {
        halo.current.setAttribute("r", (40 + bass * 9).toFixed(1));
        halo.current.setAttribute("opacity", (0.06 + bass * 0.45).toFixed(2));
      }
      energy = energy * 0.94 + (total / (BANDS.length - 1)) * 0.06; // slow: notes follow the vibe, not each hit
      if (notes.current) notes.current.setAttribute("opacity", Math.min(1, Math.max(0, (energy - 0.18) * 3)).toFixed(2));
      if (mouth.current) {
        let voice = 0;
        for (let i = 14; i < 90; i++) voice += data[i];
        voice = voice / (76 * 255);
        talk = talk * 0.3 + voice * 0.7;
        const ry = mood === "talking" ? 0.8 + Math.min(1, talk * 2.4) * 3.6 : 0.8;
        mouth.current.setAttribute("ry", ry.toFixed(2));
      }
    });
  }, [analyser, live, mood]);

  const beat = bpm > 0 ? 60 / bpm : 0.5;
  const style = { ["--beat" as string]: `${beat}s`, ["--xf" as string]: `${(crossfader - 0.5) * 24}deg` };
  const music = mood === "idle" || mood === "mixing" || mood === "hype";
  const barW = PLATE.w / (BANDS.length - 1);
  const red = onAir || mood === "listening";

  return (
    <div className={`booth mood-${mood} ${onAir ? "on-air" : ""} ${solid && !custom ? "solid" : ""}`} style={style}>
      {onAir && <div className="air-badge" title="Radio mode: NQ DJ talks every track and drops station idents">ON AIR · NQ FM</div>}
      {line && mood === "talking" && <div className="bubble">{line}</div>}
      {mood === "thinking" && <div className="bubble think"><i /><i /><i /></div>}
      {mood === "listening" && <div className="bubble listen">I'm listening{name ? `, ${name}` : ""}...</div>}
      {solid && !custom && <canvas ref={canvas} className="mascot-3d" role="img" aria-label={`Nqobo the cheetah DJ, ${mood}`} />}
      {(!solid || custom) && <div className="mascot mascot-v3">
        {custom ? (
          <img src={custom} alt="NQ DJ" className="mascot-img" draggable={false} />
        ) : (
          <svg viewBox="0 0 120 120" className="mascot-svg" role="img" aria-label={`Nqobo the cheetah DJ, ${mood}`}>
            <defs>
              <radialGradient id="nq-halo">
                <stop offset="0.55" stopColor="#00e5ff" stopOpacity="0" />
                <stop offset="0.8" stopColor="#00e5ff" stopOpacity="0.85" />
                <stop offset="1" stopColor="#ffb000" stopOpacity="0" />
              </radialGradient>
              <linearGradient id="nq-band" x1="0" x2="1">
                <stop offset="0" stopColor="#ffb000" />
                <stop offset="1" stopColor="#00e5ff" />
              </linearGradient>
            </defs>

            {/* halo: pumps with the kick drum */}
            <circle ref={halo} className="halo" cx="60" cy="58" r="40" fill="url(#nq-halo)" opacity="0.06" />

            {/* tail: sways on the beat, flicks through a transition */}
            <g className="tail">
              <path d="M84 116 C 96 112, 104 100, 106 84 C 107 76, 104 70, 100 68" fill="none" stroke={FUR} strokeWidth="6" strokeLinecap="round" />
              {TAIL_SPOTS.map(([x, y]) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.6" fill={INK} />)}
              <circle cx="104.6" cy="75.5" r="3.1" fill={INK} />
              <circle cx="100.2" cy="68.2" r="3" fill={CREAM} />
            </g>

            {/* neck, shoulders and chest plate */}
            <path d="M47 76 L 73 76 L 78 96 L 42 96 Z" fill={FUR_DARK} />
            <path d="M28 120 C 28 100, 40 90, 60 90 C 80 90, 92 100, 92 120 Z" fill={FUR} />
            <rect x={PLATE.x} y={PLATE.y} width={PLATE.w} height={PLATE.h} rx="3" fill="#07090c" stroke="url(#nq-band)" strokeWidth="1.2" />
            <g className="plate-eq" opacity={music ? 1 : 0}>
              {Array.from({ length: BANDS.length - 1 }, (_, i) => (
                <rect
                  key={i} ref={(el) => { bars.current[i] = el; }}
                  x={PLATE.x + i * barW + 0.8} y={PLATE.y + PLATE.h - 3} width={barW - 1.6} height="1.5" rx="0.6"
                  fill={i < 3 ? "#ffb000" : i < 5 ? "#39ff88" : "#00e5ff"}
                />
              ))}
            </g>
            <text className="plate-code" x="60" y={PLATE.y + 8.6} textAnchor="middle" opacity={music ? 0 : 1}>{"</>"}</text>

            {/* ears: perk up while listening */}
            <g className="ears">
              <path d="M36 44 L 34 26 L 50 34 Z" fill={FUR_DARK} stroke={INK} strokeWidth="1.2" strokeLinejoin="round" />
              <path d="M84 44 L 86 26 L 70 34 Z" fill={FUR_DARK} stroke={INK} strokeWidth="1.2" strokeLinejoin="round" />
              <path d="M38 38 L 37 30 L 45 34 Z" fill={INK} opacity="0.55" />
              <path d="M82 38 L 83 30 L 75 34 Z" fill={INK} opacity="0.55" />
            </g>

            {/* head */}
            <path d="M60 31 C 80 31, 88 44, 87 58 C 86 72, 76 82, 60 83 C 44 82, 34 72, 33 58 C 32 44, 40 31, 60 31 Z" fill={FUR} />
            {SPOTS.map(([x, y, r]) => <circle key={`${x}-${y}`} cx={x} cy={y} r={r} fill={INK} opacity="0.85" />)}
            <ellipse cx="60" cy="71" rx="13" ry="10" fill={CREAM} />

            {/* eyes: blink, look around while thinking, shut for a nap */}
            <g className="eye-look">
              <g className="eyeball">
                <path d="M44 56 Q 50 50, 56 56 Q 50 60, 44 56 Z" fill="#ffd23f" stroke={INK} strokeWidth="1.1" />
                <ellipse className="pupil" cx="50.5" cy="56" rx="1.4" ry="2.4" fill={INK} />
              </g>
              <g className="eyeball">
                <path d="M64 56 Q 70 50, 76 56 Q 70 60, 64 56 Z" fill="#ffd23f" stroke={INK} strokeWidth="1.1" />
                <ellipse className="pupil" cx="69.5" cy="56" rx="1.4" ry="2.4" fill={INK} />
              </g>
            </g>
            {/* tear marks: the cheetah's signature */}
            <path d="M45 58 C 45 63, 48 68, 51 72" fill="none" stroke={INK} strokeWidth="1.8" strokeLinecap="round" />
            <path d="M75 58 C 75 63, 72 68, 69 72" fill="none" stroke={INK} strokeWidth="1.8" strokeLinecap="round" />

            {/* nose and mouth: the mouth follows the voice while talking */}
            <path d="M56.5 65 L 63.5 65 L 60 69 Z" fill={INK} strokeLinejoin="round" />
            <path d="M60 69 L 60 72" stroke={INK} strokeWidth="1" />
            <ellipse ref={mouth} className="mouth" cx="60" cy="74.5" rx="3.2" ry="0.8" fill="#3a1d12" />

            {/* headphones: amber cup on the A side, cyan on the B side, like the decks */}
            <path d="M30 56 C 30 18, 90 18, 90 56" fill="none" stroke="#1a2029" strokeWidth="5" strokeLinecap="round" />
            <path d="M30 56 C 30 18, 90 18, 90 56" fill="none" stroke="url(#nq-band)" strokeWidth="1" strokeLinecap="round" opacity="0.7" />
            <rect x="23" y="47" width="12" height="20" rx="5" fill="#ffb000" stroke={INK} strokeWidth="1" />
            <rect x="85" y="47" width="12" height="20" rx="5" fill="#00e5ff" stroke={INK} strokeWidth="1" />
            <circle className="cup-led" cx="91" cy="51.5" r="1.6" fill={red ? "#ff3b4d" : "#39ff88"} />
            {mood === "listening" && <circle className="ring" cx="91" cy="51.5" r="4" fill="none" stroke="#ff3b4d" strokeWidth="1.2" />}

            {/* music notes rise when the energy is up */}
            <g ref={notes} className="notes" opacity="0">
              <g className="note n1"><ellipse cx="14" cy="40" rx="3" ry="2.2" fill="#ffb000" /><path d="M16.6 40 V 28 L 21 30" fill="none" stroke="#ffb000" strokeWidth="1.3" /></g>
              <g className="note n2"><ellipse cx="104" cy="34" rx="3" ry="2.2" fill="#00e5ff" /><path d="M106.6 34 V 22 L 111 24" fill="none" stroke="#00e5ff" strokeWidth="1.3" /></g>
              <g className="note n3"><ellipse cx="22" cy="20" rx="2.4" ry="1.8" fill="#39ff88" /><path d="M24.2 20 V 11" fill="none" stroke="#39ff88" strokeWidth="1.2" /></g>
            </g>

            {/* nap */}
            {mood === "sleep" && (
              <g className="zzz">
                <text x="92" y="30">z</text>
                <text x="99" y="22" className="z2">z</text>
                <text x="106" y="14" className="z3">Z</text>
              </g>
            )}
          </svg>
        )}
      </div>}
      {(!solid || custom) && <>
        <div className="hands">
          <span className="hand left" />
          <span className="hand right" />
        </div>
        <div className="booth-desk">
          <span className="jog a" />
          <span className="booth-name">NQ DJ</span>
          <span className="jog b" />
        </div>
      </>}
      {barsToMix != null && barsToMix > 0 && barsToMix <= 8 && (
        <div className="drop-pulse mono">DROP IN {Math.ceil(barsToMix)} BARS</div>
      )}
      {momentum && (
        <div className="hype-meter" title={`Rank: ${momentum.rank}`}>
          <div className="hype-bar"><i style={{ width: `${momentum.hype}%` }} /></div>
          <div className="hype-meta mono">
            <span>HYPE {momentum.hype}%</span>
            {momentum.streak > 0 && <span className="hot">STREAK {momentum.streak}</span>}
          </div>
          <div className="hype-rank mono dim">{momentum.rank}</div>
        </div>
      )}
    </div>
  );
}
