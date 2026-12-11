"""Tiny drum-machine synth for analysis tests: known tempo, key and downbeats, no audio files in git."""

from __future__ import annotations

import numpy as np

SR = 22050
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}

# Steps are 16th notes in a 4/4 bar.
PATTERNS = {
    "house": dict(bpm=124, root="A", minor=True, kick=[0, 4, 8, 12], snare=[4, 12], hat=[2, 6, 10, 14], bass=[2, 6, 10, 14]),
    "drum & bass": dict(bpm=174, root="D", minor=True, kick=[0, 10], snare=[4, 12], hat=list(range(0, 16, 2)), bass=[0, 6, 10]),
    "afrobeats": dict(bpm=104, root="G", minor=False, kick=[0, 6, 8, 14], snare=[4, 12], hat=list(range(0, 16, 2)), bass=[0, 6, 8]),
    "hip hop": dict(bpm=90, root="C", minor=True, kick=[0, 7, 10], snare=[4, 12], hat=list(range(0, 16, 2)), bass=[0, 7, 10]),
}


def _tone(freq: float, dur: float, decay: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * decay)


def _place(buf: np.ndarray, x: np.ndarray, at: float, gain: float) -> None:
    i = int(at * SR)
    j = min(len(buf), i + len(x))
    if i < len(buf):
        buf[i:j] += gain * x[: j - i]


def drum_loop(genre: str, seconds: float = 40.0, seed: int = 7) -> tuple[np.ndarray, dict]:
    spec = PATTERNS[genre]
    rng = np.random.default_rng(seed)
    t = np.arange(int(SR * 0.28)) / SR
    kick = np.sin(2 * np.pi * np.cumsum(45 + 90 * np.exp(-t * 30)) / SR) * np.exp(-t * 9)

    def noise(dur: float, decay: float) -> np.ndarray:
        n = np.diff(rng.standard_normal(int(SR * dur)), prepend=0)
        return n * np.exp(-np.arange(len(n)) / SR * decay) * 0.3

    snare, hat = noise(0.2, 18), noise(0.05, 90) * 0.5
    beat = 60 / spec["bpm"]
    step, bar = beat / 4, beat * 4
    n_bars = int(seconds / bar)
    out = np.zeros(int(n_bars * bar * SR) + SR)
    root = NOTE[spec["root"]]
    bass_f = 32.703 * 2 ** (root / 12) * (2 if root < 5 else 1)
    chord = [root, root + (3 if spec["minor"] else 4), root + 7, root + 12]
    for b in range(n_bars):
        t0 = b * bar
        for s in spec["kick"]:
            _place(out, kick, t0 + s * step, 0.9)
        for s in spec["snare"]:
            _place(out, snare, t0 + s * step, 0.7)
        for s in spec["hat"]:
            _place(out, hat, t0 + s * step, 0.5)
        for s in spec["bass"]:
            _place(out, _tone(bass_f, step * 3, 4), t0 + s * step, 0.5)
        for k, semi in enumerate(chord):
            _place(out, _tone(261.63 * 2 ** (semi / 12), bar, 0.6), t0, 0.16 if k == 0 else 0.12)
    out /= np.max(np.abs(out)) * 1.15
    return out.astype(np.float32), {**spec, "bar": bar}
