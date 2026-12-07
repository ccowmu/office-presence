"""Poll the feed folder and hold the newest snapshot."""

import json
import logging
import os
import threading
import time
from dataclasses import replace
from pathlib import Path

from . import feeds as f
from .estimate import Label, estimate, fit
from .store import Store
from .tracker import Catalog, Settings, Snapshot, Tracker

log = logging.getLogger(__name__)

POLL_TIMEOUT = 60.0  # no good poll this long = stale
CORRECTION_GAP = 600.0  # one correction per nick in this time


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
        self.store = Store(self.data_dir / "presence.db")
        self.tracker = Tracker(self.store, settings)
        self.weights, self.sigma = fit(self._labels(), time.time())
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
            snap = self._estimated(snap)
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

    def _labels(self) -> list[Label]:
        return [Label(t, c, m, feats) for t, c, m, feats in self.store.labels()]

    def _estimated(self, snap: Snapshot) -> Snapshot:
        value = estimate(len(snap.members), snap.features, self.weights, self.sigma)
        return replace(snap, estimate=value)

    def correct(self, nick: str, count: int, now: float | None = None) -> str:
        """Learn from a true count. Returns ok, blind or wait."""
        now = time.time() if now is None else now
        with self._poll_lock:
            snap = self.snapshot(now)
            if snap.stale:
                return "blind"
            last = self.store.last_label_by(nick)
            if last is not None and now - last < CORRECTION_GAP:
                return "wait"
            self.store.add_label(now, count, len(snap.members), snap.features, nick)
            self.weights, self.sigma = fit(self._labels(), now)
            with self._lock:
                self._snapshot = self._estimated(self._snapshot)
        return "ok"

    def corrections(self) -> int:
        return len(self.store.labels())

    def run(self, interval: float = 5.0) -> None:
        while True:
            self.poll_once()
            time.sleep(interval)
