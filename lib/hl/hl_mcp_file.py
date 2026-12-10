"""hl_mcp_file -- File I/O MCP server: read, write, and append files.

Provides safe file read/write/append operations as MCP tool calls.
Works both as a standalone CLI and as a library for the AI module.

    hl mcp-file --list-tools
    hl mcp-file --execute file_read --args '{"path":"main.journal"}'
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import textwrap

__all__ = [
    "TOOLS",
    "execute",
    "main",
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool schemas (OpenAI function-calling format)
# ---------------------------------------------------------------------------

TOOLS: list[dict] = [
    {
        'type': 'function',
        'function': {
            'name': 'file_read',
            'description': (
                'Read the contents of a file and return them as text. '
                'Maximum 100KB. Use for reading journal files, reports, '
                'rules files, or any text file.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {
                        'type': 'string',
                        'description': 'Path to the file to read',
                    },
                },
                'required': ['path'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'file_write',
            'description': (
                'Write content to a file, creating it if it does not exist '
                'or overwriting if it does. Creates parent directories as needed.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {
                        'type': 'string',
                        'description': 'Path to the file to write',
                    },
                    'content': {
                        'type': 'string',
                        'description': 'Content to write to the file',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': ['path', 'content'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'file_append',
            'description': (
                'Append content to the end of a file. Creates the file '
                'if it does not exist.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {
                        'type': 'string',
                        'description': 'Path to the file to append to',
                    },
                    'content': {
                        'type': 'string',
                        'description': 'Content to append',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': ['path', 'content'],
            },
        },
    },
]

# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

_FILE_MAX_READ = 100 * 1024


def execute(tool_name: str, arguments: dict, **kwargs) -> str:
    """Execute a file I/O tool call and return the result string."""
    path = arguments.get('path', '')
    if not path:
        return 'Error: path is required'

    if tool_name == 'file_read':
        try:
            size = os.path.getsize(path)
            if size > _FILE_MAX_READ:
                return (f'Error: file is {size:,} bytes, '
                        f'exceeds {_FILE_MAX_READ:,} byte limit')
            with open(path, 'r', encoding='utf-8') as f:
                return f.read()
        except FileNotFoundError:
            return f'Error: file not found: {path}'
        except IsADirectoryError:
            return f'Error: path is a directory: {path}'
        except UnicodeDecodeError:
            return f'Error: file is not valid UTF-8 text: {path}'
        except OSError as e:
            return f'Error reading file: {e}'

    elif tool_name == 'file_write':
        confirmed = arguments.pop('confirmed', False)
        content = arguments.get('content', '')
        if not confirmed:
            preview = content[:500]
            suffix = '...' if len(content) > 500 else ''
            return (f'PREVIEW: Would write {len(content)} bytes '
                    f'to {path}\n\n{preview}{suffix}\n\n'
                    f'Pass confirmed=true to execute.')
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(content)
            return f'Written {len(content)} bytes to {path}'
        except OSError as e:
            return f'Error writing file: {e}'

    elif tool_name == 'file_append':
        confirmed = arguments.pop('confirmed', False)
        content = arguments.get('content', '')
        if not confirmed:
            preview = content[:500]
            suffix = '...' if len(content) > 500 else ''
            return (f'PREVIEW: Would append {len(content)} bytes '
                    f'to {path}\n\n{preview}{suffix}\n\n'
                    f'Pass confirmed=true to execute.')
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, 'a', encoding='utf-8') as f:
                f.write(content)
            return f'Appended {len(content)} bytes to {path}'
        except OSError as e:
            return f'Error appending to file: {e}'

    return f'Unknown file tool: {tool_name}'


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl mcp-file',
        description='File I/O MCP server: read, write, and append files.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s --list-tools
              %(prog)s --execute file_read --args '{"path":"main.journal"}'
              %(prog)s --execute file_write --args '{"path":"out.txt","content":"hello"}'
        """),
    )
    parser.add_argument('--list-tools', action='store_true',
                        help='list available tool schemas as JSON')
    parser.add_argument('--execute', metavar='TOOL',
                        help='execute a tool by name')
    parser.add_argument('--args', default='{}',
                        help='JSON arguments for the tool (default: {})')
    parser.add_argument('--verbose', '-v', action='store_true',
                        help='enable debug logging')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG)

    if args.list_tools:
        print(json.dumps(TOOLS, indent=2))
        return 0

    if args.execute:
        try:
            arguments = json.loads(args.args)
        except json.JSONDecodeError as e:
            print(f'Error: invalid JSON args: {e}', file=sys.stderr)
            return 1
        result = execute(args.execute, arguments)
        print(result)
        return 0

    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
