"""Unbiased 37-genre craft perfection and self-training loop tests."""

from __future__ import annotations

from app.brain import genres, trainer
from tests.test_api import FakeJev, make_client


def test_all_37_genres_achieve_perfection():
    rep = trainer.evaluate_all_genres()
    assert rep["total_genres"] == len(genres.PROFILES)
    assert rep["perfect_genres"] == len(genres.PROFILES), f"Lowest: {rep['lowest_genre']}"
    assert rep["overall_score"] >= 95.0
    assert rep["cross_genre_score"] >= 95.0
    for fam, g in rep["genres"].items():
        assert g["score"] >= 95.0, f"{fam} scored {g['score']}"
        assert g["clash_safe"] is True, f"{fam} failed clash safety"
        assert g["variety"] >= 3, f"{fam} variety={g['variety']}"


def test_mastery_and_train_all_genres_endpoints(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r1 = c.get("/brain/mastery")
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["total_genres"] == len(genres.PROFILES)
        assert d1["perfect_genres"] == len(genres.PROFILES)
        assert d1["overall_score"] >= 95.0

        r2 = c.post("/brain/train-all-genres")
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["rounds"] >= 1
        assert d2["perfect_genres"] == len(genres.PROFILES)
        assert d2["overall_score"] >= 95.0
        assert d2["cross_genre_score"] >= 95.0
