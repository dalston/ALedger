"""Tests for hl.hl_import_detect — CSV column auto-detection."""
from __future__ import annotations

import textwrap

import pytest

from hl.hl_import_detect import (
    DetectedColumns,
    detect_columns,
    detect_columns_from_csv,
    detect_date_format,
    detect_split_amounts,
    read_csv_headers,
    sample_csv_values,
)


# ── detect_columns ────────────────────────────────────────────────────


class TestDetectColumns:
    def test_standard_bank_headers(self):
        headers = ['Date', 'Description', 'Amount', 'Balance']
        result = detect_columns(headers)
        assert result.date_col == 'Date'
        assert result.description_col == 'Description'
        assert result.amount_col == 'Amount'
        assert result.balance_col == 'Balance'

    def test_category_column(self):
        headers = ['Date', 'Description', 'Amount', 'Category']
        result = detect_columns(headers)
        assert result.category_col == 'Category'

    def test_split_amount_columns(self):
        headers = ['Date', 'Description', 'Credit', 'Debit']
        result = detect_columns(headers)
        assert result.amount_in_col == 'Credit'
        assert result.amount_out_col == 'Debit'

    def test_no_recognizable_headers(self):
        headers = ['Col1', 'Col2', 'Col3']
        result = detect_columns(headers)
        assert result.date_col == ''
        assert result.amount_col == ''
        assert result.description_col == ''
        assert not result.is_complete

    def test_transaction_date_alias(self):
        headers = ['Transaction Date', 'Memo', 'Amount']
        result = detect_columns(headers)
        assert result.date_col == 'Transaction Date'
        assert result.description_col == 'Memo'

    def test_posting_date_alias(self):
        headers = ['Posting Date', 'Details', 'Total']
        result = detect_columns(headers)
        assert result.date_col == 'Posting Date'
        assert result.amount_col == 'Total'

    def test_case_insensitive(self):
        headers = ['DATE', 'DESCRIPTION', 'AMOUNT']
        result = detect_columns(headers)
        assert result.date_col == 'DATE'
        assert result.description_col == 'DESCRIPTION'
        assert result.amount_col == 'AMOUNT'

    def test_mixed_case(self):
        headers = ['transaction_date', 'Narrative', 'Value']
        result = detect_columns(headers)
        assert result.date_col == 'transaction_date'
        assert result.description_col == 'Narrative'
        assert result.amount_col == 'Value'

    def test_payee_column(self):
        headers = ['Date', 'Merchant', 'Amount']
        result = detect_columns(headers)
        assert result.payee_col == 'Merchant'

    def test_check_column(self):
        headers = ['Date', 'Check Number', 'Amount']
        result = detect_columns(headers)
        assert result.check_col == 'Check Number'

    def test_notes_column(self):
        headers = ['Date', 'Amount', 'Reference']
        result = detect_columns(headers)
        assert result.notes_col == 'Reference'

    def test_split_amounts_not_confused_with_single(self):
        """When 'Amount' and 'Credit' both exist, split cols stay separate."""
        headers = ['Date', 'Description', 'Amount', 'Credit', 'Debit']
        result = detect_columns(headers)
        assert result.amount_col == 'Amount'
        assert result.amount_in_col == 'Credit'
        assert result.amount_out_col == 'Debit'

    def test_deposit_withdrawal_aliases(self):
        headers = ['Date', 'Description', 'Deposit', 'Withdrawal']
        result = detect_columns(headers)
        assert result.amount_in_col == 'Deposit'
        assert result.amount_out_col == 'Withdrawal'

    def test_empty_headers(self):
        result = detect_columns([])
        assert not result.is_complete

    def test_whitespace_in_headers(self):
        headers = ['  Date  ', ' Description ', 'Amount']
        result = detect_columns(headers)
        assert result.date_col == '  Date  '


# ── DetectedColumns properties ────────────────────────────────────────


class TestDetectedColumnsProperties:
    def test_has_split_amounts_true(self):
        dc = DetectedColumns(amount_in_col='Credit', amount_out_col='Debit')
        assert dc.has_split_amounts is True

    def test_has_split_amounts_false(self):
        dc = DetectedColumns(amount_col='Amount')
        assert dc.has_split_amounts is False

    def test_is_complete_with_single_amount(self):
        dc = DetectedColumns(
            date_col='Date', description_col='Desc', amount_col='Amount',
        )
        assert dc.is_complete is True

    def test_is_complete_with_split_amounts(self):
        dc = DetectedColumns(
            date_col='Date', description_col='Desc',
            amount_in_col='Credit', amount_out_col='Debit',
        )
        assert dc.is_complete is True

    def test_is_complete_missing_date(self):
        dc = DetectedColumns(description_col='Desc', amount_col='Amount')
        assert dc.is_complete is False

    def test_is_complete_missing_amount(self):
        dc = DetectedColumns(date_col='Date', description_col='Desc')
        assert dc.is_complete is False

    def test_is_complete_missing_description(self):
        dc = DetectedColumns(date_col='Date', amount_col='Amount')
        assert dc.is_complete is False

    def test_summary_includes_detected(self):
        dc = DetectedColumns(
            date_col='Date', amount_col='Amount',
            description_col='Desc', category_col='Category',
        )
        s = dc.summary()
        assert 'date=Date' in s
        assert 'amount=Amount' in s
        assert 'description=Desc' in s
        assert 'category=Category' in s

    def test_summary_empty(self):
        dc = DetectedColumns()
        assert dc.summary() == ''

    def test_missing_fields_all_missing(self):
        dc = DetectedColumns()
        missing = dc.missing_fields()
        assert 'date' in missing
        assert 'amount' in missing
        assert 'description' in missing

    def test_missing_fields_none_missing(self):
        dc = DetectedColumns(
            date_col='Date', amount_col='Amount',
            description_col='Desc',
        )
        assert dc.missing_fields() == []

    def test_missing_fields_split_amounts_count(self):
        dc = DetectedColumns(
            date_col='Date', description_col='Desc',
            amount_in_col='Credit', amount_out_col='Debit',
        )
        assert 'amount' not in dc.missing_fields()


# ── detect_date_format ────────────────────────────────────────────────


class TestDetectDateFormat:
    def test_us_dates(self):
        samples = ['01/15/2024', '12/31/2024', '03/05/2024']
        assert detect_date_format(samples) == '%m/%d/%Y'

    def test_iso_dates(self):
        samples = ['2024-01-15', '2024-12-31']
        assert detect_date_format(samples) == '%Y-%m-%d'

    def test_european_dates_high_day(self):
        samples = ['25/01/2024', '31/12/2024']
        assert detect_date_format(samples) == '%d/%m/%Y'

    def test_empty_list_fallback(self):
        assert detect_date_format([]) == '%m/%d/%Y'

    def test_whitespace_only_fallback(self):
        assert detect_date_format(['  ', '']) == '%m/%d/%Y'

    def test_unrecognized_format_fallback(self):
        samples = ['Jan 15, 2024', 'Feb 20, 2024']
        assert detect_date_format(samples) == '%m/%d/%Y'

    def test_short_year_us(self):
        samples = ['01/15/24', '12/31/24']
        assert detect_date_format(samples) == '%m/%d/%y'

    def test_dot_separated_european_high_day(self):
        samples = ['25.01.2024', '31.12.2024']
        assert detect_date_format(samples) == '%d.%m.%Y'

    def test_ambiguous_defaults_to_us(self):
        """Dates where m/d could be d/m default to US format."""
        samples = ['01/02/2024', '03/04/2024']
        fmt = detect_date_format(samples)
        assert fmt.startswith('%m')


# ── detect_split_amounts ──────────────────────────────────────────────


class TestDetectSplitAmounts:
    def test_credit_debit(self):
        headers = ['Date', 'Credit', 'Debit']
        result = detect_split_amounts(headers)
        assert result == ('Credit', 'Debit')

    def test_deposit_withdrawal(self):
        headers = ['Date', 'Deposit', 'Withdrawal']
        result = detect_split_amounts(headers)
        assert result == ('Deposit', 'Withdrawal')

    def test_no_split(self):
        headers = ['Date', 'Amount', 'Balance']
        assert detect_split_amounts(headers) is None

    def test_only_credit(self):
        headers = ['Date', 'Credit']
        assert detect_split_amounts(headers) is None


# ── CSV reading helpers ───────────────────────────────────────────────


class TestReadCsvHeaders:
    def test_basic(self, tmp_path):
        p = tmp_path / 'test.csv'
        p.write_text('Date,Amount,Description\n1,2,3\n')
        assert read_csv_headers(str(p)) == ['Date', 'Amount', 'Description']

    def test_whitespace_stripped(self, tmp_path):
        p = tmp_path / 'test.csv'
        p.write_text(' Date , Amount , Description \n')
        assert read_csv_headers(str(p)) == ['Date', 'Amount', 'Description']

    def test_empty_file(self, tmp_path):
        p = tmp_path / 'empty.csv'
        p.write_text('')
        assert read_csv_headers(str(p)) == []

    def test_bom_encoding(self, tmp_path):
        p = tmp_path / 'bom.csv'
        p.write_bytes(b'\xef\xbb\xbfDate,Amount\n')
        assert read_csv_headers(str(p)) == ['Date', 'Amount']


class TestSampleCsvValues:
    def test_basic(self, tmp_path):
        p = tmp_path / 'test.csv'
        p.write_text('Date,Amount\n01/15/2024,100\n02/20/2024,200\n')
        values = sample_csv_values(str(p), 'Date')
        assert values == ['01/15/2024', '02/20/2024']

    def test_max_rows(self, tmp_path):
        p = tmp_path / 'test.csv'
        lines = ['Date,Amount'] + [f'2024-01-{i:02d},100' for i in range(1, 20)]
        p.write_text('\n'.join(lines) + '\n')
        values = sample_csv_values(str(p), 'Date', max_rows=5)
        assert len(values) == 5

    def test_missing_column(self, tmp_path):
        p = tmp_path / 'test.csv'
        p.write_text('Date,Amount\n01/15/2024,100\n')
        values = sample_csv_values(str(p), 'NoSuchCol')
        assert values == []

    def test_empty_values_skipped(self, tmp_path):
        p = tmp_path / 'test.csv'
        p.write_text('Date,Amount\n,,\n01/15/2024,100\n')
        values = sample_csv_values(str(p), 'Date')
        assert values == ['01/15/2024']


# ── detect_columns_from_csv (end-to-end) ─────────────────────────────


class TestDetectColumnsFromCsv:
    def test_full_detection(self, tmp_path):
        p = tmp_path / 'bank.csv'
        content = textwrap.dedent("""\
            Date,Description,Amount,Balance,Category
            01/15/2024,Walmart,-90.41,1234.56,Groceries
            01/16/2024,Payroll,3500.00,4734.56,Income
        """)
        p.write_text(content)
        result = detect_columns_from_csv(str(p))
        assert result.date_col == 'Date'
        assert result.description_col == 'Description'
        assert result.amount_col == 'Amount'
        assert result.balance_col == 'Balance'
        assert result.category_col == 'Category'
        assert result.date_format == '%m/%d/%Y'
        assert result.is_complete

    def test_existing_conftest_csv(self, sample_bank_csv):
        result = detect_columns_from_csv(sample_bank_csv)
        assert result.date_col == 'Date'
        assert result.description_col == 'Description'
        assert result.amount_col == 'Amount'
        assert result.balance_col == 'Balance'
        assert result.check_col == 'Check_Number'
        assert result.date_format == '%m/%d/%Y'
        assert result.is_complete

    def test_empty_csv(self, tmp_path):
        p = tmp_path / 'empty.csv'
        p.write_text('')
        result = detect_columns_from_csv(str(p))
        assert not result.is_complete
        assert result.date_col == ''

    def test_iso_date_detection(self, tmp_path):
        p = tmp_path / 'iso.csv'
        content = textwrap.dedent("""\
            Date,Description,Amount
            2024-01-15,Walmart,-90.41
            2024-01-16,Payroll,3500.00
        """)
        p.write_text(content)
        result = detect_columns_from_csv(str(p))
        assert result.date_format == '%Y-%m-%d'

    def test_split_amount_detection(self, tmp_path):
        p = tmp_path / 'split.csv'
        content = textwrap.dedent("""\
            Date,Description,Credit,Debit,Balance
            01/15/2024,Walmart,,90.41,1234.56
            01/16/2024,Payroll,3500.00,,4734.56
        """)
        p.write_text(content)
        result = detect_columns_from_csv(str(p))
        assert result.amount_in_col == 'Credit'
        assert result.amount_out_col == 'Debit'
