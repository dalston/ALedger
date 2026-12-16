"""web.views_extra — Calendar + Workflows parity pages."""
from __future__ import annotations

import calendar as _cal
from datetime import date

from .shell import esc

__all__ = ["calendar_view", "workflows_view"]


def calendar_view(data, can_write, search_bar):
    cal = data["calendar"]
    year, month = int(cal["month"][:4]), int(cal["month"][5:7])
    title = f"{_cal.month_name[month]} {year}"
    lead = date(year, month, 1).weekday()
    cells = ['<div class="cal-day" aria-hidden="true"></div>'] * lead
    today = date.today().isoformat()
    for day in cal["days"]:
        totals = "".join(
            f'<span class="total amount-neg">{esc(v)} {esc(k)}</span>'
            for k, v in day["totals"].items())
        count = (f'<span class="count">{day["count"]} txn</span>'
                 if day["count"] else "")
        cls = "cal-day today" if day["date"] == today else "cal-day"
        cells.append(
            f'<div class="{cls}" tabindex="0" '
            f'data-date="{esc(day["date"])}">'
            f'<span class="d">{int(day["date"][8:10])}</span>'
            f'{totals}{count}</div>')
    dow = "".join(f'<div class="cal-dow">{d}</div>'
                  for d in ("Mon", "Tue", "Wed", "Thu", "Fri",
                            "Sat", "Sun"))
    totals = " · ".join(f"{esc(v)} {esc(k)}"
                         for k, v in cal["totals"].items())
    return f"""{search_bar(data, 'calendar')}
<div class="cal-head"><h2 id="calendar-title">{esc(title)}</h2>
<button type="button" disabled title="Not yet migrated">
Forecast</button>
<button id="calendar-prev" type="button">◀ Prev</button>
<button id="calendar-today" type="button">Today</button>
<button id="calendar-next" type="button">Next ▶</button></div>
<div class="cal-grid" id="calendar-grid"
 data-month="{esc(cal['month'])}">{dow}{''.join(cells)}</div>
<div class="cal-summary">Month expenses: {totals or '—'}</div>
{('<div class="empty">No transactions match the current '
  'filters this month — press Alt+A to clear them '
  '(date range is kept)</div>'
  if (data.get("account_filters") or data.get("search"))
  and not data.get("month_filtered_count") else '')}
<div id="calendar-day"></div>"""


def workflows_view(data, can_write, search_bar):
    filters = data.get("account_filters") or (
        [data["account_filter"]]
        if data.get("account_filter") else [])
    count = data.get("filtered_count", data.get("txn_total", 0))
    scope = (", ".join(filters) if filters
             else "All Transactions")
    summary = (f'<p class="filter-summary">Account filter: '
               f'{esc(scope)} · {count} transaction(s) in '
               f'the current period'
               + (f' · search “{esc(data["search"])}”'
                  if data.get("search") else "")
               + "</p>")
    if (filters or data.get("search")) and not count:
        summary += ('<div class="empty">No transactions match '
                    'the current filters — press Alt+A to clear '
                    'them (date range is kept). Workflows '
                    'themselves are not transactions and stay '
                    'listed below.</div>')
    rows = "".join(
        f'<tr><td>{esc(w["name"])}</td>'
        f'<td>{len(w.get("steps", []))} step(s)</td>'
        f'<td>{esc(w.get("schedule") or "—")}</td>'
        f'<td><button type="button" class="wf-run" '
        f'data-name="{esc(w["name"])}" '
        f'{"disabled" if not can_write else ""}>Run</button></td></tr>'
        for w in data["workflows"])
    body = (f'<div class="table-wrap"><table><thead><tr><th>Name</th>'
            f'<th>Steps</th><th>Schedule</th><th></th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>' if rows else
            '<div class="empty">No workflows yet. Create one with '
            '<kbd>aledger workflow add</kbd>.</div>')
    return f"""{search_bar(data, 'workflows')}{summary}
<div class="toolbar"><h2>Workflows</h2>
<button type="button" disabled title="Not yet migrated">
+ New Workflow</button>
<button type="button" disabled title="Not yet migrated">
Import</button></div>
<p>Allowlisted commands only; never shell. Running an existing
workflow requires editor/owner.</p>
<p class="not-migrated">Not yet migrated: creating / editing /
importing / exporting workflows from the web (CLI:
<kbd>aledger workflow</kbd>).</p>
{body}<div id="wf-run-output"></div>"""


