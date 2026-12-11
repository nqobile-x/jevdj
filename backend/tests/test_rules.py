from app.brain import rules


def track(i, bpm, camelot, energy=0.6, genre="amapiano", bars=96, vocal=None):
    period = 60 / bpm
    return {
        "id": i, "title": f"T{i}", "artist": "A", "bpm": bpm, "camelot": camelot, "energy": energy,
        "genre": genre, "beat_period": period, "first_downbeat": 0.0, "duration": bars * 4 * period + 5,
        "downbeats": [b * 4 * period for b in range(bars)],
        "vocal_bars": vocal if vocal is not None else [0.2] * bars,
        "outro_start": (bars - 32) * 4 * period, "intro_end": 16 * 4 * period,
    }


def test_bpm_ratio_half_double():
    assert rules.bpm_compatible(113, 118)
    assert not rules.bpm_compatible(113, 128)
    assert rules.bpm_compatible(90, 176)  # double time
    assert abs(rules.bpm_ratio(120, 60) - 1) < 1e-9


def test_candidates_filter_key_bpm_and_recent():
    cur = track(1, 113, "8A")
    lib = [cur, track(2, 114, "9A"), track(3, 112, "8B"), track(4, 128, "8A"), track(5, 113, "2A"), track(6, 113, "7A")]
    got = {t["id"] for t in rules.candidates(cur, lib, recent_ids=[6])}
    assert got == {2, 3}


def test_candidates_relax_when_starved():
    cur = track(1, 113, "8A")
    lib = [cur, track(2, 140, "3B")]
    assert [t["id"] for t in rules.candidates(cur, lib, [])] == [2]


def test_candidates_never_returns_current_or_excluded():
    cur = track(1, 113, "8A")
    lib = [cur, track(2, 113, "8A")]
    assert rules.candidates(cur, lib, recent_ids=[2], exclude_ids=[2]) == []


def test_pick_next_prefers_same_key_close_bpm():
    cur = track(1, 113, "8A", energy=0.6)
    best = track(2, 113, "8A", energy=0.65)
    worse = track(3, 118, "9A", energy=0.9)
    assert rules.pick_next(cur, [worse, best], "build")["id"] == 2


def test_style_variety_avoids_repeats():
    a, b = track(1, 113, "8A", energy=0.6), track(2, 113, "8A", energy=0.62)
    assert rules.pick_style(a, b, "build") == "long_blend"
    assert rules.pick_style(a, b, "build", recent=["long_blend"]) == "filter_fade"
    assert rules.pick_style(a, b, "build", recent=["long_blend", "filter_fade"]) == "wash_out"


def _energetic(i, bpm, bars=96, peak=(40, 56)):
    t = track(i, bpm, "8A", bars=bars)
    t["energy_bars"] = [0.9 if peak[0] <= b < peak[1] else 0.4 for b in range(bars)]
    return t


def test_club_mix_leaves_after_the_peak_not_at_the_outro():
    a = _energetic(1, 120)  # 2 s bars, 96 bars = 3.2 min, outro at bar 64
    plan = rules.plan_transition(a, track(2, 120, "8A"), "long_blend", shift_vocals=False, start_s=0, mix_style="club")
    assert plan.out_bar == 56 and plan.out_bar % 8 == 0
    radio = rules.plan_transition(a, track(2, 120, "8A"), "long_blend", shift_vocals=False, start_s=0, mix_style="radio")
    assert radio.out_bar == 64


def test_quick_mix_is_shorter():
    a = _energetic(1, 120, peak=(16, 32))
    plan = rules.plan_transition(a, track(2, 120, "8A"), "quick_cut", shift_vocals=False, start_s=0, mix_style="quick")
    assert 25 <= plan.out_bar <= 50


def test_drop_styles_enter_on_the_drop():
    b = _energetic(2, 120, peak=(24, 40))
    plan = rules.plan_transition(track(1, 120, "8A"), b, "quick_cut", shift_vocals=False)
    assert plan.mix_in_s == b["downbeats"][24]


def test_style_rules():
    a = track(1, 113, "8A", energy=0.6)
    assert rules.pick_style(a, track(2, 113, "8A", energy=0.62), "build") == "long_blend"
    assert rules.pick_style(a, track(3, 113, "2A"), "build") == "drum_bridge"
    assert rules.pick_style(a, track(4, 113, "8A", genre="deep house"), "build") == "filter_fade"
    assert rules.pick_style(track(5, 113, "8A", energy=0.85), track(6, 113, "8A", energy=0.7), "peak") == "echo_out"


def test_plan_is_beat_aligned_and_fits():
    a, b = track(1, 113, "8A"), track(2, 115, "9A")
    plan = rules.plan_transition(a, b, "long_blend")
    assert plan.mix_out_s in a["downbeats"]
    assert plan.mix_in_s in b["downbeats"]
    real_bars = plan.loop["bars"] if plan.loop else plan.bars  # a loop stretches the outro
    assert plan.out_bar + real_bars < len(a["downbeats"])
    assert abs(plan.rate - 113 / 115) < 1e-9


def test_vocal_shift_moves_to_instrumental_phrase():
    vocal = [0.2] * 96
    for i in range(64, 72):
        vocal[i] = 0.9
    a = track(1, 113, "8A", vocal=vocal)
    a["outro_start"] = a["downbeats"][64]
    b = track(2, 113, "8A")
    plan = rules.plan_transition(a, b, "quick_cut", shift_vocals=True)
    assert plan.shifted_for_vocals and plan.out_bar == 72
    assert rules.plan_transition(a, b, "quick_cut", shift_vocals=False).out_bar == 64


def test_short_outro_loops_instead_of_shortening():
    a = track(1, 113, "8A", bars=64)
    a["outro_start"] = a["downbeats"][48]
    plan = rules.plan_transition(a, track(2, 113, "8A"), "long_blend", shift_vocals=False)
    assert plan.out_bar == 48 and plan.bars == 32
    assert plan.loop == {"start_s": round(a["downbeats"][48], 4), "end_s": round(a["downbeats"][56], 4), "bars": 8}


def test_tempo_bridge_meets_in_the_middle():
    a, b = track(1, 113, "8A"), track(2, 124, "8A")  # 9.7% apart: too far to sync, close enough to bridge
    plan = rules.plan_transition(a, b, "long_blend", shift_vocals=False)
    meet_out = 113 * plan.tempo_ramp["out_rate"]
    meet_in = 124 * plan.rate
    assert abs(meet_out - meet_in) < 0.01
    assert abs(plan.rate - 1) <= 0.08 and abs(plan.tempo_ramp["out_rate"] - 1) <= 0.08
    assert rules.transition_smoothness(a, b) == 1


def test_key_clash_never_long_blends():
    a, b = track(1, 113, "8A", energy=0.6), track(2, 117, "12A", energy=0.57)
    plan = rules.plan_transition(a, b, "long_blend", shift_vocals=False)
    # Clashing keys never get a full blend: the drum bridge keeps the melodies apart.
    assert plan.style == "drum_bridge" and any("clash" in n for n in plan.notes)
    up = rules.plan_transition(a, track(3, 113, "2A", energy=0.8), "filter_fade", shift_vocals=False)
    assert up.style == "drum_bridge"  # rising energy into a clash: still blended, not rolled in
    ok = rules.plan_transition(a, track(4, 113, "9A"), "long_blend", shift_vocals=False)
    assert ok.style == "long_blend"


def test_huge_tempo_gap_forces_cut():
    plan = rules.plan_transition(track(1, 90, "8A"), track(2, 113, "8A"), "long_blend", shift_vocals=False)
    assert plan.style == "quick_cut" and plan.tempo_ramp is None and plan.rate == 1.0


def test_smoothness_scale():
    a = track(1, 113, "8A")
    assert rules.transition_smoothness(a, track(2, 113, "8A")) == 3
    assert rules.transition_smoothness(a, track(3, 114, "9A")) == 2
    assert rules.transition_smoothness(a, track(4, 113, "3B")) == 0


def test_switch_candidates_prefer_new_direction():
    cur = track(1, 113, "8A", energy=0.5, genre="amapiano")
    lib = [cur, track(2, 113, "8A", energy=0.52, genre="amapiano"), track(3, 118, "9A", genre="afro house"),
           track(4, 113, "8A", energy=0.8, genre="amapiano"), track(5, 140, "8A", genre="afro house")]
    got = [t["id"] for t in rules.switch_candidates(cur, lib, [])]
    assert set(got) == {3, 4}


def test_taste_bonus_penalises_skips_and_likes_favourites():
    t = track(2, 113, "8A", genre="amapiano")
    taste = {"genres": [("amapiano", 10), ("deep house", 2)], "skipped": {3: 2}}
    assert rules.taste_bonus(t, taste) > 0
    assert rules.taste_bonus(track(3, 113, "8A", genre="hip hop"), taste) < 0


def test_clean_tag_strips_site_watermarks():
    from app.analysis.analyser import clean_tag

    assert clean_tag("Your Body ft. Wizkid || FlexyJam.com") == "Your Body ft. Wizkid"
    assert clean_tag("Track (www.fakaza.com)") == "Track"
    assert clean_tag("Mr. Brown - Track") == "Mr. Brown - Track"


def test_long_dj_mixes_are_never_picked():
    cur = track(1, 113, "8A")
    mix = track(2, 113, "8A")
    mix["duration"] = 3200
    assert rules.candidates(cur, [cur, mix, track(3, 113, "9A")], []) == [rules.candidates(cur, [cur, track(3, 113, "9A")], [])[0]]


def test_auto_mix_style_resolves_and_plans():
    calm = track(1, 113, "8A", energy=0.45, genre="deep house", bars=96)
    nxt = track(2, 113, "8A", energy=0.5, genre="deep house", bars=96)
    assert rules.resolve_mix_style(calm, nxt, "warm-up", "auto") == "radio"
    assert rules.resolve_mix_style(calm, nxt, "cool-down", "auto") == "radio"
    long_calm = {**calm, "duration": 310.0}
    assert rules.resolve_mix_style(long_calm, nxt, "warm-up", "auto") == "club"

    build_a = _energetic(3, 120)
    build_a["energy"] = 0.65
    build_b = track(4, 120, "8A", energy=0.68)
    assert rules.resolve_mix_style(build_a, build_b, "build", "auto") == "club"

    short_a = track(5, 120, "8A", energy=0.6, bars=48)  # ~101s <= 135s
    assert rules.resolve_mix_style(short_a, build_b, "build", "auto") == "quick"
    assert rules.resolve_mix_style(build_a, track(6, 120, "3B"), "build", "auto") == "club"  # key clash is blended, not rushed
    assert rules.resolve_mix_style(build_a, track(7, 155, "8A"), "build", "auto") == "quick"
    peak_hip = track(8, 95, "8A", energy=0.82, genre="hip hop", bars=96)
    assert rules.resolve_mix_style(peak_hip, track(9, 95, "8A", energy=0.8), "peak", "auto") == "quick"

    radio_plan = rules.plan_transition(calm, nxt, "long_blend", shift_vocals=False, start_s=0, mix_style="auto", phase="warm-up")
    assert radio_plan.out_bar == 64
    assert any("auto (radio) mix:" in n for n in radio_plan.notes)

    club_plan = rules.plan_transition(build_a, build_b, "long_blend", shift_vocals=False, start_s=0, mix_style="auto", phase="build")
    assert club_plan.out_bar == 56
    assert any("auto (club) mix:" in n for n in club_plan.notes)

    quick_a = _energetic(10, 120, peak=(16, 32))
    quick_a["energy"] = 0.82
    quick_a["genre"] = "gqom"
    quick_plan = rules.plan_transition(quick_a, track(11, 120, "8A"), "quick_cut", shift_vocals=False, start_s=0, mix_style="auto", phase="peak")
    assert 25 <= quick_plan.out_bar <= 50
    assert any("auto (quick) mix:" in n for n in quick_plan.notes)


def test_smart_fade_options_and_planning():
    from app.brain.jev import STYLE_CRITERIA

    assert rules.TRANSITION_BARS["smart_fade"] == 16
    assert "smart_fade" in rules.LOOPABLE
    assert "smart_fade" in rules.SYNCED
    assert "smart_fade" in rules.TRANSITION_STYLES
    assert "smart_fade" in STYLE_CRITERIA

    a = track(1, 113, "8A", energy=0.65, genre="amapiano")
    b = track(2, 113, "8A", energy=0.45, genre="amapiano")
    assert rules.style_options(a, b, "build", "club", "smooth")[0] == "smart_fade"

    big_drop = track(3, 113, "8A", energy=0.30, genre="amapiano")
    assert "smart_fade" in rules.style_options(a, big_drop, "build", "club", "smooth")[:2]

    genre_b = track(4, 113, "8A", energy=0.65, genre="deep house")
    genre_opts = rules.style_options(a, genre_b, "build", "club", "smooth")
    assert genre_opts[0] == "filter_fade" and "smart_fade" in genre_opts

    warm_a = track(5, 113, "8A", energy=0.45, genre="amapiano")
    warm_b = track(6, 113, "8A", energy=0.48, genre="amapiano")
    assert rules.style_options(warm_a, warm_b, "warm-up", "radio", "smooth")[0] == "smart_fade"
    assert rules.style_options(warm_a, warm_b, "cool-down", "radio", "creative")[0] == "smart_fade"

    build_opts = rules.style_options(a, track(7, 113, "8A", energy=0.67, genre="amapiano"), "build", "club", "smooth")
    assert "smart_fade" in build_opts
    assert "smart_fade" not in rules.style_options(a, track(8, 113, "3B"), "build", "club", "smooth")

    plan = rules.plan_transition(a, b, "smart_fade", shift_vocals=False, start_s=0, mix_style="club")
    assert plan.style == "smart_fade" and plan.bars == 16
    assert plan.mix_out_s in a["downbeats"] and plan.mix_in_s in b["downbeats"]

    short_a = track(9, 113, "8A", bars=64)
    short_a["outro_start"] = short_a["downbeats"][52]
    loop_plan = rules.plan_transition(short_a, b, "smart_fade", shift_vocals=False, mix_style="radio")
    assert loop_plan.style == "smart_fade" and loop_plan.loop and loop_plan.loop["bars"] == 8

    clash_plan = rules.plan_transition(a, track(10, 113, "3B", energy=0.45), "smart_fade", shift_vocals=False)
    assert clash_plan.style == "drum_bridge"
    gap_plan = rules.plan_transition(track(11, 90, "8A"), b, "smart_fade", shift_vocals=False)
    assert gap_plan.style == "quick_cut"


def test_smart_transition_and_auto_pitch_bridge():
    from app.brain.jev import STYLE_CRITERIA

    assert rules.BRIDGE_LIMIT == 0.20
    assert rules.TRANSITION_BARS["smart_transition"] == 16
    assert "smart_transition" in rules.LOOPABLE
    assert "smart_transition" in rules.SYNCED
    assert "smart_transition" in rules.TRANSITION_STYLES
    assert "smart_transition" in STYLE_CRITERIA

    # Noticeable tempo gap (>3%) -> smart_transition leads
    a = track(1, 110, "8A", energy=0.6, genre="amapiano")
    b = track(2, 118, "8A", energy=0.62, genre="amapiano")
    assert rules.style_options(a, b, "build", "club", "smooth")[0] == "smart_transition"
    assert rules.style_options(a, b, "build", "club", "creative")[0] == "smart_transition"

    # Cross-genre mix -> smart_transition featured top-tier
    cross_b = track(3, 110, "8A", energy=0.62, genre="deep house")
    assert "smart_transition" in rules.style_options(a, cross_b, "build", "club", "smooth")[:2]
    assert rules.style_options(a, cross_b, "build", "club", "creative")[0] == "smart_transition"

    # Vocal-to-vocal overlap -> smart_transition leads
    vox_a = track(4, 113, "8A", energy=0.6, vocal=[0.7] * 96)
    vox_b = track(5, 113, "8A", energy=0.62, vocal=[0.65] * 96)
    assert rules.style_options(vox_a, vox_b, "build", "club", "smooth")[0] == "smart_transition"
    assert rules.style_options(vox_a, vox_b, "build", "club", "creative")[0] == "smart_transition"

    # Auto mode -> smart_transition featured
    assert rules.style_options(a, track(6, 110, "8A", energy=0.62), "build", "auto", "auto")[0] == "smart_transition"

    # Wide bridge up to 20% (100 -> 119 = 16% gap, 100 -> 123 = 18.7% gap)
    wide_a, wide_b = track(7, 100, "8A", energy=0.6), track(8, 123, "8A", energy=0.62)
    wide_plan = rules.plan_transition(wide_a, wide_b, "smart_transition", shift_vocals=False)
    assert wide_plan.style == "smart_transition"
    assert wide_plan.tempo_ramp is not None
    assert wide_plan.tempo_ramp["bars"] == 16
    assert abs(100 * wide_plan.tempo_ramp["out_rate"] - 123 * wide_plan.rate) < 0.01
    assert any("smart auto pitch: bridging 100->123 BPM smoothly" in n for n in wide_plan.notes)

    # Smart transition with >2% gap (110 -> 115 = 4.3% gap) also bridges with tempo_ramp
    mild_plan = rules.plan_transition(a, track(9, 115, "8A"), "smart_transition", shift_vocals=False)
    assert mild_plan.tempo_ramp is not None
    assert mild_plan.tempo_ramp["bars"] == 16
    assert any("smart auto pitch: bridging 110->115 BPM smoothly" in n for n in mild_plan.notes)


def test_same_song_and_dedupe_blocks_youtube_reuploads():
    def named(i, title, artist, bpm=123.0, cam="11A"):
        t = track(i, bpm, cam, energy=0.65, genre="afro house")
        t.update(title=title, artist=artist)
        return t

    trap_1 = named(1, "Trap En Los", "Black Motion, Nokwazi, Celimpilo, Taylor Kae")
    trap_2 = named(2, "Black Motion   Trap en los Official Audio ft  Nokwazi", "DV8 The Original Martin Vogelman")
    journey_1 = named(3, "Black Motion", "The Journey (ft. Toshi) [Official Video]", cam="11B")
    journey_2 = named(4, "The Journey ft. Toshi", "Black Motion", cam="11B")
    its_you_1 = named(5, "Black Motion", "It's You (ft. Miss P) [Official Video]")
    its_you_2 = named(6, "Black Motion featuring Miss P 'It's You'", "Defected Records")
    joy_1 = named(7, "Joy Joy ft. Brenden Praise", "Black Motion", cam="9A")
    joy_2 = named(8, "y2mate com   Black Motion   Joy Joy ft  Brenden Praise Official Audio GGAeYTQRWNc 1080p", "Boubacar Bako", cam="12B")
    joy_3 = named(9, "Black Motion", "Joy Joy (ft. Brenden Praise) [Official Video]", cam="9A")
    heart_1 = named(10, "Heartless Intentions ft. Dr Moruti", "Black Motion", cam="12A")
    heart_2 = named(11, "Black Motion", "Heartless Intentions (ft. Dr Moruti) [Official Video]", cam="12A")
    rejoice_1 = named(12, "Rejoice", "Bucie", cam="9B")
    rejoice_2 = named(13, "Rejoice ( Official Music Video )", "Bucie ft Black Motion", cam="11A")
    dist_1 = named(14, "Distance ft Feza", "Lwah Ndlunkulu & Mawhoo", bpm=146.0, cam="3A")
    dist_2 = named(15, "Distance", "Zulu Queens (Ft. Feza)", bpm=146.0, cam="3A")

    imali = named(20, "Imali ft. Nokwazi", "Black Motion")
    marry_me = named(21, "Marry Me", "Black Motion, Msaki", bpm=153.0, cam="3A")
    everything = named(22, "Black Motion x Afrotraction", "Everything (ft. Mo T) [Official Video]", bpm=94.0, cam="7A")

    assert rules.same_song(trap_1, trap_2)
    assert rules.same_song(journey_1, journey_2)
    assert rules.same_song(its_you_1, its_you_2)
    assert rules.same_song(joy_1, joy_2) and rules.same_song(joy_1, joy_3) and rules.same_song(joy_2, joy_3)
    assert rules.same_song(heart_1, heart_2)
    assert rules.same_song(rejoice_1, rejoice_2)
    assert rules.same_song(dist_1, dist_2)

    assert not rules.same_song(trap_1, imali)
    assert not rules.same_song(trap_1, marry_me)
    assert not rules.same_song(journey_1, everything)
    assert not rules.same_song(joy_1, heart_1)

    lib = [trap_1, trap_2, journey_1, journey_2, joy_1, joy_2, joy_3, imali]
    cands = rules.candidates(trap_1, lib, recent_ids=[])
    cand_ids = {t["id"] for t in cands}
    assert trap_2["id"] not in cand_ids
    assert len(cand_ids & {journey_1["id"], journey_2["id"]}) <= 1
    assert len(cand_ids & {joy_1["id"], joy_2["id"], joy_3["id"]}) <= 1
    assert imali["id"] in cand_ids
