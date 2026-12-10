#!/usr/bin/env python3
"""hl_config — configuration loading for hledger UI tools.

Manages AI endpoint settings, MCP server definitions, and UI preferences.
Configuration is loaded from ``etc/ai.yaml`` (preferred) or legacy INI
``categories-ui.conf``.

Usage as library:
    from hl.hl_config import load_ai_config, find_config_path

Usage from CLI:
    python -m hl.hl_config --help
    python -m hl.hl_config --show
    python -m hl.hl_config --init
"""

from __future__ import annotations

import argparse
import configparser
import logging
import os
import sys
import tempfile
import textwrap
from typing import Any

try:
    import yaml
    _HAS_YAML = True
except ImportError:          # pragma: no cover
    _HAS_YAML = False

__all__ = [
    "AI_DEFAULT_ENDPOINT",
    "AI_DEFAULT_MODEL",
    "AI_DEFAULT_STATUS_DURATION",
    "ENTRY_DEFAULTS",
    "EDITABLE_KEYS",
    "find_config_path",
    "find_entry_config_path",
    "load_ai_config",
    "load_config",
    "load_entry_config",
    "persist_config",
    "sanitize_config",
    "write_default_config",
]

# ── Entry (quick data entry) defaults ─────────────────────────────────────

ENTRY_DEFAULTS: dict[str, Any] = {
    # NOTE (Step 7.1, docs/buildme/20-improvements.md): the empty default
    # below is intentional.  ``load_entry_config`` resolves it via
    # ``hl.hl_accounts.primary_account()`` at call time so the institutions
    # registry is the single source of truth.  An explicit value in
    # ``etc/entry.yaml`` still takes precedence.
    "default_asset_account": "",
    "description_history_limit": 200,
    "recency_window_days": 90,
    "recency_weight": 2.0,
    "min_confidence_warn": 0.5,
    "min_confidence_block": 0.0,
    "batch_mode_default": False,
    "undo_ring_size": 50,
    "date_default": "today",
    "auto_create_year_files": True,
    "reconcile_manual": "prompt",
}


def find_entry_config_path() -> str:
    """Locate the entry configuration file (etc/entry.yaml)."""
    root = _find_project_root()
    return os.path.join(root, "etc", "entry.yaml")


def load_entry_config(path: str | None = None) -> dict[str, Any]:
    """Load entry configuration with defaults.

    Reads ``etc/entry.yaml`` (preferred).  Missing file or missing keys fall
    back to :data:`ENTRY_DEFAULTS`.  Unknown keys are ignored.
    """
    result = dict(ENTRY_DEFAULTS)
    config_path = path or find_entry_config_path()
    if not _HAS_YAML:
        result["config_path"] = config_path
        return _resolve_default_asset_account(result)
    if not os.path.isfile(config_path):
        result["config_path"] = config_path
        return _resolve_default_asset_account(result)
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            ydata = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError, ValueError) as exc:
        logger.warning(
            "Failed to load entry config %s: %s", config_path, exc)
        result["config_path"] = config_path
        return _resolve_default_asset_account(result)
    if isinstance(ydata, dict):
        for key in ENTRY_DEFAULTS:
            if key in ydata and ydata[key] is not None:
                # Coerce booleans / numerics to match default type.
                default = ENTRY_DEFAULTS[key]
                value = ydata[key]
                try:
                    if isinstance(default, bool):
                        result[key] = bool(value)
                    elif isinstance(default, int) and not isinstance(
                            default, bool):
                        result[key] = int(value)
                    elif isinstance(default, float):
                        result[key] = float(value)
                    else:
                        result[key] = value
                except (TypeError, ValueError):
                    pass
    result["config_path"] = config_path
    return _resolve_default_asset_account(result)


def _resolve_default_asset_account(result: dict[str, Any]) -> dict[str, Any]:
    """Fill in ``default_asset_account`` from the account registry if blank."""
    if not result.get("default_asset_account"):
        try:
            from hl.hl_accounts import load_accounts, primary_account
            accounts = load_accounts()
            primary = primary_account(accounts)
            if primary and primary.journal_account:
                result["default_asset_account"] = primary.journal_account
        except Exception:
            logger.debug(
                "Could not resolve primary account from registry",
                exc_info=True)
        if not result.get("default_asset_account"):
            result["default_asset_account"] = "assets:checking"
    return result

logger = logging.getLogger(__name__)

# ── Defaults ──────────────────────────────────────────────────────────────

AI_DEFAULT_ENDPOINT = "http://localhost:11434/v1"
AI_DEFAULT_MODEL = "qwen2.5:3b"
AI_DEFAULT_STATUS_DURATION = 3


# ── Path resolution ──────────────────────────────────────────────────────


def _find_project_root() -> str:
    """Locate the project root by looking for main.journal."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    if os.path.isfile(os.path.join(candidate, "main.journal")):
        return candidate
    return os.getcwd()


def find_config_path() -> str:
    """Locate the configuration file.

    Search order:
        1. ``{project_root}/etc/ai.yaml``
        2. ``$HLEDGER_CONF`` directory or file neighbour
        3. ``$XDG_CONFIG_HOME/hledger/categories-ui.conf``
        4. ``~/.hledger/categories-ui.conf``

    Returns the first existing path, or the project etc/ai.yaml if
    none exist.
    """
    root = _find_project_root()
    yaml_path = os.path.join(root, "etc", "ai.yaml")
    if os.path.isfile(yaml_path):
        return yaml_path

    env_conf = os.environ.get("HLEDGER_CONF")
    if env_conf:
        if os.path.isfile(env_conf):
            config_dir = os.path.dirname(env_conf)
        elif os.path.isdir(env_conf):
            config_dir = env_conf
        else:
            config_dir = os.path.dirname(env_conf)
        ini_path = os.path.join(config_dir, "categories-ui.conf")
        if os.path.isfile(ini_path):
            return ini_path
        return ini_path

    xdg = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    candidates = [
        os.path.join(xdg, "hledger", "categories-ui.conf"),
        os.path.expanduser("~/.hledger/categories-ui.conf"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return yaml_path


# ── Loading ──────────────────────────────────────────────────────────────

def _load_ai_config_yaml(config_path: str) -> dict[str, Any]:
    """Load configuration from a YAML file (etc/ai.yaml)."""
    result: dict[str, Any] = {
        "endpoint": AI_DEFAULT_ENDPOINT,
        "model": AI_DEFAULT_MODEL,
        "timeout": 30,
        "status_duration": AI_DEFAULT_STATUS_DURATION,
        "mcp_servers": {},
        "config_path": config_path,
    }
    if not _HAS_YAML:
        return result
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            ydata = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError, ValueError) as exc:
        logger.warning("Failed to load YAML config %s: %s", config_path, exc)
        return result

    api = ydata.get("openai_api", {})
    if isinstance(api, dict):
        if api.get("endpoint"):
            result["endpoint"] = api["endpoint"]
        if api.get("model"):
            result["model"] = api["model"]
        if api.get("timeout"):
            result["timeout"] = int(api["timeout"])

    settings = ydata.get("settings", {})
    if isinstance(settings, dict):
        if settings.get("status_duration") is not None:
            result["status_duration"] = float(settings["status_duration"])

    web = ydata.get("web", {})
    if isinstance(web, dict):
        if web.get("port") is not None:
            result["web_port"] = int(web["port"])
        ips = web.get("whitelist_ips", [])
        if isinstance(ips, list):
            result["web_whitelist_ips"] = [str(ip) for ip in ips]
        elif isinstance(ips, str) and ips:
            result["web_whitelist_ips"] = [
                ip.strip() for ip in ips.split(",") if ip.strip()
            ]
        else:
            result["web_whitelist_ips"] = []

    mcp_cfg = ydata.get("mcp", {})
    if isinstance(mcp_cfg, dict):
        for name, srv in mcp_cfg.items():
            if isinstance(srv, dict):
                result["mcp_servers"][name] = {
                    "command": srv.get("command", ""),
                    "args": srv.get("args", ""),
                    "env": srv.get("env", {}),
                    "enabled": srv.get("enabled", True),
                }
    return result


def _load_ai_config_ini(config_path: str) -> dict[str, Any]:
    """Load configuration from a legacy INI file (categories-ui.conf)."""
    result: dict[str, Any] = {
        "endpoint": AI_DEFAULT_ENDPOINT,
        "model": AI_DEFAULT_MODEL,
        "timeout": 30,
        "status_duration": AI_DEFAULT_STATUS_DURATION,
        "mcp_servers": {},
        "config_path": config_path,
    }
    cfg = configparser.ConfigParser()
    if not os.path.isfile(config_path):
        return result
    logger.debug("Reading config from %s", config_path)
    cfg.read(config_path)
    if cfg.has_section("ai"):
        result["endpoint"] = cfg.get("ai", "endpoint", fallback=AI_DEFAULT_ENDPOINT)
        result["model"] = cfg.get("ai", "model", fallback=AI_DEFAULT_MODEL)
        result["timeout"] = cfg.getint("ai", "timeout", fallback=30)
    if cfg.has_section("ui"):
        result["status_duration"] = cfg.getfloat(
            "ui", "status_duration", fallback=AI_DEFAULT_STATUS_DURATION
        )
    if cfg.has_section("web"):
        result["web_port"] = cfg.getint("web", "port", fallback=8787)
        raw_ips = cfg.get("web", "whitelist_ips", fallback="")
        if raw_ips:
            result["web_whitelist_ips"] = [
                ip.strip() for ip in raw_ips.split(",") if ip.strip()
            ]
        else:
            result["web_whitelist_ips"] = []
    for section in cfg.sections():
        if section.startswith("mcp."):
            name = section[4:]
            server: dict[str, Any] = {
                "command": cfg.get(section, "command", fallback=""),
                "args": cfg.get(section, "args", fallback=""),
                "env": {},
            }
            for key in cfg.options(section):
                if key.startswith("env."):
                    env_name = key[4:]
                    server["env"][env_name] = cfg.get(section, key)
            result["mcp_servers"][name] = server
    return result


def load_ai_config() -> dict[str, Any]:
    """Read and return the full configuration dictionary.

    Tries ``etc/ai.yaml`` first, then falls back to INI
    (``categories-ui.conf``).  Missing keys fall back to built-in defaults.
    """
    config_path = find_config_path()
    if config_path.endswith((".yaml", ".yml")):
        return _load_ai_config_yaml(config_path)
    return _load_ai_config_ini(config_path)


load_config = load_ai_config


# ── Writing ──────────────────────────────────────────────────────────────

EDITABLE_KEYS = {
    "endpoint": ("openai_api", "endpoint"),
    "model": ("openai_api", "model"),
    "timeout": ("openai_api", "timeout"),
    "web_port": ("web", "port"),
}

_SENSITIVE_KEYS = frozenset({"api_key", "password", "secret", "token"})


def sanitize_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of *config* with sensitive fields redacted."""
    out: dict[str, Any] = {}
    for key, value in config.items():
        if any(s in key.lower() for s in _SENSITIVE_KEYS):
            out[key] = "***"
        elif isinstance(value, dict):
            out[key] = sanitize_config(value)
        else:
            out[key] = value
    return out


def persist_config(updates: dict[str, Any],
                   config_path: str | None = None) -> bool:
    """Merge *updates* into the YAML config file atomically.

    Only keys listed in :data:`EDITABLE_KEYS` are accepted.
    Returns *True* on success, *False* on failure.
    """
    if not _HAS_YAML:
        logger.error("PyYAML is required for config persistence")
        return False

    if config_path is None:
        config_path = find_config_path()
    if not config_path.endswith((".yaml", ".yml")):
        logger.error("persist_config only supports YAML files, got %s",
                      config_path)
        return False

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            ydata = yaml.safe_load(f) or {}
    except FileNotFoundError:
        ydata = {}
    except (OSError, yaml.YAMLError) as exc:
        logger.error("Failed to read config %s: %s", config_path, exc)
        return False

    for key, value in updates.items():
        path = EDITABLE_KEYS.get(key)
        if path is None:
            logger.warning("Ignoring unknown config key: %s", key)
            continue
        section, field = path
        if section not in ydata or not isinstance(ydata[section], dict):
            ydata[section] = {}
        ydata[section][field] = value

    target_dir = os.path.dirname(config_path) or "."
    try:
        os.makedirs(target_dir, exist_ok=True)
    except OSError as exc:
        logger.error("Failed to create config directory %s: %s",
                      target_dir, exc)
        return False

    try:
        tmp = tempfile.NamedTemporaryFile(
            mode="w", dir=target_dir, delete=False,
            suffix=".tmp", encoding="utf-8",
        )
        try:
            yaml.dump(ydata, tmp, default_flow_style=False, sort_keys=False)
            tmp.close()
            os.rename(tmp.name, config_path)
            logger.info("Persisted config to %s", config_path)
            return True
        except BaseException:
            tmp.close()
            try:
                os.unlink(tmp.name)
            except OSError:
                logger.debug("Failed to remove temp config file %s",
                              tmp.name, exc_info=True)
            raise
    except OSError as exc:
        logger.error("Failed to persist config %s: %s", config_path, exc)
        return False


def write_default_config(config_path: str, journal_file: str = "") -> bool:
    """Write a starter configuration file with sensible defaults.

    Uses atomic write (temp file + rename) to avoid partial writes.
    Returns *True* on success, *False* on failure.
    """
    try:
        os.makedirs(os.path.dirname(config_path), exist_ok=True)
    except OSError as exc:
        logger.error("Failed to create config directory %s: %s",
                      os.path.dirname(config_path), exc)
        return False
    ledger_file = journal_file or os.environ.get("LEDGER_FILE", "")
    if not ledger_file:
        ledger_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "main.journal",
        )

    cfg = configparser.ConfigParser()
    cfg["ai"] = {
        "endpoint": AI_DEFAULT_ENDPOINT,
        "model": AI_DEFAULT_MODEL,
        "timeout": "30",
    }
    cfg["ui"] = {
        "status_duration": str(AI_DEFAULT_STATUS_DURATION),
    }
    cfg["mcp.hledger"] = {
        "command": "npx",
        "args": f"-y @iiatlas/hledger-mcp {ledger_file}",
        "env.LEDGER_FILE": ledger_file,
    }
    cfg["web"] = {
        "port": "8787",
        "whitelist_ips": "",
    }

    target_dir = os.path.dirname(config_path)
    try:
        tmp = tempfile.NamedTemporaryFile(
            mode="w", dir=target_dir, delete=False, suffix=".tmp"
        )
        try:
            tmp.write("# categories-ui AI configuration\n")
            tmp.write("# See hledger-categories-ui --help for details\n\n")
            cfg.write(tmp)
            tmp.close()
            os.rename(tmp.name, config_path)
            logger.info("Wrote config to %s", config_path)
            return True
        except BaseException:
            tmp.close()
            try:
                os.unlink(tmp.name)
            except OSError:
                logger.debug("Failed to remove temp config file %s", tmp.name, exc_info=True)
            raise
    except OSError as exc:
        logger.error("Failed to write config %s: %s", config_path, exc)
        return False


# ── CLI ──────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="hl_config",
        description="Manage hledger UI configuration.",
        epilog=textwrap.dedent("""\
            examples:
              hl_config --show                 Display current configuration
              hl_config --init                 Write default config file
              hl_config --init --dry-run       Preview without writing
        """),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--show", action="store_true",
        help="display the resolved configuration and exit",
    )
    group.add_argument(
        "--init", action="store_true",
        help="write a default configuration file",
    )
    parser.add_argument(
        "-f", "--file", default="",
        help="journal file path (used when writing default config)",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="show detailed output",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="preview actions without modifying files",
    )


def _format_config(config: dict[str, Any]) -> str:
    """Pretty-print a config dictionary for terminal display."""
    lines = []
    lines.append(f"  Config file:      {config['config_path']}")
    exists = os.path.isfile(config["config_path"])
    lines.append(f"  File exists:      {'yes' if exists else 'no'}")
    lines.append("")
    lines.append("  [ai]")
    lines.append(f"    endpoint:       {config['endpoint']}")
    lines.append(f"    model:          {config['model']}")
    lines.append(f"    timeout:        {config['timeout']}s")
    lines.append("")
    lines.append("  [ui]")
    lines.append(f"    status_duration: {config['status_duration']}s")

    mcp = config.get("mcp_servers", {})
    if mcp:
        for name, srv in mcp.items():
            lines.append("")
            lines.append(f"  [mcp.{name}]")
            lines.append(f"    command:        {srv['command']}")
            lines.append(f"    args:           {srv['args']}")
            for ek, ev in srv.get("env", {}).items():
                lines.append(f"    env.{ek}: {ev}")
    else:
        lines.append("")
        lines.append("  No MCP servers configured.")
    return "\n".join(lines)


def main(argv: list = None) -> int:
    parser = _build_parser()
    _add_arguments(parser)
    args = parser.parse_args(argv)

    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=level, format="%(levelname)s: %(message)s", stream=sys.stderr
    )

    if not args.show and not args.init:
        parser.print_help()
        return 0

    if args.show:
        config = load_ai_config()
        print("\nhl_config — current configuration\n")
        print(_format_config(config))
        print()
        return 0

    if args.init:
        config_path = find_config_path()
        if os.path.isfile(config_path) and not args.dry_run:
            print(f"  Config already exists: {config_path}", file=sys.stderr)
            print("  Use --show to view it.", file=sys.stderr)
            return 1
        if args.dry_run:
            print(f"  Would write default config to: {config_path}")
            print("  (--dry-run: no changes made)")
            return 0
        ok = write_default_config(config_path, journal_file=args.file)
        if ok:
            print(f"  Wrote default config to: {config_path}")
            return 0
        return 1

    return 0


# ── Improvements feature-flag config (docs/buildme/20-improvements.md) ───
#
# Loads etc/improvements.yaml into typed, frozen dataclasses.  Precedence
# (highest first):  CLI overrides → env vars (HL_IMPROVEMENTS_*) → project
# (etc/improvements.yaml) → user (~/.config/hl/improvements.yaml) →
# built-in defaults.  Every feature defaults to ``enabled=False``.

from dataclasses import dataclass, field, fields, is_dataclass


@dataclass(frozen=True)
class AutoReconcileCfg:
    enabled: bool = False
    window_days: int = 3
    amount_tolerance: float = 0.01
    fuzzy_threshold: int = 80
    log_path: str = "logs/auto_reconcile.log"


@dataclass(frozen=True)
class TemplatesCfg:
    enabled: bool = False
    store_path: str = "etc/templates.yaml"
    state_path: str = "state/templates_runs.json"


@dataclass(frozen=True)
class BurndownCfg:
    enabled: bool = False
    default_period: str = "this-month"
    warn_pct: int = 80
    block_pct: int = 100


@dataclass(frozen=True)
class EmbeddingsCfg:
    enabled: bool = False
    model: str = "all-MiniLM-L6-v2"
    min_similarity: float = 0.70
    cache_path: str = "state/embeddings.npz"


@dataclass(frozen=True)
class PwaCfg:
    enabled: bool = False
    manifest_name: str = "hledger"
    short_name: str = "hl"
    theme_color: str = "#1e1e2e"


@dataclass(frozen=True)
class OcrCfg:
    enabled: bool = False
    provider: str = "tesseract"
    languages: str = "eng"
    staging_dir: str = "import/receipts"


@dataclass(frozen=True)
class MultiAccountCfg:
    enabled: bool = False
    registry_path: str = "etc/accounts.yaml"
    default_account: str = ""


@dataclass(frozen=True)
class AlertsCfg:
    enabled: bool = False
    zscore_threshold: float = 2.0
    lookback_months: int = 6
    min_samples: int = 5


@dataclass(frozen=True)
class TaxExportCfg:
    enabled: bool = False
    output_dir: str = "reports/tax"
    default_year: str = ""


@dataclass(frozen=True)
class TuiTestHarnessCfg:
    enabled: bool = False
    snapshot_dir: str = "tests/_tui_snapshots"


_IMPROVEMENT_SECTIONS: dict[str, type] = {
    "auto_reconcile": AutoReconcileCfg,
    "templates": TemplatesCfg,
    "burndown": BurndownCfg,
    "embeddings": EmbeddingsCfg,
    "pwa": PwaCfg,
    "ocr": OcrCfg,
    "multi_account": MultiAccountCfg,
    "alerts": AlertsCfg,
    "tax_export": TaxExportCfg,
    "tui_test_harness": TuiTestHarnessCfg,
}


@dataclass(frozen=True)
class ImprovementsConfig:
    auto_reconcile: AutoReconcileCfg = field(default_factory=AutoReconcileCfg)
    templates: TemplatesCfg = field(default_factory=TemplatesCfg)
    burndown: BurndownCfg = field(default_factory=BurndownCfg)
    embeddings: EmbeddingsCfg = field(default_factory=EmbeddingsCfg)
    pwa: PwaCfg = field(default_factory=PwaCfg)
    ocr: OcrCfg = field(default_factory=OcrCfg)
    multi_account: MultiAccountCfg = field(default_factory=MultiAccountCfg)
    alerts: AlertsCfg = field(default_factory=AlertsCfg)
    tax_export: TaxExportCfg = field(default_factory=TaxExportCfg)
    tui_test_harness: TuiTestHarnessCfg = field(
        default_factory=TuiTestHarnessCfg)
    config_paths: tuple = field(default_factory=tuple)


def find_improvements_config_path() -> str:
    """Locate the project-level improvements config (etc/improvements.yaml)."""
    root = _find_project_root()
    return os.path.join(root, "etc", "improvements.yaml")


def _find_user_improvements_path() -> str:
    """Locate the user-level improvements config (~/.config/hl/...)."""
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(xdg, "hl", "improvements.yaml")


def _improvements_fail(path: str, exc: Exception) -> None:
    """Print a malformed-config error and exit 1."""
    print(
        f"[ERROR] improvements config: {path}: "
        f"{type(exc).__name__}: {exc}",
        file=sys.stderr,
    )
    sys.exit(1)


def _read_improvements_yaml(path: str) -> dict:
    """Read a single improvements YAML file.  Returns ``{}`` if missing.

    Malformed YAML or unreadable file (other than ENOENT) → exit 1.
    """
    if not path or not os.path.isfile(path):
        return {}
    if not _HAS_YAML:
        # PyYAML unavailable: treat as if file were missing.  The caller
        # still gets defaults; we warn so the user knows.
        print(
            f"[WARN] improvements config: {path}: PyYAML not installed; "
            "ignoring file",
            file=sys.stderr,
        )
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError, ValueError) as exc:
        _improvements_fail(path, exc)
        return {}  # unreachable
    if data is None:
        return {}
    if not isinstance(data, dict):
        _improvements_fail(
            path,
            ValueError(
                f"top-level YAML must be a mapping, got {type(data).__name__}"
            ),
        )
    return data


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("1", "true", "yes", "on", "y", "t"):
            return True
        if v in ("0", "false", "no", "off", "n", "f", ""):
            return False
    raise ValueError(f"cannot interpret {value!r} as bool")


def _coerce_value(target_type: type, value: Any) -> Any:
    """Coerce a raw value to the dataclass field's annotated type."""
    if target_type is bool:
        return _coerce_bool(value)
    if target_type is int:
        if isinstance(value, bool):
            return int(value)
        return int(value)
    if target_type is float:
        return float(value)
    if target_type is str:
        return "" if value is None else str(value)
    if target_type is tuple:
        return tuple(value)
    return value


def _coerce_env_overrides() -> dict:
    """Scan os.environ for HL_IMPROVEMENTS_<SECTION>_<KEY> variables."""
    overrides: dict[str, dict[str, Any]] = {}
    prefix = "HL_IMPROVEMENTS_"
    for env_key, env_val in os.environ.items():
        if not env_key.startswith(prefix):
            continue
        tail = env_key[len(prefix):].lower()
        # Match the longest section name that prefixes ``tail``.
        section = None
        for name in _IMPROVEMENT_SECTIONS:
            if tail == name or tail.startswith(name + "_"):
                if section is None or len(name) > len(section):
                    section = name
        if section is None:
            print(
                f"[WARN] improvements config: env {env_key}: "
                f"unknown section",
                file=sys.stderr,
            )
            continue
        if tail == section:
            # HL_IMPROVEMENTS_AUTO_RECONCILE alone → no key
            print(
                f"[WARN] improvements config: env {env_key}: "
                f"missing key suffix",
                file=sys.stderr,
            )
            continue
        sub = tail[len(section) + 1:]
        overrides.setdefault(section, {})[sub] = env_val
    return overrides


def _merge_dict(base: dict, override: dict) -> dict:
    """Recursive (one-level) merge: override wins.  Returns new dict."""
    result = {k: dict(v) if isinstance(v, dict) else v for k, v in base.items()}
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            merged = dict(result[k])
            merged.update(v)
            result[k] = merged
        else:
            result[k] = v
    return result


def _build_section(
    cls: type,
    raw: dict,
    section_name: str,
    source_label: str,
) -> Any:
    """Validate and instantiate a single feature dataclass."""
    if not is_dataclass(cls):
        raise TypeError(f"{cls!r} is not a dataclass")
    known: dict[str, type] = {}
    for f in fields(cls):
        # f.type may be a string (PEP 563) — resolve via class annotations.
        anno = cls.__annotations__.get(f.name, f.type)
        if isinstance(anno, str):
            anno = {
                "bool": bool, "int": int, "float": float, "str": str,
            }.get(anno, str)
        known[f.name] = anno
    kwargs: dict[str, Any] = {}
    for k, v in (raw or {}).items():
        if k not in known:
            print(
                f"[WARN] improvements config: {source_label}: "
                f"unknown key '{section_name}.{k}'",
                file=sys.stderr,
            )
            continue
        try:
            kwargs[k] = _coerce_value(known[k], v)
        except (TypeError, ValueError) as exc:
            print(
                f"[WARN] improvements config: {source_label}: "
                f"invalid value for '{section_name}.{k}': {exc}",
                file=sys.stderr,
            )
    return cls(**kwargs)


def _build_improvements_config(
    merged: dict,
    source_paths: list,
    source_label: str = "<merged>",
) -> ImprovementsConfig:
    """Validate top-level keys, instantiate dataclasses, build parent."""
    section_objs: dict[str, Any] = {}
    for key, value in (merged or {}).items():
        if key not in _IMPROVEMENT_SECTIONS:
            print(
                f"[WARN] improvements config: {source_label}: "
                f"unknown key '{key}'",
                file=sys.stderr,
            )
            continue
        if value is None:
            value = {}
        if not isinstance(value, dict):
            print(
                f"[WARN] improvements config: {source_label}: "
                f"section '{key}' must be a mapping, got "
                f"{type(value).__name__}; ignoring",
                file=sys.stderr,
            )
            continue
        section_objs[key] = _build_section(
            _IMPROVEMENT_SECTIONS[key], value, key, source_label)
    # Fill missing sections with their defaults.
    for name, cls in _IMPROVEMENT_SECTIONS.items():
        section_objs.setdefault(name, cls())
    return ImprovementsConfig(
        config_paths=tuple(source_paths),
        **section_objs,
    )


def load_improvements_config(
    project_path: str | None = None,
    user_path: str | None = None,
    cli_overrides: dict | None = None,
    env: dict | None = None,
) -> ImprovementsConfig:
    """Load the improvements feature-flag configuration.

    Precedence (highest first):

        1. ``cli_overrides`` mapping (``{section: {key: value}}``)
        2. Environment variables ``HL_IMPROVEMENTS_<SECTION>_<KEY>``
        3. Project file (``etc/improvements.yaml``)
        4. User file (``~/.config/hl/improvements.yaml``)
        5. Built-in dataclass defaults

    Unknown sections / keys produce warnings on stderr but do not abort.
    Malformed YAML aborts with ``sys.exit(1)``.
    """
    user_p = user_path if user_path is not None else _find_user_improvements_path()
    project_p = (
        project_path if project_path is not None
        else find_improvements_config_path()
    )

    used_paths: list = []

    # 5 → 4 → 3 → 2 → 1, layering on top.
    merged: dict = {}

    user_data = _read_improvements_yaml(user_p)
    if user_data:
        used_paths.append(user_p)
        merged = _merge_dict(merged, user_data)
        # Validate user-level early so warnings cite the user path.
        _build_improvements_config([user_data][0], [], source_label=user_p)

    project_data = _read_improvements_yaml(project_p)
    if project_data:
        used_paths.append(project_p)
        merged = _merge_dict(merged, project_data)
        _build_improvements_config(project_data, [], source_label=project_p)

    # Env layer.
    env_source = env if env is not None else None
    if env_source is not None:
        # Allow callers to inject a synthetic environment for testing.
        saved = os.environ
        try:
            os.environ = env_source  # type: ignore[assignment]
            env_over = _coerce_env_overrides()
        finally:
            os.environ = saved  # type: ignore[assignment]
    else:
        env_over = _coerce_env_overrides()
    if env_over:
        merged = _merge_dict(merged, env_over)

    # CLI layer.
    if cli_overrides:
        merged = _merge_dict(merged, cli_overrides)

    return _build_improvements_config(
        merged, used_paths, source_label="<merged>")


__all__ += [
    "AutoReconcileCfg",
    "TemplatesCfg",
    "BurndownCfg",
    "EmbeddingsCfg",
    "PwaCfg",
    "OcrCfg",
    "MultiAccountCfg",
    "AlertsCfg",
    "TaxExportCfg",
    "TuiTestHarnessCfg",
    "ImprovementsConfig",
    "find_improvements_config_path",
    "load_improvements_config",
]


if __name__ == "__main__":
    sys.exit(main())
