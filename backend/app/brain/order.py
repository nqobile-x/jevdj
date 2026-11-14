"""SMART ORDER: arrange a pool of tracks into a set that flows.

Two things decide the order:
- the energy arc: each slot in the set has a target energy (warm-up -> peak -> cool-down for
  JOURNEY). Targets are percentiles of the pool's own energy, so the hottest tracks of *this*
  library cluster at the peak whatever the library sounds like;
- mixability: neighbours should share a key (Camelot) and tempo, so every transition is smooth.

A greedy pass builds the chain, then a local search (segment reversals and single moves)
lowers the total cost. Pure function of its inputs: same pool in, same order out.
"""

from __future__ import annotations

import math
from typing import Any

from app.brain import rules

Track = dict[str, Any]

SHAPES = ("auto", "journey", "build", "peak", "wave", "chill")
W_EDGE = 0.7    # how much a rough transition costs
W_ENERGY = 0.3  # how much being off the energy arc costs
LOCAL_SEARCH_MAX = 90  # above this many tracks, greedy only (fast enough for any library)

_VIBE_SHAPES = {"peak": "peak", "build": "build", "cool-down": "chill", "warm-up": "journey"}


def resolve_shape(
    shape: str,
    pool: list[Track],
    start: Track | None = None,
    vibe: str = "auto",
    offset: int = 0,
    total: int | None = None,
) -> str:
    """Resolve 'auto' into one of journey, build, peak, wave, or chill using vibe, progress, and crate profile."""
    if shape in SHAPES and shape != "auto":
        return shape
    if vibe != "auto":
        return _VIBE_SHAPES.get(vibe, "journey")
    valid = [t for t in pool if t.get("bpm")]
    if not valid:
        return "journey"
    energies = sorted(_energy(t) for t in valid)
    n = len(energies)
    med = _percentile(energies, 0.5)
    spread = energies[-1] - energies[0]
    high_frac = sum(1 for e in energies if e >= 0.72) / n
    low_frac = sum(1 for e in energies if e <= 0.45) / n
    tot = max(total or 0, offset + n)
    progress = offset / max(tot - 1, 1)
    start_e = _energy(start) if start else None
    if progress >= 0.78:
        return "chill"
    if (start_e is not None and start_e >= 0.78 and progress < 0.35) or (med >= 0.74 and high_frac >= 0.6):
        return "peak"
    if med <= 0.44 and high_frac < 0.2:
        return "chill"
    if n >= 8 and spread >= 0.30 and high_frac >= 0.25 and low_frac >= 0.2:
        return "wave"
    if start_e is not None and start_e < 0.45 and n <= 6 and energies[-1] >= 0.7:
        return "build"
    return "journey"


def arc(shape: str, x: float) -> float:
    """Target energy percentile (0..1) at position x (0..1) of the set."""
    x = min(max(x, 0.0), 1.0)
    if shape == "build":
        return 0.1 + 0.85 * x
    if shape == "peak":  # peak time: the hottest block first, all together, easing off late
        return 0.97 - 0.55 * x ** 2
    if shape == "wave":
        if x < 0.35:
            return 0.18 + 0.70 * (x / 0.35) ** 1.15
        if x < 0.55:
            return 0.88 - 0.40 * ((x - 0.35) / 0.20)
        if x < 0.82:
            return 0.48 + 0.50 * ((x - 0.55) / 0.27) ** 1.1
        return 0.98 - 0.52 * ((x - 0.82) / 0.18)
    if shape == "chill":
        return 0.58 - 0.32 * (x ** 1.15)
    # journey: warm up, peak around 70%, bring it home
    if x < 0.7:
        return 0.12 + 0.86 * (x / 0.7) ** 1.3
    return 0.98 - 0.5 * ((x - 0.7) / 0.3)


def phase_at(shape: str, x: float) -> str:
    """The set phase that matches a point on the arc (drives transition choice)."""
    if shape == "peak":
        return "peak" if x < 0.75 else "cool-down"
    if shape == "build":
        return "warm-up" if x < 0.25 else "build" if x < 0.75 else "peak"
    if shape == "wave":
        if x < 0.15:
            return "warm-up"
        if x < 0.28 or (0.55 <= x < 0.70):
            return "build"
        if x < 0.42 or (0.70 <= x < 0.86):
            return "peak"
        return "cool-down"
    if shape == "chill":
        return "warm-up" if x < 0.4 else "cool-down"
    return "warm-up" if x < 0.2 else "build" if x < 0.55 else "peak" if x < 0.82 else "cool-down"


def pair_score(a: Track, b: Track) -> float:
    """0..1: how well b mixes after a (key + tempo, a touch of genre)."""
    kd = rules.key_distance(a, b)
    key = {0: 1.0, 1: 0.85, 2: 0.45}.get(kd, 0.1)
    gap = abs(rules.bpm_ratio(a["bpm"], b["bpm"]) - 1)
    bpm = max(0.0, 1 - gap / rules.BRIDGE_LIMIT) - (0.15 if gap > rules.SYNC_LIMIT else 0.0)
    genre = 0.05 if rules.same_genre(a, b) else 0.0
    return min(1.0, 0.55 * key + 0.45 * max(bpm, 0.0) + genre)


def _energy(t: Track) -> float:
    return float(t.get("energy") or 0.5)


def _parse_cam(code: Any) -> tuple[int, str] | None:
    if not isinstance(code, str):
        return None
    s = code.strip().upper()
    if len(s) < 2 or s[-1] not in ("A", "B"):
        return None
    try:
        num = int(s[:-1])
    except ValueError:
        return None
    return (num, s[-1]) if 1 <= num <= 12 else None


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.5
    i = p * (len(sorted_vals) - 1)
    lo, hi = int(math.floor(i)), int(math.ceil(i))
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (i - lo)


def smart_order(
    pool: list[Track],
    shape: str = "journey",
    start: Track | None = None,
    offset: int = 0,
    total: int | None = None,
    taste: dict | None = None,
    vibe: str = "auto",
) -> list[Track]:
    """Order `pool` (not including `start`) into the best set.

    start: the track playing now; the order continues from it.
    offset/total: where the first returned track sits in the whole set (for the arc), e.g.
    after 5 played tracks of a 20-track set, offset=6 (5 played + the current one), total=20.
    """
    shape = resolve_shape(shape, pool, start=start, vibe=vibe, offset=offset, total=total)
    tracks = rules.dedupe_tracks(
        sorted(
            [t for t in pool if t.get("bpm") and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS
             and (start is None or t["id"] != start["id"])],
            key=lambda t: t["id"],
        ),
        [start] if start else None,
    )
    if not tracks:
        return []
    n = len(tracks)
    total = max(total or 0, offset + n)
    t_en = [_energy(t) for t in tracks]
    bpms = [float(t["bpm"]) for t in tracks]
    genres = [(t.get("genre") or "").lower() for t in tracks]
    cams = [_parse_cam(t.get("camelot")) for t in tracks]
    bonuses = [0.1 * rules.taste_bonus(t, taste) for t in tracks]
    energies = sorted(t_en + ([_energy(start)] if start else []))
    spread = max(energies[-1] - energies[0], 0.12)
    targets = [_percentile(energies, arc(shape, (offset + i) / max(total - 1, 1))) for i in range(n)]
    artists = [(t.get("artist") or "").strip().lower() for t in tracks]
    multi_artist = len({a for a in artists if a}) > 1

    # Cost tables by index: slot[k][i] = track k at position i, edge[k][m] = k then m.
    ids = [t["id"] for t in tracks]
    slot = [[W_ENERGY * min(abs(t_en[k] - targets[i]) / spread * 2, 1.5) - bonuses[k]
             for i in range(n)] for k in range(n)]
    slot_pos = [[slot[k][i] for k in range(n)] for i in range(n)]

    edge = [[9.0] * n for _ in range(n)]
    bridge_limit = rules.BRIDGE_LIMIT
    sync_limit = rules.SYNC_LIMIT
    for i in range(n):
        ei, bi, gi, ci, ai = t_en[i], bpms[i], genres[i], cams[i], artists[i]
        row = edge[i]
        for j in range(n):
            if i == j:
                continue
            cj = cams[j]
            if ci is not None and cj is not None:
                d = abs(ci[0] - cj[0])
                kd = (d if d <= 6 else 12 - d) + (0 if ci[1] == cj[1] else 1)
            else:
                kd = 6
            key = 1.0 if kd == 0 else (0.85 if kd == 1 else (0.45 if kd == 2 else 0.1))
            bj = bpms[j]
            g1 = abs(bi / (bj * 0.5) - 1)
            g2 = abs(bi / bj - 1)
            g3 = abs(bi / (bj * 2.0) - 1)
            gap = g1 if g1 < g2 else g2
            if g3 < gap:
                gap = g3
            bpm = max(0.0, 1 - gap / bridge_limit) - (0.15 if gap > sync_limit else 0.0)
            genre = 0.05 if (gi and gi == genres[j]) else 0.0
            ps = min(1.0, 0.55 * key + 0.45 * max(bpm, 0.0) + genre)
            c = W_EDGE * (1 - ps)
            if abs(ei - t_en[j]) > 0.42:
                c += 0.04
            if multi_artist and ai and ai == artists[j]:
                c += 0.06
            row[j] = c

    first = [W_EDGE * (1 - pair_score(start, t)) if start else 0.0 for t in tracks]

    def _greedy(seed: int | None = None) -> list[int]:
        left = list(range(n))
        seq: list[int] = []
        if seed is not None:
            seq.append(seed)
            left.remove(seed)
        for i in range(len(seq), n):
            ep = first if not seq else edge[seq[-1]]
            si = slot_pos[i]
            k = min(left, key=lambda k: ep[k] + si[k])
            seq.append(k)
            left.remove(k)
        return seq

    if start is None and 3 <= n <= LOCAL_SEARCH_MAX:
        cand_starts = sorted(range(n), key=lambda k: (slot[k][0], ids[k]))[:min(3, n)]
        candidates = [_improve(_greedy(s0), slot, edge, first) for s0 in cand_starts]
        seq = min(candidates, key=lambda s: (_cost(s, slot, edge, first), [ids[k] for k in s]))
    else:
        seq = _greedy()
        if 3 <= n <= LOCAL_SEARCH_MAX:
            seq = _improve(seq, slot, edge, first)
    return [tracks[k] for k in seq]


def _cost(seq: list[int], slot, edge, first) -> float:
    c = first[seq[0]] + slot[seq[0]][0]
    for i in range(1, len(seq)):
        c += edge[seq[i - 1]][seq[i]] + slot[seq[i]][i]
    return c


def _improve(seq: list[int], slot, edge, first, passes: int = 4) -> list[int]:
    """Local search: reverse segments (2-opt) and move single tracks while the cost drops."""
    best = _cost(seq, slot, edge, first)
    n = len(seq)
    for _ in range(passes):
        improved = False
        for i in range(n - 1):
            for j in range(i + 1, n):
                cand = seq[:i] + seq[i:j + 1][::-1] + seq[j + 1:]
                c = _cost(cand, slot, edge, first)
                if c < best - 1e-9:
                    seq, best, improved = cand, c, True
        for size in (1, 2, 3):  # move a run of 1-3 tracks somewhere else (or-opt)
            for i in range(n - size + 1):
                run, rest = seq[i:i + size], seq[:i] + seq[i + size:]
                for j in range(len(rest) + 1):
                    if j == i:
                        continue
                    cand = rest[:j] + run + rest[j:]
                    c = _cost(cand, slot, edge, first)
                    if c < best - 1e-9:
                        seq, best, improved = cand, c, True
                        break
        if not improved:
            break
    return seq


def describe(
    order: list[Track],
    start: Track | None = None,
    shape: str = "journey",
    offset: int = 0,
    total: int | None = None,
) -> dict[str, Any]:
    """Per-step detail + summary for the UI: smoothness, key flow, and target curve of every transition."""
    energies = sorted([_energy(t) for t in order] + ([_energy(start)] if start else []))
    tot = max(total or 0, offset + len(order))
    steps, prev = [], start
    for i, t in enumerate(order):
        x = (offset + i) / max(tot - 1, 1)
        target_e = round(_percentile(energies, arc(shape, x)), 3) if energies else 0.5
        key_dist = rules.key_distance(prev, t) if prev else None
        bpm_delta = (
            round(abs(rules.bpm_ratio(prev["bpm"], t["bpm"]) - 1) * 100, 1)
            if prev and prev.get("bpm") and t.get("bpm")
            else None
        )
        steps.append({
            "id": t["id"],
            "energy": round(_energy(t), 3),
            "target_energy": target_e,
            "phase": phase_at(shape, x),
            "smooth": rules.transition_smoothness(prev, t) if prev else None,
            "key_dist": key_dist,
            "bpm_delta": bpm_delta,
        })
        prev = t
    scored = [s["smooth"] for s in steps if s["smooth"] is not None]
    key_dists = [s["key_dist"] for s in steps if s["key_dist"] is not None]
    return {
        "steps": steps,
        "smooth_pct": round(100 * sum(1 for s in scored if s >= 2) / len(scored)) if scored else None,
        "harmonic_pct": round(100 * sum(1 for k in key_dists if k <= 1) / len(key_dists)) if key_dists else None,
        "duration_s": round(sum(float(t.get("duration") or 0) for t in order)),
    }
