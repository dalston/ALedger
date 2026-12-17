"""cli_helpers — shared bits for the top-level `aledger` dispatch.

Purpose: verbose context line + legacy-households migration offer,
used by cli.py only. Kept out of cli.py so it stays <=300 lines.
"""
from __future__ import annotations

import json
import os
import sys

from .core.config import web_token_source
from .core.errors import is_verbose, vlog
from .core.paths import config_file, data_root, journal_file

__all__ = ["NO_JOURNAL_HINT", "bold", "confirm", "emit_result",
           "migration_offer", "organization_arg", "verbose_context"]


def bold(text: str) -> str:
    """Bold when colour is allowed: TTY stdout and NO_COLOR unset.
    The one CLI colour helper; *_cmd modules import this."""
    if sys.stdout.isatty() and "NO_COLOR" not in os.environ:
        return f"\033[1m{text}\033[0m"
    return text

NO_JOURNAL_HINT = ("Get started with: aledger init --example\n"
                   "  or import a bank CSV: "
                   "aledger quickstart FILE.csv")


def verbose_context(cmd: str, organization: str | None = None) -> None:
    """Verbose-only context: resolved paths, config source, token
    source (never the token value)."""
    if not is_verbose():
        return
    cfg = config_file()
    vlog(f"command: {cmd} | data_root: {data_root()} | "
         f"config: {cfg if cfg.is_file() else '(defaults, no file)'} | "
         f"token source: {web_token_source()}")
    if organization:
        vlog(f"organization: {organization} | "
             f"journal: {journal_file(organization)}")


def migration_offer() -> None:
    """Offer (never silently perform) the legacy households/ migration."""
    from .org import legacy_layout_exists
    if legacy_layout_exists(data_root()):
        print("legacy layout: a pre-rename $ALEDGER_DATA/households/ "
              "directory exists. Move it with:")
        print("  aledger org migrate --yes")


def organization_arg(args) -> str:
    """Resolve --organization/--household args to an org id.
    The one adapter helper; domain code takes the id string."""
    from .org import resolve_organization
    return resolve_organization(args)


def confirm(prompt: str, already_yes: bool) -> bool:
    """TTY confirmation; non-TTY requires --yes/--force."""
    if already_yes:
        return True
    if not sys.stdin.isatty():
        return False
    try:
        answer = input(f"{prompt} [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")


def emit_result(args, result, human: str) -> int:
    """Print --json result or human text; return exit code 0.
    default=str keeps Decimal/date JSON-safe in every CLI."""
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
    else:
        print(human)
    return 0
