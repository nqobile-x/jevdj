"""CLI: python -m app.analysis.regrid <database> [--write] [--ids 1,2] [--part 0/2] - put old beat grids back on the kick.

Songs analysed before the tempo search turned around the middle of the song can drift 50-130 ms off the
beat. This finds them, and with --write gives them the right tempo and moves their beats, downbeats, intro
and outro along. Bars keep their number, so energy and vocals per bar stay right. Nothing else is touched.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys

import numpy as np

from app.analysis.analyser import FINE_HOP, SR, kick_envelope, lock_to_kick
from app.analysis.audio_io import load_mono

WORST_MS = 25  # a grid closer than this everywhere is fine as it is
GAIN = 1.25  # and the kicks must be this much louder on the new grid


def strength(env: np.ndarray, period: float, first: float, duration: float) -> float:
    beats = np.arange(first % period, duration - 0.05, period)
    frames = np.clip(np.round(beats * SR / FINE_HOP).astype(int), 0, len(env) - 1)
    return float((env / (env.max() + 1e-9))[frames].mean())


def moved(row: dict, period: float, first: float) -> dict:
    """The song's times on the new grid; {} when it is already close enough."""
    old_p, old_down, count = row["beat_period"], row["first_downbeat"], len(json.loads(row["downbeats"] or "[]"))
    if not count:
        return {}
    # Pair the grids in the middle, where they are closest, and count back to the first bar from there.
    half = 4 * (count // 2)
    middle = old_down + half * old_p
    down = first + round((middle - first) / period) * period - half * period
    if down < 0:
        return {}
    error = [down + k * period - (old_down + k * old_p) for k in (0, 4 * (count - 1))]
    if max(abs(e) for e in error) * 1000 < WORST_MS:
        return {}

    def carry(t: float | None) -> float | None:
        return round(max(0.0, down + (t - old_down) / old_p * period), 4) if t else t

    return {
        "bpm": round(60.0 / period, 2), "beat_period": period, "first_beat": round(down % period, 4),
        "first_downbeat": round(down, 4), "downbeats": json.dumps([round(down + 4 * k * period, 4) for k in range(count)]),
        "intro_end": carry(row["intro_end"]), "outro_start": carry(row["outro_start"]),
    }


def main(argv: list[str]) -> int:
    write = "--write" in argv
    db = sqlite3.connect(argv[0], timeout=30)
    db.row_factory = sqlite3.Row
    rows = [dict(r) for r in db.execute("SELECT * FROM tracks WHERE bpm > 0 AND error IS NULL AND path IS NOT NULL")]
    rows = [r for r in rows if os.path.isfile(r["path"])]
    if "--ids" in argv:
        wanted = set(map(int, argv[argv.index("--ids") + 1].split(",")))
        rows = [r for r in rows if r["id"] in wanted]
    if "--part" in argv:
        part, of = map(int, argv[argv.index("--part") + 1].split("/"))
        rows = rows[part::of]
    fixed = 0
    for n, r in enumerate(rows):
        try:
            y = load_mono(r["path"], SR)
        except Exception as exc:
            print(f"{r['id']}: unreadable ({exc})", flush=True)
            continue
        length = len(y) / SR
        env = kick_envelope(y, SR)
        del y
        period, first, best = lock_to_kick(env, SR, r["beat_period"], r["first_beat"], length)
        before = strength(env, r["beat_period"], r["first_beat"], length)
        new = moved(r, period, first) if best > GAIN * before else {}
        if new:
            fixed += 1
            ends = [round(1000 * (new["first_downbeat"] - r["first_downbeat"] + k * 4 * (period - r["beat_period"])))
                    for k in (0, len(json.loads(new["downbeats"])) - 1)]
            print(f"{r['id']}: {r['bpm']} -> {new['bpm']} BPM, was {ends[0]:+d} to {ends[1]:+d} ms off, kick x{best / max(before, 1e-6):.1f}"
                  f"  {r['title']}".encode("ascii", "replace").decode(), flush=True)
            if write:
                db.execute("UPDATE tracks SET " + ", ".join(f"{k} = ?" for k in new) + " WHERE id = ? AND first_beat = ?",
                           (*new.values(), r["id"], r["first_beat"]))
                db.commit()
        if n % 50 == 49:
            print(f"-- {n + 1}/{len(rows)}", flush=True)
    print(f"done: {fixed} of {len(rows)} songs {'moved' if write else 'would move'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
