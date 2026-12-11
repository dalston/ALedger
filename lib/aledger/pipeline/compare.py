"""pipeline.compare — fingerprints, dedupe, overlap, journal-diff.

Purpose: compare transactions from any source (journal, bank CSV,
OFX) on one identity: (date, amount, normalised description).
Inputs: journal Transactions or Entry lists. Outputs: Entry lists /
JSON-ready dicts. Amounts are Decimal, never float.
Invariants:
  - Comparisons are multiset-aware: two identical purchases on one
    day are two entries, and matching consumes one copy at a time.
  - Normalisation is for identity only; stored descriptions are
    never rewritten by this module.
  - A journal entry's amount is its bank posting (see
    entries_from_transactions); statement amounts keep bank sign.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from ..journal import Transaction

__all__ = ["Entry", "normalize_description", "fingerprint", "entry_dict",
           "entries_from_transactions", "multiset_diff",
           "dedupe_transactions", "dedupe_report", "overlap_report",
           "journal_diff_report", "summary_line", "section_lines"]

# Leading bank-noise phrases stripped for identity (longest first).
_NOISE_PREFIXES = (
    "DEBIT CARD PURCHASE", "RECURRING PAYMENT", "ONLINE PAYMENT",
    "POS PURCHASE", "POS DEBIT", "VISA PURCHASE", "VISA DEBIT",
    "ACH CREDIT", "ACH DEBIT", "CHECKCARD", "BILL PAY",
    "PURCHASE", "WITHDRAWAL", "DEPOSIT", "DEBIT", "CREDIT", "ACH",
)


@dataclass(frozen=True)
class Entry:
    """One comparable transaction: date + signed amount + description."""
    date: date
    description: str
    amount: Decimal


def normalize_description(description: str) -> str:
    """Identity form of a description.

    Uppercase, punctuation to spaces, bank-noise prefixes stripped,
    store/reference numbers dropped (pure-digit tokens of 3+ chars,
    mixed alphanumeric tokens with 2+ digits). 'POS DEBIT WALMART
    SUPERCENTER #4521' and 'Walmart Supercenter' both normalise to
    'WALMART SUPERCENTER'.
    """
    text = re.sub(r"[^A-Z0-9]+", " ", (description or "").upper())
    text = " ".join(text.split())
    for prefix in _NOISE_PREFIXES:
        if text.startswith(prefix + " ") and len(text) > len(prefix) + 1:
            text = text[len(prefix) + 1:]
            break
    kept = []
    for token in text.split():
        if token.isdigit() and len(token) >= 3:
            continue  # store / reference number
        if len(token) >= 6 and sum(c.isdigit() for c in token) >= 2:
            continue  # reference code, e.g. AB12CD34
        kept.append(token)
    return " ".join(kept) or text


def fingerprint(entry: Entry) -> tuple[date, Decimal, str]:
    """Transaction identity: date + amount + normalised description."""
    return (entry.date, entry.amount,
            normalize_description(entry.description))


def entry_dict(entry: Entry) -> dict:
    return {"date": entry.date.isoformat(),
            "description": entry.description,
            "amount": str(entry.amount)}


def _txn_amount(txn: "Transaction", bank_account: str | None
                ) -> Decimal | None:
    """Amount identifying a journal transaction, or None to skip it.

    With `bank_account`: the sum of that account's postings (None
    when the transaction does not touch it). Without: the sum of
    assets:bank:* postings, else the first posting with an amount.
    """
    if bank_account is not None:
        amounts = [p.money.amount for p in txn.postings
                   if p.account == bank_account and p.money is not None]
        return sum(amounts, Decimal(0)) if amounts else None
    bank = [p.money.amount for p in txn.postings
            if p.account.startswith("assets:bank:")
            and p.money is not None]
    if bank:
        return sum(bank, Decimal(0))
    for p in txn.postings:
        if p.money is not None:
            return p.money.amount
    return None


def entries_from_transactions(
        transactions: Iterable["Transaction"],
        bank_account: str | None = None) -> list[Entry]:
    """Journal transactions as comparable entries (order preserved)."""
    out = []
    for txn in transactions:
        amount = _txn_amount(txn, bank_account)
        if amount is not None:
            out.append(Entry(txn.date, txn.description, amount))
    return out


def multiset_diff(a: list[Entry], b: list[Entry]
                  ) -> tuple[list[Entry], list[Entry], list[Entry]]:
    """(common, only_a, only_b) by fingerprint, consuming copies.

    `common` carries a's copy of each matched entry; only_a/only_b
    keep their source order.
    """
    remaining = Counter(fingerprint(e) for e in b)
    common, only_a = [], []
    for entry in a:
        key = fingerprint(entry)
        if remaining[key] > 0:
            remaining[key] -= 1
            common.append(entry)
        else:
            only_a.append(entry)
    only_b = []
    for entry in b:
        key = fingerprint(entry)
        if remaining[key] > 0:
            remaining[key] -= 1
            only_b.append(entry)
    return common, only_a, only_b


def dedupe_transactions(transactions: list["Transaction"]
                        ) -> tuple[list["Transaction"],
                                   list["Transaction"]]:
    """(kept, duplicates): first copy of each fingerprint wins."""
    seen: set = set()
    kept, duplicates = [], []
    for txn in transactions:
        entries = entries_from_transactions([txn])
        key = fingerprint(entries[0]) if entries else None
        if key is not None and key in seen:
            duplicates.append(txn)
            continue
        if key is not None:
            seen.add(key)
        kept.append(txn)
    return kept, duplicates


def dedupe_report(transactions: list["Transaction"]) -> dict:
    kept, duplicates = dedupe_transactions(transactions)
    return {"total": len(transactions), "kept": len(kept),
            "duplicate_count": len(duplicates),
            "duplicates": [entry_dict(e) for e in
                           entries_from_transactions(duplicates)]}


def _date_range(entries: list[Entry]) -> dict | None:
    if not entries:
        return None
    dates = [e.date for e in entries]
    return {"from": min(dates).isoformat(), "to": max(dates).isoformat()}


def overlap_report(a: list[Entry], b: list[Entry]) -> dict:
    """How two entry sets overlap: common / only-a / only-b + ranges."""
    common, only_a, only_b = multiset_diff(a, b)
    a_range, b_range = _date_range(a), _date_range(b)
    window = None
    if a_range and b_range:
        start = max(a_range["from"], b_range["from"])
        end = min(a_range["to"], b_range["to"])
        if start <= end:
            window = {"from": start, "to": end}
    return {"a_count": len(a), "b_count": len(b),
            "common_count": len(common),
            "only_a_count": len(only_a), "only_b_count": len(only_b),
            "a_range": a_range, "b_range": b_range,
            "overlap_range": window,
            "common": [entry_dict(e) for e in common],
            "only_a": [entry_dict(e) for e in only_a],
            "only_b": [entry_dict(e) for e in only_b]}


def journal_diff_report(a: list["Transaction"],
                        b: list["Transaction"]) -> dict:
    """Diff journal a -> journal b: added (in b), removed (in a)."""
    common, removed, added = multiset_diff(
        entries_from_transactions(a), entries_from_transactions(b))
    return {"a_count": len(a), "b_count": len(b),
            "common_count": len(common),
            "added_count": len(added), "removed_count": len(removed),
            "added": [entry_dict(e) for e in added],
            "removed": [entry_dict(e) for e in removed]}


def summary_line(report: dict, spec: str) -> str:
    """'label: value  ...' from a spec of space-separated tokens:
    'matched' reads report['matched_count']; 'only_other=b_count'
    reads report['b_count'] under the label 'only other'."""
    parts = []
    for token in spec.split():
        label, eq, key = token.partition("=")
        parts.append(f"{label.replace('_', ' ')}: "
                     f"{report[key if eq else label + '_count']}")
    return "  ".join(parts)


def section_lines(title: str, entries: list[dict]) -> list[str]:
    """Titled entry list lines for human (non-JSON) reports."""
    return [f"{title} ({len(entries)}):"] + [
        f"  {e['date']} {e['amount']:>12}  {e['description']}"
        for e in entries]
