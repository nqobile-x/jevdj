"""Locks how search behaves today (Audius, YouTube/TikTok, and the search endpoints).

Search already works well, so these tests pin its current results: anything built on top of it
(24-hour station refills, steering) must leave them unchanged. Nothing here touches the network.
"""

import pytest

import app.sources.audius as audius
import app.sources.ytstream as yt
from tests.test_api import FakeJev, make_client

AUDIUS_ROWS = [
    {"id": "a1", "title": "Sunday Vibes", "user": {"name": "Kabza De Small", "handle": "kabza"}, "genre": "Electronic",
     "duration": 300, "play_count": 1000, "is_streamable": True, "permalink": "/kabza/sunday"},
    {"id": "a2", "title": "Kabza Tribute", "user": {"name": "Someone", "handle": "someone"}, "genre": "House",
     "duration": 240, "play_count": 50000, "is_streamable": True},
    {"id": "a3", "title": "Teaser", "user": {"name": "Kabza De Small", "handle": "kabza"}, "duration": 30,
     "play_count": 9e6, "is_streamable": True},
    {"id": "a4", "title": "Locked", "user": {"name": "Kabza De Small", "handle": "kabza"}, "duration": 300,
     "play_count": 9e6, "is_streamable": True, "is_stream_gated": True},
    {"id": "a5", "title": "Amapiano Podcast Episode 4", "user": {"name": "Kabza De Small"}, "duration": 400,
     "play_count": 9e6, "is_streamable": True},
    {"id": "a6", "title": "Long", "user": {"name": "Kabza De Small"}, "duration": 900, "play_count": 9e6,
     "is_streamable": True},
    {"id": "a7", "title": "Piano Night", "user": {"name": "DJ X", "handle": "djx"}, "genre": "amapiano",
     "duration": 200, "play_count": 10, "is_streamable": True},
    {"id": "a8", "title": "Big Hit", "user": {"name": "Kabza De Small", "handle": "kabza"}, "duration": 500,
     "play_count": 200000, "is_streamable": True},
]

YT_ENTRIES = [
    {"id": "aaa111", "title": "Tyla - Water (Official Audio)", "channel": "Tyla", "duration": 200,
     "view_count": 5000000, "url": "https://www.youtube.com/watch?v=aaa111"},
    {"id": "bbb222", "title": "Tyla - Water (Lyrics)", "channel": "Lyrics Hub", "duration": 201, "view_count": 100000},
    {"id": "ccc333", "title": "Water - Tyla | 1 Hour Loop", "channel": "Loops", "duration": 3600, "view_count": 10},
    {"id": "ddd444", "title": "Tyla Interview 2024", "channel": "Radio", "duration": 900, "view_count": 10},
    {"id": "eee555", "title": "Truth or Dare", "channel": "Tyla - Topic", "duration": 180, "view_count": 3000000},
    {"id": "aaa111", "title": "Tyla - Water (Official Audio)", "channel": "Tyla", "duration": 200, "view_count": 5000000},
    None,
    {"id": "fff666", "title": "Jump", "channel": "Tyla", "duration": 10, "view_count": 1},
]


@pytest.fixture
def fake_audius(monkeypatch):
    calls = []

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": AUDIUS_ROWS}

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def get(self, url, params=None):
            calls.append((url, params))
            return Resp()

    monkeypatch.setattr(audius, "_client", lambda: Client())
    return calls


@pytest.fixture
def fake_youtube(monkeypatch):
    import yt_dlp

    calls = []

    class YDL:
        def __init__(self, opts):
            calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def extract_info(self, q, download=False):
            calls.append(q)
            return {"entries": YT_ENTRIES}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", YDL)
    return calls


def test_audius_search_request_filter_and_rank(fake_audius):
    out = audius.search("kabza de small", 3)
    assert fake_audius == [("https://api.audius.co/v1/tracks/search",
                            {"query": "kabza de small", "app_name": "NQDJ", "limit": 50})]
    assert [t["id"] for t in out] == ["a8", "a1", "a2"]  # snippets, gated, podcasts and mixes are out
    assert [t["id"] for t in audius.search("kabza de small")] == ["a8", "a1", "a2", "a7"]
    assert [t["id"] for t in audius.search("piano")] == ["a2", "a8", "a7", "a1"]
    assert out[0] == {"artist": "Kabza De Small", "artwork": None, "bpm": None, "camelot": None, "duration": 500,
                      "genre": "", "handle": "kabza", "id": "a8", "key": None, "mood": None, "permalink": None,
                      "plays": 200000, "streamable": True, "title": "Big Hit"}


def test_youtube_search_query_filter_and_dedupe(fake_youtube):
    out = yt.search("tyla", 20)
    assert fake_youtube[1] == "ytsearch40:tyla official audio"
    assert [t["id"] for t in out] == ["yt_aaa111", "yt_eee555"]
    assert out[0] == {"artist": "Tyla", "artwork": None, "bpm": None, "camelot": None, "duration": 200, "genre": "",
                      "id": "yt_aaa111", "key": None, "permalink": "https://www.youtube.com/watch?v=aaa111",
                      "platform": "youtube", "plays": 5000000, "streamable": True, "title": "Water"}
    assert [t["id"] for t in yt.search("tyla live mix", 1)] == ["yt_aaa111"]
    assert fake_youtube[-1] == "ytsearch30:tyla live mix"
    assert yt.search("   ") == []


def test_search_endpoints_pass_through(tmp_path, monkeypatch):
    seen = {}

    def a_search(q, limit, min_seconds):
        seen["audius"] = (q, limit, min_seconds)
        return [{"id": "a1", "title": "x", "artist": "y"}]

    def y_search(q, limit, min_seconds):
        seen["stream"] = (q, limit, min_seconds)
        return [{"id": "yt_abc123", "title": "x", "artist": "y"}]

    monkeypatch.setattr(audius, "search", a_search)
    monkeypatch.setattr(yt, "search", y_search)
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r = c.get("/sources/audius/search", params={"q": "amapiano"})
        assert r.status_code == 200 and r.json()[0]["id"] == "a1" and seen["audius"] == ("amapiano", 30, 90)
        r = c.get("/sources/stream/search", params={"q": "tyla water", "limit": 5})
        assert r.status_code == 200 and r.json()[0]["id"] == "yt_abc123" and seen["stream"] == ("tyla water", 5, 30)
        assert c.get("/sources/audius/search", params={"q": ""}).status_code == 422

        def boom(*a):
            raise ConnectionError("offline")

        monkeypatch.setattr(audius, "search", boom)
        monkeypatch.setattr(yt, "search", boom)
        assert c.get("/sources/audius/search", params={"q": "x"}).status_code == 502
        assert c.get("/sources/stream/search", params={"q": "x"}).status_code == 502
