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

from app.brain import genres
from app.voice import local_tts, mc_lines

log = logging.getLogger("nqdj.voice")

SYSTEM = (
    "You are NQ DJ, the MC on the mic at a live set. You are a person with taste and a big personality, talking over "
    "the record while it plays. You know every scene: hip hop, R&B, amapiano, gqom, afrobeats, house, garage, "
    "dancehall, latin, rock, all of it. You are from Johannesburg and it shows now and then, lightly.\n"
    "Say 6 to 24 words out loud, the way it would really come out of your mouth: fragments, contractions, a reaction, "
    "then the record. A drawn-out word or a shout is fine when the room is up. One thought, not a speech.\n"
    "Usually name the artist or the song, and the album when the notes give you one. Only use facts from the notes: "
    "never make up an album, a year, a producer, a chart position or a story.\n"
    "Change shape every time. Sometimes a shout, sometimes a quiet aside, sometimes a question, sometimes just the "
    "name and a reaction.\n"
    "Match the scene of the song in your slang, and never force slang from another one.\n"
    "Start with ONE delivery word in square brackets for how you say it, one of: "
    "[hyped] [excited] [warm] [playful] [smooth] [laid back] [cool] [low and slow]. Nothing else in brackets.\n"
    "NEVER sound technical: no BPM, tempo numbers, keys, energy levels, phases, transitions, track counts or clock "
    "times. No statistics.\n"
    "NEVER sound like an announcer or an AI. Banned: next up, coming up, keep it locked, get ready, buckle up, "
    "vibes, without further ado, sonic, journey, soundscape, tapestry, elevate, groove intact.\n"
    "Use the listener's name only when the ANGLE tells you to. No hashtags, emojis, quotes, em dashes.\n"
    "Do not describe the night, the city, the lights, the air, the room or how the music feels. No poetry, no lists of "
    "adjectives. Talk about the record and the person like you would to a mate.\n"
    "Lines with the right feel (never reuse them or their names):\n"
    + "\n".join(f"- [{how}] {line}" for how, line in (*mc_lines.LOUD[:3], *mc_lines.MID[:4], *mc_lines.QUIET[:3])).replace(
        "{artist}", "ARTIST").replace("{title}", "SONG").replace("{album}", "ALBUM").replace("{name}", "NAME")
    + "\nWrite THREE different options, one per line, nothing else."
)

# How each delivery sounds on each voice: a direction for the expressive one, speed and pitch for the other.
DELIVERY = {
    "hyped": ("excited", "+14%", "+10Hz"), "excited": ("excited", "+10%", "+6Hz"),
    "playful": ("cheerful", "+6%", "+4Hz"), "warm": ("warm", "+0%", "+0Hz"),
    "smooth": ("smooth", "-4%", "-3Hz"), "laid back": ("casual", "-4%", "-2Hz"),
    "cool": ("casual", "+2%", "-2Hz"), "low and slow": ("breathy", "-10%", "-6Hz"),
}
_DELIVERY_TAG = re.compile(r"^\s*\[([a-z -]{2,24})\]\s*", re.I)
_BRACKETS = re.compile(r"\[[^\]]*\]")
TTS_MAX_CHARS = 200  # the expressive voice refuses anything longer


def split_delivery(text: str) -> tuple[str | None, str]:
    """"[hyped] That's Drake!" -> ("hyped", "That's Drake!"). Brackets are never shown or read out."""
    m = _DELIVERY_TAG.match(text or "")
    how = m.group(1).lower().strip() if m else None
    return (how if how in DELIVERY else None), _BRACKETS.sub("", text or "").strip()


PERSONA_NOTES = {
    "auto": "adapt your tone naturally to the genre and moment",
    "mc": "club MC energy: punchy, rhythmic, hype when the room is up",
    "host": "warm radio host: storytelling, producer/album context, intimate",
    "crate_digger": "underground selector: dry, sharp, deep-cut appreciation",
    "chill": "late-night companion: calm, low-register, unhurried",
}

ANGLES = [
    "shout the artist and the record by name, and the album if you have it",
    "shout the listener by name, like a friend across the booth",
    "nod to the time of day in three words at most, then the record",
    "back-anchor: react briefly to the song that just played, then lead into this one",
    "say what changes when this one lands, in plain words",
    "dare them, or ask them something, about this record",
    "keep it tiny: just the name and one reaction",
    "tease it: make them want it before you say who it is",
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
# What a hype-man bot says. One of these in a line and the model is asked again, once.
CLICHE = re.compile(
    r"\bvibes?\b|\bon fire\b|dropping (?:that|the) (?:fire|heat)|flying high|through the speakers|shook the walls|"
    r"\bheart'?s? racing\b|feel (?:that|the) (?:\w+ )?(?:lift|heat|pulse|energy|groove|rhythm|beat|bass)|\bsonic\b|\bjourney\b|"
    r"\bcity\b|\bglow\b|\bmoon(?:light)?\b|\bmelt|\bunfold|\bunwind\b|\bbreathe\b|\blet (?:it|that \w+) (?:ride|wash|settle)\b|"
    r"\belevate|\bunleash|\bsoulful\b|\bpure (?:magic|fire)\b|take (?:us|you) (?:higher|away)", re.I)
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
        self.line_model = os.getenv("GROQ_LINE_MODEL", "openai/gpt-oss-120b").strip() or groq_model
        self.written_share = 0.35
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
        self._recent: deque[str] = deque(maxlen=8)  # last lines spoken, so the next one differs
        self._angles: list[str] = []
        self._used: deque[str] = deque(maxlen=24)  # book lines said lately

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
        angle = self._next_angle()
        # The name is only handed over when this line should use it; otherwise every line opens with it.
        named = self.listener and ("by name" in angle or ctx.get("mode") == "intro")
        persona = str(ctx.get("persona") or "auto")
        # Same shape as EXAMPLES, and little else: every extra note about mood comes back as bad poetry.
        notes = [f"Listener: {self.listener}"] if named else []
        genre = str(ctx.get("next_genre") or "").strip()
        notes.append(f"Next song: {f['track']}" + (f" ({genre})" if genre else ""))
        if ctx.get("next_album"):
            notes.append(f"It is off the album: {ctx['next_album']}")
        current = spoken_title(ctx.get("current_title"))
        if current and "just played" in angle:
            notes.append(f"Just played: {current}")
        if "time of day" in angle:
            notes.append(f"Right now: {time.strftime('%A')} {f['daypart_l']}")
        energy = ctx.get("next_energy")
        quiet = (energy is not None and energy < 0.45) or ctx.get("phase") == "cool-down"
        loud = energy is not None and energy > 0.62 and ctx.get("phase") in ("build", "peak")
        notes.append("Delivery that fits this record: " + (
            "quiet and close" if quiet else "loud and up" if loud else "relaxed and sure of itself"))
        if persona != "auto":
            notes.append(f"Tonight you are the {PERSONA_NOTES.get(persona, PERSONA_NOTES['auto'])}")
        if self._recent:
            notes.append("Your recent lines (do not open the same way): " + " | ".join(self._recent))
        mode = MODE_PROMPTS.get(ctx.get("mode", "next"), "")
        return "\n".join(notes) + f"\nANGLE: {angle}." + (f"\n{mode}" if mode else "")

    def _groq_line(self, ctx: dict[str, Any]) -> str:
        """The best of the lines the model offers, still carrying its [delivery] tag."""
        messages = [{"role": "system", "content": SYSTEM}]
        messages.append({"role": "user", "content": self._prompt(ctx)})
        last: Exception | None = None
        for model in dict.fromkeys((self.line_model, self.groq_model)):  # the stronger writer, then the usual one
            extra: dict[str, Any] = {"reasoning_effort": "low"} if "gpt-oss" in model or "qwen3" in model else {}
            try:
                resp = self._client().chat.completions.create(
                    model=model, messages=messages, max_completion_tokens=1200, temperature=0.8, **extra)
                return self.best_line(resp.choices[0].message.content or "", self._facts(ctx), self.listener)
            except Exception as exc:
                last = exc
        raise last or RuntimeError("no model answered")

    @staticmethod
    def _facts(ctx: dict[str, Any], listener: str = "") -> dict[str, str]:
        """What is really known about the song. Anything missing stays empty, and is then never mentioned."""
        artist = spoken_artist(ctx.get("next_artist"))
        return {"title": spoken_title(ctx.get("next_title")) or "", "artist": artist or "",
                "album": str(ctx.get("next_album") or ""), "name": listener}

    def _feel(self, ctx: dict[str, Any]) -> str:
        energy, phase = ctx.get("next_energy"), ctx.get("phase")
        if phase == "cool-down" or (energy is not None and energy < 0.45) or ctx.get("persona") == "chill":
            return "quiet"
        loud = energy is not None and energy > (0.5 if ctx.get("persona") == "mc" else 0.62)
        return "loud" if loud and phase in ("build", "peak") else "mid"

    def _book_line(self, ctx: dict[str, Any]) -> tuple[str, str] | None:
        """A line from the MC's own book. The listener is named now and then, not every time."""
        mode = str(ctx.get("mode") or "next")
        if mode not in ("next", "intro", "switch"):
            return None
        use_name = self.listener if mode == "intro" or random.random() < 0.3 else ""
        prof = genres.profile_for_genre(ctx.get("next_genre"))
        return mc_lines.pick(self._facts(ctx, use_name), feel=self._feel(ctx), family=prof.family if prof else None,
                             mode=mode, used=self._used)

    @classmethod
    def best_line(cls, raw: str, facts: dict[str, str] | None = None, listener: str = "") -> str:
        """An option a person would say and that claims nothing we did not tell it. Empty if there is none."""
        options = [re.sub(r"^\s*(?:[-*]|\d[.)])\s*", "", ln).strip() for ln in raw.splitlines() if ln.strip()]
        good = []
        for option in options:
            text = cls.clean(split_delivery(option)[1])
            if cls.sayable(text) and (facts is None or mc_lines.claims_only_facts(text, facts, listener)):
                good.append(option)
        return random.choice(good) if good else ""

    @staticmethod
    def sayable(text: str) -> bool:
        words = text.split()
        # "Smooth, mellow, lingering, midnight": a list of moods is not something anyone says
        return 2 <= len(words) <= 28 and text.count(",") < max(3, len(words) / 3) and not (
            CLICHE.search(text) or TECHNICAL.search(text))

    @staticmethod
    def clean(text: str) -> str:
        text = text.strip().replace("—", " - ").replace("–", "-")
        text = text.translate(str.maketrans({"“": "", "”": "", "‘": "'", "’": "'", '"': "", "*": ""}))
        text = re.sub(r"[\u2010\u2011]", "-", text)
        text = re.sub(r"[^\x20-\u024f]", "", text)  # emojis and symbols: nobody can say them
        text = BANNED.sub("", text)
        text = re.sub(r"\s+", " ", text).strip(" ,:-")
        if text:
            text = text[0].upper() + text[1:]
        words = text.split(" ")
        if len(words) > 30:
            text = " ".join(words[:30]).rstrip(",;:") + "."
        return text

    # ------------------------------------------------------------ audio

    def _cache_name(self, text: str, how: str | None = None) -> str:
        key = f"{how or ''}|{self.tts_model}|{self.tts_voice}|{self.edge_voice}|{self.local_voice}|{text}".encode()
        return hashlib.sha1(key).hexdigest()[:24] + ".wav"

    def _prune(self) -> None:
        try:
            files = sorted(self.out_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[KEEP_FILES:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def _speak(self, text: str, how: str | None = None) -> str | None:
        """Best voice available: cache -> Groq -> Edge neural -> Kokoro -> OS voice."""
        name = self._cache_name(text, how)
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
            ok = (self._speak_groq(text, tmp, how) or self._speak_edge(text, tmp, how)
                  or self._speak_kokoro(text, tmp)
                  or (self.allow_robot and local_tts.speak_to_file(text, tmp, self.local_voice)))
            if not ok or not tmp.is_file() or tmp.stat().st_size <= 44:
                return None
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        self._prune()
        return name

    def _speak_edge(self, text: str, out: Path, how: str | None = None) -> bool:
        """Free neural TTS (South African voice) when Groq TTS is unavailable or rate-limited."""
        if not self.allow_edge or not (self.groq_key or os.getenv("NQDJ_EDGE_TTS") == "1"):
            return False
        try:
            import wave

            import edge_tts
            import miniaudio

            _, rate, pitch = DELIVERY.get(how or "", ("", "+4%", "+0Hz"))
            comm = edge_tts.Communicate(text, self.edge_voice, rate=rate, pitch=pitch, connect_timeout=10)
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

    def _speak_groq(self, text: str, out: Path, how: str | None = None) -> bool:
        """Groq-hosted Orpheus TTS: no local model needed."""
        if not self.groq_key or not self.tts_model or self._groq_tts_failed or time.time() < self._groq_tts_until:
            return False
        directed = f"[{DELIVERY[how][0]}] {text}" if how in DELIVERY and "orpheus-v1-english" in self.tts_model else text
        if len(directed) > TTS_MAX_CHARS:
            directed = text
        if len(directed) > TTS_MAX_CHARS:
            return False
        try:
            audio = self._client().audio.speech.create(
                model=self.tts_model, voice=self.tts_voice, input=directed, response_format="wav",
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
        how: str | None = None
        # Most lines come from the MC's own book (instant, free, works offline); the model writes the rest,
        # and its line is only used if it sounds like a person and every name in it is real.
        written = self.groq_key and ctx.get("mode") != "ident" and (
            str(ctx.get("mode") or "").startswith("album") or random.random() < self.written_share)
        if written:
            try:
                how, raw = split_delivery(await asyncio.to_thread(self._groq_line, ctx))
                text = self.clean(raw)
                source = "groq"
            except Exception as exc:
                log.warning("Groq failed: %s", exc)
        if not self.sayable(text):
            how, text = self._book_line(ctx) or (None, self._template(ctx))
            source = "template"
        self._recent.append(text)
        return await self.say(text, source, how)

    async def say(self, text: str, source: str = "template", how: str | None = None) -> dict[str, Any]:
        """Speak a ready-made line (command replies, greetings)."""
        audio = await asyncio.to_thread(self._speak, text, how)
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
