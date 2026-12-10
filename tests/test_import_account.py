"""Tests for hl.hl_import_account — account resolution cascade."""
from __future__ import annotations

import dataclasses
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_import_account import (
    AccountResolution,
    resolve_account,
    _gather_accounts,
    _interactive_account_picker,
)


# ── AccountResolution ─────────────────────────────────────────────────


class TestAccountResolution:
    def test_resolved_true(self):
        ar = AccountResolution(account='assets:bank:checking', source='cli')
        assert ar.resolved is True

    def test_resolved_false(self):
        ar = AccountResolution()
        assert ar.resolved is False

    def test_defaults(self):
        ar = AccountResolution()
        assert ar.account == ''
        assert ar.source == ''
        assert ar.institution == ''
        assert ar.account_id == ''


# ── Tier 1: CLI flag ─────────────────────────────────────────────────


class TestResolveAccountCli:
    def test_cli_flag_wins(self):
        result = resolve_account(cli_account='assets:bank:checking')
        assert result.account == 'assets:bank:checking'
        assert result.source == 'cli'
        assert result.resolved is True

    def test_cli_flag_overrides_all(self):
        result = resolve_account(
            cli_account='assets:bank:checking',
            rules_path='/nonexistent/rules',
            csv_path='/nonexistent.csv',
        )
        assert result.source == 'cli'


# ── Tier 2: Rules file ───────────────────────────────────────────────


class TestResolveAccountRules:
    @patch('hl.hl_import_account._account_from_rules')
    def test_rules_file_source_account(self, mock_from_rules, tmp_path):
        rules_path = tmp_path / 'test.rules'
        rules_path.write_text('account1 assets:bank:savings\n')
        mock_from_rules.return_value = 'assets:bank:savings'

        result = resolve_account(rules_path=str(rules_path))
        assert result.account == 'assets:bank:savings'
        assert result.source == 'rules'

    @patch('hl.hl_import_account._account_from_rules')
    def test_rules_file_empty_account(self, mock_from_rules, tmp_path):
        rules_path = tmp_path / 'test.rules'
        rules_path.write_text('skip 1\n')
        mock_from_rules.return_value = ''

        result = resolve_account(
            rules_path=str(rules_path), interactive=False,
        )
        assert result.resolved is False

    def test_rules_file_nonexistent(self):
        result = resolve_account(
            rules_path='/nonexistent/test.rules', interactive=False,
        )
        assert result.resolved is False


# ── Tier 3: Import config ────────────────────────────────────────────


class TestResolveAccountImportConfig:
    @patch('hl.hl_import_account._account_from_import_config')
    def test_csv_path_matches_config(self, mock_config):
        mock_config.return_value = AccountResolution(
            account='assets:bank:prosperity:YMaximum-x0697',
            source='import_config',
            institution='prosperity',
            account_id='x0697',
        )
        result = resolve_account(
            csv_path='import/prosperity_export.csv',
            interactive=False,
        )
        assert result.account == 'assets:bank:prosperity:YMaximum-x0697'
        assert result.source == 'import_config'
        assert result.institution == 'prosperity'

    @patch('hl.hl_import_account._account_from_import_config')
    def test_csv_path_no_match(self, mock_config):
        mock_config.return_value = AccountResolution()
        result = resolve_account(
            csv_path='import/unknown_bank.csv',
            interactive=False,
        )
        assert result.resolved is False


# ── Tier 4: Interactive ──────────────────────────────────────────────


class TestResolveAccountInteractive:
    def test_interactive_false(self):
        result = resolve_account(interactive=False)
        assert result.resolved is False

    @patch('sys.stdin')
    def test_interactive_not_tty(self, mock_stdin):
        mock_stdin.isatty.return_value = False
        result = resolve_account(interactive=True)
        assert result.resolved is False

    @patch('builtins.input', return_value='assets:bank:new')
    @patch('sys.stdin')
    def test_interactive_tty_with_input(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        result = resolve_account(interactive=True)
        assert result.account == 'assets:bank:new'
        assert result.source == 'interactive'

    @patch('builtins.input', return_value='')
    @patch('sys.stdin')
    def test_interactive_empty_input(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        result = resolve_account(interactive=True)
        assert result.resolved is False


# ── Full cascade ─────────────────────────────────────────────────────


class TestResolveAccountCascade:
    def test_all_empty_returns_unresolved(self):
        result = resolve_account(interactive=False)
        assert result.resolved is False
        assert result.account == ''
        assert result.source == ''

    @patch('hl.hl_import_account._account_from_rules')
    def test_cli_takes_precedence_over_rules(self, mock_rules, tmp_path):
        rules_path = tmp_path / 'test.rules'
        rules_path.write_text('account1 assets:bank:savings\n')
        mock_rules.return_value = 'assets:bank:savings'

        result = resolve_account(
            cli_account='assets:bank:checking',
            rules_path=str(rules_path),
        )
        assert result.source == 'cli'
        mock_rules.assert_not_called()


# ── _gather_accounts ─────────────────────────────────────────────────


class TestGatherAccounts:
    @patch('hl.hl_import_account.subprocess.run')
    def test_combines_config_and_hledger(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                'assets:bank:checking\n'
                'assets:bank:savings\n'
            ),
        )
        result = _gather_accounts('/nonexistent/import.yaml')
        assert 'assets:bank:checking' in result
        assert 'assets:bank:savings' in result

    @patch('hl.hl_import_account.subprocess.run')
    def test_hledger_not_found(self, mock_run):
        mock_run.side_effect = FileNotFoundError
        result = _gather_accounts('/nonexistent/import.yaml')
        assert isinstance(result, list)

    @patch('hl.hl_import_account.subprocess.run')
    def test_hledger_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(
            'hledger', 5,
        )
        result = _gather_accounts('/nonexistent/import.yaml')
        assert isinstance(result, list)

    @patch('hl.hl_import_account.subprocess.run')
    def test_deduplicates_and_sorts(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                'assets:bank:zebra\n'
                'assets:bank:alpha\n'
                'assets:bank:alpha\n'
            ),
        )
        result = _gather_accounts('/nonexistent/import.yaml')
        assert result == [
            'assets:bank:alpha',
            'assets:bank:zebra',
        ]


# ── _interactive_account_picker (with menu) ──────────────────────────


class TestInteractiveAccountPicker:
    @patch('builtins.input', return_value='1')
    @patch('hl.hl_import_account._gather_accounts')
    def test_numeric_selection(self, mock_gather, mock_input):
        mock_gather.return_value = [
            'assets:bank:checking',
            'assets:bank:savings',
        ]
        result = _interactive_account_picker()
        assert result == 'assets:bank:checking'

    @patch('builtins.input', return_value='2')
    @patch('hl.hl_import_account._gather_accounts')
    def test_numeric_selection_second(self, mock_gather, mock_input):
        mock_gather.return_value = [
            'assets:bank:checking',
            'assets:bank:savings',
        ]
        result = _interactive_account_picker()
        assert result == 'assets:bank:savings'

    @patch('builtins.input', return_value='99')
    @patch('hl.hl_import_account._gather_accounts')
    def test_out_of_range_returns_empty(self, mock_gather, mock_input):
        mock_gather.return_value = ['assets:bank:checking']
        result = _interactive_account_picker()
        assert result == ''

    @patch('builtins.input',
           return_value='assets:bank:new')
    @patch('hl.hl_import_account._gather_accounts')
    def test_freetext_entry(self, mock_gather, mock_input):
        mock_gather.return_value = ['assets:bank:checking']
        result = _interactive_account_picker()
        assert result == 'assets:bank:new'

    @patch('builtins.input', return_value='q')
    @patch('hl.hl_import_account._gather_accounts')
    def test_quit_returns_empty(self, mock_gather, mock_input):
        mock_gather.return_value = ['assets:bank:checking']
        result = _interactive_account_picker()
        assert result == ''

    @patch('builtins.input', return_value='')
    @patch('hl.hl_import_account._gather_accounts')
    def test_empty_input_returns_empty(self, mock_gather, mock_input):
        mock_gather.return_value = ['assets:bank:checking']
        result = _interactive_account_picker()
        assert result == ''

    @patch('builtins.input',
           return_value='assets:bank:manual')
    @patch('hl.hl_import_account._gather_accounts')
    def test_no_accounts_falls_back_to_freetext(
        self, mock_gather, mock_input,
    ):
        mock_gather.return_value = []
        result = _interactive_account_picker()
        assert result == 'assets:bank:manual'

    @patch('builtins.input',
           side_effect=KeyboardInterrupt)
    @patch('hl.hl_import_account._gather_accounts')
    def test_keyboard_interrupt(self, mock_gather, mock_input):
        mock_gather.return_value = ['assets:bank:checking']
        result = _interactive_account_picker()
        assert result == ''

    @patch('builtins.input', side_effect=EOFError)
    @patch('hl.hl_import_account._gather_accounts')
    def test_eof_returns_empty(self, mock_gather, mock_input):
        mock_gather.return_value = ['assets:bank:checking']
        result = _interactive_account_picker()
        assert result == ''
