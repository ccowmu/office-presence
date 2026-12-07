from presence.text import duration, format_gear, format_plain
from presence.tracker import Snapshot

NOW = 1_800_000_000.0


def snap(**kw):
    base = {"stale": False, "updated": NOW - 10}
    base.update(kw)
    return Snapshot(**base)


def test_duration():
    assert duration(5) == "5s"
    assert duration(45 * 60) == "45m"
    assert duration(2 * 3600) == "2h"
    assert duration(2 * 3600 + 15 * 60) == "2h 15m"
    assert duration(3 * 86400 + 3600) == "3d 1h"


def test_members_and_others():
    s = snap(members=[("alice", NOW - 8100), ("bob", NOW - 2700)], others=2)
    assert format_plain(s, NOW) == (
        "In the office: alice (2h 15m), bob (45m). About 2 other people."
    )


def test_one_other_person():
    assert format_plain(snap(others=1), NOW) == "In the office: about 1 person, not registered."


def test_empty_office():
    assert format_plain(snap(), NOW) == "Nobody is in the office."


def test_motion_with_no_devices():
    s = snap(motion_last=NOW - 120)
    assert format_plain(s, NOW) == (
        "No known devices in the office, but the motion sensor saw movement 2m ago."
    )


def test_motion_is_appended_when_people_are_there():
    s = snap(members=[("alice", NOW - 60)], motion_last=NOW - 30)
    assert format_plain(s, NOW) == "In the office: alice (1m). Last motion 30s ago."


def test_old_motion_is_not_shown_for_empty_room():
    assert format_plain(snap(motion_last=NOW - 7200), NOW) == "Nobody is in the office."


def test_stale_data_is_never_reported_as_empty():
    s = snap(stale=True, updated=NOW - 3 * 3600)
    assert format_plain(s, NOW) == (
        "I can't see the office right now. The newest presence data is 3h old."
    )


def test_no_data_ever():
    s = snap(stale=True, updated=None)
    assert format_plain(s, NOW) == "I can't see the office right now. No presence data has arrived."


def test_gear():
    s = snap(gear_online=["doorbot", "printer"], gear_offline=["ledbox"])
    assert format_gear(s, NOW) == "Online: doorbot, printer. Offline: ledbox."


def test_gear_unknown():
    assert format_gear(snap(), NOW) == "No club gear is known yet."


def test_gear_stale():
    assert format_gear(snap(stale=True, gear_online=["doorbot"]), NOW).startswith("I can't see")


def est(value, low, high):
    from presence.estimate import Estimate

    return Estimate(value, low, high)


def test_estimate_with_names():
    s = snap(members=[("alice", NOW - 60)], estimate=est(4.2, 3, 5))
    assert format_plain(s, NOW) == "In the office: alice (1m). About 4 people in all (3 to 5)."


def test_estimate_without_names():
    s = snap(estimate=est(2.9, 2, 4))
    assert format_plain(s, NOW) == "About 3 people are in the office (2 to 4)."


def test_estimate_of_one():
    s = snap(estimate=est(1.0, 1, 1))
    assert format_plain(s, NOW) == "About 1 person is in the office."


def test_estimate_that_adds_nobody_to_the_names():
    s = snap(members=[("alice", NOW - 60)], estimate=est(1.1, 1, 1))
    assert format_plain(s, NOW) == "In the office: alice (1m)."


def test_estimate_of_zero():
    assert format_plain(snap(estimate=est(0.0, 0, 0)), NOW) == "Nobody is in the office."
