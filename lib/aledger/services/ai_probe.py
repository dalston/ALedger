"""services.ai_probe — cached /api/tags endpoint probe.

Reachable/models/model-present verdict for Settings -> AI
Test + Browse. 30s cache per endpoint+model; refresh bypasses.
A gpt-oss model is suggested only when the endpoint lists one
and no model is chosen yet — never silently selected.
"""
from __future__ import annotations

import threading
import time

from ..ai import (DEFAULT_MODEL, OllamaClient, OllamaError,
                  OllamaUnreachable)

__all__ = ["probe_endpoint", "clear_probe_cache"]

_CACHE: dict[tuple, tuple[float, dict]] = {}
_LOCK = threading.Lock()
_TTL = 30.0


def probe_endpoint(entry: dict, *, refresh=False,
                   client=None) -> dict:
    """Cached /api/tags probe: reachable, models, model
    present, suggested model (gpt-oss only when listed)."""
    from .ai_endpoints import _clean_url
    from .ai_routes import apply_routes, needs_bridge_proxy
    endpoint = _clean_url(entry.get("endpoint"))
    model = str(entry.get("model") or "").strip()
    routed = apply_routes([{"endpoint": endpoint}])[0]
    route_endpoint = routed.get("route_endpoint") or endpoint
    via_proxy = bool(routed.get("via_bridge_proxy"))
    key = (endpoint, route_endpoint, model)
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
    if hit and not refresh and now - hit[0] < _TTL:
        return {**hit[1], "cached": True}
    probe = client or OllamaClient(
        endpoint=route_endpoint,
        model=model or DEFAULT_MODEL, timeout=5,
        **({"tls_hostname": routed["tls_hostname"]}
           if routed.get("tls_hostname") else {}))
    out = {"endpoint": endpoint,
           "route_endpoint": route_endpoint,
           "via_bridge_proxy": via_proxy, "model": model,
           "reachable": False, "models": [],
           "model_present": False, "suggested_model": "",
           "code": "ollama-unreachable", "message": "",
           "hint": "", "cached": False}
    try:
        models = [m for m in probe.list_models() if m]
    except OllamaUnreachable:
        import os
        from .ollama_health import unreachable_hint
        if via_proxy:
            out.update(
                code="ollama-unreachable",
                message=f"Not reachable at {endpoint} "
                        f"(via bridge proxy {route_endpoint})",
                hint="endpoint may be down, or the proxy is "
                     "stale: run `bin/refresh.sh -d` on the "
                     "host, or `bin/refresh.sh --diagnose`")
        elif os.environ.get("ALEDGER_IN_DOCKER") == "1" \
                and needs_bridge_proxy(endpoint):
            # Workstation may reach it; the container cannot
            # dial tailnet/LAN/loopback as itself.
            out.update(
                code="container-route",
                message=f"Container cannot dial {endpoint} "
                        "directly (tailnet/LAN/loopback "
                        "route), even if the workstation can",
                hint="run `bin/refresh.sh -d` on the host: "
                     "it starts a bridge-only proxy for "
                     "this endpoint and routes the "
                     "container through it")
        else:
            out.update(message=f"Not reachable at {endpoint}",
                       hint=unreachable_hint(endpoint))
    except OllamaError as exc:
        out.update(code="ollama-error",
                   message=f"Ollama at {endpoint} errored: {exc}",
                   hint="check the endpoint and retry")
    else:
        out.update(reachable=True, models=models,
                   model_present=bool(model) and model in models)
        gpt = [m for m in models
               if m.lower().startswith("gpt-oss")]
        out["suggested_model"] = (
            sorted(gpt, key=lambda m: ("120b" in m.lower(), m))[0]
            if gpt and not model else "")
        if model and out["model_present"]:
            out.update(code="ok",
                       message=f"Reachable"
                               f"{' via bridge proxy' if via_proxy else ''}"
                               f"; model {model} present")
        elif model:
            out.update(
                code="ollama-model-missing",
                message=f"Reachable, but model {model} is not "
                        "listed",
                hint=f"ollama pull {model}, or Browse models "
                     "and choose a listed one")
        else:
            out.update(code="ok",
                       message=f"Reachable; {len(models)} "
                               "model(s) listed — choose one")
    with _LOCK:
        _CACHE[key] = (now, dict(out))
    return out


def clear_probe_cache() -> None:
    with _LOCK:
        _CACHE.clear()


