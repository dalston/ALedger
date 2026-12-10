"""Tests for hl.hl_reconcile_manual policy module (Step 1.1).

Covers the pure decision logic of :func:`reconcile_manual_overlap`
together with helpers :func:`token_set_ratio` and
:func:`build_merged_comment`.

Pipeline/review-screen integration is tested in test_reconcile_manual.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List

import pytest

from hl.hl_reconcile_manual import (
    DATE_WINDOW_DAYS,
    FUZZ_THRESHOLD,
    ReconcileAction,
    ReconcileResult,
    build_merged_comment,
    reconcile_manual_overlap,
    token_set_ratio,
)


# ── Test doubles ────────────────────────────────────────────────────────


@dataclass
class FakeTxn:
    """Duck-typed JournalTxn stand-in."""

    date: str = "2024-01-15"
    description: str = "Coffee Shop"
    amounts: List[str] = field(default_factory=lambda: ["$4.50", "$-4.50"])
    is_manual: bool = True
    manual_note: str = "cafe-cash"
    normalized_desc: str = ""


@dataclass
class FakeCsvRow:
    """Duck-typed CsvRecord/CsvRow stand-in."""

    date_iso: str = "2024-01-15"
    date: str = "01/15/2024"
    description: str = "Coffee Shop"
    clean_description: str = ""
    amount: str = "$-4.50"
    clean_amount: str = ""


# ── token_set_ratio ─────────────────────────────────────────────────────


class TestTokenSetRatio:
    def test_identical_strings(self):
        assert token_set_ratio("Coffee Shop", "Coffee Shop") == 1.0

    def test_case_insensitive(self):
        assert token_set_ratio("COFFEE shop", "coffee SHOP") == 1.0

    def test_token_order_irrelevant(self):
        assert token_set_ratio("Shop Coffee", "Coffee Shop") == 1.0

    def test_both_empty(self):
        assert token_set_ratio("", "") == 1.0

    def test_one_empty(self):
        assert token_set_ratio("", "Coffee") == 0.0
        assert token_set_ratio("Coffee", "") == 0.0

    def test_disjoint_low(self):
        assert token_set_ratio("Walmart Bentonville", "Target Minneapolis") < 0.5

    def test_subset_high(self):
        sim = token_set_ratio("Walmart", "Walmart Bentonville AR")
        assert sim >= FUZZ_THRESHOLD

    def test_partial_overlap(self):
        sim = token_set_ratio("Coffee Shop Downtown", "Coffee Shop")
        assert sim >= FUZZ_THRESHOLD

    def test_returns_float_in_range(self):
        sim = token_set_ratio("foo bar baz", "foo qux")
        assert 0.0 <= sim <= 1.0


# ── build_merged_comment ────────────────────────────────────────────────


class TestBuildMergedComment:
    def test_with_note(self):
        assert build_merged_comment("cafe-cash") == \
            "; note:cafe-cash imported-from-manual"

    def test_empty_note(self):
        assert build_merged_comment("") == "; imported-from-manual"

    def test_none_note(self):
        assert build_merged_comment(None) == "; imported-from-manual"  # type: ignore[arg-type]

    def test_whitespace_stripped(self):
        assert build_merged_comment("  envelope  ") == \
            "; note:envelope imported-from-manual"


# ── reconcile_manual_overlap ────────────────────────────────────────────


class TestReconcileManualOverlap:

    # --- not-manual short-circuit ---

    def test_non_manual_returns_no_match(self):
        txn = FakeTxn(is_manual=False)
        row = FakeCsvRow()
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.NO_MATCH

    # --- date window ---

    def test_outside_date_window(self):
        txn = FakeTxn(date="2024-01-15")
        row = FakeCsvRow(date_iso="2024-01-25")  # 10 days off
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.OUTSIDE_WINDOW

    def test_at_window_boundary(self):
        txn = FakeTxn(date="2024-01-15")
        row = FakeCsvRow(date_iso="2024-01-18")  # exactly 3 days off
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE

    def test_just_past_boundary(self):
        txn = FakeTxn(date="2024-01-15")
        row = FakeCsvRow(date_iso="2024-01-19")  # 4 days off
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.OUTSIDE_WINDOW

    def test_invalid_journal_date(self):
        txn = FakeTxn(date="not-a-date")
        row = FakeCsvRow()
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.NO_MATCH

    def test_invalid_csv_date(self):
        txn = FakeTxn()
        row = FakeCsvRow(date_iso="", date="garbage")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.NO_MATCH

    def test_csv_falls_back_to_mdy(self):
        txn = FakeTxn(date="2024-01-15")
        row = FakeCsvRow(date_iso="", date="01/15/2024")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE

    # --- amount matching ---

    def test_amount_mismatch(self):
        txn = FakeTxn(amounts=["$4.50", "$-4.50"])
        row = FakeCsvRow(amount="$-99.00")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.NO_MATCH

    def test_amount_sign_flipped(self):
        # csv row has -4.50, journal has +4.50 — sign flip allowed
        txn = FakeTxn(amounts=["$4.50"])
        row = FakeCsvRow(amount="$-4.50")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE

    def test_amount_within_one_cent(self):
        txn = FakeTxn(amounts=["$4.499"])  # rounds to 4.50
        row = FakeCsvRow(amount="$-4.50")
        r = reconcile_manual_overlap(txn, row, "replace")
        # difference 0.001 < 0.01 → match
        assert r.action == ReconcileAction.REPLACE

    def test_amount_two_cents_off(self):
        txn = FakeTxn(amounts=["$4.48"])
        row = FakeCsvRow(amount="$-4.50")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.NO_MATCH

    def test_unparseable_csv_amount(self):
        txn = FakeTxn()
        row = FakeCsvRow(amount="not-an-amount", clean_amount="")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.NO_MATCH

    def test_clean_amount_takes_precedence(self):
        txn = FakeTxn(amounts=["$4.50"])
        row = FakeCsvRow(amount="garbage", clean_amount="-4.50")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE

    def test_amount_with_commas(self):
        txn = FakeTxn(amounts=["$1234.56"])
        row = FakeCsvRow(amount="$-1,234.56")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE

    # --- description fuzziness ---

    def test_description_below_threshold(self):
        txn = FakeTxn(description="Coffee Shop")
        row = FakeCsvRow(description="Walmart Bentonville AR")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.NO_MATCH
        assert r.confidence < FUZZ_THRESHOLD

    def test_description_exact(self):
        txn = FakeTxn(description="Coffee Shop")
        row = FakeCsvRow(description="Coffee Shop")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE
        assert r.match_type == "exact"
        assert r.confidence >= 0.95

    def test_description_fuzzy(self):
        txn = FakeTxn(description="Coffee")
        row = FakeCsvRow(description="Coffee Shop Downtown")
        r = reconcile_manual_overlap(txn, row, "replace")
        # token_set_ratio for subset is 1.0 → exact, but variant case
        assert r.action == ReconcileAction.REPLACE

    def test_normalized_desc_preferred(self):
        txn = FakeTxn(description="raw raw raw",
                      normalized_desc="Coffee Shop")
        row = FakeCsvRow(description="Coffee Shop")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE

    def test_clean_description_preferred(self):
        txn = FakeTxn(description="Coffee Shop")
        row = FakeCsvRow(description="raw raw raw",
                         clean_description="Coffee Shop")
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE

    # --- policy mapping ---

    @pytest.mark.parametrize("policy,expected", [
        ("replace", ReconcileAction.REPLACE),
        ("keep", ReconcileAction.KEEP),
        ("prompt", ReconcileAction.PROMPT),
        ("garbage", ReconcileAction.PROMPT),
        ("", ReconcileAction.PROMPT),
    ])
    def test_policy_mapping(self, policy, expected):
        r = reconcile_manual_overlap(FakeTxn(), FakeCsvRow(), policy)
        assert r.action == expected

    # --- result payload ---

    def test_result_carries_evidence(self):
        txn = FakeTxn(manual_note="cafe-cash")
        row = FakeCsvRow()
        r = reconcile_manual_overlap(txn, row, "replace")
        assert r.action == ReconcileAction.REPLACE
        assert r.journal_txn is txn
        assert r.csv_row is row
        assert r.note_to_preserve == "cafe-cash"
        assert r.merged_comment == "; note:cafe-cash imported-from-manual"
        assert 0.0 <= r.confidence <= 1.0
        assert r.match_type in ("exact", "fuzzy")

    def test_result_no_note(self):
        txn = FakeTxn(manual_note="")
        r = reconcile_manual_overlap(txn, FakeCsvRow(), "replace")
        assert r.action == ReconcileAction.REPLACE
        assert r.note_to_preserve == ""
        assert r.merged_comment == "; imported-from-manual"


# ── Module-level constants ──────────────────────────────────────────────


class TestConstants:
    def test_date_window_value(self):
        assert DATE_WINDOW_DAYS == 3

    def test_fuzz_threshold_value(self):
        assert FUZZ_THRESHOLD == 0.80

    def test_action_enum_values(self):
        assert ReconcileAction.REPLACE.value == "replace"
        assert ReconcileAction.KEEP.value == "keep"
        assert ReconcileAction.PROMPT.value == "prompt"
        assert ReconcileAction.NO_MATCH.value == "no_match"
        assert ReconcileAction.OUTSIDE_WINDOW.value == "outside_window"

    def test_result_default(self):
        r = ReconcileResult(action=ReconcileAction.NO_MATCH)
        assert r.journal_txn is None
        assert r.csv_row is None
        assert r.confidence == 0.0
        assert r.match_type == ""
        assert r.note_to_preserve == ""
        assert r.merged_comment == ""
