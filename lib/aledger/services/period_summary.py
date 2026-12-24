"""services.period_summary — Summary widget range summary.

Purpose: income/expenses/net per commodity, transaction and
uncategorized counts, and the range label for the dashboard's
selected range (all/year/quarter/month/week/day/custom), plus
the delta vs the previous comparable range where one is
defined:
  preset day/week/month/quarter/year
      the previous calendar day / ISO week / month / quarter
      / year (same unit, immediately before);
  custom finite range
      the equal-length range immediately before it;
  all, or a custom range open at either end
      no previous comparable (delta empty, previous None).
Inputs: transactions already account/search/uncategorized
filtered but NOT range-bound (the previous range reaches
outside the selection), period, begin/end (either may be
None), custom flag from web.date_range resolution.
Invariants: Decimal, per-commodity, never summed across
commodities (services.period_totals). No HTML, no logging.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from .period_labels import range_label
from .period_totals import TotalsIndex, delta_totals

__all__ = ["range_summary", "previous_range"]


def _month_bounds(year, month):
    return (date(year, month, 1),
            date(year, month,
                 calendar.monthrange(year, month)[1]))


def previous_range(period, begin, end, custom=False):
    """(begin, end, delta_label) of the previous comparable
    range, or None where undefined (all / open custom)."""
    if begin is None or end is None or (
            period == "all" and not custom):
        return None
    if custom:
        days = (end - begin).days + 1
        prev_end = begin - timedelta(days=1)
        return (prev_end - timedelta(days=days - 1), prev_end,
                f"vs previous {days} "
                f"day{'s' if days != 1 else ''}")
    if period == "day":
        prev = begin - timedelta(days=1)
        return prev, prev, "vs previous day"
    if period == "week":
        return (begin - timedelta(days=7),
                end - timedelta(days=7), "vs previous week")
    if period == "month":
        year, month = ((begin.year - 1, 12) if begin.month == 1
                       else (begin.year, begin.month - 1))
        return (*_month_bounds(year, month),
                "vs previous month")
    if period == "quarter":
        q = (begin.month - 1) // 3 + 1
        year, pq = ((begin.year - 1, 4) if q == 1
                    else (begin.year, q - 1))
        first = 3 * (pq - 1) + 1
        return (date(year, first, 1),
                _month_bounds(year, first + 2)[1],
                "vs previous quarter")
    if period == "year":
        return (date(begin.year - 1, 1, 1),
                date(begin.year - 1, 12, 31),
                "vs previous year")
    return None


def range_summary(txns, period, begin, end, custom=False,
                  index: TotalsIndex | None = None):
    """Summary dict for the selected range (see module doc)."""
    index = index or TotalsIndex(txns)
    totals, count, uncat = index.totals(begin, end)
    prev = previous_range(period, begin, end, custom)
    summary = {
        "period": period, "custom": bool(custom),
        "begin": begin, "end": end,
        "label": range_label(period, begin, end, custom),
        "count": count, "uncategorized_count": uncat,
        "totals": totals, "delta": {}, "delta_label": "",
        "previous": None, "count_delta": None,
        "uncategorized_delta": None}
    if prev is not None:
        p_begin, p_end, label = prev
        p_totals, p_count, p_uncat = index.totals(p_begin, p_end)
        summary.update(
            delta=delta_totals(totals, p_totals),
            delta_label=label,
            previous={"begin": p_begin, "end": p_end,
                      "label": range_label(
                          period, p_begin, p_end, custom),
                      "count": p_count,
                      "uncategorized_count": p_uncat,
                      "totals": p_totals},
            count_delta=count - p_count,
            uncategorized_delta=uncat - p_uncat)
    return summary
