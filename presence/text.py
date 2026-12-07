"""Chat text for the bot."""

from .tracker import Snapshot

MOTION_RECENT = 900.0  # motion this new means "someone is there"


def duration(seconds: float) -> str:
    s = max(int(seconds), 0)
    if s < 60:
        return f"{s}s"
    m = s // 60
    if m < 60:
        return f"{m}m"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h}h {m}m" if m else f"{h}h"
    d, h = divmod(h, 24)
    return f"{d}d {h}h" if h else f"{d}d"


def _blind(snap: Snapshot, now: float) -> str:
    if snap.updated is None:
        return "No office data yet."
    return f"No office data for {duration(now - snap.updated)}."


def _people(n: int) -> str:
    return f"{n} {'person' if n == 1 else 'people'}"


def format_plain(snap: Snapshot, now: float) -> str:
    if snap.stale:
        return _blind(snap, now)
    e = snap.estimate
    n = round(e.value) if e else len(snap.members)
    spread = f" ({e.low}-{e.high})" if e and e.high > e.low else ""
    names = ", ".join(f"{nick} ({duration(now - since)})" for nick, since in snap.members)
    more = e is not None and n > len(snap.members)
    if names and more:
        text = f"In the office: {names}. About {_people(n)}{spread}."
    elif names:
        text = f"In the office: {names}."
    elif n >= 1:
        text = f"About {_people(n)} in the office{spread}."
    elif snap.motion_last is not None and now - snap.motion_last <= MOTION_RECENT:
        return f"No devices seen, but motion {duration(now - snap.motion_last)} ago."
    else:
        return "Nobody is in the office."
    if snap.motion_last is not None:
        text += f" Motion {duration(now - snap.motion_last)} ago."
    return text


def format_gear(snap: Snapshot, now: float) -> str:
    if snap.stale:
        return _blind(snap, now)
    if not snap.gear_online and not snap.gear_offline:
        return "No club gear known yet."
    online = ", ".join(snap.gear_online) or "none"
    offline = ", ".join(snap.gear_offline) or "none"
    return f"Online: {online}. Offline: {offline}."
