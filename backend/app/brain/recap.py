"""The set so far, told the way a DJ would tell it: how long, which genres, the moves, the favourite.

Works on the set's play history alone, so it is instant and needs no voice or AI key.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.brain import genres

LONG = {"long_blend", "smart_transition", "bass_swap", "log_drum_swap"}
HIDE = {"echo_out", "quick_cut", "spinback", "filter_sweep", "double_drop"}


def recap(history: list[dict[str, Any]], minutes: int, loved: list[str] | None = None) -> dict[str, Any]:
    """history: rows of the set's history (oldest first) with title, artist, genre, bpm."""
    n = len(history)
    if not n:
        return {"tracks": 0, "minutes": minutes, "genres": [], "text": "Nothing played yet. Let's get this going."}
    fams = Counter(genres.family(h) or (h.get("genre") or "").lower() for h in history)
    fams.pop("", None)
    top = [g for g, _ in fams.most_common(3)]
    moves = Counter(h.get("transition") for h in history if h.get("transition"))
    long_n = sum(c for s, c in moves.items() if s in LONG)
    bpms = [h["bpm"] for h in history if h.get("bpm")]
    parts = [f"{n} track{'s' if n != 1 else ''} in {minutes} minute{'s' if minutes != 1 else ''}"]
    if top:
        parts.append("mostly " + (" and ".join(top) if len(top) < 3 else f"{top[0]}, {top[1]} and {top[2]}"))
    sentence = ", ".join(parts) + "."
    extra = []
    if bpms and len(bpms) >= 3 and max(bpms) - min(bpms) >= 4:
        extra.append(f"Tempo went from {round(bpms[0])} to {round(bpms[-1])} BPM.")
    if long_n:
        extra.append(f"{long_n} long blend{'s' if long_n != 1 else ''} so far.")
    if loved:
        extra.append(f"Your favourite so far: {loved[-1]}.")
    return {"tracks": n, "minutes": minutes, "genres": top, "transitions": dict(moves), "loved": loved or [],
            "text": " ".join([sentence[0].upper() + sentence[1:]] + extra)}
