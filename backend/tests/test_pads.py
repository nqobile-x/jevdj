"""Soundboard sounds: the pad kit and the clean ad-libs."""

import io
import struct

import numpy as np
import soundfile as sf

from app.analysis import adlib, padkit
from tests.test_api import client  # noqa: F401 - the fixture

SR = padkit.SR
ALWAYS = {"air_horn", "dub_siren", "log_drum", "whistle", "riser", "crash", "claps"}


def fl_wav(y, sr=SR):
    """An FL Studio style .wav: Ogg Vorbis inside a RIFF header."""
    ogg = io.BytesIO()
    sf.write(ogg, y, sr, format="OGG", subtype="VORBIS")
    data = ogg.getvalue()
    fmt = struct.pack("<HHIIHH", 0x674F, 1, sr, 24000, 1, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


def test_the_kit_works_without_fl_studio(tmp_path, monkeypatch):
    monkeypatch.setenv("FL_STUDIO_PACKS", "")
    kit = padkit.build(tmp_path / "pads")
    assert not kit["fl"] and set(kit["pads"]) == ALWAYS
    for clips in kit["pads"].values():
        for c in clips:
            y, sr = sf.read(tmp_path / "pads" / c["file"], always_2d=True)
            assert sr == SR and 0.05 < padkit.level(y.T) < 0.4 and np.abs(y).max() <= 0.91


def test_fl_studio_sounds_are_unwrapped_and_levelled(tmp_path, monkeypatch):
    packs = tmp_path / "Packs"
    (packs / "Vocals").mkdir(parents=True)
    t = np.arange(SR) / SR
    quiet = np.concatenate([np.zeros(SR // 2), 0.02 * np.sin(2 * np.pi * 300 * t)])
    (packs / "Vocals" / "VOC Lets Go.wav").write_bytes(fl_wav(quiet))
    (packs / "Vocals" / "VOC Yeah.wav").write_bytes(b"RIFF broken")
    monkeypatch.setenv("FL_STUDIO_PACKS", str(packs))
    kit = padkit.build(tmp_path / "pads")
    assert kit["fl"] and [c["name"] for c in kit["pads"]["shout"]] == ["Let's go"]  # the broken one is left out
    y, _ = sf.read(tmp_path / "pads" / kit["pads"]["shout"][0]["file"], always_2d=True)
    assert abs(len(y) / SR - 1.0) < 0.05  # the silence in front is gone
    assert padkit.level(y.T) > 0.15


def test_a_tail_sound_is_loudest_where_it_lands():
    y = np.random.default_rng(1).standard_normal((1, SR * 3)).astype(np.float32)
    out = padkit.finish(y, 2.0, tail=True)[0]
    assert len(out) == SR * 2
    assert np.abs(out[-SR // 4:]).mean() > 3 * np.abs(out[:SR // 2]).mean()


def test_only_whole_phrases_with_air_around_them_count():
    n = 8 * SR
    voice = np.zeros((2, n), np.float32)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * 330 * t).astype(np.float32) * 0.3
    for a, b in ((1.0, 1.8), (3.0, 3.1), (4.0, 7.5)):  # a phrase, a click, a whole line
        voice[:, int(a * SR):int(b * SR)] = tone[int(a * SR):int(b * SR)]
    got = adlib.phrases(voice, np.full_like(voice, 0.05))
    assert len(got) == 1 and abs(got[0]["from"] - 1.0) < 0.05 and abs(got[0]["to"] - 1.8) < 0.05
    assert adlib.phrases(np.zeros_like(voice), voice) == []


def test_adlibs_come_out_of_a_song_with_the_singers_timing(tmp_path):
    from tests.test_mashup import record, track

    music, _ = record(tmp_path / "beat.wav", 130, voice=False)
    said = np.zeros(music.shape[1], np.float32)
    t = np.arange(int(0.8 * SR)) / SR
    word = 0.3 * np.sin(2 * np.pi * (420 + 60 * np.sin(2 * np.pi * 3 * t)) * t) * np.hanning(len(t))
    for i, at in enumerate(np.arange(20.125, 110, 7.0)):  # 0.125 s = a quarter beat late
        said[int(at * SR):int(at * SR) + len(t)] += word * (1 if i % 2 else 0.9)
    sf.write(tmp_path / "song.wav", (music + said).T, SR)
    song = track(5, tmp_path / "song.wav", vocal_bars=[0.6] * 64)
    clips = adlib.make(song, tmp_path / "stems", "song")
    assert 1 <= len(clips) <= adlib.KEEP
    assert all((tmp_path / "stems" / c["file"]).is_file() and c["seconds"] <= adlib.LONG + 0.2 for c in clips)
    assert min(((c["start"] - 20.125) % 7 + 1) % 7 for c in clips) < 1.4
    assert adlib.windows({**song, "vocal_bars": [0.0] * 64}) == []


def test_pads_and_adlibs_over_the_api(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FL_STUDIO_PACKS", "")
    kit = client.get("/pads").json()
    horn = kit["pads"]["air_horn"][0]
    assert client.get(horn["url"].removeprefix("/api")).status_code == 200
    assert client.get("/pads/..%2Fkit.json").status_code == 404
    assert client.get("/adlibs/clip/kit.json").status_code == 404
    assert client.post("/adlibs/99999/prepare").status_code == 404
    assert client.get("/adlibs/1").json() == {"status": "none", "clips": []}


def test_pad_ratings_teach_the_new_pads(client):  # noqa: F811
    r = client.post("/feedback", json={"kind": "sampler", "value": 1, "style": "riser"})
    assert r.status_code == 200 and r.json()["sampler"]["riser"]["bonus"] > 0
