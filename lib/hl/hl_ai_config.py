"""hl_ai_config -- AI configuration loading and persistence.

Locates and loads configuration from YAML or INI files, discovers
the journal file, and provides write-back helpers.

    hl ai-config --show          # dump resolved configuration
    hl ai-config --paths         # show config/journal file paths
"""
from __future__ import annotations

import argparse
import configparser
import json
import logging
import os
import sys
from typing import Optional

try:
    import yaml
    _HAS_YAML = True
except ImportError:          # pragma: no cover
    _HAS_YAML = False

__all__ = [
    "AI_DEFAULT_ENDPOINT",
    "AI_DEFAULT_MODEL",
    "load_config",
    "persist_config",
    "persist_expert_command",
    "ensure_yaml_config_path",
    "find_journal_file",
    "main",
]

logger = logging.getLogger(__name__)

# ---- defaults -------------------------------------------------------------

AI_DEFAULT_ENDPOINT = "http://localhost:11434/v1"
AI_DEFAULT_MODEL = "qwen2.5:3b"

# ---- path discovery --------------------------------------------------------


def _find_project_root() -> str:
    """Locate the project root by looking for main.journal."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    if os.path.isfile(os.path.join(candidate, "main.journal")):
        return candidate
    return os.getcwd()


def _find_yaml_config_path() -> Optional[str]:
    """Locate the YAML config file, returning its path or ``None``."""
    env_conf = os.environ.get("HLEDGER_AI_CONF")
    if env_conf:
        if os.path.isfile(env_conf):
            return env_conf
        return None

    root = _find_project_root()
    project_path = os.path.join(root, "etc", "ai.yaml")
    if os.path.isfile(project_path):
        return project_path

    xdg = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    candidates = [
        os.path.join(xdg, "hledger", "hledger-ai.yaml"),
        os.path.expanduser("~/.hledger/hledger-ai.yaml"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _find_ini_config_path() -> str:
    """Locate legacy INI config file (``categories-ui.conf``)."""
    env_conf = os.environ.get("HLEDGER_CONF")
    if env_conf:
        if os.path.isfile(env_conf):
            config_dir = os.path.dirname(env_conf)
        elif os.path.isdir(env_conf):
            config_dir = env_conf
        else:
            config_dir = os.path.dirname(env_conf)
        ini_path = os.path.join(config_dir, "categories-ui.conf")
        return ini_path

    xdg = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    candidates = [
        os.path.join(xdg, "hledger", "categories-ui.conf"),
        os.path.expanduser("~/.hledger/categories-ui.conf"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[0]


def ensure_yaml_config_path() -> str:
    """Return the YAML config path, creating the file if it doesn't exist."""
    existing = _find_yaml_config_path()
    if existing:
        return existing
    root = _find_project_root()
    etc_dir = os.path.join(root, "etc")
    if os.path.isdir(etc_dir):
        path = os.path.join(etc_dir, "ai.yaml")
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
        path = os.path.join(xdg, "hledger", "hledger-ai.yaml")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if _HAS_YAML:
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump({"openai_api": {}, "settings": {}}, f,
                       default_flow_style=False, sort_keys=False)
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write("openai_api: {}\nsettings: {}\n")
    return path


def find_journal_file() -> str:
    """Find the journal file via env, home dir, or project root heuristic.

    Delegates to :func:`hl.hl_csv.resolve_journal` which searches
    ``$LEDGER_FILE``, ``main.journal`` in cwd and parent directories,
    and ``~/.hledger.journal``.
    """
    from hl.hl_csv import resolve_journal

    result = resolve_journal(required=False)
    if result:
        return result
    return os.path.expanduser("~/.hledger.journal")


# ---- loading ---------------------------------------------------------------


def load_config() -> dict:
    """Return a fully-resolved configuration dictionary.

    Tries YAML first (``hledger-ai.yaml``), then falls back to INI
    (``categories-ui.conf``).  Unset values get sensible defaults.
    """
    result: dict = {
        "endpoint": AI_DEFAULT_ENDPOINT,
        "model": AI_DEFAULT_MODEL,
        "timeout": 300,
        "system_prompt": "",
        "journal_file": find_journal_file(),
        "config_path": "",
        "db_path": "",
        "db_max_size": 25 * 1024 * 1024,
        "input_mode": "emacs",
        "thinking": False,
        "model_params": {},
        "expert_commands": [],
        "verbose": False,
    }

    yaml_path = _find_yaml_config_path()
    if yaml_path and _HAS_YAML:
        result["config_path"] = yaml_path
        try:
            with open(yaml_path, "r", encoding="utf-8") as f:
                ydata = yaml.safe_load(f) or {}
        except (OSError, yaml.YAMLError, ValueError) as exc:
            logger.warning("Failed to load YAML config %s: %s", yaml_path, exc)
            ydata = {}

        api = ydata.get("openai_api", {})
        if api.get("endpoint"):
            result["endpoint"] = api["endpoint"]
        if api.get("model"):
            result["model"] = api["model"]
        if api.get("timeout"):
            result["timeout"] = int(api["timeout"])
        if api.get("model_params") and isinstance(api["model_params"], dict):
            result["model_params"] = api["model_params"]

        settings = ydata.get("settings", {})
        if settings.get("input_mode"):
            result["input_mode"] = settings["input_mode"]
        if settings.get("thinking") is not None:
            result["thinking"] = bool(settings["thinking"])
        if settings.get("journal_file"):
            result["journal_file"] = os.path.expanduser(
                settings["journal_file"]
            )
        if settings.get("db_path"):
            result["db_path"] = os.path.expanduser(settings["db_path"])
        if settings.get("db_max_size"):
            result["db_max_size"] = int(settings["db_max_size"])
        if settings.get("system_prompt"):
            result["system_prompt"] = settings["system_prompt"]
        if settings.get("verbose") is not None:
            result["verbose"] = bool(settings["verbose"])

        expert = ydata.get("expert_system", {})
        cmds = expert.get("commands", [])
        if isinstance(cmds, list):
            result["expert_commands"] = cmds

        mcp_cfg = ydata.get("mcp", {})
        if isinstance(mcp_cfg, dict) and mcp_cfg:
            result["mcp"] = mcp_cfg
    else:
        config_path = _find_ini_config_path()
        result["config_path"] = config_path
        cfg = configparser.ConfigParser()
        if os.path.isfile(config_path):
            cfg.read(config_path)
            if cfg.has_section("ai"):
                result["endpoint"] = cfg.get(
                    "ai", "endpoint", fallback=AI_DEFAULT_ENDPOINT
                )
                result["model"] = cfg.get(
                    "ai", "model", fallback=AI_DEFAULT_MODEL
                )
                result["timeout"] = cfg.getint("ai", "timeout", fallback=300)
                result["system_prompt"] = cfg.get(
                    "ai", "system_prompt", fallback=""
                )
                result["db_path"] = cfg.get("ai", "db_path", fallback="")
                result["db_max_size"] = cfg.getint(
                    "ai", "db_max_size", fallback=25 * 1024 * 1024
                )
                result["input_mode"] = cfg.get(
                    "ai", "input_mode", fallback="emacs"
                )
                result["thinking"] = cfg.getboolean(
                    "ai", "thinking", fallback=False
                )
                result["verbose"] = cfg.getboolean(
                    "ai", "verbose", fallback=False
                )
            if cfg.has_section("mcp"):
                mcp_cfg = {}
                for key in cfg.options("mcp"):
                    val = cfg.get("mcp", key).strip().lower()
                    mcp_cfg[key] = {"enabled": val in ("true", "yes", "1", "on")}
                if mcp_cfg:
                    result["mcp"] = mcp_cfg

    if not result["db_path"]:
        xdg = os.environ.get(
            "XDG_DATA_HOME", os.path.expanduser("~/.local/share")
        )
        result["db_path"] = os.path.join(xdg, "hledger", "ai-sessions.db")
    return result


# ---- persistence -----------------------------------------------------------


def persist_config(config_path: str, key_path: str, value) -> None:
    """Write a setting back to the config file if it exists."""
    if not config_path or not os.path.isfile(config_path):
        return

    if config_path.endswith(".yaml") and _HAS_YAML:
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                ydata = yaml.safe_load(f) or {}
            keys = key_path.split(".")
            d = ydata
            for k in keys[:-1]:
                d = d.setdefault(k, {})
            d[keys[-1]] = value
            with open(config_path, "w", encoding="utf-8") as f:
                yaml.dump(ydata, f, default_flow_style=False, sort_keys=False)
        except (yaml.YAMLError, OSError) as exc:
            logger.debug("Failed to persist YAML config: %s", exc)
    elif not config_path.endswith(".yaml"):
        try:
            cfg = configparser.ConfigParser()
            cfg.read(config_path)
            section, key = (
                key_path.split(".", 1) if "." in key_path else ("ai", key_path)
            )
            if not cfg.has_section(section):
                cfg.add_section(section)
            cfg.set(section, key, str(value))
            with open(config_path, "w", encoding="utf-8") as f:
                cfg.write(f)
        except (configparser.Error, OSError) as exc:
            logger.debug("Failed to persist INI config: %s", exc)


def persist_expert_command(config_path: str, cmd: dict) -> None:
    """Append an expert command to the YAML config file."""
    if not config_path or not config_path.endswith(".yaml") or not _HAS_YAML:
        return
    if not os.path.isfile(config_path):
        return
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            ydata = yaml.safe_load(f) or {}
        expert = ydata.setdefault("expert_system", {})
        cmds = expert.setdefault("commands", [])
        cmds.append(cmd)
        with open(config_path, "w", encoding="utf-8") as f:
            yaml.dump(ydata, f, default_flow_style=False, sort_keys=False)
    except (yaml.YAMLError, OSError) as exc:
        logger.debug("Failed to persist expert command: %s", exc)


# ---- CLI -------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl ai-config",
        description="Show or inspect AI configuration.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--show",
        action="store_true",
        help="dump the resolved configuration as JSON",
    )
    group.add_argument(
        "--paths",
        action="store_true",
        help="show config and journal file paths",
    )
    group.add_argument(
        "--get",
        metavar="KEY",
        help="print the value of a single config key",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.get:
        cfg = load_config()
        val = cfg.get(args.get)
        if val is None:
            print(f"unknown key: {args.get}", file=sys.stderr)
            return 1
        print(val)
        return 0

    if args.paths:
        cfg = load_config()
        print(f"config:  {cfg['config_path'] or '(none)'}")
        print(f"journal: {cfg['journal_file']}")
        print(f"db:      {cfg['db_path']}")
        return 0

    cfg = load_config()
    print(json.dumps(cfg, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
