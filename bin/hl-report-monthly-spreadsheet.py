#!/usr/bin/env python3
"""Generate category comparison spreadsheets from hledger journal data.

Produces FODS and/or Excel files with configurable worksheets:
  - Account Overview   (bank balance / income / expenses line chart)
  - Year Dashboards    (top-12 category trends per year, line chart)
  - Year Comparisons   (all categories side-by-side per year)
  - Monthly Details    (per-month transaction listings)
  - Recurring Expenses (expected monthly costs from forecast journal)

Examples:
  # Everything, both formats (default)
  python3 reports/gen_full_comparison.py

  # FODS only, skip transaction detail sheets
  python3 reports/gen_full_comparison.py --format fods --no-details

  # Excel only, overview + recurring forecast only
  python3 reports/gen_full_comparison.py --format xlsx --no-dashboards --no-comparisons --no-details

  # Just the dashboards and comparisons, no overview or recurring
  python3 reports/gen_full_comparison.py --no-overview --no-recurring

  # Custom output path
  python3 reports/gen_full_comparison.py -o reports/q1-review

  # Verbose logging
  python3 reports/gen_full_comparison.py -v
"""
from __future__ import annotations

import argparse
import calendar
import csv
import io
import logging
import re
import subprocess
import sys
import xml.sax.saxutils as xu
from decimal import Decimal
from pathlib import Path

__all__ = ["main"]

logger = logging.getLogger(__name__)

# ── Category colors ──────────────────────────────────────────────────
CATEGORY_COLORS = [
    "#2b5797", "#c0504d", "#4bacc6", "#9bbb59", "#8064a2",
    "#f79646", "#4f81bd", "#c0392b", "#1abc9c", "#e67e22",
    "#3498db", "#e74c3c", "#2ecc71", "#9b59b6", "#f39c12",
    "#16a085", "#d35400", "#2980b9", "#8e44ad", "#27ae60",
    "#c9302c", "#5dade2", "#48c9b0", "#f4d03f", "#af7ac5",
]

OVERVIEW_COLORS = {
    "bank_balance": "#2b5797",
    "income": "#27ae60",
    "expenses": "#c0504d",
}

FORECAST_TYPE_COLORS = {
    "fixed": "#2b5797",
    "recurring-stable": "#4bacc6",
    "recurring-volatile": "#f79646",
    "sinking-fund": "#9bbb59",
}


# ── CLI ──────────────────────────────────────────────────────────────
def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gen_full_comparison",
        description="Generate category comparison spreadsheets from hledger data.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  %(prog)s                              # all sheets, both formats
  %(prog)s --format xlsx                # Excel only
  %(prog)s --format fods                # FODS only
  %(prog)s --no-details --no-recurring  # skip detail + forecast sheets
  %(prog)s -o reports/q1-review -v      # custom basename, verbose
""",
    )

    parser.add_argument(
        "-f", "--file", metavar="JOURNAL",
        help="hledger journal file (default: auto-detect)",
    )
    parser.add_argument(
        "-o", "--output", metavar="PATH",
        help="output path/basename without extension "
             "(default: reports/full-category-comparison)",
    )
    parser.add_argument(
        "--format", choices=["both", "fods", "xlsx"], default="both",
        help="output format (default: both)",
    )

    sheets = parser.add_argument_group("worksheet selection")
    sheets.add_argument(
        "--no-overview", action="store_true",
        help="omit the Account Overview sheet",
    )
    sheets.add_argument(
        "--no-dashboards", action="store_true",
        help="omit per-year dashboard sheets (charts)",
    )
    sheets.add_argument(
        "--no-comparisons", action="store_true",
        help="omit per-year category comparison tables",
    )
    sheets.add_argument(
        "--no-details", action="store_true",
        help="omit per-month transaction detail sheets",
    )
    sheets.add_argument(
        "--no-recurring", action="store_true",
        help="omit the Expected Recurring Expenses sheet",
    )

    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="enable debug logging",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="gather data and report what would be written, but do not "
             "create files",
    )
    return parser


# ── Helpers ──────────────────────────────────────────────────────────
def _run_hledger(journal: str, *args: str) -> str:
    cmd = ["hledger", "-f", journal] + list(args)
    logger.debug("Running: %s", " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return r.stdout


def _parse_amount(s: str) -> Decimal:
    s = s.strip().replace(",", "")
    if s in ("0", "", "$0", "$0.00"):
        return Decimal("0")
    return Decimal(s.replace("$", ""))


def _esc(s: str) -> str:
    return xu.escape(str(s))


def _month_end(m: str) -> str:
    y, mo = m.split("-")
    _, last = calendar.monthrange(int(y), int(mo))
    return f"{y}-{mo}-{last:02d}"


def _month_label(m: str) -> str:
    y, mo = m.split("-")
    return f"{calendar.month_abbr[int(mo)]} {y}"


def _detect_journal() -> str:
    for candidate in ["main.journal", "all.journal", "default.journal"]:
        if Path(candidate).exists():
            return candidate
    result = subprocess.run(
        ["hledger", "files"], capture_output=True, text=True,
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip().splitlines()[0]
    print("Error: Cannot detect journal file. Use -f to specify.",
          file=sys.stderr)
    sys.exit(1)


# ── Data gathering ───────────────────────────────────────────────────
class LedgerData:
    """All data needed to build the spreadsheets."""

    def __init__(self, journal: str) -> None:
        self.journal = journal
        self.all_months: list[str] = []
        self.categories: list[str] = []
        self.cat_data: dict[str, dict[str, Decimal]] = {}
        self.cat_color: dict[str, str] = {}
        self.bank_balance: dict[str, Decimal] = {}
        self.income_data: dict[str, Decimal] = {}
        self.expense_totals: dict[str, Decimal] = {}
        self.month_txns: dict[str, list[dict]] = {}
        self.years: dict[int, list[str]] = {}
        self.forecast_entries: list[dict] = []
        self.forecast_groups: list[dict] = []

    def _hledger(self, *args: str) -> str:
        return _run_hledger(self.journal, *args)

    def discover_months(self) -> None:
        logger.info("Discovering date range...")
        csv_out = self._hledger(
            "balance", "expenses", "--monthly", "--flat",
            "--depth", "1", "--empty", "-O", "csv",
        )
        reader = csv.DictReader(io.StringIO(csv_out))
        if reader.fieldnames is None:
            print("Error: No expense data found in journal.",
                  file=sys.stderr)
            sys.exit(1)
        self.all_months = [
            f for f in reader.fieldnames if f != "account"
        ]
        self.years = {}
        for m in self.all_months:
            y = int(m.split("-")[0])
            self.years.setdefault(y, []).append(m)
        logger.info("Found %d months: %s … %s",
                     len(self.all_months),
                     self.all_months[0], self.all_months[-1])

    def fetch_categories(self) -> None:
        logger.info("Fetching category balances...")
        end_m = self.all_months[-1]
        end_y, end_mo = end_m.split("-")
        if int(end_mo) == 12:
            end_arg = f"{int(end_y) + 1}-01"
        else:
            end_arg = f"{end_y}-{int(end_mo) + 1:02d}"

        csv_out = self._hledger(
            "balance", "--begin", self.all_months[0], "--end", end_arg,
            "--monthly", "--depth", "2", "--empty", "--flat",
            "-O", "csv", "expenses",
        )
        self.categories = []
        self.cat_data = {}
        for row in csv.DictReader(io.StringIO(csv_out)):
            if row["account"].startswith("Total"):
                continue
            acct = row["account"].replace("expenses:", "")
            self.categories.append(acct)
            self.cat_data[acct] = {
                m: _parse_amount(row[m]) for m in self.all_months
            }

        self.cat_color = {
            c: CATEGORY_COLORS[i % len(CATEGORY_COLORS)]
            for i, c in enumerate(self.categories)
        }
        self.expense_totals = {
            m: sum(self.cat_data[c][m] for c in self.categories)
            for m in self.all_months
        }
        logger.info("  %d categories", len(self.categories))

    def fetch_bank_balances(self) -> None:
        logger.info("Fetching bank balances (historical)...")
        csv_out = self._hledger(
            "balance", "--monthly", "--flat", "--empty",
            "--historical", "-O", "csv", "assets:bank",
        )
        for row in csv.DictReader(io.StringIO(csv_out)):
            if row["account"].startswith("Total"):
                for m in self.all_months:
                    self.bank_balance[m] = _parse_amount(row[m])
                break

    def fetch_income(self) -> None:
        logger.info("Fetching income totals...")
        csv_out = self._hledger(
            "balance", "income", "--monthly", "--flat",
            "--depth", "1", "--empty", "-O", "csv",
        )
        for row in csv.DictReader(io.StringIO(csv_out)):
            if row["account"] == "income":
                for m in self.all_months:
                    self.income_data[m] = abs(_parse_amount(row[m]))
                break
            if row["account"].startswith("Total"):
                for m in self.all_months:
                    self.income_data[m] = abs(_parse_amount(row[m]))
                break

    def fetch_transactions(self) -> None:
        logger.info("Fetching transaction registers (%d months)...",
                     len(self.all_months))
        for m in self.all_months:
            csv_out = self._hledger(
                "register", "--begin", m, "--end", _month_end(m),
                "-O", "csv", "expenses",
            )
            txns = []
            for row in csv.DictReader(io.StringIO(csv_out)):
                txns.append({
                    "date": row["date"],
                    "description": row["description"],
                    "account": row["account"],
                    "amount": _parse_amount(row["amount"]),
                })
            self.month_txns[m] = txns
            logger.info("  %s: %d transactions",
                         _month_label(m), len(txns))

    def fetch_forecast(self) -> None:
        logger.info("Fetching forecast data...")
        last_m = self.all_months[-1]
        end_y, end_mo = last_m.split("-")
        if int(end_mo) == 12:
            fc_begin = f"{int(end_y) + 1}-01"
        else:
            fc_begin = f"{end_y}-{int(end_mo) + 1:02d}"
        fc_end_y, fc_end_mo = fc_begin.split("-")
        if int(fc_end_mo) == 12:
            fc_end = f"{int(fc_end_y) + 1}-01"
        else:
            fc_end = f"{fc_end_y}-{int(fc_end_mo) + 1:02d}"

        csv_out = self._hledger(
            "register", "--forecast", "--begin", fc_begin,
            "--end", fc_end, "-O", "csv",
            "expenses", "income", "transfers",
        )
        self.forecast_entries = []
        for row in csv.DictReader(io.StringIO(csv_out)):
            self.forecast_entries.append({
                "group": row["description"],
                "account": row["account"].strip("()"),
                "amount": _parse_amount(row["amount"]),
            })
        logger.info("  %d forecast postings", len(self.forecast_entries))

        self._parse_forecast_metadata()

    def _parse_forecast_metadata(self) -> None:
        """Parse the forecast journal file for comments with type/since."""
        forecast_path = Path(self.journal).parent / "budget" / "forecast.journal"
        type_map: dict[str, str] = {}
        since_map: dict[str, str] = {}
        annual_map: dict[str, str] = {}

        if forecast_path.exists():
            text = forecast_path.read_text(encoding="utf-8")
            for line in text.splitlines():
                line = line.strip()
                m = re.match(
                    r'\(([^)]+)\)\s+\$[\d,.-]+\s*;\s*(.*)', line,
                )
                if not m:
                    continue
                acct = m.group(1)
                comment = m.group(2)
                sm = re.search(r'since (\d{4}-\d{2}-\d{2})', comment)
                if sm:
                    since_map[acct] = sm.group(1)
                for tag in ("fixed", "recurring-stable",
                            "recurring-volatile"):
                    if tag in comment:
                        type_map[acct] = tag
                        break
                am = re.search(r'annual ~\$([0-9,]+)', comment)
                if am:
                    type_map[acct] = "sinking-fund"
                    annual_map[acct] = am.group(1)

        groups: dict[str, list[dict]] = {}
        for e in self.forecast_entries:
            g = e["group"]
            groups.setdefault(g, []).append(e)

        self.forecast_groups = []
        for g, entries in groups.items():
            for e in entries:
                acct = e["account"]
                ftype = type_map.get(acct, "")
                since = since_map.get(acct, "")
                annual = annual_map.get(acct, "")
                self.forecast_groups.append({
                    "group": g,
                    "account": acct,
                    "amount": e["amount"],
                    "type": ftype,
                    "since": since,
                    "annual": annual,
                })

    def top_cats_for_year(self, year: int, n: int = 12) -> list[str]:
        months = self.years[year]
        totals = {
            c: sum(self.cat_data[c][m] for m in months)
            for c in self.categories
        }
        return sorted(
            self.categories, key=lambda c: totals[c], reverse=True
        )[:n]


# ── FODS generation ──────────────────────────────────────────────────
NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:number="urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
    'xmlns:chart="urn:oasis:names:tc:opendocument:xmlns:chart:1.0" '
    'xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2" '
    'xmlns:calcext="urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0" '
    'xmlns:loext="urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0" '
    'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
    'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0" '
)


def _fods_text_cell(v: str, style: str = "") -> str:
    s = f' table:style-name="{style}"' if style else ""
    return (f'<table:table-cell{s} office:value-type="string">'
            f'<text:p>{_esc(v)}</text:p></table:table-cell>')


def _fods_num_cell(v: Decimal | float, style: str = "ce_cur") -> str:
    fv = float(v)
    return (f'<table:table-cell table:style-name="{style}" '
            f'office:value-type="float" office:value="{fv:.2f}">'
            f'<text:p>${fv:,.2f}</text:p></table:table-cell>')


def _fods_empty_cell(n: int = 1) -> str:
    if n <= 1:
        return '<table:table-cell/>'
    return f'<table:table-cell table:number-columns-repeated="{n}"/>'


def _fods_chart(chart_name: str, title: str, labels: list[str],
                series_data: list[tuple[str, str, list[Decimal]]],
                width: str = "260mm", height: str = "130mm") -> str:
    lines: list[str] = []
    A = lines.append

    A(f'<draw:frame draw:name="{_esc(chart_name)}" '
      f'svg:x="0mm" svg:y="0mm" svg:width="{width}" '
      f'svg:height="{height}">')
    A('<draw:object>')
    A(f'<office:document {NS} office:version="1.3" '
      'office:mimetype="application/vnd.oasis.opendocument.chart">')
    A('<office:automatic-styles>')
    for si, (_, color, _) in enumerate(series_data):
        A(f'<style:style style:name="ds{si}" '
          f'style:family="chart">')
        A(f'  <style:graphic-properties '
          f'svg:stroke-color="{color}" svg:stroke-width="0.8mm" '
          f'draw:fill-color="{color}"/>')
        A(f'</style:style>')
    A('</office:automatic-styles>')
    A('<office:body><office:chart>')
    A(f'<chart:chart chart:class="chart:line" '
      f'svg:width="{width}" svg:height="{height}">')
    A(f'<chart:title><text:p>{_esc(title)}</text:p></chart:title>')
    A('<chart:legend chart:legend-position="right"/>')
    A('<chart:plot-area chart:data-source-has-labels="both">')
    A('<chart:axis chart:dimension="x" chart:name="primary-x">'
      '<chart:categories/></chart:axis>')
    A('<chart:axis chart:dimension="y" chart:name="primary-y">'
      '<chart:grid chart:class="major"/></chart:axis>')
    for si, (_, _, vals) in enumerate(series_data):
        A(f'<chart:series chart:style-name="ds{si}">')
        for _ in vals:
            A('<chart:data-point/>')
        A('</chart:series>')
    A('</chart:plot-area>')

    A('<table:table table:name="local-table">')
    A('<table:table-header-columns>'
      '<table:table-column/></table:table-header-columns>')
    A('<table:table-columns>')
    for _ in series_data:
        A('<table:table-column/>')
    A('</table:table-columns>')
    A('<table:table-header-rows><table:table-row>')
    A(_fods_text_cell(""))
    for name, _, _ in series_data:
        A(_fods_text_cell(name))
    A('</table:table-row></table:table-header-rows>')
    A('<table:table-rows>')
    for li, label in enumerate(labels):
        A('<table:table-row>')
        A(_fods_text_cell(label))
        for _, _, vals in series_data:
            val = float(vals[li])
            A(f'<table:table-cell office:value-type="float" '
              f'office:value="{val:.2f}"/>')
        A('</table:table-row>')
    A('</table:table-rows></table:table>')
    A('</chart:chart></office:chart></office:body>')
    A('</office:document></draw:object></draw:frame>')
    return "\n".join(lines)


def _write_fods(data: LedgerData, path: str, *,
                inc_overview: bool, inc_dashboards: bool,
                inc_comparisons: bool, inc_details: bool,
                inc_recurring: bool) -> None:
    out: list[str] = []
    W = out.append

    W('<?xml version="1.0" encoding="UTF-8"?>')
    W(f'<office:document {NS} office:version="1.3" '
      'office:mimetype="application/vnd.oasis.opendocument.spreadsheet">')

    # ── Styles
    W('<office:automatic-styles>')
    W('<number:currency-style style:name="N_USD" '
      'number:language="en" number:country="US">')
    W('  <number:currency-symbol>$</number:currency-symbol>')
    W('  <number:number number:decimal-places="2" '
      'number:min-decimal-places="2" number:min-integer-digits="1" '
      'number:grouping="true"/>')
    W('</number:currency-style>')
    W('<number:currency-style style:name="N_USD_NEG" '
      'number:language="en" number:country="US">')
    W('  <style:text-properties fo:color="#ff0000"/>')
    W('  <number:text>-</number:text>')
    W('  <number:currency-symbol>$</number:currency-symbol>')
    W('  <number:number number:decimal-places="2" '
      'number:min-decimal-places="2" number:min-integer-digits="1" '
      'number:grouping="true"/>')
    W('  <style:map style:condition="value()&gt;=0" '
      'style:apply-style-name="N_USD"/>')
    W('</number:currency-style>')

    W('<style:style style:name="ce_header" style:family="table-cell">')
    W('  <style:text-properties fo:font-weight="bold" '
      'fo:font-size="11pt"/>')
    W('  <style:table-cell-properties fo:background-color="#2b5797" '
      'fo:padding="2mm"/>')
    W('</style:style>')
    W('<style:style style:name="ce_header_text" '
      'style:family="table-cell" '
      'style:parent-style-name="ce_header">')
    W('  <style:text-properties fo:color="#ffffff" '
      'fo:font-weight="bold" fo:font-size="11pt"/>')
    W('</style:style>')
    W('<style:style style:name="ce_cur" style:family="table-cell" '
      'style:data-style-name="N_USD_NEG">')
    W('  <style:text-properties fo:font-size="10pt"/>')
    W('</style:style>')
    W('<style:style style:name="ce_total" style:family="table-cell" '
      'style:data-style-name="N_USD_NEG">')
    W('  <style:text-properties fo:font-weight="bold" '
      'fo:font-size="11pt"/>')
    W('  <style:table-cell-properties '
      'fo:border-top="0.5pt solid #000000"/>')
    W('</style:style>')
    W('<style:style style:name="ce_title" style:family="table-cell">')
    W('  <style:text-properties fo:font-weight="bold" '
      'fo:font-size="14pt"/>')
    W('</style:style>')
    W('<style:style style:name="ce_subtitle" '
      'style:family="table-cell">')
    W('  <style:text-properties fo:font-weight="bold" '
      'fo:font-size="11pt" fo:color="#555555"/>')
    W('</style:style>')
    for sn in ("ce_cat", "ce_date"):
        W(f'<style:style style:name="{sn}" '
          f'style:family="table-cell">')
        W('  <style:text-properties fo:font-size="10pt"/>')
        W(f'</style:style>')
    W('<style:style style:name="ce_desc" style:family="table-cell">')
    W('  <style:text-properties fo:font-size="9pt"/>')
    W('</style:style>')

    for width, name in [("45mm", "co_cat"), ("30mm", "co_amt"),
                        ("25mm", "co_date"), ("90mm", "co_desc"),
                        ("55mm", "co_acct"), ("35mm", "co_type"),
                        ("25mm", "co_since"), ("30mm", "co_annual")]:
        W(f'<style:style style:name="{name}" '
          f'style:family="table-column">')
        W(f'  <style:table-column-properties '
          f'style:column-width="{width}"/>')
        W(f'</style:style>')
    W('</office:automatic-styles>')

    W('<office:body><office:spreadsheet>')

    # ── Account Overview
    if inc_overview:
        _fods_overview_sheet(W, data)

    # ── Year dashboards + comparisons
    for year in sorted(data.years):
        if inc_dashboards:
            _fods_dashboard_sheet(W, data, year)
        if inc_comparisons:
            _fods_comparison_sheet(W, data, year)

    # ── Per-month details
    if inc_details:
        for m in data.all_months:
            _fods_detail_sheet(W, data, m)

    # ── Recurring expenses
    if inc_recurring:
        _fods_recurring_sheet(W, data)

    W('</office:spreadsheet></office:body></office:document>')

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    logger.info("Wrote %s", path)


def _fods_overview_sheet(W, data: LedgerData) -> None:
    nc = len(data.all_months) + 1
    W('<table:table table:name="Account Overview">')
    W('<table:table-column table:style-name="co_cat"/>')
    for _ in data.all_months:
        W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_fods_text_cell("Account Overview — All Months", "ce_title"))
    W(_fods_empty_cell(len(data.all_months)))
    W('</table:table-row>')
    W(f'<table:table-row>{_fods_empty_cell(nc)}</table:table-row>')
    W('<table:table-row>')
    W(_fods_text_cell("", "ce_header_text"))
    for m in data.all_months:
        W(_fods_text_cell(_month_label(m), "ce_header_text"))
    W('</table:table-row>')

    overview = [
        ("Bank Balance", OVERVIEW_COLORS["bank_balance"],
         [data.bank_balance.get(m, Decimal(0)) for m in data.all_months]),
        ("Income", OVERVIEW_COLORS["income"],
         [data.income_data.get(m, Decimal(0)) for m in data.all_months]),
        ("Expenses", OVERVIEW_COLORS["expenses"],
         [data.expense_totals[m] for m in data.all_months]),
    ]
    for name, _, vals in overview:
        W('<table:table-row>')
        W(_fods_text_cell(name, "ce_cat"))
        for v in vals:
            W(_fods_num_cell(v))
        W('</table:table-row>')

    for _ in range(2):
        W(f'<table:table-row>{_fods_empty_cell(nc)}</table:table-row>')

    W('<table:table-row><table:table-cell>')
    W(_fods_chart(
        "OverviewChart", "Account Status — Monthly Overview",
        [_month_label(m) for m in data.all_months],
        overview, width="320mm", height="140mm",
    ))
    W('</table:table-cell>')
    W(_fods_empty_cell(len(data.all_months)))
    W('</table:table-row>')
    W('</table:table>')


def _fods_dashboard_sheet(W, data: LedgerData, year: int) -> None:
    months = data.years[year]
    chart_cats = data.top_cats_for_year(year)
    nc = len(months) + 1

    W(f'<table:table table:name="{year} Dashboard">')
    W('<table:table-column table:style-name="co_cat"/>')
    for _ in months:
        W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_fods_text_cell(f"Expense Trends — {year}", "ce_title"))
    W(_fods_empty_cell(len(months)))
    W('</table:table-row>')
    W(f'<table:table-row>{_fods_empty_cell(nc)}</table:table-row>')
    W('<table:table-row>')
    W(_fods_text_cell("Category", "ce_header_text"))
    for m in months:
        W(_fods_text_cell(_month_label(m), "ce_header_text"))
    W('</table:table-row>')

    for cat in chart_cats:
        W('<table:table-row>')
        W(_fods_text_cell(cat, "ce_cat"))
        for m in months:
            W(_fods_num_cell(data.cat_data[cat][m]))
        W('</table:table-row>')

    yr_totals = [data.expense_totals[m] for m in months]
    W('<table:table-row>')
    W(_fods_text_cell("TOTAL", "ce_total"))
    for t in yr_totals:
        W(_fods_num_cell(t, "ce_total"))
    W('</table:table-row>')

    for _ in range(2):
        W(f'<table:table-row>{_fods_empty_cell(nc)}</table:table-row>')

    series = [
        (cat, data.cat_color[cat],
         [data.cat_data[cat][m] for m in months])
        for cat in chart_cats
    ]
    W('<table:table-row><table:table-cell>')
    W(_fods_chart(
        f"Dashboard{year}", f"Top Categories — {year}",
        [_month_label(m) for m in months], series,
    ))
    W('</table:table-cell>')
    W(_fods_empty_cell(len(months)))
    W('</table:table-row>')
    W('</table:table>')


def _fods_comparison_sheet(W, data: LedgerData, year: int) -> None:
    months = data.years[year]
    nc = len(months) + 1

    W(f'<table:table table:name="{year} Categories">')
    W('<table:table-column table:style-name="co_cat"/>')
    for _ in months:
        W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_fods_text_cell(f"Category Comparison — {year}", "ce_title"))
    W(_fods_empty_cell(len(months)))
    W('</table:table-row>')
    W(f'<table:table-row>{_fods_empty_cell(nc)}</table:table-row>')
    W('<table:table-row>')
    W(_fods_text_cell("Category", "ce_header_text"))
    for m in months:
        W(_fods_text_cell(_month_label(m), "ce_header_text"))
    W('</table:table-row>')

    for cat in data.categories:
        W('<table:table-row>')
        W(_fods_text_cell(cat, "ce_cat"))
        for m in months:
            W(_fods_num_cell(data.cat_data[cat][m]))
        W('</table:table-row>')

    W('<table:table-row>')
    W(_fods_text_cell("TOTAL", "ce_total"))
    for m in months:
        W(_fods_num_cell(data.expense_totals[m], "ce_total"))
    W('</table:table-row>')
    W('</table:table>')


def _fods_detail_sheet(W, data: LedgerData, m: str) -> None:
    mlabel = _month_label(m)
    txns = data.month_txns[m]

    W(f'<table:table table:name="{_esc(mlabel)}">')
    W('<table:table-column table:style-name="co_date"/>')
    W('<table:table-column table:style-name="co_desc"/>')
    W('<table:table-column table:style-name="co_acct"/>')
    W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_fods_text_cell(f"Expense Transactions — {mlabel}", "ce_title"))
    W(_fods_empty_cell(3))
    W('</table:table-row>')
    W(f'<table:table-row>{_fods_empty_cell(4)}</table:table-row>')
    W('<table:table-row>')
    for h in ("Date", "Description", "Account", "Amount"):
        W(_fods_text_cell(h, "ce_header_text"))
    W('</table:table-row>')

    month_total = Decimal("0")
    for t in txns:
        W('<table:table-row>')
        W(_fods_text_cell(t["date"], "ce_date"))
        desc = t["description"]
        if len(desc) > 80:
            desc = desc[:77] + "..."
        W(_fods_text_cell(desc, "ce_desc"))
        W(_fods_text_cell(
            t["account"].replace("expenses:", ""), "ce_cat"))
        W(_fods_num_cell(t["amount"]))
        W('</table:table-row>')
        month_total += t["amount"]

    W('<table:table-row>')
    W(_fods_text_cell("", "ce_total"))
    W(_fods_text_cell("", "ce_total"))
    W(_fods_text_cell("TOTAL", "ce_total"))
    W(_fods_num_cell(month_total, "ce_total"))
    W('</table:table-row>')
    W('<table:table-row>')
    W(_fods_empty_cell(2))
    W(_fods_text_cell(f"{len(txns)} transactions"))
    W(_fods_empty_cell())
    W('</table:table-row>')
    W('</table:table>')


def _fods_recurring_sheet(W, data: LedgerData) -> None:
    W('<table:table table:name="Recurring Expenses">')
    W('<table:table-column table:style-name="co_cat"/>')
    W('<table:table-column table:style-name="co_acct"/>')
    W('<table:table-column table:style-name="co_amt"/>')
    W('<table:table-column table:style-name="co_type"/>')
    W('<table:table-column table:style-name="co_since"/>')
    W('<table:table-column table:style-name="co_annual"/>')

    W('<table:table-row>')
    W(_fods_text_cell(
        "Expected Recurring Expenses (Forecast)", "ce_title"))
    W(_fods_empty_cell(5))
    W('</table:table-row>')
    W(f'<table:table-row>{_fods_empty_cell(6)}</table:table-row>')

    W('<table:table-row>')
    for h in ("Group", "Account", "Monthly Amount",
              "Type", "Since", "Annual Estimate"):
        W(_fods_text_cell(h, "ce_header_text"))
    W('</table:table-row>')

    current_group = ""
    grand_total = Decimal("0")
    group_total = Decimal("0")
    groups_seen: list[tuple[str, Decimal]] = []

    for entry in data.forecast_groups:
        if entry["account"].startswith("income:"):
            continue
        if entry["account"].startswith("transfers:"):
            continue

        if entry["group"] != current_group:
            if current_group and group_total:
                W('<table:table-row>')
                W(_fods_text_cell("", "ce_total"))
                W(_fods_text_cell(
                    f"{current_group} subtotal", "ce_total"))
                W(_fods_num_cell(group_total, "ce_total"))
                W(_fods_empty_cell(3))
                W('</table:table-row>')
                groups_seen.append((current_group, group_total))
            current_group = entry["group"]
            group_total = Decimal("0")

        acct_display = entry["account"].replace("expenses:", "")
        annual_display = ""
        if entry["annual"]:
            annual_display = f"~${entry['annual']}"

        W('<table:table-row>')
        W(_fods_text_cell(entry["group"], "ce_cat"))
        W(_fods_text_cell(acct_display, "ce_cat"))
        W(_fods_num_cell(entry["amount"]))
        W(_fods_text_cell(entry["type"], "ce_cat"))
        W(_fods_text_cell(entry["since"], "ce_date"))
        W(_fods_text_cell(annual_display, "ce_cat"))
        W('</table:table-row>')
        group_total += entry["amount"]
        grand_total += entry["amount"]

    if current_group and group_total:
        W('<table:table-row>')
        W(_fods_text_cell("", "ce_total"))
        W(_fods_text_cell(f"{current_group} subtotal", "ce_total"))
        W(_fods_num_cell(group_total, "ce_total"))
        W(_fods_empty_cell(3))
        W('</table:table-row>')
        groups_seen.append((current_group, group_total))

    W(f'<table:table-row>{_fods_empty_cell(6)}</table:table-row>')
    W('<table:table-row>')
    W(_fods_text_cell("", "ce_total"))
    W(_fods_text_cell("TOTAL MONTHLY EXPENSES", "ce_total"))
    W(_fods_num_cell(grand_total, "ce_total"))
    W(_fods_empty_cell(3))
    W('</table:table-row>')

    W(f'<table:table-row>{_fods_empty_cell(6)}</table:table-row>')
    W(f'<table:table-row>{_fods_empty_cell(6)}</table:table-row>')
    W('<table:table-row>')
    W(_fods_text_cell("Summary by Group", "ce_subtitle"))
    W(_fods_empty_cell(5))
    W('</table:table-row>')
    W('<table:table-row>')
    W(_fods_text_cell("Group", "ce_header_text"))
    W(_fods_text_cell("Monthly Amount", "ce_header_text"))
    W(_fods_text_cell("% of Total", "ce_header_text"))
    W(_fods_empty_cell(3))
    W('</table:table-row>')
    for gname, gtotal in groups_seen:
        pct = (gtotal / grand_total * 100) if grand_total else Decimal(0)
        W('<table:table-row>')
        W(_fods_text_cell(gname, "ce_cat"))
        W(_fods_num_cell(gtotal))
        W(_fods_text_cell(f"{pct:.1f}%", "ce_cat"))
        W(_fods_empty_cell(3))
        W('</table:table-row>')

    W('</table:table>')


# ── Excel generation ─────────────────────────────────────────────────
def _write_xlsx(data: LedgerData, path: str, *,
                inc_overview: bool, inc_dashboards: bool,
                inc_comparisons: bool, inc_details: bool,
                inc_recurring: bool) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.chart import LineChart, Reference
        from openpyxl.styles import (
            Font, PatternFill, Alignment, Border, Side,
        )
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("Error: openpyxl not installed — skipping Excel output. "
              "Install with: pip install openpyxl", file=sys.stderr)
        return

    wb = Workbook()
    first_sheet = True

    HEADER_FILL = PatternFill("solid", fgColor="2b5797")
    HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
    TITLE_FONT = Font(bold=True, size=14)
    SUBTITLE_FONT = Font(bold=True, size=11, color="555555")
    CAT_FONT = Font(size=10)
    CUR_FMT = '$#,##0.00;[Red]-$#,##0.00'
    TOTAL_FONT = Font(bold=True, size=11)
    TOTAL_BORDER = Border(top=Side(style="thin"))
    DESC_FONT = Font(size=9)

    def _get_ws(name: str):
        nonlocal first_sheet
        if first_sheet:
            ws = wb.active
            ws.title = name
            first_sheet = False
        else:
            ws = wb.create_sheet(name)
        return ws

    def _xl_header_row(ws, row, values):
        for ci, v in enumerate(values, 1):
            c = ws.cell(row=row, column=ci, value=v)
            c.font = HEADER_FONT
            c.fill = HEADER_FILL
            c.alignment = Alignment(horizontal="center")

    def _xl_cur(ws, row, col, val):
        c = ws.cell(row=row, column=col, value=float(val))
        c.number_format = CUR_FMT
        return c

    def _xl_total_row(ws, row, col_start, values,
                      label_col=None, label="TOTAL"):
        if label_col is not None:
            c = ws.cell(row=row, column=label_col, value=label)
            c.font = TOTAL_FONT
            c.border = TOTAL_BORDER
        for ci, v in enumerate(values, col_start):
            c = ws.cell(row=row, column=ci, value=float(v))
            c.number_format = CUR_FMT
            c.font = TOTAL_FONT
            c.border = TOTAL_BORDER

    def _xl_add_chart(ws, title, anchor, labels_ref, series_list,
                      width=28, height=15):
        chart = LineChart()
        chart.title = title
        chart.width = width
        chart.height = height
        chart.style = 10
        chart.y_axis.numFmt = '$#,##0'
        chart.y_axis.majorGridlines = None
        chart.set_categories(labels_ref)
        for name, color, data_ref in series_list:
            chart.add_data(data_ref, titles_from_data=True)
        for si, (name, color, _) in enumerate(series_list):
            ser = chart.series[si]
            ser.graphicalProperties.line.solidFill = (
                color.lstrip("#"))
            ser.graphicalProperties.line.width = 22000
        chart.legend.position = 'b'
        ws.add_chart(chart, anchor)

    # ── Account Overview
    if inc_overview:
        ws = _get_ws("Account Overview")
        ws.cell(row=1, column=1,
                value="Account Overview — All Months").font = TITLE_FONT
        _xl_header_row(
            ws, 3,
            [""] + [_month_label(m) for m in data.all_months])

        ov_names = ["Bank Balance", "Income", "Expenses"]
        ov_vals = [
            [data.bank_balance.get(m, Decimal(0))
             for m in data.all_months],
            [data.income_data.get(m, Decimal(0))
             for m in data.all_months],
            [data.expense_totals[m] for m in data.all_months],
        ]
        ov_clrs = [OVERVIEW_COLORS["bank_balance"],
                    OVERVIEW_COLORS["income"],
                    OVERVIEW_COLORS["expenses"]]

        for ri, (name, vals) in enumerate(zip(ov_names, ov_vals)):
            ws.cell(row=4 + ri, column=1, value=name).font = CAT_FONT
            for ci, v in enumerate(vals, 2):
                _xl_cur(ws, 4 + ri, ci, v)

        ws.column_dimensions['A'].width = 18
        nm = len(data.all_months)
        for ci in range(2, nm + 2):
            ws.column_dimensions[get_column_letter(ci)].width = 14

        lr = Reference(ws, min_col=2, max_col=nm + 1, min_row=3)
        sl = []
        for ri, (name, color) in enumerate(zip(ov_names, ov_clrs)):
            ref = Reference(ws, min_col=1, max_col=nm + 1,
                            min_row=4 + ri)
            sl.append((name, color, ref))
        _xl_add_chart(ws, "Account Status — Monthly Overview",
                      "A8", lr, sl, width=36, height=18)

    # ── Year dashboards + comparisons
    for year in sorted(data.years):
        months = data.years[year]
        nm = len(months)

        if inc_dashboards:
            chart_cats = data.top_cats_for_year(year)
            ws = _get_ws(f"{year} Dashboard")
            ws.cell(row=1, column=1,
                    value=f"Expense Trends — {year}").font = TITLE_FONT
            _xl_header_row(
                ws, 3,
                ["Category"] + [_month_label(m) for m in months])

            for ri, cat in enumerate(chart_cats):
                ws.cell(row=4 + ri, column=1,
                        value=cat).font = CAT_FONT
                for ci, m in enumerate(months, 2):
                    _xl_cur(ws, 4 + ri, ci, data.cat_data[cat][m])

            yr_tots = [data.expense_totals[m] for m in months]
            tr = 4 + len(chart_cats)
            _xl_total_row(ws, tr, 2, yr_tots, label_col=1)

            ws.column_dimensions['A'].width = 22
            for ci in range(2, nm + 2):
                ws.column_dimensions[
                    get_column_letter(ci)].width = 14

            lr = Reference(ws, min_col=2, max_col=nm + 1, min_row=3)
            sl = []
            for ri, cat in enumerate(chart_cats):
                ref = Reference(ws, min_col=1, max_col=nm + 1,
                                min_row=4 + ri)
                sl.append((cat, data.cat_color[cat], ref))
            _xl_add_chart(ws, f"Top Categories — {year}",
                          f"A{tr + 3}", lr, sl)

        if inc_comparisons:
            ws = _get_ws(f"{year} Categories")
            ws.cell(row=1, column=1,
                    value=f"Category Comparison — {year}"
                    ).font = TITLE_FONT
            _xl_header_row(
                ws, 3,
                ["Category"] + [_month_label(m) for m in months])

            for ri, cat in enumerate(data.categories):
                ws.cell(row=4 + ri, column=1,
                        value=cat).font = CAT_FONT
                for ci, m in enumerate(months, 2):
                    _xl_cur(ws, 4 + ri, ci, data.cat_data[cat][m])

            tr = 4 + len(data.categories)
            yr_tots = [data.expense_totals[m] for m in months]
            _xl_total_row(ws, tr, 2, yr_tots, label_col=1)

            ws.column_dimensions['A'].width = 22
            for ci in range(2, nm + 2):
                ws.column_dimensions[
                    get_column_letter(ci)].width = 14

    # ── Per-month details
    if inc_details:
        for m in data.all_months:
            mlabel = _month_label(m)
            txns = data.month_txns[m]
            ws = _get_ws(mlabel)
            ws.cell(row=1, column=1,
                    value=f"Expense Transactions — {mlabel}"
                    ).font = TITLE_FONT
            _xl_header_row(
                ws, 3, ["Date", "Description", "Account", "Amount"])

            mt = Decimal("0")
            for ri, t in enumerate(txns):
                r = 4 + ri
                ws.cell(row=r, column=1,
                        value=t["date"]).font = CAT_FONT
                desc = t["description"]
                if len(desc) > 80:
                    desc = desc[:77] + "..."
                ws.cell(row=r, column=2, value=desc).font = DESC_FONT
                ws.cell(
                    row=r, column=3,
                    value=t["account"].replace("expenses:", ""),
                ).font = CAT_FONT
                _xl_cur(ws, r, 4, t["amount"])
                mt += t["amount"]

            tr = 4 + len(txns)
            _xl_total_row(ws, tr, 4, [mt], label_col=3)
            ws.cell(row=tr + 1, column=3,
                    value=f"{len(txns)} transactions").font = CAT_FONT

            ws.column_dimensions['A'].width = 12
            ws.column_dimensions['B'].width = 50
            ws.column_dimensions['C'].width = 28
            ws.column_dimensions['D'].width = 14

    # ── Recurring expenses
    if inc_recurring:
        ws = _get_ws("Recurring Expenses")
        ws.cell(row=1, column=1,
                value="Expected Recurring Expenses (Forecast)"
                ).font = TITLE_FONT
        _xl_header_row(
            ws, 3,
            ["Group", "Account", "Monthly Amount",
             "Type", "Since", "Annual Estimate"])

        row = 4
        current_group = ""
        grand_total = Decimal("0")
        group_total = Decimal("0")
        groups_seen: list[tuple[str, Decimal]] = []

        for entry in data.forecast_groups:
            if entry["account"].startswith(("income:", "transfers:")):
                continue

            if entry["group"] != current_group:
                if current_group and group_total:
                    ws.cell(row=row, column=2,
                            value=f"{current_group} subtotal"
                            ).font = TOTAL_FONT
                    ws.cell(row=row, column=2).border = TOTAL_BORDER
                    c = ws.cell(row=row, column=3,
                                value=float(group_total))
                    c.number_format = CUR_FMT
                    c.font = TOTAL_FONT
                    c.border = TOTAL_BORDER
                    groups_seen.append((current_group, group_total))
                    row += 1
                current_group = entry["group"]
                group_total = Decimal("0")

            acct = entry["account"].replace("expenses:", "")
            ws.cell(row=row, column=1,
                    value=entry["group"]).font = CAT_FONT
            ws.cell(row=row, column=2, value=acct).font = CAT_FONT
            _xl_cur(ws, row, 3, entry["amount"])
            ws.cell(row=row, column=4,
                    value=entry["type"]).font = CAT_FONT
            ws.cell(row=row, column=5,
                    value=entry["since"]).font = CAT_FONT
            if entry["annual"]:
                ws.cell(row=row, column=6,
                        value=f"~${entry['annual']}").font = CAT_FONT
            group_total += entry["amount"]
            grand_total += entry["amount"]
            row += 1

        if current_group and group_total:
            ws.cell(row=row, column=2,
                    value=f"{current_group} subtotal"
                    ).font = TOTAL_FONT
            ws.cell(row=row, column=2).border = TOTAL_BORDER
            c = ws.cell(row=row, column=3, value=float(group_total))
            c.number_format = CUR_FMT
            c.font = TOTAL_FONT
            c.border = TOTAL_BORDER
            groups_seen.append((current_group, group_total))
            row += 1

        row += 1
        _xl_total_row(ws, row, 3, [grand_total], label_col=2,
                      label="TOTAL MONTHLY EXPENSES")
        row += 2

        ws.cell(row=row, column=1,
                value="Summary by Group").font = SUBTITLE_FONT
        row += 1
        _xl_header_row(ws, row,
                       ["Group", "Monthly Amount", "% of Total",
                        "", "", ""])
        row += 1
        for gname, gtotal in groups_seen:
            pct = ((gtotal / grand_total * 100)
                   if grand_total else Decimal(0))
            ws.cell(row=row, column=1, value=gname).font = CAT_FONT
            _xl_cur(ws, row, 2, gtotal)
            ws.cell(row=row, column=3,
                    value=f"{pct:.1f}%").font = CAT_FONT
            row += 1

        ws.column_dimensions['A'].width = 20
        ws.column_dimensions['B'].width = 38
        ws.column_dimensions['C'].width = 16
        ws.column_dimensions['D'].width = 20
        ws.column_dimensions['E'].width = 14
        ws.column_dimensions['F'].width = 16

    # Remove default empty sheet if we never used it
    if first_sheet:
        wb.remove(wb.active)

    wb.save(path)
    logger.info("Wrote %s", path)


# ── Main ─────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        format="[%(levelname)s] %(message)s",
        level=logging.DEBUG if args.verbose else logging.INFO,
        stream=sys.stderr,
    )

    journal = args.file or _detect_journal()
    base = args.output or "reports/full-category-comparison"

    inc_overview = not args.no_overview
    inc_dashboards = not args.no_dashboards
    inc_comparisons = not args.no_comparisons
    inc_details = not args.no_details
    inc_recurring = not args.no_recurring

    if not any([inc_overview, inc_dashboards, inc_comparisons,
                inc_details, inc_recurring]):
        print("Error: All sheets disabled — nothing to generate.",
              file=sys.stderr)
        return 1

    # ── Gather data
    data = LedgerData(journal)
    data.discover_months()
    data.fetch_categories()

    if inc_overview:
        data.fetch_bank_balances()
        data.fetch_income()

    if inc_details:
        data.fetch_transactions()

    if inc_recurring:
        data.fetch_forecast()

    if args.dry_run:
        print("Dry run — would generate:")
        sheets = []
        if inc_overview:
            sheets.append("Account Overview")
        for y in sorted(data.years):
            if inc_dashboards:
                sheets.append(f"{y} Dashboard")
            if inc_comparisons:
                sheets.append(f"{y} Categories")
        if inc_details:
            for m in data.all_months:
                sheets.append(_month_label(m))
        if inc_recurring:
            sheets.append("Recurring Expenses")
        for s in sheets:
            print(f"  - {s}")
        print(f"Categories: {len(data.categories)}")
        print(f"Months: {len(data.all_months)}")
        if inc_details:
            total_txns = sum(
                len(data.month_txns[m]) for m in data.all_months)
            print(f"Transactions: {total_txns}")
        if inc_recurring:
            exp_count = sum(
                1 for e in data.forecast_groups
                if not e["account"].startswith(("income:", "transfers:"))
            )
            print(f"Forecast entries: {exp_count}")
        if args.format in ("both", "fods"):
            print(f"Would write: {base}.fods")
        if args.format in ("both", "xlsx"):
            print(f"Would write: {base}.xlsx")
        return 0

    # ── Generate outputs
    sheet_flags = dict(
        inc_overview=inc_overview, inc_dashboards=inc_dashboards,
        inc_comparisons=inc_comparisons, inc_details=inc_details,
        inc_recurring=inc_recurring,
    )

    if args.format in ("both", "fods"):
        _write_fods(data, f"{base}.fods", **sheet_flags)

    if args.format in ("both", "xlsx"):
        _write_xlsx(data, f"{base}.xlsx", **sheet_flags)

    # ── Summary
    print(f"\nGenerated {len(data.all_months)} months of data "
          f"({len(data.categories)} categories)")
    if inc_details:
        total_txns = sum(
            len(data.month_txns[m]) for m in data.all_months)
        print(f"  Transactions: {total_txns}")
    if inc_recurring:
        exp_count = sum(
            1 for e in data.forecast_groups
            if not e["account"].startswith(("income:", "transfers:"))
        )
        print(f"  Forecast entries: {exp_count}")
    if args.format in ("both", "fods"):
        print(f"  {base}.fods")
    if args.format in ("both", "xlsx"):
        print(f"  {base}.xlsx")
    return 0


if __name__ == "__main__":
    sys.exit(main())
