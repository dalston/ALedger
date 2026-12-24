"""services.period_compare — dashboard period comparisons.

Purpose: totals + deltas for the buckets each dashboard range
compares (shared back-end; web renders). No HTML/logging.
Inputs: transactions already filtered by account/search/
  uncategorized (NOT range-bound), preset, anchor, today,
  resolved begin/end + custom flag.
Outputs: sections {id, title, subtitle, kind, grouped,
  series, metric, buckets, summary}; bucket {label, sublabel,
  numeric_label, table_label, hover_label, group_key,
  group_label, series_key, kind, begin, end, current,
  partial, count, uncategorized_count, totals, delta,
  delta_label, yoy, subtotal}. Labels: services.period_labels
  (month/weekday names, year sublabel, numerical hover).
Bucket definitions (exact):
  week    ISO Mon-Sun week containing anchor; 7 day buckets
          (weekday labels), delta vs same weekday previous
          week; summary = week total vs previous week.
  month   trailing 12 calendar months ending anchor month
          (delta vs previous month; anchor also yoy) + ISO
          weeks overlapping the anchor month (full Mon-Sun
          totals, Monday labels, delta vs previous week).
  quarter trailing 8 calendar quarters ending anchor quarter
          (delta vs previous; anchor yoy; chart grouped by
          quarter-of-year) + 12 months of anchor year with
          quarter subtotals interleaved after each Q.
  year    trailing 5 calendar years + 4 quarters and 12
          months of anchor year.
  all / custom
          every calendar unit the filtered data (all) or the
          selected range (custom) spans, shown only when at
          least 2 units are spanned: Years, Quarters, Months,
          Weeks (full-unit totals; custom units overlap the
          range). Months chart always grouped by month-of-
          year; Quarters grouped when >4 buckets, Weeks when
          >52 (grouped chart = net bars, colour = year, table
          stays chronological). Delta vs previous unit;
          latest bucket also yoy for months/quarters.
  day     no comparison sections (Summary covers the day).
Invariants: Decimal, per-commodity (services.period_totals);
partial = bucket contains today and is not yet complete;
current = bucket contains anchor (all: latest data date;
custom: none, the range itself is the selection).
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from .period_labels import TITLES
from .period_totals import TotalsIndex, bucket_totals, make_bucket

__all__ = ["comparisons", "bucket_totals"]


def _month_bounds(year, month):
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def _shift_month(year, month, steps):
    total = year * 12 + month - 1 + steps
    y, m = divmod(total, 12)
    return y, m + 1


def _quarter_bounds(year, q):
    first = 3 * (q - 1) + 1
    return date(year, first, 1), _month_bounds(year, first + 2)[1]


def _prev_quarter(year, q):
    return (year - 1, 4) if q == 1 else (year, q - 1)


def _months(index, anchor, today, spans, yoy_span=None):
    out = []
    for y, m in spans:
        begin, end = _month_bounds(y, m)
        prev = _month_bounds(*_shift_month(y, m, -1))
        yoy = (_month_bounds(y - 1, m)
               if (y, m) == yoy_span else None)
        out.append(make_bucket(
            index, "month", begin, end, anchor, today,
            prev=prev, delta_label="vs prev month", yoy=yoy))
    return out


def _quarters(index, anchor, today, spans, yoy_span=None):
    out = []
    for y, q in spans:
        begin, end = _quarter_bounds(y, q)
        yoy = (_quarter_bounds(y - 1, q)
               if (y, q) == yoy_span else None)
        out.append(make_bucket(
            index, "quarter", begin, end, anchor, today,
            prev=_quarter_bounds(*_prev_quarter(y, q)),
            delta_label="vs prev quarter", yoy=yoy))
    return out


def _years(index, anchor, today, years):
    return [make_bucket(
        index, "year", date(y, 1, 1), date(y, 12, 31),
        anchor, today,
        prev=(date(y - 1, 1, 1), date(y - 1, 12, 31)),
        delta_label="vs prev year") for y in years]


def _weeks(index, anchor, today, mondays):
    return [make_bucket(
        index, "week", monday, monday + timedelta(6),
        anchor, today,
        prev=(monday - timedelta(7), monday - timedelta(1)),
        delta_label="vs prev week") for monday in mondays]


def _section(kind, subtitle, buckets, summary=None,
             grouped=False):
    return {
        "id": f"compare-{kind}s", "title": TITLES[kind],
        "subtitle": subtitle, "kind": kind,
        "grouped": grouped,
        "series": (sorted({b["series_key"] for b in buckets
                           if not b.get("subtotal")})
                   if grouped else []),
        "metric": "net" if grouped else "income-expenses",
        "buckets": buckets, "summary": summary}


_GROUP_NOTE = (" Chart grouped by {what} (net bars, colour = "
               "year); table chronological.")


def _span_sections(index, txns, today, begin, end, custom):
    """All/custom: units spanned, each shown at >=2 units."""
    if not txns:
        return []
    lo = min(t.date for t in txns)
    hi = max(t.date for t in txns)
    first = max(lo, begin) if begin else lo
    last = min(hi, end) if end else hi
    if first > last:
        return []
    anchor = None if custom else last
    scope = ("overlapping the selected range (full-unit "
             "totals)" if custom else "spanned by the filtered data")
    sections = []
    if last.year > first.year:
        sections.append(_section(
            "year", f"Calendar years {scope}; delta vs "
            "previous year",
            _years(index, anchor, today,
                   range(first.year, last.year + 1))))
    q_first = first.year * 4 + (first.month - 1) // 3
    q_last = last.year * 4 + (last.month - 1) // 3
    if q_last > q_first:
        spans = [(q // 4, q % 4 + 1)
                 for q in range(q_first, q_last + 1)]
        grouped = len(spans) > 4
        sections.append(_section(
            "quarter", f"Calendar quarters {scope}; delta vs "
            "previous quarter (latest also vs same quarter "
            "last year)" + (_GROUP_NOTE.format(
                what="quarter of year") if grouped else ""),
            _quarters(index, anchor, today, spans,
                      yoy_span=spans[-1]), grouped=grouped))
    m_first = first.year * 12 + first.month - 1
    m_last = last.year * 12 + last.month - 1
    if m_last > m_first:
        spans = [(m // 12, m % 12 + 1)
                 for m in range(m_first, m_last + 1)]
        sections.append(_section(
            "month", f"Calendar months {scope}; delta vs "
            "previous month (latest also vs same month last "
            "year)" + _GROUP_NOTE.format(what="month of year"),
            _months(index, anchor, today, spans,
                    yoy_span=spans[-1]), grouped=True))
    monday = first - timedelta(days=first.weekday())
    last_monday = last - timedelta(days=last.weekday())
    if last_monday > monday:
        mondays = []
        while monday <= last_monday:
            mondays.append(monday)
            monday += timedelta(7)
        grouped = len(mondays) > 52
        sections.append(_section(
            "week", f"ISO Mon–Sun weeks {scope}; delta vs "
            "previous week" + (_GROUP_NOTE.format(
                what="ISO week of year") if grouped else ""),
            _weeks(index, anchor, today, mondays),
            grouped=grouped))
    return sections


def comparisons(txns, period, anchor, today=None, begin=None,
                end=None, custom=False):
    """Comparison sections for a dashboard range/preset."""
    today = today or date.today()
    txns = list(txns)
    index = TotalsIndex(txns)
    if period == "all" or custom:
        return _span_sections(index, txns, today, begin, end,
                              custom)
    if period == "week":
        monday = anchor - timedelta(days=anchor.weekday())
        days = []
        for i in range(7):
            d = monday + timedelta(days=i)
            prev = d - timedelta(days=7)
            days.append(make_bucket(
                index, "day", d, d, anchor, today,
                prev=(prev, prev),
                delta_label="vs same day last week"))
        summary = make_bucket(
            index, "week", monday, monday + timedelta(6),
            anchor, today,
            prev=(monday - timedelta(7),
                  monday - timedelta(1)),
            delta_label="vs previous week",
            label_override="Week total")
        return [_section(
            "day", "ISO week Mon–Sun; delta vs same day "
            "previous week", days, summary)]
    if period == "month":
        spans = [_shift_month(anchor.year, anchor.month, -i)
                 for i in range(11, -1, -1)]
        months = _months(index, anchor, today, spans,
                         yoy_span=spans[-1])
        m_begin, m_end = _month_bounds(anchor.year,
                                       anchor.month)
        monday = m_begin - timedelta(days=m_begin.weekday())
        mondays = []
        while monday <= m_end:
            mondays.append(monday)
            monday += timedelta(7)
        return [
            _section("month", "Trailing 12 calendar months; "
                     "delta vs previous month (current also "
                     "vs same month last year)", months),
            _section("week", "ISO Mon–Sun weeks overlapping "
                     "this month (full-week totals); delta "
                     "vs previous week",
                     _weeks(index, anchor, today, mondays))]
    if period == "quarter":
        aq = (anchor.month - 1) // 3 + 1
        spans, y, q = [], anchor.year, aq
        for _ in range(8):
            spans.append((y, q))
            y, q = _prev_quarter(y, q)
        spans.reverse()
        quarters = _quarters(index, anchor, today, spans,
                             yoy_span=spans[-1])
        months = []
        year_months = _months(
            index, anchor, today,
            [(anchor.year, m) for m in range(1, 13)],
            yoy_span=(anchor.year, anchor.month))
        for i, bucket in enumerate(year_months):
            months.append(bucket)
            if (i + 1) % 3 == 0:
                q = (i + 1) // 3
                q_begin, q_end = _quarter_bounds(anchor.year, q)
                months.append(make_bucket(
                    index, "quarter", q_begin, q_end, anchor,
                    today, label_override=f"Q{q} total",
                    subtotal=True))
        return [
            _section("quarter", "Trailing 8 calendar quarters; "
                     "delta vs previous quarter (current also "
                     "vs same quarter last year)"
                     + _GROUP_NOTE.format(
                         what="quarter of year"),
                     quarters, grouped=True),
            _section("month", f"Calendar months of "
                     f"{anchor.year} with quarter subtotals; "
                     "delta vs previous month", months)]
    if period == "year":
        quarters = _quarters(
            index, anchor, today,
            [(anchor.year, q) for q in range(1, 5)],
            yoy_span=(anchor.year,
                      (anchor.month - 1) // 3 + 1))
        months = _months(
            index, anchor, today,
            [(anchor.year, m) for m in range(1, 13)],
            yoy_span=(anchor.year, anchor.month))
        return [
            _section("year", "Trailing 5 calendar years; "
                     "delta vs previous year",
                     _years(index, anchor, today,
                            range(anchor.year - 4,
                                  anchor.year + 1))),
            _section("quarter", f"Calendar quarters of "
                     f"{anchor.year}; delta vs previous "
                     "quarter", quarters),
            _section("month", f"Calendar months of "
                     f"{anchor.year}; delta vs previous "
                     "month", months)]
    return []
