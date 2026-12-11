"""web.charts — SVG chart helpers (stdlib only, no JS libs, no CDN).

Purpose: small SVG/div charts for the dashboard.
Inputs: months as [{"label", "income": Decimal, "expenses": Decimal}]
  (expenses are a positive Decimal magnitude); pct as float 0..1.
Outputs: HTML/SVG strings, safe to embed in a page.
Invariants: money stays Decimal and is formatted with str() (no
  floats for money); all labels are html.escape'd; empty months
  return "".
"""
from __future__ import annotations

import html
from decimal import Decimal, InvalidOperation

__all__ = ["progress_bar", "svg_monthly_bars"]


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


def svg_monthly_bars(months: list[dict]) -> str:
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
    parts = [
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} '
        f'{height}" role="img" aria-label="Monthly income and expenses">',
        f'<line x1="56" y1="{baseline}" x2="{width - 16}" y2="{baseline}" '
        'stroke="currentColor" stroke-width="1"/>',
        f'<text x="52" y="{baseline - plot_h + 4}" text-anchor="end" '
        f'font-size="11">{html.escape(str(top))}</text>',
        f'<text x="52" y="{baseline + 4}" text-anchor="end" '
        'font-size="11">0</text>',
        '<rect x="60" y="8" width="12" height="12" fill="var(--green)"/>'
        '<text x="76" y="18" font-size="11">Income</text>',
        '<rect x="140" y="8" width="12" height="12" fill="var(--red)"/>'
        '<text x="156" y="18" font-size="11">Expenses</text>',
    ]
    for i, (label, income, expenses) in enumerate(rows):
        x = 64 + i * 72
        for j, (value, color) in enumerate(
                ((income, "var(--green)"), (expenses, "var(--red)"))):
            bar_h = int(value / scale * plot_h) if value > 0 else 0
            bx = x + j * (bar_w + 4)
            by = baseline - bar_h
            parts.append(
                f'<rect x="{bx}" y="{by}" width="{bar_w}" '
                f'height="{bar_h}" fill="{color}"/>')
            if value > 0:
                parts.append(
                    f'<text x="{bx + bar_w // 2}" y="{by - 4}" '
                    f'text-anchor="middle" font-size="10">'
                    f'{html.escape(str(value))}</text>')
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
