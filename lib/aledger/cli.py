"""cli — `aledger` entry point. Thin dispatch; logic lives in packages.

Commands: status, doctor, check, init, quickstart, import,
categorize, rules, budget, forecast, remote, web, households,
--install / --uninstall, --version. See `aledger --help`.
Env: ALEDGER_DATA (default $HOME/.aledger), ALEDGER_WEB_TOKEN.
Errors: `aledger: <code>: <message> (hint: <fix>)`, exit 1 (2 for
usage) — see core.errors. Verbose: `-v`/`--verbose` (or
ALEDGER_VERBOSE=1) adds paths, config/token sources (never the
token value), timings, and tracebacks. Non-verbose stays terse.
"""
from __future__ import annotations

import argparse
import shutil
import sys

from .core.atomic import atomic_write


# Error handling itself must import first, on its own: if a later
# subpackage import fails, report_missing_package has to be bound
# already (the original bug this block guards against).
try:
    from .core.errors import (AledgerError, extract_verbose, guard,
                              is_verbose, report_missing_package,
                              set_verbose, timed, vlog)
    from .core.logging import import_summary, redact
except (ModuleNotFoundError, ImportError) as exc:
    print(f"aledger: broken-install: cannot import aledger.core: {exc}",
          file=sys.stderr)
    raise SystemExit(1)

try:
    from . import __version__
    from .ai import OllamaClient, OllamaError, OllamaUnreachable
    from .categorize import Categoriser
    from .core.config import load_config, web_token_source
    from .core.paths import (config_file, data_root, ensure_household,
                             ensure_layout, household_root, journal_file)
    from .csv_import import import_csv
    from .journal import JournalError, parse_file
    from .rules import parse_rules
except (ModuleNotFoundError, ImportError) as exc:
    report_missing_package(exc)
    raise SystemExit(1)

__all__ = ["main"]

_NO_JOURNAL_HINT = ("Get started with: aledger init --example\n"
                    "  or import a bank CSV: "
                    "aledger quickstart FILE.csv")


def _verbose_context(cmd: str, household: str | None = None) -> None:
    """Verbose-only context: resolved paths, config source, token
    source (never the token value)."""
    if not is_verbose():
        return
    cfg = config_file()
    vlog(f"command: {cmd} | data_root: {data_root()} | "
         f"config: {cfg if cfg.is_file() else '(defaults, no file)'} | "
         f"token source: {web_token_source()}")
    if household:
        vlog(f"household: {household} | journal: {journal_file(household)}")


def _household(args) -> str:
    cfg = load_config()
    return args.household or cfg["households"]["default"]


def _cmd_status(args) -> int:
    from .initcmd import status as _init_status
    cfg = load_config()
    _verbose_context("status", _household(args))
    print(f"aledger {__version__}")
    _init_status(data_root(), _household(args))
    print(f"ollama:    {cfg['ollama']['endpoint']} "
          f"model={cfg['ollama']['model']}")
    print(f"hledger:   {shutil.which('hledger') or '(not found)'}")
    if cfg.get("errors"):
        print("config errors:")
        for e in cfg["errors"]:
            print(f"  - {redact(e)}")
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
            print(f"journal:   UNREADABLE: {redact(str(exc))}")
    else:
        print(f"journal:   missing ({jpath})")
        print(_NO_JOURNAL_HINT)
    return rc


def _cmd_check(args) -> int:
    path = journal_file(_household(args))
    _verbose_context("check", _household(args))
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    txns = parse_file(path)  # JournalError -> bad-journal via guard
    print(f"OK: {len(txns)} transactions, all balanced ({path})")
    return 0


def _cmd_import(args) -> int:
    household = _household(args)
    jpath = journal_file(household)
    _verbose_context("import", household)
    if not jpath.is_file():
        raise AledgerError("no-journal", f"no journal at {jpath}")
    learn = args.learn_rules
    if args.write and not learn and sys.stdin.isatty():
        try:
            answer = input("Learn rules from this import and save them "
                           "to rules/learned.rules? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        learn = answer in ("y", "yes")
    rules_path = household_root(household) / "rules" / "prosperity.rules"
    try:
        rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
            if rules_path.is_file() else parse_rules("")
    except ValueError as exc:
        raise AledgerError("bad-rules", redact(str(exc))) from exc
    try:
        with timed(f"import {args.file}"):
            result = import_csv(args.file, jpath, rules,
                                write=args.write, learn_rules=learn)
    except JournalError as exc:
        raise AledgerError("bad-journal", str(exc)) from exc
    except FileNotFoundError as exc:
        raise AledgerError("no-csv", redact(str(exc))) from exc
    except ValueError as exc:
        raise AledgerError("bad-csv", redact(str(exc))) from exc
    for row in result["preview"]:
        dup = ", duplicate" if row["duplicate"] else ""
        print(f"{row['date']} {row['description'][:40]:40} "
              f"{row['amount']} -> {row['account']} "
              f"({row['source']}{dup})")
    print(import_summary(result["rows"], result["imported"],
                         result["skipped_duplicates"],
                         result["uncategorised"]))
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
    _verbose_context("web")
    vlog(f"web: host={cfg['web']['host']} "
         f"port={args.port or cfg['web']['port']} "
         f"token_required={not args.no_token} "
         f"token source: {web_token_source()}")
    run_server(cfg["web"]["host"], args.port or cfg["web"]["port"],
               token_required=not args.no_token)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aledger")
    p.add_argument("--version", action="store_true")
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


@guard
def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    # Global -v/--verbose may appear before or after the subcommand
    # (``aledger --verbose <cmd>`` or ``aledger <cmd> --verbose``):
    # strip it here so every subcommand parser sees clean argv.
    flag_verbose, argv = extract_verbose(list(argv))
    if flag_verbose:
        set_verbose(True)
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
        if head == "init": return _init_main(["init"] + rest)
        if head == "quickstart": return _quickstart_main(["quickstart"] + rest)
        if head == "budget": return _budget_main(rest)
        if head == "rules": return _rules_main(rest)
        if head == "remote": return _remote_main(rest)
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
        raise AledgerError("usage", f"unknown command {cmd!r}")
    with timed(f"aledger {cmd}"):
        return fn(args)


if __name__ == "__main__":
    sys.exit(main())
