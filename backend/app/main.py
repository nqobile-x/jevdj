"""NQ DJ backend: library analysis, the DJ brain, DJ voice and set history.

Run: uvicorn app.main:app --reload   (from backend/)
"""

from __future__ import annotations

import asyncio
import json
import random
import logging
import os
import re
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.analysis.audio_io import NATIVE, NotAudioError, check_audio, sniff, to_flac
from app.analysis import adlib, flac_cache, mashup, padkit, stems, storage, video_sync
from app.analysis.watcher import LibraryWatcher, snapshot
from app.sources import audius, ytstream
from app.analysis.scanner import find_audio, scan_library
from app.brain import order as smart
from app.brain import rules
from app.security import LocalOnlyGuard
from app.brain.cards import track_card
from app.brain.jev import JevBrain
from app.brain import evolve, genres, moods, recap
from app.brain.proactive import ProactiveEngine
from app.brain.steer import Steer
from app.config import AUDIO_EXTENSIONS, Settings, settings as default_settings
from app.db import Database
from app.events import bus
from app.voice import commands as voice_commands, song_facts
from app.voice.dj_voice import DJVoice, clean_name, spoken_title
from app.voice.mc_chat import MCChat

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("nqdj")

# Anything the browser cannot decode reliably (AIFF, AAC/Opus in MP4/WebM) is served as FLAC.
MEDIA_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".flac": "audio/flac", ".ogg": "audio/ogg", ".m4a": "audio/mp4"}


class SetState:
    def __init__(self) -> None:
        self.set_id: int | None = None
        self.vibe = "build"
        self.phase = "warm-up"
        self.played = 0
        self.phase_checked_at = 0
        self.mix_style = "auto"
        self.flair = "auto"
        self.tuner = "balanced"  # balanced | familiar | discovery | deep_cuts
        self.persona = "auto"   # auto | mc | host | crate_digger | chill
        self.hype = 55
        self.streak = 0
        self.last_grade: dict[str, Any] | None = None
        self.last_roulette: str | None = None
        self.started_at = time.time()
        self.steer = Steer()  # listener requests: "more amapiano", "darker", "faster"


# ---------------------------------------------------------------- request bodies

class ScanBody(BaseModel):
    force: bool = False


class SetBody(BaseModel):
    vibe: str = "auto"


class NextBody(BaseModel):
    current_id: int | None = None
    history: list[int] = Field(default_factory=list)
    vibe: str | None = None
    exclude: list[int] = Field(default_factory=list)
    switch: bool = False  # "switch it up": take the set in a new direction


class TransitionBody(BaseModel):
    from_id: int
    to_id: int
    vibe: str | None = None
    start_s: float | None = None  # where the outgoing track started playing


class MixStyleBody(BaseModel):
    mix_style: str


class FlairBody(BaseModel):
    flair: str


class AlternativesBody(BaseModel):
    from_id: int
    to_id: int
    start_s: float | None = None
    exclude: list[str] = Field(default_factory=list)
    limit: int = Field(default=2, ge=1, le=4)


_Note = Annotated[str, Field(max_length=200)]


class PrelistenLogBody(BaseModel):
    # Bounded: this feeds the self-tuning loop, so a NaN or a wild value must never reach the averages.
    score: float = Field(ge=0, le=10)
    style: str = Field(max_length=40)
    issues: list[_Note] = Field(default_factory=list, max_length=20)
    fixes: list[_Note] = Field(default_factory=list, max_length=20)
    beat_error_ms: float | None = Field(default=None, ge=-5000, le=5000)
    switched_from: str | None = Field(default=None, max_length=40)
    render_ms: int | None = Field(default=None, ge=0, le=600_000)
    from_id: int | None = Field(default=None, ge=1)
    to_id: int | None = Field(default=None, ge=1)
    key_consonance: float | None = Field(default=None, ge=-1, le=1)


class SoundboardLogBody(BaseModel):
    pad: str
    label: str
    source: str = "jev"  # user | jev
    reason: str = ""
    mode: str = "auto"
    track_id: int | None = None
    slice_s: float | None = None


class SamplerPickBody(BaseModel):
    current_id: int | None = None
    track_id: int | None = None
    mode: str | None = None


class FeedbackBody(BaseModel):
    kind: Literal["transition", "track", "sampler"] = "transition"
    value: float = Field(ge=-1, le=1)  # +1 fire, -1 nah
    style: str | None = Field(default=None, max_length=40)
    track_id: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=300)


# Override actions only the server writes: a client sending one could fake a learning marker.
SERVER_ONLY_OVERRIDES = frozenset({"quick_skip"})


class OverrideBody(BaseModel):
    action: str  # veto | pick_another | mix_now | manual_load | manual_next
    track_id: int | None = None
    note: str | None = None


class PlayedBody(BaseModel):
    track_id: int
    transition: str | None = None
    source: str | None = None
    prev_played_s: float | None = Field(default=None, ge=0)  # how long the outgoing track really played (pauses left out)
    prev_track_id: int | None = None  # which track prev_played_s is about, so a late report cannot credit the wrong mix


class VoiceBody(BaseModel):
    current_id: int | None = None
    next_id: int
    mode: str = "next"  # intro | next | switch | ident (NQ FM station ident)


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    speak: bool = True


class CommandBody(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    current_id: int | None = None
    next_id: int | None = None  # the track already lined up, so "what's next?" can be answered
    speak: bool = True


class SayBody(BaseModel):
    text: str = Field(min_length=1, max_length=300)


class VibeBody(BaseModel):
    vibe: str


class SourceAddBody(BaseModel):
    id: str = ""
    url: str | None = None


class RadioBody(BaseModel):
    query: str | None = None  # None = trending
    genre: str | None = None
    source: str = "audius"  # audius | stream


class RequestBody(BaseModel):
    query: str = Field(min_length=1, max_length=120)  # an artist or song, as the listener said it


class TapeMix(BaseModel):
    style: str = Field(max_length=40)
    genre: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, max_length=300)
    artist: str | None = Field(default=None, max_length=300)


class TapeBody(BaseModel):
    id: str = Field(min_length=1, max_length=60)
    mixes: list[TapeMix] = Field(max_length=500)
    params: dict[str, dict[str, float]] = Field(default_factory=dict, max_length=100)


class OrderBody(BaseModel):
    active: bool = True
    shape: str | None = None  # auto | journey | build | peak | wave | chill
    current_id: int | None = None
    pin_next_id: int | None = None


class OrderQueueBody(BaseModel):
    ids: list[int]


class GridBody(BaseModel):
    shift_s: float = Field(ge=-2.0, le=2.0)
    source: str = "user"  # user | beatlock


class HotCuesBody(BaseModel):
    hot_cues: list[float | None] = Field(min_length=4, max_length=4)


class AlbumStartBody(BaseModel):
    track_ids: list[int] = Field(default_factory=list)
    album_url: str | None = None
    title: str | None = None
    artist: str | None = None
    mode: str = "purist"  # purist | party
    crossfade_s: float = Field(default=0.0, ge=0.0, le=8.0)
    start_index: int = Field(default=0, ge=0)


class AlbumModeBody(BaseModel):
    mode: str | None = None
    crossfade_s: float | None = Field(default=None, ge=0.0, le=8.0)


class CollectionMixBody(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    title: str | None = None
    artist: str | None = None
    kind: str = "playlist"  # album | playlist
    auto_order: bool = True
    shape: str = "auto"
    start_index: int = Field(default=0, ge=0)


class TunerBody(BaseModel):
    tuner: str


class PersonaBody(BaseModel):
    persona: str


class SessionStartBody(BaseModel):
    preset_id: str


MOOD_TALK = re.compile(r"\b(?:i'?m feeling|im feeling|i am feeling|feeling|feel like|in the mood for|mood for|24 ?(?:hr|hour)s?)\b")


class MoodBody(BaseModel):
    mood: str | None = None  # a mood id from /mood/options
    text: str | None = Field(default=None, max_length=200)  # or say it: "feeling lit", "something for the gym"
    source: str = "auto"  # auto (YouTube station, library if offline) | stream | library
    genre: str | None = Field(default=None, max_length=60)  # optional: "party, but amapiano"


class QueuePushBody(BaseModel):
    track_id: int
    position: str = "end"  # next | end


class ProactiveBody(BaseModel):
    current_id: int | None = None
    previous_id: int | None = None
    speak: bool = True


class ChoicesBody(BaseModel):
    current_id: int | None = None
    history: list[int] = Field(default_factory=list)
    exclude: list[int] = Field(default_factory=list)


class BoothEventBody(BaseModel):
    kind: str  # mix_landed | reload | hype_tap | genre_bridge | album_complete | skip
    score: float | None = None
    style: str | None = None
    detail: str | None = None


# ---------------------------------------------------------------- app factory

def create_app(settings: Settings = default_settings, jev_client: Any = None) -> FastAPI:
    db = Database(settings.db_path)
    state = SetState()

    def log_decision(d: dict[str, Any]) -> dict[str, Any]:
        saved = db.log_decision(d)
        bus.publish({"type": "decision", "decision": saved})
        return saved

    brain = JevBrain(settings.typesafe_api_key, settings.typesafe_model, settings.jev_threshold, log_decision, client=jev_client)
    voice = DJVoice(settings.groq_api_key, settings.groq_model, settings.voice_dir,
                    settings.groq_tts_model, settings.groq_tts_voice,
                    db.get_setting("listener_name") or settings.listener_name)
    mc_chat = MCChat(settings.groq_api_key, settings.groq_model)
    proactive = ProactiveEngine()
    album_session: dict[str, Any] = {
        "active": False, "title": None, "artist": None, "mode": "purist", "crossfade_s": 0.0,
        "track_ids": [], "pending": [], "index": 0, "artwork": None, "year": None,
    }
    scan_lock = threading.Lock()
    closing = threading.Event()  # set on shutdown: background workers stop quietly
    rng = random.Random()
    crate_profile: dict[str, Any] = {"data": None}
    base_data_dir = settings.voice_dir.parent if str(settings.db_path) == ":memory:" else settings.db_path.parent
    transcode_dir = base_data_dir / "transcode"

    def serve_flac(copy: Path, created: bool) -> FileResponse:
        flac_cache.touch(copy)
        if created:
            tidy_storage()
        return FileResponse(copy, media_type="audio/flac")

    def tidy_storage(wait: bool = False) -> None:
        """Keep everything the DJ saved under one limit. Runs beside the music, never in its way."""
        def run() -> None:
            try:
                in_use = set(db.recent_track_ids(state.set_id, 12)) | set(album_session["track_ids"])
                if order["active"]:
                    played = set(order_played())
                    in_use |= set([i for i in order["ids"] if i not in played][:12])
                storage.enforce(base_data_dir, settings.storage_gb, settings.transcode_cache_gb,
                                db.list_tracks(), db.last_played(), in_use, db.hide_track)
            except Exception as exc:
                if not closing.is_set():
                    log.warning("storage tidy-up skipped: %s", exc)

        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="storage").start()

    def refresh_crate_profile(log_it: bool = False) -> dict[str, Any]:
        try:
            prof = db.train_crate_profile()
            crate_profile["data"] = prof
            if log_it and prof.get("total_tracks", 0) > 0:
                log_decision({
                    "set_id": state.set_id, "kind": "training", "source": "jev" if brain.online else "rules",
                    "question": "train DJ on local + YouTube/Audius crate",
                    "answer": f"Trained on {prof['total_tracks']} tracks ({prof['smooth_pair_pct']}% smooth pairs)",
                    "confidence": round(min(0.99, 0.72 + 0.01 * min(prof["total_tracks"], 25)), 2),
                    "reason": prof["summary"],
                })
            return prof
        except Exception as exc:
            log.warning("crate training error: %s", exc)
            return crate_profile.get("data") or {}

    def start_scan(force: bool = False, reason: str = "manual") -> bool:
        """Run a scan in the background. False if one is already running."""
        if not scan_lock.acquire(blocking=False):
            return False

        def run() -> None:
            try:
                bus.publish({"type": "scan_reason", "reason": reason})
                scan_library(db, settings.music_dir, progress=bus.publish, force=force)
                refresh_crate_profile(log_it=True)
            except Exception as exc:
                if closing.is_set():
                    return  # the app shut down mid-scan: nothing to report
                log.exception("scan failed")
                bus.publish({"type": "scan_finished", "error": str(exc)})
            finally:
                scan_lock.release()

        threading.Thread(target=run, daemon=True, name="scan").start()
        return True

    def on_folder_change(old: dict, new: dict) -> bool:
        added = [p for p in new if p not in old]
        removed = [p for p in old if p not in new]
        changed = [p for p in new if p in old and new[p] != old[p]]
        if old or added:  # the first pass after startup is silent unless files are new to the database
            known = db.cached_mtimes()
            added = [p for p in added if p not in known]
            if not (added or removed or changed or any(p not in known for p in new)):
                return True
        bus.publish({"type": "library_change", "added": [Path(p).name for p in added][:20],
                     "removed": len(removed), "changed": len(changed)})
        return start_scan(False, "auto")

    watcher = LibraryWatcher(settings.music_dir, on_folder_change, settings.watch_interval) if settings.watch_interval > 0 else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        bus.bind(asyncio.get_running_loop())
        state.set_id = db.latest_set()
        # Upgrade any existing tracks in SQLite that have missing/generic genres ('youtube', 'tiktok', '')
        try:
            from app.analysis.analyser import infer_genre

            genre_updates: list[tuple[int, str]] = []
            for t in db.get_tracks_full():
                g = (t.get("genre") or "").strip().lower()
                if not g or g in ("youtube", "tiktok", "music", "entertainment", "people & blogs", "other", "unknown"):
                    vb = t.get("vocal_bars") or []
                    v_mean = sum(vb) / len(vb) if vb else 0.35
                    new_g = infer_genre(
                        bpm=float(t.get("bpm") or 120.0),
                        energy=float(t.get("energy") or 0.5),
                        perc_ratio=0.35,
                        vocal_mean=float(v_mean),
                        low_ratio=0.35 if 109 <= (t.get("bpm") or 0) <= 116.5 else 0.25,
                        title=str(t.get("title") or ""),
                        artist=str(t.get("artist") or ""),
                    )
                    genre_updates.append((t["id"], new_g))
            if genre_updates:
                db.update_genres(genre_updates)
            crate_profile["data"] = db.train_crate_profile()
        except Exception as exc:
            log.warning("genre backfill / crate training skipped: %s", exc)
        if watcher:
            watcher.start()
        tidy_storage()
        if "PYTEST_CURRENT_TEST" not in os.environ:
            def warm_up() -> None:
                try:
                    from app.analysis.analyser import warm

                    if not closing.wait(3):  # after the page has loaded
                        warm()
                except Exception as exc:
                    log.warning("analysis warm-up skipped: %s", exc)

            threading.Thread(target=warm_up, daemon=True, name="warm-up").start()
        yield
        closing.set()
        if watcher:
            watcher.stop()
        radio["active"] = False
        brain.close()
        db.close()  # waits for any query in flight, then refuses new ones

    app = FastAPI(title="NQ DJ", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def _bad_request(_req: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo the rejected input back: a NaN or a huge payload would break or bloat the reply.
        detail = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})
    dev_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=dev_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Added last so it runs first: cross-site writes, DNS rebinding and foreign WebSockets never reach a route.
    app.add_middleware(LocalOnlyGuard, allowed_origins=dev_origins)
    app.state.db = db
    app.state.set = state

    def ensure_set() -> int:
        if state.set_id is None:
            state.set_id = db.new_set(state.vibe)
        return state.set_id

    def get_or_404(track_id: int) -> dict[str, Any]:
        t = db.get_track(track_id)
        if not t or t.get("error"):
            raise HTTPException(404, f"track {track_id} not found")
        return t

    def album_status() -> dict[str, Any]:
        return {
            "active": bool(album_session["active"]),
            "title": album_session["title"],
            "artist": album_session["artist"],
            "mode": album_session["mode"],
            "crossfade_s": album_session["crossfade_s"],
            "track_ids": list(album_session["track_ids"]),
            "pending_count": len(album_session["pending"]),
            "index": album_session["index"],
            "track_count": len(album_session["track_ids"]) + len(album_session["pending"]),
            "artwork": album_session["artwork"],
            "year": album_session["year"],
        }

    MILESTONE_LABELS = {
        "streak_3": "3-Mix Flow Streak",
        "streak_5": "5-Mix Untouchable Run",
        "streak_10": "10-Mix God Mode",
        "first_reload": "Pull It Up! First Reload",
        "bridge_master": "3 Cross-Genre Bridges",
        "album_purist": "Front-to-Back Album Listener",
        "crowd_peak": "100% Room Hype",
    }

    def momentum_status() -> dict[str, Any]:
        stats = db.get_booth_stats()
        return {
            "hype": state.hype,
            "streak": state.streak,
            "rank": db.booth_rank(stats),
            "last_grade": state.last_grade,
            "stats": stats,
        }

    def record_booth_event(kind: str, score: float | None = None, style: str | None = None, detail: str | None = None) -> dict[str, Any]:
        newly: list[dict[str, str]] = []
        if kind == "mix_landed":
            sc = float(score if score is not None else 8.2)
            label = "SEAMLESS" if sc >= 9.0 else "FIRE BLEND" if sc >= 8.0 else "CLEAN MIX" if sc >= 6.8 else "RAW CUT"
            state.last_grade = {"label": label, "score": round(sc, 1), "style": style or "mix", "detail": detail or ""}
            if sc >= 7.2:
                state.streak += 1
                state.hype = min(100, state.hype + 9)
            else:
                state.streak = 0
                state.hype = max(15, state.hype - 4)
        elif kind == "reload":
            state.hype = min(100, state.hype + 12)
        elif kind == "hype_tap":
            state.hype = min(100, state.hype + 8)
        elif kind == "genre_bridge":
            state.hype = min(100, state.hype + 10)
        elif kind == "album_complete":
            state.hype = min(100, state.hype + 15)
        elif kind == "skip":
            state.streak = 0
            state.hype = max(15, state.hype - 12)

        def _patch(s: dict[str, Any]) -> None:
            if kind == "mix_landed" and (score or 8.2) >= 7.2:
                s["total_seamless"] = int(s.get("total_seamless", 0)) + 1
                s["best_streak"] = max(int(s.get("best_streak", 0)), state.streak)
            elif kind == "reload":
                s["total_reloads"] = int(s.get("total_reloads", 0)) + 1
            elif kind == "hype_tap":
                s["total_hypes"] = int(s.get("total_hypes", 0)) + 1
            elif kind == "genre_bridge":
                s["total_bridges"] = int(s.get("total_bridges", 0)) + 1
            elif kind == "album_complete":
                s["total_albums"] = int(s.get("total_albums", 0)) + 1

            unlocked = list(s.get("unlocked") or [])
            checks = [
                ("streak_3", state.streak >= 3),
                ("streak_5", state.streak >= 5),
                ("streak_10", state.streak >= 10),
                ("first_reload", int(s.get("total_reloads", 0)) >= 1),
                ("bridge_master", int(s.get("total_bridges", 0)) >= 3),
                ("album_purist", int(s.get("total_albums", 0)) >= 1),
                ("crowd_peak", state.hype >= 100),
            ]
            for mid, cond in checks:
                if cond and mid not in unlocked:
                    unlocked.append(mid)
                    newly.append({"id": mid, "label": MILESTONE_LABELS[mid]})
            s["unlocked"] = unlocked

        stats = db.update_booth_stats(_patch)
        res = {"hype": state.hype, "streak": state.streak, "rank": db.booth_rank(stats),
               "last_grade": state.last_grade, "stats": stats, "newly_unlocked": newly}
        bus.publish({"type": "momentum", **res})
        return res

    def start_local_album(track_ids: list[int], title: str | None = None, artist: str | None = None,
                          mode: str = "purist", crossfade_s: float = 0.0, start_index: int = 0) -> dict[str, Any]:
        valid = [t for tid in track_ids if (t := db.get_track(tid, full=False)) and not t.get("error")]
        if not valid:
            raise HTTPException(404, "no valid tracks for album")
        radio["active"] = False
        order["active"] = False
        bus.publish(radio_status())
        bus.publish(order_status())
        album_session.update({
            "active": True,
            "title": title or valid[0].get("album") or "Album",
            "artist": artist or valid[0].get("artist") or "Artist",
            "mode": mode if mode in ("purist", "party") else "purist",
            "crossfade_s": float(crossfade_s),
            "track_ids": [t["id"] for t in valid],
            "pending": [],
            "index": min(max(0, start_index), len(valid) - 1),
            "artwork": next((t.get("artwork") for t in valid if t.get("artwork")), None),
            "year": next((t.get("year") for t in valid if t.get("year")), None),
        })
        st = album_status()
        bus.publish({"type": "album", **st})
        return st

    def start_online_album_item(item: dict[str, Any], album_title: str, idx: int) -> int | None:
        existing = db.source_ids("youtube").get(item["id"])
        if existing:
            return existing
        stream_dir = base_data_dir / "streams"
        path, meta = ytstream.fetch(item["id"], stream_dir, item.get("permalink"), meta_hint=item)
        import app.analysis.analyser as analyser
        analysis = analyser.analyse_file(path).to_dict()
        analysis.update({
            "title": item.get("title") or analysis["title"],
            "artist": item.get("artist") or analysis["artist"],
            "album": album_title,
            "track_number": idx,
            "source": "youtube",
            "source_id": item["id"],
            "permalink": meta.get("permalink") or item.get("permalink"),
            "artwork": meta.get("artwork") or item.get("artwork"),
        })
        return db.upsert_track(analysis, path.stat().st_mtime)

    def album_fill_worker() -> None:
        from concurrent.futures import ThreadPoolExecutor

        def _pull_one(item: dict[str, Any]) -> int | None:
            if not album_session["active"] or closing.is_set():
                return None
            return start_online_album_item(item, album_session["title"] or "Album", int(item.get("track_number") or 1))

        with ThreadPoolExecutor(max_workers=2) as pool_exec:
            while album_session["active"] and album_session["pending"] and not closing.is_set():
                batch = [album_session["pending"].pop(0) for _ in range(min(2, len(album_session["pending"])))]
                futures = [(item, pool_exec.submit(_pull_one, item)) for item in batch]
                for item, fut in futures:
                    if not album_session["active"] or closing.is_set():
                        break
                    try:
                        tid = fut.result()
                        if tid and tid not in album_session["track_ids"]:
                            album_session["track_ids"].append(tid)
                            bus.publish({"type": "album", **album_status()})
                            bus.publish({"type": "scan_finished", "analysed": 1, "failed": 0, "quiet": True})
                    except Exception as exc:
                        log.warning("album fill failed for %s: %s", item.get("id"), exc)

    def session_presets() -> list[dict[str, Any]]:
        hour = time.localtime().tm_hour
        day = time.strftime("%A")
        part = "Morning" if hour < 12 else "Afternoon" if hour < 17 else "Evening" if hour < 21 else "Late Night"
        dna = db.taste_dna()
        top_g = dna["top_genres"][0]["genre"] if dna["top_genres"] else None
        tracks = db.list_tracks()
        presets = [
            {
                "id": "daylist",
                "title": f"{day} {part} Flow",
                "subtitle": f"{'Tailored around ' + top_g if top_g else 'Open-format groove'} · balanced energy",
                "vibe": "warm-up" if hour < 12 else "cool-down" if hour >= 22 else "build",
                "tuner": "balanced",
                "steer_genre": top_g,
                "steer_mood": None,
                "track_count": len(tracks),
            },
            {
                "id": "deep_cuts",
                "title": "Deep Cut Crate Dig",
                "subtitle": "Unplayed & low-play gems from your crate",
                "vibe": "build",
                "tuner": "deep_cuts",
                "steer_genre": None,
                "steer_mood": "dark",
                "track_count": len(tracks),
            },
            {
                "id": "heavy_rotation",
                "title": "Heavy Rotation",
                "subtitle": "Your hearted tracks and most-played favorites",
                "vibe": "auto",
                "tuner": "familiar",
                "steer_genre": None,
                "steer_mood": None,
                "track_count": len(tracks),
            },
            {
                "id": "discovery",
                "title": "Fresh Discovery",
                "subtitle": "Zero-play cuts & new genre corners",
                "vibe": "build",
                "tuner": "discovery",
                "steer_genre": None,
                "steer_mood": "bright",
                "track_count": len(tracks),
            },
            {
                "id": "peak_energy",
                "title": "Peak Hour Club",
                "subtitle": "High-energy rollercoaster with smart breathers",
                "vibe": "peak",
                "tuner": "balanced",
                "steer_genre": None,
                "steer_mood": None,
                "track_count": len(tracks),
            },
        ]
        return presets

    # ------------------------------------------------------------ status

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "app": "NQ DJ",
            "listener": voice.listener,
            "needs_name": not voice.listener,
            "jev_online": brain.online,
            "voice": voice.status,
            "music_dir": str(settings.music_dir),
            "music_dir_exists": settings.music_dir.exists(),
            "tracks": len(db.list_tracks()),
            "audius_cache_mb": round(audius.cache_size(base_data_dir / "audius") / 1e6, 1),
            "set_id": state.set_id,
            "phase": state.phase,
            "vibe": state.vibe,
            "mix_style": state.mix_style,
            "flair": state.flair,
            "tuner": state.tuner,
            "persona": state.persona,
            "album": album_status(),
            "momentum": momentum_status(),
            "threshold": settings.jev_threshold,
        }

    @app.get("/storage")
    def storage_status() -> dict[str, Any]:
        """What the DJ has saved on this PC, and its limit. Your own music folder is not counted."""
        used = storage.usage(base_data_dir)
        return {"limit_gb": settings.storage_gb, "used_gb": round(sum(used.values()) / storage.GB, 2),
                "mb": {k: round(v / 1e6) for k, v in used.items()}}

    # ------------------------------------------------------------ library

    @app.post("/library/scan")
    async def library_scan(body: ScanBody | None = None) -> dict[str, Any]:
        if not start_scan(bool(body and body.force), "manual"):
            raise HTTPException(409, "scan already running")
        if watcher:
            watcher.mark_handled(snapshot(settings.music_dir))
        return {"started": True, "music_dir": str(settings.music_dir), "files": len(find_audio(settings.music_dir))}

    @app.post("/library/upload")
    async def library_upload(files: list[UploadFile] = File(...)) -> dict[str, Any]:
        """Save dropped/picked files into MUSIC_DIR, then analyse them."""
        settings.music_dir.mkdir(parents=True, exist_ok=True)
        saved, rejected = [], []
        for f in files:
            name = _safe_name(f.filename or "track")
            if Path(name).suffix.lower() not in AUDIO_EXTENSIONS:
                rejected.append({"file": f.filename, "reason": "not an audio file type"})
                continue
            dst = _unique(settings.music_dir / name)
            tmp = dst.with_name(dst.name + ".part")
            with tmp.open("wb") as out:
                while chunk := await f.read(1 << 20):
                    out.write(chunk)
            try:
                check_audio(tmp)
            except NotAudioError as exc:
                tmp.unlink(missing_ok=True)
                rejected.append({"file": f.filename, "reason": str(exc)})
                continue
            tmp.replace(dst)
            saved.append(dst.name)
        if saved:
            start_scan(False, "upload")
            if watcher:
                watcher.mark_handled(snapshot(settings.music_dir))
        return {"saved": saved, "rejected": rejected, "music_dir": str(settings.music_dir)}

    @app.post("/library/open-folder")
    def library_open_folder() -> dict[str, Any]:
        """Open MUSIC_DIR in Explorer/Finder (the app runs locally)."""
        settings.music_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(settings.music_dir)  # noqa: S606 - local desktop app
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(settings.music_dir)])
        return {"opened": str(settings.music_dir)}

    # ------------------------------------------------------------ online source: Audius

    audius_dir = base_data_dir / "audius"
    audius_busy: set[str] = set()

    def _mark_added(items: list[dict]) -> list[dict]:
        """Flag tracks already in the library and use NQ DJ's own analysis (energy, BPM, key) for them."""
        have = db.source_ids("audius")
        out = []
        for t in items:
            row = {**t, "added": t["id"] in have, "track_id": have.get(t["id"]), "adding": t["id"] in audius_busy,
                   "energy": None}
            if row["track_id"]:
                mine = db.get_track(row["track_id"], full=False) or {}
                row.update(energy=mine.get("energy"), bpm=mine.get("bpm") or t.get("bpm"),
                           camelot=mine.get("camelot") or t.get("camelot"))
            out.append(row)
        return out

    @app.get("/sources/audius/search")
    async def audius_search(q: str = Query(min_length=1, max_length=100), limit: int = 30, min_seconds: int = 90):
        try:
            try:
                db.record_search("audius", "track", q, weight=1.0)
            except Exception:
                pass
            return _mark_added(await asyncio.to_thread(audius.search, q, limit, min_seconds))
        except Exception as exc:
            raise HTTPException(502, f"Audius search failed: {exc}") from exc

    @app.get("/sources/audius/trending")
    async def audius_trending(genre: str | None = None, time: str = "week", limit: int = 30):
        try:
            return _mark_added(await asyncio.to_thread(audius.trending, genre, time, limit))
        except Exception as exc:
            raise HTTPException(502, f"Audius trending failed: {exc}") from exc

    @app.post("/sources/audius/add")
    def audius_add(body: SourceAddBody) -> dict[str, Any]:
        """Fetch an Audius track into the app cache, analyse it, add it to the library (background)."""
        try:
            tid = audius.safe_id(body.id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if tid in db.source_ids("audius"):
            return {"queued": False, "already": True}
        if tid in audius_busy:
            return {"queued": False, "busy": True}
        audius_busy.add(tid)
        threading.Thread(target=add_audius, args=(tid,), daemon=True, name=f"audius-{tid}").start()
        return {"queued": True}

    def add_audius(tid: str) -> int | None:
        """Stream, analyse and register one Audius track (blocking). Returns the library id."""
        audius_busy.add(tid)
        emit = lambda stage, **kw: bus.publish({"type": "source_progress", "source": "audius", "id": tid, "stage": stage, **kw})
        try:
            meta = audius.track(tid)
            emit("downloading", title=meta["title"])
            path = audius.fetch(tid, audius_dir)
            emit("analysing", title=meta["title"])
            import app.analysis.analyser as analyser

            try:
                a = analyser.analyse_file(path).to_dict()
            finally:
                path.unlink(missing_ok=True)  # streaming only: keep the analysis, not the audio
            # Audius metadata is cleaner than file tags: credit the uploader.
            a.update(title=meta["title"], artist=meta["artist"], genre=meta["genre"] or a["genre"])
            a.update(source="audius", source_id=tid, permalink=meta["permalink"], artwork=meta["artwork"])
            a["path"] = f"audius:{tid}"  # no file on disk
            track_id = db.upsert_track(a, 0.0)
            try:
                db.record_search("audius", "pull", f"{a.get('artist') or ''} {a.get('title') or ''}", artist=a.get("artist"), genre=a.get("genre"), weight=2.0)
            except Exception:
                pass
            refresh_crate_profile(log_it=False)
            emit("done", title=meta["title"], track_id=track_id)
            bus.publish({"type": "scan_finished", "analysed": 1, "failed": 0, "quiet": True})
            if radio["active"]:
                bus.publish(radio_status())
            return track_id
        except Exception as exc:
            log.warning("Audius add %s failed: %s", tid, exc)
            emit("error", error=str(exc)[:200])
            return None
        finally:
            audius_busy.discard(tid)

    # ------------------------------------------------------------ online source: YouTube Music / TikTok

    stream_dir = base_data_dir / "streams"
    stream_busy: set[str] = set()
    stream_urls: dict[str, str] = {}
    stream_meta: dict[str, dict[str, Any]] = {}

    def _mark_stream_added(items: list[dict]) -> list[dict]:
        have = {**db.source_ids("youtube"), **db.source_ids("tiktok")}
        out = []
        for t in items:
            if t.get("permalink"):
                stream_urls[t["id"]] = t["permalink"]
            stream_meta[t["id"]] = t
            row = {**t, "added": t["id"] in have, "track_id": have.get(t["id"]), "adding": t["id"] in stream_busy,
                   "energy": None}
            if row["track_id"]:
                mine = db.get_track(row["track_id"], full=False) or {}
                row.update(energy=mine.get("energy"), bpm=mine.get("bpm") or t.get("bpm"),
                           camelot=mine.get("camelot") or t.get("camelot"))
            out.append(row)
        return out

    def _search_stream(q: str, limit: int, min_seconds: int, prof: dict[str, Any] | None) -> list[dict[str, Any]]:
        try:
            return ytstream.search(q, limit, min_seconds, taste=prof)
        except TypeError:
            return ytstream.search(q, limit, min_seconds)

    @app.get("/sources/stream/search")
    async def stream_search(q: str = Query(min_length=1, max_length=250), limit: int = 20, min_seconds: int = 30):
        try:
            try:
                db.record_search("youtube", "track", q, weight=1.0)
            except Exception:
                pass
            prof = db.taste_profile()
            return _mark_stream_added(await asyncio.to_thread(_search_stream, q, limit, min_seconds, prof))
        except Exception as exc:
            raise HTTPException(502, f"Stream search failed: {exc}") from exc

    @app.get("/sources/playlists/search")
    async def search_online_playlists(q: str = Query(..., min_length=1, max_length=200), limit: int = Query(12, ge=1, le=20)) -> list[dict[str, Any]]:
        try:
            try:
                db.record_search("youtube", "playlist", q, weight=1.2)
            except Exception:
                pass
            prof = db.taste_profile()
            return await asyncio.to_thread(ytstream.search_playlists, q, limit, prof)
        except Exception as exc:
            log.warning("online playlist search failed: %s", exc)
            return []

    @app.get("/sources/stream/collection")
    async def resolve_stream_collection(url: str = Query(..., min_length=1, max_length=500)) -> dict[str, Any]:
        try:
            col = await asyncio.to_thread(ytstream.resolve_album, url)
        except Exception as exc:
            raise HTTPException(502, f"Could not resolve album/playlist: {exc}") from exc
        col["tracks"] = _mark_stream_added(col.get("tracks") or [])
        return col

    @app.post("/sources/stream/add")
    async def stream_add(body: SourceAddBody) -> dict[str, Any]:
        """Download and analyse a YouTube, YouTube Music, or TikTok track into the stream library."""
        url = (body.url or "").strip() or None
        tid = (body.id or "").strip()
        if not tid and url:
            try:
                info = await asyncio.to_thread(ytstream.resolve_url, url)
                tid = info["id"]
                stream_urls[tid] = info.get("permalink") or url
            except Exception as exc:
                raise HTTPException(400, f"Could not resolve URL: {exc}") from exc
        try:
            tid = ytstream.safe_id(tid)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if url:
            stream_urls[tid] = url
        have = {**db.source_ids("youtube"), **db.source_ids("tiktok")}
        if tid in have:
            return {"queued": False, "already": True, "id": tid, "track_id": have[tid]}
        if tid in stream_busy:
            return {"queued": False, "busy": True, "id": tid}
        stream_busy.add(tid)
        threading.Thread(target=add_stream, args=(tid, stream_urls.get(tid)), daemon=True, name=f"stream-{tid}").start()
        return {"queued": True, "id": tid}

    launching = threading.Event()  # set while the first song of a new station is being fetched
    analysing = threading.Lock()

    def add_stream(tid: str, url: str | None = None, first: bool = False) -> int | None:
        """Download, analyse and register one YouTube/TikTok track (blocking). Returns the library id.
        `first`: someone is waiting for this one, so it does not queue behind background songs."""
        stream_busy.add(tid)
        plat = "tiktok" if tid.startswith("tiktok_") else "youtube"
        emit = lambda stage, **kw: bus.publish({"type": "source_progress", "source": plat, "id": tid, "stage": stage, **kw})
        try:
            hint = stream_meta.get(tid) or {}
            emit("downloading", title=hint.get("title") or tid)
            try:
                path, meta = ytstream.fetch(tid, stream_dir, url or stream_urls.get(tid), meta_hint=hint or None)
            except TypeError:
                path, meta = ytstream.fetch(tid, stream_dir, url or stream_urls.get(tid))
            emit("analysing", title=meta["title"])
            import app.analysis.analyser as analyser

            if first:
                a = analyser.analyse_file(path).to_dict()
            else:
                # One background song at a time, and none while a listener waits: three at once only slowed
                # each other down (and held three decoded songs in memory).
                with analysing:
                    waited = time.time()
                    while launching.is_set() and time.time() - waited < 90:
                        time.sleep(0.25)
                    a = analyser.analyse_file(path).to_dict()
            meta_genre = (meta.get("genre") or "").strip().lower()
            if meta_genre in ("youtube", "tiktok", "music", "entertainment", "people & blogs", ""):
                meta_genre = ""
            a.update(title=meta["title"] or a["title"], artist=meta["artist"] or a["artist"],
                     genre=meta_genre or a["genre"] or plat)
            a.update(source=plat, source_id=tid, permalink=meta.get("permalink"), artwork=meta.get("artwork"))
            a["path"] = str(path.resolve())
            track_id = db.upsert_track(a, path.stat().st_mtime)
            try:
                db.record_search(plat, "pull", f"{a.get('artist') or ''} {a.get('title') or ''}", artist=a.get("artist"), genre=a.get("genre"), weight=2.0)
            except Exception:
                pass
            refresh_crate_profile(log_it=False)
            emit("done", title=meta["title"], track_id=track_id)
            bus.publish({"type": "scan_finished", "analysed": 1, "failed": 0, "quiet": True})
            tidy_storage()
            if radio["active"]:
                bus.publish(radio_status())
            return track_id
        except Exception as exc:
            log.warning("Stream add %s failed: %s", tid, exc)
            emit("error", error=str(exc)[:200])
            return None
        finally:
            stream_busy.discard(tid)

    # ------------------------------------------------------------ SMART ORDER

    order: dict[str, Any] = {"active": False, "shape": "auto", "resolved_shape": "journey", "ids": [],
                             "scope": "library", "since": 0, "total": 0, "smooth_pct": None,
                             "harmonic_pct": None, "duration_s": 0, "fallback_crate": False}
    order_lock = threading.RLock()

    def _library_pool(library: list[dict[str, Any]], current: dict[str, Any] | None) -> list[dict[str, Any]]:
        local_only = [t for t in library if not t.get("source")]
        if not local_only or (current and current.get("source")):
            return list(library)
        return local_only

    def order_pool(current: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], str]:
        library = db.list_tracks()
        if radio["active"]:
            pool = radio_pool()
            scope = "stream" if radio.get("source") == "stream" else "audius"
            return [t for t in library if t["id"] in pool], scope
        return _library_pool(library, current), "library"

    def order_played(extra_ids: list[int] | None = None) -> list[int]:
        """Tracks played in the active set (since order['since']) plus any client history."""
        db_ids = ([h["track_id"] for h in db.history(state.set_id) if h["id"] > order["since"]]
                  if state.set_id is not None else [])
        return list(dict.fromkeys(db_ids + list(extra_ids or [])))

    def order_start_mark(current_id: int | None) -> int:
        """History id the plan counts plays after. The live track counts as played: it is on already."""
        h = db.history(state.set_id) if state.set_id is not None else []
        if not h:
            return 0
        if current_id is not None and h[-1]["track_id"] == current_id:
            return h[-1]["id"] - 1
        return h[-1]["id"]

    def order_rebuild(
        current: dict[str, Any] | None,
        pin_next_id: int | None = None,
        extra_played: list[int] | None = None,
    ) -> dict[str, Any]:
        """Arrange everything not yet played into the best set, continuing from the current track."""
        with order_lock:
            played = order_played(extra_played)
            if current is None and played:
                current = db.get_track(played[-1])
            pool, scope = order_pool(current)
            cur_id = current["id"] if current else None
            head = [i for i in dict.fromkeys(played) if i != cur_id] + ([cur_id] if cur_id else [])
            head_set = set(head)
            all_tracks = db.list_tracks()
            by_id = {t["id"]: t for t in all_tracks}
            played_tracks = [by_id[tid] for tid in head if tid in by_id]
            if current is not None and cur_id not in by_id:
                played_tracks.append(current)
            remaining = rules.dedupe_tracks(
                [t for t in pool if t["id"] not in head_set and t.get("bpm")
                 and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS],
                played_tracks,
            )
            fallback_crate = False
            if not remaining and scope in ("audius", "stream"):
                # Radio station finished its analysed tracks: continue with unplayed crate tracks first.
                crate_pool = _library_pool(all_tracks, current)
                crate_rem = rules.dedupe_tracks(
                    [t for t in crate_pool if t["id"] not in head_set and t.get("bpm")
                     and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS],
                    played_tracks,
                )
                if not crate_rem:
                    crate_rem = rules.dedupe_tracks(
                        [t for t in all_tracks if t["id"] not in head_set and t.get("bpm")
                         and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS],
                        played_tracks,
                    )
                if crate_rem:
                    remaining = crate_rem
                    fallback_crate = True
            total = len(head) + len(remaining)
            if scope in ("audius", "stream") and not fallback_crate:
                total = max(total, len(radio["ids"]))
            eff_shape = smart.resolve_shape(order["shape"], remaining, start=current, vibe=state.vibe,
                                            offset=len(head), total=total)
            pinned = next((t for t in remaining if t["id"] == pin_next_id), None) if pin_next_id is not None else None
            if pinned is not None:
                rest = [t for t in remaining if t["id"] != pin_next_id]
                planned = [pinned] + smart.smart_order(rest, eff_shape, pinned, offset=len(head) + 1,
                                                       total=total, taste=db.taste(), vibe=state.vibe)
            else:
                planned = smart.smart_order(remaining, eff_shape, current, offset=len(head), total=total,
                                            taste=db.taste(), vibe=state.vibe)
            info = smart.describe(planned, current, shape=eff_shape, offset=len(head), total=total)
            order.update(ids=head + [t["id"] for t in planned], resolved_shape=eff_shape, scope=scope, total=total,
                         smooth_pct=info["smooth_pct"], harmonic_pct=info["harmonic_pct"],
                         duration_s=info["duration_s"], fallback_crate=fallback_crate)
        status = order_status()
        bus.publish(status)
        return status

    def order_status() -> dict[str, Any]:
        tracks = {t["id"]: t for t in db.list_tracks()}
        played = set(order_played())
        eff_shape = order.get("resolved_shape") or "journey"
        present = [tracks[i] for i in order["ids"] if i in tracks]
        step_map = {
            s["id"]: s
            for s in smart.describe(present, None, shape=eff_shape, offset=0,
                                    total=max(order["total"], len(present)))["steps"]
        }
        items = []
        for pos, i in enumerate(order["ids"]):
            t = tracks.get(i)
            if not t:
                continue
            s = step_map.get(i, {})
            items.append({
                "id": i, "pos": pos + 1, "energy": round(t.get("energy") or 0.5, 3),
                "target_energy": s.get("target_energy", 0.5), "phase": s.get("phase", "build"),
                "played": i in played, "smooth": s.get("smooth"),
                "key_dist": s.get("key_dist"), "bpm_delta": s.get("bpm_delta"),
            })
        return {
            "type": "order", "active": order["active"], "shape": order["shape"],
            "resolved_shape": order["resolved_shape"], "scope": order["scope"],
            "total": order["total"], "smooth_pct": order["smooth_pct"],
            "harmonic_pct": order["harmonic_pct"], "duration_s": order["duration_s"],
            "items": items if order["active"] else [],
        }

    def order_stale(pool: list[dict[str, Any]], scope: str, extra_played: list[int] | None = None) -> bool:
        if scope != order["scope"]:
            return True
        known = set(order["ids"])
        played_ids = set(order_played(extra_played)) | known
        all_tracks = db.list_tracks()
        by_id = {t["id"]: t for t in all_tracks}
        seen_tracks = [by_id[tid] for tid in played_ids if tid in by_id]
        unseen = rules.dedupe_tracks(
            [t for t in pool if t["id"] not in known and t.get("bpm")
             and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS],
            seen_tracks,
        )
        return bool(unseen)

    def order_pick(
        current: dict[str, Any] | None,
        exclude: list[int],
        history_ids: list[int] | None = None,
    ) -> dict[str, Any] | None:
        """Next track from the SMART ORDER (None = fall back to the normal brain)."""
        pool, scope = order_pool(current)
        cur_id = current["id"] if current else None
        all_tracks = db.list_tracks()
        by_id = {t["id"]: t for t in all_tracks}

        def active_pool_ids() -> set[int]:
            if order.get("fallback_crate") and scope in ("audius", "stream"):
                return {t["id"] for t in all_tracks if t.get("bpm") and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS}
            return {t["id"] for t in pool}

        def upcoming(extra: list[int] | None) -> list[int]:
            played = set(order_played(extra))
            if cur_id is not None:
                played.add(cur_id)
            blocked = played | set(exclude)
            blocked_tracks = ([current] if current else []) + [by_id[i] for i in blocked if i in by_id]
            pid_set = active_pool_ids()
            out: list[int] = []
            for i in order["ids"]:
                if i in blocked or i not in pid_set:
                    continue
                t = by_id.get(i)
                if t is None or any(rules.same_song(t, bt) for bt in blocked_tracks):
                    continue
                out.append(i)
            return out

        up = upcoming(history_ids)
        # Rebuild when the pool changed or the live track is not where the plan expected it
        # (a manual pick): the rest of the set is re-arranged to flow from what is playing.
        expected_prev = None
        if up:
            k = order["ids"].index(up[0])
            expected_prev = order["ids"][k - 1] if k > 0 else None
        if order_stale(pool, scope, history_ids) or not up or (cur_id is not None and expected_prev != cur_id):
            order_rebuild(current, extra_played=history_ids)
            up = upcoming(history_ids)
            if not up and order["ids"]:
                # Entire library crate has been played in this set: only then start a fresh lap.
                order["since"] = order_start_mark(cur_id)
                order_rebuild(current)
                up = upcoming(None)
        if not up:
            return None
        nxt = by_id.get(up[0]) or next(t for t in pool if t["id"] == up[0])
        pos = order["ids"].index(nxt["id"])
        total = max(order["total"], len(order["ids"]))
        eff_shape = order.get("resolved_shape") or (order["shape"] if order["shape"] != "auto" else "journey")
        phase = smart.phase_at(eff_shape, pos / max(total - 1, 1))
        if phase != state.phase:
            state.phase = phase
            bus.publish({"type": "phase", "phase": phase, "vibe": state.vibe, "source": "order"})
        smooth = rules.transition_smoothness(current, nxt) if current else None
        feel = "opener" if smooth is None else {0: "rough", 1: "okay", 2: "smooth", 3: "seamless"}[smooth]
        shown = f"auto->{eff_shape}" if order["shape"] == "auto" else order["shape"]
        reason = f"smart order {pos + 1}/{total} ({shown}, {feel}): {rules.reason_line(current, nxt)}"
        d = log_decision({"set_id": state.set_id, "kind": "next_track", "source": "order",
                          "question": "next track in the SMART ORDER",
                          "answer": f"{nxt.get('artist')} - {nxt.get('title')}", "reason": reason})
        bus.publish(order_status())
        return {
            "track": {k: v for k, v in nxt.items() if k not in ("energy_bars", "vocal_bars", "downbeats")},
            "source": "order", "confidence": None, "reason": reason, "fallback": None,
            "decision_ids": [d["id"]], "phase": state.phase, "candidates": len(up),
        }

    @app.get("/set/order")
    def set_order_get() -> dict[str, Any]:
        if order["active"]:
            pool, scope = order_pool()
            if order_stale(pool, scope):
                order_rebuild(None)
        return order_status()

    @app.post("/set/order")
    def set_order(body: OrderBody) -> dict[str, Any]:
        ensure_set()
        if body.shape is not None:
            if body.shape not in smart.SHAPES:
                raise HTTPException(400, f"shape must be one of {smart.SHAPES}")
            order["shape"] = body.shape
        if not body.active:
            order.update(active=False, ids=[], smooth_pct=None, harmonic_pct=None, duration_s=0, fallback_crate=False)
            status = order_status()
            bus.publish(status)
            return status
        if not order["active"]:  # idle start marks after pre-order history; live deck keeps full-set history
            since = order_start_mark(None) if body.current_id is None else 0
            order.update(active=True, since=since, fallback_crate=False)
        current = db.get_track(body.current_id) if body.current_id else None
        status = order_rebuild(current, pin_next_id=body.pin_next_id)
        pct = order["smooth_pct"]
        shown = f"auto->{order['resolved_shape']}" if order["shape"] == "auto" else order["shape"]
        log_decision({"set_id": state.set_id, "kind": "order", "source": "rules", "question": "arrange the set",
                      "answer": f"SMART ORDER: {shown}",
                      "reason": f"{len(order['ids'])} tracks from {order['scope']} arranged on the {shown} "
                                f"energy arc, {pct if pct is not None else '-'}% smooth transitions"})
        return status

    @app.post("/set/order/queue")
    def set_order_queue(body: OrderQueueBody) -> dict[str, Any]:
        ensure_set()
        pool, _ = order_pool()
        valid = {t["id"] for t in pool}
        deduped: list[int] = []
        seen: set[int] = set()
        for tid in body.ids:
            if tid in valid and tid not in seen:
                seen.add(tid)
                deduped.append(tid)
        order["active"] = True
        order["ids"] = deduped
        by_id = {t["id"]: t for t in pool}
        ordered_tracks = [by_id[tid] for tid in deduped if tid in by_id]
        order["duration_s"] = sum(float(t.get("duration") or 0) for t in ordered_tracks)
        status = order_status()
        bus.publish(status)
        return status

    @app.post("/set/queue/push")
    def set_queue_push(body: QueuePushBody) -> dict[str, Any]:
        ensure_set()
        get_or_404(body.track_id)
        if not order["active"]:
            pool, scope = order_pool()
            order["active"] = True
            order["scope"] = scope
            order["ids"] = [t["id"] for t in pool if t["id"] != body.track_id]
        else:
            order["ids"] = [tid for tid in order["ids"] if tid != body.track_id]
        if body.position == "next":
            order["ids"].insert(0, body.track_id)
        else:
            order["ids"].append(body.track_id)
        status = order_status()
        bus.publish(status)
        return status

    @app.get("/set/tuner")
    def get_tuner() -> dict[str, Any]:
        return {"tuner": state.tuner}

    @app.post("/set/tuner")
    def set_tuner(body: TunerBody) -> dict[str, Any]:
        if body.tuner not in ("balanced", "familiar", "discovery", "deep_cuts"):
            raise HTTPException(400, "tuner must be balanced, familiar, discovery, or deep_cuts")
        state.tuner = body.tuner
        bus.publish({"type": "tuner", "tuner": state.tuner})
        return {"tuner": state.tuner}

    @app.post("/set/persona")
    def set_persona(body: PersonaBody) -> dict[str, Any]:
        if body.persona not in ("auto", "mc", "host", "crate_digger", "chill"):
            raise HTTPException(400, "persona must be auto, mc, host, crate_digger, or chill")
        state.persona = body.persona
        bus.publish({"type": "persona", "persona": state.persona})
        return {"persona": state.persona}

    @app.get("/sessions/presets")
    def get_session_presets() -> list[dict[str, Any]]:
        return session_presets()

    @app.post("/sessions/start")
    async def start_session(body: SessionStartBody) -> dict[str, Any]:
        ensure_set()
        preset = next((p for p in session_presets() if p["id"] == body.preset_id), None)
        if not preset:
            raise HTTPException(404, "session preset not found")
        mood_off()
        album_session["active"] = False
        bus.publish({"type": "album", **album_status()})
        state.vibe = preset["vibe"]
        state.phase = "build" if preset["vibe"] == "auto" else preset["vibe"]
        state.tuner = preset["tuner"]
        state.steer.clear()
        if preset.get("steer_genre"):
            state.steer.update(genre=preset["steer_genre"], mode="more")
        if preset.get("steer_mood"):
            state.steer.update(mood=preset["steer_mood"])
        bus.publish({"type": "phase", "phase": state.phase, "vibe": state.vibe, "source": "user"})
        bus.publish({"type": "tuner", "tuner": state.tuner})
        bus.publish({"type": "steer", **state.steer.to_dict()})
        msg = f"Starting {preset['title']}: {preset['subtitle']}."
        db.add_chat(state.set_id, "dj", msg, action="start_session", chips=["Mix now", "Switch it up"])
        return {"preset": preset, "vibe": state.vibe, "tuner": state.tuner, "steer": state.steer.to_dict(), "message": msg}

    # ------------------------------------------------------------ Album Listening Mode

    @app.get("/albums")
    def list_albums() -> list[dict[str, Any]]:
        return db.list_albums()

    @app.get("/sources/albums/search")
    def search_online_albums(q: str = Query(..., min_length=1, max_length=200), limit: int = Query(10, ge=1, le=15)) -> list[dict[str, Any]]:
        try:
            try:
                db.record_search("youtube", "album", q, weight=1.2)
            except Exception:
                pass
            prof = db.taste_profile()
            return ytstream.search_albums(q, limit=limit, taste=prof)
        except Exception as exc:
            log.warning("online album search failed: %s", exc)
            return []

    @app.get("/album")
    def get_album() -> dict[str, Any]:
        return album_status()

    @app.post("/album/start")
    def album_start(body: AlbumStartBody) -> dict[str, Any]:
        ensure_set()
        mood_off()
        if body.track_ids:
            return start_local_album(body.track_ids, body.title, body.artist, body.mode, body.crossfade_s, body.start_index)
        if body.album_url:
            try:
                alb = ytstream.resolve_album(body.album_url)
            except Exception as exc:
                raise HTTPException(502, f"could not resolve online album: {exc}") from exc
            if not alb.get("tracks"):
                raise HTTPException(404, "no tracks found in album")
            first_item = alb["tracks"][0]
            first_tid = start_online_album_item(first_item, alb["title"], 1)
            if not first_tid:
                raise HTTPException(502, "could not download opening album track")
            radio["active"] = False
            order["active"] = False
            bus.publish(radio_status())
            bus.publish(order_status())
            album_session.update({
                "active": True,
                "title": body.title or alb["title"],
                "artist": body.artist or alb["artist"],
                "mode": body.mode if body.mode in ("purist", "party") else "purist",
                "crossfade_s": float(body.crossfade_s),
                "track_ids": [first_tid],
                "pending": list(alb["tracks"][1:]),
                "index": 0,
                "artwork": alb.get("artwork"),
                "year": alb.get("year"),
            })
            try:
                db.record_search("youtube", "album", album_session["title"] or "", artist=album_session["artist"], weight=2.5)
            except Exception:
                pass
            threading.Thread(target=album_fill_worker, daemon=True, name="album-fill").start()
            st = album_status()
            bus.publish({"type": "album", **st})
            return st
        raise HTTPException(400, "provide track_ids or album_url")

    @app.post("/album/mode")
    def album_mode(body: AlbumModeBody) -> dict[str, Any]:
        if body.mode is not None:
            if body.mode not in ("purist", "party"):
                raise HTTPException(400, "mode must be purist or party")
            album_session["mode"] = body.mode
        if body.crossfade_s is not None:
            album_session["crossfade_s"] = float(body.crossfade_s)
        st = album_status()
        bus.publish({"type": "album", **st})
        return st

    @app.post("/album/stop")
    def album_stop() -> dict[str, Any]:
        album_session.update({
            "active": False, "title": None, "artist": None, "track_ids": [], "pending": [], "index": 0,
            "artwork": None, "year": None,
        })
        st = album_status()
        bus.publish({"type": "album", **st})
        return st

    # ------------------------------------------------------------ Online station (auto mix from Audius or YouTube/TikTok)

    mood_state: dict[str, Any] = {"active": False, "id": None, "started_at": None, "source": None, "genre": None}

    def mood_off() -> None:
        if mood_state["active"]:
            mood_state.update(active=False)
            bus.publish({"type": "mood", **mood_status()})

    def mood_status() -> dict[str, Any]:
        m = moods.get(mood_state["id"]) if mood_state["active"] else None
        return {"active": bool(m), "mood": moods.public(m) if m else None, "source": mood_state["source"],
                "genre": mood_state["genre"], "started_at": mood_state["started_at"]}

    radio: dict[str, Any] = {"active": False, "source": "audius", "query": None, "genre": None, "ids": [], "failed": set(),
                             "seeds": set(), "extends": 0, "reserve": [], "related": []}
    radio_lock = threading.Lock()
    RADIO_AHEAD = 5  # keep this many analysed, unplayed station tracks ready so NQ DJ has harmonic choices
    RADIO_AHEAD_ORDERED = 8  # SMART ORDER gets more tracks to arrange
    RADIO_MAX_EXTENDS = 250  # follow-up searches per station: plenty for a 24-hour set
    DAY_OF_SONGS = 3000  # how far back "already played in this set" reaches: more than 24 hours of songs
    RADIO_MAX_IDS = 4000

    def _extend_queries() -> list[str]:
        """Where a DJ would dig next once the station's first search is used up: the genre the
        listener asked for, the artists that have been playing, then the station's own theme."""
        base = (radio.get("query") or radio.get("genre") or "").strip()
        out: list[str] = []
        mood = moods.get(mood_state["id"]) if mood_state["active"] and mood_state["source"] == "stream" else None
        if mood:  # 24HR mood mode: every refill stays on the mood the listener picked
            try:
                prof_m = db.taste_profile()
            except Exception:
                prof_m = None
            out = moods.extend_queries(mood, prof_m, mood_state["genre"])
            # When those are used up, the artists that have been playing on this mood lead on to new ones.
            on_mood = radio_pool()
            for tid in db.recent_track_ids(state.set_id, 60):
                artist = ((db.get_track(tid, full=False) or {}).get("artist") or "").split(",")[0].strip() if tid in on_mood else ""
                if artist and artist.lower() not in ("unknown", "various artists"):
                    out.append(artist)
            return list(dict.fromkeys(out))
        if state.steer.focus:
            out.append(state.steer.focus)
        out += radio.get("related") or []  # artists in the same lane as the one asked for
        pool = radio_pool()
        for tid in db.recent_track_ids(state.set_id, 20):
            if tid in pool:
                artist = ((db.get_track(tid, full=False) or {}).get("artist") or "").split(",")[0].strip()
                if artist and artist.lower() not in ("unknown", "various artists"):
                    out.append(artist)
        if base:
            out += [f"{base} new", f"best {base}", f"{base} remix", f"{base} deep", f"{base} vocal"]
        try:
            prof = db.taste_profile()
            for sq in (prof.get("recent_queries") or [])[:4]:
                out.append(sq)
            for sa in (prof.get("search_artists") or [])[:3]:
                out.append(sa)
        except Exception:
            pass
        if radio.get("source") != "stream" and not radio.get("query"):
            out += ["__trending__:month", "__trending__:allTime"]
        if not base:
            out += ["amapiano", "afro house", "deep house"]
        return list(dict.fromkeys(q for q in out if q))

    q_fails: dict[str, int] = {}

    def radio_extend() -> bool:
        """The station's tracks are all used: run one more search around it and append what is new.
        Uses the same search functions as the search box, unchanged."""
        if radio["extends"] >= RADIO_MAX_EXTENDS or len(radio["ids"]) >= RADIO_MAX_IDS:
            return False
        is_stream = radio.get("source") == "stream"
        known = set(radio["ids"]) | set(_radio_have())
        seeds = radio["seeds"]  # each new station gets a fresh set: this tells us the station is still the same one
        for q in sorted(_extend_queries(), key=lambda q: q_fails.get(q, 0)):
            if q.lower() in seeds or not radio["active"]:
                continue
            seeds.add(q.lower())
            radio["extends"] += 1
            try:
                if is_stream:
                    results = ytstream.search(q, 25)
                elif q.startswith("__trending__:"):
                    results = audius.trending(radio.get("genre"), q.split(":", 1)[1], 40)
                else:
                    results = audius.search(q, 40)
            except Exception as exc:
                # Most likely the internet: keep this search for later, and stop here so an outage of a few
                # minutes does not use up every search the station has for the day.
                log.warning("station follow-up search %r failed: %s", q, exc)
                seeds.discard(q.lower())
                radio["extends"] -= 1
                q_fails[q] = q_fails.get(q, 0) + 1  # if only this search is broken, the others go first next time
                radio["dropped"] = True
                return False
            if radio.get("dropped"):
                radio["dropped"] = False
                radio["failed"].clear()  # these failed because the line was down: they get another chance
            if radio["seeds"] is not seeds or not radio["active"]:
                return False  # the listener switched or stopped the station while this search ran
            new = [t for t in results if t.get("id") and t["id"] not in known]
            if is_stream:
                for t in new:
                    if t.get("permalink"):
                        stream_urls[t["id"]] = t["permalink"]
                    stream_meta[t["id"]] = t
            if new:
                radio["ids"] = radio["ids"] + [t["id"] for t in new]
                log_decision({"set_id": state.set_id, "kind": "source", "source": "rules",
                              "question": "station running low", "answer": q.replace("__trending__:", "trending "),
                              "reason": f"{len(new)} new tracks added to keep the set going"})
                return True
            if radio["extends"] >= RADIO_MAX_EXTENDS:
                break
        return False

    def _radio_have() -> dict[str, int]:
        if radio.get("source") == "stream":
            return {**db.source_ids("youtube"), **db.source_ids("tiktok")}
        return db.source_ids("audius")

    def radio_pool() -> set[int]:
        have = _radio_have()
        return {have[sid] for sid in radio["ids"] if sid in have}

    def _fresh_first(raw_ids: list[str], have: dict[str, int]) -> tuple[list[str], list[str]]:
        """Station order that starts at once but plays new music: one crate track we know the least,
        then everything never played before. Returns (station ids, the already heard ones, held back
        until the new music runs out)."""
        heard = db.heard_source_ids("youtube", "tiktok", "audius")  # also songs since cleared from disk
        new = [i for i in raw_ids if i not in have and i not in heard]
        plays = db.play_counts()
        ready = sorted((i for i in raw_ids if i in have), key=lambda i: plays.get(have[i], 0))  # stable: rank breaks ties
        known = ready + [i for i in raw_ids if i in heard and i not in have]
        if not new:
            return known, []
        return known[:1] + new if ready else new, known[1:] if ready else known

    def radio_use_reserve() -> bool:
        """The station has nothing new left: let the crate tracks that were held back in."""
        held = [i for i in radio.get("reserve") or [] if i not in radio["ids"]]
        radio["reserve"] = []
        radio["ids"] = radio["ids"] + held
        return bool(held)

    def radio_status() -> dict[str, Any]:
        # Everything this set has played, not just the last few: a played song is not a ready one, and
        # counting it as ready would stop the station from fetching new music.
        recent = set(db.recent_track_ids(state.set_id, DAY_OF_SONGS))
        pool = radio_pool()
        busy = stream_busy if radio.get("source") == "stream" else audius_busy
        have = _radio_have() if radio["active"] else {}
        ready_ids = [have[s] for s in radio["ids"] if s in have and have[s] in pool and have[s] not in recent][:3]
        return {"type": "radio", "active": radio["active"], "source": radio.get("source", "audius"),
                "query": radio["query"], "genre": radio["genre"],
                "ready": len(pool - recent), "ready_ids": ready_ids, "total": len(radio["ids"]), "adding": len(busy)}

    def radio_fill() -> None:
        """Keep RADIO_AHEAD station tracks analysed ahead of playback (runs in a thread with parallel workers)."""
        if not radio_lock.acquire(blocking=False):
            return
        from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

        pool_exec = ThreadPoolExecutor(max_workers=3)
        try:
            while radio["active"]:
                if launching.is_set():  # a request is being fetched: it gets the line and the CPU to itself
                    time.sleep(0.25)
                    continue
                status = radio_status()
                target = RADIO_AHEAD_ORDERED if order["active"] else RADIO_AHEAD
                if status["ready"] >= target:
                    break
                is_stream = radio.get("source") == "stream"
                have = _radio_have()
                busy = stream_busy if is_stream else audius_busy
                todo = [s for s in radio["ids"] if s not in have and s not in radio["failed"] and s not in busy]
                if not todo:
                    if not busy and (radio_extend() or radio_use_reserve()):
                        continue
                    break
                ids_before = list(radio["ids"])
                need_now = max(1, min(3, target - status["ready"], len(todo)))
                batch = todo[:need_now]

                def _work(sid: str) -> tuple[str, int | None]:
                    aid = add_stream(sid, stream_urls.get(sid)) if is_stream else add_audius(sid)
                    return sid, aid

                futures_map = {pool_exec.submit(_work, sid): sid for sid in batch}
                pending = set(futures_map.keys())
                while pending and radio["active"]:
                    done, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                    if not done:
                        continue
                    for f in done:
                        fallback_sid = futures_map.get(f, "")
                        try:
                            sid, added_id = f.result()
                        except Exception:
                            sid, added_id = fallback_sid, None
                        if sid and added_id is None:
                            radio["failed"].add(sid)
                    if radio["ids"] != ids_before:
                        break
                    bus.publish(radio_status())
                    if order["active"]:
                        order_rebuild(None)
        finally:
            pool_exec.shutdown(wait=False, cancel_futures=True)
            radio_lock.release()
            bus.publish(radio_status())

    @app.post("/radio/start")
    async def radio_start(body: RadioBody) -> dict[str, Any]:
        """Auto-mix from Audius or YouTube/TikTok: a station built from a search (or trending)."""
        src = "stream" if body.source == "stream" else "audius"
        mood_off()
        try:
            if src == "stream":
                q = (body.query or body.genre or "amapiano").strip()
                results = await asyncio.to_thread(ytstream.search, q, 25)
                for t in results:
                    if t.get("permalink"):
                        stream_urls[t["id"]] = t["permalink"]
                    stream_meta[t["id"]] = t
            elif body.query:
                results = await asyncio.to_thread(audius.search, body.query, 40)
            else:
                results = await asyncio.to_thread(audius.trending, body.genre, "week", 40)
        except Exception as exc:
            raise HTTPException(502, f"{src.capitalize()} station failed: {exc}") from exc
        # One already analysed track goes first so the station starts in 0s, then the new music.
        have_now = ({**db.source_ids("youtube"), **db.source_ids("tiktok")} if src == "stream" else db.source_ids("audius"))
        ordered_ids, held = _fresh_first([t["id"] for t in results], have_now)
        radio.update(active=True, source=src, query=body.query, genre=body.genre, ids=ordered_ids, failed=set(),
                     seeds={(body.query or body.genre or "").strip().lower()}, extends=0, reserve=held, related=[])
        label = "YouTube/TikTok" if src == "stream" else "Audius"
        log_decision({"set_id": state.set_id, "kind": "source", "source": "user", "question": "auto-mix source",
                      "answer": f"{label}: {body.query or 'trending ' + (body.genre or '')}".strip(),
                      "reason": f"{len(results)} tracks in the station"})
        threading.Thread(target=radio_fill, daemon=True, name="radio-fill").start()
        if order["active"]:
            order_rebuild(None)
        status = radio_status()
        bus.publish(status)
        return status

    @app.post("/radio/stop")
    def radio_stop() -> dict[str, Any]:
        radio.update(active=False)
        mood_off()
        if order["active"]:
            order_rebuild(None)
        status = radio_status()
        bus.publish(status)
        return status

    @app.get("/radio")
    def radio_get() -> dict[str, Any]:
        return radio_status()

    @app.post("/radio/collection")
    async def radio_collection(body: CollectionMixBody) -> dict[str, Any]:
        mood_off()
        """Pull & auto-mix any YouTube / YouTube Music album or playlist as a live DJ set."""
        ensure_set()
        try:
            col = await asyncio.to_thread(ytstream.resolve_album, body.url)
        except Exception as exc:
            raise HTTPException(502, f"Could not resolve collection: {exc}") from exc
        tracks = col.get("tracks") or []
        if not tracks:
            raise HTTPException(404, "No playable tracks found in this album/playlist")

        title = (body.title or col.get("title") or "Collection").strip()
        artist = (body.artist or col.get("artist") or "Various Artists").strip()
        kind = "album" if body.kind == "album" else "playlist"
        try:
            db.record_search("youtube", kind, title, artist=artist, weight=2.5)
        except Exception:
            pass

        if album_session["active"]:
            album_session.update({
                "active": False, "title": None, "artist": None, "track_ids": [], "pending": [], "index": 0,
                "artwork": None, "year": None,
            })
            bus.publish({"type": "album", **album_status()})

        for t in tracks:
            if t.get("permalink"):
                stream_urls[t["id"]] = t["permalink"]
            stream_meta[t["id"]] = t

        have_now = {**db.source_ids("youtube"), **db.source_ids("tiktok")}
        idx0 = min(max(0, body.start_index), len(tracks) - 1)
        first_tid: int | None = None
        for offset in range(min(4, len(tracks))):
            cand = tracks[(idx0 + offset) % len(tracks)]
            sid = cand["id"]
            if sid in have_now:
                first_tid = have_now[sid]
                break
            first_tid = await asyncio.to_thread(add_stream, sid, stream_urls.get(sid))
            if first_tid:
                break
        if not first_tid:
            raise HTTPException(502, "Could not download opening track from collection")

        raw_ids = [t["id"] for t in tracks]
        have_after = {**db.source_ids("youtube"), **db.source_ids("tiktok")}
        ordered_ids = [i for i in raw_ids if i in have_after] + [i for i in raw_ids if i not in have_after]
        from app.brain import taste as taste_engine

        inferred_genre = taste_engine.infer_genre_from_text(f"{title} {artist}")
        radio.update(
            active=True,
            source="stream",
            query=title,
            genre=inferred_genre,
            ids=ordered_ids,
            failed=set(),
            seeds={title.lower()},
            extends=0,
            reserve=[],
            related=[],
        )
        if body.auto_order:
            shape = body.shape if body.shape in smart.SHAPES else "auto"
            order.update(active=True, shape=shape, since=order_start_mark(first_tid), fallback_crate=False)
            order_rebuild(db.get_track(first_tid))

        log_decision({
            "set_id": state.set_id,
            "kind": "source",
            "source": "user",
            "question": f"auto-mix {kind}",
            "answer": f"YouTube Music: {title}",
            "reason": f"{len(tracks)} tracks queued for harmonic auto-mixing",
        })
        threading.Thread(target=radio_fill, daemon=True, name="radio-fill").start()
        st = radio_status()
        bus.publish(st)
        return {
            "radio": st,
            "first_track_id": first_tid,
            "title": title,
            "artist": artist,
            "kind": kind,
            "track_count": len(tracks),
            "order": order_status(),
        }

    def _end_album_session() -> None:
        if album_session["active"]:
            album_session.update({
                "active": False, "title": None, "artist": None, "track_ids": [], "pending": [], "index": 0,
                "artwork": None, "year": None,
            })
            bus.publish({"type": "album", **album_status()})

    async def _launch_stream_station(seeds: list[str], label: str, genre: str | None,
                                     prof: dict[str, Any] | None, related: list[str] | None = None,
                                     asked: str | None = None) -> tuple[int, int | None]:
        """Search each seed, start a self-refilling YouTube station, line up the first track.
        Returns (tracks found, first track id). Found 0 means nothing changed."""
        launching.set()
        try:
            return await _launch_station(seeds, label, genre, prof, related, asked)
        finally:
            launching.clear()

    async def _launch_station(seeds: list[str], label: str, genre: str | None,
                              prof: dict[str, Any] | None, related: list[str] | None,
                              asked: str | None) -> tuple[int, int | None]:
        batches: list[list[dict[str, Any]]] = []
        seen_ids: set[str] = set()
        # All searches at once: the listener waits for the slowest one, not for the sum.
        results = await asyncio.gather(
            *(asyncio.to_thread(_search_stream, sq, 12, ytstream.MIN_SECONDS, prof) for sq in seeds[:3]),
            return_exceptions=True)
        for sq, found in zip(seeds[:3], results):
            if isinstance(found, BaseException):
                log.warning("station seed %r failed: %s", sq, found)
                continue
            batch: list[dict[str, Any]] = []
            batches.append(batch)
            for t in found:
                tid = t.get("id")
                if tid and tid not in seen_ids:
                    seen_ids.add(tid)
                    batch.append(t)
                    if t.get("permalink"):
                        stream_urls[tid] = t["permalink"]
                    stream_meta[tid] = t

        # One from each search in turn, so the first hour is not all from the first one.
        merged = [b[i] for i in range(max(map(len, batches), default=0)) for b in batches if i < len(b)]
        if not merged:
            return 0, None

        have_now = {**db.source_ids("youtube"), **db.source_ids("tiktok")}
        ordered_ids, held = _fresh_first([t["id"] for t in merged], have_now)
        tries = ordered_ids[:3]
        if asked:
            # Whoever was asked for opens the station, even when a similar artist is already on disk.
            want = voice_commands.name_key(asked)
            meta = {t["id"]: [voice_commands.name_key(f"{t.get(x) or ''} {t.get(y) or ''}")
                              for x, y in (("artist", "title"), ("title", "artist"))] for t in merged}
            hits = [i for i in ordered_ids + held if any(want in m for m in meta.get(i, []))]
            hits.sort(key=lambda i: i not in have_now)  # stable: one that can play right now goes first
            tries = (hits or [t["id"] for t in batches[0]] or ordered_ids)[:3]
        first_tid: int | None = have_now.get(tries[0]) if tries else None
        if not first_tid:
            for sid in tries:
                first_tid = await asyncio.to_thread(add_stream, sid, stream_urls.get(sid), True)
                if first_tid:
                    tries = [sid]
                    break
        if asked and first_tid:
            ordered_ids = tries[:1] + [i for i in ordered_ids if i != tries[0]]
            held = [i for i in held if i != tries[0]]

        radio.update(
            active=True,
            source="stream",
            query=label,
            genre=genre,
            ids=ordered_ids,
            failed=set(),
            seeds={s.lower() for s in seeds[:3]},
            extends=0,
            reserve=held,
            related=list(related or []),
        )
        if first_tid:
            order.update(active=True, shape="auto", since=order_start_mark(first_tid), fallback_crate=False)
            order_rebuild(db.get_track(first_tid))
        threading.Thread(target=radio_fill, daemon=True, name="radio-fill").start()
        return len(merged), first_tid

    @app.post("/radio/request")
    async def radio_request(body: RequestBody) -> dict[str, Any]:
        """"Play some John Legend": a station of that artist (or song), their newest music, and artists
        in the same lane, instead of one track followed by the old mix."""
        ensure_set()
        q = body.query.strip()
        if not q:
            raise HTTPException(400, "tell me an artist or a song")
        related = await asyncio.to_thread(mc_chat.similar_artists, q)
        seeds = [q, f"{q} new {time.localtime().tm_year}"] + related[:1]
        try:
            db.record_search("youtube", "artist", q, weight=2.0)
        except Exception:
            pass
        found, first_tid = await _launch_stream_station(seeds, q, None, None, related=related[1:], asked=q)
        if not found:
            raise HTTPException(502, f"I could not find {q} online right now")
        _end_album_session()
        mood_off()
        state.steer.clear()  # an old "only amapiano" must not filter out what was just asked for
        bus.publish({"type": "steer", **state.steer.to_dict()})
        log_decision({"set_id": state.set_id, "kind": "source", "source": "user", "question": "listener request",
                      "answer": q, "reason": f"{found} tracks" + (f"; then {', '.join(related[:4])}" if related else "")})
        st = radio_status()
        bus.publish(st)
        return {"radio": st, "first_track_id": first_tid, "order": order_status(), "label": q, "related": related}

    @app.post("/radio/fresh")
    async def radio_fresh() -> dict[str, Any]:
        """Open a session on new music: everything learned about the listener is kept, the songs are not."""
        ensure_set()
        from app.brain import taste as taste_engine

        prof = db.taste_profile()
        seeds = taste_engine.fresh_seed_queries(prof, rng, time.localtime().tm_year)
        artists = [a.title() for a in list((prof.get("artist_weights") or {}).keys())[:10]]
        found, first_tid = await _launch_stream_station(
            seeds, "Fresh session", None, None, related=rng.sample(artists, min(4, len(artists))))
        if not found:
            raise HTTPException(502, "no new music online right now")
        log_decision({"set_id": state.set_id, "kind": "source", "source": "rules", "question": "fresh session",
                      "answer": f"{found} tracks", "reason": ", ".join(seeds)})
        st = radio_status()
        bus.publish(st)
        return {"radio": st, "first_track_id": first_tid, "order": order_status(), "seeds": seeds}

    @app.post("/radio/for-you")
    async def radio_for_you() -> dict[str, Any]:
        """Launch a personalized YouTube Music Auto-Mix built from learned searches, likes, and plays."""
        ensure_set()
        from app.brain import taste as taste_engine

        prof = db.taste_profile()
        seeds = taste_engine.for_you_seed_queries(prof)
        _end_album_session()
        mood_off()
        label = f"For You: {seeds[0]}"
        found, first_tid = await _launch_stream_station(
            seeds, label, taste_engine.infer_genre_from_text(" ".join(seeds)), prof)
        if not found:
            raise HTTPException(502, "Could not find tracks for For You mix")

        log_decision({
            "set_id": state.set_id,
            "kind": "source",
            "source": "user",
            "question": "for you auto-mix",
            "answer": label,
            "reason": f"{found} tracks from seeds: {', '.join(seeds[:3])}",
        })
        st = radio_status()
        bus.publish(st)
        return {
            "radio": st,
            "first_track_id": first_tid,
            "seeds": seeds,
            "label": label,
            "order": order_status(),
        }

    # ------------------------------------------------------------ 24HR mood mode

    @app.get("/mood")
    def mood_get() -> dict[str, Any]:
        return mood_status()

    @app.get("/mood/options")
    def mood_options() -> dict[str, Any]:
        """The DJ's "how you feeling?" question: mood chips, a guess for this hour, and the greeting."""
        now = time.localtime()
        return {
            "greeting": moods.greeting(voice.listener or None, now.tm_hour),
            "suggested": moods.suggest_for_hour(now.tm_hour, now.tm_wday),
            "moods": [moods.public(m) for m in moods.MOODS],
            "current": mood_status(),
        }

    @app.post("/mood/start")
    async def mood_start(body: MoodBody) -> dict[str, Any]:
        """Start a 24-hour set for a mood: a YouTube station of the best tracks for it that keeps
        refilling on-mood, or the listener's own crate filtered to the mood's energy when offline."""
        if body.source not in ("auto", "stream", "library"):
            raise HTTPException(400, "source must be auto, stream or library")
        mood, confidence, heard = moods.get(body.mood), 1.0, None
        if not mood and body.text and body.text.strip():
            mid, confidence = moods.match_text(body.text)
            mood, heard = moods.get(mid), body.text.strip()
        if not mood:
            raise HTTPException(400, "pick a mood or tell me how you're feeling")
        ensure_set()
        _end_album_session()
        state.vibe = mood["vibe"]
        state.phase = "build" if mood["vibe"] == "auto" else mood["vibe"]
        state.tuner = mood["tuner"]
        state.steer.clear()
        if body.genre:
            state.steer.update(genre=body.genre, mode="more")
        if mood["steer_mood"]:
            state.steer.update(mood=mood["steer_mood"])
        bus.publish({"type": "phase", "phase": state.phase, "vibe": state.vibe, "source": "user"})
        bus.publish({"type": "tuner", "tuner": state.tuner})
        bus.publish({"type": "steer", **state.steer.to_dict()})

        prof = db.taste_profile()
        seeds: list[str] = []
        found, first_tid, used = 0, None, "library"
        if body.source != "library":
            seeds = moods.seed_queries(mood, prof, body.genre)
            try:
                found, first_tid = await _launch_stream_station(
                    seeds, f"24HR {mood['label']}", body.genre or (moods.listener_genres(prof, 1) or [None])[0], prof)
            except Exception as exc:  # offline or search down: the library still plays
                log.warning("mood station %s failed: %s", mood["id"], exc)
                found = 0
            if found:
                used = "stream"
            elif body.source == "stream":
                raise HTTPException(502, f"Could not build a {mood['label']} station right now")
        if used == "library":
            if not db.list_tracks():
                raise HTTPException(409, "no music to play offline - add tracks or try again online")
            radio.update(active=False)
            bus.publish(radio_status())
            if order["active"]:
                order_rebuild(None)

        mood_state.update(active=True, id=mood["id"], started_at=time.time(), source=used, genre=body.genre)
        where = "the best of YouTube Music" if used == "stream" else "your crate"
        msg = f"{mood['label']} it is - {mood['line'].lower()}. Pulling from {where}, I'll keep it going all day."
        if heard and confidence < 0.5:
            msg = f"Not sure I caught that, so I'm going {mood['label']} - tell me if you want something else."
        db.add_chat(state.set_id, "dj", msg, action="mood", chips=["Switch it up", "Change mood"])
        log_decision({
            "set_id": state.set_id, "kind": "source", "source": "user", "question": "how are you feeling?",
            "answer": f"24HR {mood['label']}" + (f" ({body.genre})" if body.genre else ""),
            "confidence": confidence,
            "reason": (f'heard "{heard}" - ' if heard else "") + (
                f"{found} tracks from: {', '.join(seeds[:3])}" if used == "stream" else "library, filtered to the mood's energy"),
        })
        status = mood_status()
        bus.publish({"type": "mood", **status})
        return {**status, "confidence": confidence, "seeds": seeds, "first_track_id": first_tid,
                "radio": radio_status(), "order": order_status(), "message": msg}

    @app.post("/mood/stop")
    def mood_stop() -> dict[str, Any]:
        mood_off()
        return mood_status()

    @app.get("/taste/suggestions")
    def taste_suggestions() -> dict[str, Any]:
        from app.brain import taste as taste_engine

        prof = db.taste_profile()
        return {
            "queries": taste_engine.suggested_queries(prof, limit=8),
            "recent_searches": prof.get("recent_queries", [])[:8],
            "bpm_zones": prof.get("bpm_zones", []),
            "top_artists": list((prof.get("artist_weights") or {}).keys())[:5],
            "top_genres": list((prof.get("genre_weights") or {}).keys())[:5],
        }

    @app.post("/library/{track_id}/grid")
    def library_grid(track_id: int, body: GridBody) -> dict[str, Any]:
        t = db.shift_grid(track_id, body.shift_s)
        if not t:
            raise HTTPException(404, "track not found")
        log_decision({"set_id": state.set_id, "kind": "grid_fix", "source": "user" if body.source == "user" else "rules",
                      "question": "beat grid correction", "answer": f"{t['artist']} - {t['title']}",
                      "reason": f"grid moved {body.shift_s * 1000:+.0f} ms ({body.source})"})
        return t

    @app.post("/library/{track_id}/cues")
    def library_cues(track_id: int, body: HotCuesBody) -> dict[str, Any]:
        t = db.save_hot_cues(track_id, body.hot_cues)
        if not t:
            raise HTTPException(404, "track not found")
        return t

    @app.post("/library/{track_id}/like")
    def library_like(track_id: int) -> dict[str, Any]:
        t = db.toggle_like(track_id)
        if not t:
            raise HTTPException(404, "track not found")
        bus.publish({"type": "like", "track_id": track_id, "liked": bool(t.get("liked"))})
        return t

    @app.get("/taste/dna")
    def taste_dna() -> dict[str, Any]:
        return db.taste_dna()

    @app.get("/library")
    def library(errors: bool = False) -> list[dict[str, Any]]:
        return db.list_tracks(include_errors=errors)

    @app.get("/library/{track_id}")
    def library_track(track_id: int) -> dict[str, Any]:
        return get_or_404(track_id)

    @app.delete("/library/{track_id}")
    def delete_library_track(track_id: int) -> dict[str, Any]:
        t = db.get_track(track_id, full=False)
        if not t or not db.delete_track(track_id):
            raise HTTPException(404, f"track {track_id} not found")
        if t.get("source_id") and t["source_id"] in radio.get("ids", []):
            radio["ids"] = [i for i in radio["ids"] if i != t["source_id"]]
        if t.get("source") in ("youtube", "tiktok"):
            # The download lives in the app cache only: remove it with the crate entry.
            try:
                cached = Path(t["path"]).resolve()
                if stream_dir.resolve() in cached.parents:
                    cached.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("could not remove cached stream %s: %s", t.get("path"), exc)
        if order["active"]:
            order_rebuild(None)
        refresh_crate_profile(log_it=False)
        remaining = len(db.list_tracks())
        bus.publish({"type": "scan_finished", "analysed": 0, "failed": 0, "quiet": True})
        return {"ok": True, "deleted_id": track_id, "count": remaining}

    @app.get("/audio/{track_id}")
    def audio(track_id: int, request: Request):
        t = db.get_track(track_id, full=False)
        if not t:
            raise HTTPException(404, "track not found")
        if t.get("source") == "audius":
            # Streamed live from Audius, never stored.
            try:
                chunks = audius.stream_chunks(audius.best_url(t["source_id"]), request.headers.get("range"))
                status, headers = next(chunks)
            except Exception as exc:
                raise HTTPException(502, f"Audius stream failed: {exc}") from exc
            headers.setdefault("content-type", "audio/mpeg")
            return StreamingResponse(chunks, status_code=status, headers=headers, media_type=headers["content-type"])
        path = Path(t["path"])
        if not path.exists():
            raise HTTPException(404, "file missing on disk")
        kind = sniff(path)
        if kind == "aiff":
            dst = transcode_dir / f"{track_id}-{int(path.stat().st_mtime)}.flac"
            created = not dst.exists()
            return serve_flac(_flac_copy(path, transcode_dir, track_id), created)
        if kind not in NATIVE:
            # AAC / Opus / video containers (often mislabelled downloads): decode once to FLAC.
            dst = transcode_dir / f"{track_id}-{int(path.stat().st_mtime)}.flac"
            created = not dst.exists()
            if created:
                transcode_dir.mkdir(parents=True, exist_ok=True)
                # Decode to a temp file first: a failed or interrupted decode must not leave a
                # truncated FLAC behind that would then be served forever.
                tmp = dst.with_name(f"{dst.stem}.{os.getpid()}-{threading.get_ident()}.part")
                try:
                    to_flac(path, tmp)
                    tmp.replace(dst)
                except Exception as exc:
                    tmp.unlink(missing_ok=True)
                    raise HTTPException(415, f"audio could not be decoded: {exc}") from exc
            return serve_flac(dst, created)
        return FileResponse(path, media_type=MEDIA_TYPES[{"mp3": ".mp3", "wav": ".wav", "flac": ".flac", "ogg": ".ogg"}[kind]])

    # ------------------------------------------------------------ Music Video Mode (audio-locked VJ)

    video_dir = base_data_dir / "videos"
    video_busy: set[tuple[int, int]] = set()  # (track id, height) downloads in flight
    video_errors: dict[int, str] = {}
    video_unchecked: dict[int, dict[str, Any]] = {}  # this session only: old copies used while a check is impossible
    _VIDEO_EXTS = {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime", ".mkv": "video/x-matroska"}

    NO_VIDEO = "No matching music video found for this track"

    def _local_video_path(t: dict[str, Any]) -> Path | None:
        raw = str(t.get("path") or "")
        if not raw or raw.startswith("audius:"):
            return None
        p = Path(raw)
        if p.suffix.lower() in _VIDEO_EXTS and p.exists() and ytstream.has_video_stream(p):
            return p
        return None

    def _video_pick(t: dict[str, Any], quality: int) -> tuple[Path, int | None] | None:
        """The file to show now: the listener's own video file, else the best cached copy for `quality`."""
        local_p = _local_video_path(t)
        if local_p is not None:
            return local_p, None
        note = _video_note(t)
        return ytstream.best_cached_video(_synced(t, note), video_dir, quality) if note and note["url"] else None

    def _video_note(t: dict[str, Any]) -> dict[str, Any] | None:
        """Which video carries this song and where the song sits in it (None = not checked yet)."""
        return video_sync.load_note(video_dir, ytstream._video_cache_key(t)) or video_unchecked.get(t["id"])

    def _synced(t: dict[str, Any], note: dict[str, Any]) -> dict[str, Any]:
        """The track as the downloader should see it: this exact video, not a new search."""
        if note.get("old_copy"):
            return t
        return {**t, "source_id": f"sync_{t['id']}_{note['id']}", "permalink": note["url"], "artist": "", "title": ""}

    def _check_video(t: dict[str, Any]) -> dict[str, Any]:
        """Find the matching video by sound and remember it. Copies saved before this check are kept if they are it."""
        old = ytstream.best_cached_video(t, video_dir, ytstream.DEFAULT_VIDEO_QUALITY)
        length = video_sync.video_seconds(old[0]) if old else 0.0
        try:
            note = video_sync.find(t)
        except Exception as exc:
            # Offline: an old copy as long as the song is most likely right, so use it for now.
            if old and abs(length - float(t.get("duration") or 0)) <= 1.5:
                log.warning("video check skipped: %s", exc)
                video_unchecked[t["id"]] = note = {"url": "old", "id": "old", "segments": [[0.0, 0.0]], "old_copy": True}
                return note
            raise
        note["old_copy"] = bool(old and note["url"] and abs(length - note["duration"]) <= 1.0)
        video_sync.save_note(video_dir, ytstream._video_cache_key(t), note)
        video_unchecked.pop(t["id"], None)
        return note

    def _video_state(track_id: int, t: dict[str, Any], quality: int) -> dict[str, Any]:
        q = ytstream.normalize_quality(quality)
        pick = _video_pick(t, q)
        have_q = pick[1] if pick else None
        upgrading = (track_id, q) in video_busy and pick is not None
        note = _video_note(t) if pick and pick[1] is not None else None
        vid = note["id"] if note else "own"
        return {
            "track_id": track_id,
            "ready": pick is not None,
            "preparing": (track_id, q) in video_busy and pick is None,
            "upgrading": upgrading,  # an HD copy is downloading; the current one keeps playing
            "has_local_video": pick is not None and pick[1] is None,
            "quality": have_q,  # height actually being served (None = your own file)
            "requested_quality": q,
            "video_url": f"/api/video/{track_id}?q={have_q or q}&v={vid}" if pick is not None else None,
            "video_id": vid if pick is not None else None,
            # [[song second, offset], ...]: video time = song time + offset from that second on
            "sync": note["segments"] if note else [[0.0, 0.0]],
            "error": video_errors.get(track_id),
        }

    # ------------------------------------------------------------ live mashups
    stems_dir = base_data_dir / "stems"
    mashups: dict[int, dict[str, Any]] = {}  # live song -> its mashup (or why there is none)
    mashup_guests: list[int] = []  # lately used voices: a surprise only works once

    def _make_mashup(live_id: int, after: int, before: int, avoid: set[int]) -> dict[str, Any]:
        key_of = ytstream._video_cache_key
        live = db.get_track(live_id)
        spots = mashup.live_spots(live, after, before)
        if not spots:
            return {"status": "none", "reason": "no part of this song has room for another voice"}
        has_real = lambda t: bool(stems.known(stems_dir, key_of(t), "vocal"))  # noqa: E731
        skip = set(db.recent_track_ids(state.set_id, 12)) | set(mashup_guests[-30:]) | avoid
        found = mashup.guests(live, db.get_tracks_full(), skip, has_real, rng)
        if not found:
            return {"status": "none", "reason": "no song fits this one in key and tempo"}
        guest = found[0]
        mashup_guests.append(guest["track"]["id"])
        # The real parts are the cleanest: look for them once per song, then remember.
        stems.hunt(guest["track"], "vocal", stems_dir, key_of(guest["track"]))
        spot = spots[0]
        if spot["bed"]:
            stems.hunt(live, "beat", stems_dir, key_of(live))
        made = mashup.render(live, spot, guest, stems_dir, key_of)
        return {"status": "ready", **made,
                "voice_url": f"/api/mashup/clip/{made['voice']}",
                "bed_url": f"/api/mashup/clip/{made['bed']}" if made["bed"] else None}

    @app.post("/mashup/{track_id}/prepare")
    def mashup_prepare(track_id: int, after: int = Query(16, ge=0), before: int = Query(9999, ge=0),
                       avoid: int = Query(0)) -> dict[str, Any]:
        """Get another song's voice ready to land on this one, at a phrase between bars `after` and `before`."""
        get_or_404(track_id)
        if mashups.get(track_id, {}).get("status") == "preparing":
            return mashups[track_id]
        for old in list(mashups)[:-20]:
            if mashups[old]["status"] != "preparing":
                del mashups[old]
        mashups[track_id] = {"status": "preparing"}

        def work() -> None:
            stems.step_aside()
            with stems._busy:
                if closing.is_set():
                    return
                try:
                    mashups[track_id] = _make_mashup(track_id, after, before, {avoid})
                    tidy_storage()
                except Exception as exc:
                    log.warning("mashup for %s skipped: %s", track_id, exc)
                    mashups[track_id] = {"status": "none", "reason": str(exc)[:180]}

        threading.Thread(target=work, daemon=True, name=f"mashup-{track_id}").start()
        return mashups[track_id]

    @app.get("/mashup/clip/{name}")
    def mashup_clip(name: str) -> FileResponse:
        if not re.fullmatch(r"mash_\d+_\d+_(beat|\d+_voice)\.flac", name) or not (stems_dir / name).is_file():
            raise HTTPException(404, "clip not found")
        return FileResponse(stems_dir / name, media_type="audio/flac")

    @app.get("/mashup/{track_id}")
    def mashup_status(track_id: int) -> dict[str, Any]:
        return mashups.get(track_id, {"status": "none", "reason": "not asked for"})

    # ------------------------------------------------------------ soundboard sounds
    pads_dir = base_data_dir / "pads"
    adlibs: dict[int, dict[str, Any]] = {}  # song -> its clean ad-libs

    @app.get("/pads")
    def pad_kit() -> dict[str, Any]:
        """Every sound behind the FX pads. Made on the first call, then only read."""
        kit = padkit.build(pads_dir)
        return {"fl": kit["fl"], "pads": {
            pad: [{**c, "url": f"/api/pads/{c['file']}?v={kit['version']}"} for c in clips]
            for pad, clips in kit["pads"].items()}}

    @app.get("/pads/{name}")
    def pad_sound(name: str) -> FileResponse:
        if not re.fullmatch(r"[a-z_]+_\d+\.flac", name) or not (pads_dir / name).is_file():
            raise HTTPException(404, "sound not found")
        return FileResponse(pads_dir / name, media_type="audio/flac")

    @app.post("/adlibs/{track_id}/prepare")
    def adlibs_prepare(track_id: int) -> dict[str, Any]:
        """Lift the song's own short vocal phrases out, ready for the AD-LIB pad. Poll GET until done."""
        t = get_or_404(track_id)
        had = adlibs.get(track_id)
        if had and (had["status"] in ("preparing", "none")
                    or all((stems_dir / c["file"]).is_file() for c in had["clips"])):
            return had
        for old in list(adlibs)[:-40]:
            if adlibs[old]["status"] != "preparing":
                del adlibs[old]
        adlibs[track_id] = {"status": "preparing", "clips": []}

        def work() -> None:
            stems.step_aside()
            with stems._busy:
                if closing.is_set():
                    return
                try:
                    clips = adlib.make(t, stems_dir, ytstream._video_cache_key(t))
                    adlibs[track_id] = {"status": "ready" if clips else "none", "clips": [
                        {**c, "url": f"/api/adlibs/clip/{c['file']}"} for c in clips]}
                except Exception as exc:
                    log.warning("ad-libs for %s skipped: %s", track_id, exc)
                    adlibs[track_id] = {"status": "none", "clips": []}

        threading.Thread(target=work, daemon=True, name=f"adlibs-{track_id}").start()
        return adlibs[track_id]

    @app.get("/adlibs/clip/{name}")
    def adlib_clip(name: str) -> FileResponse:
        if not re.fullmatch(r"adlib_\d+_\d+\.flac", name) or not (stems_dir / name).is_file():
            raise HTTPException(404, "clip not found")
        return FileResponse(stems_dir / name, media_type="audio/flac")

    @app.get("/adlibs/{track_id}")
    def adlibs_status(track_id: int) -> dict[str, Any]:
        return adlibs.get(track_id, {"status": "none", "clips": []})

    @app.get("/video/qualities")
    def video_qualities() -> dict[str, Any]:
        return {"qualities": list(ytstream.VIDEO_QUALITIES), "default": ytstream.DEFAULT_VIDEO_QUALITY}

    @app.get("/video/{track_id}/status")
    def video_status(track_id: int, quality: int = Query(ytstream.DEFAULT_VIDEO_QUALITY)) -> dict[str, Any]:
        return _video_state(track_id, get_or_404(track_id), quality)

    @app.post("/video/{track_id}/prepare")
    def video_prepare(track_id: int, quality: int = Query(ytstream.DEFAULT_VIDEO_QUALITY)) -> dict[str, Any]:
        t = get_or_404(track_id)
        q = ytstream.normalize_quality(quality)
        pick = _video_pick(t, q)
        # Done if it is the listener's own file or we already have this exact height.
        if pick is not None and (pick[1] is None or pick[1] == q):
            return _video_state(track_id, t, q)
        if (track_id, q) in video_busy:
            return _video_state(track_id, t, q)
        note = _video_note(t)
        if note and not note["url"]:
            video_errors[track_id] = NO_VIDEO  # checked lately: do not search again on every play
            return _video_state(track_id, t, q)
        video_errors.pop(track_id, None)
        video_busy.add((track_id, q))

        def _worker() -> None:
            try:
                found = _video_note(t) or _check_video(t)
                p = ytstream.fetch_video(_synced(t, found), video_dir, q) if found["url"] else None
                if p and p.exists():
                    tidy_storage()
                    bus.publish({"type": "video_ready", "track_id": track_id, "quality": q,
                                 "video_url": f"/api/video/{track_id}?q={q}"})
                elif pick is None:  # no copy at all: tell the stage to keep the visualizer
                    msg = NO_VIDEO
                    video_errors[track_id] = msg
                    bus.publish({"type": "video_error", "track_id": track_id, "error": msg})
            except Exception as exc:
                if pick is None:
                    msg = str(exc)[:180]
                    video_errors[track_id] = msg
                    bus.publish({"type": "video_error", "track_id": track_id, "error": msg})
                else:  # the HD upgrade failed: the copy we have keeps playing
                    log.warning("HD video upgrade %s@%sp failed: %s", track_id, q, exc)
            finally:
                video_busy.discard((track_id, q))

        threading.Thread(target=_worker, daemon=True, name=f"video-{track_id}-{q}").start()
        return _video_state(track_id, t, q)

    @app.get("/video/{track_id}")
    def video_stream(track_id: int, q: int = Query(ytstream.DEFAULT_VIDEO_QUALITY)):
        t = get_or_404(track_id)
        pick = _video_pick(t, q)
        if pick is None or not pick[0].exists():
            raise HTTPException(404, "video not ready for this track")
        path = pick[0]
        if pick[1] is not None:
            flac_cache.touch(path)  # just watched: the last one storage would clear
        media = _VIDEO_EXTS.get(path.suffix.lower(), "video/mp4")
        # Each height has its own URL, so the browser may cache a copy for good.
        return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=86400"})

    # ------------------------------------------------------------ set

    @app.post("/set/start")
    def set_start(body: SetBody) -> dict[str, Any]:
        state.vibe = body.vibe if body.vibe in rules.VIBES else "auto"
        state.phase = "warm-up" if state.vibe == "auto" else state.vibe
        state.played = 0
        state.phase_checked_at = 0
        state.started_at = time.time()
        state.steer.clear()
        state.set_id = db.new_set(state.vibe)
        bus.publish({"type": "set_started", "set_id": state.set_id, "vibe": state.vibe, "phase": state.phase})
        return {"set_id": state.set_id, "vibe": state.vibe, "phase": state.phase}

    @app.post("/set/vibe")
    def set_vibe(body: VibeBody) -> dict[str, Any]:
        if body.vibe not in rules.VIBES:
            raise HTTPException(400, f"vibe must be one of {rules.VIBES}")
        state.vibe = body.vibe
        if body.vibe != "auto":
            state.phase = body.vibe
        bus.publish({"type": "phase", "phase": state.phase, "vibe": state.vibe, "source": "user"})
        if order["active"] and order["shape"] == "auto":
            order_rebuild(None)
        return {"vibe": state.vibe, "phase": state.phase}

    # ------------------------------------------------------------ brain

    @app.post("/brain/next")
    async def brain_next(body: NextBody) -> dict[str, Any]:
        set_id = ensure_set()
        if body.vibe and body.vibe in rules.VIBES and body.vibe != state.vibe:
            state.vibe = body.vibe
            if body.vibe != "auto":
                state.phase = body.vibe
        library = db.get_tracks_full()
        if not library:
            raise HTTPException(409, "library is empty - scan your music folder first")
        current = db.get_track(body.current_id) if body.current_id else None
        if album_session["active"]:
            tids = album_session["track_ids"]
            if body.current_id is None:
                pos = min(album_session["index"], max(len(tids) - 1, 0))
            elif body.current_id in tids:
                pos = tids.index(body.current_id) + 1
            else:
                pos = album_session["index"]
            if pos >= len(tids) and album_session["pending"]:
                for _ in range(20):
                    await asyncio.sleep(0.4)
                    tids = album_session["track_ids"]
                    if pos < len(tids) or not album_session["pending"]:
                        break
            if pos >= len(tids):
                album_session["active"] = False
                bus.publish({"type": "album", **album_status()})
                raise HTTPException(409, "album complete")
            album_session["index"] = pos
            nxt = get_or_404(tids[pos])
            total = len(tids) + len(album_session["pending"])
            bus.publish({"type": "album", **album_status()})
            return {
                "track": {k: v for k, v in nxt.items() if k not in ("energy_bars", "vocal_bars", "downbeats")},
                "source": "album",
                "confidence": None,
                "reason": f"album track {pos + 1}/{total}",
                "fallback": None,
                "decision_ids": [],
                "phase": state.phase,
                "candidates": 1,
                "album_index": pos,
                "album_total": total,
                "album_mode": album_session["mode"],
            }
        set_history_limit = max(settings.recent_block, DAY_OF_SONGS)
        # Newest first: the frontend sends oldest-first, the database returns newest-first.
        recent = list(dict.fromkeys(list(reversed(body.history)) + db.recent_track_ids(set_id, set_history_limit)))
        if radio["active"]:
            pool = radio_pool()
            recent_ids = set(recent)
            hard_block = set(body.exclude) | ({current["id"]} if current else set())
            by_id_full = {t["id"]: t for t in library}
            blocked_tracks = ([current] if current else []) + [by_id_full[i] for i in (recent_ids | hard_block) if i in by_id_full]

            def _fresh_station(all_rows: list[dict[str, Any]], rpool: set[int]) -> list[dict[str, Any]]:
                bmap = {t["id"]: t for t in all_rows}
                btracks = ([current] if current else []) + [bmap[i] for i in (recent_ids | hard_block) if i in bmap]
                return rules.dedupe_tracks(
                    [t for t in all_rows if t["id"] in rpool and t["id"] not in recent_ids and t["id"] not in hard_block],
                    btracks,
                )

            fresh_tracks = _fresh_station(library, pool)
            threading.Thread(target=radio_fill, daemon=True, name="radio-fill").start()
            if not fresh_tracks and len(radio["ids"]) > len(pool) + len(radio["failed"]):
                # Wait up to 8s for parallel radio_fill workers to finish a station track.
                for _ in range(20):
                    await asyncio.sleep(0.4)
                    pool = radio_pool()
                    library = db.get_tracks_full()
                    fresh_tracks = _fresh_station(library, pool)
                    if fresh_tracks:
                        break
            if fresh_tracks:
                station_tracks = [t for t in library if t["id"] in pool]
                if current and 0 < len(fresh_tracks) <= 2:
                    if max((rules.transition_smoothness(current, t) for t in fresh_tracks), default=0) == 0:
                        compat = rules.dedupe_tracks(
                            [t for t in library if t["id"] not in pool and t["id"] not in recent_ids
                             and t["id"] not in hard_block and rules.transition_smoothness(current, t) >= 2],
                            blocked_tracks,
                        )
                        if compat:
                            station_tracks = station_tracks + compat[:4]
                library = station_tracks or library
            else:
                all_tracks = db.get_tracks_full()
                is_stream = radio.get("source") == "stream"
                same_src_fresh = rules.dedupe_tracks(
                    [t for t in all_tracks if (t.get("source") in ("youtube", "tiktok") if is_stream else t.get("source") == "audius")
                     and t["id"] not in recent_ids and t["id"] not in hard_block],
                    blocked_tracks,
                )
                any_fresh = rules.dedupe_tracks(
                    [t for t in all_tracks if t["id"] not in recent_ids and t["id"] not in hard_block],
                    blocked_tracks,
                )
                pool_repeat = [t for t in all_tracks if t["id"] in pool and t["id"] not in hard_block]
                same_src = [t for t in all_tracks if (t.get("source") in ("youtube", "tiktok") if is_stream else t.get("source") == "audius") and t["id"] not in hard_block]
                any_avail = [t for t in all_tracks if t["id"] not in hard_block]
                if same_src_fresh:
                    library = same_src_fresh
                elif any_fresh:
                    library = any_fresh
                elif pool_repeat:
                    library = pool_repeat
                elif same_src:
                    library = same_src
                elif any_avail:
                    library = any_avail
                else:
                    label = "YouTube/TikTok" if is_stream else "Audius"
                    raise HTTPException(409, f"{label} station warming up - preparing the next track")
        else:
            library = _library_pool(library, current)
            if mood_state["active"]:
                mood = moods.get(mood_state["id"])
                if mood:
                    library = moods.narrow(library, mood)
        # Listener requests narrow the crate first; never down to nothing.
        steering = state.steer.active and not body.switch
        steer_rules: list = []
        if steering:
            steer_rules = state.steer.effective(library, current)
            library = state.steer.apply(library, current)

        # Every 5 tracks in auto vibe, NQ DJ scores where the set should go next.
        if state.vibe == "auto" and state.played >= 5 and state.played - state.phase_checked_at >= 5:
            state.phase_checked_at = state.played
            last = [track_card(t) for t in (db.get_track(i) for i in db.recent_track_ids(set_id, 5)) if t]
            res = await brain.choose_phase(state.phase, state.played, last, set_id)
            state.phase = res["phase"]
            bus.publish({"type": "phase", "phase": state.phase, "vibe": state.vibe, "source": res["source"]})

        if order["active"] and not body.switch:
            picked = order_pick(current, body.exclude, recent)
            # Check the order pick against the rules apply() actually used: a rule it skipped
            # (because only the current track matched) must not veto the ordered track either.
            if picked and not (steering and not state.steer.accepts_with(steer_rules, picked["track"])):
                if steering:
                    state.steer.picked()
                return picked

        taste = db.taste()
        if body.switch and current:
            cands = rules.switch_candidates(current, library, recent, body.exclude)
            db.add_override(set_id, "switch_it_up", current["id"], "listener asked for a new direction")
        else:
            cands = rules.candidates(current, library, recent, body.exclude, limit=20, phase=state.phase, taste=taste)
        from app.brain import taste as taste_engine

        prof_summary = taste_engine.summarize_profile(taste.get("profile") or {})
        taste_text = "; ".join(filter(None, [
            ("favourite genres: " + ", ".join(f"{g} ({n} plays)" for g, n in taste["genres"])) if taste["genres"] else "",
            ("most played artists: " + ", ".join(f"{a} ({n})" for a, n in taste["artists"])) if taste["artists"] else "",
            prof_summary,
            ("often skips: " + ", ".join(str((db.get_track(i, full=False) or {}).get("title")) for i in list(taste["skipped"])[:5]))
            if taste["skipped"] else "",
        ]))
        if not cands:
            raise HTTPException(409, "no candidate tracks left")
        recent_rows = [db.get_track(i, full=False) for i in recent[:3]]
        last_cards = [track_card(t) for t in recent_rows if t]
        recent_artists = [str(t.get("artist") or "") for t in recent_rows if t and t.get("artist")]
        overrides = [
            f"{o['action']}: {o.get('artist') or ''} {o.get('title') or ''} {o.get('note') or ''}".strip()
            for o in db.recent_overrides(set_id)
        ]
        prof = crate_profile.get("data") or refresh_crate_profile(log_it=False)
        recent_energies = [float(h["energy"]) for h in db.history(set_id)[-4:] if h.get("energy") is not None]
        play_counts = db.play_counts()
        liked_ids = db.liked_ids()
        target_bpm = None
        if state.steer.focus and current and current.get("bpm"):
            focus_bpms = sorted(float(x["bpm"]) for x in library if genres.family(x) == state.steer.focus and x.get("bpm"))
            if focus_bpms:
                med = focus_bpms[len(focus_bpms) // 2]
                if abs(rules.bpm_ratio(current["bpm"], med) - 1) > 0.12:
                    target_bpm = med
        result = await brain.choose_next(
            current, cands,
            {"phase": state.phase, "vibe": state.vibe, "last_cards": last_cards, "overrides": overrides,
             "taste": taste, "taste_text": taste_text, "crate_profile": prof.get("summary"), "switch": body.switch,
             "recent_energies": recent_energies, "target_bpm": target_bpm, "tuner": state.tuner,
             "play_counts": play_counts, "liked_ids": liked_ids, "recent_artists": recent_artists},
            set_id,
        )
        t = result["track"]
        if steering:
            state.steer.picked()
        return {
            "track": {k: v for k, v in t.items() if k not in ("energy_bars", "vocal_bars", "downbeats")},
            "source": result["source"],
            "confidence": result["confidence"],
            "reason": result["reason"],
            "fallback": result.get("fallback"),
            "decision_ids": result["decision_ids"],
            "phase": state.phase,
            "candidates": len(cands),
        }

    @app.post("/brain/transition")
    async def brain_transition(body: TransitionBody) -> dict[str, Any]:
        set_id = ensure_set()
        a, b = get_or_404(body.from_id), get_or_404(body.to_id)
        if album_session["active"] and body.from_id in album_session["track_ids"] and body.to_id in album_session["track_ids"]:
            xf = float(album_session["crossfade_s"])
            dur_a = float(a.get("duration") or 180.0)
            bar_s = max(0.5, 4 * float(a.get("beat_period") or 0.5))
            bars = max(1, round(xf / bar_s)) if xf > 0 else 1
            return {
                "style": "smart_fade" if xf > 0 else "quick_cut",
                "bars": bars,
                "mix_out_s": round(max(0.0, dur_a - xf), 4),
                "mix_in_s": 0.0,
                "rate": 1.0,
                "out_bar": 0,
                "shifted_for_vocals": False,
                "notes": [f"album mode ({album_session['mode']}): native tempo & track order"],
                "tempo_ramp": None,
                "loop": None,
                "pre": None,
                "edit": None,
                "source": "rules",
                "confidence": None,
                "fallback": None,
                "decision_ids": [],
            }
        recent = [h["transition"] for h in db.history(set_id) if h.get("transition")][-3:]
        learned, explore = evolve.learned_for(db, b)
        params = evolve.params_for(db, b)
        return await brain.choose_transition(a, b, state.phase, set_id, body.start_s, state.mix_style, recent,
                                             state.flair, learned, rng, explore=explore, params=params)

    @app.post("/brain/alternatives")
    def brain_alternatives(body: AlternativesBody) -> list[dict[str, Any]]:
        """Other ways to do this mix (used when the pre-listen doesn't like the plan)."""
        a, b = get_or_404(body.from_id), get_or_404(body.to_id)
        params = evolve.params_for(db, b)
        options = [s for s in rules.style_options(a, b, state.phase, state.mix_style, state.flair) if s not in body.exclude]
        plans = []
        for style in options[: body.limit]:
            p = rules.plan_transition(a, b, style, start_s=body.start_s, mix_style=state.mix_style, flair=state.flair,
                                      phase=state.phase, params=params)
            plans.append({**p.to_dict(), "source": "rules", "confidence": None, "fallback": "pre-listen alternative"})
        return plans

    @app.post("/brain/prelisten")
    def brain_prelisten(body: PrelistenLogBody) -> dict[str, Any]:
        """Log what NQ DJ heard when it pre-listened to the next mix and close the EARS RSI loop."""
        parts = []
        if body.switched_from:
            parts.append(f"switched from {body.switched_from}")
        parts += body.fixes
        parts += [f"heard: {i}" for i in body.issues]
        saved = log_decision({
            "set_id": state.set_id, "kind": "prelisten", "source": "rules", "question": "pre-listen the next mix",
            "answer": f"{body.style} scored {body.score:.1f}/10", "confidence": round(body.score / 10, 3),
            "reason": "; ".join(parts) or "clean",
            "extra": {"beat_error_ms": body.beat_error_ms, "render_ms": body.render_ms, "key_consonance": body.key_consonance},
        })
        ref_tid = body.to_id or body.from_id or (db.last_play(state.set_id) or {}).get("track_id")
        ref_track = db.get_track(ref_tid, full=False) if ref_tid else None
        fam = genres.family(ref_track) if ref_track else None
        try:
            ears_res = evolve.learn_from_ears(
                db,
                fam,
                body.style,
                body.score,
                issues=body.issues,
                beat_error_ms=body.beat_error_ms,
                switched_from=body.switched_from,
                key_consonance=body.key_consonance,
                track_id=ref_tid,
                set_id=state.set_id,
            )
        except Exception as exc:  # noqa: BLE001 - the pre-listen log must land even if self-tuning fails
            log.warning("EARS learning failed: %s", exc)
            return {"decision_id": saved["id"], "ears_learning": None}
        run_self_check(state.set_id)
        bus.publish({"type": "evolution", **evolve.status(db)})
        return {"decision_id": saved["id"], "ears_learning": ears_res}

    @app.post("/brain/soundboard")
    def brain_soundboard(body: SoundboardLogBody) -> dict[str, Any]:
        """Log a manual or auto-DJ smart auto sampler trigger."""
        src = "user" if body.source == "user" else "jev"
        saved = log_decision({
            "set_id": state.set_id, "kind": "soundboard", "source": src,
            "question": "smart auto sampler",
            "answer": body.label, "confidence": 0.92 if src == "jev" else None,
            "reason": body.reason or ("manual pad hit" if src == "user" else "auto phrase hype"),
            "extra": {"pad": body.pad, "mode": body.mode, "track_id": body.track_id, "slice_s": body.slice_s},
        })
        return {"decision_id": saved["id"]}

    @app.post("/set/flair")
    def set_flair(body: FlairBody) -> dict[str, Any]:
        if body.flair not in rules.FLAIRS:
            raise HTTPException(400, f"flair must be one of {list(rules.FLAIRS)}")
        state.flair = body.flair
        bus.publish({"type": "flair", "flair": state.flair})
        return {"flair": state.flair}

    @app.post("/feedback")
    def feedback(body: FeedbackBody) -> dict[str, Any]:
        """Listener ratings. NQ DJ learns bounded preferences from these (never its own code or rules)."""
        if body.kind == "transition" and body.style not in rules.TRANSITION_BARS:
            raise HTTPException(400, "unknown transition style")
        if body.kind == "sampler" and not body.style:
            raise HTTPException(400, "sampler feedback requires style")
        note = body.note
        if note and note.strip().lower().startswith(evolve.AUTO_PREFIX):
            note = f"listener: {note}"  # a rating the listener gave is never mistaken for self-learning
        fid = db.add_feedback(state.set_id, body.kind, body.value, body.style, body.track_id, note)
        if body.kind == "transition":
            target_tid = body.track_id or (db.last_play(state.set_id) or {}).get("track_id")
            target_t = db.get_track(target_tid, full=False) if target_tid else None
            fam = genres.family(target_t) if target_t else None
            evolve.evolve_params(db, fam, body.value, body.style)
            run_self_check(state.set_id)
        log_decision({"set_id": state.set_id, "kind": "feedback", "source": "user", "question": body.kind,
                      "answer": ("fire" if body.value > 0 else "nah") + (f" on {body.style}" if body.style else ""),
                      "reason": body.note})
        return {"id": fid, "learned": db.learned_styles(), "sampler": db.learned_sampler()}

    @app.get("/set/tape")
    def set_tape(since: float, until: float) -> dict[str, Any]:
        """The mixes played between two moments: what a recording carries so it can teach them later."""
        rows = [r for r in (db.history(state.set_id) if state.set_id else []) if since <= r["started_at"] <= until]
        mixes = [{"style": r["transition"], "genre": r["genre"], "title": r["title"], "artist": r["artist"]}
                 for r in rows if r["transition"] in rules.TRANSITION_BARS]
        fams = {genres.family({"genre": m["genre"]}) for m in mixes} - {""}
        return {"v": 1, "id": f"{int(since)}-{int(until)}", "mixes": mixes,
                "params": {f: evolve.params_for(db, family=f) for f in sorted(fams)}}

    @app.post("/brain/learn-tape")
    def learn_tape(body: TapeBody) -> dict[str, Any]:
        """"Mix it like this": learn the moves and the feel of a recording made on this deck."""
        res = evolve.learn_from_tape(db, state.set_id, body.model_dump())
        if not res["mixes"] and not res["already"]:
            raise HTTPException(400, "there are no mixes in that recording to learn from")
        if not res["already"]:
            log_decision({"set_id": state.set_id, "kind": "feedback", "source": "user", "question": "learn from a recording",
                          "answer": f"{res['mixes']} mixes", "reason": ", ".join(res["styles"][:5])})
            bus.publish({"type": "evolution", **evolve.status(db)})
        return res

    @app.get("/learning")
    def learning() -> dict[str, Any]:
        prof = crate_profile.get("data") or refresh_crate_profile(log_it=False)
        return {"styles": db.learned_styles(), "sampler": db.learned_sampler(), "taste": db.taste(), "profile": prof}

    @app.post("/brain/train")
    def brain_train() -> dict[str, Any]:
        """Train NQ DJ and the rule engine on the listener's local music + YouTube/Audius crate."""
        ensure_set()
        prof = refresh_crate_profile(log_it=True)
        return {"ok": True, "profile": prof, "styles": db.learned_styles(), "sampler": db.learned_sampler()}

    mastery_cache: dict[str, Any] = {}

    @app.get("/brain/mastery")
    def brain_mastery() -> dict[str, Any]:
        """Unbiased craft scorecard for every genre family + cross-genre bridge evaluation."""
        from app.brain import trainer

        if not mastery_cache.get("report"):
            mastery_cache["report"] = trainer.evaluate_all_genres(db)
        return mastery_cache["report"]

    craft_cache: dict[str, Any] = {}
    training_lock = threading.Lock()  # one self-play run at a time: it is minutes of CPU and rewrites the priors

    @app.get("/brain/mix-craft")
    def brain_mix_craft() -> dict[str, Any]:
        """How smoothly NQ DJ mixes right now, graded by the mix craft critic on simulated pairs."""
        from app.brain import mixcraft

        if not craft_cache.get("report"):
            craft_cache["report"] = {**mixcraft.evaluate(n=600), "contexts": len(rules.load_mix_priors())}
        return craft_cache["report"]

    @app.post("/brain/train-mixing")
    def brain_train_mixing() -> dict[str, Any]:
        """Self-play mix craft training: practise thousands of transitions and learn the smoothest moves."""
        from app.brain import mixcraft

        if not training_lock.acquire(blocking=False):
            raise HTTPException(409, "mix craft training is already running")
        try:
            ensure_set()
            out = mixcraft.train(transitions=12000, rounds=3, log=lambda m: log.info("mix craft %s", m))
        finally:
            training_lock.release()
        report = {**out["after"], "before": out["before"], "contexts": out["contexts"], "transitions": out["transitions"]}
        report.pop("round", None)
        report.pop("practised", None)
        craft_cache["report"] = report
        log_decision({
            "set_id": state.set_id, "kind": "training", "source": "rules",
            "question": "smooth mix craft self-play",
            "answer": f"{report['smooth_pct']}% smooth, critic {report['score']:+.2f} over {out['contexts']} situations",
            "reason": f"practised {out['transitions']} transitions; was {out['before']['smooth_pct']}% smooth",
        })
        return report

    @app.post("/brain/train-all-genres")
    def brain_train_all_genres() -> dict[str, Any]:
        """Run unbiased self-training loop across every genre until target perfection."""
        from app.brain import trainer

        ensure_set()
        report = trainer.run_training_loop(db, max_rounds=3, target_score=95.0)
        mastery_cache["report"] = report
        log_decision({
            "set_id": state.set_id, "kind": "training", "source": "rules",
            "question": f"unbiased {len(genres.PROFILES)}-genre training loop",
            "answer": f"{report['perfect_genres']}/{report['total_genres']} genres >= 95% ({report['overall_score']}% avg)",
            "reason": f"Cross-genre bridge: {report['cross_genre_score']}%; rounds={report['rounds']}",
        })
        bus.publish({"type": "evolution", **evolve.status(db)})
        return report

    @app.post("/sampler/train")
    def sampler_train() -> dict[str, Any]:
        """Mine crate hooks and train smart auto sampler priors."""
        ensure_set()
        res = db.train_sampler()
        crate_profile["data"] = db.train_crate_profile()
        log_decision({
            "set_id": state.set_id, "kind": "training", "source": "rules",
            "question": "train smart auto sampler",
            "answer": f"Trained sampler on {len(res['sampler_bank'])} crate hooks",
            "reason": f"{len(res['learned_sampler'])} pad/mode weights learned",
        })
        return {
            "ok": True, "sampler": res["learned_sampler"],
            "bank": res["sampler_bank"], "profile": crate_profile["data"],
        }

    @app.get("/sampler/status")
    def sampler_status() -> dict[str, Any]:
        prof = crate_profile.get("data") or refresh_crate_profile(log_it=False)
        return {"sampler": db.learned_sampler(), "bank": prof.get("sampler_bank", [])}

    @app.post("/sampler/pick")
    def sampler_pick(body: SamplerPickBody) -> dict[str, Any]:
        """Choose a crate song + its best hook/sample window for Smart Song Sample (Auto)."""
        def _format_pick(item: dict[str, Any], win: dict[str, Any]) -> dict[str, Any]:
            return {
                "track_id": item["track_id"], "title": item["title"], "artist": item["artist"],
                "bpm": item["bpm"], "camelot": item["camelot"], "best_pad": item["best_pad"],
                "best_mode": item["best_mode"], "slice_s": item["slice_s"],
                "hook_in_s": win["in_s"], "hook_out_s": win["out_s"], "dur_s": 8.0, "score": item["score"],
            }

        current = db.get_track(body.current_id) if body.current_id else None
        if body.track_id is not None:
            t = get_or_404(body.track_id)
            win = rules.smart_song_sample_window(t)
            items = db.mine_sampler_bank([t], limit=1)
            item = items[0] if items else {
                "track_id": t["id"], "title": t.get("title") or "", "artist": t.get("artist") or "",
                "bpm": round(float(t.get("bpm") or 115.0), 1), "camelot": t.get("camelot") or "",
                "best_pad": "beat_chunk", "best_mode": body.mode or "chop",
                "slice_s": win["hook_s"], "score": 0.5,
            }
            return _format_pick(item, win)

        cands = [
            t for t in db.get_tracks_full()
            if t.get("bpm") and (t.get("duration") or 0) <= rules.MAX_TRACK_SECONDS and t["id"] != body.current_id
        ]
        if not cands:
            if current and current.get("bpm"):
                cands = [current]
            else:
                raise HTTPException(409, "no analysed tracks available to sample")
        bank = db.mine_sampler_bank(cands, limit=min(len(cands), 24))
        if not bank:
            raise HTTPException(409, "no analysed tracks available to sample")
        by_id = {t["id"]: t for t in cands}
        weights = db.learned_sampler()
        scored = sorted(
            bank,
            key=lambda item: -(
                item["score"]
                + (rules.transition_smoothness(current, by_id[item["track_id"]]) * 0.35 if current else 0.0)
                + weights.get(item["best_pad"], {}).get("bonus", 0.0)
                + weights.get(f"mode:{item['best_mode']}", {}).get("bonus", 0.0)
            ),
        )
        chosen = rng.choice(scored[:3])
        win = rules.smart_song_sample_window(by_id[chosen["track_id"]])
        return _format_pick(chosen, win)

    @app.get("/brain/profile")
    def brain_profile() -> dict[str, Any]:
        return crate_profile.get("data") or refresh_crate_profile(log_it=False)

    @app.post("/learning/reset")
    def learning_reset() -> dict[str, Any]:
        db.reset_learning()
        log_decision({"set_id": state.set_id, "kind": "feedback", "source": "user", "question": "reset",
                      "answer": "learning reset", "reason": "listener cleared NQ DJ's learned move preferences"})
        return {"styles": {}, "sampler": {}}

    @app.post("/set/mix-style")
    def set_mix_style(body: MixStyleBody) -> dict[str, Any]:
        if body.mix_style not in rules.MIX_STYLES:
            raise HTTPException(400, f"mix_style must be one of {list(rules.MIX_STYLES)}")
        state.mix_style = body.mix_style
        bus.publish({"type": "mix_style", "mix_style": state.mix_style})
        return {"mix_style": state.mix_style}

    @app.post("/brain/override")
    def brain_override(body: OverrideBody) -> dict[str, Any]:
        if body.action in SERVER_ONLY_OVERRIDES:
            raise HTTPException(400, f"{body.action} is recorded by the booth itself")
        set_id = ensure_set()
        oid = db.add_override(set_id, body.action, body.track_id, body.note)
        t = db.get_track(body.track_id, full=False) if body.track_id else None
        saved = log_decision({
            "set_id": set_id, "kind": "override", "source": "user", "question": body.action,
            "answer": f"{t['artist']} - {t['title']}" if t else None, "reason": body.note,
        })
        out: dict[str, Any] = {"id": oid, "decision_id": saved["id"]}
        learned = learn_from_quick_skip(set_id, body.action, body.track_id)
        if learned:
            out["learned"] = learned
        read = crowd_read(set_id, body.action, t)
        if read:
            out.update(read)
        return out

    def set_recap() -> dict[str, Any]:
        hist = db.history(state.set_id) if state.set_id else []
        start = hist[0]["started_at"] if hist else state.started_at
        loved = [str((db.get_track(i, full=False) or {}).get("title") or "") for i in db.loved_track_ids(state.set_id)]
        return recap.recap(hist, int((time.time() - start) // 60), [x for x in loved if x])

    @app.get("/set/recap")
    def set_recap_get() -> dict[str, Any]:
        return set_recap()

    SKIP_ACTIONS = ("veto", "pick_another", "mix_now")
    QUICK_SKIP_S = 45.0       # cut within this long after a mix landed: the mix (or the pick) missed
    PLAYED_THROUGH_S = 90.0   # left playing at least this long: the mix worked

    quick_skip_lock = threading.Lock()

    def learn_from_quick_skip(set_id: int, action: str, track_id: int | None) -> dict[str, Any] | None:
        """Auto training: the listener cutting the live track seconds after the DJ mixed it in
        counts as a soft "nah" on that move, and as a skip in the taste memory."""
        if action != "mix_now" or not track_id:
            return None
        live = db.last_play(set_id)
        if not live or live["track_id"] != track_id or time.time() - live["started_at"] > QUICK_SKIP_S:
            return None
        with quick_skip_lock:  # check and mark in one step, so two quick presses can't both count
            if db.has_override(set_id, track_id, live["started_at"], "quick_skip"):
                return None  # one penalty per play, however many times mix-now is pressed
            db.add_override(set_id, "quick_skip", track_id, "cut within seconds of the mix")
        style = live.get("transition")
        if style not in rules.TRANSITION_BARS:
            return None
        db.add_feedback(set_id, "transition", -0.5, style, track_id, "auto: skipped soon after the mix")
        run_self_check(set_id)
        log_decision({"set_id": set_id, "kind": "feedback", "source": "auto", "question": "transition",
                      "answer": f"nah on {style}", "reason": "listener skipped within seconds of the mix"})
        return {"style": style, "value": -0.5}

    def learn_from_played_through(set_id: int, played_s: float | None = None,
                                  played_track_id: int | None = None) -> None:
        """Auto training: a track the listener let run is a soft "fire" on the move that brought it in.
        Uses the playing time the booth reports (pauses left out) when it names the track on air,
        never more than the clock allows; otherwise the time since it started."""
        prev = db.last_play(set_id)
        if not prev or prev.get("transition") not in rules.TRANSITION_BARS:
            return
        wall = time.time() - prev["started_at"]
        if played_s is None:
            ran = wall
        elif played_track_id is not None and played_track_id != prev["track_id"]:
            return  # a stale or mismatched report: it is not about the mix on air
        else:
            ran = min(played_s, wall)  # a report never claims more than the clock allows
        if ran < PLAYED_THROUGH_S:
            return
        if db.skipped_since(set_id, prev["track_id"], prev["started_at"]):
            return
        db.add_feedback(set_id, "transition", 0.2, prev["transition"], prev["track_id"], "auto: played through")
        prev_t = db.get_track(prev["track_id"], full=False)
        evolve.evolve_params(db, genres.family(prev_t) if prev_t else None, 0.2, prev["transition"])
        run_self_check(set_id)

    def run_self_check(set_id: int | None) -> None:
        """Self-improvement: every few scored mixes, keep what the DJ taught itself or roll it back."""
        verdict = evolve.self_check(db)
        if not verdict:
            return
        log_decision({"set_id": set_id, "kind": "self_check", "source": "auto", "question": "did the last mixes land",
                      "answer": verdict["verdict"], "reason": verdict["note"]})
        bus.publish({"type": "evolution", **evolve.status(db)})

    @app.get("/brain/evolution")
    def brain_evolution() -> dict[str, Any]:
        return evolve.status(db)

    @app.get("/brain/params")
    def brain_params() -> dict[str, Any]:
        return {
            "defaults": evolve.DEFAULT_PARAMS,
            "bounds": evolve.PARAM_BOUNDS,
            "genres": evolve.all_evolved_params(db),
        }

    @app.post("/brain/params/reset")
    def brain_params_reset() -> dict[str, Any]:
        evolve.reset_params(db)
        st = evolve.status(db)
        bus.publish({"type": "evolution", **st})
        return {"ok": True, "genres": st["params"]}

    @app.post("/brain/evolution/reset")
    def brain_evolution_reset() -> dict[str, Any]:
        db.forget_self_learning()
        log_decision({"set_id": state.set_id, "kind": "feedback", "source": "user", "question": "reset",
                      "answer": "self-learning reset", "reason": "listener cleared what NQ DJ taught itself"})
        return evolve.status(db)

    def crowd_read(set_id: int, action: str, t: dict[str, Any] | None) -> dict[str, Any] | None:
        """Reading the room: two skips of the same genre in a row and the DJ moves on from it by itself,
        and says so. A genre the listener asked for is never dropped this way."""
        if action not in SKIP_ACTIONS or not t:
            return None
        fam = genres.family(t)
        if not fam or fam in state.steer.avoid or fam == state.steer.focus:
            return None
        skipped = [o for o in db.recent_overrides(set_id, 9) if o["action"] in SKIP_ACTIONS and o.get("track_id")]
        fams = [genres.family(db.get_track(o["track_id"], full=False)) for o in skipped[:3]]
        if fams.count(fam) < 2:
            return None
        state.steer.update(fam, "less")
        db.add_override(set_id, "crowd_read", t["id"], f"two {fam} skips: moving off {fam}")
        bus.publish({"type": "steer", **state.steer.to_dict()})
        say = voice_commands.crowd_read_line(fam, voice.listener, rng)
        log_decision({"set_id": set_id, "kind": "crowd_read", "source": "rules", "question": "listener skips",
                      "answer": f"less {fam}", "reason": say})
        return {"steer": state.steer.to_dict(), "say": say}

    @app.get("/taste")
    def taste() -> dict[str, Any]:
        t = db.taste()
        return {"genres": t["genres"], "artists": t["artists"], "skipped": len(t["skipped"])}

    @app.get("/decisions")
    def decisions(limit: int = 100, set_id: int | None = None) -> list[dict[str, Any]]:
        return db.list_decisions(limit, set_id)

    # ------------------------------------------------------------ history

    @app.post("/history/played")
    def history_played(body: PlayedBody) -> dict[str, Any]:
        set_id = ensure_set()
        learn_from_played_through(set_id, body.prev_played_s, body.prev_track_id)
        hid = db.add_history(set_id, body.track_id, body.transition, body.source, state.phase)
        state.played += 1
        bus.publish({"type": "played", "track_id": body.track_id, "played": state.played})
        if radio["active"]:
            threading.Thread(target=radio_fill, daemon=True, name="radio-fill").start()
        return {"id": hid, "played": state.played}

    @app.get("/history")
    def history(set_id: int | None = None) -> list[dict[str, Any]]:
        sid = set_id or state.set_id
        return db.history(sid) if sid else []

    @app.get("/history/export")
    def history_export(format: str = Query("json", pattern="^(json|txt)$"), set_id: int | None = None):
        sid = set_id or state.set_id
        rows = db.history(sid) if sid else []
        if not rows:
            raise HTTPException(404, "no set history yet")
        start = rows[0]["started_at"]

        def name_of(r: dict[str, Any]) -> str:
            # A track removed from the crate since it played has no title/artist any more.
            title = r["title"] or f"(removed track #{r['track_id']})"
            return f"{r['artist']} - {title}" if r["artist"] else title

        if format == "json":
            payload = {
                "set_id": sid,
                "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "tracks": [
                    {**{k: r[k] for k in ("track_id", "title", "artist", "bpm", "camelot", "energy", "genre",
                                          "transition", "source", "phase")},
                     "offset_s": round(r["started_at"] - start, 1)}
                    for r in rows
                ],
                "decisions": db.list_decisions(1000, sid),
            }
            return PlainTextResponse(json.dumps(payload, indent=2), media_type="application/json",
                                     headers={"Content-Disposition": f'attachment; filename="nqdj-set-{sid}.json"'})
        lines = [f"NQ DJ set #{sid} - {time.strftime('%Y-%m-%d %H:%M', time.localtime(start))}", ""]
        for i, r in enumerate(rows, 1):
            off = int(r["started_at"] - start)
            tempo = f"{r['bpm']:.0f} BPM" if r["bpm"] else "? BPM"
            lines.append(f"{i:02d}. [{off // 3600:d}:{off % 3600 // 60:02d}:{off % 60:02d}] {name_of(r)}  "
                         f"({tempo}, {r['camelot'] or '?'})  via {r['transition'] or 'start'}")
        return PlainTextResponse("\n".join(lines) + "\n",
                                 headers={"Content-Disposition": f'attachment; filename="nqdj-set-{sid}.txt"'})

    # ------------------------------------------------------------ voice

    @app.post("/voice/line")
    async def voice_line(body: VoiceBody) -> dict[str, Any]:
        nxt = get_or_404(body.next_id)
        cur = db.get_track(body.current_id, full=False) if body.current_id else None
        mode = body.mode if body.mode in ("intro", "next", "switch", "ident", "album_intro", "album_mid", "album_outro") else "next"
        album = nxt.get("album")
        if not album and voice.groq_key and mode != "ident":  # only a written line can use it
            album = await asyncio.to_thread(song_facts.album_of, spoken_title(nxt["title"]), nxt["artist"] or "")
        res = await voice.line({
            "next_title": nxt["title"], "next_artist": nxt["artist"], "next_genre": nxt["genre"],
            "next_album": album, "next_energy": nxt.get("energy"),
            "next_bpm": nxt["bpm"] or 0, "next_key": nxt.get("camelot"),
            "current_title": cur["title"] if cur else None,
            "current_bpm": (cur or {}).get("bpm"), "current_key": (cur or {}).get("camelot"),
            "energy_delta": (nxt.get("energy") or 0.5) - (cur.get("energy") or 0.5) if cur else None,
            "phase": state.phase, "played": state.played, "mode": mode, "persona": state.persona,
        })
        log_decision({"set_id": state.set_id, "kind": "voice", "source": res["source"],
                      "question": "DJ voice line", "answer": res["text"]})
        return res

    # ------------------------------------------------------------ listener profile + voice mode

    @app.get("/profile")
    def profile_get() -> dict[str, Any]:
        return {"name": voice.listener, "needs_name": not voice.listener}

    @app.post("/profile")
    async def profile_set(body: ProfileBody) -> dict[str, Any]:
        """NQ DJ asks who is listening; the answer is remembered on this machine."""
        name = clean_name(body.name)
        if not name:
            raise HTTPException(400, "that name has no letters in it")
        db.set_setting("listener_name", name)
        voice.listener = name
        bus.publish({"type": "profile", "name": name})
        hello = voice_commands.reply({"action": "set_name", "name": name}, name, rng)
        greeting = await voice.say(hello) if body.speak else {"text": hello, "source": "template", "audio_url": None}
        return {"name": name, "needs_name": False, "reply": greeting}

    @app.post("/voice/transcribe")
    async def voice_transcribe(file: UploadFile = File(...)) -> dict[str, Any]:
        """Speech to text for voice mode (works in the desktop app, where browsers' own
        speech recognition is not available)."""
        data = await file.read(8 << 20)
        if len(data) < 800:
            raise HTTPException(400, "that recording was too short - hold the button while you talk")
        try:
            text = await asyncio.to_thread(voice.transcribe, data, _safe_name(file.filename or "speech.webm"))
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502, f"could not understand the recording: {str(exc)[:160]}") from exc
        return {"text": text}

    @app.post("/voice/command")
    async def voice_command(body: CommandBody) -> dict[str, Any]:
        """Voice mode: instant command parsing + conversational MC fallback for open-ended talk."""
        ensure_set()
        current = db.get_track(body.current_id, full=False) if body.current_id else None
        tracks_list = db.list_tracks()
        cmd = voice_commands.parse(body.text, tracks_list, current)
        user_msg = db.add_chat(state.set_id, "user", body.text)
        bus.publish({"type": "chat", "message": user_msg})
        chips: list[str] = []

        # "I'm feeling lit" / "in the mood for something chill" / "24hr mode": start 24HR mood mode.
        if cmd["action"] in ("unknown", "set_name") and MOOD_TALK.search(body.text.lower()):
            _mid, mconf = moods.match_text(body.text)
            if mconf > 0 or "24" in body.text:
                started = await mood_start(MoodBody(text=body.text))
                res = await voice.say(started["message"]) if body.speak else {
                    "text": started["message"], "source": "template", "audio_url": None}
                return {
                    "action": "mood", "mood": started["mood"], "mood_source": started["source"],
                    "first_track_id": started["first_track_id"], "radio": started["radio"], "order": started["order"],
                    "heard": body.text, "reply": res, "steer": state.steer.to_dict(), "chips": ["Switch it up", "Change mood"],
                    "tuner": state.tuner, "persona": state.persona, "album": album_status(),
                }

        def _match_album(query: str) -> dict[str, Any] | None:
            q_low = (query or "").strip().lower()
            if not q_low:
                return None
            albs = db.list_albums()
            for a in albs:
                if q_low in a["title"].lower() or q_low in a["artist"].lower():
                    return a
            q_toks = [w for w in q_low.split() if len(w) >= 2]
            for a in albs:
                blob = f"{a['title']} {a['artist']}".lower()
                if q_toks and all(w in blob for w in q_toks):
                    return a
            return None

        if cmd["action"] == "unknown":
            dna = db.taste_dna()
            ctx = {
                "listener": voice.listener,
                "persona": state.persona,
                "now_playing": {"title": current.get("title"), "artist": current.get("artist"),
                                "album": current.get("album"), "genre": current.get("genre")} if current else None,
                "next_up": (db.get_track(body.next_id, full=False) or {}).get("title") if body.next_id else None,
                "album_session": album_status() if album_session["active"] else None,
                "set_phase": state.phase,
                "tuner": state.tuner,
                "steer": state.steer.to_dict(),
                "recent_tracks": [h.get("title") for h in db.history(state.set_id)[-6:] if h.get("title")],
                "taste_dna": {"top_genres": dna["top_genres"][:4], "top_artists": dna["top_artists"][:4]},
                "available_albums": [{"title": a["title"], "artist": a["artist"]} for a in db.list_albums()[:10]],
                "available_genres": sorted({t.get("genre") for t in tracks_list if t.get("genre")})[:12],
                "history": db.list_chat(12),
            }
            mc = await asyncio.to_thread(mc_chat.respond, body.text, ctx)
            mc_act = mc["action"]
            params = mc.get("params") or {}
            chips = mc.get("chips") or []
            cmd = {"action": mc_act}
            if mc_act == "steer":
                state.steer.update(params.get("genre"), params.get("mode", "more"), params.get("mood"), params.get("tempo"))
                db.add_override(state.set_id, "steer", body.current_id, state.steer.describe())
                bus.publish({"type": "steer", **state.steer.to_dict()})
            elif mc_act == "vibe" and params.get("vibe") in rules.VIBES:
                state.vibe = params["vibe"]
                state.phase = "build" if state.vibe == "auto" else state.vibe
                cmd["vibe"] = state.vibe
                bus.publish({"type": "phase", "phase": state.phase, "vibe": state.vibe, "source": "user"})
            elif mc_act == "tuner" and params.get("tuner") in ("balanced", "familiar", "discovery", "deep_cuts"):
                state.tuner = params["tuner"]
                cmd["tuner"] = state.tuner
                bus.publish({"type": "tuner", "tuner": state.tuner})
            elif mc_act == "persona" and params.get("persona") in ("auto", "mc", "host", "crate_digger", "chill"):
                state.persona = params["persona"]
                cmd["persona"] = state.persona
                bus.publish({"type": "persona", "persona": state.persona})
            elif mc_act == "play_track" and params.get("query"):
                cmd = voice_commands.request(str(params["query"]), tracks_list, current)
            elif mc_act == "play_album" and params.get("query"):
                alb = _match_album(str(params["query"]))
                if alb:
                    mode_p = params.get("mode") if params.get("mode") in ("purist", "party") else "party"
                    start_local_album([t["id"] for t in alb["tracks"]], alb["title"], alb["artist"], mode_p)
                    cmd.update(album=alb["title"], track_id=alb["tracks"][0]["id"], mode=mode_p)
                else:
                    cmd["action"] = "chat"
            elif mc_act == "love" and current:
                loved = db.get_track(current["id"], full=False) or {}
                if not loved.get("liked"):  # "love" only ever turns the heart on
                    loved = db.toggle_like(current["id"]) or loved
                bus.publish({"type": "like", "track_id": current["id"], "liked": bool(loved.get("liked"))})
                cmd["track_id"] = current["id"]
            text = mc["reply"]
        else:
            if cmd["action"] == "set_name":
                db.set_setting("listener_name", cmd["name"])
                voice.listener = cmd["name"]
                bus.publish({"type": "profile", "name": cmd["name"]})
            elif cmd["action"] == "vibe":
                state.vibe = state.phase = cmd["vibe"]
                bus.publish({"type": "phase", "phase": state.phase, "vibe": state.vibe, "source": "user"})
                if order["active"] and order["shape"] == "auto":
                    order_rebuild(None)
            elif cmd["action"] == "steer":
                state.steer.update(cmd.get("genre"), cmd.get("mode"), cmd.get("mood"), cmd.get("tempo"))
                db.add_override(state.set_id, "steer", body.current_id, state.steer.describe())
                bus.publish({"type": "steer", **state.steer.to_dict()})
            elif cmd["action"] == "steer_clear":
                state.steer.clear()
                bus.publish({"type": "steer", **state.steer.to_dict()})
            elif cmd["action"] == "whats_next":
                nxt = db.get_track(body.next_id, full=False) if body.next_id else None
                if nxt:
                    cmd.update(title=nxt.get("title"), artist=nxt.get("artist"), track_id=nxt["id"])
            elif cmd["action"] == "why_this":
                why = next((d for d in db.list_decisions(20, state.set_id) if d["kind"] == "next_track" and d.get("reason")), None)
                if why:
                    cmd["reason"] = str(why["reason"]).strip().rstrip(".")[:240]
            elif cmd["action"] == "set_time":
                cmd.update(minutes=int((time.time() - state.started_at) // 60), played=state.played)
            elif cmd["action"] == "recap":
                cmd.update(set_recap())
            elif cmd["action"] == "love" and cmd.get("track_id"):
                db.add_feedback(state.set_id, "track", 1.0, None, cmd["track_id"], "listener loved it")
            elif cmd["action"] == "play_album":
                alb = _match_album(cmd.get("query") or "")
                if alb:
                    start_local_album([t["id"] for t in alb["tracks"]], alb["title"], alb["artist"], cmd.get("mode", "purist"))
                    cmd.update(album=alb["title"], track_id=alb["tracks"][0]["id"])
                else:
                    cmd["action"] = "album_not_found"
            elif cmd["action"] == "album_mode" and album_session["active"]:
                album_session["mode"] = cmd.get("mode", "purist")
                bus.publish({"type": "album", **album_status()})
            elif cmd["action"] == "album_stop" and album_session["active"]:
                album_session.update({"active": False, "title": None, "artist": None, "track_ids": [], "pending": [], "index": 0})
                bus.publish({"type": "album", **album_status()})
            elif cmd["action"] == "tuner":
                state.tuner = cmd["tuner"]
                bus.publish({"type": "tuner", "tuner": state.tuner})
            elif cmd["action"] == "persona":
                state.persona = cmd["persona"]
                bus.publish({"type": "persona", "persona": state.persona})
            elif cmd["action"] == "reload":
                record_booth_event("reload")
            elif cmd["action"] == "roulette":
                r_res = spin_roulette()
                cmd["roulette"] = r_res
            text = voice_commands.reply(cmd, voice.listener, rng)

        dj_msg = db.add_chat(state.set_id, "dj", text, action=cmd["action"], chips=chips)
        bus.publish({"type": "chat", "message": dj_msg})
        res = await voice.say(text) if body.speak else {"text": text, "source": "template", "audio_url": None}
        log_decision({"set_id": state.set_id, "kind": "voice_cmd", "source": "user", "question": body.text[:200],
                      "answer": cmd["action"], "reason": text})
        return {
            **cmd, "heard": body.text, "reply": res, "steer": state.steer.to_dict(),
            "chips": chips, "tuner": state.tuner, "persona": state.persona, "album": album_status(),
        }

    @app.get("/voice/chat")
    def voice_chat_history(limit: int = Query(40, ge=1, le=100)) -> list[dict[str, Any]]:
        return db.list_chat(limit)

    @app.delete("/voice/chat")
    def voice_chat_clear() -> dict[str, Any]:
        db.clear_chat()
        return {"ok": True}

    @app.post("/brain/proactive")
    async def brain_proactive(body: ProactiveBody) -> dict[str, Any]:
        ensure_set()
        cur = db.get_track(body.current_id, full=False) if body.current_id else None
        prev = db.get_track(body.previous_id, full=False) if body.previous_id else None
        hist = db.history(state.set_id)
        recent_energies = [float(h["energy"]) for h in hist[-5:-1] if h.get("energy") is not None]
        res = proactive.evaluate({
            "played": state.played,
            "listener": voice.listener,
            "current": cur,
            "previous": prev,
            "album": album_status(),
            "phase": state.phase,
            "recent_energies": recent_energies,
            "loved_in_set": len(db.loved_track_ids(state.set_id)),
        })
        audio_res = None
        if res["should_speak"] and res["text"]:
            dj_msg = db.add_chat(state.set_id, "dj", res["text"], action=res["trigger"], chips=res["chips"])
            bus.publish({"type": "chat", "message": dj_msg})
            log_decision({"set_id": state.set_id, "kind": "proactive", "source": "jev" if brain.online else "rules",
                          "question": res["trigger"], "answer": res["text"]})
            if body.speak:
                audio_res = await voice.say(res["text"])
        return {**res, "audio": audio_res}

    def spin_roulette() -> dict[str, Any]:
        ensure_set()
        lib = db.get_tracks_full()
        fams = sorted({genres.family(t) for t in lib if genres.family(t)})
        options: list[dict[str, Any]] = [
            {"id": "peak_surge", "label": "PEAK DOUBLE-DROP SURGE", "detail": "High-energy peak mode with turnt transitions",
             "vibe": "peak", "tuner": "balanced", "mix_style": "quick", "steer_genre": None, "steer_mood": None},
            {"id": "dark_tunnel", "label": "DARK MINOR TUNNEL", "detail": "Moody minor-key groove locked for the next 3",
             "vibe": "build", "tuner": "balanced", "mix_style": "club", "steer_genre": None, "steer_mood": "dark"},
            {"id": "discovery_dig", "label": "FRESH DISCOVERY DIG", "detail": "Zero-play cuts and hidden crate corners",
             "vibe": "build", "tuner": "discovery", "mix_style": "auto", "steer_genre": None, "steer_mood": "bright"},
            {"id": "sample_blitz", "label": "HOOK-TO-HOOK SAMPLE BLITZ", "detail": "Fast hook-only jumps across the crate",
             "vibe": "peak", "tuner": "balanced", "mix_style": "sample", "steer_genre": None, "steer_mood": None},
            {"id": "deep_afterhours", "label": "DEEP CUTS AFTERHOURS", "detail": "Unrushed deep cuts with smooth studio blends",
             "vibe": "cool-down", "tuner": "deep_cuts", "mix_style": "club", "steer_genre": None, "steer_mood": "dark"},
        ]
        if fams:
            pick_fam = rng.choice(fams)
            options.append({
                "id": f"genre_flip_{pick_fam}", "label": f"GENRE FLIP: {pick_fam.upper()}",
                "detail": f"Locking the booth onto {pick_fam} right now",
                "vibe": "build", "tuner": "balanced", "mix_style": "auto", "steer_genre": pick_fam, "steer_mood": None,
            })
        pool = [o for o in options if o["id"] != state.last_roulette] or options
        chosen = rng.choice(pool)
        state.last_roulette = chosen["id"]
        album_session["active"] = False
        bus.publish({"type": "album", **album_status()})
        state.vibe = chosen["vibe"]
        state.phase = "build" if chosen["vibe"] == "auto" else chosen["vibe"]
        state.tuner = chosen["tuner"]
        state.mix_style = chosen["mix_style"]
        state.steer.clear()
        if chosen.get("steer_genre"):
            state.steer.update(genre=chosen["steer_genre"], mode="more")
        if chosen.get("steer_mood"):
            state.steer.update(mood=chosen["steer_mood"])
        bus.publish({"type": "phase", "phase": state.phase, "vibe": state.vibe, "source": "user"})
        bus.publish({"type": "tuner", "tuner": state.tuner})
        bus.publish({"type": "mix_style", "mix_style": state.mix_style})
        bus.publish({"type": "steer", **state.steer.to_dict()})

        def _bump(s: dict[str, Any]) -> None:
            s["total_roulettes"] = int(s.get("total_roulettes", 0)) + 1

        db.update_booth_stats(_bump)
        mom = record_booth_event("hype_tap")
        mc_line = f"Vibe Roulette landed on {chosen['label']}: {chosen['detail']}."
        dj_msg = db.add_chat(state.set_id, "dj", mc_line, action="roulette", chips=["Mix now", "Spin again"])
        bus.publish({"type": "chat", "message": dj_msg})
        return {**chosen, "steer": state.steer.to_dict(), "mc_line": mc_line, "momentum": mom}

    @app.post("/brain/choices")
    def brain_choices(body: ChoicesBody) -> list[dict[str, Any]]:
        if album_session["active"]:
            return []
        set_id = ensure_set()
        library = db.get_tracks_full()
        if not library:
            return []
        current = db.get_track(body.current_id) if body.current_id else None
        if radio["active"]:
            pool_ids = radio_pool()
            station = [t for t in library if t["id"] in pool_ids]
            if station:
                library = station
        else:
            library = _library_pool(library, current)
        if state.steer.active:
            library = state.steer.apply(library, current)
        recent = list(dict.fromkeys(list(reversed(body.history)) + db.recent_track_ids(set_id, max(settings.recent_block, DAY_OF_SONGS))))
        return rules.pick_three_choices(
            current, library, recent, phase=state.phase, exclude_ids=body.exclude,
            taste=db.taste(), tuner=state.tuner, play_counts=db.play_counts(), liked_ids=db.liked_ids(),
        )

    @app.get("/booth/momentum")
    def booth_momentum() -> dict[str, Any]:
        return momentum_status()

    @app.post("/booth/event")
    def booth_event(body: BoothEventBody) -> dict[str, Any]:
        ensure_set()
        res = record_booth_event(body.kind, body.score, body.style, body.detail)
        if body.kind == "reload":
            msg = db.add_chat(state.set_id, "dj", "PULL IT UP! Running that drop back right now.", action="reload", chips=["Hype!", "Mix now"])
            bus.publish({"type": "chat", "message": msg})
        for m in res.get("newly_unlocked") or []:
            msg = db.add_chat(state.set_id, "dj", f"Unlocked: {m['label']}! Rank: {res['rank']}.", action="milestone", chips=["Keep going"])
            bus.publish({"type": "chat", "message": msg})
        return res

    @app.post("/booth/roulette")
    def booth_roulette() -> dict[str, Any]:
        return spin_roulette()

    @app.post("/voice/say")
    async def voice_say(body: SayBody) -> dict[str, Any]:
        """Audio for a line NQ DJ already decided to say. Kept apart from /voice/command so the
        action runs at once and the voice follows, instead of the action waiting on speech synthesis."""
        return await voice.say(DJVoice.clean(body.text) or "Sharp.")

    @app.get("/voice/audio/{name}")
    def voice_audio(name: str) -> FileResponse:
        if not name.endswith(".wav") or "/" in name or "\\" in name or ".." in name:
            raise HTTPException(400, "bad name")
        path = settings.voice_dir / name
        if not path.exists():
            raise HTTPException(404, "not found")
        return FileResponse(path, media_type="audio/wav")

    # ------------------------------------------------------------ events

    @app.websocket("/events")
    async def events(ws: WebSocket) -> None:
        await ws.accept()
        q = bus.subscribe()
        try:
            await ws.send_json({"type": "hello", "jev_online": brain.online, "phase": state.phase, "vibe": state.vibe})
            while True:
                event = await q.get()
                await ws.send_json(event)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            bus.unsubscribe(q)

    # ------------------------------------------------------------ desktop app / single-port mode

    # The UI calls the backend under /api (the Vite dev server proxies that prefix away). Accepting
    # the prefix here lets this server host the built UI on its own port, with no proxy in between.
    app.add_middleware(_StripApiPrefix)
    ui = settings.frontend_dir
    if ui and (ui / "index.html").is_file():
        app.mount("/", StaticFiles(directory=ui, html=True), name="ui")  # after every API route

    return app


class _StripApiPrefix:
    """ASGI middleware: /api/health -> /health (HTTP and WebSocket)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            if path == "/api" or path.startswith("/api/"):
                scope = dict(scope)
                scope["path"] = path[4:] or "/"
                raw = scope.get("raw_path")
                if isinstance(raw, bytes) and raw.startswith(b"/api"):
                    scope["raw_path"] = raw[4:] or b"/"
        await self.app(scope, receive, send)


def _safe_name(name: str) -> str:
    name = Path(name).name  # drop any client-side directories
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "track"


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(1, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    raise HTTPException(409, "too many files with the same name")


def _flac_copy(src: Path, out_dir: Path, track_id: int) -> Path:
    """Lossless AIFF -> FLAC conversion so Chromium can decode it. Cached per track and mtime."""
    import soundfile as sf

    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{track_id}-{int(src.stat().st_mtime)}.flac"
    if not dst.exists():
        info = sf.info(str(src))
        subtype = "PCM_24" if "24" in info.subtype or "32" in info.subtype or "FLOAT" in info.subtype else "PCM_16"
        data, sr = sf.read(str(src), dtype="float32" if subtype == "PCM_24" else "int16", always_2d=True)
        sf.write(str(dst), data, sr, format="FLAC", subtype=subtype)
    return dst


def __getattr__(name: str) -> Any:
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
