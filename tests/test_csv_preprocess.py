"""Tests for lib/hl/hl_preprocess.py"""

import csv
import io
import textwrap

import pytest

from hl import hl_preprocess as pre
from hl.hl_csv import CSV_COLUMNS


# ---------------------------------------------------------------------------
# CsvRow dataclass
# ---------------------------------------------------------------------------

class TestCsvRow:
    def _row(self, **overrides):
        defaults = dict(
            line_number=2, date='01/15/2026',
            description='Debit  Card - Sig  Walmart',
            check_number='', amount='-$90.41', balance='$1,234.56',
            order='0', raw={'Date': '01/15/2026', 'Description': 'Debit  Card - Sig  Walmart',
                            'Check_Number': '', 'Amount': '-$90.41',
                            'Balance': '$1,234.56', 'Order': '0'},
        )
        defaults.update(overrides)
        return pre.CsvRow(**defaults)

    def test_clean_amount(self):
        row = self._row(amount='-$90.41')
        assert row.clean_amount == '-90.41'

    def test_clean_description(self):
        row = self._row(description='  Debit   Card  ')
        assert row.clean_description == 'Debit Card'

    def test_fingerprint(self):
        row = self._row()
        fp = row.fingerprint
        assert '|' in fp
        assert '$' not in fp.split('|')[1]


# ---------------------------------------------------------------------------
# JournalTxn
# ---------------------------------------------------------------------------

class TestJournalTxn:
    def test_normalized_desc(self):
        txn = pre.JournalTxn(date='2026-01-15',
                             description='  Debit  CARD  Walmart  ')
        assert txn.normalized_desc == 'debit card walmart'


# ---------------------------------------------------------------------------
# csv_date_to_iso
# ---------------------------------------------------------------------------

class TestCsvDateToIso:
    def test_conversion(self):
        assert pre.csv_date_to_iso('01/15/2026') == '2026-01-15'

    def test_passthrough(self):
        assert pre.csv_date_to_iso('2026-01-15') == '2026-01-15'


# ---------------------------------------------------------------------------
# detect_intra_duplicates
# ---------------------------------------------------------------------------

class TestDetectIntraDuplicates:
    def _make_row(self, line_number, date, amount, desc):
        return pre.CsvRow(
            line_number=line_number, date=date, description=desc,
            check_number='', amount=amount, balance='', order='0',
            raw={},
        )

    def test_flags_duplicates(self):
        rows = [
            self._make_row(2, '01/15/2026', '-90.41', 'Walmart'),
            self._make_row(3, '01/15/2026', '-90.41', 'Walmart'),
            self._make_row(4, '01/16/2026', '3500.00', 'Payroll'),
        ]
        count = pre.detect_intra_duplicates(rows)
        assert count == 1
        assert rows[1].flagged == 'intra-csv-duplicate'
        assert rows[1].duplicate_of == 2
        assert rows[0].flagged == ''

    def test_no_duplicates(self):
        rows = [
            self._make_row(2, '01/15/2026', '-90.41', 'Walmart'),
            self._make_row(3, '01/16/2026', '3500.00', 'Payroll'),
        ]
        count = pre.detect_intra_duplicates(rows)
        assert count == 0


# ---------------------------------------------------------------------------
# detect_journal_overlaps
# ---------------------------------------------------------------------------

class TestDetectJournalOverlaps:
    def _make_row(self, line_number, date, amount, desc):
        return pre.CsvRow(
            line_number=line_number, date=date, description=desc,
            check_number='', amount=amount, balance='', order='0',
            raw={},
        )

    def test_detects_overlap(self, sample_journal):
        rows = [
            self._make_row(2, '01/15/2026', '90.41',
                           'Debit Card - Sig Walmart BENTONVILLE AR'),
        ]
        count = pre.detect_journal_overlaps(rows, sample_journal, threshold=0.8)
        assert count == 1
        assert rows[0].flagged == 'journal-overlap'

    def test_no_overlap(self, sample_journal):
        rows = [
            self._make_row(2, '02/01/2026', '999.99', 'Totally Unique Vendor'),
        ]
        count = pre.detect_journal_overlaps(rows, sample_journal, threshold=0.8)
        assert count == 0


# ---------------------------------------------------------------------------
# clean_row
# ---------------------------------------------------------------------------

class TestCleanRow:
    def test_cleans_fields(self):
        row = pre.CsvRow(
            line_number=2, date='01/15/2026',
            description='  Debit   Card  ',
            check_number='', amount='-$90.41', balance='$1,234.56',
            order='0',
            raw={'Date': '01/15/2026', 'Description': '  Debit   Card  ',
                 'Check_Number': '', 'Amount': '-$90.41',
                 'Balance': '$1,234.56', 'Order': '0'},
        )
        out = pre.clean_row(row)
        assert '$' not in out['Amount']
        assert '  ' not in out['Description']
        assert '$' not in out['Balance']


# ---------------------------------------------------------------------------
# write_csv
# ---------------------------------------------------------------------------

class TestWriteCsv:
    def test_excludes_flagged_by_default(self):
        row1 = pre.CsvRow(
            line_number=2, date='01/15/2026', description='Walmart',
            check_number='', amount='-90.41', balance='1234.56', order='0',
            raw={'Date': '01/15/2026', 'Description': 'Walmart',
                 'Check_Number': '', 'Amount': '-90.41',
                 'Balance': '1234.56', 'Order': '0'},
        )
        row2 = pre.CsvRow(
            line_number=3, date='01/15/2026', description='Walmart',
            check_number='', amount='-90.41', balance='1234.56', order='1',
            raw={'Date': '01/15/2026', 'Description': 'Walmart',
                 'Check_Number': '', 'Amount': '-90.41',
                 'Balance': '1234.56', 'Order': '1'},
            flagged='intra-csv-duplicate', duplicate_of=2,
        )
        buf = io.StringIO()
        pre.write_csv([row1, row2], buf, include_flagged=False)
        lines = buf.getvalue().strip().split('\n')
        assert len(lines) == 2  # header + 1 row

    def test_includes_flagged_when_asked(self):
        row1 = pre.CsvRow(
            line_number=2, date='01/15/2026', description='Walmart',
            check_number='', amount='-90.41', balance='1234.56', order='0',
            raw={'Date': '01/15/2026', 'Description': 'Walmart',
                 'Check_Number': '', 'Amount': '-90.41',
                 'Balance': '1234.56', 'Order': '0'},
            flagged='dup', duplicate_of=0,
        )
        buf = io.StringIO()
        pre.write_csv([row1], buf, include_flagged=True)
        lines = buf.getvalue().strip().split('\n')
        assert len(lines) == 2


# ---------------------------------------------------------------------------
# parse_csv
# ---------------------------------------------------------------------------

class TestParseCsv:
    def test_parses_rows(self, sample_bank_csv):
        rows = pre.parse_csv(sample_bank_csv)
        assert len(rows) == 7
        assert rows[0].raw is not None

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            pre.parse_csv(str(tmp_path / 'missing.csv'))


# ---------------------------------------------------------------------------
# parse_journal (no try/except - OSError propagates)
# ---------------------------------------------------------------------------

class TestParseJournal:
    def test_parses_transactions(self, sample_journal):
        txns = pre.parse_journal(sample_journal)
        assert len(txns) == 7

    def test_missing_file_raises_oserror(self, tmp_path):
        with pytest.raises(OSError):
            pre.parse_journal(str(tmp_path / 'no.journal'))


# ---------------------------------------------------------------------------
# resolve_journal (returns None on failure)
# ---------------------------------------------------------------------------

class TestResolveJournal:
    def test_returns_arg_file(self, sample_journal):
        assert pre.resolve_journal(sample_journal) == sample_journal

    def test_returns_none_when_no_file(self, tmp_path, monkeypatch):
        monkeypatch.delenv('LEDGER_FILE', raising=False)
        monkeypatch.chdir(tmp_path)
        result = pre.resolve_journal(None, required=False)
        assert result is None


# ---------------------------------------------------------------------------
# normalize_headers
# ---------------------------------------------------------------------------

class TestNormalizeHeaders:
    def test_canonical_passthrough(self):
        """Already-canonical headers map to themselves."""
        raw = ['Date', 'Description', 'Check_Number', 'Amount', 'Balance', 'Order']
        hmap, fold = pre.normalize_headers(raw)
        assert fold == []
        for h in raw:
            assert hmap[h] == h

    def test_space_to_underscore(self):
        """'Check Number' (space) maps to 'Check_Number'."""
        hmap, fold = pre.normalize_headers(['Check Number'])
        assert hmap['Check Number'] == 'Check_Number'
        assert fold == []

    def test_case_insensitive(self):
        """Headers are matched case-insensitively."""
        hmap, _ = pre.normalize_headers(['DATE', 'description', 'AMOUNT'])
        assert hmap['DATE'] == 'Date'
        assert hmap['description'] == 'Description'
        assert hmap['AMOUNT'] == 'Amount'

    def test_fold_columns_detected(self):
        """Payee, Notes etc. are marked for folding into Description."""
        hmap, fold = pre.normalize_headers(
            ['Date', 'Description', 'Amount', 'Payee', 'Notes'],
        )
        assert 'Payee' in fold
        assert 'Notes' in fold
        assert hmap['Payee'] == pre._FOLD_SENTINEL
        assert hmap['Notes'] == pre._FOLD_SENTINEL

    def test_unknown_columns_dropped(self):
        """Unknown headers are not in the map."""
        hmap, fold = pre.normalize_headers(['Date', 'FooBar', 'Amount'])
        assert 'FooBar' not in hmap
        assert 'FooBar' not in fold
        assert hmap['Date'] == 'Date'
        assert hmap['Amount'] == 'Amount'

    def test_transaction_date_alias(self):
        hmap, _ = pre.normalize_headers(['Transaction Date'])
        assert hmap['Transaction Date'] == 'Date'

    def test_merchant_alias_folds(self):
        hmap, fold = pre.normalize_headers(['Merchant'])
        assert 'Merchant' in fold
        assert hmap['Merchant'] == pre._FOLD_SENTINEL


# ---------------------------------------------------------------------------
# _normalize_row
# ---------------------------------------------------------------------------

class TestNormalizeRow:
    def test_remaps_keys(self):
        raw = {'Check Number': '1234', 'Date': '01/15/2026',
               'Description': 'Test', 'Amount': '-50.00',
               'Balance': '100.00', 'Order': '0'}
        hmap, fold = pre.normalize_headers(list(raw.keys()))
        out = pre._normalize_row(raw, hmap, fold)
        assert 'Check_Number' in out
        assert out['Check_Number'] == '1234'
        assert 'Check Number' not in out

    def test_folds_payee_into_description(self):
        raw = {'Date': '01/15/2026', 'Description': 'Purchase',
               'Amount': '-20.00', 'Payee': 'ACME Corp'}
        hmap, fold = pre.normalize_headers(list(raw.keys()))
        out = pre._normalize_row(raw, hmap, fold)
        assert 'Purchase' in out['Description']
        assert 'ACME Corp' in out['Description']
        assert '|' in out['Description']

    def test_fold_skips_duplicate_of_description(self):
        raw = {'Date': '01/15/2026', 'Description': 'ACME Corp',
               'Amount': '-20.00', 'Payee': 'ACME Corp'}
        hmap, fold = pre.normalize_headers(list(raw.keys()))
        out = pre._normalize_row(raw, hmap, fold)
        assert out['Description'] == 'ACME Corp'

    def test_fold_skips_empty_values(self):
        raw = {'Date': '01/15/2026', 'Description': 'Purchase',
               'Amount': '-20.00', 'Payee': '', 'Notes': '  '}
        hmap, fold = pre.normalize_headers(list(raw.keys()))
        out = pre._normalize_row(raw, hmap, fold)
        assert out['Description'] == 'Purchase'

    def test_all_canonical_columns_present(self):
        raw = {'Date': '01/15/2026', 'Amount': '-20.00'}
        hmap, fold = pre.normalize_headers(list(raw.keys()))
        out = pre._normalize_row(raw, hmap, fold)
        for col in CSV_COLUMNS:
            assert col in out


# ---------------------------------------------------------------------------
# parse_csv with space headers (integration)
# ---------------------------------------------------------------------------

class TestParseCsvSpaceHeaders:
    def test_space_header_round_trip(self, tmp_path):
        """CSV with 'Check Number' (space) parses and writes without error."""
        content = textwrap.dedent("""\
            Date,Description,Check Number,Amount,Balance,Order
            01/15/2026,Walmart,,-90.41,1234.56,0
            01/16/2026,Payroll,,3500.00,4734.56,1
        """)
        csv_path = tmp_path / "space_header.csv"
        csv_path.write_text(content)

        rows = pre.parse_csv(str(csv_path))
        assert len(rows) == 2
        assert rows[0].description == 'Walmart'
        assert 'Check_Number' in rows[0].raw
        assert 'Check Number' not in rows[0].raw

        buf = io.StringIO()
        pre.write_csv(rows, buf)
        output = buf.getvalue()
        assert 'Check_Number' in output.split('\n')[0]

    def test_fold_payee_into_description(self, tmp_path):
        """CSV with a Payee column folds it into Description."""
        content = textwrap.dedent("""\
            Date,Description,Amount,Payee
            01/15/2026,Card purchase,-90.41,Walmart
        """)
        csv_path = tmp_path / "payee.csv"
        csv_path.write_text(content)

        rows = pre.parse_csv(str(csv_path))
        assert len(rows) == 1
        assert 'Walmart' in rows[0].description
        assert 'Card purchase' in rows[0].description

    def test_existing_underscore_headers_unchanged(self, sample_bank_csv):
        """Existing fixtures with Check_Number still work."""
        rows = pre.parse_csv(sample_bank_csv)
        assert len(rows) == 7
        for row in rows:
            assert set(row.raw.keys()) <= set(CSV_COLUMNS)


# ---------------------------------------------------------------------------
# clean_row only canonical keys
# ---------------------------------------------------------------------------

class TestCleanRowCanonicalKeys:
    def test_only_canonical_keys(self):
        row = pre.CsvRow(
            line_number=2, date='01/15/2026', description='Walmart',
            check_number='', amount='-$90.41', balance='$1,234.56',
            order='0',
            raw={'Date': '01/15/2026', 'Description': 'Walmart',
                 'Check_Number': '', 'Amount': '-$90.41',
                 'Balance': '$1,234.56', 'Order': '0',
                 'ExtraJunk': 'should be dropped'},
        )
        out = pre.clean_row(row)
        assert 'ExtraJunk' not in out
        assert set(out.keys()) <= set(CSV_COLUMNS)

    def test_write_csv_with_extra_raw_key_no_crash(self):
        row = pre.CsvRow(
            line_number=2, date='01/15/2026', description='Walmart',
            check_number='', amount='-90.41', balance='1234.56',
            order='0',
            raw={'Date': '01/15/2026', 'Description': 'Walmart',
                 'Check_Number': '', 'Amount': '-90.41',
                 'Balance': '1234.56', 'Order': '0',
                 'Check Number': ''},
        )
        buf = io.StringIO()
        pre.write_csv([row], buf)
