"""NQ DJ's self-improvement loop.

Every mix gets a score after it plays: the listener's fire/nah, a skip within seconds of the mix
(a miss) or the track left playing (a hit). From those scores the DJ:

1. learns which moves work per genre, on top of what works overall;
2. explores runner-up moves more while a genre is new to it and less once it knows it;
3. checks itself every WINDOW scored mixes. If listening got clearly worse than in its recent good
   windows, it rolls back what it taught itself in that window and goes cautious for the next one.

Guardrails: it only ever picks among the moves the rules already allow for that pair (keys, tempo
and genre safety stay in rules.py), every learned bonus is capped at +/-0.5, the listener's own
ratings are never rolled back, and forget() wipes only what it taught itself.
"""

from __future__ import annotations

import threading
from typing import Any, Iterable

from app.db import PRIOR_NOTES

from app.brain import genres

WINDOW = 12            # scored mixes per self-check
MAX_DROP = 0.2         # roll back when the hit rate falls this far below the recent good windows
BASELINE_WINDOWS = 3   # how many recent kept windows set the bar
MIN_FAMILY = 3         # ratings a genre needs before its own preferences count
FAMILY_WEIGHT = 0.6    # share of the genre's own preference once it has enough ratings
EXPLORE = {"learning": 0.2, "steady": 0.08, "cautious": 0.03}
STEADY_AFTER = 12      # ratings in a genre before exploring less
AUTO_PREFIX = "auto:"  # notes of what the DJ taught itself; only these can be rolled back

_check_lock = threading.Lock()  # one window closes at a time


def bonus_table(rows: Iterable[tuple[str, float]]) -> dict[str, dict[str, float]]:
    """Per move: likes, dislikes and a bonus shrunk toward 0 when there are few ratings, capped at +/-0.5."""
    acc: dict[str, dict[str, float]] = {}
    for style, value in rows:
        a = acc.setdefault(style, {"up": 0.0, "down": 0.0, "n": 0})
        if value > 0:
            a["up"] += value
        else:
            a["down"] += -value
        a["n"] += 1
    for a in acc.values():
        a["bonus"] = max(-0.5, min(0.5, (a["up"] - a["down"]) / (a["n"] + 3)))
    return acc


def family_of(row: dict[str, Any]) -> str:
    return genres.family({"genre": row.get("genre"), "title": row.get("title") or ""})


def blend(overall: dict[str, dict[str, float]], fam: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    """Overall preferences, leaning toward the genre's own once it has MIN_FAMILY ratings for a move."""
    out = {s: dict(v) for s, v in overall.items()}
    for s, f in fam.items():
        base = out.get(s, {"up": 0.0, "down": 0.0, "n": 0, "bonus": 0.0})
        if f["n"] >= MIN_FAMILY:
            mixed = (1 - FAMILY_WEIGHT) * base["bonus"] + FAMILY_WEIGHT * f["bonus"]
            out[s] = {**base, "bonus": max(-0.5, min(0.5, mixed)), "genre_n": f["n"]}
        else:
            out.setdefault(s, base)
    return out


def mode(db: Any) -> str:
    return "cautious" if db.check_stats()["last_verdict"] == "rolled_back" else "steady"


def learned_for(db: Any, incoming: dict[str, Any] | None) -> tuple[dict[str, dict[str, float]], float]:
    """Move preferences for a mix into this track, and how often to try a runner-up move."""
    rows = db.transition_signals()
    overall = bonus_table((r["style"], r["value"]) for r in rows)
    fam = genres.family(incoming) if incoming else ""
    if not fam:
        return overall, EXPLORE["cautious" if mode(db) == "cautious" else "steady"]
    fam_rows = [r for r in rows if family_of(r) == fam]
    learned = blend(overall, bonus_table((r["style"], r["value"]) for r in fam_rows))
    if mode(db) == "cautious":
        return learned, EXPLORE["cautious"]
    scored = [r for r in fam_rows if r.get("note") not in PRIOR_NOTES]
    return learned, EXPLORE["learning" if len(scored) < STEADY_AFTER else "steady"]


def judge(values: list[float], baseline: float | None) -> tuple[float, str]:
    success = sum(1 for v in values if v > 0) / len(values)
    if baseline is None or success >= baseline - MAX_DROP:
        return success, "kept"
    return success, "rolled_back"


def baseline(db: Any) -> float | None:
    kept = db.check_stats(BASELINE_WINDOWS)["recent_kept"]
    return sum(kept) / len(kept) if kept else None


def self_check(db: Any) -> dict[str, Any] | None:
    """Close a window once WINDOW mixes have been scored: keep what it learned, or roll it back.
    The window is bounded by feedback ids, so a rating that lands while it closes waits for the next one."""
    with _check_lock:
        start_id = db.check_stats()["last_end_id"]
        scored = db.transition_signals(since_id=start_id, scored_only=True)
        if len(scored) < WINDOW:
            return None
        end_id = max(int(r["id"]) for r in scored)
        base = baseline(db)
        success, verdict = judge([r["value"] for r in scored], base)
        note = (f"{round(success * 100)}% of mixes landed"
                + (f" vs {round(base * 100)}% before" if base is not None else "")
                + ("" if verdict == "kept" else ": rolled back what it taught itself in this window"))
        cid = db.add_check(start_id, end_id, len(scored), success, verdict, note)
    return {"id": cid, "success": success, "baseline": base, "verdict": verdict, "note": note}


def status(db: Any) -> dict[str, Any]:
    stats = db.check_stats(BASELINE_WINDOWS)
    rows = db.transition_signals()
    by_fam: dict[str, list[tuple[str, float]]] = {}
    for r in rows:
        if r.get("note") in PRIOR_NOTES:
            continue
        fam = family_of(r)
        if fam:
            by_fam.setdefault(fam, []).append((r["style"], r["value"]))
    genres_out = {}
    for fam, pairs in by_fam.items():
        table = bonus_table(pairs)
        best = max(table.items(), key=lambda kv: kv[1]["bonus"])
        genres_out[fam] = {"mixes": len(pairs), "best_move": best[0], "bonus": round(best[1]["bonus"], 3)}
    scored_now = len(db.transition_signals(since_id=stats["last_end_id"], scored_only=True))
    kept = stats["recent_kept"]
    return {
        "generation": stats["kept"],
        "rollbacks": stats["rolled_back"],
        "mode": "cautious" if stats["last_verdict"] == "rolled_back" else "steady",
        "window": {"scored": scored_now, "size": WINDOW},
        "baseline": sum(kept) / len(kept) if kept else None,
        "genres": genres_out,
        "history": db.recent_checks(8),
    }
