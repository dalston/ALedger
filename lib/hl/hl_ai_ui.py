#!/usr/bin/env python3
"""hl_ai_ui — AI assistant view mixin for hledger Categories UI.

Provides the AIMixin class containing the interactive AI chat view (backed by
an OpenAI-compatible API), the single-transaction AI category-suggestion
workflow, and the hledger tool-calling integration that lets the AI query the
journal autonomously.

Usage as library:
    from hl.hl_ai_ui import AIMixin

Usage from CLI:
    python -m hl.hl_ai_ui --help
    python -m hl.hl_ai_ui --verify
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import textwrap
import threading
import urllib.error
import urllib.request

__all__ = [
    "AIMixin",
]

logger = logging.getLogger(__name__)


# ── AIMixin ──────────────────────────────────────────────────────────────

class AIMixin:
    """Mixin providing AI assistant behaviour for CategoriesUI.

    Expects the host class to supply the following instance attributes:

        view, mode, root_file, all_accounts, _subcategorize_prefix,
        _ai_config, _ai_messages, _ai_chat_history, _ai_chat_input,
        _ai_chat_scroll, _ai_chat_thread, _ai_chat_pending,
        _ai_thread, _ai_cancel, _ai_suggestion, _ai_error,

    and methods:

        _set_status(), _set_processing(), _clear_processing(),
        _get_action_targets(), _get_tree_txn_targets(),
    """

    # -- Tool definitions for function-calling AI ----------------------------

    _AI_TOOLS = [
        {
            'type': 'function',
            'function': {
                'name': 'hledger_balance',
                'description': 'Show account balances or balance changes.',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'query': {'type': 'string', 'description': 'Account pattern or query'},
                        'period': {'type': 'string', 'description': 'Time period (e.g. "monthly", "this month")'},
                        'monthly': {'type': 'boolean'},
                        'tree': {'type': 'boolean'},
                        'flat': {'type': 'boolean'},
                        'depth': {'type': 'integer'},
                        'budget': {'type': 'boolean'},
                        'begin': {'type': 'string'},
                        'end': {'type': 'string'},
                    },
                    'required': [],
                },
            },
        },
        {
            'type': 'function',
            'function': {
                'name': 'hledger_register',
                'description': 'Show postings with running totals.',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'query': {'type': 'string'},
                        'period': {'type': 'string'},
                        'monthly': {'type': 'boolean'},
                        'begin': {'type': 'string'},
                        'end': {'type': 'string'},
                        'depth': {'type': 'integer'},
                    },
                    'required': [],
                },
            },
        },
        {
            'type': 'function',
            'function': {
                'name': 'hledger_incomestatement',
                'description': 'Show income statement (revenues and expenses).',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'query': {'type': 'string'},
                        'period': {'type': 'string'},
                        'monthly': {'type': 'boolean'},
                        'depth': {'type': 'integer'},
                        'tree': {'type': 'boolean'},
                        'flat': {'type': 'boolean'},
                    },
                    'required': [],
                },
            },
        },
        {
            'type': 'function',
            'function': {
                'name': 'hledger_balancesheet',
                'description': 'Show balance sheet (assets and liabilities).',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'period': {'type': 'string'},
                        'monthly': {'type': 'boolean'},
                        'depth': {'type': 'integer'},
                        'tree': {'type': 'boolean'},
                    },
                    'required': [],
                },
            },
        },
        {
            'type': 'function',
            'function': {
                'name': 'hledger_accounts',
                'description': 'List account names.',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'query': {'type': 'string'},
                        'depth': {'type': 'integer'},
                        'tree': {'type': 'boolean'},
                    },
                    'required': [],
                },
            },
        },
        {
            'type': 'function',
            'function': {
                'name': 'hledger_print',
                'description': 'Print full journal entries matching a query.',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'query': {'type': 'string'},
                        'begin': {'type': 'string'},
                        'end': {'type': 'string'},
                    },
                    'required': [],
                },
            },
        },
        {
            'type': 'function',
            'function': {
                'name': 'hledger_stats',
                'description': 'Show journal statistics.',
                'parameters': {'type': 'object', 'properties': {}, 'required': []},
            },
        },
    ]

    _AI_SYSTEM_PROMPT = (
        "You are an expert accounting assistant for a household using hledger. "
        "You have access to hledger tools to query the journal. "
        "Currency is USD ($). Accounts use colon-separated hierarchy (e.g. expenses:food:grocery). "
        "Be concise and factual. Use the tools to look up real data before answering."
    )

    # -- AI chat view --------------------------------------------------------

    def _open_ai_view(self):
        from hl.hl_curses_ui import VIEW_AI, MODE_NORMAL, LineEditor
        self.view = VIEW_AI
        self.mode = MODE_NORMAL
        if not self._ai_chat_input:
            self._ai_chat_input = LineEditor()
        if not self._ai_messages:
            sys_prompt = self._ai_config.get('system_prompt', '') or self._AI_SYSTEM_PROMPT
            self._ai_messages = [{'role': 'system', 'content': sys_prompt}]
            self._ai_chat_history = [
                ('system', 'AI Assistant ready. Type a question about your finances.'),
            ]

    def _handle_ai_key(self, key, stdscr) -> bool:
        import curses as _curses
        from hl.hl_curses_ui import VIEW_STARTUP, LineEditor

        if self._ai_chat_thread and self._ai_chat_thread.is_alive():
            return True

        if key == ord('q') and not self._ai_chat_input.text:
            self.view = VIEW_STARTUP
            return True

        if key == ord('\n') or key == _curses.KEY_ENTER:
            text = self._ai_chat_input.text.strip()
            if text:
                self._ai_chat_input = LineEditor()
                if text.lower() == 'clear':
                    self._ai_messages = [self._ai_messages[0]]
                    self._ai_chat_history = [
                        ('system', 'Conversation cleared.'),
                    ]
                    self._ai_chat_scroll = 0
                    return True
                self._ai_chat_history.append(('user', text))
                self._ai_messages.append({'role': 'user', 'content': text})
                self._ai_chat_pending = 'Thinking...'
                self._ai_chat_scroll = 999999
                self._ai_chat_thread = threading.Thread(
                    target=self._ai_chat_worker, daemon=True)
                self._ai_chat_thread.start()
            return True

        if key == _curses.KEY_UP or key == 16:
            if self._ai_chat_scroll > 0:
                self._ai_chat_scroll -= 1
            return True
        if key == _curses.KEY_DOWN or key == 14:
            self._ai_chat_scroll += 1
            return True
        if key == _curses.KEY_PPAGE or key == ord('K'):
            self._ai_chat_scroll = max(0, self._ai_chat_scroll - 10)
            return True
        if key == _curses.KEY_NPAGE or key == ord('J'):
            self._ai_chat_scroll += 10
            return True
        if key == ord('g') or key == _curses.KEY_HOME:
            self._ai_chat_scroll = 0
            return True
        if key == ord('G') or key == _curses.KEY_END:
            self._ai_chat_scroll = 999999
            return True

        if key == 27:
            return True

        self._ai_chat_input.handle_key(key)
        return True

    # -- AI chat background worker -------------------------------------------

    def _ai_chat_worker(self):
        from hl.hl_config import AI_DEFAULT_ENDPOINT, AI_DEFAULT_MODEL

        try:
            endpoint = self._ai_config.get('endpoint', AI_DEFAULT_ENDPOINT)
            model = self._ai_config.get('model', AI_DEFAULT_MODEL)
            timeout = self._ai_config.get('timeout', 30)

            max_rounds = 5
            for _ in range(max_rounds):
                url = f"{endpoint.rstrip('/')}/chat/completions"
                payload = json.dumps({
                    'model': model,
                    'messages': self._ai_messages,
                    'tools': self._AI_TOOLS,
                    'tool_choice': 'auto',
                    'temperature': 0.3,
                }).encode('utf-8')
                req = urllib.request.Request(
                    url, data=payload,
                    headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode('utf-8'))

                message = body['choices'][0]['message']
                tool_calls = message.get('tool_calls', [])

                if tool_calls:
                    self._ai_messages.append(message)
                    for tc in tool_calls:
                        func = tc['function']
                        name = func['name']
                        try:
                            args = json.loads(func.get('arguments', '{}'))
                        except (json.JSONDecodeError, TypeError):
                            args = {}
                        self._ai_chat_pending = f'Running {name}...'
                        self._ai_chat_history.append(
                            ('tool', f'[{name}({self._fmt_tool_args(args)})]'))
                        output = self._exec_hledger_tool(name, args)
                        self._ai_messages.append({
                            'tool_call_id': tc['id'],
                            'role': 'tool',
                            'content': output,
                        })
                    continue

                content = message.get('content', '').strip()
                if content:
                    self._ai_messages.append(
                        {'role': 'assistant', 'content': content})
                    self._ai_chat_history.append(('assistant', content))
                self._ai_chat_pending = ''
                self._ai_chat_scroll = 999999
                break

        except (OSError, urllib.error.URLError) as e:
            self._ai_chat_history.append(
                ('error', f'Connection error: {e}'))
            self._ai_chat_pending = ''
            logger.warning('AI chat error: %s', e)
        except (KeyError, ValueError, json.JSONDecodeError) as e:
            self._ai_chat_history.append(
                ('error', f'Response error: {e}'))
            self._ai_chat_pending = ''
            logger.warning('AI chat parse error: %s', e)

    # -- hledger tool execution ----------------------------------------------

    def _exec_hledger_tool(self, name: str, args: dict) -> str:
        import shlex as _shlex

        cmd_map = {
            'hledger_accounts': 'accounts',
            'hledger_balance': 'balance',
            'hledger_register': 'register',
            'hledger_incomestatement': 'incomestatement',
            'hledger_balancesheet': 'balancesheet',
            'hledger_cashflow': 'cashflow',
            'hledger_print': 'print',
            'hledger_stats': 'stats',
        }
        subcmd = cmd_map.get(name)
        if not subcmd:
            return f'Unknown tool: {name}'

        cmd = ['hledger', '-f', self.root_file, subcmd]
        flag_map = {
            'monthly': '--monthly', 'weekly': '--weekly',
            'yearly': '--yearly', 'tree': '--tree',
            'flat': '--flat', 'budget': '--budget',
        }
        for key, flag in flag_map.items():
            if args.get(key):
                cmd.append(flag)
        if 'depth' in args:
            cmd.extend(['--depth', str(args['depth'])])
        if 'begin' in args:
            cmd.extend(['-b', args['begin']])
        if 'end' in args:
            cmd.extend(['-e', args['end']])
        if 'period' in args:
            cmd.extend(['-p', args['period']])
        if 'query' in args and args['query']:
            cmd.extend(_shlex.split(args['query']))

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60)
            output = result.stdout
            if result.returncode != 0 and result.stderr:
                output += '\n' + result.stderr
            if not output.strip():
                output = '(no output)'
            if len(output) > 8000:
                output = output[:8000] + '\n... (truncated)'
            return output.strip()
        except subprocess.TimeoutExpired:
            return 'Error: timed out'
        except FileNotFoundError:
            return 'Error: hledger not found'
        except OSError as e:
            return f'Error: {e}'

    @staticmethod
    def _fmt_tool_args(args: dict) -> str:
        if not args:
            return ''
        parts = []
        for k, v in args.items():
            if isinstance(v, bool) and v:
                parts.append(k)
            elif isinstance(v, str):
                parts.append(f'{k}="{v}"')
            elif not isinstance(v, bool):
                parts.append(f'{k}={v}')
        return ', '.join(parts)

    # -- AI chat drawing -----------------------------------------------------

    def _draw_ai(self, stdscr, h: int, w: int):
        import curses as _curses
        from hl.hl_curses_ui import (
            COLOR_GREEN, COLOR_CYAN, COLOR_RED,
            safe_addstr,
        )
        from hl.hl_config import AI_DEFAULT_MODEL

        title = ' AI Assistant'
        model = self._ai_config.get('model', AI_DEFAULT_MODEL)
        title_right = f'{model} '
        safe_addstr(stdscr, 0, 0, title.ljust(w), _curses.A_REVERSE)
        safe_addstr(stdscr, 0, w - len(title_right) - 1, title_right,
                    _curses.A_REVERSE | _curses.A_DIM)

        input_h = 1
        chat_top = 1
        chat_h = h - 3 - input_h

        lines = []
        for role, text in self._ai_chat_history:
            if role == 'user':
                prefix = 'you> '
                attr = _curses.A_BOLD | _curses.color_pair(COLOR_GREEN)
            elif role == 'assistant':
                prefix = 'ai>  '
                attr = _curses.color_pair(COLOR_CYAN)
            elif role == 'tool':
                prefix = '     '
                attr = _curses.A_DIM
            elif role == 'error':
                prefix = '  !  '
                attr = _curses.color_pair(COLOR_RED)
            else:
                prefix = '     '
                attr = _curses.A_DIM

            text_w = w - len(prefix) - 1
            if text_w < 10:
                text_w = 10
            for line in text.split('\n'):
                while len(line) > text_w:
                    lines.append((prefix, line[:text_w], attr))
                    line = line[text_w:]
                    prefix = '     '
                lines.append((prefix, line, attr))
            lines.append(('', '', _curses.A_NORMAL))

        if self._ai_chat_pending:
            lines.append(('     ', self._ai_chat_pending,
                          _curses.A_DIM | _curses.A_BOLD))

        total_lines = len(lines)
        if self._ai_chat_scroll > max(0, total_lines - chat_h):
            self._ai_chat_scroll = max(0, total_lines - chat_h)

        scroll = self._ai_chat_scroll
        for i in range(chat_h):
            idx = scroll + i
            row = chat_top + i
            if idx < total_lines:
                prefix, text, attr = lines[idx]
                safe_addstr(stdscr, row, 0, prefix, attr)
                safe_addstr(stdscr, row, len(prefix), text[:w - len(prefix)], attr)

        sep_y = h - 2 - input_h
        safe_addstr(stdscr, sep_y, 0, '\u2500' * w, _curses.A_DIM)

        prompt = '> '
        input_y = h - 1 - input_h
        text = self._ai_chat_input.text if self._ai_chat_input else ''
        safe_addstr(stdscr, input_y, 0, prompt,
                    _curses.A_BOLD | _curses.color_pair(COLOR_CYAN))
        safe_addstr(stdscr, input_y, len(prompt), text[:w - len(prompt) - 1],
                    _curses.A_NORMAL)

        busy = self._ai_chat_thread and self._ai_chat_thread.is_alive()
        if busy:
            hint = ' [waiting...] '
        else:
            hint = ' q:back  Enter:send  "clear":reset '
        safe_addstr(stdscr, h - 1, 0, hint.ljust(w)[:w], _curses.A_REVERSE)

        if not busy:
            try:
                cx = len(prompt) + (self._ai_chat_input.cursor if self._ai_chat_input else 0)
                if cx < w:
                    _curses.curs_set(1)
                    stdscr.move(input_y, cx)
            except _curses.error:
                pass

    # -- AI category suggestion ----------------------------------------------

    def _request_ai_suggestion(self):
        from hl.hl_curses_ui import VIEW_TREE_TRANSACTIONS
        from hl.hl_config import AI_DEFAULT_ENDPOINT, AI_DEFAULT_MODEL

        if self._ai_thread and self._ai_thread.is_alive():
            return
        self._ai_cancel.clear()
        self._ai_suggestion = None
        self._ai_error = None
        self._set_processing('AI thinking...')

        if self.view == VIEW_TREE_TRANSACTIONS:
            targets = self._get_tree_txn_targets()
        else:
            targets = self._get_action_targets()
        if not targets:
            self._ai_error = 'No transaction selected'
            return

        txn = targets[0]
        if self._subcategorize_prefix:
            accounts = [a for a in self.all_accounts
                        if a.startswith(self._subcategorize_prefix + ':')]
        else:
            accounts = self.all_accounts
        prompt = self._build_ai_prompt(txn, accounts)

        self._ai_thread = threading.Thread(
            target=self._ai_worker, args=(prompt,), daemon=True)
        self._ai_thread.start()

    def _build_ai_prompt(self, txn, accounts: list) -> str:
        acct_list = '\n'.join(accounts[:200])
        return (
            "You are an expert bookkeeper using hledger (plain-text accounting). "
            "Given the following transaction, suggest the single best expense category "
            "from the list of known accounts. Reply with ONLY the account name, nothing else.\n\n"
            f"Transaction:\n"
            f"  Date: {txn.date}\n"
            f"  Description: {txn.description}\n"
            f"  Amount: {txn.amount}\n"
            f"  Current category: {txn.category}\n\n"
            f"Known accounts:\n{acct_list}\n\n"
            "Respond with only the account name (e.g. expenses:food:grocery)."
        )

    def _ai_worker(self, prompt: str):
        from hl.hl_config import AI_DEFAULT_ENDPOINT, AI_DEFAULT_MODEL

        try:
            endpoint = self._ai_config.get('endpoint', AI_DEFAULT_ENDPOINT)
            model = self._ai_config.get('model', AI_DEFAULT_MODEL)
            timeout = self._ai_config.get('timeout', 30)
            url = f"{endpoint.rstrip('/')}/chat/completions"
            payload = json.dumps({
                'model': model,
                'messages': [{'role': 'user', 'content': prompt}],
                'temperature': 0.1,
                'max_tokens': 100,
            }).encode('utf-8')
            req = urllib.request.Request(
                url, data=payload,
                headers={'Content-Type': 'application/json'})
            if self._ai_cancel.is_set():
                return
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode('utf-8'))
            if self._ai_cancel.is_set():
                return
            suggestion = body['choices'][0]['message']['content'].strip()
            suggestion = suggestion.strip('`"\' \n')
            self._ai_suggestion = suggestion
        except (OSError, urllib.error.URLError, ValueError, KeyError) as e:
            if not self._ai_cancel.is_set():
                logger.warning('AI request failed: %s', e)
                self._ai_error = str(e)

    def _cancel_ai(self):
        self._ai_cancel.set()
        self._ai_suggestion = None
        self._ai_error = None
        self._clear_processing()


# ── CLI entry point ──────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_ai_ui",
        description="AI assistant view mixin for hledger Categories UI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              python -m hl.hl_ai_ui --verify
              python -m hl.hl_ai_ui --methods

            This module provides the AIMixin class used by the Categories UI
            orchestrator. It is not normally run standalone — the --verify flag
            confirms that the module loads correctly and all expected methods
            are present.
        """),
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="verify the module loads and list all mixin methods",
    )
    parser.add_argument(
        "--methods", action="store_true",
        help="list all public methods provided by AIMixin",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="enable debug logging",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if args.methods or args.verify:
        methods = sorted(
            name for name in dir(AIMixin)
            if not name.startswith('__')
        )
        print(f"AIMixin: {len(methods)} methods")
        for m in methods:
            print(f"  {m}")
        if args.verify:
            expected = {
                '_AI_TOOLS', '_AI_SYSTEM_PROMPT',
                '_open_ai_view', '_handle_ai_key',
                '_ai_chat_worker', '_exec_hledger_tool', '_fmt_tool_args',
                '_draw_ai',
                '_request_ai_suggestion', '_build_ai_prompt',
                '_ai_worker', '_cancel_ai',
            }
            present = set(methods)
            missing = expected - present
            if missing:
                print(f"\nMISSING methods: {', '.join(sorted(missing))}")
                return 1
            print("\nAll expected methods present.")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
