"""services.ollama_health — is AI actually reachable, and
if not, exactly why + the fix (shared CLI/Web/doctor).

Verdict codes: ok, ollama-disabled, ollama-unreachable,
ollama-model-missing, ollama-error. Never a bare
"AI is not available": message names endpoint/model,
hint names the exact command. No journal data involved.
Container note: inside Docker, 127.0.0.1 is the container
itself; compose sets ALEDGER_OLLAMA_HOST=
http://host.docker.internal:<port> + extra_hosts
host-gateway. Host Ollama usually binds loopback only, so
bin/refresh.sh auto-starts a bridge-only proxy
(bin/aledger-ollama-proxy, bridge-gateway IP:11435 ->
127.0.0.1:11434, never 0.0.0.0/LAN) and points the
container at :11435. `hint` is the one-line fix shown in
the web status bar; `detail` is the full diagnosis for
doctor/diagnose — never dump detail into the web UI.
"""
from __future__ import annotations

from urllib.parse import urlparse

from ..ai import (DEFAULT_ENDPOINT, DEFAULT_MODEL, FALLBACK_MODEL,
                  OllamaClient, OllamaError, OllamaUnreachable)

__all__ = ["ollama_health", "unreachable_hint",
           "unreachable_detail", "LOOPBACK_FIX"]

# Full diagnosis (doctor / refresh --diagnose only). The web
# status bar gets unreachable_hint() — one line, one command.
LOOPBACK_FIX = (
    "host Ollama bound to 127.0.0.1 only is unreachable from "
    "the container via host.docker.internal directly; "
    "bin/refresh.sh -d fixes this automatically with a "
    "bridge-only proxy (docker bridge gateway IP:11435 -> "
    "127.0.0.1:11434, never 0.0.0.0/LAN; state in "
    "~/.cache/aledger/ollama-proxy.*). If the proxy cannot "
    "start, fall back to bin/refresh.sh -d "
    "--ollama-host-network (container shares host network, "
    "web stays on 127.0.0.1:8080). Last resort only: "
    "OLLAMA_HOST=0.0.0.0:11434 ollama serve (systemd: sudo "
    "systemctl edit ollama, add "
    "Environment=OLLAMA_HOST=0.0.0.0:11434, then sudo "
    "systemctl daemon-reload && sudo systemctl restart "
    "ollama) — 0.0.0.0 exposes Ollama to your LAN, so "
    "firewall port 11434. Verify on host: "
    "ss -ltnp | grep 11434; curl http://127.0.0.1:11434/api/tags; "
    "bin/refresh.sh --diagnose")


def unreachable_hint(endpoint: str) -> str:
    """One-line fix for the web status bar / AI errors."""
    host = urlparse(endpoint or "").hostname or ""
    if host in ("host.docker.internal", "host.containers.internal"):
        return ("run `bin/refresh.sh -d` on the host (auto "
                "bridge proxy for loopback Ollama), or "
                "`bin/refresh.sh --diagnose` for detail")
    if host in ("127.0.0.1", "localhost", "::1"):
        return ("start Ollama (`ollama serve`); in Docker, "
                "run `bin/refresh.sh -d` on the host instead")
    # Tailnet/LAN/public endpoint: workstation may reach it
    # while the container cannot (bridge NAT source is not
    # on the tailnet). Refresh proxies it; diagnose proves.
    return ("run `bin/refresh.sh -d` on the host (bridge-"
            "proxy route for tailnet/LAN endpoints), or "
            "`bin/refresh.sh --diagnose` for detail")


def unreachable_detail(endpoint: str) -> str:
    """Full diagnosis for doctor/diagnose, not the web UI."""
    host = urlparse(endpoint or "").hostname or ""
    base = ("start it: `ollama serve` (or systemctl --user "
            "start ollama); check ss -ltnp | grep 11434 and "
            "curl http://127.0.0.1:11434/api/tags on the host")
    if host in ("host.docker.internal", "host.containers.internal"):
        return base + "; " + LOOPBACK_FIX
    if host in ("127.0.0.1", "localhost", "::1"):
        return base + ("; note: inside the aledger container "
                       "127.0.0.1 is the container itself — "
                       "bin/refresh.sh sets ALEDGER_OLLAMA_HOST="
                       "http://host.docker.internal:11435 "
                       "(bridge proxy) or :11434 (direct)")
    return base


def ollama_health(config: dict | None = None,
                  client=None) -> dict:
    """Probe /api/tags (3s). config = load_config() shape;
    client injectable for tests (list_models())."""
    if config is None:
        from ..core.config import load_config
        config = load_config()
    ollama = (config or {}).get("ollama") or {}
    from .ai_endpoints import candidate_endpoints, public_endpoints
    candidates = candidate_endpoints(config)
    primary = candidates[0] if candidates else {}
    endpoint = primary.get("endpoint") or \
        ollama.get("endpoint") or DEFAULT_ENDPOINT
    model = primary.get("model") or \
        ollama.get("model") or DEFAULT_MODEL
    fallback = ollama.get("fallback_model") or FALLBACK_MODEL
    out = {"endpoint": endpoint, "model": model,
           "fallback_model": fallback, "enabled": True,
           "reachable": False, "models": [],
           "model_present": False, "fallback_present": False,
           "code": "ollama-unreachable", "message": "",
           "hint": "", "detail": "",
           "primary": primary.get("name", ""),
           "via_bridge_proxy": bool(
               primary.get("via_bridge_proxy")),
           "route_endpoint": primary.get("route_endpoint")
           or endpoint,
           "endpoints": public_endpoints(config)["endpoints"]}
    if ollama.get("enabled") is False:
        out.update(enabled=False, code="ollama-disabled",
                   message="AI is disabled in config "
                           "(ollama.enabled: false)",
                   hint="set ollama.enabled: true in "
                        "$ALEDGER_DATA/config/aledger.yaml")
        return out
    if client is None:
        client = OllamaClient(
            endpoint=primary.get("route_endpoint") or endpoint,
            model=model, timeout=3,
            **({"tls_hostname": primary["tls_hostname"]}
               if primary.get("tls_hostname") else {}))
    try:
        models = [m for m in client.list_models() if m]
    except OllamaUnreachable:
        out.update(message=f"Ollama is not reachable at {endpoint}",
                   hint=unreachable_hint(endpoint),
                   detail=unreachable_detail(endpoint))
        return out
    except OllamaError as exc:
        out.update(code="ollama-error",
                   message=f"Ollama at {endpoint} errored: {exc}",
                   hint="check `ollama serve` output; "
                        "bin/aledger doctor",
                   detail=unreachable_detail(endpoint))
        return out
    out["reachable"] = True
    out["models"] = models
    out["model_present"] = model in models
    out["fallback_present"] = fallback in models
    if out["model_present"]:
        out.update(code="ok",
                   message=f"Ollama reachable at {endpoint}; "
                           f"model {model} present",
                   hint="")
    elif out["fallback_present"]:
        out.update(code="ollama-model-missing",
                   message=f"Ollama reachable at {endpoint} but "
                           f"model {model} is not pulled "
                           f"(fallback {fallback} IS present)",
                   hint=f"ollama pull {model}  (or set "
                        f"ollama.model: {fallback} in "
                        f"$ALEDGER_DATA/config/aledger.yaml)")
    else:
        out.update(code="ollama-model-missing",
                   message=f"Ollama reachable at {endpoint} but "
                           f"model {model} is not pulled",
                   hint=f"ollama pull {model}  (smaller "
                        f"fallback: ollama pull {fallback})")
    return out
