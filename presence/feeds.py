"""Read and parse the feed files that room hosts push.

Each push lands as `<source>-<kind>.feed` in the feed folder. The file
modification time is the time of the push. The sender clock is not used.
"""

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

KINDS = ("leases", "neighbors", "gear", "motion", "count")
PRESENCE_KINDS = ("leases", "neighbors")
MAX_COUNT = 100
NICK = re.compile(r"^[A-Za-z0-9._=/-]{1,64}$")  # Matrix localpart characters

_FEED_NAME = re.compile(r"^([a-z0-9]+)-(" + "|".join(KINDS) + r")\.feed$")
_HEX = "[0-9a-fA-F]"
_MAC = re.compile(rf"(?<![0-9a-fA-F:-])({_HEX}{{1,2}}(?:[:-]{_HEX}{{1,2}}){{5}})(?![0-9a-fA-F:-])")


@dataclass(frozen=True)
class Feed:
    name: str
    source: str
    kind: str
    updated: float
    body: str


def normalize_mac(text: str) -> str | None:
    """Return a lower-case colon MAC, or None for a bad or group address."""
    parts = re.split(r"[:-]", text.strip())
    if len(parts) != 6:
        return None
    try:
        octets = [int(p, 16) for p in parts]
    except ValueError:
        return None
    if any(len(p) not in (1, 2) or not 0 <= o <= 255 for p, o in zip(parts, octets, strict=True)):
        return None
    if octets[0] & 1 or not any(octets):  # group bit, or all zero
        return None
    return ":".join(f"{o:02x}" for o in octets)


def is_random_mac(mac: str) -> bool:
    """True for a locally administered (randomized) MAC."""
    return bool(int(mac[:2], 16) & 2)


def read_feed_dir(path: Path, bad: list[str] | None = None) -> list[Feed]:
    """Return every readable feed file in the folder.

    A feed that cannot be read is skipped, and its name goes into `bad`.
    """
    path = Path(path)
    if not path.is_dir():
        return []
    result = []
    for entry in sorted(path.iterdir()):
        match = _FEED_NAME.match(entry.name)
        if not match:
            continue
        try:
            stat = entry.stat()
            body = entry.read_text(errors="replace")
        except OSError:
            if bad is not None:
                bad.append(entry.name)
            continue
        result.append(Feed(entry.name[:-5], match[1], match[2], stat.st_mtime, body))
    return result


def parse_leases(body: str, now: float) -> dict[str, str]:
    """Return {mac: hostname} for active Kea memfile leases.

    Kea appends a row for each change. The last row for an address wins.
    """
    lines = body.splitlines()
    while lines and not lines[0].startswith("address,"):
        lines.pop(0)  # old "# RESERVED_MACS" header and junk
    last_row: dict[str, dict[str, str]] = {}
    for row in csv.DictReader(io.StringIO("\n".join(lines))):
        if row.get("address"):
            last_row[row["address"]] = row
    active = {}
    for row in last_row.values():
        try:
            if int(row["state"]) != 0 or int(row["expire"]) <= now:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        mac = normalize_mac(row.get("hwaddr") or "")
        if mac:
            active[mac] = (row.get("hostname") or "").rstrip(".")
    return active


def parse_neighbors(body: str) -> set[str]:
    """Return the MACs in an arp-scan, `arp -an` or `mac ip` listing."""
    found = set()
    for line in body.splitlines():
        match = _MAC.search(line)
        if match:
            mac = normalize_mac(match[1])
            if mac:
                found.add(mac)
    return found


def parse_gear(body: str) -> dict[str, str]:
    """Return {mac: name} from `mac name` lines."""
    gear = {}
    for line in body.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or parts[0].startswith("#"):
            continue
        mac = normalize_mac(parts[0])
        if mac:
            gear[mac] = parts[1].strip()
    return gear


def parse_motion(body: str) -> dict[str, float]:
    """Return {sensor: last motion time} from `sensor unix_time` lines."""
    motion = {}
    for line in body.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        try:
            motion[parts[0]] = float(parts[1])
        except ValueError:
            continue
    return motion


def parse_count(body: str) -> tuple[int | None, str, float] | None:
    """Return (count, nick, time) of a correction. A count of None ends one."""
    try:
        data = json.loads(body)
        count, by, at = data["count"], data["by"], float(data["at"])
    except (KeyError, TypeError, ValueError):
        return None
    if count is not None and (type(count) is not int or not 0 <= count <= MAX_COUNT):
        return None
    if not math.isfinite(at) or not isinstance(by, str) or not NICK.match(by):
        return None
    return count, by, at


def read_mac_list(path: Path) -> set[str]:
    """Return the MACs in a file with one MAC per line and # comments."""
    try:
        text = Path(path).read_text()
    except OSError:
        return set()
    macs = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        mac = normalize_mac(line) if line else None
        if mac:
            macs.add(mac)
    return macs
