"""The DJ trains itself from what the listener does, not only from fire/nah taps:
a mix they skip within seconds counts against that move, a mix they let play counts for it,
and quick skips feed the taste memory."""

from tests.test_api import FakeJev, make_client


def _age_last_play(db, seconds):
    db._exec("UPDATE history SET started_at = started_at - ? WHERE id = (SELECT MAX(id) FROM history)", (seconds,))


def _transition_feedback(db):
    return [dict(r) for r in db._query("SELECT style, value, note FROM feedback WHERE kind = 'transition' AND note LIKE 'auto:%'")]


def test_quick_skip_after_a_mix_counts_against_that_move(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 1})
        c.post("/history/played", json={"track_id": 2, "transition": "long_blend", "source": "rules"})
        before = db.learned_styles().get("long_blend", {}).get("bonus", 0.0)
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        fb = _transition_feedback(db)
        assert len(fb) == 1
        assert fb[0]["style"] == "long_blend" and fb[0]["value"] < 0
        assert db.learned_styles()["long_blend"]["bonus"] < before
        assert db.taste()["skipped"].get(2) == 1


def test_a_late_skip_does_not_blame_the_mix(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "long_blend", "source": "rules"})
        _age_last_play(db, 120)
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        assert not any(f["value"] < 0 for f in _transition_feedback(db))


def test_skipping_some_other_track_does_not_blame_the_live_mix(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "long_blend", "source": "rules"})
        c.post("/brain/override", json={"action": "pick_another", "track_id": 3})
        assert _transition_feedback(db) == []


def test_a_mix_that_plays_through_counts_for_that_move(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        _age_last_play(db, 150)
        c.post("/history/played", json={"track_id": 3, "transition": "quick_cut", "source": "rules"})
        fb = _transition_feedback(db)
        assert [(f["style"], f["value"] > 0) for f in fb] == [("echo_out", True)]


def test_a_skipped_mix_earns_nothing_when_the_next_track_starts(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        _age_last_play(db, 150)
        c.post("/history/played", json={"track_id": 3, "transition": "quick_cut", "source": "rules"})
        assert not any(f["value"] > 0 for f in _transition_feedback(db))


def test_unknown_or_missing_transitions_are_never_learned(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "made_up_move", "source": "rules"})
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        c.post("/history/played", json={"track_id": 3, "transition": None, "source": "rules"})
        _age_last_play(db, 150)
        c.post("/history/played", json={"track_id": 4, "transition": None, "source": "rules"})
        assert _transition_feedback(db) == []


def test_paused_time_does_not_count_as_played_through(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        _age_last_play(db, 200)  # 200 s on the clock, but the booth says it only played 60 s
        c.post("/history/played", json={"track_id": 3, "transition": "quick_cut", "source": "rules",
                                        "prev_played_s": 60, "prev_track_id": 2})
        assert _transition_feedback(db) == []


def test_reported_play_time_without_a_track_still_counts_pauses(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        _age_last_play(db, 200)
        c.post("/history/played", json={"track_id": 3, "transition": "quick_cut", "source": "rules",
                                        "prev_played_s": 60})
        assert _transition_feedback(db) == []


def test_mix_now_pressed_twice_is_one_penalty(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        assert [f["value"] for f in _transition_feedback(db)] == [-0.5]


def test_reported_play_time_about_another_track_earns_nothing(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        _age_last_play(db, 200)
        # A late report about some other track must not credit the mix into track 2.
        c.post("/history/played", json={"track_id": 3, "transition": "quick_cut", "source": "rules",
                                        "prev_played_s": 150, "prev_track_id": 9})
        assert _transition_feedback(db) == []


def test_reported_play_time_cannot_beat_the_clock(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        _age_last_play(db, 30)  # only 30 s have passed, whatever the report says
        c.post("/history/played", json={"track_id": 3, "transition": "quick_cut", "source": "rules",
                                        "prev_played_s": 500, "prev_track_id": 2})
        assert _transition_feedback(db) == []


def test_reported_play_time_for_the_track_on_air_counts(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        _age_last_play(db, 200)
        c.post("/history/played", json={"track_id": 3, "transition": "quick_cut", "source": "rules",
                                        "prev_played_s": 120, "prev_track_id": 2})
        assert [f["value"] for f in _transition_feedback(db)] == [0.2]


def test_simultaneous_mix_now_presses_are_one_penalty(tmp_path):
    import threading
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        go = threading.Barrier(4)

        def press():
            go.wait()
            c.post("/brain/override", json={"action": "mix_now", "track_id": 2})

        threads = [threading.Thread(target=press) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert [f["value"] for f in _transition_feedback(db)] == [-0.5]


def test_clients_cannot_write_the_quick_skip_marker(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "echo_out", "source": "rules"})
        r = c.post("/brain/override", json={"action": "quick_skip", "track_id": 2})
        assert r.status_code == 400
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        assert [f["value"] for f in _transition_feedback(db)] == [-0.5]
