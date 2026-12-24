"""services.period_totals — indexed income/expense totals.

Purpose: per-commodity income/expenses/net + transaction and
uncategorized counts for any date range, fast enough for
All-Time sections with hundreds of week buckets (sorted dates
+ Decimal prefix sums per commodity, bisect per range; no
bucket ever rescans the journal).
Invariants: Decimal only; income = -income: postings,
expenses = +expenses: postings, effective (@ cost) amounts;
per-commodity, never summed across commodities; a commodity
appears only when a flow posting falls in the range.
Inputs are duck-typed transactions (date + postings with
account/effective()), already account/search filtered by the
caller. No HTML, nothing logged.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date
from decimal import Decimal

from .filtering import txn_is_uncategorized
from .period_labels import bucket_meta

__all__ = ["TotalsIndex", "bucket_totals", "delta_totals",
           "make_bucket"]

_ZERO = {"income": Decimal(0), "expenses": Decimal(0),
         "net": Decimal(0)}


class TotalsIndex:
    """Range totals over one filtered transaction set."""

    def __init__(self, txns):
        txns = list(txns)
        self.dates = sorted(t.date for t in txns)
        self.uncat_dates = sorted(
            t.date for t in txns if txn_is_uncategorized(t))
        events: dict[str, list] = defaultdict(list)
        for txn in txns:
            for p in txn.postings:
                eff = p.effective()
                if eff is None:
                    continue
                if p.account.startswith("income:"):
                    events[eff.commodity].append(
                        (txn.date, -eff.amount, Decimal(0)))
                elif p.account.startswith("expenses:"):
                    events[eff.commodity].append(
                        (txn.date, Decimal(0), eff.amount))
        self._series = {}
        for comm, rows in events.items():
            rows.sort(key=lambda r: r[0])
            inc, exp = [Decimal(0)], [Decimal(0)]
            for _d, i, e in rows:
                inc.append(inc[-1] + i)
                exp.append(exp[-1] + e)
            self._series[comm] = (
                [r[0] for r in rows], inc, exp)

    @staticmethod
    def _count(dates, begin, end):
        lo = bisect_left(dates, begin) if begin else 0
        hi = bisect_right(dates, end) if end else len(dates)
        return max(0, hi - lo)

    def totals(self, begin=None, end=None):
        """(totals, count, uncategorized_count) for a range;
        either bound may be None (open)."""
        out = {}
        for comm, (dates, inc, exp) in self._series.items():
            lo = bisect_left(dates, begin) if begin else 0
            hi = bisect_right(dates, end) if end else len(dates)
            if hi <= lo:
                continue
            income = inc[hi] - inc[lo]
            expenses = exp[hi] - exp[lo]
            out[comm] = {"income": income, "expenses": expenses,
                         "net": income - expenses}
        return (out, self._count(self.dates, begin, end),
                self._count(self.uncat_dates, begin, end))


def bucket_totals(txns, begin, end):
    """Compatibility wrapper: (totals, count) for one range."""
    totals, count, _uncat = TotalsIndex(txns).totals(begin, end)
    return totals, count


def delta_totals(cur, prev):
    """Per-commodity current-minus-previous, net % of |prev|."""
    out = {}
    for comm in sorted(set(cur) | set(prev)):
        c, p = cur.get(comm, _ZERO), prev.get(comm, _ZERO)
        pct = None
        if p["net"]:
            pct = float((c["net"] - p["net"])
                        / abs(p["net"]) * 100)
        out[comm] = {"income": c["income"] - p["income"],
                     "expenses": c["expenses"] - p["expenses"],
                     "net": c["net"] - p["net"], "net_pct": pct}
    return out


def make_bucket(index: TotalsIndex, kind, begin, end, anchor,
                today, prev=None, delta_label="", yoy=None,
                label_override=None, subtotal=False):
    """One comparison bucket dict (see period_compare)."""
    totals, count, uncat = index.totals(begin, end)
    bucket = {
        **bucket_meta(kind, begin, end, label_override),
        "begin": begin, "end": end,
        "current": bool(anchor and begin <= anchor <= end),
        "partial": bool(begin <= today <= end
                        and (end > today or begin == end == today)),
        "count": count, "uncategorized_count": uncat,
        "totals": totals, "delta": {}, "delta_label": delta_label,
        "yoy": {}, "subtotal": subtotal}
    if prev is not None:
        bucket["delta"] = delta_totals(
            totals, index.totals(prev[0], prev[1])[0])
    if yoy is not None:
        bucket["yoy"] = delta_totals(
            totals, index.totals(yoy[0], yoy[1])[0])
    return bucket
