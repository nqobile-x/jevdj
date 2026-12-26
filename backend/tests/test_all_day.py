"""24HR mode really lasts: a full day of songs, no repeats, new music all the way, and an internet drop on the way."""

import os
import time

import pytest

from app.brain import moods
from app.sources import ytstream
from tests.test_api import FakeJev, make_client
from tests.test_rules import track

# 24 hours is about 620 songs at 2:20 each: NQDJ_FULL_DAY=1 plays them all (some minutes). The short run
# is already far past the point where a station used to stop looking for new music.
DAY = 620 if os.environ.get("NQDJ_FULL_DAY") else 90


@pytest.fixture
def day(tmp_path, monkeypatch):
    """An app whose searches and downloads are instant, and a switch that cuts the internet."""
    net = {"up": True, "searches": 0, "made": 0}

    def search(q, limit=25, *a, **k):
        if not net["up"]:
            raise ConnectionError("offline")
        net["searches"] += 1
        return [{"id": f"{q.replace(' ', '-')}-{i}", "title": f"{q} song {i}", "artist": f"{q} artist {i % 7}"} for i in range(18)]

    def fetch(tid, cache_dir, url=None, meta_hint=None):
        if not net["up"]:
            raise ConnectionError("offline")
        cache_dir.mkdir(parents=True, exist_ok=True)
        f = cache_dir / f"{tid}.m4a"
        f.write_bytes(b"x")
        return f, {"title": meta_hint["title"], "artist": meta_hint["artist"], "genre": "amapiano"}

    def analyse(path):
        net["made"] += 1
        t = track(100 + net["made"], 112 + net["made"] % 3, "8A", energy=0.7)
        t.pop("id")
        t.update(key_name="Am", key_confidence=1.0, first_beat=0.0, genre="")
        return type("A", (), {"to_dict": lambda self: dict(t)})()

    monkeypatch.setattr(ytstream, "search", search)
    monkeypatch.setattr(ytstream, "fetch", fetch)
    monkeypatch.setattr("app.analysis.analyser.analyse_file", analyse)
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        yield c, net


def ready(c, n=2, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end and c.get("/radio").json()["ready"] < n:
        time.sleep(0.01)


def play(c, songs, current=None):
    """What the app does, song after song: ask for the next one, then report it as playing."""
    out = []
    for n in range(songs):
        r = c.post("/brain/next", json={"current_id": current, "history": [x[0] for x in out][-50:]})
        assert r.status_code == 200, (n, r.text)
        t = r.json()["track"]
        out.append((t["id"], t.get("source")))
        current = t["id"]
        assert c.post("/history/played", json={"track_id": current}).status_code == 200
        ready(c, 1, 1.0)
    return out


def test_a_whole_day_without_a_repeat(day):
    c, net = day
    c.post("/mood/start", json={"mood": "workout", "source": "stream"})
    ready(c)
    songs = play(c, DAY)
    ids = [i for i, _ in songs]
    assert len(set(ids)) == DAY
    assert sum(s == "youtube" for _, s in songs) >= DAY - 5  # new music all day, not the old crate


def test_the_internet_drops_and_comes_back(day):
    c, net = day
    c.post("/mood/start", json={"mood": "party", "source": "stream"})
    ready(c)
    first = play(c, 30)

    net["up"] = False
    for _ in range(12):  # an outage with the app still asking for songs
        assert c.post("/brain/next", json={"current_id": first[-1][0], "history": [i for i, _ in first]}).status_code == 200
        time.sleep(0.02)
    net["up"] = True
    made = net["made"]
    after = play(c, 45, current=first[-1][0])
    assert net["made"] - made >= 30  # it went back to finding new music
    assert not {i for i, _ in first} & {i for i, _ in after}


@pytest.mark.parametrize("mood", [m["id"] for m in moods.MOODS])
def test_every_mood_has_enough_places_to_look(mood):
    assert len(moods.extend_queries(moods.get(mood), None)) >= 40  # and after those, the artists that played
