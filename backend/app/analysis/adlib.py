"""Finds a song's own ad-libs: short things the voice says on their own, with air before and after.

Cutting a beat out of the middle of a line gives half a word with the drums still on it. So the voice is
lifted out first (a real acapella when one is known), then only complete phrases are kept, and each one
remembers where it sat against the beat so it lands with the singer's own timing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from app.analysis import mashup, stems

SR = stems.SR
HOP = 512
WINDOW_BARS = 8
WINDOWS = 3
KEEP = 6
SHORT, LONG = 0.28, 2.4
AIR = 0.11  # seconds of quiet that end a phrase


def windows(t: dict[str, Any]) -> list[int]:
    """First bars of the stretches worth listening to: sung, spread out, away from the edges."""
    v, e = t.get("vocal_bars") or [], t.get("energy_bars") or []
    last = len(v) - WINDOW_BARS - 4
    scored = sorted(((mashup._avg(v, b, b + WINDOW_BARS) - 0.15 * mashup._avg(e, b, b + WINDOW_BARS), b)
                     for b in range(4, last + 1, 4)), reverse=True)
    out: list[int] = []
    for score, b in scored:
        if score > 0.12 and all(abs(b - x) >= WINDOW_BARS for x in out):
            out.append(b)
        if len(out) == WINDOWS:
            break
    return out


def phrases(voice: np.ndarray, rest: np.ndarray) -> list[dict[str, float]]:
    """Complete short phrases in a stretch of voice: {from, to, score} in seconds, best first."""
    n = voice.shape[1] // HOP
    if n < 20:
        return []

    def rms(y: np.ndarray) -> np.ndarray:
        return np.sqrt((y[:, :n * HOP].reshape(2, n, HOP) ** 2).mean(axis=(0, 2))) + 1e-7

    loud, under = rms(voice), rms(rest)
    smooth = np.convolve(loud, np.ones(3) / 3, "same")
    peak = float(np.percentile(smooth, 97))
    floor = float(np.percentile(smooth, 12))
    if peak < 0.012:
        return []
    on = smooth > max(peak * 0.16, floor * 2.0)
    air = int(AIR * SR / HOP)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
    spans: list[list[int]] = []
    for a, b in edges.reshape(-1, 2):
        if spans and a - spans[-1][1] < air:
            spans[-1][1] = int(b)
        else:
            spans.append([int(a), int(b)])
    out = []
    for i, (a, b) in enumerate(spans):
        long = (b - a) * HOP / SR
        if not SHORT <= long <= LONG or a < 3 or b > n - 3:  # cut off by the window: not whole
            continue
        level = float(np.sqrt((loud[a:b] ** 2).mean()))
        gap = min(a - (spans[i - 1][1] if i else 0), (spans[i + 1][0] if i + 1 < len(spans) else n) - b) * HOP / SR
        quiet = np.concatenate([smooth[max(0, a - air):a], smooth[b:b + air]])
        clean = 20 * np.log10(level / float(quiet.mean() if quiet.size else level))
        front = 20 * np.log10(level / float(np.sqrt((under[a:b] ** 2).mean())))
        if clean < 8:
            continue
        score = (min(clean, 26) / 26 + 0.8 * np.clip((front + 12) / 16, 0, 1) + 0.5 * min(gap, 0.6) / 0.6
                 + 0.5 * min(1.0, level / peak) + (0.35 if 0.45 <= long <= 1.7 else 0))
        out.append({"from": a * HOP / SR, "to": b * HOP / SR, "score": round(float(score), 3), "clean": round(float(clean), 1)})
    return sorted(out, key=lambda p: -p["score"])


def treat(y: np.ndarray) -> np.ndarray:
    """Radio-ready: no rumble, no bleed between the words, even level, clean edges."""
    from app.analysis import padkit

    y = np.stack([padkit._shape(c, (3200, 0.9, 1.35), low=150) for c in y])
    env = np.sqrt(np.convolve((y ** 2).mean(axis=0), np.ones(1024) / 1024, "same"))
    top = float(env.max())
    gate = np.convolve(np.clip(env / (0.09 * top), 0, 1) ** 1.5, np.ones(256) / 256, "same")
    y = y * gate * (np.maximum(env, 0.25 * top) / top) ** -0.35  # lift the soft words
    n = y.shape[1]
    into, out = min(n // 4, int(0.006 * SR)), min(n // 3, int(0.06 * SR))
    y[:, :into] *= np.linspace(0, 1, into)
    y[:, n - out:] *= np.linspace(1, 0, out)
    y *= padkit.LEVEL * 1.1 / max(1e-5, padkit.level(y))
    return (np.tanh(y / 0.9) * 0.9).astype(np.float32)


def make(t: dict[str, Any], folder: Path, key: str) -> list[dict[str, Any]]:
    """Write the song's best ad-libs and describe them."""
    import soundfile as sf

    folder.mkdir(parents=True, exist_ok=True)
    beat = mashup.period(t)
    found: list[tuple[float, float, np.ndarray, dict[str, float], bool]] = []
    for bar in windows(t):
        at, seconds = mashup.bar_time(t, bar), WINDOW_BARS * 4 * beat
        voice, real = mashup._part(t, "vocal", at, seconds, folder, key)
        mix = stems.load_stereo(t["path"], at, seconds)
        n = min(voice.shape[1], mix.shape[1])
        rest = mix[:, :n] - (0 if real else voice[:, :n])
        for p in phrases(voice[:, :n], rest)[:4]:
            a, b = max(0, int((p["from"] - 0.02) * SR)), min(n, int((p["to"] + 0.09) * SR))
            found.append((p["score"], at + a / SR, voice[:, a:b].copy(), p, real))
    out: list[dict[str, Any]] = []
    for score, start, y, p, real in sorted(found, key=lambda f: -f[0])[:KEEP]:
        name = f"adlib_{t['id']}_{int(start * 1000)}.flac"
        sf.write(folder / name, treat(y).T, SR, subtype="PCM_16")
        # beats after a beat of the song: the singer's own push or drag
        late = ((start - float(t.get("first_downbeat") or 0)) / beat) % 1.0
        out.append({"file": name, "start": round(start, 2), "seconds": round(y.shape[1] / SR, 3),
                    "late": round(late, 3), "clean": p["clean"], "real": real, "score": score})
    return out
