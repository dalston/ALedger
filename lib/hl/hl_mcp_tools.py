"""hl_mcp_tools -- hl-tools MCP server: project tool definitions + execution.

Wraps the hl library modules (import, recategorize, rules-diff,
rules-gen, dedupe, overlap, reconcile, forecast, journal-diff) as
OpenAI function-calling tool schemas for the AI chat TUI.

Tools are split into read-only (immediate execution) and read/write
(require user approval).  Read/write tools accept a ``dry_run``
parameter that defaults to True; when False, the execution layer
expects an ``approval_callback`` to gate the destructive action.

    hl mcp-tools --list-tools
    hl mcp-tools --execute hl_list_banks
    hl mcp-tools --execute hl_rules_diff --args '{"file_a":"a.rules","file_b":"b.rules"}'
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import sys
import textwrap

__all__ = [
    "TOOLS",
    "WRITE_TOOLS",
    "execute",
    "main",
]

logger = logging.getLogger(__name__)

_MAX_OUTPUT = 120_000


# ---------------------------------------------------------------------------
# Project root resolution (same logic as hl_import)
# ---------------------------------------------------------------------------

def _find_project_root() -> str:
    d = os.path.dirname(os.path.abspath(__file__))
    while d != os.path.dirname(d):
        if os.path.isfile(os.path.join(d, "main.journal")):
            return d
        d = os.path.dirname(d)
    return os.getcwd()


# ---------------------------------------------------------------------------
# Tool schemas (OpenAI function-calling format)
# ---------------------------------------------------------------------------

TOOLS: list[dict] = [
    # ── Read-only tools ───────────────────────────────────────────────
    {
        'type': 'function',
        'function': {
            'name': 'hl_list_banks',
            'description': (
                'List available bank names that have CSV import rules files. '
                'Returns one bank name per line.'
            ),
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
            'name': 'hl_find_csv',
            'description': (
                'Find the most recent CSV file in the downloads directory '
                'matching the configured patterns for a bank. Returns the '
                'full path or a message if none found.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'bank': {
                        'type': 'string',
                        'description': 'Bank name (e.g. "prosperity"). If omitted, uses default patterns.',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_rules_diff',
            'description': (
                'Compare two CSV import rules files and show differences '
                'in settings and categorization rules. Useful for reviewing '
                'what changed between rule versions.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'file_a': {
                        'type': 'string',
                        'description': 'Path to the first rules file',
                    },
                    'file_b': {
                        'type': 'string',
                        'description': 'Path to the second rules file',
                    },
                },
                'required': ['file_a', 'file_b'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_rules_show',
            'description': (
                'Parse a CSV import rules file and show its settings and '
                'categorization rules in a readable summary. Shows rule count, '
                'accounts referenced, and rule patterns.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'file': {
                        'type': 'string',
                        'description': 'Path to the rules file. Defaults to the main rules file.',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_journal_diff',
            'description': (
                'Compare two journal files and show differences: added/removed '
                'transactions, modified amounts, and account balance changes.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'file_a': {
                        'type': 'string',
                        'description': 'Path to the first journal file',
                    },
                    'file_b': {
                        'type': 'string',
                        'description': 'Path to the second journal file',
                    },
                },
                'required': ['file_a', 'file_b'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_find_duplicates',
            'description': (
                'Find duplicate transactions in the journal. Returns exact '
                'and fuzzy matches with similarity scores.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'threshold': {
                        'type': 'number',
                        'description': 'Similarity threshold for fuzzy matching (0.0-1.0, default 0.85)',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_find_overlaps',
            'description': (
                'Find CSV records that already exist in the journal (overlap '
                'detection). Useful before importing to avoid duplicates.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'csv_file': {
                        'type': 'string',
                        'description': 'Path to the CSV file to check for overlaps',
                    },
                    'threshold': {
                        'type': 'number',
                        'description': 'Match confidence threshold (0.0-1.0, default 0.80)',
                    },
                },
                'required': ['csv_file'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_reconcile',
            'description': (
                'Compare a bank CSV statement against the journal to find '
                'balance discrepancies by date.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'csv_file': {
                        'type': 'string',
                        'description': 'Path to the bank CSV statement file',
                    },
                    'account': {
                        'type': 'string',
                        'description': 'Journal account to reconcile against (default: main bank account)',
                    },
                },
                'required': ['csv_file'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_forecast_analyze',
            'description': (
                'Analyze the journal for recurring monthly expenses and income. '
                'Returns a summary of accounts with regular activity, their '
                'monthly averages, and regularity scores.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'min_months': {
                        'type': 'integer',
                        'description': 'Minimum months of activity to qualify (default: 3)',
                    },
                    'min_regularity': {
                        'type': 'number',
                        'description': 'Minimum regularity ratio 0.0-1.0 (default: 0.4)',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_recategorize_preview',
            'description': (
                'Preview what recategorization would change if the current '
                'rules were re-applied to the journal. Shows transactions '
                'that would move to a different category.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'rules_file': {
                        'type': 'string',
                        'description': 'Path to rules file. Defaults to main rules file.',
                    },
                    'account_filter': {
                        'type': 'string',
                        'description': 'Only show changes for accounts starting with this prefix',
                    },
                    'date_begin': {
                        'type': 'string',
                        'description': 'Start date filter (YYYY-MM-DD)',
                    },
                    'date_end': {
                        'type': 'string',
                        'description': 'End date filter (YYYY-MM-DD)',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_rules_gen_preview',
            'description': (
                'Preview auto-generated categorization rules from journal '
                'history. Shows what if/account2 rules would be created '
                'based on existing transaction patterns.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'template': {
                        'type': 'string',
                        'description': 'Path to rules template file. Defaults to prosperity-checking-x0697.rules.template.',
                    },
                    'min_count': {
                        'type': 'integer',
                        'description': 'Minimum transaction count for a pattern to become a rule (default: 1)',
                    },
                },
                'required': [],
            },
        },
    },

    # ── Read/write tools ──────────────────────────────────────────────
    {
        'type': 'function',
        'function': {
            'name': 'hl_import_csv',
            'description': (
                'Import a bank CSV file into the journal using the configured '
                'rules. When dry_run is true (default), shows what would be '
                'imported without modifying any files.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'csv_file': {
                        'type': 'string',
                        'description': 'Path to the CSV file to import. If omitted, finds the most recent.',
                    },
                    'bank': {
                        'type': 'string',
                        'description': 'Bank name for rules selection (e.g. "prosperity")',
                    },
                    'dry_run': {
                        'type': 'boolean',
                        'description': 'Preview only, do not modify files (default: true)',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_recategorize_apply',
            'description': (
                'Re-apply categorization rules to the journal, changing '
                'transaction categories to match current rules. When dry_run '
                'is true (default), shows what would change.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'rules_file': {
                        'type': 'string',
                        'description': 'Path to rules file. Defaults to main rules file.',
                    },
                    'account_filter': {
                        'type': 'string',
                        'description': 'Only change accounts starting with this prefix',
                    },
                    'date_begin': {
                        'type': 'string',
                        'description': 'Start date filter (YYYY-MM-DD)',
                    },
                    'date_end': {
                        'type': 'string',
                        'description': 'End date filter (YYYY-MM-DD)',
                    },
                    'dry_run': {
                        'type': 'boolean',
                        'description': 'Preview only, do not modify files (default: true)',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': [],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_rules_gen_write',
            'description': (
                'Generate categorization rules from journal history and write '
                'them to a rules file. When dry_run is true (default), shows '
                'the generated rules without writing.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'output': {
                        'type': 'string',
                        'description': 'Output file path for generated rules',
                    },
                    'template': {
                        'type': 'string',
                        'description': 'Path to rules template file. Defaults to prosperity-checking-x0697.rules.template.',
                    },
                    'min_count': {
                        'type': 'integer',
                        'description': 'Minimum transaction count for a pattern to become a rule (default: 1)',
                    },
                    'dry_run': {
                        'type': 'boolean',
                        'description': 'Preview only, do not write file (default: true)',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': ['output'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_forecast_write',
            'description': (
                'Generate a forecast journal file from recurring expense '
                'patterns. When dry_run is true (default), shows the forecast '
                'content without writing.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'output': {
                        'type': 'string',
                        'description': 'Output file path for forecast journal',
                    },
                    'bank_account': {
                        'type': 'string',
                        'description': 'Bank account for balancing entries (default: assets:bank:checking)',
                    },
                    'min_months': {
                        'type': 'integer',
                        'description': 'Minimum months of activity to qualify (default: 3)',
                    },
                    'dry_run': {
                        'type': 'boolean',
                        'description': 'Preview only, do not write file (default: true)',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': ['output'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'hl_dedupe_remove',
            'description': (
                'Remove duplicate transactions from the journal. When dry_run '
                'is true (default), shows which transactions would be removed.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'line_numbers': {
                        'type': 'array',
                        'items': {'type': 'integer'},
                        'description': 'Line numbers of transactions to remove',
                    },
                    'dry_run': {
                        'type': 'boolean',
                        'description': 'Preview only, do not modify files (default: true)',
                    },
                    'confirmed': {
                        'type': 'boolean',
                        'description': 'Set to true to execute (requires prior dry-run review)',
                    },
                },
                'required': ['line_numbers'],
            },
        },
    },
]

WRITE_TOOLS: set[str] = {
    'hl_import_csv',
    'hl_recategorize_apply',
    'hl_rules_gen_write',
    'hl_forecast_write',
    'hl_dedupe_remove',
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resolve_journal(journal_file: str) -> str:
    if journal_file:
        return journal_file
    env = os.environ.get('LEDGER_FILE', '')
    if env:
        return env
    candidate = os.path.join(_find_project_root(), 'main.journal')
    if os.path.isfile(candidate):
        return candidate
    return ''


def _resolve_rules_file(path: str | None) -> str:
    if path:
        return path
    root = _find_project_root()
    default = os.path.join(root, 'rules', 'prosperity-checking-x0697.rules')
    if os.path.isfile(default):
        return default
    return ''


def _truncate(text: str) -> str:
    if len(text) > _MAX_OUTPUT:
        return text[:_MAX_OUTPUT] + '\n... (truncated)'
    return text


def _capture_stdout(func, *args, **kwargs):
    """Call *func* while capturing stdout; return (result, captured_text)."""
    buf = io.StringIO()
    old = sys.stdout
    try:
        sys.stdout = buf
        result = func(*args, **kwargs)
    finally:
        sys.stdout = old
    return result, buf.getvalue()


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _exec_list_banks(args: dict, **kw) -> str:
    from hl.hl_import import list_banks
    root = _find_project_root()
    banks = list_banks(root)
    if not banks:
        return 'No bank rules files found in rules/ directory.'
    return '\n'.join(banks)


def _exec_find_csv(args: dict, **kw) -> str:
    from hl.hl_import import load_config, find_csv
    try:
        cfg = load_config()
    except SystemExit:
        return 'Error: Cannot load config from etc/import.yaml'

    downloads_dir = cfg.get('DOWNLOADS_DIR', '')
    if not downloads_dir or not os.path.isdir(downloads_dir):
        return f'Error: DOWNLOADS_DIR not found or not configured: {downloads_dir}'

    patterns = cfg.get('CSV_PATTERNS', 'accountactivity*.csv')
    result = find_csv(downloads_dir, patterns)
    if result:
        return result
    return 'No matching CSV files found in downloads directory.'


def _exec_rules_diff(args: dict, **kw) -> str:
    from hl.hl_rules_diff import parse_rules_file, diff_settings, diff_rules, format_report

    file_a = args.get('file_a', '')
    file_b = args.get('file_b', '')
    if not file_a or not file_b:
        return 'Error: Both file_a and file_b are required.'
    if not os.path.isfile(file_a):
        return f'Error: File not found: {file_a}'
    if not os.path.isfile(file_b):
        return f'Error: File not found: {file_b}'

    parsed_a = parse_rules_file(file_a)
    parsed_b = parse_rules_file(file_b)
    setting_diffs = diff_settings(parsed_a, parsed_b)
    added, removed, modified = diff_rules(parsed_a, parsed_b)
    report = format_report(parsed_a, parsed_b, setting_diffs,
                           added, removed, modified, use_color=False)
    return _truncate(report)


def _exec_rules_show(args: dict, **kw) -> str:
    from hl.hl_rules_diff import parse_rules_file

    path = _resolve_rules_file(args.get('file'))
    if not path:
        return 'Error: No rules file found. Specify one with the "file" parameter.'
    if not os.path.isfile(path):
        return f'Error: File not found: {path}'

    parsed = parse_rules_file(path)
    lines = [f'Rules file: {path}', '']

    if parsed.settings:
        lines.append('Settings:')
        for key, val in parsed.settings.items():
            lines.append(f'  {key}: {val}')
        lines.append('')

    lines.append(f'Rules: {len(parsed.rules)}')
    accounts: dict[str, int] = {}
    for rule in parsed.rules:
        acct = rule.account
        accounts[acct] = accounts.get(acct, 0) + 1

    if accounts:
        lines.append(f'Accounts: {len(accounts)}')
        lines.append('')
        for acct in sorted(accounts):
            lines.append(f'  {acct}: {accounts[acct]} rule(s)')

    return _truncate('\n'.join(lines))


def _exec_journal_diff(args: dict, **kw) -> str:
    from hl.hl_journal_diff import (
        parse_journal, match_exact, match_fuzzy,
        format_summary_text, format_account_diff,
    )

    file_a = args.get('file_a', '')
    file_b = args.get('file_b', '')
    if not file_a or not file_b:
        return 'Error: Both file_a and file_b are required.'
    if not os.path.isfile(file_a):
        return f'Error: File not found: {file_a}'
    if not os.path.isfile(file_b):
        return f'Error: File not found: {file_b}'

    txs_a, _ = parse_journal(file_a)
    txs_b, _ = parse_journal(file_b)
    result = match_exact(txs_a, txs_b)
    result = match_fuzzy(result.only_a, result.only_b,
                         existing=result)

    parts = [format_summary_text(result, color=False)]
    acct_diff = format_account_diff(result, color=False)
    if acct_diff.strip():
        parts.append(acct_diff)

    return _truncate('\n'.join(parts))


def _exec_find_duplicates(args: dict, *, journal_file: str = '', **kw) -> str:
    from hl.hl_dedupe import parse_journal, find_exact_duplicates, find_fuzzy_duplicates

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    txns = parse_journal(jf)
    exact = find_exact_duplicates(txns)
    threshold = args.get('threshold', 0.85)
    fuzzy = find_fuzzy_duplicates(txns, threshold)

    lines = [f'Scanned {len(txns)} transactions in {os.path.basename(jf)}', '']

    if exact:
        lines.append(f'Exact duplicates: {len(exact)} group(s)')
        for i, group in enumerate(exact[:20], 1):
            lines.append(f'  Group {i} ({len(group.transactions)} copies, '
                         f'confidence {group.confidence:.0%}):')
            for txn in group.transactions[:3]:
                amounts = ', '.join(txn.amounts) if txn.amounts else '?'
                lines.append(f'    Line {txn.line_number}: {txn.date} '
                             f'{txn.description[:50]} [{amounts}]')
        if len(exact) > 20:
            lines.append(f'  ... and {len(exact) - 20} more groups')
    else:
        lines.append('No exact duplicates found.')

    lines.append('')
    if fuzzy:
        lines.append(f'Fuzzy duplicates: {len(fuzzy)} pair(s)')
        for i, group in enumerate(fuzzy[:20], 1):
            lines.append(f'  Pair {i} (similarity {group.confidence:.0%}):')
            for txn in group.transactions[:2]:
                amounts = ', '.join(txn.amounts) if txn.amounts else '?'
                lines.append(f'    Line {txn.line_number}: {txn.date} '
                             f'{txn.description[:50]} [{amounts}]')
        if len(fuzzy) > 20:
            lines.append(f'  ... and {len(fuzzy) - 20} more pairs')
    else:
        lines.append('No fuzzy duplicates found.')

    return _truncate('\n'.join(lines))


def _exec_find_overlaps(args: dict, *, journal_file: str = '', **kw) -> str:
    from hl.hl_overlap import parse_csv, parse_journal, find_overlaps

    csv_file = args.get('csv_file', '')
    if not csv_file or not os.path.isfile(csv_file):
        return f'Error: CSV file not found: {csv_file}'

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    threshold = args.get('threshold', 0.80)
    records = parse_csv(csv_file)
    txns = parse_journal(jf)
    matches = find_overlaps(records, txns, threshold)

    exact = [m for m in matches if m.match_type == 'exact']
    fuzzy = [m for m in matches if m.match_type == 'fuzzy']

    lines = [f'Checked {len(records)} CSV records against '
             f'{len(txns)} journal transactions', '']
    lines.append(f'Overlaps found: {len(matches)} '
                 f'({len(exact)} exact, {len(fuzzy)} fuzzy)')

    if matches:
        lines.append('')
        for m in matches[:30]:
            lines.append(f'  [{m.match_type}] {m.confidence:.0%} '
                         f'{m.csv_record.date_iso} '
                         f'{m.csv_record.description[:40]} '
                         f'{m.csv_record.clean_amount}')
        if len(matches) > 30:
            lines.append(f'  ... and {len(matches) - 30} more')

    return _truncate('\n'.join(lines))


def _exec_reconcile(args: dict, *, journal_file: str = '', **kw) -> str:
    from hl.hl_reconcile import parse_csv, parse_journal_postings, find_discrepancies

    csv_file = args.get('csv_file', '')
    if not csv_file or not os.path.isfile(csv_file):
        return f'Error: CSV file not found: {csv_file}'

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    default_account = 'assets:checking'
    try:
        from hl.hl_accounts import load_accounts, primary_account
        accounts = load_accounts()
        primary = primary_account(accounts)
        if primary and primary.journal_account:
            default_account = primary.journal_account
    except Exception:
        pass
    account = args.get('account', default_account)
    csv_entries = parse_csv(csv_file)
    journal_postings = parse_journal_postings(jf, account)
    discrepancies = find_discrepancies(csv_entries, journal_postings)

    lines = [f'Reconciliation: {os.path.basename(csv_file)} vs journal',
             f'Account: {account}',
             f'CSV entries: {len(csv_entries)}, '
             f'Journal postings: {len(journal_postings)}', '']

    if discrepancies:
        lines.append(f'Discrepancies: {len(discrepancies)}')
        lines.append('')
        for d in discrepancies[:30]:
            lines.append(f'  {d.date}  CSV: ${d.csv_balance}  '
                         f'Journal: ${d.journal_balance}  '
                         f'Diff: ${d.difference}  ({d.detail})')
        if len(discrepancies) > 30:
            lines.append(f'  ... and {len(discrepancies) - 30} more')
    else:
        lines.append('No discrepancies found — balances match.')

    return _truncate('\n'.join(lines))


def _exec_forecast_analyze(args: dict, *, journal_file: str = '', **kw) -> str:
    from hl.hl_forecast import analyze_recurring

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    min_months = args.get('min_months', 3)
    min_reg = args.get('min_regularity', 0.4)
    recurring = analyze_recurring(jf, min_months=min_months,
                                  min_regularity=min_reg)

    if not recurring:
        return 'No recurring accounts found matching the criteria.'

    lines = [f'Recurring accounts: {len(recurring)}', '']
    lines.append(f'{"Account":<50s} {"Avg/mo":>10s} {"Regularity":>10s} '
                 f'{"Months":>7s}')
    lines.append('-' * 80)
    for ra in recurring[:50]:
        lines.append(f'{ra.account:<50s} ${str(ra.monthly_avg):>9s} '
                     f'{ra.regularity:>9.0%} '
                     f'{ra.months_active:>3d}/{ra.total_months}')
    if len(recurring) > 50:
        lines.append(f'  ... and {len(recurring) - 50} more')

    return _truncate('\n'.join(lines))


def _exec_recategorize_preview(args: dict, *, journal_file: str = '', **kw) -> str:
    from hl.hl_recategorize import parse_journal, parse_rules, compute_changes

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    rules_path = _resolve_rules_file(args.get('rules_file'))
    if not rules_path:
        return 'Error: No rules file found.'

    transactions, lines = parse_journal(jf)
    rules, default_account = parse_rules(rules_path)
    changes = compute_changes(
        transactions, rules, default_account,
        account_filter=args.get('account_filter'),
        date_begin=args.get('date_begin'),
        date_end=args.get('date_end'),
    )

    if not changes:
        return ('No recategorization changes needed — all transactions '
                'match current rules.')

    result = [f'Recategorization preview: {len(changes)} change(s)', '']
    for c in changes[:50]:
        result.append(f'  {c.transaction.date} {c.transaction.description[:40]}')
        result.append(f'    {c.old_account} -> {c.new_account}  (${c.amount})')
    if len(changes) > 50:
        result.append(f'  ... and {len(changes) - 50} more')

    return _truncate('\n'.join(result))


def _exec_rules_gen_preview(args: dict, *, journal_file: str = '', **kw) -> str:
    from hl.hl_rules_gen import (
        extract_mappings, build_rules, dedup_rules,
        widen_store_number_patterns,
        resolve_template, parse_template_header,
        template_has_category_field, format_rules_file,
    )

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    template_path = args.get('template')
    try:
        template_path = resolve_template(template_path)
    except SystemExit:
        return 'Error: No rules template found. Specify with "template" parameter.'

    min_count = args.get('min_count', 1)
    mappings = extract_mappings(jf)
    rules, warnings, match_to_descs = build_rules(mappings, min_count=min_count)
    rules = widen_store_number_patterns(rules, match_to_descs)
    rules = dedup_rules(rules)

    header = parse_template_header(template_path)
    has_cat = template_has_category_field(header)
    content = format_rules_file(header, rules, has_cat)

    line_count = content.count('\n')
    summary = [f'Generated {len(rules)} rules ({line_count} lines)', '']
    if warnings:
        summary.append(f'Warnings ({len(warnings)}):')
        for w in warnings[:10]:
            summary.append(f'  {w}')
        if len(warnings) > 10:
            summary.append(f'  ... and {len(warnings) - 10} more')
        summary.append('')

    accounts = sorted({acct for _, acct, _ in rules})
    summary.append(f'Accounts covered: {len(accounts)}')
    for a in accounts[:20]:
        count = sum(1 for _, acct, _ in rules if acct == a)
        summary.append(f'  {a}: {count} rule(s)')
    if len(accounts) > 20:
        summary.append(f'  ... and {len(accounts) - 20} more')

    return _truncate('\n'.join(summary))


# ── Read/write tool implementations ──────────────────────────────────

def _exec_import_csv(args: dict, *, journal_file: str = '',
                     approval_callback=None, **kw) -> str:
    from hl.hl_import import load_config, find_csv, do_import

    confirmed = args.pop('confirmed', False)
    if confirmed:
        args['dry_run'] = False
    elif not args.get('dry_run', True) and not approval_callback:
        args['dry_run'] = True
    dry_run = args.get('dry_run', True)

    try:
        cfg = load_config()
    except SystemExit:
        return 'Error: Cannot load config from etc/import.yaml'

    csv_file = args.get('csv_file', '')
    if not csv_file:
        downloads_dir = cfg.get('DOWNLOADS_DIR', '')
        patterns = cfg.get('CSV_PATTERNS', 'accountactivity*.csv')
        if downloads_dir and os.path.isdir(downloads_dir):
            csv_file = find_csv(downloads_dir, patterns) or ''

    if not csv_file or not os.path.isfile(csv_file):
        return f'Error: CSV file not found: {csv_file or "(none)"}'

    if dry_run:
        _, output = _capture_stdout(do_import, csv_file, cfg, dry_run=True)
        return _truncate(f'[DRY RUN] Import preview for {os.path.basename(csv_file)}:\n\n{output}')

    if approval_callback:
        _, preview = _capture_stdout(do_import, csv_file, cfg, dry_run=True)
        summary = (f'Import {os.path.basename(csv_file)} into journal?\n\n'
                   f'{preview}')
        if not approval_callback(summary):
            return 'Import cancelled by user.'

    _, output = _capture_stdout(do_import, csv_file, cfg, dry_run=False)
    return _truncate(f'Import completed:\n\n{output}')


def _exec_recategorize_apply(args: dict, *, journal_file: str = '',
                             approval_callback=None, **kw) -> str:
    from hl.hl_recategorize import parse_journal, parse_rules, compute_changes, apply_changes
    from hl.hl_csv import write_atomic

    confirmed = args.pop('confirmed', False)
    if confirmed:
        args['dry_run'] = False
    elif not args.get('dry_run', True) and not approval_callback:
        args['dry_run'] = True
    dry_run = args.get('dry_run', True)

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    rules_path = _resolve_rules_file(args.get('rules_file'))
    if not rules_path:
        return 'Error: No rules file found.'

    transactions, raw_lines = parse_journal(jf)
    rules, default_account = parse_rules(rules_path)
    changes = compute_changes(
        transactions, rules, default_account,
        account_filter=args.get('account_filter'),
        date_begin=args.get('date_begin'),
        date_end=args.get('date_end'),
    )

    if not changes:
        return 'No recategorization changes needed.'

    preview_lines = [f'{len(changes)} transaction(s) would be recategorized:']
    for c in changes[:10]:
        preview_lines.append(f'  {c.transaction.date} {c.transaction.description[:35]}: '
                             f'{c.old_account} -> {c.new_account}')
    if len(changes) > 10:
        preview_lines.append(f'  ... and {len(changes) - 10} more')
    preview = '\n'.join(preview_lines)

    if dry_run:
        return f'[DRY RUN] Recategorization preview:\n\n{preview}'

    if approval_callback:
        if not approval_callback(preview):
            return 'Recategorization cancelled by user.'

    new_lines = apply_changes(raw_lines, changes)

    def writer(fh):
        fh.writelines(new_lines)
    write_atomic(jf, writer)

    return f'Recategorized {len(changes)} transaction(s) in {os.path.basename(jf)}.'


def _exec_rules_gen_write(args: dict, *, journal_file: str = '',
                          approval_callback=None, **kw) -> str:
    from hl.hl_rules_gen import (
        extract_mappings, build_rules, dedup_rules,
        widen_store_number_patterns,
        resolve_template, parse_template_header,
        template_has_category_field, format_rules_file,
    )
    from hl.hl_csv import write_atomic

    confirmed = args.pop('confirmed', False)
    if confirmed:
        args['dry_run'] = False
    elif not args.get('dry_run', True) and not approval_callback:
        args['dry_run'] = True
    dry_run = args.get('dry_run', True)
    output_path = args.get('output', '')
    if not output_path:
        return 'Error: "output" parameter is required.'

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    template_path = args.get('template')
    try:
        template_path = resolve_template(template_path)
    except SystemExit:
        return 'Error: No rules template found.'

    min_count = args.get('min_count', 1)
    mappings = extract_mappings(jf)
    rules, warnings, match_to_descs = build_rules(mappings, min_count=min_count)
    rules = widen_store_number_patterns(rules, match_to_descs)
    rules = dedup_rules(rules)

    header = parse_template_header(template_path)
    has_cat = template_has_category_field(header)
    content = format_rules_file(header, rules, has_cat)

    line_count = content.count('\n')
    preview = (f'Would write {len(rules)} rules ({line_count} lines) '
               f'to {output_path}')
    if warnings:
        preview += f'\n\nWarnings: {len(warnings)}'
        for w in warnings[:5]:
            preview += f'\n  {w}'

    if dry_run:
        return f'[DRY RUN] {preview}'

    if approval_callback:
        if not approval_callback(preview):
            return 'Rules generation cancelled by user.'

    def writer(fh):
        fh.write(content)
    write_atomic(output_path, writer)

    return f'Wrote {len(rules)} rules to {output_path}.'


def _exec_forecast_write(args: dict, *, journal_file: str = '',
                         approval_callback=None, **kw) -> str:
    from hl.hl_forecast import analyze_recurring, generate_forecast, write_forecast_file

    confirmed = args.pop('confirmed', False)
    if confirmed:
        args['dry_run'] = False
    elif not args.get('dry_run', True) and not approval_callback:
        args['dry_run'] = True
    dry_run = args.get('dry_run', True)
    output_path = args.get('output', '')
    if not output_path:
        return 'Error: "output" parameter is required.'

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    min_months = args.get('min_months', 3)
    bank_acct = args.get('bank_account', 'assets:bank:checking')
    recurring = analyze_recurring(jf, min_months=min_months)

    if not recurring:
        return 'No recurring accounts found — cannot generate forecast.'

    content = generate_forecast(recurring, bank_account=bank_acct)
    line_count = content.count('\n')
    preview = (f'Would write forecast ({len(recurring)} accounts, '
               f'{line_count} lines) to {output_path}')

    if dry_run:
        return f'[DRY RUN] {preview}\n\n{content[:2000]}'

    if approval_callback:
        if not approval_callback(preview):
            return 'Forecast generation cancelled by user.'

    write_forecast_file(output_path, content, dry_run=False)
    return f'Wrote forecast to {output_path} ({line_count} lines).'


def _exec_dedupe_remove(args: dict, *, journal_file: str = '',
                        approval_callback=None, **kw) -> str:
    from hl.hl_dedupe import parse_journal, remove_transactions

    confirmed = args.pop('confirmed', False)
    if confirmed:
        args['dry_run'] = False
    elif not args.get('dry_run', True) and not approval_callback:
        args['dry_run'] = True
    dry_run = args.get('dry_run', True)
    line_nums = args.get('line_numbers', [])
    if not line_nums:
        return 'Error: "line_numbers" parameter is required.'

    jf = _resolve_journal(journal_file)
    if not jf or not os.path.isfile(jf):
        return f'Error: Journal file not found: {jf}'

    txns = parse_journal(jf)
    targets = []
    for txn in txns:
        if txn.line_number in set(line_nums):
            amounts = ', '.join(txn.amounts) if txn.amounts else '?'
            targets.append(f'  Line {txn.line_number}: {txn.date} '
                           f'{txn.description[:40]} [{amounts}]')

    preview = f'Would remove {len(targets)} transaction(s):\n'
    preview += '\n'.join(targets[:20])
    if len(targets) > 20:
        preview += f'\n  ... and {len(targets) - 20} more'

    if dry_run:
        return f'[DRY RUN] {preview}'

    if approval_callback:
        if not approval_callback(preview):
            return 'Duplicate removal cancelled by user.'

    count = remove_transactions(jf, set(line_nums), dry_run=False, verbose=False)
    return f'Removed {count} transaction(s) from {os.path.basename(jf)}.'


# ---------------------------------------------------------------------------
# Dispatch table
# ---------------------------------------------------------------------------

_DISPATCH: dict[str, callable] = {
    'hl_list_banks': _exec_list_banks,
    'hl_find_csv': _exec_find_csv,
    'hl_rules_diff': _exec_rules_diff,
    'hl_rules_show': _exec_rules_show,
    'hl_journal_diff': _exec_journal_diff,
    'hl_find_duplicates': _exec_find_duplicates,
    'hl_find_overlaps': _exec_find_overlaps,
    'hl_reconcile': _exec_reconcile,
    'hl_forecast_analyze': _exec_forecast_analyze,
    'hl_recategorize_preview': _exec_recategorize_preview,
    'hl_rules_gen_preview': _exec_rules_gen_preview,
    'hl_import_csv': _exec_import_csv,
    'hl_recategorize_apply': _exec_recategorize_apply,
    'hl_rules_gen_write': _exec_rules_gen_write,
    'hl_forecast_write': _exec_forecast_write,
    'hl_dedupe_remove': _exec_dedupe_remove,
}


# ---------------------------------------------------------------------------
# Public execute function
# ---------------------------------------------------------------------------

def execute(tool_name: str, arguments: dict, *,
            journal_file: str = '',
            approval_callback=None) -> str:
    """Execute an hl-tools tool call and return text output.

    Parameters
    ----------
    tool_name : str
        One of the tool names defined in TOOLS.
    arguments : dict
        Tool arguments from the LLM.
    journal_file : str
        Path to the main journal file.
    approval_callback : callable or None
        For write tools with dry_run=False: called with a preview
        string.  Must return True to proceed or False to cancel.
    """
    handler = _DISPATCH.get(tool_name)
    if not handler:
        return f'Unknown tool: {tool_name}'

    logger.info('Executing hl-tool: %s(%s)', tool_name, arguments)
    try:
        return handler(arguments, journal_file=journal_file,
                       approval_callback=approval_callback)
    except Exception as e:
        logger.exception('Error executing hl-tool %s', tool_name)
        return f'Error executing {tool_name}: {e}'


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl mcp-tools',
        description='hl-tools MCP server: project tool definitions and execution.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s --list-tools
              %(prog)s --execute hl_list_banks
              %(prog)s --execute hl_rules_diff --args '{"file_a":"a.rules","file_b":"b.rules"}'
              %(prog)s --execute hl_recategorize_preview -f main.journal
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
        result = execute(args.execute, arguments, journal_file=journal)
        print(result)
        return 0

    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
