"""web.views_extra — Transactions/Calendar/Workflows pages.

Calendar rendering lives in web.calendar_view (computation in
services.calendar); re-exported here for web.views."""
from __future__ import annotations

from .calendar_view import calendar_view  # noqa: F401
from .shell import esc

__all__ = ["calendar_view", "workflows_view",
           "transactions_view"]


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
                    'the current filters — press Alt+Shift+A to clear '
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




def transactions_view(data, can_write, search_bar, txn_table,
                      link):
    """Transactions: Import discoverability + uncategorized
    queue empty states; rows/pagination from views helpers."""
    page, pages = data["page"], data["pages"]
    prev_link = (f'<a href="{link(data, "transactions", page=page-1)}">'
                 '← Prev</a>' if page > 1 else "<span>← Prev</span>")
    next_link = (f'<a href="{link(data, "transactions", page=page+1)}">'
                 'Next →</a>' if page < pages else "<span>Next →</span>")
    import_btn = (f'<a class="import-btn" '
                  f'href="{link(data, "import")}" '
                  'title="Import a bank CSV (view 8)">'
                  '⇪ Import CSV</a>')
    empty = None
    if not data["page_transactions"]:
        if not data.get("txn_count"):
            empty = ('<div class="empty txn-empty">'
                     '<p><strong>No transactions yet.</strong></p>'
                     '<p>Import a CSV from your bank, or add an '
                     'entry by hand — either way they land here, '
                     'ready to assign an account.</p>'
                     f'<p>{import_btn} '
                     '<button type="button" data-open-entry>'
                     '+ Entry</button></p></div>')
        elif data.get("uncategorized_only"):
            off = link(data, "transactions", uncategorized="")
            empty = ('<div class="empty txn-empty">'
                     '<p><strong>No uncategorized transactions '
                     'match</strong> the current period/filters. '
                     'Queue clear here.</p>'
                     f'<p><a class="import-btn" href="{off}">'
                     'Turn off Uncategorized only</a> '
                     f'{import_btn}</p></div>')
    hint = ('<p class="uncat-hint">Uncategorized only: turn on '
            'Edit mode, then click an account to change it '
            'inline — the next row is highlighted after each '
            'save.</p>' if data.get("uncategorized_only")
            and can_write and data["page_transactions"] else "")
    noun = ("uncategorized transactions"
            if data.get("uncategorized_only") else "transactions")
    return f"""{search_bar(data, 'transactions')}
<div class="toolbar"><h2>Transactions</h2>{import_btn}
<details><summary>Chart ▾</summary>
<p><kbd>cb</kbd> Bar Chart — Top Accounts on Dashboards. Chart bars link to Transactions; Shift/Ctrl-click several, release to view them together.</p>
<p class="not-migrated">Not yet migrated: pie / line / scatter /
heatmap quick charts.</p></details>
<button id="recategorize-preview" type="button">
Reassign accounts preview</button>
<button id="recategorize-confirm" type="button" disabled>
Confirm reassign accounts</button>
<label><input type="checkbox" id="recategorize-all"> all</label>
</div>
<div id="recategorize-result"></div>{hint}
{txn_table(data, data['page_transactions'], can_write, empty)}
<div class="pagination">{prev_link}
<span id="page-info" data-page="{page}" data-pages="{pages}"
 data-total="{data['txn_total']}">Page {page} of {pages} ·
{data['txn_total']} {noun}</span>{next_link}</div>"""
