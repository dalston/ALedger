"""fuzzy_dates — hledger-style fuzzy date references.

Purpose: turn human date references into exact dates/ranges.
Inputs: text like 'last 6 months', 'jan 2026', '2026-01-15'; an
  optional `today` (injectable so tests are deterministic).
Outputs: `parse_fuzzy_date` -> date (start of the referenced span);
  `parse_fuzzy_range` -> (start, end) inclusive dates.
Invariants:
  - `today` defaults to date.today(); never read from anywhere else.
  - Month names are case-insensitive, full and abbreviated.
  - Unparseable input raises ValueError listing the accepted forms.
  - A range with start > end raises ValueError.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

__all__ = ["parse_fuzzy_date", "parse_fuzzy_range", "ACCEPTED_FORMS"]

ACCEPTED_FORMS = (
    "YYYY-MM-DD (e.g. 2026-01-15), YYYY-MM (e.g. 2026-01), "
    "month name ('jan', 'january', 'jan 2026'), 'today', 'yesterday', "
    "'this month', 'last month', 'this year', 'last year', 'ytd', "
    "'last N months' (e.g. 'last 3 months', 'last 6 months')"
)

_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name)
           if name}
_MONTHS.update({abbr.lower(): i for i, abbr in enumerate(calendar.month_abbr)
                if abbr})

_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ISO_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_MONTH_YEAR_RE = re.compile(r"^([a-z]+)\s+(\d{4})$", re.I)
_LAST_N_MONTHS_RE = re.compile(r"^last\s+(\d+)\s+months?$", re.I)


def _last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta
    return total // 12, total % 12 + 1


def _month_span(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, _last_day(year, month))


def _resolve(text: str, today: date) -> tuple[date, date]:
    """Resolve one reference to an inclusive (start, end) span."""
    raw = (text or "").strip().lower()
    if not raw:
        raise ValueError(f"empty date; accepted forms: {ACCEPTED_FORMS}")
    m = _ISO_DATE_RE.match(raw)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError as exc:
            raise ValueError(f"invalid date {text!r}; "
                             f"accepted forms: {ACCEPTED_FORMS}") from exc
        return d, d
    m = _ISO_MONTH_RE.match(raw)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        if not 1 <= month <= 12:
            raise ValueError(f"invalid month {text!r}; "
                             f"accepted forms: {ACCEPTED_FORMS}")
        return _month_span(year, month)
    m = _MONTH_YEAR_RE.match(raw)
    if m and m.group(1) in _MONTHS:
        return _month_span(int(m.group(2)), _MONTHS[m.group(1)])
    if raw in _MONTHS:
        return _month_span(today.year, _MONTHS[raw])
    if raw == "today":
        return today, today
    if raw == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if raw == "this month":
        return _month_span(today.year, today.month)
    if raw == "last month":
        y, mo = _add_months(today.year, today.month, -1)
        return _month_span(y, mo)
    if raw == "this year":
        return date(today.year, 1, 1), date(today.year, 12, 31)
    if raw == "last year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if raw == "ytd":
        return date(today.year, 1, 1), today
    m = _LAST_N_MONTHS_RE.match(raw)
    if m:
        n = int(m.group(1))
        if n < 1:
            raise ValueError(f"invalid span {text!r}; "
                             f"accepted forms: {ACCEPTED_FORMS}")
        start_y, start_mo = _add_months(today.year, today.month, -n)
        start = date(start_y, start_mo, 1)
        end_y, end_mo = _add_months(today.year, today.month, -1)
        end = date(end_y, end_mo, _last_day(end_y, end_mo))
        return start, end
    raise ValueError(f"cannot parse date {text!r}; "
                     f"accepted forms: {ACCEPTED_FORMS}")


def parse_fuzzy_date(text: str, today: date | None = None) -> date:
    """Parse a fuzzy date reference; returns the start of its span.

    'jan' -> Jan 1 of the current year; 'last 3 months' -> first day of
    the month 3 months ago; 'ytd' -> Jan 1 of the current year.
    """
    today = today or date.today()
    return _resolve(text, today)[0]


def parse_fuzzy_range(from_text: str, to_text: str,
                      today: date | None = None) -> tuple[date, date]:
    """Parse a (from, to) pair into inclusive (start, end) dates.

    The from side takes the span's start, the to side its end, so
    ('2026-01', '2026-06') covers Jan 1 - Jun 30 and
    ('last 6 months', 'today') covers the last 6 full months to today.
    """
    today = today or date.today()
    start = _resolve(from_text, today)[0]
    end = _resolve(to_text, today)[1]
    if start > end:
        raise ValueError(f"empty range: {from_text!r} ({start}) is after "
                         f"{to_text!r} ({end}); accepted forms: "
                         f"{ACCEPTED_FORMS}")
    return start, end
