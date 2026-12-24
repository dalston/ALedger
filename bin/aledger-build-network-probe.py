#!/usr/bin/env python3
"""aledger-build-network-probe — Debian-repo reachability probe.

Run INSIDE python:3.12-slim by refresh.sh --diagnose (the script
text is passed via `python3 -c`, so the image needs no repo
files). Keeping the probe as a real file — instead of a shell-
quoted inline string — is the fix for the Dec 24 bug where
nested quotes were eaten by sh and Python died with SyntaxError,
producing a false "neither network reaches Debian repos" verdict.

Exit codes (refresh.sh verdict logic keys off these, never off
free-text): 0 DNS+apt OK, 3 DNS failed, 4 apt failed,
5 probe-script error (a bug here, NOT a network verdict).
Markers on stdout: PROBE-DNS-OK / PROBE-DNS-FAIL /
PROBE-APT-OK / PROBE-APT-FAIL / PROBE-SCRIPT-ERROR.
Args exist for tests: --dns-host, --apt-cmd (default apt-get
update with capped timeouts, ForceIPv4 for the residential
IPv6 stall).
"""
from __future__ import annotations

import argparse
import shlex
import socket
import subprocess
import sys

APT_CMD = ("apt-get -o Acquire::http::Timeout=10 "
           "-o Acquire::https::Timeout=10 -o Acquire::Retries=1 "
           "-o Acquire::ForceIPv4=true update")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dns-host", default="deb.debian.org")
    ap.add_argument("--apt-cmd", default=APT_CMD)
    args = ap.parse_args(argv)
    try:
        infos = socket.getaddrinfo(args.dns_host, 80,
                                   proto=socket.IPPROTO_TCP)
    except OSError as exc:
        print(f"PROBE-DNS-FAIL {args.dns_host}: {exc}")
        return 3
    addrs = sorted({info[4][0] for info in infos})
    print(f"PROBE-DNS-OK {args.dns_host} -> {', '.join(addrs)}")
    try:
        proc = subprocess.run(shlex.split(args.apt_cmd),
                              timeout=75)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"PROBE-APT-FAIL {exc}")
        return 4
    if proc.returncode != 0:
        print(f"PROBE-APT-FAIL apt exit {proc.returncode}")
        return 4
    print("PROBE-APT-OK apt index reachable")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # probe bug != network failure
        print(f"PROBE-SCRIPT-ERROR {type(exc).__name__}: {exc}")
        sys.exit(5)
