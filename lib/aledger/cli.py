"""cli — `aledger` entry point. Thin dispatch; logic lives in packages.

Commands: status, doctor, check, init, quickstart, import,
categorize, rules, budget, forecast, remote, web, households,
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


def _report_missing_package(exc: Exception) -> None:
    """Actionable error when an `aledger` subpackage cannot be imported.

    Happens on a partial checkout (e.g. lib/aledger/rules/ was never
    committed because .gitignore hid it). Prints where the `aledger`
    package actually came from so the fix is obvious.
    """
    try:
        import aledger as _pkg
        pkg_file = getattr(_pkg, "__file__", None) or "not found"
    except Exception:
        pkg_file = "not found"
    provider = "(none)"
    if pkg_file != "not found":
        target = Path(pkg_file).resolve()
        for entry in sys.path:
            if not entry:
                continue
            cand = Path(entry) / "aledger" / "__init__.py"
            if cand.exists() and cand.resolve() == target:
                provider = entry
                break
    print(f"aledger: cannot import subpackage: {exc}", file=sys.stderr)
    print(f"aledger package: {pkg_file}", file=sys.stderr)
    print(f"PYTHONPATH: {os.environ.get('PYTHONPATH', '(unset)')}",
          file=sys.stderr)
    print(f"sys.path entry that supplied it: {provider}", file=sys.stderr)
    print("hint: this usually means the checkout is missing a package "
          "directory (e.g. lib/aledger/rules/). Fix:", file=sys.stderr)
    print("  git fetch origin && git checkout "
          "overhaul/vibe-coding-architecture && git pull",
          file=sys.stderr)
    print("  ls lib/aledger/rules/", file=sys.stderr)
    print("  git ls-files lib/aledger/rules/", file=sys.stderr)


try:
    from . import __version__
    from .ai import OllamaClient, OllamaError, OllamaUnreachable
    from .categorize import Categoriser
    from .core.config import load_config, web_token
    from .core.paths import (data_root, ensure_household, ensure_layout,
                             household_root, journal_file)
    from .csv_import import import_csv
    from .journal import parse_file
    from .rules import parse_rules
except (ModuleNotFoundError, ImportError) as exc:
    _report_missing_package(exc)
    raise SystemExit(1)

__all__ = ["main"]

_NO_JOURNAL_HINT = ("Get started with: aledger init --example\n"
                    "  or import a bank CSV: "
                    "aledger quickstart FILE.csv")


def _household(args) -> str:
    cfg = load_config()
    return args.household or cfg["households"]["default"]


def _cmd_status(args) -> int:
    from .initcmd import status as _init_status
    cfg = load_config()
    print(f"aledger {__version__}")
    _init_status(data_root(), _household(args))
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
    jpath = journal_file(_household(args))
    if jpath.is_file():
        try:
            print(f"journal:   {len(parse_file(jpath))} transactions "
                  f"({jpath})")
        except Exception as exc:  # noqa: BLE001 — doctor must not crash
            print(f"journal:   UNREADABLE: {exc}")
    else:
        print(f"journal:   missing ({jpath})")
        print(_NO_JOURNAL_HINT)
    return rc


def _cmd_check(args) -> int:
    path = journal_file(_household(args))
    if not path.is_file():
        print(f"no journal at {path}", file=sys.stderr)
        print(_NO_JOURNAL_HINT, file=sys.stderr)
        return 1
    txns = parse_file(path)  # raises JournalError if unbalanced
    print(f"OK: {len(txns)} transactions, all balanced ({path})")
    return 0


def _cmd_import(args) -> int:
    household = _household(args)
    jpath = journal_file(household)
    if not jpath.is_file():
        print(f"no journal at {jpath}", file=sys.stderr)
        print(_NO_JOURNAL_HINT, file=sys.stderr)
        return 1
    learn = args.learn_rules
    if args.write and not learn and sys.stdin.isatty():
        try:
            answer = input("Learn rules from this import and save them "
                           "to rules/learned.rules? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        learn = answer in ("y", "yes")
    rules_path = household_root(household) / "rules" / "prosperity.rules"
    rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
        if rules_path.is_file() else parse_rules("")
    try:
        result = import_csv(args.file, jpath, rules,
                            write=args.write, learn_rules=learn)
    except ValueError as exc:
        print(f"import: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"import: {exc}", file=sys.stderr)
        return 1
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
        out = household_root(household) / "rules" / "learned.rules"
        atomic_write(out, result["learned_rules"])
        print(f"learned rules written to {out} "
              f"(edit it by hand — it is plain text)")
    return 0


def _cmd_categorize(args) -> int:
    cat = Categoriser()
    c = cat.categorise(" ".join(args.description))
    print(f"{c.account} ({c.source}, confidence {c.confidence})")
    return 0


def _cmd_households(args) -> int:
    ensure_layout()
    base = data_root() / "households"
    names = sorted(p.name for p in base.iterdir() if p.is_dir()) \
        if base.is_dir() else []
    print("\n".join(names) if names else "(no households yet)")
    return 0


def _cmd_web(args) -> int:
    from .web import run_server
    cfg = load_config()
    run_server(cfg["web"]["host"], args.port or cfg["web"]["port"],
               token_required=not args.no_token)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aledger")
    p.add_argument("--version", action="store_true")
    p.add_argument("--install", action="store_true",
                   help="install systemd unit (does NOT enable on boot)")
    p.add_argument("--uninstall", action="store_true",
                   help="remove systemd unit")
    p.add_argument("--system", action="store_true",
                   help="system systemd unit (default: user)")
    sub = p.add_subparsers(dest="cmd")
    for name in ("status", "doctor", "check", "households"):
        sp = sub.add_parser(name)
        sp.add_argument("--household")
    for name in ("init", "quickstart", "budget", "rules", "remote"):
        # Listed for --help only. These commands are dispatched manually
        # in main() before argparse runs: argparse's REMAINDER cannot
        # capture leading "--" options after a subcommand name, so the
        # subcommand modules own their own parsers (see _passthrough).
        sub.add_parser(name)
    imp = sub.add_parser("import")
    imp.add_argument("file")
    imp.add_argument("--household")
    imp.add_argument("--write", action="store_true",
                     help="write to the journal (default: preview only)")
    imp.add_argument("--learn-rules", action="store_true",
                     help="learn rules from this import and save them "
                          "to rules/learned.rules (explicit permission)")
    cat = sub.add_parser("categorize")
    cat.add_argument("description", nargs="+")
    sub.add_parser("forecast").add_argument("--household")
    web = sub.add_parser("web")
    web.add_argument("--port", type=int)
    web.add_argument("--no-token", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    # Passthrough commands own their parsers (initcmd / quickstart /
    # budget_cmd / rules_cmd / remote_cmd). Dispatch before argparse:
    # argparse cannot capture "--" options after a subcommand name.
    from .budget_cmd import main as _budget_main
    from .initcmd import main as _init_main
    from .quickstart import main as _quickstart_main
    from .remote_cmd import main as _remote_main
    from .rules_cmd import main as _rules_main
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
    args = _build_parser().parse_args(argv)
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
    dispatch = {"status": _cmd_status, "doctor": _cmd_doctor,
                "check": _cmd_check, "import": _cmd_import,
                "categorize": _cmd_categorize,
                "households": _cmd_households, "web": _cmd_web}
    if cmd == "forecast":
        print("forecast: see docs — use the journal + hledger for now; "
              "CLI report lands in the next slice.")
        return 0
    fn = dispatch.get(cmd)
    if fn is None:
        print(f"unknown command {cmd!r}", file=sys.stderr)
        return 1
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
