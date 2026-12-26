"""24HR mood mode: the DJ asks "how you feeling?" and runs a station of the best music for it.

Like the mood chips on Spotify or YouTube Music, but mixed live: each mood sets the set's vibe,
the queue tuner and an energy band, and gives "top / best" search seeds blended with the
listener's own genres, so the station keeps refilling on-mood for a full day.
"""

from __future__ import annotations

import re
import time
from typing import Any

Track = dict[str, Any]

DEFAULT_GENRES = ["amapiano", "afro house", "deep house", "hip hop"]

# energy: (low, high) band on the 0-1 analysis scale. seeds: "{g}" is filled with the listener's genres.
MOODS: list[dict[str, Any]] = [
    {
        "id": "top_hits", "label": "Top hits", "line": "The biggest tracks right now, back to back",
        "vibe": "auto", "tuner": "familiar", "steer_mood": None, "energy": (0.45, 1.0),
        "seeds": ["top {g} hits 2026", "best {g} songs", "trending {g}"],
        "evergreen": ["top hits 2026", "biggest songs right now", "south africa top 50"],
        "words": ["top", "hits", "best", "popular", "charts", "trending", "bangers", "anything", "surprise"],
    },
    {
        "id": "party", "label": "Party", "line": "Peak-time energy, no brakes",
        "vibe": "peak", "tuner": "familiar", "steer_mood": "bright", "energy": (0.65, 1.0),
        "seeds": ["{g} party songs", "best {g} bangers", "{g} club hits"],
        "evergreen": ["party anthems 2026", "gqom party", "afro tech club"],
        "words": ["party", "lit", "turn up", "turnt", "hype", "club", "dance", "jol", "groove", "go off", "vibes", "friday", "saturday"],
    },
    {
        "id": "feel_good", "label": "Feel good", "line": "Sunshine, smiles and soulful grooves",
        "vibe": "build", "tuner": "balanced", "steer_mood": "bright", "energy": (0.5, 0.85),
        "seeds": ["feel good {g}", "happy {g} hits", "soulful {g}"],
        "evergreen": ["feel good songs", "happy afro house", "summer hits"],
        "words": ["good", "happy", "great", "blessed", "lekker", "sunny", "smile", "positive", "awesome", "amazing"],
    },
    {
        "id": "chill", "label": "Chill", "line": "Laid-back, smooth, easy on the ears",
        "vibe": "cool-down", "tuner": "balanced", "steer_mood": None, "energy": (0.0, 0.55),
        "seeds": ["chill {g}", "{g} chill songs", "mellow {g}"],
        "evergreen": ["chill afro house", "lofi soul", "smooth r&b"],
        "words": ["chill", "chilled", "relax", "relaxed", "calm", "easy", "mellow", "unwind", "lazy", "tired", "cool"],
    },
    {
        "id": "workout", "label": "Workout", "line": "High tempo to push through",
        "vibe": "peak", "tuner": "familiar", "steer_mood": None, "energy": (0.7, 1.0),
        "seeds": ["{g} workout songs", "high energy {g}", "{g} gym"],
        "evergreen": ["gym motivation hip hop", "workout hits 2026", "running music"],
        "words": ["workout", "gym", "run", "running", "train", "training", "lift", "cardio", "motivated", "pump", "energy", "energetic"],
    },
    {
        "id": "focus", "label": "Focus", "line": "Deep grooves that stay out of the way",
        "vibe": "warm-up", "tuner": "deep_cuts", "steer_mood": None, "energy": (0.2, 0.6),
        "seeds": ["deep {g} instrumental", "{g} dub", "minimal {g}"],
        "evergreen": ["deep house instrumental", "lofi focus", "minimal deep tech"],
        "words": ["focus", "work", "working", "study", "studying", "code", "coding", "concentrate", "productive", "deep work"],
    },
    {
        "id": "romance", "label": "Romance", "line": "Slow, warm and close",
        "vibe": "cool-down", "tuner": "balanced", "steer_mood": None, "energy": (0.15, 0.6),
        "seeds": ["{g} love songs", "romantic {g}", "slow {g}"],
        "evergreen": ["r&b love songs", "slow jams", "romantic afro soul"],
        "words": ["love", "romance", "romantic", "date", "bae", "babe", "sexy", "intimate", "slow jam", "valentine"],
    },
    {
        "id": "in_my_feels", "label": "In my feels", "line": "Emotional, moody, honest",
        "vibe": "cool-down", "tuner": "balanced", "steer_mood": "dark", "energy": (0.0, 0.55),
        "seeds": ["emotional {g}", "sad {g}", "{g} soul"],
        "evergreen": ["sad r&b", "emotional amapiano", "heartbreak songs"],
        "words": ["sad", "down", "feels", "heartbreak", "heartbroken", "lonely", "cry", "miss", "hurt", "low", "moody", "blue", "stressed"],
    },
    {
        "id": "sunday_braai", "label": "Sunday braai", "line": "Kasi grooves for the fire and the people",
        "vibe": "build", "tuner": "familiar", "steer_mood": "bright", "energy": (0.45, 0.8),
        "seeds": ["{g} sunday", "{g} braai songs", "{g} groove"],
        "evergreen": ["amapiano sunday chill", "kasi groove", "afro soul sunday"],
        "words": ["braai", "sunday", "shisanyama", "kasi", "family", "chillas", "weekend", "outside"],
    },
    {
        "id": "late_night", "label": "Late night", "line": "Dark, hypnotic, after hours",
        "vibe": "build", "tuner": "deep_cuts", "steer_mood": "dark", "energy": (0.35, 0.75),
        "seeds": ["{g} late night", "dark {g}", "{g} after hours"],
        "evergreen": ["afro tech late night", "deep tech after hours", "dark amapiano"],
        "words": ["late", "night", "midnight", "after hours", "dark", "drive", "driving", "hypnotic", "deep"],
    },
]

_BY_ID = {m["id"]: m for m in MOODS}


def get(mood_id: str | None) -> dict[str, Any] | None:
    return _BY_ID.get((mood_id or "").strip().lower())


def public(m: dict[str, Any]) -> dict[str, Any]:
    """What the UI needs: no seeds or keyword lists."""
    return {"id": m["id"], "label": m["label"], "line": m["line"], "vibe": m["vibe"], "tuner": m["tuner"]}


def suggest_for_hour(hour: int, weekday: int) -> str:
    """A sensible first guess, so one tap is enough. weekday: Monday=0."""
    if weekday == 6 and 10 <= hour < 19:
        return "sunday_braai"
    if 5 <= hour < 9:
        return "workout"
    if 9 <= hour < 16 and weekday < 5:
        return "focus"
    if weekday in (4, 5) and (hour >= 19 or hour < 3):
        return "party"
    if hour >= 22 or hour < 5:
        return "late_night"
    if 16 <= hour < 19:
        return "feel_good"
    return "top_hits"


def greeting(name: str | None = None, hour: int | None = None) -> str:
    hour = time.localtime().tm_hour if hour is None else hour
    part = "morning" if 5 <= hour < 12 else "afternoon" if hour < 17 else "evening" if hour < 22 else "night"
    who = f" {name}" if name else ""
    return f"Heita{who}! Good {part}. How you feeling? I'll keep it going all day."


def match_text(text: str) -> tuple[str, float]:
    """Map 'I'm feeling lit' / 'something for the gym' to a mood id. Returns (mood_id, confidence 0-1)."""
    low = " " + re.sub(r"[^a-z0-9& ]+", " ", (text or "").lower()) + " "
    for m in MOODS:  # a mood named outright wins
        if f" {m['label'].lower()} " in low or f" {m['id'].replace('_', ' ')} " in low:
            return m["id"], 1.0
    best, best_score = "top_hits", 0
    for m in MOODS:
        score = sum(len(w.split()) for w in m["words"] if f" {w} " in low)
        if score > best_score:
            best, best_score = m["id"], score
    return best, (0.0 if best_score == 0 else min(1.0, 0.5 + 0.25 * best_score))


def listener_genres(profile: dict[str, Any] | None, limit: int = 2) -> list[str]:
    weights = (profile or {}).get("genre_weights") or {}
    top = [g for g, _ in sorted(weights.items(), key=lambda kv: -float(kv[1] or 0))] if isinstance(weights, dict) else []
    out = [g for g in top if g][:limit]
    for g in DEFAULT_GENRES:
        if len(out) >= limit:
            break
        if g not in out:
            out.append(g)
    return out


def seed_queries(mood: dict[str, Any], profile: dict[str, Any] | None, genre: str | None = None, limit: int = 4) -> list[str]:
    """First searches for the station: the mood's 'best of' templates over the listener's genres."""
    genres = [genre] if genre else listener_genres(profile)
    out: list[str] = []
    for tpl in mood["seeds"]:
        for g in genres:
            out.append(tpl.format(g=g))
    out += mood["evergreen"]
    return list(dict.fromkeys(out))[:limit]


def extend_queries(mood: dict[str, Any], profile: dict[str, Any] | None, genre: str | None = None) -> list[str]:
    """Follow-up searches for a full day on-mood: more genres, then the evergreen picks, then new/remix angles."""
    genres = [genre] if genre else listener_genres(profile, limit=4)
    out = [tpl.format(g=g) for g in genres for tpl in mood["seeds"]]
    out += mood["evergreen"]
    year = time.localtime().tm_year
    out += [f"{q} {suffix}" for q in mood["evergreen"] for suffix in ("new", "remix", str(year), str(year - 1))]
    out += [f"{tpl.format(g=g)} {suffix}" for suffix in ("new", str(year), str(year - 1)) for g in genres for tpl in mood["seeds"]]
    return list(dict.fromkeys(out))


def narrow(library: list[Track], mood: dict[str, Any], keep_min: int = 4) -> list[Track]:
    """Library-only mode: keep tracks in the mood's energy band. Never narrows below keep_min tracks."""
    lo, hi = mood["energy"]
    inside = [t for t in library if lo <= float(t.get("energy") if t.get("energy") is not None else 0.5) <= hi]
    if len(inside) >= min(keep_min, len(library)):
        return inside
    # Not enough in the band: take the closest tracks to it instead.
    mid = (lo + hi) / 2
    return sorted(library, key=lambda t: abs(float(t.get("energy") if t.get("energy") is not None else 0.5) - mid))[
        :max(keep_min, len(inside))
    ]
