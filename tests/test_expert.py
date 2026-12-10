"""Tests for hl.hl_expert — expert system library."""
from __future__ import annotations

import os
import subprocess
import tempfile
import textwrap

import pytest

from hl.hl_expert import (
    SHORTHAND_FLAGS,
    PRETTY_SUBCOMMANDS,
    expand_flags,
    load_commands,
    match_command,
    persist_command,
    run_command,
    main,
)


# ── expand_flags ──────────────────────────────────────────────────────

class TestExpandFlags:
    def test_empty_string(self):
        assert expand_flags('') == []

    def test_none_like(self):
        assert expand_flags('   ') == []

    def test_single_shorthand(self):
        assert expand_flags('-M') == ['--monthly']

    def test_multiple_shorthands(self):
        assert expand_flags('-M -t') == ['--monthly', '--tree']

    def test_depth_colon(self):
        assert expand_flags('depth:3') == ['--depth', '3']

    def test_begin_flag(self):
        assert expand_flags('-b 2026-01') == ['--begin', '2026-01']

    def test_end_flag(self):
        assert expand_flags('-e 2026-12') == ['--end', '2026-12']

    def test_period_flag(self):
        assert expand_flags('-p monthly') == ['--period', 'monthly']

    def test_passthrough(self):
        assert expand_flags('--tree --monthly') == ['--tree', '--monthly']

    def test_mixed(self):
        result = expand_flags('-M -t depth:2 expenses')
        assert result == ['--monthly', '--tree', '--depth', '2', 'expenses']

    def test_all_shorthands(self):
        for short, long in SHORTHAND_FLAGS.items():
            assert expand_flags(short) == [long]

    def test_sort_amount(self):
        assert expand_flags('-S') == ['--sort-amount']

    def test_daily_weekly_yearly(self):
        assert expand_flags('-D') == ['--daily']
        assert expand_flags('-W') == ['--weekly']
        assert expand_flags('-Y') == ['--yearly']


# ── match_command ─────────────────────────────────────────────────────

SAMPLE_COMMANDS = [
    {'prompt': ['bal', 'balance'], 'command': 'hledger bal'},
    {'prompt': 'is', 'command': 'hledger is'},
    {'prompt': ['show accounts'], 'command': 'hledger accounts'},
]


class TestMatchCommand:
    def test_exact_match(self):
        cmd, extra = match_command('bal', SAMPLE_COMMANDS)
        assert cmd is not None
        assert cmd['command'] == 'hledger bal'
        assert extra == ''

    def test_exact_match_case_insensitive(self):
        cmd, extra = match_command('BAL', SAMPLE_COMMANDS)
        assert cmd is not None
        assert cmd['command'] == 'hledger bal'

    def test_with_extra_args(self):
        cmd, extra = match_command('bal -M', SAMPLE_COMMANDS)
        assert cmd is not None
        assert extra == '-M'

    def test_string_prompt(self):
        cmd, extra = match_command('is', SAMPLE_COMMANDS)
        assert cmd is not None
        assert cmd['command'] == 'hledger is'

    def test_multi_word_prompt(self):
        cmd, extra = match_command('show accounts', SAMPLE_COMMANDS)
        assert cmd is not None
        assert cmd['command'] == 'hledger accounts'

    def test_multi_word_with_args(self):
        cmd, extra = match_command('show accounts expenses', SAMPLE_COMMANDS)
        assert cmd is not None
        assert extra == 'expenses'

    def test_no_match(self):
        cmd, extra = match_command('xyz', SAMPLE_COMMANDS)
        assert cmd is None
        assert extra is None

    def test_empty_commands(self):
        cmd, extra = match_command('bal', [])
        assert cmd is None

    def test_none_commands(self):
        cmd, extra = match_command('bal', None)
        assert cmd is None

    def test_longest_match_wins(self):
        cmds = [
            {'prompt': ['show'], 'command': 'hledger accounts'},
            {'prompt': ['show accounts'], 'command': 'hledger accounts --tree'},
        ]
        cmd, extra = match_command('show accounts depth:2', cmds)
        assert cmd['command'] == 'hledger accounts --tree'
        assert extra == 'depth:2'

    def test_alias_match(self):
        cmd, extra = match_command('balance', SAMPLE_COMMANDS)
        assert cmd is not None
        assert cmd['command'] == 'hledger bal'


# ── run_command ───────────────────────────────────────────────────────

class TestRunCommand:
    def test_simple_echo(self):
        cmd = {'command': 'echo hello'}
        rc, output = run_command(cmd)
        assert rc == 0
        assert output == 'hello'

    def test_with_extra_args(self):
        cmd = {'command': 'echo'}
        rc, output = run_command(cmd, 'world')
        assert rc == 0
        assert 'world' in output

    def test_missing_command_key(self):
        cmd = {}
        rc, output = run_command(cmd)
        assert rc == -1
        assert 'no command' in output.lower()

    def test_nonexistent_binary(self):
        cmd = {'command': '/nonexistent/binary'}
        rc, output = run_command(cmd)
        assert rc == -1
        assert 'not found' in output.lower() or 'No such file' in output.lower()

    def test_shell_mode(self):
        cmd = {'command': 'echo hello'}
        rc, output = run_command(cmd, shell=True)
        assert rc == 0
        assert output == 'hello'

    def test_shell_mode_with_extra(self):
        cmd = {'command': 'echo'}
        rc, output = run_command(cmd, 'world', shell=True)
        assert rc == 0
        assert 'world' in output

    def test_pretty_added_for_hledger(self):
        cmd = {'command': 'echo bal'}
        rc, output = run_command(cmd, pretty=True)
        assert rc == 0

    def test_output_to_ai_skips_pretty(self):
        cmd = {'command': 'echo bal', 'output_to_ai': True}
        rc, output = run_command(cmd)
        assert rc == 0
        assert '--pretty' not in output

    def test_timeout(self):
        cmd = {'command': 'sleep 10'}
        rc, output = run_command(cmd, timeout=1)
        assert rc == -1
        assert 'timed out' in output.lower()


# ── persistence ───────────────────────────────────────────────────────

class TestPersistence:
    def test_load_commands_missing_file(self):
        cmds = load_commands('/nonexistent/path.yaml')
        assert cmds == []

    def test_load_commands_empty_string(self):
        cmds = load_commands('')
        assert cmds == []

    def test_persist_and_load(self, tmp_path):
        yaml = pytest.importorskip('yaml')
        config_path = str(tmp_path / 'config.yaml')
        with open(config_path, 'w') as f:
            f.write('expert_system:\n  commands: []\n')

        new_cmd = {'prompt': ['test'], 'command': 'echo test'}
        result = persist_command(config_path, new_cmd)
        assert result is True

        cmds = load_commands(config_path)
        assert len(cmds) == 1
        assert cmds[0]['prompt'] == ['test']
        assert cmds[0]['command'] == 'echo test'

    def test_persist_creates_expert_section(self, tmp_path):
        yaml = pytest.importorskip('yaml')
        config_path = str(tmp_path / 'config.yaml')
        with open(config_path, 'w') as f:
            f.write('model: gpt-4\n')

        new_cmd = {'prompt': 'bal', 'command': 'hledger bal'}
        persist_command(config_path, new_cmd)

        cmds = load_commands(config_path)
        assert len(cmds) == 1

    def test_persist_bad_extension(self, tmp_path):
        config_path = str(tmp_path / 'config.json')
        with open(config_path, 'w') as f:
            f.write('{}')
        assert persist_command(config_path, {'prompt': 'x'}) is False

    def test_persist_missing_file(self):
        assert persist_command('/nonexistent.yaml', {}) is False


# ── CLI main ──────────────────────────────────────────────────────────

class TestMain:
    def test_expand_flag(self, capsys):
        rc = main(['--expand', '-M -t depth:2'])
        assert rc == 0
        out = capsys.readouterr().out
        assert '--monthly' in out
        assert '--tree' in out
        assert '--depth 2' in out

    def test_expand_empty(self, capsys):
        rc = main(['--expand', 'notaflag'])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'notaflag' in out

    def test_list_no_config(self, capsys, monkeypatch, tmp_path):
        monkeypatch.setenv('HLEDGER_AI_CONFIG', str(tmp_path / 'missing.yaml'))
        monkeypatch.delenv('XDG_CONFIG_HOME', raising=False)
        monkeypatch.chdir(tmp_path)
        rc = main(['--list', '-f', str(tmp_path / 'nonexistent.yaml')])
        assert rc == 1
        assert 'No expert commands' in capsys.readouterr().err

    def test_list_with_config(self, tmp_path, capsys):
        yaml = pytest.importorskip('yaml')
        config_path = str(tmp_path / 'config.yaml')
        with open(config_path, 'w') as f:
            yaml.dump({
                'expert_system': {
                    'commands': [
                        {'prompt': ['bal'], 'command': 'hledger bal',
                         'description': 'Show balances'},
                    ]
                }
            }, f)

        rc = main(['--list', '-f', config_path])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'bal' in out
        assert 'Show balances' in out

    def test_no_args_prints_help(self, capsys):
        rc = main([])
        assert rc == 0

    def test_run_command_via_cli(self, tmp_path, capsys):
        yaml = pytest.importorskip('yaml')
        config_path = str(tmp_path / 'config.yaml')
        with open(config_path, 'w') as f:
            yaml.dump({
                'expert_system': {
                    'commands': [
                        {'prompt': ['greet'], 'command': 'echo hello'},
                    ]
                }
            }, f)

        rc = main(['-f', config_path, 'greet'])
        assert rc == 0
        assert 'hello' in capsys.readouterr().out

    def test_verbose(self, capsys):
        rc = main(['-v', '--expand', '-M -t'])
        assert rc == 0
        assert '--monthly' in capsys.readouterr().out
