"""Tests for hl.hl_overlap — CSV-to-journal overlap detection."""
from __future__ import annotations

from decimal import Decimal

import pytest

from hl.hl_overlap import CsvRecord, JournalTxn, OverlapMatch, find_overlaps


# ── Helpers ─────────────────────────────────────────────────────────────

def _csv(line=1, date='01/15/2026', date_iso='2026-01-15',
         desc='WALMART SUPERCENTER', amount='$-42.50'):
    return CsvRecord(
        line_number=line, date=date, date_iso=date_iso,
        description=desc, amount=amount, raw_line={},
    )


def _txn(date='2026-01-15', desc='Debit Card - Sig Walmart Supercenter',
         amounts=None, line_number=1):
    return JournalTxn(
        date=date, description=desc,
        postings=[], amounts=amounts or ['-42.50'],
        line_number=line_number,
    )


# ── CsvRecord ───────────────────────────────────────────────────────────

class TestCsvRecord:
    def test_clean_amount_strips_dollar_and_comma(self):
        rec = _csv(amount='$1,234.56')
        assert rec.clean_amount == '1234.56'

    def test_clean_amount_negative(self):
        rec = _csv(amount='$-42.50')
        assert rec.clean_amount == '-42.50'

    def test_clean_amount_plain(self):
        rec = _csv(amount='100.00')
        assert rec.clean_amount == '100.00'

    def test_normalized_desc_lowercases_and_collapses_whitespace(self):
        rec = _csv(desc='  WALMART   SUPERCENTER  ')
        assert rec.normalized_desc == 'walmart supercenter'

    def test_normalized_desc_already_clean(self):
        rec = _csv(desc='walmart')
        assert rec.normalized_desc == 'walmart'


# ── JournalTxn ──────────────────────────────────────────────────────────

class TestJournalTxn:
    def test_normalized_desc(self):
        txn = _txn(desc='Debit  Card   Walmart')
        assert txn.normalized_desc == 'debit card walmart'


# ── find_overlaps ───────────────────────────────────────────────────────

class TestFindOverlaps:
    def test_exact_match(self):
        csv_recs = [_csv(desc='Walmart Supercenter')]
        journal = [_txn(desc='Walmart Supercenter', amounts=['-42.50'])]
        matches = find_overlaps(csv_recs, journal, threshold=0.50)
        assert len(matches) == 1
        assert matches[0].match_type == 'exact'
        assert matches[0].confidence > 0.90

    def test_fuzzy_match(self):
        csv_recs = [_csv(desc='WALMART SUPERCENTER #1234')]
        journal = [_txn(desc='Debit Card Walmart Supercenter')]
        matches = find_overlaps(csv_recs, journal, threshold=0.50)
        assert len(matches) == 1
        assert matches[0].match_type == 'fuzzy'

    def test_no_match_different_date(self):
        csv_recs = [_csv(date_iso='2026-01-15')]
        journal = [_txn(date='2026-01-16')]
        matches = find_overlaps(csv_recs, journal, threshold=0.50)
        assert len(matches) == 0

    def test_no_match_different_amount(self):
        csv_recs = [_csv(amount='$-99.99')]
        journal = [_txn(amounts=['-42.50'])]
        matches = find_overlaps(csv_recs, journal, threshold=0.50)
        assert len(matches) == 0

    def test_negated_amount_matches(self):
        csv_recs = [_csv(amount='$42.50')]
        journal = [_txn(amounts=['-42.50'])]
        matches = find_overlaps(csv_recs, journal, threshold=0.50)
        assert len(matches) == 1

    def test_below_threshold_excluded(self):
        csv_recs = [_csv(desc='COMPLETELY DIFFERENT')]
        journal = [_txn(desc='nothing similar', amounts=['-42.50'])]
        matches = find_overlaps(csv_recs, journal, threshold=0.99)
        assert len(matches) == 0

    def test_empty_inputs(self):
        assert find_overlaps([], [], threshold=0.50) == []
        assert find_overlaps([_csv()], [], threshold=0.50) == []
        assert find_overlaps([], [_txn()], threshold=0.50) == []

    def test_multiple_csv_records(self):
        csv_recs = [
            _csv(line=1, desc='Walmart', amount='$-42.50'),
            _csv(line=2, desc='Target', amount='$-30.00'),
        ]
        journal = [
            _txn(desc='Walmart', amounts=['-42.50']),
        ]
        matches = find_overlaps(csv_recs, journal, threshold=0.50)
        assert len(matches) == 1
        assert matches[0].csv_record.line_number == 1

    def test_best_match_selected(self):
        csv_recs = [_csv(desc='Walmart Supercenter')]
        journal = [
            _txn(desc='Walmart Grocery', amounts=['-42.50'], line_number=1),
            _txn(desc='Walmart Supercenter', amounts=['-42.50'], line_number=2),
        ]
        matches = find_overlaps(csv_recs, journal, threshold=0.50)
        assert len(matches) == 1
        assert matches[0].journal_txn.line_number == 2
