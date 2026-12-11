"""web.dashboard_edit — dashboard edit forms, calendar, edit JS.

Split from web.dashboard to keep modules <= 300 lines. Renders the
add-entry / rename-category / recategorize forms, the calendar
month grid (server-rendered for the latest transaction month, then
refreshed via GET /api/calendar), per-transaction edit/tag/undo
buttons. The vanilla JS lives in web.dashboard_js.
No CDN, no external URLs; cookie auth rides along same-origin.
Invariants: every journal/user string is html.escape'd server-side;
JS builds DOM with textContent/createElement only (never innerHTML
with data), so descriptions cannot inject markup. Viewer read-only
is server-enforced: forms render for everyone and the server's 403
message is shown in #edit-status.
"""
from __future__ import annotations

import calendar as _calendar
import html
from datetime import date
from decimal import Decimal, InvalidOperation

__all__ = ["EDIT_CSS", "edit_forms", "calendar_section",
           "txn_actions", "txn_tags"]

EDIT_CSS = """
.edit-form{display:flex;flex-wrap:wrap;gap:8px;align-items:end;
margin-bottom:16px}
.edit-form label{display:flex;flex-direction:column;gap:4px;
font-size:.85rem;color:var(--muted)}
#edit-status{min-height:1.5em;color:var(--accent);font-weight:600}
.txn-actions button{margin:0 4px 4px 0;padding:2px 8px;
font-size:.85rem}
.calendar-grid td{width:14.28%;height:64px}
.calendar-grid .day{font-weight:600}
.calendar-grid .total{display:block;font-size:.85rem}
.calendar-grid .count{display:block;font-size:.8rem;
color:var(--muted)}
.cal-nav{display:flex;gap:8px;align-items:center;margin-bottom:8px}
.cal-nav h3{margin:0}
"""


def _esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _field(name: str, label: str, kind: str = "text",
           required: bool = False, placeholder: str = "") -> str:
    req = " required" if required else ""
    ph = f' placeholder="{_esc(placeholder)}"' if placeholder else ""
    extra = ' inputmode="decimal"' if name == "amount" else ""
    return (f'<label>{_esc(label)}<input name="{_esc(name)}" '
            f'type="{kind}"{req}{ph}{extra}></label>')


def edit_forms() -> str:
    """Add-entry, rename-category and recategorize forms."""
    add = "".join([
        _field("date", "Date", "date"),
        _field("description", "Description", required=True),
        _field("account", "Account", required=True,
               placeholder="expenses:food:grocery"),
        _field("amount", "Amount", required=True, placeholder="12.50"),
        _field("tag", "Tag (optional)"),
    ])
    rename = "".join([
        _field("old", "Current category", required=True,
               placeholder="expenses:food"),
        _field("new", "New category", required=True,
               placeholder="expenses:groceries"),
    ])
    return f"""<section id="edit"><h2>Edit</h2>
<h3>Add entry</h3>
<form id="add-entry-form" class="edit-form">{add}
<button type="submit">Add entry</button></form>
<h3>Rename category</h3>
<form id="rename-category-form" class="edit-form">{rename}
<button type="submit">Rename category</button></form>
<h3>Recategorize</h3>
<div class="edit-form">
<label><input id="recategorize-all" type="checkbox">
Also re-check categorized expenses</label>
<button id="recategorize-preview" type="button">
Preview recategorize</button>
<button id="recategorize-confirm" type="button" disabled>
Confirm recategorize</button></div>
<div id="recategorize-result"></div>
</section>
<p id="edit-status" role="status" aria-live="polite"></p>"""


def _counter(txn: dict) -> dict:
    """First non-bank posting (the entry API's counter-account)."""
    for p in txn.get("postings", []):
        if not str(p.get("account", "")).startswith("assets:bank:"):
            return p
    postings = txn.get("postings", [])
    return postings[0] if postings else {}


def txn_tags(txn: dict) -> str:
    return ", ".join(_esc(t) for t in txn.get("tags", []))


def txn_actions(txn: dict) -> str:
    """Edit/Tag/Undo buttons; data-* carries prompt prefill values
    (attribute-escaped). Undo is the entry API's global last-op
    undo, offered per row for convenience."""
    counter = _counter(txn)
    index = txn.get("index", "")
    return (
        f'<span class="txn-actions" data-index="{_esc(index)}" '
        f'data-date="{_esc(txn.get("date", ""))}" '
        f'data-description="{_esc(txn.get("description", ""))}" '
        f'data-account="{_esc(counter.get("account", ""))}" '
        f'data-amount="{_esc(counter.get("amount", ""))}">'
        '<button type="button" data-action="edit">Edit</button>'
        '<button type="button" data-action="tag">Tag</button>'
        '<button type="button" data-action="undo">Undo</button>'
        "</span>")


def _month_of(transactions: list[dict]) -> tuple[int, int]:
    dates = [str(t.get("date", "")) for t in transactions]
    dates = [d for d in dates if len(d) == 10]
    if dates:
        latest = max(dates)
        return int(latest[:4]), int(latest[5:7])
    today = date.today()
    return today.year, today.month


def calendar_section(transactions: list[dict]) -> str:
    """Month grid for the latest transaction month. Per-day totals
    are expense postings per commodity (same as /api/calendar);
    JS refreshes the grid from the API and handles prev/next."""
    year, month = _month_of(transactions)
    month_key = f"{year:04d}-{month:02d}"
    counts: dict[int, int] = {}
    totals: dict[int, dict[str, Decimal]] = {}
    for txn in transactions:
        day = str(txn.get("date", ""))
        if not day.startswith(month_key):
            continue
        d = int(day[8:10])
        counts[d] = counts.get(d, 0) + 1
        for p in txn.get("postings", []):
            if not str(p.get("account", "")).startswith("expenses:") \
                    or p.get("amount") is None:
                continue
            try:
                amount = Decimal(str(p["amount"]))
            except InvalidOperation:
                continue
            commodity = p.get("commodity") or "USD"
            totals.setdefault(d, {})[commodity] = \
                totals.setdefault(d, {}).get(commodity, Decimal(0)) \
                + amount
    cells = []
    for week in _calendar.monthcalendar(year, month):
        row = []
        for day in week:
            if not day:
                row.append("<td></td>")
                continue
            total_html = "".join(
                f'<span class="total">{_esc(amount)} '
                f'{_esc(commodity)}</span>'
                for commodity, amount in sorted(
                    totals.get(day, {}).items()))
            count = counts.get(day, 0)
            count_html = (f'<span class="count">{count} txn</span>'
                          if count else "")
            row.append(f'<td><span class="day">{day}</span>'
                       f"{total_html}{count_html}</td>")
        cells.append(f"<tr>{''.join(row)}</tr>")
    title = f"{_calendar.month_name[month]} {year}"
    return f"""<section id="calendar" data-month="{month_key}">
<h2>Calendar</h2>
<div class="cal-nav">
<button id="calendar-prev" type="button">Previous month</button>
<h3 id="calendar-title">{_esc(title)}</h3>
<button id="calendar-next" type="button">Next month</button></div>
<div class="table-wrap"><table class="calendar-grid"><thead><tr>
<th>Mon</th><th>Tue</th><th>Wed</th><th>Thu</th><th>Fri</th>
<th>Sat</th><th>Sun</th></tr></thead>
<tbody id="calendar-body">{''.join(cells)}</tbody></table></div>
<div id="calendar-day"></div>
</section>"""


