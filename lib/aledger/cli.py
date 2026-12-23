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
        print(json.dumps({"version": __version__, "organization": org,
            "data_root": str(data_root()), "journal": str(jpath),
            "journal_exists": jpath.is_file(),
            "transactions": len(parse_file(jpath)) if jpath.is_file() else 0,
            "ollama_endpoint": cfg["ollama"]["endpoint"], "ollama_model": cfg["ollama"]["model"],
            "ollama": __import__("aledger.services.ollama_health", fromlist=["ollama_health"]).ollama_health(cfg),
            "hledger": shutil.which("hledger"),
            "config_errors": cfg.get("errors") or []}, indent=2))
        return 0
    print(f"aledger {__version__}")
    _init_status(data_root(), organization_arg(args))
    _migration_offer()
    from .services.ollama_health import ollama_health
    health = ollama_health(cfg)
    print(f"ollama:    {health['message']}")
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
    print(f"ollama:    {health['message']} (fallback {health['fallback_model']}{' present' if health['fallback_present'] else ''})")
    if health["models"]: print(f"           models: {', '.join(health['models'])}")
    if health["hint"]: print(f"           hint: {health['hint']}")
    jpath = journal_file(organization_arg(args))
    if jpath.is_file():
        try:
            print(f"journal:   {len(parse_file(jpath))} transactions ({jpath})")
        except Exception as exc:  # noqa: BLE001 — doctor must not crash
            print(f"journal:   UNREADABLE: {exc}")
    else:
        print(f"journal:   missing ({jpath})")
        print(_NO_JOURNAL_HINT)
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
    from .csv_import.cli_flags import mapping_from_args
    try:
        result = import_csv(
            args.file, jpath, rules, write=args.write,
            learn_rules=learn, mapping=mapping_from_args(args),
            date_format=getattr(args, "date_format", None),
            bank_account=getattr(args, "bank_account", None) or "assets:bank:checking")
    except ValueError as exc:
        raise AledgerError("bad-csv", redact(str(exc))) from exc
    except FileNotFoundError as exc:
        raise AledgerError("no-csv", redact(str(exc))) from exc
    if getattr(args, "ai_suggest", False) and not args.write:
        from .csv_import.cli_flags import annotate_preview_ai
        annotate_preview_ai(organization, result["preview"])
    for row in result["preview"]:
        dup = ", duplicate" if row["duplicate"] else ""
        ai = (f" [AI suggestion: {row['ai_suggestion']}]"
              if row.get("ai_suggestion") else "")
        print(f"{row['date']} {row['description'][:40]:40} "
              f"{row['amount']} -> {row['account']} "
              f"({row['source']}{dup}){ai}")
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
