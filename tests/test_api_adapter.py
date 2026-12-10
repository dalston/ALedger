"""Tests for api_adapter — Plaid API integration."""
from __future__ import annotations

import csv
import json
import os
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_adapters.api_adapter import (
    ApiAdapter,
    _load_cursor,
    _save_cursor,
    _sync_transactions,
    _write_transactions_csv,
)


# ── Fixtures ──────────────────────────────────────────────────────────


def _mock_plaid_transaction(
    name="Walmart",
    amount=-42.50,
    txn_date="2026-01-15",
    category=None,
    merchant_name="Walmart",
    transaction_id="txn_001",
):
    """Create a mock Plaid transaction object."""
    txn = SimpleNamespace()
    txn.name = name
    txn.amount = amount
    txn.date = txn_date
    txn.category = category or ["Shopping", "General"]
    txn.merchant_name = merchant_name
    txn.transaction_id = transaction_id
    return txn


def _mock_sync_response(added=None, has_more=False, next_cursor="cursor_abc"):
    """Create a mock Plaid transactions_sync response."""
    resp = SimpleNamespace()
    resp.added = added or []
    resp.has_more = has_more
    resp.next_cursor = next_cursor
    return resp


# ── _write_transactions_csv ───────────────────────────────────────────


class TestWriteTransactionsCsv:
    def test_writes_standard_csv(self, tmp_path):
        txns = [
            {"date": "2026-01-15", "description": "Walmart", "amount": "-42.50",
             "category": "Shopping > General", "merchant_name": "Walmart"},
            {"date": "2026-01-20", "description": "Direct Deposit", "amount": "1500.00",
             "category": "", "merchant_name": ""},
        ]
        out = str(tmp_path / "out.csv")
        result = _write_transactions_csv(txns, out)
        assert result == out
        with open(out) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert rows[0] == ["Date", "Description", "Amount", "Category", "Merchant"]
        assert rows[1] == ["2026-01-15", "Walmart", "-42.50", "Shopping > General", "Walmart"]
        assert rows[2] == ["2026-01-20", "Direct Deposit", "1500.00", "", ""]

    def test_empty_transactions(self, tmp_path):
        out = str(tmp_path / "empty.csv")
        _write_transactions_csv([], out)
        with open(out) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert rows == [["Date", "Description", "Amount", "Category", "Merchant"]]


# ── Cursor Persistence ────────────────────────────────────────────────


class TestCursorPersistence:
    def test_save_and_load(self, tmp_path):
        state_dir = str(tmp_path / "state")
        token = "access-sandbox-12345678"
        _save_cursor(state_dir, token, "cursor_xyz")
        loaded = _load_cursor(state_dir, token)
        assert loaded == "cursor_xyz"

    def test_load_missing_returns_empty(self, tmp_path):
        result = _load_cursor(str(tmp_path), "no-such-token-12345678")
        assert result == ""

    def test_load_corrupt_returns_empty(self, tmp_path):
        state_dir = str(tmp_path)
        cursor_file = os.path.join(state_dir, "plaid_cursor_12345678.json")
        with open(cursor_file, "w") as f:
            f.write("not json{{{")
        result = _load_cursor(state_dir, "token-12345678")
        assert result == ""


# ── _sync_transactions ────────────────────────────────────────────────


class TestSyncTransactions:
    def test_single_page(self):
        txn = _mock_plaid_transaction()
        resp = _mock_sync_response(added=[txn], has_more=False, next_cursor="c2")
        client = MagicMock()
        client.transactions_sync.return_value = resp

        transactions, cursor = _sync_transactions(client, "tok_123")
        assert len(transactions) == 1
        assert transactions[0]["description"] == "Walmart"
        assert Decimal(transactions[0]["amount"]) == Decimal("42.50")
        assert transactions[0]["category"] == "Shopping > General"
        assert cursor == "c2"

    def test_multi_page(self):
        txn1 = _mock_plaid_transaction(name="Store A", amount=-10.00, transaction_id="t1")
        txn2 = _mock_plaid_transaction(name="Store B", amount=-20.00, transaction_id="t2")
        resp1 = _mock_sync_response(added=[txn1], has_more=True, next_cursor="c2")
        resp2 = _mock_sync_response(added=[txn2], has_more=False, next_cursor="c3")
        client = MagicMock()
        client.transactions_sync.side_effect = [resp1, resp2]

        transactions, cursor = _sync_transactions(client, "tok_123")
        assert len(transactions) == 2
        assert cursor == "c3"

    def test_empty_response(self):
        resp = _mock_sync_response(added=[], has_more=False, next_cursor="c1")
        client = MagicMock()
        client.transactions_sync.return_value = resp

        transactions, cursor = _sync_transactions(client, "tok_123")
        assert transactions == []
        assert cursor == "c1"

    def test_amount_sign_flip(self):
        txn = _mock_plaid_transaction(amount=1500.00)
        resp = _mock_sync_response(added=[txn])
        client = MagicMock()
        client.transactions_sync.return_value = resp

        transactions, _ = _sync_transactions(client, "tok_123")
        assert Decimal(transactions[0]["amount"]) == Decimal("-1500.00")


# ── ApiAdapter ────────────────────────────────────────────────────────


class TestApiAdapter:
    def _api_cfg(self, **overrides):
        cfg = {
            "provider": "plaid",
            "client_id": "test_client_id",
            "secret": "test_secret",
            "access_token": "access-sandbox-12345678",
            "environment": "sandbox",
        }
        cfg.update(overrides)
        return cfg

    def test_missing_client_id_raises(self):
        adapter = ApiAdapter()
        inst = {"api": self._api_cfg(client_id="")}
        with pytest.raises(ValueError, match="client_id and secret"):
            adapter.acquire(inst, {}, "/tmp")

    def test_missing_secret_raises(self):
        adapter = ApiAdapter()
        inst = {"api": self._api_cfg(secret="")}
        with pytest.raises(ValueError, match="client_id and secret"):
            adapter.acquire(inst, {}, "/tmp")

    def test_missing_access_token_raises(self):
        adapter = ApiAdapter()
        inst = {"api": self._api_cfg(access_token="")}
        with pytest.raises(ValueError, match="access_token"):
            adapter.acquire(inst, {}, "/tmp")

    def test_unsupported_provider_raises(self):
        adapter = ApiAdapter()
        inst = {"api": self._api_cfg(provider="tiller")}
        with pytest.raises(NotImplementedError, match="tiller"):
            adapter.acquire(inst, {}, "/tmp")

    def test_dry_run_returns_none(self, capsys):
        adapter = ApiAdapter()
        inst = {"api": self._api_cfg()}
        result = adapter.acquire(inst, {}, "/tmp", dry_run=True)
        assert result is None
        captured = capsys.readouterr()
        assert "DRY-RUN" in captured.out

    @patch("hl.hl_adapters.api_adapter._HAS_PLAID", False)
    def test_no_plaid_raises(self):
        adapter = ApiAdapter()
        inst = {"api": self._api_cfg()}
        with pytest.raises(RuntimeError, match="plaid-python"):
            adapter.acquire(inst, {}, "/tmp")

    @patch("hl.hl_adapters.api_adapter._HAS_PLAID", True)
    @patch("hl.hl_adapters.api_adapter._build_plaid_client")
    @patch("hl.hl_adapters.api_adapter._sync_transactions")
    def test_acquire_writes_csv(self, mock_sync, mock_client, tmp_path):
        txn_data = [
            {"date": "2026-01-15", "description": "Walmart", "amount": "-42.50",
             "category": "Shopping", "merchant_name": "Walmart",
             "transaction_id": "t1"},
        ]
        mock_sync.return_value = (txn_data, "cursor_new")
        mock_client.return_value = MagicMock()

        adapter = ApiAdapter()
        inst = {
            "name": "Test Bank",
            "api": self._api_cfg(state_dir=str(tmp_path / "state")),
        }
        acct = {"id": "checking"}
        out_dir = str(tmp_path / "downloads")

        result = adapter.acquire(inst, acct, out_dir)
        assert result is not None
        assert os.path.isfile(result)
        assert "Test_Bank" in result
        assert "checking" in result

        with open(result) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert len(rows) == 2
        assert rows[1][1] == "Walmart"

    @patch("hl.hl_adapters.api_adapter._HAS_PLAID", True)
    @patch("hl.hl_adapters.api_adapter._build_plaid_client")
    @patch("hl.hl_adapters.api_adapter._sync_transactions")
    def test_acquire_no_transactions(self, mock_sync, mock_client, tmp_path):
        mock_sync.return_value = ([], "cursor_same")
        mock_client.return_value = MagicMock()

        adapter = ApiAdapter()
        inst = {
            "name": "Test Bank",
            "api": self._api_cfg(state_dir=str(tmp_path / "state")),
        }
        result = adapter.acquire(inst, {}, str(tmp_path))
        assert result is None

    def test_detect_columns_returns_defaults(self, tmp_path):
        csv_path = str(tmp_path / "plaid.csv")
        with open(csv_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Date", "Description", "Amount", "Category", "Merchant"])
            writer.writerow(["2026-01-15", "Test", "-42.50", "Shopping", "Store"])

        adapter = ApiAdapter()
        cols = adapter.detect_columns(csv_path)
        assert isinstance(cols, dict) and cols

    def test_no_api_config(self):
        adapter = ApiAdapter()
        inst = {}
        with pytest.raises((ValueError, NotImplementedError)):
            adapter.acquire(inst, {}, "/tmp")


# ── get_adapter registry ─────────────────────────────────────────────


class TestAdapterRegistry:
    def test_api_adapter_registered(self):
        from hl.hl_adapters import get_adapter
        adapter = get_adapter("api")
        assert isinstance(adapter, ApiAdapter)

    def test_available_adapters_includes_api(self):
        from hl.hl_adapters import available_adapters
        assert "api" in available_adapters()
