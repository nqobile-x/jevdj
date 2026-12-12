"""The playback cache stays under its limit without touching tracks in use."""

import os
import time

import pytest

from app.analysis import flac_cache
from tests.test_api import FakeJev, make_client, track


def _copy(folder, name, size, age_s):
    p = folder / name
    p.write_bytes(b"x" * size)
    t = time.time() - age_s
    os.utime(p, (t, t))
    return p


def test_drops_least_recently_played_until_it_fits(tmp_path):
    oldest = _copy(tmp_path, "1-1.flac", 100, 9000)
    middle = _copy(tmp_path, "2-1.flac", 100, 8000)
    newest = _copy(tmp_path, "3-1.flac", 100, 7000)
    assert flac_cache.prune(tmp_path, 200) == 100
    assert not oldest.exists() and middle.exists() and newest.exists()


def test_replaying_a_track_keeps_it_and_its_etag_time(tmp_path):
    replayed = _copy(tmp_path, "1-1.flac", 100, 9000)
    other = _copy(tmp_path, "2-1.flac", 100, 8000)
    mtime = replayed.stat().st_mtime_ns
    flac_cache.touch(replayed)
    assert replayed.stat().st_mtime_ns == mtime
    flac_cache.prune(tmp_path, 100)
    assert replayed.exists() and not other.exists()


def test_recent_tracks_survive_even_a_zero_limit(tmp_path):
    playing = _copy(tmp_path, "1-1.flac", 100, 60)
    old = _copy(tmp_path, "2-1.flac", 100, 9000)
    flac_cache.prune(tmp_path, 0)
    assert playing.exists() and not old.exists()


def test_abandoned_parts_go_but_other_files_stay(tmp_path):
    stale = _copy(tmp_path, "1-1.5-6.part", 10, 9000)
    active = _copy(tmp_path, "2-1.5-6.part", 10, 5)
    other = _copy(tmp_path, "notes.txt", 10, 9000)
    flac_cache.prune(tmp_path, 10_000)
    assert not stale.exists() and active.exists() and other.exists()


def test_missing_folder_is_fine(tmp_path):
    assert flac_cache.prune(tmp_path / "nope", 0) == 0


def _write_tone(path, container, codec):
    import av
    import numpy as np

    with av.open(str(path), "w", format=container) as out:
        stream = out.add_stream(codec, rate=44100)
        stream.layout = "stereo"
        tone = (np.sin(np.linspace(0, 3000, 44100)) * 8000).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(np.repeat(tone, 2).reshape(1, -1), format="s16", layout="stereo")
        frame.sample_rate = 44100
        fmt = stream.codec_context.format.name
        resampler = av.AudioResampler(format=fmt, layout="stereo", rate=44100, frame_size=stream.frame_size or None)
        for f in [*resampler.resample(frame), *resampler.resample(None)]:
            out.mux(stream.encode(f))
        out.mux(stream.encode(None))


@pytest.mark.parametrize("name,container,codec", [("a.m4a", "mp4", "aac"), ("a.aiff", "aiff", "pcm_s16be")])
def test_audio_route_enforces_the_limit(tmp_path, monkeypatch, name, container, codec):
    monkeypatch.setenv("NQDJ_TRANSCODE_CACHE_GB", "0")
    cache = tmp_path / "transcode"
    cache.mkdir()
    old = _copy(cache, "999-1.flac", 100, 9000)
    src = tmp_path / name
    _write_tone(src, container, codec)
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        t = track(9, 113, "8A")
        t.pop("id")
        t.update(path=str(src), key_name="x", key_confidence=1.0, first_beat=0.0)
        tid = c.app.state.db.upsert_track(t, mtime=1.0)
        first = c.get(f"/audio/{tid}")
        assert first.status_code == 200 and first.headers["content-type"] == "audio/flac"
        assert not old.exists() and len(list(cache.glob(f"{tid}-*.flac"))) == 1
        again = c.get(f"/audio/{tid}", headers={"range": "bytes=0-99"})
        assert again.status_code == 206 and again.headers["etag"] == first.headers["etag"]
