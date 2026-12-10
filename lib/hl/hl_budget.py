#!/usr/bin/env python3
"""hl_budget -- Budget rollover, creation, and status for hledger.

Create new monthly budgets from templates or previous months, check
budget status against actuals, and manage the main.journal include.

    hl budget new 2026 04                create April budget from March
    hl budget status                     current month budget vs actuals
    hl budget rollover                   copy current month to next
"""
from __future__ import annotations

import argparse
import calendar
import logging
import os
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from hl.hl_csv import resolve_journal, setup_logging

__all__ = [
    "BudgetError",
    "BudgetEntry",
    "create_monthly_budget",
    "rollover_budget",
    "budget_status",
    "parse_budget_file",
    "main",
]

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────

BUDGET_DIR = "budget"
BUDGET_PATTERN = re.compile(r"^budget-(\d{4})-(\d{2})\.journal$")
PERIODIC_LINE = re.compile(r"^~\s+monthly\s*(.*)")
POSTING_LINE = re.compile(r"^\s+\(?([\w:]+)\)?\s+\$?([\d,.-]+)")


# ── Exceptions ─────────────────────────────────────────────────────────


class BudgetError(Exception):
    """Raised when a budget operation fails."""


# ── Data Classes ───────────────────────────────────────────────────────


@dataclass
class BudgetEntry:
    """A single budget line: account and amount."""
    account: str
    amount: Decimal
    section: str = ""


@dataclass
class BudgetSummary:
    """Budget vs actuals comparison for one account."""
    account: str
    budgeted: Decimal
    actual: Decimal

    @property
    def remaining(self) -> Decimal:
        return self.budgeted - self.actual

    @property
    def percent_used(self) -> Decimal:
        if self.budgeted == 0:
            return Decimal("0")
        return (self.actual / self.budgeted * 100).quantize(Decimal("0.1"))


# ── Parsing ────────────────────────────────────────────────────────────


def parse_budget_file(filepath: str) -> list[BudgetEntry]:
    """Parse a budget journal file into ``BudgetEntry`` objects.

    Extracts ``~ monthly`` periodic transactions and their postings.
    """
    entries: list[BudgetEntry] = []
    p = Path(filepath)
    if not p.is_file():
        raise BudgetError(f"Budget file not found: {filepath}")

    current_section = ""
    in_periodic = False

    with open(p) as fh:
        for line in fh:
            stripped = line.rstrip()
            m = PERIODIC_LINE.match(stripped)
            if m:
                current_section = m.group(1).strip()
                in_periodic = True
                continue

            if in_periodic:
                pm = POSTING_LINE.match(stripped)
                if pm:
                    acct = pm.group(1)
                    raw_amt = pm.group(2).replace(",", "")
                    try:
                        amount = Decimal(raw_amt)
                    except InvalidOperation:
                        logger.warning("Skipping unparseable amount: %s", raw_amt)
                        continue
                    entries.append(BudgetEntry(
                        account=acct,
                        amount=amount,
                        section=current_section,
                    ))
                elif stripped and not stripped.startswith(";"):
                    in_periodic = False

    return entries


def _budget_path(year: int, month: int) -> str:
    """Return the expected budget file path."""
    return os.path.join(BUDGET_DIR, f"budget-{year:04d}-{month:02d}.journal")


def _find_latest_budget(budget_dir: str = BUDGET_DIR) -> str | None:
    """Find the most recent budget file by filename date."""
    d = Path(budget_dir)
    if not d.is_dir():
        return None
    candidates: list[tuple[int, int, str]] = []
    for f in d.iterdir():
        m = BUDGET_PATTERN.match(f.name)
        if m:
            candidates.append((int(m.group(1)), int(m.group(2)), str(f)))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][2]


def _previous_month(year: int, month: int) -> tuple[int, int]:
    """Return (year, month) for the previous month."""
    if month == 1:
        return year - 1, 12
    return year, month - 1


def _next_month(year: int, month: int) -> tuple[int, int]:
    """Return (year, month) for the next month."""
    if month == 12:
        return year + 1, 1
    return year, month + 1


# ── Core Functions ─────────────────────────────────────────────────────


def create_monthly_budget(
    year: int,
    month: int,
    *,
    template: str | None = None,
    budget_dir: str = BUDGET_DIR,
    dry_run: bool = False,
) -> str:
    """Create a new monthly budget file.

    Uses *template* if provided, otherwise copies the previous month's
    budget.  Returns the path to the new budget file.
    """
    dest = _budget_path(year, month)
    if os.path.exists(dest):
        raise BudgetError(f"Budget already exists: {dest}")

    if template:
        source = template
    else:
        prev_y, prev_m = _previous_month(year, month)
        source = _budget_path(prev_y, prev_m)
        if not os.path.isfile(source):
            source = _find_latest_budget(budget_dir)
        if not source or not os.path.isfile(source):
            raise BudgetError(
                f"No template and no previous budget found. "
                f"Looked for {_budget_path(prev_y, prev_m)}"
            )

    content = Path(source).read_text()

    month_name = calendar.month_name[month]
    prev_month_re = re.compile(
        r"(;;\s*)(January|February|March|April|May|June|July|"
        r"August|September|October|November|December)(\s+\d{4})",
        re.IGNORECASE,
    )
    content = prev_month_re.sub(rf"\g<1>{month_name} {year}", content)

    if dry_run:
        logger.info("Would create %s from %s", dest, source)
        return dest

    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w") as fh:
        fh.write(content)
    logger.info("Created %s from %s", dest, source)
    return dest


def rollover_budget(
    from_file: str | None = None,
    *,
    budget_dir: str = BUDGET_DIR,
    dry_run: bool = False,
) -> str:
    """Roll the current budget forward to next month.

    If *from_file* is not specified, uses the latest budget file.
    Returns the path to the new budget file.
    """
    if from_file is None:
        from_file = _find_latest_budget(budget_dir)
    if not from_file or not os.path.isfile(from_file):
        raise BudgetError("No source budget file found for rollover")

    m = BUDGET_PATTERN.match(Path(from_file).name)
    if not m:
        raise BudgetError(f"Cannot parse year/month from {from_file}")

    cur_year, cur_month = int(m.group(1)), int(m.group(2))
    next_y, next_m = _next_month(cur_year, cur_month)

    return create_monthly_budget(
        next_y, next_m,
        template=from_file,
        budget_dir=budget_dir,
        dry_run=dry_run,
    )


def update_main_journal_include(
    journal_path: str,
    old_budget: str | None,
    new_budget: str,
    *,
    dry_run: bool = False,
) -> bool:
    """Update the include directive in main.journal for the new budget.

    Returns True if the file was updated, False if no change needed.
    """
    p = Path(journal_path)
    if not p.is_file():
        return False

    content = p.read_text()
    new_include = f"include {new_budget}"

    if new_include in content:
        return False

    if old_budget:
        old_include = f"include {old_budget}"
        if old_include in content:
            updated = content.replace(old_include, new_include)
        else:
            updated = content.replace(
                content.split("\n")[0],
                f"{new_include}\n{content.split(chr(10))[0]}",
            )
    else:
        updated = f"{new_include}\n{content}"

    if dry_run:
        logger.info("Would update %s: %s", journal_path, new_include)
        return True

    with open(p, "w") as fh:
        fh.write(updated)
    logger.info("Updated %s with %s", journal_path, new_include)
    return True


def budget_status(
    journal_path: str | None = None,
    *,
    budget_file: str | None = None,
    budget_dir: str = BUDGET_DIR,
) -> list[BudgetSummary]:
    """Compare current month budget against actuals.

    Returns a list of ``BudgetSummary`` objects sorted by percent used.
    Uses hledger to get actuals for the current month.
    """
    jpath = journal_path or resolve_journal(required=False) or "main.journal"

    if budget_file is None:
        budget_file = _find_latest_budget(budget_dir)
    if not budget_file or not os.path.isfile(budget_file):
        raise BudgetError("No budget file found")

    entries = parse_budget_file(budget_file)
    if not entries:
        raise BudgetError(f"No budget entries found in {budget_file}")

    today = date.today()
    begin = f"{today.year}-{today.month:02d}-01"
    ny, nm = _next_month(today.year, today.month)
    end = f"{ny}-{nm:02d}-01"

    budget_accounts = {e.account: e.amount for e in entries}

    actuals: dict[str, Decimal] = {}
    try:
        result = subprocess.run(
            [
                "hledger", "balance",
                "-f", jpath,
                "--begin", begin,
                "--end", end,
                "--flat",
                "--no-total",
                "-O", "csv",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            for line in result.stdout.strip().splitlines()[1:]:
                parts = line.split('","')
                if len(parts) >= 2:
                    acct = parts[0].strip('"')
                    raw_amt = parts[1].strip('"').replace("$", "").replace(",", "")
                    try:
                        actuals[acct] = Decimal(raw_amt)
                    except InvalidOperation:
                        pass
    except FileNotFoundError:
        logger.warning("hledger not found — actuals will be zero")

    summaries: list[BudgetSummary] = []
    for acct, budgeted in budget_accounts.items():
        actual = actuals.get(acct, Decimal("0"))
        if actual < 0:
            actual = -actual
        summaries.append(BudgetSummary(
            account=acct,
            budgeted=budgeted,
            actual=actual,
        ))

    summaries.sort(key=lambda s: s.percent_used, reverse=True)
    return summaries


# ── CLI ────────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl budget",
        description="Budget rollover, creation, and status.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl budget new 2026 04                create April budget from March
              hl budget new 2026 04 -t template.j  create from specific template
              hl budget rollover                   roll current to next month
              hl budget status                     show budget vs actuals
              hl budget status --budget budget/budget-2026-03.journal
        """),
    )
    sub = parser.add_subparsers(dest="action", help="budget action")

    p_new = sub.add_parser("new", help="create a new monthly budget")
    p_new.add_argument("year", type=int, help="budget year (e.g. 2026)")
    p_new.add_argument("month", type=int, help="budget month (1-12)")
    p_new.add_argument(
        "-t", "--template", default=None,
        help="template file (default: previous month)",
    )
    p_new.add_argument(
        "--update-include", action=argparse.BooleanOptionalAction,
        default=True,
        help="update main.journal include directive (default: yes)",
    )
    p_new.add_argument("--dry-run", action="store_true")

    p_roll = sub.add_parser("rollover", help="roll current budget to next month")
    p_roll.add_argument(
        "--from", dest="from_file", default=None,
        help="source budget file (default: latest)",
    )
    p_roll.add_argument(
        "--update-include", action=argparse.BooleanOptionalAction,
        default=True,
        help="update main.journal include directive (default: yes)",
    )
    p_roll.add_argument("--dry-run", action="store_true")

    p_status = sub.add_parser("status", help="show budget vs actuals")
    p_status.add_argument(
        "-f", "--file", default=None,
        help="journal file (default: auto-detect)",
    )
    p_status.add_argument(
        "--budget", default=None,
        help="budget file (default: latest)",
    )

    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="enable debug logging",
    )
    return parser


def _format_status(summaries: list[BudgetSummary]) -> str:
    """Format budget status as a table."""
    if not summaries:
        return "No budget data."

    lines = [
        f"{'Account':<45} {'Budget':>10} {'Actual':>10} {'Remain':>10} {'Used':>7}",
        "-" * 84,
    ]
    total_budget = Decimal("0")
    total_actual = Decimal("0")

    for s in summaries:
        pct = s.percent_used
        bar = "!" if pct > 100 else ""
        lines.append(
            f"{s.account:<45} ${s.budgeted:>9,.2f} ${s.actual:>9,.2f} "
            f"${s.remaining:>9,.2f} {pct:>5}%{bar}"
        )
        total_budget += s.budgeted
        total_actual += s.actual

    total_remain = total_budget - total_actual
    total_pct = (
        (total_actual / total_budget * 100).quantize(Decimal("0.1"))
        if total_budget else Decimal("0")
    )
    lines.append("-" * 84)
    lines.append(
        f"{'TOTAL':<45} ${total_budget:>9,.2f} ${total_actual:>9,.2f} "
        f"${total_remain:>9,.2f} {total_pct:>5}%"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=getattr(args, "verbose", False))

    if not args.action:
        parser.print_help()
        return 0

    try:
        if args.action == "new":
            if not 1 <= args.month <= 12:
                print("Error: month must be 1-12", file=sys.stderr)
                return 1
            dest = create_monthly_budget(
                args.year, args.month,
                template=args.template,
                dry_run=args.dry_run,
            )
            prefix = "[DRY RUN] " if args.dry_run else ""
            print(f"{prefix}[OK] Created {dest}")

            if args.update_include:
                jpath = resolve_journal(required=False) or "main.journal"
                prev_y, prev_m = _previous_month(args.year, args.month)
                old = _budget_path(prev_y, prev_m)
                update_main_journal_include(
                    jpath, old, dest, dry_run=args.dry_run,
                )
            return 0

        if args.action == "rollover":
            dest = rollover_budget(
                args.from_file,
                dry_run=args.dry_run,
            )
            prefix = "[DRY RUN] " if args.dry_run else ""
            print(f"{prefix}[OK] Rolled over to {dest}")

            if args.update_include:
                jpath = resolve_journal(required=False) or "main.journal"
                m = BUDGET_PATTERN.match(Path(dest).name)
                if m:
                    y, mo = int(m.group(1)), int(m.group(2))
                    prev_y, prev_m = _previous_month(y, mo)
                    old = _budget_path(prev_y, prev_m)
                    update_main_journal_include(
                        jpath, old, dest, dry_run=args.dry_run,
                    )
            return 0

        if args.action == "status":
            summaries = budget_status(
                getattr(args, "file", None),
                budget_file=args.budget,
            )
            print(_format_status(summaries))
            return 0

    except BudgetError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130

    return 0


if __name__ == "__main__":
    sys.exit(main())
