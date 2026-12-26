"""Live mashups: which voice fits, where it lands, and how it is cut out."""

import random

import numpy as np
import soundfile as sf

from app.analysis import mashup, stems, storage

SR = stems.SR


def track(i, path, **kw):
    n = 64
    return {"id": i, "title": f"Song {i}", "artist": "A", "path": str(path), "bpm": 120.0, "beat_period": 0.5,
            "first_downbeat": 0.0, "downbeats": [b * 2.0 for b in range(n)], "camelot": "8A", "genre": "amapiano",
            "energy_bars": [0.7] * n, "vocal_bars": [0.1] * n, "source": "local", **kw}


def record(path, seconds=130, voice=True, bpm=120.0):
    """A beat that repeats every bar on both sides, and a wandering voice in the middle."""
    rng = np.random.default_rng(1)
    n = int(seconds * SR)
    beat = int(60 / bpm * SR)
    bar = np.zeros((2, 4 * beat), np.float32)
    for k in range(4):
        hit = rng.standard_normal((2, beat // 3)) * np.exp(-np.arange(beat // 3) / 2500) * 0.3
        bar[:, k * beat:k * beat + beat // 3] += hit.astype(np.float32)
    music = np.tile(bar, n // bar.shape[1] + 1)[:, :n]
    hz = 300 + 200 * np.repeat(rng.random(n // 7000 + 1), 7000)[:n]
    sung = (0.25 * np.sin(2 * np.pi * np.cumsum(hz) / SR)).astype(np.float32) if voice else np.zeros(n, np.float32)
    sf.write(path, (music + sung).T, SR)
    return music, sung


def closeness(a, b):
    return float(np.sum(a * b) / np.sqrt(np.sum(a * a) * np.sum(b * b)))


def test_the_split_takes_voice_and_beat_apart(tmp_path):
    music, sung = record(tmp_path / "s.wav", 60)
    y = stems.load_stereo(tmp_path / "s.wav")
    lo, hi = 20 * SR, 36 * SR
    voice, beat = stems.split(y, 0.5, lo, hi)
    assert closeness(voice.mean(0), sung[lo:hi]) > 0.9
    assert closeness(beat[0], music[0, lo:hi]) > closeness(y[0, lo:hi], music[0, lo:hi]) + 0.1


def test_a_window_is_read_from_the_right_place(tmp_path):
    record(tmp_path / "s.wav", 30)
    whole = stems.load_stereo(tmp_path / "s.wav")
    part = stems.load_stereo(tmp_path / "s.wav", 12.5, 3)
    assert np.allclose(part, whole[:, int(12.5 * SR):int(15.5 * SR)], atol=1e-4)
    early = stems.load_stereo(tmp_path / "s.wav", -1, 2)
    assert np.all(early[:, :SR] == 0) and np.allclose(early[:, SR:], whole[:, :SR], atol=1e-4)


def test_only_voices_that_fit_are_invited(tmp_path):
    f = tmp_path / "x.wav"
    f.write_bytes(b"x")
    sings = [0.8] * 64
    live = track(1, f)
    pool = [live, track(2, f, vocal_bars=sings), track(3, f, vocal_bars=sings, camelot="2B"),
            track(4, f, vocal_bars=sings, bpm=140.0, beat_period=60 / 140), track(5, f),
            track(6, f, vocal_bars=sings, bpm=62.0, beat_period=60 / 62), track(7, tmp_path / "gone.wav", vocal_bars=sings),
            track(8, f, vocal_bars=sings, title="Song 1 (Remix)")]
    got = mashup.guests(live, pool, set(), lambda t: False, random.Random(1))
    assert {g["track"]["id"] for g in got} == {2, 6}
    assert {g["track"]["id"]: g["mult"] for g in got}[6] == 0.5
    assert mashup.guests(live, pool, {2, 6}, lambda t: False, random.Random(1)) == []


def test_it_lands_where_nobody_sings_and_leaves_room():
    live = track(1, "x", vocal_bars=[0.8] * 32 + [0.1] * 8 + [0.8] * 24)
    spots = mashup.live_spots(live, 16, 50)
    assert spots[0]["bar"] == 32 and not spots[0]["bed"]
    assert all(16 <= s["bar"] <= 50 for s in spots) and spots[-1]["bed"]


def test_the_clip_is_at_the_live_tempo(tmp_path):
    record(tmp_path / "live.wav", 130, voice=False)
    record(tmp_path / "guest.wav", 130, bpm=126.0)
    live = track(1, tmp_path / "live.wav")
    p = 60 / 126
    guest = track(2, tmp_path / "guest.wav", bpm=126.0, beat_period=p, downbeats=[b * 4 * p for b in range(60)])
    mult, stretch = mashup.tempo(live, guest)
    out = mashup.render(live, {"bar": 24, "bed": True}, {"track": guest, "bar": 16, "mult": mult, "stretch": stretch},
                        tmp_path / "stems", lambda t: f"t{t['id']}")
    voice, sr = sf.read(tmp_path / "stems" / out["voice"])
    bed, _ = sf.read(tmp_path / "stems" / out["bed"])
    assert abs(len(voice) / sr - 16.5) < 0.01 and abs(len(bed) / sr - 16) < 0.01
    assert out["stretch"] == 0.9524 and 0.02 < np.abs(voice).max() <= 0.96


def test_old_clips_are_cleared_and_notes_stay(tmp_path):
    for name in ("mash_1_8_2_voice.flac", "a_vocal.m4a", "b_vocal.m4a", "a.stems.json"):
        (tmp_path / name).write_bytes(b"x" * 1000)
    storage.prune_stems(tmp_path, 1500, keep_recent_s=-5)
    left = {p.name for p in tmp_path.iterdir()}
    assert "a.stems.json" in left and "mash_1_8_2_voice.flac" not in left and len(left) == 2
