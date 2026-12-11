"""mcp — sandboxed MCP server (stdio JSON-RPC 2.0, stdlib only).

Layout: sandbox.py (path confinement to $ALEDGER_DATA) · tools.py
(registry + handlers) · hledger.py (allowlisted query, argv only) ·
server.py (framing + `mcp-server` main). Threat model: SECURITY.md.
Legacy lib/hl MCP modules are NOT imported here (S4/S5 in SECURITY.md).
"""
from __future__ import annotations

from .sandbox import SandboxError, resolve_in_data
from .server import main
from .tools import TOOLS, WRITE_TOOLS, ToolContext, ToolError, call_tool

__all__ = ["main", "TOOLS", "WRITE_TOOLS", "ToolContext", "ToolError",
           "call_tool", "SandboxError", "resolve_in_data"]
