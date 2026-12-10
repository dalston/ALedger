"""hl_reconcile_manual -- policy module for auto-reconciling imported CSV
rows against pre-existing manual journal entries.

When users add transactions by hand (with ``; manual:true, note:VALUE``
markers), and later import the bank CSV that covers the same period, we
need to decide whether to:

* ``replace`` — drop the manual entry and keep the imported one (with the
  manual ``note:`` preserved as ``imported-from-manual``)
* ``keep`` — keep the manual entry and skip the imported row
* ``prompt`` — defer to the user

This module provides the pure decision logic.  It does not touch files;
the import pipeline (step 1.2) wires it up.

Match window:

* date within ±3 days
* amount within ±$0.01 (signs may differ — bank vs ledger conventions)
* description fuzzy similarity ≥ 0.80 using a token-set ratio computed
  with stdlib :mod:`difflib` (no rapidfuzz dependency)

The output :class:`ReconcileResult` carries everything the caller needs
to apply the decision, including a ready-to-append comment string that
preserves the manual ``note:`` tag.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date as _date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from enum import Enum
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

__all__ = [
    "ReconcileAction",
    "ReconcileResult",
    "reconcile_manual_overlap",
    "token_set_ratio",
    "build_merged_comment",
    "DATE_WINDOW_DAYS",
    "FUZZ_THRESHOLD",
]


_CENT = Decimal("0.01")
DATE_WINDOW_DAYS = 3
FUZZ_THRESHOLD = 0.80


class ReconcileAction(str, Enum):
    """Outcome of reconciling a CSV row against a manual journal txn."""

    REPLACE = "replace"
    KEEP = "keep"
    PROMPT = "prompt"
    NO_MATCH = "no_match"
    OUTSIDE_WINDOW = "outside_window"


@dataclass
class ReconcileResult:
    """Decision and supporting evidence for one (txn, csv_row) pair."""

    action: ReconcileAction
    journal_txn: Any = None
    csv_row: Any = None
    confidence: float = 0.0
    match_type: str = ""          # "exact" | "fuzzy" | ""
    note_to_preserve: str = ""
    merged_comment: str = ""


# ── Fuzzy matching ────────────────────────────────────────────────────


_TOKEN_RE = re.compile(r"\w+")


def _tokenize(text: str) -> set[str]:
    if not text:
        return set()
    return set(_TOKEN_RE.findall(text.lower()))


def token_set_ratio(a: str, b: str) -> float:
    """Stdlib analogue of ``rapidfuzz.fuzz.token_set_ratio``.

    Returns a similarity in ``[0.0, 1.0]``.  Mirrors rapidfuzz semantics:
    tokens are split, intersected, and three SequenceMatcher ratios are
    computed over the intersection, intersection+diff_a, and
    intersection+diff_b strings.  The maximum is returned.
    """
    ta, tb = _tokenize(a), _tokenize(b)
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    inter = ta & tb
    diff_a = ta - tb
    diff_b = tb - ta
    s_inter = " ".join(sorted(inter))
    s_a = (s_inter + " " + " ".join(sorted(diff_a))).strip()
    s_b = (s_inter + " " + " ".join(sorted(diff_b))).strip()
    if not s_inter:
        # No shared tokens — fall back to a plain ratio so close
        # variants ("Walmart" vs "Wal-Mart" tokenized identically would
        # not reach here; this guards genuinely disjoint sets).
        return SequenceMatcher(None, s_a, s_b).ratio()
    r1 = SequenceMatcher(None, s_inter, s_a).ratio()
    r2 = SequenceMatcher(None, s_inter, s_b).ratio()
    r3 = SequenceMatcher(None, s_a, s_b).ratio()
    return max(r1, r2, r3)


# ── Field accessors (duck-typed for CsvRecord and CsvRow) ─────────────


def _date_iso(value: str) -> Optional[_date]:
    if not value:
        return None
    try:
        return _date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _amount_decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        cleaned = str(value).replace("$", "").replace(",", "").strip()
        if not cleaned:
            return None
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


def _csv_row_amount(csv_row: Any) -> Optional[Decimal]:
    raw = getattr(csv_row, "clean_amount", None)
    if raw in (None, ""):
        raw = getattr(csv_row, "amount", "")
    return _amount_decimal(raw)


def _csv_row_date(csv_row: Any) -> Optional[_date]:
    iso = getattr(csv_row, "date_iso", None)
    parsed = _date_iso(iso) if iso else None
    if parsed is not None:
        return parsed
    raw = getattr(csv_row, "date", "") or ""
    parsed = _date_iso(raw)
    if parsed is not None:
        return parsed
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$", raw)
    if m:
        try:
            return _date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def _csv_row_desc(csv_row: Any) -> str:
    desc = getattr(csv_row, "clean_description", None)
    if desc:
        return desc
    return getattr(csv_row, "description", "") or ""


def _txn_desc(journal_txn: Any) -> str:
    desc = getattr(journal_txn, "normalized_desc", None)
    if desc:
        return desc
    return getattr(journal_txn, "description", "") or ""


def _within_amount(csv_amt: Decimal, journal_amts: Iterable[Any]) -> bool:
    for raw in journal_amts:
        ja = _amount_decimal(raw)
        if ja is None:
            continue
        if abs(csv_amt - ja) < _CENT or abs(csv_amt + ja) < _CENT:
            return True
    return False


# ── Public API ────────────────────────────────────────────────────────


def build_merged_comment(manual_note: str) -> str:
    """Build the comment to append to an imported transaction that
    replaces a manual entry.  Preserves the manual ``note:`` tag.
    """
    note = (manual_note or "").strip()
    if note:
        return f"; note:{note} imported-from-manual"
    return "; imported-from-manual"


def reconcile_manual_overlap(
    journal_txn: Any,
    csv_row: Any,
    policy: str,
) -> ReconcileResult:
    """Decide what to do with a CSV row that may match a manual journal
    transaction.

    Parameters
    ----------
    journal_txn:
        A :class:`hl.hl_overlap.JournalTxn`-shaped object.  Must expose
        ``date`` (ISO ``YYYY-MM-DD``), ``amounts`` (iterable of strings),
        ``is_manual`` (bool), ``manual_note`` (str), and either
        ``normalized_desc`` or ``description``.
    csv_row:
        A :class:`hl.hl_overlap.CsvRecord` or :class:`hl.hl_preprocess.CsvRow`
        shaped object.  Must expose a date, an amount, and a description.
    policy:
        ``"replace"``, ``"keep"``, or ``"prompt"``.  Any other value is
        treated as ``"prompt"``.

    Returns
    -------
    ReconcileResult
        ``action`` of ``REPLACE``/``KEEP``/``PROMPT`` indicates a real
        match within the window; ``OUTSIDE_WINDOW`` indicates the date
        was too far apart; ``NO_MATCH`` indicates amount or description
        did not pass.
    """
    if not getattr(journal_txn, "is_manual", False):
        return ReconcileResult(action=ReconcileAction.NO_MATCH)

    j_date = _date_iso(getattr(journal_txn, "date", "") or "")
    c_date = _csv_row_date(csv_row)
    if j_date is None or c_date is None:
        return ReconcileResult(action=ReconcileAction.NO_MATCH)
    if abs((j_date - c_date).days) > DATE_WINDOW_DAYS:
        return ReconcileResult(action=ReconcileAction.OUTSIDE_WINDOW)

    c_amt = _csv_row_amount(csv_row)
    if c_amt is None:
        return ReconcileResult(action=ReconcileAction.NO_MATCH)
    if not _within_amount(c_amt, getattr(journal_txn, "amounts", []) or []):
        return ReconcileResult(action=ReconcileAction.NO_MATCH)

    sim = token_set_ratio(_csv_row_desc(csv_row), _txn_desc(journal_txn))
    if sim < FUZZ_THRESHOLD:
        return ReconcileResult(
            action=ReconcileAction.NO_MATCH,
            confidence=sim,
        )

    match_type = "exact" if sim >= 0.95 else "fuzzy"
    note = getattr(journal_txn, "manual_note", "") or ""
    merged = build_merged_comment(note)

    if policy == "replace":
        action = ReconcileAction.REPLACE
    elif policy == "keep":
        action = ReconcileAction.KEEP
    else:
        action = ReconcileAction.PROMPT

    return ReconcileResult(
        action=action,
        journal_txn=journal_txn,
        csv_row=csv_row,
        confidence=sim,
        match_type=match_type,
        note_to_preserve=note,
        merged_comment=merged,
    )
