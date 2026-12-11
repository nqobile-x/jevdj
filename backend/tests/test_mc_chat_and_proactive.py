"""Conversational MC chat engine and proactive tapped-in DJ triggers."""

from types import SimpleNamespace

from app.brain.proactive import ProactiveEngine
from app.voice.mc_chat import MCChat
from tests.test_api import FakeJev, make_client


class FakeGroq:
    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **_kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.payload))])


def test_mc_chat_structured_groq_action():
    mc = MCChat(
        groq_key="k",
        client=FakeGroq('{"reply": "Say less, locking into Discovery mode right now.", "action": "tuner", "params": {"tuner": "discovery"}, "chips": ["Mix now", "Deep cuts"]}'),
    )
    res = mc.respond("put me on to something fresh", {"listener": "Nqobile", "persona": "mc"})
    assert res["action"] == "tuner"
    assert res["params"]["tuner"] == "discovery"
    assert "Mix now" in res["chips"]


def test_mc_chat_offline_fallback_and_persistence(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        r = c.post("/voice/command", json={"text": "I had a long exhausting day", "speak": False}).json()
        assert r["action"] == "vibe" and r["vibe"] == "cool-down"
        assert "I didn't catch that" not in r["reply"]["text"]
        assert len(r["chips"]) >= 2

        chat = c.get("/voice/chat").json()
        assert len(chat) >= 2
        assert chat[-2]["role"] == "user" and chat[-1]["role"] == "dj"

        c.delete("/voice/chat")
        assert c.get("/voice/chat").json() == []


def test_proactive_engine_triggers_and_cooldown():
    eng = ProactiveEngine(min_tracks_between=4, min_seconds_between=120.0)

    # Purist album mode stays completely silent
    silent = eng.evaluate({"played": 1, "album": {"active": True, "mode": "purist", "index": 0, "track_count": 5, "title": "LP"}}, now=10.0)
    assert silent["should_speak"] is False

    # Party album intro speaks
    intro = eng.evaluate({"played": 1, "listener": "Nqobile", "album": {"active": True, "mode": "party", "index": 0, "track_count": 5, "title": "LP", "artist": "Art"}}, now=20.0)
    assert intro["should_speak"] is True and intro["trigger"] == "album_intro"

    # Cooldown blocks immediate follow-up
    blocked = eng.evaluate({"played": 2, "loved_in_set": 3, "album": {"active": False}}, now=30.0)
    assert blocked["should_speak"] is False

    # After cooldown, love streak fires
    love = eng.evaluate({"played": 7, "loved_in_set": 2, "current": {"genre": "house"}, "album": {"active": False}}, now=300.0)
    assert love["should_speak"] is True and love["trigger"] == "love_streak"


def test_proactive_api_endpoint(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        ids = [t["id"] for t in c.get("/library").json()]
        c.post("/set/start", json={"vibe": "auto"})
        for _ in range(8):
            c.post("/history/played", json={"track_id": ids[0], "transition": "long_blend", "source": "rules"})
        res = c.post("/brain/proactive", json={"current_id": ids[0], "speak": False}).json()
        assert res["should_speak"] is True and res["trigger"] == "milestone"
