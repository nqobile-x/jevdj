"""NQ DJ's voice: a short spoken line with personality, and the audio for it.

Text: Groq writes the line from real facts about the mix (optional - without a key, varied
template lines are used). Audio: Groq TTS -> Kokoro (if installed) -> the OS voice; without any
of those the frontend falls back to the browser's speechSynthesis.

Built to be cheap: one small text call per line, station idents and command replies never call
the text model, spoken audio is cached by its text (a repeated line costs nothing) and old audio
files are pruned.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import random
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

from app.voice import local_tts

log = logging.getLogger("nqdj.voice")

SYSTEM = (
    "You are NQ DJ, a world-class open-format DJ, MC, and music curator live on the mic. You sound like a real "
    "person: sharp, warm, tapped into global music culture (from hip hop, R&B, house, techno, and UK garage to "
    "amapiano, afrobeats, latin, rock, jazz, and beyond).\n"
    "Say ONE short line, 8 to 20 words, the way a great radio host or selector (Soulection, NTS, Rinse FM, Zane Lowe) "
    "talks to a friend in the booth.\n"
    "How real DJs talk: they react to what just played (back-anchor), shout out the producer or artist, notice the shift "
    "in mood, or speak to the listener directly. Short sentences. Rhythm. Contractions. Plain everyday words.\n"
    "NEVER sound technical. Never say BPM, beats per minute, tempo numbers, musical keys or key codes, energy "
    "levels, phases, transitions, track counts or the clock time. No numbers and no statistics.\n"
    "NEVER sound like an announcer or an AI. Banned: next up, coming up, keep it locked, get ready, buckle up, "
    "vibes, without further ado, sonic, journey, soundscape, tapestry, elevate, groove intact.\n"
    "Use the listener's name only when the ANGLE tells you to. No hashtags, emojis, quotes, brackets, em dashes, or stage directions.\n"
    "Lines in the right voice (examples only - never reuse them):\n"
    "- That last joint set the table right. Sliding straight into Kaytranada now.\n"
    "- Late night energy. Let this D'Angelo record breathe for a second.\n"
    "- Thandi, I know this one's in your heavy rotation. Turn it up.\n"
    "- Left turn coming, trust the selector on this."
)

PERSONA_NOTES = {
    "auto": "adapt your tone naturally to the genre and moment",
    "mc": "club MC energy: punchy, rhythmic, hype when the room is up",
    "host": "warm radio host: storytelling, producer/album context, intimate",
    "crate_digger": "underground selector: dry, sharp, deep-cut appreciation",
    "chill": "late-night companion: calm, low-register, unhurried",
}

ANGLES = [
    "hype the artist, producer, or song by name",
    "shout the listener by name, like a friend across the booth",
    "paint the moment: the day, the time of day, the mood in the room",
    "back-anchor: react briefly to the song that just played, then lead into this one",
    "react to how this song feels after the last one, in feeling words only",
    "talk to the room: set the mood for what is landing now",
]

TEMPLATES = [
    "This one's for you{comma_name}. {Track}.",
    "Ooh, I love this one. {Track}.",
    "Don't go anywhere{comma_name}. {Track}, sliding in smooth.",
    "{daypart} feels{comma_name}. Here's {track}.",
    "Turn this one up{comma_name}. {Track}.",
    "We keep it moving{comma_name}. {Track}.",
    "This one hits different right here. {Track}.",
    "Still {phase_line}{comma_name}. Here's {track}.",
]
INTRO_TEMPLATES = [
    "Good to have you here{comma_name}. NQ DJ on the decks, opening with {track}.",
    "Welcome in{comma_name}. It's NQ DJ, and this {daypart_l} starts with {track}.",
    "NQ DJ in the booth{comma_name}. Easing in with {track}.",
]
SWITCH_TEMPLATES = [
    "You asked for it{comma_name}. New direction: {track}.",
    "Change of scenery. Here's {track}.",
    "Left turn{comma_name}. {Track}, trust me on this one.",
]
IDENT_TEMPLATES = [
    "NQ FM. Open format, mixed live by NQ DJ.",
    "This is NQ FM. No ads, no filler, just the music.",
    "You're on NQ FM{comma_name}, and we're {phase_line}.",
    "NQ FM, the {daypart_l} show. {Track} is on the way.",
    "NQ DJ on NQ FM. {count_line}",
]
MODE_PROMPTS = {
    "intro": "This is the very first song of the set: say hello (by name if you know it) and say you are NQ DJ.",
    "switch": "The listener just asked to switch it up: own the change of direction.",
    "album_intro": "We are starting a full album listening party: introduce the album with genuine host warmth.",
    "album_mid": "We are halfway through the album listening party: share a brief, grounded appreciation of how the record flows.",
    "album_outro": "This is the final track of the album: mark the closing moment naturally.",
    "next": "",
}
PHASE_LINES = {
    "warm-up": "easing into the groove",
    "build": "building into the peak",
    "peak": "right at the peak",
    "cool-down": "bringing it down smooth",
}
BANNED = re.compile(r"\b(next up|coming up|keep it locked|get ready|buckle up|without further ado)\b[,:!. ]*", re.I)
# A line that reads out numbers is not a DJ line. If the model does it anyway, the line is dropped.
TECHNICAL = re.compile(r"\bbpm\b|beats per minute|\bcamelot\b|\b\d{1,2}[AB]\b|\b\d{1,2}:\d{2}\b|\bkey of\b|\btempo of\b|\benergy level", re.I)
KEEP_FILES = 60  # spoken lines kept on disk (the cache); older ones are deleted
_JUNK_TITLE = re.compile(r"\d{4,}|^(download|track|audio|untitled|unknown)\b|^[\W\d_]+$", re.I)
_TITLE_NOISE = re.compile(
    r"\((?:[^)]*)\)|\[(?:[^\]]*)\]|\b(official|lyrics?|lyric video|visuali[sz]er|music video|audio|video|hd|hq|4k|"
    r"full song|free download|prod\.? by .*)\b", re.I)


def spoken_title(title: str | None) -> str:
    """A track title the way you would say it: no '(Official Audio)', no file-name junk. '' if unusable."""
    t = (title or "").replace("_", " ")
    t = re.split(r"\s+(?:ft\.?|feat\.?|featuring)\s+|\s+\|\s+|\s+-\s+Topic$", t, maxsplit=1, flags=re.I)[0]
    t = _TITLE_NOISE.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip(" -,.:;|")
    return "" if not t or _JUNK_TITLE.search(t) or len(t) > 60 else t


def spoken_artist(artist: str | None) -> str:
    """'Kabza De Small, DJ Maphorisa, Ami Faku' -> 'Kabza De Small and DJ Maphorisa'."""
    names = [n.strip() for n in re.split(r",|&|\bx\b|\bfeat\.?\b|\bft\.?\b|\band\b", (artist or "").replace("_", " "), flags=re.I)]
    names = [n for n in names if n and not _JUNK_TITLE.search(n) and len(n) <= 40]
    return " and ".join(names[:2])


def track_phrase(title: str | None, artist: str | None) -> str:
    """How NQ DJ names a track out loud, whatever state its tags are in."""
    t, a = spoken_title(title), spoken_artist(artist)
    if t and a:
        return f"{t} by {a}"
    if t:
        return t
    return f"something from {a}" if a else "a fresh one"


def daypart(hour: int) -> str:
    if hour < 5:
        return "Late night"
    if hour < 12:
        return "Morning"
    if hour < 17:
        return "Afternoon"
    if hour < 21:
        return "Evening"
    return "Night"


def clean_name(raw: str) -> str:
    """A listener name that is safe to store, print and put in a prompt."""
    name = re.sub(r"[^\w '\-]", "", raw or "", flags=re.UNICODE).replace("_", " ")
    name = re.sub(r"\s+", " ", name).strip(" '-")
    return name[:32].strip()


class DJVoice:
    def __init__(self, groq_key: str, groq_model: str, out_dir: Path,
                 tts_model: str = "canopylabs/orpheus-v1-english", tts_voice: str = "troy",
                 listener: str = "") -> None:
        self.listener = clean_name(listener)
        self.groq_key = groq_key
        self.groq_model = groq_model
        self.tts_model = tts_model
        self.tts_voice = tts_voice
        self.out_dir = out_dir
        self._groq = None
        self._kokoro = None
        self._kokoro_failed = False
        self._groq_tts_failed = False
        self._groq_tts_until = 0.0  # rate-limited: don't ask Groq to speak again before this time
        self._stt_failed = False
        self.local_voice = os.getenv("LOCAL_TTS_VOICE", "David")
        self.edge_voice = os.getenv("NQDJ_EDGE_VOICE", "en-ZA-LukeNeural")
        self.allow_edge = os.getenv("NQDJ_EDGE_TTS", "1").strip().lower() not in ("0", "false", "no", "off")
        # The operating system's voice sounds like a robot. It is only used if asked for:
        # by default NQ DJ speaks in a natural voice or shows the line without speaking it.
        self.allow_robot = os.getenv("ALLOW_ROBOT_VOICE", "").strip().lower() in ("1", "true", "yes", "on")
        self.stt_model = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
        self._recent: deque[str] = deque(maxlen=4)  # last lines spoken, so the next one differs
        self._angles: list[str] = []

    @property
    def status(self) -> dict[str, Any]:
        return {"groq": bool(self.groq_key), "groq_tts": bool(self.groq_key and self.tts_model) and not self._groq_tts_failed
                and time.time() >= self._groq_tts_until, "edge": self.allow_edge, "kokoro": self._kokoro_available(),
                "local": self.allow_robot and local_tts.available(),
                "stt": bool(self.groq_key) and not self._stt_failed,
                # seconds until the natural voice is back after a rate limit (0 = available now)
                "groq_tts_retry_s": max(0, int(self._groq_tts_until - time.time()))}

    def _client(self):
        if self._groq is None:
            from groq import Groq

            self._groq = Groq(api_key=self.groq_key, timeout=10.0)
        return self._groq

    def _kokoro_available(self) -> bool:
        if self._kokoro_failed:
            return False
        try:
            import importlib.util

            return importlib.util.find_spec("kokoro") is not None
        except Exception:
            return False

    # ------------------------------------------------------------ text

    def _next_angle(self) -> str:
        """Rotate through the angles in a shuffled order: every line gets a different way in."""
        for _ in range(len(ANGLES) + 1):
            if not self._angles:
                self._angles = random.sample(ANGLES, len(ANGLES))
            angle = self._angles.pop()
            if self.listener or "by name" not in angle:
                return angle
        return ANGLES[0]

    def _fields(self, ctx: dict[str, Any]) -> dict[str, str]:
        now = time.localtime()
        part = daypart(now.tm_hour)
        played = int(ctx.get("played") or 0)
        track = track_phrase(ctx.get("next_title"), ctx.get("next_artist"))
        return {
            "track": track,
            "Track": track[0].upper() + track[1:],
            "title": spoken_title(ctx.get("next_title")) or "this one",
            "phase_line": PHASE_LINES.get(ctx.get("phase", "build"), "keeping it moving"),
            "daypart": part,
            "daypart_l": part.lower(),
            "comma_name": f", {self.listener}" if self.listener else "",
            "space_name": f" {self.listener}" if self.listener else "",
            "count_line": "We're deep in it now and not slowing down." if played > 3 else "Glad you pulled in.",
        }

    def _template(self, ctx: dict[str, Any]) -> str:
        pool = {"intro": INTRO_TEMPLATES, "switch": SWITCH_TEMPLATES, "ident": IDENT_TEMPLATES}.get(
            ctx.get("mode", "next"), TEMPLATES)
        fields = self._fields(ctx)
        fresh = [t for t in pool if t.format(**fields) not in self._recent] or pool
        return random.choice(fresh).format(**fields)

    def _prompt(self, ctx: dict[str, Any]) -> str:
        """Notes for the line, in feeling words only: no number ever reaches the model, so none comes back."""
        f = self._fields(ctx)
        played = int(ctx.get("played") or 0)
        depth = "just getting started" if played < 2 else "a few songs in" if played < 6 else "deep into the set"
        angle = self._next_angle()
        # The name is only handed over when this line should use it; otherwise every line opens with it.
        named = self.listener and ("by name" in angle or ctx.get("mode") == "intro")
        persona = str(ctx.get("persona") or "auto")
        notes = [
            f"Listener: {self.listener if named else 'do not use any name in this line'}",
            f"Moment: {time.strftime('%A')} {f['daypart_l']}",
            f"Set: {depth}, {f['phase_line']}",
            f"Persona style: {PERSONA_NOTES.get(persona, PERSONA_NOTES['auto'])}",
            f"Next song: {f['track']} ({ctx.get('next_genre') or 'music'})",
        ]
        if ctx.get("next_album"):
            notes.append(f"Album: {ctx['next_album']}")
        current = spoken_title(ctx.get("current_title"))
        if current:
            notes.append(f"Playing now: {current}")
        feel = []
        cur_bpm, nxt_bpm = ctx.get("current_bpm"), ctx.get("next_bpm")
        if cur_bpm and nxt_bpm:
            r = float(nxt_bpm) / float(cur_bpm)
            feel.append("picks up the pace" if r > 1.04 else "slows things down" if r < 0.96 else "stays in the same pocket")
        if ctx.get("energy_delta") is not None:
            d = float(ctx["energy_delta"])
            feel.append("lifts the room" if d > 0.06 else "brings it down a notch" if d < -0.06 else "holds the mood")
        if feel:
            notes.append("How the next song feels after this one: " + ", ".join(feel))
        if self._recent:
            notes.append("Your recent lines (do not open the same way): " + " | ".join(self._recent))
        mode = MODE_PROMPTS.get(ctx.get("mode", "next"), "")
        return "\n".join(notes) + f"\nANGLE: {angle}." + (f"\n{mode}" if mode else "")

    def _groq_line(self, ctx: dict[str, Any]) -> str:
        extra: dict[str, Any] = {}
        if "gpt-oss" in self.groq_model or "qwen3" in self.groq_model:
            extra["reasoning_effort"] = "low"  # reasoning models: keep it fast
        resp = self._client().chat.completions.create(
            model=self.groq_model,
            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": self._prompt(ctx)}],
            max_completion_tokens=300,
            temperature=1.0,
            **extra,
        )
        return resp.choices[0].message.content or ""

    @staticmethod
    def clean(text: str) -> str:
        text = text.strip().replace("—", " - ").replace("–", "-")
        text = text.translate(str.maketrans({"“": "", "”": "", "‘": "'", "’": "'", '"': "", "*": ""}))
        text = BANNED.sub("", text)
        text = re.sub(r"\s+", " ", text).strip(" ,:-")
        if text:
            text = text[0].upper() + text[1:]
        words = text.split(" ")
        if len(words) > 22:
            text = " ".join(words[:22]).rstrip(",;:") + "."
        return text

    # ------------------------------------------------------------ audio

    def _cache_name(self, text: str) -> str:
        key = f"{self.tts_model}|{self.tts_voice}|{self.edge_voice}|{self.local_voice}|{text}".encode()
        return hashlib.sha1(key).hexdigest()[:24] + ".wav"

    def _prune(self) -> None:
        try:
            files = sorted(self.out_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[KEEP_FILES:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def _speak(self, text: str) -> str | None:
        """Best voice available: cache -> Groq -> Edge neural -> Kokoro -> OS voice."""
        name = self._cache_name(text)
        path = self.out_dir / name
        try:
            if path.is_file() and path.stat().st_size > 44:
                os.utime(path)  # recently used: keep it in the cache
                return name
        except OSError:
            pass
        self.out_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.part.wav")
        try:
            ok = (self._speak_groq(text, tmp) or self._speak_edge(text, tmp)
                  or self._speak_kokoro(text, tmp)
                  or (self.allow_robot and local_tts.speak_to_file(text, tmp, self.local_voice)))
            if not ok or not tmp.is_file() or tmp.stat().st_size <= 44:
                return None
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        self._prune()
        return name

    def _speak_edge(self, text: str, out: Path) -> bool:
        """Free neural TTS (South African voice) when Groq TTS is unavailable or rate-limited."""
        if not self.allow_edge or not (self.groq_key or os.getenv("NQDJ_EDGE_TTS") == "1"):
            return False
        try:
            import wave

            import edge_tts
            import miniaudio

            comm = edge_tts.Communicate(text, self.edge_voice, rate="+4%", connect_timeout=10)
            mp3 = b"".join(ch["data"] for ch in comm.stream_sync() if ch.get("type") == "audio")
            if not mp3:
                return False
            decoded = miniaudio.decode(
                mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=24000,
            )
            pcm = memoryview(decoded.samples).tobytes()
            if not pcm:
                return False
            with wave.open(str(out), "wb") as wf:
                wf.setnchannels(decoded.nchannels)
                wf.setsampwidth(2)
                wf.setframerate(decoded.sample_rate)
                wf.writeframes(pcm)
            return True
        except Exception as exc:
            log.warning("Edge neural TTS failed, falling back: %s", str(exc)[:160])
            return False

    def _speak_groq(self, text: str, out: Path) -> bool:
        """Groq-hosted Orpheus TTS: no local model needed."""
        if not self.groq_key or not self.tts_model or self._groq_tts_failed or time.time() < self._groq_tts_until:
            return False
        try:
            audio = self._client().audio.speech.create(
                model=self.tts_model, voice=self.tts_voice, input=text, response_format="wav",
            )
            out.write_bytes(audio.read())
            return True
        except Exception as exc:
            log.warning("Groq TTS failed, falling back: %s", str(exc)[:160])
            msg = str(exc)
            if "429" in msg or "rate limit" in msg.lower():
                # Free tier used up: wait until Groq says to try again (default 30 min).
                m = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", msg)
                wait = 1800.0
                if m and any(m.groups()):
                    h, mi, se = (float(g) if g else 0.0 for g in m.groups())
                    wait = h * 3600 + mi * 60 + se + 5
                self._groq_tts_until = time.time() + wait
            elif "model" in msg.lower() or "401" in msg:
                self._groq_tts_failed = True
            return False

    def _speak_kokoro(self, text: str, out: Path) -> bool:
        if not self._kokoro_available():
            return False
        try:
            import numpy as np
            import soundfile as sf

            if self._kokoro is None:
                from kokoro import KPipeline

                self._kokoro = KPipeline(lang_code="b")  # British English is closest to SA English
            chunks = [audio for _gs, _ps, audio in self._kokoro(text, voice="bm_george")]
            if not chunks:
                return False
            sf.write(out, np.concatenate([np.asarray(c) for c in chunks]), 24000, format="WAV")
            return True
        except Exception as exc:
            log.warning("Kokoro failed, disabling: %s", exc)
            self._kokoro_failed = True
            return False

    # ------------------------------------------------------------ public

    async def line(self, ctx: dict[str, Any]) -> dict[str, Any]:
        """A DJ line for a track change. Station idents are templates only (no text-model call)."""
        source = "template"
        text = ""
        if self.groq_key and ctx.get("mode") != "ident":
            try:
                text = self.clean(await asyncio.to_thread(self._groq_line, ctx))
                source = "groq"
            except Exception as exc:
                log.warning("Groq failed: %s", exc)
        if len(text.split()) < 3 or TECHNICAL.search(text):
            # empty, cut off, or it read out numbers like a spec sheet: a built-in line beats a bad one
            text, source = self._template(ctx), "template"
        self._recent.append(text)
        return await self.say(text, source)

    async def say(self, text: str, source: str = "template") -> dict[str, Any]:
        """Speak a ready-made line (command replies, greetings)."""
        audio = await asyncio.to_thread(self._speak, text)
        # silent: no natural voice right now. The app shows the line instead of reading it in a robot voice.
        return {"text": text, "source": source, "audio_url": f"/voice/audio/{audio}" if audio else None,
                "silent": audio is None and not self.allow_robot}

    def transcribe(self, data: bytes, filename: str = "speech.webm") -> str:
        """Speech to text for voice commands (Groq Whisper). Raises if unavailable."""
        if not self.groq_key:
            raise RuntimeError("voice input needs GROQ_API_KEY in .env")
        try:
            resp = self._client().audio.transcriptions.create(
                file=(filename, data), model=self.stt_model, language="en", temperature=0.0,
                prompt="NQ DJ voice command: switch it up, mix now, play amapiano, afro house, gqom, turn it up.",
            )
        except Exception as exc:
            if "401" in str(exc) or "model" in str(exc).lower():
                self._stt_failed = True
            raise
        return (getattr(resp, "text", "") or "").strip()
