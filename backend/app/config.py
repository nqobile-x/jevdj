"""Settings loaded from the project-level .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent
load_dotenv(PROJECT_DIR / ".env")

AUDIO_EXTENSIONS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aiff", ".aif", ".aac", ".opus", ".webm", ".mp4"}


@dataclass(frozen=True)
class Settings:
    music_dir: Path
    db_path: Path
    voice_dir: Path
    typesafe_api_key: str
    typesafe_model: str
    groq_api_key: str
    groq_model: str
    groq_tts_model: str
    groq_tts_voice: str
    jev_threshold: float
    recent_block: int
    watch_interval: float  # seconds between folder checks; 0 disables auto-detect
    listener_name: str = ""  # optional default for who the DJ greets (normally the DJ asks)
    frontend_dir: Path | None = None  # built UI (frontend/dist), served at / for the desktop app
    transcode_cache_gb: float = 3.0  # playback cache limit; 0 keeps only the last half hour of tracks
    storage_gb: float = 3.0  # limit for everything the DJ saves: streamed songs, videos and playback copies


def _env(name: str, default: str | None = None) -> str | None:
    """NQDJ_<name>, falling back to the pre-rename JEVDJ_<name> so old .env files keep working."""
    for key in (f"NQDJ_{name}", f"JEVDJ_{name}"):
        value = os.getenv(key)
        if value:
            return value
    return default


def _default_db(data_dir: Path) -> Path:
    """nqdj.db, or the database from before the rename if that is the one on disk."""
    new, legacy = data_dir / "nqdj.db", data_dir / "jevdj.db"
    return legacy if legacy.exists() and not new.exists() else new


def load_settings() -> Settings:
    data_dir = Path(_env("DATA_DIR") or BACKEND_DIR / "data")
    return Settings(
        music_dir=Path(os.getenv("MUSIC_DIR", str(Path.home() / "Music"))),
        db_path=Path(_env("DB") or _default_db(data_dir)),
        voice_dir=data_dir / "voice",
        typesafe_api_key=(os.getenv("TYPESAFE_API_KEY") or os.getenv("JEV_API_KEY") or "").strip(),
        typesafe_model=os.getenv("TYPESAFE_DEFAULT_MODEL", "jev-latest").strip() or "jev-latest",
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip(),
        groq_tts_model=os.getenv("GROQ_TTS_MODEL", "canopylabs/orpheus-v1-english").strip(),
        groq_tts_voice=os.getenv("GROQ_TTS_VOICE", "troy").strip(),
        jev_threshold=float(_env("CONFIDENCE_THRESHOLD") or os.getenv("JEV_CONFIDENCE_THRESHOLD") or "0.40"),
        recent_block=int(_env("RECENT_BLOCK") or "30"),
        watch_interval=float(_env("WATCH_INTERVAL") or "5"),
        listener_name=(os.getenv("LISTENER_NAME") or "").strip(),
        frontend_dir=Path(_env("FRONTEND_DIR") or PROJECT_DIR / "frontend" / "dist"),
        transcode_cache_gb=max(0.0, float(_env("TRANSCODE_CACHE_GB") or "3")),
        storage_gb=max(0.5, float(_env("STORAGE_GB") or "3")),
    )


settings = load_settings()
