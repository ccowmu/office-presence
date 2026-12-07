from presence.estimate import Estimate
from presence.text import duration, format_gear, format_plain
from presence.tracker import Snapshot

NOW = 1_800_000_000.0


def snap(**kw):
    base = {"stale": False, "updated": NOW - 10}
    base.update(kw)
    return Snapshot(**base)


def est(value, low, high):
    return Estimate(value, low, high)


def test_duration():
    assert duration(5) == "5s"
    assert duration(45 * 60) == "45m"
    assert duration(2 * 3600) == "2h"
    assert duration(2 * 3600 + 15 * 60) == "2h 15m"
    assert duration(3 * 86400 + 3600) == "3d 1h"


def test_names_and_more_people():
    s = snap(members=[("alice", NOW - 8100), ("bob", NOW - 2700)], estimate=est(4.2, 3, 5))
    assert format_plain(s, NOW) == "In the office: alice (2h 15m), bob (45m). About 4 people (3-5)."


def test_names_only():
    s = snap(members=[("alice", NOW - 60)], estimate=est(1.1, 1, 1))
    assert format_plain(s, NOW) == "In the office: alice (1m)."


def test_no_names():
    assert format_plain(snap(estimate=est(2.9, 2, 4)), NOW) == "About 3 people in the office (2-4)."


def test_one_person():
    assert format_plain(snap(estimate=est(1.0, 1, 1)), NOW) == "About 1 person in the office."


def test_empty_office():
    assert format_plain(snap(estimate=est(0.0, 0, 0)), NOW) == "Nobody is in the office."
    assert format_plain(snap(), NOW) == "Nobody is in the office."


def test_motion_with_no_devices():
    s = snap(estimate=est(0.0, 0, 0), motion_last=NOW - 120)
    assert format_plain(s, NOW) == "No devices seen, but motion 2m ago."


def test_motion_is_added_when_people_are_there():
    s = snap(members=[("alice", NOW - 60)], estimate=est(1.0, 1, 1), motion_last=NOW - 30)
    assert format_plain(s, NOW) == "In the office: alice (1m). Motion 30s ago."


def test_old_motion_in_an_empty_room():
    s = snap(estimate=est(0.0, 0, 0), motion_last=NOW - 7200)
    assert format_plain(s, NOW) == "Nobody is in the office."


def test_stale_data():
    s = snap(stale=True, updated=NOW - 3 * 3600)
    assert format_plain(s, NOW) == "No office data for 3h."


def test_no_data_ever():
    assert format_plain(snap(stale=True, updated=None), NOW) == "No office data yet."


def test_gear():
    s = snap(gear_online=["doorbot", "printer"], gear_offline=["ledbox"])
    assert format_gear(s, NOW) == "Online: doorbot, printer. Offline: ledbox."


def test_gear_unknown():
    assert format_gear(snap(), NOW) == "No club gear known yet."


def test_gear_stale():
    assert format_gear(snap(stale=True, gear_online=["doorbot"]), NOW) == "No office data for 10s."


def test_no_count_when_it_adds_nobody():
    s = snap(members=[("alice", NOW - 60)], estimate=est(1.0, 1, 2))
    assert format_plain(s, NOW) == "In the office: alice (1m)."
