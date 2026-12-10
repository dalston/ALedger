"""cli — `aledger` entry point. Thin dispatch; logic lives in packages.

Commands:
  aledger status [--household H]   config, data root, journal, Ollama
  aledger doctor                   checks: hledger present, Ollama, journal
  aledger check [--household H]    parse + balance-check the journal
  aledger import FILE [--household H]  Prosperity CSV -> journal preview
  aledger categorize DESC          rules/heuristics account for a description
  aledger budget [--household H] [--month YYYY-MM]
  aledger forecast [--household H]
  aledger web [--port N] [--no-token]
  aledger households               list households under $ALEDGER_DATA
  aledger --install [--system]     install systemd unit (NOT enabled)
  aledger --uninstall [--system]   remove systemd unit
  aledger --version
Env: ALEDGER_DATA (default $HOME/.aledger), ALEDGER_WEB_TOKEN, LEDGER_FILE.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date
from pathlib import Path

from . import __version__
from .ai import OllamaClient, OllamaError, OllamaUnreachable
from .categorize import Categoriser
from .core.config import load_config, web_token
from .core.paths import (data_root, ensure_household, ensure_layout,
                         household_root, journal_file)
from .csv_import import parse_prosperity
from .journal import parse_file
from .rules import parse_rules

__all__ = ["main"]


def _household(args) -> str:
    cfg = load_config()
    return args.household or cfg["households"]["default"]


def _cmd_status(args) -> int:
    cfg = load_config()
    print(f"aledger {__version__}")
    print(f"data_root: {data_root()}")
    print(f"household: {_household(args)}")
    print(f"journal:   {journal_file(_household(args))}")
    print(f"ollama:    {cfg['ollama']['endpoint']} "
          f"model={cfg['ollama']['model']}")
    print(f"hledger:   {shutil.which('hledger') or '(not found)'}")
    if cfg.get("errors"):
        print("config errors:")
        for e in cfg["errors"]:
            print(f"  - {e}")
    return 0


def _cmd_doctor(args) -> int:
    ok = True
    print("hledger:", shutil.which("hledger") or "MISSING (install hledger)")
    if not shutil.which("hledger"):
        ok = False
    cfg = load_config()
    client = OllamaClient(cfg["ollama"]["endpoint"],
                          cfg["ollama"]["model"],
                          cfg["ollama"]["timeout"])
    try:
        models = client.list_models()
        print(f"ollama: up, models={models or '(none pulled)'}")
        if cfg["ollama"]["model"] not in models:
            print(f"  model {cfg['ollama']['model']!r} not pulled: "
                  f"ollama pull {cfg['ollama']['model']}")
    except OllamaUnreachable as exc:
        print(f"ollama: DOWN — {exc}")
        print("  AI is optional; rules/heuristics still work.")
    except OllamaError as exc:
        print(f"ollama: error — {exc}")
    path = journal_file(_household(args))
    print(f"journal: {'found' if path.is_file() else 'MISSING'} {path}")
    if not path.is_file():
        ok = False
    return 0 if ok else 1


def _cmd_check(args) -> int:
    path = journal_file(_household(args))
    if not path.is_file():
        print(f"no journal at {path}", file=sys.stderr)
        return 1
    txns = parse_file(path)  # raises JournalError if unbalanced
    print(f"OK: {len(txns)} transactions, all balanced ({path})")
    return 0


def _cmd_import(args) -> int:
    rows = parse_prosperity(args.file)
    rules_path = household_root(_household(args)) / "rules" / "prosperity.rules"
    rules = parse_rules(rules_path.read_text()) if rules_path.is_file() \
        else parse_rules("")
    cat = Categoriser(rules)
    for row in rows:
        c = cat.categorise(row.description)
        print(f"{row.date} {row.description[:40]:40} "
              f"{row.amount} -> {c.account} ({c.source}, {c.confidence})")
    print(f"{len(rows)} rows (preview only — nothing written; "
          f"use --write in a later step)")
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
    imp = sub.add_parser("import")
    imp.add_argument("file")
    imp.add_argument("--household")
    cat = sub.add_parser("categorize")
    cat.add_argument("description", nargs="+")
    sub.add_parser("budget").add_argument("--household")
    sub.add_parser("forecast").add_argument("--household")
    web = sub.add_parser("web")
    web.add_argument("--port", type=int)
    web.add_argument("--no-token", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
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
    if cmd in ("budget", "forecast"):
        print(f"{cmd}: see docs — use the journal + hledger for now; "
              f"CLI report lands in the next slice.")
        return 0
    fn = dispatch.get(cmd)
    if fn is None:
        print(f"unknown command {cmd!r}", file=sys.stderr)
        return 1
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
