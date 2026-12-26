"""Voices and beats taken apart, for live mashups: one song's vocal over another song's beat.

The best parts are real ones: many songs have an acapella or an instrumental online, and matching by sound
proves it is the same recording. Everything else is split here, without any AI model, from two facts about
records: the lead voice sits in the middle of the stereo picture, and beats repeat while singing does not.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.analysis import video_sync
from app.analysis.audio_io import NotAudioError, load_mono

log = logging.getLogger("nqdj.stems")

SR = 44100
N_FFT, HOP = 4096, 1024
RETRY_S = 30 * 86400
RETRY_SOON_S = 86400
KINDS = {
    "vocal": ("acapella", re.compile(r"a[ck]+ap+el+a|vocals? only|isolated vocals?|studio vocals?", re.I)),
    "beat": ("instrumental", re.compile(r"instrumental", re.I)),
}
_FAKE = re.compile(r"karaoke|cover|remake|re-?prod|type beat|slowed|sped|reverb|8d|piano version|tutorial|reaction", re.I)
_busy = threading.Lock()  # one split or search at a time: the music comes first


def step_aside() -> None:
    """Run this thread only when nothing else wants the processor, so the picture and the mix stay smooth."""
    import sys

    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentThread.restype = ctypes.c_void_p
        kernel.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        kernel.SetThreadPriority(kernel.GetCurrentThread(), -2)  # THREAD_PRIORITY_LOWEST


def load_stereo(path: str | Path, start: float = 0.0, seconds: float | None = None) -> np.ndarray:
    """(2, n) float32 at 44.1 kHz from `start`; silence where the window is outside the file."""
    import av

    chunks: list[np.ndarray] = []
    first = max(0, int(start * SR))
    stop = None if seconds is None else int((start + seconds) * SR)
    have = dropped = 0
    with av.open(str(path)) as box:
        if not box.streams.audio:
            raise NotAudioError("no audio stream in this file")
        rs = av.AudioResampler(format="fltp", layout="stereo", rate=SR)
        for frame in box.decode(box.streams.audio[0]):
            for out in rs.resample(frame):
                part = out.to_ndarray()
                have += part.shape[1]
                if have <= first:
                    dropped = have  # before the window: do not hold on to it
                else:
                    chunks.append(part)
            if stop is not None and have >= stop:
                break
    y = np.concatenate(chunks, axis=1).astype(np.float32) if chunks else np.zeros((2, 0), np.float32)
    if seconds is None:
        return y[:, first - dropped:]
    a, n = int(round(start * SR)) - dropped, int(round(seconds * SR))
    out = np.zeros((2, n), np.float32)
    lo, hi = max(0, a), min(y.shape[1], a + n)
    if hi > lo:
        out[:, lo - a:hi - a] = y[:, lo:hi]
    return out


def split(y: np.ndarray, beat_s: float, lo: int, hi: int) -> tuple[np.ndarray, np.ndarray]:
    """(voice, beat) for samples lo..hi of a stereo stretch. The rest of `y` shows what repeats."""
    import librosa

    f0, f1 = lo // HOP, hi // HOP + 2
    left, right = (librosa.stft(c, n_fft=N_FFT, hop_length=HOP) for c in y)
    mag = np.sqrt((np.abs(left) ** 2 + np.abs(right) ** 2) / 2) + 1e-9
    f1 = min(mag.shape[1], f1)
    left, right = left[:, f0:f1].copy(), right[:, f0:f1].copy()  # only this stretch from here on
    # 1) The middle of the picture: same level and same phase left and right.
    alike = 2 * np.real(left * np.conj(right)) / (np.abs(left) ** 2 + np.abs(right) ** 2 + 1e-12)
    centre = np.clip((alike - 0.6) / 0.35, 0, 1) ** 2
    # 2) What comes back every bar is the beat; what does not is the voice.
    step = 4 * beat_s * SR / HOP
    frames = np.arange(f0, f1)
    bars = [np.round(frames + k * step).astype(int) for k in range(-8, 9) if k]
    bars = [at for at in bars if at[0] >= 0 and at[-1] < mag.shape[1]]
    new = np.ones((mag.shape[0], f1 - f0), np.float32)
    for r in range(0, mag.shape[0] if len(bars) >= 3 else 0, 128):  # a slice at a time: light on memory
        now = mag[r:r + 128, f0:f1]
        again = np.minimum(np.median(np.stack([mag[r:r + 128, at] for at in bars]), axis=0), now)
        fresh = np.maximum(now - again, 0)
        new[r:r + 128] = fresh ** 2 / (fresh ** 2 + again ** 2 + 1e-12)
    del mag
    # 3) Voices live between about 120 Hz and 10 kHz. (Taking drum hits out by shape as well was tried
    # against real acapellas: it ate the consonants and scored 5 dB worse.)
    hz = librosa.fft_frequencies(sr=SR, n_fft=N_FFT)[:, None].astype(np.float32)
    band = np.clip((hz - 110) / 60, 0, 1) * np.clip((11000 - hz) / 2000, 0, 1)
    mask = (centre * new * band).astype(np.float32)
    n = hi - lo
    skip = lo - f0 * HOP

    def back(m: np.ndarray) -> np.ndarray:
        parts = [librosa.istft(c * m, hop_length=HOP, n_fft=N_FFT, length=n + skip)[skip:] for c in (left, right)]
        return np.stack(parts).astype(np.float32)

    return back(mask), back(1 - np.clip(mask * 1.35, 0, 1))


# ---------------------------------------------------------------- real acapellas and instrumentals

def note_path(folder: Path, key: str) -> Path:
    return folder / f"{key}.stems.json"


def load_note(folder: Path, key: str) -> dict[str, Any]:
    try:
        note = json.loads(note_path(folder, key).read_text(encoding="utf-8"))
        return note if isinstance(note, dict) else {}
    except (OSError, ValueError):
        return {}


def known(folder: Path, key: str, kind: str) -> dict[str, Any] | None:
    """{"file", "offset"} when a real part is on disk; {} when we looked and there is none; None = not looked."""
    e = load_note(folder, key).get(kind)
    if not e:
        return None
    if e.get("file"):
        return e if (folder / e["file"]).exists() else None  # cleared by the storage limit: find it again
    return None if time.time() - e["checked"] > e.get("retry", RETRY_S) else {}


def hunt(track: dict[str, Any], kind: str, folder: Path, key: str) -> dict[str, Any]:
    """Look online for the real acapella or instrumental of this very recording."""
    old = known(folder, key, kind)
    if old is not None:
        return old
    import yt_dlp

    word, wanted = KINDS[kind]
    artist, title = str(track.get("artist") or ""), re.sub(r"[(\[].*?[)\]]", "", str(track.get("title") or "")).strip()
    found: dict[str, Any] = {"checked": time.time(), "retry": RETRY_S}
    if not artist or not title or wanted.search(str(track.get("title"))):
        return {}
    folder.mkdir(parents=True, exist_ok=True)
    try:
        opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
        with yt_dlp.YoutubeDL(opts) as ydl:
            entries = (ydl.extract_info(f"ytsearch8:{artist} {title} {word}", download=False) or {}).get("entries") or []
    except Exception as exc:
        log.warning("%s search failed: %s", word, exc)
        return {}
    dur = float(track.get("duration") or 0)
    words = {w for w in re.findall(r"\w{3,}", title.lower())}
    good = [e for e in entries if e and e.get("id") and wanted.search(e.get("title") or "")
            and not _FAKE.search(e["title"]) and abs(float(e.get("duration") or 0) - dur) < 75
            and (not words or words & set(re.findall(r"\w{3,}", e["title"].lower())))]
    song = None
    for e in good[:3]:
        with tempfile.TemporaryDirectory(prefix="nqdj-stem-") as tmp:
            try:
                with yt_dlp.YoutubeDL({"format": "bestaudio[ext=m4a][abr<=140]/bestaudio[abr<=140]/bestaudio", "quiet": True,
                                       "no_warnings": True, "noprogress": True, "outtmpl": f"{tmp}/%(id)s.%(ext)s"}) as ydl:
                    ydl.extract_info(f"https://www.youtube.com/watch?v={e['id']}", download=True)
                got = next(Path(tmp).iterdir())
                song = load_mono(track["path"], video_sync.SR) if song is None else song
                fit = video_sync.align(song, load_mono(got, video_sync.SR))
            except Exception as exc:
                found["retry"] = RETRY_SOON_S  # refused this time, maybe not tomorrow
                log.warning("%s %s could not be checked: %s", word, e["id"], exc)
                continue
            # Too perfect a match is the full song with a hopeful title.
            if fit["matched"] and len(fit["segments"]) == 1:
                name = f"{key}_{kind}{got.suffix}"
                shutil.move(str(got), folder / name)
                found = {"file": name, "offset": fit["offset"], "title": e["title"], "score": fit["score"], "checked": time.time()}
                break
    note = load_note(folder, key)
    note[kind] = found
    note_path(folder, key).write_text(json.dumps(note), encoding="utf-8")
    return found if found.get("file") else {}
