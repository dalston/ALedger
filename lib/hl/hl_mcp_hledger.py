"""hl_mcp_hledger -- hledger MCP server: tool definitions + execution.

Exposes hledger CLI commands as OpenAI function-calling tool schemas.
Works both as a standalone CLI and as a library for the AI module.

    hl mcp-hledger --list-tools            # list available tool schemas
    hl mcp-hledger --execute accounts      # run a tool by name
    hl mcp-hledger --execute balance --args '{"monthly": true}'
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shlex
import subprocess
import sys
import textwrap

__all__ = [
    "TOOLS",
    "build_hledger_cmd",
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
            'name': 'hledger_accounts',
            'description': 'List account names from the journal. Returns one account per line.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {
                        'type': 'string',
                        'description': 'Optional account name pattern to filter (e.g. "expenses:food")',
                    },
                    'depth': {
                        'type': 'integer',
                        'description': 'Limit account depth (e.g. 2 shows only top two levels)',
                    },
                    'tree': {
                        'type': 'boolean',
                        'description': 'Show accounts as indented tree (default: flat list)',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_balance',
            'description': (
                'Show account balances or balance changes. Use for checking totals, '
                'comparing budgets, and getting financial summaries.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {
                        'type': 'string',
                        'description': 'Account pattern or query (e.g. "expenses:food", "income")',
                    },
                    'period': {
                        'type': 'string',
                        'description': 'Time period (e.g. "monthly", "this month", "2026-01 to 2026-03")',
                    },
                    'monthly': {
                        'type': 'boolean',
                        'description': 'Show monthly columns',
                    },
                    'weekly': {
                        'type': 'boolean',
                        'description': 'Show weekly columns',
                    },
                    'yearly': {
                        'type': 'boolean',
                        'description': 'Show yearly columns',
                    },
                    'tree': {
                        'type': 'boolean',
                        'description': 'Show as account tree (default: flat)',
                    },
                    'flat': {
                        'type': 'boolean',
                        'description': 'Show as flat list',
                    },
                    'depth': {
                        'type': 'integer',
                        'description': 'Limit account depth',
                    },
                    'budget': {
                        'type': 'boolean',
                        'description': 'Show budget goals and actual vs budget comparison',
                    },
                    'sort_amount': {
                        'type': 'boolean',
                        'description': 'Sort by amount instead of account name',
                    },
                    'invert': {
                        'type': 'boolean',
                        'description': 'Flip the sign of amounts (useful for income/expense reports)',
                    },
                    'begin': {
                        'type': 'string',
                        'description': 'Start date (YYYY-MM-DD)',
                    },
                    'end': {
                        'type': 'string',
                        'description': 'End date (YYYY-MM-DD)',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_register',
            'description': (
                'Show postings with running totals. Best for seeing individual '
                'transactions in an account over time.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {
                        'type': 'string',
                        'description': 'Account pattern or query (e.g. "expenses:food:grocery")',
                    },
                    'period': {
                        'type': 'string',
                        'description': 'Time period (e.g. "monthly", "this month")',
                    },
                    'monthly': {
                        'type': 'boolean',
                        'description': 'Summarize by month',
                    },
                    'weekly': {
                        'type': 'boolean',
                        'description': 'Summarize by week',
                    },
                    'begin': {
                        'type': 'string',
                        'description': 'Start date (YYYY-MM-DD)',
                    },
                    'end': {
                        'type': 'string',
                        'description': 'End date (YYYY-MM-DD)',
                    },
                    'depth': {
                        'type': 'integer',
                        'description': 'Limit account depth',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_incomestatement',
            'description': (
                'Show an income statement (revenues and expenses). '
                'Summarizes income minus expenses for the period.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'period': {
                        'type': 'string',
                        'description': 'Time period (e.g. "monthly", "this month", "this quarter")',
                    },
                    'monthly': {
                        'type': 'boolean',
                        'description': 'Show monthly columns',
                    },
                    'depth': {
                        'type': 'integer',
                        'description': 'Limit account depth',
                    },
                    'tree': {
                        'type': 'boolean',
                        'description': 'Show as tree',
                    },
                    'flat': {
                        'type': 'boolean',
                        'description': 'Show as flat list',
                    },
                    'begin': {
                        'type': 'string',
                        'description': 'Start date',
                    },
                    'end': {
                        'type': 'string',
                        'description': 'End date',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_balancesheet',
            'description': 'Show a balance sheet (assets and liabilities).',
            'parameters': {
                'type': 'object',
                'properties': {
                    'period': {
                        'type': 'string',
                        'description': 'Time period',
                    },
                    'monthly': {
                        'type': 'boolean',
                        'description': 'Show monthly columns',
                    },
                    'depth': {
                        'type': 'integer',
                        'description': 'Limit account depth',
                    },
                    'tree': {
                        'type': 'boolean',
                        'description': 'Show as tree',
                    },
                    'flat': {
                        'type': 'boolean',
                        'description': 'Show as flat list',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_cashflow',
            'description': 'Show a cash flow statement (changes in liquid assets).',
            'parameters': {
                'type': 'object',
                'properties': {
                    'period': {
                        'type': 'string',
                        'description': 'Time period',
                    },
                    'monthly': {
                        'type': 'boolean',
                        'description': 'Show monthly columns',
                    },
                    'depth': {
                        'type': 'integer',
                        'description': 'Limit account depth',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_print',
            'description': (
                'Print full journal entries matching a query. '
                'Use to see raw transaction details including all postings.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {
                        'type': 'string',
                        'description': 'Filter query (e.g. "desc:walmart", "date:2026-01")',
                    },
                    'begin': {
                        'type': 'string',
                        'description': 'Start date',
                    },
                    'end': {
                        'type': 'string',
                        'description': 'End date',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_stats',
            'description': 'Show journal statistics (date range, transaction count, accounts, etc.).',
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_tags',
            'description': 'List tag names used in the journal.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {
                        'type': 'string',
                        'description': 'Optional filter query',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hledger_prices',
            'description': 'Show market prices from the journal.',
            'parameters': {
                'type': 'object',
                'properties': {},
                'required': [],
            },
        },
    },
]

# ---------------------------------------------------------------------------
# Command building
# ---------------------------------------------------------------------------

_CMD_MAP = {
    'hledger_accounts': 'accounts',
    'hledger_balance': 'balance',
    'hledger_register': 'register',
    'hledger_incomestatement': 'incomestatement',
    'hledger_balancesheet': 'balancesheet',
    'hledger_cashflow': 'cashflow',
    'hledger_print': 'print',
    'hledger_stats': 'stats',
    'hledger_tags': 'tags',
    'hledger_prices': 'prices',
}

_FLAG_MAP = {
    'monthly': '--monthly',
    'weekly': '--weekly',
    'yearly': '--yearly',
    'tree': '--tree',
    'flat': '--flat',
    'budget': '--budget',
    'sort_amount': '--sort-amount',
    'invert': '--invert',
}


def build_hledger_cmd(tool_name: str, arguments: dict,
                      journal_file: str) -> list:
    """Build an hledger CLI command list from a tool call."""
    subcmd = _CMD_MAP.get(tool_name)
    if not subcmd:
        return []

    cmd = ['hledger', '-f', journal_file, subcmd]

    for key, flag in _FLAG_MAP.items():
        if arguments.get(key):
            cmd.append(flag)

    if 'depth' in arguments:
        cmd.extend(['--depth', str(arguments['depth'])])
    if 'begin' in arguments:
        cmd.extend(['-b', arguments['begin']])
    if 'end' in arguments:
        cmd.extend(['-e', arguments['end']])
    if 'period' in arguments:
        cmd.extend(['-p', arguments['period']])
    if 'query' in arguments and arguments['query']:
        cmd.extend(shlex.split(arguments['query']))

    return cmd


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

_MAX_OUTPUT = 8000


def execute(tool_name: str, arguments: dict, *,
            journal_file: str = '') -> str:
    """Execute an hledger tool call and return the text output."""
    cmd = build_hledger_cmd(tool_name, arguments, journal_file)
    if not cmd:
        return f'Unknown tool: {tool_name}'

    logger.info('Executing: %s', ' '.join(cmd))
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300)
        output = result.stdout
        if result.returncode != 0 and result.stderr:
            output += '\n' + result.stderr
        if not output.strip():
            output = '(no output)'
        if len(output) > _MAX_OUTPUT:
            output = output[:_MAX_OUTPUT] + '\n... (truncated)'
        return output.strip()
    except subprocess.TimeoutExpired:
        return 'Error: command timed out after 300 seconds'
    except FileNotFoundError:
        return 'Error: hledger not found. Is it installed and on PATH?'
    except OSError as e:
        return f'Error running hledger: {e}'


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl mcp-hledger',
        description='Hledger MCP server: tool definitions and execution.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s --list-tools                               # list tool schemas
              %(prog)s --execute balance --args '{"monthly":true}' -f main.journal
              %(prog)s --execute accounts -f main.journal
        """),
    )
    parser.add_argument('--list-tools', action='store_true',
                        help='list available tool schemas as JSON')
    parser.add_argument('--execute', metavar='TOOL',
                        help='execute a tool by name')
    parser.add_argument('--args', default='{}',
                        help='JSON arguments for the tool (default: {})')
    parser.add_argument('-f', '--file', default='',
                        help='journal file path')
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
        journal = args.file
        if not journal:
            journal = os.environ.get('LEDGER_FILE', '')
        if not journal:
            print('Error: no journal file specified (-f or LEDGER_FILE)',
                  file=sys.stderr)
            return 1
        result = execute(args.execute, arguments, journal_file=journal)
        print(result)
        return 0

    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
