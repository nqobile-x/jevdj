import { useEffect, useRef, useState } from "react";

interface Props {
  current: string;
  onSave: (name: string) => Promise<void>;
  onClose: () => void;
}

/** NQ DJ asks who it is playing for. The name is stored on this machine and used on the mic. */
export function NameModal({ current, onSave, onClose }: Props) {
  const [name, setName] = useState(current);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    input.current?.focus();
    input.current?.select();
  }, []);

  const submit = async () => {
    const n = name.trim();
    if (!n || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onSave(n);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="help-backdrop" role="presentation">
      <form
        className="help name-modal" role="dialog" aria-modal="true" aria-labelledby="name-title"
        onSubmit={(e) => { e.preventDefault(); void submit(); }}
        onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}
      >
        <div className="panel-title" id="name-title">{current ? "WHAT SHOULD I CALL YOU?" : "HEITA! I'M NQ DJ."}</div>
        <p className="name-copy">
          {current
            ? "Give me the name you want to hear on the mic."
            : "Your DJ, your station. Before I touch the decks - what's your name? I'll use it on the mic."}
        </p>
        <input
          ref={input} className="search name-input" value={name} maxLength={32} placeholder="Your name" aria-label="Your name"
          autoComplete="given-name" onChange={(e) => setName(e.target.value)}
        />
        {error && <div className="ask-last bad">{error}</div>}
        <div className="name-actions">
          <button type="button" className="btn small" onClick={onClose}>{current ? "CANCEL" : "SKIP FOR NOW"}</button>
          <button type="submit" className="btn small go" disabled={busy || !name.trim()}>{busy ? "SAVING..." : "LET'S GO"}</button>
        </div>
      </form>
    </div>
  );
}
