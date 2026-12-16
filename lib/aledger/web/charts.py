"""web.charts — SVG chart helpers (stdlib only, no JS libs, no CDN).

Purpose: small SVG/div charts for the dashboard.
Inputs: months as [{"label", "income": Decimal, "expenses": Decimal}]
  (expenses are a positive Decimal magnitude); pct as float 0..1.
Outputs: HTML/SVG strings, safe to embed in a page.
Invariants: money stays Decimal and is formatted with str() (no
  floats for money); all labels are html.escape'd; empty months
  return "". When page ``data`` is given, bars + legend are real
  chart links (web.links) to Transactions for income/expenses in
  that bar's month (legend: current range); without data the
  chart is plain, as before.
"""
from __future__ import annotations

import html
from decimal import Decimal, InvalidOperation

from .links import (category_href, category_link, month_range,
                    range_label, transactions_href)

__all__ = ["progress_bar", "svg_monthly_bars", "top_bars"]


def _dec(value) -> Decimal:
    """Coerce an int/str/Decimal money value to Decimal (no floats)."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(0)


def _clamp_pct(pct: float) -> float:
    """Clamp a 0..1 fraction; non-numeric input becomes 0."""
    try:
        value = float(pct)
    except (TypeError, ValueError):
        return 0.0
    return min(1.0, max(0.0, value))


def _chart_link(data, account, begin, end, inner):
    """Wrap SVG inner markup in a focusable chart <a>, or plain."""
    if not data:
        return inner
    href = category_href(data, account, begin=begin, end=end)
    aria = (f"View transactions for {account}, "
            f"{range_label(data, begin, end)}")
    esc = lambda v: html.escape(str(v), quote=True)
    attrs = (f'class="chart-link" href="{esc(href)}" tabindex="0" '
             f'focusable="true" data-account="{esc(account)}" '
             f'aria-label="{esc(aria)}"')
    for key, value in (("begin", begin or data.get("begin")),
                       ("end", end or data.get("end"))):
        if value:
            attrs += f' data-{key}="{esc(value)}"'
    return f"<a {attrs}>{inner}</a>"


def svg_monthly_bars(months: list[dict], data: dict | None = None) -> str:
    """Grouped income/expense SVG bar chart, one group per month.

    Each month dict: {"label": str, "income": Decimal,
    "expenses": Decimal} (expenses positive magnitude). Returns ""
    when months is empty.
    """
    if not months:
        return ""
    rows = [
        (html.escape(str(m.get("label", "")), quote=True),
         _dec(m.get("income", Decimal(0))),
         _dec(m.get("expenses", Decimal(0))))
        for m in months
    ]
    top = max(max(income, expenses) for _, income, expenses in rows)
    scale = top if top > 0 else Decimal(1)
    n = len(rows)
    width = 80 + n * 72
    height = 240
    baseline = 190
    plot_h = 150
    bar_w = 28
    legend = [
        _chart_link(data, "income", None, None,
                    '<rect class="bar" x="60" y="8" width="12" '
                    'height="12" fill="var(--green)"/>'
                    '<text x="76" y="18" font-size="11">Income</text>'),
        _chart_link(data, "expenses", None, None,
                    '<rect class="bar" x="140" y="8" width="12" '
                    'height="12" fill="var(--red)"/>'
                    '<text x="156" y="18" font-size="11">Expenses</text>'),
    ]
    parts = [
        # class + inherited fill: every chart label takes the
        # theme default text colour (components.css svg.chart),
        # never the SVG black default or a hard-coded grey.
        f'<svg class="chart" fill="var(--fg)" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}" '
        'role="group" aria-label="Monthly income and expenses">',
        f'<line x1="56" y1="{baseline}" x2="{width - 16}" y2="{baseline}" '
        'stroke="currentColor" stroke-width="1"/>',
        f'<text x="52" y="{baseline - plot_h + 4}" text-anchor="end" '
        f'font-size="11">{html.escape(str(top))}</text>',
        f'<text x="52" y="{baseline + 4}" text-anchor="end" '
        'font-size="11">0</text>',
        legend[0], legend[1],
    ]
    for i, (label, income, expenses) in enumerate(rows):
        x = 64 + i * 72
        rng = month_range(label)
        begin, end = rng if rng else (None, None)
        for j, (value, color, account) in enumerate(
                ((income, "var(--green)", "income"),
                 (expenses, "var(--red)", "expenses"))):
            bar_h = int(value / scale * plot_h) if value > 0 else 0
            bx = x + j * (bar_w + 4)
            by = baseline - bar_h
            inner = (
                f'<rect class="hit" x="{bx}" '
                f'y="{baseline - plot_h}" width="{bar_w}" '
                f'height="{plot_h}" fill="transparent"/>'
                f'<rect class="bar" x="{bx}" y="{by}" '
                f'width="{bar_w}" height="{bar_h}" fill="{color}"/>')
            if value > 0:
                inner += (
                    f'<text x="{bx + bar_w // 2}" y="{by - 4}" '
                    f'text-anchor="middle" font-size="10">'
                    f'{html.escape(str(value))}</text>')
            parts.append(_chart_link(data, account, begin, end,
                                     inner))
        parts.append(
            f'<text x="{x + bar_w}" y="{baseline + 16}" '
            f'text-anchor="middle" font-size="11">{label}</text>')
    parts.append("</svg>")
    return "".join(parts)


def progress_bar(pct: float) -> str:
    """Div-based progress bar; pct is a 0..1 float, clamped.

    Width is an inline style percentage; class names carry the
    styling (see dashboard.SHARED_CSS). No money involved here.
    """
    clamped = _clamp_pct(pct)
    width_pct = clamped * 100.0
    return (
        f'<div class="progress" role="progressbar" '
        f'aria-valuenow="{width_pct:.1f}" aria-valuemin="0" '
        f'aria-valuemax="100"><div class="progress-fill{" over" if float(pct or 0)>1 else ""}" '
        f'style="width:{width_pct:.1f}%"></div></div>'
        f'<span class="progress-pct">{float(pct or 0)*100:.1f}%</span>'
    )


def top_bars(data, rows, empty="No expenses in this period",
             kind="category"):
    """Top Categories/Payees bars as real drill-down links.

    Category rows are chart links (whole bar; Shift/Ctrl-click
    accumulates). Payee rows are search drill-downs, not
    categories, so they keep native modifier-click behaviour."""
    esc = lambda v: html.escape(str(v), quote=True)
    if not rows:
        return f'<div class="empty">{esc(empty)}</div>'
    out = []
    for r in rows:
        inner = (
            f'<span><span class="bar-row-label">{esc(r["label"])}'
            f'</span> <span class="badge">{r["count"]}</span></span>'
            f'<span class="num">{esc(r["amount"])}</span>'
            f'<span class="bar-track"><span class="bar-fill" '
            f'style="width:{r["pct"]:.1f}%;display:block;'
            f'height:100%"></span></span>')
        if kind == "category":
            out.append(category_link(
                data, r.get("account") or r["label"], chart=True,
                inner_html=inner, cls="bar-row chart-link"))
        else:
            href = transactions_href(data, search=r["label"])
            aria = (f"View transactions for {r['label']}, "
                    f"{range_label(data)}")
            out.append(
                f'<a class="bar-row drill-link" href="{esc(href)}" '
                f'title="{esc(aria)}" aria-label="{esc(aria)}">'
                f'{inner}</a>')
    return "".join(out)
