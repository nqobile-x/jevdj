import { useEffect, useRef, useState } from "react";
import { api, type CommandResult } from "../api";
import type { ChatMessage } from "../types";

interface Props {
  /** Carry out a typed or spoken request. Resolves with what NQ DJ understood and answered. */
  onCommand: (text: string) => Promise<CommandResult>;
  /** Server-side speech-to-text is available (works in the desktop app too). */
  canTranscribe: boolean;
  listener: string;
  onRename: () => void;
  onListening: (on: boolean) => void;
  messages?: ChatMessage[];
  onClearChat?: () => void;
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
export function AskDJ({ onCommand, canTranscribe, listener, onRename, onListening, messages = [], onClearChat }: Props) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [rec, setRec] = useState(false);
  const [last, setLast] = useState<{ heard: string; reply: string; ok: boolean } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const media = useRef<{ recorder: MediaRecorder; stream: MediaStream; chunks: Blob[] } | null>(null);
  const speech = useRef<SpeechRec | null>(null);
  const canRecord = canTranscribe && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";
  const canSpeech = !canRecord && !!((window as unknown as Record<string, unknown>).SpeechRecognition
    ?? (window as unknown as Record<string, unknown>).webkitSpeechRecognition);

  useEffect(() => {
    if (threadRef.current) {
      threadRef.current.scrollTop = threadRef.current.scrollHeight;
    }
  }, [messages.length]);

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

  const latestChips = [...messages].reverse().find((m) => m.role === "dj" && m.chips?.length)?.chips ?? [];

  return (
    <div className="ask">
      {messages.length > 0 && (
        <div className="chat-thread" ref={threadRef}>
          {messages.slice(-16).map((m) => (
            <div key={m.id} className={`chat-bubble ${m.role}`}>
              <span className="chat-role mono">{m.role === "user" ? (listener || "YOU").toUpperCase() : "NQ DJ"}</span>
              <span className="chat-text">{m.text}</span>
              {m.action && m.action !== "chat" && m.action !== "unknown" && (
                <span className="tag">{m.action.replace(/_/g, " ").toUpperCase()}</span>
              )}
            </div>
          ))}
        </div>
      )}
      {latestChips.length > 0 && (
        <div className="chat-chips">
          {latestChips.map((ch) => (
            <button key={ch} type="button" className="chat-chip" disabled={busy} onClick={() => void send(ch)}>
              {ch}
            </button>
          ))}
          {onClearChat && messages.length > 0 && (
            <button type="button" className="chat-chip dim" onClick={onClearChat} title="Clear chat history">CLEAR</button>
          )}
        </div>
      )}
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
          placeholder={`Talk to NQ DJ${listener ? `, ${listener}` : ""}: "play album...", "discovery mode", "how's the vibe?"...`}
          aria-label="Ask NQ DJ"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void send(text); if (e.key === "Escape") e.currentTarget.blur(); }}
        />
        <button className="btn tiny go" disabled={busy || !text.trim()} onClick={() => void send(text)}>{busy ? "..." : "SEND"}</button>
        <button className="btn tiny" onClick={onRename} title="Change the name NQ DJ calls you">{listener ? listener.toUpperCase() : "YOUR NAME"}</button>
      </div>
      {last && messages.length === 0 && (
        <div className={`ask-last ellipsis ${last.ok ? "" : "bad"}`} title={last.reply}>
          {last.heard && <span className="dim">"{last.heard}" → </span>}{last.reply}
        </div>
      )}
    </div>
  );
}
