"""budget_cmd — `aledger budget init|show`. Wired into cli.py by the
coordinator; this module owns the subcommand, not the top dispatch.

Purpose: generate a budget from actuals, and show budgeted vs actual.
Inputs: organization journal under $ALEDGER_DATA, fuzzy date references.
Outputs: budget text on stdout (or a file with --write); a table.
Invariants:
  - Never edits the main journal; --write only touches
    organizations/<id>/journal/budget-<period>.journal (with a .bak
    backup of any existing file).
  - Money is Decimal; no float.
  - Missing journal -> "No journal data found" + the init/quickstart
    hint, exit code 1.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date

from .budget import (PERIODS, budget_from_actuals, recommend_period,
                     show_budget, write_budget_file)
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
    return _cmd_show(args)


if __name__ == "__main__":
    sys.exit(main())
