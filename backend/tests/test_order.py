"""SMART ORDER: energy arc + smooth neighbours, and the /set/order + /brain/next integration."""

from app.brain import order as smart
from app.brain import rules
from tests.test_api import FakeJev, make_client
from tests.test_rules import track


def _pool():
    # A messy library: mixed keys, tempos and energies, listed in a bad order on purpose.
    spec = [(124, "3B", 0.92), (112, "8A", 0.35), (113, "9A", 0.55), (122, "4B", 0.85), (113, "8A", 0.45),
            (114, "10A", 0.66), (123, "3B", 0.9), (112, "7A", 0.4), (115, "10A", 0.72), (120, "4B", 0.8)]
    return [track(i, bpm, cam, energy=en) for i, (bpm, cam, en) in enumerate(spec, 1)]


def _smooth_pct(seq):
    pairs = list(zip(seq, seq[1:]))
    return sum(rules.transition_smoothness(a, b) >= 2 for a, b in pairs) / len(pairs)


def test_order_uses_every_track_once_and_is_deterministic():
    pool = _pool()
    a = smart.smart_order(pool, "journey")
    b = smart.smart_order(list(reversed(pool)), "journey")
    assert sorted(t["id"] for t in a) == list(range(1, 11))
    assert [t["id"] for t in a] == [t["id"] for t in b]


def test_order_is_smoother_than_the_library_order():
    pool = _pool()
    ordered = smart.smart_order(pool, "journey")
    assert _smooth_pct(ordered) > _smooth_pct(pool)
    assert _smooth_pct(ordered) >= 0.7


def test_journey_groups_high_energy_at_the_peak():
    ordered = smart.smart_order(_pool(), "journey")
    e = [t["energy"] for t in ordered]
    third = len(e) // 3
    # warm-up starts low, the hottest tracks sit together in the back half
    assert sum(e[:third]) / third < sum(e[-2 * third:]) / (2 * third)
    top = sorted(range(len(e)), key=lambda i: -e[i])[:3]
    assert max(top) - min(top) <= 3


def test_build_rises():
    e = [t["energy"] for t in smart.smart_order(_pool(), "build")]
    assert e[0] < e[-1] and sum(e[:3]) < sum(e[-3:])


def test_continues_from_the_live_track():
    pool = _pool()
    live = pool[4]  # 113 BPM, 8A
    ordered = smart.smart_order(pool, "journey", start=live, offset=3, total=13)
    assert live["id"] not in [t["id"] for t in ordered]
    assert rules.transition_smoothness(live, ordered[0]) >= 2


def test_phase_follows_the_arc():
    assert smart.phase_at("journey", 0.05) == "warm-up"
    assert smart.phase_at("journey", 0.7) == "peak"
    assert smart.phase_at("journey", 0.95) == "cool-down"
    assert smart.phase_at("peak", 0.1) == "peak"


def test_peak_starts_with_the_hottest_block():
    e = [t["energy"] for t in smart.smart_order(_pool(), "peak")]
    assert sum(e[:3]) / 3 >= 0.8 and e[0] > e[-1]


def test_api_smart_order_drives_next(tmp_path):
    c, _fake = make_client(tmp_path, FakeJev())
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        st = c.post("/set/order", json={"active": True, "shape": "journey"}).json()
        assert st["active"] and len(st["items"]) == 5 and st["shape"] == "journey"
        plan = [i["id"] for i in st["items"]]

        # Follow the order: each pick is the next unplayed track in the plan.
        cur = None
        for k in range(3):
            r = c.post("/brain/next", json={"current_id": cur}).json()
            assert r["source"] == "order" and r["reason"].startswith("smart order")
            assert r["track"]["id"] == plan[k]
            cur = r["track"]["id"]
            c.post("/history/played", json={"track_id": cur, "transition": None, "source": "order"})

        st = c.get("/set/order").json()
        assert [i["played"] for i in st["items"]][:3] == [True, True, True]

        # SWITCH IT UP still breaks out of the order.
        r = c.post("/brain/next", json={"current_id": cur, "switch": True}).json()
        assert r["source"] != "order"

        # Off: back to the normal brain.
        c.post("/set/order", json={"active": False})
        r = c.post("/brain/next", json={"current_id": cur}).json()
        assert r["source"] in ("jev", "rules")


def test_api_order_replans_after_a_manual_pick(tmp_path):
    c, _fake = make_client(tmp_path, FakeJev())
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        plan = [i["id"] for i in c.post("/set/order", json={"active": True}).json()["items"]]
        manual = plan[-1]  # the listener jumps to the last track
        c.post("/history/played", json={"track_id": manual, "transition": None, "source": "user"})
        r = c.post("/brain/next", json={"current_id": manual}).json()
        assert r["source"] == "order" and r["track"]["id"] != manual
        st = c.get("/set/order").json()
        assert st["items"][0]["id"] == manual  # the plan now flows on from what is playing


def test_api_new_shape_keeps_what_was_played(tmp_path):
    c, _fake = make_client(tmp_path, FakeJev())
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        plan = [i["id"] for i in c.post("/set/order", json={"active": True}).json()["items"]]
        for tid in plan[:2]:
            c.post("/history/played", json={"track_id": tid, "transition": None, "source": "order"})
        st = c.post("/set/order", json={"active": True, "shape": "peak", "current_id": plan[1]}).json()
        assert [i["id"] for i in st["items"]][:2] == plan[:2]
        assert [i["played"] for i in st["items"]][:2] == [True, True]
        r = c.post("/brain/next", json={"current_id": plan[1]}).json()
        assert r["track"]["id"] not in plan[:2] and r["reason"].startswith("smart order 3/")


def test_api_live_track_at_switch_on_is_not_replayed(tmp_path):
    c, _fake = make_client(tmp_path, FakeJev())
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        c.post("/history/played", json={"track_id": 1, "transition": None, "source": "jev"})  # playing before ORDER
        plan = [i["id"] for i in c.post("/set/order", json={"active": True, "current_id": 1}).json()["items"]]
        assert plan[0] == 1
        cur = 1
        for _ in range(4):  # play the rest of the set: track 1 must never come back
            r = c.post("/brain/next", json={"current_id": cur}).json()
            assert r["track"]["id"] != 1
            cur = r["track"]["id"]
            c.post("/history/played", json={"track_id": cur, "transition": None, "source": "order"})


def test_api_rejects_unknown_shape(tmp_path):
    c, _fake = make_client(tmp_path, FakeJev())
    with c:
        assert c.post("/set/order", json={"active": True, "shape": "chaos"}).status_code == 400


def _make_empty_client(tmp_path, fake):
    import os
    from fastapi.testclient import TestClient
    from app.config import load_settings
    from app.main import create_app

    os.environ["NQDJ_DATA_DIR"] = str(tmp_path)
    os.environ["NQDJ_DB"] = str(tmp_path / "t.db")
    s = load_settings()
    s = s.__class__(**{**s.__dict__, "music_dir": tmp_path / "music", "groq_api_key": "", "watch_interval": 0})
    app = create_app(s, jev_client=fake)
    return TestClient(app), app.state.db


def _insert_track(db, idx, bpm, cam, energy=0.6, source=None):
    t = track(idx, bpm, cam, energy=energy)
    t.pop("id")
    t.update(
        path=f"{source or 'local'}:{idx}" if source else f"/music/{idx}.wav",
        key_name="Am",
        key_confidence=1.0,
        first_beat=0.0,
    )
    if source is not None:
        t.update(source=source, source_id=f"{source}_{idx}")
    return db.upsert_track(t, mtime=1.0)


def test_api_order_falls_back_when_only_stream_tracks(tmp_path):
    c, db = _make_empty_client(tmp_path, FakeJev())
    ids = [
        _insert_track(db, 1, 113, "8A", energy=0.4, source="ytmusic"),
        _insert_track(db, 2, 114, "9A", energy=0.6, source="ytmusic"),
        _insert_track(db, 3, 115, "9A", energy=0.8, source="audius"),
    ]
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        st = c.post("/set/order", json={"active": True, "shape": "journey"}).json()
        assert st["active"] is True
        assert st["scope"] == "library"
        assert sorted(i["id"] for i in st["items"]) == sorted(ids)
        r = c.post("/brain/next", json={"current_id": None}).json()
        assert r["source"] == "order"
        assert r["track"]["id"] in ids


def test_api_order_and_brain_next_include_streams_when_current_is_stream(tmp_path):
    c, db = _make_empty_client(tmp_path, FakeJev(fail=True))
    local_1 = _insert_track(db, 1, 140, "2A", energy=0.7, source=None)
    local_2 = _insert_track(db, 2, 142, "2A", energy=0.75, source=None)
    stream_1 = _insert_track(db, 3, 113, "8A", energy=0.5, source="ytmusic")
    stream_2 = _insert_track(db, 4, 113, "8A", energy=0.6, source="ytmusic")

    with c:
        c.post("/set/start", json={"vibe": "auto"})
        # When order is off and current is a stream track, brain_next keeps stream tracks in pool.
        r_brain = c.post("/brain/next", json={"current_id": stream_1}).json()
        assert r_brain["track"]["id"] == stream_2

        # When SMART ORDER is on and current is a stream track, order_pool includes all library tracks.
        st = c.post("/set/order", json={"active": True, "shape": "journey", "current_id": stream_1}).json()
        assert sorted(i["id"] for i in st["items"]) == sorted([local_1, local_2, stream_1, stream_2])
        assert st["items"][0]["id"] == stream_1
        r_order = c.post("/brain/next", json={"current_id": stream_1}).json()
        assert r_order["source"] == "order"
        assert r_order["track"]["id"] == stream_2


def test_shapes_and_resolve_shape_auto():
    from app.brain import order
    from tests.test_rules import track

    assert order.SHAPES == ("auto", "journey", "build", "peak", "wave", "chill")
    pool = [track(i, 114, "8A", energy=e) for i, e in enumerate([0.35, 0.48, 0.55, 0.62, 0.72, 0.85], 1)]

    assert order.resolve_shape("wave", pool) == "wave"
    assert order.resolve_shape("chill", pool) == "chill"
    assert order.resolve_shape("auto", pool, vibe="peak") == "peak"
    assert order.resolve_shape("auto", pool, vibe="build") == "build"
    assert order.resolve_shape("auto", pool, vibe="cool-down") == "chill"
    assert order.resolve_shape("auto", pool, vibe="warm-up") == "journey"
    assert order.resolve_shape("auto", []) == "journey"

    # Late progress overrides hot pool to chill (8 played of 10-track set -> 8/9 >= 0.78)
    hot_pool = [track(i, 126, "9A", energy=0.85) for i in range(1, 5)]
    assert order.resolve_shape("auto", hot_pool[:2], offset=8, total=10) == "chill"

    # Peak triggers from hot start or mostly high-energy pool
    assert order.resolve_shape("auto", pool, start=track(99, 124, "8A", energy=0.82), offset=1, total=10) == "peak"
    assert order.resolve_shape("auto", hot_pool) == "peak"

    # Chill triggers on low-energy crate
    chill_pool = [track(i, 110, "7A", energy=0.35) for i in range(1, 5)]
    assert order.resolve_shape("auto", chill_pool) == "chill"

    # Wave triggers on 8+ track pool with broad spread and both high & low pockets (med > 0.44)
    wave_pool = [track(i, 118, "8A", energy=e) for i, e in enumerate([0.30, 0.35, 0.42, 0.50, 0.52, 0.60, 0.75, 0.82], 1)]
    assert order.resolve_shape("auto", wave_pool) == "wave"

    # Build triggers for short climb from calm opener to >= 0.7
    build_pool = [track(i, 116, "8A", energy=e) for i, e in enumerate([0.50, 0.60, 0.75], 1)]
    assert order.resolve_shape("auto", build_pool, start=track(98, 114, "8A", energy=0.38)) == "build"

    # Balanced fallback returns journey
    mid_pool = [track(i, 115, "8A", energy=e) for i, e in enumerate([0.48, 0.52, 0.56, 0.62], 1)]
    assert order.resolve_shape("auto", mid_pool) == "journey"


def test_wave_and_chill_arcs_and_phases():
    from app.brain import order

    assert order.arc("wave", 0.34) > order.arc("wave", 0.54)
    assert order.arc("wave", 0.81) > order.arc("wave", 0.54)
    assert order.arc("wave", 0.99) < order.arc("wave", 0.81)
    assert order.phase_at("wave", 0.1) == "warm-up"
    assert order.phase_at("wave", 0.2) == "build"
    assert order.phase_at("wave", 0.35) == "peak"
    assert order.phase_at("wave", 0.48) == "cool-down"
    assert order.phase_at("wave", 0.6) == "build"
    assert order.phase_at("wave", 0.75) == "peak"
    assert order.phase_at("wave", 0.9) == "cool-down"

    assert order.arc("chill", 0.0) > order.arc("chill", 0.5) > order.arc("chill", 1.0)
    assert order.phase_at("chill", 0.2) == "warm-up"
    assert order.phase_at("chill", 0.6) == "cool-down"


def test_smart_order_artist_penalty_determinism_and_describe():
    from app.brain import order
    from tests.test_rules import track

    same_energy = [
        {**track(1, 114, "8A", energy=0.6), "artist": "Kabza"},
        {**track(2, 114, "8A", energy=0.6), "artist": "Kabza"},
        {**track(3, 114, "8A", energy=0.6), "artist": "Tyla"},
        {**track(4, 114, "8A", energy=0.6), "artist": "Tyla"},
    ]
    out = order.smart_order(same_energy, "journey")
    artists = [t["artist"] for t in out]
    assert all(artists[i] != artists[i + 1] for i in range(len(artists) - 1))
    assert [t["id"] for t in order.smart_order(list(reversed(same_energy)), "journey")] == [t["id"] for t in out]

    cur = {**track(10, 113, "8A", energy=0.5), "artist": "Opener"}
    info = order.describe(out, start=cur, shape="wave", offset=1, total=5)
    assert len(info["steps"]) == 4
    assert {"id", "energy", "target_energy", "phase", "smooth", "key_dist", "bpm_delta"} <= info["steps"][0].keys()
    assert info["smooth_pct"] == 100
    assert info["harmonic_pct"] == 100
    assert info["duration_s"] > 0


def test_api_order_auto_pin_next_and_vibe_rebuild(tmp_path):
    from tests.test_api import FakeJev, make_client

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        st = c.post("/set/order", json={"active": True, "current_id": 1}).json()
        assert st["active"] is True and st["shape"] == "auto"
        assert st["resolved_shape"] in ("journey", "build", "peak", "wave", "chill")
        assert st["harmonic_pct"] is not None and st["duration_s"] > 0
        assert {"target_energy", "phase", "key_dist", "bpm_delta"} <= st["items"][0].keys()

        nxt = c.post("/brain/next", json={"current_id": 1}).json()
        assert nxt["source"] == "order"
        assert f"(auto->{st['resolved_shape']}" in nxt["reason"]

        c.post("/set/vibe", json={"vibe": "peak"})
        st_vibe = c.get("/set/order").json()
        assert st_vibe["resolved_shape"] == "peak"

        pinned = c.post("/set/order", json={"active": True, "shape": "journey", "current_id": 1, "pin_next_id": 4}).json()
        assert [i["id"] for i in pinned["items"][:2]] == [1, 4]
        nxt_pin = c.post("/brain/next", json={"current_id": 1}).json()
        assert nxt_pin["track"]["id"] == 4


def test_api_pin_next_ignores_pre_order_history_when_idle(tmp_path):
    from tests.test_api import FakeJev, make_client

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        c.post("/set/start", json={"vibe": "auto"})
        c.post("/history/played", json={"track_id": 1, "transition": None, "source": "jev"})
        st = c.post("/set/order", json={"active": True, "current_id": None, "pin_next_id": 4}).json()
        assert st["items"][0]["id"] == 4
        assert st["items"][0]["played"] is False


def test_smart_order_deduplicates_same_song_reuploads():
    t1 = {**track(1, 123, "11A", energy=0.6), "title": "Trap En Los", "artist": "Black Motion, Nokwazi"}
    t2 = {**track(2, 123, "11A", energy=0.6), "title": "Black Motion   Trap en los Official Audio ft  Nokwazi", "artist": "DV8"}
    t3 = {**track(3, 123, "9A", energy=0.62), "title": "Joy Joy ft. Brenden Praise", "artist": "Black Motion"}
    t4 = {**track(4, 123, "9A", energy=0.62), "title": "Black Motion", "artist": "Joy Joy (ft. Brenden Praise) [Official Video]"}
    t5 = {**track(5, 123, "11A", energy=0.64), "title": "Imali ft. Nokwazi", "artist": "Black Motion"}

    ordered = smart.smart_order([t2, t3, t4, t5], shape="journey", start=t1)
    ids = [t["id"] for t in ordered]
    assert 2 not in ids
    assert len(set(ids) & {3, 4}) == 1
    assert 5 in ids


def test_api_order_blocks_full_set_history_over_30_and_duplicate_uploads(tmp_path):
    c, db = _make_empty_client(tmp_path, FakeJev(fail=True))
    track_ids = []
    for i in range(1, 36):
        t = track(i, 118 + (i % 4), "8A", energy=0.45 + 0.01 * (i % 35))
        t.pop("id")
        t.update(title=f"Unique Song {i}", artist=f"Artist {i}", path=f"/music/u{i}.wav", key_name="Am", key_confidence=1.0, first_beat=0.0)
        track_ids.append(db.upsert_track(t, mtime=1.0))

    dup1 = {**track(200, 120, "8A", energy=0.6), "title": "Trap En Los", "artist": "Black Motion", "path": "/music/trap1.wav", "key_name": "Am", "key_confidence": 1.0, "first_beat": 0.0}
    dup2 = {**track(201, 120, "8A", energy=0.6), "title": "Black Motion   Trap en los Official Audio", "artist": "Uploader", "path": "/music/trap2.wav", "key_name": "Am", "key_confidence": 1.0, "first_beat": 0.0}
    dup1.pop("id")
    dup2.pop("id")
    dup1_id = db.upsert_track(dup1, mtime=1.0)
    dup2_id = db.upsert_track(dup2, mtime=1.0)

    with c:
        c.post("/set/start", json={"vibe": "auto"})
        cur = track_ids[0]
        c.post("/history/played", json={"track_id": cur, "transition": None, "source": "jev"})
        c.post("/set/order", json={"active": True, "shape": "journey", "current_id": cur})

        seen_ids = [cur]
        seen_tracks = [db.get_track(cur)]
        for _ in range(35):
            r = c.post("/brain/next", json={"current_id": cur, "history": seen_ids}).json()
            nxt = r["track"]
            assert nxt["id"] not in seen_ids, f"Repeated track_id {nxt['id']} after {len(seen_ids)} plays"
            assert not any(rules.same_song(nxt, prev) for prev in seen_tracks), f"Repeated song {nxt['title']}"
            seen_ids.append(nxt["id"])
            seen_tracks.append(nxt)
            c.post("/history/played", json={"track_id": nxt["id"], "transition": None, "source": r["source"]})
            cur = nxt["id"]

        assert len(set(seen_ids) & {dup1_id, dup2_id}) <= 1


def test_api_radio_exhausted_falls_back_to_crate_before_repeating(tmp_path, monkeypatch):
    import time
    import app.sources.audius as audius

    monkeypatch.setattr(audius, "search", lambda q, limit=40, m=90: [{"id": i, "title": f"Station {i}"} for i in ("s1", "s2")])
    monkeypatch.setattr(audius, "track", lambda tid: {"id": tid, "title": f"Station Song {tid}", "artist": "Station Artist", "genre": "amapiano", "permalink": None, "artwork": None})

    counter = {"n": 0}

    def fake_fetch(tid, cache_dir):
        cache_dir.mkdir(parents=True, exist_ok=True)
        f = cache_dir / f"{tid}.mp3"
        f.write_bytes(b"x")
        return f

    def fake_analyse(_path):
        counter["n"] += 1
        t = track(100 + counter["n"], 114, "8A")
        t.pop("id")
        t.update(key_name="Am", key_confidence=1.0, first_beat=0.0, genre="amapiano")

        class A:
            def to_dict(self):
                return dict(t)

        return A()

    monkeypatch.setattr(audius, "fetch", fake_fetch)
    monkeypatch.setattr("app.analysis.analyser.analyse_file", fake_analyse)

    c, db = _make_empty_client(tmp_path, FakeJev(fail=True))
    crate_ids = []
    for i in range(1, 4):
        t = track(i, 114, "8A", energy=0.5 + 0.05 * i)
        t.pop("id")
        t.update(title=f"Crate Song {i}", artist=f"Crate Artist {i}", path=f"/music/crate{i}.wav", key_name="Am", key_confidence=1.0, first_beat=0.0)
        crate_ids.append(db.upsert_track(t, mtime=1.0))

    with c:
        c.post("/set/start", json={"vibe": "auto"})
        c.post("/radio/start", json={"query": "amapiano"})
        deadline = time.time() + 10
        while time.time() < deadline and c.get("/radio").json()["ready"] < 2:
            time.sleep(0.05)
        station_ids = list(db.source_ids("audius").values())
        assert len(station_ids) == 2

        c.post("/set/order", json={"active": True, "shape": "journey", "current_id": station_ids[0]})
        c.post("/history/played", json={"track_id": station_ids[0], "transition": None, "source": "order"})

        # Play 2nd station track
        r1 = c.post("/brain/next", json={"current_id": station_ids[0]}).json()
        assert r1["track"]["id"] == station_ids[1]
        c.post("/history/played", json={"track_id": station_ids[1], "transition": None, "source": "order"})

        # Station exhausted: must pick an unplayed crate track rather than repeating station_ids[0]
        r2 = c.post("/brain/next", json={"current_id": station_ids[1], "history": station_ids}).json()
        assert r2["track"]["id"] in crate_ids
        assert r2["track"]["id"] not in station_ids


