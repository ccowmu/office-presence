import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "senders" / "presence-receive"


def push(feed_dir, source, feed, data=b"aa:00:00:00:00:01 x\n", limit=None):
    env = {"PATH": os.environ["PATH"], "PRESENCE_FEED_DIR": str(feed_dir)}
    if feed is not None:
        env["SSH_ORIGINAL_COMMAND"] = feed
    if limit:
        env["PRESENCE_MAX_BYTES"] = str(limit)
    return subprocess.run(
        ["sh", str(SCRIPT), source], input=data, env=env, capture_output=True, check=False
    )


def test_stores_the_feed(tmp_path):
    assert push(tmp_path, "albatross", "neighbors").returncode == 0
    assert (tmp_path / "albatross-neighbors.feed").read_bytes() == b"aa:00:00:00:00:01 x\n"
    assert [p.name for p in tmp_path.iterdir()] == ["albatross-neighbors.feed"]


def test_replaces_the_old_feed(tmp_path):
    push(tmp_path, "condor", "leases", b"old")
    push(tmp_path, "condor", "leases", b"new")
    assert (tmp_path / "condor-leases.feed").read_bytes() == b"new"


@pytest.mark.parametrize(
    ("source", "feed"),
    [
        ("condor", "passwd"),
        ("condor", "../leases"),
        ("condor", None),
        ("condor", "leases extra"),
        ("../etc", "leases"),
        ("", "leases"),
    ],
)
def test_rejects_bad_names(tmp_path, source, feed):
    assert push(tmp_path, source, feed).returncode != 0
    assert list(tmp_path.iterdir()) == []


def test_rejects_oversize_push_and_keeps_old_feed(tmp_path):
    push(tmp_path, "condor", "leases", b"good")
    result = push(tmp_path, "condor", "leases", b"x" * 200, limit=100)
    assert result.returncode != 0
    assert (tmp_path / "condor-leases.feed").read_bytes() == b"good"
    assert [p.name for p in tmp_path.iterdir()] == ["condor-leases.feed"]


def test_rejects_an_empty_push(tmp_path):
    push(tmp_path, "albatross", "neighbors", b"good")
    assert push(tmp_path, "albatross", "neighbors", b"").returncode != 0
    assert (tmp_path / "albatross-neighbors.feed").read_bytes() == b"good"
