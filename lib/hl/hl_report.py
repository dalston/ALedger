"""hl_report — Generate budget and comparison spreadsheets from hledger data.

Subcommands:
  budget   Budget worksheet with statistical analysis of spending categories.
           Outputs FODS and/or Excel with recurrence, amortization, and
           frequency analysis per account.

  monthly  Category comparison spreadsheets with configurable worksheets:
           Account Overview, Year Dashboards, Year Comparisons, Monthly
           Details, and Recurring Expenses (forecast).

Examples:
  hl report budget                          # budget worksheet, both formats
  hl report budget --format xlsx            # Excel only
  hl report budget -o reports/my-budget -v  # custom output, verbose
  hl report budget --dry-run                # preview without writing

  hl report monthly                              # all sheets, both formats
  hl report monthly --format fods --no-details   # FODS only, skip details
  hl report monthly --no-dashboards --no-comparisons  # overview + recurring
  hl report monthly -o reports/q1-review -v      # custom basename, verbose

Usage as library:
    from hl.hl_report import main
"""
from __future__ import annotations

import argparse
import calendar
import collections
import csv
import io
import logging
import re
import statistics
import subprocess
import sys
import xml.sax.saxutils as xu
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

__all__ = ["main"]

logger = logging.getLogger(__name__)

__version__ = "1.0.0"


# ── Shared helpers ────────────────────────────────────────────────────


def _run_hledger(journal: str, *args: str) -> str:
    cmd = ["hledger", "-f", journal] + list(args)
    logger.debug("Running: %s", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return result.stdout


def _detect_journal() -> str | None:
    for candidate in ["main.journal", "all.journal", "default.journal"]:
        if Path(candidate).exists():
            return candidate
    result = subprocess.run(
        ["hledger", "files"], capture_output=True, text=True,
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip().splitlines()[0]
    return None


def _parse_amount(s: str) -> Decimal:
    s = s.strip().replace(",", "")
    if s in ("0", "", "$0", "$0.00"):
        return Decimal("0")
    return Decimal(s.replace("$", ""))


def _esc(s: str) -> str:
    return xu.escape(str(s))


# ══════════════════════════════════════════════════════════════════════
# BUDGET REPORT
# ══════════════════════════════════════════════════════════════════════

# ── Category classification ───────────────────────────────────────────

CATEGORY_MAP: dict[str, tuple[str, float, str | None]] = {
    # ── Fixed Monthly Costs ──
    "expenses:housing:mortgage":                    ("fixed",    0.0, "Mortgage"),
    "expenses:utilities:electric":                  ("fixed",    0.0, "Electric"),
    "expenses:utilities:water":                     ("fixed",    0.0, "Water"),
    "expenses:utilities:phone":                     ("fixed",    0.0, "Mobile Phone"),
    "expenses:utilities:internet":                  ("fixed",    0.0, "Internet"),
    "expenses:insurance:auto":                      ("fixed",    0.1, "Auto Insurance"),
    "expenses:subscriptions:streaming:youtube":     ("fixed",    0.0, "YouTube Premium"),
    "expenses:subscriptions:software:covenant-eyes":("fixed",    0.0, "Covenant Eyes"),
    "expenses:subscriptions:streaming:amazon-prime":("fixed",    0.1, "Amazon Prime"),
    "expenses:subscriptions:streaming:kindle":      ("fixed",    0.3, "Kindle Unlimited"),
    "expenses:subscriptions:software:google-one":   ("fixed",    0.7, "Google One"),
    "expenses:subscriptions:streaming:angel":       ("fixed",    0.7, "Angel Studios"),
    "expenses:giving:church":                       ("fixed",    0.0, "Tithe – Woodcreek"),
    "expenses:giving:campus_crusade":               ("fixed",    0.0, "Giving – CRU"),
    "expenses:giving:sutts":                        ("fixed",    0.0, "Giving – Sutts"),
    "expenses:giving:ijm":                          ("fixed",    0.0, "Giving – IJM"),
    "expenses:giving:compassion":                   ("fixed",    0.0, "Giving – Compassion"),
    "expenses:giving:air1":                         ("fixed",    0.1, "Giving – Air1"),
    "expenses:giving:charity":                      ("fixed",    0.2, "Giving – Charity"),
    "expenses:allowance:ashley":                    ("fixed",    0.0, "Allowance – Ashley"),
    "expenses:allowance:david":                     ("fixed",    0.0, "Allowance – Dave"),
    "expenses:health:counseling":                   ("fixed",    0.3, "Therapy / Counseling"),

    # ── Variable Monthly Costs ──
    "expenses:food:grocery":                        ("variable", 0.0, "Grocery"),
    "expenses:food:dining":                         ("variable", 0.0, "Dining"),
    "expenses:food:coffee":                         ("variable", 0.1, "Coffee"),
    "expenses:transportation:fuel":                 ("variable", 0.0, "Gas / Fuel"),
    "expenses:transportation:tolls":                ("variable", 0.2, "Tolls"),
    "expenses:transportation:maintenance":          ("variable", 0.5, "Auto Maintenance"),
    "expenses:shopping:online":                     ("variable", 0.0, "Online Shopping"),
    "expenses:shopping:clothing":                   ("variable", 0.3, "Clothing"),
    "expenses:shopping:general":                    ("variable", 0.3, "General Shopping"),
    "expenses:shopping:books":                      ("variable", 0.3, "Books"),
    "expenses:shopping:hobby":                      ("variable", 0.5, "Hobby / Crafts"),
    "expenses:entertainment:outings":               ("variable", 0.3, "Outings"),
    "expenses:personal:care":                       ("variable", 0.2, "Personal Care"),
    "expenses:cash":                                ("variable", 0.2, "Cash"),
    "expenses:pets:supplies":                       ("variable", 0.1, "Pet Supplies"),
    "expenses:pets:boarding":                       ("variable", 0.4, "Pet Boarding"),
    "expenses:health:pharmacy":                     ("variable", 0.2, "Pharmacy"),
    "expenses:health:dental":                       ("variable", 0.5, "Dental"),
    "expenses:health:medical":                      ("variable", 0.5, "Medical"),
    "expenses:housing:maintenance":                 ("variable", 0.4, "Home Maintenance"),
    "expenses:fees:bank":                           ("variable", 0.1, "Bank Fees"),

    # ── Sinking Funds (amortize annual into monthly) ──
    "expenses:travel:lodging":                      ("sinking",  0.9, "Travel – Lodging"),
    "expenses:travel:flights":                      ("sinking",  1.0, "Travel – Flights"),
    "expenses:travel:transport":                    ("sinking",  1.0, "Travel – Transport"),
    "expenses:housing:furnishing":                  ("sinking",  0.9, "Home Furnishing"),
    "expenses:household:furnishing":                ("sinking",  0.9, "Household Furnishing"),
    "expenses:shopping:electronics":                ("sinking",  0.8, "Electronics"),
    "expenses:children:birthday":                   ("sinking",  0.9, "Kids – Birthdays"),
    "expenses:children:clothing":                   ("sinking",  0.7, "Kids – Clothing"),
    "expenses:children:education":                  ("sinking",  0.8, "Kids – Education"),
    "expenses:children:activities:ninja_nation":     ("sinking",  0.7, "Kids – Ninja Nation"),
    "expenses:children:activities:soccer":          ("sinking",  0.8, "Kids – Soccer"),
    "expenses:children:activities:traillife":       ("sinking",  0.8, "Kids – Trail Life"),
    "expenses:children:activities:ahg":             ("sinking",  0.8, "Kids – AHG"),
    "expenses:education:curriculum:rainbow_resources": ("sinking", 0.8, "Curriculum – Rainbow"),
    "expenses:education:courses:mathnasium":        ("sinking",  0.7, "Mathnasium"),
    "expenses:education:courses:my_music_workshop": ("sinking",  0.7, "Music Workshop"),
    "expenses:education:courses:udemy":             ("sinking",  1.0, "Udemy Course"),
    "expenses:education:courses":                   ("sinking",  0.8, "Courses (Other)"),
    "expenses:pets:veterinary":                     ("sinking",  0.8, "Veterinary"),
    "expenses:gifts":                               ("sinking",  0.7, "Gifts"),
    "expenses:entertainment:holiday":               ("sinking",  0.8, "Holiday"),
    "expenses:entertainment:movies":                ("sinking",  0.9, "Movies"),
    "expenses:entertainment:outings:camping_and_parks": ("sinking", 0.8, "Camping & Parks"),
    "expenses:entertainment:outings:heard_museum":  ("sinking",  1.0, "Heard Museum"),
    "expenses:entertainment:outings:mayborn_museum":("sinking",  1.0, "Mayborn Museum"),
    "expenses:entertainment:outings:quigglys_clayhouse": ("sinking", 0.9, "Quiggly's Clayhouse"),
    "expenses:health:vision":                       ("sinking",  0.9, "Vision"),
    "expenses:housing:hoa":                         ("sinking",  0.7, "HOA"),
    "expenses:taxes:preparation":                   ("sinking",  1.0, "Tax Preparation"),
    "expenses:taxes:fees":                          ("sinking",  0.8, "Tax Fees"),
    "expenses:transportation:registration":         ("sinking",  1.0, "Vehicle Registration"),
    "expenses:personal:grooming":                   ("sinking",  0.7, "Grooming"),
    "expenses:legal":                               ("sinking",  0.9, "Legal"),
    "expenses:household:postage":                   ("sinking",  0.7, "Postage"),

    # ── Income ──
    "income:salary":                                ("income",   0.0, "Salary – AMS Dataserfs"),
    "income:interest":                              ("income",   0.0, "Interest"),
    "income:deposits":                              ("income",   0.7, "Deposits / Misc"),
    "income:insurance-reimbursement":               ("income",   1.0, "Insurance Reimbursement"),
    "income:reimbursement":                         ("income",   1.0, "Reimbursement"),
    "income:tax-refund":                            ("income",   1.0, "Tax Refund"),

    # ── Transfers (informational) ──
    "transfers:internal":                           ("transfer", 0.0, "Internal Transfer"),
    "transfers:zelle":                              ("transfer", 0.3, "Zelle"),
    "transfers:venmo":                              ("transfer", 0.8, "Venmo"),
    "transfers:p2p":                                ("transfer", 0.8, "P2P"),

    # ── Skip ──
    "expenses:uncategorized":                       ("skip",     0.5, None),
    "expenses:activities:icr":                      ("skip",     0.5, None),
}


# ── Budget data model ─────────────────────────────────────────────────


class CategoryStats:
    """Statistical analysis of a single account category."""

    __slots__ = (
        "account", "display_name", "group", "amortize_prob",
        "count", "months_active", "total_months",
        "total", "avg", "median", "stdev", "cv",
        "monthly_avg", "annual_est", "recurrence",
        "first_date", "first_dow", "first_dom", "last_date",
        "lump_sum", "amortized_monthly",
    )

    def __init__(self, account: str, entries: list[tuple[str, float]],
                 total_months: int):
        self.account = account
        self.total_months = total_months

        lookup = CATEGORY_MAP.get(account)
        if lookup:
            self.group, self.amortize_prob, name = lookup
            self.display_name = name or _budget_pretty_name(account)
        else:
            self.group = _budget_infer_group(account)
            self.amortize_prob = 0.5
            self.display_name = _budget_pretty_name(account)

        amounts = [abs(e[1]) for e in entries]
        dates = sorted(e[0] for e in entries)

        self.count = len(entries)
        self.first_date = dates[0]
        self.last_date = dates[-1]
        dt = datetime.strptime(self.first_date, "%Y-%m-%d")
        self.first_dow = dt.strftime("%A")
        self.first_dom = dt.day

        months = set(d[:7] for d in dates)
        self.months_active = len(months)
        self.total = Decimal(str(round(sum(amounts), 2)))
        self.avg = Decimal(str(round(statistics.mean(amounts), 2)))
        self.median = Decimal(str(round(statistics.median(amounts), 2)))
        self.stdev = Decimal(str(round(
            statistics.stdev(amounts) if len(amounts) > 1 else 0, 2)))
        self.cv = float(self.stdev / self.avg) if self.avg else 0.0
        self.monthly_avg = Decimal(str(round(
            float(self.total) / self.months_active, 2)))
        self.annual_est = Decimal(str(round(
            float(self.monthly_avg) * 12, 2)))
        self.recurrence = self.months_active / total_months

        self.lump_sum = self.total
        self.amortized_monthly = Decimal(str(round(
            float(self.annual_est) / 12, 2)))


def _budget_pretty_name(account: str) -> str:
    parts = account.split(":")
    leaf = parts[-1] if len(parts) > 1 else parts[0]
    return leaf.replace("_", " ").replace("-", " ").title()


def _budget_infer_group(account: str) -> str:
    if account.startswith("income:"):
        return "income"
    if account.startswith("transfers:"):
        return "transfer"
    if account.startswith("expenses:uncategorized"):
        return "skip"
    return "variable"


# ── Budget hledger queries ────────────────────────────────────────────


def _budget_fetch_all_stats(journal: str) -> tuple[list[CategoryStats], int]:
    raw = _run_hledger(journal, "register", "-O", "csv",
                       "expenses", "income", "transfers")
    reader = csv.DictReader(io.StringIO(raw))

    by_account: dict[str, list[tuple[str, float]]] = collections.defaultdict(list)
    all_months: set[str] = set()

    for row in reader:
        acct = row["account"]
        amt_str = row["amount"].replace(",", "").replace("$", "")
        amt = float(amt_str)
        date = row["date"]
        by_account[acct].append((date, amt))
        all_months.add(date[:7])

    total_months = len(all_months)
    logger.info("Found %d accounts across %d months", len(by_account), total_months)

    stats = []
    for acct in sorted(by_account):
        cs = CategoryStats(acct, by_account[acct], total_months)
        if cs.group != "skip":
            stats.append(cs)
    return stats, total_months


def _budget_fetch_bank_balance(journal: str) -> Decimal:
    raw = _run_hledger(journal, "balance", "assets:bank", "-O", "csv",
                       "--flat", "--no-total")
    reader = csv.DictReader(io.StringIO(raw))
    total = Decimal("0")
    for row in reader:
        bal_str = row.get("balance", "0").replace(",", "").replace("$", "")
        total += Decimal(bal_str)
    return total


# ── Budget grouping & sorting ─────────────────────────────────────────

_GROUP_ORDER = {"fixed": 0, "variable": 1, "sinking": 2, "income": 3, "transfer": 4}
_GROUP_LABELS = {
    "fixed": "FIXED MONTHLY COSTS",
    "variable": "VARIABLE MONTHLY COSTS",
    "sinking": "SINKING FUNDS (Amortized Annual)",
    "income": "INCOME SOURCES",
    "transfer": "TRANSFERS",
}


def _budget_group_stats(stats: list[CategoryStats]) -> dict[str, list[CategoryStats]]:
    grouped: dict[str, list[CategoryStats]] = {}
    for cs in stats:
        grouped.setdefault(cs.group, []).append(cs)
    for items in grouped.values():
        items.sort(key=lambda c: (-float(c.monthly_avg), c.account))
    return grouped


# ── Budget FODS output ────────────────────────────────────────────────

_BUDGET_FODS_HEADER = '''<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
  xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
  xmlns:number="urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0"
  xmlns:calcext="urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0"
  office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.spreadsheet">
'''


def _budget_fods_styles() -> str:
    return '''<office:automatic-styles>
  <number:currency-style style:name="N_USD" number:language="en" number:country="US">
    <number:currency-symbol>$</number:currency-symbol>
    <number:number number:decimal-places="2" number:min-decimal-places="2"
      number:min-integer-digits="1" number:grouping="true"/>
  </number:currency-style>
  <number:currency-style style:name="N_USD_NEG" number:language="en" number:country="US">
    <number:text>-</number:text>
    <number:currency-symbol>$</number:currency-symbol>
    <number:number number:decimal-places="2" number:min-decimal-places="2"
      number:min-integer-digits="1" number:grouping="true"/>
  </number:currency-style>
  <number:percentage-style style:name="N_PCT">
    <number:number number:decimal-places="1" number:min-decimal-places="1"
      number:min-integer-digits="1"/>
    <number:text>%</number:text>
  </number:percentage-style>

  <style:style style:name="ce_header" style:family="table-cell">
    <style:text-properties fo:font-weight="bold" fo:font-size="11pt"/>
    <style:table-cell-properties fo:background-color="#2F5496"
      fo:border-bottom="0.5pt solid #000000"/>
    <style:text-properties fo:color="#FFFFFF"/>
  </style:style>
  <style:style style:name="ce_group" style:family="table-cell">
    <style:text-properties fo:font-weight="bold" fo:font-size="10pt"/>
    <style:table-cell-properties fo:background-color="#D9E2F3"/>
  </style:style>
  <style:style style:name="ce_subtotal" style:family="table-cell">
    <style:text-properties fo:font-weight="bold"/>
    <style:table-cell-properties fo:background-color="#E2EFDA"
      fo:border-top="0.5pt solid #000000"/>
  </style:style>
  <style:style style:name="ce_total" style:family="table-cell">
    <style:text-properties fo:font-weight="bold" fo:font-size="11pt"/>
    <style:table-cell-properties fo:background-color="#C6EFCE"
      fo:border-top="1pt solid #000000" fo:border-bottom="2pt solid #000000"/>
  </style:style>
  <style:style style:name="ce_income" style:family="table-cell">
    <style:table-cell-properties fo:background-color="#E2EFDA"/>
  </style:style>
  <style:style style:name="ce_sinking" style:family="table-cell">
    <style:table-cell-properties fo:background-color="#FFF2CC"/>
  </style:style>
  <style:style style:name="ce_currency" style:family="table-cell"
    style:data-style-name="N_USD"/>
  <style:style style:name="ce_pct" style:family="table-cell"
    style:data-style-name="N_PCT"/>

  <style:style style:name="co_name" style:family="table-column">
    <style:table-column-properties style:column-width="2.8in"/>
  </style:style>
  <style:style style:name="co_amount" style:family="table-column">
    <style:table-column-properties style:column-width="1.2in"/>
  </style:style>
  <style:style style:name="co_narrow" style:family="table-column">
    <style:table-column-properties style:column-width="1.0in"/>
  </style:style>
  <style:style style:name="co_date" style:family="table-column">
    <style:table-column-properties style:column-width="1.1in"/>
  </style:style>
  <style:style style:name="co_day" style:family="table-column">
    <style:table-column-properties style:column-width="0.9in"/>
  </style:style>
  <style:style style:name="co_pct" style:family="table-column">
    <style:table-column-properties style:column-width="0.8in"/>
  </style:style>
  <style:style style:name="co_notes" style:family="table-column">
    <style:table-column-properties style:column-width="2.5in"/>
  </style:style>
</office:automatic-styles>
'''


def _budget_fods_cell(value, style: str = "", vtype: str = "string") -> str:
    s = f' table:style-name="{style}"' if style else ""
    if vtype == "currency":
        fval = float(value) if not isinstance(value, float) else value
        return (f'<table:table-cell{s} office:value-type="currency"'
                f' office:currency="USD" office:value="{fval}"'
                f' calcext:value-type="currency">'
                f'<text:p>${fval:,.2f}</text:p></table:table-cell>')
    elif vtype == "float":
        fval = float(value) if not isinstance(value, float) else value
        return (f'<table:table-cell{s} office:value-type="float"'
                f' office:value="{fval}" calcext:value-type="float">'
                f'<text:p>{fval}</text:p></table:table-cell>')
    elif vtype == "percentage":
        fval = float(value) if not isinstance(value, float) else value
        return (f'<table:table-cell{s} office:value-type="percentage"'
                f' office:value="{fval}" calcext:value-type="percentage">'
                f'<text:p>{fval*100:.1f}%</text:p></table:table-cell>')
    else:
        sval = xu.escape(str(value))
        return (f'<table:table-cell{s} office:value-type="string"'
                f' calcext:value-type="string">'
                f'<text:p>{sval}</text:p></table:table-cell>')


def _budget_fods_empty(count: int = 1) -> str:
    if count <= 1:
        return '<table:table-cell/>'
    return f'<table:table-cell table:number-columns-repeated="{count}"/>'


def _budget_frequency_label(recurrence: float) -> str:
    if recurrence >= 0.80:
        return "Monthly"
    if recurrence >= 0.50:
        return "Frequent"
    if recurrence >= 0.25:
        return "Occasional"
    return "Rare"


def _budget_amort_label(prob: float) -> str:
    if prob >= 0.8:
        return "Lump sum"
    if prob >= 0.5:
        return "Either"
    if prob >= 0.3:
        return "Lean monthly"
    return "Monthly"


def _budget_write_fods(path: Path, grouped: dict[str, list[CategoryStats]],
                       total_months: int, bank_balance: Decimal):
    lines: list[str] = []
    lines.append(_BUDGET_FODS_HEADER)
    lines.append(_budget_fods_styles())
    lines.append('<office:body><office:spreadsheet>')
    lines.append('<table:table table:name="Budget Worksheet">')

    lines.append('<table:table-column table:style-name="co_name"/>')
    lines.append('<table:table-column table:style-name="co_amount"/>')
    lines.append('<table:table-column table:style-name="co_amount"/>')
    lines.append('<table:table-column table:style-name="co_pct"/>')
    lines.append('<table:table-column table:style-name="co_narrow"/>')
    lines.append('<table:table-column table:style-name="co_pct"/>')
    lines.append('<table:table-column table:style-name="co_narrow"/>')
    lines.append('<table:table-column table:style-name="co_amount"/>')
    lines.append('<table:table-column table:style-name="co_amount"/>')
    lines.append('<table:table-column table:style-name="co_date"/>')
    lines.append('<table:table-column table:style-name="co_day"/>')
    lines.append('<table:table-column table:style-name="co_narrow"/>')
    lines.append('<table:table-column table:style-name="co_pct"/>')
    lines.append('<table:table-column table:style-name="co_notes"/>')

    headers = [
        "Category", "Monthly Avg", "Annual Est.", "Recurrence", "Frequency",
        "Amort. Prob.", "Suggested", "Lump Sum Total", "Amortized/Mo",
        "First Seen", "Weekday", "Day", "CV", "Notes",
    ]
    lines.append('<table:table-row>')
    for h in headers:
        lines.append(_budget_fods_cell(h, "ce_header"))
    lines.append('</table:table-row>')

    grand_total_monthly = Decimal("0")
    grand_total_annual = Decimal("0")
    income_total = Decimal("0")

    for group_key in ("fixed", "variable", "sinking", "income", "transfer"):
        items = grouped.get(group_key, [])
        if not items:
            continue

        label = _GROUP_LABELS[group_key]

        lines.append('<table:table-row>')
        lines.append(_budget_fods_cell(label, "ce_group"))
        for _ in range(13):
            lines.append('<table:table-cell table:style-name="ce_group"/>')
        lines.append('</table:table-row>')

        group_monthly = Decimal("0")
        group_annual = Decimal("0")

        for cs in items:
            monthly = cs.monthly_avg
            annual = cs.annual_est
            is_income = cs.group == "income"

            if is_income:
                monthly_signed = -monthly
                annual_signed = -annual
                income_total += monthly
            else:
                monthly_signed = -monthly
                annual_signed = -annual
                group_monthly += monthly
                group_annual += annual

            freq = _budget_frequency_label(cs.recurrence)
            amort_label = _budget_amort_label(cs.amortize_prob)
            cv_str = f"{cs.cv:.2f}"

            note_parts = []
            if cs.count == 1:
                note_parts.append("Single occurrence")
            elif cs.months_active < 3:
                note_parts.append(f"Only {cs.months_active} months of data")
            if cs.cv > 1.5:
                note_parts.append("Highly variable")
            elif cs.cv > 1.0:
                note_parts.append("Variable")
            notes = "; ".join(note_parts)

            row_style = ""
            if cs.group == "sinking":
                row_style = "ce_sinking"
            elif cs.group == "income":
                row_style = "ce_income"

            lines.append('<table:table-row>')
            lines.append(_budget_fods_cell(cs.display_name, row_style))
            lines.append(_budget_fods_cell(float(monthly_signed), row_style or "ce_currency", "currency"))
            lines.append(_budget_fods_cell(float(annual_signed), row_style or "ce_currency", "currency"))
            lines.append(_budget_fods_cell(cs.recurrence, row_style or "ce_pct", "percentage"))
            lines.append(_budget_fods_cell(freq, row_style))
            lines.append(_budget_fods_cell(cs.amortize_prob, row_style or "ce_pct", "percentage"))
            lines.append(_budget_fods_cell(amort_label, row_style))
            lines.append(_budget_fods_cell(float(cs.lump_sum), row_style or "ce_currency", "currency"))
            lines.append(_budget_fods_cell(float(cs.amortized_monthly), row_style or "ce_currency", "currency"))
            lines.append(_budget_fods_cell(cs.first_date, row_style))
            lines.append(_budget_fods_cell(cs.first_dow, row_style))
            lines.append(_budget_fods_cell(cs.first_dom, row_style, "float"))
            lines.append(_budget_fods_cell(cv_str, row_style))
            lines.append(_budget_fods_cell(notes, row_style))
            lines.append('</table:table-row>')

        if group_key in ("fixed", "variable", "sinking"):
            lines.append('<table:table-row>')
            lines.append(_budget_fods_cell(f"  Subtotal: {label}", "ce_subtotal"))
            lines.append(_budget_fods_cell(float(-group_monthly), "ce_subtotal", "currency"))
            lines.append(_budget_fods_cell(float(-group_annual), "ce_subtotal", "currency"))
            for _ in range(11):
                lines.append('<table:table-cell table:style-name="ce_subtotal"/>')
            lines.append('</table:table-row>')
            grand_total_monthly += group_monthly
            grand_total_annual += group_annual

        if group_key == "income":
            lines.append('<table:table-row>')
            lines.append(_budget_fods_cell("  Subtotal: Income", "ce_subtotal"))
            lines.append(_budget_fods_cell(float(income_total), "ce_subtotal", "currency"))
            lines.append(_budget_fods_cell(float(income_total * 12), "ce_subtotal", "currency"))
            for _ in range(11):
                lines.append('<table:table-cell table:style-name="ce_subtotal"/>')
            lines.append('</table:table-row>')

        lines.append('<table:table-row>')
        lines.append(_budget_fods_empty(14))
        lines.append('</table:table-row>')

    lines.append('<table:table-row>')
    lines.append(_budget_fods_cell("TOTAL MONTHLY EXPENDITURE", "ce_total"))
    lines.append(_budget_fods_cell(float(-grand_total_monthly), "ce_total", "currency"))
    lines.append(_budget_fods_cell(float(-grand_total_annual), "ce_total", "currency"))
    for _ in range(11):
        lines.append('<table:table-cell table:style-name="ce_total"/>')
    lines.append('</table:table-row>')

    net = income_total - grand_total_monthly
    lines.append('<table:table-row>')
    lines.append(_budget_fods_cell("NET MONTHLY (Income − Expenses)", "ce_total"))
    lines.append(_budget_fods_cell(float(net), "ce_total", "currency"))
    lines.append(_budget_fods_cell(float(net * 12), "ce_total", "currency"))
    for _ in range(11):
        lines.append('<table:table-cell table:style-name="ce_total"/>')
    lines.append('</table:table-row>')

    lines.append('<table:table-row>')
    lines.append(_budget_fods_cell("Current Bank Balance"))
    lines.append(_budget_fods_cell(float(bank_balance), "ce_currency", "currency"))
    lines.append(_budget_fods_empty(12))
    lines.append('</table:table-row>')

    lines.append('<table:table-row>')
    lines.append(_budget_fods_cell(f"Based on {total_months} months of hledger data"))
    lines.append(_budget_fods_empty(13))
    lines.append('</table:table-row>')

    lines.append('</table:table>')
    lines.append('</office:spreadsheet></office:body>')
    lines.append('</office:document>')

    path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("Wrote %s", path)


# ── Budget Excel output ──────────────────────────────────────────────


def _budget_write_xlsx(path: Path, grouped: dict[str, list[CategoryStats]],
                       total_months: int, bank_balance: Decimal):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, numbers
    except ImportError:
        print("Error: openpyxl required for Excel output. "
              "Install with: pip install openpyxl", file=sys.stderr)
        return

    wb = Workbook()
    ws = wb.active
    ws.title = "Budget Worksheet"

    widths = {"A": 32, "B": 14, "C": 14, "D": 11, "E": 11, "F": 11,
              "G": 13, "H": 14, "I": 14, "J": 12, "K": 10, "L": 6,
              "M": 7, "N": 30}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    hdr_font = Font(bold=True, size=11, color="FFFFFF")
    hdr_fill = PatternFill("solid", fgColor="2F5496")
    hdr_align = Alignment(horizontal="center", wrap_text=True)
    grp_font = Font(bold=True, size=10)
    grp_fill = PatternFill("solid", fgColor="D9E2F3")
    sub_font = Font(bold=True)
    sub_fill = PatternFill("solid", fgColor="E2EFDA")
    tot_font = Font(bold=True, size=11)
    tot_fill = PatternFill("solid", fgColor="C6EFCE")
    inc_fill = PatternFill("solid", fgColor="E2EFDA")
    sink_fill = PatternFill("solid", fgColor="FFF2CC")
    thin_border = Border(top=Side(style="thin"))
    thick_border = Border(top=Side(style="medium"), bottom=Side(style="double"))

    usd_fmt = '$#,##0.00'
    pct_fmt = '0.0%'

    headers = [
        "Category", "Monthly Avg", "Annual Est.", "Recurrence", "Frequency",
        "Amort. Prob.", "Suggested", "Lump Sum Total", "Amortized/Mo",
        "First Seen", "Weekday", "Day", "CV", "Notes",
    ]

    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.alignment = hdr_align

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:N1"
    row_num = 2

    grand_total_monthly = Decimal("0")
    grand_total_annual = Decimal("0")
    income_total = Decimal("0")

    for group_key in ("fixed", "variable", "sinking", "income", "transfer"):
        items = grouped.get(group_key, [])
        if not items:
            continue

        label = _GROUP_LABELS[group_key]

        cell = ws.cell(row=row_num, column=1, value=label)
        cell.font = grp_font
        cell.fill = grp_fill
        for c in range(2, 15):
            ws.cell(row=row_num, column=c).fill = grp_fill
        row_num += 1

        group_monthly = Decimal("0")
        group_annual = Decimal("0")

        for cs in items:
            monthly = cs.monthly_avg
            annual = cs.annual_est
            is_income = cs.group == "income"

            if is_income:
                monthly_signed = float(monthly)
                annual_signed = float(annual)
                income_total += monthly
            else:
                monthly_signed = -float(monthly)
                annual_signed = -float(annual)
                group_monthly += monthly
                group_annual += annual

            freq = _budget_frequency_label(cs.recurrence)
            amort_label = _budget_amort_label(cs.amortize_prob)

            note_parts = []
            if cs.count == 1:
                note_parts.append("Single occurrence")
            elif cs.months_active < 3:
                note_parts.append(f"Only {cs.months_active} months of data")
            if cs.cv > 1.5:
                note_parts.append("Highly variable")
            elif cs.cv > 1.0:
                note_parts.append("Variable")
            notes = "; ".join(note_parts)

            fill = None
            if cs.group == "sinking":
                fill = sink_fill
            elif cs.group == "income":
                fill = inc_fill

            vals = [
                cs.display_name,
                monthly_signed,
                annual_signed,
                cs.recurrence,
                freq,
                cs.amortize_prob,
                amort_label,
                float(cs.lump_sum),
                float(cs.amortized_monthly),
                cs.first_date,
                cs.first_dow,
                cs.first_dom,
                round(cs.cv, 2),
                notes,
            ]
            for col, val in enumerate(vals, 1):
                cell = ws.cell(row=row_num, column=col, value=val)
                if fill:
                    cell.fill = fill
                if col in (2, 3, 8, 9):
                    cell.number_format = usd_fmt
                elif col in (4, 6):
                    cell.number_format = pct_fmt

            row_num += 1

        if group_key in ("fixed", "variable", "sinking"):
            cell = ws.cell(row=row_num, column=1, value=f"  Subtotal: {label}")
            cell.font = sub_font
            cell.fill = sub_fill
            cell.border = thin_border
            c2 = ws.cell(row=row_num, column=2, value=-float(group_monthly))
            c2.font = sub_font; c2.fill = sub_fill; c2.number_format = usd_fmt
            c2.border = thin_border
            c3 = ws.cell(row=row_num, column=3, value=-float(group_annual))
            c3.font = sub_font; c3.fill = sub_fill; c3.number_format = usd_fmt
            c3.border = thin_border
            for c in range(4, 15):
                ws.cell(row=row_num, column=c).fill = sub_fill
                ws.cell(row=row_num, column=c).border = thin_border
            grand_total_monthly += group_monthly
            grand_total_annual += group_annual
            row_num += 1

        if group_key == "income":
            cell = ws.cell(row=row_num, column=1, value="  Subtotal: Income")
            cell.font = sub_font; cell.fill = sub_fill; cell.border = thin_border
            c2 = ws.cell(row=row_num, column=2, value=float(income_total))
            c2.font = sub_font; c2.fill = sub_fill; c2.number_format = usd_fmt
            c2.border = thin_border
            c3 = ws.cell(row=row_num, column=3, value=float(income_total * 12))
            c3.font = sub_font; c3.fill = sub_fill; c3.number_format = usd_fmt
            c3.border = thin_border
            for c in range(4, 15):
                ws.cell(row=row_num, column=c).fill = sub_fill
                ws.cell(row=row_num, column=c).border = thin_border
            row_num += 1

        row_num += 1

    cell = ws.cell(row=row_num, column=1, value="TOTAL MONTHLY EXPENDITURE")
    cell.font = tot_font; cell.fill = tot_fill; cell.border = thick_border
    c2 = ws.cell(row=row_num, column=2, value=-float(grand_total_monthly))
    c2.font = tot_font; c2.fill = tot_fill; c2.number_format = usd_fmt
    c2.border = thick_border
    c3 = ws.cell(row=row_num, column=3, value=-float(grand_total_annual))
    c3.font = tot_font; c3.fill = tot_fill; c3.number_format = usd_fmt
    c3.border = thick_border
    for c in range(4, 15):
        ws.cell(row=row_num, column=c).fill = tot_fill
        ws.cell(row=row_num, column=c).border = thick_border
    row_num += 1

    net = float(income_total - grand_total_monthly)
    cell = ws.cell(row=row_num, column=1, value="NET MONTHLY (Income − Expenses)")
    cell.font = tot_font; cell.fill = tot_fill; cell.border = thick_border
    c2 = ws.cell(row=row_num, column=2, value=net)
    c2.font = tot_font; c2.fill = tot_fill; c2.number_format = usd_fmt
    c2.border = thick_border
    c3 = ws.cell(row=row_num, column=3, value=net * 12)
    c3.font = tot_font; c3.fill = tot_fill; c3.number_format = usd_fmt
    c3.border = thick_border
    for c in range(4, 15):
        ws.cell(row=row_num, column=c).fill = tot_fill
        ws.cell(row=row_num, column=c).border = thick_border
    row_num += 2

    ws.cell(row=row_num, column=1, value="Current Bank Balance")
    c2 = ws.cell(row=row_num, column=2, value=float(bank_balance))
    c2.number_format = usd_fmt
    row_num += 1

    ws.cell(row=row_num, column=1,
            value=f"Based on {total_months} months of hledger data")
    row_num += 1

    wb.save(str(path))
    logger.info("Wrote %s", path)


# ── Budget subcommand runner ─────────────────────────────────────────


def _run_budget(args: argparse.Namespace) -> int:
    journal = args.file or _detect_journal()
    if not journal:
        print("Error: Cannot detect journal file. Use -f to specify.",
              file=sys.stderr)
        return 1
    if not Path(journal).exists():
        print(f"Error: Journal not found: {journal}", file=sys.stderr)
        return 1

    output_base = Path(args.output) if args.output else Path("reports/budget-worksheet")

    logger.info("Reading from %s", journal)
    stats, total_months = _budget_fetch_all_stats(journal)
    bank_balance = _budget_fetch_bank_balance(journal)
    grouped = _budget_group_stats(stats)

    n_expense = sum(len(v) for k, v in grouped.items()
                    if k in ("fixed", "variable", "sinking"))
    n_income = len(grouped.get("income", []))
    n_transfer = len(grouped.get("transfer", []))
    logger.info("Categories: %d expense, %d income, %d transfer",
                n_expense, n_income, n_transfer)

    if args.dry_run:
        print(f"Dry run — {total_months} months of data")
        print(f"  {n_expense} expense categories")
        print(f"  {n_income} income categories")
        print(f"  {n_transfer} transfer categories")
        print(f"  Bank balance: ${float(bank_balance):,.2f}")
        for gk in ("fixed", "variable", "sinking", "income", "transfer"):
            items = grouped.get(gk, [])
            if items:
                print(f"\n  {_GROUP_LABELS[gk]} ({len(items)} items):")
                for cs in items:
                    print(f"    {cs.display_name:<30s}  "
                          f"${float(cs.monthly_avg):>9,.2f}/mo  "
                          f"rec={cs.recurrence*100:.0f}%  "
                          f"amort={cs.amortize_prob:.0%}")
        if args.format in ("both", "fods"):
            print(f"\nWould write: {output_base}.fods")
        if args.format in ("both", "xlsx"):
            print(f"Would write: {output_base}.xlsx")
        return 0

    if args.format in ("both", "fods"):
        _budget_write_fods(Path(f"{output_base}.fods"), grouped, total_months,
                           bank_balance)

    if args.format in ("both", "xlsx"):
        _budget_write_xlsx(Path(f"{output_base}.xlsx"), grouped, total_months,
                           bank_balance)

    grand_exp = sum(float(cs.monthly_avg)
                    for cs in stats if cs.group in ("fixed", "variable", "sinking"))
    grand_inc = sum(float(cs.monthly_avg) for cs in stats if cs.group == "income")
    net = grand_inc - grand_exp

    print(f"\nBudget worksheet generated from {total_months} months of data")
    print(f"  {n_expense} expense categories, {n_income} income, {n_transfer} transfers")
    print(f"  Monthly expenses: ${grand_exp:>10,.2f}")
    print(f"  Monthly income:   ${grand_inc:>10,.2f}")
    print(f"  Net monthly:      ${net:>10,.2f}")
    print(f"  Bank balance:     ${float(bank_balance):>10,.2f}")

    if args.format in ("both", "fods"):
        print(f"  {output_base}.fods")
    if args.format in ("both", "xlsx"):
        print(f"  {output_base}.xlsx")

    return 0


# ══════════════════════════════════════════════════════════════════════
# MONTHLY REPORT
# ══════════════════════════════════════════════════════════════════════

# ── Monthly category colors ──────────────────────────────────────────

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


# ── Monthly helpers ──────────────────────────────────────────────────


def _monthly_month_end(m: str) -> str:
    y, mo = m.split("-")
    _, last = calendar.monthrange(int(y), int(mo))
    return f"{y}-{mo}-{last:02d}"


def _monthly_month_label(m: str) -> str:
    y, mo = m.split("-")
    return f"{calendar.month_abbr[int(mo)]} {y}"


# ── Monthly data gathering ───────────────────────────────────────────


class LedgerData:
    """All data needed to build the monthly comparison spreadsheets."""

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
            return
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
                "register", "--begin", m, "--end", _monthly_month_end(m),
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
                         _monthly_month_label(m), len(txns))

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


# ── Monthly FODS generation ─────────────────────────────────────────

_MONTHLY_NS = (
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


def _monthly_fods_text_cell(v: str, style: str = "") -> str:
    s = f' table:style-name="{style}"' if style else ""
    return (f'<table:table-cell{s} office:value-type="string">'
            f'<text:p>{_esc(v)}</text:p></table:table-cell>')


def _monthly_fods_num_cell(v: Decimal | float, style: str = "ce_cur") -> str:
    fv = float(v)
    return (f'<table:table-cell table:style-name="{style}" '
            f'office:value-type="float" office:value="{fv:.2f}">'
            f'<text:p>${fv:,.2f}</text:p></table:table-cell>')


def _monthly_fods_empty_cell(n: int = 1) -> str:
    if n <= 1:
        return '<table:table-cell/>'
    return f'<table:table-cell table:number-columns-repeated="{n}"/>'


def _monthly_fods_chart(chart_name: str, title: str, labels: list[str],
                        series_data: list[tuple[str, str, list[Decimal]]],
                        width: str = "260mm", height: str = "130mm") -> str:
    lines: list[str] = []
    A = lines.append

    A(f'<draw:frame draw:name="{_esc(chart_name)}" '
      f'svg:x="0mm" svg:y="0mm" svg:width="{width}" '
      f'svg:height="{height}">')
    A('<draw:object>')
    A(f'<office:document {_MONTHLY_NS} office:version="1.3" '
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
    A(_monthly_fods_text_cell(""))
    for name, _, _ in series_data:
        A(_monthly_fods_text_cell(name))
    A('</table:table-row></table:table-header-rows>')
    A('<table:table-rows>')
    for li, label in enumerate(labels):
        A('<table:table-row>')
        A(_monthly_fods_text_cell(label))
        for _, _, vals in series_data:
            val = float(vals[li])
            A(f'<table:table-cell office:value-type="float" '
              f'office:value="{val:.2f}"/>')
        A('</table:table-row>')
    A('</table:table-rows></table:table>')
    A('</chart:chart></office:chart></office:body>')
    A('</office:document></draw:object></draw:frame>')
    return "\n".join(lines)


def _monthly_write_fods(data: LedgerData, path: str, *,
                        inc_overview: bool, inc_dashboards: bool,
                        inc_comparisons: bool, inc_details: bool,
                        inc_recurring: bool) -> None:
    out: list[str] = []
    W = out.append

    W('<?xml version="1.0" encoding="UTF-8"?>')
    W(f'<office:document {_MONTHLY_NS} office:version="1.3" '
      'office:mimetype="application/vnd.oasis.opendocument.spreadsheet">')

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

    if inc_overview:
        _monthly_fods_overview_sheet(W, data)

    for year in sorted(data.years):
        if inc_dashboards:
            _monthly_fods_dashboard_sheet(W, data, year)
        if inc_comparisons:
            _monthly_fods_comparison_sheet(W, data, year)

    if inc_details:
        for m in data.all_months:
            _monthly_fods_detail_sheet(W, data, m)

    if inc_recurring:
        _monthly_fods_recurring_sheet(W, data)

    W('</office:spreadsheet></office:body></office:document>')

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    logger.info("Wrote %s", path)


def _monthly_fods_overview_sheet(W, data: LedgerData) -> None:
    nc = len(data.all_months) + 1
    W('<table:table table:name="Account Overview">')
    W('<table:table-column table:style-name="co_cat"/>')
    for _ in data.all_months:
        W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_monthly_fods_text_cell("Account Overview — All Months", "ce_title"))
    W(_monthly_fods_empty_cell(len(data.all_months)))
    W('</table:table-row>')
    W(f'<table:table-row>{_monthly_fods_empty_cell(nc)}</table:table-row>')
    W('<table:table-row>')
    W(_monthly_fods_text_cell("", "ce_header_text"))
    for m in data.all_months:
        W(_monthly_fods_text_cell(_monthly_month_label(m), "ce_header_text"))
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
        W(_monthly_fods_text_cell(name, "ce_cat"))
        for v in vals:
            W(_monthly_fods_num_cell(v))
        W('</table:table-row>')

    for _ in range(2):
        W(f'<table:table-row>{_monthly_fods_empty_cell(nc)}</table:table-row>')

    W('<table:table-row><table:table-cell>')
    W(_monthly_fods_chart(
        "OverviewChart", "Account Status — Monthly Overview",
        [_monthly_month_label(m) for m in data.all_months],
        overview, width="320mm", height="140mm",
    ))
    W('</table:table-cell>')
    W(_monthly_fods_empty_cell(len(data.all_months)))
    W('</table:table-row>')
    W('</table:table>')


def _monthly_fods_dashboard_sheet(W, data: LedgerData, year: int) -> None:
    months = data.years[year]
    chart_cats = data.top_cats_for_year(year)
    nc = len(months) + 1

    W(f'<table:table table:name="{year} Dashboard">')
    W('<table:table-column table:style-name="co_cat"/>')
    for _ in months:
        W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_monthly_fods_text_cell(f"Expense Trends — {year}", "ce_title"))
    W(_monthly_fods_empty_cell(len(months)))
    W('</table:table-row>')
    W(f'<table:table-row>{_monthly_fods_empty_cell(nc)}</table:table-row>')
    W('<table:table-row>')
    W(_monthly_fods_text_cell("Category", "ce_header_text"))
    for m in months:
        W(_monthly_fods_text_cell(_monthly_month_label(m), "ce_header_text"))
    W('</table:table-row>')

    for cat in chart_cats:
        W('<table:table-row>')
        W(_monthly_fods_text_cell(cat, "ce_cat"))
        for m in months:
            W(_monthly_fods_num_cell(data.cat_data[cat][m]))
        W('</table:table-row>')

    yr_totals = [data.expense_totals[m] for m in months]
    W('<table:table-row>')
    W(_monthly_fods_text_cell("TOTAL", "ce_total"))
    for t in yr_totals:
        W(_monthly_fods_num_cell(t, "ce_total"))
    W('</table:table-row>')

    for _ in range(2):
        W(f'<table:table-row>{_monthly_fods_empty_cell(nc)}</table:table-row>')

    series = [
        (cat, data.cat_color[cat],
         [data.cat_data[cat][m] for m in months])
        for cat in chart_cats
    ]
    W('<table:table-row><table:table-cell>')
    W(_monthly_fods_chart(
        f"Dashboard{year}", f"Top Categories — {year}",
        [_monthly_month_label(m) for m in months], series,
    ))
    W('</table:table-cell>')
    W(_monthly_fods_empty_cell(len(months)))
    W('</table:table-row>')
    W('</table:table>')


def _monthly_fods_comparison_sheet(W, data: LedgerData, year: int) -> None:
    months = data.years[year]
    nc = len(months) + 1

    W(f'<table:table table:name="{year} Categories">')
    W('<table:table-column table:style-name="co_cat"/>')
    for _ in months:
        W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_monthly_fods_text_cell(f"Category Comparison — {year}", "ce_title"))
    W(_monthly_fods_empty_cell(len(months)))
    W('</table:table-row>')
    W(f'<table:table-row>{_monthly_fods_empty_cell(nc)}</table:table-row>')
    W('<table:table-row>')
    W(_monthly_fods_text_cell("Category", "ce_header_text"))
    for m in months:
        W(_monthly_fods_text_cell(_monthly_month_label(m), "ce_header_text"))
    W('</table:table-row>')

    for cat in data.categories:
        W('<table:table-row>')
        W(_monthly_fods_text_cell(cat, "ce_cat"))
        for m in months:
            W(_monthly_fods_num_cell(data.cat_data[cat][m]))
        W('</table:table-row>')

    W('<table:table-row>')
    W(_monthly_fods_text_cell("TOTAL", "ce_total"))
    for m in months:
        W(_monthly_fods_num_cell(data.expense_totals[m], "ce_total"))
    W('</table:table-row>')
    W('</table:table>')


def _monthly_fods_detail_sheet(W, data: LedgerData, m: str) -> None:
    mlabel = _monthly_month_label(m)
    txns = data.month_txns[m]

    W(f'<table:table table:name="{_esc(mlabel)}">')
    W('<table:table-column table:style-name="co_date"/>')
    W('<table:table-column table:style-name="co_desc"/>')
    W('<table:table-column table:style-name="co_acct"/>')
    W('<table:table-column table:style-name="co_amt"/>')

    W('<table:table-row>')
    W(_monthly_fods_text_cell(f"Expense Transactions — {mlabel}", "ce_title"))
    W(_monthly_fods_empty_cell(3))
    W('</table:table-row>')
    W(f'<table:table-row>{_monthly_fods_empty_cell(4)}</table:table-row>')
    W('<table:table-row>')
    for h in ("Date", "Description", "Account", "Amount"):
        W(_monthly_fods_text_cell(h, "ce_header_text"))
    W('</table:table-row>')

    month_total = Decimal("0")
    for t in txns:
        W('<table:table-row>')
        W(_monthly_fods_text_cell(t["date"], "ce_date"))
        desc = t["description"]
        if len(desc) > 80:
            desc = desc[:77] + "..."
        W(_monthly_fods_text_cell(desc, "ce_desc"))
        W(_monthly_fods_text_cell(
            t["account"].replace("expenses:", ""), "ce_cat"))
        W(_monthly_fods_num_cell(t["amount"]))
        W('</table:table-row>')
        month_total += t["amount"]

    W('<table:table-row>')
    W(_monthly_fods_text_cell("", "ce_total"))
    W(_monthly_fods_text_cell("", "ce_total"))
    W(_monthly_fods_text_cell("TOTAL", "ce_total"))
    W(_monthly_fods_num_cell(month_total, "ce_total"))
    W('</table:table-row>')
    W('<table:table-row>')
    W(_monthly_fods_empty_cell(2))
    W(_monthly_fods_text_cell(f"{len(txns)} transactions"))
    W(_monthly_fods_empty_cell())
    W('</table:table-row>')
    W('</table:table>')


def _monthly_fods_recurring_sheet(W, data: LedgerData) -> None:
    W('<table:table table:name="Recurring Expenses">')
    W('<table:table-column table:style-name="co_cat"/>')
    W('<table:table-column table:style-name="co_acct"/>')
    W('<table:table-column table:style-name="co_amt"/>')
    W('<table:table-column table:style-name="co_type"/>')
    W('<table:table-column table:style-name="co_since"/>')
    W('<table:table-column table:style-name="co_annual"/>')

    W('<table:table-row>')
    W(_monthly_fods_text_cell(
        "Expected Recurring Expenses (Forecast)", "ce_title"))
    W(_monthly_fods_empty_cell(5))
    W('</table:table-row>')
    W(f'<table:table-row>{_monthly_fods_empty_cell(6)}</table:table-row>')

    W('<table:table-row>')
    for h in ("Group", "Account", "Monthly Amount",
              "Type", "Since", "Annual Estimate"):
        W(_monthly_fods_text_cell(h, "ce_header_text"))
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
                W(_monthly_fods_text_cell("", "ce_total"))
                W(_monthly_fods_text_cell(
                    f"{current_group} subtotal", "ce_total"))
                W(_monthly_fods_num_cell(group_total, "ce_total"))
                W(_monthly_fods_empty_cell(3))
                W('</table:table-row>')
                groups_seen.append((current_group, group_total))
            current_group = entry["group"]
            group_total = Decimal("0")

        acct_display = entry["account"].replace("expenses:", "")
        annual_display = ""
        if entry["annual"]:
            annual_display = f"~${entry['annual']}"

        W('<table:table-row>')
        W(_monthly_fods_text_cell(entry["group"], "ce_cat"))
        W(_monthly_fods_text_cell(acct_display, "ce_cat"))
        W(_monthly_fods_num_cell(entry["amount"]))
        W(_monthly_fods_text_cell(entry["type"], "ce_cat"))
        W(_monthly_fods_text_cell(entry["since"], "ce_date"))
        W(_monthly_fods_text_cell(annual_display, "ce_cat"))
        W('</table:table-row>')
        group_total += entry["amount"]
        grand_total += entry["amount"]

    if current_group and group_total:
        W('<table:table-row>')
        W(_monthly_fods_text_cell("", "ce_total"))
        W(_monthly_fods_text_cell(f"{current_group} subtotal", "ce_total"))
        W(_monthly_fods_num_cell(group_total, "ce_total"))
        W(_monthly_fods_empty_cell(3))
        W('</table:table-row>')
        groups_seen.append((current_group, group_total))

    W(f'<table:table-row>{_monthly_fods_empty_cell(6)}</table:table-row>')
    W('<table:table-row>')
    W(_monthly_fods_text_cell("", "ce_total"))
    W(_monthly_fods_text_cell("TOTAL MONTHLY EXPENSES", "ce_total"))
    W(_monthly_fods_num_cell(grand_total, "ce_total"))
    W(_monthly_fods_empty_cell(3))
    W('</table:table-row>')

    W(f'<table:table-row>{_monthly_fods_empty_cell(6)}</table:table-row>')
    W(f'<table:table-row>{_monthly_fods_empty_cell(6)}</table:table-row>')
    W('<table:table-row>')
    W(_monthly_fods_text_cell("Summary by Group", "ce_subtitle"))
    W(_monthly_fods_empty_cell(5))
    W('</table:table-row>')
    W('<table:table-row>')
    W(_monthly_fods_text_cell("Group", "ce_header_text"))
    W(_monthly_fods_text_cell("Monthly Amount", "ce_header_text"))
    W(_monthly_fods_text_cell("% of Total", "ce_header_text"))
    W(_monthly_fods_empty_cell(3))
    W('</table:table-row>')
    for gname, gtotal in groups_seen:
        pct = (gtotal / grand_total * 100) if grand_total else Decimal(0)
        W('<table:table-row>')
        W(_monthly_fods_text_cell(gname, "ce_cat"))
        W(_monthly_fods_num_cell(gtotal))
        W(_monthly_fods_text_cell(f"{pct:.1f}%", "ce_cat"))
        W(_monthly_fods_empty_cell(3))
        W('</table:table-row>')

    W('</table:table>')


# ── Monthly Excel generation ─────────────────────────────────────────


def _monthly_write_xlsx(data: LedgerData, path: str, *,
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

    if inc_overview:
        ws = _get_ws("Account Overview")
        ws.cell(row=1, column=1,
                value="Account Overview — All Months").font = TITLE_FONT
        _xl_header_row(
            ws, 3,
            [""] + [_monthly_month_label(m) for m in data.all_months])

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
                ["Category"] + [_monthly_month_label(m) for m in months])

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
                ["Category"] + [_monthly_month_label(m) for m in months])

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

    if inc_details:
        for m in data.all_months:
            mlabel = _monthly_month_label(m)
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

    if first_sheet:
        wb.remove(wb.active)

    wb.save(path)
    logger.info("Wrote %s", path)


# ── Monthly subcommand runner ─────────────────────────────────────────


def _run_monthly(args: argparse.Namespace) -> int:
    journal = args.file or _detect_journal()
    if not journal:
        print("Error: Cannot detect journal file. Use -f to specify.",
              file=sys.stderr)
        return 1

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

    data = LedgerData(journal)
    data.discover_months()

    if not data.all_months:
        print("Error: No expense data found in journal.", file=sys.stderr)
        return 1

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
                sheets.append(_monthly_month_label(m))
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

    sheet_flags = dict(
        inc_overview=inc_overview, inc_dashboards=inc_dashboards,
        inc_comparisons=inc_comparisons, inc_details=inc_details,
        inc_recurring=inc_recurring,
    )

    if args.format in ("both", "fods"):
        _monthly_write_fods(data, f"{base}.fods", **sheet_flags)

    if args.format in ("both", "xlsx"):
        _monthly_write_xlsx(data, f"{base}.xlsx", **sheet_flags)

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


# ══════════════════════════════════════════════════════════════════════
# Burn-down (Step 3.2)
# ══════════════════════════════════════════════════════════════════════


def _burndown_parse_month(s: str | None) -> tuple[int, int]:
    """Parse ``YYYY-MM`` (default: current month)."""
    if not s:
        today = datetime.now()
        return today.year, today.month
    try:
        dt = datetime.strptime(s, "%Y-%m")
    except ValueError as exc:
        raise SystemExit(f"Error: invalid --month {s!r}; expected YYYY-MM") from exc
    return dt.year, dt.month


def _burndown_render_csv(records) -> int:
    writer = csv.writer(sys.stdout)
    writer.writerow([
        "account", "spent", "budget", "days_elapsed", "days_in_month",
        "pace", "projected_eom", "overshoot",
    ])
    for r in records:
        pace_s = "" if r.pace is None else f"{r.pace:.4f}"
        writer.writerow([
            r.account,
            f"{r.spent:.2f}",
            f"{r.budget:.2f}",
            r.days_elapsed,
            r.days_in_month,
            pace_s,
            f"{r.projected_eom:.2f}",
            f"{r.overshoot:.2f}",
        ])
    return 0


def _burndown_render_table(records, year: int, month: int) -> int:
    from hl import hl_output
    from hl.hl_burndown import entry_status

    if not records:
        print("(no categories matched)")
        return 0

    dim = records[0].days_in_month
    elapsed = records[0].days_elapsed
    print(f"Burn-down for {year:04d}-{month:02d}  "
          f"(day {elapsed} of {dim})")
    print()

    _COLOR_MAP = {
        "green": hl_output.GREEN,
        "yellow": hl_output.YELLOW,
        "red": hl_output.RED,
    }

    # Build rows
    headers = ("Account", "Spent", "Budget", "Pace", "Proj EOM", "Overshoot")
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    for r in records:
        if r.pace is None:
            pace_s = "—"
            color = hl_output.YELLOW if r.budget == 0 and r.spent > 0 else ""
        else:
            pace_s = f"{r.pace * 100:.0f}%"
            color = _COLOR_MAP[entry_status(r.pace)]
        rows.append((
            color,
            r.account,
            f"${r.spent:,.2f}",
            f"${r.budget:,.2f}",
            pace_s,
            f"${r.projected_eom:,.2f}",
            f"${r.overshoot:,.2f}",
        ))

    # Column widths (ignore color codes)
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row[1:]):
            widths[i] = max(widths[i], len(cell))

    def fmt_row(cells: tuple[str, ...], color: str = "") -> str:
        parts = [
            cells[0].ljust(widths[0]),
            cells[1].rjust(widths[1]),
            cells[2].rjust(widths[2]),
            cells[3].rjust(widths[3]),
            cells[4].rjust(widths[4]),
            cells[5].rjust(widths[5]),
        ]
        line = "  ".join(parts)
        if color:
            return f"{color}{line}{hl_output.NC}"
        return line

    print(fmt_row(headers))
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print(fmt_row(row[1:], row[0]))
    return 0


def _run_burndown(args) -> int:
    from hl import hl_burndown

    journal = args.file or _detect_journal()
    if not journal:
        print("Error: no journal file found (use -f).", file=sys.stderr)
        return 1

    year, month = _burndown_parse_month(args.month)
    month_str = f"{year:04d}-{month:02d}"

    try:
        csv_text = hl_burndown.fetch_budget_csv(journal, month_str)
    except subprocess.CalledProcessError as exc:
        print(f"Error: hledger failed: {exc}", file=sys.stderr)
        if exc.stderr:
            print(exc.stderr.strip(), file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("Error: hledger not found in PATH.", file=sys.stderr)
        return 1

    records = hl_burndown.load_burndown_from_csv(
        csv_text, year=year, month=month,
    )

    # Filters
    if args.category:
        prefix = args.category
        records = [r for r in records if r.account.startswith(prefix)]
    threshold = Decimal(str(args.threshold or 0)) / Decimal("100")
    if threshold > 0:
        records = [
            r for r in records
            if r.pace is not None and r.pace >= threshold
        ]

    records.sort(key=lambda r: r.account)

    if sys.stdout.isatty():
        return _burndown_render_table(records, year, month)
    return _burndown_render_csv(records)


# ══════════════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════════════


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl report",
        description="Generate budget and comparison spreadsheets from hledger data.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  hl report budget                          # budget worksheet, both formats
  hl report budget --format xlsx            # Excel only
  hl report budget -o reports/my-budget -v  # custom output, verbose
  hl report budget --dry-run                # preview without writing

  hl report monthly                              # all sheets, both formats
  hl report monthly --format fods --no-details   # FODS only, skip details
  hl report monthly --no-dashboards --no-comparisons
  hl report monthly -o reports/q1-review -v      # custom basename, verbose
""",
    )
    parser.add_argument(
        "--version", action="version",
        version=f"%(prog)s {__version__}",
    )

    sub = parser.add_subparsers(dest="subcommand", title="report types")

    # ── budget subcommand
    budget_p = sub.add_parser(
        "budget",
        help="Budget worksheet with statistical analysis",
        description="Generate a budget worksheet from hledger data with "
                    "statistical analysis of spending categories.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  hl report budget                       # all formats, auto-detect journal
  hl report budget --format xlsx         # Excel only
  hl report budget -o reports/my-budget  # custom output basename
  hl report budget --dry-run -v          # preview without writing
""",
    )
    budget_p.add_argument("-f", "--file", metavar="JOURNAL",
                          help="hledger journal file (default: auto-detect)")
    budget_p.add_argument("-o", "--output", metavar="PATH",
                          help="output path/basename without extension "
                               "(default: reports/budget-worksheet)")
    budget_p.add_argument("--format", choices=("both", "fods", "xlsx"),
                          default="both", help="output format (default: both)")
    budget_p.add_argument("-v", "--verbose", action="store_true",
                          help="enable debug logging")
    budget_p.add_argument("--dry-run", action="store_true",
                          help="gather data and report what would be written")

    # ── monthly subcommand
    monthly_p = sub.add_parser(
        "monthly",
        help="Category comparison spreadsheets with charts",
        description="Generate category comparison spreadsheets from hledger data.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  hl report monthly                              # all sheets, both formats
  hl report monthly --format xlsx                # Excel only
  hl report monthly --no-details --no-recurring  # skip detail + forecast
  hl report monthly -o reports/q1-review -v      # custom basename, verbose
""",
    )
    monthly_p.add_argument("-f", "--file", metavar="JOURNAL",
                           help="hledger journal file (default: auto-detect)")
    monthly_p.add_argument("-o", "--output", metavar="PATH",
                           help="output path/basename without extension "
                                "(default: reports/full-category-comparison)")
    monthly_p.add_argument("--format", choices=("both", "fods", "xlsx"),
                           default="both", help="output format (default: both)")

    sheets = monthly_p.add_argument_group("worksheet selection")
    sheets.add_argument("--no-overview", action="store_true",
                        help="omit the Account Overview sheet")
    sheets.add_argument("--no-dashboards", action="store_true",
                        help="omit per-year dashboard sheets (charts)")
    sheets.add_argument("--no-comparisons", action="store_true",
                        help="omit per-year category comparison tables")
    sheets.add_argument("--no-details", action="store_true",
                        help="omit per-month transaction detail sheets")
    sheets.add_argument("--no-recurring", action="store_true",
                        help="omit the Expected Recurring Expenses sheet")

    monthly_p.add_argument("-v", "--verbose", action="store_true",
                           help="enable debug logging")
    monthly_p.add_argument("--dry-run", action="store_true",
                           help="gather data and report what would be written")

    # ── burndown subcommand
    burndown_p = sub.add_parser(
        "burndown",
        help="Month-to-date budget pace and projection per category",
        description="Show burn-down: spent vs prorated budget, plus "
                    "projected end-of-month total per category. Outputs a "
                    "colored table on a TTY, CSV when piped.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  hl report burndown                              # current month, table
  hl report burndown --month 2026-04              # specific month
  hl report burndown --category expenses:food     # filter by prefix
  hl report burndown --threshold 100              # only categories pacing >=100%
  hl report burndown | column -t -s,              # CSV when piped
""",
    )
    burndown_p.add_argument("-f", "--file", metavar="JOURNAL",
                            help="hledger journal file (default: auto-detect)")
    burndown_p.add_argument("--month", metavar="YYYY-MM", default=None,
                            help="target month (default: current)")
    burndown_p.add_argument("--category", metavar="PREFIX", default=None,
                            help="only include accounts starting with PREFIX")
    burndown_p.add_argument("--threshold", metavar="PCT", type=float,
                            default=0.0,
                            help="only show categories pacing >= PCT "
                                 "(0 = show all; default: 0)")
    burndown_p.add_argument("-v", "--verbose", action="store_true",
                            help="enable debug logging")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not args.subcommand:
        parser.print_help()
        return 1

    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level, format="[%(levelname)s] %(message)s", stream=sys.stderr)

    try:
        if args.subcommand == "budget":
            return _run_budget(args)
        elif args.subcommand == "monthly":
            return _run_monthly(args)
        elif args.subcommand == "burndown":
            return _run_burndown(args)
        else:
            parser.print_help()
            return 1
    except subprocess.CalledProcessError as exc:
        print(f"Error: hledger command failed: {exc}", file=sys.stderr)
        if exc.stderr:
            print(exc.stderr.strip(), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
