"""services.ai_endpoints — multiple Ollama endpoint configs.

One shared back-end for Settings -> AI, CLI/TUI/Web AI calls,
doctor/status, and failover. Config lives only under
$ALEDGER_DATA/config/aledger.yaml:

  ollama:
    enabled: true
    endpoint/model/timeout: legacy mirror of the primary
    fallback_model: qwen2.5:3b (same-endpoint hint, unchanged)
    endpoints: [{id, name, endpoint, model, enabled,
                 fallback, timeout}, ...]  # list order = priority

Priority semantics (David Dec 30): first enabled entry is the
primary; a later entry is tried automatically ONLY when its
`fallback` checkbox is designated (and it is enabled). Nothing
else is ever silently substituted. Failover triggers are
unreachable/timeout and model-missing; other Ollama errors do
not fail over. A FailoverClient is one operation: once a
fallback answers, later calls in that operation start there
(no per-entry thrash back to a dead primary).
Presets: the current local default, plus Steve's Z2 over
Tailscale (fallback NOT pre-designated — descriptions leaving
the machine stays the user's explicit choice).
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlparse

from ..ai import (DEFAULT_ENDPOINT, DEFAULT_MODEL, FALLBACK_MODEL,
                  OllamaClient, OllamaError, OllamaUnreachable)
from .ai_failover import FailoverClient
from .ai_probe import clear_probe_cache, probe_endpoint

__all__ = ["STEVE_ENDPOINT", "EndpointError", "FailoverClient",
           "endpoint_configs", "validate_endpoints",
           "save_endpoints", "probe_endpoint", "clear_probe_cache",
           "client_from_config", "public_endpoints",
           "candidate_endpoints"]

STEVE_ENDPOINT = "http://100.79.108.89:11435"
_LOCAL_ID = "local-default"
_STEVE_ID = "steve-z2-tailscale"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FIELDS = {"id", "name", "endpoint", "model", "enabled",
           "fallback", "timeout"}


class EndpointError(ValueError):
    """Coded validation failure (bad-input at the web layer)."""
    code = "bad-input"


def _slug(name: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:64] or fallback


def _clean_url(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EndpointError("endpoint URL is required")
    url = value.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") \
            or not parsed.hostname:
        raise EndpointError(
            "endpoint must be an http:// or https:// URL")
    if parsed.username or parsed.password:
        raise EndpointError(
            "endpoint URL must not contain credentials")
    if parsed.query or parsed.fragment:
        raise EndpointError(
            "endpoint URL must not contain a query or fragment")
    try:
        _ = parsed.port
    except ValueError:
        raise EndpointError("endpoint URL port is invalid") from None
    return url


def validate_endpoints(raw, *, require_model=True) -> list[dict]:
    """Normalise + validate an endpoint list (priority order).

    First entry's fallback flag is forced off (it is the
    primary); later entries keep theirs. Enabled primary /
    designated fallbacks need a model when require_model."""
    if not isinstance(raw, list) or not raw:
        raise EndpointError("at least one AI endpoint is required")
    if len(raw) > 20:
        raise EndpointError("at most 20 AI endpoints")
    out, seen = [], set()
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict) \
                or set(entry) - _FIELDS:
            raise EndpointError(f"endpoint {i + 1} is malformed")
        name = str(entry.get("name") or "").strip()
        if not name or len(name) > 80:
            raise EndpointError(
                f"endpoint {i + 1} needs a name (max 80 chars)")
        eid = str(entry.get("id") or _slug(name, f"endpoint-{i+1}"))
        if not _ID_RE.match(eid):
            raise EndpointError(f"endpoint id {eid!r} is invalid")
        if eid in seen:
            raise EndpointError(f"duplicate endpoint id {eid!r}")
        seen.add(eid)
        model = str(entry.get("model") or "").strip()
        if len(model) > 120 or any(c.isspace() for c in model):
            raise EndpointError(f"model for {name} is invalid")
        timeout = entry.get("timeout", 120)
        if isinstance(timeout, bool) \
                or not isinstance(timeout, (int, float)) \
                or not 1 <= timeout <= 600:
            raise EndpointError(
                f"timeout for {name} must be 1-600 seconds")
        enabled = entry.get("enabled", True)
        fallback = entry.get("fallback", False)
        if not isinstance(enabled, bool) \
                or not isinstance(fallback, bool):
            raise EndpointError(
                f"enabled/fallback for {name} must be boolean")
        out.append({
            "id": eid, "name": name,
            "endpoint": _clean_url(entry.get("endpoint")),
            "model": model, "enabled": enabled,
            "fallback": bool(fallback and i > 0),
            "timeout": int(timeout)})
    if not any(e["enabled"] for e in out):
        raise EndpointError("enable at least one AI endpoint")
    if require_model:
        primary_seen = False
        for entry in out:
            if not entry["enabled"]:
                continue
            is_primary = not primary_seen
            primary_seen = True
            if (is_primary or entry["fallback"]) \
                    and not entry["model"]:
                raise EndpointError(
                    f"choose a model for {entry['name']} "
                    "(Browse models, or type one)")
    return out


def _presets(ollama: dict) -> list[dict]:
    timeout = ollama.get("timeout") or 120
    return [
        {"id": _LOCAL_ID, "name": "Local Ollama (default)",
         "endpoint": ollama.get("endpoint") or DEFAULT_ENDPOINT,
         "model": ollama.get("model") or DEFAULT_MODEL,
         "enabled": True, "fallback": False,
         "timeout": int(timeout)},
        {"id": _STEVE_ID, "name": "Steve Z2 (Tailscale)",
         "endpoint": STEVE_ENDPOINT, "model": "",
         "enabled": True, "fallback": False,
         "timeout": int(timeout)}]


def endpoint_configs(config: dict | None = None) -> list[dict]:
    """Effective endpoint list. Legacy single-endpoint config
    migrates in memory to [local preset, Steve preset]; an
    explicit endpoints list wins. ALEDGER_OLLAMA_HOST/MODEL env
    overrides (Docker bridge proxy) apply to the local preset
    wherever it sits in priority order."""
    if config is None:
        from ..core.config import load_config
        config = load_config()
    ollama = (config or {}).get("ollama") or {}
    raw = ollama.get("endpoints")
    if isinstance(raw, list) and raw:
        try:
            entries = validate_endpoints(raw, require_model=False)
        except EndpointError:
            entries = _presets(ollama)
    else:
        entries = _presets(ollama)
    # Env overrides deployment truth for a loaded config
    # (load_config marks data_root); an explicit config dict
    # is taken as-is.
    loaded = config is None or "data_root" in (config or {})
    env_host = os.environ.get("ALEDGER_OLLAMA_HOST", "").strip() \
        if loaded else ""
    env_model = os.environ.get("ALEDGER_OLLAMA_MODEL", "").strip() \
        if loaded else ""
    for entry in entries:
        if entry["id"] == _LOCAL_ID:
            if env_host:
                entry["endpoint"] = env_host.rstrip("/")
                entry["env_endpoint"] = True
            if env_model:
                entry["model"] = env_model
                entry["env_model"] = True
    return entries


def candidate_endpoints(config: dict | None = None) -> list[dict]:
    """[primary, designated fallbacks...] in priority order."""
    entries = endpoint_configs(config)
    enabled = [e for e in entries if e["enabled"]]
    if not enabled:
        return []
    return [enabled[0]] + [e for e in enabled[1:]
                            if e["fallback"]]


def public_endpoints(config: dict | None = None) -> dict:
    """Settings payload: priority list + roles + presets."""
    if config is None:
        from ..core.config import load_config
        config = load_config()
    ollama = (config or {}).get("ollama") or {}
    entries = endpoint_configs(config)
    primary_id = next((e["id"] for e in entries
                       if e["enabled"]), None)
    for entry in entries:
        entry["role"] = ("primary" if entry["id"] == primary_id
                         else "fallback" if entry["enabled"]
                         and entry["fallback"] else "standby")
    return {"enabled": ollama.get("enabled") is not False,
            "fallback_model": ollama.get("fallback_model")
            or FALLBACK_MODEL,
            "endpoints": entries,
            "presets": [
                {"id": _LOCAL_ID, "name": "Local Ollama (default)",
                 "endpoint": DEFAULT_ENDPOINT,
                 "model": DEFAULT_MODEL},
                {"id": _STEVE_ID,
                 "name": "Steve Z2 (Tailscale)",
                 "endpoint": STEVE_ENDPOINT, "model": ""}]}


def save_endpoints(raw, *, enabled=True, root=None) -> list[dict]:
    """Persist to $ALEDGER_DATA/config/aledger.yaml only.
    Other config keys preserved; legacy endpoint/model/timeout
    mirror the primary. Env-overridden local values are never
    baked into the file."""
    from ..core import yamlmini
    from ..core.config import save_config
    from ..core.paths import config_file
    entries = validate_endpoints(raw)
    path = config_file(root)
    cfg: dict = {}
    if path.is_file():
        try:
            loaded = yamlmini.load(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg = loaded
        except Exception:  # noqa: BLE001 — rewrite AI section only
            cfg = {}
    ollama = dict(cfg.get("ollama") or {})
    stored = []
    old_local = next((e for e in ollama.get("endpoints") or []
                      if isinstance(e, dict)
                      and e.get("id") == _LOCAL_ID), {})
    for entry in entries:
        item = {k: entry[k] for k in
                ("id", "name", "endpoint", "model", "enabled",
                 "fallback", "timeout")}
        if entry["id"] == _LOCAL_ID:
            if os.environ.get("ALEDGER_OLLAMA_HOST"):
                item["endpoint"] = old_local.get("endpoint") \
                    or DEFAULT_ENDPOINT
            if os.environ.get("ALEDGER_OLLAMA_MODEL"):
                item["model"] = old_local.get("model") \
                    or DEFAULT_MODEL
        stored.append(item)
    primary = next(e for e in stored if e["enabled"])
    ollama.update({
        "enabled": bool(enabled),
        "endpoint": primary["endpoint"],
        "model": primary["model"],
        "timeout": primary["timeout"],
        "fallback_model": ollama.get("fallback_model")
        or FALLBACK_MODEL,
        "endpoints": stored})
    cfg["ollama"] = ollama
    save_config(cfg, root)
    clear_probe_cache()
    return entries


def client_from_config(config=None, *, timeout=None,
                       cancelled=None, on_event=None):
    """FailoverClient from config; SuggestError-free (callers
    map disabled). timeout narrows every candidate."""
    if config is None:
        from ..core.config import load_config
        config = load_config()
    ollama = (config or {}).get("ollama") or {}
    if ollama.get("enabled") is False:
        raise OllamaError("AI is disabled in config "
                          "(ollama.enabled: false)")
    candidates = candidate_endpoints(config)
    if timeout is not None:
        candidates = [{**e, "timeout": min(
            int(e.get("timeout") or 120), int(timeout))}
            for e in candidates]
    return FailoverClient(candidates, cancelled=cancelled,
                          on_event=on_event)
