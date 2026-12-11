"""reports.cli — `aledger report|chart|tax-export|burndown`.

Purpose: subcommand front end for the reports package. Wired into
  the top-level cli.py by the coordinator, which passes the
  subcommand name through: main(["report", "--month", "2026-01"]).
Inputs: --organization (default: configured default; deprecated
  --household alias via org.flags), period/format flags, --out.
Outputs: report/chart/tax/burndown text on stdout, or atomically
  to --out (0600; "wrote <path>" on stderr so stdout stays clean
  for piping into a spreadsheet).
Invariants:
  - Read-only over the journal; never edits it.
  - Terminal colour only on a TTY with NO_COLOR unset and
    TERM != dumb, and never into --out. ASCII bars with --ascii
    or a non-UTF-8 stdout encoding.
  - Missing journal -> coded no-journal error, exit 1; bad
    month/year -> bad-date, exit 2 (core.errors.guard).
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from ..budget import parse_budget
from ..core.atomic import atomic_write
from ..core.errors import AledgerError, guard, set_verbose
from ..core.paths import journal_file
from ..journal import parse_file
from .compute import (build_report, budget_monthly_totals, burndown,
                      monthly_summaries, month_bounds, parse_month,
                      year_bounds)
from .render import (render_burndown, render_report,
                     render_svg_chart, render_terminal_chart)
from .tax import render_tax, tax_totals

__all__ = ["main"]


def _organization(args) -> str:
    from ..org import resolve_organization
    return resolve_organization(args)


def _load(args):
    """(organization, journal_path, transactions) or AledgerError."""
    org = _organization(args)
    try:
        path = journal_file(org)
    except ValueError as exc:
        raise AledgerError("bad-organization", str(exc)) from exc
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    return org, path, parse_file(path)


def _load_budget_lines(journal_path: Path) -> list:
    """budget-*.journal beside the journal, preferring
    budget-monthly.journal (same discovery as budget.show_budget)."""
    monthly = journal_path.parent / "budget-monthly.journal"
    candidates = sorted(journal_path.parent.glob("budget-*.journal"))
    budget_path = monthly if monthly.is_file() else (
        candidates[0] if candidates else None)
    if budget_path is None:
        return []
    return parse_budget(budget_path.read_text(encoding="utf-8"))


def _emit(text: str, out: str | None) -> int:
    if out:
        atomic_write(Path(out), text)
        print(f"wrote {out}", file=sys.stderr)
    else:
        sys.stdout.write(text if text.endswith("\n")
                         else text + "\n")
    return 0


def _month_arg(text: str | None) -> tuple[str, date, date]:
    """(label, start, end) for --month, defaulting to this month."""
    if text is None:
        today = date.today()
        text = f"{today.year:04d}-{today.month:02d}"
    try:
        year, month = parse_month(text)
    except ValueError as exc:
        raise AledgerError("bad-date", str(exc),
                           hint="use --month YYYY-MM") from exc
    start, end = month_bounds(year, month)
    return text, start, end


def _cmd_report(args) -> int:
    _org, _path, txns = _load(args)
    if args.year is not None:
        try:
            start, end = year_bounds(args.year)
        except ValueError as exc:
            raise AledgerError("bad-date", str(exc),
                               hint="use --year YYYY") from exc
        report = build_report(txns, start, end, f"{args.year:04d}",
                              monthly=True)
    else:
        label, start, end = _month_arg(args.month)
        report = build_report(txns, start, end, label)
    return _emit(render_report(report, args.format), args.out)


def _cmd_chart(args) -> int:
    _org, _path, txns = _load(args)
    summaries = monthly_summaries(txns, args.months,
                                  commodity=args.commodity)
    if args.format == "svg":
        return _emit(render_svg_chart(summaries, args.commodity),
                     args.out)
    encoding = (sys.stdout.encoding or "utf-8").lower()
    color = (not args.out and sys.stdout.isatty()
             and "NO_COLOR" not in os.environ
             and os.environ.get("TERM") != "dumb")
    return _emit(render_terminal_chart(
        summaries, color=color,
        unicode_bars=not args.ascii and "ascii" not in encoding),
        args.out)


def _cmd_tax_export(args) -> int:
    _org, _path, txns = _load(args)
    try:
        rows = tax_totals(txns, args.year)
    except ValueError as exc:
        raise AledgerError("bad-date", str(exc),
                           hint="use --year YYYY") from exc
    return _emit(render_tax(rows, args.year, args.format), args.out)


def _cmd_burndown(args) -> int:
    _org, path, txns = _load(args)
    label, _start, _end = _month_arg(args.month)
    budget = budget_monthly_totals(_load_budget_lines(path)) or None
    return _emit(render_burndown(burndown(txns, label, budget),
                                 args.format), args.out)


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return value


def _build_parser() -> argparse.ArgumentParser:
    from ..org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger")
    sub = p.add_subparsers(dest="cmd", required=True)

    report = sub.add_parser(
        "report", help="monthly income/expense by account + balances")
    period = report.add_mutually_exclusive_group()
    period.add_argument("--month", help="YYYY-MM (default: current)")
    period.add_argument("--year", type=int,
                        help="YYYY (rows keyed by month)")
    report.add_argument("--format", default="table",
                        choices=["csv", "tsv", "json", "table"])
    report.add_argument("--out", help="write to FILE instead of stdout")
    add_organization_argument(report)
    report.set_defaults(func=_cmd_report)

    chart = sub.add_parser(
        "chart", help="monthly income vs expenses chart")
    chart.add_argument("--months", type=_positive_int, default=6,
                       help="months to show (default: 6)")
    chart.add_argument("--format", default="terminal",
                       choices=["terminal", "svg"])
    chart.add_argument("--commodity", default="USD",
                       help="commodity to chart (default: USD)")
    chart.add_argument("--ascii", action="store_true",
                       help="ASCII bars instead of unicode")
    chart.add_argument("--out", help="write to FILE instead of stdout")
    add_organization_argument(chart)
    chart.set_defaults(func=_cmd_chart)

    tax = sub.add_parser(
        "tax-export", help="yearly totals by income/expense category")
    tax.add_argument("--year", type=int, required=True, help="YYYY")
    tax.add_argument("--format", default="csv",
                     choices=["csv", "json"])
    tax.add_argument("--out", help="write to FILE instead of stdout")
    add_organization_argument(tax)
    tax.set_defaults(func=_cmd_tax_export)

    burn = sub.add_parser(
        "burndown", help="daily cumulative spend vs budget/pace")
    burn.add_argument("--month", help="YYYY-MM (default: current)")
    burn.add_argument("--format", default="table",
                      choices=["table", "json", "csv"])
    burn.add_argument("--out", help="write to FILE instead of stdout")
    add_organization_argument(burn)
    burn.set_defaults(func=_cmd_burndown)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point: main(["report"|"chart"|"tax-export"|"burndown",
    ...]). Returns an exit code."""
    from ..core.errors import extract_verbose
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
