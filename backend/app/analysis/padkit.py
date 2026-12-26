"""The sounds behind the soundboard pads.

Two sources, both on this PC: sounds made here (horn, siren, log drum and simple stand-ins), and one-shots
from the owner's own FL Studio install when there is one. They are trimmed, levelled and written once to
the data folder. FL Studio's files stay the owner's: the data folder is never committed or shipped.
"""

from __future__ import annotations

import io
import json
import logging
import os
import struct
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger("nqdj.padkit")

SR = 44100
VERSION = 1  # raise it when a sound or its treatment changes: the kit is then made again
LEVEL = 0.2
_lock = threading.Lock()

# pad -> [(name, file inside FL Studio's Packs, options)]
#   s: longest length in seconds   when: moments AUTO may use it in   tail: the END is what matters (it lands on the one)
#   flip: play it backwards        level: louder or softer than the rest
FL: dict[str, list[tuple[str, str, dict[str, Any]]]] = {
    "whistle": [("ref whistle", "Drums/SFX/GM Whistle SFX.wav", {})],
    "laser": [
        ("lazer", "Drums/SFX/Alb Lazer SFX.wav", {"s": 1.4}),
        ("zap", "Drums/SFX/Alb Zap SFX.wav", {"s": 1.6}),
        ("space", "Drums/SFX/Toidiling Lazer SFX.wav", {}),
        ("sweep", "Drums/SFX/Alb Sweep SFX.wav", {"s": 1.3}),
    ],
    "sub_drop": [
        ("sub drop", "SFX/SFX SubBass Drop.wav", {"s": 2.6, "level": 1.35}),
        ("bass sweep", "SFX/SFX Bass Sweep Drop.wav", {"s": 2.4, "level": 1.35}),
        ("mega sub", "SFX/SFX Mega Sub.wav", {"level": 1.4}),
        ("earthquake", "SFX/SFX Earthquake.wav", {"s": 1.6, "level": 1.3}),
    ],
    "riser": [
        ("takeoff", "Risers/Riser Noise Takeoff.*", {"s": 8, "tail": True}),
        ("jetbike", "Risers/Riser Jetbike.*", {"s": 8, "tail": True}),
        ("space ship", "Risers/Riser Space Ship.*", {"s": 8, "tail": True}),
        ("metal", "Risers/Riser Noise Metal.*", {"s": 8, "tail": True}),
        ("zipper", "Risers/Riser Zipper.*", {"s": 8, "tail": True}),
    ],
    "crash": [
        ("crash", "SFX/SFX Cym Crash.wav", {"s": 3.2}),
        ("noisy crash", "SFX/SFX Cym Noisy.wav", {"s": 3.2}),
        ("noise punch", "SFX/SFX Noise Punch.wav", {"s": 2.4, "level": 1.2}),
        ("airy crash", "SFX/SFX Cym Airy.wav", {"s": 3.6}),
    ],
    "scratch": [
        ("scratch 120", "Legacy/FX/FLS_Scratch hit 120bpm.wav", {}),
        ("scratch 80", "Legacy/FX/FLS_Scratch hit 80bpm.wav", {}),
        ("needle", "Legacy/FX/FX_Scratch.wav", {}),
    ],
    "claps": [
        ("dance clap", "Drums/Percussion/DNC Clap 1.wav", {"s": 0.5}),
        ("909 clap", "Drums/Percussion/909 Clap.wav", {"s": 0.5}),
        ("groove clap", "Drums/Percussion/Grv Clap 03.wav", {"s": 0.5}),
    ],
    "shout": [
        ("Let's go", "Vocals/VOC Lets Go.wav", {"when": ["drop_hit", "pre_mix"]}),
        ("Yeah", "Vocals/VOC Yeah.wav", {"when": ["drop_hit", "peak_phrase"]}),
        ("Jump up", "Vocals/Laurie Webb Jump Up.wav", {"when": ["drop_hit"]}),
        ("Hey", "Vocals/Laurie Webb Hey.wav", {"when": ["drop_hit", "peak_phrase"]}),
        ("Go", "Legacy/Vocals/VOC_Go.wav", {"when": ["drop_hit"]}),
        ("Come on", "Vocals/Laurie Webb Come On A.wav", {"when": ["drop_hit", "pre_mix"]}),
        ("Shall we start", "Legacy/Vocals/FLS_ShallWeStart.wav", {"when": ["pre_mix"]}),
        ("Are you here to move", "Legacy/Vocals/FLS_AreUHere2Move_002.wav", {"when": ["pre_mix"]}),
        ("Don't stop now", "Legacy/Vocals/FLS_DontStopNow_02.wav", {"when": ["pre_mix", "peak_phrase"]}),
        ("Push it", "Vocals/VOC Push It.wav", {"when": ["pre_mix"]}),
        ("Come on and dance", "Legacy/Vocals/FLS_ComeOnAndDance_001.wav", {"when": ["peak_phrase"]}),
        ("This DJ is so funky", "Legacy/Vocals/FLS_ThisDJisSoFunky.wav", {"when": ["peak_phrase"]}),
        ("Oh yeah", "Vocals/Laurie Webb Oh Yeah.wav", {"when": ["peak_phrase", "drop_hit"]}),
        ("That's right", "Vocals/VOC Thats Right.wav", {"when": ["peak_phrase"]}),
        ("Shake", "Vocals/Laurie Webb Shake.wav", {"when": ["peak_phrase"]}),
    ],
    "reverse": [
        ("big reverse", "SFX/FX Big Reverse.wav", {"tail": True}),
        ("crash backwards", "SFX/SFX Cym Crash.wav", {"s": 2.6, "tail": True, "flip": True}),
        ("noise backwards", "SFX/SFX Noise Punch.wav", {"s": 2.4, "tail": True, "flip": True}),
    ],
    "stab": [
        ("orchestra", "Legacy/Instruments/Hits/HIT_Orch.wav", {"tune": True}),
        ("brass", "Legacy/Instruments/Hits/HIT_BrassTab.wav", {"tune": True}),
        ("stab", "Legacy/Instruments/Hits/HIT_Ctim_C4.wav", {"s": 1.0, "tune": True}),
    ],
    "perc": [
        ("808 bell", "Drums/Percussion/808 Cowbell.wav", {"s": 0.5}),
        ("808 conga", "Drums/Percussion/808 Conga.wav", {"s": 0.5}),
        ("groove bell", "Drums/Percussion/Grv Cowbell.wav", {"s": 0.5}),
        ("linn conga", "Drums/Percussion/Linn Conga.wav", {"s": 0.5}),
    ],
    "synth_drop": [
        ("mega saw", "SFX/SFX Megasaw Drop.wav", {"s": 3.6}),
        ("noisy", "SFX/SFX Noisy Drop.wav", {"s": 3.6}),
        ("electro", "SFX/SFX Electro Drop.wav", {"s": 3.4}),
        ("wobble", "SFX/SFX Wobble Drop.wav", {"s": 3.0}),
        ("spin down", "SFX/FX Spin Down.wav", {"s": 4.0}),
    ],
    "crowd": [("applause", "Legacy/FX/FLS_Applause 001.wav", {"s": 5.0, "level": 0.8})],
}


# ---------------------------------------------------------------- reading and treating

def fl_packs() -> Path | None:
    """The sound folder of the newest FL Studio on this PC."""
    named = os.environ.get("FL_STUDIO_PACKS")
    if named is not None:
        return Path(named) if named and Path(named).is_dir() else None
    found = []
    for root in {os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")} - {None}:
        found += Path(root).glob("Image-Line/FL Studio*/Data/Patches/Packs")
    return max(found, key=lambda p: p.parts[-4], default=None)


def read(path: Path) -> np.ndarray:
    """(channels, n) at 44.1 kHz. FL Studio wraps Ogg Vorbis in .wav files: those are unwrapped first."""
    raw = path.read_bytes()
    if raw[:4] == b"RIFF" and raw[20:22] == b"\x4f\x67":
        at = 12
        while raw[at:at + 4] != b"data":
            size = struct.unpack("<I", raw[at + 4:at + 8])[0]
            at += 8 + size + (size & 1)
            if at + 8 > len(raw):
                raise ValueError(f"no sound inside {path.name}")
        import librosa
        import soundfile as sf

        y, rate = sf.read(io.BytesIO(raw[at + 8:]), dtype="float32", always_2d=True)
        return y.T if rate == SR else librosa.resample(y.T, orig_sr=rate, target_sr=SR)
    import av

    with av.open(io.BytesIO(raw)) as box:
        stream = box.streams.audio[0]
        rs = av.AudioResampler(format="fltp", layout="mono" if stream.channels == 1 else "stereo", rate=SR)
        parts = [out.to_ndarray() for frame in box.decode(stream) for out in rs.resample(frame)]
        parts += [out.to_ndarray() for out in rs.resample(None)]
    return np.concatenate(parts, axis=1).astype(np.float32)


def level(y: np.ndarray) -> float:
    """Loudness of the loudest quarter second or so: how hard a one-shot hits."""
    p = (y ** 2).mean(axis=0)
    n = min(len(p), int(0.25 * SR))
    c = np.concatenate([[0.0], np.cumsum(p, dtype=np.float64)])
    return float(np.sqrt((c[n:] - c[:-n]).max() / n)) if n else 0.0


def finish(y: np.ndarray, s: float = 6.0, tail: bool = False, flip: bool = False, gain: float = 1.0) -> np.ndarray:
    """Trim to the sound itself, fade the cut end, and bring it to the common level."""
    loud = np.flatnonzero(np.abs(y).max(axis=0) > 0.02 * np.abs(y).max())
    if not loud.size:
        raise ValueError("silent sound")
    y = y[:, loud[0]:loud[-1] + 1]
    n = int(s * SR)
    if flip:
        y = y[:, :n][:, ::-1]
    elif tail:
        y = y[:, -n:]
    else:
        y = y[:, :n]
    y = y.copy()
    size = y.shape[1]
    if tail:  # it grows into the one, whatever the original did, then stops dead
        y *= (0.12 + 0.88 * np.linspace(0, 1, size) ** 1.6).astype(np.float32)
    into, out = min(size // 2, int((0.05 if tail else 0.001) * SR)), min(size // 2, int(0.012 * SR) if tail else size // 5)
    y[:, :into] *= np.linspace(0, 1, into)
    y[:, size - out:] *= np.linspace(1, 0, out) ** 1.5
    y *= LEVEL * gain / max(1e-5, level(y))
    peak = float(np.abs(y).max())
    if peak > 0.9:  # sharp hits: round the tips off, never clip
        y = np.tanh(y / 0.9) * 0.9
    return y.astype(np.float32)


def pitch_class(y: np.ndarray) -> int | None:
    """0..11 (C..B) of the note a hit is built on."""
    import librosa

    chroma = librosa.feature.chroma_stft(y=y.mean(axis=0), sr=SR, n_fft=8192, hop_length=1024, n_chroma=12)
    total = chroma.mean(axis=1)
    return int(total.argmax()) if total.max() > 1.3 * np.median(total) else None


# ---------------------------------------------------------------- sounds made here

def _t(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * SR)) / SR


def _saw(hz: np.ndarray, start: float = 0.0) -> np.ndarray:
    """A saw with only as many harmonics as fit under 16 kHz: bright, never harsh."""
    phase = 2 * np.pi * (np.cumsum(hz) / SR + start)
    top = int(min(40, 16000 / float(hz.max())))
    return sum(np.sin(k * phase) / k for k in range(1, top + 1)) * (2 / np.pi)


def _shape(y: np.ndarray, *bells: tuple[float, float, float], low: float = 0.0, high: float = 20000.0) -> np.ndarray:
    """Equaliser: bells of (centre Hz, width in octaves, gain), plus a floor and a ceiling."""
    spec = np.fft.rfft(y)
    hz = np.fft.rfftfreq(len(y), 1 / SR) + 1e-3
    g = np.ones_like(hz)
    for centre, width, gain in bells:
        g += (gain - 1) * np.exp(-0.5 * (np.log2(hz / centre) / width) ** 2)
    g *= 1 / np.sqrt(1 + (low / hz) ** 6) / np.sqrt(1 + (hz / high) ** 6)
    return np.fft.irfft(spec * g, len(y))


def _room(y: np.ndarray, seconds: float, amount: float, seed: int = 1) -> np.ndarray:
    """Stereo space around a dry mono sound."""
    from scipy.signal import fftconvolve

    rng = np.random.default_rng(seed)
    t = _t(seconds)
    out = []
    for _ in range(2):
        wet = _shape(rng.standard_normal(len(t)) * np.exp(-6.5 * t / seconds), low=350, high=6500)
        wet /= np.sqrt((wet ** 2).sum())
        out.append(np.concatenate([y, np.zeros(len(t) - 1)]) + amount * fftconvolve(y, wet))
    return np.stack(out).astype(np.float32)


def horn(blasts: list[tuple[float, float]], tune: float = 1.0) -> np.ndarray:
    """The club air horn: a stack of trumpets that scoop up, buzz and sag as the air runs out."""
    out = np.zeros(int((blasts[-1][0] + blasts[-1][1] + 0.05) * SR))
    for at, long in blasts:
        t = _t(long)
        scoop = 1 - 0.09 * np.exp(-t / 0.018) - 0.07 * np.clip((t - long + 0.09) / 0.09, 0, 1) ** 2
        wave = np.zeros(len(t))
        for i, (hz, amp) in enumerate([(311, .8), (370, .9), (466, 1.0), (622, .55), (468.5, .7), (372.4, .6)]):
            shake = 1 + 0.0035 * np.sin(2 * np.pi * (5.5 + 0.4 * i) * t + i)
            wave += amp * _saw(hz * tune * scoop * shake, 0.13 * i)
        wave = np.tanh(1.5 * wave / 2.2)
        env = np.minimum(1, t / 0.008) * np.minimum(1, (long - t) / 0.035) * (0.86 + 0.14 * np.exp(-t / 0.08))
        i0 = int(at * SR)
        out[i0:i0 + len(t)] += wave * env
    return _room(_shape(out, (1250, .45, 2.4), (2700, .4, 1.9), low=260, high=9000), 1.1, 0.5)


def siren(kind: str) -> np.ndarray:
    """Sound-system sirens, echoes included."""
    t = _t(1.5)
    if kind == "wobble":
        hz = 720 + 330 * np.sin(2 * np.pi * 5.2 * t)
    elif kind == "wail":
        hz = 420 * 2 ** (1.5 * np.abs(np.sin(np.pi * t / 0.75)))
    else:  # "dive": fast steps falling down
        hz = 1500 * 2 ** (-1.7 * t / 1.5) * (1 + 0.28 * np.sign(np.sin(2 * np.pi * 9 * t)))
    phase = np.cumsum(hz) / SR
    wave = np.tanh(3.2 * np.sin(2 * np.pi * phase)) * 0.7 + 0.3 * np.sin(4 * np.pi * phase)
    wave *= np.minimum(1, t / 0.01) * np.minimum(1, (1.5 - t) / 0.06)
    out = np.zeros(int(3.6 * SR))
    for k in range(6):  # dub echo: each repeat darker and softer
        i0 = int(k * 0.36 * SR)
        out[i0:i0 + len(t)] += 0.5 ** k * _shape(wave, low=250 + 90 * k, high=7000 * 0.72 ** k)
    return _room(out, 0.9, 0.25)


def log_drum(drive: float) -> np.ndarray:
    """One log drum note on C2: woody knock, round body, enough growl for small speakers."""
    t = _t(0.62)
    hz = 65.41 * (1 + 2.4 * np.exp(-t / 0.011) + 0.10 * np.exp(-t / 0.09))
    phase = 2 * np.pi * np.cumsum(hz) / SR
    body = np.sin(phase + 1.5 * np.exp(-t / 0.075) * np.sin(2 * phase))
    body = np.tanh(drive * body) / np.tanh(drive)
    knock = np.sin(2 * np.pi * 410 * t + 2.2 * np.sin(2 * np.pi * 655 * t)) * np.exp(-t / 0.013)
    env = np.minimum(1, t / 0.002) * np.exp(-t / 0.24) * np.minimum(1, (0.62 - t) / 0.08)
    y = _shape(body * env + 0.4 * knock, (180, .6, 1.5), low=32, high=6000)
    return np.stack([y, y]).astype(np.float32)


def whistle(bursts: list[tuple[float, float]]) -> np.ndarray:
    """A referee whistle: two close tones with the pea rattling inside."""
    rng = np.random.default_rng(4)
    out = np.zeros(int((bursts[-1][0] + bursts[-1][1] + 0.05) * SR))
    for at, long in bursts:
        t = _t(long)
        rattle = 0.5 + 0.5 * np.sin(2 * np.pi * np.cumsum(33 + 2 * np.sin(2 * np.pi * 2.3 * t)) / SR)
        rise = 1 - 0.05 * np.exp(-t / 0.02)
        wave = sum(np.sin(2 * np.pi * np.cumsum(hz * rise * (1 + 0.012 * rattle)) / SR) for hz in (2790, 2965))
        wave += 0.35 * _shape(rng.standard_normal(len(t)), low=2200, high=6500)
        i0 = int(at * SR)
        out[i0:i0 + len(t)] += wave * (0.45 + 0.55 * rattle) * np.minimum(1, t / 0.012) * np.minimum(1, (long - t) / 0.03)
    return _room(out, 0.8, 0.35)


def noise(kind: str) -> np.ndarray:
    """Plain stand-ins for the pads that would otherwise need FL Studio."""
    rng = np.random.default_rng(7)
    if kind == "riser":
        t = _t(7.5)
        x = t / t[-1]
        tone = _saw(110 * 2 ** (3 * x)) * 0.25
        soft, hard = rng.standard_normal(len(t)), _shape(rng.standard_normal(len(t)), low=3000)
        return np.stack([_shape(soft, low=300, high=2500) * (1 - x) + hard * x * 1.3 + tone] * 2).astype(np.float32)
    if kind == "crash":
        t = _t(2.6)
        return np.stack([_shape(rng.standard_normal(len(t)) * np.exp(-t / 0.55), low=2500) for _ in range(2)]).astype(np.float32)
    t = _t(0.35)  # clap: a few hands, not quite together
    env = sum(np.where(t >= d, np.exp(-np.maximum(0, t - d) / s), 0) for d, s in ((0, .006), (.011, .006), (.023, .07)))
    return _room(_shape(rng.standard_normal(len(t)) * env, (1300, .5, 3), low=600, high=9000), 0.3, 0.3)


MADE: dict[str, list[tuple[str, Callable[[], np.ndarray], dict[str, Any]]]] = {
    "air_horn": [
        ("classic", lambda: horn([(0, .11), (.145, .11), (.29, .11), (.435, .95)]), {}),
        ("double", lambda: horn([(0, .2), (.27, .85)], 1.03), {}),
        ("rapid", lambda: horn([(k * .115, .085) for k in range(6)] + [(.69, .8)], .97), {}),
        ("long", lambda: horn([(0, 1.35)]), {"when": ["drop_hit"]}),
    ],
    "dub_siren": [(k, lambda k=k: siren(k), {}) for k in ("wobble", "wail", "dive")],
    "log_drum": [("deep", lambda: log_drum(2.2), {"level": 1.5}), ("growl", lambda: log_drum(4.5), {"level": 1.4})],
    "whistle": [
        ("carnival", lambda: whistle([(0, .12), (.18, .12), (.36, .55)]), {"level": .7}),
        ("long trill", lambda: whistle([(0, .9)]), {"level": .7}),
        ("call", lambda: whistle([(0, .09), (.13, .09), (.26, .09), (.45, .09), (.58, .3)]), {"level": .7}),
    ],
}
STAND_INS = {"riser": "riser", "crash": "crash", "claps": "clap"}


# ---------------------------------------------------------------- the kit

def build(folder: Path, packs: Path | None = None) -> dict[str, Any]:
    """Make (or load) the kit: {"pads": {pad: [{name, file, seconds, when, root}]}, "fl": bool}."""
    import soundfile as sf

    note = folder / "kit.json"
    with _lock:
        packs = packs or fl_packs()
        try:
            kit = json.loads(note.read_text("utf-8"))
            if (kit["version"] == VERSION and kit["fl"] == bool(packs)
                    and all((folder / c["file"]).is_file() for clips in kit["pads"].values() for c in clips)):
                return kit
        except (OSError, ValueError, KeyError):
            pass
        folder.mkdir(parents=True, exist_ok=True)
        pads: dict[str, list[dict[str, Any]]] = {}

        def add(pad: str, name: str, get: Callable[[], np.ndarray], o: dict[str, Any]) -> None:
            try:
                tail = bool(o.get("tail"))
                y = finish(get(), o.get("s", 6.0), tail, bool(o.get("flip")), o.get("level", 1.0))
                file = f"{pad}_{len(pads.get(pad, []))}.flac"
                sf.write(folder / file, y.T, SR, subtype="PCM_16")
                pads.setdefault(pad, []).append({
                    "name": name, "file": file, "seconds": round(y.shape[1] / SR, 3), "when": o.get("when"),
                    "root": pitch_class(y) if o.get("tune") else None})
            except Exception as exc:  # one bad file never costs the kit
                log.warning("pad sound %s / %s skipped: %s", pad, name, exc)

        for pad, sounds in MADE.items():
            for name, make, o in sounds:
                add(pad, name, make, o)
        for pad, files in (FL if packs else {}).items():
            for name, inside, o in files:
                hit = next(iter(sorted(packs.glob(inside))), None)
                if hit:
                    add(pad, name, lambda hit=hit: read(hit), o)
        for pad, kind in STAND_INS.items():
            if pad not in pads:
                add(pad, kind, lambda kind=kind: noise(kind), {"s": 8, "tail": pad == "riser"})
        kit = {"version": VERSION, "fl": bool(packs), "pads": pads}
        note.write_text(json.dumps(kit), "utf-8")
        log.info("pad kit: %d sounds on %d pads", sum(map(len, pads.values())), len(pads))
        return kit
