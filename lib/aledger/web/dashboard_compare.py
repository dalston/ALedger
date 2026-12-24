"""web.dashboard_compare — period-comparison widgets.

Renders services.period_compare sections (Years / Quarters /
Months / Weeks / Days) on Dashboards. Chart is the default
view; Table is the secondary toggle, remembered per section
in localStorage by static/compare.js
(aledger-compare-view:<section-id>). Table rows are
chronological even when the chart is grouped, and show the
numerical + named label (2026-11 · November (2026),
2026-W47 · Monday (2026)). Bucket label / bar / value click
-> right-panel Transactions for that bucket via the existing
chart-link routing (web.compare_links).
"""
from __future__ import annotations

from .compare_links import bucket_link, delta_cell, totals_cell
from .dashboard_compare_chart import compare_chart
from .html import esc
from .widget_scope import widget_html

__all__ = ["compare_widgets"]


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
               f'{delta_cell(bucket["yoy"])}</div>')
    label = bucket.get("table_label") or bucket["label"]
    return (
        f'<tr class="{" ".join(cls)}">'
        f'<td>{bucket_link(data, bucket, esc(label))}{marks}'
        f'<div class="compare-range">{bucket["begin"]} – '
        f'{bucket["end"]} · {bucket["count"]} txns'
        f'{" · " + str(bucket["uncategorized_count"]) + " uncategorized" if bucket.get("uncategorized_count") else ""}'
        f'</div></td>'
        f'<td class="num">{totals_cell(bucket["totals"], "income")}</td>'
        f'<td class="num">{totals_cell(bucket["totals"], "expenses")}</td>'
        f'<td class="num">{totals_cell(bucket["totals"], "net")}</td>'
        f'<td class="num">{delta_cell(bucket.get("delta"))}'
        f'{yoy}</td></tr>')


def _section_html(data, section):
    rows = "".join(_row(data, b) for b in section["buckets"])
    summary = ""
    if section.get("summary"):
        s = section["summary"]
        summary = (
            f'<p class="compare-summary">'
            f'{bucket_link(data, s, esc(s["label"]))}: '
            f'income {totals_cell(s["totals"], "income")} · '
            f'expenses {totals_cell(s["totals"], "expenses")} · '
            f'net {totals_cell(s["totals"], "net")} '
            f'({esc(s["delta_label"])}: '
            f'{delta_cell(s.get("delta"))})</p>')
    delta_head = (section["buckets"][0]["delta_label"]
                  if section["buckets"] else "delta")
    body = (
        f'<div class="compare-section" '
        f'data-compare-section="{esc(section["id"])}">'
        f'<p class="compare-subtitle">'
        f'{esc(section["subtitle"])}</p>{summary}'
        f'<div class="compare-toggle" role="group" '
        f'aria-label="{esc(section["title"])} view">'
        f'<button type="button" class="compare-view-btn active" '
        f'data-compare-view="chart" aria-pressed="true">Chart'
        f'</button><button type="button" '
        f'class="compare-view-btn" data-compare-view="table" '
        f'aria-pressed="false">Table</button></div>'
        f'<div class="compare-chart-wrap">'
        f'{compare_chart(data, section)}</div>'
        f'<div class="compare-table table-wrap" hidden><table '
        f'class="compare-table-el"><thead><tr><th>Bucket</th>'
        f'<th class="num">Income</th>'
        f'<th class="num">Expenses</th><th class="num">Net</th>'
        f'<th class="num">Delta net ({esc(delta_head)})</th>'
        f'</tr></thead><tbody>{rows}</tbody></table></div></div>')
    return widget_html(section["title"], body, wide=True)


def compare_widgets(data) -> str:
    sections = data.get("comparisons") or []
    return "".join(_section_html(data, s) for s in sections)
