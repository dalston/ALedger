"""cli — `aledger` entry point. Thin dispatch; logic lives in packages.

Commands: status, doctor, check, init, quickstart, import,
categorize, rules, budget, forecast, remote, web, organizations,
accounts (legacy categories), calendar, classify,
--install / --uninstall, --version. See `aledger --help` and
docs/vibe-coding.md for the full list.
Env: ALEDGER_DATA (default $HOME/.aledger), ALEDGER_WEB_TOKEN.
Missing journal? Every journal command prints the exact
`aledger init --example` / `aledger quickstart FILE.csv` command.
"""
from __future__ import annotations

from .cli_helpers import organization_arg

import argparse
import json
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


def _cmd_status(args) -> int:
    from .initcmd import status as _init_status
    cfg = load_config()
    if getattr(args, "json", False):
        org = organization_arg(args)
        jpath = journal_file(org)
        from .services.journal_health import journal_health
        verdict = journal_health(org)
        print(json.dumps({"version": __version__, "organization": org,
            "data_root": str(data_root()), "journal": str(jpath),
            "journal_exists": jpath.is_file(),
            "journal_ok": verdict["journal_ok"],
            "journal_error": verdict["journal_error"],
            "next_command": verdict["next_command"],
            "transactions": verdict["transactions"],
            "ollama_endpoint": cfg["ollama"]["endpoint"], "ollama_model": cfg["ollama"]["model"],
            "ai_endpoints": __import__("aledger.services.ai_endpoints", fromlist=["public_endpoints"]).public_endpoints(cfg)["endpoints"],
            "ollama": __import__("aledger.services.ollama_health", fromlist=["ollama_health"]).ollama_health(cfg),
            "hledger": shutil.which("hledger"),
            "config_errors": cfg.get("errors") or []}, indent=2))
        return 0
    print(f"aledger {__version__}")
    _init_status(data_root(), organization_arg(args))
    _migration_offer()
    from .services.ollama_health import ollama_health
    health = ollama_health(cfg)
    suffix = ("" if health["model"] in health["message"]
              else f" (model {health['model']})")
    print(f"ollama:    {health['message']}{suffix}")
    for entry in health.get("endpoints") or []:
        print(f"           {entry['role']}: {entry['name']} "
              f"{entry['endpoint']} model "
              f"{entry['model'] or '(choose in Settings -> AI)'}"
              f"{'' if entry['enabled'] else ' [disabled]'}")
    if health["hint"]: print(f"           hint: {health['hint']}")
    print(f"hledger:   {shutil.which('hledger') or '(not found; optional)'}")
    if cfg.get("errors"):
        print("config errors:"); [print(f"  - {e}") for e in cfg["errors"]]
    return 0


def _cmd_doctor(args) -> int:
    # Package self-check (core.doctor): every subpackage found/missing,
    # which `aledger` copy Python is using, git tracked hint.
    from .core.doctor import main as _doctor_main
    rc = _doctor_main([])
    cfg = load_config()
    print("--- environment ---")
    print(f"hledger:   {shutil.which('hledger') or '(not found; optional)'}")
    from .services.ollama_health import ollama_health
    health = ollama_health(cfg)
    print(f"ollama:    {health['message']} (model {health['model']}; fallback {health['fallback_model']}{' present' if health['fallback_present'] else ''})")
    for entry in health.get("endpoints") or []:
        print(f"           {entry['role']}: {entry['name']} "
              f"{entry['endpoint']} model "
              f"{entry['model'] or '(choose in Settings -> AI)'}"
              f"{'' if entry['enabled'] else ' [disabled]'}")
    if health["models"]: print(f"           models: {', '.join(health['models'])}")
    if health["hint"]: print(f"           hint: {health['hint']}")
    from .services.journal_health import journal_health
    verdict = journal_health(organization_arg(args))
    if verdict["journal_ok"]:
        print(f"journal:   {verdict['transactions']} transactions "
              f"({verdict['journal']})")
    else:
        err = verdict["journal_error"]
        print(f"journal:   DEGRADED [{err['error']}] {err['message']}")
        print(f"           hint: {err['hint']}")
        if verdict["next_command"]:
            print(f"           next: {verdict['next_command']}")
    _migration_offer()
    return rc


def _cmd_check(args) -> int:
    organization = organization_arg(args)
    path = journal_file(organization)
    _verbose_context("check", organization)
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    with timed(f"check {organization}"):
        txns = parse_file(path)  # raises JournalError if unbalanced
    if getattr(args, "json", False):
        print(json.dumps({"organization": organization,
                          "journal": str(path),
                          "transactions": len(txns),
                          "balanced": True}, indent=2))
    else:
        print(f"OK: {len(txns)} transactions, all balanced ({path})")
    return 0


def _cmd_balance(args) -> int:
    from .services.accounts import balances
    org = organization_arg(args)
    data = balances(org, getattr(args, "account", "") or "")
    if getattr(args, "json", False):
        print(json.dumps({"organization": org, "balances": data},
                         indent=2, sort_keys=True))
    else:
        for acct in sorted(data):
            for commodity in sorted(data[acct]):
                print(f"{acct:40} {data[acct][commodity]:>14} {commodity}")
        if not data:
            print("(no balances — journal missing or empty)")
    return 0


def _cmd_import(args) -> int:
    organization = organization_arg(args)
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
    chooser = None
    if getattr(args, "conflict_ui", "text") == "tui" and args.write:
        from .tui.import_conflicts import choose_conflicts_tui
        chooser = choose_conflicts_tui
    from .csv_import.cli_flags import run_import
    return run_import(args, organization, jpath, rules, learn,
                      chooser=chooser)


def _cmd_categorize(args) -> int:
    if getattr(args, "ai", False):
        from .ai.suggest import SuggestError, run_suggest_cli
        try:
            return run_suggest_cli(
                " ".join(args.description),
                organization=organization_arg(args),
                candidates=args.candidate or None,
                allow_new=args.allow_new, json_out=args.json)
        except SuggestError as exc:
            code = {"ollama-model-missing": "ollama-model",
                    "bad-input": "bad-input"}.get(exc.code, "ollama")
            raise AledgerError(code, exc.message,
                               hint=exc.hint) from exc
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
    from .cli_dispatch import build_parser
    return build_parser()


@guard
def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(argv)
    if _v:
        set_verbose(True)
    from .cli_dispatch import try_dispatch
    rc = try_dispatch(argv)
    if rc is not None:
        return rc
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
                "organizations": _cmd_organizations, "web": _cmd_web,
                "balance": _cmd_balance}
    fn = dispatch.get(cmd)
    if fn is None:
        print(f"unknown command {cmd!r}", file=sys.stderr)
        return 1
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
