"""SQLite storage: track analysis cache, AI decision log, set history and overrides."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

_JSON_COLS = {"energy_bars", "vocal_bars", "downbeats", "hot_cues"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT UNIQUE NOT NULL,
    mtime REAL NOT NULL,
    title TEXT, artist TEXT, genre TEXT,
    duration REAL, bpm REAL, beat_period REAL, first_beat REAL, first_downbeat REAL,
    key_name TEXT, camelot TEXT, key_confidence REAL, energy REAL,
    energy_bars TEXT, vocal_bars TEXT, downbeats TEXT,
    intro_end REAL, outro_start REAL,
    error TEXT,
    analysed_at REAL,
    source TEXT,
    source_id TEXT,
    permalink TEXT,
    artwork TEXT,
    hidden INTEGER NOT NULL DEFAULT 0,
    loudness_db REAL,
    hot_cues TEXT,
    album TEXT,
    track_number INTEGER,
    disc_number INTEGER,
    year INTEGER,
    liked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    set_id INTEGER,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    action TEXT,
    chips TEXT
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    set_id INTEGER,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    question TEXT,
    options TEXT,
    answer TEXT,
    confidence REAL,
    probabilities TEXT,
    reason TEXT,
    extra TEXT
);
CREATE TABLE IF NOT EXISTS sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at REAL NOT NULL,
    vibe TEXT
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id INTEGER NOT NULL,
    track_id INTEGER NOT NULL,
    started_at REAL NOT NULL,
    transition TEXT,
    source TEXT,
    phase TEXT
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    set_id INTEGER,
    kind TEXT NOT NULL,
    style TEXT,
    track_id INTEGER,
    value REAL NOT NULL,
    note TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS brain_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    start_id INTEGER NOT NULL,
    end_id INTEGER NOT NULL,
    n INTEGER NOT NULL,
    success REAL NOT NULL,
    verdict TEXT NOT NULL,
    note TEXT
);
CREATE TABLE IF NOT EXISTS overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    set_id INTEGER,
    action TEXT NOT NULL,
    track_id INTEGER,
    note TEXT
);
CREATE TABLE IF NOT EXISTS search_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    source TEXT NOT NULL,
    kind TEXT NOT NULL,
    query TEXT NOT NULL,
    artist TEXT,
    genre TEXT,
    weight REAL NOT NULL DEFAULT 1.0
);
"""

TRACK_SUMMARY_COLS = (
    "id, path, title, artist, genre, duration, bpm, beat_period, first_beat, first_downbeat, "
    "key_name, camelot, key_confidence, energy, intro_end, outro_start, loudness_db, error, source, source_id, permalink, artwork, "
    "album, track_number, disc_number, year, liked"
)

# Columns added after the first release: added to existing databases on open.
_MIGRATIONS = {"source": "TEXT", "source_id": "TEXT", "permalink": "TEXT", "artwork": "TEXT",
               "hidden": "INTEGER NOT NULL DEFAULT 0", "loudness_db": "REAL", "hot_cues": "TEXT",
               "album": "TEXT", "track_number": "INTEGER", "disc_number": "INTEGER", "year": "INTEGER",
               "liked": "INTEGER NOT NULL DEFAULT 0"}


SAMPLER_PADS = (
    "air_horn", "dub_siren", "log_drum", "whistle", "laser",
    "sub_drop", "vocal_chunk", "beat_chunk", "live_mashup", "song_adlib",
    "riser", "crash", "scratch", "claps", "shout", "reverse", "stab", "perc", "synth_drop", "crowd",
)
SAMPLER_MODES = ("auto", "shot", "loop", "stutter", "chop")


# Feedback the booth writes for itself before any real mix: useful for style learning,
# but never evidence of how a real mix went.
PRIOR_NOTES = ("crate training prior", "EARS prelisten quality prior")
TAPE_NOTE = "listener: mix it like this recording"  # a lesson, not a mix that was just scored
EARS_SELF_NOTE = "auto: ears "  # self-graded pre-listen verdicts (evolve.learn_from_ears)


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA temp_store=MEMORY")
        except sqlite3.OperationalError:
            self._conn.execute("PRAGMA journal_mode=MEMORY")
        self._conn.executescript(SCHEMA)
        have = {r[1] for r in self._conn.execute("PRAGMA table_info(tracks)")}
        for col, typ in _MIGRATIONS.items():
            if col not in have:
                self._conn.execute(f"ALTER TABLE tracks ADD COLUMN {col} {typ}")
        self._conn.commit()

    def close(self) -> None:
        # Under the lock: a worker thread (scan, station fill) may be mid-query. Closing the
        # connection underneath it crashes the interpreter on Windows (access violation).
        with self._lock:
            if not self._closed:
                self._closed = True
                self._conn.close()

    @property
    def closed(self) -> bool:
        return self._closed

    def _check_open(self) -> None:
        if self._closed:
            raise sqlite3.ProgrammingError("database is closed")

    def _exec(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            self._check_open()
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            self._check_open()
            return self._conn.execute(sql, params).fetchall()

    # ------------------------------------------------------------ tracks

    @staticmethod
    def _track_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        for col in _JSON_COLS & d.keys():
            d[col] = json.loads(d[col]) if d[col] else []
        return d

    def cached_mtimes(self) -> dict[str, float]:
        """Local-folder tracks only (online sources are not part of the folder scan)."""
        return {r["path"]: r["mtime"] for r in self._query("SELECT path, mtime FROM tracks WHERE source IS NULL")}

    def source_ids(self, source: str) -> dict[str, int]:
        rows = self._query("SELECT id, source_id FROM tracks WHERE source = ? AND error IS NULL AND hidden = 0", (source,))
        return {r["source_id"]: r["id"] for r in rows}

    def heard_source_ids(self, *sources: str) -> set[str]:
        """Online ids of everything already played in any set, cleared from disk or not."""
        marks = ", ".join("?" * len(sources))
        return {r["source_id"] for r in self._query(
            "SELECT DISTINCT t.source_id FROM tracks t JOIN history h ON h.track_id = t.id "
            f"WHERE t.source IN ({marks}) AND t.source_id IS NOT NULL", tuple(sources))}

    def upsert_track(self, analysis: dict[str, Any], mtime: float) -> int:
        row = {k: (json.dumps(v) if k in _JSON_COLS else v) for k, v in analysis.items()}
        row.update(mtime=mtime, analysed_at=time.time(), error=None, hidden=0)  # a fresh analysis un-hides
        cols = list(row.keys())
        sql = (
            f"INSERT INTO tracks ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)}) "
            f"ON CONFLICT(path) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in cols if c != 'path')}"
        )
        self._exec(sql, row)
        return self._query("SELECT id FROM tracks WHERE path = ?", (row["path"],))[0]["id"]

    def mark_error(self, path: str, mtime: float, error: str) -> None:
        self._exec(
            "INSERT INTO tracks (path, mtime, title, error, analysed_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime, error=excluded.error, analysed_at=excluded.analysed_at",
            (path, mtime, Path(path).stem, error, time.time()),
        )

    def remove_missing(self, present: set[str]) -> int:
        gone = [p for p in self.cached_mtimes() if p not in present]
        for p in gone:
            self._exec("DELETE FROM tracks WHERE path = ?", (p,))
        return len(gone)

    def delete_track(self, track_id: int) -> bool:
        """Remove a track from the crate. Returns True if something was removed.

        Online tracks (Audius, YouTube, TikTok) are deleted. Local files stay on disk, so their
        row is only hidden: a deleted row would make the next folder scan add the track straight
        back. Re-analysing the file (changed file or a forced scan) brings it back.
        """
        with self._lock:
            rows = self._query("SELECT source, hidden FROM tracks WHERE id = ?", (track_id,))
            if not rows or rows[0]["hidden"]:
                return False
            if rows[0]["source"]:
                self._exec("DELETE FROM tracks WHERE id = ?", (track_id,))
            else:
                self._exec("UPDATE tracks SET hidden = 1 WHERE id = ?", (track_id,))
            return True

    def hide_track(self, track_id: int) -> None:
        """Take a track out of the crate but keep its analysis, plays and hearts (its file was cleared)."""
        self._exec("UPDATE tracks SET hidden = 1 WHERE id = ?", (track_id,))

    def last_played(self) -> dict[int, float]:
        """When each track was last played, in any set."""
        return {r["track_id"]: r["ts"] for r in
                self._query("SELECT track_id, MAX(started_at) AS ts FROM history GROUP BY track_id")}

    def update_genres(self, updates: list[tuple[int, str]]) -> int:
        """Batch-update track genres in a single transaction."""
        if not updates:
            return 0
        with self._lock:
            self._check_open()
            with self._conn:
                self._conn.executemany("UPDATE tracks SET genre = ? WHERE id = ?", [(g, tid) for tid, g in updates])
        return len(updates)

    def list_tracks(self, include_errors: bool = False) -> list[dict[str, Any]]:
        where = "WHERE hidden = 0" if include_errors else "WHERE error IS NULL AND hidden = 0"
        return [dict(r) for r in self._query(f"SELECT {TRACK_SUMMARY_COLS} FROM tracks {where} ORDER BY artist, title")]

    def get_track(self, track_id: int, full: bool = True) -> dict[str, Any] | None:
        cols = "*" if full else TRACK_SUMMARY_COLS
        rows = self._query(f"SELECT {cols} FROM tracks WHERE id = ? AND hidden = 0", (track_id,))
        return self._track_row(rows[0]) if rows else None

    def shift_grid(self, track_id: int, shift_s: float) -> dict[str, Any] | None:
        """Move a track's beat grid (manual fix or learned from live beat lock)."""
        t = self.get_track(track_id)
        if not t or t.get("error"):
            return None
        period = t["beat_period"] or 60.0 / t["bpm"]
        first_beat = (t["first_beat"] + shift_s) % period
        first_downbeat = t["first_downbeat"] + shift_s
        while first_downbeat < 0:
            first_downbeat += 4 * period
        downbeats = [d + shift_s for d in t["downbeats"] if 0 <= d + shift_s < t["duration"]]
        self._exec(
            "UPDATE tracks SET first_beat = ?, first_downbeat = ?, downbeats = ?, intro_end = ?, outro_start = ? WHERE id = ?",
            (first_beat, first_downbeat, json.dumps([round(d, 4) for d in downbeats]),
             t["intro_end"] + shift_s, t["outro_start"] + shift_s, track_id),
        )
        return self.get_track(track_id)

    def save_hot_cues(self, track_id: int, hot_cues: list[float | None]) -> dict[str, Any] | None:
        t = self.get_track(track_id)
        if not t:
            return None
        cleaned = [round(float(v), 3) if v is not None else None for v in (hot_cues + [None, None, None, None])[:4]]
        self._exec("UPDATE tracks SET hot_cues = ? WHERE id = ?", (json.dumps(cleaned), track_id))
        return self.get_track(track_id)

    def get_tracks_full(self) -> list[dict[str, Any]]:
        return [self._track_row(r) for r in self._query("SELECT * FROM tracks WHERE error IS NULL AND hidden = 0")]

    # ------------------------------------------------------------ settings (listener profile)

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        rows = self._query("SELECT value FROM settings WHERE key = ?", (key,))
        return rows[0]["value"] if rows else default

    def set_setting(self, key: str, value: str) -> None:
        self._exec("INSERT INTO settings (key, value) VALUES (?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    # ------------------------------------------------------------ decisions

    def log_decision(self, d: dict[str, Any]) -> dict[str, Any]:
        row = {
            "ts": d.get("ts", time.time()),
            "set_id": d.get("set_id"),
            "kind": d["kind"],
            "source": d["source"],
            "question": d.get("question"),
            "options": json.dumps(d.get("options")),
            "answer": json.dumps(d.get("answer")),
            "confidence": d.get("confidence"),
            "probabilities": json.dumps(d.get("probabilities")),
            "reason": d.get("reason"),
            "extra": json.dumps(d.get("extra")),
        }
        cols = list(row.keys())
        cur = self._exec(f"INSERT INTO decisions ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})", row)
        out = dict(d)
        out.update(id=cur.lastrowid, ts=row["ts"])
        return out

    def list_decisions(self, limit: int = 100, set_id: int | None = None) -> list[dict[str, Any]]:
        where, params = ("WHERE set_id = ?", (set_id, limit)) if set_id else ("", (limit,))
        rows = self._query(f"SELECT * FROM decisions {where} ORDER BY id DESC LIMIT ?", params)
        out = []
        for r in rows:
            d = dict(r)
            for c in ("options", "answer", "probabilities", "extra"):
                d[c] = json.loads(d[c]) if d[c] else None
            out.append(d)
        return out

    # ------------------------------------------------------------ sets / history / overrides

    def new_set(self, vibe: str) -> int:
        return self._exec("INSERT INTO sets (started_at, vibe) VALUES (?, ?)", (time.time(), vibe)).lastrowid

    def latest_set(self) -> int | None:
        rows = self._query("SELECT id FROM sets ORDER BY id DESC LIMIT 1")
        return rows[0]["id"] if rows else None

    def add_history(self, set_id: int, track_id: int, transition: str | None, source: str | None, phase: str | None) -> int:
        return self._exec(
            "INSERT INTO history (set_id, track_id, started_at, transition, source, phase) VALUES (?, ?, ?, ?, ?, ?)",
            (set_id, track_id, time.time(), transition, source, phase),
        ).lastrowid

    def last_play(self, set_id: int | None) -> dict[str, Any] | None:
        """The most recent history row of a set: what is on the live deck now."""
        if set_id is None:
            return None
        rows = self._query("SELECT * FROM history WHERE set_id = ? ORDER BY id DESC LIMIT 1", (set_id,))
        return dict(rows[0]) if rows else None

    def has_override(self, set_id: int, track_id: int, ts: float, action: str) -> bool:
        """Was this exact override already logged for this track since ts?"""
        rows = self._query(
            "SELECT 1 FROM overrides WHERE set_id = ? AND track_id = ? AND ts >= ? AND action = ? LIMIT 1",
            (set_id, track_id, ts, action),
        )
        return bool(rows)

    def skipped_since(self, set_id: int, track_id: int, ts: float) -> bool:
        """Did the listener cut this track short at any point since ts?"""
        rows = self._query(
            "SELECT 1 FROM overrides WHERE set_id = ? AND track_id = ? AND ts >= ? "
            "AND action IN ('veto', 'pick_another', 'mix_now', 'quick_skip') LIMIT 1",
            (set_id, track_id, ts),
        )
        return bool(rows)

    def history(self, set_id: int) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT h.*, t.title, t.artist, t.bpm, t.camelot, t.energy, t.genre FROM history h "
            "LEFT JOIN tracks t ON t.id = h.track_id WHERE h.set_id = ? ORDER BY h.id",
            (set_id,),
        )
        return [dict(r) for r in rows]

    def recent_track_ids(self, set_id: int | None, n: int) -> list[int]:
        if set_id is None:
            return []
        rows = self._query("SELECT track_id FROM history WHERE set_id = ? ORDER BY id DESC LIMIT ?", (set_id, n))
        return [r["track_id"] for r in rows]

    def add_override(self, set_id: int | None, action: str, track_id: int | None, note: str | None) -> int:
        return self._exec(
            "INSERT INTO overrides (ts, set_id, action, track_id, note) VALUES (?, ?, ?, ?, ?)",
            (time.time(), set_id, action, track_id, note),
        ).lastrowid

    def recent_overrides(self, set_id: int | None, n: int = 5) -> list[dict[str, Any]]:
        if set_id is None:
            return []
        rows = self._query(
            "SELECT o.action, o.track_id, o.note, t.title, t.artist FROM overrides o "
            "LEFT JOIN tracks t ON t.id = o.track_id WHERE o.set_id = ? ORDER BY o.id DESC LIMIT ?",
            (set_id, n),
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ taste memory (all sets & searches)

    def record_search(
        self,
        source: str,
        kind: str,
        query: str,
        artist: str | None = None,
        genre: str | None = None,
        weight: float = 1.0,
    ) -> int | None:
        """Record a search or stream-pull signal so NQ DJ learns the listener's taste."""
        clean_q = " ".join((query or "").strip().split())
        if not clean_q:
            return None
        if clean_q.lower().startswith(("http://", "https://")) and not (artist or "").strip():
            return None
        now = time.time()
        last = self._query(
            "SELECT id, ts, query FROM search_events WHERE source = ? AND kind = ? ORDER BY id DESC LIMIT 1",
            (source, kind),
        )
        if last and last[0]["query"].lower() == clean_q.lower() and (now - float(last[0]["ts"])) < 10.0:
            return None
        if not genre:
            from app.brain import taste as taste_engine

            genre = taste_engine.infer_genre_from_text(f"{clean_q} {artist or ''}")
        cur = self._exec(
            "INSERT INTO search_events (ts, source, kind, query, artist, genre, weight) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (now, source, kind, clean_q, (artist or "").strip() or None, genre, float(weight)),
        )
        return cur.lastrowid

    def recent_searches(self, limit: int = 60) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT id, ts, source, kind, query, artist, genre, weight FROM search_events ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]

    def taste_profile(self) -> dict[str, Any]:
        """Build the recency-decayed taste profile from history, likes, skips, and searches."""
        from app.brain import taste as taste_engine

        hist_rows = [
            dict(r)
            for r in self._query(
                "SELECT h.started_at AS ts, t.title, t.artist, t.genre, t.bpm, t.energy "
                "FROM history h JOIN tracks t ON t.id = h.track_id WHERE t.error IS NULL ORDER BY h.id DESC LIMIT 250"
            )
        ]
        liked_rows = [
            dict(r)
            for r in self._query(
                "SELECT id, title, artist, genre, bpm, energy, album "
                "FROM tracks WHERE liked = 1 AND error IS NULL AND hidden = 0"
            )
        ]
        skipped_rows = self._query(
            "SELECT track_id, COUNT(*) AS n FROM overrides WHERE action IN ('veto', 'pick_another', 'quick_skip') "
            "AND track_id IS NOT NULL GROUP BY track_id"
        )
        skip_counts = {int(r["track_id"]): int(r["n"]) for r in skipped_rows}
        searches = self.recent_searches(limit=80)
        return taste_engine.build_profile(hist_rows, liked_rows, skip_counts, searches)

    def taste(self, top: int = 4) -> dict[str, Any]:
        """What the listener lets play vs. skips, across every set (plus search-learned profile)."""
        genres = self._query(
            "SELECT t.genre AS name, COUNT(*) AS n FROM history h JOIN tracks t ON t.id = h.track_id "
            "WHERE t.genre IS NOT NULL AND t.genre != '' GROUP BY t.genre ORDER BY n DESC LIMIT ?", (top,))
        artists = self._query(
            "SELECT t.artist AS name, COUNT(*) AS n FROM history h JOIN tracks t ON t.id = h.track_id "
            "WHERE t.artist IS NOT NULL AND t.artist != '' GROUP BY t.artist ORDER BY n DESC LIMIT ?", (top,))
        skipped = self._query(
            "SELECT track_id, COUNT(*) AS n FROM overrides WHERE action IN ('veto', 'pick_another', 'quick_skip') "
            "AND track_id IS NOT NULL GROUP BY track_id")
        prof = self.taste_profile()
        return {
            "genres": [(r["name"], r["n"]) for r in genres],
            "artists": [(r["name"], r["n"]) for r in artists],
            "skipped": {r["track_id"]: r["n"] for r in skipped},
            "profile": prof,
            "recent_searches": prof.get("recent_queries", [])[:12],
        }

    def toggle_like(self, track_id: int) -> dict[str, Any] | None:
        t = self.get_track(track_id)
        if not t:
            return None
        new_val = 0 if t.get("liked") else 1
        self._exec("UPDATE tracks SET liked = ? WHERE id = ?", (new_val, track_id))
        if new_val:
            self.add_feedback(self.latest_set(), "track", 1.0, None, track_id, "listener liked track")
        return self.get_track(track_id)

    def play_counts(self) -> dict[int, int]:
        rows = self._query("SELECT track_id, COUNT(*) AS n FROM history GROUP BY track_id")
        return {int(r["track_id"]): int(r["n"]) for r in rows}

    def liked_ids(self) -> set[int]:
        rows = self._query("SELECT id FROM tracks WHERE liked = 1 AND error IS NULL AND hidden = 0")
        return {int(r["id"]) for r in rows}

    def list_albums(self) -> list[dict[str, Any]]:
        rows = self._query(
            f"SELECT {TRACK_SUMMARY_COLS} FROM tracks WHERE error IS NULL AND hidden = 0 "
            "AND album IS NOT NULL AND TRIM(album) != ''"
        )
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for r in rows:
            t = self._track_row(r)
            alb = str(t.get("album") or "").strip()
            art = str(t.get("artist") or "Various Artists").strip()
            primary_art = re.split(r"\s*(?:,|&|\bfeat\.?\b|\bft\.?\b)\s*", art, maxsplit=1, flags=re.I)[0].strip()
            key = (alb.lower(), primary_art.lower())
            groups.setdefault(key, []).append(t)

        out: list[dict[str, Any]] = []
        for (alb_low, art_low), tracks in groups.items():
            tracks.sort(key=lambda x: (
                int(x.get("disc_number") or 1),
                int(x.get("track_number") or 9999),
                str(x.get("title") or "").lower(),
            ))
            first = tracks[0]
            artwork = next((t.get("artwork") for t in tracks if t.get("artwork")), None)
            year = next((t.get("year") for t in tracks if t.get("year")), None)
            out.append({
                "key": f"{art_low}::{alb_low}",
                "title": str(first.get("album") or "").strip(),
                "artist": str(first.get("artist") or "Various Artists").strip(),
                "year": year,
                "artwork": artwork,
                "track_count": len(tracks),
                "duration_s": round(sum(float(t.get("duration") or 0) for t in tracks), 1),
                "tracks": tracks,
            })
        out.sort(key=lambda a: (-a["track_count"], a["title"].lower()))
        return out

    def taste_dna(self) -> dict[str, Any]:
        """Wrapped-on-demand listener profile across all history, likes, searches, and learned styles."""
        from app.brain import taste as taste_engine

        base = self.taste(top=6)
        prof = base.get("profile") or {}
        hist_rows = self._query(
            "SELECT t.duration, t.bpm, t.camelot, t.genre FROM history h "
            "JOIN tracks t ON t.id = h.track_id WHERE t.error IS NULL"
        )
        total_plays = len(hist_rows)
        total_min = round(sum(float(r["duration"] or 0) for r in hist_rows) / 60.0, 1)
        bpms = sorted(float(r["bpm"]) for r in hist_rows if r["bpm"])
        bpm_range = (
            {"min": round(bpms[0]), "median": round(bpms[len(bpms) // 2]), "max": round(bpms[-1])}
            if bpms else None
        )
        key_counts: dict[str, int] = {}
        for r in hist_rows:
            c = str(r["camelot"] or "")
            if c:
                key_counts[c] = key_counts.get(c, 0) + 1
        top_keys = [{"camelot": k, "count": v} for k, v in sorted(key_counts.items(), key=lambda kv: -kv[1])[:5]]
        genres_list = [
            {"genre": g, "count": n, "pct": round(100 * n / max(total_plays, 1))}
            for g, n in base["genres"]
        ]
        artists_list = [{"artist": a, "count": n} for a, n in base["artists"]]
        liked_rows = self._query(
            f"SELECT {TRACK_SUMMARY_COLS} FROM tracks WHERE liked = 1 AND error IS NULL AND hidden = 0 ORDER BY id DESC LIMIT 12"
        )
        loved = [self._track_row(r) for r in liked_rows]
        styles = self.learned_styles()
        top_moves = sorted(
            ({"style": k, **v} for k, v in styles.items()),
            key=lambda x: -x["bonus"],
        )[:5]
        return {
            "total_plays": total_plays,
            "total_minutes": total_min,
            "bpm_range": bpm_range,
            "top_keys": top_keys,
            "top_genres": genres_list,
            "top_artists": artists_list,
            "loved_tracks": loved,
            "top_moves": top_moves,
            "liked_count": len(self.liked_ids()),
            "album_count": len(self.list_albums()),
            "recent_searches": prof.get("recent_queries", [])[:10],
            "bpm_zones": prof.get("bpm_zones", []),
            "search_artists": prof.get("search_artists", [])[:6],
            "suggested_queries": taste_engine.suggested_queries(prof, limit=8),
        }

    def add_chat(self, set_id: int | None, role: str, text: str, action: str | None = None,
                 chips: list[str] | None = None) -> dict[str, Any]:
        ts = time.time()
        chips_json = json.dumps(chips or [])
        cur = self._exec(
            "INSERT INTO chat_messages (ts, set_id, role, text, action, chips) VALUES (?, ?, ?, ?, ?, ?)",
            (ts, set_id, role, text, action, chips_json),
        )
        return {"id": cur.lastrowid, "ts": ts, "set_id": set_id, "role": role, "text": text,
                "action": action, "chips": chips or []}

    def list_chat(self, limit: int = 40) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT id, ts, set_id, role, text, action, chips FROM chat_messages ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        out = []
        for r in reversed(rows):
            d = dict(r)
            d["chips"] = json.loads(d["chips"]) if d["chips"] else []
            out.append(d)
        return out

    def clear_chat(self) -> None:
        self._exec("DELETE FROM chat_messages")

    # ------------------------------------------------------------ addictive booth stats & rank

    _DEFAULT_BOOTH_STATS: dict[str, Any] = {
        "best_streak": 0,
        "total_seamless": 0,
        "total_reloads": 0,
        "total_bridges": 0,
        "total_albums": 0,
        "total_hypes": 0,
        "total_roulettes": 0,
        "unlocked": [],
    }

    @staticmethod
    def booth_rank(stats: dict[str, Any]) -> str:
        pts = (
            int(stats.get("total_seamless", 0)) * 2
            + int(stats.get("total_reloads", 0)) * 2
            + int(stats.get("total_bridges", 0)) * 3
            + int(stats.get("total_albums", 0)) * 8
            + int(stats.get("total_hypes", 0))
        )
        if pts >= 150:
            return "BOOTH LEGEND"
        if pts >= 70:
            return "FESTIVAL CLOSER"
        if pts >= 30:
            return "MAIN ROOM HEADLINER"
        if pts >= 10:
            return "CLUB RESIDENT"
        return "WARM-UP SELECTOR"

    def get_booth_stats(self) -> dict[str, Any]:
        raw = self.get_setting("booth_stats")
        out = dict(self._DEFAULT_BOOTH_STATS)
        out["unlocked"] = list(out["unlocked"])
        if raw:
            try:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    out.update(loaded)
                    out["unlocked"] = list(loaded.get("unlocked") or [])
            except Exception:
                pass
        return out

    def update_booth_stats(self, fn) -> dict[str, Any]:
        with self._lock:
            stats = self.get_booth_stats()
            fn(stats)
            self.set_setting("booth_stats", json.dumps(stats))
            return stats

    # ------------------------------------------------------------ learning from feedback

    def loved_track_ids(self, set_id: int | None) -> list[int]:
        """Tracks the listener liked in this set, in the order they were liked."""
        if set_id is None:
            return []
        rows = self._query("SELECT track_id, MIN(id) AS first FROM feedback WHERE set_id = ? AND kind = 'track' "
                           "AND value > 0 AND track_id IS NOT NULL GROUP BY track_id ORDER BY first", (set_id,))
        return [r["track_id"] for r in rows]

    def add_feedback(self, set_id: int | None, kind: str, value: float, style: str | None = None,
                     track_id: int | None = None, note: str | None = None) -> int:
        return self._exec(
            "INSERT INTO feedback (ts, set_id, kind, style, track_id, value, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (time.time(), set_id, kind, style, track_id, value, note),
        ).lastrowid

    # Self-learning that a self-check rolled back is forgotten; the listener's own ratings never are.
    NOT_FORGOTTEN = (
        "NOT (COALESCE(f.note, '') LIKE 'auto:%' AND EXISTS (SELECT 1 FROM brain_checks g "
        "WHERE g.verdict = 'rolled_back' AND f.id > g.start_id AND f.id <= g.end_id))"
    )

    def _learned_by_kind(self, kind: str) -> dict[str, dict[str, float]]:
        rows = self._query(
            "SELECT f.style AS style, SUM(CASE WHEN f.value > 0 THEN f.value ELSE 0 END) AS up, "
            "SUM(CASE WHEN f.value < 0 THEN -f.value ELSE 0 END) AS down, COUNT(*) AS n "
            f"FROM feedback f WHERE f.kind = ? AND f.style IS NOT NULL AND {self.NOT_FORGOTTEN} GROUP BY f.style",
            (kind,),
        )
        out = {}
        for r in rows:
            bonus = (r["up"] - r["down"]) / (r["n"] + 3)
            out[r["style"]] = {"up": r["up"], "down": r["down"], "n": r["n"], "bonus": max(-0.5, min(0.5, bonus))}
        return out

    def learned_styles(self) -> dict[str, dict[str, float]]:
        """Per move: likes, dislikes and a bounded bonus in [-0.5, 0.5] (shrunk toward 0 with few ratings)."""
        return self._learned_by_kind("transition")

    def learned_sampler(self) -> dict[str, dict[str, float]]:
        """Per sampler pad or mode: likes, dislikes and a bounded bonus in [-0.5, 0.5]."""
        return self._learned_by_kind("sampler")

    def reset_learning(self) -> None:
        self._exec("DELETE FROM feedback")
        self._exec("DELETE FROM brain_checks")

    # ------------------------------------------------------------ self-improvement

    def transition_signals(self, since_id: int | None = None, scored_only: bool = False) -> list[dict[str, Any]]:
        """Every transition rating still remembered, with the genre of the track it brought in.
        scored_only leaves out the training priors, which say nothing about how a real mix went."""
        sql = (
            "SELECT f.id, f.ts, f.style, f.value, f.note, t.genre, t.title FROM feedback f "
            f"LEFT JOIN tracks t ON t.id = f.track_id WHERE f.kind = 'transition' AND f.style IS NOT NULL "
            f"AND {self.NOT_FORGOTTEN}"
        )
        params: list[Any] = []
        if since_id is not None:
            sql += " AND f.id > ?"
            params.append(since_id)
        if scored_only:
            # The DJ's own pre-listen verdicts are not evidence of how a mix landed: counting them would let
            # the EARS loop vote to keep the settings it just tuned itself.
            skip = (*PRIOR_NOTES, TAPE_NOTE)
            sql += f" AND COALESCE(f.note, '') NOT IN ({', '.join('?' * len(skip))})"
            sql += f" AND COALESCE(f.note, '') NOT LIKE '{EARS_SELF_NOTE}%'"
            params.extend(skip)
        return [dict(r) for r in self._query(sql + " ORDER BY f.id", tuple(params))]

    def add_check(self, start_id: int, end_id: int, n: int, success: float, verdict: str, note: str | None) -> int:
        return self._exec(
            "INSERT INTO brain_checks (ts, start_id, end_id, n, success, verdict, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (time.time(), start_id, end_id, n, success, verdict, note),
        ).lastrowid

    def recent_checks(self, limit: int = 8) -> list[dict[str, Any]]:
        """The latest self-checks, oldest first (for display)."""
        rows = self._query("SELECT * FROM brain_checks ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in reversed(rows)]

    def check_stats(self, kept_window: int = 3) -> dict[str, Any]:
        """Counters over every self-check ever stored, not just a page of them."""
        counts = self._query(
            "SELECT SUM(verdict = 'kept') AS kept, SUM(verdict = 'rolled_back') AS rolled FROM brain_checks")[0]
        last = self._query("SELECT verdict, end_id FROM brain_checks ORDER BY id DESC LIMIT 1")
        kept = self._query("SELECT success FROM brain_checks WHERE verdict = 'kept' ORDER BY id DESC LIMIT ?",
                           (kept_window,))
        return {
            "kept": int(counts["kept"] or 0),
            "rolled_back": int(counts["rolled"] or 0),
            "last_verdict": last[0]["verdict"] if last else None,
            "last_end_id": int(last[0]["end_id"]) if last else 0,
            "recent_kept": [float(r["success"]) for r in kept],
        }

    def forget_self_learning(self) -> None:
        """Wipe only what the DJ taught itself; the listener's own ratings and crate training stay."""
        self._exec("DELETE FROM feedback WHERE COALESCE(note, '') LIKE 'auto:%'")
        self._exec("DELETE FROM brain_checks")
        self.set_setting("evolved_params", "{}")
        self.set_setting("evolved_params_baseline", "{}")
        self.set_setting("ears_stats", "{}")

    def mine_sampler_bank(self, tracks: list[dict[str, Any]] | None = None, limit: int = 8) -> list[dict[str, Any]]:
        """Scan analysed tracks for their strongest vocal hooks, drum chops, and 4-bar mashup loops."""
        src = tracks if tracks is not None else self.get_tracks_full()
        bank: list[dict[str, Any]] = []
        for t in src:
            bpm_raw, dur_raw = t.get("bpm"), t.get("duration")
            if not bpm_raw or not dur_raw:
                continue
            bpm, dur = float(bpm_raw), float(dur_raw)
            bar_s = float(t.get("beat_period") or (60.0 / bpm)) * 4.0
            vb = [float(x) for x in (t.get("vocal_bars") or [])]
            eb = [float(x) for x in (t.get("energy_bars") or [])]
            db_times = [float(x) for x in (t.get("downbeats") or [])]
            from app.brain import genres

            prof = genres.profile(t)
            fam = prof.family if prof else ""
            genre = (t.get("genre") or "").lower()
            avg_v = (sum(vb) / len(vb)) if vb else 0.25
            log_drum_style = fam in ("amapiano", "3-step", "afro house")
            bass_heavy_style = fam in ("drum & bass", "dubstep", "gqom", "phonk", "big room")
            groove_bias = (prof is not None and prof.kind in ("club", "bass")) or any(
                w in genre for w in ("house", "techno", "amapiano", "gqom", "afro", "garage", "disco", "club")
            )
            anchor = float(t.get("first_downbeat") if t.get("first_downbeat") is not None else (t.get("intro_end") or 0.0))
            n_bars = max(len(vb), len(eb))
            default_e = float(t.get("energy") or 0.55)

            best_cmp = -1.0
            best_score = 0.0
            best_pad = "beat_chunk"
            best_mode = "chop"
            best_t = max(0.0, min(anchor, max(0.0, dur - 1.0)))

            if n_bars == 0:
                best_score = default_e * (1.2 - avg_v * 0.6)
                if groove_bias:
                    best_pad = "log_drum" if log_drum_style else "sub_drop" if bass_heavy_style else "beat_chunk"
                    best_mode = "chop" if default_e >= 0.70 or bass_heavy_style else "loop"
                elif avg_v >= 0.5:
                    best_score = avg_v * 1.35 + default_e * 0.4
                    best_pad, best_mode = "vocal_chunk", "stutter"
            else:
                lo, hi = (2, n_bars - 2) if n_bars > 5 else (0, n_bars)
                for i in range(lo, hi):
                    v = vb[i] if i < len(vb) else avg_v
                    e = eb[i] if i < len(eb) else default_e
                    t_sec = db_times[i] if i < len(db_times) else (anchor + i * bar_s)
                    t_sec = max(0.0, min(t_sec, max(0.0, dur - 1.0)))

                    vocal_s = v * 1.35 + e * 0.4
                    next_v = vb[i + 1] if i + 1 < len(vb) else 0.0
                    v_pad = "song_adlib" if (v >= 0.72 and e >= 0.60) else "vocal_chunk"
                    v_mode = "shot" if (v >= 0.85 and next_v < 0.45) else "stutter"
                    if vocal_s > best_cmp:
                        best_cmp, best_score, best_pad, best_mode, best_t = vocal_s, vocal_s, v_pad, v_mode, t_sec

                    beat_s = e * (1.2 - v * 0.6)
                    beat_cmp = beat_s * (1.15 if (groove_bias and v < 0.45) else 1.0)
                    if log_drum_style:
                        b_pad = "log_drum"
                    elif bass_heavy_style:
                        b_pad = "sub_drop"
                    else:
                        b_pad = "beat_chunk"
                    b_mode = "chop" if (e >= 0.70 or bass_heavy_style) else "loop"
                    if beat_cmp > best_cmp:
                        best_cmp, best_score, best_pad, best_mode, best_t = beat_cmp, beat_s, b_pad, b_mode, t_sec

                    if i + 4 <= hi:
                        wv = [vb[k] if k < len(vb) else avg_v for k in range(i, i + 4)]
                        we = [eb[k] if k < len(eb) else default_e for k in range(i, i + 4)]
                        mashup_s = sum(x * 1.3 + y * 0.35 for x, y in zip(wv, we)) / 4.0
                        sustained = min(wv) >= 0.48 and (sum(wv) / 4.0) >= 0.55
                        mashup_cmp = mashup_s * (1.2 if sustained else 1.0)
                        if mashup_cmp > best_cmp:
                            best_cmp, best_score, best_pad, best_mode, best_t = (
                                mashup_cmp, mashup_s, "live_mashup", "loop", t_sec
                            )

            bank.append({
                "track_id": t["id"],
                "title": t.get("title") or "",
                "artist": t.get("artist") or "",
                "genre": t.get("genre") or "",
                "bpm": round(bpm, 1),
                "camelot": t.get("camelot") or "",
                "best_pad": best_pad,
                "best_mode": best_mode,
                "slice_s": round(best_t, 1),
                "score": round(best_score, 3),
            })
        bank.sort(key=lambda x: (-x["score"], x["track_id"]))
        return bank[:max(0, limit)]

    def train_sampler(self) -> dict[str, Any]:
        """Mine sampler crate hooks and seed gentle sampler feedback priors from crate composition."""
        tracks = [t for t in self.get_tracks_full() if t.get("bpm")]
        bank = self.mine_sampler_bank(tracks, limit=8)
        if tracks:
            existing = set(self.learned_sampler())
            set_id = self.latest_set()

            def _seed(key: str) -> None:
                if key not in existing:
                    self.add_feedback(set_id, "sampler", 0.5, key, None, "sampler crate training prior")
                    existing.add(key)

            from app.brain import genres

            has_log_drum = any(genres.family(t) in ("amapiano", "3-step", "afro house") for t in tracks)
            has_bass_drop = any(genres.family(t) in ("drum & bass", "dubstep", "gqom", "phonk", "big room") for t in tracks)
            if has_log_drum:
                for key in ("log_drum", "beat_chunk", "mode:chop"):
                    _seed(key)
            if has_bass_drop:
                for key in ("sub_drop", "beat_chunk", "mode:chop"):
                    _seed(key)

            vocal_led = sum(
                1 for t in tracks
                if (t.get("vocal_bars") or []) and (sum(t["vocal_bars"]) / len(t["vocal_bars"])) > 0.42
            )
            vocal_led_pct = round(100 * vocal_led / len(tracks))
            has_vocal_peak = any(any(float(v) > 0.45 for v in (t.get("vocal_bars") or [])) for t in tracks)
            if vocal_led_pct >= 30 or has_vocal_peak:
                for key in ("vocal_chunk", "song_adlib", "live_mashup", "mode:stutter"):
                    _seed(key)

            for key in ("beat_chunk", "vocal_chunk", "song_adlib", "mode:auto", "mode:loop"):
                _seed(key)

        return {"learned_sampler": self.learned_sampler(), "sampler_bank": bank}

    # ------------------------------------------------------------ DJ crate training (local + YouTube/Audius)

    def train_crate_profile(self) -> dict[str, Any]:
        """Scan all analysed local, YouTube/TikTok, and Audius tracks in SQLite to build a
        comprehensive Trained DJ Crate Profile: BPM sweet spots, Camelot key centres,
        vocal vs instrumental balance, harmonic pair matrix, and synthetic style priors."""
        from app.brain import rules

        tracks = [t for t in self.get_tracks_full() if t.get("bpm") and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS]
        if not tracks:
            return {
                "total_tracks": 0, "local_tracks": 0, "youtube_tracks": 0, "audius_tracks": 0,
                "bpm_clusters": [], "top_keys": [], "genres": [], "vocal_led_pct": 0,
                "smooth_pair_pct": 0, "top_pairs": [], "trained_styles": {},
                "sampler_bank": [], "trained_sampler": {}, "summary": "no analysed tracks yet",
            }

        local_n = sum(1 for t in tracks if not t.get("source"))
        yt_n = sum(1 for t in tracks if t.get("source") in ("youtube", "tiktok"))
        audius_n = sum(1 for t in tracks if t.get("source") == "audius")

        # 1. Dominant BPM clusters (rounded to 4-BPM bands)
        bpm_bands: dict[str, int] = {}
        for t in tracks:
            b = int(round(float(t["bpm"]) / 4.0) * 4)
            label = f"{b - 2}-{b + 2} BPM"
            bpm_bands[label] = bpm_bands.get(label, 0) + 1
        top_bpms = sorted(bpm_bands.items(), key=lambda kv: -kv[1])[:4]

        # 2. Dominant Camelot keys & Genres
        key_counts: dict[str, int] = {}
        genre_counts: dict[str, int] = {}
        vocal_led = 0
        for t in tracks:
            cam = str(t.get("camelot") or "")
            if cam:
                key_counts[cam] = key_counts.get(cam, 0) + 1
            g = str(t.get("genre") or "").strip().lower()
            if g:
                genre_counts[g] = genre_counts.get(g, 0) + 1
            vb = t.get("vocal_bars") or []
            if vb and (sum(vb) / len(vb)) > 0.42:
                vocal_led += 1
        top_keys = sorted(key_counts.items(), key=lambda kv: -kv[1])[:5]
        top_genres = sorted(genre_counts.items(), key=lambda kv: -kv[1])[:5]
        vocal_pct = round(100 * vocal_led / len(tracks))

        # 3. Pairwise harmonic + BPM compatibility matrix & best transition moves
        smooth_pairs = 0
        total_pairs = 0
        best_pairs: list[tuple[float, dict[str, Any]]] = []
        style_Suitability: dict[str, int] = {}

        sample = tracks[:45]  # cap O(N^2) so training finishes in <50ms
        for i, a in enumerate(sample):
            for j, b in enumerate(sample):
                if i == j:
                    continue
                total_pairs += 1
                sm = rules.transition_smoothness(a, b)
                if sm >= 2:
                    smooth_pairs += 1
                score = rules.rule_score(a, b, "build")
                opts = rules.style_options(a, b, "build", "club", "creative")
                best_style = opts[0] if opts else "long_blend"
                if sm >= 2:
                    style_Suitability[best_style] = style_Suitability.get(best_style, 0) + 1
                if len(best_pairs) < 12 or score > best_pairs[-1][0]:
                    best_pairs.append((score, {
                        "from": f"{a.get('artist') or ''} - {a.get('title') or ''}".strip(" -"),
                        "to": f"{b.get('artist') or ''} - {b.get('title') or ''}".strip(" -"),
                        "bpm": f"{a['bpm']:.0f}->{b['bpm']:.0f}",
                        "camelot": f"{a.get('camelot')}->{b.get('camelot')}",
                        "style": best_style,
                        "smoothness": sm,
                        "score": round(score, 3),
                    }))
                    best_pairs.sort(key=lambda x: -x[0])
                    best_pairs = best_pairs[:8]

        smooth_pct = round(100 * smooth_pairs / max(total_pairs, 1))

        # 4. Incorporate EARS prelisten audio quality scores and natural crate suitability
        ears_rows = self._query(
            "SELECT answer, confidence FROM decisions WHERE kind = 'prelisten' ORDER BY id DESC LIMIT 120"
        )
        ears_by_style: dict[str, list[float]] = {}
        for er in ears_rows:
            raw_ans = er["answer"] or ""
            try:
                ans = str(json.loads(raw_ans))
            except Exception:
                ans = str(raw_ans)
            m = re.match(r"^([a-z0-9_]+)\s+scored\s+([0-9.]+)/10", ans)
            if m:
                ears_by_style.setdefault(m.group(1), []).append(float(m.group(2)))

        existing_learned = self.learned_styles()
        set_id = self.latest_set()
        top_natural_styles = sorted(style_Suitability.items(), key=lambda kv: -kv[1])[:5]
        for st, count in top_natural_styles:
            scores = ears_by_style.get(st, [])
            if scores and (sum(scores) / len(scores)) < 5.5:
                continue
            if st not in existing_learned and count >= 2:
                self.add_feedback(set_id, "transition", 0.5, st, None, "crate training prior")
        for st, scores in ears_by_style.items():
            if st not in existing_learned and len(scores) >= 2 and (sum(scores) / len(scores)) >= 8.0:
                self.add_feedback(set_id, "transition", 0.5, st, None, "EARS prelisten quality prior")
                existing_learned[st] = {"up": 0.5, "down": 0.0, "n": 1, "bonus": 0.125}

        sampler_res = self.train_sampler()
        album_count = len(self.list_albums())
        genre_diversity = len({(t.get("genre") or "").strip().lower() for t in tracks if (t.get("genre") or "").strip()})

        summary = (
            f"Trained on {len(tracks)} tracks ({local_n} local, {yt_n} YouTube/TikTok, {audius_n} Audius, {album_count} albums): "
            f"BPM clusters {', '.join(f'{k} ({v})' for k, v in top_bpms[:3])}; "
            f"key centres {', '.join(f'{k} ({v})' for k, v in top_keys[:4])}; "
            f"genres {', '.join(f'{k} ({v})' for k, v in top_genres[:4])}; "
            f"{vocal_pct}% vocal-led ({100 - vocal_pct}% instrumental groove); "
            f"{smooth_pct}% of track pairs have smooth/seamless harmonic + BPM transitions."
        )
        return {
            "total_tracks": len(tracks),
            "local_tracks": local_n,
            "youtube_tracks": yt_n,
            "audius_tracks": audius_n,
            "album_count": album_count,
            "genre_diversity": genre_diversity,
            "bpm_clusters": [{"band": k, "count": v} for k, v in top_bpms],
            "top_keys": [{"camelot": k, "count": v} for k, v in top_keys],
            "genres": [{"genre": k, "count": v} for k, v in top_genres],
            "vocal_led_pct": vocal_pct,
            "smooth_pair_pct": smooth_pct,
            "top_pairs": [p for _s, p in best_pairs[:6]],
            "trained_styles": self.learned_styles(),
            "sampler_bank": sampler_res["sampler_bank"],
            "trained_sampler": sampler_res["learned_sampler"],
            "summary": summary,
        }

