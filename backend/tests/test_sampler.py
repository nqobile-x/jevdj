"""Smart Auto Sampler bank mining, learning weights, crate training, and API endpoints."""

from app.db import SAMPLER_MODES, SAMPLER_PADS, Database
from tests.test_api import FakeJev, make_client


def _rich_track(i: int, bpm: float, camelot: str, genre: str, vocals: list[float], energies: list[float],
                with_downbeats: bool = True):
    period = 60.0 / bpm
    bar_s = 4.0 * period
    n = max(len(vocals), len(energies))
    return {
        "id": i,
        "path": f"/tmp/{i}.wav",
        "title": f"Track {i}",
        "artist": f"Artist {i}",
        "genre": genre,
        "duration": n * bar_s + 4.0,
        "bpm": bpm,
        "beat_period": period,
        "first_beat": 0.0,
        "first_downbeat": 0.5,
        "key_name": "Am",
        "camelot": camelot,
        "key_confidence": 0.9,
        "energy": sum(energies) / len(energies),
        "energy_bars": energies,
        "vocal_bars": vocals,
        "downbeats": [0.5 + b * bar_s for b in range(n)] if with_downbeats else [],
        "intro_end": 2 * bar_s,
        "outro_start": max(2 * bar_s, (n - 2) * bar_s),
    }


def test_sampler_constants_and_mine_sampler_bank(tmp_path):
    assert "log_drum" in SAMPLER_PADS and "live_mashup" in SAMPLER_PADS
    assert SAMPLER_MODES == ("auto", "shot", "loop", "stutter", "chop")

    db = Database(tmp_path / "sampler.db")
    t_amapiano = _rich_track(
        1, 113.0, "8A", "amapiano",
        vocals=[0.9, 0.1, 0.1, 0.12, 0.15, 0.1, 0.1, 0.95],
        energies=[0.95, 0.4, 0.5, 0.92, 0.6, 0.5, 0.4, 0.99],
    )
    t_vocal_peak = _rich_track(
        2, 124.0, "9A", "house",
        vocals=[0.1, 0.1, 0.2, 0.92, 0.2, 0.15, 0.1, 0.1],
        energies=[0.4, 0.5, 0.6, 0.85, 0.5, 0.5, 0.4, 0.4],
    )
    t_mashup = _rich_track(
        3, 122.0, "7A", "afro house",
        vocals=[0.1, 0.1, 0.78, 0.82, 0.79, 0.81, 0.1, 0.1],
        energies=[0.4, 0.4, 0.76, 0.80, 0.78, 0.77, 0.4, 0.4],
        with_downbeats=False,
    )
    t_no_bpm = {"id": 4, "title": "Broken", "bpm": None, "duration": 180.0}

    bank = db.mine_sampler_bank([t_amapiano, t_vocal_peak, t_mashup, t_no_bpm], limit=2)
    assert len(bank) == 2
    assert bank[0]["score"] >= bank[1]["score"]
    assert all(b["track_id"] != 4 for b in bank)

    full_bank = {b["track_id"]: b for b in db.mine_sampler_bank([t_amapiano, t_vocal_peak, t_mashup], limit=8)}
    assert full_bank[1]["best_pad"] in ("log_drum", "beat_chunk")
    assert full_bank[1]["best_mode"] in ("chop", "loop")
    assert 4.0 < full_bank[1]["slice_s"] < 12.0  # skipped first 2 & last 2 bars (picked bar 3)
    assert full_bank[2]["best_pad"] in ("song_adlib", "vocal_chunk")
    assert full_bank[2]["best_mode"] in ("stutter", "shot")
    assert full_bank[3]["best_pad"] == "live_mashup" and full_bank[3]["best_mode"] == "loop"
    assert full_bank[3]["slice_s"] > 0.0  # fallback timing when downbeats is empty


def test_train_sampler_and_crate_profile_empty_and_populated(tmp_path):
    db = Database(tmp_path / "train.db")
    empty_prof = db.train_crate_profile()
    assert empty_prof["sampler_bank"] == [] and empty_prof["trained_sampler"] == {}

    tid = db.upsert_track(
        {
            "path": str(tmp_path / "a.wav"),
            "title": "Log Hook",
            "artist": "Kabza",
            "genre": "amapiano",
            "duration": 180.0,
            "bpm": 113.0,
            "beat_period": 60.0 / 113.0,
            "first_beat": 0.0,
            "first_downbeat": 0.0,
            "key_name": "Am",
            "camelot": "8A",
            "key_confidence": 0.9,
            "energy": 0.72,
            "energy_bars": [0.5, 0.5, 0.7, 0.9, 0.85, 0.6, 0.5, 0.4],
            "vocal_bars": [0.1, 0.1, 0.6, 0.75, 0.2, 0.15, 0.1, 0.1],
            "downbeats": [b * 4 * (60.0 / 113.0) for b in range(8)],
            "intro_end": 4.0,
            "outro_start": 150.0,
        },
        mtime=1.0,
    )
    db.add_feedback(None, "sampler", -1.0, "log_drum", tid, "explicit user dislike")
    res = db.train_sampler()
    ls = res["learned_sampler"]
    assert res["sampler_bank"] and res["sampler_bank"][0]["track_id"] == tid
    # Existing user rating on log_drum is preserved, not overwritten by prior.
    assert ls["log_drum"]["down"] == 1.0 and ls["log_drum"]["up"] == 0.0
    for key in ("beat_chunk", "mode:chop", "vocal_chunk", "song_adlib", "live_mashup", "mode:stutter", "mode:auto", "mode:loop"):
        assert key in ls and ls[key]["bonus"] > 0

    prof = db.train_crate_profile()
    assert "sampler_bank" in prof and "trained_sampler" in prof and len(prof["sampler_bank"]) >= 1


def test_sampler_api_endpoints_and_feedback(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        bad = c.post("/feedback", json={"kind": "sampler", "value": 1})
        assert bad.status_code == 400

        fb = c.post("/feedback", json={"kind": "sampler", "style": "log_drum", "value": 1, "note": "fire"}).json()
        assert 0 < fb["sampler"]["log_drum"]["bonus"] <= 0.5 and "learned" in fb

        tr = c.post("/sampler/train").json()
        assert tr["ok"] is True and tr["bank"] and tr["sampler"] and tr["profile"]["sampler_bank"]
        decs = c.get("/decisions?limit=10").json()
        assert any(d["kind"] == "training" and d["question"] == "train smart auto sampler" for d in decs)

        st = c.get("/sampler/status").json()
        assert st["sampler"] and st["bank"]

        lrn = c.get("/learning").json()
        assert "sampler" in lrn and lrn["sampler"]

        btr = c.post("/brain/train").json()
        assert "sampler" in btr and "sampler_bank" in btr["profile"]

        sb = c.post("/brain/soundboard", json={
            "pad": "vocal_chunk",
            "label": "VOCAL CHUNK",
            "source": "jev",
            "reason": "peak phrase stutter",
            "mode": "stutter",
            "track_id": 1,
            "slice_s": 32.5,
        }).json()
        assert "decision_id" in sb
        sdecs = c.get("/decisions?limit=5").json()
        match = next(d for d in sdecs if d["id"] == sb["decision_id"])
        assert match["question"] == "smart auto sampler"
        assert match["extra"] == {"pad": "vocal_chunk", "mode": "stutter", "track_id": 1, "slice_s": 32.5}

        rst = c.post("/learning/reset").json()
        assert rst == {"styles": {}, "sampler": {}}
        assert c.get("/sampler/status").json()["sampler"] == {}


def test_smart_song_sample_window_plan_transition_and_pick(tmp_path):
    from app.brain import rules
    from tests.test_rules import track

    assert rules.MIX_STYLES["sample"] == (24, 48)
    # Track with clear energy+vocal hook around bars 36..52
    energies = [0.4] * 36 + [0.95] * 16 + [0.45] * 44
    vocals = [0.1] * 36 + [0.90] * 16 + [0.15] * 44
    a = {**track(1, 114, "8A", energy=0.65, bars=96, vocal=vocals), "energy_bars": energies, "outro_start": 180.0}
    b = {**track(2, 114, "9A", energy=0.70, bars=96, vocal=vocals), "energy_bars": energies}

    win = rules.smart_song_sample_window(a)
    assert 32 <= win["hook_bar"] <= 40
    assert win["in_bar"] <= win["hook_bar"] and win["in_bar"] % 4 == 0
    assert win["out_bar"] >= win["in_bar"] + 4 and win["dur_s"] > 0

    # Short <= 4 bar track falls back safely
    short_t = track(3, 120, "8A", bars=4)
    swin = rules.smart_song_sample_window(short_t)
    assert swin["in_bar"] == 0 and swin["out_bar"] == 3

    opts = rules.style_options(a, b, "build", mix_style="sample", flair="smooth")
    assert opts[0] == "smart_transition"

    plan = rules.plan_transition(a, b, "smart_transition", mix_style="sample", flair="auto", start_s=0.0)
    assert any("smart song sample (auto)" in n for n in plan.notes)
    assert any("smart song sample: entering incoming at hook bar" in n for n in plan.notes)
    assert plan.mix_in_s == round(b["downbeats"][rules.smart_song_sample_window(b)["in_bar"]], 4) or abs(plan.mix_in_s - rules.smart_song_sample_window(b)["in_s"]) < 0.05

    c, _ = make_client(tmp_path, FakeJev())
    with c:
        ms = c.post("/set/mix-style", json={"mix_style": "sample"})
        assert ms.status_code == 200 and ms.json() == {"mix_style": "sample"}

        pick_explicit = c.post("/sampler/pick", json={"current_id": 1, "track_id": 2}).json()
        assert pick_explicit["track_id"] == 2
        assert {"title", "artist", "bpm", "camelot", "best_pad", "best_mode",
                "slice_s", "hook_in_s", "hook_out_s", "dur_s", "score"} <= pick_explicit.keys()

        pick_auto = c.post("/sampler/pick", json={"current_id": 1, "mode": "auto"}).json()
        assert pick_auto["track_id"] != 1 and pick_auto["dur_s"] == 8.0

