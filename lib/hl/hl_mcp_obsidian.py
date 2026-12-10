"""hl_mcp_obsidian -- Obsidian markdown writer MCP server.

Writes Obsidian-compatible notes and financial reports with YAML frontmatter.
Works both as a standalone CLI and as a library for the AI module.

    hl mcp-obsidian --list-tools
    hl mcp-obsidian --execute obsidian_write_note --args '{"path":"note.md","title":"Test","content":"Hello"}'
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import textwrap
import time

__all__ = [
    "TOOLS",
    "build_frontmatter",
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
            'name': 'obsidian_write_note',
            'description': (
                'Write an Obsidian-compatible markdown note to a file. '
                'Supports YAML frontmatter, wiki-links, tags, and callouts.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {
                        'type': 'string',
                        'description': 'File path to write the note to',
                    },
                    'title': {
                        'type': 'string',
                        'description': 'Note title (used in frontmatter and as H1)',
                    },
                    'content': {
                        'type': 'string',
                        'description': 'Markdown body content of the note',
                    },
                    'tags': {
                        'type': 'string',
                        'description': 'Comma-separated tags (e.g. "finance,budget,monthly")',
                    },
                    'frontmatter': {
                        'type': 'string',
                        'description': 'Additional YAML frontmatter fields as key: value lines',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': ['path', 'title', 'content'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'obsidian_create_report',
            'description': (
                'Create a structured financial report as an Obsidian-compatible '
                'markdown file with date, summary, and detailed sections.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {
                        'type': 'string',
                        'description': 'File path for the report',
                    },
                    'title': {
                        'type': 'string',
                        'description': 'Report title',
                    },
                    'date': {
                        'type': 'string',
                        'description': 'Report date (YYYY-MM-DD)',
                    },
                    'content': {
                        'type': 'string',
                        'description': 'Full markdown content of the report',
                    },
                    'tags': {
                        'type': 'string',
                        'description': 'Comma-separated tags',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': ['path', 'title', 'content'],
            },
        },
    },
]

# ---------------------------------------------------------------------------
# Frontmatter builder
# ---------------------------------------------------------------------------


def build_frontmatter(title: str, tags: str = '',
                      extra: str = '', date: str = '') -> str:
    """Build YAML frontmatter block for an Obsidian note."""
    lines = ['---']
    lines.append(f'title: "{title}"')
    if date:
        lines.append(f'date: {date}')
    else:
        lines.append(f'date: {time.strftime("%Y-%m-%d")}')
    if tags:
        tag_list = [t.strip().lstrip('#') for t in tags.split(',') if t.strip()]
        lines.append('tags:')
        for t in tag_list:
            lines.append(f'  - {t}')
    if extra:
        for line in extra.strip().split('\n'):
            lines.append(line)
    lines.append('---')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def execute(tool_name: str, arguments: dict, **kwargs) -> str:
    """Execute an Obsidian tool call and return the result string."""
    if tool_name == 'obsidian_write_note':
        confirmed = arguments.pop('confirmed', False)
        path = arguments.get('path', '')
        title = arguments.get('title', 'Untitled')
        content = arguments.get('content', '')
        tags = arguments.get('tags', '')
        extra_fm = arguments.get('frontmatter', '')

        if not path:
            return 'Error: path is required'

        fm = build_frontmatter(title, tags, extra_fm)
        full = f'{fm}\n\n# {title}\n\n{content}\n'

        if not confirmed:
            preview = full[:500]
            suffix = '...' if len(full) > 500 else ''
            return (f'PREVIEW: Would write note to {path} '
                    f'({len(full)} bytes)\n\n{preview}{suffix}\n\n'
                    f'Pass confirmed=true to execute.')

        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(full)
            return f'Note written to {path} ({len(full)} bytes)'
        except OSError as e:
            return f'Error writing note: {e}'

    elif tool_name == 'obsidian_create_report':
        confirmed = arguments.pop('confirmed', False)
        path = arguments.get('path', '')
        title = arguments.get('title', 'Financial Report')
        date = arguments.get('date', time.strftime('%Y-%m-%d'))
        content = arguments.get('content', '')
        tags = arguments.get('tags', 'finance,report')

        if not path:
            return 'Error: path is required'

        fm = build_frontmatter(title, tags, date=date)
        full = f'{fm}\n\n# {title}\n\n> [!info] Report Date\n> {date}\n\n{content}\n'

        if not confirmed:
            preview = full[:500]
            suffix = '...' if len(full) > 500 else ''
            return (f'PREVIEW: Would write report to {path} '
                    f'({len(full)} bytes)\n\n{preview}{suffix}\n\n'
                    f'Pass confirmed=true to execute.')

        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(full)
            return f'Report written to {path} ({len(full)} bytes)'
        except OSError as e:
            return f'Error writing report: {e}'

    return f'Unknown obsidian tool: {tool_name}'


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl mcp-obsidian',
        description='Obsidian markdown writer MCP server.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s --list-tools
              %(prog)s --execute obsidian_write_note \\
                --args '{"path":"notes/test.md","title":"Test","content":"Hello world"}'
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
