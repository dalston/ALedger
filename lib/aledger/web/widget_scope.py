"""web.widget_scope — dashboard widget -> transaction scope.

Purpose: the one mapping from each Dashboards widget to the
transaction set it summarises, as a plain scope dict the
right panel (static/right-panel.js) and the fallback
Transactions href both consume:
{label, accounts[], search, begin, end, period, offset,
 month, uncategorized, href, source, widget}.
Inputs: parity page ``data`` (filtered set state).
Invariants: scopes reuse the page filter language
(repeatable account= prefixes + search + range), so
/api/panel/transactions resolves them through the same
build_page_data filtering as every centre view — no second
aggregation. Mapping (documented for David):
  balances        all-time, displayed asset/liability
                  accounts (balances ignore date/search)
  summary         current range, income+expenses flows
                  (checking/savings cards are balances)
  period-totals   current range, income+expenses flows
  monthly-spending shown months (trend window),
                  income+expenses
  top-accounts    current range, displayed top prefixes
  top-payees      current range, expenses matching the
                  displayed payee descriptions exactly
                  (anchored regex alternation; falls back
                  to all expenses when too long)
Current search/uncategorized/account filters ride along
where the widget itself respects them; an explicit account
filter replaces the broad income/expenses pair.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlencode

from .html import esc
from .links import month_range

__all__ = ["widget_scopes", "widget_html", "scope_href"]


def _filters(data):
    return data.get("account_filters") or (
        [data["account_filter"]]
        if data.get("account_filter") else [])


def scope_href(data, scope) -> str:
    """Fallback Transactions URL for a scope (middle-click /
    no-JS / open-in-new-tab state)."""
    pairs = [("organization", data.get("organization", "")),
             ("period", scope.get("period") or "month")]
    if scope.get("offset"):
        pairs.append(("offset", scope["offset"]))
    for key in ("begin", "end", "month"):
        if scope.get(key):
            pairs.append((key, scope[key]))
    if scope.get("search"):
        pairs.append(("search", scope["search"]))
    if scope.get("uncategorized"):
        pairs.append(("uncategorized", "1"))
    pairs += [("account", a) for a in scope.get("accounts") or []]
    return "/transactions?" + urlencode(pairs)


def _scope(data, widget, label, accounts, begin="__cur__",
           end="__cur__", search="__cur__", uncat="__cur__"):
    cur_begin = data.get("begin_input") or ""
    cur_end = data.get("end_input") or ""
    scope = {
        "label": label, "widget": widget, "source": "widget",
        "accounts": list(accounts),
        "period": data.get("period", "month"),
        "offset": data.get("offset") or 0,
        "begin": cur_begin if begin == "__cur__" else begin,
        "end": cur_end if end == "__cur__" else end,
        "month": (data.get("month_input") or ""
                  if begin == "__cur__" else ""),
        "search": ((data.get("search") or "").strip()
                   if search == "__cur__" else search),
        "uncategorized": bool(data.get("uncategorized_only"))
        if uncat == "__cur__" else bool(uncat),
    }
    if scope["begin"] or scope["end"]:
        scope["month"] = ""
    scope["href"] = scope_href(data, scope)
    return scope


def _payee_search(data):
    labels = [str(r.get("label") or "")
              for r in data.get("top_payees") or []]
    labels = [x for x in labels if x]
    cur = (data.get("search") or "").strip()
    if not labels:
        return cur
    pattern = "/^(?:" + "|".join(
        re.escape(x) for x in labels) + ")$/"
    # Search regex cap is 200 chars (services.search);
    # beyond it the honest scope is all expenses in range.
    if len(pattern) > 195:
        return cur
    return (cur + " " + pattern).strip()


def widget_scopes(data) -> dict:
    """{widget_id: scope} for every Dashboards widget."""
    filters = _filters(data)
    flows = filters or ["income", "expenses"]
    shown_balances = sorted(
        a for a in (data.get("balances") or {})
        if a.startswith(("assets:", "liabilities:")))
    balance_accounts = (shown_balances
                        if 0 < len(shown_balances) <= 50
                        else ["assets", "liabilities"])
    monthly = data.get("monthly") or []
    if monthly:
        first = month_range(str(monthly[0].get("label", "")))
        last = month_range(str(monthly[-1].get("label", "")))
        m_begin = first[0] if first else ""
        m_end = last[1] if last else ""
    else:
        m_begin = m_end = "__cur__"
    top_accounts = [r.get("account") or r.get("label")
                    for r in data.get("top_accounts") or []]
    top_accounts = [a for a in top_accounts if a] or ["expenses"]
    balances = _scope(data, "balances", "Bank Account Balances",
                      balance_accounts, begin="", end="",
                      search="", uncat=False)
    balances.update(period="all", offset=0, month="")
    balances["href"] = scope_href(data, balances)
    return {
        "balances": balances,
        "summary": _scope(data, "summary", "Summary", flows),
        "period-totals": _scope(
            data, "period-totals", "Period Totals", flows),
        "monthly-spending": _scope(
            data, "monthly-spending", "Monthly Spending",
            flows, begin=m_begin, end=m_end),
        "top-accounts": _scope(
            data, "top-accounts", "Top Accounts", top_accounts),
        "top-payees": _scope(
            data, "top-payees", "Top Payees",
            filters or ["expenses"],
            search=_payee_search(data)),
    }


def widget_html(title, body, wide=False, scope=None):
    """Widget section; with a scope it is focusable and
    background-clickable (static/chart-links.js), inner
    links/buttons keep their own behaviour."""
    attrs = ""
    if scope:
        raw = json.dumps(scope, ensure_ascii=False,
                         separators=(",", ":"))
        attrs = (
            f' tabindex="0" aria-pressed="false"'
            f' data-widget-id="{esc(scope.get("widget", ""))}"'
            f' data-widget-scope="{esc(raw)}"'
            f' aria-label="{esc(title)} widget — show its '
            f'transactions in the right panel"'
            f' title="Show {esc(title)} transactions in the '
            f'right panel"')
    return (f'<section class="widget{" wide" if wide else ""}"'
            f'{attrs}><div class="widget-head">'
            f'<h3>{esc(title)}</h3>'
            f'<button type="button" data-widget-expand '
            f'title="Expand">⛶</button></div>{body}</section>')
