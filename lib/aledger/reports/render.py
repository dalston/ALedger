"""reports.render — CSV/TSV/JSON/table + terminal & SVG charts.

Purpose: turn compute rows into spreadsheet-friendly text and
  charts. No aggregation here.
Inputs: build_report dict, MonthSummary / BurndownRow lists.
Outputs: str. Amounts are plain Decimal strings ("3000.00", no
  currency symbol, no thousands separators) so spreadsheets parse
  them as numbers; commodity is its own column.
Invariants:
  - One header row, LF line endings, csv-module quoting (CSV/TSV).
  - Terminal chart: unicode bars by default, ASCII on request;
    ANSI colour only when the caller says so (cli decides from
    isatty / NO_COLOR / TERM=dumb / --out).
  - SVG is a standalone document (xmlns, background, escaped
    labels), safe to save with --out and open in a browser.
  - No float for money; bar scaling is Decimal arithmetic.
"""
from __future__ import annotations

import csv
import html
import io
import json
from decimal import Decimal, ROUND_HALF_UP

from .compute import BurndownRow, MonthSummary

__all__ = ["delimited", "table", "render_report", "render_burndown",
           "render_terminal_chart", "render_svg_chart"]

_REPORT_FIELDS = ["period", "section", "account", "commodity",
                  "amount"]
_BURNDOWN_FIELDS = ["date", "commodity", "spent", "cumulative",
                    "budget", "pace", "remaining"]


def _s(value: Decimal | None) -> str:
    return "" if value is None else str(value)


def delimited(rows: list[dict], fields: list[str],
              delimiter: str = ",") -> str:
    """Rows (dicts of str) -> CSV/TSV text with one header row."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields,
                            delimiter=delimiter, lineterminator="\n",
                            extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def table(rows: list[dict], fields: list[str],
          right: frozenset[str] = frozenset()) -> str:
    """Aligned plain-text table; `right` fields right-align."""
    widths = {f: max([len(f)] + [len(str(r.get(f, "")))
                                  for r in rows]) for f in fields}

    def fmt(row: dict) -> str:
        cells = []
        for f in fields:
            text = str(row.get(f, ""))
            cells.append(text.rjust(widths[f]) if f in right
                         else text.ljust(widths[f]))
        return "  ".join(cells).rstrip()

    lines = [fmt({f: f for f in fields}),
             "  ".join("-" * widths[f] for f in fields)]
    lines.extend(fmt(r) for r in rows)
    return "\n".join(lines) + "\n"


def _report_rows(report: dict, with_totals: bool) -> list[dict]:
    rows = [{"period": r.period, "section": r.section,
             "account": r.account, "commodity": r.commodity,
             "amount": _s(r.amount)} for r in report["rows"]]
    if with_totals:
        rows += [{"period": report["period"],
                  "section": f"total_{t['section']}",
                  "account": "TOTAL", "commodity": t["commodity"],
                  "amount": _s(t["amount"])}
                 for t in report["totals"]]
    rows += [{"period": report["period"], "section": "balance",
              "account": b.account, "commodity": b.commodity,
              "amount": _s(b.amount)} for b in report["balances"]]
    return rows


def render_report(report: dict, fmt: str = "table") -> str:
    """build_report dict -> csv | tsv | json | table.

    CSV/TSV carry data rows only (totals would double-count in a
    spreadsheet SUM); table adds TOTAL rows; JSON is structured
    with Decimal-string amounts.
    """
    if fmt in ("csv", "tsv"):
        return delimited(_report_rows(report, False),
                         _REPORT_FIELDS,
                         "," if fmt == "csv" else "\t")
    if fmt == "table":
        return table(_report_rows(report, True), _REPORT_FIELDS,
                     right=frozenset({"amount"}))
    if fmt == "json":
        doc = {
            "period": report["period"],
            "start": report["start"].isoformat(),
            "end": report["end"].isoformat(),
            "rows": [{"period": r.period, "section": r.section,
                      "account": r.account,
                      "commodity": r.commodity,
                      "amount": _s(r.amount)}
                     for r in report["rows"]],
            "totals": [{"section": t["section"],
                        "commodity": t["commodity"],
                        "amount": _s(t["amount"])}
                       for t in report["totals"]],
            "balances": [{"account": b.account,
                          "commodity": b.commodity,
                          "amount": _s(b.amount)}
                         for b in report["balances"]],
        }
        return json.dumps(doc, indent=2) + "\n"
    raise ValueError(f"unknown report format {fmt!r}")


def _burndown_dicts(rows: list[BurndownRow],
                    nulls: bool) -> list[dict]:
    def val(v: Decimal | None):
        return (None if v is None else _s(v)) if nulls else _s(v)
    return [{"date": r.day.isoformat(), "commodity": r.commodity,
             "spent": _s(r.spent), "cumulative": _s(r.cumulative),
             "budget": val(r.budget), "pace": val(r.pace),
             "remaining": val(r.remaining)} for r in rows]


def render_burndown(rows: list[BurndownRow], fmt: str = "table") -> str:
    """BurndownRow list -> table | csv | json (null budget in JSON)."""
    if fmt == "csv":
        return delimited(_burndown_dicts(rows, False),
                         _BURNDOWN_FIELDS)
    if fmt == "table":
        return table(_burndown_dicts(rows, False), _BURNDOWN_FIELDS,
                     right=frozenset(_BURNDOWN_FIELDS[2:]))
    if fmt == "json":
        return json.dumps({"rows": _burndown_dicts(rows, True)},
                          indent=2) + "\n"
    raise ValueError(f"unknown burndown format {fmt!r}")


def _bar_len(value: Decimal, scale: Decimal, width: int) -> int:
    if value <= 0 or scale <= 0:
        return 0
    return int((value * width / scale).to_integral_value(
        rounding=ROUND_HALF_UP))


def render_terminal_chart(summaries: list[MonthSummary],
                          color: bool = False,
                          unicode_bars: bool = True,
                          width: int = 36) -> str:
    """Grouped income/expense bars per month, one block per
    commodity. Colour wraps the bar only (green income, red
    expense); the caller owns the NO_COLOR / non-TTY decision."""
    if not summaries:
        return "no data\n"
    glyph = "█" if unicode_bars else "#"
    commodities: list[str] = []
    for s in summaries:
        if s.commodity not in commodities:
            commodities.append(s.commodity)
    lines: list[str] = []
    for comm in commodities:
        rows = [s for s in summaries if s.commodity == comm]
        scale = max([max(s.income, s.expenses) for s in rows]
                    + [Decimal(0)])
        lines.append(comm)
        for s in rows:
            for label, value, code in (("income", s.income, "32"),
                                       ("expenses", s.expenses,
                                        "31")):
                count = _bar_len(value, scale, width)
                bar = glyph * count
                if color and bar:
                    bar = f"\x1b[{code}m{bar}\x1b[0m"
                bar += " " * (width - count)
                lines.append(
                    f"{s.month} {label:<8} {bar} "
                    f"{_s(value):>12} {comm}".rstrip())
    return "\n".join(lines) + "\n"


def render_svg_chart(summaries: list[MonthSummary],
                     commodity: str = "USD",
                     title: str | None = None) -> str:
    """Standalone SVG document: grouped income/expense bars for
    one commodity. Labels escaped; amounts as Decimal strings."""
    comm = commodity.upper()
    rows = [s for s in summaries if s.commodity == comm]
    heading = title or f"Monthly income and expenses ({comm})"
    esc = lambda text: html.escape(str(text), quote=True)
    n = max(len(rows), 1)
    width, height, baseline, plot_h, bar_w = 80 + n * 72, 260, 210, 150, 28
    top = max([max(s.income, s.expenses) for s in rows]
              + [Decimal(0)])
    scale = top if top > 0 else Decimal(1)
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{esc(heading)}">',
        f"<title>{esc(heading)}</title>",
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="56" y="24" font-size="14" fill="#111111">'
        f"{esc(heading)}</text>",
        '<rect x="56" y="34" width="12" height="12" fill="#2563eb"/>'
        '<text x="72" y="44" font-size="11" fill="#111111">'
        "Income</text>",
        '<rect x="136" y="34" width="12" height="12" '
        'fill="#dc2626"/>'
        '<text x="152" y="44" font-size="11" fill="#111111">'
        "Expenses</text>",
        f'<line x1="56" y1="{baseline}" x2="{width - 16}" '
        f'y2="{baseline}" stroke="#111111" stroke-width="1"/>',
        f'<text x="52" y="{baseline - plot_h + 4}" '
        f'text-anchor="end" font-size="11" fill="#111111">'
        f"{esc(_s(top))}</text>",
        f'<text x="52" y="{baseline + 4}" text-anchor="end" '
        f'font-size="11" fill="#111111">0</text>',
    ]
    if not rows:
        parts.append(
            f'<text x="56" y="{baseline - 20}" font-size="12" '
            'fill="#111111">no data</text>')
    for i, s in enumerate(rows):
        x = 64 + i * 72
        for j, (value, fill) in enumerate(
                ((s.income, "#2563eb"), (s.expenses, "#dc2626"))):
            bar_h = _bar_len(value, scale, plot_h)
            bx, by = x + j * (bar_w + 4), baseline - bar_h
            parts.append(
                f'<rect x="{bx}" y="{by}" width="{bar_w}" '
                f'height="{bar_h}" fill="{fill}"/>')
            if value > 0:
                parts.append(
                    f'<text x="{bx + bar_w // 2}" y="{by - 4}" '
                    f'text-anchor="middle" font-size="10" '
                    f'fill="#111111">{esc(_s(value))}</text>')
        parts.append(
            f'<text x="{x + bar_w}" y="{baseline + 16}" '
            f'text-anchor="middle" font-size="11" fill="#111111">'
            f"{esc(s.month)}</text>")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
