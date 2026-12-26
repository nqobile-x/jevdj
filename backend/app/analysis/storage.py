"""One size limit for everything the DJ saves by itself: streamed songs, music videos, playback copies.

The listener's own music folder is never touched. When the total goes over the limit, what is
cheapest to get back goes first: playback copies (rebuilt from the song in a second), then videos,
then the streamed songs that have not been played for longest. A streamed song that is dropped is only
hidden from the crate: its analysis, plays and hearts stay, and asking for it again brings it back.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.analysis import flac_cache

log = logging.getLogger("nqdj.storage")

GB = 1024**3
KEEP_RECENT_S = flac_cache.KEEP_RECENT_S
VIDEO_SHARE = 0.25     # of the whole limit
STEMS_SHARE = 0.06     # acapellas, instrumentals and mashup clips
PLAYBACK_SHARE = 0.15  # playback copies are big and quick to rebuild
VIDEO_EXTS = (".mp4", ".webm", ".mkv", ".mov")

_lock = threading.Lock()


def folder_bytes(folder: Path) -> int:
    total = 0
    if folder.is_dir():
        for p in folder.iterdir():
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                continue
    return total


def usage(base: Path) -> dict[str, int]:
    return {name: folder_bytes(base / name) for name in ("streams", "videos", "transcode", "voice", "stems")}


def _entries(folder: Path) -> list[tuple[float, int, Path]]:
    """(last used, bytes, file) for every file in the folder."""
    out = []
    if folder.is_dir():
        for p in folder.iterdir():
            try:
                st = p.stat()
                if p.is_file():
                    out.append((flac_cache.last_used(p, st.st_mtime), st.st_size, p))
            except OSError:
                continue
    return out


def _remove(p: Path) -> bool:
    try:
        p.unlink()
        return True
    except OSError:
        return False  # in use (Windows keeps it locked): leave it for next time


def prune_videos(folder: Path, max_bytes: int, keep_recent_s: float = KEEP_RECENT_S) -> int:
    """Drop the least recently watched videos until the folder fits. Returns bytes freed."""
    cutoff = time.time() - keep_recent_s
    files = sorted(_entries(folder), key=lambda e: (e[2].suffix != ".part", e[0]))
    total, freed = sum(e[1] for e in files), 0
    for used, size, p in files:
        abandoned = p.suffix == ".part"
        if used > cutoff or (not abandoned and (p.suffix.lower() not in VIDEO_EXTS or total - freed <= max_bytes)):
            continue
        if _remove(p):
            freed += size
    return freed


def prune_stems(folder: Path, max_bytes: int, keep_recent_s: float = KEEP_RECENT_S) -> int:
    """Finished mashup clips go once they are old; then the oldest acapellas until the folder fits."""
    cutoff = time.time() - keep_recent_s
    files = sorted((e for e in _entries(folder) if e[2].suffix != ".json"),
                   key=lambda e: (not e[2].name.startswith("mash_"), e[0]))
    total, freed = sum(e[1] for e in files), 0
    for used, size, p in files:
        if used > cutoff or (not p.name.startswith("mash_") and total - freed <= max_bytes):
            continue
        if _remove(p):
            freed += size
    return freed


def prune_streams(folder: Path, max_bytes: int, tracks: list[dict[str, Any]], last_used: dict[int, float],
                  protect: set[int], hide: Callable[[int], Any], keep_recent_s: float = KEEP_RECENT_S) -> int:
    """Drop the streamed songs unplayed for longest until the folder fits. Hearted and in-use songs stay."""
    cutoff = time.time() - keep_recent_s
    by_name = {Path(str(t["path"])).name: t for t in tracks if t.get("path")}
    rows = []
    total, freed = 0, 0
    for used, size, p in _entries(folder):
        total += size
        t = by_name.get(p.name)
        # Anything can read a file (backups, virus scans), so plays decide the order, not access times.
        played = last_used.get(t["id"], 0.0) if t else 0.0
        rows.append((p.suffix != ".part", t is not None, played or (t or {}).get("mtime") or 0.0, used, size, p, t))
    for not_part, _known, _played, used, size, p, t in sorted(rows, key=lambda r: r[:3]):
        if used > cutoff or (not_part and total - freed <= max_bytes):
            continue
        if t and (t.get("liked") or t["id"] in protect):
            continue
        if _remove(p):
            freed += size
            if t:
                hide(t["id"])
    return freed


def enforce(base: Path, limit_gb: float, playback_gb: float, tracks: list[dict[str, Any]],
            last_used: dict[int, float], protect: set[int], hide: Callable[[int], Any]) -> int:
    """Bring everything the DJ saved under limit_gb. Returns bytes freed (0 if another run is busy)."""
    if not _lock.acquire(blocking=False):
        return 0
    try:
        limit = max(0.0, limit_gb) * GB
        freed = flac_cache.prune(base / "transcode", int(min(playback_gb * GB, limit * PLAYBACK_SHARE)))
        freed += prune_videos(base / "videos", int(limit * VIDEO_SHARE))
        freed += prune_stems(base / "stems", int(limit * STEMS_SHARE))
        now = usage(base)
        room = limit - now["videos"] - now["transcode"] - now["voice"] - now["stems"]
        freed += prune_streams(base / "streams", max(0, int(room)), tracks, last_used, protect, hide)
        if freed:
            log.info("storage: freed %.0f MB, limit %.1f GB", freed / 1e6, limit_gb)
        return freed
    finally:
        _lock.release()
