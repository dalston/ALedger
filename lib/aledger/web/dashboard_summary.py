"""web.dashboard_summary — Summary widget body.

Renders services.period_summary.range_summary for the
selected range: range label, income/expenses/net per
commodity (never summed across commodities), transaction
and uncategorized counts, and the delta vs the previous
comparable range where defined (previous calendar unit for
presets, equal-length preceding range for custom, none for
All/open ranges). Falls back to the legacy summary cards
when no range summary is present (frozen render_dashboard
compatibility data).
"""
from __future__ import annotations

from .compare_links import commodity_order, signed, totals_cell
from .html import esc

__all__ = ["summary_body"]


def _card(label, value_html):
    return (f'<div class="card"><div class="label">'
            f'{esc(label)}</div><div class="amount">'
            f'{value_html}</div></div>')


def _delta_html(summary):
    if not summary.get("previous"):
        return ('<p class="summary-delta summary-delta-none">'
                'No previous comparable range</p>')
    parts = []
    for comm in commodity_order(summary.get("delta") or {}):
        d = summary["delta"][comm]
        pct = (f' ({d["net_pct"]:+.0f}%)'
               if d.get("net_pct") is not None else "")
        parts.append(
            f'{esc(comm)}: income {signed(d["income"], comm)}'
            f' · expenses {signed(d["expenses"], comm)}'
            f' · net {signed(d["net"], comm)}{pct}')
    if not parts:
        parts.append("no income/expense flows")
    count_delta = summary.get("count_delta") or 0
    uncat_delta = summary.get("uncategorized_delta") or 0
    parts.append(
        f'transactions {count_delta:+d}'
        f' · uncategorized {uncat_delta:+d}')
    return (f'<p class="summary-delta">'
            f'{esc(summary["delta_label"])}: '
            f'{"<br>".join(parts)}</p>')


def summary_body(data) -> str:
    summary = data.get("range_summary")
    if not summary:
        s = data.get("summary") or {}
        cards = "".join(
            _card(label, esc(s.get(key) or "—"))
            for key, label in (("checking", "Checking"),
                               ("savings", "Savings"),
                               ("income_month", "Income"),
                               ("expenses_month", "Expenses"),
                               ("net_month", "Net")))
        return f'<div class="cards">{cards}</div>'
    totals = summary.get("totals") or {}
    cards = "".join([
        _card("Income", totals_cell(totals, "income")),
        _card("Expenses", totals_cell(totals, "expenses")),
        _card("Net", totals_cell(totals, "net")),
        _card("Transactions", esc(summary.get("count", 0))),
        _card("Uncategorized",
              esc(summary.get("uncategorized_count", 0))),
    ])
    note = ("" if totals else
            '<p class="summary-note">No income/expense flows '
            'in this range</p>')
    return (f'<p class="summary-range">'
            f'{esc(summary.get("label") or "")}</p>'
            f'<div class="cards">{cards}</div>{note}'
            f'{_delta_html(summary)}')
