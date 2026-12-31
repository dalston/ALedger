"""cli_dispatch — passthrough command table for `aledger` CLI.

Passthrough commands own their parsers; dispatch before argparse
(argparse cannot capture leading "--" options after a subcommand).
Table: head -> (module, argv-prefix). Lazy import per command so
`aledger status` stays fast and a broken optional slice cannot
break core commands.
"""
from __future__ import annotations

import argparse
import importlib

__all__ = ["PASSTHROUGH", "try_dispatch", "build_parser"]

# head: (module, prefix) — called as main(prefix + rest)
PASSTHROUGH: dict[str, tuple[str, tuple[str, ...]]] = {
    "init": ("aledger.initcmd", ("init",)),
    "quickstart": ("aledger.quickstart", ("quickstart",)),
    "edit": ("aledger.edit_cmd", ()),
    "budget": ("aledger.budget_cmd", ()),
    "rules": ("aledger.rules_cmd", ()),
    "remote": ("aledger.remote_cmd", ()),
    "org": ("aledger.org.cli", ()),
    "accounts": ("aledger.tui.categories", ()),
    "categories": ("aledger.tui.categories", ()),  # legacy alias
    "calendar": ("aledger.tui.calendar", ()),
    "classify": ("aledger.tui.classify", ()),
    "chat": ("aledger.tui.chat", ()),
    "forecast": ("aledger.forecast_cmd", ()),
    "recategorize": ("aledger.recategorize_cmd", ()),
    "pipeline": ("aledger.pipeline.cli", ()),
    "entry": ("aledger.entry.cli", ()),
    "ai": ("aledger.ai_surface.cli", ()),
    "anomaly": ("aledger.ai_surface.cli", ("anomaly",)),
    "mcp-server": ("aledger.mcp.server", ()),
    "bank": ("aledger.bank.cli", ()),
    "receipt": ("aledger.receipts.cli", ()),
    "lint": ("aledger.lint_cmd", ()),
    "demo": ("aledger.demo_cmd", ()),
}
for _h in ("reconcile", "dedupe", "overlap", "merge", "preprocess",
           "latest", "journal-diff", "rules-diff", "ofx"):
    PASSTHROUGH[_h] = ("aledger.pipeline.cli", (_h,))
for _h in ("report", "chart", "tax-export", "burndown"):
    PASSTHROUGH[_h] = ("aledger.reports.cli", (_h,))
for _h in ("git", "backup", "restore", "completions", "workflow",
           "template"):
    PASSTHROUGH[_h] = ("aledger.ops.cli", (_h,))
del _h


def try_dispatch(argv: list[str]) -> int | None:
    """Run a passthrough command; None if argv[0] is not one."""
    if not argv or argv[0] not in PASSTHROUGH:
        return None
    module_name, prefix = PASSTHROUGH[argv[0]]
    main = importlib.import_module(module_name).main
    return main(list(prefix) + argv[1:])


def build_parser() -> argparse.ArgumentParser:
    from .org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger")
    p.add_argument("--version", action="store_true")
    p.add_argument("--single-user", action="store_true",
                   help="testing only: bypass user management + token "
                        "auth for `web` (local owns every org). "
                        "Never expose a --single-user server.")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="verbose: resolved paths, config/token sources, "
                        "timings, tracebacks (also ALEDGER_VERBOSE=1)")
    p.add_argument("--install", action="store_true",
                   help="install systemd unit (does NOT enable on boot)")
    p.add_argument("--uninstall", action="store_true",
                   help="remove systemd unit")
    p.add_argument("--system", action="store_true",
                   help="system systemd unit (default: user)")
    sub = p.add_subparsers(dest="cmd")
    for name in ("status", "doctor", "check", "organizations"):
        sp = sub.add_parser(name)
        add_organization_argument(sp)
        sp.add_argument("--json", action="store_true")
    bal = sub.add_parser("balance")
    add_organization_argument(bal)
    bal.add_argument("--account", default="")
    bal.add_argument("--json", action="store_true")
    # Deprecated alias for `organizations` (pre-rename command name).
    sub.add_parser("households")
    for name in sorted(PASSTHROUGH):
        # Listed for --help only. These commands are dispatched manually
        # in main() before argparse runs: argparse's REMAINDER cannot
        # capture leading "--" options after a subcommand name, so the
        # subcommand modules own their own parsers (see _passthrough).
        sub.add_parser(name)
    imp = sub.add_parser("import")
    imp.add_argument("file")
    add_organization_argument(imp)
    imp.add_argument("--write", action="store_true",
                     help="write to the journal (default: preview only)")
    imp.add_argument("--learn-rules", action="store_true",
                     help="learn rules from this import and save them "
                          "to rules/learned.rules (explicit permission)")
    from .csv_import.cli_flags import add_import_arguments
    add_import_arguments(imp)
    cat = sub.add_parser("categorize")
    cat.add_argument("description", nargs="+")
    add_organization_argument(cat)
    cat.add_argument("--ai", action="store_true",
                     help="ask local AI for an account suggestion "
                          "(proposal only, never applied)")
    cat.add_argument("--allow-new", action="store_true")
    cat.add_argument("--candidate", action="append", default=[])
    cat.add_argument("--json", action="store_true")
    web = sub.add_parser("web")
    web.add_argument("--port", type=int)
    web.add_argument("--no-token", action="store_true")
    web.add_argument("--single-user", action="store_true",
                     default=argparse.SUPPRESS,
                     help="testing only: bypass user management + "
                          "token auth (local owns every org). "
                          "SUPPRESS so a global --single-user before "
                          "the subcommand is not overwritten.")
    web.add_argument("--verbose", action="store_true",
                     help="show deprecation notes for ?household= / "
                          "X-Household")
    return p


