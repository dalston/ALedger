"""Tests for filename convention helpers in hl_import_config."""
from __future__ import annotations

import pytest

from hl.hl_import_config import (
    ParsedDownloadFilename,
    build_download_filename,
    build_journal_filename,
    parse_download_filename,
    slugify,
)


# ── slugify ──────────────────────────────────────────────────────────


class TestSlugify:
    def test_spaces_become_underscores(self):
        assert slugify("Prosperity Bank") == "Prosperity_Bank"

    def test_already_clean(self):
        assert slugify("Checking") == "Checking"

    def test_multiple_spaces(self):
        assert slugify("My  Big  Bank") == "My__Big__Bank"

    def test_no_spaces(self):
        assert slugify("NoBlanks") == "NoBlanks"

    def test_empty_string(self):
        assert slugify("") == ""


# ── build_download_filename ──────────────────────────────────────────


class TestBuildDownloadFilename:
    def test_basic(self):
        result = build_download_filename(
            "Prosperity Bank", "Checking",
            "2026-03-01", "2026-03-16",
            "export_20260316.csv",
        )
        assert result == "Prosperity_Bank-Checking-2026-03-01-to-2026-03-16-export_20260316.csv"

    def test_savings_account(self):
        result = build_download_filename(
            "Prosperity Bank", "Savings 1",
            "2026-01-01", "2026-01-31",
            "export_20260131.csv",
        )
        assert result == "Prosperity_Bank-Savings_1-2026-01-01-to-2026-01-31-export_20260131.csv"

    def test_already_slugified(self):
        result = build_download_filename(
            "Prosperity_Bank", "Checking",
            "2026-03-01", "2026-03-16",
            "export.csv",
        )
        assert result == "Prosperity_Bank-Checking-2026-03-01-to-2026-03-16-export.csv"


# ── parse_download_filename ──────────────────────────────────────────


class TestParseDownloadFilename:
    def test_standard_format(self):
        parsed = parse_download_filename(
            "Prosperity_Bank-Checking-2026-03-01-to-2026-03-16-export_20260316.csv"
        )
        assert parsed is not None
        assert parsed.institution == "Prosperity_Bank"
        assert parsed.account == "Checking"
        assert parsed.begin == "2026-03-01"
        assert parsed.end == "2026-03-16"
        assert parsed.original == "export_20260316.csv"

    def test_with_directory_prefix(self):
        parsed = parse_download_filename(
            "import/Prosperity_Bank-Checking-2026-03-01-to-2026-03-16-export.csv"
        )
        assert parsed is not None
        assert parsed.institution == "Prosperity_Bank"
        assert parsed.account == "Checking"

    def test_old_format_returns_none(self):
        assert parse_download_filename("export_20260316.csv") is None

    def test_prefix_only_returns_none(self):
        assert parse_download_filename("YChecking-x0697-export_20260316.csv") is None

    def test_savings_account(self):
        parsed = parse_download_filename(
            "Prosperity_Bank-Savings_2-2026-02-01-to-2026-02-28-export.csv"
        )
        assert parsed is not None
        assert parsed.account == "Savings_2"
        assert parsed.begin == "2026-02-01"
        assert parsed.end == "2026-02-28"

    def test_empty_string(self):
        assert parse_download_filename("") is None

    def test_frozen_dataclass(self):
        parsed = parse_download_filename(
            "Prosperity_Bank-Checking-2026-03-01-to-2026-03-16-export.csv"
        )
        assert parsed is not None
        with pytest.raises(AttributeError):
            parsed.institution = "Other"  # type: ignore[misc]


# ── build_journal_filename ───────────────────────────────────────────


class TestBuildJournalFilename:
    def test_basic(self):
        result = build_journal_filename("2026", "Prosperity Bank", "Checking")
        assert result == "2026-Prosperity_Bank-Checking.journal"

    def test_savings(self):
        result = build_journal_filename("2026", "Prosperity Bank", "Savings 2")
        assert result == "2026-Prosperity_Bank-Savings_2.journal"

    def test_already_slugified(self):
        result = build_journal_filename("2026", "Prosperity_Bank", "Checking")
        assert result == "2026-Prosperity_Bank-Checking.journal"


# ── Round-trip ───────────────────────────────────────────────────────


class TestRoundTrip:
    def test_build_then_parse(self):
        built = build_download_filename(
            "Prosperity Bank", "Checking",
            "2026-03-01", "2026-03-16",
            "export_20260316.csv",
        )
        parsed = parse_download_filename(built)
        assert parsed is not None
        assert parsed.institution == "Prosperity_Bank"
        assert parsed.account == "Checking"
        assert parsed.begin == "2026-03-01"
        assert parsed.end == "2026-03-16"
        assert parsed.original == "export_20260316.csv"

    def test_journal_from_parsed_download(self):
        parsed = parse_download_filename(
            "Prosperity_Bank-Savings_1-2026-01-15-to-2026-02-15-export.csv"
        )
        assert parsed is not None
        jname = build_journal_filename(
            parsed.begin[:4], parsed.institution, parsed.account,
        )
        assert jname == "2026-Prosperity_Bank-Savings_1.journal"
