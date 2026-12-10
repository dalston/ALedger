"""Canonical command registry for the hl CLI and TUI launcher.

Every hl subcommand is defined once here.  Both ``bin/hl`` (CLI dispatcher)
and ``hl_tui.py`` (curses launcher) import this list instead of
maintaining their own copies.

Usage::

    from hl.hl_commands import COMMANDS

    # All commands (bin/hl)
    for cmd in COMMANDS: ...

    # TUI-visible commands only (hl_tui.py)
    tui_commands = [c for c in COMMANDS if c.get('tui', True)]
"""
from __future__ import annotations

__all__ = ['COMMANDS']

# ── Command registry ────────────────────────────────────────────────────
#
# Fields:
#   name      Primary subcommand name
#   aliases   Alternative names (may be empty)
#   module    Dotted import path under lib/
#   type      'tui' (interactive curses) or 'processing' (CLI-only)
#   summary   One-line description shown in help/banner
#   detail    Longer description for --help output
#   tui       Whether the command appears in the TUI launcher (default True)

COMMANDS: list[dict] = [
    {
        'name': 'categories',
        'aliases': ['cat'],
        'module': 'hl.hl_categories_ui',
        'type': 'tui',
        'summary': 'Interactive transaction categorization',
        'detail': 'Search, filter, and recategorize journal transactions '
                  'with tree and list views, command palette, and AI suggestions.',
    },
    {
        'name': 'ai',
        'aliases': [],
        'module': 'hl.hl_ai',
        'type': 'tui',
        'summary': 'AI accounting assistant',
        'detail': 'Chat with an LLM that has access to hledger commands '
                  'for querying balances, registers, and income statements.',
    },
    {
        'name': 'calendar',
        'aliases': ['cal'],
        'module': 'hl.hl_calendar',
        'type': 'tui',
        'summary': 'Searchable calendar view of transactions',
        'detail': 'Browse transactions in day/week/month/quarter/year views '
                  'with color-coded categories, search, and a legend panel.',
    },
    {
        'name': 'recategorize',
        'aliases': ['recat'],
        'module': 'hl.hl_recategorize',
        'type': 'processing',
        'summary': 'Re-apply categorization rules to journal',
        'detail': 'Re-run rules matching against existing journal entries '
                  'to update categories after rules file changes.',
    },
    {
        'name': 'classify',
        'aliases': ['csv-categories'],
        'module': 'hl.hl_classify',
        'type': 'tui',
        'summary': 'Interactive CSV classification and import',
        'detail': 'Classify CSV transactions using rules or AI, review in a '
                  'TUI, and import into your journal. Also works as CLI with -o.',
    },
    {
        'name': 'chart',
        'aliases': ['csv-chart'],
        'module': 'hl.hl_chart',
        'type': 'processing',
        'summary': 'Generate charts from CSV data',
        'detail': 'Create bar, line, pie, scatter, area, or mermaid charts '
                  'from CSV financial data.',
    },
    {
        'name': 'import',
        'aliases': ['import-bank'],
        'module': 'hl.hl_import',
        'type': 'processing',
        'summary': 'Import bank CSV into journal',
        'detail': 'Find bank CSV downloads, preprocess them, run hledger '
                  'import, and archive the originals.',
    },
    {
        'name': 'journal-diff',
        'aliases': ['jdiff'],
        'module': 'hl.hl_journal_diff',
        'type': 'processing',
        'summary': 'Compare two journal files',
        'detail': 'Diff two hledger journal files showing added, removed, '
                  'and modified transactions.',
    },
    {
        'name': 'merge',
        'aliases': [],
        'module': 'hl.hl_merge',
        'type': 'processing',
        'summary': 'Merge overlapping CSV downloads',
        'detail': 'Combine multiple overlapping bank CSV exports into a '
                  'single deduplicated file.',
    },
    {
        'name': 'preprocess',
        'aliases': ['prep'],
        'module': 'hl.hl_preprocess',
        'type': 'processing',
        'summary': 'Clean and normalize bank CSVs',
        'detail': 'Preprocess raw bank CSV exports to fix dates, amounts, '
                  'and column layout before import.',
    },
    {
        'name': 'overlap',
        'aliases': [],
        'module': 'hl.hl_overlap',
        'type': 'processing',
        'summary': 'Check for import overlaps',
        'detail': 'Detect date-range overlaps between CSV files and the '
                  'existing journal to avoid duplicate imports.',
    },
    {
        'name': 'dedupe',
        'aliases': [],
        'module': 'hl.hl_dedupe',
        'type': 'processing',
        'summary': 'Detect duplicate journal entries',
        'detail': 'Scan the journal for likely duplicate transactions using '
                  'fuzzy matching on dates, amounts, and descriptions.',
    },
    {
        'name': 'reconcile',
        'aliases': ['recon'],
        'module': 'hl.hl_reconcile',
        'type': 'processing',
        'summary': 'Reconcile CSV against journal',
        'detail': 'Compare a bank CSV export against journal entries to find '
                  'missing or mismatched transactions.',
    },
    {
        'name': 'latest',
        'aliases': [],
        'module': 'hl.hl_latest',
        'type': 'processing',
        'summary': 'Manage latest downloaded files',
        'detail': 'Find and manage the most recently downloaded bank CSV '
                  'files for import.',
    },
    {
        'name': 'rules-diff',
        'aliases': ['rdiff'],
        'module': 'hl.hl_rules_diff',
        'type': 'processing',
        'summary': 'Compare rules files',
        'detail': 'Diff two hledger rules files showing added, removed, '
                  'and modified categorization rules.',
    },
    {
        'name': 'rules-generate',
        'aliases': ['rgen'],
        'module': 'hl.hl_rules_gen',
        'type': 'processing',
        'summary': 'Generate rules from journal history',
        'detail': 'Analyze existing journal transactions to auto-generate '
                  'categorization rules for the rules file.',
    },
    {
        'name': 'forecast-generate',
        'aliases': ['fgen'],
        'module': 'hl.hl_forecast',
        'type': 'processing',
        'summary': 'Generate forecast from journal history',
        'detail': 'Analyze recurring transactions and generate periodic '
                  'transaction rules for hledger --forecast projections.',
    },
    {
        'name': 'expert',
        'aliases': [],
        'module': 'hl.hl_expert',
        'type': 'processing',
        'summary': 'Expert system hledger commands',
        'detail': 'Run hledger commands with shorthand flags and expert '
                  'system expansions from a YAML config.',
    },
    # ── CLI-only commands (not shown in the TUI launcher) ────────────
    {
        'name': 'web',
        'aliases': [],
        'module': 'hl.hl_web',
        'type': 'processing',
        'summary': 'Web interface for hledger data',
        'detail': 'Start a local web server providing a browser-based '
                  'interface mirroring the TUI layout and functionality.',
        'tui': False,
    },
    {
        'name': 'mcp-server',
        'aliases': ['mcp'],
        'module': 'hl.hl_mcp_server',
        'type': 'processing',
        'summary': 'Start MCP server exposing all hl tools over stdio',
        'detail': 'Run a standalone Model Context Protocol server that '
                  'exposes all hl tools over stdio transport for use by '
                  'AI assistants and MCP clients.',
        'tui': False,
    },
    {
        'name': 'download',
        'aliases': ['bank-download'],
        'module': 'hl.hl_bank_download',
        'type': 'processing',
        'summary': 'Download CSV from bank website',
        'detail': 'Use Playwright to log into online banking, select a date '
                  'range, and download a CSV transaction export.',
        'tui': False,
    },
    {
        'name': 'record',
        'aliases': ['bank-record'],
        'module': 'hl.hl_bank_record',
        'type': 'processing',
        'summary': 'Record bank website interactions as config',
        'detail': 'Guided browser session that captures selectors and '
                  'navigation steps, writing a replayable YAML config '
                  'for hl download.',
        'tui': False,
    },
    {
        'name': 'completions',
        'aliases': ['complete'],
        'module': 'hl.hl_completions',
        'type': 'processing',
        'summary': 'Print shell completion functions',
        'detail': 'Output BASH auto-complete functions for the hl and '
                  'hledger commands. Add eval "$(hl completions)" to your '
                  '.bashrc to enable.',
        'tui': False,
    },
    {
        'name': 'git',
        'aliases': [],
        'module': 'hl.hl_git',
        'type': 'processing',
        'summary': 'Git integration for journal files',
        'detail': 'Stage and commit journal-related files, view commit '
                  'history filtered to journal paths, diff against a ref, '
                  'and restore files from history.',
        'tui': False,
    },
    {
        'name': 'backup',
        'aliases': ['bak'],
        'module': 'hl.hl_backup',
        'type': 'processing',
        'summary': 'Backup and rotate journal files',
        'detail': 'Create timestamped backups of journal, rules, and budget '
                  'files. List available backups and rotate old copies '
                  'beyond a retention limit.',
        'tui': False,
    },
    {
        'name': 'budget',
        'aliases': [],
        'module': 'hl.hl_budget',
        'type': 'processing',
        'summary': 'Budget rollover, creation, and status',
        'detail': 'Create new monthly budgets from templates or previous '
                  'months, check budget vs actuals, and manage journal includes.',
        'tui': False,
    },
    {
        'name': 'report',
        'aliases': ['rpt'],
        'module': 'hl.hl_report',
        'type': 'processing',
        'summary': 'Generate budget and comparison spreadsheets',
        'detail': 'Generate budget worksheets with statistical analysis or '
                  'monthly category comparison spreadsheets from hledger data. '
                  'Outputs FODS and/or Excel files. The "burndown" subcommand '
                  'shows month-to-date pace and projection per category '
                  '(colored table on TTY, CSV when piped).',
        'tui': False,
    },
    {
        'name': 'tax-export',
        'aliases': ['tax'],
        'module': 'hl.hl_tax_export_cli',
        'type': 'processing',
        'summary': 'Generate tax-time export bundle for a year',
        'detail': 'Aggregate Schedule A charity, medical expenses, '
                  'interest income, and 1099 candidates into CSV files '
                  'and a summary cover page in reports/tax/<year>/.',
        'tui': False,
    },
    {
        'name': 'workflow',
        'aliases': ['wf'],
        'module': 'hl.hl_workflow',
        'type': 'tui',
        'summary': 'Manage and run automated workflows',
        'detail': 'Create, edit, schedule, and run ordered lists of '
                  'tasks including AI commands, hledger operations, '
                  'and shell commands.',
    },
    {
        'name': 'workflow-scheduler',
        'aliases': ['wfs'],
        'module': 'hl.hl_workflow_scheduler',
        'type': 'processing',
        'summary': 'Workflow scheduler daemon',
        'detail': 'Background service that runs scheduled workflows '
                  'at configured times using cron expressions.',
        'tui': False,
    },
]
