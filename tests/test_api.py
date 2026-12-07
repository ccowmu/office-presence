import json
import os
import time

import pytest

from presence.api import create_app
from presence.service import Service
from presence.tracker import Settings

ALICE = "aa:00:00:00:00:01"
DOORBOT = "aa:00:00:00:00:05"


@pytest.fixture
def env(tmp_path):
    feed_dir = tmp_path / "feed"
    data_dir = tmp_path / "data"
    feed_dir.mkdir()
    data_dir.mkdir()
    (data_dir / "registrations.config").write_text(json.dumps({ALICE: "alice"}))
    (feed_dir / "albatross-neighbors.feed").write_text(f"192.168.1.20 {ALICE}\n")
    (feed_dir / "condor-gear.feed").write_text(f"{DOORBOT} doorbot\n")
    service = Service(feed_dir, data_dir, tmp_path / "ignorelist.config", Settings())
    service.poll_once()
    return service, create_app(service).test_client(), data_dir


def test_plain_lists_members(env):
    _, client, _ = env
    assert client.get("/plain").text.startswith("In the office: alice (")


def test_json(env):
    _, client, _ = env
    body = client.get("/json").get_json()
    assert body["stale"] is False
    assert body["members"][0]["nick"] == "alice"
    assert body["others"] == 0
    assert body["gear"] == {"online": [], "offline": ["doorbot"]}
    assert {s["name"] for s in body["sources"]} == {"albatross-neighbors", "condor-gear"}


def test_gear(env):
    _, client, _ = env
    assert client.get("/gear").text == "Online: none. Offline: doorbot."


def test_register_list_deregister(env):
    _, client, data_dir = env
    mac = "AA-00-00-00-00-09"
    assert client.post("/reg", data={"nick": "bob", "mac": mac}).text == "success"
    saved = json.loads((data_dir / "registrations.config").read_text())
    assert saved["aa:00:00:00:00:09"] == "bob"
    assert client.post("/list", data={"nick": "bob"}).get_json() == ["aa:00:00:00:00:09"]
    assert client.post("/reg", data={"nick": "eve", "mac": mac}).status_code == 400
    assert client.post("/dereg", data={"nick": "eve", "mac": mac}).text == "failure"
    assert client.post("/dereg", data={"nick": "bob", "mac": mac}).text == "success"
    assert client.post("/list", data={"nick": "bob"}).status_code == 400


@pytest.mark.parametrize("mac", ["", "nonsense", "ff:ff:ff:ff:ff:ff", "01:00:5e:00:00:01"])
def test_register_rejects_bad_mac(env, mac):
    _, client, _ = env
    assert client.post("/reg", data={"nick": "bob", "mac": mac}).status_code == 400


def test_register_rejects_gear(env):
    _, client, _ = env
    assert client.post("/reg", data={"nick": "bob", "mac": DOORBOT}).status_code == 400


def test_registration_shows_without_restart(env):
    service, client, _ = env
    (service.feed_dir / "albatross-neighbors.feed").write_text(
        f"192.168.1.20 {ALICE}\n192.168.1.21 aa:00:00:00:00:09\n"
    )
    client.post("/reg", data={"nick": "bob", "mac": "aa:00:00:00:00:09"})
    assert "bob (" in client.get("/plain").text
    client.post("/dereg", data={"nick": "bob", "mac": "aa:00:00:00:00:09"})
    assert "bob (" not in client.get("/plain").text


def test_health_and_metrics(env):
    _, client, _ = env
    assert client.get("/health").status_code == 200
    text = client.get("/metrics").text
    assert "office_presence_members 1\n" in text
    assert "office_presence_others 0\n" in text
    assert "office_presence_stale 0\n" in text
    assert 'office_presence_feed_last_update_timestamp_seconds{feed="albatross-neighbors"}' in text
    assert "office_presence_gear_online 0\n" in text
    assert "alice" not in text
    assert ALICE not in text


def test_health_fails_when_stale(tmp_path):
    service = Service(tmp_path / "none", tmp_path, tmp_path / "x", Settings())
    service.poll_once()
    client = create_app(service).test_client()
    assert client.get("/health").status_code == 503
    assert "office_presence_stale 1\n" in client.get("/metrics").text


def test_a_broken_feed_does_not_block_the_others(env):
    service, client, _ = env
    (service.feed_dir / "condor-leases.feed").mkdir()  # what broke the old service
    service.poll_once()
    assert service.bad_feeds == ["condor-leases.feed"]
    assert service.errors == 0
    assert client.get("/plain").text.startswith("In the office: alice (")
    assert "office_presence_bad_feeds 1\n" in client.get("/metrics").text


def test_poll_failure_keeps_the_last_snapshot(env, monkeypatch):
    service, _, _ = env

    def boom(*_args):
        raise RuntimeError("test")

    monkeypatch.setattr(service.tracker, "update", boom)
    service.poll_once()
    assert service.errors == 1
    assert service.snapshot().members[0][0] == "alice"


def test_snapshot_age_in_plain(env):
    service, client, _ = env
    old = time.time() - 7200
    for f in service.feed_dir.iterdir():
        os.utime(f, (old, old))
    service.poll_once()
    assert client.get("/plain").text.startswith("No office data")


def test_a_hung_poller_makes_the_answers_blind(env):
    service, client, _ = env
    service.last_poll = time.time() - 120
    assert client.get("/plain").text.startswith("No office data")
    assert client.get("/gear").text.startswith("No office data")
    assert client.get("/json").get_json()["stale"] is True
    assert "office_presence_stale 1\n" in client.get("/metrics").text


def test_a_correction_changes_the_estimate(env):
    _, client, _ = env
    before = client.get("/json").get_json()["estimate"]
    r = client.post("/count", data={"nick": "bob", "count": "4"})
    assert r.status_code == 200
    assert r.text == "Thanks, count saved."
    after = client.get("/json").get_json()["estimate"]
    assert after["value"] > before["value"]
    assert "office_presence_corrections_total 1\n" in client.get("/metrics").text


@pytest.mark.parametrize("count", ["", "-1", "x", "101", "2.5"])
def test_a_bad_correction_is_refused(env, count):
    _, client, _ = env
    assert client.post("/count", data={"nick": "bob", "count": count}).status_code == 400


def test_one_correction_per_nick_each_10_minutes(env):
    _, client, _ = env
    assert client.post("/count", data={"nick": "bob", "count": "3"}).status_code == 200
    assert client.post("/count", data={"nick": "bob", "count": "3"}).status_code == 429
    assert client.post("/count", data={"nick": "eve", "count": "3"}).status_code == 200


def test_no_correction_while_blind(tmp_path):
    service = Service(tmp_path / "none", tmp_path, tmp_path / "x", Settings())
    service.poll_once()
    client = create_app(service).test_client()
    assert client.post("/count", data={"nick": "bob", "count": "3"}).status_code == 409


def test_corrections_survive_a_restart(env, tmp_path):
    service, client, data_dir = env
    client.post("/count", data={"nick": "bob", "count": "6"})
    value = client.get("/json").get_json()["estimate"]["value"]
    again = Service(service.feed_dir, data_dir, tmp_path / "ignorelist.config", Settings())
    again.poll_once()
    assert again.snapshot().estimate.value == pytest.approx(value)


def test_count_replies_are_short(env):
    _, client, _ = env
    assert client.post("/count", data={"nick": "bob", "count": "3"}).text == "Thanks, count saved."
    r = client.post("/count", data={"nick": "bob", "count": "3"})
    assert r.text == "You already sent a count. Try again in 10 minutes."
