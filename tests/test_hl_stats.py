"""Tests for hl.hl_stats — statistics computation for TUI sidebar."""
from __future__ import annotations

from decimal import Decimal

import pytest

from hl.hl_models import Posting, Transaction
from hl.hl_stats import (
    SIDEBAR_WIDTH,
    _normalize_description,
    compute_stats,
    format_stats_lines,
)

ZERO = Decimal("0")


def _txn(date: str, desc: str, category: str, amount: str) -> Transaction:
    """Build a minimal Transaction for testing."""
    amt_val = amount.replace("$", "").replace(",", "")
    return Transaction(
        date=date,
        description=desc,
        status="*",
        code="",
        postings=[
            Posting(
                account=category,
                amount=amount,
                raw=f"  {category}  {amount}",
            ),
            Posting(
                account="assets:bank:checking",
                amount=f"-{amount}",
                raw=f"  assets:bank:checking  -{amount}",
            ),
        ],
        comment="",
        tags={},
    )


# ── compute_stats: empty ─────────────────────────────────────────────


class TestComputeStatsEmpty:
    def test_empty_returns_zero_count(self):
        result = compute_stats([])
        assert result["count"] == 0

    def test_empty_has_empty_sub_dicts(self):
        result = compute_stats([])
        assert result["amounts"] == {}
        assert result["categories"] == {}
        assert result["dates"] == {}
        assert result["descriptions"] == {}


# ── compute_stats: single transaction ─────────────────────────────────


class TestComputeStatsSingle:
    @pytest.fixture
    def single(self):
        return compute_stats(
            [_txn("2026-01-15", "Grocery Store #123", "expenses:food:grocery", "$50.00")]
        )

    def test_count(self, single):
        assert single["count"] == 1

    def test_amounts_single(self, single):
        a = single["amounts"]
        assert a["largest"] == Decimal("50.00")
        assert a["smallest"] == Decimal("50.00")
        assert a["average"] == Decimal("50.00")
        assert a["stddev"] == ZERO
        assert a["stddev_pct"] == ZERO

    def test_category_single(self, single):
        c = single["categories"]
        assert c["most_expensive"][0] == "expenses:food:grocery"
        assert c["least_expensive"][0] == "expenses:food:grocery"
        assert c["most_common"][0] == "expenses:food:grocery"
        assert c["least_common"][0] == "expenses:food:grocery"


# ── compute_stats: multiple amounts ──────────────────────────────────


class TestComputeStatsMultiple:
    @pytest.fixture
    def multi(self):
        txns = [
            _txn("2026-01-01", "Store A", "expenses:food", "$10.00"),
            _txn("2026-01-02", "Store B", "expenses:food", "$20.00"),
            _txn("2026-01-03", "Store C", "expenses:food", "$30.00"),
            _txn("2026-01-04", "Store D", "expenses:shopping", "$40.00"),
        ]
        return compute_stats(txns)

    def test_largest(self, multi):
        assert multi["amounts"]["largest"] == Decimal("40.00")

    def test_smallest(self, multi):
        assert multi["amounts"]["smallest"] == Decimal("10.00")

    def test_average(self, multi):
        assert multi["amounts"]["average"] == Decimal("25")

    def test_stddev_pct_positive(self, multi):
        assert multi["amounts"]["stddev_pct"] > ZERO

    def test_total(self, multi):
        assert multi["amounts"]["total"] == Decimal("100.00")


# ── compute_stats: category stats ─────────────────────────────────────


class TestCategoryStats:
    @pytest.fixture
    def stats(self):
        txns = [
            _txn("2026-01-01", "A", "expenses:food", "$100.00"),
            _txn("2026-01-02", "B", "expenses:food", "$50.00"),
            _txn("2026-01-03", "C", "expenses:gas", "$30.00"),
            _txn("2026-01-04", "D", "expenses:clothes", "$10.00"),
        ]
        return compute_stats(txns)

    def test_most_expensive(self, stats):
        name, val = stats["categories"]["most_expensive"]
        assert name == "expenses:food"
        assert val == Decimal("150.00")

    def test_least_expensive(self, stats):
        name, val = stats["categories"]["least_expensive"]
        assert name == "expenses:clothes"
        assert val == Decimal("10.00")

    def test_most_common(self, stats):
        name, cnt = stats["categories"]["most_common"]
        assert name == "expenses:food"
        assert cnt == 2

    def test_least_common(self, stats):
        name, cnt = stats["categories"]["least_common"]
        assert cnt == 1


# ── compute_stats: date stats ─────────────────────────────────────────


class TestDateStats:
    def test_multiple_days(self):
        txns = [
            _txn("2026-01-15", "A", "expenses:food", "$10.00"),
            _txn("2026-01-15", "B", "expenses:food", "$20.00"),
            _txn("2026-01-16", "C", "expenses:food", "$30.00"),
        ]
        result = compute_stats(txns)
        d = result["dates"]
        assert d["most_txns_day"] == ("2026-01-15", 2)
        assert d["least_txns_day"] == ("2026-01-16", 1)

    def test_single_month_excluded(self):
        txns = [
            _txn("2026-03-01", "A", "expenses:food", "$10.00"),
            _txn("2026-03-15", "B", "expenses:food", "$20.00"),
        ]
        result = compute_stats(txns)
        assert "most_txns_month" not in result["dates"]

    def test_multiple_months(self):
        txns = [
            _txn("2026-01-01", "A", "expenses:food", "$10.00"),
            _txn("2026-01-15", "B", "expenses:food", "$20.00"),
            _txn("2026-02-01", "C", "expenses:food", "$30.00"),
        ]
        result = compute_stats(txns)
        d = result["dates"]
        assert d["most_txns_month"] == ("2026-01", 2)
        assert d["least_txns_month"] == ("2026-02", 1)

    def test_quarter_stats(self):
        txns = [
            _txn("2026-01-01", "A", "expenses:food", "$10.00"),
            _txn("2026-02-01", "B", "expenses:food", "$20.00"),
            _txn("2026-04-01", "C", "expenses:food", "$30.00"),
        ]
        result = compute_stats(txns)
        d = result["dates"]
        assert d["most_txns_quarter"] == ("2026-Q1", 2)
        assert d["least_txns_quarter"] == ("2026-Q2", 1)


# ── description normalization ─────────────────────────────────────────


class TestNormalizeDescription:
    def test_strips_numbers(self):
        assert _normalize_description("Store 123") == "store"

    def test_strips_special_chars(self):
        assert _normalize_description("Wal-Mart #1234") == "walmart"

    def test_strips_spaces(self):
        assert _normalize_description("Big Box Store") == "bigboxstore"

    def test_lowercase(self):
        assert _normalize_description("COSTCO") == "costco"

    def test_all_numbers_returns_empty(self):
        assert _normalize_description("12345") == ""


# ── description stats ─────────────────────────────────────────────────


class TestDescriptionStats:
    def test_top_10_sorted_by_frequency(self):
        txns = []
        for i in range(15):
            txns.append(_txn("2026-01-01", "Alpha Store #1", "expenses:food", "$10.00"))
        for i in range(10):
            txns.append(_txn("2026-01-01", "Beta Shop #2", "expenses:food", "$20.00"))
        for i in range(5):
            txns.append(_txn("2026-01-01", "Gamma Place #3", "expenses:food", "$30.00"))

        result = compute_stats(txns)
        top = result["descriptions"]["top_10"]
        assert len(top) == 3
        assert top[0][1] == 15  # Alpha most frequent
        assert top[1][1] == 10  # Beta second
        assert top[2][1] == 5   # Gamma third

    def test_raw_descriptions_preserved(self):
        txns = [
            _txn("2026-01-01", "Wal-Mart #1234 BENTONVILLE AR", "expenses:food", "$50.00"),
            _txn("2026-01-02", "Wal-Mart #5678 BENTONVILLE AR", "expenses:food", "$60.00"),
        ]
        result = compute_stats(txns)
        top = result["descriptions"]["top_10"]
        assert len(top) == 1
        assert top[0][0] == "Wal-Mart #1234 BENTONVILLE AR"
        assert top[0][1] == 2

    def test_max_10_entries(self):
        txns = []
        for i in range(12):
            txns.append(
                _txn("2026-01-01", f"Vendor{chr(65 + i)}", "expenses:food", "$10.00")
            )
        result = compute_stats(txns)
        assert len(result["descriptions"]["top_10"]) == 10


# ── format_stats_lines ────────────────────────────────────────────────


class TestFormatStatsLines:
    def test_empty_stats(self):
        stats = compute_stats([])
        lines = format_stats_lines(stats)
        assert lines == [("No transactions", "label")]

    def test_structure_valid_styles(self):
        txns = [
            _txn("2026-01-01", "Store", "expenses:food", "$50.00"),
            _txn("2026-01-02", "Shop", "expenses:gas", "$30.00"),
        ]
        stats = compute_stats(txns)
        lines = format_stats_lines(stats)
        valid_styles = {"header", "label", "value", "blank", "item"}
        for text, style in lines:
            assert style in valid_styles, f"Invalid style '{style}' for text '{text}'"

    def test_has_amount_header(self):
        txns = [_txn("2026-01-01", "Store", "expenses:food", "$50.00")]
        stats = compute_stats(txns)
        lines = format_stats_lines(stats)
        headers = [text for text, style in lines if style == "header"]
        assert "Amounts" in headers

    def test_has_category_header(self):
        txns = [_txn("2026-01-01", "Store", "expenses:food", "$50.00")]
        stats = compute_stats(txns)
        lines = format_stats_lines(stats)
        headers = [text for text, style in lines if style == "header"]
        assert "Categories" in headers

    def test_custom_width(self):
        txns = [_txn("2026-01-01", "Store", "expenses:food", "$50.00")]
        stats = compute_stats(txns)
        lines = format_stats_lines(stats, width=50)
        assert len(lines) > 0


class TestSidebarWidth:
    def test_sidebar_width_constant(self):
        assert SIDEBAR_WIDTH == 38
