"""Start CWF for one previously selected Android device on the owner's tailnet."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CONFIG = Path.home() / ".config/slmar-quant/phone.json"
PORT = 8450


def paired(status, *, hostname=None, pin=None):
    if status["BackendState"] != "Running":
        raise ValueError("Tailscale is unavailable")
    me = status["Self"]
    owner = status["User"][str(me["UserID"])]["LoginName"]
    host = me["DNSName"].rstrip(".")
    if not owner or not host.endswith(".ts.net") or not (hostname or pin):
        raise ValueError("Missing private phone configuration")
    phones = [
        p
        for p in (status.get("Peer") or {}).values()
        if p.get("UserID") == me["UserID"]
        and p.get("OS") == "android"
        and p.get("ID")
        and (p["ID"] == pin["node"] if pin else p.get("HostName") == hostname)
    ]
    if len(phones) != 1:
        raise ValueError("Expected exactly one paired Android device")
    phone = phones[0]
    identity = dict(node=phone["ID"], owner=owner, server=me["ID"])
    if pin and pin != identity:
        raise ValueError("The paired device or account changed")
    ips = [ipaddress.ip_address(ip) for ip in phone["TailscaleIPs"]]
    if not ips or any(
        ip not in ipaddress.ip_network("100.64.0.0/10")
        and ip not in ipaddress.ip_network("fd7a:115c:a1e0::/48")
        for ip in ips
    ):
        raise ValueError("Expected private Tailscale addresses")
    return identity, dict(
        CWF_PHONE_HOST=f"{host}:{PORT}",
        CWF_PHONE_USER=owner,
        CWF_PHONE_IPS=",".join(map(str, ips)),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", metavar="ANDROID_HOSTNAME")
    args = parser.parse_args()
    os.umask(0o077)
    status = json.loads(
        subprocess.check_output(["/usr/bin/tailscale", "status", "--json"], timeout=10)
    )
    if args.pair:
        pin, _ = paired(status, hostname=args.pair)
        CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with CONFIG.open("x") as f:
            json.dump(pin, f)
        print("Saved the paired Tailscale device for CWF.")
        return
    if (
        CONFIG.is_symlink()
        or CONFIG.stat().st_uid != os.getuid()
        or CONFIG.stat().st_mode & 0o077
    ):
        raise ValueError("Use an owner-only phone configuration")
    _, env = paired(status, pin=json.loads(CONFIG.read_bytes()))
    # The backend only listens on 127.0.0.1.
    exe = Path.home() / ".local/bin/cwf"
    os.execve(
        exe,
        [str(exe), "--paired-phone", "--port", "8787"],
        {**env, "HOME": str(Path.home()), "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"},
    )


if __name__ == "__main__":
    main()
