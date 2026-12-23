"""web.dashboard_compare — period-comparison widgets.

Renders services.period_compare sections on Dashboards:
table (default) + chart toggle per section, bucket label /
bar click -> right-panel Transactions for that bucket via
the existing chart-link routing (real href fallback,
middle-click new tab, Shift/Ctrl accumulate). Account +
search filters ride the href so the bucket list is the
same filtered set the totals came from.
"""
from __future__ import annotations

from decimal import Decimal

from ..core.money import Money
from .html import esc
from .links import transactions_href
from .widget_scope import widget_html

__all__ = ["compare_widgets"]


def _filters(data):
    return data.get("account_filters") or (
        [data["account_filter"]]
        if data.get("account_filter") else [])


def _href(data, bucket):
    return transactions_href(
        data, _filters(data),
        search=(data.get("search") or "").strip(),
        begin=bucket["begin"].isoformat(),
        end=bucket["end"].isoformat())


def _link(data, bucket, inner, cls="chart-link compare-bucket"):
    aria = (f"View transactions for {bucket['label']}, "
            f"{bucket['begin']} to {bucket['end']}")
    return (f'<a class="{cls}" href="{esc(_href(data, bucket))}" '
            f'data-label="{esc(bucket["label"])}" '
            f'data-begin="{bucket["begin"]}" '
            f'data-end="{bucket["end"]}" '
            f'title="{esc(aria)}" aria-label="{esc(aria)}">'
            f'{inner}</a>')


def _money(value, comm):
    return str(Money(value, comm))


def _signed(value, comm):
    sign = "+" if value > 0 else ""
    return sign + _money(value, comm)


def _totals_cell(bucket, key):
    if not bucket["totals"]:
        return "—"
    return "<br>".join(
        _money(bucket["totals"][c][key], c)
        for c in sorted(bucket["totals"],
                        key=lambda c: (c != "USD", c)))


def _delta_cell(bucket, field="delta"):
    delta = bucket.get(field) or {}
    if not delta:
        return "—"
    parts = []
    for c in sorted(delta, key=lambda c: (c != "USD", c)):
        d = delta[c]
        pct = (f' ({d["net_pct"]:+.0f}%)'
               if d.get("net_pct") is not None else "")
        parts.append(f'net {_signed(d["net"], c)}{pct}')
    return "<br>".join(parts)


def _row(data, bucket):
    cls = []
    if bucket.get("current"):
        cls.append("compare-current")
    if bucket.get("subtotal"):
        cls.append("compare-subtotal")
    marks = ""
    if bucket.get("current"):
        marks += ' <span class="badge">current</span>'
    if bucket.get("partial"):
        marks += ' <span class="badge">partial</span>'
    yoy = ""
    if bucket.get("yoy"):
        yoy = (f'<div class="compare-yoy">vs last year: '
               f'{_delta_cell(bucket, "yoy")}</div>')
    return (
        f'<tr class="{" ".join(cls)}">'
        f'<td>{_link(data, bucket, esc(bucket["label"]))}{marks}'
        f'<div class="compare-range">{bucket["begin"]} – '
        f'{bucket["end"]} · {bucket["count"]} txns</div></td>'
        f'<td class="num">{_totals_cell(bucket, "income")}</td>'
        f'<td class="num">{_totals_cell(bucket, "expenses")}</td>'
        f'<td class="num">{_totals_cell(bucket, "net")}</td>'
        f'<td class="num">{_delta_cell(bucket)}{yoy}</td></tr>')


def _chart(data, section):
    buckets = [b for b in section["buckets"]
               if not b.get("subtotal")]
    comms = sorted({c for b in buckets for c in b["totals"]},
                   key=lambda c: (c != "USD", c))
    if not buckets or not comms:
        return '<div class="empty">No data to chart</div>'
    comm = comms[0]
    vals = [(b["totals"].get(comm, {}).get("income", Decimal(0)),
             b["totals"].get(comm, {}).get("expenses",
                                           Decimal(0)))
            for b in buckets]
    top = max([max(i, e) for i, e in vals] + [Decimal(1)])
    slot = 64
    width = 70 + len(buckets) * slot
    height, baseline, plot = 220, 180, 140
    parts = [f'<svg class="chart compare-chart" fill="var(--fg)" '
             f'width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" role="group" '
             f'aria-label="{esc(section["title"])} chart '
             f'({esc(comm)})">',
             f'<text x="64" y="16" font-size="11">'
             f'Income / Expenses ({esc(comm)})</text>']
    for i, (bucket, (inc, exp)) in enumerate(zip(buckets, vals)):
        x = 64 + i * slot
        bars = ""
        for j, (value, color) in enumerate(
                ((inc, "var(--green)"), (exp, "var(--red)"))):
            h = int(abs(value) / top * plot) if value else 0
            bars += (f'<rect class="bar" x="{x + j * 26}" '
                     f'y="{baseline - h}" width="22" '
                     f'height="{h}" fill="{color}"/>')
        label = bucket["label"]
        short = label if len(label) <= 10 else label[:9] + "…"
        inner = bars + (
            f'<text x="{x + 24}" y="{baseline + 16}" '
            f'text-anchor="middle" font-size="10">'
            f'{esc(short)}</text>')
        parts.append(_link(data, bucket, inner))
    parts.append("</svg>")
    if len(comms) > 1:
        parts.append(f'<p class="compare-note">Chart: {esc(comm)} '
                     f'only; table shows every commodity.</p>')
    return "".join(parts)


def _section_html(data, section):
    rows = "".join(_row(data, b) for b in section["buckets"])
    summary = ""
    if section.get("summary"):
        s = section["summary"]
        summary = (f'<p class="compare-summary">'
                   f'{_link(data, s, esc(s["label"]))}: '
                   f'income {_totals_cell(s, "income")} · '
                   f'expenses {_totals_cell(s, "expenses")} · '
                   f'net {_totals_cell(s, "net")} '
                   f'({esc(s["delta_label"])}: '
                   f'{_delta_cell(s)})</p>')
    delta_head = section["buckets"][0]["delta_label"] \
        if section["buckets"] else "delta"
    body = (
        f'<p class="compare-subtitle">{esc(section["subtitle"])}</p>'
        f'{summary}'
        f'<div class="compare-toggle" role="group" '
        f'aria-label="{esc(section["title"])} view">'
        f'<button type="button" class="compare-view-btn active" '
        f'data-compare-view="table" aria-pressed="true">Table'
        f'</button><button type="button" class="compare-view-btn" '
        f'data-compare-view="chart" aria-pressed="false">Chart'
        f'</button></div>'
        f'<div class="compare-table table-wrap"><table '
        f'class="compare-table-el"><thead><tr><th>Bucket</th>'
        f'<th class="num">Income</th>'
        f'<th class="num">Expenses</th><th class="num">Net</th>'
        f'<th class="num">Delta net ({esc(delta_head)})</th>'
        f'</tr></thead><tbody>{rows}</tbody></table></div>'
        f'<div class="compare-chart-wrap" hidden>'
        f'{_chart(data, section)}</div>')
    return widget_html(section["title"], body, wide=True)


def compare_widgets(data) -> str:
    sections = data.get("comparisons") or []
    return "".join(_section_html(data, s) for s in sections)
