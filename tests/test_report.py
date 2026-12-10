"""Tests for hl.hl_report -- budget report helpers and CategoryStats."""

from __future__ import annotations

from decimal import Decimal

import pytest

from hl.hl_report import (
    CATEGORY_MAP,
    CategoryStats,
    _budget_infer_group,
    _budget_pretty_name,
    _parse_amount,
)


# ── _budget_pretty_name ──────────────────────────────────────────────


class TestBudgetPrettyName:
    def test_leaf_only(self):
        assert _budget_pretty_name("grocery") == "Grocery"

    def test_colon_separated(self):
        assert _budget_pretty_name("expenses:food:grocery") == "Grocery"

    def test_underscore_to_space(self):
        assert _budget_pretty_name("expenses:food:ice_cream") == "Ice Cream"

    def test_hyphen_to_space(self):
        assert _budget_pretty_name("expenses:subscriptions:amazon-prime") == "Amazon Prime"

    def test_title_case(self):
        assert _budget_pretty_name("expenses:housing:hoa") == "Hoa"

    def test_single_segment(self):
        assert _budget_pretty_name("expenses") == "Expenses"


# ── _budget_infer_group ──────────────────────────────────────────────


class TestBudgetInferGroup:
    def test_income(self):
        assert _budget_infer_group("income:salary") == "income"

    def test_transfer(self):
        assert _budget_infer_group("transfers:zelle") == "transfer"

    def test_uncategorized_skip(self):
        assert _budget_infer_group("expenses:uncategorized") == "skip"

    def test_expense_variable(self):
        assert _budget_infer_group("expenses:food:grocery") == "variable"

    def test_unknown_variable(self):
        assert _budget_infer_group("something:else") == "variable"


# ── _parse_amount ────────────────────────────────────────────────────


class TestParseAmount:
    def test_plain(self):
        assert _parse_amount("42.50") == Decimal("42.50")

    def test_dollar(self):
        assert _parse_amount("$100.00") == Decimal("100.00")

    def test_commas(self):
        assert _parse_amount("$1,234.56") == Decimal("1234.56")

    def test_zero_variants(self):
        for s in ("0", "", "$0", "$0.00"):
            assert _parse_amount(s) == Decimal("0")

    def test_whitespace(self):
        assert _parse_amount("  $50.00  ") == Decimal("50.00")


# ── CATEGORY_MAP ─────────────────────────────────────────────────────


class TestCategoryMap:
    def test_is_dict(self):
        assert isinstance(CATEGORY_MAP, dict)

    def test_not_empty(self):
        assert len(CATEGORY_MAP) > 20

    def test_value_structure(self):
        for account, val in CATEGORY_MAP.items():
            assert isinstance(val, tuple), f"{account}: expected tuple"
            assert len(val) == 3, f"{account}: expected 3-tuple"
            group, amortize, name = val
            assert group in ("fixed", "variable", "sinking", "income", "transfer", "skip")
            assert 0.0 <= amortize <= 1.0
            assert name is None or isinstance(name, str)

    def test_known_accounts(self):
        assert "expenses:food:grocery" in CATEGORY_MAP
        assert "income:salary" in CATEGORY_MAP
        assert "expenses:uncategorized" in CATEGORY_MAP


# ── CategoryStats ────────────────────────────────────────────────────


class TestCategoryStats:
    def _make_entries(self, n: int = 5, amount: float = 100.0) -> list[tuple[str, float]]:
        return [(f"2026-0{i + 1}-15", amount) for i in range(n)]

    def test_count(self):
        entries = self._make_entries(5)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.count == 5

    def test_total(self):
        entries = self._make_entries(3, 50.0)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.total == Decimal("150.00")

    def test_avg(self):
        entries = self._make_entries(4, 100.0)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.avg == Decimal("100.00")

    def test_median(self):
        entries = [
            ("2026-01-15", 10.0),
            ("2026-02-15", 20.0),
            ("2026-03-15", 30.0),
        ]
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.median == Decimal("20.00")

    def test_stdev_single(self):
        entries = [("2026-01-15", 100.0)]
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.stdev == Decimal("0")

    def test_stdev_multiple(self):
        entries = [
            ("2026-01-15", 100.0),
            ("2026-02-15", 200.0),
        ]
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.stdev > Decimal("0")

    def test_recurrence(self):
        entries = self._make_entries(3)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.recurrence == pytest.approx(0.5)

    def test_monthly_avg(self):
        entries = self._make_entries(3, 60.0)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.monthly_avg == Decimal("60.00")

    def test_annual_est(self):
        entries = self._make_entries(3, 60.0)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.annual_est == Decimal("720.00")

    def test_dates(self):
        entries = [
            ("2026-03-15", 10.0),
            ("2026-01-10", 20.0),
            ("2026-02-20", 30.0),
        ]
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.first_date == "2026-01-10"
        assert cs.last_date == "2026-03-15"

    def test_display_name_from_map(self):
        entries = self._make_entries(1)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=1)
        assert cs.display_name == "Grocery"

    def test_display_name_inferred(self):
        entries = self._make_entries(1)
        cs = CategoryStats("expenses:misc:novelty_items", entries, total_months=1)
        assert cs.display_name == "Novelty Items"

    def test_group_from_map(self):
        entries = self._make_entries(1)
        cs = CategoryStats("expenses:food:grocery", entries, total_months=1)
        assert cs.group == "variable"

    def test_group_inferred(self):
        entries = self._make_entries(1)
        cs = CategoryStats("income:freelance", entries, total_months=1)
        assert cs.group == "income"

    def test_cv_zero_avg(self):
        entries = [("2026-01-15", 0.0)]
        cs = CategoryStats("expenses:food:grocery", entries, total_months=1)
        assert cs.cv == 0.0

    def test_months_active(self):
        entries = [
            ("2026-01-15", 10.0),
            ("2026-01-20", 20.0),
            ("2026-02-15", 30.0),
        ]
        cs = CategoryStats("expenses:food:grocery", entries, total_months=6)
        assert cs.months_active == 2
