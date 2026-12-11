"""mcp.server — JSON-RPC 2.0 over stdio (MCP-shaped, stdlib only).

Purpose: `aledger mcp-server [--organization ID]` for local MCP
clients (Claude Desktop etc. spawn it as a subprocess). No network
listener, no auth token: whoever can spawn the process already has
the user's shell — stdio is local-trust (see SECURITY.md).
Protocol: newline-delimited JSON-RPC 2.0. Methods: initialize, ping,
tools/list, tools/call; notifications (no id) get no reply. Tool
failures return MCP-style isError results with a stable error code;
protocol failures return JSON-RPC errors.
Invariants:
  - stdout carries protocol only; stderr logs tool name + outcome
    code + counts only — never arguments, paths, or financial data.
  - One request line is size-capped; malformed JSON is a -32700
    reply, never a crash; the loop survives any single bad request.
  - All confinement/allowlist logic lives in sandbox/tools/hledger;
    this module only frames messages.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from ..core.paths import is_valid_organization_id
from .tools import TOOLS, ToolContext, ToolError, call_tool

__all__ = ["handle_message", "serve", "main", "PROTOCOL_VERSION"]

PROTOCOL_VERSION = "2024-11-05"
_MAX_LINE = 1_000_000


def _result(req_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id,
            "error": {"code": code, "message": message}}


def _tool_result(payload: dict, is_error: bool) -> dict:
    return {"content": [{"type": "text",
                         "text": json.dumps(payload, sort_keys=True)}],
            "structuredContent": payload, "isError": is_error}


def handle_message(ctx: ToolContext, msg, log: TextIO) -> dict | None:
    """One decoded JSON-RPC message -> response dict or None
    (notifications). Never raises; logs name/outcome only."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" \
            or not isinstance(msg.get("method"), str):
        return _error(msg.get("id") if isinstance(msg, dict) else None,
                      -32600, "invalid request")
    req_id, method = msg.get("id"), msg["method"]
    is_notification = "id" not in msg
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        return None if is_notification else _error(
            req_id, -32602, "params must be an object")
    try:
        if method == "initialize":
            version = params.get("protocolVersion")
            ok = isinstance(version, str) and 0 < len(version) <= 32
            result = {"protocolVersion": version if ok else PROTOCOL_VERSION,
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "aledger-mcp",
                                     "version": "0.1.0"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            if not isinstance(name, str) or not isinstance(args, dict):
                return None if is_notification else _error(
                    req_id, -32602, "tools/call needs name + arguments")
            if name not in {t["name"] for t in TOOLS}:
                print("mcp tools/call unknown_tool", file=log, flush=True)
                return None if is_notification else _error(
                    req_id, -32602, "unknown tool")
            try:
                payload = call_tool(ctx, name, args)
            except ToolError as exc:
                print(f"mcp tools/call {name} error={exc.code}",
                      file=log, flush=True)
                result = _tool_result(
                    {"error": {"code": exc.code, "message": str(exc)}},
                    is_error=True)
            else:
                print(f"mcp tools/call {name} ok", file=log, flush=True)
                result = _tool_result(payload, is_error=False)
        elif method.startswith("notifications/"):
            return None
        else:
            print("mcp unknown method", file=log, flush=True)
            return None if is_notification else _error(
                req_id, -32601, "method not found")
    except Exception:  # framing must survive any handler bug
        print("mcp internal_error", file=log, flush=True)
        return None if is_notification else _error(
            req_id, -32603, "internal error")
    return None if is_notification else _result(req_id, result)


def serve(ctx: ToolContext, stdin: TextIO, stdout: TextIO,
          log: TextIO) -> int:
    """Read newline-delimited JSON-RPC until EOF. Returns 0."""
    print(f"mcp serving tools={len(TOOLS)}", file=log, flush=True)
    for line in stdin:
        if len(line) > _MAX_LINE:
            resp = _error(None, -32600, "request too large")
            stdout.write(json.dumps(resp) + "\n")
            stdout.flush()
            continue
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            resp = _error(None, -32700, "parse error")
            stdout.write(json.dumps(resp) + "\n")
            stdout.flush()
            continue
        messages = msg if isinstance(msg, list) else [msg]
        for item in messages:  # JSON-RPC batch support
            resp = handle_message(ctx, item, log)
            if resp is not None:
                stdout.write(json.dumps(resp) + "\n")
                stdout.flush()
    return 0


def main(argv: list[str] | None = None, stdin: TextIO | None = None,
         stdout: TextIO | None = None, stderr: TextIO | None = None,
         root: Path | None = None) -> int:
    """`aledger mcp-server [--organization ID]` entry point. A leading
    'mcp-server' token is accepted so either dispatch style works."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "mcp-server":
        argv = argv[1:]
    parser = argparse.ArgumentParser(prog="aledger mcp-server")
    parser.add_argument("--organization", default=None,
                        help="default organization id for tools")
    args = parser.parse_args(argv)
    if args.organization and not is_valid_organization_id(args.organization):
        parser.error("invalid organization id")
    ctx = ToolContext(root=root, default_organization=args.organization)
    return serve(ctx, stdin or sys.stdin, stdout or sys.stdout,
                 stderr or sys.stderr)
