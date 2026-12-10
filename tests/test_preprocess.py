"""Tests for hl.hl_preprocess — CSV cleaning and normalization."""
from __future__ import annotations

import csv
import io

import pytest

from hl.hl_preprocess import (
    CsvRow,
    normalize_headers,
    detect_intra_duplicates,
    clean_row,
    write_csv,
)


# ── Helpers ─────────────────────────────────────────────────────────────

def _row(line=1, date='01/15/2026', desc='WALMART SUPERCENTER',
         amount='$-42.50', balance='$1,000.00', check='', order='',
         raw=None, flagged='', duplicate_of=0):
    if raw is None:
        raw = {
            'Date': date, 'Description': desc, 'Check Number': check,
            'Amount': amount, 'Balance': balance, 'Order': order,
        }
    return CsvRow(
        line_number=line, date=date, description=desc,
        check_number=check, amount=amount, balance=balance,
        order=order, raw=raw, flagged=flagged,
        duplicate_of=duplicate_of,
    )


# ── CsvRow ──────────────────────────────────────────────────────────────

class TestCsvRow:
    def test_clean_amount(self):
        row = _row(amount='$-42.50')
        assert row.clean_amount == '-42.50'

    def test_clean_amount_no_dollar(self):
        row = _row(amount='100.00')
        assert row.clean_amount == '100.00'

    def test_clean_description_collapses_whitespace(self):
        row = _row(desc='  WALMART   SUPERCENTER  ')
        assert row.clean_description == 'WALMART SUPERCENTER'

    def test_fingerprint_format(self):
        row = _row(date='01/15/2026', amount='$-42.50',
                   desc='WALMART SUPERCENTER')
        fp = row.fingerprint
        assert fp == '01/15/2026|-42.50|WALMART SUPERCENTER'

    def test_fingerprint_consistent(self):
        r1 = _row(date='01/15/2026', amount='$-42.50', desc='WALMART')
        r2 = _row(date='01/15/2026', amount='$-42.50', desc='WALMART')
        assert r1.fingerprint == r2.fingerprint


# ── normalize_headers ───────────────────────────────────────────────────

class TestNormalizeHeaders:
    def test_canonical_mapping(self):
        hmap, fold = normalize_headers(['Date', 'Description', 'Amount'])
        assert hmap['Date'] == 'Date'
        assert hmap['Description'] == 'Description'
        assert hmap['Amount'] == 'Amount'
        assert fold == []

    def test_alias_mapping(self):
        hmap, fold = normalize_headers(['date', 'description', 'amount'])
        assert hmap['date'] == 'Date'
        assert hmap['description'] == 'Description'
        assert hmap['amount'] == 'Amount'

    def test_unknown_header_dropped(self):
        hmap, fold = normalize_headers(['Date', 'FooBar'])
        assert 'Date' in hmap
        assert 'FooBar' not in hmap

    def test_empty_input(self):
        hmap, fold = normalize_headers([])
        assert hmap == {}
        assert fold == []


# ── detect_intra_duplicates ─────────────────────────────────────────────

class TestDetectIntraDuplicates:
    def test_no_duplicates(self):
        rows = [
            _row(line=1, date='01/15/2026', amount='$-42.50', desc='WALMART'),
            _row(line=2, date='01/16/2026', amount='$-30.00', desc='TARGET'),
        ]
        assert detect_intra_duplicates(rows) == 0
        assert all(r.flagged == '' for r in rows)

    def test_exact_duplicate_flagged(self):
        rows = [
            _row(line=1, date='01/15/2026', amount='$-42.50', desc='WALMART'),
            _row(line=2, date='01/15/2026', amount='$-42.50', desc='WALMART'),
        ]
        count = detect_intra_duplicates(rows)
        assert count == 1
        assert rows[0].flagged == ''
        assert rows[1].flagged == 'intra-csv-duplicate'
        assert rows[1].duplicate_of == 1

    def test_different_amounts_not_flagged(self):
        rows = [
            _row(line=1, date='01/15/2026', amount='$-42.50', desc='WALMART'),
            _row(line=2, date='01/15/2026', amount='$-99.99', desc='WALMART'),
        ]
        assert detect_intra_duplicates(rows) == 0

    def test_triple_duplicate(self):
        rows = [
            _row(line=1, date='01/15/2026', amount='$-10.00', desc='A'),
            _row(line=2, date='01/15/2026', amount='$-10.00', desc='A'),
            _row(line=3, date='01/15/2026', amount='$-10.00', desc='A'),
        ]
        count = detect_intra_duplicates(rows)
        assert count == 2


# ── clean_row ───────────────────────────────────────────────────────────

class TestCleanRow:
    def test_canonical_keys_only(self):
        row = _row()
        result = clean_row(row)
        assert 'Date' in result
        assert 'Description' in result
        assert 'Amount' in result

    def test_amount_cleaned(self):
        row = _row(amount='$-42.50')
        result = clean_row(row)
        assert result['Amount'] == '-42.50'

    def test_description_cleaned(self):
        row = _row(desc='  WALMART   STORE  ')
        result = clean_row(row)
        assert result['Description'] == 'WALMART STORE'

    def test_balance_stripped(self):
        row = _row(balance='$1,000.00')
        row.raw['Balance'] = '$1,000.00'
        result = clean_row(row)
        assert result['Balance'] == '1,000.00'


# ── write_csv ───────────────────────────────────────────────────────────

class TestWriteCsv:
    def test_writes_header_and_rows(self):
        rows = [_row(line=1)]
        buf = io.StringIO()
        write_csv(rows, buf)
        buf.seek(0)
        reader = csv.DictReader(buf)
        output = list(reader)
        assert len(output) == 1
        assert 'Date' in output[0]

    def test_excludes_flagged_by_default(self):
        rows = [
            _row(line=1),
            _row(line=2, flagged='intra-csv-duplicate'),
        ]
        buf = io.StringIO()
        write_csv(rows, buf)
        buf.seek(0)
        reader = csv.DictReader(buf)
        assert len(list(reader)) == 1

    def test_includes_flagged_when_requested(self):
        rows = [
            _row(line=1),
            _row(line=2, flagged='intra-csv-duplicate'),
        ]
        buf = io.StringIO()
        write_csv(rows, buf, include_flagged=True)
        buf.seek(0)
        reader = csv.DictReader(buf)
        assert len(list(reader)) == 2
