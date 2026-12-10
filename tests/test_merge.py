"""Tests for hl_merge -- CSV merge and deduplication."""
from __future__ import annotations

import csv
import io
import os
import textwrap

import pytest

from hl.hl_merge import CsvRow, merge_rows, parse_csv, write_csv, main


# ── Helpers ──────────────────────────────────────────────────────────


def _row(
    date="01/15/2026",
    description="Walmart",
    amount="-$90.41",
    balance="$1,234.56",
    check_number="",
    order="0",
    source_file="test.csv",
    line_number=2,
) -> CsvRow:
    return CsvRow(
        source_file=source_file,
        line_number=line_number,
        date=date,
        description=description,
        check_number=check_number,
        amount=amount,
        balance=balance,
        order=order,
    )


# ── CsvRow properties ───────────────────────────────────────────────


class TestCsvRowProperties:
    def test_clean_description_collapses_whitespace(self):
        r = _row(description="SHELL   OIL  Station")
        assert r.clean_description == "SHELL OIL Station"

    def test_clean_amount_strips_dollar(self):
        r = _row(amount="-$90.41")
        assert r.clean_amount == "-90.41"

    def test_fingerprint_format(self):
        r = _row(date="01/15/2026", amount="-$90.41", description="Walmart")
        assert r.fingerprint == "01/15/2026|-90.41|Walmart"

    def test_sort_key_mm_dd_yyyy(self):
        r = _row(date="01/15/2026", description="Walmart")
        assert r.sort_key == ("2026", "01", "15", "Walmart")

    def test_sort_key_non_standard(self):
        r = _row(date="2026-01-15", description="Walmart")
        assert r.sort_key == ("2026-01-15", "Walmart")

    def test_clean_description_already_clean(self):
        r = _row(description="Clean String")
        assert r.clean_description == "Clean String"


# ── merge_rows ───────────────────────────────────────────────────────


class TestMergeRows:
    def test_no_duplicates(self):
        rows = [
            _row(date="01/15/2026", description="Walmart", amount="-$90.41"),
            _row(date="01/16/2026", description="Kroger", amount="-$67.30"),
        ]
        merged, dups, conflicts = merge_rows(rows)
        assert len(merged) == 2
        assert dups == 0
        assert conflicts == []

    def test_exact_duplicates_removed(self):
        r1 = _row(date="01/15/2026", description="Walmart", amount="-$90.41")
        r2 = _row(date="01/15/2026", description="Walmart", amount="-$90.41",
                  source_file="other.csv", line_number=3)
        merged, dups, conflicts = merge_rows([r1, r2])
        assert len(merged) == 1
        assert dups == 1

    def test_balance_conflict_detected(self):
        r1 = _row(balance="$100.00")
        r2 = _row(balance="$200.00", source_file="other.csv", line_number=3)
        merged, dups, conflicts = merge_rows([r1, r2])
        assert len(conflicts) == 1
        assert dups == 1

    def test_empty_input(self):
        merged, dups, conflicts = merge_rows([])
        assert merged == []
        assert dups == 0

    def test_sorted_by_date(self):
        r1 = _row(date="01/20/2026", description="Later")
        r2 = _row(date="01/10/2026", description="Earlier", amount="-$50.00")
        merged, _, _ = merge_rows([r1, r2])
        assert merged[0].clean_description == "Earlier"
        assert merged[1].clean_description == "Later"


# ── write_csv ────────────────────────────────────────────────────────


class TestWriteCsv:
    def test_header_and_rows(self):
        rows = [_row()]
        buf = io.StringIO()
        write_csv(rows, buf)
        buf.seek(0)
        reader = csv.DictReader(buf)
        result = list(reader)
        assert len(result) == 1
        assert result[0]["Date"] == "01/15/2026"
        assert result[0]["Description"] == "Walmart"

    def test_empty_rows(self):
        buf = io.StringIO()
        write_csv([], buf)
        buf.seek(0)
        reader = csv.DictReader(buf)
        assert list(reader) == []

    def test_amount_stripped(self):
        rows = [_row(amount="-$90.41")]
        buf = io.StringIO()
        write_csv(rows, buf)
        buf.seek(0)
        reader = csv.DictReader(buf)
        result = list(reader)
        assert "$" not in result[0]["Amount"]


# ── parse_csv ────────────────────────────────────────────────────────


class TestParseCsv:
    def test_basic_parse(self, sample_bank_csv):
        rows = parse_csv(sample_bank_csv)
        assert len(rows) == 7
        assert rows[0].date == "01/15/2026"

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            parse_csv(str(tmp_path / "nonexistent.csv"))

    def test_source_file_set(self, sample_bank_csv):
        rows = parse_csv(sample_bank_csv)
        assert rows[0].source_file == sample_bank_csv


# ── CLI ──────────────────────────────────────────────────────────────


class TestCli:
    def test_dry_run(self, sample_bank_csv):
        rc = main([sample_bank_csv, "--dry-run"])
        assert rc == 0

    def test_missing_file(self, tmp_path):
        rc = main([str(tmp_path / "no.csv")])
        assert rc == 1

    def test_output_to_file(self, sample_bank_csv, tmp_path):
        out = str(tmp_path / "merged.csv")
        rc = main([sample_bank_csv, "-o", out])
        assert rc == 0
        assert os.path.isfile(out)
