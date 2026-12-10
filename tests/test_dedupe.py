"""Tests for hl.hl_dedupe -- duplicate transaction detection and removal."""

from __future__ import annotations

import textwrap

import pytest

from hl.hl_dedupe import (
    DuplicateGroup,
    Transaction,
    find_exact_duplicates,
    find_fuzzy_duplicates,
    parse_journal,
    remove_transactions,
)


# ── Helpers ───────────────────────────────────────────────────────────


def _txn(
    date: str = "2026-01-15",
    description: str = "Test Merchant",
    postings: list[str] | None = None,
    line_number: int = 1,
) -> Transaction:
    return Transaction(
        date=date,
        description=description,
        postings=postings or [
            "expenses:food:grocery  $50.00",
            "assets:bank:checking  -$50.00",
        ],
        line_number=line_number,
    )


SAMPLE_JOURNAL = textwrap.dedent("""\
    2026-01-10 Walmart
        expenses:food:grocery  $90.41
        assets:bank:checking  -$90.41

    2026-01-12 Shell Gas Station
        expenses:transportation:fuel  $45.00
        assets:bank:checking  -$45.00

    2026-01-10 Walmart
        expenses:food:grocery  $90.41
        assets:bank:checking  -$90.41

    2026-01-15 Target
        expenses:shopping:general  $33.99
        assets:bank:checking  -$33.99
""")


# ── Transaction dataclass ─────────────────────────────────────────────


class TestTransactionAmounts:
    def test_dollar_amounts(self):
        txn = _txn(postings=["expenses:food  $50.00", "assets:bank  -$50.00"])
        assert txn.amounts == ["50.00", "50.00"]

    def test_amounts_with_commas(self):
        txn = _txn(postings=["expenses:food  $1,234.56"])
        assert txn.amounts == ["1234.56"]

    def test_no_amount(self):
        txn = _txn(postings=["expenses:food"])
        assert txn.amounts == []

    def test_euro_amounts(self):
        txn = _txn(postings=["expenses:food  €25.00"])
        # € is not stripped by amounts property (only $ is)
        assert txn.amounts == ["€25.00"]


class TestTransactionFingerprint:
    def test_basic(self):
        txn = _txn()
        fp = txn.fingerprint
        assert fp.startswith("2026-01-15|Test Merchant|")
        assert "50.00" in fp

    def test_identical_transactions_same_fingerprint(self):
        t1 = _txn()
        t2 = _txn()
        assert t1.fingerprint == t2.fingerprint

    def test_different_date_different_fingerprint(self):
        t1 = _txn(date="2026-01-15")
        t2 = _txn(date="2026-01-16")
        assert t1.fingerprint != t2.fingerprint

    def test_different_amount_different_fingerprint(self):
        t1 = _txn(postings=["expenses:food  $50.00"])
        t2 = _txn(postings=["expenses:food  $60.00"])
        assert t1.fingerprint != t2.fingerprint


class TestTransactionSimilarity:
    def test_identical(self):
        t1 = _txn()
        t2 = _txn()
        assert t1.similarity(t2) == 1.0

    def test_different_date_zero(self):
        t1 = _txn(date="2026-01-15")
        t2 = _txn(date="2026-02-15")
        assert t1.similarity(t2) == 0.0

    def test_same_date_similar_desc(self):
        t1 = _txn(description="Walmart Supercenter #1234")
        t2 = _txn(description="Walmart Supercenter #5678")
        sim = t1.similarity(t2)
        assert 0.5 < sim < 1.0

    def test_same_date_different_desc(self):
        t1 = _txn(description="Walmart")
        t2 = _txn(description="Shell Gas")
        sim = t1.similarity(t2)
        assert sim < 0.8


# ── DuplicateGroup ────────────────────────────────────────────────────


class TestDuplicateGroup:
    def test_construction(self):
        txns = [_txn(), _txn()]
        g = DuplicateGroup(transactions=txns, confidence=1.0, match_type="exact")
        assert g.confidence == 1.0
        assert g.match_type == "exact"
        assert len(g.transactions) == 2


# ── parse_journal ─────────────────────────────────────────────────────


class TestParseJournal:
    def test_parse_sample(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SAMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert len(txns) == 4

    def test_transaction_fields(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SAMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[0].date == "2026-01-10"
        assert txns[0].description == "Walmart"
        assert len(txns[0].postings) == 2

    def test_empty_file(self, tmp_path):
        jf = tmp_path / "empty.journal"
        jf.write_text("")
        txns = parse_journal(str(jf))
        assert txns == []

    def test_missing_file(self, tmp_path):
        with pytest.raises(SystemExit):
            parse_journal(str(tmp_path / "nonexistent.journal"))

    def test_line_numbers(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SAMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[0].line_number == 1
        assert txns[1].line_number == 5


# ── find_exact_duplicates ─────────────────────────────────────────────


class TestFindExactDuplicates:
    def test_finds_duplicates(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SAMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        groups = find_exact_duplicates(txns)
        assert len(groups) == 1
        assert groups[0].match_type == "exact"
        assert groups[0].confidence == 1.0
        assert len(groups[0].transactions) == 2

    def test_no_duplicates(self):
        txns = [
            _txn(date="2026-01-15", description="A"),
            _txn(date="2026-01-16", description="B"),
        ]
        groups = find_exact_duplicates(txns)
        assert groups == []

    def test_empty_input(self):
        assert find_exact_duplicates([]) == []


# ── find_fuzzy_duplicates ─────────────────────────────────────────────


class TestFindFuzzyDuplicates:
    def test_similar_descriptions(self):
        t1 = _txn(description="Walmart Supercenter #1234 BENTONVILLE AR")
        t2 = _txn(description="Walmart Supercenter #5678 BENTONVILLE AR")
        groups = find_fuzzy_duplicates([t1, t2], threshold=0.7)
        assert len(groups) >= 1

    def test_below_threshold(self):
        t1 = _txn(description="Walmart")
        t2 = _txn(description="Shell Gas Station")
        groups = find_fuzzy_duplicates([t1, t2], threshold=0.9)
        assert groups == []

    def test_skips_exact_matches(self):
        t1 = _txn()
        t2 = _txn()
        groups = find_fuzzy_duplicates([t1, t2], threshold=0.5)
        assert groups == []

    def test_empty_input(self):
        assert find_fuzzy_duplicates([], threshold=0.85) == []


# ── remove_transactions ──────────────────────────────────────────────


class TestRemoveTransactions:
    def test_dry_run_no_mutation(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SAMPLE_JOURNAL)
        original = jf.read_text()
        count = remove_transactions(str(jf), {1}, dry_run=True, verbose=True)
        assert count == 1
        assert jf.read_text() == original

    def test_remove_first_transaction(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SAMPLE_JOURNAL)
        count = remove_transactions(str(jf), {1}, dry_run=False)
        assert count == 1
        remaining = parse_journal(str(jf))
        assert len(remaining) == 3
        assert all(t.description != "Walmart" or t.line_number != 1
                    for t in remaining)

    def test_remove_duplicate(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SAMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        walmarts = [t for t in txns if t.description == "Walmart"]
        assert len(walmarts) == 2
        remove_transactions(str(jf), {walmarts[1].line_number}, dry_run=False)
        remaining = parse_journal(str(jf))
        walmart_remaining = [t for t in remaining if t.description == "Walmart"]
        assert len(walmart_remaining) == 1

    def test_missing_file(self, tmp_path):
        count = remove_transactions(
            str(tmp_path / "nonexistent.journal"), {1}, dry_run=False
        )
        assert count == 0
