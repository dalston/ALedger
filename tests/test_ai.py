"""Tests for AI sub-modules — config, session, engine pure functions."""
from __future__ import annotations

import json
import os

import pytest

from hl.hl_ai_session import SessionDB, resolve_session
from hl.hl_ai_engine import (
    parse_slash_command,
    expand_shorthand_flags,
    match_expert_command,
    format_ping_result,
)


# ── resolve_session ───────────────────────────────────────


class TestResolveSession:

    SESSIONS = [
        {'id': 'abc123', 'title': 'First'},
        {'id': 'def456', 'title': 'Second'},
        {'id': 'ghi789', 'title': 'Third'},
    ]

    def test_by_1based_index(self):
        s = resolve_session('1', self.SESSIONS)
        assert s['id'] == 'abc123'

    def test_by_index_last(self):
        s = resolve_session('3', self.SESSIONS)
        assert s['id'] == 'ghi789'

    def test_index_out_of_range(self):
        assert resolve_session('99', self.SESSIONS) is None

    def test_by_id_prefix(self):
        s = resolve_session('def', self.SESSIONS)
        assert s['id'] == 'def456'

    def test_no_match(self):
        assert resolve_session('zzz', self.SESSIONS) is None

    def test_empty_arg(self):
        assert resolve_session('', self.SESSIONS) is None

    def test_zero_index(self):
        assert resolve_session('0', self.SESSIONS) is None


# ── SessionDB ─────────────────────────────────────────────


class TestSessionDB:

    def test_create_and_load(self, tmp_path):
        db = SessionDB(str(tmp_path / 'test.db'))
        try:
            sid = db.create_session('Test Session', [{'role': 'user', 'content': 'hi'}])
            assert isinstance(sid, str)
            assert len(sid) > 0
            loaded = db.load_session(sid)
            assert loaded is not None
            assert loaded['title'] == 'Test Session'
            msgs = loaded['messages']
            if isinstance(msgs, str):
                msgs = json.loads(msgs)
            assert msgs[0]['content'] == 'hi'
        finally:
            db.close()

    def test_list_sessions(self, tmp_path):
        db = SessionDB(str(tmp_path / 'test.db'))
        try:
            db.create_session('A')
            db.create_session('B')
            sessions = db.list_sessions()
            assert len(sessions) == 2
        finally:
            db.close()

    def test_delete_session(self, tmp_path):
        db = SessionDB(str(tmp_path / 'test.db'))
        try:
            sid = db.create_session('Deleteme')
            assert db.session_count() == 1
            result = db.delete_session(sid)
            assert result is True
            assert db.session_count() == 0
        finally:
            db.close()

    def test_save_session(self, tmp_path):
        db = SessionDB(str(tmp_path / 'test.db'))
        try:
            sid = db.create_session('Update Test')
            db.save_session(sid, [{'role': 'user', 'content': 'updated'}],
                            title='New Title')
            loaded = db.load_session(sid)
            assert loaded['title'] == 'New Title'
            msgs = loaded['messages']
            if isinstance(msgs, str):
                msgs = json.loads(msgs)
            assert msgs[0]['content'] == 'updated'
        finally:
            db.close()

    def test_load_nonexistent(self, tmp_path):
        db = SessionDB(str(tmp_path / 'test.db'))
        try:
            assert db.load_session('nonexistent') is None
        finally:
            db.close()

    def test_db_size(self, tmp_path):
        db = SessionDB(str(tmp_path / 'test.db'))
        try:
            assert db.db_size() >= 0
        finally:
            db.close()


# ── parse_slash_command ───────────────────────────────────


class TestParseSlashCommand:

    def test_simple(self):
        assert parse_slash_command('/help') == ['/help']

    def test_with_args(self):
        result = parse_slash_command('/session load 3')
        assert result == ['/session', 'load', '3']

    def test_quoted_args(self):
        result = parse_slash_command('/search "hello world"')
        assert result == ['/search', 'hello world']

    def test_bad_quotes_fallback(self):
        result = parse_slash_command('/search "unclosed')
        assert len(result) >= 2


# ── expand_shorthand_flags ────────────────────────────────


class TestExpandShorthandFlags:

    def test_empty_input(self):
        assert expand_shorthand_flags('') == []

    def test_whitespace_only(self):
        assert expand_shorthand_flags('   ') == []

    def test_monthly_shorthand(self):
        assert expand_shorthand_flags('-M') == ['--monthly']

    def test_tree_shorthand(self):
        assert expand_shorthand_flags('-t') == ['--tree']

    def test_weekly_shorthand(self):
        assert expand_shorthand_flags('-W') == ['--weekly']

    def test_yearly_shorthand(self):
        assert expand_shorthand_flags('-Y') == ['--yearly']

    def test_sort_amount(self):
        assert expand_shorthand_flags('-S') == ['--sort-amount']

    def test_daily_shorthand(self):
        assert expand_shorthand_flags('-D') == ['--daily']

    def test_depth_colon(self):
        assert expand_shorthand_flags('depth:3') == ['--depth', '3']

    def test_begin_flag(self):
        result = expand_shorthand_flags('-b 2026-01-01')
        assert result == ['--begin', '2026-01-01']

    def test_end_flag(self):
        result = expand_shorthand_flags('-e 2026-03-31')
        assert result == ['--end', '2026-03-31']

    def test_period_flag(self):
        result = expand_shorthand_flags('-p monthly')
        assert result == ['--period', 'monthly']

    def test_passthrough(self):
        assert expand_shorthand_flags('expenses:food') == ['expenses:food']

    def test_combined(self):
        result = expand_shorthand_flags('-M -t depth:2')
        assert '--monthly' in result
        assert '--tree' in result
        assert '--depth' in result
        assert '2' in result


# ── match_expert_command ──────────────────────────────────


class TestMatchExpertCommand:

    COMMANDS = [
        {'prompt': ['show budget', 'budget'], 'command': 'hledger bal --budget'},
        {'prompt': 'income', 'command': 'hledger is'},
        {'prompt': ['spending'], 'command': 'hledger bal expenses'},
    ]

    def test_exact_match(self):
        cmd, extra = match_expert_command('show budget', self.COMMANDS)
        assert cmd is not None
        assert cmd['command'] == 'hledger bal --budget'
        assert extra == ''

    def test_prefix_match_with_extra(self):
        cmd, extra = match_expert_command('income -M', self.COMMANDS)
        assert cmd is not None
        assert cmd['command'] == 'hledger is'
        assert extra == '-M'

    def test_case_insensitive(self):
        cmd, extra = match_expert_command('SHOW BUDGET', self.COMMANDS)
        assert cmd is not None

    def test_no_match(self):
        cmd, extra = match_expert_command('foobar', self.COMMANDS)
        assert cmd is None
        assert extra is None

    def test_empty_commands(self):
        cmd, extra = match_expert_command('test', [])
        assert cmd is None

    def test_longest_match_wins(self):
        cmd, extra = match_expert_command('show budget', self.COMMANDS)
        assert cmd['command'] == 'hledger bal --budget'

    def test_string_prompt(self):
        cmd, extra = match_expert_command('income', self.COMMANDS)
        assert cmd is not None


# ── format_ping_result ────────────────────────────────────


class TestFormatPingResult:

    def test_reachable(self):
        info = {
            'endpoint': 'http://localhost:11434/v1',
            'reachable': True,
            'latency_ms': 42,
            'models': [],
            'configured_model': 'qwen2.5:3b',
            'model_match': True,
        }
        result = format_ping_result(info, use_ansi=False)
        assert 'reachable' in result
        assert '42 ms' in result

    def test_unreachable(self):
        info = {
            'endpoint': 'http://localhost:11434/v1',
            'reachable': False,
            'error': 'Connection refused',
            'latency_ms': 0,
        }
        result = format_ping_result(info, use_ansi=False)
        assert 'unreachable' in result
        assert 'Connection refused' in result

    def test_with_models(self):
        info = {
            'endpoint': 'http://localhost:11434/v1',
            'reachable': True,
            'latency_ms': 10,
            'models': [{'id': 'gpt-4', 'owned_by': 'openai'}],
            'configured_model': 'gpt-4',
            'model_match': True,
        }
        result = format_ping_result(info, use_ansi=False)
        assert 'gpt-4' in result
        assert '1 available' in result

    def test_model_not_found(self):
        info = {
            'endpoint': 'http://localhost:11434/v1',
            'reachable': True,
            'latency_ms': 10,
            'models': [{'id': 'other-model'}],
            'configured_model': 'missing-model',
            'model_match': False,
        }
        result = format_ping_result(info, use_ansi=False)
        assert 'not found' in result

    def test_no_ansi_codes(self):
        info = {
            'endpoint': 'http://localhost:11434/v1',
            'reachable': True,
            'latency_ms': 5,
            'models': [],
        }
        result = format_ping_result(info, use_ansi=False)
        assert '\033[' not in result
