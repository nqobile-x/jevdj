"""Global open-format craft, new transition styles, rollercoaster wave, BPM airlock, and unbiased training."""

from app.brain import genres, rules
from app.db import Database
from tests.test_rules import track


def test_expanded_global_genres_and_title_safety():
    expected = [
        ("Jersey Club", "jersey club"),
        ("Drift Phonk", "phonk"),
        ("Lo-Fi", "lo-fi"),
        ("Ambient", "ambient"),
        ("Nu Disco", "disco"),
        ("Psytrance", "psytrance"),
        ("Bhangra", "desi"),
        ("Arabic Pop", "arabic"),
        ("Orchestral", "classical"),
    ]
    for tag, fam in expected:
        prof = genres.profile_for_genre(tag)
        assert prof is not None and prof.family == fam, tag

    # Everyday words in song titles must not falsely trigger genre detection
    assert genres.genre_in_text("Film Score Memories", title=True) is None
    assert genres.genre_in_text("Disco Inferno Night", title=True) is None
    assert genres.genre_in_text("Psytrance Odyssey", title=True) == "psytrance"


def test_loop_out_and_breakdown_bridge_plans():
    a = track(1, 124, "8A", genre="r&b", bars=44)
    b = track(2, 124, "8A", genre="r&b", bars=64)
    a["outro_start"] = a["downbeats"][38]
    plan_loop = rules.plan_transition(a, b, "loop_out", shift_vocals=False, mix_style="radio")
    assert plan_loop.loop is not None
    assert plan_loop.loop["bars"] >= 2
    assert any("loop out" in n for n in plan_loop.notes)

    t1 = track(3, 138, "8A", genre="psytrance", bars=120)
    t2 = track(4, 138, "8A", genre="psytrance", bars=120)
    t2["energy_bars"] = [0.3] * 24 + [0.95] * 32 + [0.5] * 64
    plan_bb = rules.plan_transition(t1, t2, "breakdown_bridge", shift_vocals=False, mix_style="radio")
    assert plan_bb.style == "breakdown_bridge"
    assert any("breakdown bridge" in n for n in plan_bb.notes)


def test_rollercoaster_breather_dip_after_peak_streak():
    cur = track(1, 126, "8A", energy=0.85)
    normal = rules.target_energy(cur, "peak", recent_energies=[0.6, 0.7, 0.85])
    breather = rules.target_energy(cur, "peak", recent_energies=[0.8, 0.84, 0.88])
    assert breather < normal - 0.08
    assert breather >= 0.50


def test_bpm_airlock_rewards_stepping_stone():
    cur = track(1, 90, "8A", genre="hip hop")
    bridge = track(2, 99, "8A", genre="afrobeats")   # +10% toward 120 BPM
    flat = track(3, 89, "8A", genre="hip hop")       # moves away from 120 BPM
    assert rules.bpm_airlock_bonus(cur, bridge, target_bpm=120.0) > 0
    assert rules.bpm_airlock_bonus(cur, flat, target_bpm=120.0) == 0.0


def test_unbiased_sampler_and_prelisten_training(tmp_path):
    db = Database(tmp_path / "unbiased.db")
    try:
        # Pure rock + hip hop crate should NOT seed log_drum
        t1 = track(1, 120, "8A", genre="rock")
        t1["path"] = "/tmp/rock1.mp3"
        t2 = track(2, 92, "8A", genre="hip hop")
        t2["path"] = "/tmp/rap1.mp3"
        db.upsert_track({k: v for k, v in t1.items() if k != "id"}, 1.0)
        db.upsert_track({k: v for k, v in t2.items() if k != "id"}, 1.0)
        res = db.train_sampler()
        assert "log_drum" not in res["learned_sampler"]

        # EARS prelisten high score feeds train_crate_profile()
        db.log_decision({"set_id": None, "kind": "prelisten", "source": "rules", "answer": "breakdown_bridge scored 8.8/10", "confidence": 0.88})
        db.log_decision({"set_id": None, "kind": "prelisten", "source": "rules", "answer": "breakdown_bridge scored 9.0/10", "confidence": 0.90})
        prof = db.train_crate_profile()
        assert "breakdown_bridge" in prof["trained_styles"]
    finally:
        db.close()
