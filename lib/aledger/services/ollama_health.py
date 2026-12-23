"""services.ollama_health — is AI actually reachable, and
if not, exactly why + the fix (shared CLI/Web/doctor).

Verdict codes: ok, ollama-disabled, ollama-unreachable,
ollama-model-missing, ollama-error. Never a bare
"AI is not available": message names endpoint/model,
hint names the exact command. No journal data involved.
Container note: inside Docker, 127.0.0.1 is the container
itself; compose sets ALEDGER_OLLAMA_HOST=
http://host.docker.internal:<port> + extra_hosts
host-gateway. That reaches the host only if Ollama binds
more than host loopback (OLLAMA_HOST=0.0.0.0:11434) —
the loopback-only hint below is that fix.
"""
from __future__ import annotations

from urllib.parse import urlparse

from ..ai import (DEFAULT_ENDPOINT, DEFAULT_MODEL, FALLBACK_MODEL,
                  OllamaClient, OllamaError, OllamaUnreachable)

__all__ = ["ollama_health", "unreachable_hint", "LOOPBACK_FIX"]

LOOPBACK_FIX = (
    "if Ollama runs on the host bound to 127.0.0.1 only, the "
    "container cannot reach it via host.docker.internal: "
    "restart it with OLLAMA_HOST=0.0.0.0:11434 ollama serve "
    "(systemd: sudo systemctl edit ollama, add "
    "Environment=OLLAMA_HOST=0.0.0.0:11434, then "
    "sudo systemctl daemon-reload && sudo systemctl restart "
    "ollama). 0.0.0.0 also exposes Ollama to your LAN — "
    "firewall port 11434, or bind the docker bridge IP "
    "instead (ip -4 addr show docker0). Verify on host: "
    "ss -ltnp | grep 11434; curl http://127.0.0.1:11434/api/tags")


def unreachable_hint(endpoint: str) -> str:
    host = urlparse(endpoint or "").hostname or ""
    base = ("start it: `ollama serve` (or systemctl --user "
            "start ollama); check ss -ltnp | grep 11434 and "
            "curl http://127.0.0.1:11434/api/tags on the host")
    if host in ("host.docker.internal", "host.containers.internal"):
        return base + "; " + LOOPBACK_FIX
    if host in ("127.0.0.1", "localhost", "::1"):
        return base + ("; note: inside the aledger container "
                       "127.0.0.1 is the container itself — "
                       "compose/refresh.sh set "
                       "ALEDGER_OLLAMA_HOST=http://"
                       "host.docker.internal:11434")
    return base


def ollama_health(config: dict | None = None,
                  client=None) -> dict:
    """Probe /api/tags (3s). config = load_config() shape;
    client injectable for tests (list_models())."""
    if config is None:
        from ..core.config import load_config
        config = load_config()
    ollama = (config or {}).get("ollama") or {}
    endpoint = ollama.get("endpoint") or DEFAULT_ENDPOINT
    model = ollama.get("model") or DEFAULT_MODEL
    fallback = ollama.get("fallback_model") or FALLBACK_MODEL
    out = {"endpoint": endpoint, "model": model,
           "fallback_model": fallback, "enabled": True,
           "reachable": False, "models": [],
           "model_present": False, "fallback_present": False,
           "code": "ollama-unreachable", "message": "",
           "hint": ""}
    if ollama.get("enabled") is False:
        out.update(enabled=False, code="ollama-disabled",
                   message="AI is disabled in config "
                           "(ollama.enabled: false)",
                   hint="set ollama.enabled: true in "
                        "$ALEDGER_DATA/config/aledger.yaml")
        return out
    if client is None:
        client = OllamaClient(endpoint=endpoint, model=model,
                              timeout=3)
    try:
        models = [m for m in client.list_models() if m]
    except OllamaUnreachable:
        out.update(message=f"Ollama is not reachable at {endpoint}",
                   hint=unreachable_hint(endpoint))
        return out
    except OllamaError as exc:
        out.update(code="ollama-error",
                   message=f"Ollama at {endpoint} errored: {exc}",
                   hint="check `ollama serve` output; "
                        "bin/aledger doctor")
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
