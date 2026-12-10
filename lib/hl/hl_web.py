#!/usr/bin/env python3
"""hl_web — local web server for the hledger interactive interface.

Serves a single-page application that mirrors the TUI layout with
keyboard navigation, transaction browsing, calendar views, and
dashboard charts.  All data is served via JSON API endpoints backed
by the same journal modules the TUI uses.

Usage as library:
    from hl.hl_web import HLWebServer

Usage from CLI:
    hl web                     # start on default port 8787
    hl web open                # start if needed and open in browser
    hl web start --port 9000   # custom port
    hl web stop                # stop a running daemon
    hl web restart             # restart a daemon
    hl web reload              # reload journal data
    hl web log                 # tail the log file
    hl web status              # show running status
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import signal
import socket
import ssl
import sys
import textwrap
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from hl.hl_web_api import DecimalEncoder, WebDataProvider
from hl.hl_web_templates import get_index_html

__all__ = ["HLWebServer", "HLWebHandler", "main",
           "get_server_url", "is_server_running", "get_log_file_path",
           "start_and_open"]

logger = logging.getLogger(__name__)

_DEFAULT_PORT = 8787
_DEFAULT_HOST = "0.0.0.0"
_DEFAULT_WHITELIST = ["127.0.0.1", "::1"]

_STATE_DIR = os.path.join(
    os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")),
    "hl",
)
_PID_FILE = os.path.join(_STATE_DIR, "hl-web.pid")
_PORT_FILE = os.path.join(_STATE_DIR, "hl-web.port")
_LOG_FILE = os.path.join(_STATE_DIR, "hl-web.log")

_CACHED_HTML: str = ""

_SSE_POLL_INTERVAL = 2
_SESSION_MAX_AGE = 86400
_MAX_RECEIPT_BYTES = 10 * 1024 * 1024
_sessions: dict[str, dict] = {}
_sessions_lock = threading.Lock()


# ── IP whitelist ──────────────────────────────────────────────────────


def _parse_whitelist(entries: list[str]) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Parse a list of IP addresses or CIDR ranges into network objects."""
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue
        try:
            nets.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.warning("Invalid whitelist entry, skipping: %s", entry)
    return nets


def _ip_allowed(client_ip: str, whitelist: list) -> bool:
    """Check whether *client_ip* is covered by any whitelisted network."""
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped and mapped.is_loopback:
        return True
    for net in whitelist:
        try:
            if addr in net:
                return True
            if mapped and mapped in net:
                return True
        except TypeError:
            continue
    return False


# ── Request handler ───────────────────────────────────────────────────


class HLWebHandler(BaseHTTPRequestHandler):
    """HTTP request handler with IP whitelist and JSON API routing."""

    server: HLWebServer
    server_version = "hl-web/0.1"

    def log_message(self, format, *args):
        logger.info("%s - %s", self.client_address[0], format % args)

    def _check_access(self) -> bool:
        client_ip = self.client_address[0]
        if not _ip_allowed(client_ip, self.server.whitelist):
            self.send_error(403, "Forbidden")
            logger.warning("Blocked request from %s", client_ip)
            return False
        token = getattr(self.server, 'auth_token', '')
        if token:
            auth = self.headers.get('Authorization', '')
            if auth.startswith('Bearer '):
                provided = auth[7:].strip()
            else:
                provided = self._query_params().get('token', '')
            if not hmac.compare_digest(provided, token):
                self.send_error(401, "Unauthorized")
                logger.warning("Auth failed from %s", client_ip)
                return False
        return True

    def _check_edit_mode(self) -> bool:
        if self.headers.get("X-HL-Edit-Mode", "") != "1":
            self._send_json(
                {"ok": False, "error": "Edit Mode required"}, 403,
            )
            return False
        return True

    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, cls=DecimalEncoder).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        sid = getattr(self, "_session_id", None)
        if sid:
            self._set_session_cookie(sid)
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str, status: int = 200) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        sid = getattr(self, "_session_id", None)
        if sid:
            self._set_session_cookie(sid)
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict | None:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        try:
            raw = self.rfile.read(length)
            return json.loads(raw)
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning("Bad JSON body: %s", exc)
            return None

    def _parse_multipart(self) -> tuple[str, bytes] | None:
        """Parse a single-file multipart/form-data upload.

        Returns ``(filename, content_bytes)`` on success or ``None``
        after writing an error response.  Only handles the simple case
        of one file part; additional form fields are ignored.
        """
        ctype = self.headers.get("Content-Type", "")
        if not ctype.lower().startswith("multipart/form-data"):
            self._send_json(
                {"ok": False, "error": "Expected multipart/form-data"}, 400)
            return None
        boundary = ""
        for piece in ctype.split(";"):
            piece = piece.strip()
            if piece.lower().startswith("boundary="):
                boundary = piece[len("boundary="):].strip().strip('"')
                break
        if not boundary:
            self._send_json(
                {"ok": False, "error": "Missing multipart boundary"}, 400)
            return None
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            self._send_json({"ok": False, "error": "Empty body"}, 400)
            return None
        if length > _MAX_RECEIPT_BYTES:
            self.send_error(413, "Upload too large")
            return None
        try:
            body = self.rfile.read(length)
        except OSError as exc:
            self._send_json(
                {"ok": False, "error": f"Read failed: {exc}"}, 400)
            return None
        marker = b"--" + boundary.encode("ascii", errors="replace")
        for part in body.split(marker):
            if not part:
                continue
            part = part.lstrip(b"\r\n")
            if part.startswith(b"--"):
                continue
            sep = part.find(b"\r\n\r\n")
            if sep < 0:
                continue
            header_blob = part[:sep].decode("utf-8", errors="replace")
            content = part[sep + 4:]
            if content.endswith(b"\r\n"):
                content = content[:-2]
            filename = ""
            for hline in header_blob.split("\r\n"):
                if hline.lower().startswith("content-disposition"):
                    for token in hline.split(";"):
                        token = token.strip()
                        if token.lower().startswith("filename="):
                            filename = token[len("filename="):].strip()
                            filename = filename.strip('"')
                    break
            if filename:
                return filename, content
        self._send_json(
            {"ok": False, "error": "No file part found"}, 400)
        return None

    def _query_params(self) -> dict[str, str]:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query, keep_blank_values=True)
        return {k: v[0] for k, v in qs.items()}

    def _get_session(self) -> tuple[str, dict]:
        cookie_hdr = self.headers.get("Cookie", "")
        sid = ""
        for part in cookie_hdr.split(";"):
            part = part.strip()
            if part.startswith("hl-session="):
                sid = part[len("hl-session="):]
                break
        with _sessions_lock:
            if sid and sid in _sessions:
                sess = _sessions[sid]
                sess["last_seen"] = time.time()
                return sid, sess
            new_sid = uuid.uuid4().hex
            sess = {
                "created": time.time(),
                "last_seen": time.time(),
                "filters": {},
                "view": "transactions",
            }
            _sessions[new_sid] = sess
            return new_sid, sess

    def _set_session_cookie(self, sid: str) -> None:
        self.send_header(
            "Set-Cookie",
            f"hl-session={sid}; Path=/; HttpOnly; "
            f"SameSite=Strict; Max-Age={_SESSION_MAX_AGE}",
        )

    def _handle_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        jp = self.server.provider.journal_path
        try:
            last_mtime = os.path.getmtime(jp) if jp else 0
        except OSError:
            last_mtime = 0

        shutdown_ev = self.server._shutdown_event
        try:
            while not shutdown_ev.is_set():
                try:
                    cur = os.path.getmtime(jp) if jp else 0
                except OSError:
                    cur = 0
                if cur != last_mtime:
                    last_mtime = cur
                    msg = '{"type":"reload"}'
                    self.wfile.write(
                        f"data: {msg}\n\n".encode("utf-8")
                    )
                    self.wfile.flush()
                shutdown_ev.wait(_SSE_POLL_INTERVAL)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:
        if not self._check_access():
            return
        sid, _sess = self._get_session()
        self._session_id = sid
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        params = self._query_params()

        if path == "/":
            global _CACHED_HTML
            if not _CACHED_HTML:
                _CACHED_HTML = get_index_html()
            self._send_html(_CACHED_HTML)
        elif path == "/api/status":
            self._send_json(self.server.provider.get_status())
        elif path == "/api/transactions":
            self._send_json(self.server.provider.get_transactions(
                search=params.get("search", ""),
                date_begin=params.get("date_begin", ""),
                date_end=params.get("date_end", ""),
                category=params.get("category", ""),
                sort=params.get("sort", "date"),
                sort_dir=params.get("sort_dir", "desc"),
                offset=int(params.get("offset", "0")),
                limit=int(params.get("limit", "100")),
            ))
        elif path == "/api/accounts":
            self._send_json(self.server.provider.get_accounts())
        elif path == "/api/stats":
            self._send_json(self.server.provider.get_stats(
                search=params.get("search", ""),
                date_begin=params.get("date_begin", ""),
                date_end=params.get("date_end", ""),
                category=params.get("category", ""),
            ))
        elif path == "/api/calendar":
            year = params.get("year")
            month = params.get("month")
            forecast = params.get("forecast", "").lower() in ("1", "true")
            self._send_json(self.server.provider.get_calendar_data(
                year=int(year) if year else None,
                month=int(month) if month else None,
                forecast=forecast,
            ))
        elif path == "/api/monthly":
            self._send_json(self.server.provider.get_monthly_summary(
                search=params.get("search", ""),
                date_begin=params.get("date_begin", ""),
                date_end=params.get("date_end", ""),
                category=params.get("category", ""),
            ))
        elif path == "/api/balances":
            self._send_json(self.server.provider.get_balance_history(
                date_begin=params.get("date_begin", ""),
                date_end=params.get("date_end", ""),
            ))
        elif path == "/api/reload":
            self.server.provider.reload()
            self._send_json({"ok": True, "status": self.server.provider.get_status()})
        elif path == "/api/config":
            self._send_json(self.server.provider.get_config())
        elif path == "/api/budget":
            self._send_json(self.server.provider.get_budget(
                months=int(params.get("months", "6")),
                date_begin=params.get("date_begin", ""),
                date_end=params.get("date_end", ""),
                category=params.get("category", ""),
            ))
        elif path == "/api/burndown":
            self._send_json(self.server.provider.get_burndown(
                month=params.get("month", ""),
            ))
        elif path == "/api/export":
            fmt = params.get("format", "csv")
            result = self.server.provider.get_export(fmt=fmt)
            if result.get("ok") and "data" in result:
                ctype = result.get("content_type", "text/plain")
                ext = "journal" if fmt == "journal" else "csv"
                data = result["data"].encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="export.{ext}"',
                )
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self._send_json(result, 500)
        elif path == "/api/parse-date":
            q = params.get("q", "")
            self._send_json(self.server.provider.parse_date(q))
        elif path == "/api/events":
            self._handle_sse()
            return
        elif path == "/api/workflows":
            try:
                from hl.hl_workflow import WorkflowStore
                store = WorkflowStore()
                wfs = store.list_workflows()
                self._send_json({
                    "ok": True,
                    "workflows": [wf.to_dict() for wf in wfs],
                })
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": f"Workflow module unavailable: {exc}"},
                    500,
                )
        elif path.startswith("/api/workflows/") and "/logs" in path:
            wf_id = path.split("/")[3]
            try:
                from hl.hl_workflow import list_run_logs
                logs = list_run_logs(workflow_name="", limit=50)
                wf_logs = [lg for lg in logs if wf_id in lg.get("_file", "")]
                if not wf_logs:
                    from hl.hl_workflow import WorkflowStore
                    store = WorkflowStore()
                    wf = store.get(wf_id)
                    if wf:
                        wf_logs = list_run_logs(
                            workflow_name=wf.name, limit=50)
                self._send_json({"ok": True, "logs": wf_logs})
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, 500)
        elif path.startswith("/api/workflows/") and "/export" in path:
            wf_id = path.split("/")[3]
            try:
                from hl.hl_workflow import WorkflowStore
                store = WorkflowStore()
                wf = store.get(wf_id)
                if wf is None:
                    self._send_json(
                        {"ok": False, "error": "Workflow not found"}, 404)
                else:
                    self._send_json({"ok": True, "workflow": wf.to_dict()})
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, 500)
        elif path.startswith("/api/workflows/"):
            wf_id = path.split("/")[3]
            try:
                from hl.hl_workflow import WorkflowStore
                store = WorkflowStore()
                wf = store.get(wf_id)
                if wf is None:
                    self._send_json(
                        {"ok": False, "error": "Workflow not found"}, 404)
                else:
                    self._send_json({"ok": True, "workflow": wf.to_dict()})
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, 500)
        elif path == "/api/entry/defaults":
            self._send_json(self.server.provider.get_entry_defaults(
                date_str=params.get("date", ""),
                category=params.get("category", ""),
            ))
        elif path == "/api/entry/recent":
            try:
                limit = int(params.get("limit", "10"))
            except ValueError:
                limit = 10
            self._send_json(
                self.server.provider.get_recent_entries(limit)
            )
        elif path.startswith("/favicon"):
            self.send_error(204)
        else:
            self.send_error(404, "Not Found")

    def do_POST(self) -> None:
        if not self._check_access():
            return
        sid, _sess = self._get_session()
        self._session_id = sid
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/api/recategorize":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            line_number = body.get("line_number")
            file_path = body.get("file_path", "")
            new_account = body.get("new_account", "")
            if line_number is None or not new_account:
                self._send_json(
                    {"ok": False, "error": "Missing line_number or new_account"},
                    400,
                )
                return
            result = self.server.provider.recategorize(
                int(line_number), file_path, new_account
            )
            status = 200 if result.get("ok") else 400
            self._send_json(result, status)
        elif path == "/api/update_transaction":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            line_number = body.get("line_number")
            file_path = body.get("file_path", "")
            if line_number is None:
                self._send_json(
                    {"ok": False, "error": "Missing line_number"}, 400,
                )
                return
            result = self.server.provider.update(
                int(line_number),
                file_path,
                new_date=body.get("date"),
                new_description=body.get("description"),
                new_amount=body.get("amount"),
                new_account=body.get("account"),
            )
            status = 200 if result.get("ok") else 400
            self._send_json(result, status)
        elif path == "/api/batch_update":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            transactions = body.get("transactions", [])
            if not transactions:
                self._send_json({"ok": False, "error": "No transactions provided"}, 400)
                return
            result = self.server.provider.batch_update(transactions)
            status = 200 if result.get("ok") else 400
            self._send_json(result, status)
        elif path == "/api/rename_category":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            old_name = body.get("old_name", "")
            new_name = body.get("new_name", "")
            if not old_name or not new_name:
                self._send_json({"ok": False, "error": "Missing old_name or new_name"}, 400)
                return
            result = self.server.provider.rename_category(old_name, new_name)
            status = 200 if result.get("ok") else 400
            self._send_json(result, status)
        elif path == "/api/config":
            body = self._read_json_body()
            if body is None:
                return
            result = self.server.provider.update_config(body)
            if result.get("ok"):
                global _CACHED_HTML
                _CACHED_HTML = ""
            status = 200 if result.get("ok") else 400
            self._send_json(result, status)
        elif path == "/api/reload":
            self.server.provider.reload()
            self._send_json({"ok": True, "status": self.server.provider.get_status()})
        elif path == "/api/import":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            csv_path = body.get("csv_path", "")
            if not csv_path:
                self._send_json(
                    {"ok": False, "error": "csv_path is required"}, 400,
                )
                return
            try:
                from hl.hl_import_pipeline import PipelineConfig, run_pipeline

                cfg = PipelineConfig(
                    csv_path=csv_path,
                    rules_path=body.get("rules_path", ""),
                    journal_path=body.get("journal_path", ""),
                    institution=body.get("bank", ""),
                    dry_run=body.get("dry_run", True),
                    interactive=False,
                    auto_approve=not body.get("dry_run", True),
                    verbose=False,
                )
                rc = run_pipeline(cfg)
                if rc == 0:
                    self.server.provider.reload()
                    self._send_json({"ok": True, "imported": csv_path})
                else:
                    self._send_json(
                        {"ok": False, "error": f"Pipeline returned {rc}"},
                        500,
                    )
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": f"Import module unavailable: {exc}"},
                    500,
                )
            except (OSError, ValueError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif path == "/api/tag":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            line_number = body.get("line_number")
            file_path = body.get("file_path", "")
            add_tags = body.get("tags", {})
            remove_tags = body.get("remove", [])
            if line_number is None:
                self._send_json(
                    {"ok": False, "error": "Missing line_number"}, 400,
                )
                return
            txns = self.server.provider._transactions
            txn = None
            for t in txns:
                if t.line_number == int(line_number) and (
                    not file_path or t.file_path == file_path
                ):
                    txn = t
                    break
            if txn is None:
                self._send_json(
                    {"ok": False, "error": "Transaction not found"}, 404,
                )
                return
            try:
                from hl.hl_journal import tag_transaction

                ok = tag_transaction(txn, add_tags, remove=remove_tags)
                if ok:
                    self._send_json({"ok": True, "tags": txn.tags})
                else:
                    self._send_json(
                        {"ok": False, "error": "Failed to update tags"}, 500,
                    )
            except (ImportError, OSError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif path == "/api/agent":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            message = body.get("message", "")
            history = body.get("history", [])
            if not message:
                self._send_json(
                    {"ok": False, "error": "No message provided"}, 400
                )
                return
            try:
                from hl.hl_ai_config import load_config
                from hl.hl_ai_engine import (
                    chat_completion,
                    build_system_prompt,
                    active_tools,
                    process_tool_calls,
                )

                config = load_config()
                system_prompt = build_system_prompt(
                    config.get("system_prompt", ""), ""
                )
                messages: list[dict] = [
                    {"role": "system", "content": system_prompt}
                ]
                for h in history:
                    if h.get("role") in ("user", "assistant"):
                        messages.append(
                            {
                                "role": h["role"],
                                "content": h.get("content", ""),
                            }
                        )
                messages.append({"role": "user", "content": message})
                tools = active_tools()
                resp = chat_completion(
                    config["endpoint"],
                    config["model"],
                    messages,
                    tools or None,
                    config.get("timeout", 300),
                )
                choice = resp.get("choices", [{}])[0]
                msg = choice.get("message", {})
                if msg.get("tool_calls"):
                    messages.append(msg)
                    tool_results = process_tool_calls(
                        resp, config.get("journal_file", "")
                    )
                    messages.extend(tool_results)
                    resp = chat_completion(
                        config["endpoint"],
                        config["model"],
                        messages,
                        tools or None,
                        config.get("timeout", 300),
                    )
                    choice = resp.get("choices", [{}])[0]
                    msg = choice.get("message", {})
                content = msg.get("content", "")
                try:
                    from hl.hl_mcp_web import drain_commands
                    commands = drain_commands()
                except ImportError:
                    commands = []
                self._send_json({"ok": True, "response": content, "commands": commands})
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": f"AI modules not available: {exc}"},
                    500,
                )
            except (OSError, ValueError, KeyError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
            except Exception as exc:
                logger.warning(
                    "Unexpected error in AI agent endpoint: %s", exc,
                    exc_info=True,
                )
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif path == "/api/workflows":
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            try:
                from hl.hl_workflow import WorkflowStore, Workflow, WorkflowStep
                store = WorkflowStore()
                name = body.get("name", "")
                if not name:
                    self._send_json(
                        {"ok": False, "error": "name is required"}, 400)
                    return
                steps = []
                for sd in body.get("steps", []):
                    steps.append(WorkflowStep.from_dict(sd))
                wf = Workflow(
                    name=name,
                    description=body.get("description", ""),
                    steps=steps,
                    schedule=body.get("schedule", ""),
                    enabled=body.get("enabled", True),
                    tags=body.get("tags", []),
                )
                store.save(wf)
                self._send_json({"ok": True, "workflow": wf.to_dict()})
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, 500)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
        elif path.startswith("/api/workflows/") and path.endswith("/run"):
            wf_id = path.split("/")[3]
            try:
                from hl.hl_workflow import (
                    WorkflowStore, WorkflowRunner, save_run_log)
                store = WorkflowStore()
                wf = store.get(wf_id)
                if wf is None:
                    self._send_json(
                        {"ok": False, "error": "Workflow not found"}, 404)
                    return
                body = self._read_json_body() or {}
                dry = body.get("dry_run", False)
                output_lines: list[str] = []
                runner = WorkflowRunner(
                    wf, output_callback=output_lines.append, dry_run=dry)
                result = runner.run()
                log_path = save_run_log(result)
                self._send_json({
                    "ok": True,
                    "success": result.success,
                    "summary": result.summary(),
                    "output": "\n".join(output_lines),
                    "log": log_path,
                })
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, 500)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 500)
        elif path.startswith("/api/workflows/") and path.endswith("/toggle"):
            wf_id = path.split("/")[3]
            try:
                from hl.hl_workflow import WorkflowStore
                store = WorkflowStore()
                wf = store.get(wf_id)
                if wf is None:
                    self._send_json(
                        {"ok": False, "error": "Workflow not found"}, 404)
                    return
                wf.enabled = not wf.enabled
                store.save(wf)
                self._send_json(
                    {"ok": True, "workflow": wf.to_dict()})
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, 500)
        elif path.startswith("/api/workflows/"):
            wf_id = path.split("/")[3]
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "error": "Invalid JSON"}, 400)
                return
            action = body.get("_action", "update")
            try:
                from hl.hl_workflow import WorkflowStore, WorkflowStep
                store = WorkflowStore()
                if action == "delete":
                    ok = store.delete(wf_id)
                    self._send_json({"ok": ok})
                    return
                wf = store.get(wf_id)
                if wf is None:
                    self._send_json(
                        {"ok": False, "error": "Workflow not found"}, 404)
                    return
                if "name" in body:
                    wf.name = body["name"]
                if "description" in body:
                    wf.description = body["description"]
                if "schedule" in body:
                    wf.schedule = body["schedule"]
                if "enabled" in body:
                    wf.enabled = body["enabled"]
                if "tags" in body:
                    wf.tags = body["tags"]
                if "steps" in body:
                    wf.steps = [WorkflowStep.from_dict(s)
                                for s in body["steps"]]
                store.save(wf)
                self._send_json({"ok": True, "workflow": wf.to_dict()})
            except ImportError as exc:
                self._send_json(
                    {"ok": False, "error": str(exc)}, 500)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
        elif path == "/api/autocomplete":
            body = self._read_json_body()
            if body is None:
                self._send_json(
                    {"ok": False, "error": "Invalid JSON"}, 400)
                return
            result = self.server.provider.entry_autocomplete(
                field=body.get("field", ""),
                query=body.get("query", ""),
                context=body.get("context") or {},
            )
            self._send_json(result, 200 if result.get("ok") else 400)
        elif path == "/api/entry/preview":
            body = self._read_json_body()
            if body is None:
                self._send_json(
                    {"ok": False, "error": "Invalid JSON"}, 400)
                return
            result = self.server.provider.entry_preview(body)
            self._send_json(result, 200)
        elif path == "/api/entry":
            if not self._check_edit_mode():
                return
            body = self._read_json_body()
            if body is None:
                self._send_json(
                    {"ok": False, "error": "Invalid JSON"}, 400)
                return
            result = self.server.provider.entry_commit(
                body,
                client_uuid=self.headers.get("X-HL-Client-UUID", "").strip(),
            )
            self._send_json(result, 200 if result.get("ok") else 400)
        elif path == "/api/entry/undo":
            if not self._check_edit_mode():
                return
            body = self._read_json_body()
            if body is None:
                self._send_json(
                    {"ok": False, "error": "Invalid JSON"}, 400)
                return
            result = self.server.provider.entry_undo(
                token=str(body.get("token") or ""),
            )
            self._send_json(result, 200 if result.get("ok") else 400)
        elif path == "/api/receipt":
            if not self._check_edit_mode():
                return
            parsed = self._parse_multipart()
            if parsed is None:
                return
            filename, blob = parsed
            result = self.server.provider.process_receipt(blob, filename)
            if result.get("ok"):
                status = 200
            elif result.get("code") == "ocr_unavailable":
                status = 503
            else:
                status = 400
            self._send_json(result, status)
        else:
            self.send_error(404, "Not Found")


# ── Server ────────────────────────────────────────────────────────────


class HLWebServer(ThreadingHTTPServer):
    """Threaded HTTP server with journal data provider and lifecycle."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        host: str = _DEFAULT_HOST,
        port: int = _DEFAULT_PORT,
        journal_path: str | None = None,
        whitelist_entries: list[str] | None = None,
        *,
        currency: str = "$",
        certfile: str = "",
        keyfile: str = "",
        auth_token: str = "",
    ):
        self.host = host
        self.port = port
        self.whitelist = _parse_whitelist(
            whitelist_entries or list(_DEFAULT_WHITELIST)
        )
        self.provider = WebDataProvider(journal_path, currency=currency)
        self._shutdown_event = threading.Event()
        self.auth_token = auth_token
        self._sse_clients: list[threading.Event] = []
        self._tls = bool(certfile)
        super().__init__((host, port), HLWebHandler)
        if certfile:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile, keyfile or None)
            self.socket = ctx.wrap_socket(
                self.socket, server_side=True,
            )

    def server_close(self) -> None:
        super().server_close()
        _remove_pid_file()


# ── PID file management ──────────────────────────────────────────────


def _ensure_state_dir() -> None:
    os.makedirs(_STATE_DIR, exist_ok=True)


def _write_pid_file(pid: int | None = None) -> None:
    _ensure_state_dir()
    with open(_PID_FILE, "w") as f:
        f.write(str(pid or os.getpid()))


def _read_pid_file() -> int | None:
    try:
        with open(_PID_FILE) as f:
            return int(f.read().strip())
    except (FileNotFoundError, ValueError):
        return None


def _remove_pid_file() -> None:
    try:
        os.unlink(_PID_FILE)
    except FileNotFoundError:
        logger.debug("PID file %s already removed", _PID_FILE)
    _remove_port_file()


def _write_port_file(port: int) -> None:
    _ensure_state_dir()
    with open(_PORT_FILE, "w") as f:
        f.write(str(port))


def _read_port_file() -> int | None:
    try:
        with open(_PORT_FILE) as f:
            return int(f.read().strip())
    except (FileNotFoundError, ValueError):
        return None


def _remove_port_file() -> None:
    try:
        os.unlink(_PORT_FILE)
    except FileNotFoundError:
        logger.debug("Port file %s already removed", _PORT_FILE)


def _is_process_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _check_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex((host, port)) == 0


# ── Log file management ──────────────────────────────────────────────


def _setup_file_logging() -> None:
    _ensure_state_dir()
    file_handler = logging.FileHandler(_LOG_FILE)
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s [hl-web] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    ))
    root = logging.getLogger("hl")
    root.addHandler(file_handler)
    root.setLevel(logging.DEBUG)


def _setup_console_logging(verbose: bool = False) -> None:
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.DEBUG if verbose else logging.WARNING)
    console.setFormatter(logging.Formatter("%(levelname)-7s %(message)s"))
    root = logging.getLogger("hl")
    if not any(isinstance(h, logging.StreamHandler) and h.stream is sys.stderr
               for h in root.handlers):
        root.addHandler(console)


# ── Server lifecycle ──────────────────────────────────────────────────


def _action_start(
    host: str,
    port: int,
    journal: str | None,
    whitelist_entries: list[str],
    daemon: bool,
    verbose: bool,
    certfile: str = "",
    keyfile: str = "",
    auth_token: str = "",
) -> int:
    existing_pid = _read_pid_file()
    if existing_pid and _is_process_running(existing_pid):
        print(f"hl web is already running (PID {existing_pid})", file=sys.stderr)
        return 1

    if _check_port_in_use("127.0.0.1", port):
        print(f"Error: port {port} is already in use", file=sys.stderr)
        return 1

    if daemon:
        return _start_daemon(
            host, port, journal, whitelist_entries, verbose,
            certfile=certfile, keyfile=keyfile, auth_token=auth_token,
        )

    return _run_foreground(
        host, port, journal, whitelist_entries, verbose,
        certfile=certfile, keyfile=keyfile, auth_token=auth_token,
    )


def _run_foreground(
    host: str,
    port: int,
    journal: str | None,
    whitelist_entries: list[str],
    verbose: bool,
    certfile: str = "",
    keyfile: str = "",
    auth_token: str = "",
) -> int:
    _setup_file_logging()
    _setup_console_logging(verbose)

    try:
        web_config = _load_web_config()
        server = HLWebServer(
            host, port, journal, whitelist_entries,
            currency=web_config.get("currency", "$"),
            certfile=certfile, keyfile=keyfile,
            auth_token=auth_token,
        )
    except OSError as exc:
        print(f"Error: cannot bind to {host}:{port}: {exc}", file=sys.stderr)
        return 1

    if server.provider.error:
        print(f"Warning: {server.provider.error}", file=sys.stderr)

    _write_pid_file()
    _write_port_file(port)

    def _handle_sigterm(signum, frame):
        logger.info("Received SIGTERM, shutting down")
        server.shutdown()

    def _handle_sighup(signum, frame):
        logger.info("Received SIGHUP, reloading journal data")
        server.provider.reload()
        global _CACHED_HTML
        _CACHED_HTML = ""

    signal.signal(signal.SIGTERM, _handle_sigterm)
    signal.signal(signal.SIGHUP, _handle_sighup)

    scheme = "https" if certfile else "http"
    net_display = "localhost" if host == "0.0.0.0" else host
    print(f"hl web server running on {scheme}://{net_display}:{port}/")
    print(f"  journal: {server.provider.journal_path or '(none)'}")
    print(f"  PID file: {_PID_FILE}")
    print(f"  log file: {_LOG_FILE}")
    print(f"  whitelist: {', '.join(str(n) for n in server.whitelist)}")
    if auth_token:
        print("  auth: Bearer token required")
    print("Press Ctrl-C to stop.")
    logger.info("Server started on %s:%d", host, port)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
        logger.info("Server stopped")
    return 0


def _start_daemon(
    host: str,
    port: int,
    journal: str | None,
    whitelist_entries: list[str],
    verbose: bool,
    certfile: str = "",
    keyfile: str = "",
    auth_token: str = "",
) -> int:
    try:
        pid = os.fork()
    except AttributeError:
        print("Error: daemon mode not supported on this platform", file=sys.stderr)
        print("Run without --daemon for foreground mode.", file=sys.stderr)
        return 1

    if pid > 0:
        time.sleep(0.3)
        if _is_process_running(pid):
            print(f"hl web started in background (PID {pid})")
            print(f"  http://localhost:{port}/")
            print(f"  Stop with: hl web stop")
            return 0
        else:
            print("Error: daemon process exited immediately", file=sys.stderr)
            return 1

    os.setsid()
    devnull = os.open(os.devnull, os.O_RDWR)
    os.dup2(devnull, 0)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)
    os.close(devnull)

    _setup_file_logging()

    try:
        web_config = _load_web_config()
        server = HLWebServer(
            host, port, journal, whitelist_entries,
            currency=web_config.get("currency", "$"),
            certfile=certfile, keyfile=keyfile,
            auth_token=auth_token,
        )
    except OSError as exc:
        logger.error("Cannot bind to %s:%d: %s", host, port, exc)
        print(f"Error: Cannot bind to {host}:{port}: {exc}", file=sys.stderr)
        raise SystemExit(1)

    _write_pid_file()
    _write_port_file(port)

    def _handle_sigterm(signum, frame):
        logger.info("Daemon received SIGTERM, shutting down")
        server.shutdown()

    def _handle_sighup(signum, frame):
        logger.info("Daemon received SIGHUP, reloading journal data")
        server.provider.reload()
        global _CACHED_HTML
        _CACHED_HTML = ""

    signal.signal(signal.SIGTERM, _handle_sigterm)
    signal.signal(signal.SIGHUP, _handle_sighup)

    logger.info("Daemon started on %s:%d (PID %d)", host, port, os.getpid())
    try:
        server.serve_forever()
    finally:
        server.server_close()
        logger.info("Daemon stopped")
    raise SystemExit(0)


def _action_stop() -> int:
    pid = _read_pid_file()
    if pid is None:
        print("hl web is not running (no PID file found)", file=sys.stderr)
        return 1
    if not _is_process_running(pid):
        print(f"hl web is not running (stale PID {pid})", file=sys.stderr)
        _remove_pid_file()
        return 1
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(30):
            time.sleep(0.1)
            if not _is_process_running(pid):
                break
        if _is_process_running(pid):
            os.kill(pid, signal.SIGKILL)
            time.sleep(0.2)
        _remove_pid_file()
        print(f"hl web stopped (PID {pid})")
        return 0
    except ProcessLookupError:
        _remove_pid_file()
        print(f"hl web already stopped (PID {pid})")
        return 0
    except PermissionError:
        print(f"Error: cannot stop PID {pid} (permission denied)", file=sys.stderr)
        return 1


def _action_restart(
    host: str,
    port: int,
    journal: str | None,
    whitelist_entries: list[str],
    daemon: bool,
    verbose: bool,
    certfile: str = "",
    keyfile: str = "",
    auth_token: str = "",
) -> int:
    pid = _read_pid_file()
    if pid and _is_process_running(pid):
        print(f"Stopping hl web (PID {pid})...")
        rc = _action_stop()
        if rc != 0:
            return rc
        time.sleep(0.3)
    return _action_start(
        host, port, journal, whitelist_entries, daemon, verbose,
        certfile=certfile, keyfile=keyfile, auth_token=auth_token,
    )


def _action_reload() -> int:
    pid = _read_pid_file()
    if pid is None:
        print("hl web is not running (no PID file found)", file=sys.stderr)
        return 1
    if not _is_process_running(pid):
        print(f"hl web is not running (stale PID {pid})", file=sys.stderr)
        _remove_pid_file()
        return 1
    try:
        os.kill(pid, signal.SIGHUP)
        print(f"Sent reload signal to hl web (PID {pid})")
        return 0
    except ProcessLookupError:
        print(f"hl web is not running (PID {pid})", file=sys.stderr)
        _remove_pid_file()
        return 1
    except PermissionError:
        print(f"Error: cannot signal PID {pid} (permission denied)", file=sys.stderr)
        return 1


def _action_log() -> int:
    if not os.path.isfile(_LOG_FILE):
        print(f"No log file at {_LOG_FILE}", file=sys.stderr)
        return 1
    try:
        os.execlp("tail", "tail", "-f", "-n", "50", _LOG_FILE)
    except OSError:
        logger.debug("Failed to exec tail for log file", exc_info=True)
    try:
        with open(_LOG_FILE) as f:
            lines = f.readlines()
            for line in lines[-50:]:
                print(line, end="")
        return 0
    except OSError as exc:
        print(f"Error: cannot read {_LOG_FILE}: {exc}", file=sys.stderr)
        return 1


def _action_status() -> int:
    pid = _read_pid_file()
    if pid is None:
        print("hl web is not running")
        return 1
    if not _is_process_running(pid):
        print(f"hl web is not running (stale PID file: {pid})")
        _remove_pid_file()
        return 1
    port = _read_port_file() or _DEFAULT_PORT
    print(f"hl web is running (PID {pid})")
    print(f"  URL:      http://localhost:{port}/")
    print(f"  PID file: {_PID_FILE}")
    print(f"  log file: {_LOG_FILE}")
    return 0


def _action_url() -> int:
    pid = _read_pid_file()
    if pid is None or not _is_process_running(pid):
        if pid is not None:
            _remove_pid_file()
        print("hl web is not running", file=sys.stderr)
        return 1
    port = _read_port_file() or _DEFAULT_PORT
    print(f"http://localhost:{port}/")
    return 0


def _action_open(port: int | None = None, journal: str | None = None,
                 whitelist_entries: list[str] | None = None,
                 verbose: bool = False) -> int:
    """Start the server if needed and open the URL in the default browser."""
    if not is_server_running():
        cfg = _load_web_config()
        use_port = port if port is not None else cfg["port"]
        use_whitelist = whitelist_entries or cfg["whitelist_ips"]
        print("Starting hl web...")
        rc = _start_daemon(
            _DEFAULT_HOST, use_port, journal, use_whitelist, verbose,
        )
        if rc != 0:
            return rc
        time.sleep(0.5)
    url = get_server_url()
    if url:
        print(f"Opening {url}")
        webbrowser.open(url)
        return 0
    print("Error: could not determine server URL", file=sys.stderr)
    return 1


def start_and_open() -> int:
    """Public helper: start daemon (if needed) and open browser.

    Used by the main TUI menu to avoid duplicating the open logic.
    """
    return _action_open()


def get_server_url() -> str | None:
    """Return the URL of the running hl web server, or None."""
    pid = _read_pid_file()
    if pid is None or not _is_process_running(pid):
        return None
    port = _read_port_file() or _DEFAULT_PORT
    return f"http://localhost:{port}/"


def is_server_running() -> bool:
    """Return True if hl web is running."""
    pid = _read_pid_file()
    return pid is not None and _is_process_running(pid)


def get_log_file_path() -> str:
    """Return the path to the hl web log file."""
    return _LOG_FILE


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl web",
        description="Local web interface for hledger data.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            actions:
              start     Start the web server (default)
              stop      Stop a running server
              restart   Restart the server
              reload    Reload journal data without restart
              log       Tail the server log file
              status    Show whether the server is running
              url       Print the URL of the running server
              open      Start if needed and open in browser

            examples:
              hl web                        # start on port 8787
              hl web open                   # start if needed and open browser
              hl web start --port 9000      # custom port
              hl web start --daemon         # run in background
              hl web stop                   # stop a running server
              hl web reload                 # reload journal data
              hl web log                    # tail the log file
              hl web start --allow-ip 192.168.1.0/24  # allow LAN access
        """),
    )
    parser.add_argument(
        "action",
        nargs="?",
        default="start",
        choices=["start", "stop", "restart", "reload", "log", "status", "url", "open"],
        help="Server action (default: start)",
    )
    parser.add_argument(
        "--port", "-p",
        type=int,
        default=None,
        help=f"TCP port (default: {_DEFAULT_PORT})",
    )
    parser.add_argument(
        "--allow-ip",
        action="append",
        default=None,
        dest="allow_ips",
        metavar="IP",
        help="IP address or CIDR range to allow (repeatable; "
             "default: localhost only)",
    )
    parser.add_argument(
        "--daemon", "-d",
        action="store_true",
        help="Run as a background daemon",
    )
    parser.add_argument(
        "-f", "--journal",
        default=None,
        help="Path to the hledger journal file",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose console output",
    )
    parser.add_argument(
        "--cert",
        default="",
        metavar="FILE",
        help="TLS certificate file (enables HTTPS)",
    )
    parser.add_argument(
        "--key",
        default="",
        metavar="FILE",
        help="TLS private key file (default: bundled in cert)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("HL_WEB_TOKEN", ""),
        help="Bearer token for API auth (default: $HL_WEB_TOKEN)",
    )
    return parser


def _load_web_config() -> dict:
    """Load web config from etc/ai.yaml (preferred) or categories-ui.conf."""
    defaults: dict = {
        "port": _DEFAULT_PORT,
        "whitelist_ips": list(_DEFAULT_WHITELIST),
        "currency": "$",
    }
    try:
        from hl.hl_config import find_config_path, _find_project_root
        config_path = find_config_path()
        if config_path.endswith((".yaml", ".yml")):
            try:
                import yaml
            except ImportError:
                return defaults
            if os.path.isfile(config_path):
                with open(config_path, "r", encoding="utf-8") as f:
                    ydata = yaml.safe_load(f) or {}
                web = ydata.get("web", {})
                if isinstance(web, dict):
                    if web.get("port") is not None:
                        defaults["port"] = int(web["port"])
                    ips = web.get("whitelist_ips", [])
                    if isinstance(ips, list) and ips:
                        defaults["whitelist_ips"] = list(_DEFAULT_WHITELIST) + [
                            str(ip) for ip in ips
                        ]
        elif os.path.isfile(config_path):
            import configparser
            cfg = configparser.ConfigParser()
            cfg.read(config_path)
            if cfg.has_section("web"):
                defaults["port"] = cfg.getint("web", "port", fallback=_DEFAULT_PORT)
                raw_ips = cfg.get("web", "whitelist_ips", fallback="")
                if raw_ips:
                    extra = [ip.strip() for ip in raw_ips.split(",") if ip.strip()]
                    defaults["whitelist_ips"] = list(_DEFAULT_WHITELIST) + extra
    except (OSError, ValueError, ImportError, KeyError) as exc:
        logger.warning("Failed to load web config: %s", exc)
        print(
            f"[WARN] Could not load web config: {exc} — using defaults",
            file=sys.stderr,
        )
    try:
        from hl.hl_config import _find_project_root
        root = _find_project_root()
        if root:
            import_cfg = os.path.join(root, "etc", "import.yaml")
            if os.path.isfile(import_cfg):
                import yaml
                with open(import_cfg, "r", encoding="utf-8") as f:
                    idata = yaml.safe_load(f) or {}
                cur = idata.get("currency")
                if cur:
                    defaults["currency"] = str(cur)
    except (OSError, ValueError, KeyError, ImportError) as exc:
        logger.debug("Could not read currency from import.yaml: %s", exc)
    return defaults


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    action = args.action

    if action in ("stop", "log", "status", "url", "open"):
        if action == "stop":
            return _action_stop()
        if action == "log":
            return _action_log()
        if action == "url":
            return _action_url()
        if action == "open":
            return _action_open(
                port=args.port,
                journal=args.journal,
                verbose=args.verbose,
            )
        return _action_status()

    web_cfg = _load_web_config()
    port = args.port if args.port is not None else web_cfg["port"]
    whitelist = list(web_cfg["whitelist_ips"])
    if args.allow_ips:
        whitelist.extend(args.allow_ips)

    if action == "reload":
        return _action_reload()

    if action == "restart":
        return _action_restart(
            _DEFAULT_HOST, port, args.journal, whitelist,
            args.daemon, args.verbose,
            certfile=args.cert, keyfile=args.key,
            auth_token=args.token,
        )

    return _action_start(
        _DEFAULT_HOST, port, args.journal, whitelist,
        args.daemon, args.verbose,
        certfile=args.cert, keyfile=args.key,
        auth_token=args.token,
    )


if __name__ == "__main__":
    sys.exit(main())
