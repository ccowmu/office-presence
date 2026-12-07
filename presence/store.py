"""Session history in SQLite.

Devices are stored as a keyed hash of the MAC, not as the MAC. The key
stays in the same database, so the hash is stable across restarts.
"""

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    device TEXT NOT NULL,
    start REAL NOT NULL,
    last_seen REAL NOT NULL,
    open INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS sessions_open ON sessions (open, device);
CREATE INDEX IF NOT EXISTS sessions_last_seen ON sessions (last_seen);
CREATE TABLE IF NOT EXISTS labels (
    id INTEGER PRIMARY KEY,
    time REAL NOT NULL,
    count INTEGER NOT NULL,
    members INTEGER NOT NULL,
    features TEXT NOT NULL,
    who TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        row = self._db.execute("SELECT value FROM meta WHERE key = 'salt'").fetchone()
        if row:
            self._salt = bytes.fromhex(row[0])
        else:
            self._salt = secrets.token_bytes(32)
            with self._db:
                self._db.execute("INSERT INTO meta VALUES ('salt', ?)", (self._salt.hex(),))

    def device_id(self, mac: str) -> str:
        return hmac.new(self._salt, mac.encode(), hashlib.sha256).hexdigest()[:24]

    def open_sessions(self) -> dict[str, tuple[float, float]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT device, start, last_seen FROM sessions WHERE open = 1"
            ).fetchall()
        return {device: (start, last_seen) for device, start, last_seen in rows}

    def save(
        self,
        started: dict[str, float],
        seen: dict[str, float],
        closed: list[str],
    ) -> None:
        """Start, touch and close sessions in one transaction."""
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO sessions (device, start, last_seen) VALUES (?, ?, ?)",
                [(d, t, t) for d, t in started.items()],
            )
            self._db.executemany(
                "UPDATE sessions SET last_seen = ? WHERE open = 1 AND device = ?",
                [(t, d) for d, t in seen.items()],
            )
            self._db.executemany(
                "UPDATE sessions SET open = 0 WHERE open = 1 AND device = ?",
                [(d,) for d in closed],
            )

    def sessions(self, since: float) -> list[tuple[str, float, float]]:
        with self._lock:
            return self._db.execute(
                "SELECT device, start, last_seen FROM sessions"
                " WHERE last_seen >= ? ORDER BY start, id",
                (since,),
            ).fetchall()

    def add_label(self, time: float, count: int, members: int, features: dict, who: str) -> None:
        """Store a correction. `who` is kept as a keyed hash."""
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO labels (time, count, members, features, who) VALUES (?, ?, ?, ?, ?)",
                (time, count, members, json.dumps(features), self.device_id(who)),
            )

    def labels(self) -> list[tuple[float, int, int, dict]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT time, count, members, features FROM labels ORDER BY time"
            ).fetchall()
        return [(t, c, m, json.loads(f)) for t, c, m, f in rows]

    def last_label_by(self, who: str) -> float | None:
        with self._lock:
            row = self._db.execute(
                "SELECT MAX(time) FROM labels WHERE who = ?", (self.device_id(who),)
            ).fetchone()
        return row[0] if row else None

    def prune(self, before: float) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM sessions WHERE open = 0 AND last_seen < ?", (before,))
