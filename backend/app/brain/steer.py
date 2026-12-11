"""Requests that steer the next picks: "more amapiano", "no more gqom", "something darker", "faster".

A DJ taking requests doesn't play one track and forget: "more amapiano" means stay there until told
otherwise, "darker" means the next few picks lean into minor keys and lower energy. Steering narrows
the crate before the normal brain picks, and never empties it: if nothing fits, the crate stays as is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.brain import genres
from app.brain.rules import bpm_ratio

Track = dict[str, Any]

MOOD_PICKS = 3  # "darker" / "faster" lasts this many picks, then the set breathes again


@dataclass
class Steer:
    focus: str | None = None  # genre family to stay on
    avoid: set[str] = field(default_factory=set)  # genre families to skip
    mood: str | None = None  # "dark" | "bright"
    tempo: str | None = None  # "up" | "down"
    mood_left: int = 0
    tempo_left: int = 0

    @property
    def active(self) -> bool:
        return bool(self.focus or self.avoid or (self.mood and self.mood_left) or (self.tempo and self.tempo_left))

    def clear(self) -> None:
        self.focus, self.avoid, self.mood, self.tempo, self.mood_left, self.tempo_left = None, set(), None, None, 0, 0

    def update(self, genre: str | None = None, mode: str | None = None, mood: str | None = None,
               tempo: str | None = None) -> None:
        fam = genres.profile_for_genre(genre).family if genres.profile_for_genre(genre) else (genre or None)
        if fam and mode in ("more", "only"):
            self.focus = fam
            self.avoid.discard(fam)
        elif fam and mode == "less":
            self.avoid.add(fam)
            if self.focus == fam:
                self.focus = None
        if mood in ("dark", "bright"):
            self.mood, self.mood_left = mood, MOOD_PICKS
        if tempo in ("up", "down"):
            self.tempo, self.tempo_left = tempo, MOOD_PICKS

    def picked(self) -> None:
        """One track was picked under this steer."""
        self.mood_left = max(0, self.mood_left - 1)
        self.tempo_left = max(0, self.tempo_left - 1)
        if not self.mood_left:
            self.mood = None
        if not self.tempo_left:
            self.tempo = None

    def accepts(self, t: Track, current: Track | None = None) -> bool:
        return all(rule(t) for rule in self._rules(current))

    def apply(self, library: list[Track], current: Track | None = None) -> list[Track]:
        """Narrow the crate rule by rule, most important first. A rule that would leave nothing is skipped."""
        pool = list(library)
        for rule in self.effective(library, current):
            pool = [t for t in pool if rule(t)]
        return pool

    def effective(self, library: list[Track], current: Track | None = None) -> list:
        """The rules apply() really uses on this crate (the ones that leave a next pick)."""
        pool = list(library)
        cur_id = (current or {}).get("id")
        used = []
        for rule in self._rules(current):
            kept = [t for t in pool if rule(t)]
            # The current track is never a next pick, so a rule that keeps only it would leave nothing.
            if any(t.get("id") != cur_id for t in kept):
                pool = kept
                used.append(rule)
        return used

    def accepts_with(self, rules: list, t: Track) -> bool:
        return all(rule(t) for rule in rules)

    def _rules(self, current: Track | None) -> list:
        out = []
        if self.avoid:
            out.append(lambda t: genres.family(t) not in self.avoid)
        if self.focus:
            out.append(lambda t: genres.family(t) == self.focus)
        if self.mood and self.mood_left:
            want = "A" if self.mood == "dark" else "B"
            cur_e = (current or {}).get("energy")

            def mood_ok(t: Track) -> bool:
                cam = str(t.get("camelot") or "")
                if not cam.endswith(want):
                    return False
                if self.mood == "dark" and cur_e is not None and (t.get("energy") or 0.5) > cur_e + 0.1:
                    return False
                return True
            out.append(mood_ok)
        if self.tempo and self.tempo_left and current and current.get("bpm"):
            sign = 1 if self.tempo == "up" else -1

            def tempo_ok(t: Track) -> bool:
                if not t.get("bpm"):
                    return False
                step = 1 / bpm_ratio(current["bpm"], t["bpm"]) - 1  # + means faster
                return sign * step >= 0.015
            out.append(tempo_ok)
        return out

    def describe(self) -> str:
        parts = []
        if self.focus:
            parts.append(f"staying on {self.focus}")
        if self.avoid:
            parts.append("no " + ", ".join(sorted(self.avoid)))
        if self.mood and self.mood_left:
            parts.append(f"{'darker' if self.mood == 'dark' else 'brighter'} for {self.mood_left} more")
        if self.tempo and self.tempo_left:
            parts.append(f"{'faster' if self.tempo == 'up' else 'slower'} for {self.tempo_left} more")
        return "; ".join(parts) or "open: the DJ reads the room"

    def to_dict(self) -> dict[str, Any]:
        return {"focus": self.focus, "avoid": sorted(self.avoid), "mood": self.mood if self.mood_left else None,
                "tempo": self.tempo if self.tempo_left else None, "summary": self.describe(), "active": self.active}
