"""Tests for hl.hl_journal_diff — journal comparison engine."""
from __future__ import annotations

import csv
import io
import json
import re
import textwrap
from decimal import Decimal

import pytest

from hl.hl_journal_diff import (
    DiffResult,
    JournalStats,
    ModifiedPair,
    Posting,
    Transaction,
    format_summary_csv,
    format_summary_json,
    format_summary_text,
    format_transactions,
    format_modified,
    match_date_amount,
    match_exact,
    match_fuzzy,
    parse_journal,
)

_ZERO = Decimal("0")


# ── Helpers ───────────────────────────────────────────────────────────────

def _write_journal(tmp_path, name, content):
    p = tmp_path / name
    p.write_text(textwrap.dedent(content))
    return str(p)


def _posting(acct, amt):
    return Posting(account=acct, amount=Decimal(amt),
                   raw_line=f"    {acct}  ${amt}")


def _tx(date, desc, postings, line_number=1):
    raw = [f"{date} {desc}"]
    for p in postings:
        raw.append(p.raw_line)
    return Transaction(date=date, description=desc, postings=postings,
                       line_number=line_number, raw_lines=raw)


# ── parse_journal ─────────────────────────────────────────────────────────

class TestParseJournal:
    def test_basic_parsing(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            2026-01-05 Walmart Grocery
                assets:bank:checking         $-90.41
                expenses:food:grocery         $90.41

            2026-01-10 Shell Gas
                assets:bank:checking         $-45.00
                expenses:transportation:fuel  $45.00
        """)
        txns, stats = parse_journal(path)
        assert stats.tx_count == 2
        assert stats.posting_count == 4
        assert stats.date_min == "2026-01-05"
        assert stats.date_max == "2026-01-10"
        assert len(stats.unique_accounts) == 3

    def test_date_range_filter(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            2026-01-05 Early
                assets:bank:checking  $-10.00
                expenses:food:grocery  $10.00

            2026-02-15 Late
                assets:bank:checking  $-20.00
                expenses:shopping:general  $20.00
        """)
        txns, stats = parse_journal(path, date_range=("2026-02-01", "2026-03-01"))
        assert stats.tx_count == 1
        assert txns[0].description == "Late"

    def test_ignore_accounts_filter(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            2026-01-05 Walmart
                assets:bank:checking  $-90.41
                expenses:food:grocery  $90.41
        """)
        txns, stats = parse_journal(path, ignore_accounts=["assets:"])
        assert stats.tx_count == 1
        assert len(txns[0].postings) == 1
        assert txns[0].postings[0].account == "expenses:food:grocery"

    def test_account_filter_regex(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            2026-01-05 Walmart
                assets:bank:checking  $-90.41
                expenses:food:grocery  $90.41
        """)
        pat = re.compile(r"expenses:")
        txns, stats = parse_journal(path, account_filter=pat)
        assert stats.tx_count == 1
        assert len(txns[0].postings) == 1

    def test_skips_comments(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            ; This is a comment
            # This is also a comment
            2026-01-05 Walmart
                assets:bank:checking  $-90.41
                expenses:food:grocery  $90.41
        """)
        txns, stats = parse_journal(path)
        assert stats.tx_count == 1

    def test_skips_periodic_transactions(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            ~ monthly
                (expenses:food:grocery)  $500

            2026-01-05 Real Transaction
                assets:bank:checking  $-90.41
                expenses:food:grocery  $90.41
        """)
        txns, stats = parse_journal(path)
        assert stats.tx_count == 1
        assert txns[0].description == "Real Transaction"

    def test_skips_include_directives(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            include other.journal

            2026-01-05 Walmart
                assets:bank:checking  $-90.41
                expenses:food:grocery  $90.41
        """)
        txns, stats = parse_journal(path)
        assert stats.tx_count == 1

    def test_eof_without_trailing_blank(self, tmp_path):
        p = tmp_path / "test.journal"
        p.write_text(
            "2026-01-05 Walmart\n"
            "    assets:bank:checking  $-90.41\n"
            "    expenses:food:grocery  $90.41"
        )
        txns, stats = parse_journal(str(p))
        assert stats.tx_count == 1

    def test_debit_credit_tracking(self, tmp_path):
        path = _write_journal(tmp_path, "test.journal", """\
            2026-01-05 Walmart
                assets:bank:checking  $-90.41
                expenses:food:grocery  $90.41
        """)
        txns, stats = parse_journal(path)
        assert stats.total_debits == Decimal("90.41")
        assert stats.total_credits == Decimal("-90.41")


# ── Transaction properties ────────────────────────────────────────────────

class TestTransactionProperties:
    def test_fingerprint_deterministic(self):
        tx = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        fp1 = tx.fingerprint
        fp2 = tx.fingerprint
        assert fp1 == fp2
        assert "2026-01-05" in fp1
        assert "Walmart" in fp1

    def test_fingerprint_differs_on_amount_change(self):
        tx1 = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx2 = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "91.00"),
        ])
        assert tx1.fingerprint != tx2.fingerprint

    def test_posting_set(self):
        tx = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        ps = tx.posting_set
        assert isinstance(ps, frozenset)
        assert len(ps) == 2

    def test_amount_set(self):
        tx = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        assert tx.amount_set == frozenset({Decimal("90.41")})


# ── match_exact ───────────────────────────────────────────────────────────

class TestMatchExact:
    def test_identical_transactions(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        result = match_exact([tx_a], [tx_b])
        assert len(result.identical) == 1
        assert len(result.only_a) == 0
        assert len(result.only_b) == 0

    def test_only_in_a(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        result = match_exact([tx_a], [])
        assert len(result.only_a) == 1
        assert len(result.identical) == 0

    def test_only_in_b(self):
        tx_b = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        result = match_exact([], [tx_b])
        assert len(result.only_b) == 1
        assert len(result.identical) == 0

    def test_modified_same_date_desc_diff_postings(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-05", "Walmart", [
            _posting("expenses:shopping:general", "90.41"),
        ])
        result = match_exact([tx_a], [tx_b])
        assert len(result.modified) == 1
        assert result.modified[0].tx_a.postings[0].account == "expenses:food:grocery"
        assert result.modified[0].tx_b.postings[0].account == "expenses:shopping:general"


# ── match_date_amount ─────────────────────────────────────────────────────

class TestMatchDateAmount:
    def test_matches_by_date_and_amount(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-05", "Target", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        result = match_date_amount([tx_a], [tx_b])
        assert len(result.identical) == 1

    def test_detects_modified_postings(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-05", "Target", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:shopping:general", "90.41"),
        ])
        result = match_date_amount([tx_a], [tx_b])
        assert len(result.modified) == 1

    def test_different_dates_not_matched(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-06", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        result = match_date_amount([tx_a], [tx_b])
        assert len(result.only_a) == 1
        assert len(result.only_b) == 1


# ── match_fuzzy ───────────────────────────────────────────────────────────

class TestMatchFuzzy:
    def test_matches_similar_descriptions(self):
        tx_a = _tx("2026-01-05", "Walmart Supercenter", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-05", "Walmart Supercentre", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        result = match_fuzzy([tx_a], [tx_b], threshold=0.8)
        assert len(result.identical) == 1

    def test_rejects_below_threshold(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-05", "Completely Different Store", [
            _posting("assets:bank:checking", "-90.41"),
            _posting("expenses:food:grocery", "90.41"),
        ])
        result = match_fuzzy([tx_a], [tx_b], threshold=0.85)
        assert len(result.only_a) == 1
        assert len(result.only_b) == 1


# ── format_summary_text ──────────────────────────────────────────────────

class TestFormatSummaryText:
    @pytest.fixture()
    def diff_result(self):
        sa = JournalStats(path="a.journal", tx_count=10, posting_count=20,
                          date_min="2026-01-01", date_max="2026-01-31",
                          unique_accounts={"expenses:food", "assets:bank"},
                          total_debits=Decimal("1000"),
                          total_credits=Decimal("-1000"))
        sb = JournalStats(path="b.journal", tx_count=12, posting_count=24,
                          date_min="2026-01-01", date_max="2026-02-15",
                          unique_accounts={"expenses:food", "expenses:shopping",
                                           "assets:bank"},
                          total_debits=Decimal("1200"),
                          total_credits=Decimal("-1200"))
        return DiffResult(
            only_a=[_tx("2026-01-05", "Removed", [])],
            only_b=[_tx("2026-02-10", "Added1", []),
                    _tx("2026-02-11", "Added2", [])],
            modified=[],
            identical=[],
            stats_a=sa,
            stats_b=sb,
        )

    def test_produces_text(self, diff_result):
        text = format_summary_text(diff_result, color=False)
        assert "hledger journal diff" in text
        assert "Transactions" in text
        assert "10" in text
        assert "12" in text

    def test_shows_new_accounts(self, diff_result):
        text = format_summary_text(diff_result, color=False)
        assert "expenses:shopping" in text


# ── format_summary_csv ────────────────────────────────────────────────────

class TestFormatSummaryCsv:
    def test_valid_csv(self):
        sa = JournalStats(path="a.journal", tx_count=5, posting_count=10,
                          unique_accounts=set(),
                          total_debits=_ZERO, total_credits=_ZERO)
        sb = JournalStats(path="b.journal", tx_count=7, posting_count=14,
                          unique_accounts=set(),
                          total_debits=_ZERO, total_credits=_ZERO)
        result = DiffResult(stats_a=sa, stats_b=sb,
                            identical=[], modified=[], only_a=[], only_b=[])
        output = format_summary_csv(result)
        reader = csv.reader(io.StringIO(output))
        rows = list(reader)
        assert rows[0] == ["metric", "file_a", "file_b", "delta"]
        assert rows[1][0] == "transactions"


# ── format_summary_json ──────────────────────────────────────────────────

class TestFormatSummaryJson:
    def test_valid_json(self):
        sa = JournalStats(path="a.journal", tx_count=5, posting_count=10,
                          unique_accounts=set(),
                          total_debits=_ZERO, total_credits=_ZERO)
        sb = JournalStats(path="b.journal", tx_count=7, posting_count=14,
                          unique_accounts=set(),
                          total_debits=_ZERO, total_credits=_ZERO)
        result = DiffResult(stats_a=sa, stats_b=sb,
                            identical=[], modified=[], only_a=[], only_b=[])
        output = format_summary_json(result)
        data = json.loads(output)
        assert data["summary"]["file_a"]["transactions"] == 5
        assert data["summary"]["file_b"]["transactions"] == 7


# ── format_transactions ──────────────────────────────────────────────────

class TestFormatTransactions:
    def test_empty_list(self):
        text = format_transactions([], "Test Label", color=False)
        assert "(none)" in text

    def test_with_transactions(self):
        tx = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        text = format_transactions([tx], "Only in A", color=False)
        assert "Only in A" in text
        assert "1 transactions" in text


# ── format_modified ──────────────────────────────────────────────────────

class TestFormatModified:
    def test_empty_list(self):
        text = format_modified([], color=False)
        assert "(none)" in text

    def test_with_pair(self):
        tx_a = _tx("2026-01-05", "Walmart", [
            _posting("expenses:food:grocery", "90.41"),
        ])
        tx_b = _tx("2026-01-05", "Walmart", [
            _posting("expenses:shopping:general", "90.41"),
        ])
        text = format_modified([ModifiedPair(tx_a=tx_a, tx_b=tx_b)],
                               color=False)
        assert "Modified" in text
        assert "1 pairs" in text
