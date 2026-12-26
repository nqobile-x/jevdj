"""Music Video Mode backend pipeline tests (status, prepare, Range streaming)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

import app.sources.ytstream as ytstream
from app.analysis import video_sync
from tests.test_api import FakeJev, make_client


def match(**kw) -> dict:
    return {"url": "https://www.youtube.com/watch?v=vid12345678", "id": "vid12345678", "offset": 12.5,
            "segments": [[0.0, 12.5]], "score": 1.0, "duration": 200.0, "checked": time.time(), **kw}


SR = video_sync.SR


def song(seconds: float = 160, seed: int = 1) -> np.ndarray:
    """A looping bassline with a voice-like melody over it that never repeats."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    notes = np.repeat(rng.choice([220, 247, 262, 294, 330, 392, 440, 523], int(seconds * 4) + 1), SR // 4)[:len(t)]
    melody = np.sin(2 * np.pi * np.cumsum(notes) / SR)
    bass = np.sin(2 * np.pi * (45 + seed) * t) * (np.sin(2 * np.pi * 2 * t) > 0)
    return (0.5 * melody + bass + 0.05 * rng.standard_normal(len(t))).astype(np.float32)


def talk(seconds: float) -> np.ndarray:
    return 0.3 * np.random.default_rng(9).standard_normal(int(seconds * SR)).astype(np.float32)


def test_a_video_with_a_spoken_intro_is_lined_up():
    s = song()
    fit = video_sync.align(s, np.concatenate([talk(21.3), 0.4 * s, talk(15)]))
    assert fit["matched"] and len(fit["segments"]) == 1
    assert abs(fit["offset"] - 21.3) < 0.02


def test_a_video_that_starts_late_in_the_song_is_lined_up():
    s = song()
    fit = video_sync.align(s, s[30 * SR:])
    assert fit["matched"] and abs(fit["offset"] + 30) < 0.02


def test_a_skit_in_the_middle_moves_the_picture_at_the_right_second():
    s = song()
    fit = video_sync.align(s, np.concatenate([talk(8), s[:75 * SR], talk(12), s[75 * SR:]]))
    assert fit["matched"] and len(fit["segments"]) == 2
    (a, first), (b, second) = fit["segments"]
    assert a == 0 and abs(first - 8) < 0.02 and abs(second - 20) < 0.02 and abs(b - 75) <= 1.5


def test_a_video_that_shows_the_ending_first_is_followed_back():
    s = song(200)
    fit = video_sync.align(s, np.concatenate([s[110 * SR:], s[:110 * SR]]))
    assert fit["matched"] and [round(o) for _t, o in fit["segments"]] == [90, -110]
    assert abs(fit["segments"][1][0] - 110) <= 1.5


def test_another_song_is_rejected():
    assert not video_sync.align(song(seed=1), song(seed=2))["matched"]


def _wait(c, tid, done):
    for _ in range(200):
        st = c.get(f"/video/{tid}/status").json()
        if done(st):
            return st
        time.sleep(0.05)
    raise AssertionError(st)


def test_a_song_without_a_matching_video_is_not_searched_again(tmp_path, monkeypatch):
    searches = []
    monkeypatch.setattr(video_sync, "find", lambda t: searches.append(1) or match(url=None, id="", segments=[], retry=9999))
    monkeypatch.setattr(ytstream, "fetch_video", lambda *a: 1 / 0)
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        tid = c.get("/library").json()[0]["id"]
        c.post(f"/video/{tid}/prepare")
        assert not _wait(c, tid, lambda s: s["error"])["ready"]
        assert "No matching" in c.post(f"/video/{tid}/prepare").json()["error"]
        assert searches == [1]


def test_a_wrong_copy_saved_before_the_check_is_not_shown(tmp_path, monkeypatch):
    fetched = []

    def fake_fetch(track, video_dir, quality=720):
        fetched.append(track["permalink"])
        out = video_dir / f"{ytstream._video_cache_key(track)}_{quality}p.mp4"
        out.write_bytes(b"new" * 30_000)
        return out

    monkeypatch.setattr(video_sync, "find", lambda t: match())
    monkeypatch.setattr(video_sync, "video_seconds", lambda p: 260.0)  # the old copy is another cut
    monkeypatch.setattr(ytstream, "fetch_video", fake_fetch)
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        t = c.get("/library").json()[0]
        old = tmp_path / "videos"
        old.mkdir(exist_ok=True)
        for base in {tmp_path, *[p.parent for p in tmp_path.rglob("*.db")]}:
            (base / "videos").mkdir(exist_ok=True)
            (base / "videos" / f"{ytstream._video_cache_key(t)}.mp4").write_bytes(b"old" * 30_000)
        assert not c.get(f"/video/{t['id']}/status").json()["ready"]
        c.post(f"/video/{t['id']}/prepare")
        _wait(c, t["id"], lambda s: s["ready"])
        assert c.get(f"/video/{t['id']}").content.startswith(b"new")
        assert fetched == ["https://www.youtube.com/watch?v=vid12345678"]


def test_video_status_prepare_and_range_streaming(tmp_path, monkeypatch):
    payload = b"0123456789" * 6000  # 60 KB (> 50 KB cache threshold)

    def fake_fetch_video(track: dict, video_dir: Path, quality: int = 720) -> Path:
        video_dir.mkdir(parents=True, exist_ok=True)
        out = video_dir / f"{ytstream._video_cache_key(track)}.mp4"
        out.write_bytes(payload)
        return out

    monkeypatch.setattr(ytstream, "fetch_video", fake_fetch_video)
    monkeypatch.setattr(video_sync, "find", lambda t: match())

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        tid = c.get("/library").json()[0]["id"]

        st0 = c.get(f"/video/{tid}/status").json()
        assert st0["ready"] is False
        assert st0["video_url"] is None

        prep = c.post(f"/video/{tid}/prepare").json()
        assert prep["track_id"] == tid

        deadline = time.time() + 10.0
        st1 = st0
        while time.time() < deadline:
            st1 = c.get(f"/video/{tid}/status").json()
            if st1["ready"]:
                break
            time.sleep(0.05)

        assert st1["ready"] is True
        assert st1["video_url"] == f"/api/video/{tid}?q=720&v=vid12345678"
        assert st1["sync"] == [[0.0, 12.5]]

        # Full stream + HTTP Range request (206 Partial Content)
        r_full = c.get(f"/video/{tid}")
        assert r_full.status_code == 200
        assert r_full.headers["content-type"].startswith("video/mp4")
        assert len(r_full.content) == len(payload)

        r_range = c.get(f"/video/{tid}", headers={"Range": "bytes=0-1023"})
        assert r_range.status_code == 206
        assert len(r_range.content) == 1024


def test_video_format_is_hardware_friendly_per_height():
    assert ytstream.normalize_quality("1080p") == 1080 and ytstream.normalize_quality(1000) == 1080
    assert ytstream.normalize_quality(None) == 720 and ytstream.normalize_quality("junk") == 720
    f1080 = ytstream.video_format(1080)
    assert f1080.startswith("bestvideo[height<=1080][vcodec^=avc1]")  # H.264 first up to 1080p
    f4k = ytstream.video_format(2160)
    assert f4k.startswith("bestvideo[height<=2160][vcodec^=vp09]")  # VP9 before AV1 for 4K
    assert f4k.index("vp09") < f4k.index("av01")


def test_hd_upgrade_keeps_current_copy_playing(tmp_path, monkeypatch):
    payload = b"x" * 60_000
    calls = []

    def fake_fetch_video(track, video_dir, quality=720):
        calls.append(quality)
        time.sleep(0.2)
        video_dir.mkdir(parents=True, exist_ok=True)
        out = video_dir / f"{ytstream._video_cache_key(track)}_{quality}p.mp4"
        out.write_bytes(payload + str(quality).encode())
        return out

    monkeypatch.setattr(ytstream, "fetch_video", fake_fetch_video)
    monkeypatch.setattr(video_sync, "find", lambda t: match())
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        tid = c.get("/library").json()[0]["id"]
        assert c.get("/video/qualities").json()["qualities"] == [480, 720, 1080, 1440, 2160]
        c.post(f"/video/{tid}/prepare?quality=720")
        for _ in range(100):
            if c.get(f"/video/{tid}/status?quality=720").json()["ready"]:
                break
            time.sleep(0.05)
        # Ask for 1080: the 720 copy is served at once while the HD one downloads.
        up = c.post(f"/video/{tid}/prepare?quality=1080").json()
        assert up["ready"] and up["quality"] == 720 and up["upgrading"] and up["video_url"].endswith("q=720&v=vid12345678")
        for _ in range(100):
            st = c.get(f"/video/{tid}/status?quality=1080").json()
            if st["quality"] == 1080:
                break
            time.sleep(0.05)
        assert st["quality"] == 1080 and not st["upgrading"] and st["video_url"].endswith("q=1080&v=vid12345678")
        assert c.get(f"/video/{tid}?q=1080").content.endswith(b"1080")
        assert c.get(f"/video/{tid}?q=720").content.endswith(b"720")
        # Asking for 480 with only 720/1080 cached: show the smallest above rather than nothing.
        assert c.get(f"/video/{tid}/status?quality=480").json()["quality"] == 720
        assert calls == [720, 1080]
