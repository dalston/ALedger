#!/usr/bin/env python3
"""Generate a Household Minimal Budget Worksheet from hledger data.

Pulls all expense/income categories dynamically, performs statistical
analysis on each (recurrence probability, amounts, amortization), and
outputs FODS and/or Excel matching the BudgetWorksheet-2026.ods template
layout with additional analytical columns.
"""
from __future__ import annotations

import argparse
import collections
import csv
import io
import logging
import os
import statistics
import subprocess
import sys
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

__all__ = ["main"]

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent
_DEFAULT_JOURNAL = _PROJECT_ROOT / "main.journal"
_DEFAULT_OUTPUT = _SCRIPT_DIR / "budget-worksheet"

# Category classification: maps account patterns to
# (budget_group, amortize_probability, display_name_override)
#
# amortize_probability:
#   0.0 = always monthly (fixed recurring)
#   0.3 = mostly monthly, occasional lump-sum
#   0.5 = either way
#   0.7 = mostly lump-sum, amortize recommended
#   1.0 = always lump-sum (annual / one-time)
#
# budget_group determines section placement:
#   "fixed"        = Fixed Monthly Costs
#   "variable"     = Variable Monthly Costs
#   "sinking"      = Sinking Funds (amortized annual)
#   "income"       = Income Sources
#   "transfer"     = Transfers (informational)
#   "skip"         = Omit from worksheet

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


# ── Data model ───────────────────────────────────────────────────────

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
            self.display_name = name or _pretty_name(account)
        else:
            self.group = _infer_group(account)
            self.amortize_prob = 0.5
            self.display_name = _pretty_name(account)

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


def _pretty_name(account: str) -> str:
    parts = account.split(":")
    leaf = parts[-1] if len(parts) > 1 else parts[0]
    return leaf.replace("_", " ").replace("-", " ").title()


def _infer_group(account: str) -> str:
    if account.startswith("income:"):
        return "income"
    if account.startswith("transfers:"):
        return "transfer"
    if account.startswith("expenses:uncategorized"):
        return "skip"
    return "variable"


# ── hledger queries ──────────────────────────────────────────────────

def _run_hledger(journal: Path, *args: str) -> str:
    cmd = ["hledger", "-f", str(journal)] + list(args)
    logger.debug("Running: %s", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return result.stdout


def fetch_all_stats(journal: Path) -> tuple[list[CategoryStats], int]:
    """Query hledger register and compute stats for every account."""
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


def fetch_bank_balance(journal: Path) -> Decimal:
    """Get the current bank balance."""
    raw = _run_hledger(journal, "balance", "assets:bank", "-O", "csv",
                       "--flat", "--no-total")
    reader = csv.DictReader(io.StringIO(raw))
    total = Decimal("0")
    for row in reader:
        bal_str = row.get("balance", "0").replace(",", "").replace("$", "")
        total += Decimal(bal_str)
    return total


# ── Grouping & sorting ───────────────────────────────────────────────

_GROUP_ORDER = {"fixed": 0, "variable": 1, "sinking": 2, "income": 3, "transfer": 4}
_GROUP_LABELS = {
    "fixed": "FIXED MONTHLY COSTS",
    "variable": "VARIABLE MONTHLY COSTS",
    "sinking": "SINKING FUNDS (Amortized Annual)",
    "income": "INCOME SOURCES",
    "transfer": "TRANSFERS",
}


def _group_stats(stats: list[CategoryStats]) -> dict[str, list[CategoryStats]]:
    grouped: dict[str, list[CategoryStats]] = {}
    for cs in stats:
        grouped.setdefault(cs.group, []).append(cs)
    for items in grouped.values():
        items.sort(key=lambda c: (-float(c.monthly_avg), c.account))
    return grouped


# ── FODS output ──────────────────────────────────────────────────────

_FODS_HEADER = '''<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
  xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
  xmlns:number="urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0"
  xmlns:calcext="urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0"
  office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.spreadsheet">
'''


def _fods_styles() -> str:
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


def _fods_cell(value, style: str = "", vtype: str = "string") -> str:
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
        sval = xml_escape(str(value))
        return (f'<table:table-cell{s} office:value-type="string"'
                f' calcext:value-type="string">'
                f'<text:p>{sval}</text:p></table:table-cell>')


def _fods_empty(count: int = 1) -> str:
    if count <= 1:
        return '<table:table-cell/>'
    return f'<table:table-cell table:number-columns-repeated="{count}"/>'


def _frequency_label(recurrence: float) -> str:
    if recurrence >= 0.80:
        return "Monthly"
    if recurrence >= 0.50:
        return "Frequent"
    if recurrence >= 0.25:
        return "Occasional"
    return "Rare"


def _amort_label(prob: float) -> str:
    if prob >= 0.8:
        return "Lump sum"
    if prob >= 0.5:
        return "Either"
    if prob >= 0.3:
        return "Lean monthly"
    return "Monthly"


def _write_fods(path: Path, grouped: dict[str, list[CategoryStats]],
                total_months: int, bank_balance: Decimal):
    lines: list[str] = []
    lines.append(_FODS_HEADER)
    lines.append(_fods_styles())
    lines.append('<office:body><office:spreadsheet>')
    lines.append('<table:table table:name="Budget Worksheet">')

    # Column definitions
    lines.append('<table:table-column table:style-name="co_name"/>')        # A: Category
    lines.append('<table:table-column table:style-name="co_amount"/>')      # B: Monthly Amount
    lines.append('<table:table-column table:style-name="co_amount"/>')      # C: Annual Est
    lines.append('<table:table-column table:style-name="co_pct"/>')         # D: Recurrence %
    lines.append('<table:table-column table:style-name="co_narrow"/>')      # E: Frequency
    lines.append('<table:table-column table:style-name="co_pct"/>')         # F: Amort Prob
    lines.append('<table:table-column table:style-name="co_narrow"/>')      # G: Suggested
    lines.append('<table:table-column table:style-name="co_amount"/>')      # H: Lump Sum
    lines.append('<table:table-column table:style-name="co_amount"/>')      # I: Amortized Mo
    lines.append('<table:table-column table:style-name="co_date"/>')        # J: First Seen
    lines.append('<table:table-column table:style-name="co_day"/>')         # K: Weekday
    lines.append('<table:table-column table:style-name="co_narrow"/>')      # L: Day of Month
    lines.append('<table:table-column table:style-name="co_pct"/>')         # M: CV
    lines.append('<table:table-column table:style-name="co_notes"/>')       # N: Notes

    # Header row
    headers = [
        "Category", "Monthly Avg", "Annual Est.", "Recurrence", "Frequency",
        "Amort. Prob.", "Suggested", "Lump Sum Total", "Amortized/Mo",
        "First Seen", "Weekday", "Day", "CV", "Notes",
    ]
    lines.append('<table:table-row>')
    for h in headers:
        lines.append(_fods_cell(h, "ce_header"))
    lines.append('</table:table-row>')

    grand_total_monthly = Decimal("0")
    grand_total_annual = Decimal("0")
    income_total = Decimal("0")

    for group_key in ("fixed", "variable", "sinking", "income", "transfer"):
        items = grouped.get(group_key, [])
        if not items:
            continue

        label = _GROUP_LABELS[group_key]

        # Group header row
        lines.append('<table:table-row>')
        lines.append(_fods_cell(label, "ce_group"))
        for _ in range(13):
            lines.append(f'<table:table-cell table:style-name="ce_group"/>')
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

            freq = _frequency_label(cs.recurrence)
            amort_label = _amort_label(cs.amortize_prob)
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
            lines.append(_fods_cell(cs.display_name, row_style))
            lines.append(_fods_cell(float(monthly_signed), row_style or "ce_currency", "currency"))
            lines.append(_fods_cell(float(annual_signed), row_style or "ce_currency", "currency"))
            lines.append(_fods_cell(cs.recurrence, row_style or "ce_pct", "percentage"))
            lines.append(_fods_cell(freq, row_style))
            lines.append(_fods_cell(cs.amortize_prob, row_style or "ce_pct", "percentage"))
            lines.append(_fods_cell(amort_label, row_style))
            lines.append(_fods_cell(float(cs.lump_sum), row_style or "ce_currency", "currency"))
            lines.append(_fods_cell(float(cs.amortized_monthly), row_style or "ce_currency", "currency"))
            lines.append(_fods_cell(cs.first_date, row_style))
            lines.append(_fods_cell(cs.first_dow, row_style))
            lines.append(_fods_cell(cs.first_dom, row_style, "float"))
            lines.append(_fods_cell(cv_str, row_style))
            lines.append(_fods_cell(notes, row_style))
            lines.append('</table:table-row>')

        # Subtotal row for expense groups
        if group_key in ("fixed", "variable", "sinking"):
            lines.append('<table:table-row>')
            lines.append(_fods_cell(f"  Subtotal: {label}", "ce_subtotal"))
            lines.append(_fods_cell(float(-group_monthly), "ce_subtotal", "currency"))
            lines.append(_fods_cell(float(-group_annual), "ce_subtotal", "currency"))
            for _ in range(11):
                lines.append(f'<table:table-cell table:style-name="ce_subtotal"/>')
            lines.append('</table:table-row>')
            grand_total_monthly += group_monthly
            grand_total_annual += group_annual

        if group_key == "income":
            lines.append('<table:table-row>')
            lines.append(_fods_cell("  Subtotal: Income", "ce_subtotal"))
            lines.append(_fods_cell(float(income_total), "ce_subtotal", "currency"))
            lines.append(_fods_cell(float(income_total * 12), "ce_subtotal", "currency"))
            for _ in range(11):
                lines.append(f'<table:table-cell table:style-name="ce_subtotal"/>')
            lines.append('</table:table-row>')

        # Blank separator
        lines.append('<table:table-row>')
        lines.append(_fods_empty(14))
        lines.append('</table:table-row>')

    # Grand total row
    lines.append('<table:table-row>')
    lines.append(_fods_cell("TOTAL MONTHLY EXPENDITURE", "ce_total"))
    lines.append(_fods_cell(float(-grand_total_monthly), "ce_total", "currency"))
    lines.append(_fods_cell(float(-grand_total_annual), "ce_total", "currency"))
    for _ in range(11):
        lines.append(f'<table:table-cell table:style-name="ce_total"/>')
    lines.append('</table:table-row>')

    # Net row
    net = income_total - grand_total_monthly
    lines.append('<table:table-row>')
    lines.append(_fods_cell("NET MONTHLY (Income − Expenses)", "ce_total"))
    lines.append(_fods_cell(float(net), "ce_total", "currency"))
    lines.append(_fods_cell(float(net * 12), "ce_total", "currency"))
    for _ in range(11):
        lines.append(f'<table:table-cell table:style-name="ce_total"/>')
    lines.append('</table:table-row>')

    # Bank balance info row
    lines.append('<table:table-row>')
    lines.append(_fods_cell("Current Bank Balance"))
    lines.append(_fods_cell(float(bank_balance), "ce_currency", "currency"))
    lines.append(_fods_empty(12))
    lines.append('</table:table-row>')

    # Data coverage note
    lines.append('<table:table-row>')
    lines.append(_fods_cell(f"Based on {total_months} months of hledger data"))
    lines.append(_fods_empty(13))
    lines.append('</table:table-row>')

    lines.append('</table:table>')
    lines.append('</office:spreadsheet></office:body>')
    lines.append('</office:document>')

    path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("Wrote %s", path)


# ── Excel output ─────────────────────────────────────────────────────

def _write_xlsx(path: Path, grouped: dict[str, list[CategoryStats]],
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

    # Column widths
    widths = {"A": 32, "B": 14, "C": 14, "D": 11, "E": 11, "F": 11,
              "G": 13, "H": 14, "I": 14, "J": 12, "K": 10, "L": 6,
              "M": 7, "N": 30}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    # Styles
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

    # Header row
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.alignment = hdr_align

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:N1"
    row_num = 2

    grand_total_monthly = Decimal("0")
    grand_total_annual = Decimal("0")
    income_total = Decimal("0")

    for group_key in ("fixed", "variable", "sinking", "income", "transfer"):
        items = grouped.get(group_key, [])
        if not items:
            continue

        label = _GROUP_LABELS[group_key]

        # Group header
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

            freq = _frequency_label(cs.recurrence)
            amort_label = _amort_label(cs.amortize_prob)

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

        # Subtotal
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

        # Blank row
        row_num += 1

    # Grand total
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

    # Net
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

    # Bank balance
    ws.cell(row=row_num, column=1, value="Current Bank Balance")
    c2 = ws.cell(row=row_num, column=2, value=float(bank_balance))
    c2.number_format = usd_fmt
    row_num += 1

    ws.cell(row=row_num, column=1,
            value=f"Based on {total_months} months of hledger data")
    row_num += 1

    wb.save(str(path))
    logger.info("Wrote %s", path)


# ── CLI ──────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gen_budget_worksheet",
        description="Generate a budget worksheet from hledger data with "
                    "statistical analysis of spending categories.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  gen_budget_worksheet                       # all formats, auto-detect journal
  gen_budget_worksheet --format xlsx         # Excel only
  gen_budget_worksheet --format fods         # FODS only
  gen_budget_worksheet -o reports/my-budget  # custom output basename
  gen_budget_worksheet --dry-run -v          # preview without writing
""",
    )
    parser.add_argument("-f", "--file", metavar="JOURNAL",
                        help="hledger journal file (default: auto-detect)")
    parser.add_argument("-o", "--output", metavar="PATH",
                        help="output path/basename without extension "
                             f"(default: {_DEFAULT_OUTPUT})")
    parser.add_argument("--format", choices=("both", "fods", "xlsx"),
                        default="both", help="output format (default: both)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="enable debug logging")
    parser.add_argument("--dry-run", action="store_true",
                        help="gather data and report what would be written")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level, format="[%(levelname)s] %(message)s", stream=sys.stderr)

    journal = Path(args.file) if args.file else _DEFAULT_JOURNAL
    if not journal.exists():
        print(f"Error: Journal not found: {journal}", file=sys.stderr)
        return 1

    output_base = Path(args.output) if args.output else _DEFAULT_OUTPUT

    logger.info("Reading from %s", journal)
    stats, total_months = fetch_all_stats(journal)
    bank_balance = fetch_bank_balance(journal)
    grouped = _group_stats(stats)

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
        _write_fods(Path(f"{output_base}.fods"), grouped, total_months,
                    bank_balance)

    if args.format in ("both", "xlsx"):
        _write_xlsx(Path(f"{output_base}.xlsx"), grouped, total_months,
                    bank_balance)

    # Summary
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


if __name__ == "__main__":
    sys.exit(main())
