"""Size limit for the playback cache (FLAC copies of tracks the browser cannot decode).

Every file here can be rebuilt from its source track, so the least recently played go first.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

log = logging.getLogger("nqdj.cache")

# Never drop anything used this recently: it may be loaded on a deck or about to be served.
KEEP_RECENT_S = 30 * 60


_played: dict[str, float] = {}  # this session: file -> when the DJ last used it


def last_used(path: Path, saved: float) -> float:
    """When the DJ itself last used a file. Access times lie: indexing and virus scans read everything."""
    return max(saved, _played.get(str(path.resolve()), 0.0))


def touch(path: Path) -> None:
    """Mark as just played. Only atime moves: mtime feeds the ETag, which must stay stable mid-play."""
    _played[str(path.resolve())] = time.time()
    try:
        os.utime(path, ns=(time.time_ns(), path.stat().st_mtime_ns))
    except OSError:
        pass


def prune(folder: Path, max_bytes: int, keep_recent_s: float = KEEP_RECENT_S) -> int:
    """Delete the least recently played copies until the folder fits max_bytes. Returns bytes freed."""
    cutoff = time.time() - keep_recent_s
    entries = []
    for p in [*folder.glob("*.flac"), *folder.glob("*.part")]:
        try:
            st = p.stat()
        except OSError:
            continue  # removed by a parallel request
        entries.append((last_used(p, st.st_mtime), st.st_size, p))
    total = sum(size for _, size, _ in entries)
    freed = 0
    # Abandoned .part files are never useful, so they go first and regardless of the limit.
    for used, size, p in sorted(entries, key=lambda e: (e[2].suffix != ".part", e[0])):
        if used > cutoff or (p.suffix != ".part" and total - freed <= max_bytes):
            continue
        try:
            p.unlink()
        except OSError:
            continue  # still being streamed (Windows keeps it locked): leave it for next time
        freed += size
    if freed:
        log.info("playback cache: freed %.0f MB", freed / 1e6)
    return freed
