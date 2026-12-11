"""Proactive tapped-in DJ/MC engine: notices room moments and speaks naturally without spamming."""

from __future__ import annotations

import time
from typing import Any

from app.brain import genres


class ProactiveEngine:
    def __init__(self, min_tracks_between: int = 4, min_seconds_between: float = 180.0) -> None:
        self.min_tracks_between = min_tracks_between
        self.min_seconds_between = min_seconds_between
        self._last_spoke_at: float = 0.0
        self._last_spoke_played: int = -10
        self._fired_keys: set[str] = set()

    def reset(self) -> None:
        self._last_spoke_at = 0.0
        self._last_spoke_played = -10
        self._fired_keys.clear()

    def _cooldown_ok(self, played: int, now: float) -> bool:
        if played - self._last_spoke_played < self.min_tracks_between:
            return False
        if self._last_spoke_at and (now - self._last_spoke_at) < self.min_seconds_between:
            return False
        return True

    def evaluate(self, ctx: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        """Evaluate live session state -> {should_speak, text, trigger, chips}."""
        ts = time.time() if now is None else now
        played = int(ctx.get("played") or 0)
        listener = str(ctx.get("listener") or "").strip()
        c = f", {listener}" if listener else ""
        cur = ctx.get("current") or {}
        prev = ctx.get("previous") or {}
        album = ctx.get("album") or {}

        # 1. Album Listening Party milestones (bypass normal cooldown, gated by album index)
        if album.get("active") and album.get("mode") == "party":
            idx = int(album.get("index") or 0)
            total = int(album.get("track_count") or 0)
            alb_title = album.get("title") or "this album"
            alb_artist = album.get("artist") or ""
            by = f" by {alb_artist}" if alb_artist else ""
            if idx == 0 and f"alb_intro:{alb_title}" not in self._fired_keys:
                self._fired_keys.add(f"alb_intro:{alb_title}")
                self._last_spoke_at, self._last_spoke_played = ts, played
                return {
                    "should_speak": True,
                    "trigger": "album_intro",
                    "text": f"Pressing play on {alb_title}{by}{c}. Sit back - we're letting this record breathe front to back.",
                    "chips": ["Keep it Purist", "Tell me about this track"],
                }
            if total >= 4 and idx == total // 2 and f"alb_mid:{alb_title}" not in self._fired_keys:
                self._fired_keys.add(f"alb_mid:{alb_title}")
                self._last_spoke_at, self._last_spoke_played = ts, played
                return {
                    "should_speak": True,
                    "trigger": "album_mid",
                    "text": f"Halfway through {alb_title}{c}. The pacing on this sequence hits different.",
                    "chips": ["Love this record", "Switch to Purist"],
                }
            if total >= 2 and idx == total - 1 and f"alb_outro:{alb_title}" not in self._fired_keys:
                self._fired_keys.add(f"alb_outro:{alb_title}")
                self._last_spoke_at, self._last_spoke_played = ts, played
                return {
                    "should_speak": True,
                    "trigger": "album_outro",
                    "text": f"Closing track on {alb_title}{c}. Want me to spin a mix inspired by this album right after?",
                    "chips": ["Mix inspired by this", "Discovery mode"],
                }
            return {"should_speak": False, "trigger": None, "text": "", "chips": []}

        # In Purist album mode, never interrupt automatically
        if album.get("active"):
            return {"should_speak": False, "trigger": None, "text": "", "chips": []}

        if not self._cooldown_ok(played, ts):
            return {"should_speak": False, "trigger": None, "text": "", "chips": []}

        # 2. Love Streak (2+ loved tracks in this set)
        loved_count = int(ctx.get("loved_in_set") or 0)
        if loved_count >= 2 and "love_streak" not in self._fired_keys:
            self._fired_keys.add("love_streak")
            self._last_spoke_at, self._last_spoke_played = ts, played
            fam = genres.family(cur) or (cur.get("genre") or "this pocket")
            return {
                "should_speak": True,
                "trigger": "love_streak",
                "text": f"I see you locking into {fam}{c}. Want me to stay in this pocket or dig deeper?",
                "chips": [f"More {fam}", "Dig deeper", "Surprise me"],
            }

        # 3. Rollercoaster Breather Callout
        recent_energies = [float(e) for e in (ctx.get("recent_energies") or [])]
        cur_e = float(cur.get("energy") or 0.5)
        if (
            ctx.get("phase") == "peak"
            and len(recent_energies) >= 3
            and all(e >= 0.76 for e in recent_energies[-3:])
            and cur_e <= 0.68
            and f"breather:{played}" not in self._fired_keys
        ):
            self._fired_keys.add(f"breather:{played}")
            self._last_spoke_at, self._last_spoke_played = ts, played
            return {
                "should_speak": True,
                "trigger": "breather",
                "text": f"Letting the room breathe for one record{c} before we take the energy back up.",
                "chips": ["Keep the wave", "Go peak"],
            }

        # 4. Bold Genre Bridge
        fam_a = genres.family(prev)
        fam_b = genres.family(cur)
        if fam_a and fam_b and fam_a != fam_b and genres.is_switch(prev, cur):
            key = f"bridge:{fam_a}->{fam_b}:{played // 4}"
            if key not in self._fired_keys:
                self._fired_keys.add(key)
                self._last_spoke_at, self._last_spoke_played = ts, played
                return {
                    "should_speak": True,
                    "trigger": "genre_bridge",
                    "text": f"Clean left turn from {fam_a} into {fam_b}{c}. How's this lane feeling?",
                    "chips": [f"More {fam_b}", "Switch it up"],
                }

        # 5. Session Milestone (every 8 tracks)
        if played >= 8 and played % 8 == 0 and f"milestone:{played}" not in self._fired_keys:
            self._fired_keys.add(f"milestone:{played}")
            self._last_spoke_at, self._last_spoke_played = ts, played
            return {
                "should_speak": True,
                "trigger": "milestone",
                "text": f"We're deep in the session now{c}. Want to keep building, flip the genre, or cool it down?",
                "chips": ["Keep building", "Switch it up", "Cool it down"],
            }

        return {"should_speak": False, "trigger": None, "text": "", "chips": []}
