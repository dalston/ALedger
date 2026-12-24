"""web.dashboard_compare_chart — comparison SVG charts.

Ungrouped: paired income (green) / expenses (red) bars per
bucket, value label on each bar; bar, value and axis label
are all chart links to the bucket's transactions (income /
expenses bars narrow to that flow root when exact — see
web.compare_links). Axis labels are two centred lines: name
(month/weekday/Qn/year) over a subtle parenthesised year.
Grouped (All Months, long Quarters/Weeks): one net bar per
year inside each month/quarter/ISO-week group, adjacent with
no spacing within the group and a gap between groups,
colour = year with a year legend; hover carries the exact
name, numerical identity, income/expenses/net and range.
Primary commodity only (USD first); the table shows every
commodity. Negative values diverge below the baseline.
"""
from __future__ import annotations

from decimal import Decimal

from .compare_links import bucket_link, commodity_order, compact
from ..core.money import Money
from .html import esc

__all__ = ["compare_chart"]

_PALETTE = ("var(--blue)", "var(--orange)", "var(--green)",
            "var(--magenta)", "var(--cyan)", "var(--yellow)",
            "var(--red)", "var(--teal)")
_LEFT, _TOP, _PLOT, _LABEL_Y = 64, 48, 150, 214
_HEIGHT = 240


def _color(index):
    if index < len(_PALETTE):
        return _PALETTE[index]
    return f"hsl({(index * 137) % 360} 65% 60%)"


def _hover(bucket, comm, focus=None):
    totals = bucket["totals"].get(comm, {})
    zero = Decimal(0)
    name = f"{bucket['label']} {bucket['sublabel']}".strip()
    span = (bucket["begin"].isoformat()
            if bucket["begin"] == bucket["end"] else
            f"{bucket['begin']} – {bucket['end']}")
    head = f"{focus} — " if focus else ""
    partial = " · partial" if bucket.get("partial") else ""
    return (f"{head}{name} · {bucket['numeric_label']} · "
            f"Income {str(Money(totals.get("income", zero), comm))} · "
            f"Expenses {str(Money(totals.get("expenses", zero), comm))} · "
            f"Net {str(Money(totals.get("net", zero), comm))} · "
            f"{span}{partial}")


def _scale(values):
    top = max([v for v in values if v > 0] + [Decimal(0)])
    bottom = max([-v for v in values if v < 0] + [Decimal(0)])
    total = top + bottom or Decimal(1)
    baseline = _TOP + int(_PLOT * top / total)
    return baseline, total


def _bar(data, bucket, x, width, baseline, total, value,
         color, comm, root=None, focus=None, series=None,
         show_value=True):
    height = int(abs(value) / total * _PLOT) if value else 0
    y = baseline - height if value >= 0 else baseline
    stroke = (' stroke="var(--fg)" stroke-width="2"'
              if bucket.get("current") else "")
    series_attr = (f' data-series-year="{series}"'
                   if series is not None else "")
    inner = (
        f"<title>{esc(_hover(bucket, comm, focus))}</title>"
        f'<rect class="hit" x="{x}" y="{_TOP}" width="{width}" '
        f'height="{_PLOT}" fill="transparent"/>'
        f'<rect class="bar compare-bar" x="{x}" y="{y}" '
        f'width="{width}" height="{height}" fill="{color}"'
        f'{stroke}{series_attr} '
        f'data-group="{esc(bucket.get("group_label", ""))}"/>')
    if show_value:
        vy = y - 4 if value >= 0 else y + height + 12
        inner += (
            f'<text class="compare-value" x="{x + width // 2}" '
            f'y="{vy}" text-anchor="middle" font-size="9">'
            f'{compact(value, comm)}</text>')
    return bucket_link(data, bucket, inner, root=root,
                       hover=_hover(bucket, comm, focus))


def _axis_label(data, bucket, center, primary, sublabel,
                link=True):
    inner = (
        f"<title>{esc(bucket['hover_label'])}</title>"
        f'<text class="compare-axis-label" x="{center}" '
        f'y="{_LABEL_Y}" text-anchor="middle" font-size="11">'
        f'{esc(primary)}</text>')
    if sublabel:
        inner += (
            f'<text class="compare-axis-sublabel" x="{center}" '
            f'y="{_LABEL_Y + 14}" text-anchor="middle" '
            f'font-size="9" opacity="0.65">{esc(sublabel)}</text>')
    return bucket_link(data, bucket, inner) if link else inner


def _legend(items):
    parts, x = [], _LEFT
    for label, color, year in items:
        attr = (f' data-legend-year="{year}"'
                if year is not None else "")
        parts.append(
            f'<g class="compare-legend"{attr}>'
            f'<rect x="{x}" y="8" width="12" height="12" '
            f'fill="{color}"/><text x="{x + 16}" y="18" '
            f'font-size="11">{esc(label)}</text></g>')
        x += 18 + len(str(label)) * 8 + 18
    return "".join(parts), x


def _svg(section, comm, width, legend, body, baseline):
    return (
        f'<svg class="chart compare-chart" fill="var(--fg)" '
        f'width="{width}" height="{_HEIGHT}" '
        f'viewBox="0 0 {width} {_HEIGHT}" role="group" '
        f'data-compare-chart="{esc(section["id"])}" '
        f'data-grouped="{str(bool(section.get("grouped"))).lower()}" '
        f'aria-label="{esc(section["title"])} chart '
        f'({esc(comm)})">{legend}'
        f'<line x1="{_LEFT - 8}" y1="{baseline}" '
        f'x2="{width - 8}" y2="{baseline}" '
        f'stroke="currentColor" stroke-width="1"/>'
        f'{"".join(body)}</svg>')


def _ungrouped(data, section, buckets, comm):
    zero = Decimal(0)
    vals = [(b["totals"].get(comm, {}).get("income", zero),
             b["totals"].get(comm, {}).get("expenses", zero))
            for b in buckets]
    baseline, total = _scale([v for pair in vals for v in pair])
    slot = max(60, min(96, max(len(b["label"]) for b in buckets)
                       * 7 + 16))
    bar_w = (slot - 16) // 2
    width = _LEFT + len(buckets) * slot + 16
    legend, _ = _legend([("Income", "var(--green)", None),
                         ("Expenses", "var(--red)", None)])
    body = []
    for i, (bucket, (inc, exp)) in enumerate(zip(buckets, vals)):
        x = _LEFT + i * slot
        body.append(_bar(data, bucket, x + 4, bar_w, baseline,
                         total, inc, "var(--green)", comm,
                         root="income", focus="Income"))
        body.append(_bar(data, bucket, x + 8 + bar_w, bar_w,
                         baseline, total, exp, "var(--red)",
                         comm, root="expenses",
                         focus="Expenses"))
        body.append(_axis_label(data, bucket, x + slot // 2,
                                bucket["label"],
                                bucket["sublabel"]))
    return _svg(section, comm, width, legend, body, baseline)


def _grouped(data, section, buckets, comm):
    zero = Decimal(0)
    series = section.get("series") or sorted(
        {b["series_key"] for b in buckets})
    groups = []
    for bucket in buckets:
        if bucket["group_key"] not in groups:
            groups.append(bucket["group_key"])
    groups.sort()
    by_key = {(b["group_key"], b["series_key"]): b
              for b in buckets}
    vals = [b["totals"].get(comm, {}).get("net", zero)
            for b in buckets]
    baseline, total = _scale(vals)
    bar_w = 24 if len(series) <= 4 else 18 if len(series) <= 6 \
        else 14
    group_w = bar_w * len(series)
    labels = {}
    for bucket in buckets:
        labels.setdefault(bucket["group_key"], bucket)
    slot = max(group_w + 30,
               max(len(labels[g]["group_label"]
                       if section["kind"] == "week"
                       else labels[g]["label"])
                   for g in groups) * 7 + 24)
    width = _LEFT + len(groups) * slot + 16
    legend, legend_end = _legend(
        [(str(year), _color(i), year)
         for i, year in enumerate(series)])
    width = max(width, legend_end + 16)
    body = []
    for gi, group in enumerate(groups):
        x = _LEFT + gi * slot
        bars_x = x + (slot - group_w) // 2
        for si, year in enumerate(series):
            bucket = by_key.get((group, year))
            if bucket is None:
                continue  # missing year keeps its slot
            value = bucket["totals"].get(comm, {}).get(
                "net", zero)
            body.append(_bar(
                data, bucket, bars_x + si * bar_w, bar_w,
                baseline, total, value, _color(si), comm,
                focus="Net", series=year,
                show_value=bar_w >= 18))
        first = labels[group]
        if section["kind"] == "week":
            primary, sublabel = "Monday", f"({first['group_label']})"
        else:
            primary, sublabel = first["label"], ""
        body.append(_axis_label(data, first, x + slot // 2,
                                primary, sublabel, link=False))
    return _svg(section, comm, width, legend, body, baseline)


def compare_chart(data, section):
    buckets = [b for b in section["buckets"]
               if not b.get("subtotal")]
    if not buckets:
        return '<div class="empty">No data to chart</div>'
    comms = commodity_order(
        {c for b in buckets for c in b["totals"]})
    comm = comms[0] if comms else "USD"
    chart = (_grouped(data, section, buckets, comm)
             if section.get("grouped")
             else _ungrouped(data, section, buckets, comm))
    if len(comms) > 1:
        chart += (f'<p class="compare-note">Chart: {esc(comm)} '
                  f'only; table shows every commodity.</p>')
    return chart
