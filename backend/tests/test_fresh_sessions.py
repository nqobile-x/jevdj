"""New music first, requests by name, and learning from a recording."""

import random
import time

import pytest

from app.brain import evolve, genres, mixcraft, rules, taste
from app.sources import ytstream
from app.voice import commands
from tests.test_api import FakeJev, make_client

LIB = [
    {"id": 1, "title": "Come and See Me", "artist": "PARTYNEXTDOOR, Drake", "genre": "r&b", "bpm": 80},
    {"id": 2, "title": "Legend", "artist": "Drake", "genre": "house", "bpm": 120},
    {"id": 3, "title": "Mnike", "artist": "Tyler ICU", "genre": "amapiano", "bpm": 113},
]


@pytest.mark.parametrize("said, query", [
    ("play Party Next Door", "party next door"), ("play some John Legend", "john legend"),
    ("play songs by Burna Boy", "burna boy"), ("hey DJ can you play me some Sade please", "sade"),
    ("give me The Weeknd", "weeknd"),
])
def test_asking_for_an_artist_goes_and_finds_them(said, query):
    assert commands.parse(said, LIB, None) == {"action": "station", "query": query}


@pytest.mark.parametrize("said, action", [
    ("play the next one", "mix_now"), ("next", "mix_now"), ("play music", "play"), ("play something new", "switch"),
    ("give me more energy", "vibe"), ("give me a recap", "recap"), ("play that again", "reload"),
    ("play a sample", "sample_now"), ("play Mnike by Tyler ICU", "play_track"),
])
def test_booth_commands_are_not_mistaken_for_names(said, action):
    assert commands.parse(said, LIB, None)["action"] == action


def _add(db, sid, title="Old", artist="A", genre="amapiano", plays=0):
    from tests.test_rules import track

    t = track(1, 113, "8A")
    t.pop("id")
    t.update(path=f"/x/{sid}.webm", title=title, artist=artist, genre=genre, key_name="Am", key_confidence=1.0,
             first_beat=0.0, source="youtube", source_id=sid)
    tid = db.upsert_track(t, 1.0)
    for _ in range(plays):
        db.add_history(99, tid, "long_blend", "rules", "build")
    return tid


def test_a_request_starts_on_one_known_song_then_only_new_music(tmp_path, monkeypatch):
    found = [{"id": f"yt{i}", "title": f"Song {i}", "artist": "John Legend"} for i in range(6)]
    monkeypatch.setattr(ytstream, "search", lambda q, *a, **k: list(found) if q == "John Legend" else [])
    c, _ = make_client(tmp_path, FakeJev())
    db = c.app.state.db
    heard, least, cleared = _add(db, "yt0", plays=5), _add(db, "yt1", plays=1), _add(db, "yt2", plays=3)
    db.hide_track(cleared)  # its file was cleared, but it has been heard
    def offline(*_a, **_k):
        raise RuntimeError("offline")

    monkeypatch.setattr(ytstream, "fetch", offline)
    with c:
        r = c.post("/radio/request", json={"query": "John Legend"})
        assert r.status_code == 200, r.text
        assert r.json()["first_track_id"] == least != heard
        assert r.json()["radio"]["ready_ids"][:1] == [least]


@pytest.mark.parametrize("asked, artist", [("party next door", "PARTYNEXTDOOR"), ("beyonce", "Beyoncé")])
def test_the_artist_asked_for_opens_even_when_a_similar_one_is_on_disk(tmp_path, monkeypatch, asked, artist):
    theirs = [{"id": "want1", "title": "Newest", "artist": artist}]
    near = [{"id": "near1", "title": "Bank On It", "artist": "Someone Close"}]
    monkeypatch.setattr(ytstream, "search", lambda q, *a, **k: list(theirs) if q == asked else near)
    c, _ = make_client(tmp_path, FakeJev())
    _add(c.app.state.db, "near1")
    fetched = []

    def fetch(sid, *_a, **_k):
        fetched.append(sid)
        raise RuntimeError("offline")

    monkeypatch.setattr(ytstream, "fetch", fetch)
    with c:
        assert c.post("/radio/request", json={"query": asked}).status_code == 200
    assert fetched[0] == "want1"


def test_every_session_opens_on_a_different_search():
    prof = {"genre_weights": {g: 1 for g in ("amapiano", "hip hop", "gqom", "r&b", "house")},
            "artist_weights": {f"artist {i}": 1 for i in range(8)}}
    opens = {tuple(taste.fresh_seed_queries(prof, random.Random(i), 2026)) for i in range(20)}
    assert len(opens) > 10
    assert all("2026" in q for o in opens for q in o)
    assert taste.fresh_seed_queries(None, random.Random(1), 2026)  # a brand new listener


def test_a_recording_teaches_its_moves_once(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        db = c.app.state.db
        tid = _add(db, "yt9", genre="amapiano")
        c.post("/set/start", json={"vibe": "auto"})
        t0 = time.time() - 1
        for style in ("log_drum_swap", "log_drum_swap", "echo_out"):
            c.post("/history/played", json={"track_id": tid, "transition": style, "source": "jev"})
        tape = c.get("/set/tape", params={"since": t0, "until": time.time() + 1}).json()
        assert [m["style"] for m in tape["mixes"]] == ["log_drum_swap", "log_drum_swap", "echo_out"]
        tape["params"]["amapiano"]["bar_scale"] = 1.4
        before = evolve.learned_for(db, {"genre": "amapiano"})[0].get("log_drum_swap", {}).get("bonus", 0)
        r = c.post("/brain/learn-tape", json=tape).json()
        assert r["mixes"] == 3 and r["styles"][0] == "log_drum_swap"
        assert evolve.learned_for(db, {"genre": "amapiano"})[0]["log_drum_swap"]["bonus"] > before
        assert evolve.params_for(db, family="amapiano")["bar_scale"] == pytest.approx(1.2)
        assert not [s for s in db.transition_signals(scored_only=True) if s["note"] == evolve.TAPE_NOTE]
        assert c.post("/brain/learn-tape", json=tape).json()["already"] is True
        assert c.post("/brain/learn-tape", json={"id": "x", "mixes": [{"style": "nonsense"}]}).status_code == 400


def test_crossing_genres_is_never_just_throwing_a_song_in():
    a, b = mixcraft._synth_track(1, "amapiano", 113, "8A", 0.6), mixcraft._synth_track(2, "hip hop", 85, "8A", 0.6, vocal=0.7)
    assert rules.crosses_genre(a, b) and "cross" in rules.mix_context(a, b, "build")
    grade = {s: mixcraft.critique(a, b, rules.plan_transition(a, b, s, phase="build"), "build")
             for s in ("echo_out", "quick_cut", "siren_spin")}
    assert grade["echo_out"] > grade["quick_cut"] > grade["siren_spin"]


@pytest.mark.trained_priors
def test_trained_brain_knows_the_way_between_all_genres():
    fams = list(genres.PROFILES)
    rng = random.Random(3)
    thrown = 0
    for _ in range(600):
        fa, fb = rng.sample(fams, 2)
        a, b = mixcraft._make(rng, 1, fa), mixcraft._make(rng, 2, fb)
        thrown += rules.pick_style(a, b, rng.choice(mixcraft.PHASES), mix_style="auto", flair="auto") in rules.THROWN
    assert thrown <= 6
