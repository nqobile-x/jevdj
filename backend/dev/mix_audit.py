"""Mix quality audit: how often does the DJ blend smoothly vs throw the next track in?

Runs the real picker + planner over realistic station-style pairs (AUTO mix length, AUTO flair)
and grades each transition. python dev/mix_audit.py [n]
"""
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.brain import rules  # noqa: E402
from tests.test_rules import track  # noqa: E402

# A smooth mix overlaps both records for a phrase or more; a "thrown in" one barely overlaps or chops.
SMOOTH = {"long_blend", "smart_transition", "smart_fade", "filter_fade", "log_drum_swap", "breakdown_bridge",
          "stem_mashup", "wash_out", "echo_out", "drum_bridge", "double_drop"}
GENRES = {  # (bpm range, share of a typical SA open-format station)
    "amapiano": ((110, 115), 0.35), "afro house": ((119, 124), 0.25), "deep house": ((118, 124), 0.2),
    "hip hop": ((86, 98), 0.2),
}
KEYS = [f"{n}{l}" for n in range(1, 13) for l in "AB"]


def make(i, rng, genre=None):
    genre = genre or rng.choices(list(GENRES), [w for _, w in GENRES.values()])[0]
    lo, hi = GENRES[genre][0]
    bpm = round(rng.uniform(lo, hi), 1)
    vocal = [rng.choice([0.1, 0.5, 0.8])] * 96
    return track(i, bpm, rng.choice(KEYS), energy=round(rng.uniform(0.4, 0.9), 2), genre=genre, vocal=vocal)


def grade(plan, style):
    bars = plan["bars"] if isinstance(plan, dict) else getattr(plan, "bars", 0)
    return "smooth" if style in SMOOTH and bars >= 8 else "thrown"


def audit(n=2000, seed=7, same_genre_bias=0.6):
    rng = random.Random(seed)
    styles, verdict, bars_all, by_phase = Counter(), Counter(), [], {}
    for k in range(n):
        a = make(2 * k, rng)
        b = make(2 * k + 1, rng, a["genre"] if rng.random() < same_genre_bias else None)
        phase = rng.choice(["warm-up", "build", "peak", "cool-down"])
        style = rules.pick_style(a, b, phase, [], "auto", "auto", {}, rng, 0.12)
        plan = rules.plan_transition(a, b, style, start_s=0.0, mix_style="auto", flair="auto", rng=rng, phase=phase)
        p = plan if isinstance(plan, dict) else plan.__dict__
        final = p.get("style", style)
        bars = p.get("bars", 0)
        v = grade(p, final)
        styles[final] += 1
        verdict[v] += 1
        bars_all.append(bars)
        by_phase.setdefault(phase, Counter())[v] += 1
        if "hip hop" in (a["genre"], b["genre"]):
            by_phase.setdefault("~hip hop pairs", Counter())[v] += 1
        else:
            by_phase.setdefault("~non hip hop", Counter())[v] += 1
    return styles, verdict, bars_all, by_phase


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    styles, verdict, bars_all, by_phase = audit(n)
    print(f"SMOOTH {verdict['smooth'] / n:.0%}   THROWN IN {verdict['thrown'] / n:.0%}   "
          f"median overlap {sorted(bars_all)[n // 2]} bars")
    for ph, c in sorted(by_phase.items()):
        t = sum(c.values())
        print(f"  {ph:10} smooth {c['smooth'] / t:.0%}")
    print("styles:", ", ".join(f"{s} {c / n:.0%}" for s, c in styles.most_common()))
