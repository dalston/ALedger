"""cli — `aledger` entry point. Thin dispatch; logic lives in packages.

Commands: status, doctor, check, init, quickstart, import,
categorize, rules, budget, forecast, remote, web, organizations,
categories, calendar, classify,
--install / --uninstall, --version. See `aledger --help` and
docs/vibe-coding.md for the full list.
Env: ALEDGER_DATA (default $HOME/.aledger), ALEDGER_WEB_TOKEN.
Missing journal? Every journal command prints the exact
`aledger init --example` / `aledger quickstart FILE.csv` command.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from .core.atomic import atomic_write


try:
    from .core.errors import (AledgerError, extract_verbose, guard,
                              is_verbose, report_missing_package,
                              set_verbose, timed, vlog)
    from .core.logging import redact
    from .core.doctor import report_missing_package as _report_missing_package
    from . import __version__
    from .ai import OllamaClient, OllamaError, OllamaUnreachable
    from .categorize import Categoriser
    from .cli_helpers import (NO_JOURNAL_HINT as _NO_JOURNAL_HINT,
                            migration_offer as _migration_offer,
                            verbose_context as _verbose_context)
    from .core.config import load_config, web_token
    from .core.paths import (config_file, data_root, ensure_organization,
                             ensure_layout, organization_root, journal_file)
    from .csv_import import import_csv
    from .journal import parse_file
    from .rules import parse_rules
except (ModuleNotFoundError, ImportError) as exc:
    _report_missing_package(exc)
    raise SystemExit(1)

__all__ = ["main"]

def _organization(args) -> str:
    from .org import resolve_organization
    return resolve_organization(args)


def _cmd_status(args) -> int:
    from .initcmd import status as _init_status
    cfg = load_config()
    print(f"aledger {__version__}")
    _init_status(data_root(), _organization(args))
    _migration_offer()
    print(f"ollama:    {cfg['ollama']['endpoint']} "
          f"model={cfg['ollama']['model']}")
    print(f"hledger:   {shutil.which('hledger') or '(not found)'}")
    if cfg.get("errors"):
        print("config errors:")
        for e in cfg["errors"]:
            print(f"  - {e}")
    return 0


def _cmd_doctor(args) -> int:
    # Package self-check (core.doctor): every subpackage found/missing,
    # which `aledger` copy Python is using, git tracked hint.
    from .core.doctor import main as _doctor_main
    rc = _doctor_main([])
    cfg = load_config()
    print("--- environment ---")
    print(f"hledger:   {shutil.which('hledger') or '(not found)'}")
    print(f"ollama:    {cfg['ollama']['endpoint']} "
          f"model={cfg['ollama']['model']} "
          f"(fallback {cfg['ollama']['fallback_model']})")
    jpath = journal_file(_organization(args))
    if jpath.is_file():
        try:
            print(f"journal:   {len(parse_file(jpath))} transactions "
                  f"({jpath})")
        except Exception as exc:  # noqa: BLE001 — doctor must not crash
            print(f"journal:   UNREADABLE: {exc}")
    else:
        print(f"journal:   missing ({jpath})")
        print(_NO_JOURNAL_HINT)
    _migration_offer()
    return rc


def _cmd_check(args) -> int:
    organization = _organization(args)
    path = journal_file(organization)
    _verbose_context("check", organization)
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    with timed(f"check {organization}"):
        txns = parse_file(path)  # raises JournalError if unbalanced
    print(f"OK: {len(txns)} transactions, all balanced ({path})")
    return 0


def _cmd_import(args) -> int:
    organization = _organization(args)
    jpath = journal_file(organization)
    _verbose_context("import", organization)
    if not jpath.is_file():
        raise AledgerError("no-journal", f"no journal at {jpath}")
    if args.write:
        # Archived organizations are excluded from writes.
        from .org import require_writable
        try:
            require_writable(organization)
        except ValueError as exc:
            raise AledgerError("archived", redact(str(exc))) from exc
    learn = args.learn_rules
    if args.write and not learn and sys.stdin.isatty():
        try:
            answer = input("Learn rules from this import and save them "
                           "to rules/learned.rules? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        learn = answer in ("y", "yes")
    rules_path = organization_root(organization) / "rules" / "prosperity.rules"
    rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
        if rules_path.is_file() else parse_rules("")
    try:
        result = import_csv(args.file, jpath, rules,
                            write=args.write, learn_rules=learn)
    except ValueError as exc:
        raise AledgerError("bad-csv", redact(str(exc))) from exc
    except FileNotFoundError as exc:
        raise AledgerError("no-csv", redact(str(exc))) from exc
    for row in result["preview"]:
        dup = ", duplicate" if row["duplicate"] else ""
        print(f"{row['date']} {row['description'][:40]:40} "
              f"{row['amount']} -> {row['account']} "
              f"({row['source']}{dup})")
    print(f"{result['rows']} rows: {result['imported']} to import, "
          f"{result['skipped_duplicates']} duplicates skipped, "
          f"{result['uncategorised']} uncategorised")
    if args.write:
        if result["backup"]:
            print(f"backup: {result['backup']}")
        print(f"archived CSV to {result['archived_to']}")
    else:
        print("(preview only — nothing written; use --write to import)")
    if learn and result.get("learned_rules") \
            and "if " in result["learned_rules"]:
        out = organization_root(organization) / "rules" / "learned.rules"
        atomic_write(out, result["learned_rules"])
        print(f"learned rules written to {out} "
              f"(edit it by hand — it is plain text)")
    return 0


def _cmd_categorize(args) -> int:
    cat = Categoriser()
    c = cat.categorise(" ".join(args.description))
    print(f"{c.account} ({c.source}, confidence {c.confidence})")
    return 0


def _cmd_organizations(args) -> int:
    from .org import list_organizations
    ensure_layout()
    names = [m["id"] for m in list_organizations(data_root())]
    print("\n".join(names) if names else "(no organizations yet)")
    return 0


def _cmd_web(args) -> int:
    """--single-user (testing only): bypass user management + token
    auth — 'local' owns every org. Env ALEDGER_SINGLE_USER=1 does
    the same (used by Docker / bin/refresh.sh --single-user)."""
    import os
    from .web import run_server
    cfg = load_config()
    single = bool(getattr(args, "single_user", False)
                  or os.environ.get(
                      "ALEDGER_SINGLE_USER", "").lower()
                  in ("1", "true", "yes"))
    run_server(cfg["web"]["host"], args.port or cfg["web"]["port"],
               token_required=not (args.no_token or single),
               verbose=getattr(args, "verbose", False),
               single_user=True if single else None)
    return 0


def _build_parser() -> argparse.ArgumentParser:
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
    # Deprecated alias for `organizations` (pre-rename command name).
    sub.add_parser("households")
    for name in ("init", "quickstart", "budget", "rules", "remote", "org",
               "categories", "calendar", "classify", "forecast",
               "recategorize", "pipeline", "reconcile", "dedupe",
               "overlap", "merge", "preprocess", "latest",
               "journal-diff", "rules-diff", "ofx", "report", "chart",
               "tax-export", "burndown", "entry", "ai",
               "anomaly", "mcp-server"):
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
    cat = sub.add_parser("categorize")
    cat.add_argument("description", nargs="+")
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


@guard
def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(argv)
    if _v:
        set_verbose(True)
    # Passthrough commands own their parsers (initcmd / quickstart /
    # budget_cmd / rules_cmd / remote_cmd). Dispatch before argparse:
    # argparse cannot capture "--" options after a subcommand name.
    from .budget_cmd import main as _budget_main
    from .initcmd import main as _init_main
    from .org.cli import main as _org_main
    from .quickstart import main as _quickstart_main
    from .remote_cmd import main as _remote_main
    from .rules_cmd import main as _rules_main
    from .tui.calendar import main as _calendar_main
    from .tui.categories import main as _categories_main
    from .tui.classify import main as _classify_main
    from .forecast_cmd import main as _forecast_main
    from .recategorize_cmd import main as _recategorize_main
    from .pipeline.cli import main as _pipeline_main
    from .reports.cli import main as _reports_main
    from .entry.cli import main as _entry_main
    from .ai_surface.cli import main as _ai_main
    from .mcp.server import main as _mcp_main
    if argv:
        head, rest = argv[0], argv[1:]
        if head == "init":
            return _init_main(["init"] + rest)
        if head == "quickstart":
            return _quickstart_main(["quickstart"] + rest)
        if head == "budget":
            return _budget_main(rest)
        if head == "rules":
            return _rules_main(rest)
        if head == "remote":
            return _remote_main(rest)
        if head == "org":
            return _org_main(rest)
        if head == "categories":
            return _categories_main(rest)
        if head == "calendar":
            return _calendar_main(rest)
        if head == "classify":
            return _classify_main(rest)
        if head == "forecast":
            return _forecast_main(rest)
        if head == "recategorize":
            return _recategorize_main(rest)
        if head == "pipeline":
            return _pipeline_main(rest)
        if head in ("reconcile", "dedupe", "overlap", "merge",
                    "preprocess", "latest", "journal-diff",
                    "rules-diff", "ofx"):
            return _pipeline_main([head] + rest)
        if head in ("report", "chart", "tax-export", "burndown"):
            return _reports_main([head] + rest)
        if head == "entry":
            return _entry_main(rest)
        if head == "ai":
            return _ai_main(rest)
        if head == "anomaly":
            return _ai_main(["anomaly"] + rest)
        if head == "mcp-server":
            return _mcp_main(rest)
    args = _build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    if args.version:
        print(f"aledger {__version__}")
        return 0
    if args.install or args.uninstall:
        from .systemd import install, uninstall
        mode = "system" if args.system else "user"
        if args.install:
            install(mode, str(data_root()))
        else:
            uninstall(mode)
        return 0
    cmd = args.cmd or "status"
    if cmd == "households":
        # Deprecated alias for `organizations` (pre-rename name).
        if getattr(args, "verbose", False):
            print("deprecated: `aledger households` is deprecated; "
                  "use `aledger organizations` instead", file=sys.stderr)
        return _cmd_organizations(args)
    dispatch = {"status": _cmd_status, "doctor": _cmd_doctor,
                "check": _cmd_check, "import": _cmd_import,
                "categorize": _cmd_categorize,
                "organizations": _cmd_organizations, "web": _cmd_web}
    fn = dispatch.get(cmd)
    if fn is None:
        print(f"unknown command {cmd!r}", file=sys.stderr)
        return 1
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
