"""Guess a device type from its DHCP hostname."""

import re

# First match wins, so tablets come before phones.
_RULES = [
    ("wearable", r"watch"),
    ("tablet", r"ipad|tab\b|tab-|tablet"),
    ("phone", r"iphone|android|galaxy|pixel|oneplus|motorola|moto-|phone"),
    ("computer", r"mac|laptop|desktop|thinkpad|surface|notebook|\bpc\b|-pc|book"),
]
_COMPILED = [(kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in _RULES]


def device_type(hostname: str) -> str:
    """Return phone, tablet, computer, wearable or other."""
    for kind, pattern in _COMPILED:
        if hostname and pattern.search(hostname):
            return kind
    return "other"
