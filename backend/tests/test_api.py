"""API and Jev brain tests with a fake Jev client (no network)."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from tests.test_rules import track


class FakeJev:
    """Mimics TypeSafeClient.system_one. Picks the last choice label with a set confidence."""

    def __init__(self, confidence=0.9, fail=False, vocal=0.2):
        self.confidence = confidence
        self.fail = fail
        self.vocal = vocal
        self.calls = []

    def system_one(self, state, questions):
        self.calls.append((state, questions))
        if self.fail:
            raise ConnectionError("offline")
        choices, scores, nouls = {}, {}, {}
        for name, q in questions.items():
            if q["type"] == "choice":
                labels = list(q["criteria"])
                pick = labels[-1]
                rest = (1 - self.confidence) / max(len(labels) - 1, 1)
                choices[name] = SimpleNamespace(choice=pick, confidence=self.confidence,
                                                probabilities={l: (self.confidence if l == pick else rest) for l in labels})
            elif q["type"] == "score":
                n = len(q["criteria"])
                scores[name] = SimpleNamespace(score=1.8, confidence=self.confidence,
                                               probabilities={i: 1 / n for i in range(n)})
            else:
                nouls[name] = SimpleNamespace(noul=self.vocal)
        return SimpleNamespace(choices=choices, scores=scores, nouls=nouls)

    def close(self):
        pass


def make_client(tmp_path, fake):
    import os

    os.environ["NQDJ_DATA_DIR"] = str(tmp_path)
    os.environ["NQDJ_DB"] = str(tmp_path / "t.db")
    s = load_settings()
    s = s.__class__(**{**s.__dict__, "music_dir": tmp_path / "music", "groq_api_key": "", "watch_interval": 0})
    app = create_app(s, jev_client=fake)
    db = app.state.db
    for i, (bpm, cam, en) in enumerate([(113, "8A", 0.5), (114, "9A", 0.6), (113, "8B", 0.55), (112, "7A", 0.62), (124, "3B", 0.8)], 1):
        t = track(i, bpm, cam, energy=en)
        t.pop("id")
        t.update(path=str(tmp_path / f"{i}.wav"), key_name="x", key_confidence=1.0, first_beat=0.0)
        db.upsert_track(t, mtime=1.0)
    return TestClient(app), fake


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path, FakeJev())[0] as c:
        yield c


def test_library_lists_tracks(client):
    lib = client.get("/library").json()
    assert len(lib) == 5 and {"bpm", "camelot", "energy"} <= lib[0].keys()
    assert "downbeats" in client.get(f"/library/{lib[0]['id']}").json()


def test_next_uses_jev_and_scores_top3(tmp_path):
    c, fake = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        c.post("/set/start", json={"vibe": "build"})
        r = c.post("/brain/next", json={"current_id": 1}).json()
        assert r["source"] == "jev" and r["confidence"] == 0.9
        assert r["track"]["id"] != 1
        kinds = [d["kind"] for d in c.get("/decisions").json()]
        assert "next_track" in kinds and "smoothness" in kinds


def test_low_confidence_falls_back_to_rules(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.3))
    with c:
        r = c.post("/brain/next", json={"current_id": 1}).json()
        assert r["source"] == "rules" and "confidence 0.30" in r["fallback"]
        sources = {d["source"] for d in c.get("/decisions").json()}
        assert sources == {"jev", "rules"}  # the unsure Jev answer is still logged


def test_offline_falls_back(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(fail=True))
    with c:
        r = c.post("/brain/next", json={"current_id": 1}).json()
        assert r["source"] == "rules" and "unavailable" in r["fallback"]
        t = c.post("/brain/transition", json={"from_id": 1, "to_id": 2}).json()
        from app.brain.rules import TRANSITION_BARS
        assert t["source"] == "rules" and t["style"] in TRANSITION_BARS


def test_transition_vocal_noul_shifts(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9, vocal=0.9))
    with c:
        t = c.post("/brain/transition", json={"from_id": 1, "to_id": 2}).json()
        assert t["source"] == "jev"
        assert t["style"] in ("long_blend", "filter_fade", "wash_out", "tease", "chop", "quick_cut", "double_drop",
                              "drum_bridge", "smart_transition", "log_drum_swap", "smart_fade", "echo_out")
        kinds = [d["kind"] for d in c.get("/decisions").json()]
        assert "vocal_check" in kinds


def test_history_export_and_overrides(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        c.post("/history/played", json={"track_id": 1})
        c.post("/history/played", json={"track_id": 2, "transition": "long_blend", "source": "jev"})
        c.post("/brain/override", json={"action": "veto", "track_id": 3})
        txt = c.get("/history/export?format=txt").text
        assert "01." in txt and "via long_blend" in txt
        js = c.get("/history/export?format=json").json()
        assert len(js["tracks"]) == 2
        r = c.post("/brain/next", json={"current_id": 2, "history": [1, 2]}).json()
        assert r["track"]["id"] not in (1, 2)


def test_phase_score_every_five_tracks(tmp_path):
    c, fake = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        for tid in (1, 2, 3, 4, 5):
            c.post("/history/played", json={"track_id": tid})
        r = c.post("/brain/next", json={"current_id": 5}).json()
        assert r["phase"] == "peak"  # fake expected score 1.8 rounds to 2
        assert any(d["kind"] == "set_phase" for d in c.get("/decisions").json())


def test_switch_it_up_and_taste(tmp_path):
    c, fake = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        c.post("/set/start", json={"vibe": "build"})
        c.post("/history/played", json={"track_id": 1})
        r = c.post("/brain/next", json={"current_id": 1, "switch": True}).json()
        assert r["track"]["id"] != 1
        state, questions = fake.calls[0]
        assert "switch it up" in questions["next"]["instructions"]
        assert "favourite genres: amapiano" in state["listener_taste"]
        v = c.post("/voice/line", json={"next_id": 2, "mode": "intro"}).json()
        assert v["text"] and v["source"] == "template"


def test_brain_train_and_crate_profile(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        res = c.post("/brain/train").json()
        assert res["ok"] is True
        prof = res["profile"]
        assert prof["total_tracks"] == 5
        assert prof["local_tracks"] == 5
        assert prof["smooth_pair_pct"] > 0
        assert len(prof["bpm_clusters"]) >= 1
        assert len(prof["top_keys"]) >= 1
        assert len(prof["top_pairs"]) >= 1
        lrn = c.get("/learning").json()
        assert "profile" in lrn and lrn["profile"]["total_tracks"] == 5
        assert any(d["kind"] == "training" for d in c.get("/decisions").json())


def test_delete_library_track(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        st = c.post("/set/order", json={"active": True, "shape": "journey"}).json()
        assert len(st["items"]) == 5

        r = c.delete("/library/2")
        assert r.status_code == 200
        assert r.json() == {"ok": True, "deleted_id": 2, "count": 4}

        lib = c.get("/library").json()
        assert len(lib) == 4
        assert all(t["id"] != 2 for t in lib)
        assert c.get("/library/2").status_code == 404

        order_after = c.get("/set/order").json()
        assert len(order_after["items"]) == 4
        assert all(i["id"] != 2 for i in order_after["items"])

        assert c.delete("/library/2").status_code == 404
        assert c.delete("/library/999").status_code == 404


def test_startup_genre_backfill_single_batch(tmp_path):
    import os
    from app.db import Database

    os.environ["NQDJ_DATA_DIR"] = str(tmp_path)
    os.environ["NQDJ_DB"] = str(tmp_path / "t.db")
    s = load_settings()
    s = s.__class__(**{**s.__dict__, "music_dir": tmp_path / "music", "groq_api_key": "", "watch_interval": 0})
    app = create_app(s, jev_client=FakeJev())
    db = app.state.db

    ids = []
    for i, genre in enumerate(["", "youtube", "unknown", "deep house"], 1):
        t = track(i, 113, "8A", energy=0.6, genre=genre)
        t.pop("id")
        t.update(path=str(tmp_path / f"{i}.wav"), key_name="Am", key_confidence=1.0, first_beat=0.0)
        ids.append(db.upsert_track(t, mtime=1.0))

    exec_genre_sql = []
    orig_exec = db._exec

    def spy_exec(sql, params=()):
        if "UPDATE tracks SET genre" in sql:
            exec_genre_sql.append((sql, params))
        return orig_exec(sql, params)

    db._exec = spy_exec

    batch_calls = []
    orig_update_genres = getattr(Database, "update_genres", None)
    if orig_update_genres is not None:
        def spy_update(self, updates):
            batch_calls.append(list(updates))
            return orig_update_genres(self, updates)
        db.update_genres = spy_update.__get__(db, Database)

    with TestClient(app) as c:
        lib = {t["id"]: t for t in c.get("/library").json()}
        assert lib[ids[0]]["genre"] not in ("", "youtube", "unknown")
        assert lib[ids[1]]["genre"] not in ("", "youtube", "unknown")
        assert lib[ids[2]]["genre"] not in ("", "youtube", "unknown")
        assert lib[ids[3]]["genre"] == "deep house"
        assert len(exec_genre_sql) == 0
        assert len(batch_calls) == 1 and len(batch_calls[0]) == 3


def test_delete_local_track_survives_rescan_and_export(tmp_path):
    """A removed local file must not come back on the next scan, and the set export must still work."""
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/set/start", json={"vibe": "auto"})
        c.post("/history/played", json={"track_id": 2, "transition": None, "source": "rules"})
        c.post("/history/played", json={"track_id": 3, "transition": "long_blend", "source": "rules"})
        assert c.delete("/library/2").status_code == 200
        # The row is hidden, not gone: the folder scan still knows the file and leaves it alone.
        assert str(tmp_path / "2.wav") in db.cached_mtimes()
        assert all(t["id"] != 2 for t in db.get_tracks_full())
        assert c.get("/audio/2").status_code == 404
        txt = c.get("/history/export?format=txt")
        assert txt.status_code == 200 and "NQ DJ set" in txt.text
        assert c.get("/history/export?format=json").status_code == 200
        # A fresh analysis of the file (forced scan / changed file) brings it back.
        t = track(2, 114, "9A", energy=0.6)
        t.pop("id")
        t.update(path=str(tmp_path / "2.wav"), key_name="x", key_confidence=1.0, first_beat=0.0)
        assert db.upsert_track(t, mtime=2.0) == 2
        assert c.get("/library/2").status_code == 200


def test_export_survives_deleted_online_track(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        t = track(9, 113, "8A", energy=0.5)
        t.pop("id")
        t.update(path="audius:abc", key_name="x", key_confidence=1.0, first_beat=0.0, source="audius", source_id="abc")
        tid = db.upsert_track(t, mtime=0.0)
        c.post("/set/start", json={"vibe": "auto"})
        c.post("/history/played", json={"track_id": tid, "transition": None, "source": "rules"})
        assert c.delete(f"/library/{tid}").status_code == 200
        assert tid not in db.source_ids("audius").values()
        r = c.get("/history/export?format=txt")
        assert r.status_code == 200 and "removed track" in r.text


def test_api_prefix_and_ui_are_served(tmp_path):
    """Desktop app mode: one port serves the built UI at / and the API under /api."""
    import os

    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<html><title>NQ DJ</title></html>", encoding="utf-8")
    os.environ["NQDJ_DATA_DIR"] = str(tmp_path)
    os.environ["NQDJ_DB"] = str(tmp_path / "t.db")
    s = load_settings()
    s = s.__class__(**{**s.__dict__, "music_dir": tmp_path / "music", "groq_api_key": "", "watch_interval": 0,
                       "frontend_dir": ui})
    with TestClient(create_app(s, jev_client=FakeJev())) as c:
        assert c.get("/api/health").json()["app"] == "NQ DJ"
        assert c.get("/health").json()["ok"] is True
        assert "NQ DJ" in c.get("/").text
        assert c.get("/api/library").json() == []
        with c.websocket_connect("/api/events") as ws:
            assert ws.receive_json()["type"] == "hello"


def test_database_close_waits_for_running_queries(tmp_path):
    """Closing while a worker thread is querying used to crash the interpreter (access violation)."""
    import sqlite3
    import threading

    from app.db import Database

    db = Database(tmp_path / "race.db")
    errors: list[BaseException] = []

    def hammer():
        try:
            for _ in range(20000):
                db.cached_mtimes()
        except sqlite3.ProgrammingError:
            pass  # closed underneath us: the clean, expected way to stop
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    workers = [threading.Thread(target=hammer) for _ in range(4)]
    for w in workers:
        w.start()
    db.close()
    for w in workers:
        w.join(10)
    assert not errors and db.closed
    db.close()  # idempotent


def test_same_artist_is_only_a_tie_breaker():
    from app.brain import rules

    cur = {**track(1, 113, "8A", energy=0.5), "artist": "Kabza"}
    same = {**track(2, 113, "8A", energy=0.55), "artist": "kabza "}
    other = {**track(3, 113, "8A", energy=0.55), "artist": "Kelvin Momo"}
    clash = {**track(4, 113, "2B", energy=0.55), "artist": "Kelvin Momo"}
    assert rules.pick_next(cur, [same, other], "build")["id"] == 3
    assert rules.pick_next(cur, [same, clash], "build")["id"] == 2  # a key clash is still worse


def test_hot_cues_persistence_and_loudness_db(client):
    c = client
    db = c.app.state.db
    tracks = c.get("/library").json()
    tid = tracks[0]["id"]

    res = c.post(f"/library/{tid}/cues", json={"hot_cues": [12.345, 48.0, None, 190.5]})
    assert res.status_code == 200
    body = res.json()
    assert body["hot_cues"] == [12.345, 48.0, None, 190.5]

    reloaded = c.get(f"/library/{tid}").json()
    assert reloaded["hot_cues"] == [12.345, 48.0, None, 190.5]

    assert c.post("/library/999999/cues", json={"hot_cues": [1.0, None, None, None]}).status_code == 404

    tid2 = tracks[1]["id"]
    db._exec("UPDATE tracks SET loudness_db = ? WHERE id = ?", (-11.25, tid2))
    summary = next(t for t in c.get("/library").json() if t["id"] == tid2)
    assert summary["loudness_db"] == -11.25


def test_order_queue_reorder(client):
    c = client
    tracks = c.get("/library").json()
    ids = [t["id"] for t in tracks[:3]]
    reversed_ids = list(reversed(ids))
    res = c.post("/set/order/queue", json={"ids": reversed_ids})
    assert res.status_code == 200
    body = res.json()
    assert body["active"] is True
    assert [item["id"] for item in body["items"]] == reversed_ids
