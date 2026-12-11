"""Layer 1 Bounded RSI tests: per-genre continuous parameter evolution, bounds, rollback, and plan wiring."""

from __future__ import annotations

from app.brain import evolve, rules
from app.db import Database
from tests.test_api import FakeJev, make_client
from tests.test_rules import track


def test_parameter_evolution_bounds_and_rollback(tmp_path):
    db = Database(tmp_path / "l1.db")
    try:
        # 50 consecutive negative updates must stay strictly inside PARAM_BOUNDS
        for _ in range(50):
            p = evolve.evolve_params(db, "amapiano", -1.0, "long_blend")
        for k, (lo, hi) in evolve.PARAM_BOUNDS.items():
            assert lo <= p[k] <= hi, f"{k}={p[k]} out of bounds [{lo}, {hi}]"
        assert p["bar_scale"] == evolve.PARAM_BOUNDS["bar_scale"][0]
        assert p["vocal_carve_db"] == evolve.PARAM_BOUNDS["vocal_carve_db"][0]

        # Reset and seed a baseline kept window, then drift & roll back
        evolve.reset_params(db)
        evolve.evolve_params(db, "house", 1.0, "long_blend")
        kept_snapshot = evolve.params_for(db, family="house")
        sid = db.new_set("build")
        for _ in range(evolve.WINDOW):
            db.add_feedback(sid, "transition", 1.0, "long_blend", None, "auto: kept")
        v1 = evolve.self_check(db)
        assert v1 is not None and v1["verdict"] == "kept"

        # Now drift parameters badly and trigger a failing window -> rollback restores kept_snapshot
        for _ in range(5):
            evolve.evolve_params(db, "house", -1.0, "long_blend")
        drifted = evolve.params_for(db, family="house")
        assert drifted["bar_scale"] < kept_snapshot["bar_scale"]

        for _ in range(evolve.WINDOW):
            db.add_feedback(sid, "transition", -1.0, "long_blend", None, "auto: miss")
        v2 = evolve.self_check(db)
        assert v2 is not None and v2["verdict"] == "rolled_back"
        restored = evolve.params_for(db, family="house")
        assert restored == kept_snapshot
    finally:
        db.close()


def test_plan_transition_applies_bar_scale_and_emits_mix_params():
    a = track(1, 120, "8A", energy=0.65, genre="house")
    b = track(2, 120, "8A", energy=0.68, genre="house")
    p_short = rules.plan_transition(a, b, "long_blend", mix_style="radio", params={"bar_scale": 0.75, "bass_swap_ratio": 0.42, "vocal_carve_db": -8.0, "echo_feedback": 0.38})
    p_long = rules.plan_transition(a, b, "long_blend", mix_style="radio", params={"bar_scale": 1.50, "bass_swap_ratio": 0.60, "vocal_carve_db": -4.0, "echo_feedback": 0.60})
    assert p_short.bars in (4, 8, 16, 32, 64)
    assert p_long.bars in (4, 8, 16, 32, 64)
    assert p_short.bars < p_long.bars
    assert p_short.mix_params == {"bass_swap_ratio": 0.42, "vocal_carve_db": -8.0, "echo_feedback": 0.38}


def test_layer1_rsi_api_endpoints(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        ids = [t["id"] for t in c.get("/library").json()]
        r0 = c.get("/brain/params")
        assert r0.status_code == 200
        assert "defaults" in r0.json() and "bounds" in r0.json()

        tr0 = c.post("/brain/transition", json={"from_id": ids[0], "to_id": ids[1]}).json()
        assert tr0["mix_params"] is not None
        assert 0.35 <= tr0["mix_params"]["bass_swap_ratio"] <= 0.65

        fb = c.post("/feedback", json={"kind": "transition", "value": -1, "style": "long_blend", "track_id": ids[1]})
        assert fb.status_code == 200
        r1 = c.get("/brain/params").json()
        assert r1["genres"], "feedback should evolve per-genre params"

        rst = c.post("/brain/params/reset")
        assert rst.status_code == 200 and rst.json()["genres"] == {}
