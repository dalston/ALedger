"""services.period_compare — dashboard period comparisons.

Purpose: totals + deltas for the buckets each dashboard
preset compares (shared back-end; web renders, CLI/TUI may
reuse). No HTML, no logging of amounts.
Inputs: transactions already filtered by account/search/
  uncategorized (NOT by the dashboard period — comparisons
  reach outside it), preset, anchor date, optional today.
Outputs: list of sections {id, title, subtitle, buckets,
  summary}; bucket {label, begin, end, current, partial,
  count, totals{commodity:{income,expenses,net}},
  delta{commodity:{income,expenses,net,net_pct}},
  delta_label}.
Bucket definitions (exact):
  week    ISO Mon-Sun week containing anchor; 7 day buckets,
          delta vs same weekday previous week; summary =
          week total vs previous week.
  month   trailing 12 calendar months ending anchor month
          (delta vs previous month; anchor also carries
          yoy delta vs same month last year) + ISO weeks
          overlapping the anchor month (full Mon-Sun week
          totals, delta vs previous ISO week).
  quarter trailing 8 calendar quarters ending anchor
          quarter (delta vs previous quarter; anchor yoy)
          + 12 calendar months of anchor year with quarter
          subtotal buckets interleaved after each Q.
  year    trailing 5 calendar years ending anchor year
          (delta vs previous year) + 4 quarters and 12
          months of anchor year.
  day/all no comparison sections (existing widgets cover).
Invariants: Decimal only; income = -income: postings,
expenses = +expenses: postings, effective (@ cost) amounts;
per-commodity, never summed across commodities; partial =
bucket contains today and is not yet complete; current =
bucket contains anchor.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

__all__ = ["comparisons", "bucket_totals"]


def _totals(txns, begin, end):
    out: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"income": Decimal(0), "expenses": Decimal(0)})
    count = 0
    for txn in txns:
        if not (begin <= txn.date <= end):
            continue
        count += 1
        for p in txn.postings:
            eff = p.effective()
            if eff is None:
                continue
            if p.account.startswith("income:"):
                out[eff.commodity]["income"] += -eff.amount
            elif p.account.startswith("expenses:"):
                out[eff.commodity]["expenses"] += eff.amount
    for v in out.values():
        v["net"] = v["income"] - v["expenses"]
    return dict(out), count


bucket_totals = _totals


def _delta(cur, prev):
    out = {}
    for comm in sorted(set(cur) | set(prev)):
        c = cur.get(comm, {"income": Decimal(0),
                           "expenses": Decimal(0),
                           "net": Decimal(0)})
        p = prev.get(comm, {"income": Decimal(0),
                            "expenses": Decimal(0),
                            "net": Decimal(0)})
        pct = None
        if p["net"]:
            pct = float((c["net"] - p["net"]) / abs(p["net"]) * 100)
        out[comm] = {"income": c["income"] - p["income"],
                     "expenses": c["expenses"] - p["expenses"],
                     "net": c["net"] - p["net"], "net_pct": pct}
    return out


def _bucket(txns, label, begin, end, anchor, today,
            prev=None, delta_label="", yoy=None):
    totals, count = _totals(txns, begin, end)
    b = {"label": label, "begin": begin, "end": end,
         "current": begin <= anchor <= end,
         "partial": begin <= today <= end and (end > today or begin == end == today),
         "count": count, "totals": totals,
         "delta": {}, "delta_label": delta_label, "yoy": {}}
    if prev is not None:
        pt, _ = _totals(txns, prev[0], prev[1])
        b["delta"] = _delta(totals, pt)
    if yoy is not None:
        yt, _ = _totals(txns, yoy[0], yoy[1])
        b["yoy"] = _delta(totals, yt)
    return b


def _month_bounds(year, month):
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def _shift_month(year, month, steps):
    total = year * 12 + month - 1 + steps
    y, m = divmod(total, 12)
    return y, m + 1


def _quarter_bounds(year, q):
    first = 3 * (q - 1) + 1
    return (date(year, first, 1),
            _month_bounds(year, first + 2)[1])


def _months(txns, anchor, today, spans):
    """spans: [(year, month)] -> buckets, delta vs prev month;
    anchor month also yoy."""
    out = []
    for y, m in spans:
        begin, end = _month_bounds(y, m)
        py, pm = _shift_month(y, m, -1)
        yoy = _month_bounds(y - 1, m) \
            if (y, m) == (anchor.year, anchor.month) else None
        out.append(_bucket(
            txns, f"{y:04d}-{m:02d}", begin, end, anchor, today,
            prev=_month_bounds(py, pm),
            delta_label="vs prev month", yoy=yoy))
    return out


def _quarters(txns, anchor, today, spans):
    out = []
    aq = (anchor.month - 1) // 3 + 1
    for y, q in spans:
        begin, end = _quarter_bounds(y, q)
        py, pq = (y - 1, 4) if q == 1 else (y, q - 1)
        yoy = _quarter_bounds(y - 1, q) \
            if (y, q) == (anchor.year, aq) else None
        out.append(_bucket(
            txns, f"{y} Q{q}", begin, end, anchor, today,
            prev=_quarter_bounds(py, pq),
            delta_label="vs prev quarter", yoy=yoy))
    return out


def _section(sid, title, subtitle, buckets, summary=None):
    return {"id": sid, "title": title, "subtitle": subtitle,
            "buckets": buckets, "summary": summary}


def comparisons(txns, period, anchor, today=None):
    """Comparison sections for a dashboard preset."""
    today = today or date.today()
    txns = list(txns)
    if period == "week":
        monday = anchor - timedelta(days=anchor.weekday())
        days = []
        for i in range(7):
            d = monday + timedelta(days=i)
            prev = d - timedelta(days=7)
            days.append(_bucket(
                txns, d.strftime("%a %m-%d"), d, d, anchor, today,
                prev=(prev, prev),
                delta_label="vs same day last week"))
        summary = _bucket(
            txns, "Week total", monday, monday + timedelta(6),
            anchor, today,
            prev=(monday - timedelta(7), monday - timedelta(1)),
            delta_label="vs previous week")
        return [_section(
            "compare-days", "Days compared",
            "ISO week Mon–Sun; delta vs same day previous week",
            days, summary)]
    if period == "month":
        spans = [_shift_month(anchor.year, anchor.month, -i)
                 for i in range(11, -1, -1)]
        months = _months(txns, anchor, today, spans)
        m_begin, m_end = _month_bounds(anchor.year, anchor.month)
        monday = m_begin - timedelta(days=m_begin.weekday())
        weeks = []
        while monday <= m_end:
            sunday = monday + timedelta(6)
            iso = monday.isocalendar()
            weeks.append(_bucket(
                txns, f"{iso[0]}-W{iso[1]:02d} "
                      f"{monday:%m-%d}–{sunday:%m-%d}",
                monday, sunday, anchor, today,
                prev=(monday - timedelta(7),
                      sunday - timedelta(7)),
                delta_label="vs prev week"))
            monday += timedelta(7)
        return [
            _section("compare-months", "Months compared",
                     "Trailing 12 calendar months; delta vs "
                     "previous month (anchor also vs same "
                     "month last year)", months),
            _section("compare-weeks", "Weeks compared",
                     "ISO Mon–Sun weeks overlapping this month "
                     "(full-week totals); delta vs previous "
                     "week", weeks)]
    if period == "quarter":
        aq = (anchor.month - 1) // 3 + 1
        spans = []
        y, q = anchor.year, aq
        for _ in range(8):
            spans.append((y, q))
            y, q = (y - 1, 4) if q == 1 else (y, q - 1)
        quarters = _quarters(txns, anchor, today,
                             list(reversed(spans)))
        months = []
        year_months = _months(
            txns, anchor, today,
            [(anchor.year, m) for m in range(1, 13)])
        for i, b in enumerate(year_months):
            months.append(b)
            if (i + 1) % 3 == 0:
                q = (i + 1) // 3
                begin, end = _quarter_bounds(anchor.year, q)
                sub = _bucket(txns, f"{anchor.year} Q{q} total",
                              begin, end, anchor, today)
                sub["subtotal"] = True
                months.append(sub)
        return [
            _section("compare-quarters", "Quarters compared",
                     "Trailing 8 calendar quarters; delta vs "
                     "previous quarter (anchor also vs same "
                     "quarter last year)", quarters),
            _section("compare-year-months",
                     f"Months of {anchor.year}",
                     "Calendar months with quarter subtotals; "
                     "delta vs previous month", months)]
    if period == "year":
        years = []
        for y in range(anchor.year - 4, anchor.year + 1):
            years.append(_bucket(
                txns, str(y), date(y, 1, 1), date(y, 12, 31),
                anchor, today,
                prev=(date(y - 1, 1, 1), date(y - 1, 12, 31)),
                delta_label="vs prev year"))
        quarters = _quarters(
            txns, anchor, today,
            [(anchor.year, q) for q in range(1, 5)])
        months = _months(
            txns, anchor, today,
            [(anchor.year, m) for m in range(1, 13)])
        return [
            _section("compare-years", "Years compared",
                     "Trailing 5 calendar years; delta vs "
                     "previous year", years),
            _section("compare-year-quarters",
                     f"Quarters of {anchor.year}",
                     "Calendar quarters; delta vs previous "
                     "quarter", quarters),
            _section("compare-year-months",
                     f"Months of {anchor.year}",
                     "Calendar months; delta vs previous "
                     "month", months)]
    return []
