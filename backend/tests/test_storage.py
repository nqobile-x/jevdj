"""Everything the DJ saves stays under one limit, and nothing in use or loved is cleared."""

import os
import time

from app.analysis import storage

MB = 1024 ** 2


def _file(path, size, age_s=9000):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    t = time.time() - age_s
    os.utime(path, (t, t))
    return path


def _song(base, tid, size, **extra):
    p = _file(base / "streams" / f"{tid}.webm", size)
    return {"id": tid, "path": str(p), "liked": False, **extra}


def test_clears_least_recently_played_songs_and_hides_them(tmp_path):
    songs = [_song(tmp_path, i, MB) for i in range(1, 6)]
    hidden = []
    played = {1: 500.0, 2: 100.0, 3: 400.0, 4: 300.0, 5: 200.0}
    storage.prune_streams(tmp_path / "streams", 3 * MB, songs, played, set(), hidden.append, 0)
    assert hidden == [2, 5]
    assert sorted(p.stem for p in (tmp_path / "streams").iterdir()) == ["1", "3", "4"]


def test_hearted_and_playing_songs_are_never_cleared(tmp_path):
    songs = [_song(tmp_path, 1, MB, liked=True), _song(tmp_path, 2, MB), _song(tmp_path, 3, MB)]
    hidden = []
    storage.prune_streams(tmp_path / "streams", 0, songs, {}, {2}, hidden.append, 0)
    assert hidden == [3]


def test_the_whole_folder_ends_under_the_limit(tmp_path):
    songs = [_song(tmp_path, i, MB) for i in range(1, 9)]
    for i in range(6):
        _file(tmp_path / "videos" / f"v{i}.mp4", MB)
    own = _file(tmp_path / "originals" / "my own song.mp3", 5 * MB)
    storage.enforce(tmp_path, 6 * MB / storage.GB, 3.0, songs, {}, set(), lambda _i: None)
    assert sum(storage.usage(tmp_path).values()) <= 6 * MB
    assert own.exists()  # only what the DJ fetched is ever cleared


def test_storage_is_reported(tmp_path):
    from tests.test_api import FakeJev, make_client

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r = c.get("/storage").json()
    assert r["limit_gb"] == 3.0 and set(r["mb"]) >= {"streams", "videos"}


def test_a_virus_scan_does_not_shield_old_videos(tmp_path):
    import os
    import time

    from app.analysis import flac_cache

    old = time.time() - 9 * 86400
    for name in ("scanned.mp4", "watched.mp4"):
        (tmp_path / name).write_bytes(b"x" * 1000)
        os.utime(tmp_path / name, (time.time(), old))  # read a moment ago, saved long ago
    flac_cache.touch(tmp_path / "watched.mp4")
    storage.prune_videos(tmp_path, 0)
    assert [p.name for p in tmp_path.iterdir()] == ["watched.mp4"]
