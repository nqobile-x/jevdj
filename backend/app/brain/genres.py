"""Genre craft: how the world's best DJs mix each style, as data the brain can use.

Every genre family carries the habits that working DJs share for it (sources: Pioneer DJ,
Digital DJ Tips, DJ TechTools and genre guides, summarised in docs/GENRE_PLAYBOOK.md):

- kind: "club" tracks are built to be mixed (long drum-led intros and outros, long blends),
  "melodic" tracks live on the breakdown (long blends, key matters most), "bass" tracks are
  arranged around the drop (short, punchy, 16-bar phrases, double drops), "song" tracks are
  vocal-led records with little or no DJ intro (short blends, cuts, echo outs).
- tempo: the native BPM range, so half/double-time detection folds to the right octave.
- phrase: bars per phrase. Changes land on phrase boundaries.
- blend_bars: a typical long blend for the style.
- harmonic: 0..1, how loud a key clash is in this style (trance 0.95, gqom 0.3).
- signature: the moves DJs reach for first in this style, best first.
- bass: the low-end element that gets swapped (only one bassline at a time).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

Track = dict[str, Any]


@dataclass(frozen=True)
class GenreProfile:
    family: str
    kind: str
    tempo: tuple[float, float]
    phrase: int
    blend_bars: int
    harmonic: float
    signature: tuple[str, ...]
    bass: str
    tip: str


PROFILES: dict[str, GenreProfile] = {p.family: p for p in (
    GenreProfile("amapiano", "club", (104, 118), 8, 32, 0.7,
                 ("log_drum_swap", "long_blend", "smart_transition", "smart_fade"), "log drum",
                 "swap the log drums like basslines, one at a time, over 16-32 bars; never stack two vocal leads"),
    GenreProfile("3-step", "club", (114, 126), 8, 16, 0.5,
                 ("log_drum_swap", "long_blend", "chop", "loop_roll"), "log drum",
                 "percussion-led: shorter 16-bar blends, swap the bass on the phrase, chops land well"),
    GenreProfile("afro house", "club", (117, 127), 8, 32, 0.7,
                 ("long_blend", "log_drum_swap", "filter_fade", "smart_fade"), "sub",
                 "hypnotic 32-bar blends, percussion layers sit well together, bass swap on the phrase"),
    GenreProfile("deep house", "club", (114, 126), 8, 64, 0.8,
                 ("long_blend", "smart_fade", "filter_fade", "wash_out"), "sub",
                 "patient 32-64 bar blends with a gradual bass swap; pads and vocals make key clashes obvious"),
    GenreProfile("house", "club", (118, 130), 8, 32, 0.65,
                 ("long_blend", "filter_fade", "smart_transition", "loop_roll"), "bassline",
                 "16-32 bar blends, bass swap on the phrase, keep one bassline at a time"),
    GenreProfile("tech house", "club", (122, 130), 8, 16, 0.45,
                 ("long_blend", "loop_roll", "quick_cut", "filter_fade"), "bassline",
                 "the groove is sacred: tight 16-bar blends, quick cuts on the phrase, short vocal loops"),
    GenreProfile("techno", "club", (125, 150), 16, 64, 0.35,
                 ("long_blend", "filter_fade", "wash_out", "loop_roll"), "kick",
                 "long hypnotic layered blends on 16-bar phrases, filters and FX for flair; texture over key"),
    GenreProfile("gqom", "club", (118, 132), 8, 16, 0.3,
                 ("quick_cut", "chop", "loop_roll", "double_drop"), "kick",
                 "raw and broken: hard cuts and chops on the phrase, double up the drops at peak time"),
    GenreProfile("kwaito", "club", (95, 118), 8, 16, 0.5,
                 ("long_blend", "chop", "echo_out", "quick_cut"), "bassline",
                 "slowed-down house swing: 16-bar blends or a chop on the hook"),
    GenreProfile("melodic", "melodic", (120, 145), 16, 64, 0.95,
                 ("long_blend", "filter_fade", "smart_fade", "wash_out"), "sub",
                 "mix on the breakdown so the incoming drop lands as one moment; never cut a breakdown short; key is essential"),
    GenreProfile("drum & bass", "bass", (160, 185), 16, 16, 0.5,
                 ("double_drop", "quick_cut", "long_blend", "echo_out"), "reese",
                 "16-bar phrases, line the drops up for a double drop, one bassline at a time, rewind when the crowd earns it"),
    GenreProfile("dubstep", "bass", (135, 152), 16, 8, 0.5,
                 ("quick_cut", "double_drop", "echo_out", "rewind"), "sub",
                 "half-time feel: build tension and land the next drop hard, short decisive mixes"),
    GenreProfile("big room", "bass", (124, 134), 16, 16, 0.7,
                 ("double_drop", "loop_roll", "quick_cut", "tease"), "kick",
                 "drop to drop: time the incoming drop to the outgoing build, FX risers, double drops"),
    GenreProfile("hip hop", "song", (60, 115), 8, 8, 0.25,
                 ("quick_cut", "echo_out", "chop", "word_play", "brake"), "808",
                 "song-based: short mixes, cut or echo out on the phrase, play the recognisable part, key barely matters on a cut"),
    GenreProfile("r&b", "song", (58, 112), 8, 8, 0.6,
                 ("echo_out", "smart_fade", "word_play", "filter_fade"), "808",
                 "smooth vocal records: echo out the last line, short blends over the instrumental bits"),
    GenreProfile("afrobeats", "song", (90, 118), 8, 16, 0.5,
                 ("smart_transition", "echo_out", "chop", "quick_cut"), "bassline",
                 "vocal-led party records: 8-16 bar blends over the drum intro, echo out the hook, don't layer two singers"),
    GenreProfile("dancehall", "song", (85, 115), 8, 8, 0.4,
                 ("quick_cut", "rewind", "echo_out", "chop"), "bassline",
                 "sound-system culture: quick cuts, reloads and rewinds on the hook"),
    GenreProfile("pop", "song", (88, 132), 8, 8, 0.7,
                 ("echo_out", "quick_cut", "smart_fade", "word_play"), "bassline",
                 "radio records with short intros: echo out or cut on the chorus, keep overlaps short"),
)}

# Aliases matched as whole words against the genre tag, longest first, so "melodic techno"
# wins over "techno" and "afro house" over "house".
_ALIASES: dict[str, tuple[str, ...]] = {
    "amapiano": ("amapiano", "ama piano", "private school piano", "sgija", "yanos"),
    "3-step": ("3-step", "3 step", "three step", "3step"),
    "afro house": ("afro house", "afrohouse", "afro-house", "afro tech", "afro-tech", "afrotech"),
    "deep house": ("deep house", "deep-house", "soulful house"),
    "tech house": ("tech house", "tech-house", "minimal"),
    "techno": ("techno", "hard techno", "industrial techno", "peak time techno"),
    "gqom": ("gqom", "bacardi", "sgubhu"),
    "kwaito": ("kwaito",),
    "melodic": ("trance", "progressive house", "progressive trance", "melodic techno", "melodic house", "psytrance",
                "uplifting"),
    "drum & bass": ("drum & bass", "drum and bass", "drum n bass", "drum'n'bass", "drumnbass", "dnb", "d&b",
                    "jungle", "liquid funk", "neurofunk"),
    "dubstep": ("dubstep", "riddim", "bass music", "brostep"),
    "big room": ("big room", "edm", "electro house"),
    "hip hop": ("hip hop", "hip-hop", "hiphop", "rap", "drill", "trap", "boom bap", "grime", "motswako"),
    "r&b": ("r&b", "rnb", "r'n'b", "r and b", "rhythm and blues", "neo soul", "neo-soul"),
    "afrobeats": ("afrobeats", "afrobeat", "afropop", "afro pop", "afro-pop", "afro fusion", "afro-fusion", "afroswing",
                  "alte"),
    "dancehall": ("dancehall", "reggaeton", "reggae", "soca", "dembow"),
    "pop": ("pop", "dance pop", "dance-pop", "electropop"),
    "house": ("house", "uk garage", "garage house", "disco", "nu disco", "nu-disco", "funky house", "jackin"),
}
_PATTERNS: list[tuple[re.Pattern[str], str]] = sorted(
    ((re.compile(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"), fam)
     for fam, aliases in _ALIASES.items() for alias in aliases),
    key=lambda p: -len(p[0].pattern),
)

DEFAULT_TEMPO = (85.0, 175.0)
FOLD_SLACK = 0.10  # a tagged track up to 10% outside its genre range keeps its detected tempo


def profile_for_genre(genre: str | None) -> GenreProfile | None:
    """Profile for a free-text genre tag ("Afro House", "Drum & Bass", "hip-hop/rap"), or None."""
    g = (genre or "").strip().lower()
    if not g:
        return None
    for pat, fam in _PATTERNS:
        if pat.search(g):
            return PROFILES[fam]
    return None


def genre_in_text(text: str) -> str | None:
    """First genre family named anywhere in free text ("give me more amapiano" -> amapiano)."""
    g = (text or "").lower()
    for pat, fam in _PATTERNS:
        if pat.search(g):
            return fam
    return None


def profile(t: Track | None) -> GenreProfile | None:
    """Profile from the track's genre tag. Titles are not used: 'Deep Purple' is not deep house."""
    if not t:
        return None
    return profile_for_genre(t.get("genre"))


def family(t: Track | None) -> str:
    p = profile(t)
    return p.family if p else ""


def fold_bpm(bpm: float, genre: str | None = None) -> float:
    """Fold a detected tempo into the genre's native octave (176 stays 176 for drum & bass,
    146 becomes 73 for trap-style hip hop). Unknown genres fold into 85-175."""
    if bpm <= 0:
        return bpm
    p = profile_for_genre(genre)
    lo, hi = p.tempo if p else DEFAULT_TEMPO
    if p and lo * (1 - FOLD_SLACK) <= bpm <= hi * (1 + FOLD_SLACK):
        # Close to the genre's range already: an uptempo 120 BPM hip hop cut is not a 60 BPM one.
        return bpm
    best, best_d = bpm, float("inf")
    for mult in (0.25, 0.5, 1.0, 2.0, 4.0):
        x = bpm * mult
        d = 0.0 if lo <= x <= hi else min(abs(x - lo), abs(x - hi))
        if d < best_d - 1e-9:
            best, best_d = x, d
    return best


def tempo_prior(genre: str | None) -> float:
    """Where a beat tracker should start looking: the middle of the genre's range, else 118 BPM."""
    p = profile_for_genre(genre)
    if not p:
        return 118.0
    lo, hi = p.tempo
    return round((lo * hi) ** 0.5, 1)


def pair_harmonic(a: Track | None, b: Track | None) -> float:
    """How much a key clash would be heard between these two (the more melodic one decides)."""
    vals = [p.harmonic for p in (profile(a), profile(b)) if p]
    return max(vals) if vals else 0.6


def pair_phrase(a: Track | None, b: Track | None) -> int:
    vals = [p.phrase for p in (profile(a), profile(b)) if p]
    return max(vals) if vals else 8


def blend_bars(a: Track, b: Track, default: int = 32) -> int:
    """Long-blend length for the pair: the shorter habit wins, so a song never gets 64 bars."""
    pa, pb = profile(a), profile(b)
    vals = [p.blend_bars for p in (pa, pb) if p]
    if not vals:
        return default
    bars = min(vals)
    if pa and pb and pa.family != pb.family:
        bars = min(bars, 16)  # crossing genres: get there, don't linger
    return int(max(8, min(64, bars)))


def is_switch(a: Track, b: Track) -> bool:
    """A real genre switch (different kind of music, e.g. house into hip hop)."""
    pa, pb = profile(a), profile(b)
    return bool(pa and pb and pa.kind != pb.kind)


def playbook(a: Track, b: Track) -> str:
    """One line of genre craft for the AI brain: what a great DJ would do with this pair."""
    pa, pb = profile(a), profile(b)
    if not pa and not pb:
        return "genres unknown: phrase-match on 8 bars, one bassline at a time"
    if pa and pb and pa.family == pb.family:
        return (f"{pa.family} into {pb.family}: {pa.tip}. Phrases of {pa.phrase} bars, "
                f"blends around {pa.blend_bars} bars, go-to moves: {', '.join(pa.signature[:3])}")
    parts = []
    for side, p in (("outgoing", pa), ("incoming", pb)):
        if p:
            parts.append(f"{side} {p.family} ({p.kind}): {p.tip}")
    if pa and pb and pa.kind != pb.kind:
        parts.append("genre switch: hide the change with an echo out, a reverb wash or a cut on the phrase, "
                     "or move through a beatless section; don't run two different grooves side by side for long")
    return ". ".join(parts)
