"""24HR mood mode: "how you feeling?" -> a station of the best tracks for it, all day."""
from types import SimpleNamespace

from app.brain import moods
from app.sources import ytstream
from tests.test_api import FakeJev, make_client
from tests.test_rules import track


def test_text_maps_to_moods_including_sa_slang():
    assert moods.match_text("I'm feeling lit tonight")[0] == "party"
    assert moods.match_text("something for the gym")[0] == "workout"
    assert moods.match_text("just wanna relax")[0] == "chill"
    assert moods.match_text("heartbroken ngl")[0] == "in_my_feels"
    assert moods.match_text("sunday braai with the fam")[0] == "sunday_braai"
    assert moods.match_text("Late night")[0] == "late_night"
    mid, conf = moods.match_text("qwerty")
    assert mid == "top_hits" and conf == 0.0


def test_seeds_blend_listener_genres_and_best_of():
    prof = {"genre_weights": {"gqom": 5, "afro house": 3}}
    seeds = moods.seed_queries(moods.get("party"), prof)
    assert seeds[0] == "gqom party songs" and any("afro house" in s for s in seeds)
    assert moods.seed_queries(moods.get("chill"), None)[0] == "chill amapiano"  # owner default taste
    assert moods.seed_queries(moods.get("party"), prof, genre="maskandi")[0] == "maskandi party songs"
    assert len(moods.extend_queries(moods.get("party"), prof)) >= 15  # plenty of refills for 24h


def test_narrow_keeps_energy_band_but_never_starves():
    lib = [{"id": i, "energy": e} for i, e in enumerate([0.1, 0.2, 0.3, 0.8, 0.9, 0.95])]
    assert {t["id"] for t in moods.narrow(lib, moods.get("workout"), keep_min=3)} == {3, 4, 5}
    assert len(moods.narrow(lib[:3], moods.get("workout"), keep_min=2)) == 2  # none in band: closest instead


def test_every_hour_suggests_a_real_mood():
    for d in range(7):
        for h in range(24):
            assert moods.get(moods.suggest_for_hour(h, d))


def test_mood_offline_falls_back_to_library_and_filters_energy(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(ytstream, "search", boom)
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        opts = c.get("/mood/options").json()
        assert len(opts["moods"]) == 10 and moods.get(opts["suggested"]) and "feeling" in opts["greeting"]
        r = c.post("/mood/start", json={"text": "feeling chilled"}).json()
        assert r["active"] and r["mood"]["id"] == "chill" and r["source"] == "library"
        assert r["radio"]["active"] is False
        # Only 2 of 5 fixture tracks sit in the chill band, so it keeps the 4 closest: the 0.8 banger (5) is out.
        picks = {c.post("/brain/next", json={"current_id": None}).json()["track"]["id"] for _ in range(8)}
        assert picks and 5 not in picks
        assert c.post("/mood/start", json={"mood": "chill", "source": "stream"}).status_code == 502
        assert c.post("/mood/start", json={}).status_code == 400
        assert c.post("/mood/stop").json()["active"] is False


def test_mood_stream_station_stays_on_mood_and_other_modes_end_it(tmp_path, monkeypatch):
    searched = []

    def fake_search(q, limit=20, min_seconds=30, taste=None):
        searched.append(q)
        n = len(searched)
        return [{"id": f"yt_m{n:03d}", "title": f"Hit {n}", "artist": "Kabza De Small", "duration": 230,
                 "permalink": f"https://music.youtube.com/watch?v=m{n:03d}", "platform": "youtube"}]

    def fake_fetch(cid, cache_dir, url=None, meta_hint=None):
        cache_dir.mkdir(parents=True, exist_ok=True)
        dst = cache_dir / f"{cid}.m4a"
        dst.write_bytes(b"audio")
        return dst, {"id": cid, "title": cid, "artist": "Kabza De Small", "genre": "amapiano",
                     "permalink": f"https://music.youtube.com/watch?v={cid}", "artwork": None}

    def fake_analyse(path):
        t = track(300, 113, "8A")
        t.pop("id")
        t.update(key_name="Am", key_confidence=1.0, first_beat=0.0, genre="amapiano")
        return SimpleNamespace(to_dict=lambda: dict(t))

    monkeypatch.setattr(ytstream, "search", fake_search)
    monkeypatch.setattr(ytstream, "fetch", fake_fetch)
    monkeypatch.setattr("app.analysis.analyser.analyse_file", fake_analyse)
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r = c.post("/mood/start", json={"mood": "party", "genre": "gqom"}).json()
        assert r["source"] == "stream" and r["radio"]["active"] and r["first_track_id"]
        assert searched[0] == "gqom party songs"
        assert c.get("/set/tuner").json()["tuner"] == "familiar"
        assert c.get("/mood").json()["mood"]["id"] == "party"
        c.post("/radio/stop")
        assert c.get("/mood").json()["active"] is False


def test_saying_how_you_feel_starts_mood_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(ytstream, "search", lambda *a, **k: [])  # no station results: library fallback
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r = c.post("/voice/command", json={"text": "I'm feeling like a workout", "current_id": None, "speak": False}).json()
        assert r["action"] == "mood" and r["mood"]["id"] == "workout" and r["mood_source"] == "library"
        r2 = c.post("/voice/command", json={"text": "feeling hungry", "current_id": None, "speak": False}).json()
        assert r2["action"] != "mood"  # no mood words: normal chat
