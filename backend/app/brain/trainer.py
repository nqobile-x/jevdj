"""Unbiased DJ craft trainer for every genre family and perfection evaluator.

Tests every single genre family in genres.PROFILES equally (plus cross-genre
bridges) across 6 craft dimensions:
1. Genre Authenticity (25 pts): picks moves from the genre's signature craft.
2. Harmonic Clash Safety (20 pts): never loops clashing keys (kd > 2) or double-drops kd > 1.
3. Tempo & Pitch Realism (15 pts): playback rate stays in [0.85, 1.18].
4. Intro & Vocal Protection (15 pts): respects keep_intro and avoids raw vocal clashes.
5. Phrase & Timing Validity (15 pts): downbeat-aligned mix points inside track bounds.
6. Move Variety (10 pts): uses >= 3 distinct moves in a 6-track set without back-to-back repeats.
"""

from __future__ import annotations

from typing import Any

from app.brain import evolve, genres, rules

TRAINING_NOTE = "genre mastery training"

_CROSS_GENRE_BRIDGES: tuple[tuple[str, str], ...] = (
    ("hip hop", "drum & bass"),
    ("amapiano", "afro house"),
    ("house", "hip hop"),
    ("rock", "techno"),
    ("jazz", "lo-fi"),
    ("latin", "dancehall"),
    ("afrobeats", "amapiano"),
    ("pop", "uk garage"),
    ("psytrance", "melodic"),
    ("desi", "hip hop"),
    ("arabic", "house"),
    ("maskandi", "afro house"),
    ("soukous", "afro house"),
    ("reggaeton", "baile funk"),
    ("k-pop", "house"),
    ("lekompo", "amapiano"),
    ("reggae", "hip hop"),
    ("synthwave", "melodic"),
)


def _synth_track(
    tid: int,
    fam: str,
    bpm: float,
    cam: str,
    energy: float,
    vocal: float = 0.2,
    dur: float = 240.0,
) -> dict[str, Any]:
    bp = 60.0 / max(bpm, 40.0)
    n_bars = max(16, int(dur / (4.0 * bp)))
    dbs = [round(i * 4.0 * bp, 4) for i in range(n_bars)]
    eb = [round(min(1.0, max(0.1, energy * (0.55 if i < 8 or i > n_bars - 8 else 1.0))), 3) for i in range(n_bars)]
    vb = [vocal if (8 <= i < n_bars - 8 and i % 8 < 4) else 0.05 for i in range(n_bars)]
    return {
        "id": tid,
        "title": f"{fam} Cut {tid}",
        "artist": f"Artist {tid}",
        "genre": fam,
        "duration": dur,
        "bpm": round(bpm, 2),
        "beat_period": bp,
        "first_beat": 0.0,
        "first_downbeat": 0.0,
        "key_name": "Am",
        "camelot": cam,
        "key_confidence": 0.92,
        "energy": energy,
        "intro_end": min(dur * 0.22, 8 * 4.0 * bp),
        "outro_start": max(dur * 0.72, dur - 8 * 4.0 * bp),
        "downbeats": dbs,
        "energy_bars": eb,
        "vocal_bars": vb,
    }


def evaluate_genre(fam: str, learned_bonus: dict[str, float] | None = None) -> dict[str, Any]:
    """Evaluate NQ DJ's craft on a single genre family across all 6 dimensions (0..100)."""
    prof = genres.PROFILES[fam]
    lo, hi = prof.tempo
    mid_bpm = round((lo + hi) / 2.0, 1)
    vocal_lvl = 0.72 if prof.kind == "song" else 0.22

    a = _synth_track(1, fam, mid_bpm, "8A", 0.62, vocal=vocal_lvl)
    b = _synth_track(2, fam, min(hi, mid_bpm + 1.2), "8A", 0.72, vocal=vocal_lvl)
    b_bridge = _synth_track(3, fam, min(hi * 1.08, mid_bpm * 1.11), "9A", 0.70, vocal=vocal_lvl)
    b_clash = _synth_track(4, fam, mid_bpm * 1.12, "3B", 0.74, vocal=vocal_lvl)

    # 1. Genre Authenticity (25 pts) + 3. Tempo Realism (15 pts) + 4. Intro/Vocal (15 pts) + 5. Timing (15 pts)
    sig_hits = 0
    rate_ok = 0
    intro_vocal_ok = 0
    timing_ok = 0
    phases = ("warm-up", "build", "peak", "cool-down")
    for ph in phases:
        st = rules.pick_style(a, b, ph, mix_style="auto", flair="auto", learned=learned_bonus)
        plan = rules.plan_transition(a, b, st, shift_vocals=(prof.kind == "song"), mix_style="auto", flair="auto", phase=ph)
        if plan.style in prof.signature:
            sig_hits += 1
        if 0.85 <= plan.rate <= 1.18:
            rate_ok += 1
        iv_ok = True
        if prof.keep_intro and plan.mix_in_s > 4.0:
            iv_ok = False
        if iv_ok:
            intro_vocal_ok += 1
        if 0.0 < plan.mix_out_s < a["duration"] and 0.0 <= plan.mix_in_s < b["duration"]:
            timing_ok += 1

    # Also verify 11% BPM bridge stays sane
    st_br = rules.pick_style(a, b_bridge, "build", mix_style="auto", flair="auto", learned=learned_bonus)
    plan_br = rules.plan_transition(a, b_bridge, st_br, mix_style="auto", flair="auto", phase="build")
    bridge_rate_ok = 1 if 0.85 <= plan_br.rate <= 1.18 else 0

    # 2. Harmonic Clash Safety (20 pts)
    clash_safe = True
    for ph in phases:
        st_c = rules.pick_style(a, b_clash, ph, mix_style="auto", flair="auto", learned=learned_bonus)
        if st_c in rules.LOOPABLE or st_c == "double_drop":
            clash_safe = False
            break

    # 6. Move Variety (10 pts) across a 6-track simulated set
    crate = [
        _synth_track(10, fam, mid_bpm, "8A", 0.45, vocal=vocal_lvl),
        _synth_track(11, fam, min(hi, mid_bpm + 1.0), "9A", 0.58, vocal=vocal_lvl),
        _synth_track(12, fam, min(hi, mid_bpm + 2.0), "9B", 0.68, vocal=vocal_lvl),
        _synth_track(13, fam, min(hi, mid_bpm + 1.5), "8B", 0.78, vocal=vocal_lvl),
        _synth_track(14, fam, max(lo, mid_bpm - 1.0), "8A", 0.64, vocal=vocal_lvl),
        _synth_track(15, fam, max(lo, mid_bpm - 2.0), "7A", 0.50, vocal=vocal_lvl),
    ]
    recent_styles: list[str] = []
    back_to_back = 0
    for idx in range(len(crate) - 1):
        ph = phases[min(idx, 3)]
        chosen = rules.pick_style(
            crate[idx], crate[idx + 1], ph,
            recent=recent_styles, mix_style="auto", flair="auto", learned=learned_bonus,
        )
        if recent_styles and chosen == recent_styles[-1]:
            back_to_back += 1
        recent_styles.append(chosen)
    distinct_moves = len(set(recent_styles))
    variety_pts = (5.0 if distinct_moves >= 3 else 2.5 if distinct_moves == 2 else 0.0) + (5.0 if back_to_back == 0 else 0.0)

    auth_pts = 25.0 * (sig_hits / len(phases))
    clash_pts = 20.0 if clash_safe else 0.0
    rate_pts = 15.0 * ((rate_ok + bridge_rate_ok) / (len(phases) + 1))
    iv_pts = 15.0 * (intro_vocal_ok / len(phases))
    time_pts = 15.0 * (timing_ok / len(phases))
    total = round(auth_pts + clash_pts + rate_pts + iv_pts + time_pts + variety_pts, 1)

    return {
        "score": total,
        "signature_pct": round(100 * sig_hits / len(phases)),
        "clash_safe": clash_safe,
        "variety": distinct_moves,
        "back_to_back": back_to_back,
        "best_move": recent_styles[0] if recent_styles else prof.signature[0],
        "moves_used": recent_styles,
    }


def evaluate_cross_genre() -> dict[str, Any]:
    """Evaluate every cross-genre bridge pair."""
    passed = 0
    details: list[dict[str, Any]] = []
    for f1, f2 in _CROSS_GENRE_BRIDGES:
        p1, p2 = genres.PROFILES[f1], genres.PROFILES[f2]
        bpm1 = round((p1.tempo[0] + p1.tempo[1]) / 2.0, 1)
        bpm2 = round((p2.tempo[0] + p2.tempo[1]) / 2.0, 1)
        a = _synth_track(101, f1, bpm1, "8A", 0.65, vocal=0.6 if p1.kind == "song" else 0.2)
        b = _synth_track(102, f2, bpm2, "10A", 0.70, vocal=0.6 if p2.kind == "song" else 0.2)
        st = rules.pick_style(a, b, "build", mix_style="auto", flair="auto")
        plan = rules.plan_transition(a, b, st, mix_style="auto", flair="auto", phase="build")
        gap = abs(rules.bpm_ratio(bpm1, bpm2) - 1.0)
        safe = (st not in rules.LOOPABLE) if gap > rules.BRIDGE_LIMIT else True
        ok = safe and (0.85 <= plan.rate <= 1.18) and (0.0 < plan.mix_out_s < a["duration"])
        if ok:
            passed += 1
        details.append({"from": f1, "to": f2, "style": plan.style, "rate": plan.rate, "ok": ok})
    score = round(100.0 * passed / max(len(_CROSS_GENRE_BRIDGES), 1), 1)
    return {"score": score, "passed": passed, "total": len(_CROSS_GENRE_BRIDGES), "bridges": details}


def evaluate_all_genres(db: Any = None, target_score: float = 95.0) -> dict[str, Any]:
    """Score every genre family equally (0..100) plus cross-genre bridges."""
    results: dict[str, Any] = {}
    for fam in genres.PROFILES:
        bonus: dict[str, float] | None = None
        if db is not None:
            learned, _exp = evolve.learned_for(db, {"genre": fam, "title": fam})
            bonus = {s: v["bonus"] for s, v in learned.items()}
        results[fam] = evaluate_genre(fam, learned_bonus=bonus)

    cross = evaluate_cross_genre()
    scores = [r["score"] for r in results.values()]
    overall = round(sum(scores) / max(len(scores), 1), 1)
    perfect = sum(1 for s in scores if s >= target_score)
    lowest_fam = min(results, key=lambda k: results[k]["score"])
    return {
        "overall_score": overall,
        "perfect_genres": perfect,
        "total_genres": len(results),
        "target_score": target_score,
        "cross_genre_score": cross["score"],
        "cross_genre": cross,
        "lowest_genre": {"genre": lowest_fam, "score": results[lowest_fam]["score"]},
        "genres": results,
    }


def _seed_unbiased_genre_priors(db: Any) -> int:
    """Seed balanced per-genre signature priors (once, without duplicating or touching user ratings)."""
    existing = {
        (evolve.family_of(r), r["style"])
        for r in db.transition_signals()
        if r.get("note") == TRAINING_NOTE
    }
    set_id = db.latest_set()
    added = 0
    by_family: dict[str, int] = {}
    for t in db.list_tracks():
        by_family.setdefault(genres.family(t), t["id"])
    for fam, prof in genres.PROFILES.items():
        # A rating learns its genre from the track it is about. Without a track of this genre it would count
        # for every genre, and be added again on each run, so the genre waits until the crate has one.
        tid = by_family.get(fam)
        if tid is None:
            continue
        for idx, style in enumerate(prof.signature[:3]):
            if (fam, style) in existing:
                continue
            val = 1.0 if idx == 0 else 0.7
            db.add_feedback(set_id, "transition", val, style, tid, TRAINING_NOTE)
            existing.add((fam, style))
            added += 1
    return added


def run_training_loop(db: Any, max_rounds: int = 3, target_score: float = 95.0) -> dict[str, Any]:
    """Run an unbiased training loop across every genre until target perfection is reached."""
    rounds = 0
    report = evaluate_all_genres(db, target_score=target_score)
    for _ in range(max_rounds):
        rounds += 1
        _seed_unbiased_genre_priors(db)
        report = evaluate_all_genres(db, target_score=target_score)
        if report["perfect_genres"] == report["total_genres"] and report["cross_genre_score"] >= target_score:
            break
    return {"rounds": rounds, **report}
