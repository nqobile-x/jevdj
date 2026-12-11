"""Layer 1 Bounded RSI tests: per-genre continuous parameter evolution, bounds, rollback, and plan wiring."""

from __future__ import annotations

import pytest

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


def test_layer2_ears_acoustic_feedback_and_rollback(tmp_path):
    db = Database(tmp_path / "l2.db")
    try:
        sid = db.new_set("build")
        # 1. Vocal clash + bass mud + beat drift -> deepens carve, moves bass swap earlier, tightens bars
        res1 = evolve.learn_from_ears(
            db,
            family="amapiano",
            style="long_blend",
            score=4.5,
            issues=["vocal clash on overlap", "bass mud in low end"],
            beat_error_ms=34.0,
            switched_from="filter_fade",
            set_id=sid,
        )
        p1 = res1["params"]
        assert p1["vocal_carve_db"] < evolve.DEFAULT_PARAMS["vocal_carve_db"]
        assert p1["bass_swap_ratio"] < evolve.DEFAULT_PARAMS["bass_swap_ratio"]
        assert p1["bar_scale"] < evolve.DEFAULT_PARAMS["bar_scale"]
        assert res1["ears"]["checks"] == 1
        assert res1["ears"]["switches"] == 1

        # Verify switched_from logged a rollback-safe auto feedback signal
        sigs = db.transition_signals()
        assert any(r["style"] == "filter_fade" and str(r.get("note", "")).startswith("auto: ears") for r in sigs)
        # ...but the DJ's own verdicts never count as evidence in a self-check window
        assert not any(str(r.get("note", "")).startswith("auto: ears") for r in db.transition_signals(scored_only=True))

        # 2. Clean acoustic check -> reinforces & logs positive auto: ears clean
        res2 = evolve.learn_from_ears(
            db,
            family="amapiano",
            style="log_drum_swap",
            score=9.1,
            issues=[],
            beat_error_ms=4.2,
            set_id=sid,
        )
        assert res2["ears"]["checks"] == 2
        assert res2["ears"]["avg_score"] == 6.8
        assert any(r["style"] == "log_drum_swap" and r["value"] > 0 for r in db.transition_signals())

        # 3. forget_self_learning wipes EARS auto signals and stats while keeping human ratings
        db.add_feedback(sid, "transition", 1.0, "long_blend", None, "listener fire")
        db.forget_self_learning()
        assert evolve.ears_stats(db)["checks"] == 0
        rem = db.transition_signals()
        assert len(rem) == 1 and rem[0]["note"] == "listener fire"
    finally:
        db.close()


def test_layer2_prelisten_endpoint_updates_evolution(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        ids = [t["id"] for t in c.get("/library").json()]
        r = c.post("/brain/prelisten", json={
            "score": 4.2,
            "style": "long_blend",
            "issues": ["vocal clash", "echo tail"],
            "fixes": [],
            "beat_error_ms": 30.0,
            "switched_from": "filter_fade",
            "from_id": ids[0],
            "to_id": ids[1],
            "key_consonance": -0.25,
        })
        assert r.status_code == 200
        body = r.json()
        assert "decision_id" in body and "ears_learning" in body
        assert body["ears_learning"]["ears"]["checks"] == 1

        evo = c.get("/brain/evolution").json()
        assert evo["ears"]["checks"] == 1
        assert evo["ears"]["switches"] == 1
        assert evo["params"]



def test_ears_self_grades_cannot_keep_their_own_tuning(tmp_path):
    """A full window of clean EARS verdicts must not close a self-check: only real mixes count."""
    db = Database(tmp_path / "self.db")
    try:
        sid = db.new_set("build")
        for _ in range(evolve.WINDOW * 2):
            evolve.learn_from_ears(db, "amapiano", "long_blend", 9.5, issues=[], set_id=sid)
        assert evolve.self_check(db) is None
    finally:
        db.close()


@pytest.mark.parametrize("bad", [
    {"score": float("nan")}, {"score": 11}, {"score": -1}, {"style": "x" * 41},
    {"issues": ["x"] * 21}, {"issues": ["x" * 201]}, {"beat_error_ms": 1e9}, {"key_consonance": 3},
    {"render_ms": -5}, {"to_id": 0},
])
def test_prelisten_rejects_out_of_range_input(tmp_path, bad):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        body = {"score": 7.0, "style": "long_blend", "issues": [], "fixes": [], "beat_error_ms": None, **bad}
        r = c.post("/brain/prelisten", content=__import__("json").dumps(body, allow_nan=True),
                   headers={"content-type": "application/json"})
        assert r.status_code == 422
        assert c.get("/brain/evolution").json()["ears"]["checks"] == 0
