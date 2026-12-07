from presence.groups import always_on, co_arrival_groups

DAY = 86400.0
T0 = 1_800_000_000.0


def visits(device, days, offset=0.0, length=3600.0):
    return [(device, T0 + d * DAY + offset, T0 + d * DAY + offset + length) for d in days]


def test_devices_that_arrive_together_form_one_group():
    sessions = visits("phone", range(4)) + visits("laptop", range(4), offset=60)
    assert co_arrival_groups(sessions) == [{"laptop", "phone"}]


def test_too_few_shared_arrivals_stay_apart():
    sessions = visits("phone", range(2)) + visits("laptop", range(2), offset=60)
    assert co_arrival_groups(sessions) == [{"laptop"}, {"phone"}]


def test_arrivals_outside_the_window_stay_apart():
    sessions = visits("phone", range(5)) + visits("laptop", range(5), offset=1800)
    assert co_arrival_groups(sessions) == [{"laptop"}, {"phone"}]


def test_one_busy_meeting_does_not_merge_regulars():
    # a and b come together 3 times, but each also comes alone 10 times.
    sessions = (
        visits("a", range(3))
        + visits("b", range(3), offset=30)
        + visits("a", range(10, 20))
        + visits("b", range(30, 40))
    )
    assert co_arrival_groups(sessions) == [{"a"}, {"b"}]


def test_groups_chain_through_shared_devices():
    sessions = (
        visits("phone", range(4))
        + visits("laptop", range(4), offset=40)
        + visits("watch", range(4), offset=80)
    )
    assert co_arrival_groups(sessions) == [{"laptop", "phone", "watch"}]


def test_reconnects_inside_one_visit_count_once():
    # The phone drops and rejoins near the laptop arrival on one day only.
    sessions = [
        *visits("laptop", [0]),
        ("phone", T0 + 10, T0 + 20),
        ("phone", T0 + 30, T0 + 40),
        ("phone", T0 + 50, T0 + 60),
    ]
    assert co_arrival_groups(sessions) == [{"laptop"}, {"phone"}]


def test_always_on_needs_long_history_and_high_cover():
    now = T0 + 7 * DAY
    sessions = [
        ("server", T0, now),
        ("new", now - DAY, now),
        ("person", T0, T0 + 3600),
    ]
    assert always_on(sessions, now) == {"server"}


def test_always_on_accepts_short_gaps():
    now = T0 + 7 * DAY
    sessions = [("printer", T0, T0 + 3 * DAY), ("printer", T0 + 3 * DAY + 600, now)]
    assert always_on(sessions, now) == {"printer"}


def test_a_regular_meeting_does_not_merge_everyone():
    devices = [f"d{i}" for i in range(10)]
    sessions = [s for i, d in enumerate(devices) for s in visits(d, range(4), offset=i * 10)]
    assert co_arrival_groups(sessions) == [{d} for d in sorted(devices)]


def test_groups_are_capped():
    devices = [f"d{i}" for i in range(6)]
    # Pairs arrive together on different days: d0+d1, d1+d2, ... chain.
    sessions = []
    for i in range(5):
        days = range(i * 10, i * 10 + 4)
        sessions += visits(devices[i], days) + visits(devices[i + 1], days, offset=30)
    assert max(len(g) for g in co_arrival_groups(sessions)) <= 4
