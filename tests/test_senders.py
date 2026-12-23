import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from presence.feeds import read_feed_dir
from presence.service import Registry

SENDERS = Path(__file__).resolve().parent.parent / "senders"


def stub(bin_dir, name, body):
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def setup(tmp_path):
    bin_dir = tmp_path / "bin"
    out = tmp_path / "out"
    bin_dir.mkdir()
    out.mkdir()
    # ssh stub: the last argument is the feed kind
    stub(bin_dir, "ssh", f'for a; do kind=$a; done\ncat > "{out}/$kind"\n')
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "PRESENCE_CONF": str(tmp_path / "conf")}
    return bin_dir, out, env


def test_lan_scan_fallback_pushes_reachable_neighbors(tmp_path):
    bin_dir, out, env = setup(tmp_path)
    (tmp_path / "conf").write_text("PRESENCE_HOST=h\nPRESENCE_KEY=k\nPRESENCE_IFACE=vmbr0\n")
    stub(bin_dir, "ping", "exit 1\n")
    stub(
        bin_dir,
        "ip",
        'case "$*" in\n'
        '*addr*) echo "5: vmbr0    inet 192.168.1.246/24 brd 192.168.1.255 scope global vmbr0";;\n'
        '*neigh*) echo "192.168.1.1 lladdr aa:00:00:00:00:01 REACHABLE";'
        ' echo "192.168.1.9 lladdr aa:00:00:00:00:02 REACHABLE";;\n'
        "esac\n",
    )
    result = subprocess.run(
        ["bash", str(SENDERS / "lan-scan")], env=env, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert (out / "neighbors").read_text() == (
        "192.168.1.1 aa:00:00:00:00:01\n192.168.1.9 aa:00:00:00:00:02\n"
    )


def test_lan_scan_does_not_push_an_empty_scan(tmp_path):
    bin_dir, out, env = setup(tmp_path)
    (tmp_path / "conf").write_text("PRESENCE_HOST=h\nPRESENCE_KEY=k\nPRESENCE_IFACE=vmbr0\n")
    stub(bin_dir, "ping", "exit 1\n")
    stub(bin_dir, "ip", 'case "$*" in *addr*) echo "5: vmbr0 inet 192.168.1.246/24";; esac\n')
    result = subprocess.run(
        ["bash", str(SENDERS / "lan-scan")], env=env, capture_output=True, check=False
    )
    assert result.returncode != 0
    assert not (out / "neighbors").exists()


def test_condor_push_sends_leases_and_gear(tmp_path):
    bin_dir, out, env = setup(tmp_path)
    leases = tmp_path / "dhcp4.leases"
    leases.write_text("address,hwaddr\n")
    (tmp_path / "conf").write_text(
        f"PRESENCE_HOST=h\nPRESENCE_KEY=k\nPRESENCE_LAN_PREFIX=192.168.1.\n"
        f"PRESENCE_LEASES={leases}\n"
    )
    stub(bin_dir, "php", 'echo "aa:00:00:00:00:05 doorbot"\n')
    result = subprocess.run(
        ["sh", str(SENDERS / "condor-push")], env=env, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert sorted(os.listdir(out)) == ["gear", "leases"]
    assert (out / "leases").read_text() == "address,hwaddr\n"
    assert (out / "gear").read_text() == "aa:00:00:00:00:05 doorbot\n"


def test_lan_scan_reuses_a_live_connection(tmp_path):
    bin_dir, out, env = setup(tmp_path)
    # AF_UNIX paths are short, so not under tmp_path
    control = Path(tempfile.mkdtemp(prefix="op", dir="/tmp"))
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(str(control / "cm"))
    (tmp_path / "conf").write_text("PRESENCE_HOST=h\nPRESENCE_KEY=k\nPRESENCE_IFACE=vmbr0\n")
    stub(bin_dir, "ping", "exit 1\n")
    stub(
        bin_dir,
        "ip",
        'case "$*" in *addr*) echo "5: vmbr0 inet 192.168.1.246/24";;'
        ' *neigh*) echo "192.168.1.1 lladdr aa:00:00:00:00:01 REACHABLE";; esac\n',
    )
    stub(bin_dir, "ssh", f'echo "$*" > "{out}/args"\ncat > /dev/null\n')
    env["PRESENCE_CONTROL_DIR"] = str(control)
    result = subprocess.run(
        ["bash", str(SENDERS / "lan-scan")], env=env, capture_output=True, check=False
    )
    sock.close()
    shutil.rmtree(control)
    assert result.returncode == 0, result.stderr
    assert f"ControlPath={control}/cm" in (out / "args").read_text()


def test_lan_scan_reports_its_own_host(tmp_path):
    bin_dir, out, env = setup(tmp_path)
    (tmp_path / "conf").write_text("PRESENCE_HOST=h\nPRESENCE_KEY=k\nPRESENCE_IFACE=vmbr0\n")
    stub(bin_dir, "arp-scan", 'printf "192.168.1.1\\taa:00:00:00:00:01\\n"\n')
    stub(
        bin_dir,
        "ip",
        'case "$*" in\n'
        '*link*) echo "5: vmbr0: <UP> mtu 1500 link/ether aa:00:00:00:00:0f";;\n'
        '*addr*) echo "5: vmbr0 inet 192.168.1.246/24";;\n'
        "esac\n",
    )
    result = subprocess.run(
        ["bash", str(SENDERS / "lan-scan")], env=env, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert (out / "neighbors").read_text() == (
        "192.168.1.1\taa:00:00:00:00:01\n192.168.1.246 aa:00:00:00:00:0f\n"
    )


def neighbor_stubs(bin_dir):
    stub(bin_dir, "ping", "exit 1\n")
    stub(bin_dir, "hostname", 'echo "Room-Core"\n')
    stub(
        bin_dir,
        "ip",
        'case "$*" in *addr*) echo "5: vmbr0 inet 192.168.1.246/24";;'
        ' *neigh*) echo "192.168.1.1 lladdr aa:00:00:00:00:01 REACHABLE";; esac\n',
    )


def test_lan_scan_local_mode_writes_the_feed_file(tmp_path):
    bin_dir, out, env = setup(tmp_path)
    feed = tmp_path / "feed"
    feed.mkdir()
    (tmp_path / "conf").write_text(f"PRESENCE_IFACE=vmbr0\nPRESENCE_LOCAL_DIR={feed}\n")
    neighbor_stubs(bin_dir)
    result = subprocess.run(
        ["bash", str(SENDERS / "lan-scan")], env=env, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert not (out / "neighbors").exists()  # no ssh
    assert os.listdir(feed) == ["roomcore-neighbors.feed"]
    assert (feed / "roomcore-neighbors.feed").read_text() == "192.168.1.1 aa:00:00:00:00:01\n"
    assert read_feed_dir(feed)[0].source == "roomcore"


def test_lan_scan_local_mode_checks_the_source_name(tmp_path):
    bin_dir, _, env = setup(tmp_path)
    feed = tmp_path / "feed"
    feed.mkdir()
    (tmp_path / "conf").write_text(f"PRESENCE_IFACE=vmbr0\nPRESENCE_LOCAL_DIR={feed}\n")
    neighbor_stubs(bin_dir)
    env["PRESENCE_SOURCE"] = "room-core"
    result = subprocess.run(
        ["bash", str(SENDERS / "lan-scan")], env=env, capture_output=True, check=False
    )
    assert result.returncode == 2
    assert os.listdir(feed) == []


def export(data_dir):
    return subprocess.run(
        [sys.executable, "-I", str(SENDERS / "registrations-export"), str(data_dir)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_registrations_export_prints_valid_lines(tmp_path):
    (tmp_path / "registrations.config").write_text(
        json.dumps(
            {
                "aa:00:00:00:00:02": "bob",
                "AA-00-00-00-00-01": "alice",
                "bad": "x",
                "aa:00:00:00:00:03": "no spaces",
            }
        )
    )
    result = export(tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "aa:00:00:00:00:01 alice\naa:00:00:00:00:02 bob\n# end 2\n"


def test_registrations_export_fails_without_a_file(tmp_path):
    result = export(tmp_path)
    assert result.returncode == 1
    assert result.stdout == ""


def pull_env(tmp_path, ssh_body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub(bin_dir, "ssh", ssh_body)
    data = tmp_path / "room"
    data.mkdir()
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "PRESENCE_REG_HOST": "h",
        "PRESENCE_REG_KEY": "k",
        "PRESENCE_DATA_DIR": str(data),
    }
    return data, env


def pull(env):
    return subprocess.run(
        [sys.executable, "-I", str(SENDERS / "registrations-pull")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_registrations_pull_round_trip(tmp_path):
    source = tmp_path / "newyakko"
    source.mkdir()
    regs = {"aa:00:00:00:00:01": "alice", "aa:00:00:00:00:02": "bob"}
    (source / "registrations.config").write_text(json.dumps(regs))
    data, env = pull_env(
        tmp_path, f'exec "{sys.executable}" -I "{SENDERS / "registrations-export"}" "{source}"\n'
    )
    result = pull(env)
    assert result.returncode == 0, result.stderr
    target = data / "registrations.config"
    assert Registry(target).load() == regs
    assert target.stat().st_mode & 0o777 == 0o600
    assert os.listdir(data) == ["registrations.config"]


def test_registrations_pull_keeps_the_old_copy(tmp_path):
    for n, body in enumerate(
        (
            "exit 255\n",  # ssh failed
            'echo "aa:00:00:00:00:01 alice"\n',  # no end line
            'printf "aa:00:00:00:00:01 alice\\n# end 2\\n"\n',  # cut short
            'printf "aa:00:00:00:00:01 a b\\n# end 1\\n"\n',  # bad nick
            "",  # empty
        )
    ):
        run_dir = tmp_path / str(n)
        run_dir.mkdir()
        data, env = pull_env(run_dir, body)
        old = data / "registrations.config"
        old.write_text('{"aa:00:00:00:00:09": "old"}')
        result = pull(env)
        assert result.returncode == 1, body
        assert old.read_text() == '{"aa:00:00:00:00:09": "old"}'
        assert os.listdir(data) == ["registrations.config"]


def test_registrations_pull_accepts_no_registrations(tmp_path):
    data, env = pull_env(tmp_path, 'echo "# end 0"\n')
    (data / "registrations.config").write_text('{"aa:00:00:00:00:09": "old"}')
    assert pull(env).returncode == 0
    assert Registry(data / "registrations.config").load() == {}
