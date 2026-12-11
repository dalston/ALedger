"""anomaly — heuristic anomaly detection. No LLM, no network.

Purpose: flag transactions worth a human look, deterministically.
Detectors (all pure functions of the journal):
  - outlier: per (account, commodity) with >= MIN_HISTORY entries,
    modified z-score 0.6745*(x-median)/MAD > 3.5 AND x >= 1.5*median
    (the ratio guard stops a tiny MAD flagging trivial amounts).
    High side only; refunds/credits are not spend entries at all.
  - duplicate: same merchant + amount + commodity within
    DUPLICATE_WINDOW_DAYS of an earlier charge (later one flagged).
  - new-merchant-large: first-ever charge from a merchant at or
    above --large-amount (default 500, per commodity unit).
  - round-number (opt-in, --include-round): amount >= 200 and an
    exact multiple of 100. Noisy (rent, transfers) — off by default.
Inputs: organization journal (or --journal FILE).
Outputs: human list or --json; amounts are Decimal strings.
Invariants:
  - Decimal arithmetic throughout (median/MAD included); no float.
  - Findings are a report, not a failure: exit 0. --strict exits 1
    when any high-severity finding exists (for scripts/cron).
  - Descriptions appear only in local output, never in logs.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..core.errors import AledgerError, guard, set_verbose
from ..journal import Transaction
from .data import Entry, add_journal_arguments, load_transactions, \
    spend_entries

__all__ = ["Anomaly", "detect_anomalies", "main",
           "MIN_HISTORY", "DUPLICATE_WINDOW_DAYS", "DEFAULT_LARGE"]

MIN_HISTORY = 5
DUPLICATE_WINDOW_DAYS = 3
DEFAULT_LARGE = Decimal("500")
_Z_LIMIT = Decimal("3.5")
_RATIO_GUARD = Decimal("1.5")
_SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3}


@dataclass(frozen=True)
class Anomaly:
    kind: str       # outlier | duplicate | new-merchant-large | round-number
    severity: str   # info | low | medium | high
    date: date
    description: str
    account: str
    amount: Decimal
    commodity: str
    detail: str

    def to_dict(self) -> dict:
        return {"kind": self.kind, "severity": self.severity,
                "date": self.date.isoformat(),
                "description": self.description,
                "account": self.account, "amount": str(self.amount),
                "commodity": self.commodity, "detail": self.detail}


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def _outliers(entries: list[Entry]) -> list[Anomaly]:
    by_account: dict[tuple[str, str], list[Entry]] = defaultdict(list)
    for e in entries:
        by_account[(e.account, e.commodity)].append(e)
    out: list[Anomaly] = []
    for (account, _commodity), group in sorted(by_account.items()):
        if len(group) < MIN_HISTORY:
            continue
        amounts = [e.amount for e in group]
        med = _median(amounts)
        mad = _median([abs(a - med) for a in amounts])
        if mad == 0 or med <= 0:
            continue  # no spread to judge against; duplicates cover it
        for e in group:
            z = Decimal("0.6745") * (e.amount - med) / mad
            if z > _Z_LIMIT and e.amount >= med * _RATIO_GUARD:
                out.append(Anomaly(
                    "outlier", "high" if z > 7 else "medium",
                    e.date, e.description, account, e.amount,
                    e.commodity,
                    f"{e.amount} vs median {med} for {account} "
                    f"(modified z {z:.1f}, n={len(group)})"))
    return out


def _duplicates(entries: list[Entry]) -> list[Anomaly]:
    seen: dict[tuple[str, Decimal, str], Entry] = {}
    out: list[Anomaly] = []
    for e in entries:  # date order
        key = (e.merchant, e.amount, e.commodity)
        prior = seen.get(key)
        if prior is not None and \
                (e.date - prior.date).days <= DUPLICATE_WINDOW_DAYS:
            out.append(Anomaly(
                "duplicate", "high", e.date, e.description, e.account,
                e.amount, e.commodity,
                f"same merchant+amount as {prior.date.isoformat()} "
                f"({(e.date - prior.date).days} day(s) earlier)"))
        else:
            seen[key] = e
    return out


def _new_merchant_large(entries: list[Entry],
                        large: Decimal) -> list[Anomaly]:
    seen: set[str] = set()
    out: list[Anomaly] = []
    for e in entries:  # date order: first sighting is the first charge
        if e.merchant not in seen:
            seen.add(e.merchant)
            if e.amount >= large:
                out.append(Anomaly(
                    "new-merchant-large", "medium", e.date,
                    e.description, e.account, e.amount, e.commodity,
                    f"first charge from this merchant, "
                    f">= {large} {e.commodity}"))
    return out


def _round_numbers(entries: list[Entry]) -> list[Anomaly]:
    return [Anomaly("round-number", "info", e.date, e.description,
                    e.account, e.amount, e.commodity,
                    "exact multiple of 100 (opt-in heuristic)")
            for e in entries
            if e.amount >= 200 and e.amount % 100 == 0]


def detect_anomalies(txns: list[Transaction],
                     large_amount: Decimal = DEFAULT_LARGE,
                     include_round: bool = False) -> list[Anomaly]:
    """All detectors over spend entries, severity-then-date order."""
    entries = spend_entries(txns)
    found = (_outliers(entries) + _duplicates(entries)
             + _new_merchant_large(entries, large_amount))
    if include_round:
        found += _round_numbers(entries)
    return sorted(found, key=lambda a: (-_SEVERITY_RANK[a.severity],
                                        a.date, a.description))


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aledger anomaly",
        description="Heuristic anomaly detection over the journal "
                    "(outliers, duplicates, new large merchants). "
                    "No LLM, no network.")
    p.add_argument("--large-amount", default=str(DEFAULT_LARGE),
                   help="new-merchant threshold (default 500)")
    p.add_argument("--include-round", action="store_true",
                   help="also flag round numbers (>=200, multiple of "
                        "100); noisy, off by default")
    p.add_argument("--min-severity", default="info",
                   choices=sorted(_SEVERITY_RANK, key=_SEVERITY_RANK.get),
                   help="only report this severity and above")
    p.add_argument("--strict", action="store_true",
                   help="exit 1 if any high-severity finding exists")
    p.add_argument("--json", action="store_true",
                   help="JSON output; amounts are Decimal strings")
    p.add_argument("--verbose", action="store_true")
    add_journal_arguments(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger anomaly` / `aledger ai anomaly`."""
    from ..core.errors import extract_verbose
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    try:
        large = Decimal(args.large_amount)
    except Exception as exc:
        raise AledgerError(
            "bad-input",
            f"invalid --large-amount {args.large_amount!r}") from exc
    txns, organization, _path = load_transactions(args)
    found = [a for a in detect_anomalies(
        txns, large_amount=large, include_round=args.include_round)
        if _SEVERITY_RANK[a.severity]
        >= _SEVERITY_RANK[args.min_severity]]
    if args.json:
        print(json.dumps({
            "organization": organization,
            "count": len(found),
            "anomalies": [a.to_dict() for a in found],
        }, indent=2))
    elif not found:
        print("No anomalies found.")
    else:
        for a in found:
            print(f"{a.date.isoformat()}  [{a.severity}] {a.kind}: "
                  f"{a.description}  {a.amount} {a.commodity}  "
                  f"({a.account})")
            print(f"    {a.detail}")
        print(f"{len(found)} anomal{'y' if len(found) == 1 else 'ies'}"
              f" found.")
    if args.strict and any(a.severity == "high" for a in found):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
