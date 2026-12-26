"""Lines a music video up with its song by sound, and rejects videos that are not that recording.

The decks play the song; the video is only a picture. Official videos often open with a spoken intro, or
stop for a skit, so the picture has to be told where the song sits in it. Short pieces of the song are
searched for in the video's own soundtrack: they all have to turn up, in order, or it is the wrong video.
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.analysis.audio_io import load_mono

log = logging.getLogger("nqdj.video")

SR = 4000            # enough to recognise a recording, light enough for a laptop
PIECE_S = 10.0
PIECES = 14
HEARD = 0.45         # correlation from which a piece counts as found (other songs stay well under 0.2)
MIN_SHARE = 0.5      # of the pieces that must be found before a video counts as this song
MAX_CANDIDATES = 4   # soundtracks to download (1-2 MB each, deleted straight after)
RETRY_S = 14 * 86400  # look again for a song that had no matching video
RETRY_SOON_S = 86400  # ... or when a likelier video could not be checked this time

_SKIP = re.compile(r"\b(?:reaction|reacts?|interview|podcast|tutorial|karaoke|behind the scenes|review|"
                   r"cover|full album|megamix|teaser|trailer|slowed|sped up|nightcore|8d)\b", re.I)


def _prepare(y: np.ndarray) -> np.ndarray:
    # Differencing turns the bass down: otherwise any two songs with a sub-bass look a little alike.
    return np.diff(y, prepend=0.0).astype(np.float32)


def align(song: np.ndarray, video: np.ndarray, sr: int = SR) -> dict[str, Any]:
    """Where the song sits in the video. {matched, offset, segments: [[song second, offset], ...], score}.

    Video time = song time + offset; more than one segment means the video pauses or cuts the song."""
    none = {"matched": False, "offset": 0.0, "segments": [], "score": 0.0}
    n = int(PIECE_S * sr)
    if len(song) < 2 * n or len(video) < 2 * n:
        return none
    s, v = _prepare(song), _prepare(video)
    size = 1 << int(np.ceil(np.log2(len(v) + n)))
    spectrum = np.fft.rfft(v, size)
    energy = np.concatenate([[0.0], np.cumsum(v.astype(np.float64) ** 2)])
    local = np.sqrt(np.maximum(energy[n:] - energy[:-n], 1e-9))
    floor = 0.05 * float(local.max())  # near-silence must not look like a perfect match

    loud = float(np.sqrt(np.mean(s ** 2)))
    curves: list[tuple[float, np.ndarray]] = []
    for start in np.linspace(0, len(s) - n, PIECES).astype(int):
        piece = s[start:start + n]
        norm = float(np.linalg.norm(piece))
        if norm / np.sqrt(n) < 0.1 * loud:
            continue  # a quiet intro or a fade says nothing
        corr = np.fft.irfft(spectrum * np.conj(np.fft.rfft(piece, size)), size)[:len(local)]
        curves.append((start / sr, corr / (norm * np.maximum(local, floor))))
    if len(curves) < 4:
        return none

    def at(curve: np.ndarray, start: float, offset: float) -> float:
        """How well this piece fits at a known offset (a tenth of a second of slack)."""
        i = int(round((start + offset) * sr))
        lo, hi = max(0, i - sr // 10), min(len(curve), i + sr // 10)
        return float(curve[lo:hi].max()) if hi > lo else 0.0

    best = [(start, int(np.argmax(c)) / sr - start, float(c.max())) for start, c in curves]
    offsets = [o for _s, o, score in best if score >= HEARD]
    if not offsets:
        return {**none, "score": 0.0}
    # Loops repeat, so one piece can fit in several places: the offset most pieces agree on wins.
    main = max(offsets, key=lambda o: sum(at(c, st, o) for st, c in curves if at(c, st, o) >= HEARD))
    placed: list[tuple[float, float]] = []
    for (start, curve), (_s, own, score) in zip(curves, best):
        fits = at(curve, start, main)
        last = placed[-1][1] if placed else None
        if last is not None and at(curve, start, last) >= max(HEARD, 0.9 * score):
            placed.append((start, last))
        elif fits >= max(HEARD, 0.9 * score):
            placed.append((start, main))
        elif score >= HEARD:
            placed.append((start, own))
    # A lone piece that disagrees with both neighbours is a repeated loop, not an edit.
    kept = [p for i, p in enumerate(placed)
            if abs(p[1] - main) < 0.1 or any(abs(p[1] - q[1]) < 0.1 for q in placed[max(0, i - 1):i] + placed[i + 1:i + 2])]
    share = len(kept) / len(curves)
    segments: list[list[float]] = []
    before = 0.0
    for start, offset in kept:
        if not segments:
            segments.append([0.0, round(float(offset), 3)])
        elif abs(offset - segments[-1][1]) >= 0.1:
            cut = _cut_point(s, v, sr, before, start, segments[-1][1], offset)
            segments.append([round(float(cut), 2), round(float(offset), 3)])
        before = start
    return {"matched": bool(share >= MIN_SHARE and len(segments) <= 5), "offset": round(float(main), 3),
            "segments": segments, "score": round(float(share), 2)}


def _cut_point(s: np.ndarray, v: np.ndarray, sr: int, lo: float, hi: float, old: float, new: float) -> float:
    """The song second, between two pieces, where the video jumps from one offset to the next."""
    n = sr  # one second at a time

    def fit(t: float, offset: float) -> float:
        a, i = s[int(t * sr):int(t * sr) + n], int(round((t + offset) * sr))
        if i < 0 or i + n > len(v) or len(a) < n:
            return 0.0
        b = v[i:i + n]
        return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-6))

    seconds = np.arange(lo, hi + 0.5, 0.5)
    gain = np.array([fit(t, old) - fit(t, new) for t in seconds])  # > 0 while the old offset still fits
    return float(seconds[min(int(np.argmax(np.cumsum(gain))) + 1, len(seconds) - 1)])


# ---------------------------------------------------------------- finding the right video

def _yt_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", url or "")
    return m.group(1) if m else ""


def _candidates(artist: str, title: str, duration: float) -> list[dict[str, Any]]:
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        res = ydl.extract_info(f"ytsearch8:{artist} {title} official music video", download=False)
    out = []
    for rank, e in enumerate((res or {}).get("entries") or []):
        name, length = str((e or {}).get("title") or ""), float((e or {}).get("duration") or 0)
        if not e or not e.get("id") or _SKIP.search(name) and not _SKIP.search(title):
            continue
        if length and duration > 30 and not 0.6 * duration <= length <= duration + 240:
            continue
        low = name.lower()
        score = -0.3 * rank
        score += 4 if "official music video" in low or "official video" in low else 2 if "video" in low else 0
        score -= 3 if re.search(r"audio|lyric|visuali[sz]er", low) else 0
        out.append({"id": str(e["id"]), "duration": length, "score": score, "title": name,
                    "url": f"https://www.youtube.com/watch?v={e['id']}"})
    return sorted(out, key=lambda c: -c["score"])


def _soundtrack(url: str, folder: Path) -> np.ndarray:
    """The video's own sound, small, deleted as soon as it has been read."""
    import yt_dlp

    opts = {"format": "worstaudio[abr>=40]/worstaudio/bestaudio", "outtmpl": str(folder / "%(id)s.%(ext)s"),
            "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(url, download=True)
    files = [p for p in folder.iterdir() if p.is_file()]
    try:
        return load_mono(files[0], SR)
    finally:
        for p in files:
            p.unlink(missing_ok=True)


def find(track: dict[str, Any]) -> dict[str, Any]:
    """The music video that carries this very recording, and where the song sits in it.

    Returns {url, id, offset, segments, score, duration, checked}; url None when no video matches.
    Raises when the answer is unknown (offline, song file missing), so nothing wrong is remembered."""
    artist, title = str(track.get("artist") or "").strip(), str(track.get("title") or "").strip()
    permalink = str(track.get("permalink") or "")
    source = str(track.get("source") or "").lower()
    own = _yt_id(permalink) if source == "youtube" else "clip" if source == "tiktok" and permalink else ""
    same_upload = {"url": permalink, "id": own, "offset": 0.0, "segments": [[0.0, 0.0]], "score": 1.0,
                   "duration": float(track.get("duration") or 0), "checked": time.time()}
    found = _candidates(artist, title, float(track.get("duration") or 0)) if artist and title and own != "clip" else []
    song: np.ndarray | None = None
    errors, tried = 0, 0
    for c in found[:MAX_CANDIDATES]:
        if c["id"] == own:
            return same_upload  # the song was taken from this very video
        if song is None:
            song = load_mono(track["path"], SR)
        try:
            with tempfile.TemporaryDirectory(prefix="nqdj-sync-") as tmp:
                fit = align(song, _soundtrack(c["url"], Path(tmp)))
        except Exception as exc:
            errors += 1
            log.warning("video check of %s failed: %s", c["id"], exc)
            continue
        tried += 1
        log.info("video %s for %s - %s: %s", c["id"], artist, title, fit)
        if fit["matched"]:
            return {"url": c["url"], "id": c["id"], "offset": fit["offset"], "segments": fit["segments"],
                    "score": fit["score"], "duration": c["duration"], "checked": time.time()}
    if own:
        # No better picture: the upload the song came from is always in time.
        return {**same_upload, "retry": RETRY_SOON_S} if errors else same_upload
    if errors and not tried:
        raise RuntimeError("could not check any video right now")
    return {"url": None, "id": "", "offset": 0.0, "segments": [], "score": 0.0, "duration": 0.0,
            "checked": time.time(), "retry": RETRY_SOON_S if errors else RETRY_S}


# ---------------------------------------------------------------- remembering it

def note_path(folder: Path, key: str) -> Path:
    return folder / f"{key}.sync.json"


def load_note(folder: Path, key: str) -> dict[str, Any] | None:
    try:
        note = json.loads(note_path(folder, key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(note, dict):
        return None
    if note.get("retry") and time.time() - float(note.get("checked") or 0) > float(note["retry"]):
        return None
    return note


def video_seconds(path: Path) -> float:
    import av

    try:
        with av.open(str(path)) as f:
            return float(f.duration or 0) / 1e6
    except Exception:
        return 0.0


def save_note(folder: Path, key: str, note: dict[str, Any]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    note_path(folder, key).write_text(json.dumps(note), encoding="utf-8")
