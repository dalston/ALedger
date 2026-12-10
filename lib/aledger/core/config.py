"""config — load aledger.yaml. Defaults win when no file exists.

Purpose: resolve global + per-household config, with env overrides.
Inputs: $ALEDGER_DATA/config/aledger.yaml (YAML, optional),
  env ALEDGER_* (see ENV_OVERRIDES).
  ALEDGER_IN_DOCKER=1 (set by docker/entrypoint.sh) defaults the web
  host to 0.0.0.0 — Docker port-mapping forwards to the container's
  eth0, not its loopback, so a 127.0.0.1 bind inside the container
  resets proxied connections. A config-file web.host or an explicit
  ALEDGER_WEB_HOST still wins over the container default.
Outputs: dict with keys: data_root, web {host, port, token},
  ollama {endpoint, model, fallback_model, enabled, timeout},
  currency {default, rates_source}, households {default}.
Invariants:
  - Missing config file is NOT an error; defaults apply.
  - Secrets (web token, API keys) come from env or file, never defaults
    that grant access: web token defaults to a random per-install token
    stored in $ALEDGER_DATA/config/.web-token (created once).
  - yaml.safe_load only; never yaml.load.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Any

try:
    import yaml
    _HAS_YAML = True
except ImportError:  # pragma: no cover
    _HAS_YAML = False

from .errors import is_verbose
from .logging import redact
from .paths import config_file, data_root

__all__ = ["DEFAULTS", "load_config", "web_token", "web_token_source"]

DEFAULTS: dict[str, Any] = {
    "web": {"host": "127.0.0.1", "port": 8080, "token_required": True},
    "ollama": {"endpoint": "http://127.0.0.1:11434",
               "model": "qwen3:8b", "fallback_model": "qwen2.5:3b",
               "enabled": True, "timeout": 120},
    "currency": {"default": "USD", "rates_source": "static"},
    "households": {"default": "household-1"},
}

ENV_OVERRIDES = {
    "ALEDGER_WEB_HOST": ("web", "host"),
    "ALEDGER_WEB_PORT": ("web", "port"),
    "ALEDGER_WEB_TOKEN": ("web", "token"),
    "ALEDGER_OLLAMA_HOST": ("ollama", "endpoint"),
    "ALEDGER_OLLAMA_MODEL": ("ollama", "model"),
    "ALEDGER_CURRENCY": ("currency", "default"),
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, val in over.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = val
    return out


def load_config(root: Path | None = None) -> dict[str, Any]:
    """Load config file + env overrides over DEFAULTS. Never raises
    on a missing/unreadable file — logs via return value 'errors'."""
    cfg: dict[str, Any] = _deep_merge(DEFAULTS, {})
    errors: list[str] = []
    # Container default (before the config file, so the file still
    # wins): bind all interfaces when running inside Docker.
    if os.environ.get("ALEDGER_IN_DOCKER", "").strip().lower() \
            in ("1", "true", "yes"):
        cfg["web"]["host"] = "0.0.0.0"
    path = config_file(root)
    if path.is_file():
        try:
            raw = path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw) if _HAS_YAML else {}
            if isinstance(data, dict):
                cfg = _deep_merge(cfg, data)
        except Exception as exc:  # noqa: BLE001 — config must not crash boot
            errors.append(redact(f"{path}: {exc}"))
    for env, (section, key) in ENV_OVERRIDES.items():
        if env in os.environ:
            val: Any = os.environ[env]
            if key == "port":
                try:
                    val = int(val)
                except ValueError:
                    errors.append(redact(f"{env}: not an int"))
                    continue
            cfg.setdefault(section, {})[key] = val
    cfg["data_root"] = str(root or data_root())
    cfg["errors"] = errors
    return cfg


_EPHEMERAL_TOKEN: str | None = None


def web_token_source(root: Path | None = None) -> str:
    """Where the web token comes from, WITHOUT the value.

    Returns "env" (ALEDGER_WEB_TOKEN), "file"
    ($ALEDGER_DATA/config/.web-token), "ephemeral" (a fallback token
    was already minted in this process because the file could not
    be written — see web_token), or "none" (no token minted yet; the
    first web_token() call will persist one). Verbose output uses
    this; the token value itself is never printed or logged.
    """
    if os.environ.get("ALEDGER_WEB_TOKEN", "").strip():
        return "env"
    base = root or data_root()
    token_file = base / "config" / ".web-token"
    try:
        if token_file.is_file():
            return "file"
    except OSError:
        pass
    if _EPHEMERAL_TOKEN is not None:
        return "ephemeral"
    return "none"


def web_token(root: Path | None = None) -> str:
    """Return the web token: env ALEDGER_WEB_TOKEN, else the persisted
    per-install token in $ALEDGER_DATA/config/.web-token (created once,
    mode 0o600). Never a hardcoded default.

    Last resort: if $ALEDGER_DATA is not writable (e.g. a host volume
    owned by another uid — the container entrypoint normally fixes
    this), do NOT crash the boot with PermissionError. Use an
    ephemeral in-memory token for this process only, warn loudly,
    and print the fix.

    Ephemeral-token print policy (the ONE exception to "never print
    a token", decided in the error-handling slice): the token VALUE
    is printed to stderr only when it was just generated AND the
    operator can actually use it in this session — i.e. stderr is
    an interactive TTY, or verbose mode is on. In non-interactive
    runs (systemd, Docker logs, CI) the value is withheld: it would
    land in a log file, and it is useless there anyway (lost on
    restart). The warning + fix hint print in all cases, without
    the value. The value is never written to a file or a log.
    """
    global _EPHEMERAL_TOKEN
    env = os.environ.get("ALEDGER_WEB_TOKEN", "").strip()
    if env:
        return env
    base = root or data_root()
    token_file = base / "config" / ".web-token"
    try:
        if token_file.is_file():
            return token_file.read_text(encoding="utf-8").strip()
    except OSError:
        pass  # unreadable token file: fall through to (re)create it
    token = secrets.token_urlsafe(32)
    try:
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(token, encoding="utf-8")
        os.chmod(token_file, 0o600)
        return token
    except OSError as exc:
        if _EPHEMERAL_TOKEN is None:
            _EPHEMERAL_TOKEN = token
            import sys
            print(f"WARNING: cannot write {token_file}: {exc}",
                  file=sys.stderr)
            print("WARNING: using an ephemeral web token for this "
                  "run only. Fix ownership with:", file=sys.stderr)
            print(f"  sudo chown -R $(id -u):$(id -g) {base}",
                  file=sys.stderr)
            print("  or set ALEDGER_WEB_TOKEN, or (Docker) rebuild "
                  "with the fixed entrypoint.", file=sys.stderr)
            if sys.stderr.isatty() or is_verbose():
                print(f"WARNING: ephemeral web token: {token}",
                      file=sys.stderr)
            else:
                print("WARNING: ephemeral token value withheld "
                      "(non-interactive run; re-run on a TTY or with "
                      "--verbose to display it).", file=sys.stderr)
        return _EPHEMERAL_TOKEN
