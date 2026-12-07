import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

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
