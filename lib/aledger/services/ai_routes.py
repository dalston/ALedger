"""services.ai_routes — container routes to AI endpoints.

Why a workstation-reachable endpoint can fail in Docker: the
container sits on a bridge network, so its traffic is NATed
behind the host with a bridge source address — it is NOT on
the tailnet, NOT loopback, and NOT the workstation as far as
Tailscale ACLs, host firewall rules, and return routes are
concerned. A tailnet peer (100.64.0.0/10), a LAN host that
only trusts the workstation, or a loopback service may accept
the workstation and silently drop/refuse the container.

Fix: bin/refresh.sh runs one bridge-only TCP proxy per such
endpoint (bin/aledger-ollama-proxy, bound ONLY to docker
bridge gateway IPs, fixed configured target, never
0.0.0.0/LAN) and writes the mapping to
$ALEDGER_DATA/config/ai-endpoint-routes.json:

  {"version": 1, "routes": {"http://100.79.108.89:11435":
    {"endpoint": "http://host.docker.internal:11440",
     "proxy_port": 11440, "target_host": "100.79.108.89",
     "target_port": 11435, "via": "bridge proxy"}}}

The app applies routes ONLY in the container
(ALEDGER_IN_DOCKER=1) or when ALEDGER_AI_ENDPOINT_ROUTES (JSON,
same shape or bare routes dict) is set explicitly; native
runs always dial the user's real endpoint. Settings keeps
showing the real endpoint plus "via bridge proxy". The proxy
is a raw TCP forwarder, so HTTPS passes through untouched
(SNI/certificate stay the original host's — the client
verifies against tls_hostname, not host.docker.internal).
DNS names are resolved on the workstation by the proxy
process, which is exactly the resolver view that works.
Host-network mode remains a last-resort fallback only.
"""
from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
from urllib.parse import urlparse

__all__ = ["RESERVED_PROXY_PORTS", "normalize_endpoint",
           "needs_bridge_proxy", "allocate_proxy_ports",
           "routes_file", "load_routes", "route_for",
           "apply_routes", "write_routes", "mapped_endpoint"]

# Local Ollama proxy (11435), zollama local forward (11436),
# Ollama itself (11434), web (8080): endpoint proxies start
# above these and never reuse them.
RESERVED_PROXY_PORTS = {8080, 11434, 11435, 11436}
_FIRST_PROXY_PORT = 11440
_TAILNET = ipaddress.ip_network("100.64.0.0/10")


def normalize_endpoint(endpoint: str) -> str:
    return str(endpoint or "").strip().rstrip("/")


def _host(endpoint: str) -> str:
    return (urlparse(normalize_endpoint(endpoint)).hostname
            or "").lower()


def needs_bridge_proxy(endpoint: str) -> bool:
    """Preflight: endpoints the container predictably cannot
    dial as itself — loopback, tailnet CGNAT, private/LAN,
    link-local, .ts.net/.local names. Public IPs/hostnames
    are tried direct first; refresh proxies them only after
    an in-container probe fails while the workstation works.
    host.docker.internal is already the bridge gateway."""
    host = _host(endpoint)
    if not host or host in ("host.docker.internal",
                            "host.containers.internal"):
        return False
    if host in ("localhost",) or host.endswith(
            (".ts.net", ".local", ".lan", ".home", ".internal")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False  # public DNS name: direct first
    return bool(ip.is_loopback or ip.is_private
                or ip.is_link_local or ip in _TAILNET)


def allocate_proxy_ports(endpoints, previous=None) -> dict:
    """Deterministic listen ports per endpoint: reuse the
    previous route's port when still free, else 11440+ in
    sorted-endpoint order, skipping reserved/used ports."""
    previous = previous or {}
    used = set(RESERVED_PROXY_PORTS)
    out: dict[str, int] = {}
    ordered = sorted({normalize_endpoint(e) for e in endpoints})
    for endpoint in ordered:  # stable reuse first
        port = (previous.get(endpoint) or {}).get("proxy_port")
        if isinstance(port, int) and port not in used \
                and 1024 <= port <= 65535:
            out[endpoint] = port
            used.add(port)
    nxt = _FIRST_PROXY_PORT
    for endpoint in ordered:
        if endpoint in out:
            continue
        while nxt in used:
            nxt += 1
        out[endpoint] = nxt
        used.add(nxt)
        nxt += 1
    return out


def routes_file(root=None) -> Path:
    from ..core.paths import data_root
    return (Path(root) if root else data_root()) \
        / "config" / "ai-endpoint-routes.json"


def _routes_from(raw) -> dict:
    if isinstance(raw, dict) and isinstance(
            raw.get("routes"), dict):
        raw = raw["routes"]
    if not isinstance(raw, dict):
        return {}
    out = {}
    for endpoint, route in raw.items():
        if not isinstance(route, dict):
            continue
        mapped = normalize_endpoint(route.get("endpoint") or "")
        parsed = urlparse(mapped)
        if parsed.scheme not in ("http", "https") \
                or not parsed.hostname:
            continue
        out[normalize_endpoint(endpoint)] = {
            "endpoint": mapped,
            "proxy_port": route.get("proxy_port"),
            "target_host": route.get("target_host") or "",
            "target_port": route.get("target_port"),
            "via": route.get("via") or "bridge proxy"}
    return out


def load_routes(root=None, *, environ=None) -> dict:
    """Active routes: explicit env JSON wins; the generated
    file applies only inside the container. Native = {}."""
    env = os.environ if environ is None else environ
    raw_env = (env.get("ALEDGER_AI_ENDPOINT_ROUTES") or "").strip()
    if raw_env:
        try:
            return _routes_from(json.loads(raw_env))
        except ValueError:
            return {}
    if env.get("ALEDGER_IN_DOCKER") != "1":
        return {}
    try:
        return _routes_from(json.loads(
            routes_file(root).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def route_for(endpoint: str, root=None, *, environ=None):
    return load_routes(root, environ=environ).get(
        normalize_endpoint(endpoint))


def mapped_endpoint(endpoint: str, proxy_port: int) -> str:
    """Container-side URL for a proxied endpoint: same scheme
    and path, host.docker.internal:<proxy_port>."""
    parsed = urlparse(normalize_endpoint(endpoint))
    path = parsed.path.rstrip("/")
    return (f"{parsed.scheme}://host.docker.internal:"
            f"{proxy_port}{path}")


def apply_routes(entries, root=None, *, environ=None) -> list:
    """Annotate endpoint dicts in place: route_endpoint /
    via_bridge_proxy / proxy_port / tls_hostname. The user's
    `endpoint` is never rewritten (Settings shows it)."""
    routes = load_routes(root, environ=environ)
    for entry in entries:
        route = routes.get(normalize_endpoint(
            entry.get("endpoint") or ""))
        if route:
            entry["route_endpoint"] = route["endpoint"]
            entry["via_bridge_proxy"] = True
            entry["proxy_port"] = route.get("proxy_port")
            if urlparse(route["endpoint"]).scheme == "https":
                entry["tls_hostname"] = _host(
                    entry.get("endpoint") or "")
        else:
            entry.setdefault("route_endpoint",
                             entry.get("endpoint") or "")
            entry.setdefault("via_bridge_proxy", False)
    return entries


def write_routes(routes: dict, root=None) -> Path:
    """Atomic generated-routes file (refresh only)."""
    path = routes_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1,
               "generated_by": "bin/refresh.sh",
               "routes": _routes_from(routes)}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2,
                              sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)
    return path
