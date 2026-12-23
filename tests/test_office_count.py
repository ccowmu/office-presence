import json
import os
import subprocess
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

SENDERS = Path(__file__).resolve().parent.parent / "senders"
loader = SourceFileLoader("office_count", str(SENDERS / "office-count"))
link = module_from_spec(spec_from_loader("office_count", loader))
loader.exec_module(link)

STATE = b'{"at": 1, "value": 2.5, "low": 1, "high": 4, "correction": null}'


class Room:
    def __init__(self, tmp_path):
        self.t = 10_000.0
        self.up = True
        self.calls = []
        self.page = tmp_path / "count.json"
        self.answer = tmp_path / "office-count.json"
        self.link = link.Link(self.page, self.answer, self.run, lambda: self.t)

    def run(self, kind, body=None):
        self.calls.append((kind, body))
        return (STATE if kind == "state" else b"") if self.up else None

    def after(self, seconds):
        self.calls.clear()
        self.t += seconds
        self.link.step()
        return [kind for kind, _ in self.calls]


def test_a_correction_goes_once_and_the_count_comes_back(tmp_path):
    room = Room(tmp_path)
    assert room.after(0) == ["state"]
    assert json.loads(room.answer.read_text())["value"] == 2.5
    assert room.after(1) == []
    room.page.write_text(json.dumps({"count": 4, "by": "sam", "at": room.t}))
    assert room.after(1) == ["count"]
    assert json.loads(room.calls[0][1])["count"] == 4
    assert room.after(1) == []
    # Soon after, the count of the service
    assert room.after(6) == ["state"]
    assert room.after(5) == []
    assert room.after(20) == ["state"]


def test_no_flood_when_newyakko_is_down(tmp_path):
    room = Room(tmp_path)
    room.up = False
    room.page.write_text(json.dumps({"count": 4, "by": "sam", "at": room.t}))
    assert room.after(1) == ["count", "state"]
    assert room.after(1) == []
    room.up = True
    assert room.after(20) == ["count"]
    assert not room.answer.exists()


def test_an_old_or_bad_correction_is_not_sent(tmp_path):
    room = Room(tmp_path)
    for body in ('{"count": 4, "by": "sam", "at": 1.0}', "{broken", '{"count": 4}'):
        room.page.write_text(body)
        assert "count" not in room.after(30)


def test_a_bad_answer_keeps_the_old_count(tmp_path):
    target = tmp_path / "out.json"
    assert link.store(STATE, target)
    assert not link.store(b"[]", target)
    assert not link.store(b"<html>", target)
    assert target.read_bytes() == STATE


def test_the_receiver_prints_the_state(tmp_path):
    (tmp_path / "count.json").write_bytes(STATE)
    env = {
        "PATH": os.environ["PATH"],
        "PRESENCE_FEED_DIR": str(tmp_path),
        "PRESENCE_OUT_DIR": str(tmp_path),
        "SSH_ORIGINAL_COMMAND": "state",
    }
    run = subprocess.run(
        ["sh", str(SENDERS / "presence-receive"), "roomcore"],
        input=b"",
        env=env,
        capture_output=True,
        check=True,
    )
    assert run.stdout == STATE
