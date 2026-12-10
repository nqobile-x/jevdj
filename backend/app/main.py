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
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.analysis.audio_io import NATIVE, NotAudioError, check_audio, sniff, to_flac
from app.analysis.watcher import LibraryWatcher, snapshot
from app.sources import audius, ytstream
from app.analysis.scanner import find_audio, scan_library
from app.brain import order as smart
from app.brain import rules
from app.brain.cards import track_card
from app.brain.jev import JevBrain
from app.brain import genres, recap
from app.brain.steer import Steer
from app.config import AUDIO_EXTENSIONS, Settings, settings as default_settings
from app.db import Database
from app.events import bus
from app.voice import commands as voice_commands
from app.voice.dj_voice import DJVoice, clean_name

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


class PrelistenLogBody(BaseModel):
    score: float
    style: str
    issues: list[str] = Field(default_factory=list)
    fixes: list[str] = Field(default_factory=list)
    beat_error_ms: float | None = None
    switched_from: str | None = None
    render_ms: int | None = None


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
    kind: str = "transition"  # transition | track | sampler
    value: float = Field(ge=-1, le=1)  # +1 fire, -1 nah
    style: str | None = None
    track_id: int | None = None
    note: str | None = None


class OverrideBody(BaseModel):
    action: str  # veto | pick_another | mix_now | manual_load | manual_next
    track_id: int | None = None
    note: str | None = None


class PlayedBody(BaseModel):
    track_id: int
    transition: str | None = None
    source: str | None = None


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


class OrderBody(BaseModel):
    active: bool = True
    shape: str | None = None  # auto | journey | build | peak | wave | chill
    current_id: int | None = None
    pin_next_id: int | None = None


class GridBody(BaseModel):
    shift_s: float = Field(ge=-2.0, le=2.0)
    source: str = "user"  # user | beatlock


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
    scan_lock = threading.Lock()
    closing = threading.Event()  # set on shutdown: background workers stop quietly
    rng = random.Random()
    crate_profile: dict[str, Any] = {"data": None}
    base_data_dir = settings.voice_dir.parent if str(settings.db_path) == ":memory:" else settings.db_path.parent
    transcode_dir = base_data_dir / "transcode"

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
        yield
        closing.set()
        if watcher:
            watcher.stop()
        radio["active"] = False
        brain.close()
        db.close()  # waits for any query in flight, then refuses new ones

    app = FastAPI(title="NQ DJ", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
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
            "threshold": settings.jev_threshold,
        }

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

    @app.get("/sources/stream/search")
    async def stream_search(q: str = Query(min_length=1, max_length=250), limit: int = 20, min_seconds: int = 30):
        try:
            return _mark_stream_added(await asyncio.to_thread(ytstream.search, q, limit, min_seconds))
        except Exception as exc:
            raise HTTPException(502, f"Stream search failed: {exc}") from exc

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

    def add_stream(tid: str, url: str | None = None) -> int | None:
        """Download, analyse and register one YouTube/TikTok track (blocking). Returns the library id."""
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

            a = analyser.analyse_file(path).to_dict()
            meta_genre = (meta.get("genre") or "").strip().lower()
            if meta_genre in ("youtube", "tiktok", "music", "entertainment", "people & blogs", ""):
                meta_genre = ""
            a.update(title=meta["title"] or a["title"], artist=meta["artist"] or a["artist"],
                     genre=meta_genre or a["genre"] or plat)
            a.update(source=plat, source_id=tid, permalink=meta.get("permalink"), artwork=meta.get("artwork"))
            a["path"] = str(path.resolve())
            track_id = db.upsert_track(a, path.stat().st_mtime)
            refresh_crate_profile(log_it=False)
            emit("done", title=meta["title"], track_id=track_id)
            bus.publish({"type": "scan_finished", "analysed": 1, "failed": 0, "quiet": True})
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

    # ------------------------------------------------------------ Online station (auto mix from Audius or YouTube/TikTok)

    radio: dict[str, Any] = {"active": False, "source": "audius", "query": None, "genre": None, "ids": [], "failed": set(),
                             "seeds": set(), "extends": 0}
    radio_lock = threading.Lock()
    RADIO_AHEAD = 5  # keep this many analysed, unplayed station tracks ready so NQ DJ has harmonic choices
    RADIO_AHEAD_ORDERED = 8  # SMART ORDER gets more tracks to arrange
    RADIO_MAX_EXTENDS = 80  # follow-up searches per station: plenty for a 24-hour set
    RADIO_MAX_IDS = 4000

    def _extend_queries() -> list[str]:
        """Where a DJ would dig next once the station's first search is used up: the genre the
        listener asked for, the artists that have been playing, then the station's own theme."""
        base = (radio.get("query") or radio.get("genre") or "").strip()
        out: list[str] = []
        if state.steer.focus:
            out.append(state.steer.focus)
        pool = radio_pool()
        for tid in db.recent_track_ids(state.set_id, 20):
            if tid in pool:
                artist = ((db.get_track(tid, full=False) or {}).get("artist") or "").split(",")[0].strip()
                if artist and artist.lower() not in ("unknown", "various artists"):
                    out.append(artist)
        if base:
            out += [f"{base} new", f"best {base}", f"{base} remix", f"{base} deep", f"{base} vocal"]
        if radio.get("source") != "stream" and not radio.get("query"):
            out += ["__trending__:month", "__trending__:allTime"]
        if not base:
            out += ["amapiano", "afro house", "deep house"]
        return list(dict.fromkeys(q for q in out if q))

    def radio_extend() -> bool:
        """The station's tracks are all used: run one more search around it and append what is new.
        Uses the same search functions as the search box, unchanged."""
        if radio["extends"] >= RADIO_MAX_EXTENDS or len(radio["ids"]) >= RADIO_MAX_IDS:
            return False
        is_stream = radio.get("source") == "stream"
        known = set(radio["ids"]) | set(_radio_have())
        for q in _extend_queries():
            if q.lower() in radio["seeds"] or not radio["active"]:
                continue
            radio["seeds"].add(q.lower())
            radio["extends"] += 1
            try:
                if is_stream:
                    results = ytstream.search(q, 25)
                elif q.startswith("__trending__:"):
                    results = audius.trending(radio.get("genre"), q.split(":", 1)[1], 40)
                else:
                    results = audius.search(q, 40)
            except Exception as exc:  # one failed search never ends the set
                log.warning("station follow-up search %r failed: %s", q, exc)
                continue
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

    def radio_status() -> dict[str, Any]:
        recent = set(db.recent_track_ids(state.set_id, settings.recent_block))
        pool = radio_pool()
        busy = stream_busy if radio.get("source") == "stream" else audius_busy
        return {"type": "radio", "active": radio["active"], "source": radio.get("source", "audius"),
                "query": radio["query"], "genre": radio["genre"],
                "ready": len(pool - recent), "total": len(radio["ids"]), "adding": len(busy)}

    def radio_fill() -> None:
        """Keep RADIO_AHEAD station tracks analysed ahead of playback (runs in a thread with parallel workers)."""
        if not radio_lock.acquire(blocking=False):
            return
        from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

        pool_exec = ThreadPoolExecutor(max_workers=3)
        try:
            while radio["active"]:
                status = radio_status()
                target = RADIO_AHEAD_ORDERED if order["active"] else RADIO_AHEAD
                if status["ready"] >= target:
                    break
                is_stream = radio.get("source") == "stream"
                have = _radio_have()
                busy = stream_busy if is_stream else audius_busy
                todo = [s for s in radio["ids"] if s not in have and s not in radio["failed"] and s not in busy]
                if not todo:
                    if not busy and radio_extend():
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
        # Put any tracks from this search that are already analysed at the front so the station starts in 0s.
        have_now = ({**db.source_ids("youtube"), **db.source_ids("tiktok")} if src == "stream" else db.source_ids("audius"))
        raw_ids = [t["id"] for t in results]
        ordered_ids = [i for i in raw_ids if i in have_now] + [i for i in raw_ids if i not in have_now]
        radio.update(active=True, source=src, query=body.query, genre=body.genre, ids=ordered_ids, failed=set(),
                     seeds={(body.query or body.genre or "").strip().lower()}, extends=0)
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
        if order["active"]:
            order_rebuild(None)
        status = radio_status()
        bus.publish(status)
        return status

    @app.get("/radio")
    def radio_get() -> dict[str, Any]:
        return radio_status()

    @app.post("/library/{track_id}/grid")
    def library_grid(track_id: int, body: GridBody) -> dict[str, Any]:
        t = db.shift_grid(track_id, body.shift_s)
        if not t:
            raise HTTPException(404, "track not found")
        log_decision({"set_id": state.set_id, "kind": "grid_fix", "source": "user" if body.source == "user" else "rules",
                      "question": "beat grid correction", "answer": f"{t['artist']} - {t['title']}",
                      "reason": f"grid moved {body.shift_s * 1000:+.0f} ms ({body.source})"})
        return t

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
            return FileResponse(_flac_copy(path, transcode_dir, track_id), media_type="audio/flac")
        if kind not in NATIVE:
            # AAC / Opus / video containers (often mislabelled downloads): decode once to FLAC.
            dst = transcode_dir / f"{track_id}-{int(path.stat().st_mtime)}.flac"
            if not dst.exists():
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
            return FileResponse(dst, media_type="audio/flac")
        return FileResponse(path, media_type=MEDIA_TYPES[{"mp3": ".mp3", "wav": ".wav", "flac": ".flac", "ogg": ".ogg"}[kind]])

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
        set_history_limit = max(settings.recent_block, 500)
        recent = list(dict.fromkeys(list(body.history) + db.recent_track_ids(set_id, set_history_limit)))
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
        # Listener requests narrow the crate first; never down to nothing.
        steering = state.steer.active and not body.switch
        if steering:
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
            if picked and not (steering and not state.steer.accepts(picked["track"], current)):
                if steering:
                    state.steer.picked()
                return picked

        if body.switch and current:
            cands = rules.switch_candidates(current, library, recent, body.exclude)
            db.add_override(set_id, "switch_it_up", current["id"], "listener asked for a new direction")
        else:
            cands = rules.candidates(current, library, recent, body.exclude, limit=20, phase=state.phase)
        taste = db.taste()
        taste_text = "; ".join(filter(None, [
            ("favourite genres: " + ", ".join(f"{g} ({n} plays)" for g, n in taste["genres"])) if taste["genres"] else "",
            ("most played artists: " + ", ".join(f"{a} ({n})" for a, n in taste["artists"])) if taste["artists"] else "",
            ("often skips: " + ", ".join(str((db.get_track(i, full=False) or {}).get("title")) for i in list(taste["skipped"])[:5]))
            if taste["skipped"] else "",
        ]))
        if not cands:
            raise HTTPException(409, "no candidate tracks left")
        last_cards = [track_card(t) for t in (db.get_track(i) for i in recent[:3]) if t]
        overrides = [
            f"{o['action']}: {o.get('artist') or ''} {o.get('title') or ''} {o.get('note') or ''}".strip()
            for o in db.recent_overrides(set_id)
        ]
        prof = crate_profile.get("data") or refresh_crate_profile(log_it=False)
        result = await brain.choose_next(
            current, cands,
            {"phase": state.phase, "vibe": state.vibe, "last_cards": last_cards, "overrides": overrides,
             "taste": taste, "taste_text": taste_text, "crate_profile": prof.get("summary"), "switch": body.switch},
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
        recent = [h["transition"] for h in db.history(set_id) if h.get("transition")][-3:]
        return await brain.choose_transition(a, b, state.phase, set_id, body.start_s, state.mix_style, recent,
                                             state.flair, db.learned_styles(), rng)

    @app.post("/brain/alternatives")
    def brain_alternatives(body: AlternativesBody) -> list[dict[str, Any]]:
        """Other ways to do this mix (used when the pre-listen doesn't like the plan)."""
        a, b = get_or_404(body.from_id), get_or_404(body.to_id)
        options = [s for s in rules.style_options(a, b, state.phase, state.mix_style, state.flair) if s not in body.exclude]
        plans = []
        for style in options[: body.limit]:
            p = rules.plan_transition(a, b, style, start_s=body.start_s, mix_style=state.mix_style, flair=state.flair,
                                      phase=state.phase)
            plans.append({**p.to_dict(), "source": "rules", "confidence": None, "fallback": "pre-listen alternative"})
        return plans

    @app.post("/brain/prelisten")
    def brain_prelisten(body: PrelistenLogBody) -> dict[str, Any]:
        """Log what NQ DJ heard when it pre-listened to the next mix."""
        parts = []
        if body.switched_from:
            parts.append(f"switched from {body.switched_from}")
        parts += body.fixes
        parts += [f"heard: {i}" for i in body.issues]
        saved = log_decision({
            "set_id": state.set_id, "kind": "prelisten", "source": "rules", "question": "pre-listen the next mix",
            "answer": f"{body.style} scored {body.score:.1f}/10", "confidence": round(body.score / 10, 3),
            "reason": "; ".join(parts) or "clean",
            "extra": {"beat_error_ms": body.beat_error_ms, "render_ms": body.render_ms},
        })
        return {"decision_id": saved["id"]}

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
        fid = db.add_feedback(state.set_id, body.kind, body.value, body.style, body.track_id, body.note)
        log_decision({"set_id": state.set_id, "kind": "feedback", "source": "user", "question": body.kind,
                      "answer": ("fire" if body.value > 0 else "nah") + (f" on {body.style}" if body.style else ""),
                      "reason": body.note})
        return {"id": fid, "learned": db.learned_styles(), "sampler": db.learned_sampler()}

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
        set_id = ensure_set()
        oid = db.add_override(set_id, body.action, body.track_id, body.note)
        t = db.get_track(body.track_id, full=False) if body.track_id else None
        saved = log_decision({
            "set_id": set_id, "kind": "override", "source": "user", "question": body.action,
            "answer": f"{t['artist']} - {t['title']}" if t else None, "reason": body.note,
        })
        out: dict[str, Any] = {"id": oid, "decision_id": saved["id"]}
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

    def crowd_read(set_id: int, action: str, t: dict[str, Any] | None) -> dict[str, Any] | None:
        """Reading the room: two skips of the same genre in a row and the DJ moves on from it by itself,
        and says so. A genre the listener asked for is never dropped this way."""
        if action not in SKIP_ACTIONS or not t:
            return None
        fam = genres.family(t)
        if not fam or fam in state.steer.avoid or fam == state.steer.focus:
            return None
        skipped = [o for o in db.recent_overrides(set_id, 6) if o["action"] in SKIP_ACTIONS and o.get("track_id")]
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
        mode = body.mode if body.mode in ("intro", "next", "switch", "ident") else "next"
        res = await voice.line({
            "next_title": nxt["title"], "next_artist": nxt["artist"], "next_genre": nxt["genre"],
            "next_bpm": nxt["bpm"] or 0, "next_key": nxt.get("camelot"),
            "current_title": cur["title"] if cur else None,
            "current_bpm": (cur or {}).get("bpm"), "current_key": (cur or {}).get("camelot"),
            "energy_delta": (nxt.get("energy") or 0.5) - (cur.get("energy") or 0.5) if cur else None,
            "phase": state.phase, "played": state.played, "mode": mode,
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
        """Voice mode: what did the listener ask for? Returns one action for the decks and
        NQ DJ's spoken answer. Parsing is local (instant, free); only the answer's audio may
        use the voice API, and repeated answers come from the cache."""
        current = db.get_track(body.current_id, full=False) if body.current_id else None
        cmd = voice_commands.parse(body.text, db.list_tracks(), current)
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
        text = voice_commands.reply(cmd, voice.listener, rng)
        res = await voice.say(text) if body.speak else {"text": text, "source": "template", "audio_url": None}
        log_decision({"set_id": state.set_id, "kind": "voice_cmd", "source": "user", "question": body.text[:200],
                      "answer": cmd["action"], "reason": text})
        return {**cmd, "heard": body.text, "reply": res, "steer": state.steer.to_dict()}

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
