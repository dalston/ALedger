"""Tests for hl.hl_web_api — JSON API layer for web interface."""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch, MagicMock

import pytest

from hl.hl_models import (
    CategoryNode,
    Posting,
    Transaction,
    ZERO,
)
from hl.hl_web_api import (
    DecimalEncoder,
    transaction_to_dict,
    category_node_to_dict,
    WebDataProvider,
)


# ── DecimalEncoder ────────────────────────────────────────────────


class TestDecimalEncoder:
    def test_encodes_decimal(self):
        data = {"amount": Decimal("42.50")}
        result = json.dumps(data, cls=DecimalEncoder)
        assert '"42.50"' in result

    def test_encodes_date(self):
        data = {"d": date(2026, 3, 11)}
        result = json.dumps(data, cls=DecimalEncoder)
        assert '"2026-03-11"' in result

    def test_encodes_datetime(self):
        data = {"dt": datetime(2026, 3, 11, 14, 30)}
        result = json.dumps(data, cls=DecimalEncoder)
        assert "2026-03-11" in result

    def test_raises_on_unknown_type(self):
        with pytest.raises(TypeError):
            json.dumps({"x": object()}, cls=DecimalEncoder)


# ── transaction_to_dict ───────────────────────────────────────────


class TestTransactionToDict:
    def _make_txn(self):
        return Transaction(
            date="2026-01-15",
            description="Walmart Grocery",
            status="*",
            code="",
            postings=[
                Posting(account="assets:bank:checking", amount="$-50.00", raw=""),
                Posting(account="expenses:food:grocery", amount="$50.00", raw=""),
            ],
            line_number=10,
            file_path="/home/user/data/2026.journal",
            comment="",
            tags={},
        )

    def test_has_required_keys(self):
        d = transaction_to_dict(self._make_txn())
        required = {"date", "description", "status", "code", "category",
                     "amount", "numeric_amount", "is_uncategorized",
                     "postings", "line_number", "file_path", "comment", "tags"}
        assert required.issubset(d.keys())

    def test_date_preserved(self):
        d = transaction_to_dict(self._make_txn())
        assert d["date"] == "2026-01-15"

    def test_file_path_is_basename(self):
        d = transaction_to_dict(self._make_txn())
        assert d["file_path"] == "2026.journal"

    def test_postings_serialized(self):
        d = transaction_to_dict(self._make_txn())
        assert len(d["postings"]) == 2
        assert d["postings"][0]["account"] == "assets:bank:checking"

    def test_numeric_amount_is_string(self):
        d = transaction_to_dict(self._make_txn())
        assert isinstance(d["numeric_amount"], str)


# ── category_node_to_dict ─────────────────────────────────────────


class TestCategoryNodeToDict:
    def test_basic_node(self):
        node = CategoryNode(
            name="food",
            full_path="expenses:food",
            depth=1,
            transaction_count=5,
            total_amount=Decimal("250.00"),
        )
        d = category_node_to_dict(node)
        assert d["name"] == "food"
        assert d["full_path"] == "expenses:food"
        assert d["total_amount"] == "250.00"
        assert d["children"] == {}

    def test_nested_children(self):
        child = CategoryNode(
            name="grocery",
            full_path="expenses:food:grocery",
            depth=2,
            transaction_count=3,
            total_amount=Decimal("150.00"),
        )
        parent = CategoryNode(
            name="food",
            full_path="expenses:food",
            depth=1,
            transaction_count=5,
            total_amount=Decimal("250.00"),
            children={"grocery": child},
        )
        d = category_node_to_dict(parent)
        assert "grocery" in d["children"]
        assert d["children"]["grocery"]["name"] == "grocery"


# ── WebDataProvider ───────────────────────────────────────────────


class TestWebDataProvider:
    def _make_provider(self, transactions=None):
        """Create a provider with mocked journal loading."""
        with patch("hl.hl_web_api.resolve_journal", return_value="/fake/main.journal"), \
             patch("hl.hl_web_api.collect_all_transactions", return_value=transactions or []), \
             patch("hl.hl_web_api.collect_accounts", return_value=["expenses:food", "assets:bank"]):
            return WebDataProvider(journal_path="/fake/main.journal")

    def _make_txns(self):
        return [
            Transaction(
                date="2026-01-15", description="Walmart", status="",
                code="", postings=[
                    Posting(account="assets:bank", amount="$-50.00", raw=""),
                    Posting(account="expenses:food:grocery", amount="$50.00", raw=""),
                ], line_number=1, file_path="data/2026.journal",
            ),
            Transaction(
                date="2026-01-20", description="Target", status="",
                code="", postings=[
                    Posting(account="assets:bank", amount="$-30.00", raw=""),
                    Posting(account="expenses:shopping:general", amount="$30.00", raw=""),
                ], line_number=5, file_path="data/2026.journal",
            ),
            Transaction(
                date="2026-02-01", description="Costco Wholesale", status="",
                code="", postings=[
                    Posting(account="assets:bank", amount="$-120.00", raw=""),
                    Posting(account="expenses:food:grocery", amount="$120.00", raw=""),
                ], line_number=9, file_path="data/2026.journal",
            ),
        ]

    def test_get_status(self):
        provider = self._make_provider(self._make_txns())
        status = provider.get_status()
        assert status["transaction_count"] == 3
        assert status["journal_path"] == "/fake/main.journal"
        assert status["error"] == ""

    def test_get_status_with_error(self):
        with patch("hl.hl_web_api.resolve_journal", side_effect=SystemExit(1)):
            provider = WebDataProvider(journal_path="/missing")
        status = provider.get_status()
        assert "No journal file" in status["error"]

    def test_get_transactions_unfiltered(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_transactions()
        assert result["total"] == 3
        assert len(result["transactions"]) == 3

    def test_get_transactions_search_filter(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_transactions(search="walmart")
        assert result["total"] == 1

    def test_get_transactions_date_filter(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_transactions(date_begin="2026-02-01")
        assert result["total"] == 1

    def test_get_transactions_category_filter(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_transactions(category="expenses:food")
        assert result["total"] == 2

    def test_get_transactions_pagination(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_transactions(offset=1, limit=1)
        assert result["total"] == 3
        assert len(result["transactions"]) == 1
        assert result["offset"] == 1

    def test_get_transactions_sort_amount(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_transactions(sort="amount", sort_dir="asc")
        amounts = [t["numeric_amount"] for t in result["transactions"]]
        assert amounts == sorted(amounts, key=lambda x: Decimal(x))

    def test_get_transactions_sort_description(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_transactions(sort="description", sort_dir="asc")
        descs = [t["description"] for t in result["transactions"]]
        assert descs == sorted(descs, key=str.lower)

    def test_get_accounts(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_accounts()
        assert "accounts" in result
        assert "tree" in result
        assert isinstance(result["accounts"], list)

    def test_get_calendar_data(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_calendar_data(year=2026, month=1)
        assert result["year"] == 2026
        assert result["month"] == 1
        assert result["total_transactions"] == 2

    def test_get_calendar_data_empty_month(self):
        provider = self._make_provider(self._make_txns())
        result = provider.get_calendar_data(year=2026, month=6)
        assert result["total_transactions"] == 0

    def test_reload(self):
        with patch("hl.hl_web_api.resolve_journal", return_value="/fake/main.journal"), \
             patch("hl.hl_web_api.collect_all_transactions", return_value=[]) as mock_collect, \
             patch("hl.hl_web_api.collect_accounts", return_value=[]):
            provider = WebDataProvider(journal_path="/fake/main.journal")
            provider.reload()
            assert mock_collect.call_count == 2

    def test_journal_path_property(self):
        provider = self._make_provider()
        assert provider.journal_path == "/fake/main.journal"


# ── parse_date ─────────────────────────────────────────────────────


class TestParseDate:
    def test_empty_query(self):
        result = WebDataProvider.parse_date("")
        assert result["ok"] is False
        assert "No date" in result["error"]

    def test_whitespace_only(self):
        result = WebDataProvider.parse_date("   ")
        assert result["ok"] is False

    def test_valid_iso_date(self):
        result = WebDataProvider.parse_date("2025-01-15")
        assert result["ok"] is True
        assert result["date"] == "2025-01-15"

    def test_fuzzy_yesterday(self):
        result = WebDataProvider.parse_date("yesterday")
        assert result["ok"] is True
        assert len(result["date"]) == 10  # YYYY-MM-DD

    def test_fuzzy_last_friday(self):
        result = WebDataProvider.parse_date("last friday")
        assert result["ok"] is True
        assert len(result["date"]) == 10

    def test_invalid_date(self):
        result = WebDataProvider.parse_date("not-a-date-at-all-xyz")
        assert result["ok"] is False
        assert "error" in result
