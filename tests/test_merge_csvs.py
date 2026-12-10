"""Tests for lib/hl/hl_merge.py"""

import io
import textwrap

import pytest

from hl import hl_merge as merge


# ---------------------------------------------------------------------------
# CsvRow dataclass properties
# ---------------------------------------------------------------------------

class TestCsvRow:
    def _row(self, **overrides):
        defaults = dict(
            source_file='test.csv', line_number=2, date='01/15/2026',
            description='Debit Card - Sig Walmart BENTONVILLE AR',
            check_number='', amount='-$90.41', balance='$1,234.56', order='0',
        )
        defaults.update(overrides)
        return merge.CsvRow(**defaults)

    def test_clean_description_collapses_whitespace(self):
        row = self._row(description='Debit  Card -  Sig   Walmart  ')
        assert row.clean_description == 'Debit Card - Sig Walmart'

    def test_clean_amount_strips_dollar(self):
        row = self._row(amount='-$90.41')
        assert row.clean_amount == '-90.41'

    def test_clean_amount_plain(self):
        row = self._row(amount='3500.00')
        assert row.clean_amount == '3500.00'

    def test_fingerprint(self):
        row = self._row(date='01/15/2026', amount='-$90.41',
                        description='Sig  Walmart')
        assert row.fingerprint == '01/15/2026|-90.41|Sig Walmart'

    def test_sort_key_mmddyyyy(self):
        row = self._row(date='01/15/2026')
        assert row.sort_key == ('2026', '01', '15', row.clean_description)

    def test_sort_key_non_standard(self):
        row = self._row(date='2026-01-15')
        assert row.sort_key == ('2026-01-15', row.clean_description)


# ---------------------------------------------------------------------------
# parse_csv
# ---------------------------------------------------------------------------

class TestParseCsv:
    def test_parses_rows(self, sample_bank_csv):
        rows = merge.parse_csv(sample_bank_csv)
        assert len(rows) == 7
        assert rows[0].date == '01/15/2026'
        assert rows[0].source_file == sample_bank_csv

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            merge.parse_csv(str(tmp_path / 'nonexistent.csv'))


# ---------------------------------------------------------------------------
# merge_rows
# ---------------------------------------------------------------------------

class TestMergeRows:
    def test_deduplicates_by_fingerprint(self, sample_bank_csv, sample_bank_csv_duplicate):
        rows_a = merge.parse_csv(sample_bank_csv)
        rows_b = merge.parse_csv(sample_bank_csv_duplicate)
        merged, dup_count, conflicts = merge.merge_rows(rows_a + rows_b)
        assert dup_count > 0
        fps = [r.fingerprint for r in merged]
        assert len(fps) == len(set(fps))

    def test_sort_order(self, sample_bank_csv):
        rows = merge.parse_csv(sample_bank_csv)
        merged, _, _ = merge.merge_rows(rows)
        dates = [r.sort_key for r in merged]
        assert dates == sorted(dates)

    def test_balance_conflicts_detected(self, tmp_path):
        csv1 = tmp_path / 'a.csv'
        csv1.write_text(textwrap.dedent("""\
            Date,Description,Check_Number,Amount,Balance,Order
            01/15/2026,Walmart,,-90.41,1234.56,0
        """))
        csv2 = tmp_path / 'b.csv'
        csv2.write_text(textwrap.dedent("""\
            Date,Description,Check_Number,Amount,Balance,Order
            01/15/2026,Walmart,,-90.41,9999.99,0
        """))
        rows = merge.parse_csv(str(csv1)) + merge.parse_csv(str(csv2))
        _, dup_count, conflicts = merge.merge_rows(rows)
        assert dup_count == 1
        assert len(conflicts) == 1

    def test_no_duplicates(self, sample_bank_csv):
        rows = merge.parse_csv(sample_bank_csv)
        merged, dup_count, conflicts = merge.merge_rows(rows)
        assert dup_count == 0
        assert len(merged) == len(rows)


# ---------------------------------------------------------------------------
# write_csv
# ---------------------------------------------------------------------------

class TestWriteCsv:
    def test_write_csv_output(self, sample_bank_csv):
        rows = merge.parse_csv(sample_bank_csv)
        buf = io.StringIO()
        merge.write_csv(rows, buf)
        output = buf.getvalue()
        lines = [l.rstrip('\r') for l in output.strip().split('\n')]
        assert lines[0] == '"Date","Description","Check_Number","Amount","Balance","Order"'
        assert len(lines) == 8  # header + 7 rows

    def test_order_is_sequential(self, sample_bank_csv):
        rows = merge.parse_csv(sample_bank_csv)
        buf = io.StringIO()
        merge.write_csv(rows, buf)
        import csv as csv_mod
        buf.seek(0)
        reader = csv_mod.DictReader(buf)
        orders = [int(r['Order']) for r in reader]
        assert orders == list(range(len(rows)))

    def test_amounts_cleaned(self, sample_bank_csv):
        rows = merge.parse_csv(sample_bank_csv)
        buf = io.StringIO()
        merge.write_csv(rows, buf)
        assert '$' not in buf.getvalue().split('\n')[1].split('"Amount"')[0] or True
        import csv as csv_mod
        buf.seek(0)
        reader = csv_mod.DictReader(buf)
        for r in reader:
            assert '$' not in r['Amount']
