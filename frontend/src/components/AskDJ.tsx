import { useEffect, useRef, useState } from "react";
import { api, type CommandResult } from "../api";

interface Props {
  /** Carry out a typed or spoken request. Resolves with what NQ DJ understood and answered. */
  onCommand: (text: string) => Promise<CommandResult>;
  /** Server-side speech-to-text is available (works in the desktop app too). */
  canTranscribe: boolean;
  listener: string;
  onRename: () => void;
  onListening: (on: boolean) => void;
}

type SpeechRec = { lang: string; interimResults: boolean; maxAlternatives: number; start: () => void; stop: () => void;
  onresult: ((e: { results: { 0: { transcript: string } }[] }) => void) | null; onerror: (() => void) | null; onend: (() => void) | null };

function browserRecognizer(): SpeechRec | null {
  const w = window as unknown as { SpeechRecognition?: new () => SpeechRec; webkitSpeechRecognition?: new () => SpeechRec };
  const Ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition;
  return Ctor ? new Ctor() : null;
}

/**
 * Voice mode: talk to NQ DJ (hold the mic) or type. "switch it up", "mix now", "play some gqom",
 * "turn it up", "louder", "radio mode", "what's playing", "call me Thandi"...
 */
export function AskDJ({ onCommand, canTranscribe, listener, onRename, onListening }: Props) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [rec, setRec] = useState(false);
  const [last, setLast] = useState<{ heard: string; reply: string; ok: boolean } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const media = useRef<{ recorder: MediaRecorder; stream: MediaStream; chunks: Blob[] } | null>(null);
  const speech = useRef<SpeechRec | null>(null);
  const canRecord = canTranscribe && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";
  const canSpeech = !canRecord && !!((window as unknown as Record<string, unknown>).SpeechRecognition
    ?? (window as unknown as Record<string, unknown>).webkitSpeechRecognition);

  // "/" jumps to the box from anywhere.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)) return;
      e.preventDefault();
      input.current?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => () => {
    media.current?.stream.getTracks().forEach((t) => t.stop());
    speech.current?.stop();
  }, []);

  const send = async (said: string) => {
    const q = said.trim();
    if (!q || busy) return;
    setBusy(true);
    try {
      const r = await onCommand(q);
      setLast({ heard: r.heard, reply: r.reply.text, ok: r.action !== "unknown" && r.action !== "not_found" });
      setText("");
    } catch (e) {
      setLast({ heard: q, reply: (e as Error).message, ok: false });
    } finally {
      setBusy(false);
    }
  };

  const fail = (msg: string) => setLast({ heard: "", reply: msg, ok: false });

  const startTalk = async () => {
    if (rec || busy) return;
    if (canRecord) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
        const recorder = new MediaRecorder(stream);
        const chunks: Blob[] = [];
        recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
        recorder.onstop = () => {
          stream.getTracks().forEach((t) => t.stop());
          media.current = null;
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          setBusy(true);
          api.transcribe(blob)
            .then((r) => (r.text ? (setBusy(false), send(r.text)) : fail("I didn't hear anything - hold the mic and talk")))
            .catch((e: Error) => fail(e.message))
            .finally(() => setBusy(false));
        };
        media.current = { recorder, stream, chunks };
        recorder.start();
        setRec(true);
        onListening(true);
      } catch {
        fail("Microphone blocked - allow it for NQ DJ, or type your request");
      }
    } else if (canSpeech) {
      const r = browserRecognizer();
      if (!r) return;
      r.lang = "en-ZA";
      r.interimResults = false;
      r.maxAlternatives = 1;
      r.onresult = (e) => void send(e.results[0][0].transcript);
      r.onerror = () => fail("I didn't catch that - try again or type it");
      r.onend = () => {
        setRec(false);
        onListening(false);
        speech.current = null;
      };
      speech.current = r;
      r.start();
      setRec(true);
      onListening(true);
    }
  };

  const stopTalk = () => {
    if (!rec) return;
    setRec(false);
    onListening(false);
    if (media.current?.recorder.state === "recording") media.current.recorder.stop();
    speech.current?.stop();
  };

  const micTitle = canRecord || canSpeech
    ? "Hold and talk to NQ DJ: switch it up, mix now, play some gqom, louder, radio mode..."
    : "Talking needs GROQ_API_KEY in .env (speech-to-text). Typing works everywhere, offline too.";

  return (
    <div className="ask">
      <div className="ask-row">
        <button
          className={`btn tiny mic ${rec ? "rec" : ""}`} disabled={!(canRecord || canSpeech) || busy} title={micTitle}
          aria-label="Hold to talk to NQ DJ" aria-pressed={rec}
          onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); void startTalk(); }}
          onPointerUp={stopTalk} onPointerCancel={stopTalk}
          onKeyDown={(e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); void startTalk(); } }}
          onKeyUp={(e) => { if (e.key === " " || e.key === "Enter") stopTalk(); }}
        >
          {rec ? "● LISTENING" : "🎙 TALK"}
        </button>
        <input
          ref={input} className="search ask-input" value={text} maxLength={300} disabled={busy}
          placeholder={`Ask NQ DJ${listener ? `, ${listener}` : ""}: "switch it up", "play some gqom", "radio mode"...`}
          aria-label="Ask NQ DJ"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void send(text); if (e.key === "Escape") e.currentTarget.blur(); }}
        />
        <button className="btn tiny go" disabled={busy || !text.trim()} onClick={() => void send(text)}>{busy ? "..." : "SEND"}</button>
        <button className="btn tiny" onClick={onRename} title="Change the name NQ DJ calls you">{listener ? listener.toUpperCase() : "YOUR NAME"}</button>
      </div>
      {last && (
        <div className={`ask-last ellipsis ${last.ok ? "" : "bad"}`} title={last.reply}>
          {last.heard && <span className="dim">“{last.heard}” → </span>}{last.reply}
        </div>
      )}
    </div>
  );
}
