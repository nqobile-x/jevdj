import pytest

from app.brain import rules


@pytest.fixture(autouse=True)
def _rules_without_trained_priors(request, monkeypatch):
    """Rule tests check the hand-written craft on its own; the trained mix priors get their own tests.

    Mark a test with @pytest.mark.trained_priors to run it with the shipped mix_priors.json."""
    if request.node.get_closest_marker("trained_priors"):
        monkeypatch.setattr(rules, "_priors_cache", None)
    else:
        monkeypatch.setattr(rules, "_priors_cache", {})
    yield


def pytest_configure(config):
    config.addinivalue_line("markers", "trained_priors: run with the shipped trained mix priors")
