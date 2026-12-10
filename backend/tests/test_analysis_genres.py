"""Analysis on synthetic drum loops per genre: tempo octave, beat phase and key."""

import pytest

from app.analysis.analyser import analyse_file
from app.analysis.camelot import key_to_camelot
from tests.synth import SR, drum_loop

sf = pytest.importorskip("soundfile")
mutagen_flac = pytest.importorskip("mutagen.flac")


@pytest.mark.parametrize("genre", ["house", "drum & bass", "afrobeats", "hip hop"])
def test_tempo_phase_and_key(tmp_path, genre):
    y, spec = drum_loop(genre)
    path = tmp_path / "loop.flac"
    sf.write(path, y, SR)
    tags = mutagen_flac.FLAC(path)
    tags["genre"] = genre
    tags.save()
    a = analyse_file(str(path))
    assert abs(a.bpm - spec["bpm"]) < 0.5  # drum & bass used to come out at 116, then 87
    off = a.first_downbeat % (60 / spec["bpm"])  # on the beat, not between beats
    assert min(off, 60 / spec["bpm"] - off) < 0.03
    assert a.camelot == key_to_camelot(spec["root"], "minor" if spec["minor"] else "major")
