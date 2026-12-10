"""Tests for hl.hl_mcp_hledger — hledger command building."""
from __future__ import annotations

from unittest.mock import patch, MagicMock

import pytest

from hl.hl_mcp_hledger import build_hledger_cmd, _CMD_MAP, _FLAG_MAP, execute


# ── build_hledger_cmd — subcommand mapping ────────────────


class TestBuildHledgerCmdSubcommands:
    """Every _CMD_MAP entry produces the correct hledger subcommand."""

    @pytest.mark.parametrize('tool_name,subcmd', list(_CMD_MAP.items()))
    def test_cmd_map_entry(self, tool_name, subcmd):
        cmd = build_hledger_cmd(tool_name, {}, 'test.journal')
        assert cmd == ['hledger', '-f', 'test.journal', subcmd]

    def test_unknown_tool_returns_empty(self):
        assert build_hledger_cmd('nonexistent', {}, 'f.journal') == []


# ── build_hledger_cmd — boolean flags ─────────────────────


class TestBuildHledgerCmdFlags:
    """Each _FLAG_MAP boolean argument appends the correct CLI flag."""

    @pytest.mark.parametrize('arg_name,flag', list(_FLAG_MAP.items()))
    def test_flag_map_entry(self, arg_name, flag):
        cmd = build_hledger_cmd('hledger_balance', {arg_name: True}, 'j.journal')
        assert flag in cmd

    @pytest.mark.parametrize('arg_name', list(_FLAG_MAP.keys()))
    def test_false_flag_omitted(self, arg_name):
        cmd = build_hledger_cmd('hledger_balance', {arg_name: False}, 'j.journal')
        assert _FLAG_MAP[arg_name] not in cmd

    def test_multiple_flags(self):
        args = {'monthly': True, 'tree': True, 'budget': True}
        cmd = build_hledger_cmd('hledger_balance', args, 'j.journal')
        assert '--monthly' in cmd
        assert '--tree' in cmd
        assert '--budget' in cmd


# ── build_hledger_cmd — value arguments ───────────────────


class TestBuildHledgerCmdValues:

    def test_depth(self):
        cmd = build_hledger_cmd('hledger_balance', {'depth': 2}, 'j.journal')
        idx = cmd.index('--depth')
        assert cmd[idx + 1] == '2'

    def test_begin(self):
        cmd = build_hledger_cmd('hledger_balance', {'begin': '2026-01-01'}, 'j.journal')
        idx = cmd.index('-b')
        assert cmd[idx + 1] == '2026-01-01'

    def test_end(self):
        cmd = build_hledger_cmd('hledger_balance', {'end': '2026-03-31'}, 'j.journal')
        idx = cmd.index('-e')
        assert cmd[idx + 1] == '2026-03-31'

    def test_period(self):
        cmd = build_hledger_cmd('hledger_register', {'period': 'monthly'}, 'j.journal')
        idx = cmd.index('-p')
        assert cmd[idx + 1] == 'monthly'

    def test_query_single_word(self):
        cmd = build_hledger_cmd('hledger_register', {'query': 'expenses:food'}, 'j.journal')
        assert 'expenses:food' in cmd

    def test_query_with_quotes(self):
        cmd = build_hledger_cmd('hledger_register',
                                {'query': 'desc:"walmart" amt:>10'}, 'j.journal')
        assert 'desc:walmart' in cmd
        assert 'amt:>10' in cmd

    def test_empty_query_omitted(self):
        cmd = build_hledger_cmd('hledger_balance', {'query': ''}, 'j.journal')
        assert len(cmd) == 4  # hledger -f j.journal balance

    def test_combined_flags_and_values(self):
        args = {
            'monthly': True,
            'tree': True,
            'depth': 3,
            'begin': '2026-01-01',
            'query': 'expenses',
        }
        cmd = build_hledger_cmd('hledger_balance', args, 'j.journal')
        assert '--monthly' in cmd
        assert '--tree' in cmd
        assert '--depth' in cmd
        assert '-b' in cmd
        assert 'expenses' in cmd


# ── execute ───────────────────────────────────────────────


class TestExecute:

    def test_unknown_tool(self):
        result = execute('bogus_tool', {}, journal_file='x.journal')
        assert 'Unknown tool' in result

    @patch('hl.hl_mcp_hledger.subprocess.run')
    def test_successful_command(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout='account1\naccount2\n', stderr='', returncode=0)
        result = execute('hledger_accounts', {}, journal_file='test.journal')
        assert 'account1' in result
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert cmd[:4] == ['hledger', '-f', 'test.journal', 'accounts']

    @patch('hl.hl_mcp_hledger.subprocess.run')
    def test_command_error(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout='', stderr='hledger: error', returncode=1)
        result = execute('hledger_balance', {}, journal_file='test.journal')
        assert 'error' in result

    @patch('hl.hl_mcp_hledger.subprocess.run')
    def test_empty_output(self, mock_run):
        mock_run.return_value = MagicMock(stdout='', stderr='', returncode=0)
        result = execute('hledger_balance', {}, journal_file='test.journal')
        assert result == '(no output)'

    @patch('hl.hl_mcp_hledger.subprocess.run',
           side_effect=FileNotFoundError)
    def test_hledger_not_found(self, mock_run):
        result = execute('hledger_stats', {}, journal_file='test.journal')
        assert 'not found' in result

    @patch('hl.hl_mcp_hledger.subprocess.run')
    def test_timeout(self, mock_run):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd='hledger', timeout=300)
        result = execute('hledger_stats', {}, journal_file='test.journal')
        assert 'timed out' in result
