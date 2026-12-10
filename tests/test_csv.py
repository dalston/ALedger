"""Tests for hl_csv -- shared CSV and file utilities."""
from __future__ import annotations

import os
import textwrap
from decimal import Decimal

import pytest

from hl.hl_csv import (
    COL_DATE,
    COL_DESCRIPTION,
    COL_AMOUNT,
    COL_BALANCE,
    COL_CHECK_NUMBER,
    COL_ORDER,
    CSV_COLUMNS,
    ZERO,
    csv_date_to_iso,
    parse_amount,
    strip_currency,
    write_atomic,
    resolve_journal,
    main,
)


# ── Constants ────────────────────────────────────────────────────────


class TestConstants:
    def test_csv_columns_count(self):
        assert len(CSV_COLUMNS) == 6

    def test_csv_columns_contains_standard(self):
        for name in ("Date", "Description", "Check_Number", "Amount", "Balance", "Order"):
            assert name in CSV_COLUMNS

    def test_zero_is_decimal(self):
        assert ZERO == Decimal("0")

    def test_col_constants(self):
        assert COL_DATE == "Date"
        assert COL_DESCRIPTION == "Description"
        assert COL_AMOUNT == "Amount"
        assert COL_BALANCE == "Balance"
        assert COL_CHECK_NUMBER == "Check_Number"
        assert COL_ORDER == "Order"


# ── strip_currency ───────────────────────────────────────────────────


class TestStripCurrency:
    def test_dollar_sign(self):
        assert strip_currency("$1,234.56") == "1234.56"

    def test_negative_dollar(self):
        assert strip_currency("-$90.41") == "-90.41"

    def test_euro(self):
        assert strip_currency("\u20ac500.00") == "500.00"

    def test_plain_number(self):
        assert strip_currency("42.00") == "42.00"

    def test_empty_string(self):
        assert strip_currency("") == ""

    def test_only_symbol(self):
        assert strip_currency("$") == ""

    def test_commas_removed(self):
        assert strip_currency("$1,000,000.99") == "1000000.99"

    def test_whitespace_stripped(self):
        assert strip_currency("  $50.00  ") == "50.00"


# ── csv_date_to_iso ──────────────────────────────────────────────────


class TestCsvDateToIso:
    def test_standard_conversion(self):
        assert csv_date_to_iso("01/15/2026") == "2026-01-15"

    def test_single_digit_month_day(self):
        assert csv_date_to_iso("1/5/2026") == "2026-01-05"

    def test_iso_passthrough(self):
        assert csv_date_to_iso("2026-01-15") == "2026-01-15"

    def test_two_part_passthrough(self):
        assert csv_date_to_iso("2026-01") == "2026-01"

    def test_empty_string(self):
        assert csv_date_to_iso("") == ""

    def test_december(self):
        assert csv_date_to_iso("12/31/2025") == "2025-12-31"


# ── parse_amount ─────────────────────────────────────────────────────


class TestParseAmount:
    def test_positive_dollar(self):
        assert parse_amount("$1,234.56") == Decimal("1234.56")

    def test_negative_dollar(self):
        assert parse_amount("-$90.41") == Decimal("-90.41")

    def test_plain_number(self):
        assert parse_amount("42.00") == Decimal("42.00")

    def test_empty_string(self):
        assert parse_amount("") == ZERO

    def test_unparsable(self):
        assert parse_amount("not-a-number") == ZERO

    def test_negative_no_currency(self):
        assert parse_amount("-42.00") == Decimal("-42.00")

    def test_large_amount(self):
        assert parse_amount("$999,999.99") == Decimal("999999.99")

    def test_zero(self):
        assert parse_amount("$0.00") == ZERO

    def test_euro_amount(self):
        assert parse_amount("\u20ac123.45") == Decimal("123.45")


# ── write_atomic ─────────────────────────────────────────────────────


class TestWriteAtomic:
    def test_creates_file(self, tmp_path):
        target = str(tmp_path / "output.txt")
        write_atomic(target, lambda fh: fh.write("hello\n"))
        assert os.path.isfile(target)
        with open(target) as f:
            assert f.read() == "hello\n"

    def test_overwrites_existing(self, tmp_path):
        target = str(tmp_path / "output.txt")
        with open(target, "w") as f:
            f.write("old content")
        write_atomic(target, lambda fh: fh.write("new content"))
        with open(target) as f:
            assert f.read() == "new content"

    def test_no_partial_write_on_error(self, tmp_path):
        target = str(tmp_path / "output.txt")
        with open(target, "w") as f:
            f.write("original")

        def bad_writer(fh):
            fh.write("partial")
            raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            write_atomic(target, bad_writer)
        with open(target) as f:
            assert f.read() == "original"


# ── resolve_journal ──────────────────────────────────────────────────


class TestResolveJournal:
    def test_explicit_file_returned(self):
        assert resolve_journal("/some/path.journal") == "/some/path.journal"

    def test_env_var(self, tmp_path, monkeypatch):
        j = tmp_path / "env.journal"
        j.write_text("")
        monkeypatch.setenv("LEDGER_FILE", str(j))
        monkeypatch.chdir(tmp_path)
        assert resolve_journal() == str(j)

    def test_cwd_main_journal(self, tmp_path, monkeypatch):
        j = tmp_path / "main.journal"
        j.write_text("")
        monkeypatch.delenv("LEDGER_FILE", raising=False)
        monkeypatch.chdir(tmp_path)
        assert resolve_journal() == "main.journal"

    def test_required_exits(self, tmp_path, monkeypatch):
        monkeypatch.delenv("LEDGER_FILE", raising=False)
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit):
            resolve_journal(required=True)

    def test_not_required_returns_none(self, tmp_path, monkeypatch):
        monkeypatch.delenv("LEDGER_FILE", raising=False)
        monkeypatch.chdir(tmp_path)
        assert resolve_journal(required=False) is None


# ── CLI ──────────────────────────────────────────────────────────────


class TestCli:
    def test_verify_returns_zero(self):
        assert main(["--verify"]) == 0

    def test_help_returns_zero(self):
        assert main([]) == 0
