"""When the whole crate has played, the set must rotate, not ping-pong, and 'switch it up' must still land."""
from app.brain import rules
from tests.test_rules import track


def _lib():
    keys = ["8A", "9A", "8B", "7A", "10A", "9B", "8A", "9A"]
    return [track(i, 112 + i % 3, keys[i - 1])
            for i in range(1, 9)]


def _simulate(picker, steps=40):
    lib = _lib()
    cur, played = lib[0], [lib[0]["id"]]
    for _ in range(steps):
        recent = list(reversed(played))  # newest first, as main.py builds it
        cands = picker(cur, lib, recent)
        assert cands, "ran dry"
        cur = cands[0]
        played.append(cur["id"])
    return played


def test_full_crate_rotates_instead_of_ping_pong():
    played = _simulate(lambda c, lib, r: rules.candidates(c, lib, r))
    tail = played[8:]
    # Every window of 4 consecutive picks has 4 different tracks (no A-B-A-B).
    for i in range(len(tail) - 3):
        assert len(set(tail[i:i + 4])) == 4, tail
    assert len(set(tail)) >= 5  # was 2 (ping-pong) before the fix


def test_switch_it_up_never_dead_ends_after_crate_played():
    played = _simulate(lambda c, lib, r: rules.switch_candidates(c, lib, r))
    assert len(played) == 41


def test_repeat_pool_keeps_current_and_excluded_out():
    lib = _lib()
    pool = rules.repeat_pool(lib[0], lib, [t["id"] for t in lib], exclude_ids=[5])
    ids = {t["id"] for t in pool}
    assert pool and 1 not in ids and 5 not in ids
