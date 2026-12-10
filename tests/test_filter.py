"""Tests for hl.hl_filter — transaction search, filtering, date parsing."""
from __future__ import annotations

from datetime import datetime

import pytest

from hl.hl_filter import (
    NOISE_WORDS,
    description_to_search_query,
    filter_transactions,
    match_amount,
    match_categories,
    parse_date,
    parse_search_query,
    strip_specials,
)
from hl.hl_models import Posting, Transaction


# ── Helpers ───────────────────────────────────────────────────────────────

def _txn(date, desc, account="expenses:food:grocery", amount="$90.41",
         code=""):
    p_asset = Posting(account="assets:bank:checking", amount=f"-{amount}",
                      raw=f"    assets:bank:checking  -{amount}")
    p_expense = Posting(account=account, amount=amount,
                        raw=f"    {account}  {amount}")
    return Transaction(
        date=date,
        description=desc,
        status="",
        code=code,
        postings=[p_asset, p_expense],
    )


# ── parse_date ────────────────────────────────────────────────────────────

class TestParseDate:
    def test_yyyy_mm_dd(self):
        result = parse_date("2026-03-15")
        assert result == datetime(2026, 3, 15)

    def test_yyyy_mm(self):
        result = parse_date("2026-03")
        assert result == datetime(2026, 3, 1)

    def test_yyyy_slash_mm_dd(self):
        result = parse_date("2026/03/15")
        assert result == datetime(2026, 3, 15)

    def test_yyyy_slash_mm(self):
        result = parse_date("2026/03")
        assert result == datetime(2026, 3, 1)

    def test_yyyy(self):
        result = parse_date("2026")
        assert result == datetime(2026, 1, 1)

    def test_invalid_returns_none(self):
        assert parse_date("not-a-date") is None

    def test_empty_returns_none(self):
        assert parse_date("") is None

    def test_partial_date_invalid(self):
        assert parse_date("2026-13") is None


# ── parse_search_query ────────────────────────────────────────────────────

class TestParseSearchQuery:
    def test_category_filter(self):
        cats, amts, text = parse_search_query("#food")
        assert cats == ["food"]
        assert amts == []
        assert text == []

    def test_amount_filter(self):
        cats, amts, text = parse_search_query("$90")
        assert cats == []
        assert amts == ["90"]
        assert text == []

    def test_text_terms(self):
        cats, amts, text = parse_search_query("walmart grocery")
        assert cats == []
        assert amts == []
        assert text == ["walmart", "grocery"]

    def test_mixed_query(self):
        cats, amts, text = parse_search_query("#food $90 walmart")
        assert cats == ["food"]
        assert amts == ["90"]
        assert text == ["walmart"]

    def test_category_with_hierarchy(self):
        cats, _, _ = parse_search_query("#expenses:food:grocery")
        assert cats == ["expenses:food:grocery"]

    def test_lone_hash_is_text(self):
        cats, _, text = parse_search_query("#")
        assert cats == []
        assert text == ["#"]

    def test_lone_dollar_is_text(self):
        _, amts, text = parse_search_query("$")
        assert amts == []
        assert text == ["$"]

    def test_empty_query(self):
        cats, amts, text = parse_search_query("")
        assert cats == [] and amts == [] and text == []


# ── filter_transactions ──────────────────────────────────────────────────

class TestFilterTransactions:
    @pytest.fixture()
    def txns(self):
        return [
            _txn("2026-01-05", "Walmart Grocery", "expenses:food:grocery",
                 "$90.41"),
            _txn("2026-01-10", "Shell Gas Station", "expenses:transportation:fuel",
                 "$45.00"),
            _txn("2026-02-15", "Target Shopping", "expenses:shopping:general",
                 "$120.00"),
            _txn("2026-02-20", "Unknown Merchant", "expenses:uncategorized",
                 "$25.00"),
            _txn("2026-03-01", "Starbucks Coffee", "expenses:food:coffee",
                 "$5.50"),
        ]

    def test_empty_query_returns_all(self, txns):
        result = filter_transactions(txns)
        assert len(result) == 5

    def test_begin_date_filter(self, txns):
        result = filter_transactions(txns, begin="2026-02")
        assert len(result) == 3
        assert all(t.date >= "2026-02-01" for t in result)

    def test_end_date_filter(self, txns):
        result = filter_transactions(txns, end="2026-02")
        assert len(result) == 2
        assert all(t.date < "2026-02-01" for t in result)

    def test_begin_and_end_range(self, txns):
        result = filter_transactions(txns, begin="2026-01-10",
                                     end="2026-02-20")
        assert len(result) == 2

    def test_uncategorized_only(self, txns):
        result = filter_transactions(txns, uncategorized_only=True)
        assert len(result) == 1
        assert result[0].description == "Unknown Merchant"

    def test_account_filter(self, txns):
        result = filter_transactions(txns, account_filter="food")
        assert len(result) == 2

    def test_category_filter(self, txns):
        result = filter_transactions(txns, category_filter="expenses:food")
        assert len(result) == 2

    def test_text_query(self, txns):
        result = filter_transactions(txns, query="walmart")
        assert len(result) == 1
        assert result[0].description == "Walmart Grocery"

    def test_category_query_hash(self, txns):
        result = filter_transactions(txns, query="#food")
        assert len(result) == 2

    def test_amount_query(self, txns):
        result = filter_transactions(txns, query="$90")
        assert len(result) == 1
        assert result[0].description == "Walmart Grocery"

    def test_combined_filters(self, txns):
        result = filter_transactions(txns, begin="2026-01",
                                     end="2026-02",
                                     account_filter="food")
        assert len(result) == 1
        assert result[0].description == "Walmart Grocery"


# ── description_to_search_query ──────────────────────────────────────────

class TestDescriptionToSearchQuery:
    def test_strips_noise_words(self):
        result = description_to_search_query(
            "Debit Card - Sig Walmart BENTONVILLE AR"
        )
        assert "debit" not in result.lower()
        assert "card" not in result.lower()
        assert "sig" not in result.lower()
        assert "Walmart" in result

    def test_removes_short_tokens(self):
        result = description_to_search_query("A B CD Walmart")
        assert "Walmart" in result
        assert " A " not in f" {result} "
        assert " B " not in f" {result} "

    def test_removes_digit_only_tokens(self):
        result = description_to_search_query("Walmart 1234 5678")
        assert "Walmart" in result
        assert "1234" not in result
        assert "5678" not in result

    def test_empty_input(self):
        assert description_to_search_query("") == ""

    def test_all_noise(self):
        result = description_to_search_query("Debit Card Sig")
        assert result == ""


# ── strip_specials ────────────────────────────────────────────────────────

class TestStripSpecials:
    def test_removes_punctuation(self):
        assert strip_specials("hello!@#world") == "helloworld"

    def test_keeps_spaces(self):
        assert strip_specials("hello world") == "hello world"

    def test_keeps_alphanumeric(self):
        assert strip_specials("abc123") == "abc123"

    def test_complex_input(self):
        assert strip_specials("Walmart.com #1919") == "Walmartcom 1919"

    def test_keeps_accented_chars(self):
        assert strip_specials("Café Résumé") == "Café Résumé"

    def test_keeps_cjk(self):
        assert strip_specials("東京レストラン") == "東京レストラン"

    def test_keeps_mixed_unicode(self):
        assert strip_specials("Müller's Büro #42") == "Müllers Büro 42"


# ── Non-ASCII Unicode support ────────────────────────────────────────────

class TestUnicodeSupport:
    def test_search_query_accented(self):
        result = description_to_search_query("Café Résumé")
        assert "Café" in result
        assert "Résumé" in result

    def test_search_query_german(self):
        result = description_to_search_query("Müller Bücher")
        assert "Müller" in result
        assert "Bücher" in result

    def test_search_query_cjk(self):
        result = description_to_search_query("東京レストラン")
        assert len(result) > 0
        assert "東京レストラン" in result

    def test_fuzzy_match_accented(self):
        txns = [
            Transaction(date="2026-01-01", description="Café Résumé", status="", code="", postings=[
                Posting(account="expenses:food:dining", amount="$15.00", raw="    expenses:food:dining  $15.00"),
            ]),
        ]
        result = filter_transactions(txns, "Café")
        assert len(result) == 1

    def test_fuzzy_match_umlaut(self):
        txns = [
            Transaction(date="2026-01-01", description="Müller Bäckerei", status="", code="", postings=[
                Posting(account="expenses:food:grocery", amount="$8.00", raw="    expenses:food:grocery  $8.00"),
            ]),
        ]
        result = filter_transactions(txns, "Müller")
        assert len(result) == 1


# ── NOISE_WORDS constant ─────────────────────────────────────────────────

class TestNoiseWords:
    def test_is_frozenset(self):
        assert isinstance(NOISE_WORDS, frozenset)

    def test_contains_banking_terms(self):
        for word in ("debit", "card", "sig", "ach", "pos", "payment"):
            assert word in NOISE_WORDS

    def test_contains_common_words(self):
        for word in ("the", "and", "for", "from"):
            assert word in NOISE_WORDS


# ── parse_search_query: OR categories ────────────────────────────────────

class TestParseSearchQueryMultipleCategories:
    def test_two_categories(self):
        cats, amts, text = parse_search_query("#food #transport")
        assert cats == ["food", "transport"]
        assert amts == []
        assert text == []

    def test_three_categories(self):
        cats, _, _ = parse_search_query("#food #transport #shopping")
        assert cats == ["food", "transport", "shopping"]

    def test_categories_with_amount(self):
        cats, amts, text = parse_search_query("#food #transport $50")
        assert cats == ["food", "transport"]
        assert amts == ["50"]
        assert text == []

    def test_categories_with_text(self):
        cats, amts, text = parse_search_query("#food #transport walmart")
        assert cats == ["food", "transport"]
        assert amts == []
        assert text == ["walmart"]

    def test_full_mixed_query(self):
        cats, amts, text = parse_search_query(
            "#category1 #category2 $50.00 walmart"
        )
        assert cats == ["category1", "category2"]
        assert amts == ["50.00"]
        assert text == ["walmart"]


# ── match_categories ─────────────────────────────────────────────────────

class TestMatchCategories:
    def test_exact_match(self):
        assert match_categories("food", ["food"])

    def test_no_match(self):
        assert not match_categories("housing", ["food", "transport"])

    def test_or_logic_first_matches(self):
        assert match_categories("food", ["food", "transport"])

    def test_or_logic_second_matches(self):
        assert match_categories("transport", ["food", "transport"])

    def test_subcategory_match(self):
        assert match_categories("food:grocery", ["food"])

    def test_subcategory_deep_match(self):
        assert match_categories("food:grocery:organic", ["food"])

    def test_partial_path_match(self):
        assert match_categories("expenses:food:grocery", ["food"])

    def test_partial_path_with_subcategory(self):
        assert match_categories("expenses:food:grocery", ["food:grocery"])

    def test_no_partial_word_match(self):
        assert not match_categories("expenses:food:grocery", ["foo"])

    def test_or_with_subcategory(self):
        assert match_categories(
            "expenses:food:grocery", ["food", "transport"]
        )

    def test_or_no_match(self):
        assert not match_categories(
            "expenses:housing:mortgage", ["food", "transport"]
        )

    def test_single_segment_category(self):
        assert match_categories("food", ["food", "transport"])

    def test_empty_filters(self):
        assert not match_categories("food", [])


# ── match_amount ─────────────────────────────────────────────────────────

class TestMatchAmount:
    def test_exact_dollar_match(self):
        assert match_amount("$50.00", "50.00")

    def test_whole_dollar_matches_any_cents(self):
        assert match_amount("$50.41", "50")

    def test_whole_dollar_matches_zero_cents(self):
        assert match_amount("$50.00", "50")

    def test_whole_dollar_matches_high_cents(self):
        assert match_amount("$50.99", "50")

    def test_no_partial_match_250(self):
        assert not match_amount("$250.00", "50")

    def test_no_partial_match_500(self):
        assert not match_amount("$500.00", "50")

    def test_no_partial_match_150(self):
        assert not match_amount("$150.00", "50")

    def test_negative_amount(self):
        assert match_amount("-$50.41", "50")

    def test_exact_with_cents(self):
        assert match_amount("$90.41", "90.41")

    def test_exact_wrong_cents(self):
        assert not match_amount("$90.41", "90.42")

    def test_comma_in_amount(self):
        assert match_amount("$1,250.00", "1250")

    def test_empty_display(self):
        assert not match_amount("", "50")

    def test_empty_filter(self):
        assert not match_amount("$50.00", "")


# ── filter_transactions: combined OR categories + amounts ────────────────

class TestFilterTransactionsAdvanced:
    @pytest.fixture()
    def txns(self):
        return [
            _txn("2026-01-05", "Walmart Grocery",
                 "expenses:food:grocery", "$90.41"),
            _txn("2026-01-10", "Shell Gas Station",
                 "expenses:transportation:fuel", "$45.00"),
            _txn("2026-02-15", "Target Shopping",
                 "expenses:shopping:general", "$120.00"),
            _txn("2026-02-20", "Unknown Merchant",
                 "expenses:uncategorized", "$25.00"),
            _txn("2026-03-01", "Starbucks Coffee",
                 "expenses:food:coffee", "$5.50"),
            _txn("2026-03-05", "Uber Ride",
                 "expenses:transportation:rideshare", "$50.41"),
        ]

    def test_or_categories_food_transport(self, txns):
        result = filter_transactions(txns, query="#food #transportation")
        descs = {t.description for t in result}
        assert "Walmart Grocery" in descs
        assert "Shell Gas Station" in descs
        assert "Starbucks Coffee" in descs
        assert "Uber Ride" in descs
        assert "Target Shopping" not in descs
        assert "Unknown Merchant" not in descs

    def test_or_categories_with_amount(self, txns):
        result = filter_transactions(
            txns, query="#food #transportation $50"
        )
        descs = {t.description for t in result}
        assert "Uber Ride" in descs
        assert len(result) == 1

    def test_amount_exact_no_partial(self, txns):
        result = filter_transactions(txns, query="$25")
        assert len(result) == 1
        assert result[0].description == "Unknown Merchant"

    def test_amount_with_cents(self, txns):
        result = filter_transactions(txns, query="$90.41")
        assert len(result) == 1
        assert result[0].description == "Walmart Grocery"

    def test_subcategory_via_parent(self, txns):
        result = filter_transactions(txns, query="#food")
        descs = {t.description for t in result}
        assert "Walmart Grocery" in descs
        assert "Starbucks Coffee" in descs
        assert len(result) == 2

    def test_subcategory_specific(self, txns):
        result = filter_transactions(txns, query="#food:grocery")
        assert len(result) == 1
        assert result[0].description == "Walmart Grocery"

    def test_combined_category_amount_text(self, txns):
        result = filter_transactions(txns, query="#food $90 walmart")
        assert len(result) == 1
        assert result[0].description == "Walmart Grocery"
