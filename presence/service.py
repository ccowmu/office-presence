"""Poll the feed folder and hold the newest snapshot."""

import json
import logging
import os
import threading
import time
from dataclasses import replace
from pathlib import Path

from . import feeds as f
from .store import Store
from .tracker import Catalog, Settings, Snapshot, Tracker

log = logging.getLogger(__name__)

POLL_TIMEOUT = 60.0  # no good poll this long = stale


class Registry:
    """MAC to nick map in the old registrations.config format."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return {m: n for k, n in data.items() if (m := f.normalize_mac(k))}

    def _write(self, data: dict[str, str]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        os.replace(tmp, self.path)

    def register(self, mac: str, nick: str) -> bool:
        with self._lock:
            data = self.load()
            if mac in data:
                return False
            data[mac] = nick
            self._write(data)
            return True

    def deregister(self, mac: str, nick: str) -> bool:
        with self._lock:
            data = self.load()
            if data.get(mac) != nick:
                return False
            del data[mac]
            self._write(data)
            return True

    def macs_for(self, nick: str) -> list[str]:
        return sorted(m for m, n in self.load().items() if n == nick)


class Service:
    def __init__(self, feed_dir: Path, data_dir: Path, ignore_file: Path, settings: Settings):
        self.feed_dir = Path(feed_dir)
        self.data_dir = Path(data_dir)
        self.ignore_file = Path(ignore_file)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.registry = Registry(self.data_dir / "registrations.config")
        self.gear_file = self.data_dir / "gear.config"
        self.tracker = Tracker(Store(self.data_dir / "presence.db"), settings)
        self.errors = 0
        self.bad_feeds: list[str] = []
        self.last_poll: float | None = None
        self.reserved: set[str] = set()  # gear and ignored MACs
        self._snapshot = Snapshot(stale=True, updated=None)
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()  # one poll at a time

    def snapshot(self, now: float | None = None) -> Snapshot:
        """The newest snapshot. It is stale if the poller stopped."""
        now = time.time() if now is None else now
        with self._lock:
            snap, last = self._snapshot, self.last_poll
        if last is None or now - last > POLL_TIMEOUT:
            return replace(snap, stale=True)
        return snap

    def poll_once(self, now: float | None = None) -> None:
        with self._poll_lock:
            self._poll(time.time() if now is None else now)

    def _poll(self, now: float) -> None:
        try:
            try:
                gear = f.parse_gear(self.gear_file.read_text())
            except FileNotFoundError:
                gear = {}
            catalog = Catalog(
                registrations=self.registry.load(),
                gear=gear,
                ignore=f.read_mac_list(self.ignore_file),
            )
            bad: list[str] = []
            feeds = f.read_feed_dir(self.feed_dir, bad)
            snap = self.tracker.update(feeds, catalog, now)
            feed_gear = {m for x in feeds if x.kind == "gear" for m in f.parse_gear(x.body)}
            reserved = set(gear) | catalog.ignore | feed_gear
        except Exception:
            self.errors += 1
            log.exception("poll failed, keeping the last snapshot")
            return
        if bad:
            log.warning("cannot read feeds: %s", ", ".join(bad))
        with self._lock:
            self._snapshot = snap
            self.bad_feeds = bad
            self.reserved = reserved
            self.last_poll = now

    def run(self, interval: float = 5.0) -> None:
        while True:
            self.poll_once()
            time.sleep(interval)
