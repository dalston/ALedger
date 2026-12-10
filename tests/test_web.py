"""Tests for hl.hl_web — IP whitelist, PID/port helpers, arg parsing."""
from __future__ import annotations

import ipaddress
import os

import pytest

from hl.hl_web import _parse_whitelist, _ip_allowed, _build_parser


# ── _parse_whitelist ──────────────────────────────────────


class TestParseWhitelist:

    def test_single_ip(self):
        nets = _parse_whitelist(['192.168.1.100'])
        assert len(nets) == 1
        assert ipaddress.ip_address('192.168.1.100') in nets[0]

    def test_cidr_range(self):
        nets = _parse_whitelist(['10.0.0.0/8'])
        assert len(nets) == 1
        assert ipaddress.ip_address('10.255.255.255') in nets[0]

    def test_multiple_entries(self):
        nets = _parse_whitelist(['127.0.0.1', '::1', '192.168.0.0/16'])
        assert len(nets) == 3

    def test_empty_entries_skipped(self):
        nets = _parse_whitelist(['', '  ', '127.0.0.1'])
        assert len(nets) == 1

    def test_invalid_entry_skipped(self):
        nets = _parse_whitelist(['not-an-ip', '127.0.0.1'])
        assert len(nets) == 1

    def test_empty_list(self):
        assert _parse_whitelist([]) == []

    def test_ipv6(self):
        nets = _parse_whitelist(['::1'])
        assert len(nets) == 1
        assert ipaddress.ip_address('::1') in nets[0]

    def test_whitespace_stripped(self):
        nets = _parse_whitelist(['  192.168.1.1  '])
        assert len(nets) == 1


# ── _ip_allowed ───────────────────────────────────────────


class TestIpAllowed:

    def test_loopback_always_allowed(self):
        assert _ip_allowed('127.0.0.1', []) is True

    def test_ipv6_loopback_allowed(self):
        assert _ip_allowed('::1', []) is True

    def test_ipv4_mapped_loopback(self):
        assert _ip_allowed('::ffff:127.0.0.1', []) is True

    def test_whitelisted_ip(self):
        wl = _parse_whitelist(['192.168.1.0/24'])
        assert _ip_allowed('192.168.1.50', wl) is True

    def test_non_whitelisted_ip(self):
        wl = _parse_whitelist(['192.168.1.0/24'])
        assert _ip_allowed('10.0.0.1', wl) is False

    def test_empty_whitelist_blocks_external(self):
        assert _ip_allowed('8.8.8.8', []) is False

    def test_invalid_ip_rejected(self):
        assert _ip_allowed('not-valid', []) is False

    def test_exact_ip_match(self):
        wl = _parse_whitelist(['10.0.0.5'])
        assert _ip_allowed('10.0.0.5', wl) is True
        assert _ip_allowed('10.0.0.6', wl) is False


# ── _build_parser ─────────────────────────────────────────


class TestBuildParser:

    def test_start_action(self):
        args = _build_parser().parse_args(['start'])
        assert args.action == 'start'

    def test_stop_action(self):
        args = _build_parser().parse_args(['stop'])
        assert args.action == 'stop'

    def test_port_flag(self):
        args = _build_parser().parse_args(['start', '-p', '9999'])
        assert args.port == 9999

    def test_allow_ip(self):
        args = _build_parser().parse_args(
            ['start', '--allow-ip', '10.0.0.0/8'])
        assert '10.0.0.0/8' in args.allow_ips

    def test_verbose_flag(self):
        args = _build_parser().parse_args(['start', '-v'])
        assert args.verbose is True

    def test_journal_flag(self):
        args = _build_parser().parse_args(['start', '-f', 'test.journal'])
        assert args.journal == 'test.journal'

    def test_status_action(self):
        args = _build_parser().parse_args(['status'])
        assert args.action == 'status'

    def test_all_actions_valid(self):
        for action in ('start', 'stop', 'restart', 'reload',
                        'log', 'status', 'url', 'open'):
            args = _build_parser().parse_args([action])
            assert args.action == action


# ── SSE and Sessions ──────────────────────────────────────


class TestSSE:

    def test_handle_sse_sends_event_on_mtime_change(self, tmp_path):
        from unittest.mock import MagicMock, PropertyMock, patch
        import io
        import threading
        import time as _time

        journal = tmp_path / "test.journal"
        journal.write_text("")

        handler = MagicMock(spec_set=[
            'send_response', 'send_header', 'end_headers',
            'wfile', 'server', 'headers', 'client_address', 'path',
        ])
        handler.wfile = io.BytesIO()

        server = MagicMock()
        server._shutdown_event = threading.Event()
        provider = MagicMock()
        provider.journal_path = str(journal)
        server.provider = provider

        handler.server = server

        from hl.hl_web import HLWebHandler

        call_count = [0]

        def _mock_wait(timeout):
            call_count[0] += 1
            if call_count[0] == 1:
                journal.write_text("updated")
                future = _time.time() + 10
                os.utime(str(journal), (future, future))
                return False
            server._shutdown_event.set()
            return True

        server._shutdown_event.wait = _mock_wait

        HLWebHandler._handle_sse(handler)

        output = handler.wfile.getvalue().decode("utf-8")
        assert '"type":"reload"' in output
        handler.send_header.assert_any_call(
            "Content-Type", "text/event-stream"
        )


class TestSessions:

    def test_new_session_created(self):
        from unittest.mock import MagicMock
        from hl.hl_web import HLWebHandler, _sessions

        handler = MagicMock(spec_set=['headers'])
        handler.headers = MagicMock()
        handler.headers.get = MagicMock(return_value="")

        sid, sess = HLWebHandler._get_session(handler)

        assert len(sid) == 32  # hex UUID
        assert "created" in sess
        assert "view" in sess
        assert sid in _sessions

    def test_existing_session_reused(self):
        from unittest.mock import MagicMock
        from hl.hl_web import HLWebHandler, _sessions, _sessions_lock
        import time as _time

        with _sessions_lock:
            _sessions["abc123def456abc123def456abc123de"] = {
                "created": _time.time(),
                "last_seen": _time.time(),
                "filters": {},
                "view": "dashboard",
            }

        handler = MagicMock(spec_set=['headers'])
        handler.headers = MagicMock()
        handler.headers.get = MagicMock(
            return_value="hl-session=abc123def456abc123def456abc123de"
        )

        sid, sess = HLWebHandler._get_session(handler)

        assert sid == "abc123def456abc123def456abc123de"
        assert sess["view"] == "dashboard"

    def test_set_session_cookie(self):
        from unittest.mock import MagicMock
        from hl.hl_web import HLWebHandler

        handler = MagicMock(spec_set=['send_header'])
        HLWebHandler._set_session_cookie(handler, "test-sid-123")

        handler.send_header.assert_called_once()
        args = handler.send_header.call_args
        assert args[0][0] == "Set-Cookie"
        assert "hl-session=test-sid-123" in args[0][1]
        assert "HttpOnly" in args[0][1]

    def test_send_json_includes_session_cookie(self):
        from unittest.mock import MagicMock
        from hl.hl_web import HLWebHandler
        import io

        handler = MagicMock(spec_set=[
            'send_response', 'send_header', 'end_headers',
            'wfile', 'headers', 'server', 'client_address',
            '_session_id', '_set_session_cookie',
        ])
        handler.wfile = io.BytesIO()
        handler._session_id = "sess-abc-123"
        handler._set_session_cookie = (
            lambda sid: HLWebHandler._set_session_cookie(handler, sid)
        )

        HLWebHandler._send_json(handler, {"ok": True})

        cookie_calls = [
            c for c in handler.send_header.call_args_list
            if c[0][0] == "Set-Cookie"
        ]
        assert len(cookie_calls) == 1
        assert "hl-session=sess-abc-123" in cookie_calls[0][0][1]

    def test_send_html_includes_session_cookie(self):
        from unittest.mock import MagicMock
        from hl.hl_web import HLWebHandler
        import io

        handler = MagicMock(spec_set=[
            'send_response', 'send_header', 'end_headers',
            'wfile', 'headers', 'server', 'client_address',
            '_session_id', '_set_session_cookie',
        ])
        handler.wfile = io.BytesIO()
        handler._session_id = "sess-html-456"
        handler._set_session_cookie = (
            lambda sid: HLWebHandler._set_session_cookie(handler, sid)
        )

        HLWebHandler._send_html(handler, "<html>OK</html>")

        cookie_calls = [
            c for c in handler.send_header.call_args_list
            if c[0][0] == "Set-Cookie"
        ]
        assert len(cookie_calls) == 1
        assert "hl-session=sess-html-456" in cookie_calls[0][0][1]

    def test_send_json_no_cookie_without_session(self):
        from unittest.mock import MagicMock
        from hl.hl_web import HLWebHandler
        import io

        handler = MagicMock(spec_set=[
            'send_response', 'send_header', 'end_headers',
            'wfile', 'headers', 'server', 'client_address',
        ])
        handler.wfile = io.BytesIO()

        HLWebHandler._send_json(handler, {"ok": True})

        cookie_calls = [
            c for c in handler.send_header.call_args_list
            if c[0][0] == "Set-Cookie"
        ]
        assert len(cookie_calls) == 0
