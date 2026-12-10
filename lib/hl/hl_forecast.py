#!/usr/bin/env python3
"""hl_forecast -- generate hledger forecast files from journal history.

Analyzes recurring transactions in an hledger journal and generates a
forecast file containing periodic transaction rules (``~ every month``)
that hledger can use with ``--forecast`` to project future cash flow.

The v2 generator classifies accounts by cost type (fixed, recurring-stable,
recurring-volatile, irregular, one-off) and applies appropriate statistical
methods to each, rather than using flat averages across all months.

Usage as library:
    from hl.hl_forecast import analyze_recurring, generate_forecast

Usage from CLI:
    python -m hl.hl_forecast -f main.journal -o budget/forecast.journal
"""
from __future__ import annotations

import argparse
import csv
import io
import logging
import os
import re
import subprocess
import sys
import textwrap
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from hl.hl_math import decimal_median, decimal_stdev

from hl.hl_csv import resolve_journal, setup_logging, write_atomic

__all__ = [
    "RecurringAccount",
    "analyze_recurring",
    "classify_account",
    "compute_forecast_amount",
    "detect_incomplete_months",
    "generate_forecast",
    "generate_sinking_fund",
    "write_forecast_file",
    "main",
]

logger = logging.getLogger(__name__)

ZERO = Decimal("0")
ONE_CENT = Decimal("0.01")


# ── Section ordering ─────────────────────────────────────────────────

SECTION_ORDER = [
    "income",
    "housing",
    "utilities",
    "food",
    "giving",
    "insurance",
    "health",
    "transportation",
    "children",
    "pets",
    "subscriptions",
    "discretionary",
    "allowances",
    "sinking funds",
    "transfers",
]

_ACCOUNT_TO_SECTION = {
    "income": "income",
    "expenses:housing": "housing",
    "expenses:utilities": "utilities",
    "expenses:food": "food",
    "expenses:giving": "giving",
    "expenses:insurance": "insurance",
    "expenses:health": "health",
    "expenses:transportation": "transportation",
    "expenses:children": "children",
    "expenses:pets": "pets",
    "expenses:subscriptions": "subscriptions",
    "expenses:shopping": "discretionary",
    "expenses:personal": "discretionary",
    "expenses:entertainment": "discretionary",
    "expenses:education": "children",
    "expenses:cash": "discretionary",
    "expenses:gifts": "discretionary",
    "expenses:household": "housing",
    "expenses:allowance": "allowances",
    "transfers": "transfers",
}


def _resolve_section(account: str) -> str:
    """Map an account name to its forecast section."""
    for prefix, section in _ACCOUNT_TO_SECTION.items():
        if account.startswith(prefix):
            return section
    return "sinking funds"


# ── Data classes ─────────────────────────────────────────────────────


@dataclass
class RecurringAccount:
    """An account with recurring monthly activity."""

    account: str
    monthly_avg: Decimal
    months_active: int
    total_months: int
    total_postings: int
    frequency: float
    classification: str = "recurring-stable"
    monthly_amounts: list[Decimal] = field(default_factory=list)
    recent_avg: Decimal = ZERO
    median: Decimal = ZERO
    std_dev: Decimal = ZERO
    forecast_amount: Decimal = ZERO
    section: str = ""
    first_date: str = ""

    @property
    def regularity(self) -> float:
        """Fraction of months this account appears in (0.0-1.0)."""
        if self.total_months == 0:
            return 0.0
        return self.months_active / self.total_months


# ── Classification ───────────────────────────────────────────────────


def classify_account(
    monthly_amounts: list[Decimal],
    regularity: float,
    *,
    recent_amounts: list[Decimal] | None = None,
) -> str:
    """Classify an account by cost type.

    Returns one of: ``'fixed'``, ``'recurring-stable'``,
    ``'recurring-volatile'``, ``'irregular'``, or ``'one-off'``.

    If *recent_amounts* is given and the recent window is stable
    (CV < 5%), a historically volatile account is promoted to
    ``'fixed'`` — this handles accounts with structural breaks
    (e.g. catch-up payments that have ended).
    """
    if len(monthly_amounts) <= 2:
        return "one-off"

    active = [a for a in monthly_amounts if a != ZERO]
    if not active:
        return "one-off"

    abs_vals = [abs(a) for a in active]
    mean = sum(abs_vals) / len(abs_vals)

    if mean == ZERO:
        return "one-off"

    if len(abs_vals) >= 2:
        sd = decimal_stdev(abs_vals)
        cv = sd / mean
    else:
        cv = ZERO

    if cv < Decimal("0.05") and regularity >= 0.8:
        return "fixed"

    if recent_amounts is not None:
        recent_active = [abs(a) for a in recent_amounts
                         if a != ZERO]
        if len(recent_active) >= 3:
            r_mean = sum(recent_active) / len(recent_active)
            if r_mean != ZERO:
                r_sd = decimal_stdev(recent_active)
                r_cv = r_sd / r_mean
                if r_cv < Decimal("0.05"):
                    return "fixed"

    if cv <= Decimal("0.30") and regularity >= 0.6:
        return "recurring-stable"
    if regularity >= 0.4:
        return "recurring-volatile"
    if regularity < 0.4:
        return "irregular"
    return "recurring-stable"


# ── Incomplete month detection ───────────────────────────────────────


def detect_incomplete_months(
    rows: list[dict[str, str]],
    all_months: set[str],
) -> set[str]:
    """Return months that appear incomplete.

    A month is incomplete if:
    - It is the latest month and the latest date is not the last day, or
    - Its total absolute postings are < 30% of the median month.
    """
    if not rows or not all_months:
        return set()

    monthly_totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    latest_date = ""

    for row in rows:
        date_str = row.get("date", "")
        month = date_str[:7]
        if month in all_months:
            amt = _parse_amount(row.get("amount", "0"))
            monthly_totals[month] += abs(amt)
        if date_str > latest_date:
            latest_date = date_str

    incomplete: set[str] = set()

    if latest_date:
        latest_month = latest_date[:7]
        day = int(latest_date[8:10]) if len(latest_date) >= 10 else 0
        if day < 28:
            incomplete.add(latest_month)
            logger.debug(
                "Incomplete month (latest date %s, day %d): %s",
                latest_date, day, latest_month,
            )

    totals = list(monthly_totals.values())
    if len(totals) >= 3:
        med = decimal_median(totals)
        threshold = med * Decimal("0.30")
        for month, total in monthly_totals.items():
            if total < threshold and month not in incomplete:
                incomplete.add(month)
                logger.debug(
                    "Incomplete month (low total $%s < 30%% of "
                    "median $%s): %s",
                    total, med, month,
                )

    return incomplete


# ── Forecast computation ─────────────────────────────────────────────


def compute_forecast_amount(
    classification: str,
    monthly_amounts: list[Decimal],
    recent_amounts: list[Decimal],
    *,
    account: str = "",
) -> Decimal:
    """Compute forecast amount based on account classification.

    - **fixed**: mode or most-recent-3 average
    - **recurring-stable**: 60% recent / 40% historical
      (income accounts use median to exclude bonus months)
    - **recurring-volatile**: median of active months
    - **irregular**: annual total / 12
    - **one-off**: zero
    """
    active = [a for a in monthly_amounts if a != ZERO]
    if not active:
        return ZERO

    if classification == "fixed":
        return _compute_fixed(active)
    if classification == "recurring-stable":
        if account.startswith("income:"):
            return _compute_volatile(active)
        return _compute_stable(active, recent_amounts)
    if classification == "recurring-volatile":
        return _compute_volatile(active)
    if classification == "irregular":
        return _compute_irregular(monthly_amounts)
    return ZERO


def _compute_fixed(active: list[Decimal]) -> Decimal:
    """Use modal amount if it covers >= 60% of occurrences."""
    counts: dict[Decimal, int] = defaultdict(int)
    for a in active:
        rounded = a.quantize(ONE_CENT, rounding=ROUND_HALF_UP)
        counts[rounded] += 1
    mode_val = max(counts, key=counts.get)  # type: ignore[arg-type]
    if counts[mode_val] / len(active) >= 0.6:
        return mode_val
    recent_3 = active[-3:] if len(active) >= 3 else active
    avg = sum(recent_3) / len(recent_3)
    return avg.quantize(ONE_CENT, rounding=ROUND_HALF_UP)


def _compute_stable(
    active: list[Decimal],
    recent: list[Decimal],
) -> Decimal:
    """60% recent average / 40% historical average."""
    hist_avg = sum(active) / len(active)
    if recent:
        recent_active = [a for a in recent if a != ZERO]
        if recent_active:
            rec_avg = sum(recent_active) / len(recent_active)
            blended = (
                Decimal("0.6") * rec_avg + Decimal("0.4") * hist_avg
            )
            return blended.quantize(
                ONE_CENT, rounding=ROUND_HALF_UP
            )
    return hist_avg.quantize(ONE_CENT, rounding=ROUND_HALF_UP)


def _compute_volatile(active: list[Decimal]) -> Decimal:
    """Median of active months (outlier-resistant)."""
    med = decimal_median(active)
    return med.quantize(ONE_CENT, rounding=ROUND_HALF_UP)


def _compute_irregular(all_amounts: list[Decimal]) -> Decimal:
    """Annual total / 12."""
    total = sum(a for a in all_amounts if a != ZERO)
    n_months = len(all_amounts) if all_amounts else 1
    annual = total * Decimal("12") / Decimal(str(n_months))
    monthly = annual / Decimal("12")
    return monthly.quantize(ONE_CENT, rounding=ROUND_HALF_UP)


# ── Analysis ─────────────────────────────────────────────────────────


def _run_hledger_register(
    journal_path: str,
) -> list[dict[str, str]]:
    """Run hledger register in CSV mode and return parsed rows."""
    cmd = [
        "hledger", "register",
        "-f", journal_path,
        "-O", "csv",
    ]
    logger.debug("Running: %s", " ".join(cmd))
    result = subprocess.run(
        cmd, capture_output=True, text=True, check=True,
    )
    reader = csv.DictReader(io.StringIO(result.stdout))
    return list(reader)


def _parse_amount(s: str) -> Decimal:
    """Parse an hledger amount string like '$-90.41'."""
    cleaned = s.replace("$", "").replace(",", "").strip()
    if not cleaned:
        return ZERO
    return Decimal(cleaned)


def _parse_budget_file(
    path: str,
) -> dict[str, Decimal]:
    """Parse a budget journal and return account -> amount map."""
    budget: dict[str, Decimal] = {}
    if not path or not os.path.isfile(path):
        return budget
    with open(path) as f:
        for line in f:
            line = line.strip()
            m = re.match(
                r"\(([^)]+)\)\s+\$?([-\d,.]+)", line,
            )
            if m:
                acct = m.group(1)
                amt = _parse_amount(m.group(2))
                budget[acct] = amt
    return budget


def analyze_recurring(
    journal_path: str,
    *,
    min_months: int = 3,
    min_regularity: float = 0.4,
    recent_months: int = 5,
    sinking_threshold: float = 200.0,
) -> list[RecurringAccount]:
    """Analyze a journal for recurring monthly account activity.

    Classifies each account by cost type and computes a forecast
    amount using the appropriate statistical method.  Excludes
    incomplete months from averages.
    """
    rows = _run_hledger_register(journal_path)

    acct_months: dict[str, dict[str, list[Decimal]]] = defaultdict(
        lambda: defaultdict(list),
    )
    acct_first_date: dict[str, str] = {}
    all_months: set[str] = set()

    for row in rows:
        acct = row["account"]
        if acct.startswith("assets:") or acct.startswith("equity:"):
            continue
        date_str = row["date"]
        month = date_str[:7]
        all_months.add(month)
        amt = _parse_amount(row["amount"])
        acct_months[acct][month].append(amt)
        if acct not in acct_first_date or date_str < acct_first_date[acct]:
            acct_first_date[acct] = date_str

    total_months = len(all_months)
    if total_months == 0:
        return []

    incomplete = detect_incomplete_months(rows, all_months)
    complete_months = sorted(all_months - incomplete)
    n_complete = len(complete_months)

    if n_complete == 0:
        complete_months = sorted(all_months)
        n_complete = len(complete_months)

    if recent_months > 0 and n_complete > recent_months:
        recent_month_set = set(complete_months[-recent_months:])
    else:
        recent_month_set = set(complete_months)

    results: list[RecurringAccount] = []

    for acct, months_data in acct_months.items():
        complete_data = {
            m: v for m, v in months_data.items()
            if m in complete_months
        }
        months_active = len(complete_data)

        regularity = months_active / n_complete if n_complete else 0.0

        monthly_amounts: list[Decimal] = []
        for m in complete_months:
            if m in complete_data:
                monthly_amounts.append(
                    sum(complete_data[m]),
                )
            else:
                monthly_amounts.append(ZERO)

        recent_amounts: list[Decimal] = []
        for m in sorted(recent_month_set):
            if m in complete_data:
                recent_amounts.append(sum(complete_data[m]))
            else:
                recent_amounts.append(ZERO)

        classification = classify_account(
            monthly_amounts, regularity,
            recent_amounts=recent_amounts,
        )

        if classification == "one-off":
            continue

        if acct.startswith("income:") and classification == "irregular":
            continue

        if (
            classification != "irregular"
            and months_active < min_months
        ):
            continue
        if (
            classification != "irregular"
            and regularity < min_regularity
        ):
            classification = "irregular"

        active_amounts = [a for a in monthly_amounts if a != ZERO]
        if not active_amounts:
            continue

        total_amount = sum(active_amounts)
        monthly_avg = (total_amount / months_active).quantize(
            ONE_CENT, rounding=ROUND_HALF_UP,
        )

        forecast_amt = compute_forecast_amount(
            classification, monthly_amounts, recent_amounts,
            account=acct,
        )

        if (
            classification == "irregular"
            and abs(forecast_amt) * 12
            < Decimal(str(sinking_threshold))
        ):
            continue

        abs_vals = [abs(a) for a in active_amounts]
        med = decimal_median(abs_vals).quantize(
            ONE_CENT, rounding=ROUND_HALF_UP,
        )

        if len(abs_vals) >= 2:
            sd = decimal_stdev(abs_vals).quantize(
                ONE_CENT, rounding=ROUND_HALF_UP,
            )
        else:
            sd = ZERO

        recent_active = [a for a in recent_amounts if a != ZERO]
        rec_avg = ZERO
        if recent_active:
            rec_avg = (
                sum(recent_active) / len(recent_active)
            ).quantize(ONE_CENT, rounding=ROUND_HALF_UP)

        total_postings = sum(len(v) for v in months_data.values())
        frequency = total_postings / months_active if months_active else 0.0

        section = _resolve_section(acct)

        results.append(
            RecurringAccount(
                account=acct,
                monthly_avg=monthly_avg,
                months_active=months_active,
                total_months=n_complete,
                total_postings=total_postings,
                frequency=frequency,
                classification=classification,
                monthly_amounts=monthly_amounts,
                recent_avg=rec_avg,
                median=med,
                std_dev=sd,
                forecast_amount=forecast_amt,
                section=section,
                first_date=acct_first_date.get(acct, ""),
            ),
        )

    results.sort(
        key=lambda r: (-abs(r.forecast_amount), r.account),
    )
    return results


# ── Sinking fund generation ──────────────────────────────────────────


def generate_sinking_fund(
    irregular: list[RecurringAccount],
) -> list[str]:
    """Generate sinking fund section lines for irregular accounts."""
    lines: list[str] = []
    if not irregular:
        return lines
    lines.append("")
    lines.append(
        "~ every month  sinking funds",
    )
    for ra in irregular:
        ann = abs(ra.forecast_amount) * 12
        since = ra.first_date or "unknown"
        comment = (
            f"  ; since {since},"
            f" annual ~${ann:.0f}, amortized"
        )
        lines.append(
            f"    ({ra.account})"
            f"{' ' * max(1, 50 - len(ra.account))}"
            f" {_format_amount(ra.forecast_amount)}"
            f"{comment}"
        )
    return lines


# ── Forecast generation ──────────────────────────────────────────────


def _format_amount(amount: Decimal) -> str:
    """Format a Decimal as a dollar amount string."""
    return f"${amount}"


def generate_forecast(
    recurring: list[RecurringAccount],
    *,
    bank_account: str = "assets:bank:checking",
    budget: dict[str, Decimal] | None = None,
    format_version: str = "v2",
) -> str:
    """Generate forecast journal content from recurring accounts.

    When *format_version* is ``'v1'``, produces the original flat
    grouped format.  ``'v2'`` (default) uses section-based grouping
    with classification comments and optional budget deltas.
    """
    if format_version == "v1":
        return _generate_v1(recurring, bank_account=bank_account)
    return _generate_v2(
        recurring,
        bank_account=bank_account,
        budget=budget or {},
    )


def _generate_v1(
    recurring: list[RecurringAccount],
    *,
    bank_account: str,
) -> str:
    """Original v1 format (flat averages, top-level grouping)."""
    lines: list[str] = []
    lines.append(
        ";; =============================="
        "=============================="
    )
    lines.append(
        ";; Forecast \u2014 Recurring Monthly Transactions"
    )
    lines.append(
        ";; =============================="
        "=============================="
    )
    lines.append(";;")
    lines.append(
        ";; Auto-generated from journal history"
        " by `hl forecast-generate`."
    )
    lines.append(
        ";; These periodic transactions enable"
        " hledger --forecast to"
    )
    lines.append(
        ";; project future cash flow based on"
        " observed recurring patterns."
    )
    lines.append(";;")
    lines.append(
        ";; Each ~ every month block represents"
        " a category of recurring"
    )
    lines.append(
        ";; spending/income.  Amounts are monthly"
        " averages from the"
    )
    lines.append(";; historical data.")
    lines.append(";;")

    groups = _group_by_top_level(recurring)
    order = ["income", "expenses", "transfers"]
    sorted_keys = [k for k in order if k in groups]
    sorted_keys += [
        k for k in sorted(groups) if k not in order
    ]

    grand_total = ZERO

    for top_level in sorted_keys:
        accounts = groups[top_level]
        accounts.sort(
            key=lambda r: (-abs(r.monthly_avg), r.account),
        )
        section_total = sum(ra.monthly_avg for ra in accounts)
        grand_total += section_total

        lines.append("")
        lines.append(
            ";; ------------------------------------------"
            "--------"
        )
        label = top_level.upper()
        amt_str = _format_amount(section_total)
        lines.append(
            f";; {label:<36s} {amt_str}/mo"
        )
        lines.append(
            ";; ------------------------------------------"
            "--------"
        )
        lines.append("")
        lines.append(f"~ every month  {top_level}")

        for ra in accounts:
            pct = f"{ra.regularity * 100:.0f}%"
            comment = (
                f"  ; {pct} of months, ~{ra.frequency:.1f}x/mo"
            )
            padding = max(1, 50 - len(ra.account))
            lines.append(
                f"    ({ra.account})"
                f"{' ' * padding}"
                f" {_format_amount(ra.monthly_avg)}"
                f"{comment}"
            )

    lines.append("")
    lines.append(
        ";; ------------------------------------------"
        "--------"
    )
    lines.append(
        f";; NET MONTHLY TOTAL:  {_format_amount(grand_total)}"
    )
    lines.append(
        ";; ------------------------------------------"
        "--------"
    )
    lines.append("")

    return "\n".join(lines) + "\n"


def _generate_v2(
    recurring: list[RecurringAccount],
    *,
    bank_account: str,
    budget: dict[str, Decimal],
) -> str:
    """V2 format: section-based, classified, with budget deltas."""
    lines: list[str] = []

    lines.append(
        ";; =============================="
        "=============================="
    )
    lines.append(
        ";; Forecast \u2014 Recurring Monthly"
        " Transactions (v2)"
    )
    lines.append(
        ";; =============================="
        "=============================="
    )
    lines.append(";;")
    lines.append(
        ";; Auto-generated by `hl forecast-generate`"
        " with account classification."
    )
    lines.append(
        ";; Fixed costs pinned to contractual"
        " amounts; volatile costs use"
    )
    lines.append(
        ";; median; stable costs use 60/40"
        " recent/historical weighting;"
    )
    lines.append(
        ";; irregular costs amortized as"
        " sinking funds."
    )
    lines.append(";;")

    sections: dict[str, list[RecurringAccount]] = defaultdict(
        list,
    )
    irregular: list[RecurringAccount] = []

    for ra in recurring:
        if ra.classification == "irregular":
            irregular.append(ra)
        else:
            sec = ra.section or _resolve_section(ra.account)
            sections[sec].append(ra)

    section_totals: dict[str, Decimal] = {}
    for sec_name in SECTION_ORDER:
        accts = sections.get(sec_name, [])
        if not accts and sec_name != "sinking funds":
            continue
        accts.sort(
            key=lambda r: (-abs(r.forecast_amount), r.account),
        )
        total = sum(ra.forecast_amount for ra in accts)
        section_totals[sec_name] = total

    if irregular:
        sink_total = sum(
            ra.forecast_amount for ra in irregular
        )
        section_totals["sinking funds"] = sink_total

    grand_expense = ZERO
    grand_income = ZERO
    grand_transfer = ZERO

    for sec_name in SECTION_ORDER:
        accts = sections.get(sec_name, [])
        if not accts and sec_name != "sinking funds":
            continue
        if sec_name == "sinking funds" and not irregular:
            continue

        total = section_totals.get(sec_name, ZERO)
        if sec_name == "income":
            grand_income += total
        elif sec_name == "transfers":
            grand_transfer += total
        else:
            grand_expense += total

        lines.append("")
        label = sec_name.upper()
        amt_display = f"${abs(total):,.0f}"
        if total < 0:
            amt_display = f"$-{abs(total):,.0f}"
        lines.append(
            ";; ------------------------------------------"
            "--------"
        )
        lines.append(
            f";; {label:<36s} {amt_display}/mo"
        )
        lines.append(
            ";; ------------------------------------------"
            "--------"
        )

        if sec_name == "sinking funds":
            sink_lines = generate_sinking_fund(irregular)
            lines.extend(sink_lines)
        else:
            lines.append("")
            lines.append(
                f"~ every month  {sec_name}"
            )
            for ra in accts:
                since = ra.first_date or "unknown"
                cls_tag = ra.classification
                comment = f"  ; since {since}, {cls_tag}"
                if budget and ra.account in budget:
                    bdg = budget[ra.account]
                    delta = ra.forecast_amount - bdg
                    if abs(delta) >= ONE_CENT:
                        sign = "+" if delta > 0 else ""
                        comment += (
                            f", budget ${bdg}"
                            f" ({sign}${delta})"
                        )
                padding = max(1, 50 - len(ra.account))
                lines.append(
                    f"    ({ra.account})"
                    f"{' ' * padding}"
                    f" {_format_amount(ra.forecast_amount)}"
                    f"{comment}"
                )

    lines.append("")
    lines.append(
        ";; =============================="
        "=============================="
    )
    lines.append(";; FORECAST SUMMARY")
    lines.append(
        ";; =============================="
        "=============================="
    )
    lines.append(";;")
    lines.append(
        f";;   Income .................. "
        f"{_format_amount(grand_income)}"
    )
    lines.append(";;")

    for sec_name in SECTION_ORDER:
        if sec_name in ("income", "transfers"):
            continue
        total = section_totals.get(sec_name)
        if total is None:
            continue
        pct = (
            (abs(total) / grand_expense * 100)
            if grand_expense else Decimal("0")
        )
        lines.append(
            f";;   {sec_name.title():<24s}"
            f" {_format_amount(total):>10s}"
            f"  ({pct:.1f}%)"
        )

    lines.append(
        f";;{'':>38s}------"
    )
    lines.append(
        f";;   TOTAL EXPENSES"
        f"{'':>17s}"
        f"{_format_amount(grand_expense)}"
    )
    lines.append(";;")

    if grand_transfer != ZERO:
        lines.append(
            f";;   Transfers (net) ......... "
            f"{_format_amount(grand_transfer)}"
        )
        lines.append(";;")

    net = grand_income + grand_expense + grand_transfer
    lines.append(
        f";;   Net monthly cash flow:   "
        f"{_format_amount(net)}"
    )

    if net < ZERO:
        lines.append(
            f";;   (surplus of ~"
            f"${abs(net):,.0f}/mo)"
        )
    elif net > ZERO:
        lines.append(
            f";;   (deficit of ~"
            f"${abs(net):,.0f}/mo)"
        )

    lines.append(";;")
    lines.append(
        ";; =============================="
        "=============================="
    )
    lines.append("")

    return "\n".join(lines) + "\n"


def _group_by_top_level(
    accounts: list[RecurringAccount],
) -> dict[str, list[RecurringAccount]]:
    """Group recurring accounts by their top-level category."""
    groups: dict[str, list[RecurringAccount]] = defaultdict(
        list,
    )
    for ra in accounts:
        parts = ra.account.split(":")
        top = parts[0] if parts else "other"
        groups[top].append(ra)
    return dict(groups)


# ── File output ──────────────────────────────────────────────────────


def write_forecast_file(
    path: str,
    content: str,
    *,
    dry_run: bool = False,
) -> None:
    """Write the forecast content to a file (atomic write)."""
    if dry_run:
        print(f"Would write forecast to: {path}")
        n_lines = content.count(chr(10))
        print(f"({len(content)} bytes, {n_lines} lines)")
        return

    def writer(f):
        f.write(content)

    write_atomic(path, writer)
    logger.info("Wrote forecast: %s", path)


# ── CLI ──────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl forecast-generate",
        description=(
            "Generate hledger forecast files from journal"
            " history."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl forecast-generate
              hl forecast-generate -f main.journal -o forecast.journal
              hl forecast-generate --min-months 6 --min-regularity 0.5
              hl forecast-generate --recent-months 5 --budget budget.journal
              hl forecast-generate --format v1  # original flat format
              hl forecast-generate --dry-run -o budget/forecast.journal
        """),
    )
    parser.add_argument(
        "-f", "--file",
        help="Path to the hledger journal file",
    )
    parser.add_argument(
        "-o", "--output",
        help="Output file path (default: stdout)",
    )
    parser.add_argument(
        "--min-months", type=int, default=3,
        help=(
            "Minimum months an account must appear in"
            " (default: 3)"
        ),
    )
    parser.add_argument(
        "--min-regularity", type=float, default=0.4,
        help=(
            "Minimum regularity ratio 0.0-1.0"
            " (default: 0.4)"
        ),
    )
    parser.add_argument(
        "--recent-months", type=int, default=5,
        help=(
            "Number of recent months for weighting"
            " (default: 5)"
        ),
    )
    parser.add_argument(
        "--sinking-threshold", type=float, default=200.0,
        help=(
            "Annual $ threshold for sinking fund"
            " (default: 200)"
        ),
    )
    parser.add_argument(
        "--budget",
        help="Budget journal file for delta comparison",
    )
    parser.add_argument(
        "--bank-account",
        default="assets:bank:checking",
        help=(
            "Bank account for balancing entries"
            " (default: assets:bank:checking)"
        ),
    )
    parser.add_argument(
        "--format", choices=["v1", "v2"], default="v2",
        dest="format_version",
        help="Output format version (default: v2)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Enable verbose logging",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help=(
            "Preview what would be written without"
            " modifying files"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    setup_logging(__name__, verbose=args.verbose)

    journal = resolve_journal(args.file)
    if not journal or not os.path.isfile(journal):
        print(
            f"Error: Journal file not found: {journal}",
            file=sys.stderr,
        )
        return 1

    logger.info("Analyzing journal: %s", journal)

    try:
        budget_data: dict[str, Decimal] = {}
        if args.budget:
            budget_data = _parse_budget_file(args.budget)
            if budget_data:
                logger.info(
                    "Loaded %d budget entries from %s",
                    len(budget_data), args.budget,
                )
            else:
                logger.warning(
                    "No budget entries found in %s",
                    args.budget,
                )

        try:
            recurring = analyze_recurring(
                journal,
                min_months=args.min_months,
                min_regularity=args.min_regularity,
                recent_months=args.recent_months,
                sinking_threshold=args.sinking_threshold,
            )
        except subprocess.CalledProcessError as exc:
            print(
                f"Error: hledger command failed: {exc.stderr}",
                file=sys.stderr,
            )
            return 1
        except FileNotFoundError:
            print(
                "Error: hledger not found. Is it installed?",
                file=sys.stderr,
            )
            return 1

        if not recurring:
            print(
                "No recurring accounts found with the"
                " given thresholds.",
                file=sys.stderr,
            )
            return 0

        content = generate_forecast(
            recurring,
            bank_account=args.bank_account,
            budget=budget_data if budget_data else None,
            format_version=args.format_version,
        )

        if args.output:
            write_forecast_file(
                args.output, content, dry_run=args.dry_run,
            )
            if not args.dry_run:
                n_accts = len(recurring)
                print(
                    f"Wrote {n_accts} recurring accounts"
                    f" to {args.output}",
                )
        else:
            sys.stdout.write(content)

        if args.verbose:
            _print_verbose_summary(recurring)

        return 0
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130


def _print_verbose_summary(
    recurring: list[RecurringAccount],
) -> None:
    """Print classification summary to stderr."""
    print(
        f"\nSummary: {len(recurring)} recurring accounts",
        file=sys.stderr,
    )
    by_class: dict[str, int] = defaultdict(int)
    for ra in recurring:
        by_class[ra.classification] += 1
    for cls, count in sorted(by_class.items()):
        print(f"  {cls}: {count}", file=sys.stderr)

    print("", file=sys.stderr)
    for ra in recurring[:15]:
        amt = _format_amount(ra.forecast_amount)
        print(
            f"  {ra.account:<50s} {amt:>10s}/mo"
            f"  [{ra.classification}]"
            f"  ({ra.regularity*100:.0f}% reg)",
            file=sys.stderr,
        )
    if len(recurring) > 15:
        print(
            f"  ... and {len(recurring) - 15} more",
            file=sys.stderr,
        )


if __name__ == "__main__":
    sys.exit(main())
