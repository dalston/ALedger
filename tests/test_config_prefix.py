"""Tests for config-prefix filename convention in download and import."""

from __future__ import annotations

import os
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_bank_download import _set_dates_and_download, DEFAULT_SELECTORS
from hl.hl_import import extract_config_prefix, get_rules_file
from hl.hl_import_config import resolve_institution


# ── extract_config_prefix ────────────────────────────────────────────


class TestExtractConfigPrefix:
    def test_prefix_with_matching_rules(self, tmp_path):
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "prosperity.rules").write_text("if\naccount2 expenses:food\n")
        csv = str(tmp_path / "import" / "prosperity-export.csv")
        assert extract_config_prefix(csv, str(tmp_path)) == "prosperity"

    def test_prefix_with_matching_journal(self, tmp_path):
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        (data_dir / "mybank.journal").write_text("")
        csv = str(tmp_path / "import" / "mybank-export.csv")
        assert extract_config_prefix(csv, str(tmp_path)) == "mybank"

    def test_no_prefix_when_no_matching_files(self, tmp_path):
        csv = str(tmp_path / "import" / "unknown-export.csv")
        assert extract_config_prefix(csv, str(tmp_path)) == ""

    def test_no_dash_returns_empty(self, tmp_path):
        csv = str(tmp_path / "import" / "export.csv")
        assert extract_config_prefix(csv, str(tmp_path)) == ""

    def test_dash_at_start_returns_empty(self, tmp_path):
        csv = str(tmp_path / "import" / "-export.csv")
        assert extract_config_prefix(csv, str(tmp_path)) == ""

    def test_basename_only(self, tmp_path):
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "import.rules").write_text("")
        assert extract_config_prefix("import-export.csv", str(tmp_path)) == "import"


# ── get_rules_file with prefix ───────────────────────────────────────


class TestGetRulesFilePrefix:
    def test_prefix_takes_priority(self, tmp_path):
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "mybank.rules").write_text("")
        csv = str(tmp_path / "import" / "mybank-export_20260316.csv")
        result = get_rules_file(csv, project_root=str(tmp_path))
        assert result == str(rules_dir / "mybank.rules")

    def test_fallback_to_existing_scan_when_no_prefix(self, tmp_path):
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "prosperity.rules").write_text("")
        csv = str(tmp_path / "import" / "export_prosperity_20260316.csv")
        result = get_rules_file(csv, project_root=str(tmp_path))
        assert result == str(rules_dir / "prosperity.rules")

    def test_no_rules_returns_none(self, tmp_path):
        csv = str(tmp_path / "import" / "export.csv")
        assert get_rules_file(csv, project_root=str(tmp_path)) is None


# ── _set_dates_and_download with prefix ──────────────────────────────


class TestDownloadPrefix:
    def _make_mock_page(self, suggested_filename="export.csv"):
        mock_download = MagicMock()
        mock_download.suggested_filename = suggested_filename
        mock_download.save_as.side_effect = (
            lambda p: open(p, "w").write("data")
        )

        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
        mock_ctx.__exit__ = MagicMock(return_value=False)
        mock_ctx.value = mock_download

        mock_page = MagicMock()
        mock_page.expect_download.return_value = mock_ctx
        return mock_page

    def test_prefix_prepended_to_filename(self, tmp_path):
        mock_page = self._make_mock_page("export_20260316.csv")
        sels = {**DEFAULT_SELECTORS, "download_format": ""}
        result = _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 16),
            date_format="%m/%d/%Y",
            selectors=sels,
            output_dir=tmp_path,
            timeout=30,
            dry_run=False,
            filename_prefix="import",
        )
        assert result == tmp_path / "import-export_20260316.csv"

    def test_empty_prefix_no_change(self, tmp_path):
        mock_page = self._make_mock_page("export.csv")
        sels = {**DEFAULT_SELECTORS, "download_format": ""}
        result = _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=sels,
            output_dir=tmp_path,
            timeout=30,
            dry_run=False,
            filename_prefix="",
        )
        assert result == tmp_path / "export.csv"

    def test_default_prefix_no_change(self, tmp_path):
        mock_page = self._make_mock_page("export.csv")
        sels = {**DEFAULT_SELECTORS, "download_format": ""}
        result = _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=sels,
            output_dir=tmp_path,
            timeout=30,
            dry_run=False,
        )
        assert result == tmp_path / "export.csv"


# ── resolve_institution with prefixed CSV ────────────────────────────


class TestResolveInstitutionPrefix:
    def test_prefixed_csv_matches_via_stripped_name(self):
        config = {
            "institutions": {
                "prosperity": {
                    "accounts": [
                        {
                            "id": "checking",
                            "csv_patterns": ["export_*.csv"],
                            "ledger_account": "assets:bank:checking",
                        }
                    ]
                }
            }
        }
        inst_key, acct = resolve_institution(
            config, csv_path="import-export_20260316.csv")
        assert inst_key == "prosperity"
        assert acct["id"] == "checking"

    def test_unprefixed_csv_still_matches(self):
        config = {
            "institutions": {
                "prosperity": {
                    "accounts": [
                        {
                            "id": "checking",
                            "csv_patterns": ["export_*.csv"],
                            "ledger_account": "assets:bank:checking",
                        }
                    ]
                }
            }
        }
        inst_key, acct = resolve_institution(
            config, csv_path="export_20260316.csv")
        assert inst_key == "prosperity"
        assert acct["id"] == "checking"

    def test_direct_match_preferred_over_stripped(self):
        config = {
            "institutions": {
                "bankA": {
                    "accounts": [
                        {
                            "id": "a",
                            "csv_patterns": ["import-export_*.csv"],
                        }
                    ]
                },
                "bankB": {
                    "accounts": [
                        {
                            "id": "b",
                            "csv_patterns": ["export_*.csv"],
                        }
                    ]
                },
            }
        }
        inst_key, acct = resolve_institution(
            config, csv_path="import-export_20260316.csv")
        assert inst_key == "bankA"
        assert acct["id"] == "a"
