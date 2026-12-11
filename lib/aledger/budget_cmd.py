"""budget_cmd — `aledger budget init|show|rollover`. Wired into
cli.py by the coordinator; this module owns the subcommand, not
the top dispatch.

Purpose: generate a budget from actuals, show budgeted vs actual,
  and roll one month's budget entries over to a new month.
Inputs: organization journal under $ALEDGER_DATA, fuzzy date references.
Outputs: budget text on stdout (or a file with --write); a table;
  rollover writes budget-YYYY-MM.journal (or reports with --json /
  --dry-run).
Invariants:
  - Never edits the main journal; --write only touches
    organizations/<id>/journal/budget-<period>.journal (with a .bak
    backup of any existing file).
  - rollover: creating a new month's file needs no --yes; --yes is
    the overwrite consent for an existing budget-YYYY-MM.journal
    (timestamped backup kept, atomic write). Source is
    budget-<from>.journal, else the recurring budget-monthly.journal.
  - Money is Decimal; no float.
  - Missing journal -> "No journal data found" + the init/quickstart
    hint, exit code 1.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import date

from .budget import (PERIODS, budget_from_actuals, recommend_period,
                     rollover_budget, show_budget, write_budget_file)
from .core.errors import (AledgerError, guard, is_verbose,
                              set_verbose, timed)
from .core.fuzzy_dates import parse_fuzzy_range
from .core.logging import redact
from .core.paths import organization_root, journal_file
from .journal import parse_file

__all__ = ["main"]

_NO_JOURNAL_HINT = ("No journal data found\n"
                    "Get started with: aledger init --example\n"
                    "  or import a bank CSV: aledger quickstart FILE.csv")


def _organization(args) -> str:
    from .org import resolve_organization
    return resolve_organization(args)


def _bold(text: str) -> str:
    """Bold when colour is allowed: TTY stdout and NO_COLOR unset."""
    if sys.stdout.isatty() and "NO_COLOR" not in os.environ:
        return f"\033[1m{text}\033[0m"
    return text


def _cmd_init(args) -> int:
    if args.write:
        from .org import require_writable
        try:
            require_writable(_organization(args))
        except ValueError as exc:
            raise AledgerError("archived", redact(str(exc))) from exc
    try:
        start, end = parse_fuzzy_range(args.from_date, args.to_date)
    except ValueError as exc:
        raise AledgerError("bad-date", redact(str(exc))) from exc
    path = journal_file(_organization(args))
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    txns = parse_file(path)
    period = args.period
    if period == "auto":
        period, _ = recommend_period(start, end)
    text = budget_from_actuals(txns, start, end, period=period)
    if not args.write:
        print(text, end="")
        return 0
    out = organization_root(_organization(args)) / "journal" \
        / f"budget-{period}.journal"
    if out.is_file():
        shutil.copy2(out, out.with_suffix(out.suffix + ".bak"))
        print(f"backed up existing budget to {out}.bak")
    write_budget_file(out, text)
    print(f"wrote {out}")
    return 0


def _cmd_show(args) -> int:
    path = journal_file(_organization(args))
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    month = args.month
    if month is None:
        today = date.today()
        month = f"{today.year:04d}-{today.month:02d}"
    try:
        result = show_budget(path, month=month)
    except ValueError as exc:
        raise AledgerError("bad-date", redact(str(exc))) from exc
    if result["budget_path"] is None:
        print(f"No budget file found for organization {_organization(args)}.")
        print("Generate one with:")
        print("  aledger budget init --from \"last 6 months\" "
              "--to today --period auto --write")
        return 1
    print(f"Budget vs actual — {result['month']} "
          f"({result['start']} to {result['end']})")
    print(f"{'account':<38} {'budgeted':>12} {'actual':>12} {'diff':>12}")
    for line in result["lines"]:
        print(f"{line['account']:<38} {str(line['budgeted']):>12} "
              f"{str(line['actual']):>12} {str(line['diff']):>12}")
    totals = result["totals"]
    print(f"{'TOTAL':<38} {str(totals['budgeted']):>12} "
          f"{str(totals['actual']):>12} {str(totals['diff']):>12}")
    return 0


def _cmd_rollover(args) -> int:
    organization = _organization(args)
    if not args.dry_run:
        from .org import require_writable
        try:
            require_writable(organization)
        except ValueError as exc:
            raise AledgerError("archived", redact(str(exc))) from exc
    journal_dir = organization_root(organization) / "journal"
    try:
        result = rollover_budget(journal_dir, args.from_month,
                                 args.to_month, overwrite=args.yes,
                                 dry_run=args.dry_run)
    except FileExistsError as exc:
        raise AledgerError(
            "bad-input", redact(str(exc)),
            hint="re-run with --yes to overwrite (backup kept)") from exc
    except FileNotFoundError as exc:
        raise AledgerError(
            "not-found", redact(str(exc)),
            hint="generate one first: aledger budget init "
                 "--from \"last 6 months\" --to today --write") from exc
    except ValueError as exc:
        raise AledgerError("bad-date", redact(str(exc))) from exc
    result = {"organization": organization, **result}
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    verb = "would copy" if args.dry_run else "copied"
    print(_bold(f"Budget rollover {result['from']} -> {result['to']}"))
    print(f"{verb} {result['entries']} entries")
    print(f"source: {result['source']}")
    print(f"target: {result['target']}")
    if result["backup"]:
        print(f"backup: {result['backup']}")
    if args.dry_run and result["overwritten"] and not args.yes:
        print("target exists: re-run with --yes to overwrite it")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    from .org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger budget")
    p.add_argument("--verbose", action="store_true",
                   help="show deprecation notes for --household")
    sub = p.add_subparsers(dest="cmd", required=True)
    init = sub.add_parser("init", help="generate a budget from actuals")
    init.add_argument("--from", dest="from_date", required=True,
                      help="fuzzy start date, e.g. 'last 6 months'")
    init.add_argument("--to", dest="to_date", required=True,
                      help="fuzzy end date, e.g. 'today'")
    init.add_argument("--period", default="auto",
                      choices=[*PERIODS, "auto"])
    add_organization_argument(init)
    init.add_argument("--write", action="store_true",
                      help="write organizations/<id>/journal/"
                           "budget-<period>.journal (default: stdout)")
    show = sub.add_parser("show", help="budgeted vs actual for a month")
    show.add_argument("--month", help="YYYY-MM (default: current month)")
    add_organization_argument(show)
    roll = sub.add_parser(
        "rollover",
        help="copy a month's budget entries to a new month "
             "(budget-YYYY-MM.journal)")
    roll.add_argument("--from", dest="from_month", required=True,
                      help="source month YYYY-MM")
    roll.add_argument("--to", dest="to_month", required=True,
                      help="target month YYYY-MM")
    roll.add_argument("--yes", action="store_true",
                      help="overwrite an existing target budget "
                           "(backup kept); not needed for a new month")
    roll.add_argument("--dry-run", action="store_true",
                      help="report what would happen; write nothing")
    roll.add_argument("--json", action="store_true",
                      help="JSON output")
    add_organization_argument(roll)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger budget ...`. Returns an exit code."""
    from .core.errors import extract_verbose
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    if args.cmd == "init":
        return _cmd_init(args)
    if args.cmd == "rollover":
        return _cmd_rollover(args)
    return _cmd_show(args)


if __name__ == "__main__":
    sys.exit(main())
