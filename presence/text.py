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
        return "I can't see the office right now. No presence data has arrived."
    return (
        "I can't see the office right now. "
        f"The newest presence data is {duration(now - snap.updated)} old."
    )


def _people(n: int) -> str:
    return f"{n} {'person' if n == 1 else 'people'}"


def format_plain(snap: Snapshot, now: float) -> str:
    if snap.stale:
        return _blind(snap, now)
    names = ", ".join(f"{nick} ({duration(now - since)})" for nick, since in snap.members)
    if names and snap.others:
        other = "other person" if snap.others == 1 else "other people"
        text = f"In the office: {names}. About {snap.others} {other}."
    elif names:
        text = f"In the office: {names}."
    elif snap.others:
        text = f"In the office: about {_people(snap.others)}, not registered."
    elif snap.motion_last is not None and now - snap.motion_last <= MOTION_RECENT:
        ago = duration(now - snap.motion_last)
        return f"No known devices in the office, but the motion sensor saw movement {ago} ago."
    else:
        return "Nobody is in the office."
    if snap.motion_last is not None:
        text += f" Last motion {duration(now - snap.motion_last)} ago."
    return text


def format_gear(snap: Snapshot, now: float) -> str:
    if snap.stale:
        return _blind(snap, now)
    if not snap.gear_online and not snap.gear_offline:
        return "No club gear is known yet."
    online = ", ".join(snap.gear_online) or "none"
    offline = ", ".join(snap.gear_offline) or "none"
    return f"Online: {online}. Offline: {offline}."
