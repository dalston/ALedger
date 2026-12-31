"""services.ai_proxy_probe — endpoint reachability probes.

Workstation probe (curl --noproxy '*', so proxy env cannot
hijack tailnet/LAN), docker bridge gateway discovery, and
in-container /api/tags probe. Used by ai_proxy_manager.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from .ai_routes import normalize_endpoint

REPO = Path(__file__).resolve().parents[3]
PROXY = REPO / "bin" / "aledger-ollama-proxy"


def configured_endpoints() -> list[dict]:
    """Enabled configured endpoints (presets included only
    when configured/selected), env overrides ignored so the
    user's real endpoints are what get proxied. Loopback /
    host.docker.internal entries are the existing local
    Ollama path and are excluded here."""
    from ..core import yamlmini
    from ..core.paths import config_file
    from .ai_endpoints import endpoint_configs
    try:
        raw = yamlmini.load(
            config_file().read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 — no config, no proxies
        return []
    ollama = raw.get("ollama") or {}
    if not isinstance(ollama.get("endpoints"), list) \
            or not ollama.get("endpoints"):
        # Presets alone never spawn proxies: Steve standby is
        # proxied only once configured/selected (saved list
        # or a legacy remote endpoint).
        legacy = str(ollama.get("endpoint") or "")
        host = (urlparse(legacy).hostname or "").lower()
        if not legacy or host in ("127.0.0.1", "localhost",
                                  "::1",
                                  "host.docker.internal"):
            return []
        return [{"id": "legacy", "name": "Configured Ollama",
                 "endpoint": legacy.rstrip("/"),
                 "model": str(ollama.get("model") or ""),
                 "enabled": ollama.get("enabled") is not False,
                 "fallback": False, "timeout": 120}]
    saved = {k: os.environ.pop(k, None) for k in
             ("ALEDGER_OLLAMA_HOST", "ALEDGER_OLLAMA_MODEL")}
    try:
        entries = endpoint_configs(raw)
    finally:
        for key, value in saved.items():
            if value is not None:
                os.environ[key] = value
    out, seen = [], set()
    for entry in entries:
        if not entry.get("enabled"):
            continue
        host = (urlparse(entry["endpoint"]).hostname
                or "").lower()
        if host in ("127.0.0.1", "localhost", "::1",
                    "host.docker.internal",
                    "host.containers.internal"):
            continue
        if entry["endpoint"] in seen:
            continue
        seen.add(entry["endpoint"])
        out.append(entry)
    return out


def probe_tags(endpoint: str, timeout: float = 3.0) -> dict:
    """Workstation /api/tags probe. curl --noproxy '*' so a
    proxy env can never hijack tailnet/LAN traffic."""
    url = normalize_endpoint(endpoint) + "/api/tags"
    body = ""
    curl = shutil.which("curl")
    if curl:
        try:
            proc = subprocess.run(
                [curl, "-fsS", "--noproxy", "*",
                 "--max-time", str(timeout), url],
                capture_output=True, text=True,
                timeout=timeout + 2)
            body = proc.stdout if proc.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            body = ""
    else:
        import urllib.request
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}))
        try:
            with opener.open(url, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 — probe verdict only
            body = ""
    try:
        data = json.loads(body)
        models = [m.get("name", "") for m in
                  data.get("models", []) if isinstance(m, dict)]
        return {"reachable": True, "models": models}
    except (ValueError, AttributeError):
        return {"reachable": False, "models": []}


def bridge_binds(extra=()) -> list[str]:
    """Docker bridge gateway IPs (docker0 + br-* + bridge
    network gateways + container host.docker.internal)."""
    found: list[str] = []
    try:
        out = subprocess.run(
            ["ip", "-4", "-o", "addr", "show"],
            capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and (parts[1] == "docker0"
                                    or parts[1].startswith("br-")):
                found.append(parts[3].split("/")[0])
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        nets = subprocess.run(
            ["docker", "network", "ls", "-q"],
            capture_output=True, text=True, timeout=5).stdout
        for net in nets.split():
            out = subprocess.run(
                ["docker", "network", "inspect", net,
                 "--format",
                 "{{.Driver}} {{range .IPAM.Config}}"
                 "{{.Gateway}} {{end}}"],
                capture_output=True, text=True,
                timeout=5).stdout.split()
            if out and out[0] == "bridge":
                found.extend(out[1:])
    except (OSError, subprocess.TimeoutExpired):
        pass
    found.extend(extra)
    gateway = container_gateway()
    if gateway:
        found.append(gateway)
    valid = []
    for bind in dict.fromkeys(found):
        proc = subprocess.run(
            [sys.executable, str(PROXY), "--validate-bind", bind],
            capture_output=True, timeout=5)
        if proc.returncode == 0:
            valid.append(bind)
    return valid


def container_gateway() -> str:
    try:
        out = subprocess.run(
            ["docker", "exec", "aledger", "python3", "-c",
             'import socket; print(socket.gethostbyname('
             '"host.docker.internal"))'],
            capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    ip = out.strip().splitlines()[-1:] or [""]
    try:
        socket.inet_aton(ip[0])
        return ip[0]
    except OSError:
        return ""


def container_probe(endpoint: str) -> dict:
    """Probe /api/tags FROM INSIDE the aledger container."""
    script = (
        "import json,sys,urllib.request;"
        "op=urllib.request.build_opener("
        "urllib.request.ProxyHandler({}));"
        "d=json.load(op.open(sys.argv[1]+'/api/tags',timeout=3));"
        "print('MODELS:'+','.join(m.get('name','') "
        "for m in d.get('models',[])))")
    try:
        proc = subprocess.run(
            ["docker", "exec", "aledger", "python3", "-c",
             script, normalize_endpoint(endpoint)],
            capture_output=True, text=True, timeout=10)
        out = proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    if out.startswith("MODELS:"):
        models = [m for m in out[7:].split(",") if m]
        return {"reachable": True, "models": models}
    return {"reachable": False, "models": []}


