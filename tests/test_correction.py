import json
import os
import time

import pytest

from presence.api import create_app
from presence.feeds import parse_count
from presence.service import CORRECTION_HOLD, Service
from presence.tracker import Settings

ALICE = "aa:00:00:00:00:01"


@pytest.fixture
def make(tmp_path):
    for name in ("feed", "data", "out"):
        (tmp_path / name).mkdir()
    (tmp_path / "data" / "registrations.config").write_text(json.dumps({ALICE: "alice"}))
    (tmp_path / "feed" / "albatross-neighbors.feed").write_text(f"192.168.1.20 {ALICE}\n")

    def service():
        s = Service(
            tmp_path / "feed", tmp_path / "data", tmp_path / "none", Settings(), tmp_path / "out"
        )
        s.poll_once()
        return s

    return service, tmp_path


def send(tmp_path, count, by="sam", at=None, age=0.0):
    path = tmp_path / "feed" / "roomcore-count.feed"
    path.write_text(json.dumps({"count": count, "by": by, "at": at or time.time()}))
    if age:
        os.utime(path, (time.time() - age,) * 2)


def out(tmp_path):
    return json.loads((tmp_path / "out" / "count.json").read_text())


def test_a_count_in_the_chat_is_shown_as_it_is(make):
    make, tmp_path = make
    service = make()
    client = create_app(service).test_client()
    assert client.post("/count", data={"nick": "sam", "count": "6"}).status_code == 200
    assert "About 6 people." in client.get("/plain").text
    assert client.get("/json").get_json()["correction"]["count"] == 6
    got = out(tmp_path)
    assert (got["correction"]["count"], got["correction"]["by"]) == (6, "sam")
    # The room gets the count of the model too, and no names
    assert got["value"] < 6 and "alice" not in json.dumps(got)


def test_a_correction_from_the_room_is_shown_once(make):
    make, tmp_path = make
    service = make()
    send(tmp_path, 4)
    service.poll_once()
    assert service.snapshot().estimate.value == 4
    assert service.corrections() == 1
    # The chat corrects it later: the old feed does not come back
    service.correct("kim", 2)
    service.poll_once()
    assert service.snapshot().estimate.value == 2
    # Also not after a restart
    again = make()
    assert again.snapshot().estimate.value == 2
    assert again.corrections() == 2


def test_the_room_can_end_a_correction(make):
    make, tmp_path = make
    service = make()
    send(tmp_path, 4)
    service.poll_once()
    send(tmp_path, None)
    service.poll_once()
    assert service.correction() is None
    assert service.snapshot().estimate.value < 4


def test_a_correction_ends_after_an_hour(make):
    make, _ = make
    service = make()
    now = time.time()
    service.correct("sam", 9, now)
    assert service.correction(now + CORRECTION_HOLD - 1)["count"] == 9
    assert service.correction(now + CORRECTION_HOLD + 1) is None


def test_an_old_or_bad_feed_does_nothing(make):
    make, tmp_path = make
    service = make()
    send(tmp_path, 4, age=CORRECTION_HOLD + 5)
    service.poll_once()
    assert service.correction() is None
    (tmp_path / "feed" / "roomcore-count.feed").write_text("{broken")
    service.poll_once()
    assert service.correction() is None and service.errors == 0


def test_the_count_feed_is_no_presence_data(make):
    make, tmp_path = make
    (tmp_path / "feed" / "albatross-neighbors.feed").unlink()
    send(tmp_path, 4)
    assert make().snapshot().stale


@pytest.mark.parametrize(
    "body",
    [
        "",
        "[]",
        "null",
        '{"count": 101, "by": "sam", "at": 1}',
        '{"count": -1, "by": "sam", "at": 1}',
        '{"count": true, "by": "sam", "at": 1}',
        '{"count": 2.5, "by": "sam", "at": 1}',
        '{"count": 2, "by": "sam smith", "at": 1}',
        '{"count": 2, "by": "sam", "at": "x"}',
        '{"count": 2, "by": "sam"}',
        '{"count": 2, "by": "sam", "at": NaN}',
    ],
)
def test_bad_counts(body):
    assert parse_count(body) is None
