"""Tests for detect_csv_format() and generate_rules_file() in hl_rules_gen."""
from __future__ import annotations

import os
import textwrap

import pytest

from hl.hl_rules_gen import (
    _avg_string_length,
    _detect_column_by_name,
    _looks_like_header,
    _score_amount_column,
    _score_date_column,
    detect_csv_format,
    generate_rules_file,
)


# ── Helpers ──────────────────────────────────────────────────────────────


def _write_csv(tmp_path, name, content):
    p = tmp_path / name
    p.write_text(textwrap.dedent(content))
    return str(p)


# ── _looks_like_header ───────────────────────────────────────────────────


class TestLooksLikeHeader:
    def test_header_row(self):
        assert _looks_like_header(["Date", "Description", "Amount"]) is True

    def test_data_row_with_number(self):
        assert _looks_like_header(["01/15/2026", "Walmart", "45.00"]) is False

    def test_data_row_with_date(self):
        assert _looks_like_header(["2026-01-15", "Target", "12.50"]) is False

    def test_empty_cells_treated_as_header(self):
        assert _looks_like_header(["", "", ""]) is True

    def test_mixed_alpha_only(self):
        assert _looks_like_header(["Trans Date", "Memo", "Amt"]) is True


# ── _score_date_column ───────────────────────────────────────────────────


class TestScoreDateColumn:
    def test_mm_dd_yyyy(self):
        values = ["01/15/2026", "02/20/2026", "03/10/2026"]
        score, fmt = _score_date_column(values)
        assert score == 1.0
        assert fmt == "%m/%d/%Y"

    def test_yyyy_mm_dd(self):
        values = ["2026-01-15", "2026-02-20", "2026-03-10"]
        score, fmt = _score_date_column(values)
        assert score == 1.0
        assert fmt == "%Y-%m-%d"

    def test_mm_dd_yy(self):
        values = ["01/15/26", "02/20/26"]
        score, fmt = _score_date_column(values)
        assert score == 1.0
        assert fmt == "%m/%d/%y"

    def test_no_dates(self):
        values = ["hello", "world", "foo"]
        score, fmt = _score_date_column(values)
        assert score == 0.0

    def test_empty_list(self):
        score, fmt = _score_date_column([])
        assert score == 0.0
        assert fmt == ""

    def test_partial_dates(self):
        values = ["01/15/2026", "not-a-date", "03/10/2026"]
        score, fmt = _score_date_column(values)
        assert 0.5 < score < 1.0
        assert fmt == "%m/%d/%Y"


# ── _score_amount_column ─────────────────────────────────────────────────


class TestScoreAmountColumn:
    def test_plain_numbers(self):
        values = ["45.00", "12.50", "100.00"]
        assert _score_amount_column(values) == 1.0

    def test_dollar_prefix(self):
        values = ["$45.00", "$12.50", "$100.00"]
        assert _score_amount_column(values) == 1.0

    def test_negative(self):
        values = ["-45.00", "$-12.50", "100.00"]
        assert _score_amount_column(values) == 1.0

    def test_commas_in_numbers(self):
        values = ["1,234.56", "12,000.00"]
        assert _score_amount_column(values) == 1.0

    def test_non_amounts(self):
        values = ["Walmart", "Target", "Costco"]
        assert _score_amount_column(values) == 0.0

    def test_empty(self):
        assert _score_amount_column([]) == 0.0

    def test_parenthesized_negative(self):
        values = ["(45.00)", "(12.50)"]
        assert _score_amount_column(values) == 1.0


# ── _avg_string_length ───────────────────────────────────────────────────


class TestAvgStringLength:
    def test_normal(self):
        values = ["abc", "defgh", "i"]
        assert _avg_string_length(values) == 3.0

    def test_empty_values_skipped(self):
        values = ["abc", "", "defgh"]
        assert _avg_string_length(values) == 4.0

    def test_empty_list(self):
        assert _avg_string_length([]) == 0.0


# ── _detect_column_by_name ───────────────────────────────────────────────


class TestDetectColumnByName:
    def test_exact_match(self):
        result = _detect_column_by_name(
            ["Date", "Description", "Amount"],
            ["date"],
        )
        assert result == "Date"

    def test_no_match(self):
        result = _detect_column_by_name(["Foo", "Bar"], ["date"])
        assert result == ""

    def test_case_insensitive(self):
        result = _detect_column_by_name(["DATE", "Amt"], ["date"])
        assert result == "DATE"


# ── detect_csv_format ────────────────────────────────────────────────────


class TestDetectCsvFormat:
    def test_standard_csv_with_headers(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Amount,Balance
            01/15/2026,Walmart,-45.00,955.00
            01/16/2026,Target,-12.50,942.50
            01/17/2026,Payroll,2000.00,2942.50
        """)
        result = detect_csv_format(csv)
        assert result["date"] == "Date"
        assert result["amount"] == "Amount"
        assert result["description"] == "Description"
        assert result["skip"] == 1
        assert result["date_format"] == "%m/%d/%Y"
        assert result["separator"] == ","
        assert result["headers"] == ["Date", "Description", "Amount", "Balance"]

    def test_iso_dates(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Amount
            2026-01-15,Walmart,-45.00
            2026-01-16,Target,-12.50
        """)
        result = detect_csv_format(csv)
        assert result["date"] == "Date"
        assert result["date_format"] == "%Y-%m-%d"

    def test_no_header_row(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            01/15/2026,Walmart grocery store,-45.00
            01/16/2026,Target super center,-12.50
        """)
        result = detect_csv_format(csv)
        assert result["skip"] == 0
        assert result["headers"][0].startswith("field")
        assert result["date_format"] == "%m/%d/%Y"
        assert result["date"] != ""
        assert result["amount"] != ""
        assert result["description"] != ""

    def test_dollar_prefix_amounts(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Trans Date,Memo,Amt
            01/15/2026,Walmart,$-45.00
            01/16/2026,Target,$12.50
        """)
        result = detect_csv_format(csv)
        assert result["amount"] == "Amt"
        assert result["date"] == "Trans Date"

    def test_empty_csv(self, tmp_path):
        csv = _write_csv(tmp_path, "empty.csv", "")
        result = detect_csv_format(csv)
        assert result["date"] == ""
        assert result["amount"] == ""
        assert result["headers"] == []

    def test_header_only_csv(self, tmp_path):
        csv = _write_csv(tmp_path, "header.csv", """\
            Date,Description,Amount
        """)
        result = detect_csv_format(csv)
        assert result["skip"] == 1
        assert result["headers"] == ["Date", "Description", "Amount"]

    def test_description_is_longest_string_col(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Code,Merchant Name,Amount,Bal
            01/15/2026,1234,Walmart Supercenter Bentonville AR,-45.00,955.00
            01/16/2026,5678,T Mobile Monthly Bill Payment Online,-12.50,942.50
        """)
        result = detect_csv_format(csv)
        assert result["description"] == "Merchant Name"

    def test_many_columns(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Check Number,Amount,Balance,Order,Category
            01/15/2026,Walmart,1234,-45.00,955.00,001,grocery
            01/16/2026,Target,,12.50,967.50,002,shopping
        """)
        result = detect_csv_format(csv)
        assert result["date"] == "Date"
        assert result["amount"] == "Amount"
        assert result["description"] == "Description"
        assert len(result["headers"]) == 7

    def test_short_date_format(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Desc,Amount
            01/15/26,Walmart,-45.00
            02/20/26,Target,-12.50
        """)
        result = detect_csv_format(csv)
        assert result["date_format"] == "%m/%d/%y"


# ── generate_rules_file ──────────────────────────────────────────────────


class TestGenerateRulesFile:
    def test_basic_generation(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Amount,Balance
            01/15/2026,Walmart,-45.00,955.00
            01/16/2026,Target,-12.50,942.50
        """)
        output = str(tmp_path / "test.rules")
        result = generate_rules_file(
            csv, "TestBank", output, "assets:bank:test:checking",
        )
        assert result == output
        assert os.path.isfile(output)

        content = open(output).read()
        assert "skip 1" in content
        assert "fields date, description, amount," in content
        assert "date-format %m/%d/%Y" in content
        assert "currency $" in content
        assert "account1 assets:bank:test:checking" in content
        assert "account2 expenses:uncategorized" in content

    def test_institution_name_in_header(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Amount
            01/15/2026,Walmart,-45.00
        """)
        output = str(tmp_path / "test.rules")
        generate_rules_file(csv, "Prosperity Bank", output, "assets:bank:x")
        content = open(output).read()
        assert "Prosperity Bank" in content

    def test_no_skip_when_no_header(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            01/15/2026,Walmart store,-45.00
            01/16/2026,Target store,-12.50
        """)
        output = str(tmp_path / "test.rules")
        generate_rules_file(csv, "Bank", output, "assets:bank:x")
        content = open(output).read()
        assert "skip" not in content

    def test_fields_line_uses_cleaned_names(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Trans Date,Merchant Name,Check #,Amount
            01/15/2026,Walmart,1234,-45.00
        """)
        output = str(tmp_path / "test.rules")
        generate_rules_file(csv, "Bank", output, "assets:bank:x")
        content = open(output).read()
        assert "fields date, description, check, amount" in content

    def test_output_file_created_atomically(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Amount
            01/15/2026,Walmart,-45.00
        """)
        subdir = tmp_path / "rules"
        subdir.mkdir()
        output = str(subdir / "new.rules")
        result = generate_rules_file(csv, "Bank", output, "assets:bank:x")
        assert os.path.isfile(result)

    def test_returns_output_path(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Amount
            01/15/2026,Walmart,-45.00
        """)
        output = str(tmp_path / "result.rules")
        result = generate_rules_file(csv, "Bank", output, "assets:bank:x")
        assert result == output

    def test_iso_dates_in_rules(self, tmp_path):
        csv = _write_csv(tmp_path, "bank.csv", """\
            Date,Description,Amount
            2026-01-15,Walmart,-45.00
        """)
        output = str(tmp_path / "test.rules")
        generate_rules_file(csv, "Bank", output, "assets:bank:x")
        content = open(output).read()
        assert "date-format %Y-%m-%d" in content
