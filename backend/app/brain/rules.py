"""Rule-based DJ logic: candidate filter, fallback next-track pick, transition planning.

NQ DJ decides on top of this. When NQ DJ is unsure (confidence < threshold) or offline,
these rules make the call on their own.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.analysis.camelot import camelot_distance
from app.brain import genres

PHASES = ["warm-up", "build", "peak", "cool-down"]
VIBES = PHASES + ["auto"]

TRANSITION_BARS = {
    "long_blend": 32, "quick_cut": 4, "filter_fade": 16, "echo_out": 8,
    "wash_out": 8, "brake": 2, "loop_roll": 4,
    "chop": 8, "tease": 8, "rewind": 2,
    "log_drum_swap": 16, "word_play": 8, "double_drop": 16, "siren_spin": 2,
    "stem_mashup": 16, "smart_fade": 16, "smart_transition": 16,
    "breakdown_bridge": 16, "loop_out": 8, "drum_bridge": 16,
}
# Styles that drop the new track in on its drop (the energy lands on the one).
DROP_STYLES = ("quick_cut", "loop_roll", "brake", "echo_out", "tease", "rewind", "siren_spin", "word_play")
FLAIRS = ("auto", "smooth", "creative", "turnt")
# How long each track plays before NQ DJ moves on (seconds). None = play to the outro.
MIX_STYLES: dict[str, tuple[int, int] | None] = {"auto": (110, 200), "radio": None, "club": (110, 200), "quick": (50, 100), "sample": (24, 48)}
TRANSITION_STYLES = list(TRANSITION_BARS)

SYNC_LIMIT = 0.08    # pitch range for a straight tempo sync
BRIDGE_LIMIT = 0.20  # gaps up to this are bridged: outgoing ramps up/down, incoming starts halfway
LOOPABLE = ("long_blend", "filter_fade", "log_drum_swap", "double_drop", "stem_mashup", "smart_fade", "smart_transition", "breakdown_bridge")
# drum_bridge never lets both melodies play at full level, so it is the smooth blend for clashing keys.
SYNCED = LOOPABLE + ("chop", "tease", "word_play", "loop_out", "drum_bridge")
# Moves that drop the next record in with little or no overlap. Fine for hip hop, rough everywhere else.
THROWN = ("quick_cut", "chop", "brake", "rewind", "siren_spin", "loop_roll", "word_play")  # both tracks sound together (or trade bars): tempos must match
# The outgoing stops dead (or echoes away) instead of overlapping: its vocals after the cut never clash.
CUT_OUT = ("quick_cut", "echo_out", "brake", "rewind", "siren_spin", "loop_roll")
VOCAL_ENTRY_MAX_BAR = 32  # a first vocal later than this is a long intro: use the usual entry
RAMP_BARS = 16

PHASE_ENERGY = {"warm-up": 0.4, "build": 0.6, "peak": 0.82, "cool-down": 0.45}
VOCAL_CLASH = 0.55

Track = dict[str, Any]

MAX_TRACK_SECONDS = 900  # longer files are DJ mixes or albums: never auto-picked

_YT_ID_TAIL_RE = re.compile(r"\s+([A-Za-z0-9_-]{11})(?=\s+(?:1080p|720p|480p|4k|hd|hq)\b|\s*$)")
_DL_PREFIX_RE = re.compile(r"^\s*(?:y2mate(?:\s*\.\s*com|\s+com)?|ytmp3|snaptik)\s*[-|:_\s]+", re.I)
_NOISE_BRACKET_RE = re.compile(
    r"[\(\[]\s*[^)\]]*\b(?:official|music\s+video|video|audio|lyric(?:s)?|visualizer|"
    r"radio\s+edit|main\s+mix|original\s+clean|original\s+mix|clean|hd|hq|1080p|720p|480p|4k|"
    r"ft\.?|feat\.?|featuring)\b[^)\]]*[\)\]]",
    re.I,
)
_NOISE_PHRASE_RE = re.compile(
    r"\b(?:official\s+music\s+video|official\s+video|official\s+audio|music\s+video|"
    r"lyric\s+video|lyrics|visualizer|radio\s+edit|main\s+mix|original\s+clean|"
    r"1080p|720p|480p|4k|hd|hq|audio|video)\b",
    re.I,
)
_FEAT_TAIL_RE = re.compile(r"\b(?:featuring|feat|ft)\.?\b.*$", re.I)
_FEAT_CAPTURE_RE = re.compile(r"\b(?:featuring|feat|ft)\.?\s+([^\(\)\[\]|'\"]+)", re.I)
_SWAP_HINT_RE = re.compile(
    r"(?:\b(?:official\s+(?:music\s+)?(?:video|audio)|music\s+video|lyric\s+video|visualizer)\b|"
    r"\[(?:[^\]]*(?:official|video|audio|mix))|\((?:[^)]*(?:official|video|audio)))",
    re.I,
)
_QUOTED_RE = re.compile(r"['\"]([^'\"]{2,})['\"]")
_SPLIT_DELIM_RE = re.compile(r"\s+(?:-|\u2013|\u2014|\|)\s+|\s{2,}")
_GENERIC_TITLES = {"", "track", "unknown", "untitled", "download", "song", "audio", "mix", "test", "sample", "demo"}


def _strip_yt_noise(raw: str) -> str:
    s = _DL_PREFIX_RE.sub("", (raw or "").strip())
    m = _YT_ID_TAIL_RE.search(s)
    if m:
        tok = m.group(1)
        if any(c.isdigit() for c in tok) or (any(c.isupper() for c in tok[1:]) and any(c.islower() for c in tok)):
            s = s[:m.start()] + s[m.end():]
    s = re.sub(r"#\S+", " ", s)
    return s.strip()


def _norm_words(raw: str) -> str:
    s = raw.replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return " ".join(s.split())


def _clean_song_part(raw: str, strip_feat: bool = True) -> str:
    s = _strip_yt_noise(raw)
    s = _NOISE_BRACKET_RE.sub(" ", s)
    s = _NOISE_PHRASE_RE.sub(" ", s)
    if strip_feat:
        s = _FEAT_TAIL_RE.sub("", s)
    return _norm_words(s)


def _primary_artist(cleaned_artist: str) -> str:
    parts = re.split(r"\s*(?:,|&|\bx\b|\bvs\.?\b)\s*", cleaned_artist, maxsplit=1)
    return parts[0].strip() if parts else cleaned_artist.strip()


def song_keys(t: Track | None) -> set[str]:
    """Canonical normalized keys for duplicate-upload song detection across YouTube/local metadata."""
    return set(_song_keys((t.get("title") or "").strip(), (t.get("artist") or "").strip())) if t else set()


@lru_cache(maxsize=8192)
def _song_keys(raw_title: str, raw_artist: str) -> frozenset[str]:
    """Remembered per name: a long set compares every candidate with every song it has played."""
    stripped_title = re.sub(r"(?<=\w)['\u2019](?=\w)", "", _strip_yt_noise(raw_title))
    stripped_artist = re.sub(r"(?<=\w)['\u2019](?=\w)", "", _strip_yt_noise(raw_artist))

    ct = _clean_song_part(raw_title, strip_feat=True)
    ca_raw = _clean_song_part(raw_artist, strip_feat=True)
    ca = _primary_artist(ca_raw) if ca_raw else ""

    keys: set[str] = set()

    def _add_pair(a: str, b: str) -> None:
        a, b = _norm_words(a), _norm_words(b)
        if a and b and a != b and a not in _GENERIC_TITLES and b not in _GENERIC_TITLES:
            lo, hi = sorted((a, b))
            keys.add(f"pair:{lo}|{hi}")

    def _add_title(title_part: str) -> None:
        tp = _norm_words(title_part)
        if not tp or tp in _GENERIC_TITLES:
            return
        words = tp.split()
        if len(words) >= 2 and len(tp) >= 7:
            keys.add(f"title:{tp}")

    # Capture featured artists across both fields (e.g. "Distance ft Feza" vs "Zulu Queens (Ft. Feza)")
    feats: list[str] = []
    for src in (stripped_title, stripped_artist):
        for m in _FEAT_CAPTURE_RE.finditer(src):
            f_clean = _primary_artist(_clean_song_part(m.group(1), strip_feat=True))
            if f_clean and f_clean not in _GENERIC_TITLES:
                feats.append(f_clean)

    swapped = bool(stripped_artist and _SWAP_HINT_RE.search(stripped_artist) and not _SWAP_HINT_RE.search(stripped_title))
    if ct and ca:
        _add_pair(ct, ca)
    elif ct and ca_raw:
        _add_pair(ct, ca_raw)

    # Check quoted substring inside title ("Black Motion featuring Miss P 'It's You'")
    quoted_match = _QUOTED_RE.search(stripped_title)
    if quoted_match:
        q_title = _clean_song_part(quoted_match.group(1), strip_feat=True)
        before_feat = _clean_song_part(_FEAT_TAIL_RE.sub("", stripped_title[:quoted_match.start()]), strip_feat=True)
        before_artist = _primary_artist(before_feat) if before_feat else ""
        if q_title:
            _add_title(q_title)
            if before_artist:
                _add_pair(q_title, before_artist)

    # Check delimiter-separated "Artist - Title" or "Artist   Title" embedded in raw_title
    segments = [seg.strip() for seg in _SPLIT_DELIM_RE.split(stripped_title) if seg.strip()]
    if len(segments) >= 2:
        p0 = _primary_artist(_clean_song_part(segments[0], strip_feat=True))
        p1 = _clean_song_part(segments[1], strip_feat=True)
        if p0 and p1:
            _add_pair(p0, p1)
            _add_title(p1)
            for f_clean in feats:
                keys.add(f"tfeat:{p1}|{f_clean}")

    # Pick the clearest song-title field (ca when metadata is swapped, otherwise ct)
    primary_song = ca_raw if swapped and ca_raw else ct
    if primary_song and primary_song not in _GENERIC_TITLES:
        # Strip leading artist prefix if duplicated inside title (e.g. "Black Motion Trap En Los")
        if ca and primary_song.startswith(ca + " ") and len(primary_song) > len(ca) + 1:
            trimmed = primary_song[len(ca) + 1:].strip()
            _add_pair(ca, trimmed)
            primary_song = trimmed
        _add_title(primary_song)
        for f_clean in feats:
            keys.add(f"tfeat:{primary_song}|{f_clean}")

    return frozenset(keys)


def same_song(a: Track | None, b: Track | None) -> bool:
    """True when two tracks are the same recording or duplicate uploads of the same song."""
    if not a or not b:
        return False
    if a.get("id") is not None and a.get("id") == b.get("id"):
        return True
    ka, kb = song_keys(a), song_keys(b)
    return bool(ka and kb and (ka & kb))


def dedupe_tracks(tracks: list[Track], blocked_tracks: list[Track] | None = None) -> list[Track]:
    """Filter out duplicate track IDs and duplicate-song uploads against blocked_tracks and within tracks."""
    seen_ids: set[int] = set()
    seen_keys: set[str] = set()
    for bt in (blocked_tracks or []):
        if bt.get("id") is not None:
            seen_ids.add(bt["id"])
        seen_keys.update(song_keys(bt))
    out: list[Track] = []
    for t in tracks:
        tid = t.get("id")
        if tid is not None and tid in seen_ids:
            continue
        tkeys = song_keys(t)
        if tkeys and (tkeys & seen_keys):
            continue
        out.append(t)
        if tid is not None:
            seen_ids.add(tid)
        seen_keys.update(tkeys)
    return out


# ---------------------------------------------------------------- helpers

def bpm_ratio(a: float, b: float) -> float:
    """Pitch change needed to bring b to a's tempo, allowing half/double time. 1.0 = no change."""
    best = float("inf")
    for mult in (0.5, 1.0, 2.0):
        r = a / (b * mult)
        if abs(r - 1) < abs(best - 1):
            best = r
    return best


def bpm_compatible(a: float, b: float, tolerance: float = 0.08) -> bool:
    return abs(bpm_ratio(a, b) - 1) <= tolerance


def key_distance(a: Track, b: Track) -> int:
    try:
        return camelot_distance(a["camelot"], b["camelot"])
    except (KeyError, ValueError, TypeError):
        return 6


def same_genre(a: Track, b: Track) -> bool:
    ga, gb = (a.get("genre") or "").lower(), (b.get("genre") or "").lower()
    return bool(ga) and ga == gb


_GROOVE_FAMILIES = ("amapiano", "3-step", "afro house", "deep house", "house", "tech house", "gqom", "kwaito")
_GROOVE_TITLE_RE = re.compile(r"\b(?:amapiano|log drum|3[- ]step|gqom|afro house|afro tech)\b", re.I)


def _is_groove_genre(t: Track) -> bool:
    """Log-drum / house groove music, where a bass(line) swap is the signature move. Uses the genre
    tag; the title only counts when there is no tag and it names the style outright."""
    fam = genres.family(t)
    if fam:
        return fam in _GROOVE_FAMILIES
    if (t.get("genre") or "").strip():
        return False
    return bool(_GROOVE_TITLE_RE.search(f"{t.get('title') or ''} {t.get('artist') or ''}"))


def _fam_in(t: Track, *families: str) -> bool:
    return genres.family(t) in families


def target_energy(current: Track | None, phase: str, recent_energies: list[float] | None = None, cadence: int = 3) -> float:
    base = PHASE_ENERGY.get(phase, 0.6)
    if current is None:
        return base
    cur = current.get("energy") or 0.5
    step = {"warm-up": 0.02, "build": 0.07, "peak": 0.03, "cool-down": -0.07}.get(phase, 0.0)
    target = 0.5 * base + 0.5 * (cur + step)
    # Rollercoaster wave: after N consecutive high-energy peak tracks (>= 0.76), insert a breather dip.
    win = max(2, min(5, int(round(cadence))))
    if phase == "peak" and recent_energies and len(recent_energies) >= win and all(e >= 0.76 for e in recent_energies[-win:]):
        target = max(0.50, target - 0.14)
    return target


def key_relation(a: Track, b: Track) -> str:
    kd = key_distance(a, b)
    return {0: "same key: perfect", 1: "adjacent on the Camelot wheel: harmonic",
            2: "two steps: a little tense"}.get(kd, f"clash ({kd} steps on the Camelot wheel): avoid long overlaps")


def reason_line(current: Track | None, nxt: Track) -> str:
    if current is None:
        return f"opener: {nxt['camelot']}, {nxt['bpm']:.0f} BPM, energy {nxt['energy']:.2f}"
    de = (nxt.get("energy") or 0) - (current.get("energy") or 0)
    return (
        f"key {current['camelot']}->{nxt['camelot']}, "
        f"BPM {current['bpm']:.0f}->{nxt['bpm']:.0f}, energy {de:+.2f}"
    )


# ---------------------------------------------------------------- candidates

def repeat_pool(current: Track | None, library: list[Track], recent_ids: list[int],
                exclude_ids: list[int] | None = None) -> list[Track]:
    """Every track has played: allow repeats, but keep the most recent ones blocked.

    recent_ids is newest first. Blocks the newest half of the crate, then fewer, so the set
    rotates through the tracks heard longest ago instead of bouncing between two.
    """
    hard = set(exclude_ids or []) | ({current["id"]} if current else set())
    usable = [t for t in library if t.get("bpm") and (t.get("duration") or 0) <= MAX_TRACK_SECONDS]
    n = len(usable) // 2
    while True:
        blocked = hard | set(recent_ids[:n])
        blocked_tracks = ([current] if current is not None else []) + [t for t in usable if t["id"] in blocked]
        pool = dedupe_tracks([t for t in usable if t["id"] not in blocked], blocked_tracks)
        if pool or n == 0:
            return pool
        n //= 2


def candidates(
    current: Track | None,
    library: list[Track],
    recent_ids: list[int],
    exclude_ids: list[int] | None = None,
    limit: int = 20,
    phase: str = "build",
    taste: dict | None = None,
) -> list[Track]:
    """Pre-filter to <= limit tracks. Relaxes constraints step by step so auto mode never starves."""
    blocked = set(recent_ids) | set(exclude_ids or [])
    if current is not None:
        blocked.add(current["id"])
    library = [t for t in library if (t.get("duration") or 0) <= MAX_TRACK_SECONDS]
    blocked_tracks = ([current] if current is not None else []) + [t for t in library if t["id"] in blocked]
    pool = dedupe_tracks([t for t in library if t["id"] not in blocked and t.get("bpm")], blocked_tracks)
    if not pool:  # whole crate played: bring back the tracks heard longest ago
        pool = repeat_pool(current, library, recent_ids, exclude_ids)
    if current is None:
        return sorted(pool, key=lambda t: rule_score(None, t, phase) + 0.5 * taste_bonus(t, taste), reverse=True)[:limit]

    steps = [
        lambda t: bpm_compatible(current["bpm"], t["bpm"], 0.08) and key_distance(current, t) <= 1,
        lambda t: bpm_compatible(current["bpm"], t["bpm"], 0.08) and key_distance(current, t) <= 2,
        lambda t: bpm_compatible(current["bpm"], t["bpm"], 0.08),
        lambda t: bpm_compatible(current["bpm"], t["bpm"], 0.15),
        lambda t: True,
    ]
    chosen: list[Track] = []
    for rule in steps:
        chosen = [t for t in pool if rule(t)]
        if len(chosen) >= min(2, len(pool)):
            break
    chosen.sort(key=lambda t: rule_score(current, t, phase) + 0.5 * taste_bonus(t, taste), reverse=True)
    return chosen[:limit]


def bpm_airlock_bonus(current: Track | None, t: Track, target_bpm: float | None = None) -> float:
    """Reward stepping-stone tracks when bridging a wide BPM gap (>12%) toward a target tempo."""
    if not current or not target_bpm or not current.get("bpm") or not t.get("bpm"):
        return 0.0
    cur_bpm = float(current["bpm"])
    cand_bpm = float(t["bpm"])
    gap_to_target = abs(bpm_ratio(cur_bpm, target_bpm) - 1)
    if gap_to_target <= 0.12:
        return 0.0
    step_from_cur = abs(bpm_ratio(cur_bpm, cand_bpm) - 1)
    if step_from_cur > 0.10:
        return 0.0
    rem_to_target = abs(bpm_ratio(cand_bpm, target_bpm) - 1)
    progress = gap_to_target - rem_to_target
    if progress >= 0.25 * gap_to_target:
        return 0.14
    return 0.0


def tuner_bonus(
    t: Track,
    tuner: str = "balanced",
    play_counts: dict[int, int] | None = None,
    liked_ids: set[int] | None = None,
    top_genre: str | None = None,
) -> float:
    """Spotify/YTM-style Queue Tuner: bias picks toward familiar, discovery, or deep_cuts."""
    if tuner == "balanced" or not tuner:
        return 0.0
    tid = t.get("id")
    plays = (play_counts or {}).get(tid, 0) if tid is not None else 0
    liked = tid in (liked_ids or set()) if tid is not None else False
    if tuner == "familiar":
        return (0.18 if liked else 0.0) + 0.04 * min(plays, 3)
    if tuner == "discovery":
        if plays == 0:
            return 0.18
        return -0.08 if plays >= 3 else 0.0
    if tuner == "deep_cuts":
        bonus = 0.0
        if plays <= 1 and float(t.get("energy") or 0.5) <= 0.68:
            bonus += 0.15
        g = (t.get("genre") or "").strip().lower()
        if top_genre and g and g != top_genre.lower():
            bonus += 0.08
        return bonus
    return 0.0


def rule_score(
    current: Track | None,
    t: Track,
    phase: str,
    recent_energies: list[float] | None = None,
    target_bpm: float | None = None,
    tuner: str = "balanced",
    play_counts: dict[int, int] | None = None,
    liked_ids: set[int] | None = None,
    top_genre: str | None = None,
) -> float:
    """Higher is better: best Camelot match, closest BPM, energy step toward the phase target."""
    energy_gap = abs((t.get("energy") or 0.5) - target_energy(current, phase, recent_energies))
    tb = tuner_bonus(t, tuner, play_counts, liked_ids, top_genre)
    if current is None:
        return 1.0 - energy_gap + tb
    kd = key_distance(current, t)
    key_score = {0: 1.0, 1: 0.85, 2: 0.45}.get(kd, 0.1)
    bpm_gap = abs(bpm_ratio(current["bpm"], t["bpm"]) - 1)
    bpm_score = max(0.0, 1 - bpm_gap / BRIDGE_LIMIT) - (0.15 if bpm_gap > SYNC_LIMIT else 0.0)
    genre = 0.1 if same_genre(current, t) else 0.0
    # Key matters more in melodic styles (trance, deep house) than in percussive ones (gqom, hip hop).
    key_w = 0.25 + 0.25 * genres.pair_harmonic(current, t)
    return (key_w * key_score + 0.3 * bpm_score + 0.3 * (1 - min(energy_gap / 0.4, 1)) + genre
            + tempo_ride(current, t, phase) - artist_repeat(current, t)
            + bpm_airlock_bonus(current, t, target_bpm) + tb)


def tempo_ride(current: Track, t: Track, phase: str) -> float:
    """Riding the pitch: a set lifts about 1 BPM a track while it builds and eases down in the
    cool-down. Small tie-breaker for a step in the right direction (0-4%)."""
    step = 1 / bpm_ratio(current["bpm"], t["bpm"]) - 1  # + means the incoming is faster
    prof = genres.profile(t)
    if 0.004 < step <= 0.04 and prof and t["bpm"] > prof.tempo[1]:
        # Never ride a genre past its native tempo (amapiano: "the aim is not to sweat").
        return -0.02
    want = {"build": 1, "peak": 1, "cool-down": -1}.get(phase, 0)
    if not want or abs(step) < 0.004 or abs(step) > 0.04:
        return 0.0
    return 0.04 if (step > 0) == (want > 0) else -0.02


def artist_repeat(current: Track | None, t: Track) -> float:
    """Small penalty for the same artist twice in a row: a good set moves between artists.
    Only a tie-breaker - it never outweighs a better key or tempo match."""
    if current is None:
        return 0.0
    a, b = (current.get("artist") or "").strip().lower(), (t.get("artist") or "").strip().lower()
    return 0.06 if a and a == b else 0.0


def taste_bonus(t: Track, taste: dict | None, recent_artists: list[str] | None = None) -> float:
    """Nudge from listening & search memory: favourite artists/genres/searches up, skipped tracks down."""
    if not taste:
        return 0.0
    if "profile" in taste and isinstance(taste["profile"], dict):
        from app.brain import taste as taste_engine

        return taste_engine.score_track(t, taste["profile"], recent_artists=recent_artists)
    bonus = -0.25 * min(taste.get("skipped", {}).get(t["id"], 0), 2)
    fav = [g for g, _n in taste.get("genres", [])]
    if t.get("genre") and t["genre"] in fav:
        bonus += 0.08 * (len(fav) - fav.index(t["genre"])) / len(fav)
    return bonus


def pick_next(
    current: Track | None,
    cands: list[Track],
    phase: str,
    taste: dict | None = None,
    recent_energies: list[float] | None = None,
    target_bpm: float | None = None,
    tuner: str = "balanced",
    play_counts: dict[int, int] | None = None,
    liked_ids: set[int] | None = None,
    recent_artists: list[str] | None = None,
) -> Track | None:
    if not cands:
        return None
    top_genre = (taste or {}).get("genres", [[None]])[0][0] if (taste or {}).get("genres") else None
    return max(
        cands,
        key=lambda t: rule_score(
            current, t, phase,
            recent_energies=recent_energies, target_bpm=target_bpm,
            tuner=tuner, play_counts=play_counts, liked_ids=liked_ids, top_genre=top_genre,
        ) + taste_bonus(t, taste, recent_artists=recent_artists),
    )


def switch_candidates(current: Track, library: list[Track], recent_ids: list[int], exclude_ids: list[int] | None = None,
                      limit: int = 20) -> list[Track]:
    """'Switch it up': still mixable (BPM within 15%), but a different genre or a clear energy change."""
    blocked = set(recent_ids) | set(exclude_ids or []) | {current["id"]}
    blocked_tracks = [current] + [t for t in library if t["id"] in blocked]
    pool = dedupe_tracks(
        [t for t in library if t["id"] not in blocked and t.get("bpm") and bpm_compatible(current["bpm"], t["bpm"], 0.15)
         and (t.get("duration") or 0) <= MAX_TRACK_SECONDS],
        blocked_tracks,
    )
    if not pool:  # whole crate played: a switch still has to land somewhere
        pool = [t for t in repeat_pool(current, library, recent_ids, exclude_ids)
                if bpm_compatible(current["bpm"], t["bpm"], 0.15)] or repeat_pool(current, library, recent_ids, exclude_ids)
    fresh = [t for t in pool if not same_genre(current, t)
             or abs((t.get("energy") or 0.5) - (current.get("energy") or 0.5)) > 0.15]
    chosen = fresh or pool
    chosen.sort(key=lambda t: (key_distance(current, t), abs(bpm_ratio(current["bpm"], t["bpm"]) - 1)))
    return chosen[:limit]


def transition_smoothness(a: Track, b: Track) -> int:
    """0 clashing, 1 noticeable but okay, 2 smooth, 3 seamless (same scale as the NQ DJ Score)."""
    kd = key_distance(a, b)
    bpm_gap = abs(bpm_ratio(a["bpm"], b["bpm"]) - 1)
    if kd > 2 or bpm_gap > BRIDGE_LIMIT:
        return 0
    if kd == 2 or bpm_gap > 0.04:
        return 1
    if kd == 0 and bpm_gap < 0.015:
        return 3
    return 2


# ---------------------------------------------------------------- transitions

def resolve_mix_style(a: Track, b: Track | None = None, phase: str = "build", mix_style: str = "club") -> str:
    """When mix_style is 'auto', pick radio, club, or quick from track duration, energy, genre, and set phase."""
    if mix_style != "auto":
        return mix_style if mix_style in ("radio", "club", "quick", "sample") else "club"
    dur = float(a.get("duration") or 180.0)
    en = float(a.get("energy") or 0.5)
    genre = (a.get("genre") or "").lower()
    if b is not None and abs(bpm_ratio(a["bpm"], b["bpm"]) - 1) > BRIDGE_LIMIT:
        return "quick"
    prof = genres.profile(a)
    quick_genre = bool(prof and (prof.kind in ("song", "bass") or prof.family == "gqom")) or any(
        g in genre for g in ("hip", "drill", "gqom", "d&b", "trap"))
    if dur <= 135 or (phase == "peak" and en >= 0.78 and quick_genre):
        return "quick"
    if phase in ("warm-up", "cool-down") and en < 0.56 and dur <= 280:
        return "radio"
    return "club"


def resolve_flair(a: Track, b: Track | None = None, phase: str = "build", flair: str = "smooth") -> str:
    """When flair is 'auto', pick smooth, creative, or turnt from set phase, track energy, and transition delta."""
    if flair != "auto":
        return flair if flair in ("smooth", "creative", "turnt") else "creative"
    en_a = float(a.get("energy") or 0.5)
    en_b = float((b or a).get("energy") or en_a)
    delta = en_b - en_a
    if phase == "peak" and (max(en_a, en_b) >= 0.72 or delta >= 0.15):
        return "turnt"
    if phase in ("warm-up", "cool-down") and max(en_a, en_b) < 0.56 and abs(delta) < 0.12:
        return "smooth"
    return "creative"


def _vocal_mean(t: Track) -> float:
    v = t.get("vocal_bars") or []
    return sum(v) / len(v) if v else 0.0


def style_options(a: Track, b: Track, phase: str, mix_style: str = "club", flair: str = "smooth") -> list[str]:
    """Transition styles that suit this pair, best first. Flair adds the DJ routines."""
    is_auto = mix_style == "auto" or flair == "auto"
    mix_style = resolve_mix_style(a, b, phase, mix_style)
    flair = resolve_flair(a, b, phase, flair)
    base = _base_options(a, b, phase, mix_style)
    kd = key_distance(a, b)
    bpm_gap = abs(bpm_ratio(a["bpm"], b["bpm"]) - 1)
    synced_ok = bpm_gap <= BRIDGE_LIMIT
    base = genre_shape(base, a, b, kd, bpm_gap, routines_ok=flair != "smooth")

    def _finish(opts: list[str]) -> list[str]:
        if mix_style == "sample" and synced_ok and kd <= 2:
            pri = ["smart_transition", "smart_fade", "quick_cut", "loop_roll", "echo_out", "long_blend"]
            return pri + [s for s in opts if s not in pri]
        return opts

    pa, pb = genres.profile(a), genres.profile(b)
    same_fam = bool(pa and pb and pa.family == pb.family)
    sig_allowed = [
        s for s in (pa.signature if pa else ())
        if _style_allowed(s, kd, bpm_gap) and (flair != "smooth" or s not in ROUTINES)
    ] if same_fam and synced_ok and kd <= 2 else []

    delta = (b.get("energy") or 0.5) - (a.get("energy") or 0.5)
    has_vocals = _vocal_mean(a) > 0.35
    vocal_overlap = has_vocals and _vocal_mean(b) > 0.35

    if flair == "smooth":
        if is_auto and synced_ok and kd <= 2:
            if same_fam and sig_allowed and bpm_gap <= 0.03 and not vocal_overlap:
                return _finish(sig_allowed + [s for s in base if s not in sig_allowed])
            return _finish(["smart_transition"] + [s for s in base if s != "smart_transition"])
        return _finish(base)
    cross_genre = bool(a.get("genre") and b.get("genre") and not same_genre(a, b))
    groove = _is_groove_genre(a) or _is_groove_genre(b)
    routines: list[str] = []
    if synced_ok and kd <= 2 and (is_auto or bpm_gap > 0.03 or vocal_overlap or cross_genre):
        routines.append("smart_transition")  # adaptive 16-bar pitch-bridged & EQ-pocketed transition
    if flair == "creative" and synced_ok and kd <= 2 and (phase in ("warm-up", "cool-down") or delta < -0.1):
        routines.append("smart_fade")  # smooth 16-bar studio fade for warm-up/cool-down or energy step-downs
    if synced_ok and kd <= 2 and delta > 0.05:
        routines.append("tease")  # tease the new drop over the outgoing hook, then switch
    if synced_ok and kd > 2:
        routines.append("drum_bridge")  # blend the drums, swap the melodies one at a time: no clash, no gap
    if synced_ok and _hip(a) and _hip(b):
        routines.append("chop")  # trading bars is hip hop craft; elsewhere it sounds like the next track was thrown in
    if synced_ok and kd <= 1 and (phase == "peak" or (b.get("energy") or 0.5) >= 0.72):
        routines.append("double_drop")  # layer both drops with swapped lows for massive peak energy
    if synced_ok and kd <= 2 and groove:
        routines.append("log_drum_swap")  # signature SA amapiano / afro house sub-bass & log-drum swap
    if synced_ok and kd <= 2 and has_vocals:
        routines.append("stem_mashup")  # live vocal acapella over incoming instrumental groove
    if synced_ok and kd <= 2 and (genres.pair_harmonic(a, b) >= 0.7 or _fam_in(a, "melodic", "psytrance", "deep house")):
        routines.append("breakdown_bridge")  # align breakdown/build into the incoming drop
    if synced_ok and kd <= 2 and (mix_style == "quick" or len(_downbeats(a)) < 48 or _fam_in(a, "r&b", "soul & funk", "pop", "disco", "lo-fi")):
        routines.append("loop_out")  # lock a tight 4-bar tail loop on short outros
    if synced_ok and (has_vocals or _hip(a) or _fam_in(a, "r&b") or "r&b" in (a.get("genre") or "")):
        routines.append("word_play")  # isolate vocal hook, echo-loop the phrase, slam incoming drop
    if flair == "turnt":
        if synced_ok and "chop" not in routines:
            routines.append("chop")
        if synced_ok and kd <= 2 and "tease" not in routines:
            routines.append("tease")
        if synced_ok and kd <= 2 and "stem_mashup" not in routines:
            routines.append("stem_mashup")
        if synced_ok and "word_play" not in routines:
            routines.append("word_play")
        routines.append("siren_spin")
        routines.append("rewind")
        sig_routines = [s for s in sig_allowed if s in routines or s in (pa.signature[:2] if pa else ())]
        merged = sig_routines + [s for s in routines if s not in sig_routines]
        ordered = merged + [s for s in base if s not in merged]
        if not (_hip(a) or _hip(b)):
            # Turnt still means mixed: fire blends (double drop, log drum swap, tease) lead, tricks come last,
            # unless cutting is the genre's own craft (dancehall, jersey club, phonk keep their signature cuts).
            keep = set(sig_allowed)
            ordered = [s for s in ordered if s not in THROWN or s in keep] + [s for s in ordered if s in THROWN and s not in keep]
        return _finish(ordered)
    # creative: same-genre signature craft leads, then context-matched routines, then classic moves
    extra = [s for s in ("stem_mashup", "log_drum_swap", "word_play", "double_drop", "tease", "chop")
             if s not in routines and synced_ok and (s not in ("tease", "log_drum_swap", "double_drop", "stem_mashup") or kd <= 2)]
    if sig_allowed:
        if pa and pa.blend_bars <= 4:
            lead_sig = list(sig_allowed)  # live-band music: its own cuts and fades, no beat blend to lead with
        elif is_auto or bpm_gap > 0.03 or vocal_overlap:
            lead_sig = (["smart_transition"] if "smart_transition" in routines else []) + sig_allowed
        elif mix_style == "radio" or delta < -0.1:
            lead_sig = (["smart_fade"] if "smart_fade" in routines else []) + sig_allowed
        elif delta >= 0.15 and "tease" in routines:
            lead_sig = ["tease"] + sig_allowed
        else:
            sig_contextual = [s for s in sig_allowed if s in routines or s in base]
            sig_rest = [s for s in sig_allowed if s not in sig_contextual]
            lead_sig = sig_contextual + sig_rest
        lead_sig = list(dict.fromkeys(lead_sig))
        out_opts = lead_sig + [s for s in routines if s not in lead_sig] + [s for s in base if s not in lead_sig and s not in routines]
    else:
        out_opts = routines + [s for s in base if s not in routines]
    return _finish(out_opts + [s for s in extra if s not in out_opts])


def cuts_fit(a: Track, b: Track) -> bool:
    """Genres where cutting is the craft (hip hop, dancehall, jersey club, phonk...), so throw-ins are fair."""
    if _hip(a) or _hip(b):
        return True
    pa = genres.profile(a)
    return bool(pa and pa.signature and pa.signature[0] in THROWN and genres.family(a) == genres.family(b))


def _hip(t: Track) -> bool:
    return _fam_in(t, "hip hop") or "hip" in (t.get("genre") or "").lower()


ROUTINES = ("chop", "tease", "rewind", "siren_spin", "word_play", "stem_mashup", "double_drop", "loop_roll", "brake",
            "log_drum_swap", "breakdown_bridge", "loop_out")
HIDE_MOVES = (("echo_out", 1.6), ("wash_out", 1.2), ("quick_cut", 0.9), ("filter_fade", 0.4))
_LONG_STYLES = ("long_blend", "smart_fade", "filter_fade", "log_drum_swap", "stem_mashup")


def _style_allowed(s: str, kd: int, gap: float) -> bool:
    """The same guards plan_transition enforces, so genre habits never add a move that can't work."""
    if s in SYNCED and gap > BRIDGE_LIMIT:
        return False
    if s in ("tease",) + LOOPABLE and kd > 2:
        return False
    if s == "double_drop" and kd > 1:
        return False
    return True


def genre_shape(base: list[str], a: Track, b: Track, kd: int, gap: float, routines_ok: bool = True) -> list[str]:
    """Reorder the classic moves the way a specialist DJ of this genre would.

    Same family: its signature moves come forward (hip hop leads with cuts and echo outs, amapiano
    with the log drum swap, drum & bass with the double drop) and song-based records lose the long
    blends. A real genre switch (house into hip hop, amapiano into afrobeats with a tempo gap):
    hide the change with an echo out, a reverb wash or a cut instead of a long side-by-side blend.
    Unknown genres keep the order as it is."""
    pa, pb = genres.profile(a), genres.profile(b)
    if not pa and not pb:
        return base
    if pa and pb and pa.family == pb.family:
        allowed = [s for s in pa.signature if s in base or routines_ok or s not in ROUTINES]
        if pa.kind not in ("song", "bass"):
            # club and melodic music already favour long blends: keep the order, offer the signature too
            return base + [s for s in allowed if s not in base and _style_allowed(s, kd, gap)]
        lead = allowed
    elif genres.is_switch(a, b) or (pa and pb and pa.family != pb.family and gap > 0.10):
        lead = [s for s, _ in HIDE_MOVES]
    else:
        return base
    lead = [s for s in lead if s in base or _style_allowed(s, kd, gap)]
    rest = [s for s in base if s not in lead]
    if pa and pb and pa.family == pb.family and pa.kind == "song":
        # song-based records: no long side-by-side blends unless nothing else fits
        rest = [s for s in rest if s not in _LONG_STYLES] + [s for s in rest if s in _LONG_STYLES]
    return lead + rest


def _base_options(a: Track, b: Track, phase: str, mix_style: str) -> list[str]:
    delta = (b.get("energy") or 0.5) - (a.get("energy") or 0.5)
    bpm_gap = abs(bpm_ratio(a["bpm"], b["bpm"]) - 1)
    if key_distance(a, b) > 2 and bpm_gap <= BRIDGE_LIMIT:
        if delta > 0.25:
            return ["drum_bridge", "echo_out", "loop_roll", "wash_out"]
        if delta < -0.1:
            return ["drum_bridge", "wash_out", "echo_out", "quick_cut"]
        return ["drum_bridge", "echo_out", "wash_out", "loop_roll"]
    if key_distance(a, b) > 2 or bpm_gap > BRIDGE_LIMIT:
        if delta > 0.1:
            return ["loop_roll", "quick_cut", "brake"]
        if delta < -0.1:
            return ["quick_cut", "brake", "wash_out", "echo_out"]
        return ["quick_cut", "loop_roll", "brake", "echo_out"]
    if bpm_gap > 0.03:
        return ["smart_transition", "filter_fade", "long_blend", "smart_fade"]
    if _vocal_mean(a) > 0.35 and _vocal_mean(b) > 0.35:
        return ["smart_transition", "filter_fade", "echo_out", "long_blend"]
    if delta > 0.25:
        return ["loop_roll", "quick_cut", "long_blend", "smart_transition"]
    if delta < -0.25:
        return ["smart_fade", "wash_out", "echo_out", "quick_cut"]
    if phase == "peak" and delta < -0.1:
        return ["echo_out", "wash_out", "smart_fade", "long_blend"]
    if delta < -0.1:
        return ["smart_fade", "wash_out", "filter_fade", "long_blend"]
    if a.get("genre") and b.get("genre") and not same_genre(a, b):
        return ["filter_fade", "smart_transition", "smart_fade", "echo_out", "long_blend"]
    if mix_style == "quick":
        return ["quick_cut", "loop_roll", "echo_out", "long_blend"]
    if phase in ("warm-up", "cool-down"):
        return ["smart_fade", "smart_transition", "long_blend", "filter_fade", "wash_out"]
    return ["long_blend", "filter_fade", "wash_out", "smart_fade", "smart_transition"]


def pick_style(
    a: Track,
    b: Track,
    phase: str,
    recent: list[str] | None = None,
    mix_style: str = "club",
    flair: str = "smooth",
    learned: dict[str, float] | None = None,
    rng: Any = None,
    explore: float = 0.12,
    priors: dict[str, dict[str, float]] | None = None,
) -> str:
    """Best-suited style: musical fit first, then what the listener has rated up or down,
    skipping the last two moves so the set doesn't sound samey. Now and then (not in SMOOTH)
    it tries the runner-up so it keeps learning."""
    eff_mix = resolve_mix_style(a, b, phase, mix_style)
    eff_flair = resolve_flair(a, b, phase, flair)
    options = style_options(a, b, phase, eff_mix, eff_flair)
    trained = (load_mix_priors() if priors is None else priors).get(mix_context(a, b, phase), {})
    scored = []
    for i, s in enumerate(options):
        score = 1.0 - 0.15 * i + (learned or {}).get(s, 0.0) + PRIOR_WEIGHT * trained.get(s, 0.0)
        if s in (recent or [])[-2:]:
            score -= 0.6
        scored.append((score, s))
    scored.sort(reverse=True)
    if rng is not None and eff_flair != "smooth" and len(scored) > 1 and rng.random() < explore:
        return scored[rng.randrange(1, min(3, len(scored)))][1]
    return scored[0][1]


# ---------------------------------------------------------------- trained mix craft

PRIOR_WEIGHT = 0.6  # a strong trained preference moves a style about two places up or down the list
_PRIORS_PATH = Path(__file__).with_name("mix_priors.json")
_priors_cache: dict[str, dict[str, float]] | None = None


def crosses_genre(a: Track, b: Track) -> bool:
    """The mix leaves one kind of music for another (amapiano into hip hop)."""
    fa, fb = genres.family(a), genres.family(b)
    return bool(fa and fb and fa != fb)


def mix_context(a: Track, b: Track, phase: str) -> str:
    """The situation a transition is in, as the mix craft trainer sees it."""
    kd = key_distance(a, b)
    gap = abs(bpm_ratio(a["bpm"], b["bpm"]) - 1)
    va, vb = _vocal_mean(a) > 0.35, _vocal_mean(b) > 0.35
    delta = (b.get("energy") or 0.5) - (a.get("energy") or 0.5)
    prof = genres.profile(a)
    return "|".join((
        "match" if kd <= 1 else "near" if kd == 2 else "clash",
        "lock" if gap <= 0.03 else "bridge" if gap <= BRIDGE_LIMIT else "far",
        "dual" if va and vb else "one" if va or vb else "none",
        "up" if delta > 0.12 else "down" if delta < -0.12 else "flat",
        "hip" if _hip(a) or _hip(b) else "cut" if cuts_fit(a, b) else (prof.kind if prof else "club"),
        "cross" if crosses_genre(a, b) else "home",
        phase,
    ))


def load_mix_priors() -> dict[str, dict[str, float]]:
    """Per-context style preferences learned by brain/mixcraft.py self-play (empty if never trained)."""
    global _priors_cache
    if _priors_cache is None:
        try:
            raw = json.loads(_PRIORS_PATH.read_text(encoding="utf-8")).get("priors", {})
        except (OSError, ValueError, AttributeError):
            raw = {}
        _priors_cache = _clean_priors(raw)
    return _priors_cache


def _clean_priors(raw: Any) -> dict[str, dict[str, float]]:
    """Keep only known styles with finite numbers, clamped to +/-0.5: a damaged or edited file can
    nudge the order of allowed moves at most, never crash a transition or override the rules."""
    out: dict[str, dict[str, float]] = {}
    if not isinstance(raw, dict):
        return out
    for ctx, table in raw.items():
        if not isinstance(ctx, str) or not isinstance(table, dict):
            continue
        clean = {}
        for style, v in table.items():
            if style in TRANSITION_BARS and isinstance(v, (int, float)) and v == v and abs(v) != float("inf"):
                clean[style] = max(-0.5, min(0.5, float(v)))
        if clean:
            out[ctx] = clean
    return out


def save_mix_priors(priors: dict[str, dict[str, float]]) -> None:
    global _priors_cache
    priors = _clean_priors(priors)
    tmp = _PRIORS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"version": 1, "priors": priors}, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    tmp.replace(_PRIORS_PATH)  # atomic: a crash mid-save leaves the old table, never half a file
    _priors_cache = priors


@dataclass
class TransitionPlan:
    style: str
    bars: int
    mix_out_s: float
    mix_in_s: float
    rate: float
    out_bar: int
    shifted_for_vocals: bool = False
    notes: list[str] = field(default_factory=list)
    tempo_ramp: dict[str, float] | None = None  # {"out_rate": r, "bars": n}: ramp outgoing before the mix
    loop: dict[str, float] | None = None  # {"start_s", "end_s", "bars"}: loop the outgoing to stretch its outro
    pre: dict[str, Any] | None = None  # routine on the outgoing before the transition (e.g. run it back)
    edit: dict[str, float] | None = None  # skip-the-dull-part jump inside the incoming track once it is live
    mix_params: dict[str, float] | None = None  # evolved continuous audio parameters for Web Audio

    def to_dict(self) -> dict[str, Any]:
        return {
            "style": self.style,
            "bars": self.bars,
            "mix_out_s": round(self.mix_out_s, 4),
            "mix_in_s": round(self.mix_in_s, 4),
            "rate": round(self.rate, 5),
            "out_bar": self.out_bar,
            "shifted_for_vocals": self.shifted_for_vocals,
            "notes": self.notes,
            "tempo_ramp": self.tempo_ramp,
            "loop": self.loop,
            "pre": self.pre,
            "edit": self.edit,
            "mix_params": self.mix_params,
        }


def _downbeats(t: Track) -> list[float]:
    dbs = t.get("downbeats") or []
    if dbs:
        return list(dbs)
    period = t.get("beat_period") or 60.0 / (t.get("bpm") or 120)
    first = t.get("first_downbeat") or 0.0
    n = int(((t.get("duration") or 0) - first) / (4 * period))
    return [first + i * 4 * period for i in range(max(n, 1))]


def _bar_at(downbeats: list[float], s: float) -> int:
    for i, d in enumerate(downbeats):
        if d >= s - 0.01:
            return i
    return max(len(downbeats) - 1, 0)


def vocal_window(t: Track, start_bar: int, bars: int) -> list[float]:
    v = t.get("vocal_bars") or []
    return v[start_bar:start_bar + bars]


def vocal_heavy_at(t: Track, start_bar: int, bars: int) -> bool:
    w = vocal_window(t, start_bar, min(bars, 8))
    return bool(w) and sum(w) / len(w) > VOCAL_CLASH


def shift_for_vocals(t: Track, out_bar: int, bars: int, phrase: int = 8) -> int:
    """Move the mix-out point to the next instrumental phrase, or the nearest earlier one."""
    dbs = _downbeats(t)
    last_ok = len(dbs) - bars
    for b in range(out_bar + phrase - out_bar % phrase, last_ok + 1, phrase):
        if not vocal_heavy_at(t, b, bars):
            return b
    # Nearest earlier phrase start first: from bar 20 that is bar 16, not bar 8.
    back = out_bar - out_bar % phrase if out_bar % phrase else out_bar - phrase
    for b in range(back, 0, -phrase):
        if not vocal_heavy_at(t, b, bars) and b >= len(dbs) // 3:
            return b
    return out_bar


def vocal_entry_bar(t: Track) -> int | None:
    """Start of the phrase where the first vocal lands (snapped to 4 bars), or None. Hip hop and
    R&B DJs cue the first word or the hook and drop it on the one, not the beat intro."""
    v = t.get("vocal_bars") or []
    for i in range(0, min(len(v) - 4, VOCAL_ENTRY_MAX_BAR + 4)):
        if sum(v[i:i + 4]) / 4 > VOCAL_CLASH:
            bar = i - i % 4
            return bar if bar <= VOCAL_ENTRY_MAX_BAR else None
    return None


def peak_section(t: Track, width: int = 16) -> tuple[int, int]:
    """Bars [start, end) of the highest-energy stretch: usually the drop or the big chorus."""
    e = t.get("energy_bars") or []
    if len(e) <= width:
        return 0, len(e)
    sums = [sum(e[i:i + width]) for i in range(len(e) - width + 1)]
    start = max(range(len(sums)), key=sums.__getitem__)
    return start, start + width


def first_drop_bar(t: Track) -> int:
    """First phrase where the track really kicks in (energy near its peak). 0 if unknown."""
    e = t.get("energy_bars") or []
    if len(e) < 16:
        return 0
    top = max(e)
    for i in range(4, len(e) - 4):
        if min(e[i:i + 4]) >= 0.8 * top:  # four solid bars, not one spike
            return i - i % 4
    return 0


def smart_song_sample_window(t: Track, bars: int = 16) -> dict[str, Any]:
    """Find the strongest signature hook/chorus bar window in a track for Smart Song Sample (Auto) mode."""
    dbs = _downbeats(t)
    energies = t.get("energy_bars") or []
    vocals = t.get("vocal_bars") or []
    n = len(dbs)
    if n <= 4:
        out_bar = max(0, n - 1)
        in_s = round(float(dbs[0]), 2) if dbs else 0.0
        out_s = round(float(dbs[out_bar]), 2) if dbs else 0.0
        return {
            "in_bar": 0, "hook_bar": 0, "out_bar": out_bar,
            "in_s": in_s, "hook_s": in_s, "out_s": out_s,
            "dur_s": round(max(0.0, out_s - in_s), 1), "bars": max(4, n),
        }
    win_bars = min(bars, max(4, n - 4))
    skip_edges = n >= win_bars + 6
    start_b = 2 if skip_edges else 0
    end_b = (n - win_bars - 4) if skip_edges else (n - win_bars)
    default_e = float(t.get("energy") or 0.5)
    best_b, best_score = start_b, float("-inf")
    for b in range(start_b, end_b + 1, 4):
        avg_e = sum(float(energies[k]) if k < len(energies) else default_e for k in range(b, b + win_bars)) / win_bars
        avg_v = sum(float(vocals[k]) if k < len(vocals) else 0.0 for k in range(b, b + win_bars)) / win_bars
        score = 0.62 * avg_e + 0.38 * avg_v
        if score > best_score:
            best_b, best_score = b, score
    hook_bar = best_b
    raw_in = max(0, hook_bar - 4)
    in_bar = raw_in - (raw_in % 4)
    out_bar = min(n - 4, hook_bar + win_bars)
    if n > in_bar + 4 and out_bar < in_bar + 4:
        out_bar = in_bar + 4
    in_s = round(float(dbs[in_bar]), 2)
    hook_s = round(float(dbs[hook_bar]), 2)
    out_s = round(float(dbs[out_bar]), 2)
    return {
        "in_bar": in_bar, "hook_bar": hook_bar, "out_bar": out_bar,
        "in_s": in_s, "hook_s": hook_s, "out_s": out_s,
        "dur_s": round(out_s - in_s, 1), "bars": max(4, out_bar - in_bar),
    }


def choose_out_bar(
    a: Track,
    start_s: float | None,
    mix_style: str,
    need: int,
    b: Track | None = None,
    phase: str = "build",
) -> tuple[int, str | None]:
    """Where to leave the outgoing track. Club/quick styles leave after its best part instead of
    waiting for the outro: the first phrase after the peak, inside the play-time window, off the vocals."""
    dbs = _downbeats(a)
    n = len(dbs)
    last_ok = max(n - max(need, 4) - 1, 0)
    default = min(_bar_at(dbs, a.get("outro_start") or dbs[last_ok]), last_ok)
    eff_mix = resolve_mix_style(a, b, phase, mix_style)
    if eff_mix == "sample" and n >= 16:
        win = smart_song_sample_window(a)
        start_bar = _bar_at(dbs, start_s or 0.0)
        if (start_s or 0.0) > win["in_s"] + 8:
            raw_out = min(last_ok, start_bar + 12)
        else:
            raw_out = min(last_ok, max(start_bar + 8, win["out_bar"]))
        out_bar = max(0, min(last_ok, raw_out - (raw_out % 4)))
        return out_bar, f"smart song sample (auto): playing {win['bars']}-bar hook highlight ({win['dur_s']:.0f}s)"
    window = MIX_STYLES.get(eff_mix)
    if not window or n < 24:
        return default, ("auto (radio) mix: playing to outro" if mix_style == "auto" and eff_mix == "radio" else None)
    bar_s = 4 * (a.get("beat_period") or 60.0 / (a.get("bpm") or 120))
    start_bar = _bar_at(dbs, start_s or 0.0)
    lo = start_bar + int(window[0] / bar_s + 0.999)
    hi = min(start_bar + int(window[1] / bar_s), default)
    if lo > hi:
        return default, None
    _ps, peak_end = peak_section(a)
    best, best_score = None, float("-inf")
    ph = genres.pair_phrase(a, b)  # 16-bar phrases in drum & bass, techno, trance
    for bar in range(lo - lo % ph + (ph if lo % ph else 0), hi + 1, ph):
        score = (2.0 if bar >= peak_end else 0.0) + (1.0 if not vocal_heavy_at(a, bar, 8) else 0.0)
        score -= abs(bar - max(peak_end, lo)) / 32
        if score > best_score:
            best, best_score = bar, score
    if best is None:
        return default, None
    played = (dbs[best] - (start_s or 0.0)) / 60
    label = f"auto ({eff_mix})" if mix_style == "auto" else eff_mix
    return best, f"{label} mix: leaving after {played:.1f} min at bar {best} (peak ends bar {peak_end})"


def plan_transition(
    a: Track,
    b: Track,
    style: str,
    shift_vocals: bool | None = None,
    start_s: float | None = None,
    mix_style: str = "radio",
    flair: str = "smooth",
    rng: Any = None,
    phase: str = "build",
    params: dict[str, float] | None = None,
) -> TransitionPlan:
    """Choose beat-aligned mix points. shift_vocals=None means decide from vocal density here.
    start_s is where the outgoing track started playing (for the club/quick play-time window)."""
    eff_mix = resolve_mix_style(a, b, phase, mix_style)
    eff_flair = resolve_flair(a, b, phase, flair)
    dbs_a = _downbeats(a)
    dbs_b = _downbeats(b)
    notes: list[str] = []

    # Tempo: sync straight within +-8%; bridge gaps up to 20% by meeting in the middle.
    ratio = bpm_ratio(a["bpm"], b["bpm"])
    gap = abs(ratio - 1)
    tempo_ramp = None
    if gap > BRIDGE_LIMIT and style in SYNCED:
        notes.append(f"tempo gap {gap:.0%} is too big to blend, cutting instead")
        style = "quick_cut"
    kd = key_distance(a, b)
    if kd > 2 and style == "tease":
        notes.append(f"keys {a.get('camelot')} and {b.get('camelot')} clash: chop instead of a tease")
        style = "chop"
    # Percussive styles (gqom, hip hop, stripped techno) hide a 3-step key gap; melodic ones never do.
    clash_kd = 3 if genres.pair_harmonic(a, b) <= 0.35 else 2
    if kd > clash_kd and style in LOOPABLE:
        # Long overlaps between clashing keys sound out of tune. Within tempo range, blend the drums and
        # swap the melodies one at a time instead; only a tempo gap too wide to sync falls back to a cut.
        delta = (b.get("energy") or 0.5) - (a.get("energy") or 0.5)
        style = "drum_bridge" if gap <= BRIDGE_LIMIT else ("loop_roll" if delta > 0.05 else "quick_cut")
        notes.append(f"keys {a.get('camelot')} and {b.get('camelot')} clash ({kd} steps): {style} instead of a full blend")
    bars = TRANSITION_BARS[style]
    if style == "long_blend":
        g_bars = genres.blend_bars(a, b, bars)
        if g_bars > bars and eff_mix != "radio":
            g_bars = bars  # club, quick and sample sets cap each track's play time: no 2-minute overlaps
        if g_bars != bars:
            notes.append(f"{genres.family(a) or 'track'} -> {genres.family(b) or 'track'}: {g_bars}-bar blend")
            bars = g_bars
    if params and style in LOOPABLE:
        scale = max(0.75, min(1.50, float(params.get("bar_scale", 1.0))))
        if abs(scale - 1.0) >= 0.04:
            scaled = bars * scale
            valid_bars = (4, 8, 16, 32, 64)
            max_headroom = max(4, min(64, len(dbs_a) // 2)) if dbs_a else 64
            candidates_b = [v for v in valid_bars if v <= max_headroom] or [4]
            bars = min(candidates_b, key=lambda v: abs(v - scaled))
    if (gap > SYNC_LIMIT and gap <= BRIDGE_LIMIT) or (style == "smart_transition" and 0.02 < gap <= BRIDGE_LIMIT):
        rate = ratio ** 0.5
        ramp_bars = min(RAMP_BARS, bars)
        tempo_ramp = {"out_rate": round(1 / rate, 5), "bars": ramp_bars}
        meet = a["bpm"] / rate
        notes.append(f"tempo bridge: outgoing ramps {a['bpm']:.0f}->{meet:.1f} BPM over {ramp_bars} bars, "
                     f"incoming starts at {meet:.1f} and eases home")
        notes.append(f"smart auto pitch: bridging {a['bpm']:.0f}->{b['bpm']:.0f} BPM smoothly")
    elif gap <= SYNC_LIMIT:
        rate = ratio
    else:
        rate = 1.0
        if gap > SYNC_LIMIT:
            notes.append("tempo too far apart to sync, incoming plays at native speed")

    # Mix out at the outro phrase. Blends can loop the outro, so they only need 8 real bars left.
    need = 8 if style in LOOPABLE else bars
    out_bar, why = choose_out_bar(a, start_s, mix_style, need, b=b, phase=phase)
    if why:
        notes.append(why)

    shifted = False
    should_shift = vocal_heavy_at(a, out_bar, need) if shift_vocals is None else shift_vocals
    prof_a = genres.profile(a)
    if should_shift and shift_vocals is None and style in CUT_OUT and prof_a and prof_a.kind == "song":
        # A cut never overlaps two vocals: cut on the one where the phrase ends, like a hip hop DJ.
        should_shift = False
        notes.append(f"{prof_a.family}: cutting on the one at the end of the phrase (bar {out_bar})")
    if should_shift and style not in ("word_play", "stem_mashup"):
        new_bar = shift_for_vocals(a, out_bar, need, genres.pair_phrase(a, b))
        if new_bar != out_bar:
            notes.append(f"mix point moved from bar {out_bar} to {new_bar} to avoid vocals")
            out_bar, shifted = new_bar, True

    loop = None
    room = len(dbs_a) - 1 - out_bar
    if style == "long_blend" and bars > TRANSITION_BARS["long_blend"] and room < bars:
        # A 64-bar deep house blend needs a 64-bar outro; don't loop 8 bars for a minute.
        bars = max(TRANSITION_BARS["long_blend"], room - room % 8)
        notes.append(f"outro has {room} bars: blend trimmed to {bars}")
    if room < bars and style in LOOPABLE:
        loop_bars = 8 if room >= 8 else 4
        if room >= loop_bars:
            loop = {"start_s": round(dbs_a[out_bar], 4), "end_s": round(dbs_a[out_bar + loop_bars], 4), "bars": loop_bars}
            notes.append(f"outro only {room} bars: looping bars {out_bar}-{out_bar + loop_bars} to fit a {bars}-bar blend")
        else:
            bars = max(4, room - room % 4)
            notes.append(f"outro only {room} bars, blend shortened to {bars}")

    if style == "loop_out" and not loop and dbs_a:
        loop_bars = 4 if room >= 4 else max(2, room)
        if loop_bars >= 2 and out_bar + loop_bars < len(dbs_a):
            loop = {"start_s": round(dbs_a[out_bar], 4), "end_s": round(dbs_a[out_bar + loop_bars], 4), "bars": loop_bars}
            notes.append(f"loop out: locking {loop_bars}-bar tail loop while incoming drops in")

    # Where the incoming track enters. Always on a downbeat so the grids line up bar for bar.
    in_bar = 0
    if style == "breakdown_bridge":
        drop = first_drop_bar(b) or _bar_at(dbs_b, b.get("intro_end") or 0)
        in_bar = max(drop - 12, 0)
        in_bar -= in_bar % 4
        notes.append(f"breakdown bridge: aligning build into incoming drop at bar {in_bar + 12}")
    elif style == "chop":
        # Trade bars, landing on the new track's drop when the chop ends.
        drop = first_drop_bar(b) or _bar_at(dbs_b, b.get("intro_end") or 0)
        in_bar = max(drop - bars, 0)
        in_bar -= in_bar % 4
        notes.append(f"chop: trading bars, landing on its bar {in_bar + bars}")
    elif style == "double_drop":
        # Double drop aligns the incoming build/drop so bar 4 hits the full drop energy together.
        drop = first_drop_bar(b) or _bar_at(dbs_b, b.get("intro_end") or 0)
        in_bar = max(drop - 4, 0)
        in_bar -= in_bar % 4
        notes.append(f"double drop: locking both drops at incoming bar {in_bar + 4}")
    elif style in DROP_STYLES:
        prof_b = genres.profile(b)
        entry = vocal_entry_bar(b) if prof_b and prof_b.kind == "song" and not prof_b.keep_intro else None
        if prof_b and prof_b.keep_intro:
            in_bar = 0
            notes.append(f"{prof_b.family}: let its intro play from the top")
        elif entry is not None:
            # Song records: the first word (or the hook) lands on the one, not 16 bars of beat.
            in_bar = entry
            notes.append(f"{prof_b.family}: incoming drops on its first vocal at bar {in_bar}")
        else:
            # Drop the new track straight in on its drop, so the energy lands on the one.
            in_bar = first_drop_bar(b) or max(_bar_at(dbs_b, b.get("intro_end") or 0) - 4, 0)
            in_bar -= in_bar % 4
            if in_bar:
                notes.append(f"incoming drops in at its bar {in_bar}")
    else:
        # Blends ride the intro, but skip very long intros.
        intro_bar = _bar_at(dbs_b, b.get("intro_end") or 0)
        if intro_bar > 32:
            in_bar = intro_bar - min(bars, 16)
            in_bar -= in_bar % 8
            notes.append(f"long intro: incoming starts at bar {in_bar}")
    if eff_mix == "sample" and len(dbs_b) >= 16:
        win_b = smart_song_sample_window(b)
        in_bar = min(win_b["in_bar"], max(len(dbs_b) - 1, 0))
        notes.append(f"smart song sample: entering incoming at hook bar {in_bar} ({win_b['in_s']:.1f}s)")
    in_bar = min(in_bar, max(len(dbs_b) - 1, 0))

    pre = run_it_back(a, out_bar, style, eff_flair, rng)
    if pre:
        notes.append(f"run it back: rewind to the hook at bar {pre['bar']} for {pre['bars']} bars first")
    edit = skip_edit(b, in_bar, eff_mix, eff_flair)
    if edit:
        notes.append(f"edit: skip bars {edit['from_bar']}-{edit['to_bar']} of the incoming (the quiet stretch)")

    mix_params = None
    if params:
        mix_params = {
            "bass_swap_ratio": round(max(0.35, min(0.65, float(params.get("bass_swap_ratio", 0.50)))), 4),
            "vocal_carve_db": round(max(-12.0, min(-3.0, float(params.get("vocal_carve_db", -6.0)))), 2),
            "echo_feedback": round(max(0.30, min(0.65, float(params.get("echo_feedback", 0.45)))), 4),
        }

    return TransitionPlan(
        style=style,
        bars=bars,
        mix_out_s=dbs_a[out_bar] if dbs_a else 0.0,
        mix_in_s=dbs_b[in_bar] if dbs_b else 0.0,
        rate=rate,
        out_bar=out_bar,
        shifted_for_vocals=shifted,
        notes=notes,
        tempo_ramp=tempo_ramp,
        loop=loop,
        pre=pre,
        edit=edit,
        mix_params=mix_params,
    )


def run_it_back(a: Track, out_bar: int, style: str, flair: str, rng: Any = None) -> dict[str, Any] | None:
    """Rewind the outgoing to its hook and play it again before leaving. Crowd-pleaser: used on
    energetic tracks, always in TURNT, about a third of the time in CREATIVE, never in SMOOTH."""
    if flair == "smooth" or style not in DROP_STYLES + ("chop",) or (a.get("energy") or 0) < 0.5:
        return None
    if flair == "creative" and (rng is None or rng.random() > 0.35):
        return None
    start, _end = peak_section(a, 8)
    dbs = _downbeats(a)
    if not dbs or start >= out_bar - 8:
        return None
    start -= start % 4
    return {"type": "run_it_back", "bar": start, "jump_to_s": round(dbs[start], 4), "bars": 8}


def skip_edit(b: Track, in_bar: int, mix_style: str, flair: str) -> dict[str, Any] | None:
    """A DJ edit: jump from the end of the first big section over a long quiet stretch (verse,
    breakdown) straight to the next big section. Only in CLUB/QUICK with some flair."""
    e = b.get("energy_bars") or []
    dbs = _downbeats(b)
    if flair == "smooth" or mix_style == "radio" or len(e) < 48 or not dbs:
        return None
    top = max(e)
    high = [x >= 0.75 * top for x in e]
    low = [x < 0.55 * top for x in e]
    i = in_bar + 8
    while i < len(e) and not high[i]:
        i += 1  # into the first big section
    while i < len(e) and high[i]:
        i += 1  # to its end
    start = i + (-i % 8)
    j = start
    while j < len(e) and low[j]:
        j += 1
    end = j - j % 8
    if end - start >= 16 and end < len(dbs) - 16:
        return {"at_s": round(dbs[start], 4), "to_s": round(dbs[end], 4), "from_bar": start, "to_bar": end}
    return None


def next_phase(current: str, tracks_played: int) -> str:
    """Rule fallback for the set arc: warm-up -> build -> peak -> peak -> cool-down -> build..."""
    arc = ["warm-up", "build", "peak", "peak", "cool-down", "build", "peak"]
    return arc[min(tracks_played // 5, len(arc) - 1)] if tracks_played < 35 else arc[(tracks_played // 5) % 3 + 1]


def _card_summary(t: Track) -> dict[str, Any]:
    return {k: v for k, v in t.items() if k not in ("energy_bars", "vocal_bars", "downbeats")}


def pick_three_choices(
    current: Track | None,
    library: list[Track],
    recent_ids: list[int],
    phase: str = "build",
    exclude_ids: list[int] | None = None,
    taste: dict | None = None,
    tuner: str = "balanced",
    play_counts: dict[int, int] | None = None,
    liked_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Return up to 3 distinct curated 'Next Up' option cards: SMOOTH FLOW, ENERGY LIFT, WILD CARD."""
    cands = candidates(current, library, recent_ids, exclude_ids, limit=20, phase=phase)
    if not cands:
        return []
    top_genre = (taste or {}).get("genres", [[None]])[0][0] if (taste or {}).get("genres") else None

    def _score(t: Track) -> float:
        return rule_score(current, t, phase, tuner=tuner, play_counts=play_counts, liked_ids=liked_ids, top_genre=top_genre) + taste_bonus(t, taste)

    used: set[int] = set()
    out: list[dict[str, Any]] = []

    # 1. SMOOTH FLOW: highest rule + taste score
    smooth_pick = max(cands, key=_score)
    used.add(smooth_pick["id"])
    kd_s = key_distance(current, smooth_pick) if current else 0
    smooth_pitch = (
        f"Locked {smooth_pick.get('camelot') or '--'} key, silky flow"
        if current and kd_s <= 1
        else f"Smooth {round(smooth_pick.get('bpm') or 120)} BPM pocket"
    )
    out.append({"tag": "smooth", "label": "SMOOTH FLOW", "accent": "cyan", "pitch": smooth_pitch, "track": _card_summary(smooth_pick)})

    # 2. ENERGY LIFT: highest energy boost among remaining candidates
    rem = [t for t in cands if t["id"] not in used]
    if rem:
        cur_e = float((current or {}).get("energy") or 0.5)
        lift_pick = max(rem, key=lambda t: (float(t.get("energy") or 0.5) - cur_e, _score(t)))
        used.add(lift_pick["id"])
        de = round((float(lift_pick.get("energy") or 0.5) - cur_e) * 100)
        lift_pitch = f"+{de}% energy lift" if de > 0 else "High-energy peak driver"
        out.append({"tag": "lift", "label": "ENERGY LIFT", "accent": "amber", "pitch": lift_pitch, "track": _card_summary(lift_pick)})

    # 3. WILD CARD: prefer different genre family or unplayed discovery track
    rem2 = [t for t in cands if t["id"] not in used]
    if rem2:
        cur_fam = genres.family(current) if current else ""
        wild_pick = max(
            rem2,
            key=lambda t: (
                1.0 if (cur_fam and genres.family(t) and genres.family(t) != cur_fam) else 0.0,
                1.0 if (play_counts or {}).get(t["id"], 0) == 0 else 0.0,
                _score(t),
            ),
        )
        wfam = genres.family(wild_pick) or (wild_pick.get("genre") or "fresh lane")
        wild_pitch = f"Genre flip into {wfam}" if (cur_fam and wfam != cur_fam) else "Fresh crate wildcard"
        out.append({"tag": "wildcard", "label": "WILD CARD", "accent": "hot", "pitch": wild_pitch, "track": _card_summary(wild_pick)})

    return out
