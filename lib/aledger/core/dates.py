"""core.dates — canonical month/date helpers for every interface.

Purpose: one definition of month parsing, keys, and bounds, shared
by CLI, TUI, Web/API, budget, forecast, and reports.
Public API: parse_month, month_key, month_bounds, year_bounds,
  current_month_key, month_title, backup_stamp.
Depends on: stdlib only. Depended on by: budget, forecast, reports,
  web, tui, services.
Invariants: strict 'YYYY-MM'; year >= 1; no timezone guessing.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime

__all__ = ["parse_month", "month_key", "month_bounds", "year_bounds",
           "current_month_key", "month_title", "backup_stamp"]

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def parse_month(text: str) -> tuple[int, int]:
    """'YYYY-MM' -> (year, month). Raises ValueError otherwise."""
    m = _MONTH_RE.match(text or "")
    if not m:
        raise ValueError(f"bad month {text!r}; use YYYY-MM")
    year, month = int(m.group(1)), int(m.group(2))
    if year < 1 or not 1 <= month <= 12:
        raise ValueError(f"bad month {text!r}; use YYYY-MM")
    return year, month


def month_key(d: date) -> str:
    """date -> 'YYYY-MM'."""
    return f"{d.year:04d}-{d.month:02d}"


def current_month_key(today: date | None = None) -> str:
    """'YYYY-MM' for today (injectable for tests)."""
    return month_key(today or date.today())


def month_bounds(year: int, month: int) -> tuple[date, date]:
    """(first day, last day) of a month."""
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def year_bounds(year: int) -> tuple[date, date]:
    """(Jan 1, Dec 31). Raises ValueError outside 1..9999."""
    if not 1 <= year <= 9999:
        raise ValueError(f"bad year {year!r}; use YYYY")
    return date(year, 1, 1), date(year, 12, 31)


def month_title(year: int, month: int) -> str:
    """'March 2026'."""
    return f"{calendar.month_name[month]} {year}"


def backup_stamp(now: datetime | None = None) -> str:
    """'YYYYMMDD-HHMMSS' for backup filenames."""
    return (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
