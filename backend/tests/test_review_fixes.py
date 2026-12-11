"""Regressions from the pull request 1 review: online albums, MC "love", and a steer that leaves only the current track."""

from app.brain.steer import Steer
from app.voice.mc_chat import MCChat
import app.sources.ytstream as ytstream
from tests.test_api import FakeJev, make_client
from tests.test_rules import track


def test_online_album_opening_track_is_analysed(tmp_path, monkeypatch):
    def fake_fetch(cid, cache_dir, url=None, meta_hint=None):
        cache_dir.mkdir(parents=True, exist_ok=True)
        dst = cache_dir / f"{cid}.m4a"
        dst.write_bytes(b"audio")
        return dst, {"id": cid, "permalink": f"https://music.youtube.com/watch?v={cid}", "artwork": None}

    def fake_analyse(path):
        t = track(300, 113, "8A")
        t.pop("id")
        t.update(key_name="Am", key_confidence=1.0, first_beat=0.0, genre="amapiano",
                 title="file title", artist="file artist", path=str(path))

        class A:
            def to_dict(self):
                return dict(t)

        return A()

    album = {"title": "Scorpion Kings", "artist": "Kabza De Small", "artwork": None, "year": 2019,
             "tracks": [{"id": "alb_one", "title": "Track One", "artist": "Kabza De Small",
                         "permalink": "https://music.youtube.com/watch?v=alb_one"}]}
    monkeypatch.setattr(ytstream, "fetch", fake_fetch)
    monkeypatch.setattr(ytstream, "resolve_album", lambda url: album)
    monkeypatch.setattr("app.analysis.analyser.analyse_file", fake_analyse)

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r = c.post("/album/start", json={"album_url": "https://music.youtube.com/playlist?list=x"})
        assert r.status_code == 200, r.text
        lib = {t["source_id"]: t for t in c.get("/library").json() if t.get("source") == "youtube"}
        assert lib["alb_one"]["title"] == "Track One" and lib["alb_one"]["album"] == "Scorpion Kings"


def test_mc_love_never_unlikes_and_reports_the_real_state(tmp_path, monkeypatch):
    monkeypatch.setattr(MCChat, "respond", lambda self, text, ctx: {"reply": "Noted.", "action": "love", "params": {}})
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        tid = c.get("/library").json()[0]["id"]
        c.post("/set/start", json={"vibe": "auto"})
        for _ in range(2):  # saying it twice must keep the heart on, not flip it off
            r = c.post("/voice/command", json={"text": "zxqv blorp", "current_id": tid, "speak": False}).json()
            assert r["action"] == "love" and r["track_id"] == tid
            assert c.get(f"/library/{tid}").json()["liked"]


def test_focus_that_only_matches_the_current_track_falls_back():
    cur = track(1, 113, "8A", genre="gqom")
    others = [track(2, 114, "9A", genre="amapiano"), track(3, 112, "7A", genre="amapiano")]
    s = Steer()
    s.update("gqom", "only")
    pool = s.apply([cur, *others], cur)
    assert any(t["id"] != cur["id"] for t in pool)


def test_station_refill_never_lands_in_a_newer_station(tmp_path, monkeypatch):
    """A follow-up search that finishes after the listener switched stations is dropped."""
    import threading
    import time

    from app.sources import audius

    in_search, release = threading.Event(), threading.Event()

    def fake_search(q, limit=40, m=90):
        if q == "amapiano":
            return [{"id": i, "title": i} for i in ("s1", "s2")]
        if q == "gqom":
            return [{"id": i, "title": i} for i in ("g1", "g2", "g3")]
        if q.startswith("amapiano"):  # the old station's follow-up: slow, the user moves on meanwhile
            in_search.set()
            release.wait(5)
            return [{"id": i, "title": i} for i in ("late1", "late2")]
        return []

    monkeypatch.setattr(audius, "search", fake_search)
    monkeypatch.setattr(audius, "trending", lambda *a, **k: [])
    def offline(*_a, **_k):
        raise RuntimeError("offline in tests")

    monkeypatch.setattr(audius, "track", offline)
    monkeypatch.setattr(audius, "fetch", offline)
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        c.post("/radio/start", json={"query": "amapiano"})
        assert in_search.wait(10)
        assert c.post("/radio/start", json={"query": "gqom"}).json()["total"] == 3
        release.set()
        time.sleep(0.5)
        assert c.get("/radio").json()["total"] == 3
