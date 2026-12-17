"""web.date_range — period presets + effective range from
query state (period_range/shift_period live here too).

Purpose: one resolution rule for every parity view. The
  editable range field submits ?range=<fuzzy text> alongside
  the previous explicit ?begin=&end=; the shared fuzzy-date
  service (core.fuzzy_dates, no JS mirror) parses it here.
Inputs: query dict, the preset fallback (begin, end) for
  period/offset, optional `today` (tests).
Outputs: dict with begin/end dates (either may be None =
  open), begin_input/end_input to propagate in links (the
  EFFECTIVE range, so other views keep it), range_input
  (the typed text, for prefill), range_error ("" or a short
  in-page message), range_custom, period_label (the range,
  shown once).
Invariants:
  - Valid ?range= wins over begin/end and the preset.
  - Invalid ?range= keeps the previous range (begin/end if
    sent, else the preset) and reports range_error; the
    typed text is kept so the field reopens for fixing.
  - Explicit begin/end (either side) win over the preset.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from ..core.fuzzy_dates import parse_fuzzy_range_text

__all__ = ["resolve_date_range", "range_label",
           "period_range", "shift_period"]


def _iso(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def range_label(begin: date | None, end: date | None) -> str:
    """The range, once: 'All Time', one date, or 'A – B'."""
    if begin is None and end is None:
        return "All Time"
    if begin is not None and begin == end:
        return begin.isoformat()
    if begin is None:
        return f"until {end.isoformat()}"
    if end is None:
        return f"from {begin.isoformat()}"
    return f"{begin.isoformat()} – {end.isoformat()}"


def resolve_date_range(qs: dict, fallback: tuple,
                       today: date | None = None) -> dict:
    prev_begin, prev_end = _iso(qs.get("begin")), _iso(qs.get("end"))
    range_text = (qs.get("range") or "").strip()
    error, custom = "", False
    if range_text:
        try:
            begin, end = parse_fuzzy_range_text(range_text, today)
            custom = True
        except ValueError:
            # Keep the previous range; show why, in-page.
            if prev_begin is not None or prev_end is not None:
                begin, end, custom = prev_begin, prev_end, True
            else:
                begin, end = fallback
            error = (f"Could not read date range '{range_text}'. "
                     "Try 'last month', 'ytd', 'last two weeks', "
                     "or '2026-01-01 to 2026-01-31' — "
                     "previous range kept.")
    elif prev_begin is not None or prev_end is not None:
        begin, end, custom = prev_begin, prev_end, True
    else:
        begin, end = fallback
    return {
        "begin": begin, "end": end,
        "begin_input": begin.isoformat() if begin else "",
        "end_input": end.isoformat() if end else "",
        "range_input": range_text, "range_error": error,
        "range_custom": custom,
        "period_label": range_label(begin, end),
    }


def period_range(period: str, anchor: date,
                 begin: str | None = None,
                 end: str | None = None) -> tuple[date | None, date | None]:
    """(begin, end) for a POC time-period selection. Explicit
    begin/end win; `anchor` is the latest journal date (or
    today), so example/historical journals show their data."""
    lo, hi = _iso(begin), _iso(end)
    if lo or hi: return lo, hi
    if period == "day": return anchor, anchor
    if period == "week":
        monday = anchor - timedelta(days=anchor.weekday())
        return monday, monday + timedelta(days=6)  # noqa
    if period == "month":
        last = calendar.monthrange(anchor.year, anchor.month)[1]
        return (date(anchor.year, anchor.month, 1),
                date(anchor.year, anchor.month, last))
    if period == "quarter":
        first = 3 * ((anchor.month - 1) // 3) + 1
        last_m = first + 2
        last = calendar.monthrange(anchor.year, last_m)[1]
        return (date(anchor.year, first, 1),
                date(anchor.year, last_m, last))
    if period == "year": return (date(anchor.year, 1, 1),
                                  date(anchor.year, 12, 31))
    return None, None  # all

def shift_period(period: str, anchor: date, steps: int) -> date:
    if period == "day": return anchor + timedelta(days=steps)
    if period == "week": return anchor + timedelta(weeks=steps)
    if period == "year":
        return anchor.replace(year=anchor.year + steps)
    months = steps * (3 if period == "quarter" else 1)
    total = anchor.year * 12 + anchor.month - 1 + months
    year, month = divmod(total, 12)
    day = min(anchor.day, calendar.monthrange(year, month + 1)[1])
    return date(year, month + 1, day)

