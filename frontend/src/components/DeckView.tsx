import { useEffect, useState } from "react";
import type { Deck } from "../audio/deck";
import { useStore } from "../store";
import { Waveform } from "./Waveform";

interface Props {
  deck: Deck;
  color: string;
  other: Deck;
  live: boolean;
  mixOut: number | null;
  mixIn: number | null;
  onDropTrack: (deck: Deck, trackId: number) => void;
  autoMatch: boolean;
}

export function fmtTime(s: number): string {
  if (!isFinite(s)) return "--:--";
  const sign = s < 0 ? "-" : "";
  s = Math.abs(s);
  return `${sign}${Math.floor(s / 60)}:${Math.floor(s % 60).toString().padStart(2, "0")}.${Math.floor((s * 10) % 10)}`;
}

export function DeckView({ deck, color, other, live, mixOut, mixIn, onDropTrack, autoMatch }: Props) {
  const st = useStore(deck.store);
  const [pos, setPos] = useState(0);
  const [over, setOver] = useState(false);

  useEffect(() => {
    let raf = 0;
    const loop = () => {
      setPos(deck.position());
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [deck]);

  const t = st.track;
  const bpm = t ? t.bpm * st.rate : 0;
  const pitch = (st.rate - 1) * 100;
  const remaining = st.duration - pos;
  const beat = t ? Math.floor((pos - t.first_downbeat) / (t.beat_period || 60 / t.bpm)) : 0;
  const beatInBar = ((beat % 4) + 4) % 4;
  const play = () => {
    // AUTO MATCH: starting while the other deck plays lands tempo- and bar-aligned.
    if (!st.playing && autoMatch && other.playing) deck.playSynced(other);
    else deck.toggle();
  };
  const nudgeMs = 10;

  return (
    <section
      className={`deck deck-${deck.id} ${live ? "is-live" : ""} ${over ? "drop-over" : ""}`}
      style={{ ["--deck" as string]: color }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("text/nqdj-track")) {
          e.preventDefault();
          setOver(true);
        }
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        setOver(false);
        const id = Number(e.dataTransfer.getData("text/nqdj-track"));
        if (id) onDropTrack(deck, id);
      }}
    >
      <header className="deck-head">
        <div className="deck-letter">{deck.id}</div>
        <div className="deck-title">
          <div className="title">{t ? t.title : st.loading ? "Loading..." : "Empty deck"}</div>
          <div className="artist">{t ? t.artist || "Unknown artist" : st.error ?? "Drag a track from the library"}</div>
        </div>
        <div className="deck-stats">
          <div className="stat"><span className="lbl">KEY</span><span className="mono big">{t?.camelot ?? "--"}</span></div>
          <div className="stat"><span className="lbl">BPM</span><span className="mono big">{t ? bpm.toFixed(1) : "---.-"}</span></div>
        </div>
      </header>

      <Waveform deck={deck} color={color} zoomed mixOut={mixOut} mixIn={mixIn} />
      <Waveform deck={deck} color={color} mixOut={mixOut} mixIn={mixIn} />

      <div className="deck-info mono">
        <span>{fmtTime(pos)}</span>
        <span className="beats">
          {[0, 1, 2, 3].map((i) => <i key={i} className={st.playing && i === beatInBar ? "on" : ""} />)}
        </span>
        <span className="dim">-{fmtTime(Math.max(0, remaining))}</span>
        <span className={Math.abs(pitch) > 0.05 ? "pitch hot" : "pitch"}>
          {pitch >= 0 ? "+" : ""}{pitch.toFixed(2)}%
          {(st.autoPitch ?? true) && (
            <span
              className="pitch-badge"
              title={st.pitchModeLabel ? `Smart Auto Pitch (${st.pitchModeLabel})` : "Smart Auto Pitch enabled"}
            >
              {st.pitchModeLabel && st.pitchModeLabel !== "LOCKED" ? `AUTO·${st.pitchModeLabel}` : "AUTO"}
            </span>
          )}
        </span>
        <span className="dim">E {t ? t.energy.toFixed(2) : "--"}</span>
      </div>

      <div className="deck-controls">
        <button className="btn cue" onClick={() => deck.cue()} disabled={!t}>CUE</button>
        <button className={`btn play ${st.playing ? "on" : ""}`} onClick={play} disabled={!t} aria-label={st.playing ? "Pause" : "Play"} aria-pressed={st.playing}>
          {st.playing ? "❚❚" : "▶"}
        </button>
        <button className="btn sync" onClick={() => deck.sync(other)} disabled={!t || !other.track}
          title="Match tempo, and beat phase if both decks are playing">SYNC</button>
        <button
          className={`btn fade ${st.fading ? "on" : ""}`}
          onClick={() => (st.playing ? deck.smartFadeOut() : deck.smartFadeIn(other))}
          disabled={!t}
          title={
            st.fading === "out"
              ? "Smart studio fade-out in progress (4 bars)"
              : st.fading === "in"
              ? "Smart beat-synced fade-in in progress (4 bars)"
              : st.playing
              ? "Beat-quantized 4-bar studio fade-out with echo and reverb tail"
              : "Beat-synced 4-bar studio fade-in (tucks bass then blooms)"
          }
        >
          {st.fading === "out" ? "FADING OUT" : st.fading === "in" ? "FADING IN" : st.playing ? "FADE OUT" : "FADE IN"}
        </button>
        <div className="pitch-fader">
          <span className="lbl">PITCH</span>
          <button
            type="button"
            className={`btn tiny pitch-auto ${(st.autoPitch ?? true) ? "on" : ""}`}
            onClick={() => deck.setAutoPitch(!(st.autoPitch ?? true), other)}
            title="SMART AUTO PITCH: automatically match and glide tempo with the other deck"
          >
            AUTO
          </button>
          <input
            type="range" min={0.84} max={1.16} step={0.0005} value={st.rate}
            onChange={(e) => { deck.setAutoPitch(false); deck.setRate(Number(e.target.value)); }}
            onDoubleClick={() => deck.setRate(1)}
          />
        </div>
      </div>

      <div className="deck-tools">
        <span className="lbl">LOOP</span>
        {[1, 4, 8].map((n) => (
          <button key={n} className={`btn tiny ${st.loop && Math.abs((st.loop.end - st.loop.start) / (4 * deck.beatPeriod) - n) < 0.01 ? "on" : ""}`}
            disabled={!t} onClick={() => deck.loopBars(n)} title={`Loop ${n} bar${n > 1 ? "s" : ""} (press again to exit)`}>{n}</button>
        ))}
        <button
          type="button"
          className={`btn tiny ${st.slip ? "on" : ""}`}
          disabled={!t}
          onClick={() => deck.toggleSlip()}
          title="SLIP MODE: track keeps running underneath loops and snaps back on release"
        >
          SLIP
        </button>
        <span className="sep" />
        <div className="loop-group">
          <span className="lbl">ROLL</span>
          {([
            [0.5, "1/2"],
            [0.25, "1/4"],
            [0.125, "1/8"],
            [0.0625, "1/16"],
          ] as const).map(([beats, lbl]) => (
            <button
              key={lbl}
              type="button"
              className={`btn tiny ${st.fx.roll && st.rollBeats === beats ? "on" : ""}`}
              disabled={!t || !st.playing}
              onPointerDown={() => deck.fxRoll(true, beats)}
              onPointerUp={() => deck.fxRoll(false)}
              onPointerLeave={(e) => {
                if (e.buttons) deck.fxRoll(false);
              }}
              title={`Hold: ${lbl}-beat stutter roll (slip mode)`}
            >
              {lbl}
            </button>
          ))}
        </div>
        <span className="sep" />
        <div className="loop-group">
          <span className="lbl">JUMP</span>
          <button className="btn tiny" disabled={!t} onClick={() => deck.jumpBars(-4)} title="Jump back 4 bars on the beat">-4B</button>
          <button className="btn tiny" disabled={!t} onClick={() => deck.jumpBars(4)} title="Jump forward 4 bars on the beat">+4B</button>
        </div>
        <span className="sep" />
        <div className="loop-group hotcue-group">
          <span className="lbl">CUES</span>
          {(["IN", "DROP", "PEAK", "OUT"] as const).map((label, idx) => {
            const val = st.hotCues?.[idx] ?? null;
            return (
              <button
                key={label}
                type="button"
                className={`btn btn-hotcue${val != null ? " active" : ""}`}
                data-cue={idx}
                disabled={!t}
                onClick={(e) => deck.triggerHotCue(idx, e.shiftKey)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  deck.clearHotCue(idx);
                }}
                title={val != null ? `Jump to ${label} (${fmtTime(val)}) - Shift+click to set, right-click to clear` : `Set ${label} hot cue at current beat`}
              >
                {label}
              </button>
            );
          })}
        </div>
        <span className="sep" />
        <span className="lbl">GRID</span>
        <button className="btn tiny" disabled={!t} onClick={() => void deck.shiftGrid(-nudgeMs / 1000)} title="Move beat grid 10 ms earlier" aria-label="Move beat grid 10 ms earlier">◀</button>
        <button className="btn tiny" disabled={!t} onClick={() => void deck.shiftGrid(nudgeMs / 1000)} title="Move beat grid 10 ms later" aria-label="Move beat grid 10 ms later">▶</button>
        <button className="btn tiny" disabled={!t} onClick={() => void deck.shiftGrid(deck.beatPeriod / 2)}
          title="Grid is on the offbeat: shift half a beat">½</button>
        <span className="sep" />
        <span className="lbl">STEM</span>
        {(["auto", "full", "drums", "bass", "vocal", "inst"] as const).map((m) => {
          const cur = st.stem ?? "auto";
          const isOn = cur === m;
          const label =
            m === "auto"
              ? cur === "auto" && st.stemEffective && st.stemEffective !== "full"
                ? `AUTO·${
                    st.stemEffective === "drums"
                      ? "DRUMS"
                      : st.stemEffective === "bass"
                      ? "BASS"
                      : st.stemEffective === "vocal"
                      ? "VOX"
                      : "INST"
                  }`
                : "AUTO"
              : m === "full"
              ? "FULL"
              : m === "drums"
              ? "DRUMS"
              : m === "bass"
              ? "BASS"
              : m === "vocal"
              ? "VOX"
              : "INST";
          return (
            <button
              key={m}
              className={`btn tiny ${isOn ? "on" : ""}`}
              disabled={!t}
              onClick={() => deck.setStemMode(cur === m && m !== "auto" ? "auto" : m)}
              title={
                m === "auto"
                  ? "AUTO STEM: automatically isolates vocals or carves an instrumental pocket when both decks play together"
                  : m === "drums"
                  ? "DRUMS STEM: punchy kick, snare & hats (mids scooped)"
                  : m === "bass"
                  ? "BASS STEM: isolate sub & bassline (highs cut)"
                  : m === "vocal"
                  ? "VOCAL / ACAPELLA STEM: isolate the vocal hook (-40 dB sub-bass, 320 Hz HPF) to ride over the other deck's instrumental"
                  : m === "inst"
                  ? "INSTRUMENTAL / DUB STEM: carve out the vocal pocket (-11 dB @ 1 kHz, +2 dB sub) so another song's vocal sits on top"
                  : "FULL: restore and lock full normal spectrum"
              }
            >
              {label}
            </button>
          );
        })}
        {st.loop && <span className="loop-tag mono">LOOP</span>}
      </div>
    </section>
  );
}
