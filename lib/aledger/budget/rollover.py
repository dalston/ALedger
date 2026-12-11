"""budget.rollover — copy one month's budget entries to a new month.

Split out of budget/__init__.py to keep modules <= 300 lines;
re-exported there as parse_month / rollover_budget.
"""
from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path

from . import BudgetLine, parse_budget, write_budget_file

__all__ = ["parse_month", "rollover_budget"]


_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def parse_month(text: str) -> tuple[int, int]:
    """'YYYY-MM' -> (year, month). Raises ValueError on bad input."""
    m = _MONTH_RE.match(text or "")
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError(f"invalid month {text!r}; use YYYY-MM")
    return int(m.group(1)), int(m.group(2))


def _render_rollover(lines: list[BudgetLine], from_month: str,
                     to_month: str, source_name: str) -> str:
    """Budget text for the new month: entries re-rendered from the
    parsed lines (grouped by period, order preserved), so stale
    source comments never carry over. Amounts stay Decimal-exact."""
    header = (f"; ALedger budget for {to_month}, rolled over from "
              f"{from_month} ({source_name})\n"
              f"; Edit by hand, or re-roll with: aledger budget "
              f"rollover --from {from_month} --to {to_month} --yes\n")
    periods: list[str] = []
    for line in lines:
        if line.period not in periods:
            periods.append(line.period)
    body: list[str] = []
    width = max((len(l.account) for l in lines), default=0)
    for period in periods:
        body.append(f"~ {period}")
        for line in lines:
            if line.period == period:
                body.append(f"    {line.account:<{width}}  "
                            f"{line.budgeted}")
        body.append("")
    return header + "\n".join(body).rstrip() + "\n"


def rollover_budget(journal_dir: str | Path, from_month: str,
                    to_month: str, *, overwrite: bool = False,
                    dry_run: bool = False) -> dict:
    """Copy budget entries for `from_month` to `to_month`.

    Budgets here are periodic (`~ monthly`) files, not dated entries,
    so rollover materialises a month-specific file:
    source is budget-<from>.journal if it exists, else the recurring
    budget-monthly.journal; target is budget-<to>.journal, which
    show_budget then prefers for that month.
    Refuses to overwrite an existing target unless overwrite=True
    (a timestamped .bak backup is kept first). Write is atomic.
    Returns {from, to, source, target, entries, overwritten,
    backup, dry_run}. Raises ValueError on bad/equal months or an
    empty source, FileNotFoundError when no source budget exists,
    FileExistsError when the target exists without overwrite.
    """
    parse_month(from_month)
    parse_month(to_month)
    if from_month == to_month:
        raise ValueError("--from and --to must differ")
    journal_dir = Path(journal_dir)
    source = journal_dir / f"budget-{from_month}.journal"
    if not source.is_file():
        source = journal_dir / "budget-monthly.journal"
    if not source.is_file():
        raise FileNotFoundError(
            f"no budget-{from_month}.journal or "
            f"budget-monthly.journal in {journal_dir}")
    target = journal_dir / f"budget-{to_month}.journal"
    lines = parse_budget(source.read_text(encoding="utf-8"))
    if not lines:
        raise ValueError(f"no budget entries in {source.name}")
    overwritten = target.is_file()
    if overwritten and not overwrite and not dry_run:
        raise FileExistsError(
            f"{target.name} already exists; re-run with --yes to "
            f"overwrite it (a backup is kept)")
    result = {"from": from_month, "to": to_month,
              "source": str(source), "target": str(target),
              "entries": len(lines), "overwritten": overwritten,
              "backup": None, "dry_run": dry_run}
    if dry_run:
        return result
    if overwritten:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = target.with_name(f"{target.name}.bak-{stamp}")
        shutil.copy2(target, backup)
        result["backup"] = str(backup)
    write_budget_file(target, _render_rollover(
        lines, from_month, to_month, source.name))
    # Re-parse what landed; a render bug must not pass silently.
    if len(parse_budget(target.read_text(encoding="utf-8"))) \
            != len(lines):
        raise ValueError(f"rollover verification failed for {target}")
    return result
