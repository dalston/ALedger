"""web.calendar_view — Calendar page (thin adapter).

All computation lives in services.calendar; this module only
renders it: week grid (>=8-day ranges / month) or side-by-side
day columns (<8 days), plus one hidden <template> per day
holding that day's full right-panel Transactions list, which
static/calendar.js clones into the panel on day select.
Account colours ride data-account (account-colors.js); action
icons are txn_actions.mini_txn_rows, viewer-gated by caller.
"""
from __future__ import annotations

import calendar as _cal
from datetime import date

from ..services.calendar import WEEKDAY_NAMES, grid_weeks
from .html import esc
from .txn_actions import mini_txn_rows

__all__ = ["calendar_view", "RENDER_CAP"]

# Rows rendered per grid cell; calendar.js clips further to
# the cell's real height and counts the rest as overflow.
# 20 rows is past any sane cell (see calendar.css height cap).
RENDER_CAP = 20


def _totals_html(day) -> str:
    return "".join(
        f'<span class="cal-total total amount-neg">'
        f'{esc(v)} {esc(k)}</span>'
        for k, v in day["totals"].items())


def _cell_txn(t) -> str:
    flow = t.get("flow") or {}
    account = flow.get("destination") or t.get("account") or ""
    label = flow.get("destination_label") or account
    tip = flow.get("from_tip") or ""
    return (f'<span class="cal-txn">'
            f'<span class="cal-txn-desc dest-only" tabindex="0" '
            f'data-account="{esc(account)}" '
            f'data-tip="{esc(tip)}" '
            f'title="{esc(label + (" — " + tip if tip else ""))}">'
            f'{esc(t["description"])}</span>'
            f'<span class="num cal-txn-amt">'
            f'{esc(t.get("amount") or "")}</span></span>')


def _day_label(day) -> str:
    totals = ", ".join(f"{v} {k}"
                        for k, v in day["totals"].items())
    return (f'{day["date"]}, {day["count"]} transaction(s)'
            + (f', expenses {totals}' if totals else ''))


def _grid_cell(day, today: str) -> str:
    if day is None:
        return ('<div class="cal-day cal-blank" '
                'aria-hidden="true"></div>')
    txns = day["transactions"]
    rows = "".join(_cell_txn(t) for t in txns[:RENDER_CAP])
    cls = "cal-day today" if day["date"] == today else "cal-day"
    return (
        f'<div class="{cls}" tabindex="0" role="button" '
        f'aria-pressed="false" aria-label="{esc(_day_label(day))}" '
        f'data-date="{esc(day["date"])}" '
        f'data-count="{day["count"]}">'
        f'<span class="cal-day-head">'
        f'<span class="d">{int(day["date"][8:10])}</span>'
        f'<span class="cal-totals">{_totals_html(day)}</span>'
        f'</span>'
        f'<span class="cal-txns">{rows}</span>'
        f'<span class="cal-more" hidden></span></div>')


def _grid(cal) -> str:
    weekdays = tuple(cal.get("weekdays") or (0, 1, 2, 3, 4))
    dow = "".join(f'<div class="cal-dow">{WEEKDAY_NAMES[wd]}</div>'
                  for wd in weekdays)
    today = date.today().isoformat()
    cells = "".join(_grid_cell(day, today)
                    for week in grid_weeks(cal["days"], weekdays)
                    for day in week)
    return (f'<div class="cal-grid" id="calendar-grid" '
            f'style="--cal-cols:{len(weekdays)}" '
            f'data-layout="grid" data-month="{esc(cal["month"])}" '
            f'data-begin="{esc(cal.get("begin") or "")}" '
            f'data-end="{esc(cal.get("end") or "")}">'
            f'{dow}{cells}</div>')


def _columns(cal, can_write: bool) -> str:
    today = date.today().isoformat()
    cols = []
    for day in cal["days"]:
        d = date.fromisoformat(day["date"])
        head = (f'{WEEKDAY_NAMES[d.weekday()]} '
                f'{_cal.month_abbr[d.month]} {d.day}')
        cls = "cal-col today" if day["date"] == today else "cal-col"
        cols.append(
            f'<section class="{cls}" tabindex="0" '
            f'aria-label="{esc(_day_label(day))}" '
            f'data-date="{esc(day["date"])}" '
            f'data-count="{day["count"]}">'
            f'<div class="cal-col-head">'
            f'<span class="cal-col-date">{esc(head)}</span>'
            f'<span class="cal-totals">{_totals_html(day)}</span>'
            f'</div>'
            f'<div class="cal-col-txns">'
            f'{mini_txn_rows(day["transactions"], can_write)}'
            f'</div></section>')
    return (f'<div class="cal-cols" id="calendar-grid" '
            f'data-layout="columns" '
            f'data-month="{esc(cal["month"])}" '
            f'data-begin="{esc(cal.get("begin") or "")}" '
            f'data-end="{esc(cal.get("end") or "")}">'
            f'{"".join(cols)}</div>')


def _templates(cal, can_write: bool) -> str:
    """Full per-day lists for the right-panel Transactions tab.
    Grid only: day columns already show every transaction."""
    if cal.get("layout") == "columns":
        return ""
    return "".join(
        f'<template data-cal-day="{esc(day["date"])}">'
        f'{mini_txn_rows(day["transactions"], can_write)}'
        f'</template>'
        for day in cal["days"] if day["count"])


def _is_month(cal) -> bool:
    month = cal.get("month") or ""
    if not month or not cal.get("begin") or not cal.get("end"):
        return False
    last = _cal.monthrange(int(month[:4]), int(month[5:7]))[1]
    return (cal["begin"] == f"{month}-01"
            and cal["end"] == f"{month}-{last:02d}")


def _title(cal) -> str:
    begin, end = cal.get("begin"), cal.get("end")
    month = cal.get("month") or ""
    if _is_month(cal):
        return f"{_cal.month_name[int(month[5:7])]} {month[:4]}"
    if begin and end:
        return begin if begin == end else f"{begin} – {end}"
    return month


def calendar_view(data, can_write, search_bar):
    cal = data["calendar"]
    layout = cal.get("layout") or "grid"
    body = (_columns(cal, can_write) if layout == "columns"
            else _grid(cal))
    totals = " · ".join(f"{esc(v)} {esc(k)}"
                         for k, v in cal["totals"].items())
    empty = ('<div class="empty">No transactions match the '
             'current filters in this range — press '
             'Alt+Shift+A to clear them (date range is kept)'
             '</div>'
             if (data.get("account_filters") or data.get("search"))
             and not cal.get("transaction_count") else '')
    return f"""{search_bar(data, 'calendar')}
<div class="cal-head"><h2 id="calendar-title">{esc(_title(cal))}</h2>
<button type="button" disabled title="Not yet migrated">
Forecast</button>
<button id="calendar-prev" type="button">◀ Prev</button>
<button id="calendar-today" type="button">Today</button>
<button id="calendar-next" type="button">Next ▶</button></div>
{body}
<div class="cal-summary">{'Month expenses' if _is_month(cal) else 'Expenses'}: {totals or '—'} · {cal.get('transaction_count', 0)} transaction(s)</div>
{empty}
<div id="calendar-day"></div>
{_templates(cal, can_write)}"""
