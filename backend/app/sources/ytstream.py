"""YouTube Music, YouTube and TikTok ingestion via yt-dlp.

Supports:
- Searching YouTube / YouTube Music (`ytsearchN:query`) for tracks (amapiano, afro house, r&b, etc.)
  with intelligent DJ curation (ranking biggest artist hits, filtering out interviews/mixes/reactions).
- Resolving and downloading direct URLs from YouTube, YouTube Music (`music.youtube.com`), and TikTok (`tiktok.com`, `vm.tiktok.com`).
- Extracting audio directly into `stream_dir` (preferring native m4a/webm without slow re-encode) so tracks can be analysed and served in 1-2s.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

log = logging.getLogger("nqdj.ytstream")

MIN_SECONDS = 30   # allow shorter TikTok sounds/edits as well as full tracks
MAX_SECONDS = 720  # skip DJ sets / hour-long mixes; NQ DJ mixes individual tracks

_JUNK_RE = re.compile(
    r"\b(?:interview|podcast|reaction|reacts\s+to|tutorial|how\s+to|karaoke|behind\s+the\s+scenes|"
    r"documentary|explained|review|unboxing|teaser\s+trailer|full\s+album|1\s*hour|2\s*hours|"
    r"non\s*stop\s*mix|megamix|dj\s+mix|live\s+set|boiler\s+room)\b",
    re.IGNORECASE,
)


def is_url(text: str) -> bool:
    text = text.strip()
    return text.startswith(("http://", "https://"))


def detect_platform(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if "tiktok.com" in host:
        return "tiktok"
    if "music.youtube.com" in host:
        return "ytmusic"
    return "youtube"


def canonical_id(entry: dict[str, Any], fallback_url: str = "") -> str:
    raw_id = str(entry.get("id") or "").strip()
    extractor = str(entry.get("extractor_key") or entry.get("extractor") or "").lower()
    url = str(entry.get("webpage_url") or entry.get("url") or fallback_url)
    plat = "tiktok" if ("tiktok" in extractor or "tiktok.com" in url.lower()) else "yt"
    if raw_id and re.fullmatch(r"[A-Za-z0-9_-]{3,40}", raw_id):
        return f"{plat}_{raw_id}"
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    return f"{plat}_{digest}"


_NOISE_TAIL_RE = re.compile(
    r"\s*[\(\[]\s*(?:official\s*(?:music\s*)?(?:video|audio|lyric\s*video|visualizer|visualiser)|"
    r"lyrics?|video|audio|hd|4k|prod\.[^\)\]]+)\s*[\)\]]",
    re.IGNORECASE,
)


def _clean_artist_title(entry: dict[str, Any]) -> tuple[str, str]:
    track_name = entry.get("track")
    artist_name = entry.get("artist") or entry.get("creator") or entry.get("uploader") or entry.get("channel") or ""
    raw_title = (entry.get("title") or "").strip()
    if track_name and artist_name:
        return str(artist_name).strip(), str(track_name).strip()
    if " - " in raw_title:
        parts = raw_title.split(" - ", 1)
        artist_guess, title_guess = parts[0].strip(), parts[1].strip()
        # Strip common noise suffixes like (Official Audio), [Official Video], ( Official Music Video ), etc.
        title_guess = _NOISE_TAIL_RE.sub("", title_guess).strip()
        return artist_guess or str(artist_name).strip(), title_guess or raw_title
    clean_title = _NOISE_TAIL_RE.sub("", raw_title).strip()
    artist_clean = re.sub(r"\s*-\s*Topic$", "", str(artist_name).strip(), flags=re.IGNORECASE)
    return artist_clean or "Unknown", clean_title or raw_title or "Untitled"


def _summary(entry: dict[str, Any], fallback_url: str = "") -> dict[str, Any]:
    cid = canonical_id(entry, fallback_url)
    url = entry.get("webpage_url") or entry.get("url") or fallback_url
    if url and not str(url).startswith("http") and cid.startswith("yt_"):
        vid = cid.removeprefix("yt_")
        url = f"https://music.youtube.com/watch?v={vid}"
    plat = "tiktok" if cid.startswith("tiktok_") else "youtube"
    artist, title = _clean_artist_title(entry)
    thumbs = entry.get("thumbnails") or []
    thumb = entry.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None)
    duration = int(round(float(entry.get("duration") or 0)))
    return {
        "id": cid,
        "title": title,
        "artist": artist,
        "genre": (entry.get("genre") or ("tiktok" if plat == "tiktok" else "")).lower(),
        "duration": duration,
        "bpm": None,
        "key": None,
        "camelot": None,
        "plays": int(entry.get("view_count") or entry.get("like_count") or 0),
        "artwork": thumb,
        "permalink": str(url) if url else None,
        "platform": plat,
        "streamable": True,
    }


def _norm_song_key(artist: str, title: str) -> str:
    """Normalise artist+title so we don't queue both the Music Video and Lyric Video of the same song."""
    base = re.sub(r"[\(\[].*?[\)\]]", "", f"{artist} {title}".lower())
    base = re.sub(r"\b(?:ft|feat|featuring|x|vs|and)\b.*", "", base)
    return re.sub(r"[^a-z0-9]", "", base)[:36]


def _curation_score(summary: dict[str, Any], raw_entry: dict[str, Any], query: str, taste: dict[str, Any] | None = None) -> float:
    """Rank search results like a world-class DJ digging for an artist's biggest club-ready hits."""
    q_low = query.lower().strip()
    q_tokens = [w for w in re.split(r"\W+", q_low) if len(w) >= 2]
    artist_low = (summary.get("artist") or "").lower()
    title_low = (summary.get("title") or "").lower()
    raw_title = (raw_entry.get("title") or "").lower()
    uploader = (raw_entry.get("uploader") or raw_entry.get("channel") or "").lower()

    score = 0.0
    # 1. Popularity (log10 of plays/views so 5M views beats 500 views without drowning relevance)
    plays = max(int(summary.get("plays") or 0), 1)
    score += math.log10(plays) * 1.4

    # 2. Artist / Title match with query
    if q_low in artist_low or q_low in title_low:
        score += 5.0
    elif q_tokens:
        hits = sum(1 for w in q_tokens if w in artist_low or w in title_low or w in raw_title)
        score += 4.0 * (hits / len(q_tokens))

    # 3. Official Audio / Topic channel boost (cleanest mastering, no video skits)
    if "- topic" in uploader or "official audio" in raw_title:
        score += 3.5
    elif "official" in raw_title or "vevo" in uploader:
        score += 1.8

    # 4. Sweet-spot track duration (2.5 min to 8.5 min is ideal for club/amapiano/house tracks)
    dur = summary.get("duration") or 0
    if 150 <= dur <= 510:
        score += 2.0
    elif dur > 540:
        score -= 2.5

    if taste:
        from app.brain import taste as taste_engine

        score += taste_engine.search_rerank_bonus(summary, taste)

    return score


def search(query: str, limit: int = 20, min_seconds: int = MIN_SECONDS, taste: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Search YouTube / YouTube Music for tracks matching `query`, or resolve a pasted URL directly."""
    query = query.strip()
    if not query:
        return []
    if is_url(query):
        info = resolve_url(query)
        return [info] if info else []

    import yt_dlp

    low = query.lower()
    wants_mix = any(w in low for w in ("mix", "set", "live", "podcast", "interview"))
    search_q = query if any(w in low for w in ("audio", "song", "lyrics", "official", "topic", "mix")) else f"{query} official audio"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "noplaylist": True,
    }
    fetch_count = min(max(limit * 2, 30), 50)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        res = ydl.extract_info(f"ytsearch{fetch_count}:{search_q}", download=False)
    entries = (res or {}).get("entries") or []

    scored_items: list[tuple[float, dict[str, Any]]] = []
    seen_ids: set[str] = set()
    seen_songs: set[str] = set()

    for e in entries:
        if not e:
            continue
        raw_title = str(e.get("title") or "")
        if not wants_mix and _JUNK_RE.search(raw_title):
            continue
        s = _summary(e)
        if s["id"] in seen_ids:
            continue
        if s["duration"] and not (min_seconds <= s["duration"] <= MAX_SECONDS):
            continue
        if not wants_mix and _JUNK_RE.search(f"{s['artist']} {s['title']}"):
            continue
        song_key = _norm_song_key(s["artist"], s["title"])
        if song_key and song_key in seen_songs:
            continue
        seen_ids.add(s["id"])
        if song_key:
            seen_songs.add(song_key)
        scored_items.append((_curation_score(s, e, query, taste=taste), s))

    scored_items.sort(key=lambda item: item[0], reverse=True)
    return [s for _sc, s in scored_items[:limit]]


def resolve_url(url: str) -> dict[str, Any]:
    """Resolve metadata for a single YouTube, YouTube Music, or TikTok URL."""
    url = url.strip()
    if not is_url(url):
        raise ValueError("expected an http(s) URL")
    import yt_dlp

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("could not resolve URL")
    if "entries" in info and info["entries"]:
        info = info["entries"][0]
    return _summary(info, fallback_url=url)


def safe_id(cid: str) -> str:
    if not re.fullmatch(r"(?:yt|tiktok)_[A-Za-z0-9_-]{3,40}", cid):
        raise ValueError("bad stream track id")
    return cid


def url_for_id(cid: str, permalink: str | None = None) -> str:
    if permalink and is_url(permalink):
        return permalink
    cid = safe_id(cid)
    if cid.startswith("yt_"):
        vid = cid.removeprefix("yt_")
        return f"https://www.youtube.com/watch?v={vid}"
    raise ValueError("TikTok tracks require a full URL to download")


def fetch(cid: str, cache_dir: Path, url: str | None = None, meta_hint: dict[str, Any] | None = None) -> tuple[Path, dict[str, Any]]:
    """Download audio for `cid` (or `url`) into `cache_dir` and return (audio_path, metadata_summary).
    Downloads native m4a/webm audio directly (skipping slow FFmpeg MP3 re-encoding) for 3-5x faster station prep."""
    import yt_dlp

    cid = safe_id(cid)
    target_url = url_for_id(cid, url)
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Check if already downloaded on disk
    for ext in (".m4a", ".mp3", ".webm", ".opus", ".ogg", ".wav", ".flac"):
        existing = cache_dir / f"{cid}{ext}"
        if existing.exists() and existing.stat().st_size > 20_000:
            if meta_hint and meta_hint.get("title"):
                return existing, meta_hint
            try:
                meta = resolve_url(target_url)
            except Exception:
                meta = {"id": cid, "title": cid, "artist": "Unknown", "genre": "", "permalink": target_url, "artwork": None}
            return existing, meta

    outtmpl = str(cache_dir / f"{cid}.%(ext)s")
    ydl_opts = {
        # Prefer m4a (AAC) or webm/opus ~128-160kbps: fast download, native decode via PyAV, no slow re-encode
        "format": "bestaudio[ext=m4a][abr<=192]/bestaudio[ext=webm][abr<=192]/bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "concurrent_fragment_downloads": 4,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(target_url, download=True)
    if info and "entries" in info and info["entries"]:
        info = info["entries"][0]
    meta = _summary(info or {}, fallback_url=target_url)
    meta["id"] = cid

    for ext in (".m4a", ".webm", ".opus", ".mp3", ".ogg", ".wav", ".flac", ".mp4"):
        candidate = cache_dir / f"{cid}{ext}"
        if candidate.exists() and candidate.stat().st_size > 10_000:
            return candidate, meta
    # Fallback: check any file starting with cid
    for candidate in cache_dir.glob(f"{cid}.*"):
        if candidate.is_file() and candidate.stat().st_size > 10_000 and not candidate.name.endswith(".part"):
            return candidate, meta
    raise RuntimeError("audio download finished but output file was not found")


def cache_size(cache_dir: Path) -> int:
    if not cache_dir.exists():
        return 0
    return sum(p.stat().st_size for p in cache_dir.iterdir() if p.is_file())


def has_video_stream(path: Path) -> bool:
    """Return True if `path` is a video container with a real video stream."""
    if not path.exists() or not path.is_file():
        return False
    try:
        import av

        with av.open(str(path)) as container:
            return any(getattr(s.codec_context, "width", 0) > 0 for s in container.streams.video)
    except Exception:
        return False


def _video_cache_key(track: dict[str, Any]) -> str:
    raw = str(track.get("source_id") or f"trk_{track.get('id') or '0'}")
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:48]
    return f"vid_{safe}"


VIDEO_QUALITIES = (480, 720, 1080, 1440, 2160)
DEFAULT_VIDEO_QUALITY = 720
_VIDEO_FILE_EXTS = (".mp4", ".webm", ".mkv", ".mov")


def normalize_quality(q: int | str | None) -> int:
    """Snap any requested height to the nearest supported step (480/720/1080/1440/2160)."""
    try:
        h = int(str(q).lower().rstrip("p")) if q not in (None, "") else DEFAULT_VIDEO_QUALITY
    except ValueError:
        return DEFAULT_VIDEO_QUALITY
    return min(VIDEO_QUALITIES, key=lambda v: abs(v - h))


def video_format(height: int) -> str:
    """yt-dlp format for a video-only stream (the decks play the audio).

    Up to 1080p: H.264, which almost every laptop GPU decodes in hardware.
    1440p/4K: YouTube only has VP9/AV1 there; prefer VP9 (wide hardware decode, incl. Intel UHD)
    and use AV1 only as a last resort.
    """
    h = normalize_quality(height)
    if h <= 1080:
        return (f"bestvideo[height<={h}][vcodec^=avc1]/bestvideo[height<={h}][ext=mp4]/"
                f"bestvideo[height<={h}][vcodec!^=av01]/best[height<={h}][ext=mp4]/best[height<={h}]")
    return (f"bestvideo[height<={h}][vcodec^=vp09]/bestvideo[height<={h}][vcodec^=vp9]/"
            f"bestvideo[height<={h}][vcodec!^=av01]/bestvideo[height<={h}]/best[height<={h}]")


def cached_videos(track: dict[str, Any], video_dir: Path) -> dict[int, Path]:
    """Every cached copy of this track's video, by height. Old un-suffixed files count as 720p."""
    out: dict[int, Path] = {}
    if not video_dir.exists():
        return out
    key = _video_cache_key(track)
    for ext in _VIDEO_FILE_EXTS:
        legacy = video_dir / f"{key}{ext}"
        if legacy.exists() and legacy.stat().st_size > 50_000:
            out.setdefault(DEFAULT_VIDEO_QUALITY, legacy)
        for q in VIDEO_QUALITIES:
            p = video_dir / f"{key}_{q}p{ext}"
            if p.exists() and p.stat().st_size > 50_000:
                out[q] = p
    return out


def best_cached_video(track: dict[str, Any], video_dir: Path, quality: int) -> tuple[Path, int] | None:
    """The copy to show now: the asked-for height, else the best one below it, else the smallest above."""
    have = cached_videos(track, video_dir)
    if not have:
        return None
    q = normalize_quality(quality)
    below = [h for h in have if h <= q]
    pick = max(below) if below else min(have)
    return have[pick], pick


def fetch_video(track: dict[str, Any], video_dir: Path, quality: int = DEFAULT_VIDEO_QUALITY) -> Path | None:
    """Fetch the music video for `track` into `video_dir`, video-only, at up to `quality` lines."""
    import yt_dlp

    video_dir.mkdir(parents=True, exist_ok=True)
    quality = normalize_quality(quality)
    key = _video_cache_key(track)
    existing = cached_videos(track, video_dir).get(quality)
    if existing:
        return existing

    artist = str(track.get("artist") or "").strip()
    title = str(track.get("title") or "").strip()
    dur = float(track.get("duration") or 0.0)
    source = str(track.get("source") or "").strip().lower()
    permalink = str(track.get("permalink") or "").strip()

    target_url: str | None = None
    if artist and title and source != "tiktok":
        query = f"{artist} {title} official music video"
        ydl_search = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "skip_download": True,
            "noplaylist": True,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_search) as ydl:
                res = ydl.extract_info(f"ytsearch5:{query}", download=False)
            best_score = -1.0
            for e in (res or {}).get("entries") or []:
                if not e:
                    continue
                vid = str(e.get("id") or "").strip()
                if not vid:
                    continue
                edur = float(e.get("duration") or 0.0)
                if dur > 30 and edur > 0 and abs(edur - dur) > 75:
                    continue
                etitle = str(e.get("title") or "").lower()
                if _JUNK_RE.search(etitle):
                    continue
                sc = 1.0
                if "official music video" in etitle or "official video" in etitle:
                    sc += 4.0
                elif "video" in etitle or "vevo" in str(e.get("uploader") or "").lower():
                    sc += 2.0
                if "audio" in etitle or "lyrics" in etitle:
                    sc -= 1.0
                if sc > best_score:
                    best_score = sc
                    target_url = str(e.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}")
        except Exception as exc:
            log.warning("Music video search failed for %s: %s", title, exc)

    if not target_url and permalink and is_url(permalink):
        target_url = permalink
    if not target_url:
        return None

    stem = f"{key}_{quality}p"
    outtmpl = str(video_dir / f"{stem}.%(ext)s")
    ydl_opts = {
        "format": video_format(quality),
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "concurrent_fragment_downloads": 4,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(target_url, download=True)

    for ext in _VIDEO_FILE_EXTS:
        candidate = video_dir / f"{stem}{ext}"
        if candidate.exists() and candidate.stat().st_size > 50_000:
            return candidate
    for candidate in video_dir.glob(f"{stem}.*"):
        if candidate.is_file() and candidate.stat().st_size > 50_000 and not candidate.name.endswith(".part"):
            return candidate
    return None


_YTM_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Origin": "https://music.youtube.com",
    "Referer": "https://music.youtube.com/",
    "Content-Type": "application/json",
}
_YTM_CONTEXT = {
    "client": {
        "clientName": "WEB_REMIX",
        "clientVersion": "1.20250101.01.00",
        "hl": "en",
        "gl": "US",
    }
}
_YTM_PARAM_ALBUMS = "EgWKAQIYAWoKEAMQBBAJEAoQBQ%3D%3D"
_YTM_PARAM_FEATURED_PLAYLISTS = "EgeKAQQoADgBagwQDhAKEAMQBBAJEAU%3D"
_YTM_PARAM_COMMUNITY_PLAYLISTS = "EgeKAQQoAEABagoQAxAEEAkQChAF"
_DEAD_TITLE_RE = re.compile(r"^\[(?:deleted|private)\s+video\]$", re.I)


def is_collection_url(text: str) -> bool:
    t = text.strip()
    return is_url(t) and ("list=" in t or "/playlist" in t or "/browse/MPRE" in t)


def _is_album_playlist_url(text: str) -> bool:
    return is_collection_url(text)


def _ytm_post(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    import httpx

    body = {"context": _YTM_CONTEXT, **payload}
    r = httpx.post(
        f"https://music.youtube.com/youtubei/v1/{endpoint}?prettyPrint=false",
        json=body,
        headers=_YTM_HEADERS,
        timeout=10.0,
    )
    r.raise_for_status()
    return r.json()


def _resolve_mpre_playlist_id(browse_id: str) -> str | None:
    try:
        data = _ytm_post("browse", {"browseId": browse_id})
        raw = json.dumps(data)
        m = re.search(r"OLAK5uy_[A-Za-z0-9_-]{20,}", raw)
        return m.group(0) if m else None
    except Exception as exc:
        log.warning("MPREb browse resolution failed for %s: %s", browse_id, exc)
        return None


def _parse_ytm_collections(data: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    tabs = data.get("contents", {}).get("tabbedSearchResultsRenderer", {}).get("tabs", [])
    out: list[dict[str, Any]] = []
    for tab in tabs:
        secs = tab.get("tabRenderer", {}).get("content", {}).get("sectionListRenderer", {}).get("contents", [])
        for sec in secs:
            shelf = sec.get("musicShelfRenderer")
            if not shelf:
                continue
            for it in shelf.get("contents", []):
                mr = it.get("musicResponsiveListItemRenderer") or {}
                browse_id = mr.get("navigationEndpoint", {}).get("browseEndpoint", {}).get("browseId") or ""
                ov = (
                    mr.get("overlay", {})
                    .get("musicItemThumbnailOverlayRenderer", {})
                    .get("content", {})
                    .get("musicPlayButtonRenderer", {})
                    .get("playNavigationEndpoint", {})
                )
                playlist_id = (
                    ov.get("watchPlaylistEndpoint", {}).get("playlistId")
                    or ov.get("watchEndpoint", {}).get("playlistId")
                    or ""
                )
                if not playlist_id and browse_id.startswith("VL"):
                    playlist_id = browse_id[2:]
                if not playlist_id and not browse_id:
                    continue

                cols: list[str] = []
                for c in mr.get("flexColumns", []):
                    runs = c.get("musicResponsiveListItemFlexColumnRenderer", {}).get("text", {}).get("runs", [])
                    cols.append("".join(x.get("text", "") for x in runs).strip())
                title = cols[0] if cols else "Untitled"
                sub = cols[1] if len(cols) > 1 else ""
                parts = [p.strip() for p in re.split(r"\s*[•·]\s*", sub) if p.strip()]

                artist = "YouTube Music"
                year = None
                track_count = 0
                for p in parts:
                    if re.fullmatch(r"\d{4}", p):
                        year = int(p)
                    elif m_cnt := re.search(r"(\d+)\s+(?:songs?|tracks?)", p, re.I):
                        track_count = int(m_cnt.group(1))
                    elif p.lower() not in ("album", "ep", "single", "playlist"):
                        if artist == "YouTube Music":
                            artist = p

                thumbs = (
                    mr.get("thumbnail", {})
                    .get("musicThumbnailRenderer", {})
                    .get("thumbnail", {})
                    .get("thumbnails", [])
                )
                artwork = thumbs[-1].get("url") if thumbs else None
                url = (
                    f"https://music.youtube.com/playlist?list={playlist_id}"
                    if playlist_id
                    else f"https://music.youtube.com/browse/{browse_id}"
                )
                out.append({
                    "id": playlist_id or browse_id,
                    "browse_id": browse_id or None,
                    "title": title,
                    "artist": artist,
                    "kind": kind,
                    "year": year,
                    "subtitle": sub,
                    "artwork": artwork,
                    "url": url,
                    "track_count": track_count,
                })
    return out


def _yt_playlist_fallback(query: str, kind: str, limit: int) -> list[dict[str, Any]]:
    import yt_dlp

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }
    search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}&sp=EgIQAw%3D%3D"
    out: list[dict[str, Any]] = []
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        res = ydl.extract_info(search_url, download=False)
    for e in (res or {}).get("entries") or []:
        if not e:
            continue
        pid = str(e.get("id") or "").strip()
        url = str(e.get("url") or e.get("webpage_url") or "")
        if not url and pid:
            url = f"https://music.youtube.com/playlist?list={pid}"
        if not url or ("list=" not in url and not pid):
            continue
        thumbs = e.get("thumbnails") or []
        out.append({
            "id": pid or hashlib.sha1(url.encode("utf-8")).hexdigest()[:12],
            "title": str(e.get("title") or query.title()).strip(),
            "artist": str(e.get("uploader") or e.get("channel") or "YouTube").strip(),
            "kind": kind,
            "year": None,
            "subtitle": "YouTube Playlist",
            "artwork": e.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None),
            "url": url,
            "track_count": int(e.get("playlist_count") or 0),
        })
        if len(out) >= limit:
            break
    return out


def resolve_album(url_or_id: str, max_tracks: int = 60) -> dict[str, Any]:
    """Resolve a YouTube / YouTube Music album or playlist URL into an ordered tracklist."""
    import yt_dlp

    target = url_or_id.strip()
    if target.startswith("MPREb_"):
        pid = _resolve_mpre_playlist_id(target)
        target = f"https://music.youtube.com/playlist?list={pid}" if pid else f"https://music.youtube.com/browse/{target}"
    elif "/browse/MPREb_" in target:
        m = re.search(r"(MPREb_[A-Za-z0-9_-]+)", target)
        if m:
            pid = _resolve_mpre_playlist_id(m.group(1))
            if pid:
                target = f"https://music.youtube.com/playlist?list={pid}"
    elif not is_url(target):
        target = f"https://music.youtube.com/playlist?list={target}"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "noplaylist": False,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(target, download=False)
    if not info:
        raise RuntimeError("could not resolve album")
    entries = info.get("entries") or []
    tracks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for e in entries[: max_tracks * 2]:
        if not e:
            continue
        raw_title = str(e.get("title") or "").strip()
        if not raw_title or _DEAD_TITLE_RE.match(raw_title) or _JUNK_RE.search(raw_title):
            continue
        s = _summary(e)
        if s["title"] == "Untitled" and not s["duration"]:
            continue
        if s["id"] in seen_ids:
            continue
        if s["duration"] and not (MIN_SECONDS <= s["duration"] <= MAX_SECONDS):
            continue
        seen_ids.add(s["id"])
        s["track_number"] = len(tracks) + 1
        tracks.append(s)
        if len(tracks) >= max_tracks:
            break
    thumbs = info.get("thumbnails") or []
    artwork = info.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None) or (tracks[0]["artwork"] if tracks else None)
    artist = info.get("uploader") or info.get("channel") or (tracks[0]["artist"] if tracks else "Various Artists")
    artist = re.sub(r"\s*-\s*Topic$", "", str(artist).strip(), flags=re.I)
    title = str(info.get("title") or "Album").strip()
    title = re.sub(r"^Album\s*-\s*", "", title, flags=re.I).strip()
    return {
        "id": str(info.get("id") or hashlib.sha1(target.encode("utf-8")).hexdigest()[:12]),
        "title": title,
        "artist": artist,
        "year": info.get("release_year"),
        "artwork": artwork,
        "url": str(info.get("webpage_url") or target),
        "track_count": len(tracks),
        "tracks": tracks,
    }


resolve_collection = resolve_album


def search_albums(query: str, limit: int = 10, taste: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Search YouTube Music for full albums (or resolve a pasted album/playlist URL)."""
    query = query.strip()
    if not query:
        return []
    if is_collection_url(query):
        alb = resolve_album(query)
        return [{**alb, "kind": "album"}]

    albums: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        data = _ytm_post("search", {"query": query, "params": _YTM_PARAM_ALBUMS})
        for item in _parse_ytm_collections(data, kind="album"):
            key = item["url"]
            if key not in seen:
                seen.add(key)
                albums.append(item)
    except Exception as exc:
        log.warning("YTM album search failed: %s", exc)

    if not albums:
        try:
            albums = _yt_playlist_fallback(f"{query} album", kind="album", limit=limit)
        except Exception as exc:
            log.warning("Fallback album search failed: %s", exc)

    if taste and albums:
        from app.brain import taste as taste_engine

        albums.sort(key=lambda a: taste_engine.search_rerank_bonus(a, taste), reverse=True)
    return albums[:limit]


def search_playlists(query: str, limit: int = 12, taste: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Search YouTube Music for curated & community playlists (or resolve a pasted playlist URL)."""
    query = query.strip()
    if not query:
        return []
    if is_collection_url(query):
        pl = resolve_album(query)
        return [{**pl, "kind": "playlist"}]

    playlists: list[dict[str, Any]] = []
    seen: set[str] = set()
    for param in (_YTM_PARAM_FEATURED_PLAYLISTS, _YTM_PARAM_COMMUNITY_PLAYLISTS):
        try:
            data = _ytm_post("search", {"query": query, "params": param})
            for item in _parse_ytm_collections(data, kind="playlist"):
                key = item["url"]
                if key not in seen:
                    seen.add(key)
                    playlists.append(item)
        except Exception as exc:
            log.warning("YTM playlist search failed: %s", exc)

    if not playlists:
        try:
            playlists = _yt_playlist_fallback(query, kind="playlist", limit=limit)
        except Exception as exc:
            log.warning("Fallback playlist search failed: %s", exc)

    if taste and playlists:
        from app.brain import taste as taste_engine

        playlists.sort(key=lambda p: taste_engine.search_rerank_bonus(p, taste), reverse=True)
    return playlists[:limit]
