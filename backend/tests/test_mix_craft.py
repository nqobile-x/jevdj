"""Smooth mixing: NQ DJ blends records instead of throwing them in, and the mix craft trainer learns."""

import random

import pytest

from app.brain import mixcraft, rules
from tests.test_rules import track


def _station_pairs(n=400, seed=3):
    """Open-format SA station pairs: random keys, house-family tempos, mixed energy."""
    rng = random.Random(seed)
    keys = [f"{i}{m}" for i in range(1, 13) for m in "AB"]
    genres = ["amapiano", "afro house", "deep house"]
    for k in range(n):
        g = rng.choice(genres)
        a = track(2 * k, rng.uniform(112, 122), rng.choice(keys), energy=round(rng.uniform(0.4, 0.9), 2), genre=g)
        b = track(2 * k + 1, rng.uniform(112, 122), rng.choice(keys), energy=round(rng.uniform(0.4, 0.9), 2),
                  genre=rng.choice(genres))
        yield a, b, rng.choice(mixcraft.PHASES), rng


@pytest.mark.trained_priors
def test_station_mixes_are_blends_not_throw_ins():
    smooth = total = 0
    for a, b, phase, rng in _station_pairs():
        style = rules.pick_style(a, b, phase, [], "auto", "auto", {}, rng, 0.12)
        plan = rules.plan_transition(a, b, style, start_s=0.0, mix_style="auto", flair="auto", rng=rng, phase=phase)
        total += 1
        smooth += plan.style not in rules.THROWN and plan.bars >= 8
    assert smooth / total >= 0.9, f"only {smooth}/{total} smooth"


@pytest.mark.trained_priors
def test_clashing_keys_get_the_drum_bridge_not_a_cut():
    a, b = track(1, 116, "8A", energy=0.6), track(2, 117, "2B", energy=0.62)
    for phase in mixcraft.PHASES:
        assert rules.pick_style(a, b, phase, mix_style="auto", flair="auto") == "drum_bridge"
    plan = rules.plan_transition(a, b, "long_blend", phase="build")
    assert plan.style == "drum_bridge" and plan.bars == 16


def test_turnt_peak_leads_with_fire_blends_outside_cut_genres():
    a, b = track(1, 116, "8A", energy=0.8), track(2, 116, "9A", energy=0.9)
    opts = rules.style_options(a, b, "peak", "club", "turnt")
    first_trick = min(opts.index(s) for s in opts if s in rules.THROWN)
    assert opts[0] not in rules.THROWN and first_trick >= 3


def test_hip_hop_keeps_its_cuts():
    a, b = track(1, 92, "8A", genre="hip hop"), track(2, 93, "3B", genre="hip hop")
    assert "chop" in rules.style_options(a, b, "peak", "club", "turnt")


def test_critic_prefers_smooth_and_key_safe_moves():
    a, b = track(1, 116, "8A"), track(2, 116, "2B")  # clashing keys
    bridge = rules.plan_transition(a, b, "drum_bridge", phase="build")
    cut = rules.plan_transition(a, b, "quick_cut", phase="build")
    assert mixcraft.critique(a, b, bridge, "build") > mixcraft.critique(a, b, cut, "build")
    same = track(3, 116, "8A")
    blend = rules.plan_transition(a, same, "long_blend", phase="warm-up")
    chop = rules.plan_transition(a, same, "chop", phase="warm-up")
    assert mixcraft.critique(a, same, blend, "warm-up") > mixcraft.critique(a, same, chop, "warm-up")


def test_self_play_training_learns_priors_without_hurting_the_mix():
    out = mixcraft.train(transitions=600, rounds=2, save=False, log=lambda _m: None)
    assert out["contexts"] > 20
    assert out["after"]["score"] >= out["before"]["score"] - 0.01
    assert out["after"]["smooth_pct"] >= 90


def test_pick_style_follows_trained_priors():
    a, b = track(1, 116, "8A", energy=0.6), track(2, 116, "9A", energy=0.6)
    ctx = rules.mix_context(a, b, "build")
    opts = rules.style_options(a, b, "build", "auto", "auto")
    runner_up = opts[1]
    pushed = {ctx: {runner_up: 0.5, opts[0]: -0.5}}
    assert rules.pick_style(a, b, "build", mix_style="auto", flair="auto", priors=pushed) == runner_up


@pytest.mark.trained_priors
def test_trained_priors_keep_every_genre_at_mastery():
    """Training for smoothness must never cost a genre its own craft (jersey club keeps its chops)."""
    from app.brain import genres, trainer

    rep = trainer.evaluate_all_genres()
    assert rep["perfect_genres"] == len(genres.PROFILES), f"Lowest: {rep['lowest_genre']}"
