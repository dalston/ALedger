"""config — load aledger.yaml. Defaults win when no file exists.

Purpose: resolve global + per-organization config, with env overrides.
Inputs: $ALEDGER_DATA/config/aledger.yaml (YAML, optional),
  env ALEDGER_* (see ENV_OVERRIDES).
Outputs: dict with keys: data_root, web {host, port, token},
  ollama {endpoint, model, fallback_model, enabled, timeout},
  currency {default, rates_source}, organizations {default}.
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

__all__ = ["DEFAULTS", "load_config", "save_config", "web_token",
           "web_token_source", "default_organization"]


def default_organization(root: Path | None = None) -> str:
    """The configured default organization id."""
    return str(load_config(root)["organizations"]["default"])


def _normalize_legacy(cfg: dict[str, Any]) -> dict[str, Any]:
    """Fold a legacy `households: {default: ...}` config section into
    `organizations`. The organizations value wins when both are set;
    the legacy key is dropped so call sites see one spelling only."""
    legacy = cfg.pop("households", None)
    if isinstance(legacy, dict) and legacy.get("default"):
        orgs = cfg.setdefault("organizations", {})
        if orgs.get("default") in (None, DEFAULTS["organizations"]["default"]):
            orgs["default"] = str(legacy["default"])
    return cfg


def save_config(cfg: dict[str, Any], root: Path | None = None) -> Path:
    """Write the config mapping back to $ALEDGER_DATA/config/aledger.yaml
    (mode 0600, atomic). Only the keys in `cfg` are written; callers
    should start from load_config() so defaults are preserved. The
    legacy `households` key is never written back."""
    from .atomic import atomic_write

    cfg = _normalize_legacy(dict(cfg))
    cfg.pop("data_root", None)
    cfg.pop("errors", None)
    path = config_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if _HAS_YAML:
        text = yaml.safe_dump(cfg, sort_keys=False)  # type: ignore[union-attr]
    else:  # pragma: no cover — pyyaml is a declared dependency
        lines = []
        for key, val in cfg.items():
            if isinstance(val, dict):
                lines.append(f"{key}:")
                for k2, v2 in val.items():
                    lines.append(f"  {k2}: {v2}")
            else:
                lines.append(f"{key}: {val}")
        text = "\n".join(lines) + "\n"
    atomic_write(path, text)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path

DEFAULTS: dict[str, Any] = {
    "web": {"host": "127.0.0.1", "port": 8080, "token_required": True},
    "ollama": {"endpoint": "http://127.0.0.1:11434",
               "model": "qwen3:8b", "fallback_model": "qwen2.5:3b",
               "enabled": True, "timeout": 120},
    "currency": {"default": "USD", "rates_source": "static"},
    "organizations": {"default": "organization-1"},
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
    # Deep-copy the base: a shallow copy would share the nested
    # dicts with DEFAULTS, so later writes (e.g. folding a legacy
    # `households.default` into `organizations`) would mutate the
    # module-level defaults for the rest of the process.
    import copy
    out = copy.deepcopy(base)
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
    path = config_file(root)
    if path.is_file():
        try:
            raw = path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw) if _HAS_YAML else {}
            if isinstance(data, dict):
                cfg = _deep_merge(cfg, data)
                cfg = _normalize_legacy(cfg)
        except Exception as exc:  # noqa: BLE001 — config must not crash boot
            errors.append(f"{path}: {redact(str(exc))}")
    # Inside Docker the web server must bind 0.0.0.0 (Docker forwards
    # to the container's eth0, not its loopback); an explicit
    # ALEDGER_WEB_HOST / config-file host still wins (applied below).
    if (os.environ.get("ALEDGER_IN_DOCKER") == "1"
            and cfg.get("web", {}).get("host") in (None, "127.0.0.1")):
        cfg.setdefault("web", {})["host"] = "0.0.0.0"
    for env, (section, key) in ENV_OVERRIDES.items():
        if env in os.environ:
            val: Any = os.environ[env]
            if key == "port":
                try:
                    val = int(val)
                except ValueError:
                    errors.append(f"{env}: not an int")
                    continue
            cfg.setdefault(section, {})[key] = val
    cfg["data_root"] = str(root or data_root())
    cfg["errors"] = errors
    return cfg


_EPHEMERAL_TOKEN: str | None = None


def web_token_source(root: Path | None = None) -> str:
    """Where the web token comes from — env / file / ephemeral / none.
    Never the token value."""
    if os.environ.get("ALEDGER_WEB_TOKEN", "").strip():
        return "env"
    if _EPHEMERAL_TOKEN is not None:
        return "ephemeral"
    base = root or data_root()
    return "file" if (base / "config" / ".web-token").is_file() else "none"


def web_token(root: Path | None = None) -> str:
    """Return the web token: env ALEDGER_WEB_TOKEN, else the persisted
    per-install token in $ALEDGER_DATA/config/.web-token (created once,
    mode 0o600). Never a hardcoded default.

    Last resort: if $ALEDGER_DATA is not writable (e.g. a host volume
    owned by another uid — the container entrypoint normally fixes
    this), do NOT crash the boot with PermissionError. Use an
    ephemeral in-memory token for this process only, warn loudly,
    and print the fix. The token is printed once so the operator can
    still use `aledger remote` in this run; it is lost on restart.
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
            print(f"WARNING: cannot write {token_file}: "
                  f"{redact(str(exc))}", file=sys.stderr)
            print("WARNING: using an ephemeral web token for this "
                  "run only. Fix ownership with:", file=sys.stderr)
            print(f"  sudo chown -R $(id -u):$(id -g) {base}",
                  file=sys.stderr)
            print("  or set ALEDGER_WEB_TOKEN, or (Docker) rebuild "
                  "with the fixed entrypoint.", file=sys.stderr)
            # The token value is printed only to a live operator
            # (interactive TTY or --verbose); never into a log file.
            # In systemd/Docker/CI output it is useless (lost on
            # restart) and would be a credential leak.
            if sys.stderr.isatty() or is_verbose():
                print(f"WARNING: ephemeral web token: {token}",
                      file=sys.stderr)
            else:
                print("WARNING: ephemeral token value withheld "
                      "(non-interactive run; re-run on a TTY or with "
                      "--verbose to see it).", file=sys.stderr)
        return _EPHEMERAL_TOKEN
