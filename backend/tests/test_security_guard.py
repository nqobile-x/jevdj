"""Hardening of the self-improvement system: only the NQ DJ app can drive or watch it."""

import json
import threading

import pytest

from app.brain import rules
from tests.test_api import FakeJev, make_client

EVIL = {"origin": "https://evil.example", "sec-fetch-site": "cross-site"}
LEARNING_WRITES = ["/brain/evolution/reset", "/brain/params/reset", "/brain/train-mixing"]


@pytest.fixture
def client(tmp_path):
    c, _ = make_client(tmp_path, FakeJev())
    with c:
        yield c


@pytest.mark.parametrize("path", LEARNING_WRITES)
def test_cross_site_page_cannot_reset_or_retrain_the_dj(client, path):
    assert client.post(path, headers=EVIL).status_code == 403


@pytest.mark.parametrize("headers", [
    {"sec-fetch-site": "cross-site"},             # browser hid the Origin but still flagged it
    {"origin": "null"},                           # sandboxed iframe or a file:// page
    {"origin": "http://127.0.0.1:9999"},          # another local server on a different port
])
def test_other_disguised_cross_site_writes_are_refused(client, headers):
    assert client.post("/brain/evolution/reset", headers=headers).status_code == 403


def test_dns_rebinding_host_is_refused_even_for_reads(client):
    assert client.get("/brain/evolution", headers={"host": "attacker.rebind.example"}).status_code == 403


def test_foreign_page_cannot_watch_the_live_set(client):
    with pytest.raises(Exception):
        with client.websocket_connect("/events", headers={"origin": "https://evil.example"}):
            pass


def test_the_app_itself_still_works(client):
    # Vite dev server origin, same-origin desktop/built UI, and no-Origin tools (curl, tests).
    assert client.post("/brain/params/reset", headers={"origin": "http://localhost:5173"}).status_code == 200
    assert client.post("/brain/params/reset", headers={"origin": "http://testserver"}).status_code == 200
    assert client.post("/brain/params/reset").status_code == 200
    assert client.get("/brain/evolution", headers=EVIL).status_code == 200  # reads pass; CORS hides the body
    with client.websocket_connect("/events", headers={"origin": "http://localhost:5173"}):
        pass


@pytest.mark.parametrize("bad", [
    {"kind": "anything"}, {"value": 5}, {"note": "x" * 301}, {"style": "x" * 41}, {"track_id": 0},
])
def test_feedback_input_is_bounded(client, bad):
    body = {"kind": "transition", "value": 1, "style": "long_blend", **bad}
    assert client.post("/feedback", json=body).status_code == 422


def test_only_one_training_run_at_a_time(client, monkeypatch):
    from app.brain import mixcraft

    started, release = threading.Event(), threading.Event()

    def slow_train(**_kw):
        started.set()
        release.wait(5)
        return {"before": {"score": 0, "smooth_pct": 0}, "after": {"score": 0, "smooth_pct": 0},
                "contexts": 0, "transitions": 0}

    monkeypatch.setattr(mixcraft, "train", slow_train)
    first: dict = {}
    t = threading.Thread(target=lambda: first.setdefault("r", client.post("/brain/train-mixing")))
    t.start()
    assert started.wait(5)
    assert client.post("/brain/train-mixing").status_code == 409
    release.set()
    t.join(5)
    assert first["r"].status_code == 200


def test_damaged_priors_file_never_breaks_a_transition(tmp_path, monkeypatch):
    path = tmp_path / "mix_priors.json"
    path.write_text(json.dumps({"priors": {
        "ctx": {"long_blend": "huge", "quick_cut": float("inf"), "smart_fade": 99, "rm -rf": 0.4},
        "bad": ["not", "a", "table"],
    }}), encoding="utf-8")
    monkeypatch.setattr(rules, "_PRIORS_PATH", path)
    monkeypatch.setattr(rules, "_priors_cache", None)
    assert rules.load_mix_priors() == {"ctx": {"smart_fade": 0.5}}
    path.write_text("{ half a fi", encoding="utf-8")
    monkeypatch.setattr(rules, "_priors_cache", None)
    assert rules.load_mix_priors() == {}


def test_priors_save_is_atomic_and_clean(tmp_path, monkeypatch):
    path = tmp_path / "mix_priors.json"
    monkeypatch.setattr(rules, "_PRIORS_PATH", path)
    rules.save_mix_priors({"ctx": {"long_blend": 3.0, "nope": 0.2}})
    assert json.loads(path.read_text())["priors"] == {"ctx": {"long_blend": 0.5}}
    assert not path.with_suffix(".json.tmp").exists()
