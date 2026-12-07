"""Turn feeds into a picture of the office."""

from dataclasses import dataclass, field

from . import feeds as f
from .devices import device_type
from .estimate import Estimate
from .groups import always_on, co_arrival_groups
from .store import Store

DAY = 86400.0


@dataclass(frozen=True)
class Settings:
    depart_after: float = 600.0  # absent this long = gone
    stale_after: float = 900.0  # feed older than this = not used
    retention_days: float = 30.0
    regroup_every: float = 600.0
    prune_every: float = 3600.0
    companion_window: float = 180.0  # arrived this close = same person
    motion_recent: float = 900.0


@dataclass(frozen=True)
class Catalog:
    registrations: dict[str, str] = field(default_factory=dict)
    gear: dict[str, str] = field(default_factory=dict)
    ignore: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Snapshot:
    stale: bool
    updated: float | None
    members: list[tuple[str, float]] = field(default_factory=list)
    others: int = 0
    gear_online: list[str] = field(default_factory=list)
    gear_offline: list[str] = field(default_factory=list)
    motion_last: float | None = None
    sources: list[tuple[str, str, float]] = field(default_factory=list)
    devices: int = 0
    features: dict[str, float] = field(
        default_factory=lambda: {"phones": 0, "lone": 0, "companions": 0, "occupied": 0}
    )
    estimate: Estimate | None = None


class Tracker:
    def __init__(self, store: Store, settings: Settings | None = None):
        self.store = store
        self.settings = settings or Settings()
        self._open = {d: list(v) for d, v in store.open_sessions().items()}
        self._macs: dict[str, str] = {}  # device id -> MAC, memory only
        self._hosts: dict[str, str] = {}  # MAC -> DHCP hostname, memory only
        self._group_of: dict[str, int] = {}
        self._fixtures: set[str] = set()
        self._regrouped = float("-inf")
        self._pruned = float("-inf")

    def update(self, feeds: list[f.Feed], catalog: Catalog, now: float) -> Snapshot:
        s = self.settings
        fresh = [x for x in feeds if now - x.updated <= s.stale_after]
        presence = [x for x in feeds if x.kind in f.PRESENCE_KINDS]
        fresh_presence = [x for x in fresh if x.kind in f.PRESENCE_KINDS]

        if fresh_presence:
            self._record(self._seen(fresh_presence, now), now)
        if now - self._pruned >= s.prune_every:
            self.store.prune(now - s.retention_days * DAY)
            self._pruned = now
        if now - self._regrouped >= s.regroup_every:
            history = self.store.sessions(since=now - s.retention_days * DAY)
            groups = co_arrival_groups(history)
            self._group_of = {d: i for i, g in enumerate(groups) for d in g}
            self._fixtures = always_on(history, now)
            self._regrouped = now

        gear = {}
        for x in feeds:
            if x.kind == "gear":
                gear.update(f.parse_gear(x.body))
        gear.update(catalog.gear)

        motion = [t for x in fresh if x.kind == "motion" for t in f.parse_motion(x.body).values()]
        motion_last = max(motion, default=None)
        for x in feeds:
            if x.kind == "leases":
                self._hosts.update(f.parse_leases(x.body, now))

        snap = self._classify(catalog, gear)
        moved = motion_last is not None and now - motion_last <= s.motion_recent
        feats = snap["features"]
        feats["occupied"] = int(bool(snap["members"] or feats["phones"] or feats["lone"] or moved))
        return Snapshot(
            stale=not fresh_presence,
            updated=max((x.updated for x in presence), default=None),
            motion_last=motion_last,
            sources=sorted((x.name, x.kind, x.updated) for x in feeds),
            **snap,
        )

    def _seen(self, feeds: list[f.Feed], now: float) -> set[str]:
        """MACs seen now. Leases lag, so use them only with no fresh scan."""
        scans = [x for x in feeds if x.kind == "neighbors"]
        if scans:
            return {m for x in scans for m in f.parse_neighbors(x.body)}
        return {m for x in feeds for m in f.parse_leases(x.body, now)}

    def _record(self, macs: set[str], now: float) -> None:
        started, seen = {}, {}
        for mac in macs:
            device = self.store.device_id(mac)
            self._macs[device] = mac
            if device in self._open:
                self._open[device][1] = now
                seen[device] = now
            else:
                self._open[device] = [now, now]
                started[device] = now
        closed = [
            d
            for d, (_, last) in self._open.items()
            if d not in seen and d not in started and now - last > self.settings.depart_after
        ]
        for d in closed:
            del self._open[d]
            self._macs.pop(d, None)
        self.store.save(started, seen, closed)

    def _classify(self, catalog: Catalog, gear: dict[str, str]) -> dict:
        members: dict[str, float] = {}
        member_groups: set[int] = set()
        online: set[str] = set()
        unknown: list[str] = []
        anchors: list[tuple[str, float]] = []  # member devices and phones
        others: list[tuple[str, float]] = []  # other personal devices
        for device, (start, _) in self._open.items():
            mac = self._macs.get(device)
            if mac is None:
                continue  # MAC not seen since a restart
            nick = catalog.registrations.get(mac)
            if nick:
                members[nick] = min(start, members.get(nick, start))
                anchors.append((device, start))
                if device in self._group_of:
                    member_groups.add(self._group_of[device])
            elif mac in gear:
                online.add(gear[mac])
            elif mac not in catalog.ignore and device not in self._fixtures:
                unknown.append(device)
                if device_type(self._hosts.get(mac, "")) == "phone":
                    anchors.append((device, start))
                else:
                    others.append((device, start))

        people = set()
        for device in unknown:
            group = self._group_of.get(device)
            if group is None:
                people.add(device)
            elif group not in member_groups:
                people.add(group)

        return {
            "members": sorted(members.items(), key=lambda m: (m[1], m[0])),
            "others": len(people),
            "features": self._features(anchors, others, catalog),
            "gear_online": sorted(online),
            "gear_offline": sorted(set(gear.values()) - online),
            "devices": len(self._open),
        }

    def _features(
        self, anchors: list[tuple[str, float]], others: list[tuple[str, float]], catalog: Catalog
    ) -> dict[str, float]:
        window = self.settings.companion_window
        anchor_groups = {self._group_of[d] for d, _ in anchors if d in self._group_of}
        phones = {
            self._group_of.get(d, d)
            for d, _ in anchors
            if catalog.registrations.get(self._macs.get(d, "")) is None
        }
        lone = companions = 0
        for device, start in others:
            near = any(abs(start - t) <= window for _, t in anchors)
            if near or self._group_of.get(device) in anchor_groups:
                companions += 1
            else:
                lone += 1
        return {"phones": len(phones), "lone": lone, "companions": companions, "occupied": 0}
