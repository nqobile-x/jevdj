import { useRef } from "react";
import { SOUND_PROFILES, type SoundProfile } from "../audio/engine";
import type { AlbumSessionStatus, BoothMode, Flair, MixStyle, MoodStatus, Phase, Vibe } from "../types";

const VIBES: Vibe[] = ["auto", "warm-up", "build", "peak", "cool-down"];
const MIX_STYLES: [MixStyle, string, string][] = [
  ["auto", "AUTO", "Smart length: adapts play time to track length, genre and set phase"],
  ["radio", "RADIO", "Play full tracks, mix at the outro"],
  ["club", "CLUB", "Play the best 2-3 minutes, leave after the peak"],
  ["quick", "QUICK", "1-1.5 minutes each, fast cuts and drops"],
  ["sample", "SAMPLE", "Smart Song Sample (Auto): play the best hook/chorus sample of each song"],
];
const FLAIRS: [Flair, string, string][] = [
  ["auto", "AUTO", "Smart flair: adapts routines (smooth, creative, turnt) to the set phase and track energy"],
  ["smooth", "SMOOTH", "Classic blends, with a gentle touch now and then"],
  ["creative", "CREATIVE", "Works the song live: bass drops, builds, chops and teases when they suit the music"],
  ["turnt", "TURNT", "Goes wild: a move on almost every phrase, plus rewinds and edits"],
];

interface Props {
  auto: boolean;
  onAuto: () => void;
  vibe: Vibe;
  phase: Phase | null;
  onVibe: (v: Vibe) => void;
  voice: boolean;
  onVoice: () => void;
  masterBpm: number;
  jevOnline: boolean;
  wsUp: boolean;
  recording: boolean;
  recSeconds: number;
  recBytes: number;
  onRecord: () => void;
  /** Mixes in the recording just made that NQ DJ has not learned yet. */
  tapeMixes: number;
  onTeach: () => void;
  onTeachFile: (file: File) => void;
  sampleRate: number;
  mixStyle: MixStyle;
  onMixStyle: (m: MixStyle) => void;
  autoMatch: boolean;
  onAutoMatch: () => void;
  flair: Flair;
  onFlair: (f: Flair) => void;
  fm: boolean;
  onFm: () => void;
  sound: SoundProfile;
  onSound: (s: SoundProfile) => void;
  volume: number;
  onVolume: (v: number) => void;
  onHelp: () => void;
  album?: AlbumSessionStatus | null;
  boothMode: BoothMode;
  onBoothMode: (m: BoothMode) => void;
  moodMode?: MoodStatus | null;
  onMood: () => void;
}

export function TopBar(p: Props) {
  const tapeFile = useRef<HTMLInputElement>(null);
  const mm = Math.floor(p.recSeconds / 60);
  const ss = Math.floor(p.recSeconds % 60).toString().padStart(2, "0");
  return (
    <header className="topbar">
      <div className="logo">
        NQ<span>DJ</span>
      </div>
      <button className={`btn toggle ${p.auto ? "on" : ""}`} onClick={p.onAuto} aria-pressed={p.auto}>
        AUTO: {p.auto ? "ON" : "OFF"}
      </button>
      <div className="booth-mode-seg" role="group" aria-label="Booth mode">
        <button
          type="button"
          className={`seg-btn ${p.boothMode === "dj" ? "on" : ""}`}
          aria-pressed={p.boothMode === "dj"}
          onClick={() => p.onBoothMode("dj")}
          title="Audio DJ Booth mode: full dual-deck waveforms & tactile mixer"
        >
          DJ
        </button>
        <button
          type="button"
          className={`seg-btn video-tab-btn ${p.boothMode === "video" ? "on" : ""}`}
          aria-pressed={p.boothMode === "video"}
          onClick={() => p.onBoothMode("video")}
          title="Music Video Mix mode: audio-locked music videos, beat-synced VJ transitions & visualizer"
        >
          VIDEO
        </button>
      </div>
      <button
        type="button"
        className={`btn toggle mood-btn ${p.moodMode?.active ? "on" : ""}`}
        aria-pressed={!!p.moodMode?.active}
        onClick={p.onMood}
        title={p.moodMode?.active && p.moodMode.mood
          ? `24HR mode: ${p.moodMode.mood.line} (${p.moodMode.source === "stream" ? "best of YouTube Music" : "your crate"}). Click to change mood.`
          : "24HR mode: tell NQ DJ how you're feeling and it mixes the best music for it, all day"}
      >
        24HR{p.moodMode?.active && p.moodMode.mood ? ` · ${p.moodMode.mood.label.toUpperCase()}` : ""}
      </button>
      {p.album?.active && (
        <span className="tag album-pill" title={`${p.album.title ?? "Album"} (${p.album.index + 1}/${p.album.track_count})`}>
          ALBUM: {p.album.mode.toUpperCase()}
        </span>
      )}
      <div className="seg" role="group" aria-label="Vibe">
        <span className="lbl">VIBE</span>
        {VIBES.map((v) => (
          <button key={v} className={`seg-btn ${p.vibe === v ? "on" : ""}`} aria-pressed={p.vibe === v} onClick={() => p.onVibe(v)}>
            {v === "auto" && p.vibe === "auto" && p.phase ? `AUTO · ${p.phase}` : v}
          </button>
        ))}
      </div>
      <label className="seg-compact" title="Vibe: where the set's energy is heading">
        <span className="lbl">VIBE</span>
        <select value={p.vibe} aria-label="Vibe" onChange={(e) => { p.onVibe(e.target.value as Vibe); e.currentTarget.blur(); }}>
          {VIBES.map((v) => <option key={v} value={v}>{v === "auto" && p.vibe === "auto" && p.phase ? `AUTO · ${p.phase}` : v}</option>)}
        </select>
      </label>
      <div className="seg" role="group" aria-label="Mix length">
        <span className="lbl">MIX</span>
        {MIX_STYLES.map(([m, label, tip]) => (
          <button key={m} className={`seg-btn ${p.mixStyle === m ? "on" : ""}`} aria-pressed={p.mixStyle === m} title={tip} onClick={() => p.onMixStyle(m)}>{label}</button>
        ))}
      </div>
      <label className="seg-compact" title={MIX_STYLES.map(([, label, tip]) => `${label}: ${tip}`).join("\n")}>
        <span className="lbl">MIX</span>
        <select value={p.mixStyle} aria-label="Mix length" onChange={(e) => { p.onMixStyle(e.target.value as MixStyle); e.currentTarget.blur(); }}>
          {MIX_STYLES.map(([m, label]) => <option key={m} value={m}>{label}</option>)}
        </select>
      </label>
      <div className="seg" role="group" aria-label="Flair">
        <span className="lbl">FLAIR</span>
        {FLAIRS.map(([f, label, tip]) => (
          <button key={f} className={`seg-btn ${p.flair === f ? "on" : ""}`} aria-pressed={p.flair === f} title={tip} onClick={() => p.onFlair(f)}>{label}</button>
        ))}
      </div>
      <label className="seg-compact" title={FLAIRS.map(([, label, tip]) => `${label}: ${tip}`).join("\n")}>
        <span className="lbl">FLAIR</span>
        <select value={p.flair} aria-label="Flair" onChange={(e) => { p.onFlair(e.target.value as Flair); e.currentTarget.blur(); }}>
          {FLAIRS.map(([f, label]) => <option key={f} value={f}>{label}</option>)}
        </select>
      </label>
      <button className={`btn toggle ${p.autoMatch ? "on" : ""}`} onClick={p.onAutoMatch} aria-pressed={p.autoMatch}
        title="AUTO MATCH: loaded tracks sync tempo, start on the beat, and the beat lock keeps them in phase">
        MATCH: {p.autoMatch ? "ON" : "OFF"}
      </button>
      <button className={`btn toggle ${p.voice ? "on" : ""}`} onClick={p.onVoice} aria-pressed={p.voice}>
        VOICE: {p.voice ? "ON" : "OFF"}
      </button>
      <button className={`btn toggle fm ${p.fm ? "on" : ""}`} onClick={p.onFm} aria-pressed={p.fm}
        title="NQ FM radio mode: NQ DJ talks on every track and drops station idents, like a live radio show">
        FM: {p.fm ? "ON AIR" : "OFF"}
      </button>
      <button className={`btn rec ${p.recording ? "on" : ""}`} onClick={p.onRecord} title="Record the master output to a 24-bit WAV">
        ● REC {p.recording ? `${mm}:${ss} · ${(p.recBytes / 1e6).toFixed(0)} MB` : ""}
      </button>
      <button
        type="button" className={`btn teach ${p.tapeMixes ? "ready" : ""}`}
        onClick={() => (p.tapeMixes ? p.onTeach() : tapeFile.current?.click())}
        title={p.tapeMixes
          ? "Learn from the recording you just made: the same moves and the same feel, more often"
          : "Give NQ DJ one of its recordings (WAV) and it learns to mix that way again"}
      >
        TEACH{p.tapeMixes ? ` ${p.tapeMixes} MIXES` : ""}
      </button>
      <input
        ref={tapeFile} type="file" accept=".wav,audio/wav" hidden aria-label="Recording to learn from"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) p.onTeachFile(f);
        }}
      />
      <div className="spacer" />
      <label className="vol" title={`SOUND - tune the output for your device (recordings are never affected).\n${SOUND_PROFILES.map((s) => `${s.label}: ${s.tip}`).join("\n")}`}>
        <span className="lbl">SOUND</span>
        <select className="sound-select" value={p.sound} aria-label="Sound profile" onChange={(e) => { p.onSound(e.target.value as SoundProfile); e.currentTarget.blur(); }}>
          {SOUND_PROFILES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
        </select>
      </label>
      <label className="vol" title="Speaker volume - recordings stay at full level">
        <span className="lbl">VOL</span>
        <input
          type="range" min={0} max={1} step={0.01} value={p.volume} aria-label="Speaker volume"
          onChange={(e) => p.onVolume(Number(e.target.value))}
          onPointerUp={(e) => e.currentTarget.blur()}
        />
      </label>
      <button className="btn small" onClick={p.onHelp} title="Keyboard shortcuts (press ?)" aria-label="Keyboard shortcuts">?</button>
      <div className="status-dots">
        <span className={`dot ${p.wsUp ? "ok" : "bad"}`} title="backend link" /> <span className="lbl">LINK</span>
        <span className={`dot ${p.jevOnline ? "ok" : "warn"}`} title={p.jevOnline ? "AI brain online" : "No TYPESAFE_API_KEY in .env - NQ DJ is mixing on its built-in rules"} /> <span className="lbl">BRAIN</span>
        <span className="lbl mono dim">{(p.sampleRate / 1000).toFixed(1)}k · 32f</span>
      </div>
      <div className="master-bpm">
        <span className="lbl">BPM</span>
        <span className="mono">{p.masterBpm ? p.masterBpm.toFixed(1) : "---.-"}</span>
      </div>
    </header>
  );
}
