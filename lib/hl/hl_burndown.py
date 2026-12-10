"""hl_burndown — month-to-date budget burn-down compute module.

Reads ``hledger bal --budget -M -O csv`` for a target month and produces,
per category, a typed :class:`CategoryBurnDown` record:

================  ========================================================
Field             Meaning
================  ========================================================
account           Full account name (e.g. ``expenses:food:grocery``)
spent             Decimal dollars spent in the month so far
budget            Decimal monthly budget (``0`` if no budget exists)
days_elapsed     Whole days elapsed in the month (1..days_in_month)
days_in_month     Total calendar days in the month
pace              ``spent / (budget * days_elapsed/days_in_month)``
projected_eom     ``spent * days_in_month / days_elapsed``
overshoot         ``max(projected_eom - budget, 0)``
================  ========================================================

This module performs **no I/O** beyond invoking the ``hledger`` binary;
all formatting/printing belongs to the CLI/web layers.

Edge cases:

* ``budget == 0``  → ``pace = None``, ``overshoot = projected_eom``.
* ``days_elapsed == 0`` (future month)  → treated as ``1`` to avoid
  division-by-zero; a fully-future month therefore reports
  ``projected_eom == spent == 0``.
* Hledger sometimes emits an empty ``budget`` cell when no periodic
  rule matched the account; this is parsed as ``Decimal("0")``.
* ``Total:`` and ``Account`` header rows are skipped.

Public API: :func:`compute_burndown`, :func:`load_burndown_from_csv`,
:class:`CategoryBurnDown`.
"""

from __future__ import annotations

import calendar
import csv
import io
import logging
import subprocess
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable

__all__ = [
    "CategoryBurnDown",
    "compute_burndown",
    "load_burndown_from_csv",
    "parse_budget_csv",
    "fetch_budget_csv",
    "entry_status",
]


# ── Status thresholds ──────────────────────────────────────────────────

_PACE_GREEN = Decimal("0.9")
_PACE_RED = Decimal("1.1")


def entry_status(pace: "Decimal | None") -> str:
    """Map a pace ratio to a traffic-light colour token.

    Returns one of ``"green"``, ``"yellow"``, ``"red"``.  ``None``
    (no budget configured) is treated as ``"yellow"`` so the row is
    visible without crying wolf.
    """
    if pace is None:
        return "yellow"
    if pace < _PACE_GREEN:
        return "green"
    if pace > _PACE_RED:
        return "red"
    return "yellow"


logger = logging.getLogger(__name__)


# ── Data types ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CategoryBurnDown:
    """Burn-down stats for a single account over one month."""

    account: str
    spent: Decimal
    budget: Decimal
    days_elapsed: int
    days_in_month: int
    pace: Decimal | None
    projected_eom: Decimal
    overshoot: Decimal


# ── Helpers ───────────────────────────────────────────────────────────


def _parse_amount(raw: str) -> Decimal:
    """Parse an hledger CSV money cell into ``Decimal``.

    Accepts ``""``, ``"0"``, ``"$0"``, ``"$1,234.56"``, ``"$-90.41"``,
    ``"-$90.41"``.  Returns ``Decimal("0")`` for empty/zero cells.
    """
    s = (raw or "").strip()
    if not s or s in {"0", "$0", "$0.00", "-", "--"}:
        return Decimal("0")
    # Remove thousand separators and currency markers.
    s = s.replace(",", "").replace("$", "").replace(" ", "")
    if not s or s == "-":
        return Decimal("0")
    try:
        return Decimal(s)
    except Exception:  # noqa: BLE001 — Decimal raises InvalidOperation
        logger.debug("Unparseable amount cell %r → 0", raw)
        return Decimal("0")


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _days_elapsed(target: tuple[int, int], today: date) -> int:
    """Whole days elapsed in *target* month as of *today*.

    Returns 0 if *today* is before the month, ``days_in_month`` if after.
    """
    y, m = target
    dim = _days_in_month(y, m)
    if (today.year, today.month) < (y, m):
        return 0
    if (today.year, today.month) > (y, m):
        return dim
    return today.day


# ── CSV parsing ───────────────────────────────────────────────────────


def parse_budget_csv(text: str) -> list[tuple[str, Decimal, Decimal]]:
    """Parse hledger budget CSV into ``[(account, spent, budget), ...]``.

    Skips the ``Total:`` row and any header.  Hledger's ``--budget`` CSV
    layout is ``"Account","<period>","budget"`` for a single-period
    query; for multi-period the columns alternate ``actual,budget`` per
    period — this parser only consumes the **first** period pair.
    """
    rows: list[tuple[str, Decimal, Decimal]] = []
    reader = csv.reader(io.StringIO(text))
    header: list[str] | None = None
    for row in reader:
        if not row:
            continue
        if header is None:
            header = row
            continue
        account = row[0].strip()
        if not account or account.lower().startswith("total"):
            continue
        spent = _parse_amount(row[1]) if len(row) > 1 else Decimal("0")
        budget = _parse_amount(row[2]) if len(row) > 2 else Decimal("0")
        rows.append((account, spent, budget))
    return rows


def fetch_budget_csv(
    journal: str,
    month: str,
    *,
    query: str = "expenses",
    hledger_bin: str = "hledger",
) -> str:
    """Invoke hledger and return its budget CSV stdout.

    :param journal: Path to a journal file passed via ``-f``.
    :param month: Period in ``YYYY-MM`` form passed via ``-p``.
    :param query: Account-filter query (default: ``expenses``).
    :raises subprocess.CalledProcessError: if hledger exits non-zero.
    """
    cmd = [
        hledger_bin, "-f", journal,
        "bal", "--budget", "-M", "-O", "csv",
        "-p", month, "--empty",
    ]
    if query:
        cmd.append(query)
    logger.debug("Running: %s", " ".join(cmd))
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout


# ── Compute ───────────────────────────────────────────────────────────


def compute_burndown(
    rows: Iterable[tuple[str, Decimal, Decimal]],
    *,
    year: int,
    month: int,
    today: date | None = None,
) -> list[CategoryBurnDown]:
    """Build :class:`CategoryBurnDown` records from parsed CSV rows.

    All inputs are deterministic given *today* — pass an explicit
    ``date`` in tests to pin behaviour.  Default uses ``date.today()``.
    """
    today = today or date.today()
    dim = _days_in_month(year, month)
    elapsed_raw = _days_elapsed((year, month), today)
    # Use 1 as floor when month is wholly future, so projection math
    # short-circuits to zero (spent will be 0 in that case anyway).
    safe_elapsed = elapsed_raw if elapsed_raw > 0 else 1

    out: list[CategoryBurnDown] = []
    dim_d = Decimal(dim)
    elapsed_d = Decimal(safe_elapsed)
    for account, spent, budget in rows:
        spent = abs(spent)  # hledger may report expenses as positive already
        budget = abs(budget)
        projected = (
            (spent * dim_d / elapsed_d) if elapsed_raw > 0 else Decimal("0")
        )
        if budget > 0:
            target_so_far = budget * elapsed_d / dim_d
            pace: Decimal | None = (
                (spent / target_so_far) if target_so_far > 0 else None
            )
            overshoot = max(projected - budget, Decimal("0"))
        else:
            pace = None
            overshoot = projected
        out.append(CategoryBurnDown(
            account=account,
            spent=spent,
            budget=budget,
            days_elapsed=elapsed_raw,
            days_in_month=dim,
            pace=pace,
            projected_eom=projected,
            overshoot=overshoot,
        ))
    return out


def load_burndown_from_csv(
    csv_text: str,
    *,
    year: int,
    month: int,
    today: date | None = None,
) -> list[CategoryBurnDown]:
    """Convenience: parse CSV text and compute burn-down in one call."""
    return compute_burndown(
        parse_budget_csv(csv_text),
        year=year, month=month, today=today,
    )
