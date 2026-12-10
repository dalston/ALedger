"""Tests for hledger_accounts() in hl.hl_journal."""
from __future__ import annotations

import subprocess
from unittest.mock import patch, MagicMock

import pytest

from hl.hl_journal import hledger_accounts


class TestHledgerAccounts:
    """Unit tests for hledger_accounts()."""

    def _fake_run(self, stdout: str, returncode: int = 0):
        result = MagicMock()
        result.stdout = stdout
        result.returncode = returncode
        return result

    @patch("hl.hl_journal.subprocess.run")
    def test_returns_sorted_accounts(self, mock_run):
        mock_run.return_value = self._fake_run(
            "expenses:food:grocery\n"
            "expenses:food:dining\n"
            "income:salary\n"
        )
        accts = hledger_accounts("/tmp/test.journal")
        assert "expenses:food:grocery" in accts
        assert "expenses:food:dining" in accts
        assert "income:salary" in accts
        assert accts == sorted(accts)

    @patch("hl.hl_journal.subprocess.run")
    def test_adds_parent_prefixes(self, mock_run):
        mock_run.return_value = self._fake_run(
            "expenses:food:grocery\n"
        )
        accts = hledger_accounts()
        assert "expenses" in accts
        assert "expenses:food" in accts
        assert "expenses:food:grocery" in accts

    @patch("hl.hl_journal.subprocess.run")
    def test_passes_journal_file(self, mock_run):
        mock_run.return_value = self._fake_run("")
        hledger_accounts("/my/ledger.journal")
        cmd = mock_run.call_args[0][0]
        assert cmd == ["hledger", "accounts", "--flat", "-f",
                        "/my/ledger.journal"]

    @patch("hl.hl_journal.subprocess.run")
    def test_no_journal_file_omits_flag(self, mock_run):
        mock_run.return_value = self._fake_run("")
        hledger_accounts()
        cmd = mock_run.call_args[0][0]
        assert cmd == ["hledger", "accounts", "--flat"]

    @patch("hl.hl_journal.subprocess.run")
    def test_nonzero_returncode_returns_empty(self, mock_run):
        mock_run.return_value = self._fake_run("error output", returncode=1)
        assert hledger_accounts() == []

    @patch("hl.hl_journal.subprocess.run")
    def test_empty_output_returns_empty(self, mock_run):
        mock_run.return_value = self._fake_run("")
        assert hledger_accounts() == []

    @patch("hl.hl_journal.subprocess.run",
           side_effect=FileNotFoundError("hledger not found"))
    def test_hledger_not_installed(self, mock_run):
        assert hledger_accounts() == []

    @patch("hl.hl_journal.subprocess.run",
           side_effect=subprocess.TimeoutExpired(cmd="hledger", timeout=10))
    def test_timeout_returns_empty(self, mock_run):
        assert hledger_accounts() == []

    @patch("hl.hl_journal.subprocess.run",
           side_effect=OSError("disk error"))
    def test_oserror_returns_empty(self, mock_run):
        assert hledger_accounts() == []

    @patch("hl.hl_journal.subprocess.run")
    def test_deduplicates_parent_paths(self, mock_run):
        mock_run.return_value = self._fake_run(
            "expenses:food:grocery\n"
            "expenses:food:dining\n"
        )
        accts = hledger_accounts()
        assert accts.count("expenses") == 1
        assert accts.count("expenses:food") == 1
