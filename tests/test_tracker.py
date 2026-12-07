import pytest

from presence.feeds import Feed
from presence.store import Store
from presence.tracker import Catalog, Settings, Tracker

T0 = 1_800_000_000.0
DAY = 86400.0
ALICE = "aa:00:00:00:00:01"
PHONE = "aa:00:00:00:00:02"
LAPTOP = "aa:00:00:00:00:03"
ALICE_LAPTOP = "aa:00:00:00:00:04"
DOORBOT = "aa:00:00:00:00:05"
SERVER = "aa:00:00:00:00:06"
IGNORED = "aa:00:00:00:00:07"


def scan(now, *macs, source="albatross"):
    body = "".join(f"192.168.1.{i + 10}\t{m}\n" for i, m in enumerate(macs))
    return Feed(f"{source}-neighbors", source, "neighbors", now, body)


def gear_feed(now, **names):
    body = "".join(f"{mac} {name}\n" for name, mac in names.items())
    return Feed("condor-gear", "condor", "gear", now, body)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "presence.db")


@pytest.fixture
def catalog():
    return Catalog(registrations={ALICE: "alice"}, ignore={IGNORED})


def make(store, **kw):
    return Tracker(store, Settings(regroup_every=0, **kw))


def test_member_shows_with_arrival_time(store, catalog):
    tr = make(store)
    tr.update([scan(T0, ALICE)], catalog, T0)
    snap = tr.update([scan(T0 + 60, ALICE)], catalog, T0 + 60)
    assert snap.members == [("alice", T0)]
    assert snap.others == 0
    assert not snap.stale


def test_departure_waits_for_the_grace_time(store, catalog):
    tr = make(store, depart_after=600)
    tr.update([scan(T0, ALICE)], catalog, T0)
    snap = tr.update([scan(T0 + 300)], catalog, T0 + 300)
    assert snap.members == [("alice", T0)]
    snap = tr.update([scan(T0 + 700)], catalog, T0 + 700)
    assert snap.members == []
    assert store.sessions(since=0) == [(store.device_id(ALICE), T0, T0)]


def test_stale_feeds_freeze_state(store, catalog):
    tr = make(store, depart_after=600, stale_after=900)
    tr.update([scan(T0, ALICE)], catalog, T0)
    snap = tr.update([scan(T0, ALICE)], catalog, T0 + 3600)
    assert snap.stale
    assert snap.updated == T0
    assert snap.members == [("alice", T0)]
    assert store.open_sessions()


def test_no_feeds_at_all_is_stale(store, catalog):
    snap = make(store).update([], catalog, T0)
    assert snap.stale
    assert snap.updated is None


def test_leases_count_as_presence(store, catalog):
    body = (
        "address,hwaddr,client_id,valid_lifetime,expire,subnet_id,"
        "fqdn_fwd,fqdn_rev,hostname,state,user_context,pool_id\n"
        f"192.168.1.50,{ALICE},,600,{int(T0 + 300)},1,0,0,,0,,0\n"
    )
    feed = Feed("condor-leases", "condor", "leases", T0, body)
    snap = make(store).update([feed], catalog, T0)
    assert snap.members == [("alice", T0)]


def test_gear_is_listed_and_not_counted(store, catalog):
    printer = "aa:00:00:00:00:08"
    feeds = [scan(T0, DOORBOT, PHONE), gear_feed(T0, doorbot=DOORBOT, printer=printer)]
    snap = make(store).update(feeds, catalog, T0)
    assert snap.gear_online == ["doorbot"]
    assert snap.gear_offline == ["printer"]
    assert snap.others == 1


def test_catalog_gear_and_ignore_list(store):
    catalog = Catalog(gear={DOORBOT: "doorbot"}, ignore={IGNORED})
    snap = make(store).update([scan(T0, DOORBOT, IGNORED)], catalog, T0)
    assert snap.gear_online == ["doorbot"]
    assert snap.others == 0


def test_devices_that_arrive_together_count_as_one_person(store, catalog):
    tr = make(store)
    for day in range(3):
        t = T0 + day * DAY
        tr.update([scan(t, PHONE, LAPTOP)], catalog, t)
        tr.update([scan(t + 3600)], catalog, t + 3600)
    t = T0 + 3 * DAY
    snap = tr.update([scan(t, PHONE, LAPTOP)], catalog, t)
    assert snap.others == 1


def test_unregistered_device_of_a_present_member_is_not_counted(store, catalog):
    tr = make(store)
    for day in range(3):
        t = T0 + day * DAY
        tr.update([scan(t, ALICE, ALICE_LAPTOP)], catalog, t)
        tr.update([scan(t + 3600)], catalog, t + 3600)
    t = T0 + 3 * DAY
    snap = tr.update([scan(t, ALICE, ALICE_LAPTOP)], catalog, t)
    assert snap.members == [("alice", t)]
    assert snap.others == 0


def test_always_on_device_is_not_a_person(store, catalog):
    tr = make(store)
    for hour in range(0, 8 * 24, 1):
        t = T0 + hour * 3600
        tr.update([scan(t, SERVER)], catalog, t)
    snap = tr.update([scan(t, SERVER, PHONE)], catalog, t)
    assert snap.others == 1


def test_motion_is_reported_but_does_not_refresh_presence(store, catalog):
    motion = Feed("room-motion", "room", "motion", T0 + 3600, f"door {T0 + 3500}\n")
    snap = make(store).update([scan(T0, ALICE), motion], catalog, T0 + 3600)
    assert snap.motion_last == T0 + 3500
    assert snap.stale


def test_old_motion_feed_is_ignored(store, catalog):
    motion = Feed("room-motion", "room", "motion", T0, f"door {T0}\n")
    snap = make(store).update([scan(T0 + 3600), motion], catalog, T0 + 3600)
    assert snap.motion_last is None


def test_restart_keeps_arrival_time(store, catalog):
    make(store).update([scan(T0, ALICE)], catalog, T0)
    snap = make(store).update([scan(T0 + 60, ALICE)], catalog, T0 + 60)
    assert snap.members == [("alice", T0)]


def test_member_with_two_devices_shows_once(store):
    catalog = Catalog(registrations={ALICE: "alice", ALICE_LAPTOP: "alice"})
    tr = make(store)
    tr.update([scan(T0, ALICE)], catalog, T0)
    snap = tr.update([scan(T0 + 60, ALICE, ALICE_LAPTOP)], catalog, T0 + 60)
    assert snap.members == [("alice", T0)]


def test_sources_report_their_age(store, catalog):
    snap = make(store).update([scan(T0 - 30, ALICE)], catalog, T0)
    assert snap.sources == [("albatross-neighbors", "neighbors", T0 - 30)]


def test_history_is_pruned(store, catalog):
    tr = make(store, retention_days=30)
    tr.update([scan(T0, PHONE)], catalog, T0)
    tr.update([scan(T0 + 3600)], catalog, T0 + 3600)
    t = T0 + 31 * DAY
    tr.update([scan(t)], catalog, t)
    assert store.sessions(since=0) == []


def test_store_keeps_no_raw_mac(tmp_path, catalog):
    path = tmp_path / "presence.db"
    make(Store(path)).update([scan(T0, PHONE)], catalog, T0)
    assert PHONE.encode() not in path.read_bytes()
    assert Store(path).device_id(PHONE) == Store(path).device_id(PHONE)


def test_gear_on_the_ignore_list_still_shows_online(store):
    catalog = Catalog(ignore={DOORBOT})
    snap = make(store).update([scan(T0, DOORBOT), gear_feed(T0, doorbot=DOORBOT)], catalog, T0)
    assert snap.gear_online == ["doorbot"]
    assert snap.others == 0


def test_leases_do_not_hold_a_device_when_a_scan_is_fresh(store, catalog):
    body = (
        "address,hwaddr,client_id,valid_lifetime,expire,subnet_id,"
        "fqdn_fwd,fqdn_rev,hostname,state,user_context,pool_id\n"
        f"192.168.1.50,{ALICE},,600,{int(T0 + 1200)},1,0,0,,0,,0\n"
    )
    tr = make(store, depart_after=600)
    tr.update([scan(T0, ALICE)], catalog, T0)
    t = T0 + 700
    leases = Feed("condor-leases", "condor", "leases", t, body)
    snap = tr.update([scan(t), leases], catalog, t)
    assert snap.members == []


def lease_feed(now, **hosts):
    rows = "".join(
        f"192.168.1.{50 + i},{mac},,600,{int(now + 300)},1,0,0,{name},0,,0\n"
        for i, (name, mac) in enumerate(hosts.items())
    )
    header = (
        "address,hwaddr,client_id,valid_lifetime,expire,subnet_id,"
        "fqdn_fwd,fqdn_rev,hostname,state,user_context,pool_id\n"
    )
    return Feed("condor-leases", "condor", "leases", now, header + rows)


def test_features_phone_with_companions(store, catalog):
    snap = make(store).update(
        [scan(T0, PHONE, LAPTOP), lease_feed(T0, iphone=PHONE, mac=LAPTOP)], catalog, T0
    )
    assert snap.features == {"phones": 1, "lone": 0, "companions": 1, "occupied": 1}


def test_features_lone_laptop(store, catalog):
    tr = make(store)
    tr.update([scan(T0, PHONE)], catalog, T0)
    t = T0 + 3600
    feeds = [scan(t, PHONE, LAPTOP), lease_feed(t, iphone=PHONE, **{"laptop-x": LAPTOP})]
    snap = tr.update(feeds, catalog, t)
    assert snap.features["phones"] == 1
    assert snap.features["lone"] == 1


def test_a_member_device_anchors_companions(store, catalog):
    snap = make(store).update(
        [scan(T0, ALICE, ALICE_LAPTOP), lease_feed(T0, **{"laptop-a": ALICE_LAPTOP})],
        catalog,
        T0,
    )
    assert snap.features == {"phones": 0, "lone": 0, "companions": 1, "occupied": 1}


def test_unknown_type_without_anchor_is_lone(store, catalog):
    snap = make(store).update([scan(T0, PHONE)], catalog, T0)
    assert snap.features == {"phones": 0, "lone": 1, "companions": 0, "occupied": 1}


def test_motion_alone_marks_occupied(store, catalog):
    motion = Feed("room-motion", "room", "motion", T0, f"door {T0 - 60}\n")
    snap = make(store).update([scan(T0), motion], catalog, T0)
    assert snap.features == {"phones": 0, "lone": 0, "companions": 0, "occupied": 1}
