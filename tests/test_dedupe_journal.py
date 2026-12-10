"""Tests for lib/hl/hl_dedupe.py"""

import textwrap

import pytest

from hl import hl_dedupe as dedupe


# ---------------------------------------------------------------------------
# Transaction dataclass
# ---------------------------------------------------------------------------

class TestTransaction:
    def _txn(self, date='2026-01-15', desc='Walmart', postings=None):
        postings = postings or ['expenses:food:grocery  $90.41',
                                'assets:bank:prosperity  $-90.41']
        return dedupe.Transaction(date=date, description=desc,
                                  postings=postings, line_number=1)

    def test_amounts_extraction(self):
        txn = self._txn()
        amts = txn.amounts
        assert '90.41' in amts
        assert '-90.41' in amts

    def test_amounts_with_comma(self):
        txn = self._txn(postings=['expenses:food  $1,234.56'])
        assert '1234.56' in txn.amounts

    def test_fingerprint(self):
        txn = self._txn()
        fp = txn.fingerprint
        assert fp.startswith('2026-01-15|')
        assert 'Walmart' in fp

    def test_similarity_same_date(self):
        t1 = self._txn()
        t2 = self._txn()
        assert t1.similarity(t2) == 1.0

    def test_similarity_different_date(self):
        t1 = self._txn(date='2026-01-15')
        t2 = self._txn(date='2026-01-16')
        assert t1.similarity(t2) == 0.0

    def test_similarity_different_desc(self):
        t1 = self._txn(desc='Walmart Store 123')
        t2 = self._txn(desc='WALMART store')
        sim = t1.similarity(t2)
        assert 0.0 < sim < 1.0


# ---------------------------------------------------------------------------
# parse_journal
# ---------------------------------------------------------------------------

class TestParseJournal:
    def test_parses_transactions(self, sample_journal):
        txns = dedupe.parse_journal(sample_journal)
        assert len(txns) == 7

    def test_transaction_fields(self, sample_journal):
        txns = dedupe.parse_journal(sample_journal)
        assert txns[0].date == '2026-01-15'
        assert 'Walmart' in txns[0].description
        assert len(txns[0].postings) == 2

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            dedupe.parse_journal(str(tmp_path / 'no.journal'))


# ---------------------------------------------------------------------------
# find_exact_duplicates
# ---------------------------------------------------------------------------

class TestFindExactDuplicates:
    def test_finds_duplicates(self, tmp_path):
        journal = tmp_path / 'dup.journal'
        journal.write_text(textwrap.dedent("""\
            2026-01-15 Walmart
                expenses:food:grocery  $90.41
                assets:bank  $-90.41

            2026-01-15 Walmart
                expenses:food:grocery  $90.41
                assets:bank  $-90.41

            2026-01-16 Different Store
                expenses:food:dining  $12.50
                assets:bank  $-12.50
        """))
        txns = dedupe.parse_journal(str(journal))
        groups = dedupe.find_exact_duplicates(txns)
        assert len(groups) == 1
        assert groups[0].confidence == 1.0
        assert groups[0].match_type == 'exact'

    def test_no_duplicates(self, sample_journal):
        txns = dedupe.parse_journal(sample_journal)
        groups = dedupe.find_exact_duplicates(txns)
        assert len(groups) == 0


# ---------------------------------------------------------------------------
# find_fuzzy_duplicates
# ---------------------------------------------------------------------------

class TestFindFuzzyDuplicates:
    def test_finds_fuzzy(self, tmp_path):
        journal = tmp_path / 'fuzzy.journal'
        journal.write_text(textwrap.dedent("""\
            2026-01-15 Debit Card - Sig Walmart BENTONVILLE AR #1919 #0
                expenses:food:grocery  $90.41
                assets:bank  $-90.41

            2026-01-15 Debit Card Sig Walmart BENTONVILLE AR 1919
                expenses:food:grocery  $90.41
                assets:bank  $-90.41
        """))
        txns = dedupe.parse_journal(str(journal))
        groups = dedupe.find_fuzzy_duplicates(txns, threshold=0.85)
        assert len(groups) >= 1
        assert groups[0].match_type == 'fuzzy'


# ---------------------------------------------------------------------------
# remove_transactions
# ---------------------------------------------------------------------------

class TestRemoveTransactions:
    def test_dry_run_returns_count(self, tmp_path):
        journal = tmp_path / 'rm.journal'
        journal.write_text(textwrap.dedent("""\
            2026-01-15 Walmart
                expenses:food:grocery  $90.41
                assets:bank  $-90.41

            2026-01-16 Target
                expenses:shopping:general  $25.00
                assets:bank  $-25.00
        """))
        count = dedupe.remove_transactions(str(journal), {1}, dry_run=True)
        assert count == 1
        content = journal.read_text()
        assert 'Walmart' in content

    def test_actual_removal(self, tmp_path):
        journal = tmp_path / 'rm2.journal'
        journal.write_text(textwrap.dedent("""\
            2026-01-15 Walmart
                expenses:food:grocery  $90.41
                assets:bank  $-90.41

            2026-01-16 Target
                expenses:shopping:general  $25.00
                assets:bank  $-25.00
        """))
        count = dedupe.remove_transactions(str(journal), {1}, dry_run=False)
        assert count == 1
        content = journal.read_text()
        assert 'Walmart' not in content
        assert 'Target' in content

    def test_missing_file_returns_zero(self, tmp_path):
        count = dedupe.remove_transactions(str(tmp_path / 'no.journal'),
                                           {1}, dry_run=False)
        assert count == 0
