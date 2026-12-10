"""Genre craft: profiles, tempo folding and genre-aware transition choices."""

from app.analysis.analyser import fold_period, infer_genre
from app.brain import genres, rules
from tests.test_rules import track


def test_profiles_match_tags_not_titles():
    assert genres.profile_for_genre("Afro House").family == "afro house"
    assert genres.profile_for_genre("Drum & Bass").family == "drum & bass"
    assert genres.profile_for_genre("hip-hop/rap").family == "hip hop"
    assert genres.profile_for_genre("Melodic Techno").family == "melodic"  # longest alias wins over techno
    assert genres.profile_for_genre("R&B/Soul").family == "r&b"
    assert genres.profile_for_genre("rock") is None
    assert genres.profile_for_genre("") is None
    rock = track(1, 120, "8A", genre="rock")
    rock["title"] = "Deep Purple House Party"
    assert genres.profile(rock) is None
    assert not rules._is_groove_genre(rock)  # the old substring check called this groove music


def test_groove_title_fallback_only_without_a_tag():
    t = track(1, 113, "8A", genre="")
    t["title"] = "Log Drum Madness (Amapiano Mix)"
    assert rules._is_groove_genre(t)
    t["title"] = "Deep Thoughts"
    assert not rules._is_groove_genre(t)


def test_fold_bpm_uses_the_genre_octave():
    assert genres.fold_bpm(88, "drum & bass") == 176  # used to be stuck at 88
    assert genres.fold_bpm(176, None) == 88  # unknown genres keep the old 85-175 fold
    assert genres.fold_bpm(146, "trap") == 73
    assert genres.fold_bpm(56, "amapiano") == 112
    assert genres.fold_bpm(150, "dubstep") == 150
    assert genres.fold_bpm(120, "hip hop") == 120  # uptempo hip hop is not halved to 60
    assert genres.fold_bpm(122, "r&b") == 122
    assert abs(60 / fold_period(60 / 87.0, "Drum & Bass") - 174) < 1e-6
    assert abs(60 / fold_period(60 / 180.0) - 90) < 1e-6


def test_infer_genre_spots_drum_and_bass():
    assert infer_genre(174.0, 0.8, 0.4, 0.2, 0.3) == "drum & bass"
    assert infer_genre(150.0, 0.7, 0.3, 0.5, 0.3) == "hip hop"


def test_hip_hop_pairs_cut_and_echo_instead_of_long_blends():
    a = track(1, 92, "8A", energy=0.6, genre="hip hop")
    b = track(2, 93, "8A", energy=0.62, genre="hip hop")
    opts = rules.style_options(a, b, "build", "club", "smooth")
    assert opts[0] in ("quick_cut", "echo_out")
    assert opts.index("long_blend") > opts.index("echo_out")
    assert not {"chop", "word_play"} & set(opts)  # smooth flair still adds no routines


def test_amapiano_keeps_its_long_blend_and_log_drum_swap():
    a = track(1, 113, "8A", energy=0.6)
    b = track(2, 113, "8A", energy=0.62)
    assert rules.pick_style(a, b, "build", flair="smooth") == "long_blend"
    assert "log_drum_swap" not in rules.style_options(a, b, "build", "club", "smooth")
    assert "log_drum_swap" in rules.style_options(a, b, "build", "club", "creative")


def test_genre_switch_hides_the_change():
    house = track(1, 124, "8A", energy=0.7, genre="house")
    rap = track(2, 96, "8A", energy=0.65, genre="hip hop")
    opts = rules.style_options(house, rap, "build", "club", "smooth")
    assert opts[0] == "echo_out"
    assert "wash_out" in opts[:3]


def test_drum_and_bass_lines_up_drops():
    a = track(1, 174, "8A", energy=0.8, genre="drum & bass", bars=160)
    b = track(2, 174, "8A", energy=0.85, genre="drum & bass", bars=160)
    opts = rules.style_options(a, b, "peak", "club", "creative")
    assert "double_drop" in opts[:3]
    assert rules.resolve_mix_style(a, b, "peak", "auto") in ("quick", "club")


def test_deep_house_gets_a_longer_blend_when_the_outro_allows():
    a = track(1, 120, "8A", genre="deep house", bars=200)
    b = track(2, 120, "8A", genre="deep house", bars=200)
    a["outro_start"] = a["downbeats"][120]
    plan = rules.plan_transition(a, b, "long_blend", shift_vocals=False, mix_style="radio")
    assert plan.bars == 64
    a["outro_start"] = a["downbeats"][160]  # 39 bars left: trimmed, not an 8-bar loop for a minute
    plan = rules.plan_transition(a, b, "long_blend", shift_vocals=False, mix_style="radio")
    assert plan.bars == 32
    a["outro_start"] = a["downbeats"][120]
    assert rules.plan_transition(a, b, "long_blend", shift_vocals=False, mix_style="club").bars == 32
    rap = track(3, 120, "8A", genre="hip hop")
    assert rules.plan_transition(a, rap, "long_blend", shift_vocals=False, mix_style="radio").bars <= 16


def test_vocal_shift_finds_the_nearest_earlier_phrase():
    bars = 40
    vocal = [0.9] * bars
    for b in range(16, 24):
        vocal[b] = 0.1  # bars 16-23 are instrumental
    t = track(1, 113, "8A", bars=bars, vocal=vocal)
    assert rules.shift_for_vocals(t, 20, 8) == 16  # used to skip bar 16 and give up


def test_key_matters_more_in_melodic_styles():
    trance_a = track(1, 136, "8A", genre="trance")
    rap_a = track(1, 90, "8A", genre="hip hop")
    trance_drop = (rules.rule_score(trance_a, track(2, 136, "8A", genre="trance"), "build")
                   - rules.rule_score(trance_a, track(3, 136, "3B", genre="trance"), "build"))
    rap_drop = (rules.rule_score(rap_a, track(2, 90, "8A", genre="hip hop"), "build")
                - rules.rule_score(rap_a, track(3, 90, "3B", genre="hip hop"), "build"))
    assert trance_drop > rap_drop > 0


def test_riding_the_tempo_follows_the_phase():
    cur = track(1, 120, "8A")
    up, down = track(2, 122, "8A"), track(3, 118, "8A")
    assert rules.tempo_ride(cur, up, "build") > 0 > rules.tempo_ride(cur, down, "build")
    assert rules.tempo_ride(cur, down, "cool-down") > 0
    assert rules.tempo_ride(cur, track(4, 140, "8A"), "build") == 0  # big jumps are not a ride


def test_playbook_gives_the_brain_genre_craft():
    a, b = track(1, 113, "8A"), track(2, 113, "8A")
    assert "log drum" in genres.playbook(a, b)
    switch = genres.playbook(track(1, 124, "8A", genre="house"), track(2, 96, "8A", genre="hip hop"))
    assert "genre switch" in switch
    assert genres.playbook(track(1, 120, "8A", genre=""), track(2, 120, "8A", genre="")).startswith("genres unknown")


def test_tempo_prior_follows_the_genre_tag():
    assert genres.tempo_prior("Drum & Bass") > 165
    assert 75 < genres.tempo_prior("hip hop") < 90
    assert genres.tempo_prior("") == 118.0
