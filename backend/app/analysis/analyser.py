"""Per-track analysis: tempo grid, key, energy, vocal density and safe mix windows.

Electronic music (amapiano, house) is mostly constant tempo, so we fit a straight beat grid
to librosa's beat estimates. A straight grid lines up two decks far better than raw beat times.
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from app.analysis.camelot import PITCH_CLASSES, key_to_camelot
from app.brain.genres import fold_bpm, tempo_prior

SR = 22050
HOP = 512
VOCAL_THRESHOLD = 0.55
PHRASE_BARS = 8

# Krumhansl-Kessler key profiles.
_MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class TrackAnalysis:
    path: str
    title: str
    artist: str
    genre: str
    duration: float
    bpm: float
    beat_period: float
    first_beat: float
    first_downbeat: float
    key_name: str
    camelot: str
    key_confidence: float
    energy: float
    energy_bars: list[float] = field(default_factory=list)
    vocal_bars: list[float] = field(default_factory=list)
    downbeats: list[float] = field(default_factory=list)
    intro_end: float = 0.0
    outro_start: float = 0.0
    loudness_db: float = -14.0
    album: str = ""
    track_number: int | None = None
    disc_number: int | None = None
    year: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- metadata

def _parse_leading_int(raw: str | None) -> int | None:
    if not raw:
        return None
    m = re.match(r"\s*(\d+)", str(raw))
    return int(m.group(1)) if m else None


def _parse_year(raw: str | None) -> int | None:
    if not raw:
        return None
    m = re.search(r"\b(19\d{2}|20\d{2}|2100)\b", str(raw))
    return int(m.group(1)) if m else None


_GENERIC_FOLDERS = {"music", "downloads", "streams", "audius", "desktop", "library", "tracks", "songs", "audio", "my music"}


def read_tags(path: str) -> dict[str, str]:
    title = artist = genre = ""
    try:
        from mutagen import File as MutagenFile

        tags = MutagenFile(path, easy=True)
        if tags is not None and tags.tags is not None:
            title = (tags.get("title") or [""])[0]
            artist = (tags.get("artist") or [""])[0]
            genre = (tags.get("genre") or [""])[0]
    except Exception:
        pass
    # YouTube-style tags: uploader as artist ("shakiraVEVO") and "Artist - Title" in the title.
    uploader = bool(re.search(r"(vevo|official|\s-\stopic)$", artist, re.IGNORECASE))
    if title and " - " in title and (not artist or uploader or _squash(artist) in _squash(title.split(" - ", 1)[0])):
        artist, title = (x.strip() for x in title.split(" - ", 1))
    artist = re.sub(r"\s*(vevo|\s-\stopic)$", "", artist, flags=re.IGNORECASE).strip()
    if not title:
        stem = Path(path).stem
        stem = re.sub(r"^\d+[\s._-]+", "", stem)
        if " - " in stem:
            a, t = stem.split(" - ", 1)
            artist = artist or a.strip()
            title = t.strip()
        else:
            title = stem
    return {"title": clean_tag(title), "artist": clean_tag(artist), "genre": genre.strip().lower()}


def read_album_tags(path: str) -> dict[str, Any]:
    """Extract album, track_number, disc_number, and release year from tags or folder structure."""
    album = ""
    track_number: int | None = None
    disc_number: int | None = None
    year: int | None = None
    try:
        from mutagen import File as MutagenFile

        tags = MutagenFile(path, easy=True)
        if tags is not None and tags.tags is not None:
            album = (tags.get("album") or [""])[0]
            track_number = _parse_leading_int((tags.get("tracknumber") or [None])[0])
            disc_number = _parse_leading_int((tags.get("discnumber") or [None])[0])
            year = _parse_year((tags.get("date") or tags.get("year") or [None])[0])
    except Exception:
        pass
    stem = Path(path).stem
    num_m = re.match(r"^(\d{1,3})[\s._-]+(.+)$", stem)
    if num_m and track_number is None:
        track_number = int(num_m.group(1))
    album_clean = clean_tag(album) if album else ""
    if not album_clean and track_number is not None:
        parent = Path(path).parent.name
        if parent and parent.lower() not in _GENERIC_FOLDERS:
            album_clean = clean_tag(parent)
    return {"album": album_clean, "track_number": track_number, "disc_number": disc_number, "year": year}


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


_WATERMARK = re.compile(
    r"\s*(\|\||\||-|~)?\s*[\[(]?\s*(www\.)?[a-z0-9-]+\.(com|co\.za|net|org|info|biz|xyz)\s*[\])]?\s*$",
    re.IGNORECASE,
)


_VIDEO_TAG = re.compile(
    r"\s*(-\s*)?[\[(]?\s*(official\s+)?(music\s+)?(video|audio|lyric\s+video|lyrics|visualizer|visualiser"
    r"|\d{2,3}\s*kbps)\s*[\])]?\s*$",
    re.IGNORECASE,
)


def clean_tag(value: str) -> str:
    """Strip download-site watermarks like '|| FlexyJam.com' or '(www.site.co.za)'."""
    value = value.replace("_", " ").strip()
    prev = None
    while prev != value:
        prev = value
        value = _WATERMARK.sub("", value).strip()
        value = _VIDEO_TAG.sub("", value).strip()
    return re.sub(r"\s{2,}", " ", value)


# ---------------------------------------------------------------- tempo grid

def fit_grid(beat_times: np.ndarray, tempo_hint: float) -> tuple[float, float]:
    """Fit t = a + n*period to detected beats. Returns (period, first_beat)."""
    if len(beat_times) < 8:
        period = 60.0 / max(tempo_hint, 1.0)
        first = float(beat_times[0]) if len(beat_times) else 0.0
        return period, first % period
    diffs = np.diff(beat_times)
    med = float(np.median(diffs))
    good = diffs[np.abs(diffs - med) < 0.15 * med]
    period = float(np.mean(good)) if len(good) else med
    idx = np.round((beat_times - beat_times[0]) / period)
    b, a = np.polyfit(idx, beat_times, 1)
    period = float(b)
    # Many dance tracks sit on an integer BPM; snap when very close.
    bpm = 60.0 / period
    if abs(bpm - round(bpm)) < 0.15:
        period = 60.0 / round(bpm)
    # Re-estimate phase with the final period (circular mean of residuals).
    phases = (beat_times % period) / period * 2 * np.pi
    phase = float(np.angle(np.mean(np.exp(1j * phases))))
    first = (phase / (2 * np.pi)) * period % period
    return period, first


FINE_HOP = 128  # ~5.8 ms at 22.05 kHz


KICK_REACH = 0.21  # of a beat: a sixteenth is 0.25, and a log drum there must not pull the grid over
KICK_SURE = 1.25  # how much louder the kick must be to move the grid further than the tracker's own error


def kick_envelope(y: np.ndarray, sr: int) -> np.ndarray:
    import librosa

    return librosa.onset.onset_strength(y=y, sr=sr, hop_length=FINE_HOP, n_fft=2048, n_mels=24, fmax=180)


def lock_to_kick(env: np.ndarray, sr: int, period: float, first_beat: float, duration: float) -> tuple[float, float, float]:
    """(period, first beat, kick strength) of the grid that sits best on the kick attacks.

    Tempo (+-0.15 BPM) and phase are searched together, turning around the MIDDLE of the song: a tempo that
    is 0.04 BPM out slides 130 ms over a six minute song, and seen from the first beat that looks like a
    phase error too big to be true. A move past +-40 ms needs clearly louder kicks as proof."""
    n = int((duration - 0.05 - first_beat) / period)
    if n < 16 or not len(env) or not np.any(env):
        return period, first_beat, 0.0
    env = env / (np.max(env) + 1e-9)
    mid = n // 2
    centre = first_beat + mid * period
    steps = np.arange(-mid, n - mid)
    offsets = np.arange(-KICK_REACH * period, KICK_REACH * period, 0.002)
    near = np.abs(offsets) <= 0.040
    bpm0 = 60.0 / period
    whole = round(bpm0)
    tempos = bpm0 + np.arange(-0.15, 0.1501, 0.005)
    if abs(whole - bpm0) <= 0.15:
        tempos = np.append(tempos, whole)
    rows = []
    for bpm in tempos:
        frames = np.round((centre + steps[None, :] * 60.0 / bpm + offsets[:, None]) * sr / FINE_HOP).astype(int)
        score = env[np.clip(frames, 0, len(env) - 1)].mean(axis=1)
        a, b = int(np.argmax(np.where(near, score, -1))), int(np.argmax(score))
        rows.append((float(bpm), float(score[a]), a, float(score[b]), b))
    close, far = max(rows, key=lambda r: r[1]), max(rows, key=lambda r: r[3])
    # A peak at the very edge belongs to something further out: a sixteenth, not this beat.
    use_far = far[3] > KICK_SURE * close[1] and 0 < far[4] < len(offsets) - 1
    bpm, best, at = (far[0], far[3], far[4]) if use_far else close[:3]
    # Dance music usually sits on an integer BPM: prefer it when it scores within 1% of the best.
    if tempos[-1] == whole:
        r = rows[-1]
        score, i = (r[3], r[4]) if use_far else (r[1], r[2])
        if score >= best * 0.99:
            bpm, best, at = r[0], score, i
    p = 60.0 / bpm
    return p, (centre + float(offsets[at])) % p, best


def refine_grid(y: np.ndarray, sr: int, period: float, first_beat: float, duration: float) -> tuple[float, float]:
    """Sub-frame grid refinement on the kick attacks. Beat trackers quantise to ~23 ms frames; a blend needs < 5 ms."""
    p, first, _strength = lock_to_kick(kick_envelope(y, sr), sr, period, first_beat, duration)
    return p, first


def fold_period(period: float, genre: str | None = None) -> float:
    """Fold the beat period into the right tempo octave. With a genre tag the genre's native range
    wins (drum & bass stays at 174, trap-style hip hop folds to 70-ish); otherwise 85-175 BPM."""
    return 60.0 / fold_bpm(60.0 / period, genre)


def pick_downbeat_phase(grid: np.ndarray, low_onset: np.ndarray, chroma_nov: np.ndarray, sr: int) -> int:
    """Choose which of every 4 beats starts a bar: kicks/bass hits plus harmonic changes."""
    frames = librosa_time_to_frames(grid, sr)
    frames = frames[frames < len(low_onset)]
    if len(frames) < 8:
        return 0
    lo = np.array([low_onset[max(0, f - 2): f + 3].max() for f in frames]) / (np.max(low_onset) + 1e-9)
    ch = chroma_nov[np.minimum(frames, len(chroma_nov) - 1)] / (np.max(chroma_nov) + 1e-9)
    strength = 0.5 * lo + 0.5 * ch
    scores = [float(np.mean(strength[p::4])) for p in range(4)]
    return int(np.argmax(scores))


def grid_strength(onset: np.ndarray, grid: np.ndarray, sr: int, window: int = 2) -> float:
    """Mean onset peak within +-window frames of each grid time."""
    frames = librosa_time_to_frames(grid, sr)
    frames = frames[frames < len(onset)]
    if not len(frames):
        return 0.0
    peaks = [onset[max(0, f - window): f + window + 1].max() for f in frames]
    return float(np.mean(peaks))


def librosa_time_to_frames(times: np.ndarray, sr: int) -> np.ndarray:
    return np.round(np.asarray(times) * sr / HOP).astype(int)


# ---------------------------------------------------------------- key

def estimate_key(chroma: np.ndarray) -> tuple[str, str, float]:
    """Return (tonic, mode, confidence) using Krumhansl profile correlation."""
    profile = chroma.mean(axis=1)
    if not np.any(profile):
        return "C", "major", 0.0
    scores = []
    for i in range(12):
        scores.append((np.corrcoef(np.roll(_MAJOR_PROFILE, i), profile)[0, 1], PITCH_CLASSES[i], "major"))
        scores.append((np.corrcoef(np.roll(_MINOR_PROFILE, i), profile)[0, 1], PITCH_CLASSES[i], "minor"))
    scores.sort(key=lambda s: s[0], reverse=True)
    best, second = scores[0], scores[1]
    confidence = float(np.clip((best[0] - second[0]) * 5 + 0.5 * max(best[0], 0), 0, 1))
    return best[1], best[2], confidence


# ---------------------------------------------------------------- bars

def per_bar(values: np.ndarray, downbeats: np.ndarray, duration: float, sr: int) -> np.ndarray:
    bounds = np.append(downbeats, duration)
    frames = librosa_time_to_frames(bounds, sr)
    out = []
    for s, e in zip(frames[:-1], frames[1:]):
        seg = values[s:max(e, s + 1)]
        out.append(float(np.mean(seg)) if len(seg) else 0.0)
    return np.array(out)


def infer_genre(
    bpm: float,
    energy: float,
    perc_ratio: float,
    vocal_mean: float,
    low_ratio: float,
    title: str = "",
    artist: str = "",
) -> str:
    """Infer SA & international club genre when file/stream tags are missing or generic ('youtube', 'tiktok')."""
    blob = f"{title} {artist}".lower()
    from app.brain.genres import genre_in_text  # local import: brain modules import analysis helpers
    named = genre_in_text(blob, title=True)
    if named:
        return named  # any genre spelled out in the title or artist, not only South African ones
    for kw, g in (
        ("amapiano", "amapiano"),
        ("sgija", "amapiano"),
        ("bacardi", "amapiano"),
        ("3 step", "3-step"),
        ("3-step", "3-step"),
        ("gqom", "gqom"),
        ("afro tech", "afro house"),
        ("afro house", "afro house"),
        ("afrobeats", "afrobeats"),
        ("deep house", "deep house"),
        ("hip hop", "hip hop"),
        ("drill", "hip hop"),
        ("r&b", "r&b"),
        ("kabza", "amapiano"),
        ("maphorisa", "amapiano"),
        ("kelvin momo", "amapiano"),
        ("uncle waffles", "amapiano"),
        ("tyler icu", "amapiano"),
        ("mellow & sleazy", "amapiano"),
        ("focalistic", "amapiano"),
        ("de mthuda", "amapiano"),
        ("black coffee", "afro house"),
        ("shimza", "afro house"),
        ("culoe", "afro house"),
        ("oscar mbo", "deep house"),
        ("dlala thukzin", "3-step"),
    ):
        if kw in blob:
            return g

    # Acoustic fingerprint classification by tempo, sub-bass ratio, percussive drive, and vocal density
    if 109.0 <= bpm <= 116.5:
        if low_ratio >= 0.34 and perc_ratio >= 0.28:
            return "amapiano"  # the log drum: heavy sub AND percussive, not just one of them
        return "deep house" if vocal_mean < 0.45 else "afrobeats"
    if 116.5 < bpm <= 122.5:
        return "3-step" if perc_ratio >= 0.38 else "afro house" if low_ratio >= 0.32 else "deep house"
    if 122.5 < bpm <= 129.0:
        return "gqom" if (perc_ratio >= 0.42 and energy >= 0.68) else "house"
    if 129.0 < bpm <= 138.0:
        return "tech house"
    if 86.0 <= bpm < 109.0:
        return "afrobeats" if (98.0 <= bpm <= 108.5 and perc_ratio >= 0.3) else "hip hop" if vocal_mean >= 0.42 else "r&b"
    if bpm >= 160.0 and perc_ratio >= 0.3 and vocal_mean < 0.42:
        return "drum & bass"
    if bpm > 138.0:
        return "hip hop" if vocal_mean >= 0.4 else "electronic"
    return "dance"


def mix_windows(vocal: np.ndarray, downbeats: np.ndarray, duration: float) -> tuple[float, float]:
    """intro_end: last phrase boundary before vocals arrive. outro_start: first phrase after they stop."""
    n = len(vocal)
    if n == 0:
        return min(30.0, duration / 3), max(duration - 30.0, duration * 2 / 3)
    loud = vocal > VOCAL_THRESHOLD
    sustained = loud & np.append(loud[1:], False)

    first_vocal = int(np.argmax(sustained)) if sustained.any() else None
    if first_vocal is None:
        intro_bar = 32
    else:
        intro_bar = (first_vocal // PHRASE_BARS) * PHRASE_BARS
    intro_bar = int(np.clip(intro_bar, PHRASE_BARS, 64))
    intro_bar = min(intro_bar, max(n // 2, 1))

    last_vocal = int(n - 1 - np.argmax(sustained[::-1])) if sustained.any() else None
    if last_vocal is None:
        outro_bar = n - 32
    else:
        outro_bar = -(-(last_vocal + 2) // PHRASE_BARS) * PHRASE_BARS
    outro_bar = int(np.clip(outro_bar, max(n // 2, intro_bar + 1), max(n - PHRASE_BARS, intro_bar + 1)))
    outro_bar = min(outro_bar, n - 1)

    return float(downbeats[intro_bar]), float(downbeats[outro_bar])


# ---------------------------------------------------------------- main

def split_hits(mag: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Magnitudes of the harmonic and percussive parts. The same numbers as librosa.decompose.hpss, but its
    two median filters (half of all analysis time) are cut into strips and run on all cores."""
    from concurrent.futures import ThreadPoolExecutor

    from scipy.ndimage import median_filter

    n = max(1, min(4, (os.cpu_count() or 2) // 2))
    harm, perc = np.empty_like(mag), np.empty_like(mag)

    def across_time(rows: slice) -> None:
        harm[rows] = median_filter(mag[rows], size=(1, 31), mode="reflect")

    def across_pitch(cols: slice) -> None:
        perc[:, cols] = median_filter(mag[:, cols], size=(31, 1), mode="reflect")

    def strips(length: int) -> list[slice]:
        edges = np.linspace(0, length, n + 1).astype(int)
        return [slice(a, b) for a, b in zip(edges[:-1], edges[1:]) if b > a]

    with ThreadPoolExecutor(n) as pool:
        list(pool.map(across_time, strips(mag.shape[0])))
        list(pool.map(across_pitch, strips(mag.shape[1])))
    # Wiener mask: the two shares add up to 1, so the second is what the first leaves over.
    harm *= harm
    perc *= perc
    perc += harm
    share = np.divide(harm, perc, out=np.full_like(mag, 0.5), where=perc > np.finfo(mag.dtype).tiny)
    mag_h = mag * share
    return mag_h, mag - mag_h


_warm = False


def warm() -> None:
    """Load and compile the audio tools once, while the app opens, so the first song does not wait for it."""
    global _warm
    if _warm:
        return
    _warm = True
    import librosa

    y = np.random.default_rng(1).normal(0, 0.1, SR * 4).astype(np.float32)
    mag = np.abs(librosa.stft(y, hop_length=HOP))
    split_hits(mag)
    onset = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP)
    librosa.beat.beat_track(onset_envelope=onset, sr=SR, hop_length=HOP, start_bpm=113, units="time")
    librosa.feature.chroma_stft(S=mag ** 2, sr=SR, hop_length=HOP)


def analyse_file(path: str | os.PathLike) -> TrackAnalysis:
    import librosa

    from app.analysis.audio_io import load_mono

    path = str(path)
    y, sr = load_mono(path, SR), SR
    duration = float(len(y) / sr)
    if duration < 20:
        raise ValueError("track shorter than 20s")

    stft = librosa.stft(y, hop_length=HOP)
    mag_h, mag_p = split_hits(np.abs(stft))
    freqs = librosa.fft_frequencies(sr=sr)

    # Tempo and beat grid from mel onsets of the full mix.
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    tags = read_tags(path)
    alb_tags = read_album_tags(path)
    # The genre tag sets the tracker's tempo prior: drum & bass starts its search near 172, not 118.
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=HOP,
                                           start_bpm=tempo_prior(tags["genre"]), units="time")
    tempo = float(np.atleast_1d(tempo)[0]) if np.size(tempo) else 120.0
    period, first_beat = fit_grid(np.asarray(beats, dtype=float), tempo)
    period = fold_period(period, tags["genre"])
    first_beat = first_beat % period

    # Beat trackers often lock to offbeat hats/bass. Kicks carry the most sub energy on the beat.
    low_band = freqs < 150
    # Percussive part only: kicks are transients, log-drum and sub-bass notes are tonal (harmonic).
    low_onset = np.maximum(0, np.diff(np.log1p(mag_p[low_band]).sum(axis=0), prepend=0))
    # Snares and claps sit on the beat too (the backbeat), while hats and offbeat bass sit between beats.
    # Their body (150-1500 Hz) breaks the tie when the kick pattern is syncopated (afrobeats, drum & bass).
    mid_band = (freqs >= 150) & (freqs < 1500)
    mid_onset = np.maximum(0, np.diff(np.log1p(mag_p[mid_band]).sum(axis=0), prepend=0))
    beat_onset = low_onset / (low_onset.max() + 1e-9) + 0.6 * mid_onset / (mid_onset.max() + 1e-9)
    on_beat = grid_strength(beat_onset, np.arange(first_beat, duration, period), sr)
    off_beat = grid_strength(beat_onset, np.arange(first_beat + period / 2, duration, period), sr)
    if off_beat > on_beat * 1.1:
        first_beat = (first_beat + period / 2) % period
    period, first_beat = refine_grid(y, sr, period, first_beat, duration)
    grid = np.arange(first_beat, duration, period)
    chroma = librosa.feature.chroma_stft(S=mag_h ** 2, sr=sr, hop_length=HOP)
    chroma_nov = np.append(0, np.linalg.norm(np.diff(chroma, axis=1), axis=0))
    phase = pick_downbeat_phase(grid, low_onset, chroma_nov, sr)
    first_downbeat = float(grid[phase]) if len(grid) > phase else float(first_beat)
    downbeats = np.arange(first_downbeat, duration - 4 * period * 0.5, 4 * period)

    # Key.
    tonic, mode, key_conf = estimate_key(chroma)
    camelot = key_to_camelot(tonic, mode)
    key_name = f"{tonic}{'m' if mode == 'minor' else ''}"

    # Energy.
    rms = librosa.feature.rms(S=np.abs(stft), hop_length=HOP)[0]
    rms_db = librosa.amplitude_to_db(rms + 1e-9, ref=1.0)
    bar_db = per_bar(rms_db, downbeats, duration, sr)
    lo, hi = np.percentile(bar_db, 5), np.max(bar_db)
    energy_bars = np.clip((bar_db - lo) / max(hi - lo, 1e-6), 0, 1)
    loudness_db = float(np.percentile(rms_db, 75)) if len(rms_db) else -14.0
    loud = float(np.clip((loudness_db + 30) / 24, 0, 1))
    perc_ratio = float(np.sum(mag_p) / (np.sum(mag_p) + np.sum(mag_h) + 1e-9))
    perc_score = float(np.clip((perc_ratio - 0.2) / 0.4, 0, 1))
    bpm = 60.0 / period
    # Energy scores the felt tempo (85-175), so folding trap to 73 BPM doesn't make it sound calm.
    tempo_score = float(np.clip((fold_bpm(bpm) - 90) / 50, 0, 1))
    energy = float(np.clip(0.55 * loud + 0.3 * perc_score + 0.15 * tempo_score, 0, 1))

    # Vocal density proxy: harmonic spectral flux in 300Hz-3kHz, relative to the track.
    band = (freqs >= 300) & (freqs <= 3000)
    band_mag = np.log1p(mag_h[band])
    flux = np.maximum(0, np.diff(band_mag, axis=1, prepend=band_mag[:, :1])).sum(axis=0)
    bar_flux = per_bar(flux, downbeats, duration, sr)
    ref = np.percentile(bar_flux, 95) if len(bar_flux) else 1.0
    vocal_bars = np.clip(bar_flux / max(ref, 1e-9), 0, 1)

    intro_end, outro_start = mix_windows(vocal_bars, downbeats, duration)

    return TrackAnalysis(
        path=path,
        title=tags["title"],
        artist=tags["artist"],
        genre=tags["genre"] or infer_genre(
            bpm=bpm,
            energy=energy,
            perc_ratio=perc_ratio,
            vocal_mean=float(np.mean(vocal_bars)) if len(vocal_bars) else 0.0,
            low_ratio=float(np.sum(mag_p[low_band]) / (np.sum(mag_p) + 1e-9)),
            title=tags["title"],
            artist=tags["artist"],
        ),
        duration=round(duration, 3),
        bpm=round(bpm, 2),
        beat_period=period,
        first_beat=round(first_beat, 4),
        first_downbeat=round(first_downbeat, 4),
        key_name=key_name,
        camelot=camelot,
        key_confidence=round(key_conf, 3),
        energy=round(energy, 3),
        energy_bars=[round(float(v), 3) for v in energy_bars],
        vocal_bars=[round(float(v), 3) for v in vocal_bars],
        downbeats=[round(float(v), 4) for v in downbeats],
        intro_end=round(intro_end, 3),
        outro_start=round(outro_start, 3),
        loudness_db=round(loudness_db, 2),
        album=alb_tags["album"],
        track_number=alb_tags["track_number"],
        disc_number=alb_tags["disc_number"],
        year=alb_tags["year"],
    )
