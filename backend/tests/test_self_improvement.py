"""The self-improvement loop: genre-aware move learning, self-checks with rollback, and a reset."""

from app.brain import evolve
from tests.test_api import FakeJev, make_client


def _rate(db, style, value, track_id=1, auto=True):
    db.add_feedback(None, "transition", value, style, track_id, "auto: test" if auto else "listener")


def test_bonus_is_shrunk_and_capped():
    t = evolve.bonus_table([("long_blend", 1.0)] * 50)
    assert t["long_blend"]["bonus"] == 0.5
    one = evolve.bonus_table([("echo_out", -1.0)])
    assert -0.5 < one["echo_out"]["bonus"] < 0


def test_genre_preference_only_counts_once_it_has_enough_ratings():
    overall = {"long_blend": {"up": 1, "down": 0, "n": 1, "bonus": 0.25}}
    few = evolve.blend(overall, evolve.bonus_table([("long_blend", -1.0)]))
    assert few["long_blend"]["bonus"] == 0.25
    many = evolve.blend(overall, evolve.bonus_table([("long_blend", -1.0)] * 6))
    assert many["long_blend"]["bonus"] < 0


def test_a_clearly_worse_window_is_rolled_back():
    assert evolve.judge([1, 1, -1], None)[1] == "kept"
    assert evolve.judge([1, -1, -1, -1], 0.9)[1] == "rolled_back"
    assert evolve.judge([1, 1, 1, -1], 0.9)[1] == "kept"


def test_self_check_keeps_good_learning_and_forgets_a_bad_patch(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        for _ in range(evolve.WINDOW):
            _rate(db, "long_blend", 0.2)
        first = evolve.self_check(db)
        assert first and first["verdict"] == "kept"
        kept_bonus = db.learned_styles()["long_blend"]["bonus"]

        for _ in range(evolve.WINDOW - 1):
            _rate(db, "long_blend", -0.5)
        _rate(db, "echo_out", -1.0, auto=False)  # the listener's own rating
        second = evolve.self_check(db)
        assert second and second["verdict"] == "rolled_back"
        learned = db.learned_styles()
        assert learned["long_blend"]["bonus"] == kept_bonus   # the bad auto patch is forgotten
        assert learned["echo_out"]["down"] == 1.0              # the listener's rating stays
        assert evolve.mode(db) == "cautious"
        assert evolve.learned_for(db, None)[1] == evolve.EXPLORE["cautious"]


def test_no_check_before_a_full_window(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        for _ in range(evolve.WINDOW - 1):
            _rate(db, "long_blend", 0.2)
        assert evolve.self_check(db) is None


def test_explores_more_in_a_new_genre():
    class FakeDB:
        def __init__(self, rows):
            self.rows = rows

        def transition_signals(self, since=None, scored_only=False):
            return self.rows

        def check_stats(self, kept_window=3):
            return {"kept": 0, "rolled_back": 0, "last_verdict": None, "last_end_id": 0, "recent_kept": []}

    amapiano = {"genre": "amapiano", "title": "x"}
    new = FakeDB([])
    assert evolve.learned_for(new, amapiano)[1] == evolve.EXPLORE["learning"]
    known = FakeDB([{"style": "long_blend", "value": 0.2, "note": "auto: x", "genre": "amapiano", "title": "x"}]
                   * evolve.STEADY_AFTER)
    learned, rate = evolve.learned_for(known, amapiano)
    assert rate == evolve.EXPLORE["steady"]
    assert learned["long_blend"]["bonus"] > 0


def test_endpoints_show_status_and_reset_only_self_learning(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/history/played", json={"track_id": 2, "transition": "long_blend", "source": "rules"})
        c.post("/brain/override", json={"action": "mix_now", "track_id": 2})
        c.post("/feedback", json={"kind": "transition", "value": 1, "style": "echo_out"})
        st = c.get("/brain/evolution").json()
        assert st["window"] == {"scored": 2, "size": evolve.WINDOW}
        assert st["mode"] == "steady"

        r = c.post("/brain/evolution/reset").json()
        assert r["window"]["scored"] == 1
        notes = [row["note"] for row in db.transition_signals(scored_only=True)]
        assert not any((n or "").startswith("auto:") for n in notes)


def test_skips_feed_the_self_check(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        for _ in range(evolve.WINDOW):
            c.post("/feedback", json={"kind": "transition", "value": 1, "style": "long_blend"})
        gens = db.recent_checks()
        assert len(gens) == 1 and gens[0]["verdict"] == "kept"


def test_note_less_listener_ratings_survive_a_rollback(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        for _ in range(evolve.WINDOW):
            _rate(db, "long_blend", 0.2)
        evolve.self_check(db)
        for _ in range(evolve.WINDOW - 1):
            _rate(db, "long_blend", -0.5)
        db.add_feedback(None, "transition", -1.0, "echo_out", None, None)  # no note at all
        assert evolve.self_check(db)["verdict"] == "rolled_back"
        assert db.learned_styles()["echo_out"]["down"] == 1.0


def test_a_listener_note_that_looks_automatic_is_kept_as_theirs(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        c.post("/feedback", json={"kind": "transition", "value": -1, "style": "echo_out", "note": "auto: nah"})
        c.post("/brain/evolution/reset")
        assert db.learned_styles()["echo_out"]["down"] == 1.0


def test_counters_cover_every_check_not_one_page(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        for i in range(60):
            db.add_check(i, i + 1, 12, 0.9, "kept", None)
        db.add_check(60, 61, 12, 0.1, "rolled_back", None)
        st = evolve.status(db)
        assert st["generation"] == 60 and st["rollbacks"] == 1 and st["mode"] == "cautious"
        assert abs(st["baseline"] - 0.9) < 1e-9
        assert len(st["history"]) == 8


def test_a_rating_after_the_window_closes_goes_to_the_next_window(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        for _ in range(evolve.WINDOW):
            _rate(db, "long_blend", 0.2)
        evolve.self_check(db)
        _rate(db, "echo_out", 0.2)
        assert evolve.status(db)["window"]["scored"] == 1


def test_training_priors_never_count_as_a_real_mix(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        db.add_feedback(None, "transition", 0.5, "long_blend", None, "EARS prelisten quality prior")
        db.add_feedback(None, "transition", 0.5, "long_blend", None, "crate training prior")
        for _ in range(evolve.WINDOW - 1):
            _rate(db, "long_blend", 0.2)
        assert evolve.self_check(db) is None  # one real mix short of a window
        notes = {r["note"] for r in db.transition_signals()}
        assert {"EARS prelisten quality prior", "crate training prior"} <= notes  # priors still teach style
