"""Tests for Search-Learning Taste Engine, YouTube Music Albums & Playlists, and Collection Auto-Mix."""

from __future__ import annotations

import time
from types import SimpleNamespace

import app.sources.ytstream as ytstream
from app.brain import rules
from app.db import Database
from tests.test_api import FakeJev, make_client
from tests.test_rules import track


def test_taste_profile_decay_and_bounded_scoring():
    from app.brain import taste

    now = 1_700_000_000.0
    history = [
        {"ts": now - 3600, "artist": "Don Toliver", "genre": "hip hop", "bpm": 124.0, "energy": 0.72, "title": "Vogue"},
        {"ts": now - 7200, "artist": "Don Toliver", "genre": "hip hop", "bpm": 126.0, "energy": 0.70, "title": "Nitrous"},
        {"ts": now - 40 * 86400, "artist": "Old Artist", "genre": "rock", "bpm": 92.0, "energy": 0.50, "title": "Old Song"},
    ]
    liked = [{"id": 10, "artist": "Kelvin Momo", "genre": "amapiano", "bpm": 113.0, "energy": 0.65, "title": "Kurhula"}]
    searches = [
        {"ts": now - 120, "source": "youtube", "kind": "album", "query": "nitrous don toliver", "artist": "Don Toliver", "genre": None, "weight": 1.2},
        {"ts": now - 300, "source": "youtube", "kind": "playlist", "query": "private school amapiano", "artist": None, "genre": "amapiano", "weight": 1.2},
        {"ts": now - 30 * 86400, "source": "youtube", "kind": "track", "query": "old jazz official audio", "artist": None, "genre": "jazz", "weight": 1.0},
    ]
    prof = taste.build_profile(history, liked, skip_counts={99: 2}, search_events=searches, now=now)

    assert prof["artist_weights"]["don toliver"] > prof["artist_weights"].get("old artist", 0.0)
    assert "official" not in prof["search_tokens"]
    assert "audio" not in prof["search_tokens"]
    assert "nitrous" in prof["search_tokens"]
    assert prof["bpm_zones"]
    assert any(110 <= z <= 130 for z in prof["bpm_zones"])

    good = {"id": 10, "artist": "Don Toliver", "title": "Nitrous Flow", "album": "NITROUS", "genre": "hip hop", "bpm": 125.0}
    bad = {"id": 99, "artist": "Unknown", "title": "Skip Me", "genre": "polka", "bpm": 165.0}

    s_good = taste.score_track(good, prof)
    s_bad = taste.score_track(bad, prof)
    s_fatigue = taste.score_track(good, prof, recent_artists=["Don Toliver"])

    assert -0.45 <= s_bad < 0.0 < s_good <= 0.35
    assert s_fatigue < s_good

    sug = taste.suggested_queries(prof, limit=6)
    assert any("nitrous" in q.lower() or "don toliver" in q.lower() for q in sug)
    seeds = taste.for_you_seed_queries(prof)
    assert len(seeds) >= 2
    summary = taste.summarize_profile(prof)
    assert "Don Toliver" in summary or "don toliver" in summary.lower()


def test_db_search_events_and_taste_profile(tmp_path):
    db = Database(tmp_path / "taste.db")
    try:
        # URLs without artist/title are skipped; real queries are stored and deduped within 10s
        assert db.record_search("youtube", "track", "https://youtube.com/watch?v=abc") is None
        id1 = db.record_search("youtube", "album", "nitrous don toliver", artist="Don Toliver")
        assert id1 is not None
        assert db.record_search("youtube", "album", "Nitrous Don Toliver", artist="Don Toliver") is None
        id2 = db.record_search("youtube", "playlist", "amapiano balcony mix")
        assert id2 is not None

        recent = db.recent_searches(limit=10)
        assert len(recent) == 2
        assert recent[0]["genre"] == "amapiano"

        t = track(1, 113, "8A", genre="amapiano")
        t.pop("id")
        t.update(path=str(tmp_path / "1.wav"), artist="Kelvin Momo", title="Imithandazo")
        tid = db.upsert_track(t, 1.0)
        sid = db.new_set("build")
        db.add_history(sid, tid, "long_blend", "rules", "build")

        legacy_taste = db.taste()
        assert "genres" in legacy_taste and "artists" in legacy_taste and "skipped" in legacy_taste
        assert "profile" in legacy_taste and "recent_searches" in legacy_taste
        assert "nitrous don toliver" in [q.lower() for q in legacy_taste["recent_searches"]]

        dna = db.taste_dna()
        assert "recent_searches" in dna
        assert "suggested_queries" in dna
        assert "bpm_zones" in dna
    finally:
        db.close()


def test_rules_candidates_and_taste_bonus_with_profile():
    from app.brain import taste

    now = time.time()
    prof = taste.build_profile(
        history_rows=[{"ts": now, "artist": "Kabza De Small", "genre": "amapiano", "bpm": 113.0, "energy": 0.65}],
        liked_tracks=[],
        skip_counts={},
        search_events=[{"ts": now, "source": "youtube", "kind": "track", "query": "kabza de small", "artist": "Kabza De Small", "genre": "amapiano", "weight": 1.5}],
        now=now,
    )
    taste_dict = {"genres": [("amapiano", 1)], "artists": [("Kabza De Small", 1)], "skipped": {}, "profile": prof}
    cur = track(1, 113, "8A", energy=0.6, genre="amapiano")
    c_fav = track(2, 113, "8A", energy=0.6, genre="amapiano")
    c_fav["artist"] = "Kabza De Small"
    c_other = track(3, 113, "8A", energy=0.6, genre="amapiano")
    c_other["artist"] = "Random Person"

    assert rules.taste_bonus(c_fav, taste_dict) > rules.taste_bonus(c_other, taste_dict)
    cands = rules.candidates(cur, [c_other, c_fav], recent_ids=[], limit=2, phase="build", taste=taste_dict)
    assert cands[0]["id"] == c_fav["id"]


def test_ytstream_innertube_albums_playlists_and_cleaning(monkeypatch):
    assert ytstream.is_collection_url("https://music.youtube.com/playlist?list=OLAK5uy_abc123")
    assert ytstream.is_collection_url("https://www.youtube.com/watch?v=xyz&list=PL123")
    assert ytstream.is_collection_url("https://music.youtube.com/browse/MPREb_12345")
    assert not ytstream.is_collection_url("https://www.youtube.com/watch?v=xyz")

    def fake_innertube(endpoint, payload):
        if endpoint == "browse":
            return {"header": {}, "url": "OLAK5uy_resolved123"}
        params = payload.get("params", "")
        if "EgWKAQIY" in params:
            return {
                "contents": {
                    "tabbedSearchResultsRenderer": {
                        "tabs": [{
                            "tabRenderer": {
                                "content": {
                                    "sectionListRenderer": {
                                        "contents": [{
                                            "musicShelfRenderer": {
                                                "contents": [{
                                                    "musicResponsiveListItemRenderer": {
                                                        "navigationEndpoint": {"browseEndpoint": {"browseId": "MPREb_nitrous"}},
                                                        "flexColumns": [
                                                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "NITROUS"}]}}},
                                                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Album • Don Toliver • 2026"}]}}},
                                                        ],
                                                        "overlay": {"musicItemThumbnailOverlayRenderer": {"content": {"musicPlayButtonRenderer": {"playNavigationEndpoint": {"watchPlaylistEndpoint": {"playlistId": "OLAK5uy_nitrous"}}}}}},
                                                        "thumbnail": {"musicThumbnailRenderer": {"thumbnail": {"thumbnails": [{"url": "https://img.test/nitrous.jpg"}]}}},
                                                    }
                                                }]
                                            }
                                        }]
                                    }
                                }
                            }
                        }]
                    }
                }
            }
        return {
            "contents": {
                "tabbedSearchResultsRenderer": {
                    "tabs": [{
                        "tabRenderer": {
                            "content": {
                                "sectionListRenderer": {
                                    "contents": [{
                                        "musicShelfRenderer": {
                                            "contents": [{
                                                "musicResponsiveListItemRenderer": {
                                                    "navigationEndpoint": {"browseEndpoint": {"browseId": "VLPLamapiano123"}},
                                                    "flexColumns": [
                                                        {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Amapiano Balcony Mix"}]}}},
                                                        {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "YouTube Music • 50 songs"}]}}},
                                                    ],
                                                    "overlay": {"musicItemThumbnailOverlayRenderer": {"content": {"musicPlayButtonRenderer": {"playNavigationEndpoint": {"watchPlaylistEndpoint": {"playlistId": "PLamapiano123"}}}}}},
                                                    "thumbnail": {"musicThumbnailRenderer": {"thumbnail": {"thumbnails": [{"url": "https://img.test/pl.jpg"}]}}},
                                                }
                                            }]
                                        }
                                    }]
                                }
                            }
                        }
                    }]
                }
            }
        }

    monkeypatch.setattr(ytstream, "_ytm_post", fake_innertube)

    albs = ytstream.search_albums("nitrous don toliver", limit=5)
    assert len(albs) == 1
    assert albs[0]["title"] == "NITROUS"
    assert albs[0]["artist"] == "Don Toliver"
    assert albs[0]["year"] == 2026
    assert albs[0]["kind"] == "album"
    assert albs[0]["url"] == "https://music.youtube.com/playlist?list=OLAK5uy_nitrous"
    assert albs[0]["artwork"] == "https://img.test/nitrous.jpg"

    pls = ytstream.search_playlists("amapiano", limit=5)
    assert len(pls) == 1
    assert pls[0]["title"] == "Amapiano Balcony Mix"
    assert pls[0]["kind"] == "playlist"
    assert pls[0]["url"] == "https://music.youtube.com/playlist?list=PLamapiano123"


def test_resolve_album_filters_deleted_entries(monkeypatch):
    class FakeYDL:
        def __init__(self, *_a, **_k):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False
        def extract_info(self, url, download=False):
            return {
                "id": "PL123",
                "title": "Album - NITROUS",
                "uploader": "Don Toliver - Topic",
                "webpage_url": "https://music.youtube.com/playlist?list=PL123",
                "entries": [
                    {"id": "vid11111111", "title": "Don Toliver - VOGUE ( Official Music Video )", "duration": 188},
                    {"id": "vid22222222", "title": "[Deleted video]", "duration": 0},
                    {"id": "vid33333333", "title": "[Private video]", "duration": 0},
                    {"id": "vid44444444", "title": "Don Toliver - MSG", "duration": 160},
                ],
            }

    monkeypatch.setattr("yt_dlp.YoutubeDL", FakeYDL)
    alb = ytstream.resolve_album("https://music.youtube.com/playlist?list=PL123")
    assert alb["title"] == "NITROUS"
    assert alb["artist"] == "Don Toliver"
    assert alb["track_count"] == 2
    assert alb["tracks"][0]["title"] == "VOGUE"


def test_collection_automix_and_for_you_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ytstream,
        "search_playlists",
        lambda q, limit=12, taste=None: [{
            "id": "PLamapiano",
            "title": "Amapiano Vibes",
            "artist": "Curator",
            "kind": "playlist",
            "subtitle": "YouTube Music · 20 songs",
            "artwork": None,
            "url": "https://music.youtube.com/playlist?list=PLamapiano",
            "track_count": 20,
        }],
    )
    monkeypatch.setattr(
        ytstream,
        "resolve_album",
        lambda url, max_tracks=60: {
            "id": "PLamapiano",
            "title": "Amapiano Vibes",
            "artist": "Curator",
            "year": 2026,
            "artwork": None,
            "url": url,
            "track_count": 2,
            "tracks": [
                {"id": "yt_col001", "title": "Track One", "artist": "Kabza De Small", "duration": 240, "track_number": 1, "permalink": "https://music.youtube.com/watch?v=col001", "platform": "youtube"},
                {"id": "yt_col002", "title": "Track Two", "artist": "Kelvin Momo", "duration": 250, "track_number": 2, "permalink": "https://music.youtube.com/watch?v=col002", "platform": "youtube"},
            ],
        },
    )
    monkeypatch.setattr(
        ytstream,
        "search",
        lambda q, limit=20, min_seconds=30, taste=None: [
            {"id": "yt_fy001", "title": "For You Hit", "artist": "Kabza De Small", "duration": 230, "permalink": "https://music.youtube.com/watch?v=fy001", "platform": "youtube"},
        ],
    )

    def fake_fetch(cid, cache_dir, url=None, meta_hint=None):
        cache_dir.mkdir(parents=True, exist_ok=True)
        dst = cache_dir / f"{cid}.m4a"
        dst.write_bytes(b"audio")
        return dst, {
            "id": cid,
            "title": (meta_hint or {}).get("title") or cid,
            "artist": (meta_hint or {}).get("artist") or "Kabza De Small",
            "genre": "amapiano",
            "permalink": f"https://music.youtube.com/watch?v={cid}",
            "artwork": None,
        }

    def fake_analyse(path):
        t = track(300, 113, "8A")
        t.pop("id")
        t.update(key_name="Am", key_confidence=1.0, first_beat=0.0, genre="amapiano")
        return SimpleNamespace(to_dict=lambda: dict(t))

    monkeypatch.setattr(ytstream, "fetch", fake_fetch)
    monkeypatch.setattr("app.analysis.analyser.analyse_file", fake_analyse)

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        pls = c.get("/sources/playlists/search?q=amapiano").json()
        assert len(pls) == 1 and pls[0]["kind"] == "playlist"

        col = c.get("/sources/stream/collection?url=https://music.youtube.com/playlist?list=PLamapiano").json()
        assert col["track_count"] == 2

        sug = c.get("/taste/suggestions").json()
        assert "amapiano" in [q.lower() for q in sug["recent_searches"]]

        mix = c.post("/radio/collection", json={
            "url": "https://music.youtube.com/playlist?list=PLamapiano",
            "title": "Amapiano Vibes",
            "kind": "playlist",
            "auto_order": True,
        }).json()
        assert mix["first_track_id"] is not None
        assert mix["radio"]["active"] is True
        assert mix["order"]["active"] is True

        fy = c.post("/radio/for-you").json()
        assert fy["radio"]["active"] is True
        assert fy["first_track_id"] is not None
        assert fy["seeds"]
