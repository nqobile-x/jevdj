import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { MoodOptions, MoodStatus } from "../types";

export interface MoodChoice {
  mood?: string;
  text?: string;
  source: "auto" | "library";
}

interface Props {
  current: MoodStatus | null;
  checkIn: boolean; // the DJ asking again after a couple of hours
  onStart: (choice: MoodChoice) => Promise<void>;
  onStop: () => void;
  onClose: () => void;
}

/** 24HR mode: NQ DJ asks how you're feeling, then mixes the best music for it all day. */
export function MoodPicker({ current, checkIn, onStart, onStop, onClose }: Props) {
  const [opts, setOpts] = useState<MoodOptions | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [offline, setOffline] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const first = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    api.moodOptions()
      .then((o) => {
        setOpts(o);
        setPick(current?.active && current.mood ? current.mood.id : o.suggested);
      })
      .catch((e) => setError((e as Error).message));
    // Load once per open: later mood updates must not reset the listener's pick.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (opts) first.current?.focus();
  }, [opts]);

  const go = async (choice: MoodChoice) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await onStart(choice);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  const submit = () => {
    const said = text.trim();
    void go(said ? { text: said, source: offline ? "library" : "auto" } : { mood: pick ?? undefined, source: offline ? "library" : "auto" });
  };

  const title = checkIn && current?.mood ? `STILL FEELING ${current.mood.label.toUpperCase()}?` : "HOW YOU FEELING?";
  const copy = checkIn && current?.mood
    ? "Been riding this vibe a while. Keep it going, or switch the mood?"
    : opts?.greeting ?? "Tell me the vibe and I'll mix the best music for it, all day.";

  return (
    <div className="help-backdrop" role="presentation">
      <form
        className="help name-modal mood-modal" role="dialog" aria-modal="true" aria-labelledby="mood-title"
        onSubmit={(e) => { e.preventDefault(); submit(); }}
        onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}
      >
        <div className="panel-title" id="mood-title">
          <span className="mood-badge">24HR</span> {title}
        </div>
        <p className="name-copy">{copy}</p>
        {!opts && !error && <div className="mono dim small">Loading moods...</div>}
        {opts && (
          <div className="mood-grid" role="radiogroup" aria-label="Mood">
            {opts.moods.map((m, i) => (
              <button
                key={m.id}
                ref={i === 0 ? first : undefined}
                type="button"
                role="radio"
                aria-checked={pick === m.id && !text.trim()}
                className={`mood-chip ${pick === m.id && !text.trim() ? "on" : ""} ${opts.suggested === m.id ? "suggested" : ""}`}
                onClick={() => { setPick(m.id); setText(""); }}
                onDoubleClick={() => void go({ mood: m.id, source: offline ? "library" : "auto" })}
                title={opts.suggested === m.id ? `${m.line} - my pick for right now` : m.line}
              >
                <span className="mood-label">{m.label}</span>
                <span className="mood-line">{m.line}</span>
              </button>
            ))}
          </div>
        )}
        <input
          className="search name-input" value={text} maxLength={200} aria-label="Or tell NQ DJ how you feel"
          placeholder={'or say it: "lit but not too loud", "gym time", "Sunday with the fam"'}
          onChange={(e) => setText(e.target.value)}
        />
        <label className="mood-offline mono small">
          <input type="checkbox" checked={offline} onChange={(e) => setOffline(e.target.checked)} />
          MY CRATE ONLY (no streaming, saves data)
        </label>
        {error && <div className="ask-last bad">{error}</div>}
        <div className="name-actions">
          {current?.active && (
            <button type="button" className="btn small" onClick={onStop}>END 24HR</button>
          )}
          <button type="button" className="btn small" onClick={onClose}>
            {checkIn && current?.active ? "KEEP IT GOING" : "CANCEL"}
          </button>
          <button type="submit" className="btn small go" disabled={busy || (!pick && !text.trim())}>
            {busy ? "DIGGING..." : "LET'S GO"}
          </button>
        </div>
      </form>
    </div>
  );
}
