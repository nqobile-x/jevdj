"""The beat grid sits on the kick, even when the first guess is far out, and syncopation does not move it."""

import json

import numpy as np

from app.analysis.analyser import kick_envelope, lock_to_kick
from app.analysis.regrid import moved

SR = 22050


def song(period, first, seconds=60, extra=None):
    y = np.zeros(int(seconds * SR), np.float32)
    t = np.arange(int(0.12 * SR)) / SR
    kick = np.sin(2 * np.pi * 55 * t) * np.exp(-t * 30)

    def hit(at, level):
        i = int(at * SR)
        if 0 <= i < len(y) - len(kick):
            y[i:i + len(kick)] += level * kick.astype(np.float32)

    for k in range(int((seconds - first) / period)):
        hit(first + k * period, 0.6)
        if extra:
            hit(first + (k + extra) * period, 0.9)
    return y


def worst(period, first, true_period, true_first, seconds):
    t = np.arange(true_first, seconds - 1, true_period)
    return float(np.max(np.abs((t - first + period / 2) % period - period / 2)))


def test_a_tempo_slightly_out_is_found_over_a_long_song():
    true = 60 / 113
    env = kick_envelope(song(true, 0.3, 380), SR)
    period, first, _ = lock_to_kick(env, SR, 60 / 113.04, 0.36, 380)
    assert abs(60 / period - 113) < 0.003
    assert worst(period, first, true, 0.3, 380) < 0.015


def test_a_grid_beside_the_kick_moves_onto_it():
    p = 60 / 113
    env = kick_envelope(song(p, 0.3), SR)
    for guess in (0.3, 0.375, 0.225):
        period, first, _ = lock_to_kick(env, SR, p, guess, 60)
        assert worst(period, first, p, 0.3, 60) < 0.015


def test_a_louder_sixteenth_does_not_pull_the_grid_over():
    p = 60 / 113
    env = kick_envelope(song(p, 0.3, extra=0.25), SR)
    period, first, _ = lock_to_kick(env, SR, p, 0.3, 60)
    assert worst(period, first, p, 0.3, 60) < 0.015


def test_moving_keeps_the_bars_in_step():
    down = [round(1.05 + 2 * k, 4) for k in range(100)]
    row = {"beat_period": 0.5, "first_beat": 0.05, "first_downbeat": 1.05, "downbeats": json.dumps(down),
           "intro_end": 17.05, "outro_start": 151.05}
    new = moved(row, 0.5002, 0.03)
    got = json.loads(new["downbeats"])
    assert len(got) == 100 and max(abs(a - b) for a, b in zip(got, down)) < 0.12
    assert abs(new["outro_start"] - got[75]) < 0.001 and abs(new["intro_end"] - got[8]) < 0.001
    assert moved(row, 0.5, 0.06) == {}
