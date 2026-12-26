"""Mix craft trainer: teaches NQ DJ to blend smoothly instead of throwing the next record in.

Two parts:
- `critique()` grades one planned transition the way a working DJ hears it: does it overlap long
  enough to feel mixed, does it keep clashing keys and vocals apart, does it fit the energy move and
  the set phase, does it respect the genre's own craft, does it land on the phrase.
- `train()` is self-play: it builds thousands of realistic record pairs, plans every move the
  picker would consider, grades each one, and learns how much better or worse each move is than
  the alternatives in that situation. The result is a table of priors per mixing context that
  `rules.pick_style` adds to its ranking, so the habit sticks in every set.

Listener thumbs (evolve.learned_for) still sit on top of these priors, so real feedback keeps
steering after training. Run it with:  python -m app.brain.mixcraft [transitions] [rounds]
"""

from __future__ import annotations

import json
import os
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from typing import Any

from app.brain import genres, rules
from app.brain.trainer import _synth_track

# The listener's home sound gets extra practice time, every genre shares the rest.
CORE = ("amapiano", "afro house", "deep house", "hip hop")
# Where a set often goes when it leaves a genre: a little extra practice, in both directions.
# Every other pair of genres is practised too (see _sample_pair).
JOURNEYS = (("amapiano", "afrobeats"), ("amapiano", "hip hop"), ("hip hop", "afrobeats"), ("hip hop", "r&b"),
            ("hip hop", "house"), ("amapiano", "r&b"), ("amapiano", "gqom"), ("afrobeats", "dancehall"),
            ("afro house", "techno"), ("deep house", "amapiano"), ("hip hop", "dancehall"), ("r&b", "afrobeats"))
PHASES = ("warm-up", "build", "peak", "cool-down")
KEYS = [f"{n}{m}" for n in range(1, 13) for m in "AB"]
# Moves with a long, musical overlap where a key or vocal clash would be heard at full level.
FULL_OVERLAP = ("long_blend", "filter_fade", "stem_mashup", "double_drop", "log_drum_swap", "smart_transition")
FIRE = ("double_drop", "log_drum_swap", "tease", "smart_transition", "drum_bridge", "breakdown_bridge")


def _hip_pair(a: dict, b: dict) -> bool:
    return rules._hip(a) or rules._hip(b)


def _cut_culture(a: dict, b: dict) -> bool:
    """Cutting is craft inside a cut genre. On the way into another genre it is just throwing a song in."""
    return rules.cuts_fit(a, b) and not rules.crosses_genre(a, b)


def critique(a: dict, b: dict, plan: rules.TransitionPlan, phase: str) -> float:
    """Score one planned transition, roughly -1 (train wreck) to +1 (seamless fire mix)."""
    st, bars = plan.style, plan.bars
    kd = rules.key_distance(a, b)
    gap = abs(rules.bpm_ratio(a["bpm"], b["bpm"]) - 1)
    delta = float(b.get("energy") or 0.5) - float(a.get("energy") or 0.5)
    dual_vox = rules._vocal_mean(a) > 0.35 and rules._vocal_mean(b) > 0.35
    cuts_ok = _cut_culture(a, b)
    s = 0.0

    # 1. Feel: a mix should overlap for a phrase or more. Thrown-in moves only belong in cut genres.
    if st in rules.THROWN:
        s += 0.12 if cuts_ok else -0.4
        if gap > rules.BRIDGE_LIMIT and not rules.crosses_genre(a, b):
            s += 0.3  # tempos too far apart to sync: a clean cut is the right call
    else:
        s += 0.4 * min(bars, 16) / 16

    # 2. Harmony: clashing keys must never overlap melodies at full level.
    if kd > 2:
        if st in FULL_OVERLAP:
            s -= 0.6
        elif st == "drum_bridge":
            s += 0.2
    elif kd <= 1 and st in FULL_OVERLAP + ("smart_fade",):
        s += 0.15  # matching keys earn the long, musical blend

    # 3. Vocals: two singers at once is mud, unless the planner moved the mix point off the vocals.
    if dual_vox and st in ("long_blend", "stem_mashup", "double_drop") and not plan.shifted_for_vocals:
        s -= 0.3
    if dual_vox and st in ("drum_bridge", "smart_transition", "echo_out"):
        s += 0.08

    # 4. Tempo: long side-by-side blends drift audibly when the tempos only nearly match.
    if 0.03 < gap <= rules.BRIDGE_LIMIT:
        if st in ("long_blend", "filter_fade"):
            s -= 0.12
        if st == "smart_transition" or plan.tempo_ramp:
            s += 0.1

    # 5. Energy: lift with fire moves, come down with washes and fades.
    if delta > 0.2:
        s += 0.15 if st in FIRE + ("loop_roll",) else 0.0
        s -= 0.15 if st in ("smart_fade", "wash_out") else 0.0
    elif delta < -0.2:
        s += 0.15 if st in ("smart_fade", "wash_out", "echo_out", "filter_fade") else 0.0
        s -= 0.2 if st in ("double_drop", "tease") else 0.0

    # 6. Set phase: patient blends early and late, fire at the peak.
    if phase == "peak" and st in FIRE:
        s += 0.1
    elif phase in ("warm-up", "cool-down") and st in ("long_blend", "smart_fade", "filter_fade", "drum_bridge"):
        s += 0.1

    # 7. Genre craft: a specialist's signature move between two records of the same family.
    pa = genres.profile(a)
    if pa and genres.family(a) == genres.family(b) and st in pa.signature:
        s += 0.15

    # 8. Crossing genres: carry the floor over. Ride the tempo and swap the drums when they can meet;
    # when they cannot, let the old groove dissolve before the new one starts.
    if rules.crosses_genre(a, b):
        if gap > rules.BRIDGE_LIMIT:
            s += 0.3 if st in ("echo_out", "wash_out") else 0.0
        elif st in ("smart_transition", "drum_bridge", "breakdown_bridge"):
            s += 0.15
        if st in ("siren_spin", "rewind", "brake"):
            s -= 0.2

    # 9. Live-band music (rock, metal, jazz, celtic...) has no beat to ride: a long overlap is just noise.
    pb = genres.profile(b)
    if min((p.blend_bars for p in (pa, pb) if p), default=8) <= 4 and bars > 8 and st in FULL_OVERLAP:
        s -= 0.3

    # 10. Phrasing and timing.
    if plan.out_bar % 8 == 0:
        s += 0.05
    if not (0.0 < plan.mix_out_s < float(a.get("duration") or 0)):
        s -= 0.5
    return s


def _make(rng: random.Random, i: int, fam: str) -> dict:
    prof = genres.PROFILES[fam]
    lo, hi = prof.tempo
    vocal = 0.72 if prof.kind == "song" else rng.choice([0.1, 0.25, 0.45, 0.75])
    return _synth_track(i, fam, rng.uniform(lo, hi), rng.choice(KEYS), round(rng.uniform(0.35, 0.92), 2),
                        vocal=vocal, dur=rng.uniform(150, 330))


def _sample_pair(rng: random.Random, tid: int) -> tuple[dict, dict, str]:
    fams = list(genres.PROFILES)
    if rng.random() < 0.1:
        fam_a, fam_b = rng.choice(JOURNEYS)
        if rng.random() < 0.5:
            fam_a, fam_b = fam_b, fam_a
    else:
        fam_a = rng.choice(CORE) if rng.random() < 0.25 else rng.choice(fams)
        fam_b = fam_a if rng.random() < 0.4 else rng.choice(fams)  # over half the practice crosses genres
    return _make(rng, tid, fam_a), _make(rng, tid + 1, fam_b), rng.choice(PHASES)


def _plan(a: dict, b: dict, style: str, phase: str, rng: random.Random) -> rules.TransitionPlan | None:
    try:
        return rules.plan_transition(a, b, style, start_s=0.0, mix_style="auto", flair="auto", rng=rng, phase=phase)
    except Exception:  # noqa: BLE001 - a move that cannot be planned for this pair simply scores nothing
        return None


def evaluate(n: int = 2000, seed: int = 11, priors: dict | None = None) -> dict[str, Any]:
    """How the picker mixes right now: mean critic score and the share of smooth vs thrown-in mixes."""
    rng = random.Random(seed)
    total = smooth = cross_total = 0.0
    cross_n = cross_thrown = 0
    for k in range(n):
        a, b, phase = _sample_pair(rng, 2 * k)
        style = rules.pick_style(a, b, phase, [], "auto", "auto", {}, rng, 0.0, priors=priors)
        plan = _plan(a, b, style, phase, rng)
        if plan is None:
            continue
        graded = critique(a, b, plan, phase)
        total += graded
        if rules.crosses_genre(a, b):
            cross_n += 1
            cross_total += graded
            cross_thrown += plan.style in rules.THROWN
        smooth += 1 if (plan.style not in rules.THROWN and plan.bars >= 8) or _cut_culture(a, b) else 0
    return {"score": round(total / n, 4), "smooth_pct": round(100 * smooth / n, 1),
            "cross_score": round(cross_total / max(cross_n, 1), 4),
            "cross_thrown_pct": round(100 * cross_thrown / max(cross_n, 1), 1)}


def _practise(job: tuple[int, int]) -> dict[str, dict[str, tuple[float, int]]]:
    """Practise `n` pairs from one seed: per situation and move, the summed advantage and how often it was tried."""
    seed, n = job
    rng = random.Random(seed)
    table: dict[str, dict[str, tuple[float, int]]] = defaultdict(dict)
    for k in range(n):
        a, b, phase = _sample_pair(rng, 10 * k)
        graded = []
        for st in dict.fromkeys(rules.style_options(a, b, phase, "auto", "auto")):
            plan = _plan(a, b, st, phase, rng)
            if plan is not None:
                graded.append((st, critique(a, b, plan, phase)))
        if len(graded) < 2:
            continue
        mean = sum(g for _, g in graded) / len(graded)
        row = table[rules.mix_context(a, b, phase)]
        for st, g in graded:
            total, tried = row.get(st, (0.0, 0))
            row[st] = (total + g - mean, tried + 1)  # advantage over the other moves on the table
    return dict(table)


def train(transitions: int = 40000, rounds: int = 3, seed: int = 7, save: bool = True,
          log: Any = print, workers: int = 1) -> dict[str, Any]:
    """Self-play: plan every candidate move for many pairs, grade them, learn per-context priors.

    Each round practises on fresh pairs and averages into the running table, so the priors firm up
    the longer it trains. `workers` > 1 spreads a round over that many processes (command line only: the
    app trains on one core so the music never stutters). Returns before/after scores."""
    before = evaluate(priors={})
    sums: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    per_round = max(1, transitions // max(1, rounds))
    history = []
    priors: dict[str, dict[str, float]] = {}
    for r in range(rounds):
        jobs = [(seed + r * 1009 + w * 7919, per_round // workers) for w in range(workers)]
        if workers > 1:
            with ProcessPoolExecutor(workers) as pool:
                tables = list(pool.map(_practise, jobs))
        else:
            tables = [_practise(jobs[0])]
        for table in tables:
            for ctx, row in table.items():
                for st, (total, tried) in row.items():
                    sums[ctx][st] += total
                    counts[ctx][st] += tried
        priors = {
            ctx: {st: round(max(-0.5, min(0.5, sums[ctx][st] / counts[ctx][st])), 4)
                  for st in sums[ctx] if counts[ctx][st] >= 3}
            for ctx in sums
        }
        score = evaluate(priors=priors)
        history.append({"round": r + 1, "practised": per_round * (r + 1), **score})
        log(f"round {r + 1}/{rounds}: {per_round * (r + 1)} transitions practised, "
            f"critic {score['score']:+.3f}, smooth {score['smooth_pct']}%, "
            f"between genres {score['cross_score']:+.3f}, thrown in {score['cross_thrown_pct']}%")
    kept = "new"
    if save:
        # A short practice run must not replace what a long one learned: keep whichever mixes better.
        current = rules.load_mix_priors()
        if current and evaluate(priors=current)["score"] > (history[-1] if history else before)["score"]:
            kept = "current"
        else:
            rules.save_mix_priors(priors)
    return {"before": before, "after": history[-1] if history else before, "rounds": history,
            "contexts": len(priors), "kept": kept, "transitions": per_round * rounds}


def journey_map(per_pair: int = 6, seed: int = 21, priors: dict | None = None) -> dict[str, Any]:
    """Grade the way out of every genre into every other one: the average, what gets thrown in, and the weakest."""
    fams = list(genres.PROFILES)
    rng = random.Random(seed)
    scores: dict[tuple[str, str], float] = {}
    thrown = n = 0
    for fa in fams:
        for fb in fams:
            if fa == fb:
                continue
            got = []
            for k in range(per_pair):
                a, b = _make(rng, 2 * k, fa), _make(rng, 2 * k + 1, fb)
                phase = rng.choice(PHASES)
                plan = _plan(a, b, rules.pick_style(a, b, phase, [], "auto", "auto", {}, None, 0.0, priors=priors), phase, rng)
                if plan is None:
                    continue
                got.append(critique(a, b, plan, phase))
                thrown += plan.style in rules.THROWN
                n += 1
            scores[(fa, fb)] = sum(got) / max(len(got), 1)
    weakest = sorted(scores, key=lambda p: scores[p])[:10]
    return {"pairs": len(scores), "score": round(sum(scores.values()) / len(scores), 4),
            "thrown_pct": round(100 * thrown / max(n, 1), 2),
            "weakest": [(a, b, round(scores[(a, b)], 2)) for a, b in weakest]}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40000
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    out = train(n, rounds, workers=max(1, min(4, (os.cpu_count() or 2) // 2)))
    print(json.dumps({k: out[k] for k in ("before", "after", "contexts", "kept", "transitions")}, indent=2))
