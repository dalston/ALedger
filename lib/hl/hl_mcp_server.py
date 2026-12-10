"""hl_mcp_server -- Standalone MCP server exposing all hl tools over stdio.

Converts OpenAI function-calling schemas from each hl_mcp_* module into
MCP Tool format, builds a unified dispatch index, and runs the server
on stdio transport using the official ``mcp`` SDK.

    hl mcp-server                         # auto-detect journal
    hl mcp-server -f main.journal         # explicit journal file
    hl mcp-server -v                      # debug logging to stderr
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from hl import hl_mcp_hledger, hl_mcp_tools, hl_mcp_chart
from hl import hl_mcp_file, hl_mcp_obsidian, hl_mcp_web, hl_mcp_docs

__all__ = [
    "MODULES",
    "WEB_MCP_TOOLS",
    "convert_openai_to_mcp",
    "build_tool_index",
    "create_server",
    "main",
]

logger = logging.getLogger(__name__)


# ── Module Registry ──────────────────────────────────────────────

MODULES = {
    'hledger':  hl_mcp_hledger,
    'hl-tools': hl_mcp_tools,
    'chart':    hl_mcp_chart,
    'file':     hl_mcp_file,
    'obsidian': hl_mcp_obsidian,
    'web':      hl_mcp_web,
    'docs':     hl_mcp_docs,
}

WEB_MCP_TOOLS = {'web_get_state'}


# ── Schema Conversion ───────────────────────────────────────────

def convert_openai_to_mcp(openai_schema: dict) -> Tool:
    """Convert an OpenAI function-calling schema to an MCP Tool."""
    func = openai_schema['function']
    return Tool(
        name=func['name'],
        description=func.get('description', ''),
        inputSchema=func.get(
            'parameters', {'type': 'object', 'properties': {}}
        ),
    )


def build_tool_index(
    modules: dict | None = None,
) -> tuple[list[Tool], dict[str, tuple]]:
    """Build MCP tool list and name -> (module, module_name) dispatch.

    Web module is filtered to read-only tools only (web_get_state).
    """
    if modules is None:
        modules = MODULES

    tools: list[Tool] = []
    dispatch: dict[str, tuple] = {}

    for mod_name, mod in modules.items():
        for schema in mod.TOOLS:
            tool_name = schema['function']['name']
            if mod_name == 'web' and tool_name not in WEB_MCP_TOOLS:
                continue
            mcp_tool = convert_openai_to_mcp(schema)
            tools.append(mcp_tool)
            dispatch[mcp_tool.name] = (mod, mod_name)

    return tools, dispatch


# ── Tool Call Dispatch ───────────────────────────────────────────

async def _handle_call(
    name: str,
    arguments: dict,
    dispatch: dict[str, tuple],
    *,
    journal_file: str,
    project_root: str,
) -> str:
    """Route a tool call to the appropriate module's execute()."""
    if name not in dispatch:
        raise ValueError(f"Unknown tool: {name}")

    mod, mod_name = dispatch[name]

    kwargs: dict = {}
    if mod_name == 'hledger':
        kwargs['journal_file'] = journal_file
    elif mod_name == 'hl-tools':
        kwargs['journal_file'] = journal_file
    elif mod_name == 'docs':
        kwargs['project_root'] = project_root

    result = await asyncio.to_thread(
        mod.execute, name, arguments, **kwargs
    )
    return str(result)


# ── Server Factory ───────────────────────────────────────────────

def create_server(
    journal_file: str,
    project_root: str,
) -> Server:
    """Create and configure the MCP server instance."""
    server = Server("hl-mcp")
    tools, dispatch = build_tool_index()

    @server.list_tools()
    async def list_tools():
        return tools

    @server.call_tool()
    async def call_tool(name: str, arguments: dict | None = None):
        arguments = arguments or {}
        try:
            result = await _handle_call(
                name, arguments, dispatch,
                journal_file=journal_file,
                project_root=project_root,
            )
            return [TextContent(type="text", text=result)]
        except Exception as exc:
            logger.exception("Tool %s failed", name)
            return [TextContent(
                type="text",
                text=f"Error: {exc}",
                isError=True,
            )]

    return server


# ── Async Runner ─────────────────────────────────────────────────

async def _run(journal_file: str, project_root: str) -> None:
    """Run the server on stdio."""
    server = create_server(journal_file, project_root)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream, write_stream,
            server.create_initialization_options(),
        )


# ── Auto-Detection ───────────────────────────────────────────────

def _find_journal() -> str:
    """Auto-detect journal file from env or cwd."""
    env = os.environ.get('LEDGER_FILE') or os.environ.get(
        'HLEDGER_FILE', ''
    )
    if env:
        return env
    cwd = Path.cwd()
    for name in ('main.journal', 'default.journal', '*.journal'):
        matches = list(cwd.glob(name))
        if matches:
            return str(matches[0])
    return ''


def _find_project_root() -> str:
    """Auto-detect project root from cwd."""
    cwd = Path.cwd()
    for parent in [cwd, *cwd.parents]:
        if (parent / 'main.journal').exists():
            return str(parent)
    return str(cwd)


# ── CLI ──────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='hl mcp-server',
        description='Standalone MCP server exposing all hl tools over stdio.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""examples:
  hl mcp-server                       # auto-detect journal
  hl mcp-server -f main.journal       # explicit journal
  hl mcp-server -v                    # debug logging
""",
    )
    p.add_argument(
        '-f', '--file',
        default='',
        help='Path to main journal file (default: auto-detect)',
    )
    p.add_argument(
        '--project-root',
        default='',
        help='Project root directory (default: auto-detect)',
    )
    p.add_argument(
        '-v', '--verbose',
        action='store_true',
        help='Enable debug logging to stderr',
    )
    return p


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for hl mcp-server."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        stream=sys.stderr,
        format='%(asctime)s %(name)s %(levelname)s %(message)s',
    )

    journal_file = args.file or _find_journal()
    project_root = args.project_root or _find_project_root()

    logger.info(
        'Starting MCP server: journal=%s root=%s',
        journal_file, project_root,
    )

    try:
        asyncio.run(_run(journal_file, project_root))
    except KeyboardInterrupt:
        print('\nAborted.', file=sys.stderr)
        return 130
    return 0


if __name__ == '__main__':
    sys.exit(main())
