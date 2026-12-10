"""hl_ai_engine -- Core AI engine: API calls, tool dispatch, expert system.

Ties together MCP servers, configuration, session management, and
the LLM API to provide the central orchestration layer for AI chat.

    hl ai-engine --list-tools          # show all active tool schemas
    hl ai-engine --test-connection     # verify LLM endpoint is reachable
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
import threading
import urllib.request

try:
    import select
    import termios
    import tty
except ImportError:          # pragma: no cover
    select = None   # type: ignore[assignment]
    termios = None  # type: ignore[assignment]
    tty = None      # type: ignore[assignment]

from typing import Optional

from hl.hl_mcp_hledger import TOOLS as HLEDGER_TOOLS, execute as execute_hledger
from hl.hl_mcp_chart import TOOLS as CHART_TOOLS, execute as execute_chart
from hl.hl_mcp_obsidian import TOOLS as OBSIDIAN_TOOLS, execute as execute_obsidian
from hl.hl_mcp_file import TOOLS as FILE_TOOLS, execute as execute_file
from hl.hl_mcp_tools import TOOLS as HL_TOOLS, execute as execute_hl_tools
from hl.hl_mcp_web import TOOLS as WEB_TOOLS, execute as execute_web
from hl.hl_mcp_docs import TOOLS as DOCS_TOOLS, execute as execute_docs
from hl.hl_ai_config import AI_DEFAULT_ENDPOINT, AI_DEFAULT_MODEL
from hl.hl_ai_session import SessionDB, resolve_session
from hl.hl_ai_markdown import (
    ANSI_YELLOW, ANSI_RESET, ANSI_DIM,
    Spinner, print_wrapped,
)

__all__ = [
    "MCP_SERVERS",
    "MAX_TOOL_ROUNDS",
    "active_tools",
    "parse_slash_command",
    "handle_mcp_command",
    "handle_session_command",
    "DEFAULT_SYSTEM_PROMPT",
    "build_system_prompt",
    "load_insights",
    "QueryCancelled",
    "interruptible_call",
    "chat_completion",
    "fetch_available_models",
    "ping_endpoint",
    "process_tool_calls",
    "match_expert_command",
    "run_expert_command",
    "expand_shorthand_flags",
    "main",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# MCP Server Registry
# ---------------------------------------------------------------------------

MCP_SERVERS = {
    'hledger':  {'tools': HLEDGER_TOOLS,  'enabled': True, 'options': {}},
    'chart':    {'tools': CHART_TOOLS,    'enabled': True, 'options': {}},
    'obsidian': {'tools': OBSIDIAN_TOOLS, 'enabled': True, 'options': {}},
    'file':     {'tools': FILE_TOOLS,     'enabled': True, 'options': {}},
    'hl-tools': {'tools': HL_TOOLS,      'enabled': True, 'options': {}},
    'web':      {'tools': WEB_TOOLS,     'enabled': True, 'options': {}},
    'docs':     {'tools': DOCS_TOOLS,    'enabled': True, 'options': {}},
}

_mcp_state = {name: {'enabled': s['enabled'],
                      'options': dict(s['options'])}
              for name, s in MCP_SERVERS.items()}


def configure_mcp(mcp_config: dict) -> None:
    """Apply MCP configuration from config file.

    Expected format::

        {'hledger': {'enabled': True},
         'chart':   {'enabled': False},
         'obsidian': {'enabled': True, 'options': {'vault_path': '~/notes'}}}
    """
    for name, cfg in mcp_config.items():
        if name in _mcp_state and isinstance(cfg, dict):
            if 'enabled' in cfg:
                _mcp_state[name]['enabled'] = bool(cfg['enabled'])
            opts = cfg.get('options')
            if isinstance(opts, dict):
                _mcp_state[name]['options'].update(opts)


def active_tools() -> list:
    """Return tool schemas for all currently-enabled MCP servers."""
    tools: list = []
    for name, srv in MCP_SERVERS.items():
        if _mcp_state[name]['enabled']:
            tools.extend(srv['tools'])
    return tools


def parse_slash_command(text: str) -> list:
    """Split a slash command line, falling back to simple split."""
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def handle_mcp_command(parts: list) -> str:
    """Handle /mcp list|on|off|set subcommands."""
    sub = parts[1].lower() if len(parts) > 1 else 'list'

    if sub == 'list':
        lines = []
        for name in MCP_SERVERS:
            st = _mcp_state[name]
            status = 'on' if st['enabled'] else 'off'
            tool_count = len(MCP_SERVERS[name]['tools'])
            line = f'  {name:12s} {status:4s} ({tool_count} tools)'
            if st['options']:
                opts = ', '.join(f'{k}={v}' for k, v in st['options'].items())
                line += f'  [{opts}]'
            lines.append(line)
        return '\n'.join(lines)

    if sub in ('on', 'off'):
        if len(parts) < 3:
            return 'Usage: /mcp on|off <server>'
        server = parts[2].lower()
        if server not in MCP_SERVERS:
            names = ', '.join(MCP_SERVERS.keys())
            return f'Unknown MCP server: {server}. Available: {names}'
        _mcp_state[server]['enabled'] = (sub == 'on')
        return f'{server}: {sub}'

    if sub == 'set':
        if len(parts) < 3:
            return 'Usage: /mcp set <server> [option=value | list]'
        server = parts[2].lower()
        if server not in MCP_SERVERS:
            names = ', '.join(MCP_SERVERS.keys())
            return f'Unknown MCP server: {server}. Available: {names}'
        if len(parts) < 4 or parts[3].lower() == 'list':
            opts = _mcp_state[server]['options']
            if not opts:
                return f'{server}: no options set'
            return '\n'.join(f'  {k} = {v}' for k, v in opts.items())
        raw = ' '.join(parts[3:])
        if '=' not in raw:
            return 'Usage: /mcp set <server> option=value'
        key, _, value = raw.partition('=')
        key = key.strip()
        value = value.strip()
        if value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1]
        _mcp_state[server]['options'][key] = value
        return f'{server}: {key} = {value}'

    return f'Unknown subcommand: {sub}. Usage: /mcp [list|on|off|set]'


# ---------------------------------------------------------------------------
# Session Command Handler
# ---------------------------------------------------------------------------

def handle_session_command(parts: list, db: SessionDB,
                           current_session_id: str,
                           messages: list, system_prompt: str,
                           last_response: str) -> tuple:
    """Handle /session list|new|save|load|open|delete|title subcommands.

    Returns ``(message, session_id, messages, last_response)``.
    """
    sub = parts[1].lower() if len(parts) > 1 else 'list'
    arg = ' '.join(parts[2:]) if len(parts) > 2 else ''

    if sub == 'list':
        sessions = db.list_sessions()
        if not sessions:
            return 'No saved sessions.', current_session_id, messages, last_response
        lines = ['\nSaved sessions:']
        for idx, s in enumerate(sessions, 1):
            marker = ' *' if s['id'] == current_session_id else ''
            lines.append(f'  {idx:2d}. {s["title"]} ({s["updated_at"]}){marker}')
        lines.append('\nUse /session open <number> to resume.')
        return '\n'.join(lines), current_session_id, messages, last_response

    if sub == 'new':
        saveable = [m for m in messages if m['role'] != 'system'
                    and not isinstance(m.get('content'), type(None))]
        db.save_session(current_session_id, saveable)
        messages = [{'role': 'system', 'content': system_prompt}]
        last_response = ''
        title = arg or ''
        new_sid = db.create_session(title=title)
        return 'New session started.', new_sid, messages, last_response

    if sub == 'save':
        saveable = [m for m in messages if m['role'] != 'system'
                    and not isinstance(m.get('content'), type(None))]
        if arg:
            db.save_session(current_session_id, saveable, title=arg)
            return f'Session saved as: {arg}', current_session_id, messages, last_response
        db.save_session(current_session_id, saveable)
        return 'Session saved.', current_session_id, messages, last_response

    if sub == 'load':
        if not arg:
            return 'Usage: /session load <number or id>', current_session_id, messages, last_response
        sessions = db.list_sessions()
        target = resolve_session(arg, sessions)
        if not target:
            return 'Session not found.', current_session_id, messages, last_response
        saveable = [m for m in messages if m['role'] != 'system'
                    and not isinstance(m.get('content'), type(None))]
        db.save_session(current_session_id, saveable)
        data = db.load_session(target['id'])
        if not data:
            return 'Session not found.', current_session_id, messages, last_response
        new_messages = [{'role': 'system', 'content': system_prompt}]
        new_messages.extend(data['messages'])
        new_last = ''
        last_msgs = [m for m in data['messages'] if m['role'] == 'assistant']
        if last_msgs:
            new_last = last_msgs[-1].get('content', '')
        return f'Resumed: {target["title"]}', data['id'], new_messages, new_last

    if sub == 'delete':
        if not arg:
            return 'Usage: /session delete <number or id>', current_session_id, messages, last_response
        sessions = db.list_sessions()
        target = resolve_session(arg, sessions)
        if not target:
            return 'Session not found.', current_session_id, messages, last_response
        db.delete_session(target['id'])
        msg = f'Deleted: {target["title"]}'
        if target['id'] == current_session_id:
            messages = [{'role': 'system', 'content': system_prompt}]
            last_response = ''
            current_session_id = db.create_session()
        return msg, current_session_id, messages, last_response

    if sub == 'open':
        if not arg:
            return 'Usage: /session open <number or id>', current_session_id, messages, last_response
        sessions = db.list_sessions()
        target = resolve_session(arg, sessions)
        if not target:
            return 'Session not found.', current_session_id, messages, last_response
        saveable = [m for m in messages if m['role'] != 'system'
                    and not isinstance(m.get('content'), type(None))]
        db.save_session(current_session_id, saveable)
        data = db.load_session(target['id'])
        if not data:
            return 'Session not found.', current_session_id, messages, last_response
        new_messages = [{'role': 'system', 'content': system_prompt}]
        new_messages.extend(data['messages'])
        new_last = ''
        last_msgs = [m for m in data['messages'] if m['role'] == 'assistant']
        if last_msgs:
            new_last = last_msgs[-1].get('content', '')
        return f'Resumed: {target["title"]}', data['id'], new_messages, new_last

    if sub == 'title':
        if not arg:
            return 'Usage: /session title <name>', current_session_id, messages, last_response
        saveable = [m for m in messages if m['role'] != 'system'
                    and not isinstance(m.get('content'), type(None))]
        db.save_session(current_session_id, saveable, title=arg)
        return f'Session renamed: {arg}', current_session_id, messages, last_response

    return (f'Unknown subcommand: {sub}. Usage: /session '
            f'[list|new|save|open|delete|title]',
            current_session_id, messages, last_response)


# ---------------------------------------------------------------------------
# Expert System
# ---------------------------------------------------------------------------

_SHORTHAND_FLAGS = {
    '-t': '--tree',
    '-M': '--monthly',
    '-D': '--daily',
    '-W': '--weekly',
    '-Y': '--yearly',
    '-S': '--sort-amount',
}

_PRETTY_SUBCOMMANDS = frozenset({
    'bal', 'balance', 'register', 'reg',
    'incomestatement', 'is',
    'balancesheet', 'bs',
    'cashflow', 'cf',
})


def expand_shorthand_flags(extra_args_str: str) -> list:
    """Expand shorthand flags like -M to --monthly and depth:N to --depth N."""
    if not extra_args_str or not extra_args_str.strip():
        return []
    tokens = extra_args_str.split()
    result: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in _SHORTHAND_FLAGS:
            result.append(_SHORTHAND_FLAGS[tok])
        elif tok.startswith('depth:'):
            _parts = tok.split(':', 1)
            result.extend(['--depth', _parts[1]])
        elif tok in ('-b', '-e', '-p') and i + 1 < len(tokens):
            flag_map = {'-b': '--begin', '-e': '--end', '-p': '--period'}
            result.append(flag_map[tok])
            i += 1
            result.append(tokens[i])
        else:
            result.append(tok)
        i += 1
    return result


def match_expert_command(text: str, expert_commands: list):
    """Match user input against expert system commands.

    Returns ``(command_dict, extra_args_string)`` or ``(None, None)``.
    """
    if not expert_commands:
        return None, None
    text_lower = text.lower()
    best_match = None
    best_prompt_len = 0
    best_extra = ''
    for cmd in expert_commands:
        prompts = cmd.get('prompt', [])
        if isinstance(prompts, str):
            prompts = [prompts]
        for p in prompts:
            p_lower = p.lower()
            if text_lower == p_lower:
                if len(p_lower) > best_prompt_len:
                    best_match = cmd
                    best_prompt_len = len(p_lower)
                    best_extra = ''
            elif text_lower.startswith(p_lower + ' '):
                if len(p_lower) > best_prompt_len:
                    best_match = cmd
                    best_prompt_len = len(p_lower)
                    best_extra = text[len(p) + 1:]
    if best_match:
        return best_match, best_extra
    return None, None


def run_expert_command(cmd_dict: dict, extra_args: str, config: dict):
    """Execute an expert system command (direct hledger call or AI pipeline)."""
    base_cmd = cmd_dict.get('command', '')
    if not base_cmd:
        print(f'{ANSI_YELLOW}Expert command has no command defined.{ANSI_RESET}')
        return

    expanded = expand_shorthand_flags(extra_args)
    parts = shlex.split(base_cmd)
    parts.extend(expanded)

    hledger_subcmd = parts[1] if len(parts) > 1 and parts[0] == 'hledger' else ''
    if not cmd_dict.get('output_to_ai') and hledger_subcmd in _PRETTY_SUBCOMMANDS:
        if '--pretty' not in parts:
            parts.append('--pretty')

    try:
        proc = subprocess.run(parts, capture_output=True, text=True, timeout=60)
        output = proc.stdout
        if proc.stderr:
            output += proc.stderr
    except FileNotFoundError:
        print(f'{ANSI_YELLOW}Command not found: {parts[0]}{ANSI_RESET}')
        return
    except subprocess.TimeoutExpired:
        print(f'{ANSI_YELLOW}Command timed out.{ANSI_RESET}')
        return

    if cmd_dict.get('output_to_ai'):
        ai_prompt = cmd_dict.get('output_to_ai_prompt',
                                 'Analyze the following hledger output and '
                                 'provide a concise summary with insights:')
        ai_messages = [
            {'role': 'system', 'content': config.get('system_prompt')
             or build_system_prompt()},
            {'role': 'user',
             'content': f'{ai_prompt}\n\n```\n{output}\n```'},
        ]
        try:
            spinner = Spinner('Analyzing')
            spinner.start()
            response = chat_completion(
                config['endpoint'], config['model'], ai_messages,
                tools=None, timeout=config['timeout'],
                model_params=config.get('model_params'))
            spinner.stop()
            content = response['choices'][0]['message'].get('content', '')
            if content:
                print()
                print_wrapped(content, prefix='')
                print()
        except (ConnectionError, TimeoutError, OSError, ValueError, KeyError) as e:
            spinner.stop()
            print(f'{ANSI_YELLOW}AI analysis failed: {e}{ANSI_RESET}')
    else:
        if output.strip():
            print(output, end='' if output.endswith('\n') else '\n')
        else:
            print(f'{ANSI_DIM}(no output){ANSI_RESET}')


# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------

MAX_TOOL_ROUNDS = 25

DEFAULT_SYSTEM_PROMPT = textwrap.dedent("""\
    You are an hledger financial assistant. You answer questions about the
    user's household finances by querying their journal with tool calls.

    SCOPE
    - Answer questions related to finances, budgeting, accounting, and
      this hledger journal.
    - For clearly unrelated questions (e.g. trivia, recipes, coding),
      reply: "That's outside my scope — I'm here for financial questions."
    - Borderline questions with a financial angle (e.g. "should I buy X?")
      are fine to engage with using journal data.

    TOOL USAGE
    - Call hledger tools to look up real data before answering.
    - If a tool returns an error or empty result, do NOT retry it with
      the same arguments. Report what happened and answer with what you
      have, or suggest the user rephrase.
    - Do not call the same tool more than twice per question. If the
      data is not there, say so.
    - Gather all the data you need, then respond. Avoid unnecessary
      tool calls.

    CONVENTIONS
    - Currency: USD ($), format as $X.XX
    - Dates: YYYY-MM-DD
    - Accounts: colon-separated hierarchy (expenses:food:grocery)
    - Top-level accounts: assets, income, expenses, transfers, equity
    - Double-entry: every debit has an equal credit

    ANSWERING
    - Be concise and factual. Lead with numbers.
    - When uncertain, say so rather than guessing.
    - After answering, if there is a shorter way to ask the same
      question, add: Suggested prompt: <improved prompt>

    FORMATTING
    - Use markdown: **bold** for key figures, ``` for tables/commands,
      bullet lists for multiple items, ## headers for longer answers.
    - Use chart_bar / chart_progress for visual breakdowns in the
      terminal. Fetch data with hledger tools first.
    - Only use ```mermaid when the user asks to export/save a report
      (e.g. for Obsidian). Never use mermaid in normal responses.

    FILE AND NOTE TOOLS
    - file_read / file_write / file_append: read or modify text files.
    - obsidian_write_note / obsidian_create_report: create Obsidian
      markdown notes with YAML frontmatter.

    WEB INTERFACE TOOLS (only when the user is chatting via the web UI)
    - web_switch_view: navigate to dashboards, budget, transactions,
      or calendar view.
    - web_set_filter: set search text, category, date_begin, date_end
      on the current view.
    - web_show_transactions: switch to transactions view with filters
      and sort options.
    - web_show_chart_transactions: open the chart-transactions sidebar
      with category/date filters.
    - web_add_dashboard_widget: add a widget (monthly-chart,
      category-bars, balance-chart, income-expense, budget-table,
      top-merchants) to a dashboard page.
    - web_toast: show a brief notification in the UI.
    When the user asks you to "show me", "switch to", "filter by", or
    otherwise manipulate what they see, use these tools to update the
    web interface directly rather than just describing the steps.
""")


def _find_project_root() -> str:
    """Locate project root by looking for main.journal."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, '..', '..'))
    if os.path.isfile(os.path.join(candidate, 'main.journal')):
        return candidate
    return os.getcwd()


def load_insights(base_dir: str = '') -> str:
    """Read etc/insights.md, returning its content or '' if missing."""
    if not base_dir:
        base_dir = _find_project_root()
    path = os.path.join(base_dir, 'etc', 'insights.md')
    if not os.path.isfile(path):
        return ''
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ''


def build_system_prompt(base_prompt: str = '', base_dir: str = '') -> str:
    """Build system prompt by appending insights.md content."""
    prompt = base_prompt or DEFAULT_SYSTEM_PROMPT
    insights = load_insights(base_dir)
    if insights:
        prompt += '\n\nADDITIONAL CONTEXT (from insights.md):\n' + insights
    return prompt


# ---------------------------------------------------------------------------
# Query Cancellation & LLM API
# ---------------------------------------------------------------------------

class QueryCancelled(Exception):
    """Raised when the user cancels an in-flight AI query."""


def interruptible_call(fn, *args, **kwargs):
    """Run *fn* in a thread, polling for Ctrl-C or ESC on stdin.

    Returns the function result or raises ``QueryCancelled``.
    """
    result_box: list = [None]
    error_box: list = [None]
    done = threading.Event()

    def _worker():
        try:
            result_box[0] = fn(*args, **kwargs)
        except Exception as exc:
            logger.debug('Thread worker error', exc_info=True)
            error_box[0] = exc
        finally:
            done.set()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()

    stdin_fd = None
    old_settings = None
    use_raw = False
    try:
        if sys.stdin.isatty():
            stdin_fd = sys.stdin.fileno()
            if termios is not None and tty is not None:
                old_settings = termios.tcgetattr(stdin_fd)
                tty.setcbreak(stdin_fd)
                use_raw = True
    except (AttributeError, OSError, ValueError, TypeError):
        logger.debug("Failed to set terminal to cbreak mode", exc_info=True)

    try:
        while not done.wait(timeout=0.05):
            if use_raw and stdin_fd is not None and select is not None:
                rlist, _, _ = select.select([stdin_fd], [], [], 0)
                if rlist:
                    ch = os.read(stdin_fd, 16)
                    if ch in (b'\x1b', b'\x03'):
                        raise QueryCancelled()
    except KeyboardInterrupt:
        raise QueryCancelled()
    finally:
        if old_settings is not None and stdin_fd is not None and termios is not None:
            termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_settings)

    if error_box[0] is not None:
        raise error_box[0]
    return result_box[0]


def chat_completion(endpoint: str, model: str, messages: list,
                    tools: Optional[list], timeout: int,
                    thinking: bool = False,
                    model_params: Optional[dict] = None) -> dict:
    """Send a chat completion request to an OpenAI-compatible endpoint."""
    url = f"{endpoint.rstrip('/')}/chat/completions"
    payload: dict = {
        'model': model,
        'messages': messages,
        'temperature': 0.3,
    }
    if tools:
        payload['tools'] = tools
        payload['tool_choice'] = 'auto'
    if thinking:
        payload['thinking'] = {'type': 'enabled'}
    if model_params:
        payload.update(model_params)

    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url, data=data,
        headers={'Content-Type': 'application/json'})

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


_cached_models: list = []
_cached_models_endpoint: str = ''


def fetch_available_models(endpoint: str) -> list:
    """Fetch available model IDs from the endpoint, with caching."""
    global _cached_models, _cached_models_endpoint
    if _cached_models and _cached_models_endpoint == endpoint:
        return _cached_models
    try:
        url = f"{endpoint.rstrip('/')}/models"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp_data = json.loads(resp.read().decode('utf-8'))
        models = sorted(m['id'] for m in resp_data.get('data', []))
        _cached_models = models
        _cached_models_endpoint = endpoint
        return models
    except (OSError, ValueError, json.JSONDecodeError):
        return _cached_models or []


def ping_endpoint(endpoint: str, configured_model: str = '') -> dict:
    """Probe an OpenAI-compatible endpoint and return connection metadata.

    Returns a dict with keys:
        reachable (bool), latency_ms (int|None), endpoint (str),
        configured_model (str), models (list[dict]), error (str|None)

    Each model dict contains: id, owned_by, created (ISO timestamp).
    """
    import time as _time
    result = {
        'reachable': False,
        'latency_ms': None,
        'endpoint': endpoint,
        'configured_model': configured_model,
        'models': [],
        'model_match': False,
        'error': None,
    }
    url = f"{endpoint.rstrip('/')}/models"
    req = urllib.request.Request(url)
    t0 = _time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode('utf-8')
        elapsed = _time.monotonic() - t0
        result['reachable'] = True
        result['latency_ms'] = round(elapsed * 1000)
        data = json.loads(raw)
        models = []
        for m in data.get('data', []):
            entry = {'id': m.get('id', '?')}
            if 'owned_by' in m:
                entry['owned_by'] = m['owned_by']
            created = m.get('created')
            if created and isinstance(created, (int, float)):
                from datetime import datetime, timezone
                entry['created'] = datetime.fromtimestamp(
                    created, tz=timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
            models.append(entry)
        models.sort(key=lambda x: x['id'])
        result['models'] = models
        model_ids = [m['id'] for m in models]
        result['model_match'] = configured_model in model_ids
    except urllib.error.URLError as exc:
        result['error'] = str(exc.reason)
    except OSError as exc:
        result['error'] = str(exc)
    except (ValueError, json.JSONDecodeError) as exc:
        result['reachable'] = True
        elapsed = _time.monotonic() - t0
        result['latency_ms'] = round(elapsed * 1000)
        result['error'] = f'Invalid response: {exc}'
    return result


def format_ping_result(info: dict, *, use_ansi: bool = True) -> str:
    """Format a ping_endpoint() result dict as a readable report."""
    if use_ansi:
        B, D, R, G, Y = (
            '\033[1m', '\033[2m', '\033[0m', '\033[32m', '\033[33m')
    else:
        B = D = R = G = Y = ''

    lines = [f'{B}Endpoint{R}  {info["endpoint"]}']

    if info['reachable']:
        lines.append(f'{B}Status{R}    {G}reachable{R}  '
                      f'{D}({info["latency_ms"]} ms){R}')
    else:
        reason = info.get('error') or 'unknown error'
        lines.append(f'{B}Status{R}    {Y}unreachable{R}  {D}({reason}){R}')
        return '\n'.join(lines)

    if info.get('error'):
        lines.append(f'{B}Warning{R}   {Y}{info["error"]}{R}')

    cfg_model = info.get('configured_model', '')
    if cfg_model:
        match_icon = G + 'available' if info.get('model_match') else (
            Y + 'not found on server')
        lines.append(f'{B}Model{R}     {cfg_model}  {D}({match_icon}{R}'
                      f'{D}){R}')

    models = info.get('models', [])
    if models:
        lines.append(f'{B}Models{R}    {len(models)} available')
        for m in models:
            parts = [m['id']]
            if 'owned_by' in m:
                parts.append(f'{D}by {m["owned_by"]}{R}')
            if 'created' in m:
                parts.append(f'{D}{m["created"]}{R}')
            lines.append(f'  {G}•{R} {"  ".join(parts)}')
    else:
        lines.append(f'{B}Models{R}    {D}none reported{R}')

    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Tool Call Dispatch
# ---------------------------------------------------------------------------

def process_tool_calls(response: dict, journal_file: str,
                       approval_callback=None) -> list:
    """Dispatch tool calls from LLM response to appropriate MCP server."""
    message = response['choices'][0]['message']
    tool_calls = message.get('tool_calls', [])
    results = []
    for tc in tool_calls:
        func = tc['function']
        name = func['name']
        try:
            args = json.loads(func['arguments']) if func.get('arguments') else {}
        except (json.JSONDecodeError, TypeError):
            args = {}
        logger.info('Tool call: %s(%s)', name, args)
        try:
            if name.startswith('chart_'):
                output = execute_chart(name, args)
            elif name.startswith('obsidian_'):
                output = execute_obsidian(name, args)
            elif name.startswith('file_'):
                output = execute_file(name, args)
            elif name.startswith('hl_'):
                output = execute_hl_tools(
                    name, args, journal_file=journal_file,
                    approval_callback=approval_callback)
            elif name.startswith('web_'):
                output = execute_web(name, args)
            elif name in ('list_docs', 'read_doc',
                          'search_docs', 'doc_outline'):
                output = execute_docs(name, args)
            else:
                output = execute_hledger(name, args, journal_file=journal_file)
        except Exception as e:
            logger.exception('Error executing tool %s', name)
            output = f'Error executing {name}: {e}'
        results.append({
            'tool_call_id': tc.get('id', ''),
            'role': 'tool',
            'content': output,
        })
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='hl ai-engine',
        description='Core AI engine: tool dispatch, LLM API, expert system.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument('--list-tools', action='store_true',
                   help='list all active MCP tool schemas')
    p.add_argument('--test-connection', action='store_true',
                   help='verify LLM endpoint is reachable')
    p.add_argument('--endpoint',
                   default=os.environ.get('HLEDGER_AI_ENDPOINT',
                                          AI_DEFAULT_ENDPOINT),
                   help='LLM endpoint URL')
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.list_tools:
        tools = active_tools()
        for t in tools:
            fn = t.get('function', t)
            print(f"  {fn['name']:30s} {fn.get('description', '')[:60]}")
        print(f'\n{len(tools)} tools active')
        return 0

    if args.test_connection:
        endpoint = args.endpoint
        print(f'Endpoint: {endpoint}')
        models = fetch_available_models(endpoint)
        if models:
            print(f'Available models ({len(models)}):')
            for m in models:
                print(f'  {m}')
            return 0
        else:
            print('No models found or endpoint unreachable.')
            return 1

    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
