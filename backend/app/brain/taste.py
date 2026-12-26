"""Search-Learning & Taste Algorithm for NQ DJ.

Learns continuously from what the listener searches (tracks, albums, playlists),
adds from streams, likes, plays, and skips - with exponential recency decay so
today's taste leads while long-term favorites stay remembered.
"""

from __future__ import annotations

import math
import random
import re
import time
from typing import Any

from app.brain import genres, rules

_STOPWORDS = frozenset({
    "official", "audio", "video", "music", "lyric", "lyrics", "visualizer",
    "visualiser", "album", "playlist", "full", "song", "songs", "track",
    "tracks", "mix", "hits", "best", "new", "top", "the", "and", "for",
    "with", "feat", "featuring", "ft", "topic", "vevo", "hd", "4k", "youtube",
    "tiktok", "audius", "live", "version", "edit", "remix", "clean",
})

_DEFAULT_CHIPS = [
    "amapiano private school",
    "afro house",
    "r&b late night",
    "hip hop",
    "3-step afro tech",
    "deep house",
    "afrobeats",
    "uk garage",
]

PLAY_HALF_LIFE_DAYS = 14.0
SEARCH_HALF_LIFE_DAYS = 7.0


def infer_genre_from_text(text: str) -> str | None:
    """Infer a genre family from free text (search query, album or playlist title)."""
    return genres.genre_in_text(text, title=False)


def _primary_artist(artist: str | None) -> str:
    raw = (artist or "").strip().lower()
    if not raw or raw in ("unknown", "various artists", "youtube music"):
        return ""
    part = re.split(r"\s*(?:,|&|\bfeat\.?\b|\bft\.?\b|\bx\b)\s*", raw, maxsplit=1)[0].strip()
    return part


def _meaningful_tokens(text: str | None) -> list[str]:
    if not text:
        return []
    words = re.findall(r"[a-z0-9&']{3,}", text.lower())
    out: list[str] = []
    for w in words:
        w = w.strip("'")
        if len(w) >= 3 and w not in _STOPWORDS:
            out.append(w)
    return out


def _decay(ts: float | None, now: float, half_life_days: float) -> float:
    if not ts or ts <= 0:
        return 0.5
    age_days = max(0.0, (now - float(ts)) / 86400.0)
    return math.pow(0.5, age_days / half_life_days)


def _normalize_weights(raw: dict[str, float]) -> dict[str, float]:
    if not raw:
        return {}
    peak = max(raw.values())
    if peak <= 0:
        return {}
    return {k: round(v / peak, 4) for k, v in sorted(raw.items(), key=lambda kv: -kv[1]) if v > 0}


def build_profile(
    history_rows: list[dict[str, Any]],
    liked_tracks: list[dict[str, Any]],
    skip_counts: dict[int, int],
    search_events: list[dict[str, Any]],
    now: float | None = None,
) -> dict[str, Any]:
    """Build a recency-weighted listener taste profile from plays, likes, skips, and searches."""
    now_ts = float(now if now is not None else time.time())
    artist_scores: dict[str, float] = {}
    genre_scores: dict[str, float] = {}
    token_scores: dict[str, float] = {}
    bpm_buckets: dict[int, float] = {}
    bpm_sums: dict[int, float] = {}
    bpm_weights: dict[int, float] = {}
    energy_sum = 0.0
    energy_w = 0.0

    def _bump_genre(g_raw: str | None, text_fallback: str | None, w: float) -> None:
        fam = genres.family({"genre": g_raw or "", "title": text_fallback or ""}) or (
            infer_genre_from_text(text_fallback or "") if text_fallback else None
        )
        if fam:
            genre_scores[fam] = genre_scores.get(fam, 0.0) + w

    for h in history_rows:
        w = _decay(h.get("ts") or h.get("started_at"), now_ts, PLAY_HALF_LIFE_DAYS)
        art = _primary_artist(h.get("artist"))
        if art:
            artist_scores[art] = artist_scores.get(art, 0.0) + w
        _bump_genre(h.get("genre"), h.get("title"), w)
        bpm = h.get("bpm")
        if bpm and float(bpm) > 0:
            b = float(bpm)
            bucket = int(round(b / 10.0) * 10)
            bpm_buckets[bucket] = bpm_buckets.get(bucket, 0.0) + w
            bpm_sums[bucket] = bpm_sums.get(bucket, 0.0) + b * w
            bpm_weights[bucket] = bpm_weights.get(bucket, 0.0) + w
        en = h.get("energy")
        if en is not None:
            energy_sum += float(en) * w
            energy_w += w

    liked_ids: set[int] = set()
    for lt in liked_tracks:
        if lt.get("id") is not None:
            liked_ids.add(int(lt["id"]))
        w = 1.6
        art = _primary_artist(lt.get("artist"))
        if art:
            artist_scores[art] = artist_scores.get(art, 0.0) + w
        _bump_genre(lt.get("genre"), lt.get("title"), w)
        for tok in _meaningful_tokens(f"{lt.get('artist') or ''} {lt.get('title') or ''} {lt.get('album') or ''}"):
            token_scores[tok] = token_scores.get(tok, 0.0) + 0.6
        bpm = lt.get("bpm")
        if bpm and float(bpm) > 0:
            b = float(bpm)
            bucket = int(round(b / 10.0) * 10)
            bpm_buckets[bucket] = bpm_buckets.get(bucket, 0.0) + w
            bpm_sums[bucket] = bpm_sums.get(bucket, 0.0) + b * w
            bpm_weights[bucket] = bpm_weights.get(bucket, 0.0) + w

    recent_queries: list[str] = []
    seen_q: set[str] = set()
    search_artists: list[str] = []
    seen_sa: set[str] = set()
    ordered_searches = sorted(search_events, key=lambda e: float(e.get("ts") or 0.0), reverse=True)
    for ev in ordered_searches:
        base_w = float(ev.get("weight") or 1.0)
        w = base_w * _decay(ev.get("ts"), now_ts, SEARCH_HALF_LIFE_DAYS)
        q = (ev.get("query") or "").strip()
        if q and not q.startswith(("http://", "https://")):
            ql = q.lower()
            if ql not in seen_q:
                seen_q.add(ql)
                recent_queries.append(q)
            for tok in _meaningful_tokens(q):
                token_scores[tok] = token_scores.get(tok, 0.0) + w
        art = _primary_artist(ev.get("artist"))
        if art:
            artist_scores[art] = artist_scores.get(art, 0.0) + w * 1.25
            if art not in seen_sa:
                seen_sa.add(art)
                search_artists.append(art)
        _bump_genre(ev.get("genre"), q, w * 1.1)

    top_buckets = sorted(bpm_buckets.items(), key=lambda kv: -kv[1])[:3]
    bpm_zones = [round(bpm_sums[b] / max(bpm_weights[b], 1e-6), 1) for b, _w in top_buckets]

    return {
        "artist_weights": _normalize_weights(artist_scores),
        "genre_weights": _normalize_weights(genre_scores),
        "search_tokens": _normalize_weights(token_scores),
        "bpm_zones": bpm_zones,
        "energy_mean": round(energy_sum / energy_w, 3) if energy_w > 0 else 0.6,
        "liked_ids": sorted(liked_ids),
        "skipped": {int(k): int(v) for k, v in skip_counts.items()},
        "recent_queries": recent_queries[:15],
        "search_artists": search_artists[:10],
    }


def score_track(
    track: dict[str, Any],
    profile: dict[str, Any],
    recent_artists: list[str] | None = None,
) -> float:
    """Compute a bounded taste score in [-0.45, +0.35] so harmonic/BPM craft still leads."""
    if not profile:
        return 0.0
    score = 0.0
    tid = track.get("id")
    skipped = profile.get("skipped") or {}
    if tid is not None:
        skips = skipped.get(tid, skipped.get(str(tid), 0))
        if skips:
            score -= 0.25 * min(int(skips), 2)
        if tid in (profile.get("liked_ids") or []):
            score += 0.07

    art = _primary_artist(track.get("artist"))
    if art:
        score += 0.18 * float((profile.get("artist_weights") or {}).get(art, 0.0))

    fam = genres.family(track) or infer_genre_from_text(f"{track.get('genre') or ''} {track.get('title') or ''}")
    if fam:
        score += 0.12 * float((profile.get("genre_weights") or {}).get(fam, 0.0))

    tok_map = profile.get("search_tokens") or {}
    if tok_map:
        ttoks = set(_meaningful_tokens(f"{track.get('artist') or ''} {track.get('title') or ''} {track.get('album') or ''}"))
        if ttoks:
            hits = sorted((float(tok_map[t]) for t in ttoks if t in tok_map), reverse=True)[:3]
            if hits:
                score += 0.12 * min(1.0, sum(hits) / 1.5)

    bpm = track.get("bpm")
    zones = profile.get("bpm_zones") or []
    if bpm and float(bpm) > 0 and zones:
        b = float(bpm)
        if any(abs(rules.bpm_ratio(b, z) - 1.0) <= 0.06 for z in zones):
            score += 0.05

    if recent_artists and art:
        recent_norm = {_primary_artist(a) for a in recent_artists[-3:] if a}
        if art in recent_norm:
            score = min(0.35, score) - 0.06

    return round(max(-0.45, min(0.35, score)), 4)


def search_rerank_bonus(item: dict[str, Any], profile: dict[str, Any] | None) -> float:
    """Gentle 0..+2.0 curation tie-breaker for online search results."""
    if not profile:
        return 0.0
    bonus = 0.0
    art = _primary_artist(item.get("artist"))
    if art:
        bonus += 1.1 * float((profile.get("artist_weights") or {}).get(art, 0.0))
    tok_map = profile.get("search_tokens") or {}
    if tok_map:
        ttoks = set(_meaningful_tokens(f"{item.get('artist') or ''} {item.get('title') or ''}"))
        hits = [float(tok_map[t]) for t in ttoks if t in tok_map]
        if hits:
            bonus += 0.9 * min(1.0, sum(hits) / 2.0)
    return min(2.0, bonus)


def summarize_profile(profile: dict[str, Any]) -> str:
    """Concise natural-language taste summary for the AI brain."""
    if not profile:
        return "open-format listener"
    parts: list[str] = []
    genres_top = list((profile.get("genre_weights") or {}).keys())[:4]
    if genres_top:
        parts.append("top genres: " + ", ".join(genres_top))
    artists_top = [a.title() for a in list((profile.get("artist_weights") or {}).keys())[:4]]
    if artists_top:
        parts.append("top artists: " + ", ".join(artists_top))
    recent_q = (profile.get("recent_queries") or [])[:4]
    if recent_q:
        parts.append("recent searches: " + ", ".join(recent_q))
    zones = profile.get("bpm_zones") or []
    if zones:
        parts.append("BPM comfort zones: " + ", ".join(str(int(round(z))) for z in zones))
    return "; ".join(parts) or "open-format listener"


def suggested_queries(profile: dict[str, Any] | None, limit: int = 8) -> list[str]:
    """Personalized search chips learned from searches, liked artists, and top genres."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(q: str) -> None:
        clean = " ".join(q.strip().split())
        low = clean.lower()
        if clean and low not in seen and not low.startswith(("http://", "https://")):
            seen.add(low)
            out.append(clean)

    if profile:
        for q in (profile.get("recent_queries") or [])[:4]:
            _add(q)
        top_g = list((profile.get("genre_weights") or {}).keys())
        top_a = list((profile.get("artist_weights") or {}).keys())
        for a in top_a[:3]:
            _add(a.title())
        for g in top_g[:3]:
            _add(g)

    for fallback in _DEFAULT_CHIPS:
        if len(out) >= limit:
            break
        _add(fallback)
    return out[:limit]


def fresh_seed_queries(profile: dict[str, Any] | None, rng: random.Random, year: int) -> list[str]:
    """Searches that open a new session: the listener's lanes, but this year's music, and a different
    mix of lanes every time so two sessions never start from the same place."""
    prof = profile or {}
    top_g = list((prof.get("genre_weights") or {}).keys())[:5] or ["amapiano", "afro house", "deep house", "hip hop"]
    top_a = list((prof.get("artist_weights") or {}).keys())[:10]
    lanes = rng.sample(top_g, min(2, len(top_g)))
    seeds = [f"new {lanes[0]} {year}"]
    if top_a:
        seeds.append(f"{rng.choice(top_a).title()} new {year}")
    seeds += [f"new {g} {year}" for g in lanes[1:]]
    return seeds[:3]


def for_you_seed_queries(profile: dict[str, Any] | None) -> list[str]:
    """Best 3-4 YouTube Music search queries for a personalized 'For You' Auto-Mix station."""
    seeds: list[str] = []
    seen: set[str] = set()

    def _add(q: str) -> None:
        clean = " ".join(q.strip().split())
        low = clean.lower()
        if clean and low not in seen and not low.startswith(("http://", "https://")):
            seen.add(low)
            seeds.append(clean)

    if profile:
        for q in (profile.get("recent_queries") or [])[:2]:
            _add(q)
        top_a = list((profile.get("artist_weights") or {}).keys())
        top_g = list((profile.get("genre_weights") or {}).keys())
        if top_a and top_g:
            _add(f"{top_a[0].title()} {top_g[0]}")
        for a in top_a[:2]:
            _add(a.title())
        for g in top_g[:2]:
            _add(g)

    for fb in ("amapiano private school", "afro house", "r&b"):
        if len(seeds) >= 3:
            break
        _add(fb)
    return seeds[:4]
