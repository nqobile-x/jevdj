"""Music Video Mode backend pipeline tests (status, prepare, Range streaming)."""

from __future__ import annotations

import time
from pathlib import Path

import app.sources.ytstream as ytstream
from tests.test_api import FakeJev, make_client


def test_video_status_prepare_and_range_streaming(tmp_path, monkeypatch):
    payload = b"0123456789" * 6000  # 60 KB (> 50 KB cache threshold)

    def fake_fetch_video(track: dict, video_dir: Path, quality: int = 720) -> Path:
        video_dir.mkdir(parents=True, exist_ok=True)
        out = video_dir / f"{ytstream._video_cache_key(track)}.mp4"
        out.write_bytes(payload)
        return out

    monkeypatch.setattr(ytstream, "fetch_video", fake_fetch_video)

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
        assert st1["video_url"] == f"/api/video/{tid}?q=720"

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
        assert up["ready"] and up["quality"] == 720 and up["upgrading"] and up["video_url"].endswith("q=720")
        for _ in range(100):
            st = c.get(f"/video/{tid}/status?quality=1080").json()
            if st["quality"] == 1080:
                break
            time.sleep(0.05)
        assert st["quality"] == 1080 and not st["upgrading"] and st["video_url"].endswith("q=1080")
        assert c.get(f"/video/{tid}?q=1080").content.endswith(b"1080")
        assert c.get(f"/video/{tid}?q=720").content.endswith(b"720")
        # Asking for 480 with only 720/1080 cached: show the smallest above rather than nothing.
        assert c.get(f"/video/{tid}/status?quality=480").json()["quality"] == 720
        assert calls == [720, 1080]
