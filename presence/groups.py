"""Guess which unregistered devices belong to one person.

The input is the session history: (device, start, end) tuples. The device
is an opaque id. No function here sees a MAC or a name.
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable

Session = tuple[str, float, float]

DAY = 86400.0


def visits(sessions: Iterable[Session], merge_gap: float = 1800.0) -> dict[str, list[float]]:
    """Return {device: visit start times}. Short drop-outs join one visit."""
    by_device: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for device, start, end in sessions:
        by_device[device].append((start, end))
    result = {}
    for device, spans in by_device.items():
        spans.sort()
        starts = [spans[0][0]]
        last_end = spans[0][1]
        for start, end in spans[1:]:
            if start - last_end > merge_gap:
                starts.append(start)
            last_end = max(last_end, end)
        result[device] = starts
    return result


def co_arrival_groups(
    sessions: Iterable[Session],
    window: float = 180.0,
    min_together: int = 3,
    min_ratio: float = 0.5,
    burst_limit: int = 4,
    max_group: int = 4,
) -> list[set[str]]:
    """Group devices that often arrive within `window` seconds of each other.

    Two devices join when they arrive together at least `min_together`
    times, and on at least `min_ratio` of the visits of the rarer device.
    An arrival in a burst of more than `burst_limit` devices (a meeting)
    is not used. No group grows past `max_group` devices.
    """
    starts = visits(sessions)
    arrivals = sorted((t, d) for d, ts in starts.items() for t in ts)
    times = [t for t, _ in arrivals]

    together: dict[tuple[str, str], int] = defaultdict(int)
    for i, (t, a) in enumerate(arrivals):
        lo = bisect_left(times, t - window)
        hi = bisect_right(times, t + window)
        if len({d for _, d in arrivals[lo:hi]}) > burst_limit:
            continue
        seen = set()
        for t2, b in arrivals[i + 1 :]:
            if t2 - t > window:
                break
            if b != a and b not in seen:
                seen.add(b)
                together[min(a, b), max(a, b)] += 1

    parent = {d: d for d in starts}
    size = dict.fromkeys(starts, 1)

    def root(d: str) -> str:
        while parent[d] != d:
            parent[d] = parent[parent[d]]
            d = parent[d]
        return d

    strongest = sorted(together.items(), key=lambda item: -item[1])
    for (a, b), count in strongest:
        rarer = min(len(starts[a]), len(starts[b]))
        ra, rb = root(a), root(b)
        if ra == rb or count < min_together or count / rarer < min_ratio:
            continue
        if size[ra] + size[rb] <= max_group:
            parent[ra] = rb
            size[rb] += size[ra]

    groups: dict[str, set[str]] = defaultdict(set)
    for d in starts:
        groups[root(d)].add(d)
    return sorted(groups.values(), key=lambda g: sorted(g))


def always_on(
    sessions: Iterable[Session],
    now: float,
    window: float = 7 * DAY,
    min_history: float = 3 * DAY,
    min_cover: float = 0.9,
) -> set[str]:
    """Return devices that are present nearly all the time (fixtures)."""
    first_seen: dict[str, float] = {}
    covered: dict[str, float] = defaultdict(float)
    begin = now - window
    for device, start, end in sessions:
        first_seen[device] = min(start, first_seen.get(device, start))
        overlap = min(end, now) - max(start, begin)
        if overlap > 0:
            covered[device] += overlap
    result = set()
    for device, first in first_seen.items():
        history = now - first
        if history < min_history:
            continue
        if covered[device] / min(window, history) >= min_cover:
            result.add(device)
    return result
