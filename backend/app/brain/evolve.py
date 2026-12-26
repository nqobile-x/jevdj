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

import json
import threading
from typing import Any, Iterable

from app.db import PRIOR_NOTES, TAPE_NOTE

from app.brain import genres

WINDOW = 12            # scored mixes per self-check
MAX_DROP = 0.2         # roll back when the hit rate falls this far below the recent good windows
BASELINE_WINDOWS = 3   # how many recent kept windows set the bar
MIN_FAMILY = 3         # ratings a genre needs before its own preferences count
FAMILY_WEIGHT = 0.6    # share of the genre's own preference once it has enough ratings
EXPLORE = {"learning": 0.2, "steady": 0.08, "cautious": 0.03}
STEADY_AFTER = 12      # ratings in a genre before exploring less
AUTO_PREFIX = "auto:"  # notes of what the DJ taught itself; only these can be rolled back

DEFAULT_PARAMS: dict[str, float] = {
    "bar_scale": 1.0,
    "bass_swap_ratio": 0.50,
    "vocal_carve_db": -6.0,
    "echo_feedback": 0.45,
    "energy_wave_cadence": 3.0,
}
PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "bar_scale": (0.75, 1.50),
    "bass_swap_ratio": (0.35, 0.65),
    "vocal_carve_db": (-12.0, -3.0),
    "echo_feedback": (0.30, 0.65),
    "energy_wave_cadence": (2.0, 5.0),
}
_PARAMS_KEY = "evolved_params"
_PARAMS_BASE_KEY = "evolved_params_baseline"
_EARS_STATS_KEY = "ears_stats"
_TAPES_KEY = "learned_tapes"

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
    scored = [r for r in fam_rows if r.get("note") not in (*PRIOR_NOTES, TAPE_NOTE)]
    return learned, EXPLORE["learning" if len(scored) < STEADY_AFTER else "steady"]


def judge(values: list[float], baseline: float | None) -> tuple[float, str]:
    success = sum(1 for v in values if v > 0) / len(values)
    if baseline is None or success >= baseline - MAX_DROP:
        return success, "kept"
    return success, "rolled_back"


def baseline(db: Any) -> float | None:
    kept = db.check_stats(BASELINE_WINDOWS)["recent_kept"]
    return sum(kept) / len(kept) if kept else None


def clamp_params(raw: dict[str, Any] | None) -> dict[str, float]:
    """Merge with DEFAULT_PARAMS and clamp every parameter inside hard musical bounds."""
    out = dict(DEFAULT_PARAMS)
    if not raw:
        return out
    for k, (lo, hi) in PARAM_BOUNDS.items():
        if k in raw and raw[k] is not None:
            try:
                out[k] = round(max(lo, min(hi, float(raw[k]))), 4)
            except (TypeError, ValueError):
                pass
    return out


def _load_params_map(db: Any, key: str) -> dict[str, dict[str, float]]:
    raw = db.get_setting(key)
    if not raw:
        return {}
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return {str(k): clamp_params(v) for k, v in loaded.items() if isinstance(v, dict)}
    except Exception:
        pass
    return {}


def all_evolved_params(db: Any) -> dict[str, dict[str, float]]:
    return _load_params_map(db, _PARAMS_KEY)


def params_for(db: Any, incoming: dict[str, Any] | None = None, family: str | None = None) -> dict[str, float]:
    """Clamped continuous mixing parameters for a genre family (evolved or genre-native default)."""
    fam = (family or (genres.family(incoming) if incoming else "") or "").strip().lower()
    stored = _load_params_map(db, _PARAMS_KEY)
    if fam and fam in stored:
        return clamp_params(stored[fam])
    base = dict(DEFAULT_PARAMS)
    prof = genres.PROFILES.get(fam) if fam else None
    if prof:
        if prof.kind == "melodic":
            base["bass_swap_ratio"] = 0.55
        elif prof.kind == "song":
            base["bass_swap_ratio"] = 0.45
    return clamp_params(base)


def evolve_params(db: Any, family: str | None, value: float, style: str | None = None) -> dict[str, float]:
    """Bounded live parameter evolution for one genre based on mix outcome (+ landed, - skipped)."""
    fam = (family or "").strip().lower() or "open_format"
    with _check_lock:
        all_p = _load_params_map(db, _PARAMS_KEY)
        cur = params_for(db, family=fam) if fam not in all_p else clamp_params(all_p[fam])
        step = 0.5 if mode(db) == "cautious" else 1.0
        st = (style or "").strip().lower()
        long_styles = {"long_blend", "smart_fade", "smart_transition", "filter_fade", "log_drum_swap", "breakdown_bridge"}
        echo_styles = {"echo_out", "wash_out", "smart_fade", "smart_transition", "loop_out"}

        if value < 0:
            if st in long_styles or not st:
                cur["bar_scale"] -= 0.06 * step
            cur["vocal_carve_db"] -= 0.8 * step
            if st in echo_styles or not st:
                cur["echo_feedback"] -= 0.03 * step
            cur["bass_swap_ratio"] -= 0.025 * step
            cur["energy_wave_cadence"] -= 0.25 * step
        elif value > 0:
            mag = min(1.0, float(value))
            if st in long_styles:
                cur["bar_scale"] += 0.03 * step * mag
            if st in echo_styles:
                cur["echo_feedback"] += 0.015 * step * mag
            prof = genres.PROFILES.get(fam)
            target_swap = 0.52 if (prof and prof.kind in ("club", "melodic")) else 0.46
            cur["bass_swap_ratio"] += (target_swap - cur["bass_swap_ratio"]) * 0.25 * step * mag
            cur["energy_wave_cadence"] += 0.15 * step * mag

        updated = clamp_params(cur)
        all_p[fam] = updated
        db.set_setting(_PARAMS_KEY, json.dumps(all_p))
        return updated


def reset_params(db: Any) -> None:
    db.set_setting(_PARAMS_KEY, "{}")
    db.set_setting(_PARAMS_BASE_KEY, "{}")
    db.set_setting(_EARS_STATS_KEY, "{}")


def ears_stats(db: Any) -> dict[str, Any]:
    """Rolling acoustic pre-listen telemetry across the booth."""
    default = {"checks": 0, "avg_score": None, "avg_beat_error_ms": None, "switches": 0, "last_adjustment": None}
    raw = db.get_setting(_EARS_STATS_KEY)
    if not raw:
        return default
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return {**default, **loaded}
    except Exception:
        pass
    return default


def learn_from_ears(
    db: Any,
    family: str | None,
    style: str,
    score: float,
    issues: list[str] | None = None,
    beat_error_ms: float | None = None,
    switched_from: str | None = None,
    key_consonance: float | None = None,
    track_id: int | None = None,
    set_id: int | None = None,
) -> dict[str, Any]:
    """Close the EARS acoustic loop: tune per-genre params & move weights from offline audio checks."""
    from app.brain import rules

    fam = (family or "").strip().lower() or "open_format"
    iss_list = [str(i).strip().lower() for i in (issues or []) if str(i).strip()]
    iss_blob = " ".join(iss_list)
    step = 0.5 if mode(db) == "cautious" else 1.0
    adjustments: list[str] = []

    with _check_lock:
        all_p = _load_params_map(db, _PARAMS_KEY)
        cur = params_for(db, family=fam) if fam not in all_p else clamp_params(all_p[fam])

        if any(w in iss_blob for w in ("vocal", "mid", "clash", "crowd")):
            cur["vocal_carve_db"] -= 1.0 * step
            cur["bar_scale"] -= 0.04 * step
            adjustments.append("deepened vocal carve")
        if any(w in iss_blob for w in ("bass", "low", "mud", "sub")):
            cur["bass_swap_ratio"] -= 0.03 * step
            adjustments.append("shifted bass swap earlier")
        if any(w in iss_blob for w in ("echo", "wash", "tail", "ring")):
            cur["echo_feedback"] -= 0.03 * step
            adjustments.append("trimmed echo tail")
        if (beat_error_ms is not None and beat_error_ms > 25.0) or any(w in iss_blob for w in ("beat", "drift", "phase")):
            cur["bar_scale"] -= 0.05 * step
            adjustments.append("tightened blend bars for beat lock")
        if key_consonance is not None and key_consonance < -0.15:
            cur["bar_scale"] -= 0.04 * step
            cur["vocal_carve_db"] -= 0.5 * step
            adjustments.append("reduced harmonic overlap")

        long_styles = {"long_blend", "smart_fade", "smart_transition", "filter_fade", "log_drum_swap", "breakdown_bridge"}
        if score >= 8.2 and not iss_list:
            if style in long_styles:
                cur["bar_scale"] += 0.02 * step
            prof = genres.PROFILES.get(fam)
            target_swap = 0.52 if (prof and prof.kind in ("club", "melodic")) else 0.46
            cur["bass_swap_ratio"] += (target_swap - cur["bass_swap_ratio"]) * 0.15 * step
            adjustments.append("reinforced clean acoustic params")
        elif score < 5.5 and not adjustments:
            cur["bar_scale"] -= 0.04 * step
            cur["vocal_carve_db"] -= 0.5 * step
            adjustments.append("tightened rough transition")

        updated = clamp_params(cur)
        all_p[fam] = updated
        db.set_setting(_PARAMS_KEY, json.dumps(all_p))

        # Rollback-safe move-weight signals (all tagged with auto: so self_check/forget_self_learning manage them)
        if switched_from and switched_from in rules.TRANSITION_BARS:
            db.add_feedback(set_id, "transition", -0.35, switched_from, track_id, f"auto: ears rejected ({score:.1f}/10)")
        elif score >= 8.5 and not iss_list and style in rules.TRANSITION_BARS:
            db.add_feedback(set_id, "transition", 0.25, style, track_id, f"auto: ears clean ({score:.1f}/10)")
        elif score < 5.0 and style in rules.TRANSITION_BARS:
            db.add_feedback(set_id, "transition", -0.35, style, track_id, f"auto: ears rough ({score:.1f}/10)")

        prev = ears_stats(db)
        n = int(prev.get("checks") or 0)
        new_n = n + 1
        prev_avg_s = prev.get("avg_score")
        avg_score = round((((prev_avg_s or 0.0) * n) + float(score)) / new_n, 2)
        avg_beat = prev.get("avg_beat_error_ms")
        if beat_error_ms is not None:
            beat_n = int(prev.get("_beat_n") or 0)
            avg_beat = round((((avg_beat or 0.0) * beat_n) + abs(float(beat_error_ms))) / (beat_n + 1), 1)
            beat_n_next = beat_n + 1
        else:
            beat_n_next = int(prev.get("_beat_n") or 0)

        last_adj = f"{fam}: {', '.join(adjustments)}" if adjustments else prev.get("last_adjustment")
        next_stats = {
            "checks": new_n,
            "avg_score": avg_score,
            "avg_beat_error_ms": avg_beat,
            "switches": int(prev.get("switches") or 0) + (1 if switched_from else 0),
            "last_adjustment": last_adj,
            "_beat_n": beat_n_next,
        }
        db.set_setting(_EARS_STATS_KEY, json.dumps(next_stats))

    public_stats = {k: v for k, v in next_stats.items() if not k.startswith("_")}
    return {"genre": fam, "params": updated, "adjustments": adjustments, "ears": public_stats}


def learn_from_tape(db: Any, set_id: int | None, tape: dict[str, Any]) -> dict[str, Any]:
    """The listener handed back a recording: rate every move on it as a hit in its genre and pull the
    feel (blend length, bass swap, echo) halfway toward how it was mixed. Each recording counts once,
    and because the listener chose it, a self-check never rolls it back."""
    from app.brain import rules

    done = json.loads(db.get_setting(_TAPES_KEY) or "[]")
    if tape["id"] in done:
        return {"mixes": 0, "styles": [], "already": True}
    by_name = {((t.get("title") or "").lower(), (t.get("artist") or "").lower()): t["id"] for t in db.list_tracks()}
    by_genre: dict[str, int] = {}
    for t in db.list_tracks():
        by_genre.setdefault(genres.family(t), t["id"])
    styles: list[str] = []
    for m in tape["mixes"]:
        if m["style"] not in rules.TRANSITION_BARS:
            continue
        fam = genres.family({"genre": m.get("genre")})
        # A rating learns its genre from a track: this one, or any of the same genre if it has been cleared.
        tid = by_name.get(((m.get("title") or "").lower(), (m.get("artist") or "").lower())) or (by_genre.get(fam) if fam else None)
        db.add_feedback(set_id, "transition", 1.0, m["style"], tid, TAPE_NOTE)
        styles.append(m["style"])
    if not styles:
        return {"mixes": 0, "styles": [], "already": False}
    with _check_lock:
        for key in (_PARAMS_KEY, _PARAMS_BASE_KEY):  # the baseline too, so a rollback keeps the lesson
            stored = _load_params_map(db, key)
            for fam, want in (tape.get("params") or {}).items():
                if fam in genres.PROFILES:
                    cur, goal = stored.get(fam) or params_for(db, family=fam), clamp_params(want)
                    stored[fam] = clamp_params({k: (cur[k] + goal[k]) / 2 for k in goal})
            db.set_setting(key, json.dumps(stored))
        db.set_setting(_TAPES_KEY, json.dumps((done + [tape["id"]])[-500:]))
    return {"mixes": len(styles), "styles": sorted(set(styles), key=lambda s: -styles.count(s)), "already": False}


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
        if verdict == "kept":
            db.set_setting(_PARAMS_BASE_KEY, db.get_setting(_PARAMS_KEY) or "{}")
        else:
            db.set_setting(_PARAMS_KEY, db.get_setting(_PARAMS_BASE_KEY) or "{}")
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
        if r.get("note") in (*PRIOR_NOTES, TAPE_NOTE):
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
        "params": all_evolved_params(db),
        "ears": {k: v for k, v in ears_stats(db).items() if not k.startswith("_")},
        "history": db.recent_checks(8),
    }
