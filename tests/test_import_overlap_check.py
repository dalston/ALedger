"""Tests for lib/hl/hl_overlap.py"""

import textwrap
from decimal import Decimal

import pytest

from hl import hl_overlap as overlap


# ---------------------------------------------------------------------------
# CsvRecord
# ---------------------------------------------------------------------------

class TestCsvRecord:
    def _rec(self, **overrides):
        defaults = dict(
            line_number=2, date='01/15/2026', date_iso='2026-01-15',
            description='Debit Card - Sig  Walmart  BENTONVILLE AR',
            amount='-$90.41', raw_line={},
        )
        defaults.update(overrides)
        return overlap.CsvRecord(**defaults)

    def test_clean_amount(self):
        rec = self._rec(amount='-$1,234.56')
        assert rec.clean_amount == '-1234.56'

    def test_normalized_desc(self):
        rec = self._rec(description='  DEBIT  Card  Walmart  ')
        assert rec.normalized_desc == 'debit card walmart'


# ---------------------------------------------------------------------------
# csv_date_to_iso
# ---------------------------------------------------------------------------

class TestCsvDateToIso:
    def test_conversion(self):
        assert overlap.csv_date_to_iso('01/15/2026') == '2026-01-15'

    def test_passthrough(self):
        assert overlap.csv_date_to_iso('not-a-date') == 'not-a-date'


# ---------------------------------------------------------------------------
# parse_csv / parse_journal
# ---------------------------------------------------------------------------

class TestParsing:
    def test_parse_csv(self, sample_bank_csv):
        records = overlap.parse_csv(sample_bank_csv)
        assert len(records) == 7

    def test_parse_csv_missing_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            overlap.parse_csv(str(tmp_path / 'no.csv'))

    def test_parse_journal(self, sample_journal):
        txns = overlap.parse_journal(sample_journal)
        assert len(txns) == 7
        assert txns[0].amounts  # should have extracted amounts

    def test_parse_journal_missing_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            overlap.parse_journal(str(tmp_path / 'no.journal'))


# ---------------------------------------------------------------------------
# find_overlaps
# ---------------------------------------------------------------------------

class TestFindOverlaps:
    def _csv_rec(self, date_iso, amount, desc):
        return overlap.CsvRecord(
            line_number=2, date='', date_iso=date_iso,
            description=desc, amount=amount, raw_line={},
        )

    def _journal_txn(self, date, desc, amounts):
        return overlap.JournalTxn(
            date=date, description=desc, postings=[],
            amounts=amounts, line_number=1,
        )

    def test_exact_match(self):
        csv_recs = [self._csv_rec('2026-01-15', '-90.41',
                                  'Debit Card - Sig Walmart BENTONVILLE AR')]
        j_txns = [self._journal_txn('2026-01-15',
                                    'Debit Card - Sig Walmart BENTONVILLE AR',
                                    ['90.41'])]
        matches = overlap.find_overlaps(csv_recs, j_txns, threshold=0.80)
        assert len(matches) == 1

    def test_negated_amount_match(self):
        csv_recs = [self._csv_rec('2026-01-15', '90.41',
                                  'Debit Card - Sig Walmart')]
        j_txns = [self._journal_txn('2026-01-15',
                                    'Debit Card - Sig Walmart',
                                    ['-90.41'])]
        matches = overlap.find_overlaps(csv_recs, j_txns, threshold=0.80)
        assert len(matches) == 1

    def test_no_match_different_date(self):
        csv_recs = [self._csv_rec('2026-01-15', '-90.41', 'Walmart')]
        j_txns = [self._journal_txn('2026-02-15', 'Walmart', ['90.41'])]
        matches = overlap.find_overlaps(csv_recs, j_txns, threshold=0.80)
        assert len(matches) == 0

    def test_no_match_different_amount(self):
        csv_recs = [self._csv_rec('2026-01-15', '-90.41', 'Walmart')]
        j_txns = [self._journal_txn('2026-01-15', 'Walmart', ['999.99'])]
        matches = overlap.find_overlaps(csv_recs, j_txns, threshold=0.80)
        assert len(matches) == 0

    def test_below_threshold_no_match(self):
        csv_recs = [self._csv_rec('2026-01-15', '-90.41',
                                  'Completely Different Description')]
        j_txns = [self._journal_txn('2026-01-15',
                                    'Something Else Entirely Unrelated',
                                    ['90.41'])]
        matches = overlap.find_overlaps(csv_recs, j_txns, threshold=0.99)
        assert len(matches) == 0
