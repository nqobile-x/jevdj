"""Plans and renders one live mashup: eight bars of another song's voice over the song that is playing.

The guest can be any song on disk, from any genre: that is the surprise. It must fit, though: same or
neighbouring key, a tempo within reach, and a stretch where it really sings or raps. The clip comes out at
the live song's own tempo and in the guest's own pitch, so the two stay in key whatever the deck does.
"""

from __future__ import annotations

import logging
import random
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from app.analysis import stems

log = logging.getLogger("nqdj.mashup")

BARS = 8
MAX_STRETCH = 0.09
RAP = re.compile(r"hip.?hop|rap|trap|drill|grime|kwaito", re.I)
_SONG = re.compile(r"[(\[].*?[)\]]|feat\.?.*|ft\.?.*|[^a-z0-9 ]", re.I)


def key_distance(a: str | None, b: str | None) -> int:
    pa, pb = re.match(r"^(\d+)([AB])$", a or ""), re.match(r"^(\d+)([AB])$", b or "")
    if not pa or not pb:
        return 9
    d = abs(int(pa[1]) - int(pb[1]))
    return min(d, 12 - d) + (pa[2] != pb[2])


def phrase_offset(t: dict[str, Any]) -> int:
    """Which bar of every eight the song turns on (same rule as performer.ts)."""
    e = np.asarray(t.get("energy_bars") or [], dtype=float)
    best, best_score = 0, -1.0
    for off in range(8):
        turns = [abs(e[i:i + 2].mean() - e[i - 2:i].mean()) for i in range(off or 8, len(e) - 1, 8) if i >= 2]
        score = float(np.mean(turns)) + (0.03 if off == 0 else 0) if turns else 0.0
        if score > best_score:
            best, best_score = off, score
    return best


def _avg(xs: list[float] | None, a: int, b: int) -> float:
    part = (xs or [])[max(0, a):max(0, b)]
    return float(np.mean(part)) if part else 0.0


def tempo(live: dict[str, Any], guest: dict[str, Any]) -> tuple[float, float] | None:
    """(guest beats per live beat, stretch) or None when the voice would have to be bent too far."""
    if not live.get("bpm") or not guest.get("bpm"):
        return None
    ratio = guest["bpm"] / live["bpm"]
    mult = min((0.5, 1.0, 2.0), key=lambda m: abs(ratio / m - 1))
    stretch = ratio / mult
    return (mult, stretch) if abs(stretch - 1) <= MAX_STRETCH else None


def live_spots(t: dict[str, Any], after: int, before: int) -> list[dict[str, Any]]:
    """Phrase turns with room for a guest voice, best first."""
    n = len(t.get("energy_bars") or [])
    off, out = phrase_offset(t), []
    for bar in range(off, min(before, n - BARS - 4) + 1, 8):
        energy, sung = _avg(t["energy_bars"], bar, bar + BARS), _avg(t.get("vocal_bars"), bar, bar + BARS)
        if bar < after or energy < 0.35:
            continue
        needs_bed = sung >= 0.35  # someone already sings here: swap in the instrumental
        out.append({"bar": bar, "bed": needs_bed, "score": energy + (0.0 if needs_bed else 0.5) - 0.006 * (bar - after)})
    return sorted(out, key=lambda s: -s["score"])


def guest_verse(t: dict[str, Any], mult: float) -> tuple[int, float] | None:
    """(first bar, strength) of the strongest sung or rapped stretch."""
    v, span = t.get("vocal_bars") or [], max(4, int(BARS * mult))
    best = None
    for bar in range(phrase_offset(t), len(v) - span - 1, 4):
        strength = _avg(v, bar, bar + span)
        if bar < 4 or strength < 0.55 or _avg(v, bar, bar + 2) < 0.4:
            continue
        if best is None or strength > best[1] + 0.03:
            best = (bar, strength)
    return best


def _name(t: dict[str, Any]) -> str:
    return " ".join(_SONG.sub(" ", str(t.get("title") or "").lower()).split())


def guests(live: dict[str, Any], tracks: list[dict[str, Any]], skip: set[int], has_real: Callable[[dict[str, Any]], bool],
           rng: random.Random) -> list[dict[str, Any]]:
    out = []
    for t in tracks:
        if t["id"] in skip or t["id"] == live["id"] or _name(t) == _name(live) or t.get("source") == "audius":
            continue
        fit = tempo(live, t)
        rap = bool(RAP.search(t.get("genre") or ""))
        keys = key_distance(live.get("camelot"), t.get("camelot"))
        if fit is None or keys > (2 if rap else 1):
            continue
        verse = guest_verse(t, fit[0])
        if verse is None or not Path(str(t.get("path") or "")).is_file():
            continue
        score = (verse[1] + (0.35 if rap else 0) + (0.3 if t.get("genre") != live.get("genre") else 0)
                 + (0.8 if has_real(t) else 0) - 0.15 * keys - 3 * abs(fit[1] - 1) + rng.random() * 0.7)
        out.append({"track": t, "bar": verse[0], "mult": fit[0], "stretch": fit[1], "score": score})
    return sorted(out, key=lambda g: -g["score"])


def bar_time(t: dict[str, Any], bar: int) -> float:
    beats = t.get("downbeats") or []
    if bar < len(beats):
        return float(beats[bar])
    return float(t.get("first_downbeat") or 0) + bar * 4 * period(t)


def period(t: dict[str, Any]) -> float:
    return float(t.get("beat_period") or 60 / t["bpm"])


def _part(t: dict[str, Any], kind: str, at: float, seconds: float, folder: Path, key: str) -> tuple[np.ndarray, bool]:
    """(stereo audio, is it a real acapella / instrumental) of a stretch of the song."""
    real = stems.known(folder, key, kind)
    if real:
        return stems.load_stereo(folder / real["file"], at + real["offset"], seconds), True
    around = min(seconds, 20.0)  # what comes before and after shows what repeats
    y = stems.load_stereo(t["path"], at - around, seconds + 2 * around)
    lo = int(around * stems.SR)
    voice, beat = stems.split(y, period(t), lo, lo + int(round(seconds * stems.SR)))
    return (voice if kind == "vocal" else beat), False


def loudness(y: np.ndarray) -> float:
    """RMS of the parts that are really playing: gaps between words do not count."""
    n = y.shape[1] // 2048
    if not n:
        return 0.0
    frames = np.sqrt((y[:, :n * 2048].reshape(2, n, 2048) ** 2).mean(axis=(0, 2)))
    loud = frames[frames > frames.max() * 0.2]
    return float(np.sqrt((loud ** 2).mean())) if loud.size else 0.0


def render(live: dict[str, Any], spot: dict[str, Any], guest: dict[str, Any], folder: Path,
           key_of: Callable[[dict[str, Any]], str]) -> dict[str, Any]:
    """Write the clips and describe the mashup. Times are in seconds of the live song at its own tempo."""
    import librosa
    import soundfile as sf

    folder.mkdir(parents=True, exist_ok=True)
    g = guest["track"]
    beat = period(live)
    length = BARS * 4 * beat
    g_beat = period(g)
    stretch = (BARS * 4 * guest["mult"] * g_beat) / length
    pre = beat  # singers start before the one
    start = bar_time(g, guest["bar"]) - pre * stretch
    voice, real = _part(g, "vocal", start, (pre + length) * stretch, folder, key_of(g))
    if abs(stretch - 1) > 0.002:
        voice = np.stack([librosa.effects.time_stretch(c, rate=stretch, n_fft=2048) for c in voice])
    n = int(round((pre + length) * stems.SR))
    voice = librosa.util.fix_length(voice, size=n, axis=1)

    at = bar_time(live, spot["bar"])
    under = stems.load_stereo(live["path"], at, length)
    bed_file, bed_real = None, False
    if spot["bed"]:
        bed, bed_real = _part(live, "beat", at, length, folder, key_of(live))
        if bed_real:  # uploads differ in level: match the song it stands in for
            bed = bed * min(2.0, loudness(under) / max(1e-4, loudness(bed)))
        under = bed
        bed_file = f"mash_{live['id']}_{spot['bar']}_beat.flac"
        sf.write(folder / bed_file, np.clip(bed, -1, 1).T, stems.SR, subtype="PCM_16")

    level = loudness(voice)
    if level < 1e-3:
        raise ValueError("no voice came out of the guest song")
    voice = voice * (0.8 * loudness(under) / level)
    peak = float(np.abs(voice).max())
    if peak > 0.95:
        voice = np.tanh(voice / 0.95) * 0.95
    edge = int(0.03 * stems.SR)
    voice[:, :edge] *= np.linspace(0, 1, edge)
    voice[:, -edge:] *= np.linspace(1, 0, edge)
    voice_file = f"mash_{live['id']}_{spot['bar']}_{g['id']}_voice.flac"
    sf.write(folder / voice_file, voice.T.astype(np.float32), stems.SR, subtype="PCM_16")
    return {
        "bar": spot["bar"], "bars": BARS, "pre": pre, "voice": voice_file, "bed": bed_file,
        "guest_id": g["id"], "title": g["title"], "artist": g["artist"], "genre": g.get("genre"),
        "real_voice": real, "real_bed": bed_real, "stretch": round(stretch, 4),
        "keys": key_distance(live.get("camelot"), g.get("camelot")),
    }
