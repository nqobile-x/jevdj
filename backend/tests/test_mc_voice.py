"""The DJ on the mic: tone directions are performed, never read out, and album facts are never guessed."""

import asyncio
import random
from collections import deque

from app.brain import genres
from app.voice import mc_lines, song_facts
from app.voice.dj_voice import DELIVERY, DJVoice, split_delivery


def test_delivery_is_performed_not_shown():
    assert split_delivery("[hyped] Ayyy, that's Drake!") == ("hyped", "Ayyy, that's Drake!")
    assert split_delivery("[evil laugh] Hello [sigh] there") == (None, "Hello  there")
    assert split_delivery("Just talking") == (None, "Just talking")


def test_line_carries_its_tone_to_the_voice(tmp_path, monkeypatch):
    v = DJVoice("key", "m", tmp_path)
    v.written_share = 1.0
    said = {}
    monkeypatch.setattr(v, "_groq_line", lambda ctx: "[low and slow] It's late, it's PARTYNEXTDOOR.")
    monkeypatch.setattr(v, "_speak", lambda text, how=None: said.update(text=text, how=how))
    out = asyncio.run(v.line({"next_title": "Come and See Me", "next_artist": "PARTYNEXTDOOR"}))
    assert out["text"] == "It's late, it's PARTYNEXTDOOR." and out["source"] == "groq"
    assert said == {"text": out["text"], "how": "low and slow"}


def test_direction_reaches_only_the_voice_that_understands_it(tmp_path):
    v, sent = DJVoice("key", "m", tmp_path), []

    class Audio:
        def read(self):
            return b"RIFF"

    class Client:
        audio = type("A", (), {"speech": type("S", (), {"create": staticmethod(lambda **k: sent.append(k["input"]) or Audio())})})

    v._groq = Client()
    assert v._speak_groq("That's Drake!", tmp_path / "a.wav", "hyped")
    v.tts_model = "some-other-voice"
    assert v._speak_groq("That's Drake!", tmp_path / "b.wav", "hyped")
    assert sent == [f"[{DELIVERY['hyped'][0]}] That's Drake!", "That's Drake!"]
    assert v._speak_groq("x" * 201, tmp_path / "c.wav") is False  # too long for it: the next voice takes over


def test_album_is_only_named_when_song_and_artist_both_match():
    def hit(track, artist, album):
        return {"trackName": track, "artistName": artist, "collectionName": album}

    assert song_facts.pick_album([hit("Nights", "Someone Else", "Wrong"), hit("Nights", "Frank Ocean", "Blonde")],
                                 "Nights", "Frank Ocean") == "Blonde"
    assert song_facts.pick_album([hit("Nights", "Frank Ocean", "Nights - Single"),
                                  hit("Nights", "Frank Ocean", "Greatest Hits")], "Nights", "Frank Ocean") is None
    assert song_facts.pick_album([hit("Other", "Frank Ocean", "Blonde")], "Nights", "Frank Ocean") is None
    assert song_facts.pick_album([], "", "") is None


FACTS = {"title": "Nights", "artist": "Frank Ocean", "album": "Blonde", "name": ""}


def test_a_written_line_with_a_made_up_album_is_thrown_away():
    ok = mc_lines.claims_only_facts
    assert ok("Oh, that's Frank Ocean. Straight off Blonde!", FACTS, "")
    assert not ok("That's Frank Ocean, off Channel Orange.", FACTS, "")
    assert not ok("Frank Ocean, off that classic one.", {**FACTS, "album": ""}, "")
    assert not ok("Come on Thandi, it's Nights.", FACTS, "") and ok("Come on Thandi, it's Nights.", FACTS, "Thandi")
    raw = "[hyped] Frank Ocean, Channel Orange!\n[cool] Frank Ocean. Say less.\n[warm] Smooth, mellow, hazy, slow, midnight."
    assert DJVoice.best_line(raw, FACTS) == "[cool] Frank Ocean. Say less."
    assert DJVoice.best_line("[warm] Pure fire vibes!", FACTS) == ""


def test_the_book_only_says_what_it_knows_and_does_not_repeat():
    used = deque(maxlen=24)
    lines = [mc_lines.pick({**FACTS, "album": ""}, feel="mid", family="r&b", used=used, rng=random.Random(i)) for i in range(8)]
    assert len({text for _how, text in lines}) == 8
    assert all("Blonde" not in text and "{" not in text and how in DELIVERY for how, text in lines)
    assert mc_lines.pick({"title": "", "artist": "", "album": "", "name": ""}) is None


def test_every_book_line_can_be_said():
    facts = {"title": "Mnike", "artist": "Tyler ICU", "album": "Lucent", "name": "Thandi"}
    books = [mc_lines.LOUD, mc_lines.MID, mc_lines.QUIET, mc_lines.INTRO, mc_lines.SWITCH, *mc_lines.SCENES.values()]
    for how, line in (e for b in books for e in b):
        text = line.format(**facts)
        assert how in DELIVERY and DJVoice.sayable(text) and DJVoice.clean(text) == text, text
    assert set(mc_lines.SCENE_OF) <= set(genres.PROFILES)
