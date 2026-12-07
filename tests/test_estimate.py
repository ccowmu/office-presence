import pytest

from presence.estimate import PRIOR, Label, estimate, fit

T0 = 1_800_000_000.0
DAY = 86400.0


def feats(phones=0, lone=0, companions=0, occupied=None):
    if occupied is None:
        occupied = 1 if phones or lone else 0
    return {"phones": phones, "lone": lone, "companions": companions, "occupied": occupied}


def test_no_labels_uses_the_prior():
    weights, sigma = fit([], T0)
    assert weights == PRIOR
    assert sigma == 1.0


def test_prior_estimate_counts_phones_and_members():
    weights, sigma = fit([], T0)
    e = estimate(2, feats(phones=2, companions=2), weights, sigma)
    assert e.value == pytest.approx(4.2)
    assert (e.low, e.high) == (3, 5)


def test_members_set_the_floor():
    weights, sigma = fit([], T0)
    e = estimate(3, feats(), weights, sigma)
    assert e.value == 3
    assert e.low == 3


def test_an_empty_room_is_zero():
    weights, sigma = fit([], T0)
    e = estimate(0, feats(), weights, sigma)
    assert (e.value, e.low, e.high) == (0, 0, 0)


def test_corrections_learn_people_without_devices():
    # Each time, 2 people more than the phones.
    labels = [Label(T0 + i * 3600, 4, 0, feats(phones=2)) for i in range(6)]
    weights, _ = fit(labels, T0 + 6 * 3600)
    e = estimate(0, feats(phones=2), weights, 1.0)
    assert 3.5 < e.value < 4.5


def test_one_correction_moves_the_estimate_but_not_all_the_way():
    labels = [Label(T0, 4, 0, feats(phones=1, lone=1))]
    weights, _ = fit(labels, T0)
    value = estimate(0, feats(phones=1, lone=1), weights, 1.0).value
    assert 1.8 < value < 4


def test_old_corrections_count_less():
    old = [Label(T0, 6, 0, feats(phones=2)) for _ in range(5)]
    new = [Label(T0 + 60 * DAY, 2, 0, feats(phones=2)) for _ in range(5)]
    weights, _ = fit(old + new, T0 + 60 * DAY)
    assert estimate(0, feats(phones=2), weights, 1.0).value < 3


def test_a_wrong_correction_is_dropped():
    good = [Label(T0 + i * 3600, 3, 0, feats(phones=3)) for i in range(8)]
    bad = [Label(T0 + 9 * 3600, 40, 0, feats(phones=3))]
    weights, sigma = fit(good + bad, T0 + 10 * 3600)
    assert estimate(0, feats(phones=3), weights, sigma).value == pytest.approx(3, abs=0.5)


def test_weights_never_go_negative():
    labels = [Label(T0 + i, 0, 0, feats(phones=0, companions=5, occupied=0)) for i in range(5)]
    weights, _ = fit(labels, T0 + 10)
    assert all(w >= 0 for w in weights.values())


def test_the_range_widens_when_corrections_disagree():
    steady = [Label(T0 + i, 2, 0, feats(phones=2)) for i in range(10)]
    noisy = [Label(T0 + i, 2 + (3 if i % 2 else -2), 0, feats(phones=2)) for i in range(10)]
    _, s1 = fit(steady, T0 + 20)
    _, s2 = fit(noisy, T0 + 20)
    assert s2 > s1


def test_an_occupied_room_has_at_least_one_person():
    e = estimate(0, feats(companions=2, occupied=1), PRIOR, 1.0)
    assert e.low >= 1
