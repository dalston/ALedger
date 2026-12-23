"""web.views — parity page bodies (Dashboards/Budget/Burn-down/
Transactions/Calendar/Workflows) inside web.shell.

Data: web.parity_data.build_page_data. Escaped everywhere;
per-commodity amounts as supplied; viewer read-only is
server-enforced (buttons hidden/disabled here is only UX).
Account/chart links: web.links + static/chart-links.js.
"""
from __future__ import annotations

from urllib.parse import urlencode

from .charts import progress_bar, svg_monthly_bars, top_bars as _bars
from .links import account_link, account_links_row, month_range
from .shell import esc, page_qs, render_page
from .import_page import render_import_content
from .rules_page import render_rules_content
from ..services.filtering import is_uncategorized_account
from .txn_actions import (destination_html, flow_fields_html, flow_of, txn_actions_html)
from .views_extra import calendar_view, transactions_view, workflows_view
from .assign_view import render_assign_content
from .widget_scope import widget_html as _widget, widget_scopes
from .dashboard_compare import compare_widgets

__all__ = ["render_view", "VIEWS"]
VIEWS = ("dashboards", "budget", "burndown", "transactions", "accounts", "calendar", "workflows", "rules", "import")
_PATHS = {v: "/" if v == "dashboards" else "/" + v for v in VIEWS}

def _filters(data):
    return data.get("account_filters") or ([data["account_filter"]] if data.get("account_filter") else [])


def _link(data, view, **over):
    return f"{_PATHS[view]}{page_qs(data, **over)}"


def _filtering(data) -> bool:
    return bool(_filters(data) or data.get("search")
                or data.get("uncategorized_only"))


def _search_bar(data, view):
    pills = []
    for name in _filters(data):
        rest = [f for f in _filters(data) if f != name]
        pills.append(
            f'<span class="filter-pill">{account_link(data, name)}'
            f'<a href="{_link(data, view, account=rest)}" '
            f'title="Remove {esc(name)} from the filter">×</a>'
            f'</span>')
    if data.get("search"):
        pills.append(
            f'<span class="filter-pill">'
            f'“{esc(data["search"])}”'
            f'<a href="{_link(data, view, search="")}" '
            f'title="Clear search">×</a></span>')
    if data.get("uncategorized_only"):
        pills.append(
            '<span class="filter-pill uncat-pill">'
            'Uncategorized only'
            f'<a href="{_link(data, view, uncategorized="")}" '
            'title="Turn off Uncategorized only" '
            'aria-label="Turn off Uncategorized only">×</a></span>')
    hidden = [("organization", data["organization"]), ("period", data["period"])]
    if data.get("offset"): hidden.append(("offset", data["offset"]))  # noqa
    for key in ("begin", "end", "month"):
        if data.get(key + "_input"):
            hidden.append((key, data[key + "_input"]))
    if data.get("sort") and data["sort"] != "date":
        hidden.append(("sort", data["sort"]))  # noqa
    hidden += [("account", f) for f in _filters(data)]
    if data.get("uncategorized_only"): hidden.append(("uncategorized", "1"))
    hidden_html = "".join(f'<input type="hidden" name="{k}" value="{esc(v)}">'
                          for k, v in hidden)
    reset = _link(data, view, account=[], search="", sort="",
                  uncategorized="")
    return f"""<form class="global-search-bar" method="get"
 action="{_PATHS[view]}">
<a class="reset-filters-btn" href="{reset}"
 title="Clear all filters except the date range (Alt+Shift+A)">↺</a>
{hidden_html}
<input id="search-box" type="search" name="search"
 placeholder="Search… (/)" value="{esc(data['search'])}"
 aria-label="Search transactions"
 title="Fuzzy · &quot;exact phrase&quot; · /regex/ · -exclude · $amount — spaces = AND. e.g. PAY -PAYPAL · $5.99 · -$5.99"
 {'aria-invalid="true"' if data.get('search_error') else ''}>
<span class="filter-tags">{''.join(pills)}</span>
<button type="submit">Search</button>
<span id="search-error" class="search-error" role="alert"
 {'hidden' if not data.get('search_error') else ''}>{esc(data.get('search_error') or '')}</span></form>"""




def _txn_rows(data, txns, can_write):
    rows = []
    for t in txns:
        # Destination account only; From rides the hover/
        # focus tip. Editing mode reveals From/To fields
        # stacked in this column (flow_fields_html).
        flow = flow_of(t)
        dest = flow.get("destination") or ""
        if can_write and t.get("categorize_account") == dest \
                and is_uncategorized_account(dest):
            name = (
                f'<button type="button" class="uncat-cat-btn" '
                f'data-index="{t["index"]}" '
                f'data-account="{esc(dest)}" '
                f'title="Assign account: click or Enter (edit mode)" '
                f'aria-label="Assign account for {esc(dest)}">'
                f'{esc(dest)}</button>'
                + account_link(data, dest, label="↗",
                                cls="account-link uncat-link"))
        elif dest:
            name = account_link(data, dest)
        else:
            name = ""
        postings = (destination_html(t, name)
                    + flow_fields_html(t, can_write))
        tags = "".join(f'<span class="tag">{esc(x)}</span>' for x in t["tags"])
        # Icon actions (hovertext = action + shortcut);
        # viewer sees none, Read-Only disables (app.js).
        actions = txn_actions_html(t) if can_write else ""
        rows.append(
            f'<tr tabindex="0" aria-selected="false" '
            f'data-index="{t["index"]}" '
            f'data-date="{esc(t["date"])}" '
            f'data-description="{esc(t["description"])}" '
            
            f'data-amount="{esc(t["amount"])}">'
            f'<td class="check-col"><input type="checkbox" class="txn-select" '
            f'value="{t["index"]}" aria-label="Select transaction">'
            f'</td><td>{esc(t["date"])}</td>'
            f'<td>{esc(t["description"])} {tags}</td>'
            f'<td>{postings}</td>'
            f'<td class="txn-actions-cell">{actions}</td></tr>')
    return "".join(rows)

def _txn_table(data, txns, can_write, empty_html=None):
    if not txns:
        if empty_html: return empty_html
        msg = ("No transactions match the current filters — press Alt+Shift+A to clear them (date range is kept)"
               if _filtering(data) else "No transactions")
        return f'<div class="empty">{esc(msg)}</div>'
    # Last column: unlabelled 52px action-tray gutter; first:
    # 28px checkbox column with header select-all (visible only).
    cls = " has-txn-actions" if can_write else ""
    head = '<th class="txn-actions-head" data-no-resize="1" data-fixed-width="52" aria-hidden="true"></th>'
    check_head = ('<th class="check-col" data-no-resize="1" data-fixed-width="28">'
                  '<input type="checkbox" class="select-all-check" aria-label="Select all visible transactions" title="Select all visible transactions"></th>')
    return (f'<div class="table-wrap"><table id="txn-table" '
            f'class="txn-table{cls}"><thead><tr>' + check_head +
            '<th>Date</th><th>Description</th><th>Account</th>'
            + head + '</tr></thead><tbody>'
            + _txn_rows(data, txns, can_write)
            + "</tbody></table></div>")


def _dashboards(data, can_write):
    s = data["summary"]
    cards = "".join(
        f'<div class="card"><div class="label">{label}</div>'
        f'<div class="amount">{esc(s.get(key) or "—")}</div></div>'
        for key, label in (("checking", "Checking"),
                           ("savings", "Savings"),
                           ("income_month", "Income"),
                           ("expenses_month", "Expenses"),
                           ("net_month", "Net")))
    balances = "".join(
        f'<div class="bar-row"><span>{account_link(data, acct)}</span>'
        f'<span class="num">'
        + "<br>".join(f"{esc(v)} {esc(c)}"
                      for c, v in sorted(comms.items()))
        + "</span></div>"
        for acct, comms in sorted(data["balances"].items())
        if acct.startswith(("assets:", "liabilities:")))
    scopes = widget_scopes(data)
    widgets = (
        _widget("Bank Account Balances",
                balances or '<div class="empty">No balances '
                'for the selected accounts</div>',
                scope=scopes["balances"])
        + _widget("Summary", f'<div class="cards">{cards}</div>', True, scopes["summary"])
        + _widget("Period Totals",
                  f'<p>Income <span class="amount-pos">'
                  f'{esc(s["income_month"])}</span> · Expenses '
                  f'<span class="amount-neg">'
                  f'{esc(s["expenses_month"])}</span> · Net '
                  f'{esc(s["net_month"])}</p>',
                  scope=scopes["period-totals"])
        + _widget("Monthly Spending",
                  svg_monthly_bars(data["monthly"], data) or
                  '<div class="empty">No monthly data for the '
                  'current filters</div>', True,
                  scopes["monthly-spending"])
        + _widget("Top Accounts", _bars(
            data, data["top_accounts"],
            "No expenses match the current filters"
            if _filtering(data)
            else "No expenses in this period"),
                  scope=scopes["top-accounts"])
        + _widget("Top Payees", _bars(
            data, data["top_payees"],
            "No expenses match the current filters"
            if _filtering(data)
            else "No expenses in this period", kind="payee"),
                  scope=scopes["top-payees"]))
    return f"""{_search_bar(data, 'dashboards')}
<div class="dash-tabs"><button class="dash-tab active"
 type="button">Overview</button>
<button class="dash-tab" type="button" disabled
 title="Not yet migrated: multiple dashboard pages / widget editing">
+ Dashboard</button>
<span class="not-migrated">Widget editing / extra dashboard pages:
not yet migrated</span></div>
<div class="widget-grid">{widgets}{compare_widgets(data)}</div>
<h2>Recent Transactions</h2>
{_txn_table(data, data['all_transactions'][:15], can_write)}"""


def _export_qs(data):
    pairs = [("organization", data["organization"]), ("format", "csv")]
    pairs += [("account", f) for f in _filters(data)]
    if data.get("search"):
        pairs.append(("search", data["search"]))
    if data.get("uncategorized_only"): pairs.append(("uncategorized", "1"))
    return urlencode(pairs)


def _budget(data, can_write):
    begin, end = month_range(data.get("month") or "") or (None, None)
    rows = "".join(
        f'<tr><td>{account_link(data, l["account"], begin=begin, end=end)}</td>'
        f'<td>{esc(l["period"])}</td>'
        f'<td class="num">{esc(l["budgeted"])}</td>'
        f'<td class="num">{esc(l["actual"])}</td>'
        f'<td class="num">{esc(l["diff"])}</td>'
        f'<td>{account_link(data, l["account"], chart=True, begin=begin, end=end, inner_html=progress_bar(l["pct"]), cls="chart-link progress-link")}</td></tr>'
        for l in data["budget_lines"])
    body = (f'<div class="table-wrap"><table><thead><tr>'
            f'<th>Account</th><th>Period</th><th class="num">'
            f'Budgeted</th><th class="num">Actual</th>'
            f'<th class="num">Difference</th><th>Progress</th></tr>'
            f'</thead><tbody>{rows}</tbody></table></div>'
            if rows else
            '<div class="empty">No budget lines for the '
            'selected accounts</div>'
            if data.get("budget_exists") and _filters(data) else
            '<div class="empty">No budget for this month. '
            'Generate one: <kbd>aledger budget init</kbd></div>')
    return f"""{_search_bar(data, 'budget')}
<div class="toolbar"><h2>Budget vs Actual — {esc(data['month'])}</h2>
<a href="/api/report?{esc(_export_qs(data))}">
<button type="button">Export CSV</button></a>
<button type="button" disabled title="Not yet migrated">
Forecast</button>
<button type="button" disabled title="Not yet migrated">
Edit budget</button></div>
<p class="not-migrated">Not yet migrated: forecast scenarios and
in-web budget editing (CLI: <kbd>aledger budget</kbd> /
<kbd>aledger forecast</kbd>).</p>{body}"""


def _burndown(data, can_write):
    begin, end = month_range(data.get("month") or "") or (None, None)
    cat_row = account_links_row(
        data, [l["account"] for l in data.get("budget_lines") or []],
        begin, end)
    rows = "".join(
        f'<tr><td>{r["day"]}</td><td>{esc(r["commodity"])}</td>'
        f'<td class="num">{esc(r["spent"])}</td>'
        f'<td class="num">{esc(r["pace"])}</td>'
        f'<td class="num">{esc(r["remaining"])}</td></tr>'
        for r in data["burndown"])
    return f"""{_search_bar(data, 'burndown')}
<div class="toolbar"><h2>Burn-down — {esc(data['month'])}</h2></div>
<p>Cumulative expense spend vs linear budget pace, per commodity.</p>
{cat_row}
{('<div class="empty">No transactions match the current '
  'filters this month — press Alt+Shift+A to clear them</div>'
  if _filtering(data) and not data.get("month_filtered_count")
  else '')}
<div class="table-wrap"><table><thead><tr><th>Day</th>
<th>Commodity</th><th class="num">Spent</th><th class="num">Pace</th>
<th class="num">Remaining</th></tr></thead>
<tbody>{rows}</tbody></table></div>"""


_RENDERERS = {"dashboards": _dashboards, "budget": _budget,
              "burndown": _burndown, "transactions": lambda d, w: transactions_view(d, w, _search_bar, _txn_table, _link),
              "accounts": render_assign_content, "calendar": lambda d, w: calendar_view(d, w, _search_bar),
              "workflows": lambda d, w: workflows_view(d, w, _search_bar), "rules": lambda d, w: render_rules_content(w),
              "import": render_import_content}
_TITLES = {"dashboards": "Dashboards", "budget": "Budget", "burndown": "Burn-down", "transactions": "Transactions", "accounts": "Accounts", "calendar": "Calendar", "workflows": "Workflows", "rules": "Rules", "import": "Import"}


def render_view(data: dict, view: str, can_write: bool = False) -> str:
    if view not in _RENDERERS: view = "dashboards"
    content = _RENDERERS[view](data, can_write)
    return render_page(data, view, _TITLES[view], content, can_write)
