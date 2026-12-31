"""services.ai_proxy_manager — per-endpoint bridge proxies.

Run by bin/refresh.sh (never by the web app):
  python3 -m aledger.services.ai_proxy_manager ensure
  python3 -m aledger.services.ai_proxy_manager after-up
  python3 -m aledger.services.ai_proxy_manager diagnose
  python3 -m aledger.services.ai_proxy_manager stop-all

For every enabled configured AI endpoint that the container
predictably cannot dial as itself (tailnet/private/loopback/
.ts.net — see services.ai_routes for why), start/reuse one
bin/aledger-ollama-proxy bound ONLY to docker bridge gateway
IPs on a deterministic port, forwarding TCP to the fixed
configured target (DNS resolved here, on the workstation).
Public endpoints are left direct; after-up probes them from
inside the container and proxies only those that fail there
while answering on the workstation. Mappings land in
$ALEDGER_DATA/config/ai-endpoint-routes.json; the container
applies them transparently, Settings shows the real endpoint
+ "via bridge proxy". No payload logging; the proxy is not
an open relay (bridge-gateway bind + one fixed target).
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from .ai_proxy_probe import (bridge_binds, configured_endpoints,
                             container_probe, probe_tags)
from .ai_routes import (allocate_proxy_ports, mapped_endpoint,
                        needs_bridge_proxy, normalize_endpoint,
                        routes_file, write_routes)

REPO = Path(__file__).resolve().parents[3]
PROXY = REPO / "bin" / "aledger-ollama-proxy"


def proxy_dir() -> Path:
    return Path(os.environ.get("ALEDGER_OLLAMA_PROXY_DIR")
                or Path(os.environ.get("XDG_CACHE_HOME")
                        or Path.home() / ".cache") / "aledger")


def _slug(endpoint: str) -> str:
    return hashlib.sha1(endpoint.encode()).hexdigest()[:10]


def _paths(endpoint: str):
    base = proxy_dir() / f"endpoint-proxy-{_slug(endpoint)}"
    return (Path(str(base) + ".pid"),
            Path(str(base) + ".state"),
            Path(str(base) + ".log"))


def _pid_ours(pidfile: Path) -> int:
    try:
        pid = int(pidfile.read_text().strip())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return 0
    cmdline = Path(f"/proc/{pid}/cmdline")
    if cmdline.is_file() and b"aledger-ollama-proxy" \
            not in cmdline.read_bytes():
        return 0
    return pid


def _listening(bind: str, port: int) -> bool:
    try:
        with socket.create_connection((bind, port), timeout=1):
            return True
    except OSError:
        return False


def _stop_one(endpoint: str, reason: str) -> None:
    pidfile, state, _log = _paths(endpoint)
    pid = _pid_ours(pidfile)
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(30):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        print(f"refresh.sh: ai endpoint proxy: stopped pid "
              f"{pid} for {endpoint} ({reason})")
    pidfile.unlink(missing_ok=True)
    state.unlink(missing_ok=True)


def stop_all(reason: str = "--down") -> int:
    directory = proxy_dir()
    for pidfile in sorted(directory.glob("endpoint-proxy-*.pid")):
        pid = _pid_ours(pidfile)
        if pid:
            os.kill(pid, signal.SIGTERM)
            for _ in range(30):
                try:
                    os.kill(pid, 0)
                except OSError:
                    break
                time.sleep(0.1)
            print(f"refresh.sh: ai endpoint proxy: stopped "
                  f"pid {pid} ({reason})")
        pidfile.unlink(missing_ok=True)
        Path(str(pidfile)[:-4] + ".state").unlink(
            missing_ok=True)
    routes_file().unlink(missing_ok=True)
    return 0


def _ensure_proxy(entry, binds, port) -> bool:
    endpoint = entry["endpoint"]
    parsed = urlparse(endpoint)
    target_host = parsed.hostname or ""
    target_port = parsed.port or (
        443 if parsed.scheme == "https" else 80)
    pidfile, state, log = _paths(endpoint)
    binds_csv = ",".join(binds)
    pid = _pid_ours(pidfile)
    if pid and state.is_file():
        text = state.read_text()
        if f"binds={binds_csv}" in text \
                and f"listen_port={port}" in text \
                and f"target_host={target_host}" in text \
                and f"target_port={target_port}" in text \
                and all(_listening(b, port) for b in binds):
            print(f"refresh.sh: ai endpoint proxy: reusing "
                  f"pid {pid} {binds_csv}:{port} -> "
                  f"{target_host}:{target_port} "
                  f"for {entry['name']} (bridge only)")
            return True
    if pid:
        _stop_one(endpoint, "stale or config changed")
    proxy_dir().mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(PROXY)]
    for bind in binds:
        cmd += ["--bind", bind]
    cmd += ["--listen-port", str(port),
            "--target-host", target_host,
            "--target-port", str(target_port),
            "--pidfile", str(pidfile),
            "--state-file", str(state)]
    with open(log, "ab") as fh:
        subprocess.Popen(cmd, stdout=fh, stderr=fh,
                         stdin=subprocess.DEVNULL,
                         start_new_session=True)
    for _ in range(30):
        if _pid_ours(pidfile) and all(
                _listening(b, port) for b in binds):
            print(f"refresh.sh: ai endpoint proxy: started "
                  f"{binds_csv}:{port} -> "
                  f"{target_host}:{target_port} for "
                  f"{entry['name']} (bridge only, no LAN; "
                  f"container uses "
                  f"{mapped_endpoint(endpoint, port)})")
            return True
        time.sleep(0.1)
    print(f"refresh.sh: ai endpoint proxy: FAILED to listen "
          f"on {binds_csv}:{port} for {entry['name']}; "
          f"log {log}", file=sys.stderr)
    return False


def _previous_routes() -> dict:
    try:
        raw = json.loads(routes_file().read_text())
        return raw.get("routes") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def plan(entries=None) -> list[dict]:
    entries = configured_endpoints() if entries is None \
        else entries
    rows = []
    for entry in entries:
        probe = probe_tags(entry["endpoint"])
        rows.append({**entry,
                     "needs_proxy": needs_bridge_proxy(
                         entry["endpoint"]),
                     "workstation": probe})
    return rows


def ensure(rows=None, binds=None, *, force=()) -> dict:
    """Start proxies for needs-proxy (or forced) endpoints,
    write routes, stop proxies no longer configured."""
    rows = plan() if rows is None else rows
    binds = bridge_binds() if binds is None else binds
    wanted = [r for r in rows if r["needs_proxy"]
              or r["endpoint"] in force]
    routes: dict = {}
    if wanted and not binds:
        print("refresh.sh: ai endpoint proxy: no docker "
              "bridge gateway found; cannot proxy "
              + ", ".join(r["endpoint"] for r in wanted),
              file=sys.stderr)
        return routes
    ports = allocate_proxy_ports(
        [r["endpoint"] for r in wanted], _previous_routes())
    for row in wanted:
        port = ports[row["endpoint"]]
        # Skip ports already occupied by something else
        # (leftover proxy, another service) on our binds.
        pidfile, _state, _log = _paths(row["endpoint"])
        while any(_listening(b, port) for b in binds) \
                and not _pid_ours(pidfile):
            port += 1
        if _ensure_proxy(row, binds, port):
            parsed = urlparse(row["endpoint"])
            routes[row["endpoint"]] = {
                "endpoint": mapped_endpoint(
                    row["endpoint"], port),
                "proxy_port": port,
                "target_host": parsed.hostname or "",
                "target_port": parsed.port or (
                    443 if parsed.scheme == "https" else 80),
                "via": "bridge proxy"}
    # Stop proxies for endpoints no longer wanted.
    wanted_slugs = {_slug(r["endpoint"]) for r in wanted}
    for pidfile in proxy_dir().glob("endpoint-proxy-*.pid"):
        if pidfile.name[15:-4] not in wanted_slugs:
            pid = _pid_ours(pidfile)
            if pid:
                os.kill(pid, signal.SIGTERM)
                print(f"refresh.sh: ai endpoint proxy: "
                      f"stopped pid {pid} (no longer "
                      f"configured)")
            pidfile.unlink(missing_ok=True)
            Path(str(pidfile)[:-4] + ".state").unlink(
                missing_ok=True)
    if routes:
        write_routes(routes)
        print(f"refresh.sh: ai endpoint routes: "
              f"{routes_file()} ({len(routes)} proxied)")
    else:
        routes_file().unlink(missing_ok=True)
    for row in rows:
        ws = row["workstation"]
        model = row.get("model") or ""
        present = model in ws["models"] if model else False
        route = routes.get(row["endpoint"])
        print(f"refresh.sh: ai endpoint {row['name']} "
              f"{row['endpoint']} model {model or '(none)'}: "
              f"workstation "
              f"{'reachable' if ws['reachable'] else 'UNREACHABLE'}"
              f"{', model present' if present else ''}; "
              f"container "
              f"{'via bridge proxy ' + route['endpoint'] if route else 'direct'}")
    return routes


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if os.environ.get("ALEDGER_OLLAMA_PROXY") == "0" \
            and args[:1] in (["ensure"], ["after-up"]):
        print("refresh.sh: ai endpoint proxy: disabled via "
              "ALEDGER_OLLAMA_PROXY=0", file=sys.stderr)
        return 0
    if args == ["ensure"]:
        ensure()
    elif args == ["after-up"]:
        from .ai_proxy_report import after_up
        return after_up()
    elif args == ["diagnose"]:
        from .ai_proxy_report import diagnose
        return diagnose()
    elif args == ["stop-all"]:
        return stop_all()
    else:
        print("usage: ai_proxy_manager "
              "ensure|after-up|diagnose|stop-all",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
