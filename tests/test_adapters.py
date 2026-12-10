"""Tests for hl_adapters — pluggable CSV acquisition adapters."""
from __future__ import annotations

import os
import textwrap
from unittest.mock import patch, MagicMock

import pytest

from hl.hl_adapters import (
    BaseAdapter,
    get_adapter,
    register_adapter,
    available_adapters,
)
from hl.hl_adapters.api_adapter import ApiAdapter
from hl.hl_adapters.manual_adapter import ManualAdapter
from hl.hl_adapters.playwright_adapter import PlaywrightAdapter


# ── Registry tests ────────────────────────────────────────────────────


class TestAdapterRegistry:
    def test_available_adapters(self):
        names = available_adapters()
        assert "playwright" in names
        assert "manual" in names
        assert "api" in names

    def test_get_adapter_playwright(self):
        adapter = get_adapter("playwright")
        assert isinstance(adapter, PlaywrightAdapter)

    def test_get_adapter_manual(self):
        adapter = get_adapter("manual")
        assert isinstance(adapter, ManualAdapter)

    def test_get_adapter_api(self):
        adapter = get_adapter("api")
        assert isinstance(adapter, ApiAdapter)

    def test_unknown_raises(self):
        with pytest.raises(ValueError, match="Unknown export method"):
            get_adapter("nonexistent")

    def test_register_custom(self):
        class CustomAdapter(BaseAdapter):
            def acquire(self, institution, account, output_dir, **kw):
                return "/tmp/custom.csv"
            def detect_columns(self, csv_path):
                return {}

        register_adapter("custom_test", CustomAdapter)
        try:
            assert "custom_test" in available_adapters()
            adapter = get_adapter("custom_test")
            assert isinstance(adapter, CustomAdapter)
        finally:
            from hl.hl_adapters import _ADAPTERS
            _ADAPTERS.pop("custom_test", None)


# ── ApiAdapter tests ──────────────────────────────────────────────────


class TestApiAdapter:
    def test_acquire_missing_credentials_raises(self):
        adapter = ApiAdapter()
        with pytest.raises(ValueError, match="client_id and secret"):
            adapter.acquire({"api": {"provider": "plaid"}}, {}, "/tmp")

    def test_detect_columns_returns_dict(self, tmp_path):
        import csv as _csv
        csv_path = str(tmp_path / "test.csv")
        with open(csv_path, "w", newline="") as f:
            w = _csv.writer(f)
            w.writerow(["Date", "Description", "Amount"])
            w.writerow(["2026-01-01", "Test", "10.00"])
        adapter = ApiAdapter()
        cols = adapter.detect_columns(csv_path)
        assert isinstance(cols, dict) and cols


# ── ManualAdapter tests ──────────────────────────────────────────────


class TestManualAdapter:
    def test_finds_matching_csv(self, tmp_path):
        csv1 = tmp_path / "export_old.csv"
        csv2 = tmp_path / "export_new.csv"
        csv1.write_text("a,b\n1,2\n")
        csv2.write_text("a,b\n3,4\n")
        os.utime(csv1, (1000, 1000))
        os.utime(csv2, (2000, 2000))

        adapter = ManualAdapter()
        account = {"csv_patterns": ["export_*.csv"]}
        result = adapter.acquire({}, account, str(tmp_path))
        assert result == str(csv2)

    def test_no_match_raises(self, tmp_path):
        adapter = ManualAdapter()
        account = {"csv_patterns": ["export_*.csv"]}
        with pytest.raises(FileNotFoundError, match="No CSV"):
            adapter.acquire({}, account, str(tmp_path))

    def test_dry_run_returns_none(self, tmp_path):
        csv = tmp_path / "export_test.csv"
        csv.write_text("a,b\n1,2\n")
        adapter = ManualAdapter()
        account = {"csv_patterns": ["export_*.csv"]}
        result = adapter.acquire({}, account, str(tmp_path), dry_run=True)
        assert result is None

    def test_default_patterns(self, tmp_path):
        csv = tmp_path / "something.csv"
        csv.write_text("a,b\n1,2\n")
        adapter = ManualAdapter()
        result = adapter.acquire({}, {}, str(tmp_path))
        assert result == str(csv)

    def test_detect_columns_with_classify(self, tmp_path):
        csv = tmp_path / "test.csv"
        csv.write_text("Date,Description,Amount\n2026-01-01,Test,100\n")
        adapter = ManualAdapter()
        result = adapter.detect_columns(str(csv))
        assert isinstance(result, dict)

    def test_detect_columns_missing_file(self, tmp_path):
        adapter = ManualAdapter()
        result = adapter.detect_columns(str(tmp_path / "nonexistent.csv"))
        assert result == {}


# ── PlaywrightAdapter tests ──────────────────────────────────────────


class TestPlaywrightAdapter:
    def test_acquire_no_url_raises(self):
        adapter = PlaywrightAdapter()
        inst = {"download": {}}
        with pytest.raises(ValueError, match="No bank_url"):
            adapter.acquire(inst, {}, "/tmp")

    def test_acquire_no_download_block_raises(self):
        adapter = PlaywrightAdapter()
        with pytest.raises(ValueError, match="No bank_url"):
            adapter.acquire({}, {}, "/tmp")

    @patch("hl.hl_adapters.playwright_adapter._HAS_DOWNLOAD", False)
    def test_acquire_no_download_module(self):
        adapter = PlaywrightAdapter()
        inst = {"download": {"bank_url": "https://example.com"}}
        with pytest.raises(ImportError, match="hl_bank_download"):
            adapter.acquire(inst, {}, "/tmp")

    @patch("hl.hl_adapters.playwright_adapter.download_csv")
    def test_acquire_calls_download(self, mock_dl, tmp_path):
        mock_dl.return_value = tmp_path / "export.csv"
        adapter = PlaywrightAdapter()
        inst = {
            "download": {
                "bank_url": "https://example.com/login",
                "bank_username": "user",
                "bank_password": "pass",
                "bank_date_format": "%m/%d/%Y",
            }
        }
        from datetime import date
        result = adapter.acquire(
            inst, {}, str(tmp_path),
            begin=date(2026, 1, 1), end=date(2026, 1, 31),
        )
        assert mock_dl.called
        assert result is not None

    @patch("hl.hl_adapters.playwright_adapter.download_csv")
    def test_acquire_dry_run(self, mock_dl, tmp_path):
        mock_dl.return_value = None
        adapter = PlaywrightAdapter()
        inst = {
            "download": {
                "bank_url": "https://example.com/login",
                "bank_username": "user",
                "bank_password": "pass",
            }
        }
        from datetime import date
        result = adapter.acquire(
            inst, {}, str(tmp_path),
            begin=date(2026, 1, 1), end=date(2026, 1, 31),
            dry_run=True,
        )
        assert result is None

    def test_detect_columns(self, tmp_path):
        csv = tmp_path / "test.csv"
        csv.write_text("Date,Description,Amount\n2026-01-01,Test,100\n")
        adapter = PlaywrightAdapter()
        result = adapter.detect_columns(str(csv))
        assert isinstance(result, dict)

    def test_detect_columns_missing_file(self, tmp_path):
        adapter = PlaywrightAdapter()
        result = adapter.detect_columns(str(tmp_path / "nonexistent.csv"))
        assert result == {}
