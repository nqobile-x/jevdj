"""Album Listening Mode, Queue Tuner, Daylist Sessions, Likes, and Taste DNA."""

from app.analysis import analyser
from app.brain import rules
from app.db import Database
from tests.test_api import FakeJev, make_client
from tests.test_rules import track


def test_read_album_tags_and_folder_fallback(tmp_path, monkeypatch):
    class Tags(dict):
        tags = True

    monkeypatch.setattr(
        "mutagen.File",
        lambda *_a, **_k: Tags(album=["Kaytranada - BUBBA"], tracknumber=["3/17"], discnumber=["1/1"], date=["2019-12-13"]),
    )
    info = analyser.read_album_tags(str(tmp_path / "03 - 10%.mp3"))
    assert info["album"] == "Kaytranada - BUBBA"
    assert info["track_number"] == 3
    assert info["disc_number"] == 1
    assert info["year"] == 2019

    # Safe folder fallback when album tag is missing on a numbered file inside an album folder
    monkeypatch.setattr("mutagen.File", lambda *_a, **_k: None)
    alb_dir = tmp_path / "Blonde"
    alb_dir.mkdir()
    fb = analyser.read_album_tags(str(alb_dir / "01 - Nikes.mp3"))
    assert fb["album"] == "Blonde" and fb["track_number"] == 1

    # Generic folder names like Music/ are ignored
    music_dir = tmp_path / "Music"
    music_dir.mkdir()
    gen = analyser.read_album_tags(str(music_dir / "01 - Random.mp3"))
    assert gen["album"] == ""


def test_db_albums_likes_and_taste_dna(tmp_path):
    db = Database(tmp_path / "alb.db")
    try:
        for num, title in [(2, "Track Two"), (1, "Track One")]:
            t = track(num, 120, "8A", genre="house")
            t["path"] = f"/tmp/t{num}.mp3"
            t["title"] = title
            t["artist"] = "Artist X"
            t["album"] = "Midnight LP"
            t["track_number"] = num
            t["year"] = 2024
            db.upsert_track({k: v for k, v in t.items() if k != "id"}, 1.0)

        albums = db.list_albums()
        assert len(albums) == 1
        assert albums[0]["title"] == "Midnight LP"
        assert [t["track_number"] for t in albums[0]["tracks"]] == [1, 2]

        tid = albums[0]["tracks"][0]["id"]
        liked = db.toggle_like(tid)
        assert liked is not None and liked["liked"] == 1
        assert tid in db.liked_ids()

        sid = db.new_set("build")
        db.add_history(sid, tid, "long_blend", "rules", "build")
        dna = db.taste_dna()
        assert dna["total_plays"] == 1
        assert dna["liked_count"] == 1
        assert dna["album_count"] == 1
    finally:
        db.close()


def test_album_mode_api_sequential_and_native_tempo(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        db = c.app.state.db
        tracks = db.list_tracks()
        tids = [tracks[0]["id"], tracks[1]["id"]]
        for idx, tid in enumerate(tids, 1):
            db._exec("UPDATE tracks SET album = ?, track_number = ? WHERE id = ?", ("Test LP", idx, tid))

        albs = c.get("/albums").json()
        assert len(albs) == 1 and albs[0]["title"] == "Test LP"

        st = c.post("/album/start", json={"track_ids": tids, "title": "Test LP", "mode": "purist", "crossfade_s": 0.0}).json()
        assert st["active"] is True and st["mode"] == "purist"

        nxt = c.post("/brain/next", json={"current_id": tids[0]}).json()
        assert nxt["track"]["id"] == tids[1]
        assert nxt["source"] == "album"

        tr = c.post("/brain/transition", json={"from_id": tids[0], "to_id": tids[1]}).json()
        assert tr["rate"] == 1.0

        mod = c.post("/album/mode", json={"mode": "party", "crossfade_s": 2.0}).json()
        assert mod["mode"] == "party" and mod["crossfade_s"] == 2.0

        stopped = c.post("/album/stop").json()
        assert stopped["active"] is False


def test_tuner_daylist_and_queue_push(tmp_path):
    t1 = track(1, 120, "8A", energy=0.6)
    t2 = track(2, 120, "8A", energy=0.6)
    assert rules.tuner_bonus(t1, "familiar", {1: 3}, {1}) > rules.tuner_bonus(t2, "familiar", {2: 0}, set())
    assert rules.tuner_bonus(t2, "discovery", {2: 0}, set()) > rules.tuner_bonus(t1, "discovery", {1: 3}, set())
    assert rules.tuner_bonus(t2, "deep_cuts", {2: 0}, set()) > 0

    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        ids = [t["id"] for t in c.get("/library").json()]
        presets = c.get("/sessions/presets").json()
        assert len(presets) >= 4
        started = c.post("/sessions/start", json={"preset_id": "deep_cuts"}).json()
        assert started["tuner"] == "deep_cuts"

        q1 = c.post("/set/queue/push", json={"track_id": ids[1], "position": "next"}).json()
        assert q1["items"][0]["id"] == ids[1]
        q2 = c.post("/set/queue/push", json={"track_id": ids[0], "position": "end"}).json()
        assert q2["items"][-1]["id"] == ids[0]

        liked = c.post(f"/library/{ids[0]}/like").json()
        assert liked["liked"] == 1
        dna = c.get("/taste/dna").json()
        assert dna["liked_count"] >= 1
