"""pipeline — import pipeline: reconcile, dedupe, overlap, merge,
preprocess, latest, journal-diff, rules-diff, OFX/QFX import.

Purpose: compare and combine journals and bank statements on one
transaction identity (date + amount + normalised description).
Layout: ofx.py (OFX/QFX parser), compare.py (fingerprints, dedupe,
overlap, journal-diff), ops.py (merge, latest, preprocess,
rules-diff, reconcile, journal writes), cli.py (`aledger pipeline
...`, main(argv) -> int; read-only by default, writes need
--write/--out plus --yes, backup + atomic + re-parse).
Invariants: Decimal amounts only; multiset-aware matching; no
financial data in errors/logs; directives are never silently
dropped by a journal rewrite.
"""
from __future__ import annotations

from .compare import (Entry, dedupe_report, dedupe_transactions,
                      entries_from_transactions, fingerprint,
                      journal_diff_report, normalize_description,
                      overlap_report)
from .ofx import OfxError, OfxTransaction, parse_ofx, parse_ofx_file
from .ops import (clean_description, latest_report, merge_journals,
                  ofx_import_plan, preprocess_csv, reconcile_report,
                  rules_diff_report)

__all__ = [
    "Entry", "normalize_description", "fingerprint",
    "entries_from_transactions", "dedupe_transactions", "dedupe_report",
    "overlap_report", "journal_diff_report",
    "OfxTransaction", "OfxError", "parse_ofx", "parse_ofx_file",
    "reconcile_report", "merge_journals", "latest_report",
    "clean_description", "preprocess_csv", "rules_diff_report",
    "ofx_import_plan",
]
