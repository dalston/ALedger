"""services.period_labels — human labels for period buckets.

Purpose: one definition of dashboard bucket naming, shared by
services.period_compare / period_summary and rendered by web.
Months use the month name, weeks/days the weekday name; the
year is a subtle parenthesised sublabel centred below in
charts. Hover/table forms keep the exact numerical identity
(2026-11, 2026-W47) so repeated names stay distinguishable.
No HTML, no amounts.
"""
from __future__ import annotations

import calendar
from datetime import date

__all__ = ["bucket_meta", "range_label", "TITLES"]

TITLES = {"day": "Days", "week": "Weeks", "month": "Months",
          "quarter": "Quarters", "year": "Years"}


def bucket_meta(kind: str, begin: date, end: date,
                label_override: str | None = None) -> dict:
    """Label metadata for one calendar bucket.

    Returns label (chart line 1), sublabel (chart line 2,
    subtle), numeric_label, table_label (numerical + name),
    hover_label (name + numerical + exact range), group_key /
    group_label / series_key for grouped charts (month-of-year,
    quarter-of-year, ISO week-of-year; series = year)."""
    if kind == "month":
        label = calendar.month_name[begin.month]
        sublabel = f"({begin.year})"
        numeric = f"{begin.year:04d}-{begin.month:02d}"
        group, group_label, series = begin.month, label, begin.year
    elif kind == "week":
        iso = begin.isocalendar()
        label = begin.strftime("%A")  # Monday (ISO week start)
        sublabel = f"({iso[0]})"  # ISO year, matches numeric
        numeric = f"{iso[0]}-W{iso[1]:02d}"
        group, group_label, series = iso[1], f"W{iso[1]:02d}", iso[0]
    elif kind == "quarter":
        q = (begin.month - 1) // 3 + 1
        label = f"Q{q}"
        sublabel = f"({begin.year})"
        numeric = f"{begin.year}-Q{q}"
        group, group_label, series = q, label, begin.year
    elif kind == "year":
        label = str(begin.year)
        sublabel = ""
        numeric = label
        group, group_label, series = None, label, begin.year
    else:  # day
        label = begin.strftime("%A")
        sublabel = f"({begin.year})"
        numeric = begin.isoformat()
        group, group_label, series = begin.weekday(), label, begin.year
    if label_override:
        label = label_override
    name = f"{label} {sublabel}".strip()
    table = numeric if numeric == label else f"{numeric} · {name}"
    head = name if numeric == label and not sublabel else \
        f"{name} · {numeric}"
    hover = (head if begin == end else
             f"{head} · {begin.isoformat()} – "
             f"{end.isoformat()}")
    return {"kind": kind, "label": label, "sublabel": sublabel,
            "numeric_label": numeric, "table_label": table,
            "hover_label": hover, "group_key": group,
            "group_label": group_label, "series_key": series}


def range_label(period: str, begin: date | None,
                end: date | None, custom: bool = False) -> str:
    """Summary range label: named unit + exact dates.

    All/open ranges say so plainly; a custom finite range shows
    its dates and length (its previous comparable is the equal
    length immediately before it)."""
    if begin is None and end is None:
        return "All Time"
    if begin is None:
        return f"Until {end.isoformat()}"
    if end is None:
        return f"From {begin.isoformat()}"
    span = (begin.isoformat() if begin == end else
            f"{begin.isoformat()} – {end.isoformat()}")
    if custom:
        days = (end - begin).days + 1
        return f"{span} ({days} day{'s' if days != 1 else ''})"
    if period in ("day", "week", "month", "quarter", "year"):
        meta = bucket_meta(period, begin, end)
        name = f"{meta['label']} {meta['sublabel']}".strip()
        return f"{name} · {span}"
    return span
