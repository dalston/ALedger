"""services.calendar — calendar computation for every interface.

Purpose: the one place that turns a filtered transaction set +
  a displayed date range into calendar days: layout choice
  (day-columns vs month-style grid), which weekday columns are
  shown, per-day expense totals, and each day's transactions
  sorted for display. Web renders it; TUI/CLI may reuse it.
Public API: calendar_range, calendar_month, layout_for_span,
  visible_weekdays, grid_weeks, sort_day_transactions,
  cell_preview, fit_visible, MAX_GRID_DAYS, COLUMN_SPAN,
  WEEKDAY_NAMES.
Depends on: core.money, entry.journal_text (tags),
  services.filtering. No HTML, nothing logged.
Invariants: Decimal money; totals are expense postings only,
  per commodity, never summed across commodities; account /
  search / uncategorized filters compose exactly as elsewhere
  (services.filtering predicates, counted once per txn).

Layout rules (David, Dec 2026):
- Span < 8 days (day / week / short custom range): side-by-side
  day columns, one column per day in range.
- Span >= 8 days: week grid. Ranges longer than MAX_GRID_DAYS
  are the caller's cue to fall back to a month grid (a year of
  cells helps no one); calendar_range itself stays exact.
- Saturday / Sunday columns appear only when a transaction
  falls on that weekday inside the displayed range (each
  independently); otherwise Mon-Fri use the full width. Days
  on a hidden weekday therefore have zero transactions.
- A day's transactions sort greatest-to-least by ABSOLUTE
  amount of the counter posting (first non-asset/liability
  posting, else the largest posting): a $900 paycheck and a
  $900 rent payment both outrank a $12 coffee, which is how
  the eye scans a cell. Ties keep journal order.
"""
from __future__ import annotations

import calendar as _cal
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from ..core.money import Money  # noqa: F401  (type anchor)
from ..entry.journal_text import comment_tags
from .filtering import (search_matches, txn_is_uncategorized,
                        txn_matches)

__all__ = ["calendar_range", "calendar_month",
           "calendar_for_display",
           "layout_for_span", "visible_weekdays", "grid_weeks",
           "sort_day_transactions", "cell_preview",
           "fit_visible", "MAX_GRID_DAYS", "COLUMN_SPAN",
           "WEEKDAY_NAMES"]

COLUMN_SPAN = 8    # spans below this render as day columns
MAX_GRID_DAYS = 62  # beyond this the web falls back to a month
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def layout_for_span(span_days: int) -> str:
    """'columns' for <8-day ranges, else 'grid'."""
    return "columns" if span_days < COLUMN_SPAN else "grid"


def _counter(postings):
    """Counter posting: first non-asset/liability, else the
    largest by absolute amount, else None. Mirrors the web
    transaction dict so amounts agree across views."""
    for p in postings:
        if not p.account.startswith(("assets:", "liabilities:")):
            return p
    best = None
    for p in postings:
        eff = p.effective()
        if eff is not None and (best is None or abs(eff.amount)
                                > abs(best.effective().amount)):
            best = p
    return best


def _txn_dict(index: int, txn) -> dict:
    counter = _counter(txn.postings)
    eff = counter.effective() if counter else None
    from .txn_flow import flow_dict
    flow = flow_dict(txn)
    return {
        "index": index + 1, "date": txn.date.isoformat(),
        "description": txn.description,
        "status": getattr(txn, "status", "") or "",
        "comment": ", ".join(
            x.strip() for x in (txn.comment or "").split(",")
            if x.strip() and not x.strip().startswith("tag:")),
        "tags": comment_tags(txn.comment),
        "note": getattr(txn, "note", "") or "", "flow": flow,
        "account": flow["destination"],
        "amount": flow["amount"],
        "amount_value": next(
            (d["amount"] for d in flow["destinations"]
             if d["account"] == flow["destination"]), ""),
        # Absolute counter amount, the cell sort key (string so
        # the dict stays JSON-shaped; Decimal-exact).
        "sort_abs": str(abs(eff.amount)) if eff else "0",
        "postings": [{
            "account": p.account,
            "amount": str(p.money.amount) if p.money else None,
            "commodity": p.money.commodity if p.money else None}
            for p in txn.postings]}


def sort_day_transactions(txns: list[dict]) -> list[dict]:
    """Greatest-to-least by absolute amount; journal order
    breaks ties (stable sort on the negated Decimal)."""
    return sorted(txns,
                  key=lambda t: -Decimal(t.get("sort_abs") or 0))


def fit_visible(total: int, rendered: int, capacity: int) -> int:
    """Rows to show in a cell that fits `capacity` rows.

    `rendered` may be capped below `total` by the renderer.
    When anything is hidden, one row is reserved for the
    "... +N more" overflow line. Mirrored by static/calendar.js
    (fitCount) so server tests pin the client behaviour."""
    if capacity <= 0:
        return 0
    visible = min(total, rendered, capacity)
    if total > visible and visible == capacity:
        visible -= 1  # make room for the overflow line
    return max(0, visible)


def cell_preview(txns: list[dict], capacity: int):
    """(shown, overflow_count) for a day cell of `capacity`
    transaction rows, overflow line included in the capacity."""
    shown = fit_visible(len(txns), len(txns), capacity)
    return txns[:shown], len(txns) - shown


def visible_weekdays(days: list[dict]) -> tuple[int, ...]:
    """Weekday columns to render (Mon=0): Mon-Fri always;
    Sat/Sun only when a transaction lands on that weekday."""
    cols = [0, 1, 2, 3, 4]
    for wd in (5, 6):
        if any(d["weekday"] == wd and d["count"] for d in days):
            cols.append(wd)
    return tuple(cols)


def grid_weeks(days: list[dict],
               weekdays: tuple[int, ...]) -> list[list]:
    """Days chunked into Monday-start weeks aligned to the
    visible weekday columns; None pads outside the range.
    Days on hidden weekdays are omitted (they are empty by
    construction of visible_weekdays)."""
    if not days:
        return []
    by_date = {d["date"]: d for d in days}
    first = date.fromisoformat(days[0]["date"])
    last = date.fromisoformat(days[-1]["date"])
    monday = first - timedelta(days=first.weekday())
    weeks = []
    while monday <= last:
        weeks.append([
            by_date.get((monday + timedelta(days=wd)).isoformat())
            for wd in weekdays])
        monday += timedelta(days=7)
    return weeks


def calendar_range(indexed_txns, begin: date, end: date,
                   filters: list[str], search_lower: str,
                   uncategorized: bool = False) -> dict:
    """Calendar data for [begin, end] from the filtered set.

    Every date in range is present (count 0 when empty).
    Per-day and range totals = expense postings of the shown
    transactions, per commodity (range total is exactly the
    sum of the days)."""
    if end < begin:
        begin, end = end, begin
    days: dict[str, dict] = {}
    day = begin
    while day <= end:
        iso = day.isoformat()
        days[iso] = {"date": iso, "weekday": day.weekday(),
                     "count": 0, "totals": {},
                     "transactions": []}
        day += timedelta(days=1)
    range_totals: dict[str, Decimal] = defaultdict(Decimal)
    count = 0
    for i, txn in indexed_txns:
        if not begin <= txn.date <= end:
            continue
        if not txn_matches(txn, filters):
            continue
        if not search_matches(txn, search_lower):
            continue
        if uncategorized and not txn_is_uncategorized(txn):
            continue
        count += 1
        entry = days[txn.date.isoformat()]
        entry["count"] += 1
        entry["transactions"].append(_txn_dict(i, txn))
        totals = entry["totals"]
        for p in txn.postings:
            eff = p.effective()
            if eff is None or not p.account.startswith("expenses:"):
                continue
            totals[eff.commodity] = totals.get(
                eff.commodity, Decimal(0)) + eff.amount
            range_totals[eff.commodity] += eff.amount
    ordered = [days[k] for k in sorted(days)]
    for entry in ordered:
        entry["transactions"] = sort_day_transactions(
            entry["transactions"])
        entry["totals"] = {k: str(v) for k, v in
                           sorted(entry["totals"].items())}
    span = (end - begin).days + 1
    return {
        "begin": begin.isoformat(), "end": end.isoformat(),
        "span": span, "layout": layout_for_span(span),
        "weekdays": visible_weekdays(ordered),
        "days": ordered,
        "totals": {k: str(v) for k, v in
                   sorted(range_totals.items())},
        "transaction_count": count}


def calendar_month(indexed_txns, month: str,
                   filters: list[str], search_lower: str,
                   uncategorized: bool = False) -> dict:
    """Month grid data; same shape as calendar_range plus the
    legacy "month" key (/api/calendar, prev/next nav)."""
    year, mon = int(month[:4]), int(month[5:7])
    begin = date(year, mon, 1)
    end = date(year, mon, _cal.monthrange(year, mon)[1])
    data = calendar_range(indexed_txns, begin, end, filters,
                          search_lower, uncategorized)
    data["month"] = f"{year:04d}-{mon:02d}"
    data["layout"] = "grid"  # a month is a grid, span or not
    return data


def calendar_for_display(indexed_txns, month: str, begin, end,
                         explicit_month: bool, filters,
                         search_lower: str,
                         uncategorized: bool = False) -> dict:
    """Calendar for a page's displayed range: <8 days columns,
    >=8 days grid over the range; an explicit month (prev/next
    nav) or a range over MAX_GRID_DAYS (quarter/year/all)
    falls back to the anchor month grid."""
    span = (end - begin).days + 1 if begin and end else None
    if explicit_month or span is None or span > MAX_GRID_DAYS:
        return calendar_month(indexed_txns, month, filters,
                              search_lower, uncategorized)
    data = calendar_range(indexed_txns, begin, end, filters,
                          search_lower, uncategorized)
    data["month"] = month
    return data
