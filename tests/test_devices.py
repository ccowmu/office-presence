import pytest

from presence.devices import device_type


@pytest.mark.parametrize(
    ("hostname", "kind"),
    [
        ("iphone", "phone"),
        ("Lochlans-iPhone", "phone"),
        ("Galaxy-S24", "phone"),
        ("android-7f3a9c", "phone"),
        ("Pixel-8", "phone"),
        ("ipad", "tablet"),
        ("Galaxy-Tab-S9", "tablet"),
        ("mac", "computer"),
        ("MacBook-Pro", "computer"),
        ("laptop-s70s0s83", "computer"),
        ("DESKTOP-4KQ2J1L", "computer"),
        ("thinkpad-x1", "computer"),
        ("Apple-Watch", "wearable"),
        ("", "other"),
        ("esp32-bench", "other"),
    ],
)
def test_device_type(hostname, kind):
    assert device_type(hostname) == kind
