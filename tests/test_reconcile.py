"""Tests for lib/hl/hl_reconcile.py"""

import textwrap
from decimal import Decimal

import pytest

from hl import hl_reconcile as rec


# ---------------------------------------------------------------------------
# csv_date_to_iso
# ---------------------------------------------------------------------------

class TestCsvDateToIso:
    def test_standard_mmddyyyy(self):
        assert rec.csv_date_to_iso('01/15/2026') == '2026-01-15'

    def test_single_digit_month_day(self):
        assert rec.csv_date_to_iso('1/5/2026') == '2026-01-05'

    def test_non_date_passthrough(self):
        assert rec.csv_date_to_iso('2026-01-15') == '2026-01-15'


# ---------------------------------------------------------------------------
# parse_amount
# ---------------------------------------------------------------------------

class TestParseAmount:
    def test_positive(self):
        result = rec.parse_amount('$1,234.56')
        assert result == Decimal('1234.56')
        assert isinstance(result, Decimal)

    def test_negative(self):
        assert rec.parse_amount('-$90.41') == Decimal('-90.41')

    def test_plain_number(self):
        assert rec.parse_amount('42.00') == Decimal('42.00')

    def test_empty_string(self):
        assert rec.parse_amount('') == Decimal('0')

    def test_invalid(self):
        assert rec.parse_amount('abc') == Decimal('0')

    def test_return_type_is_decimal(self):
        assert isinstance(rec.parse_amount('100'), Decimal)


# ---------------------------------------------------------------------------
# parse_csv
# ---------------------------------------------------------------------------

class TestParseCsv:
    def test_parses_entries(self, sample_bank_csv):
        entries = rec.parse_csv(sample_bank_csv)
        assert len(entries) == 7
        assert entries[0].date == '01/15/2026'
        assert entries[0].date_iso == '2026-01-15'
        assert isinstance(entries[0].amount, Decimal)
        assert isinstance(entries[0].balance, Decimal)

    def test_sorted_by_date(self, sample_bank_csv):
        entries = rec.parse_csv(sample_bank_csv)
        dates = [e.date_iso for e in entries]
        assert dates == sorted(dates)

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            rec.parse_csv(str(tmp_path / 'no.csv'))


# ---------------------------------------------------------------------------
# parse_journal_postings
# ---------------------------------------------------------------------------

class TestParseJournalPostings:
    def test_extracts_postings(self, sample_journal):
        postings = rec.parse_journal_postings(
            sample_journal, 'assets:bank:prosperity:YMaximum-x0697')
        assert len(postings) == 7
        assert isinstance(postings[0].amount, Decimal)

    def test_filters_by_account(self, sample_journal):
        postings = rec.parse_journal_postings(sample_journal, 'income:salary')
        assert len(postings) == 1
        assert postings[0].account == 'income:salary'

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            rec.parse_journal_postings(str(tmp_path / 'no.journal'), 'assets')


# ---------------------------------------------------------------------------
# compute_running_balance
# ---------------------------------------------------------------------------

class TestComputeRunningBalance:
    def test_running_balance(self):
        postings = [
            rec.JournalPosting(date='2026-01-15', description='a',
                               account='test', amount=Decimal('100.00'),
                               line_number=1),
            rec.JournalPosting(date='2026-01-16', description='b',
                               account='test', amount=Decimal('-30.00'),
                               line_number=2),
        ]
        daily = rec.compute_running_balance(postings)
        assert daily['2026-01-15'] == Decimal('100.00')
        assert daily['2026-01-16'] == Decimal('70.00')

    def test_empty_postings(self):
        assert rec.compute_running_balance([]) == {}


# ---------------------------------------------------------------------------
# find_discrepancies
# ---------------------------------------------------------------------------

class TestFindDiscrepancies:
    def test_no_discrepancies(self):
        csv_entries = [
            rec.CsvEntry(line_number=2, date='01/15/2026',
                         date_iso='2026-01-15', description='test',
                         amount=Decimal('100'), balance=Decimal('100')),
        ]
        postings = [
            rec.JournalPosting(date='2026-01-15', description='test',
                               account='a', amount=Decimal('100'),
                               line_number=1),
        ]
        result = rec.find_discrepancies(csv_entries, postings)
        assert len(result) == 0

    def test_balance_mismatch(self):
        csv_entries = [
            rec.CsvEntry(line_number=2, date='01/15/2026',
                         date_iso='2026-01-15', description='test',
                         amount=Decimal('100'), balance=Decimal('200')),
        ]
        postings = [
            rec.JournalPosting(date='2026-01-15', description='test',
                               account='a', amount=Decimal('100'),
                               line_number=1),
        ]
        result = rec.find_discrepancies(csv_entries, postings)
        assert len(result) == 1
        assert result[0].detail == 'balance mismatch'

    def test_date_only_in_csv(self):
        csv_entries = [
            rec.CsvEntry(line_number=2, date='01/15/2026',
                         date_iso='2026-01-15', description='test',
                         amount=Decimal('100'), balance=Decimal('100')),
        ]
        result = rec.find_discrepancies(csv_entries, [])
        assert len(result) == 1
        assert result[0].detail == 'date only in CSV'

    def test_date_only_in_journal(self):
        postings = [
            rec.JournalPosting(date='2026-01-15', description='test',
                               account='a', amount=Decimal('100'),
                               line_number=1),
        ]
        result = rec.find_discrepancies([], postings)
        assert len(result) == 1
        assert result[0].detail == 'date only in journal'
