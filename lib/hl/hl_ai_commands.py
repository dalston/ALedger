"""hl_ai_commands -- Shared command data for TUI and readline chat interfaces.

Contains palette commands, help system data, workflow categories,
command resolution, and tool-output formatting utilities.

    hl ai-commands --help       # show CLI usage
    hl ai-commands --list       # list all slash commands
"""
from __future__ import annotations

import argparse
import logging
import shlex
import sys

from hl.hl_mcp_hledger import build_hledger_cmd
from hl.hl_ai_markdown import ANSI_DIM, ANSI_RESET

__all__ = [
    "PALETTE_COMMANDS",
    "SET_SUBCOMMANDS",
    "MCP_SUBCOMMANDS",
    "SESSION_SUBCOMMANDS",
    "HELP_COMMANDS",
    "HELP_TOPICS",
    "WORKFLOW_CATEGORIES",
    "HELP_TOPIC_NAMES",
    "HELP_COMMAND_NAMES",
    "HELP_COMPLETIONS",
    "SLASH_COMMANDS",
    "resolve_command_prefix",
    "categorize_expert_cmd",
    "format_workflow_help",
    "format_args",
    "format_tool_output",
    "main",
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Palette commands -- shown in TUI command palette overlay
# ---------------------------------------------------------------------------

PALETTE_COMMANDS = [
    ('/help',     'Show help (/help [command|topic])'),
    ('/session',  'Manage sessions (/session [list|new|save|open|delete|title])'),
    ('/mcp',      'Manage MCP servers (/mcp [list|on|off|set])'),
    ('/export',   'Save last response to file (/export [filename])'),
    ('/model',    'Change model (/model <name>)'),
    ('/set',      'Change settings (/set emacs|vi|model|endpoint|log|timeout)'),
    ('/workflow', 'Manage expert workflows (/help workflow)'),
    ('/clear',    'Clear conversation history'),
    ('/think',    'Toggle thinking mode on/off'),
    ('/verbose',  'Toggle verbose output on/off'),
    ('/ping',     'Check AI endpoint connectivity'),
    ('/settings', 'Show/edit project config (/settings [key value])'),
    ('/quit',     'Exit hledger-ai'),
]

# ---------------------------------------------------------------------------
# Subcommand lists
# ---------------------------------------------------------------------------

SET_SUBCOMMANDS = ['emacs', 'vi', 'model', 'endpoint', 'log', 'timeout',
                   'thinking', 'verbose', 'workflow']
MCP_SUBCOMMANDS = ['list', 'on', 'off', 'set']
SESSION_SUBCOMMANDS = ['list', 'new', 'save', 'open', 'load', 'delete', 'title']

# ---------------------------------------------------------------------------
# Help System -- command help, topic help, and table of contents
# ---------------------------------------------------------------------------

HELP_COMMANDS = {
    'help': {
        'usage': '/help [command|topic]',
        'summary': 'Show help for commands and topics.',
        'body': (
            'With no argument, shows an overview of all commands and\n'
            'available help topics.\n'
            '\n'
            'Examples:\n'
            '  /help             overview and table of contents\n'
            '  /help set         detailed help for the /set command\n'
            '  /help sessions    introduction to session management\n'
            '  /help ai          how the AI model works'
        ),
    },
    'set': {
        'usage': '/set [emacs|vi|model <name>|endpoint <url>|log <file>|timeout <seconds>]',
        'summary': 'View or change runtime settings.',
        'body': (
            'With no argument, displays current settings (model, endpoint,\n'
            'input mode, timeout, thinking state, and log file).\n'
            '\n'
            'Subcommands:\n'
            '  /set emacs              switch to emacs line-editing mode\n'
            '  /set vi                 switch to vi line-editing mode\n'
            '  /set model <name>       change the AI model\n'
            '  /set endpoint <url>     change the API endpoint\n'
            '  /set log <file>         start logging prompts and responses\n'
            '  /set timeout <seconds>  set API request timeout (default: 300)\n'
            '\n'
            'CLI equivalents:\n'
            '  --input-mode emacs|vi\n'
            '  --model <name>\n'
            '  --endpoint <url>\n'
            '  --log <file>\n'
            '  -t / --timeout <seconds>\n'
            '\n'
            'Config file (hledger-ai.yaml):\n'
            '  openai_api.model      AI model name\n'
            '  openai_api.endpoint   API endpoint URL\n'
            '  openai_api.timeout    API timeout in seconds\n'
            '  settings.input_mode   emacs or vi'
        ),
    },
    'settings': {
        'usage': '/settings [key [value]]',
        'summary': 'Show or edit project-level configuration.',
        'body': (
            'With no arguments, displays all editable project config keys\n'
            'and their current values (sensitive fields redacted).\n'
            '\n'
            'With a key only, shows that key\'s current value.\n'
            'With key and value, updates the project config file.\n'
            '\n'
            'Editable keys:\n'
            '  endpoint   API endpoint URL\n'
            '  model      AI model name\n'
            '  timeout    API request timeout (seconds)\n'
            '  web_port   Web dashboard port number\n'
            '\n'
            'Examples:\n'
            '  /settings                    show all settings\n'
            '  /settings model              show current model\n'
            '  /settings model gpt-4o       change model to gpt-4o\n'
            '  /settings web_port 8080      change web port to 8080'
        ),
    },
    'think': {
        'usage': '/think',
        'summary': 'Toggle thinking mode on or off.',
        'body': (
            'Thinking mode asks the model to show its reasoning process\n'
            'before answering. This can improve answer quality for complex\n'
            'questions but increases response time and token usage.\n'
            '\n'
            'CLI equivalents:\n'
            '  --think       enable thinking for this session\n'
            '  --no-think    disable thinking for this session\n'
            '\n'
            'Config file (hledger-ai.yaml):\n'
            '  settings.thinking     true or false'
        ),
    },
    'verbose': {
        'usage': '/verbose',
        'summary': 'Toggle verbose output on or off.',
        'body': (
            'Verbose mode shows detailed information about AI interactions:\n'
            '  - API requests sent to the model\n'
            '  - Full tool call arguments\n'
            '  - Complete tool output (no truncation)\n'
            '  - Per-request timing\n'
            '\n'
            'CLI equivalents:\n'
            '  --verbose         enable verbose for this session\n'
            '  --no-verbose      disable verbose for this session\n'
            '\n'
            'Config file (hledger-ai.yaml):\n'
            '  settings.verbose      true or false'
        ),
    },
    'clear': {
        'usage': '/clear',
        'summary': 'Clear conversation history and start fresh.',
        'body': (
            'Removes all messages from the current conversation and begins\n'
            'a new session. The previous session is discarded.\n'
            '\n'
            'You can also type "clear" without the slash prefix.'
        ),
    },
    'export': {
        'usage': '/export [filename]',
        'summary': 'Save the last AI response to a file.',
        'body': (
            'Writes the most recent response as Markdown to the specified\n'
            'file. If no filename is given, defaults to\n'
            'hledger-ai-response.md in the current directory.\n'
            '\n'
            'Examples:\n'
            '  /export                   save to hledger-ai-response.md\n'
            '  /export report.md         save to report.md'
        ),
    },
    'mcp': {
        'usage': '/mcp [list|on <server>|off <server>|set <server> <key>=<value>]',
        'summary': 'Manage MCP (Model Context Protocol) tool servers.',
        'body': (
            'MCP servers provide the AI with callable tools (hledger\n'
            'queries, charting, file access, etc.).\n'
            '\n'
            'Subcommands:\n'
            '  /mcp                  list servers and their status\n'
            '  /mcp list             same as above\n'
            '  /mcp on <server>      enable a server\n'
            '  /mcp off <server>     disable a server\n'
            '  /mcp set <srv> k=v    set an option on a server\n'
            '  /mcp set <srv> list   show options for a server\n'
            '\n'
            'Available servers: hledger, chart, obsidian, file.\n'
            'See also: /help mcp'
        ),
    },
    'session': {
        'usage': '/session [list|new|save|open|delete|title]',
        'summary': 'Manage conversation sessions.',
        'body': (
            'Sessions automatically save your conversation history to a\n'
            'local SQLite database so you can resume later.\n'
            '\n'
            'Subcommands:\n'
            '  /session list         list saved sessions\n'
            '  /session new [title]  start a new session\n'
            '  /session save [title] save with optional title\n'
            '  /session open <id>    resume a session by number or ID\n'
            '  /session load <id>    alias for open\n'
            '  /session delete <id>  delete a session\n'
            '  /session title <name> rename current session\n'
            '\n'
            'With no subcommand, lists sessions (same as /session list).\n'
            '\n'
            'Legacy aliases (still work):\n'
            '  /sessions   = /session list\n'
            '  /new        = /session new\n'
            '  /open <id>  = /session open <id>\n'
            '  /save       = /session save\n'
            '  /title <t>  = /session title <t>\n'
            '  /delete <id>= /session delete <id>\n'
            '\n'
            'See also: /help sessions'
        ),
    },
    'ping': {
        'usage': '/ping',
        'summary': 'Check AI endpoint connectivity and list models.',
        'body': (
            'Tests whether the configured AI endpoint is reachable and\n'
            'reports connection details:\n'
            '\n'
            '  - Endpoint URL and reachability status\n'
            '  - Response latency\n'
            '  - Configured model and whether it is available\n'
            '  - All models hosted by the endpoint\n'
            '\n'
            'Useful for verifying the Ollama (or other OpenAI-compatible)\n'
            'server is running before starting a conversation.'
        ),
    },
    'quit': {
        'usage': '/quit',
        'summary': 'Exit hledger-ai.',
        'body': (
            'Saves the current session and exits. You can also use\n'
            '/exit, /q, quit, exit, q, or Ctrl-D.'
        ),
    },
}

# ---------------------------------------------------------------------------
# Help topics
# ---------------------------------------------------------------------------

HELP_TOPICS = {
    'ai': {
        'title': 'AI Model & Interaction',
        'body': (
            'hledger-ai sends your questions to an AI model along with\n'
            'tools that can query your hledger journal. The AI reads your\n'
            'data, performs calculations, and responds in natural language.\n'
            '\n'
            'Model configuration:\n'
            '  /set model <name>         change model at runtime\n'
            '  /set endpoint <url>       change API endpoint\n'
            '  --model <name>            CLI flag\n'
            '  --endpoint <url>          CLI flag\n'
            '  openai_api.model          config file key\n'
            '  openai_api.endpoint       config file key\n'
            '\n'
            'Thinking mode:\n'
            '  /think                    toggle at runtime\n'
            '  --think / --no-think      CLI flags\n'
            '  settings.thinking         config file key\n'
            '\n'
            'Verbose mode:\n'
            '  /verbose                  toggle at runtime\n'
            '  --verbose / --no-verbose  CLI flags\n'
            '  settings.verbose          config file key\n'
            '\n'
            'System prompt:\n'
            '  --system-prompt <text>    override via CLI\n'
            '  settings.system_prompt    config file key\n'
            '\n'
            'Advanced model parameters (config file only):\n'
            '  openai_api.model_params.temperature\n'
            '  openai_api.model_params.top_p\n'
            '  openai_api.model_params.max_tokens\n'
            '  openai_api.model_params.presence_penalty\n'
            '  openai_api.model_params.frequency_penalty\n'
            '\n'
            'The AI uses a multi-turn conversation, so follow-up questions\n'
            'retain context. Use /clear to reset the conversation.'
        ),
    },
    'sessions': {
        'title': 'Session Management',
        'body': (
            'Sessions persist your conversation history in a local SQLite\n'
            'database so you can close hledger-ai and resume later.\n'
            '\n'
            'How it works:\n'
            '  - A new session is created each time you start hledger-ai\n'
            '  - Sessions are auto-saved when you exit or switch\n'
            '  - Old sessions are automatically evicted when the database\n'
            '    exceeds its size limit (default 25 MB)\n'
            '\n'
            'Commands:\n'
            '  /session              list all saved sessions\n'
            '  /session list         same as above\n'
            '  /session new [title]  start a new session\n'
            '  /session open <n>     resume session by number\n'
            '  /session save [title] save current session\n'
            '  /session title <name> rename current session\n'
            '  /session delete <n>   delete a session\n'
            '\n'
            'Config file (hledger-ai.yaml):\n'
            '  settings.db_path        database file location\n'
            '  settings.db_max_size    max database size in bytes'
        ),
    },
    'mcp': {
        'title': 'MCP Tool Servers',
        'body': (
            'MCP (Model Context Protocol) servers provide tools that the\n'
            'AI can call to query your data and perform actions.\n'
            '\n'
            'Built-in servers:\n'
            '  hledger    query journal (balance, register, print, etc.)\n'
            '  chart      generate charts (bar, line, pie, etc.)\n'
            '  obsidian   read/write Obsidian vault notes\n'
            '  file       read/write local files\n'
            '\n'
            'Each server can be enabled or disabled at runtime:\n'
            '  /mcp on hledger       enable the hledger server\n'
            '  /mcp off obsidian     disable the obsidian server\n'
            '  /mcp list             show all servers and status\n'
            '\n'
            'Server options can be set dynamically:\n'
            '  /mcp set chart width=800\n'
            '  /mcp set chart list       show current options\n'
            '\n'
            'Use --list-tools on the command line to see all available\n'
            'tools across all servers.'
        ),
    },
    'configuration': {
        'title': 'Configuration',
        'body': (
            'hledger-ai is configured through a YAML file, CLI flags,\n'
            'and environment variables. CLI flags take highest priority.\n'
            '\n'
            'Config file locations (first found wins):\n'
            '  $HLEDGER_AI_CONF                           env override\n'
            '  $XDG_CONFIG_HOME/hledger/hledger-ai.yaml\n'
            '  ~/.config/hledger/hledger-ai.yaml\n'
            '  ~/.hledger/hledger-ai.yaml\n'
            '\n'
            'Legacy INI format (fallback):\n'
            '  $XDG_CONFIG_HOME/hledger/categories-ui.conf\n'
            '  ~/.hledger/categories-ui.conf\n'
            '\n'
            'YAML sections:\n'
            '  openai_api:\n'
            '    endpoint          API base URL\n'
            '    model             model name\n'
            '    timeout           request timeout in seconds\n'
            '    model_params:     (temperature, top_p, max_tokens, ...)\n'
            '\n'
            '  settings:\n'
            '    input_mode        emacs or vi\n'
            '    thinking          true or false\n'
            '    verbose           true or false\n'
            '    journal_file      path to hledger journal\n'
            '    db_path           session database location\n'
            '    db_max_size       max DB size in bytes\n'
            '    system_prompt     custom system prompt\n'
            '\n'
            '  expert_system:\n'
            '    commands:         list of expert command definitions\n'
            '\n'
            'Journal file lookup (first found wins):\n'
            '  -f / --file flag\n'
            '  $LEDGER_FILE environment variable\n'
            '  ~/.hledger.journal\n'
            '  main.journal in project root\n'
            '\n'
            'See etc/hledger-ai.yaml.example for a complete template.'
        ),
    },
    'expert': {
        'title': 'Expert System',
        'body': (
            'The expert system lets you define shorthand commands that\n'
            'run hledger queries directly, without going through the AI.\n'
            '\n'
            'Expert commands are defined in your config file under\n'
            'expert_system.commands. Each command has:\n'
            '\n'
            '  prompt        trigger phrase(s) — a string or list\n'
            '  command       shell command to execute (usually hledger)\n'
            '  description   shown in /help\n'
            '  output_to_ai  if true, pipe output to AI for analysis\n'
            '  output_to_ai_prompt   custom prompt for AI analysis\n'
            '\n'
            'Example config:\n'
            '  expert_system:\n'
            '    commands:\n'
            '      - prompt: [budget, b]\n'
            '        command: hledger bal --budget -M\n'
            '        description: Monthly budget vs. actuals\n'
            '      - prompt: analyze\n'
            '        command: hledger is -M\n'
            '        description: AI income analysis\n'
            '        output_to_ai: true\n'
            '\n'
            'Shorthand flags:\n'
            '  Expert commands support shorthand arguments that expand\n'
            '  to hledger flags: e.g., -m → --monthly, -w → --weekly,\n'
            '  -y → --yearly, -t → --tree, -f → --flat.\n'
            '\n'
            'Type /help to see your configured expert commands.'
        ),
    },
    'tools': {
        'title': 'Available Tools',
        'body': (
            'The AI has access to tools provided by MCP servers. These\n'
            'tools let it query your hledger journal, create charts,\n'
            'and interact with files.\n'
            '\n'
            'Key hledger tools:\n'
            '  balance / bal          account balances\n'
            '  register / reg         transaction register\n'
            '  incomestatement / is   income statement\n'
            '  balancesheet / bs      balance sheet\n'
            '  cashflow / cf          cash flow statement\n'
            '  print                  full transactions\n'
            '  accounts              list accounts\n'
            '  stats                 journal statistics\n'
            '  add_transaction       add a new transaction\n'
            '\n'
            'Chart tools:\n'
            '  chart_bar, chart_line, chart_pie, chart_table\n'
            '\n'
            'Use /mcp list to see which servers are enabled, or run\n'
            'hledger-ai --list-tools for the full tool list.\n'
            '\n'
            'The AI automatically selects which tools to call based on\n'
            'your question. You don\'t need to invoke them directly.'
        ),
    },
    'hledger': {
        'title': 'Direct hledger Commands',
        'body': (
            'Type any command starting with "hledger" to run it directly,\n'
            'bypassing the AI entirely. Output appears inline.\n'
            '\n'
            'Syntax:\n'
            '  hledger <command> [arguments] [flags]\n'
            '\n'
            'Common commands:\n'
            '  hledger bal                  Account balances\n'
            '  hledger bal -M               Monthly balances\n'
            '  hledger bal expenses -t       Expense tree\n'
            '  hledger reg                  Transaction register\n'
            '  hledger reg food             Register filtered by food\n'
            '  hledger is                   Income statement\n'
            '  hledger is -M                Monthly income statement\n'
            '  hledger bs                   Balance sheet\n'
            '  hledger cf                   Cash flow\n'
            '  hledger accounts             List all accounts\n'
            '  hledger stats                Journal statistics\n'
            '  hledger print                Print all transactions\n'
            '\n'
            'The full command is passed to the shell, so all hledger\n'
            'flags and options work (--depth, --period, --budget, etc.).\n'
            '\n'
            'This differs from expert workflows (/help workflow),\n'
            'which are pre-configured aliases. The hledger passthrough\n'
            'lets you run any ad-hoc hledger command.'
        ),
    },
    'workflow': {
        'title': 'Expert Workflows',
        'body': None,
    },
}

# ---------------------------------------------------------------------------
# Workflow category definitions for /help {category}
# ---------------------------------------------------------------------------

WORKFLOW_CATEGORIES = {
    'accounts': {
        'title': 'Account Workflows',
        'keywords': ['accounts', 'categories', 'show accounts', 'show categories'],
        'examples': [
            ('show accounts',            'List all account names'),
            ('show categories',          'List expense categories'),
            ('show accounts expenses',   'Accounts under expenses'),
            ('show accounts assets',     'Accounts under assets'),
        ],
    },
    'balances': {
        'title': 'Balance & Report Workflows',
        'keywords': ['bal', 'balance', 'bs', 'balancesheet', 'is', 'income',
                     'incomestatement', 'cf', 'cashflow'],
        'examples': [
            ('bal',                      'Account balances'),
            ('bal -M',                   'Monthly balances'),
            ('bal -t',                   'Tree view'),
            ('bal expenses -M -t',       'Monthly expense tree'),
            ('bal expenses depth:2',     'Expenses 2 levels deep'),
            ('bs',                       'Balance sheet'),
            ('bs -M',                    'Monthly balance sheet'),
            ('is',                       'Income statement'),
            ('is -M',                    'Monthly income statement'),
            ('cf',                       'Cash flow statement'),
        ],
    },
    'transactions': {
        'title': 'Transaction Workflows',
        'keywords': ['reg', 'register', 'print', 'txns'],
        'examples': [
            ('reg',                      'Register of all postings'),
            ('reg expenses:food',        'Food expense postings'),
            ('reg -M',                   'Monthly summary register'),
            ('print',                    'Print full journal entries'),
            ('print expenses:food',      'Food transactions only'),
        ],
    },
    'journal': {
        'title': 'Journal Info Workflows',
        'keywords': ['stats', 'tags', 'budget'],
        'examples': [
            ('stats',                    'Journal statistics'),
            ('tags',                     'List all tags'),
            ('budget',                   'Budget vs. actuals (monthly)'),
        ],
    },
    'analysis': {
        'title': 'AI Analysis Workflows',
        'keywords': ['analyze', 'review', 'output_to_ai'],
        'examples': [
            ('analyze spending',         'AI analysis of spending patterns'),
            ('budget review',            'AI review of budget performance'),
        ],
    },
}

# ---------------------------------------------------------------------------
# Derived constants
# ---------------------------------------------------------------------------

HELP_TOPIC_NAMES = sorted(HELP_TOPICS.keys())
HELP_COMMAND_NAMES = sorted(HELP_COMMANDS.keys())
HELP_COMPLETIONS = sorted(set(
    HELP_TOPIC_NAMES + HELP_COMMAND_NAMES + list(WORKFLOW_CATEGORIES.keys())
))
SLASH_COMMANDS = [c[0] for c in PALETTE_COMMANDS]

# Backward compatibility alias (format_shortcut_help assigned after function definition)
SHORTCUT_CATEGORIES = WORKFLOW_CATEGORIES


# ---------------------------------------------------------------------------
# Command resolution
# ---------------------------------------------------------------------------

def resolve_command_prefix(prefix: str) -> tuple:
    """Resolve an unambiguous command prefix to the full command name.

    Returns (full_command, None) on unique match,
    (None, [matches]) on ambiguous match,
    (None, []) on no match.
    """
    matches = [c for c in SLASH_COMMANDS if c.startswith(prefix)]
    if len(matches) == 1:
        return matches[0], None
    return None, matches


# ---------------------------------------------------------------------------
# Expert command categorization and workflow help
# ---------------------------------------------------------------------------

def categorize_expert_cmd(cmd: dict) -> str:
    """Classify an expert command into a workflow category."""
    prompts = cmd.get('prompt', [])
    if isinstance(prompts, str):
        prompts = [prompts]
    command = cmd.get('command', '').lower()
    all_text = ' '.join(p.lower() for p in prompts) + ' ' + command
    if cmd.get('output_to_ai'):
        return 'analysis'
    for cat_key, cat_info in WORKFLOW_CATEGORIES.items():
        for kw in cat_info['keywords']:
            if kw in all_text:
                return cat_key
    return 'other'


def format_workflow_help(expert_commands: list) -> str:
    """Generate workflow help text from a list of expert commands."""
    lines = ['Expert Workflows — Quick Commands', '']
    lines.append(
        'These commands run hledger directly, bypassing the AI.')
    lines.append(
        'Type any command at the prompt. Append flags for detail.')
    lines.append('')
    if not expert_commands:
        lines.append('  No expert commands configured.')
        lines.append('')
        lines.append(
            '  To add workflow commands, define expert_system.commands in')
        lines.append('  your hledger-ai.yaml config file.')
        lines.append(
            '  See /help expert or etc/hledger-ai.yaml.example.')
    else:
        cmd_by_cat: dict[str, list] = {}
        for cmd in expert_commands:
            cat = categorize_expert_cmd(cmd)
            cmd_by_cat.setdefault(cat, []).append(cmd)
        for cat_key in ('accounts', 'balances', 'transactions',
                        'journal', 'analysis'):
            if cat_key not in cmd_by_cat:
                continue
            cat_info = WORKFLOW_CATEGORIES.get(cat_key, {})
            cat_title = cat_info.get('title', cat_key.title())
            prompts: list[str] = []
            for cmd in cmd_by_cat[cat_key]:
                p = cmd.get('prompt', [])
                if isinstance(p, str):
                    prompts.append(p)
                else:
                    prompts.append(p[0] if p else '?')
            lines.append(f'  {cat_title:22s} {", ".join(prompts)}')
        uncategorized = cmd_by_cat.get('other', [])
        if uncategorized:
            prompts_u: list[str] = []
            for cmd in uncategorized:
                p = cmd.get('prompt', [])
                if isinstance(p, str):
                    prompts_u.append(p)
                else:
                    prompts_u.append(p[0] if p else '?')
            lines.append(f'  {"Other":22s} {", ".join(prompts_u)}')
    lines.append('')
    lines.append('Shorthand flags:')
    lines.append(
        '  -M monthly  -W weekly  -Y yearly  -D daily')
    lines.append(
        '  -t tree  -S sort by amount  depth:N  -b/-e/-p date')
    lines.append('')
    cats_with_data = [
        k for k in ('accounts', 'balances', 'transactions',
                    'journal', 'analysis')
        if k in SHORTCUT_CATEGORIES
    ]
    lines.append(
        f'Type /help {{category}} for examples:  '
        f'{", ".join(cats_with_data)}')
    return '\n'.join(lines)


# Backward compatibility alias
format_shortcut_help = format_workflow_help


# ---------------------------------------------------------------------------
# Tool output formatting (used by both TUI and readline)
# ---------------------------------------------------------------------------

def format_args(args: dict) -> str:
    """Format a dict of args for display."""
    if not args:
        return ''
    parts = []
    for k, v in args.items():
        if isinstance(v, bool):
            if v:
                parts.append(k)
        elif isinstance(v, str):
            parts.append(f'{k}="{v}"')
        else:
            parts.append(f'{k}={v}')
    return ', '.join(parts)


def format_tool_output(tool_name: str, args: dict, output: str,
                       journal_file: str, max_lines: int = 3) -> str:
    """Format tool output with command preview and truncation."""
    cmd = build_hledger_cmd(tool_name, args, journal_file)
    if cmd:
        cmd_str = shlex.join(cmd)
    else:
        cmd_str = f'{tool_name}({format_args(args)})'
    lines = output.split('\n') if output else []
    total = len(lines)
    preview_lines = lines[:max_lines]
    preview = '\n'.join(preview_lines)
    parts = [f'  {ANSI_DIM}$ {cmd_str}{ANSI_RESET}']
    if preview.strip():
        parts.append(f'{ANSI_DIM}{preview}{ANSI_RESET}')
    if total > max_lines:
        remaining = total - max_lines
        parts.append(f'{ANSI_DIM}  ... ({remaining} more lines){ANSI_RESET}')
    return '\n'.join(parts)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='hl ai-commands',
        description='Shared command data for hledger-ai TUI and readline interfaces.',
    )
    p.add_argument('--list', action='store_true',
                   help='List all slash commands')
    p.add_argument('--topics', action='store_true',
                   help='List all help topics')
    p.add_argument('--commands', action='store_true',
                   help='List all help commands')
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.list:
        for cmd, desc in PALETTE_COMMANDS:
            print(f'{cmd:14s} {desc}')
        return 0
    if args.topics:
        for name in HELP_TOPIC_NAMES:
            t = HELP_TOPICS[name]
            print(f'{name:20s} {t["title"]}')
        return 0
    if args.commands:
        for name in HELP_COMMAND_NAMES:
            c = HELP_COMMANDS[name]
            print(f'{name:12s} {c["summary"]}')
        return 0
    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
