"""web.dashboard — dashboard HTML/CSS/JS template + rendering.

Purpose: render the single-page dashboard for one organization.
Inputs: render_dashboard(org, balances, summary, monthly, budget,
  transactions, journal_ok, organizations) — see its docstring.
Outputs: one self-contained HTML string (no external URLs, no JS
  libs, no CDN; system fonts only).
Edit forms/calendar/actions come from web.dashboard_edit, their
  JS from web.dashboard_js (viewer read-only is server-enforced).
Invariants: every user/org/account/description string is
  html.escape'd; balances are never summed across commodities;
  amounts are rendered as the strings supplied (Decimal strings
  from callers); no token/password ever appears in the output;
  transactions are newest-first, capped at 50 rows.
"""
from __future__ import annotations

import html

from .charts import progress_bar, svg_monthly_bars
from .dashboard_edit import (EDIT_CSS, calendar_section, edit_forms,
                             txn_actions, txn_tags)
from .dashboard_js import EDIT_JS

__all__ = ["SHARED_CSS", "login_css", "render_dashboard"]

SHARED_CSS = """
:root{--bg:#fff;--fg:#111827;--muted:#6b7280;--card:#f9fafb;
--border:#d1d5db;--accent:#2563eb;--accent-fg:#fff;--bar:#e5e7eb}
html[data-theme="dark"]{--bg:#111827;--fg:#f9fafb;--muted:#9ca3af;
--card:#1f2937;--border:#374151;--accent:#60a5fa;--accent-fg:#111827;
--bar:#374151}
@media (prefers-color-scheme:dark){
html:not([data-theme="light"]){--bg:#111827;--fg:#f9fafb;
--muted:#9ca3af;--card:#1f2937;--border:#374151;--accent:#60a5fa;
--accent-fg:#111827;--bar:#374151}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font-family:system-ui,-apple-system,"Segoe UI",sans-serif;
font-size:16px;line-height:1.5}
header,main,footer{max-width:960px;margin:0 auto;padding:0 16px}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;
padding-top:16px;padding-bottom:16px}
header h1{font-size:1.5rem;margin:0}
nav a{color:var(--accent);margin-right:12px}
button,select,input{font:inherit;color:var(--fg);
background:var(--card);border:1px solid var(--border);border-radius:6px;
padding:6px 10px}
.cards{display:grid;grid-template-columns:repeat(5,1fr);gap:12px}
.card{background:var(--card);border:1px solid var(--border);
border-radius:8px;padding:12px}
.card .label{color:var(--muted);font-size:.85rem}
.card .amount{font-size:1.25rem;font-weight:600}
details{border:1px solid var(--border);border-radius:8px;
margin-bottom:8px;padding:8px 12px}
summary{cursor:pointer;font-weight:600}
table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid var(--border);padding:6px 8px;
text-align:left;vertical-align:top}
.table-wrap{overflow-x:auto}
.progress{height:12px;background:var(--bar);border-radius:6px;
overflow:hidden}
.progress-fill{height:100%;background:var(--accent)}
.progress-pct{font-size:.85rem;color:var(--muted)}
section{margin-bottom:32px}
footer{color:var(--muted);font-size:.85rem;padding-bottom:24px}
svg{max-width:100%;height:auto}
@media (max-width:640px){
.cards{grid-template-columns:repeat(2,1fr)}
header h1{font-size:1.25rem}}
""" + EDIT_CSS


def login_css() -> str:
    """Shared stylesheet, reusable by web/login.py."""
    return SHARED_CSS


def _esc(value) -> str:
    """Escape any supplied text for HTML (attribute-safe)."""
    return html.escape("" if value is None else str(value), quote=True)


_SUMMARY_LABELS = (
    ("checking", "Checking"),
    ("savings", "Savings"),
    ("income_month", "Income"),
    ("expenses_month", "Expenses"),
    ("net_month", "Net"),
)


def _summary_cards(summary: dict[str, str]) -> str:
    """Five summary cards: label + amount string only."""
    cards = "".join(
        f'<div class="card"><div class="label">{label}</div>'
        f'<div class="amount">{_esc(summary.get(key, ""))}</div></div>'
        for key, label in _SUMMARY_LABELS
    )
    return f'<div class="cards">{cards}</div>'


def _balances_tree(balances: dict[str, dict[str, str]]) -> str:
    """Collapsible account tree, grouped by top-level prefix.

    Per-commodity balances are listed separately, never summed.
    """
    groups: dict[str, list[str]] = {}
    for account in sorted(balances):
        groups.setdefault(account.split(":", 1)[0], []).append(account)
    out = []
    for top in sorted(groups):
        rows = "".join(
            f"<tr><td>{_esc(account)}</td><td>"
            + "<br>".join(
                f"{_esc(amount)} {_esc(commodity)}"
                for commodity, amount in sorted(
                    balances[account].items()))
            + "</td></tr>"
            for account in groups[top]
        )
        out.append(
            f"<details><summary>{_esc(top)}</summary>"
            f'<div class="table-wrap"><table><tbody>{rows}'
            "</tbody></table></div></details>")
    return "".join(out)


def _budget_rows(budget: list[dict]) -> str:
    """Budget rows: account, budgeted, actual, progress bar."""
    rows = "".join(
        f"<tr><td>{_esc(item.get('account', ''))}</td>"
        f"<td>{_esc(item.get('budgeted', ''))}</td>"
        f"<td>{_esc(item.get('actual', ''))}</td>"
        f"<td>{progress_bar(item.get('pct', 0.0))}</td></tr>"
        for item in budget
    )
    return (
        '<div class="table-wrap"><table><thead><tr><th>Account</th>'
        "<th>Budgeted</th><th>Actual</th><th>Progress</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>")


def _transactions_table(transactions: list[dict]) -> str:
    """Newest-first transaction table, capped at 50 rows."""
    ordered = sorted(
        transactions, key=lambda t: str(t.get("date", "")), reverse=True)
    rows = []
    for txn in ordered[:50]:
        postings = "<br>".join(
            _esc(p.get("account", ""))
            + (f" {_esc(p.get('amount'))}"
               + (f" {_esc(p.get('commodity'))}"
                  if p.get("commodity") else "")
               if p.get("amount") is not None else "")
            for p in txn.get("postings", []))
        rows.append(
            f"<tr><td>{_esc(txn.get('date', ''))}</td>"
            f"<td>{_esc(txn.get('description', ''))}</td>"
            f"<td>{postings}</td><td>{txn_tags(txn)}</td>"
            f"<td>{txn_actions(txn)}</td></tr>")
    return (
        '<input id="txn-search" type="search" placeholder="Filter" '
        'aria-label="Filter transactions">'
        '<div class="table-wrap"><table><thead><tr><th>Date</th>'
        "<th>Description</th><th>Postings</th><th>Tags</th>"
        "<th>Actions</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table></div>")


def _org_switcher(org: str, organizations: list[str]) -> str:
    """Org <select>; choosing one navigates to /?organization=<id>."""
    options = "".join(
        f'<option value="{_esc(item)}"'
        + (" selected" if item == org else "")
        + f">{_esc(item)}</option>"
        for item in organizations
    )
    return (f'<select id="org-switcher" aria-label="Organization">'
            f"{options}</select>")


def render_dashboard(org: str, balances: dict[str, dict[str, str]],
                     summary: dict[str, str], monthly: list[dict],
                     budget: list[dict], transactions: list[dict],
                     journal_ok: bool, organizations: list[str]) -> str:
    """Render the dashboard page for one organization.

    balances: {account: {commodity: "123.45"}}; summary keys:
    checking, savings, income_month, expenses_month, net_month;
    monthly: charts.svg_monthly_bars input; budget: {"account",
    "budgeted", "actual", "pct"}; transactions: {"index", "date",
    "description", "tags", "postings": [{"account", "amount",
    "commodity"}]} (index/tags optional for direct callers).
    """
    chart = svg_monthly_bars(monthly)
    status = "journal: ok" if journal_ok else "journal: error"
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(org)} — ALedger</title>
<style>{SHARED_CSS}</style></head>
<body>
<header><h1>{_esc(org)}</h1>
<nav><a href="#dashboard">Dashboard</a>
<a href="#edit">Edit</a>
<a href="#transactions">Transactions</a>
<a href="#calendar">Calendar</a>
<a href="#budget">Budget</a>
<a href="#organizations">Organizations</a></nav>
<button id="theme-toggle" type="button">Theme</button></header>
<main id="dashboard">
<section>{_summary_cards(summary)}</section>
<section><h2>Balances</h2>{_balances_tree(balances)}</section>
<section><h2>Monthly</h2>{chart}</section>
<section id="budget"><h2>Budget</h2>{_budget_rows(budget)}</section>
{edit_forms()}
<section id="transactions"><h2>Transactions</h2>
{_transactions_table(transactions)}</section>
{calendar_section(transactions)}
<section id="organizations"><h2>Organizations</h2>
{_org_switcher(org, organizations)}</section>
</main>
<footer>{_esc(status)}</footer>
<script>
var t=document.getElementById("theme-toggle");
var saved=null;try{{saved=localStorage.getItem("aledger-theme")}}catch(e){{}}
if(saved){{document.documentElement.setAttribute("data-theme",saved)}}
t.addEventListener("click",function(){{
var cur=document.documentElement.getAttribute("data-theme");
var next=cur==="dark"?"light":"dark";
document.documentElement.setAttribute("data-theme",next);
try{{localStorage.setItem("aledger-theme",next)}}catch(e){{}}}});
var s=document.getElementById("org-switcher");
s.addEventListener("change",function(){{
location.href="/?organization="+encodeURIComponent(s.value)}});
var q=document.getElementById("txn-search");
q.addEventListener("input",function(){{
var needle=q.value.toLowerCase();
document.querySelectorAll("#transactions tbody tr").forEach(function(r){{
r.style.display=r.textContent.toLowerCase().includes(needle)?"":"none"}})}});
{EDIT_JS}
</script>
</body>
</html>"""
