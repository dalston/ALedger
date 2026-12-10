"""hl_mcp_docs -- Documentation MCP server: search, list, and read project docs.

Exposes project documentation as OpenAI function-calling tool schemas,
allowing the AI assistant to search and read documentation on demand.

    hl mcp-docs --list-tools            # list available tool schemas
    hl mcp-docs --execute list_docs     # list all documentation files
    hl mcp-docs --execute read_doc --args '{"path": "getting-started.md"}'
    hl mcp-docs --execute search_docs --args '{"query": "budget"}'
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import textwrap

__all__ = [
    "TOOLS",
    "execute",
    "list_docs",
    "read_doc",
    "search_docs",
    "main",
]

logger = logging.getLogger(__name__)

_DEFAULT_DOCS_DIRS = [
    'docs/budget-system',
    'docs/buildme',
    'docs',
]

_MAX_OUTPUT = 50_000


# ── Tool schemas (OpenAI function-calling format) ─────────────────────

TOOLS: list[dict] = [
    {
        'type': 'function',
        'function': {
            'name': 'list_docs',
            'description': (
                'List all available documentation files. Returns paths '
                'relative to the project root, grouped by directory.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'directory': {
                        'type': 'string',
                        'description': (
                            'Limit listing to a specific directory '
                            '(e.g. "budget-system", "buildme", "reference"). '
                            'Omit to list all docs.'
                        ),
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'read_doc',
            'description': (
                'Read the full content of a documentation file. '
                'Provide a path relative to the docs directory or project root.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {
                        'type': 'string',
                        'description': (
                            'Path to the doc file, e.g. "getting-started.md" '
                            'or "budget-system/concepts.md" or '
                            '"reference/hl-import.md".'
                        ),
                    },
                },
                'required': ['path'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'search_docs',
            'description': (
                'Search documentation files for a text pattern. Returns '
                'matching filenames with line numbers and context.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {
                        'type': 'string',
                        'description': 'Text or regex pattern to search for.',
                    },
                    'case_sensitive': {
                        'type': 'boolean',
                        'description': 'Whether search is case-sensitive (default: false).',
                    },
                    'max_results': {
                        'type': 'integer',
                        'description': 'Maximum number of matching lines to return (default: 30).',
                    },
                },
                'required': ['query'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'doc_outline',
            'description': (
                'Show the heading structure (outline) of a documentation '
                'file. Returns Markdown headings with line numbers.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {
                        'type': 'string',
                        'description': 'Path to the doc file.',
                    },
                },
                'required': ['path'],
            },
        },
    },
]


# ── Core functions ────────────────────────────────────────────────────

def _resolve_project_root(project_root: str = '') -> str:
    """Resolve project root from explicit path, env, or cwd."""
    if project_root and os.path.isdir(project_root):
        return project_root
    env = os.environ.get('HL_PROJECT_ROOT', '')
    if env and os.path.isdir(env):
        return env
    return os.getcwd()


def _find_doc_files(project_root: str, directory: str = '') -> list[str]:
    """Find all .md files under the docs directories.

    Returns paths relative to project_root, sorted alphabetically.
    """
    results: list[str] = []
    if directory:
        search_dirs = []
        for base in _DEFAULT_DOCS_DIRS:
            candidate = os.path.join(project_root, base, directory)
            if os.path.isdir(candidate):
                search_dirs.append(candidate)
        direct = os.path.join(project_root, 'docs', directory)
        if os.path.isdir(direct) and direct not in search_dirs:
            search_dirs.append(direct)
        if not search_dirs:
            full = os.path.join(project_root, directory)
            if os.path.isdir(full):
                search_dirs.append(full)
    else:
        search_dirs = [
            os.path.join(project_root, d) for d in _DEFAULT_DOCS_DIRS
            if os.path.isdir(os.path.join(project_root, d))
        ]

    seen: set[str] = set()
    for search_dir in search_dirs:
        for root, _dirs, files in os.walk(search_dir):
            for f in sorted(files):
                if not f.endswith('.md'):
                    continue
                full_path = os.path.join(root, f)
                rel_path = os.path.relpath(full_path, project_root)
                if rel_path not in seen:
                    seen.add(rel_path)
                    results.append(rel_path)
    return sorted(results)


def _resolve_doc_path(project_root: str, path: str) -> str | None:
    """Resolve a doc path to an absolute file path.

    Tries: exact relative to root, under docs/budget-system/,
    under docs/, under docs/budget-system/reference/.
    """
    candidates = [
        os.path.join(project_root, path),
        os.path.join(project_root, 'docs', 'budget-system', path),
        os.path.join(project_root, 'docs', path),
        os.path.join(project_root, 'docs', 'budget-system', 'reference', path),
        os.path.join(project_root, 'docs', 'buildme', path),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def list_docs(project_root: str = '', directory: str = '') -> str:
    """List documentation files grouped by directory."""
    root = _resolve_project_root(project_root)
    files = _find_doc_files(root, directory)
    if not files:
        return 'No documentation files found.'
    groups: dict[str, list[str]] = {}
    for f in files:
        dirname = os.path.dirname(f) or '.'
        groups.setdefault(dirname, []).append(os.path.basename(f))
    lines: list[str] = []
    for dirname in sorted(groups.keys()):
        lines.append(f'{dirname}/')
        for fname in sorted(groups[dirname]):
            lines.append(f'  {fname}')
        lines.append('')
    return '\n'.join(lines).strip()


def read_doc(path: str, project_root: str = '') -> str:
    """Read the full content of a documentation file."""
    root = _resolve_project_root(project_root)
    resolved = _resolve_doc_path(root, path)
    if not resolved:
        available = _find_doc_files(root)
        suggestions = [f for f in available if os.path.basename(path) in f]
        msg = f'File not found: {path}'
        if suggestions:
            msg += '\n\nDid you mean:\n' + '\n'.join(f'  {s}' for s in suggestions[:5])
        return msg
    try:
        with open(resolved, 'r', encoding='utf-8') as f:
            content = f.read()
        if len(content) > _MAX_OUTPUT:
            content = content[:_MAX_OUTPUT] + '\n\n... (truncated)'
        return content
    except OSError as e:
        return f'Error reading {path}: {e}'


def search_docs(
    query: str,
    project_root: str = '',
    case_sensitive: bool = False,
    max_results: int = 30,
) -> str:
    """Search documentation files for a pattern."""
    root = _resolve_project_root(project_root)
    files = _find_doc_files(root)
    if not files:
        return 'No documentation files found.'

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(query, flags)
    except re.error as e:
        try:
            pattern = re.compile(re.escape(query), flags)
        except re.error:
            return f'Invalid search pattern: {e}'

    results: list[str] = []
    for rel_path in files:
        full_path = os.path.join(root, rel_path)
        try:
            with open(full_path, 'r', encoding='utf-8') as f:
                for lineno, line in enumerate(f, 1):
                    if pattern.search(line):
                        results.append(f'{rel_path}:{lineno}: {line.rstrip()}')
                        if len(results) >= max_results:
                            break
        except OSError:
            continue
        if len(results) >= max_results:
            break

    if not results:
        return f'No matches found for: {query}'
    output = '\n'.join(results)
    if len(results) >= max_results:
        output += f'\n\n({max_results} results shown, search may have more matches)'
    return output


def doc_outline(path: str, project_root: str = '') -> str:
    """Extract heading structure from a Markdown documentation file."""
    root = _resolve_project_root(project_root)
    resolved = _resolve_doc_path(root, path)
    if not resolved:
        return f'File not found: {path}'
    try:
        with open(resolved, 'r', encoding='utf-8') as f:
            lines = f.readlines()
    except OSError as e:
        return f'Error reading {path}: {e}'

    headings: list[str] = []
    in_code_block = False
    for lineno, line in enumerate(lines, 1):
        stripped = line.rstrip()
        if stripped.startswith('```'):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        if stripped.startswith('#'):
            level = len(stripped) - len(stripped.lstrip('#'))
            title = stripped.lstrip('#').strip()
            indent = '  ' * (level - 1)
            headings.append(f'{lineno:4d}: {indent}{title}')

    if not headings:
        return f'No headings found in {path}'
    return '\n'.join(headings)


# ── MCP execute dispatcher ───────────────────────────────────────────

def execute(tool_name: str, arguments: dict, *,
            project_root: str = '') -> str:
    """Execute a docs tool call and return the text output."""
    root = _resolve_project_root(project_root)

    if tool_name == 'list_docs':
        return list_docs(root, arguments.get('directory', ''))
    elif tool_name == 'read_doc':
        path = arguments.get('path', '')
        if not path:
            return 'Error: path is required'
        return read_doc(path, root)
    elif tool_name == 'search_docs':
        query = arguments.get('query', '')
        if not query:
            return 'Error: query is required'
        return search_docs(
            query, root,
            case_sensitive=arguments.get('case_sensitive', False),
            max_results=arguments.get('max_results', 30),
        )
    elif tool_name == 'doc_outline':
        path = arguments.get('path', '')
        if not path:
            return 'Error: path is required'
        return doc_outline(path, root)
    else:
        return f'Unknown tool: {tool_name}'


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl mcp-docs',
        description='Documentation MCP server: search, list, and read project docs.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s --list-tools
              %(prog)s --execute list_docs
              %(prog)s --execute read_doc --args '{"path": "getting-started.md"}'
              %(prog)s --execute search_docs --args '{"query": "budget"}'
              %(prog)s --execute doc_outline --args '{"path": "concepts.md"}'
        """),
    )
    parser.add_argument('--list-tools', action='store_true',
                        help='list available tool schemas as JSON')
    parser.add_argument('--execute', metavar='TOOL',
                        help='execute a tool by name')
    parser.add_argument('--args', default='{}',
                        help='JSON arguments for the tool (default: {})')
    parser.add_argument('--project-root', default='',
                        help='project root directory')
    parser.add_argument('-v', '--verbose', action='store_true',
                        help='enable debug logging')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, stream=sys.stderr)

    if args.list_tools:
        print(json.dumps(TOOLS, indent=2))
        return 0

    if args.execute:
        try:
            tool_args = json.loads(args.args)
        except json.JSONDecodeError as e:
            print(f'Error: invalid JSON in --args: {e}', file=sys.stderr)
            return 1
        output = execute(args.execute, tool_args,
                         project_root=args.project_root)
        print(output)
        return 0

    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
