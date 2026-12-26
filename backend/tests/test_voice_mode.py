"""Voice mode: command parsing, listener profile and DJ lines (no network)."""

import asyncio

from app.voice import commands
from app.voice.dj_voice import DJVoice, clean_name
from tests.test_api import FakeJev, make_client

TRACKS = [
    {"id": 1, "title": "Soweto Sunrise", "artist": "NQ DJ Originals", "genre": "amapiano"},
    {"id": 2, "title": "Gqom Rush", "artist": "NQ DJ Originals", "genre": "gqom"},
    {"id": 3, "title": "Water", "artist": "Tyla", "genre": "afrobeats"},
    {"id": 4, "title": "Mnike", "artist": "Tyler ICU", "genre": "amapiano"},
]


def act(text, current=None):
    return commands.parse(text, TRACKS, current)


def test_commands_map_to_actions():
    assert act("Switch it up!")["action"] == "switch"
    assert act("hey NQ DJ, something different please")["action"] == "switch"
    assert act("mix now")["action"] == "mix_now"
    assert act("skip this")["action"] == "mix_now"
    assert act("not this one")["action"] == "pick_another"
    assert act("pause")["action"] == "pause"
    assert act("carry on")["action"] == "play"
    assert act("turn it up") == {"action": "vibe", "vibe": "peak"}
    assert act("chill it down a bit, cool down") == {"action": "vibe", "vibe": "cool-down"}
    assert act("louder") == {"action": "volume", "delta": 0.15}
    assert act("volume to 40") == {"action": "volume", "level": 0.4}
    assert act("radio mode")["action"] == "fm_on"
    assert act("radio mode off")["action"] == "fm_off"
    assert act("stop talking")["action"] == "voice_off"
    assert act("auto on")["action"] == "auto_on"
    assert act("drop an ad-lib")["action"] == "adlib"
    assert act("hype it")["action"] == "adlib"
    assert act("who are you")["action"] == "who"
    assert act("")["action"] == "unknown"
    assert act("purple monkey dishwasher")["action"] == "unknown"


def test_smart_fade_voice_commands(tmp_path):
    for phrase in ("smart fade out", "fade out", "fade it out", "fade out now", "slowly stop", "outro fade"):
        assert act(phrase)["action"] == "fade_out", phrase
    for phrase in ("smart fade", "fade in", "fade into the next", "fade next", "smooth fade"):
        assert act(phrase)["action"] == "smart_fade", phrase

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r1 = c.post("/voice/command", json={"text": "smart fade out", "speak": False}).json()
        r2 = c.post("/voice/command", json={"text": "fade into the next", "speak": False}).json()
        assert r1["action"] == "fade_out" and r1["reply"]["text"]
        assert r2["action"] == "smart_fade" and r2["reply"]["text"]


def test_smart_transition_and_auto_pitch_voice_commands(tmp_path):
    for phrase in ("smart transition", "smart mix", "intelligent mix", "best transition"):
        assert act(phrase)["action"] == "smart_transition", phrase
    for phrase in ("auto pitch", "smart pitch", "smart auto pitch", "lock pitch", "match pitch"):
        assert act(phrase)["action"] == "auto_pitch", phrase

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r1 = c.post("/voice/command", json={"text": "smart transition", "speak": False}).json()
        r2 = c.post("/voice/command", json={"text": "smart auto pitch", "speak": False}).json()
        assert r1["action"] == "smart_transition" and r1["reply"]["text"]
        assert r2["action"] == "auto_pitch" and r2["reply"]["text"]


def test_smart_order_voice_commands(tmp_path):
    for phrase in ("smart order off", "order off", "disable smart order", "turn off smart order", "stop smart order"):
        assert act(phrase)["action"] == "smart_order_off", phrase

    expected = {
        "smart order": "auto",
        "auto order": "auto",
        "order the set": "auto",
        "arrange the set": "auto",
        "plan the set": "auto",
        "journey order": "journey",
        "build order": "build",
        "peak order": "peak",
        "peak time order": "peak",
        "wave order": "wave",
        "chill order": "chill",
        "afterhours order": "chill",
    }
    for phrase, shape in expected.items():
        got = act(phrase)
        assert got["action"] == "smart_order" and got["shape"] == shape, (phrase, got)

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        r1 = c.post("/voice/command", json={"text": "wave order", "speak": False}).json()
        r2 = c.post("/voice/command", json={"text": "stop smart order", "speak": False}).json()
        assert r1["action"] == "smart_order" and r1["shape"] == "wave" and r1["reply"]["text"]
        assert r2["action"] == "smart_order_off" and r2["reply"]["text"]

        c.post("/set/order", json={"active": True, "shape": "auto", "current_id": 1})
        c.post("/voice/command", json={"text": "turn it up", "speak": False})
        assert c.get("/set/order").json()["resolved_shape"] == "peak"


def test_play_requests_find_tracks():
    assert act("play Water by Tyla")["track_id"] == 3
    assert act("play some gqom")["track_id"] == 2
    assert act("can you play mnike")["track_id"] == 4
    assert act("play soweto sunrise", current=TRACKS[0])["action"] == "not_found"  # already playing
    assert act("play despacito") == {"action": "station", "query": "despacito"}  # not in the crate: go and find it
    assert act("what's playing", current=TRACKS[2]) == {"action": "now_playing", "title": "Water", "artist": "Tyla"}
    assert act("what song is this")["action"] == "nothing_playing"


def test_names():
    assert act("my name is thandi") == {"action": "set_name", "name": "Thandi"}
    assert act("call me Sipho Jr")["name"] == "Sipho Jr"
    assert clean_name("Zo\u00eb O'Neil-Smith!") == "Zo\u00eb O'Neil-Smith"
    assert clean_name("!!!") == ""
    assert len(clean_name("x" * 200)) == 32


def test_replies_use_the_name_and_never_crash():
    for a in list(commands.REPLIES):
        cmd = {"action": a, "title": "Water", "artist": "Tyla", "name": "Thandi", "query": "x", "vibe": "peak"}
        assert commands.reply(cmd, "Thandi")
        assert commands.reply(cmd, "")
    assert "Thandi" in commands.reply({"action": "set_name", "name": "Thandi"}, "Thandi")
    assert commands.reply({"action": "bogus"}, "")


def test_profile_and_command_api(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        assert c.get("/profile").json() == {"name": "", "needs_name": True}
        assert c.get("/health").json()["needs_name"] is True
        assert c.post("/profile", json={"name": "!!!"}).status_code == 400
        p = c.post("/profile", json={"name": "  Thandi  ", "speak": False}).json()
        assert p["name"] == "Thandi" and p["needs_name"] is False and "Thandi" in p["reply"]["text"]
        r = c.post("/voice/command", json={"text": "switch it up", "speak": False}).json()
        assert r["action"] == "switch" and "Thandi" in r["reply"]["text"] and r["reply"]["audio_url"] is None
        r = c.post("/voice/command", json={"text": "call me Sipho", "speak": False}).json()
        assert r["action"] == "set_name" and c.get("/profile").json()["name"] == "Sipho"
        r = c.post("/voice/command", json={"text": "cool down", "speak": False}).json()
        assert r["vibe"] == "cool-down" and c.get("/health").json()["phase"] == "cool-down"
        assert any(d["kind"] == "voice_cmd" for d in c.get("/decisions").json())
        said = c.post("/voice/say", json={"text": "Sharp, Sipho."}).json()
        assert said["text"] == "Sharp, Sipho." and "audio_url" in said
        assert c.post("/voice/say", json={"text": ""}).status_code == 422
        assert c.post("/voice/transcribe", files={"file": ("a.webm", b"x" * 10, "audio/webm")}).status_code == 400
        assert c.post("/voice/transcribe", files={"file": ("a.webm", b"x" * 2000, "audio/webm")}).status_code == 503
    # the name survives a restart
    c2, _ = make_client(tmp_path, FakeJev())
    with c2:
        assert c2.get("/profile").json()["name"] == "Sipho"


def test_template_lines_have_variety_and_no_blank_name(tmp_path):
    v = DJVoice("", "m", tmp_path, listener="")
    ctx = {"next_title": "Water", "next_artist": "Tyla", "phase": "build", "played": 3}
    for mode in ("intro", "next", "switch", "ident"):
        for _ in range(12):
            line = v._template({**ctx, "mode": mode})
            assert "{" not in line and " ," not in line and "  " not in line and "Water" in line or mode == "ident"
    named = DJVoice("", "m", tmp_path, listener="Thandi")
    assert any("Thandi" in named._template({**ctx, "mode": "intro"}) for _ in range(20))
    assert "NQ FM" in named._template({**ctx, "mode": "ident"})
    assert DJVoice.clean('"Next up: big tune \u2014 trust me"') == "Big tune - trust me"
    # the same text is spoken from the cache (no second synthesis)
    calls = []
    named.allow_robot = True  # the OS voice is opt-in
    named._speak_groq = lambda text, out, how=None: False
    named._speak_edge = lambda text, out, how=None: False
    named._speak_kokoro = lambda text, out: False
    import app.voice.local_tts as lt
    orig = lt.speak_to_file
    lt.speak_to_file = lambda text, out, voice="David", timeout=20: (calls.append(text), out.write_bytes(b"RIFF" + b"0" * 100))[1] > 0
    try:
        a = asyncio.run(named.say("Sharp, Thandi."))
        b = asyncio.run(named.say("Sharp, Thandi."))
    finally:
        lt.speak_to_file = orig
    assert a["audio_url"] and a["audio_url"] == b["audio_url"] and len(calls) == 1


def test_lines_are_spoken_like_a_dj_not_a_spec_sheet(tmp_path):
    from app.voice.dj_voice import TECHNICAL, spoken_artist, spoken_title, track_phrase

    assert spoken_title("Asibe Happy (Official Audio)") == "Asibe Happy"
    assert spoken_title("Mnike feat. Tumelo.za [Official Music Video]") == "Mnike"
    assert spoken_title("jevdj-mix-2026-10-25-16-07") == "" and spoken_title("Download") == ""
    assert spoken_artist("Kabza De Small, DJ Maphorisa, Ami Faku") == "Kabza De Small and DJ Maphorisa"
    assert track_phrase("Download", "") == "a fresh one" and track_phrase("x" * 9, "Tyla") == "xxxxxxxxx by Tyla"
    assert TECHNICAL.search("we're at 12:38, 112 BPM, 7A") and TECHNICAL.search("a 9A amapiano drop")
    assert not TECHNICAL.search("Eish, Kabza never misses. Turn this one up.")

    v = DJVoice("key", "m", tmp_path, listener="Thandi")
    ctx = {"next_title": "Water (Official Video)", "next_artist": "Tyla", "next_bpm": 117.0, "next_key": "8A",
           "current_title": "Mnike", "current_bpm": 113.0, "current_key": "7A", "energy_delta": 0.2, "phase": "peak",
           "played": 7, "mode": "next"}
    prompt = v._prompt(ctx)
    assert "117" not in prompt and "113" not in prompt and "8A" not in prompt and "BPM" not in prompt
    assert "Water by Tyla" in prompt and "Official" not in prompt

    # A model that reads out numbers anyway is overruled by a built-in line; with no natural
    # voice available the line is shown, not read by the robot voice.
    v._groq_line = lambda c: "We're at 117 BPM in 8A, so here comes Water."
    v._speak_groq = lambda text, out, how=None: False
    v._speak_edge = lambda text, out, how=None: False
    v._speak_kokoro = lambda text, out: False
    res = asyncio.run(v.line(ctx))
    assert res["source"] == "template" and "BPM" not in res["text"] and ("Water" in res["text"] or "Tyla" in res["text"])
    assert res["audio_url"] is None and res["silent"] is True


def test_technical_filter_and_rate_limit_fallback(tmp_path):
    from app.voice.dj_voice import TECHNICAL

    for bad in ("Sitting at 115 BPM right now", "Clean 8A blend coming", "It is 14:30 in Joburg", "Key of Am"):
        assert TECHNICAL.search(bad), bad

    v = DJVoice("key", "m", tmp_path, listener="Thandi")
    v._speak_groq = lambda text, out, how=None: False
    edge_calls = []

    def fake_edge(text, out, how=None):
        edge_calls.append(text)
        out.write_bytes(b"RIFF" + b"0" * 100)
        return True

    v._speak_edge = fake_edge
    v._speak_kokoro = lambda text, out: False
    res = asyncio.run(v.say("Sharp, Thandi. Keeping it moving."))
    assert res["silent"] is False and res["audio_url"] and edge_calls == ["Sharp, Thandi. Keeping it moving."]


def test_misheard_genres_and_name_only_on_the_name_angle(tmp_path):
    assert act("play some G-com")["track_id"] == 2
    assert act("play some ama piano")["action"] == "play_track"
    v = DJVoice("key", "m", tmp_path, listener="Thandi")
    ctx = {"next_title": "Water", "next_artist": "Tyla", "phase": "build", "played": 3, "mode": "next"}
    prompts = [v._prompt(ctx) for _ in range(12)]
    with_name = [p for p in prompts if "Listener: Thandi" in p]
    assert 0 < len(with_name) < len(prompts)
    assert all("by name" in p.split("ANGLE:")[1] for p in with_name)
    assert "Listener: Thandi" in v._prompt({**ctx, "mode": "intro"})


def test_smart_sampler_voice_commands(tmp_path):
    for phrase in ("train sampler", "train the sampler", "train auto sampler", "train smart sampler",
                   "teach sampler", "learn samples"):
        assert act(phrase)["action"] == "train_sampler", phrase

    for phrase in ("auto sampler off", "sampler off", "disable auto sampler", "stop auto sampler",
                   "turn off auto sampler", "disable sampler"):
        assert act(phrase)["action"] == "auto_sampler_off", phrase

    expected_modes = {
        "auto sampler": "auto",
        "smart sampler": "auto",
        "smart auto sampler": "auto",
        "enable auto sampler": "auto",
        "turn on auto sampler": "auto",
        "sampler mode": "auto",
        "stutter mode": "stutter",
        "chop mode": "chop",
        "loop sampler": "loop",
        "one shot mode": "shot",
    }
    for phrase, mode in expected_modes.items():
        got = act(phrase)
        assert got["action"] == "auto_sampler" and got["mode"] == mode, (phrase, got)

    for phrase in ("sample this", "capture sample", "grab a sample", "drop a sample",
                   "trigger sample", "play a sample", "live sample", "chop this"):
        assert act(phrase)["action"] == "sample_now", phrase

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        for text, action in [("train smart sampler", "train_sampler"), ("stutter mode", "auto_sampler"),
                             ("stop auto sampler", "auto_sampler_off"), ("drop a sample", "sample_now")]:
            res = c.post("/voice/command", json={"text": text, "speak": False}).json()
            assert res["action"] == action and res["reply"]["text"]

        for phrase in ("song sample mix", "sample mix", "sample mode mix", "play song samples"):
            got = act(phrase)
            assert got == {"action": "mix_style", "mix_style": "sample"}, (phrase, got)
        for phrase in ("smart song sample", "song sample", "sample of song"):
            assert act(phrase)["action"] == "sample_now", phrase
        for phrase in ("auto song sample", "smart song sample on"):
            assert act(phrase)["action"] == "auto_sampler", phrase

        ms_res = c.post("/voice/command", json={"text": "song sample mix", "speak": False}).json()
        assert ms_res["action"] == "mix_style" and ms_res["mix_style"] == "sample" and ms_res["reply"]["text"]
