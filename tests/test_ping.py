"""Tests for /ping command -- ping_endpoint() and format_ping_result()."""
from __future__ import annotations

import io
import json
import urllib.error
from unittest import mock

import pytest

from hl.hl_ai_engine import format_ping_result, ping_endpoint


# ── Fixtures ──────────────────────────────────────────────────────────────

MODELS_RESPONSE = {
    'object': 'list',
    'data': [
        {
            'id': 'qwen2.5:3b',
            'object': 'model',
            'created': 1700000000,
            'owned_by': 'library',
        },
        {
            'id': 'llama3:8b',
            'object': 'model',
            'created': 1710000000,
            'owned_by': 'library',
        },
    ],
}


def _mock_urlopen(response_data, status=200):
    """Return a context-manager mock for urllib.request.urlopen."""
    body = json.dumps(response_data).encode('utf-8')
    resp = mock.MagicMock()
    resp.read.return_value = body
    resp.status = status
    resp.__enter__ = mock.MagicMock(return_value=resp)
    resp.__exit__ = mock.MagicMock(return_value=False)
    return resp


# ── ping_endpoint() tests ────────────────────────────────────────────────

class TestPingEndpoint:

    @mock.patch('urllib.request.urlopen')
    def test_reachable_with_models(self, mock_open):
        mock_open.return_value = _mock_urlopen(MODELS_RESPONSE)
        info = ping_endpoint('http://localhost:11434/v1', 'qwen2.5:3b')

        assert info['reachable'] is True
        assert isinstance(info['latency_ms'], int)
        assert info['endpoint'] == 'http://localhost:11434/v1'
        assert info['configured_model'] == 'qwen2.5:3b'
        assert len(info['models']) == 2
        assert info['model_match'] is True
        assert info['error'] is None

    @mock.patch('urllib.request.urlopen')
    def test_model_ids_sorted(self, mock_open):
        mock_open.return_value = _mock_urlopen(MODELS_RESPONSE)
        info = ping_endpoint('http://localhost:11434/v1')

        ids = [m['id'] for m in info['models']]
        assert ids == sorted(ids)

    @mock.patch('urllib.request.urlopen')
    def test_model_match_false(self, mock_open):
        mock_open.return_value = _mock_urlopen(MODELS_RESPONSE)
        info = ping_endpoint('http://localhost:11434/v1', 'nonexistent:7b')

        assert info['reachable'] is True
        assert info['model_match'] is False

    @mock.patch('urllib.request.urlopen')
    def test_model_entry_fields(self, mock_open):
        mock_open.return_value = _mock_urlopen(MODELS_RESPONSE)
        info = ping_endpoint('http://localhost:11434/v1')

        model = next(m for m in info['models'] if m['id'] == 'qwen2.5:3b')
        assert model['owned_by'] == 'library'
        assert 'created' in model
        assert 'UTC' in model['created']

    @mock.patch('urllib.request.urlopen')
    def test_empty_models_list(self, mock_open):
        mock_open.return_value = _mock_urlopen({'data': []})
        info = ping_endpoint('http://localhost:11434/v1', 'qwen2.5:3b')

        assert info['reachable'] is True
        assert info['models'] == []
        assert info['model_match'] is False

    @mock.patch('urllib.request.urlopen')
    def test_urlerror_unreachable(self, mock_open):
        mock_open.side_effect = urllib.error.URLError('Connection refused')
        info = ping_endpoint('http://localhost:11434/v1')

        assert info['reachable'] is False
        assert info['latency_ms'] is None
        assert 'Connection refused' in info['error']

    @mock.patch('urllib.request.urlopen')
    def test_oserror_unreachable(self, mock_open):
        mock_open.side_effect = OSError('Network is unreachable')
        info = ping_endpoint('http://localhost:11434/v1')

        assert info['reachable'] is False
        assert 'Network is unreachable' in info['error']

    @mock.patch('urllib.request.urlopen')
    def test_invalid_json_still_reachable(self, mock_open):
        resp = mock.MagicMock()
        resp.read.return_value = b'not json at all'
        resp.__enter__ = mock.MagicMock(return_value=resp)
        resp.__exit__ = mock.MagicMock(return_value=False)
        mock_open.return_value = resp
        info = ping_endpoint('http://localhost:11434/v1')

        assert info['reachable'] is True
        assert info['latency_ms'] is not None
        assert info['models'] == []
        assert 'Invalid response' in info['error']

    @mock.patch('urllib.request.urlopen')
    def test_trailing_slash_stripped(self, mock_open):
        mock_open.return_value = _mock_urlopen({'data': []})
        ping_endpoint('http://localhost:11434/v1/', 'test')
        call_args = mock_open.call_args
        req = call_args[0][0]
        assert req.full_url == 'http://localhost:11434/v1/models'

    @mock.patch('urllib.request.urlopen')
    def test_model_without_optional_fields(self, mock_open):
        data = {'data': [{'id': 'bare-model'}]}
        mock_open.return_value = _mock_urlopen(data)
        info = ping_endpoint('http://localhost:11434/v1')

        assert len(info['models']) == 1
        m = info['models'][0]
        assert m['id'] == 'bare-model'
        assert 'owned_by' not in m
        assert 'created' not in m


# ── format_ping_result() tests ───────────────────────────────────────────

class TestFormatPingResult:

    def test_reachable_output(self):
        info = {
            'reachable': True,
            'latency_ms': 42,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': 'qwen2.5:3b',
            'models': [
                {'id': 'qwen2.5:3b', 'owned_by': 'library',
                 'created': '2023-11-14 22:13 UTC'},
            ],
            'model_match': True,
            'error': None,
        }
        out = format_ping_result(info, use_ansi=False)

        assert 'http://localhost:11434/v1' in out
        assert 'reachable' in out
        assert '42 ms' in out
        assert 'qwen2.5:3b' in out
        assert 'available' in out
        assert '1 available' in out

    def test_unreachable_output(self):
        info = {
            'reachable': False,
            'latency_ms': None,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': 'qwen2.5:3b',
            'models': [],
            'model_match': False,
            'error': 'Connection refused',
        }
        out = format_ping_result(info, use_ansi=False)

        assert 'unreachable' in out
        assert 'Connection refused' in out
        assert 'Models' not in out

    def test_model_not_found(self):
        info = {
            'reachable': True,
            'latency_ms': 15,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': 'missing:7b',
            'models': [{'id': 'qwen2.5:3b'}],
            'model_match': False,
            'error': None,
        }
        out = format_ping_result(info, use_ansi=False)
        assert 'not found on server' in out

    def test_ansi_codes_present(self):
        info = {
            'reachable': True,
            'latency_ms': 10,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': '',
            'models': [],
            'model_match': False,
            'error': None,
        }
        out = format_ping_result(info, use_ansi=True)
        assert '\033[' in out

    def test_no_ansi_codes(self):
        info = {
            'reachable': True,
            'latency_ms': 10,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': '',
            'models': [],
            'model_match': False,
            'error': None,
        }
        out = format_ping_result(info, use_ansi=False)
        assert '\033[' not in out

    def test_no_configured_model(self):
        info = {
            'reachable': True,
            'latency_ms': 5,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': '',
            'models': [{'id': 'test:latest'}],
            'model_match': False,
            'error': None,
        }
        out = format_ping_result(info, use_ansi=False)
        lines = out.split('\n')
        model_lines = [l for l in lines if l.startswith('Model ')]
        assert model_lines == []
        assert '1 available' in out

    def test_no_models_reported(self):
        info = {
            'reachable': True,
            'latency_ms': 5,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': '',
            'models': [],
            'model_match': False,
            'error': None,
        }
        out = format_ping_result(info, use_ansi=False)
        assert 'none reported' in out

    def test_warning_line(self):
        info = {
            'reachable': True,
            'latency_ms': 8,
            'endpoint': 'http://localhost:11434/v1',
            'configured_model': '',
            'models': [],
            'model_match': False,
            'error': 'Invalid response: ...',
        }
        out = format_ping_result(info, use_ansi=False)
        assert 'Warning' in out
        assert 'Invalid response' in out


# ── Command registry tests ───────────────────────────────────────────────

class TestPingCommandRegistry:

    def test_ping_in_slash_commands(self):
        from hl.hl_ai_commands import SLASH_COMMANDS
        assert '/ping' in SLASH_COMMANDS

    def test_ping_in_help_commands(self):
        from hl.hl_ai_commands import HELP_COMMANDS
        assert 'ping' in HELP_COMMANDS
        entry = HELP_COMMANDS['ping']
        assert 'usage' in entry
        assert 'summary' in entry

    def test_ping_in_palette_commands(self):
        from hl.hl_ai_commands import PALETTE_COMMANDS
        names = [c[0] for c in PALETTE_COMMANDS]
        assert '/ping' in names

    def test_ping_resolves_from_prefix(self):
        from hl.hl_ai_commands import resolve_command_prefix
        resolved = resolve_command_prefix('/ping')
        assert resolved[0] == '/ping'

    def test_ping_resolves_from_partial(self):
        from hl.hl_ai_commands import resolve_command_prefix
        resolved = resolve_command_prefix('/pi')
        assert resolved[0] == '/ping'
