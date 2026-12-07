import os

from presence import feeds

NOW = 1_800_000_000.0
HEADER = (
    "address,hwaddr,client_id,valid_lifetime,expire,subnet_id,"
    "fqdn_fwd,fqdn_rev,hostname,state,user_context,pool_id\n"
)


def lease(ip, mac, expire, state=0, host="", life=600):
    return f"{ip},{mac},,{life},{int(expire)},1,0,0,{host},{state},,0\n"


def test_leases_keep_active_rows_only():
    body = (
        HEADER
        + lease("192.168.1.50", "AA:00:00:00:00:01", NOW + 300, host="laptop")
        + lease("192.168.1.51", "aa:00:00:00:00:02", NOW - 1)
        + lease("192.168.1.52", "aa:00:00:00:00:03", NOW + 300, state=2)
    )
    got = feeds.parse_leases(body, NOW)
    assert got == {"aa:00:00:00:00:01": "laptop"}


def test_leases_last_row_for_an_address_wins():
    # Kea appends rows. A later release row ends the lease.
    body = (
        HEADER
        + lease("192.168.1.50", "aa:00:00:00:00:01", NOW + 300)
        + lease("192.168.1.50", "aa:00:00:00:00:01", NOW - 5, life=0)
    )
    assert feeds.parse_leases(body, NOW) == {}


def test_leases_skip_bad_rows_and_old_header():
    body = "# RESERVED_MACS: aa:00:00:00:00:09\n" + HEADER + "garbage\n"
    body += lease("192.168.1.50", "not-a-mac", NOW + 300)
    assert feeds.parse_leases(body, NOW) == {}


def test_neighbors_accept_scan_and_arp_formats():
    body = (
        "192.168.1.20\taa:00:00:00:00:01\tVendor Inc.\n"
        "? (192.168.1.21) at aa:00:00:00:00:02 on bge1 expires in 1180 seconds [ethernet]\n"
        "? (192.168.1.22) at (incomplete) on bge1 expired [ethernet]\n"
        "192.168.1.255 ff:ff:ff:ff:ff:ff\n"
        "aa-00-00-00-00-03 192.168.1.23\n"
    )
    got = feeds.parse_neighbors(body)
    assert got == {"aa:00:00:00:00:01", "aa:00:00:00:00:02", "aa:00:00:00:00:03"}


def test_gear_lines():
    body = "# club gear\naa:00:00:00:00:01 doorbot\nAA:00:00:00:00:02 bambu printer\nbad line\n"
    assert feeds.parse_gear(body) == {
        "aa:00:00:00:00:01": "doorbot",
        "aa:00:00:00:00:02": "bambu printer",
    }


def test_motion_lines():
    body = "door-sensor 1799999990\nbench 1799999000\nbroken x\n"
    assert feeds.parse_motion(body) == {"door-sensor": 1799999990.0, "bench": 1799999000.0}


def test_normalize_mac():
    assert feeds.normalize_mac("AA-BB-CC-DD-EE-FF") == "aa:bb:cc:dd:ee:ff"
    assert feeds.normalize_mac("a:b:c:d:e:f") == "0a:0b:0c:0d:0e:0f"
    assert feeds.normalize_mac("zz:bb:cc:dd:ee:ff") is None
    assert feeds.normalize_mac("ff:ff:ff:ff:ff:ff") is None
    assert feeds.normalize_mac("01:00:5e:00:00:01") is None  # multicast
    assert feeds.normalize_mac("00:00:00:00:00:00") is None


def test_read_feed_dir_uses_name_and_mtime(tmp_path):
    (tmp_path / "condor-leases.feed").write_text("x")
    (tmp_path / "albatross-neighbors.feed").write_text("y")
    (tmp_path / ".albatross-neighbors.tmp").write_text("partial")
    (tmp_path / "bad-kind.feed").write_text("z")
    (tmp_path / "noformat").write_text("z")
    os.utime(tmp_path / "condor-leases.feed", (NOW - 30, NOW - 30))

    got = {f.name: f for f in feeds.read_feed_dir(tmp_path)}

    assert set(got) == {"condor-leases", "albatross-neighbors"}
    assert got["condor-leases"].source == "condor"
    assert got["condor-leases"].kind == "leases"
    assert got["condor-leases"].updated == NOW - 30
    assert got["albatross-neighbors"].body == "y"


def test_read_feed_dir_skips_and_reports_bad_entries(tmp_path):
    (tmp_path / "condor-leases.feed").mkdir()
    (tmp_path / "albatross-neighbors.feed").write_text("y")
    bad: list[str] = []
    got = feeds.read_feed_dir(tmp_path, bad)
    assert [f.name for f in got] == ["albatross-neighbors"]
    assert bad == ["condor-leases.feed"]


def test_read_feed_dir_missing_dir(tmp_path):
    assert feeds.read_feed_dir(tmp_path / "nope") == []
