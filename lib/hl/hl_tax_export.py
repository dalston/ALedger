"""Tax-time export bundle: aggregate Schedule A and 1099 data per year.

Computes per-payee totals from journal transactions for:

- Charitable giving (``expenses:giving:*``) → Schedule A line 11/12.
- Medical expenses (``expenses:health:*``) → Schedule A line 1.
- Interest income (``income:interest`` and children).
- 1099-NEC candidates: payees that received ≥ ``threshold`` (default
  $600) in any of the configured account prefixes (default
  ``expenses:contractor`` and ``expenses:legal``).

This module is pure compute — see :mod:`hl.hl_tax_render` for output.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Sequence

ZERO = Decimal("0")

# Account prefixes considered for each section.
GIVING_PREFIX = "expenses:giving"
MEDICAL_PREFIX = "expenses:health"
INTEREST_PREFIX = "income:interest"
DEFAULT_1099_ACCOUNTS: tuple[str, ...] = (
    "expenses:contractor",
    "expenses:legal",
)
DEFAULT_THRESHOLD_1099 = Decimal("600")

__all__ = [
    "PayeeAggregate",
    "TaxBundle",
    "build_tax_bundle",
    "DEFAULT_1099_ACCOUNTS",
    "DEFAULT_THRESHOLD_1099",
    "GIVING_PREFIX",
    "MEDICAL_PREFIX",
    "INTEREST_PREFIX",
]


@dataclass
class PayeeAggregate:
    """A single payee's totals within an account category."""

    payee: str
    total: Decimal = ZERO
    count: int = 0
    txn_dates: list[str] = field(default_factory=list)
    accounts: set[str] = field(default_factory=set)
    receipts: list[str] = field(default_factory=list)


@dataclass
class TaxBundle:
    """Computed tax-time export bundle for a single year."""

    year: int
    charity: list[PayeeAggregate] = field(default_factory=list)
    medical: list[PayeeAggregate] = field(default_factory=list)
    interest_income: Decimal = ZERO
    interest_by_payee: list[PayeeAggregate] = field(default_factory=list)
    candidates_1099: list[PayeeAggregate] = field(default_factory=list)
    receipts: list[tuple[str, str, str]] = field(default_factory=list)
    threshold_1099: Decimal = DEFAULT_THRESHOLD_1099
    accounts_1099: tuple[str, ...] = DEFAULT_1099_ACCOUNTS

    @property
    def charity_total(self) -> Decimal:
        return sum((p.total for p in self.charity), start=ZERO)

    @property
    def medical_total(self) -> Decimal:
        return sum((p.total for p in self.medical), start=ZERO)

    @property
    def candidates_1099_total(self) -> Decimal:
        return sum((p.total for p in self.candidates_1099), start=ZERO)


def _normalize_payee(description: str) -> str:
    """Collapse whitespace in a transaction description."""
    return " ".join((description or "").split())


def _account_matches(account: str, prefixes: Sequence[str]) -> bool:
    for prefix in prefixes:
        if account == prefix or account.startswith(prefix + ":"):
            return True
    return False


def _aggregate_postings(
    transactions: Iterable,
    year: int,
    prefixes: Sequence[str],
) -> dict[str, PayeeAggregate]:
    """Sum postings whose account matches any prefix, grouped by payee."""
    year_str = f"{year:04d}-"
    out: dict[str, PayeeAggregate] = {}
    for txn in transactions:
        if not txn.date.startswith(year_str):
            continue
        payee = _normalize_payee(txn.description)
        receipt = (txn.tags or {}).get("receipt", "") if txn.tags else ""
        for posting in txn.postings:
            if not _account_matches(posting.account, prefixes):
                continue
            amt = abs(posting.numeric_amount)
            if amt == ZERO:
                continue
            agg = out.get(payee)
            if agg is None:
                agg = PayeeAggregate(payee=payee)
                out[payee] = agg
            agg.total += amt
            agg.count += 1
            agg.txn_dates.append(txn.date)
            agg.accounts.add(posting.account)
            if receipt and receipt not in agg.receipts:
                agg.receipts.append(receipt)
    return out


def _sorted_aggregates(
    by_payee: dict[str, PayeeAggregate],
) -> list[PayeeAggregate]:
    return sorted(
        by_payee.values(),
        key=lambda a: (-a.total, a.payee),
    )


def build_tax_bundle(
    transactions: Iterable,
    year: int,
    *,
    accounts_1099: Sequence[str] | None = None,
    threshold: Decimal | None = None,
) -> TaxBundle:
    """Build a :class:`TaxBundle` from *transactions* for *year*.

    *accounts_1099* defaults to :data:`DEFAULT_1099_ACCOUNTS` and
    *threshold* defaults to :data:`DEFAULT_THRESHOLD_1099` ($600).
    """
    accts_1099 = tuple(accounts_1099) if accounts_1099 else DEFAULT_1099_ACCOUNTS
    thresh = threshold if threshold is not None else DEFAULT_THRESHOLD_1099

    txns = list(transactions)
    bundle = TaxBundle(
        year=year,
        threshold_1099=thresh,
        accounts_1099=accts_1099,
    )

    bundle.charity = _sorted_aggregates(
        _aggregate_postings(txns, year, [GIVING_PREFIX]),
    )
    bundle.medical = _sorted_aggregates(
        _aggregate_postings(txns, year, [MEDICAL_PREFIX]),
    )

    interest_map = _aggregate_postings(txns, year, [INTEREST_PREFIX])
    bundle.interest_by_payee = _sorted_aggregates(interest_map)
    bundle.interest_income = sum(
        (a.total for a in interest_map.values()), start=ZERO,
    )

    candidates_map = _aggregate_postings(txns, year, list(accts_1099))
    bundle.candidates_1099 = [
        a for a in _sorted_aggregates(candidates_map) if a.total >= thresh
    ]

    # Collect receipt references across all sections (deduped, ordered).
    receipts: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    sections: list[tuple[str, list[PayeeAggregate]]] = [
        ("charity", bundle.charity),
        ("medical", bundle.medical),
        ("interest", bundle.interest_by_payee),
        ("1099", bundle.candidates_1099),
    ]
    for section, aggs in sections:
        for agg in aggs:
            for receipt in agg.receipts:
                key = f"{section}:{agg.payee}:{receipt}"
                if key in seen:
                    continue
                seen.add(key)
                receipts.append((section, agg.payee, receipt))
    bundle.receipts = receipts
    return bundle


def aggregate_to_rows(aggregates: Sequence[PayeeAggregate]) -> list[dict]:
    """Convert aggregates to plain dicts suitable for CSV writing."""
    rows: list[dict] = []
    for agg in aggregates:
        first = min(agg.txn_dates) if agg.txn_dates else ""
        last = max(agg.txn_dates) if agg.txn_dates else ""
        rows.append(
            {
                "payee": agg.payee,
                "total": f"{agg.total:.2f}",
                "count": str(agg.count),
                "first_date": first,
                "last_date": last,
                "accounts": ";".join(sorted(agg.accounts)),
                "receipts": ";".join(agg.receipts),
            }
        )
    return rows
