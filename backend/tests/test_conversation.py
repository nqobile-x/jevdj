"""Talking to the DJ: requests that steer the next picks, questions about the set, small talk."""

from app.brain.steer import MOOD_PICKS, Steer
from app.voice import commands
from tests.test_api import FakeJev, make_client
from tests.test_rules import track

TRACKS = [
    {"id": 1, "title": "Soweto Sunrise", "artist": "NQ DJ Originals", "genre": "amapiano"},
    {"id": 2, "title": "Dark Horse", "artist": "Katy Perry", "genre": "pop"},
    {"id": 3, "title": "Water", "artist": "Tyla", "genre": "afrobeats"},
]
CUR = {"id": 1, "title": "Soweto Sunrise", "artist": "NQ DJ Originals", "bpm": 113}


def act(text, current=CUR):
    return commands.parse(text, TRACKS, current)


def test_genre_requests_steer():
    assert act("more amapiano") == {"action": "steer", "genre": "amapiano", "mode": "more"}
    assert act("only gqom from now")["mode"] == "only"
    assert act("no more gqom") == {"action": "steer", "genre": "gqom", "mode": "less"}
    assert act("less hip hop please")["mode"] == "less"
    assert act("stick to deep house")["genre"] == "deep house"


def test_mood_and_tempo_requests_steer():
    assert act("play something darker") == {"action": "steer", "mood": "dark"}
    assert act("go deep") == {"action": "steer", "mood": "dark"}
    assert act("something happy please") == {"action": "steer", "mood": "bright"}
    assert act("faster") == {"action": "steer", "tempo": "up"}
    assert act("you pick") == {"action": "steer_clear"}


def test_requests_that_name_a_track_stay_track_requests():
    assert act("play dark horse")["action"] == "play_track"
    assert act("hi DJ, play dark horse")["action"] == "play_track"
    assert act("play some amapiano") == {"action": "steer", "genre": "amapiano", "mode": "more"}
    assert act("play some water by tyla")["action"] == "play_track"
    assert act("slow it down")["action"] == "vibe"


def test_questions_and_small_talk():
    assert act("what's next?")["action"] == "whats_next"
    assert act("why this song?")["action"] == "why_this"
    assert act("how long have we been going")["action"] == "set_time"
    assert act("hey")["action"] == "greeting"
    assert act("thanks")["action"] == "thanks"
    assert act("this is fire")["action"] == "love"
    assert act("this is fire, more please")["action"] == "love"
    assert act("this is fire", current=None)["action"] != "set_name"
    # Introductions still work.
    assert act("this is Nqobile") == {"action": "set_name", "name": "Nqobile"}


def test_replies_fill_in_the_details():
    say = lambda c: commands.reply(c, "Nqobile")
    assert "amapiano" in say({"action": "steer", "genre": "amapiano", "mode": "more"})
    assert "gqom" in say({"action": "steer", "genre": "gqom", "mode": "less"})
    assert "Water" in say({"action": "whats_next", "title": "Water", "artist": "Tyla"})
    assert say({"action": "whats_next"})  # nothing lined up yet still gets an answer
    assert "12" in say({"action": "set_time", "minutes": 12, "played": 4})
    for c in ({"action": "greeting"}, {"action": "thanks"}, {"action": "steer_clear"},
              {"action": "why_this", "reason": "the keys sit next to each other"}):
        assert say(c) and "{" not in say(c)


def test_steer_narrows_but_never_empties():
    lib = [track(1, 113, "8A", genre="amapiano"), track(2, 113, "8B", genre="gqom"),
           track(3, 122, "9A", genre="house"), track(4, 116, "3B", genre="amapiano")]
    s = Steer()
    assert not s.active and s.apply(lib) == lib
    s.update("gqom", "less")
    assert [t["id"] for t in s.apply(lib)] == [1, 3, 4]
    s.update("amapiano", "more")
    assert [t["id"] for t in s.apply(lib)] == [1, 4]
    s.update(mood="dark")
    assert [t["id"] for t in s.apply(lib, lib[0])] == [1]
    s.clear()
    s.update("trance", "only")  # nothing in the crate: the rule steps aside
    assert s.apply(lib) == lib


def test_mood_and_tempo_fade_after_a_few_picks():
    lib = [track(1, 113, "8A"), track(2, 118, "8A"), track(3, 108, "8A")]
    s = Steer()
    s.update(tempo="up")
    assert [t["id"] for t in s.apply(lib, lib[0])] == [2]
    for _ in range(MOOD_PICKS):
        assert s.active
        s.picked()
    assert not s.active and s.apply(lib, lib[0]) == lib


def test_voice_command_steers_brain_next(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        lib = {t["camelot"]: t["id"] for t in c.get("/library").json()}
        cur = lib["8A"]
        r = c.post("/voice/command", json={"text": "play something darker", "current_id": cur, "speak": False}).json()
        assert r["action"] == "steer" and r["steer"]["mood"] == "dark" and r["reply"]["text"]
        for _ in range(MOOD_PICKS):
            nxt = c.post("/brain/next", json={"current_id": cur}).json()["track"]
            assert nxt["camelot"].endswith("A")
        r = c.post("/voice/command", json={"text": "anything goes", "current_id": cur, "speak": False}).json()
        assert r["steer"]["active"] is False


def test_voice_command_answers_questions(tmp_path):
    c, _ = make_client(tmp_path, FakeJev(confidence=0.9))
    with c:
        ids = [t["id"] for t in c.get("/library").json()]
        c.post("/set/start", json={"vibe": "auto"})
        r = c.post("/voice/command", json={"text": "what's next", "current_id": ids[0], "next_id": ids[1],
                                            "speak": False}).json()
        assert r["track_id"] == ids[1] and r["title"]
        c.post("/brain/next", json={"current_id": ids[0]})
        r = c.post("/voice/command", json={"text": "why this one", "current_id": ids[0], "speak": False}).json()
        assert r["action"] == "why_this" and r["reply"]["text"]
        r = c.post("/voice/command", json={"text": "i love this", "current_id": ids[0], "speak": False}).json()
        assert r["action"] == "love" and r["track_id"] == ids[0]
