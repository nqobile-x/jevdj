"""Addictive booth loops: 3-card drop picker, momentum/streaks, wheel-up reload, and vibe roulette."""

from app.brain import rules
from tests.test_api import FakeJev, make_client
from tests.test_rules import track


def test_pick_three_choices_returns_distinct_curated_cards():
    cur = track(1, 120, "8A", energy=0.55, genre="house")
    lib = [
        track(2, 120, "8A", energy=0.58, genre="house"),
        track(3, 122, "9A", energy=0.88, genre="tech house"),
        track(4, 121, "8B", energy=0.72, genre="afro house"),
        track(5, 119, "8A", energy=0.60, genre="disco"),
    ]
    cards = rules.pick_three_choices(cur, lib, [], phase="build")
    assert len(cards) == 3
    assert [c["tag"] for c in cards] == ["smooth", "lift", "wildcard"]
    ids = [c["track"]["id"] for c in cards]
    assert len(set(ids)) == 3


def test_booth_momentum_streaks_milestones_and_roulette(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        ids = [t["id"] for t in c.get("/library").json()]
        choices = c.post("/brain/choices", json={"current_id": ids[0], "history": []}).json()
        assert len(choices) >= 2

        m0 = c.get("/booth/momentum").json()
        assert m0["hype"] == 55 and m0["streak"] == 0 and m0["rank"] == "WARM-UP SELECTOR"

        # 3 seamless mixes unlock streak_3 milestone
        for _ in range(3):
            m = c.post("/booth/event", json={"kind": "mix_landed", "score": 9.2, "style": "long_blend"}).json()
        assert m["streak"] == 3
        assert m["last_grade"]["label"] == "SEAMLESS"
        assert "streak_3" in m["stats"]["unlocked"]

        # Reload boosts hype and unlocks first_reload
        rel = c.post("/booth/event", json={"kind": "reload"}).json()
        assert rel["stats"]["total_reloads"] == 1
        assert "first_reload" in rel["stats"]["unlocked"]

        # Skip resets streak
        sk = c.post("/booth/event", json={"kind": "skip"}).json()
        assert sk["streak"] == 0

        # Vibe roulette applies a real challenge
        r = c.post("/booth/roulette").json()
        assert r["label"] and r["mc_line"] and r["momentum"]["stats"]["total_roulettes"] == 1

        # Voice commands for reload & roulette
        vr = c.post("/voice/command", json={"text": "wheel up", "current_id": ids[0], "speak": False}).json()
        assert vr["action"] == "reload"
        vrou = c.post("/voice/command", json={"text": "spin the wheel", "current_id": ids[0], "speak": False}).json()
        assert vrou["action"] == "roulette"
