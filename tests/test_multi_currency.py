"""Tests for multi-currency support (Item 13)."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import pytest

from hl.hl_csv import CURRENCY_SYMBOLS, parse_amount, strip_currency
from hl.hl_models import (
    Posting,
    Transaction,
    format_amount,
    get_default_currency,
    set_default_currency,
)
from hl.hl_web_api import WebDataProvider


# ── strip_currency ───────────────────────────────────────────────────


class TestStripCurrency:
    def test_dollar(self):
        assert strip_currency("$1,234.56") == "1234.56"

    def test_euro(self):
        assert strip_currency("\u20ac500.00") == "500.00"

    def test_pound(self):
        assert strip_currency("\u00a3100.50") == "100.50"

    def test_yen(self):
        assert strip_currency("\u00a510000") == "10000"

    def test_rupee(self):
        assert strip_currency("\u20b975,000.00") == "75000.00"

    def test_negative_dollar(self):
        assert strip_currency("-$42.99") == "-42.99"

    def test_plain_number(self):
        assert strip_currency("123.45") == "123.45"

    def test_empty(self):
        assert strip_currency("") == ""

    def test_whitespace(self):
        assert strip_currency("  $99.00  ") == "99.00"


# ── parse_amount with non-dollar currencies ──────────────────────────


class TestParseAmountCurrency:
    def test_euro_amount(self):
        assert parse_amount("\u20ac1,234.56") == Decimal("1234.56")

    def test_pound_amount(self):
        assert parse_amount("\u00a3100.50") == Decimal("100.50")

    def test_negative_euro(self):
        assert parse_amount("-\u20ac42.99") == Decimal("-42.99")

    def test_plain_number(self):
        assert parse_amount("500.00") == Decimal("500.00")


# ── Posting.numeric_amount ───────────────────────────────────────────


class TestPostingNumericAmount:
    def test_dollar(self):
        p = Posting(account="expenses:food", amount="$50.00", raw="")
        assert p.numeric_amount == Decimal("50.00")

    def test_euro(self):
        p = Posting(account="expenses:food", amount="\u20ac50.00", raw="")
        assert p.numeric_amount == Decimal("50.00")

    def test_pound(self):
        p = Posting(account="expenses:food", amount="\u00a3123.45", raw="")
        assert p.numeric_amount == Decimal("123.45")

    def test_negative_with_currency(self):
        p = Posting(account="assets:bank", amount="-\u20ac99.99", raw="")
        assert p.numeric_amount == Decimal("-99.99")


# ── format_amount / set_default_currency ─────────────────────────────


class TestFormatAmount:
    def setup_method(self):
        set_default_currency("$")

    def teardown_method(self):
        set_default_currency("$")

    def test_default_dollar(self):
        assert format_amount(Decimal("1234.56")) == "$1,234.56"

    def test_euro_currency(self):
        set_default_currency("\u20ac")
        assert format_amount(Decimal("1234.56")) == "\u20ac1,234.56"

    def test_pound_currency(self):
        set_default_currency("\u00a3")
        assert format_amount(Decimal("0")) == "\u00a30.00"

    def test_get_default(self):
        assert get_default_currency() == "$"
        set_default_currency("\u00a5")
        assert get_default_currency() == "\u00a5"


# ── Transaction.amount with default currency ─────────────────────────


class TestTransactionAmount:
    def setup_method(self):
        set_default_currency("$")

    def teardown_method(self):
        set_default_currency("$")

    def test_default_dollar_display(self):
        txn = Transaction(
            date="2026-01-01",
            description="Test",
            status="",
            code="",
            postings=[
                Posting(account="assets:bank", amount="-$50.00", raw=""),
                Posting(account="expenses:food", amount="$50.00", raw=""),
            ],
        )
        assert txn.amount == "$50.00"

    def test_euro_display(self):
        set_default_currency("\u20ac")
        txn = Transaction(
            date="2026-01-01",
            description="Test",
            status="",
            code="",
            postings=[
                Posting(account="assets:bank", amount="-\u20ac50.00", raw=""),
                Posting(account="expenses:food", amount="\u20ac50.00", raw=""),
            ],
        )
        assert txn.amount == "\u20ac50.00"


# ── generate_rules_file currency parameter ───────────────────────────


class TestRulesGenCurrency:
    def test_default_currency_in_rules(self, tmp_path):
        from hl.hl_rules_gen import generate_rules_file

        csv_file = tmp_path / "test.csv"
        csv_file.write_text("Date,Description,Amount\n2026-01-01,Test,100.00\n")
        out = tmp_path / "test.rules"
        generate_rules_file(str(csv_file), "testbank", str(out), "assets:bank:test")
        content = out.read_text()
        assert "currency $" in content

    def test_euro_currency_in_rules(self, tmp_path):
        from hl.hl_rules_gen import generate_rules_file

        csv_file = tmp_path / "test.csv"
        csv_file.write_text("Date,Description,Amount\n2026-01-01,Test,100.00\n")
        out = tmp_path / "test.rules"
        generate_rules_file(
            str(csv_file), "testbank", str(out), "assets:bank:test", currency="EUR"
        )
        content = out.read_text()
        assert "currency EUR" in content
        assert "currency $" not in content


# ── WebDataProvider.get_status includes currency ─────────────────────


class TestWebProviderCurrency:
    def _make_provider(self, currency="$"):
        with patch("hl.hl_web_api.resolve_journal", return_value="/fake/main.journal"), \
             patch("hl.hl_web_api.collect_all_transactions", return_value=[]), \
             patch("hl.hl_web_api.collect_accounts", return_value=[]):
            return WebDataProvider(journal_path="/fake/main.journal", currency=currency)

    def test_default_currency_in_status(self):
        provider = self._make_provider()
        status = provider.get_status()
        assert status["currency"] == "$"

    def test_euro_currency_in_status(self):
        provider = self._make_provider(currency="\u20ac")
        status = provider.get_status()
        assert status["currency"] == "\u20ac"


# ── CURRENCY_SYMBOLS regex ───────────────────────────────────────────


class TestCurrencySymbolsRegex:
    @pytest.mark.parametrize("symbol", ["$", "\u00a3", "\u20ac", "\u00a5", "\u20b9"])
    def test_matches_common_symbols(self, symbol):
        assert CURRENCY_SYMBOLS.search(symbol) is not None

    def test_no_match_on_letters(self):
        assert CURRENCY_SYMBOLS.search("USD") is None

    def test_no_match_on_digits(self):
        assert CURRENCY_SYMBOLS.search("123") is None
