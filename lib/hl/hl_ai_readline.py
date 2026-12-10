"""Readline-based interactive chat and single-query modes for hl-ai.

Provides ``run_chat(config)`` for the interactive readline loop and
``run_single_query(config, query)`` for one-shot CLI queries.

Usage (standalone)::

    python -m hl.hl_ai_readline --help

As library::

    from hl.hl_ai_readline import run_chat, run_single_query
"""
from __future__ import annotations

import argparse
import glob as _glob_mod
import json
import logging
import os
import readline
import sys
import time
import urllib.error
from typing import Optional

from hl.hl_ai_config import persist_config, persist_expert_command
from hl.hl_ai_session import SessionDB
from hl.hl_ai_markdown import (
    ANSI_BOLD, ANSI_DIM, ANSI_RESET, ANSI_YELLOW, ANSI_GREEN, ANSI_CYAN,
    ANSI_BLUE,
    detect_terminal_bg, Spinner,
    print_wrapped, print_status, format_elapsed,
)
from hl.hl_ai_engine import (
    MCP_SERVERS, _mcp_state, active_tools, parse_slash_command,
    handle_mcp_command, handle_session_command,
    match_expert_command, run_expert_command,
    DEFAULT_SYSTEM_PROMPT, build_system_prompt, MAX_TOOL_ROUNDS,
    QueryCancelled, interruptible_call,
    chat_completion, process_tool_calls, fetch_available_models,
    ping_endpoint, format_ping_result,
)
from hl.hl_ai_commands import (
    PALETTE_COMMANDS, SET_SUBCOMMANDS, MCP_SUBCOMMANDS, SESSION_SUBCOMMANDS,
    HELP_COMMANDS, HELP_TOPICS, HELP_COMPLETIONS, HELP_TOPIC_NAMES,
    HELP_COMMAND_NAMES, SHORTCUT_CATEGORIES, SLASH_COMMANDS,
    resolve_command_prefix, categorize_expert_cmd, format_shortcut_help,
    format_args, format_tool_output,
)

__all__ = [
    'show_help', 'show_command_help', 'show_topic_help',
    'show_help_overview', 'run_chat', 'run_single_query', 'main',
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Verbose logging (readline/single-query only)
# ---------------------------------------------------------------------------

def _verbose_log(message: str, file=None):
    """Print a [verbose] prefixed message in dim blue."""
    out = file or sys.stdout
    print(f'{ANSI_DIM}{ANSI_BLUE}[verbose] {message}{ANSI_RESET}', file=out)


# ---------------------------------------------------------------------------
# Help display
# ---------------------------------------------------------------------------

def show_command_help(name: str):
    """Print detailed help for a single command."""
    entry = HELP_COMMANDS[name]
    print(f'\n{ANSI_BOLD}Usage:{ANSI_RESET}  {ANSI_GREEN}'
          f'{entry["usage"]}{ANSI_RESET}')
    print(f'{ANSI_BOLD}       {ANSI_RESET}  {entry["summary"]}')
    print()
    for line in entry['body'].split('\n'):
        if line.startswith('  '):
            print(f'  {ANSI_DIM}{line.strip()}{ANSI_RESET}')
        elif line.endswith(':'):
            print(f'{ANSI_BOLD}{line}{ANSI_RESET}')
        elif line == '':
            print()
        else:
            print(f'  {line}')
    print()


def show_topic_help(name: str):
    """Print introductory help for a topic."""
    entry = HELP_TOPICS[name]
    print(f'\n{ANSI_BOLD}{entry["title"]}{ANSI_RESET}')
    print()
    for line in entry['body'].split('\n'):
        if line.startswith('  '):
            print(f'  {ANSI_DIM}{line.strip()}{ANSI_RESET}')
        elif line.endswith(':'):
            print(f'{ANSI_BOLD}{line}{ANSI_RESET}')
        elif line == '':
            print()
        else:
            print(f'  {line}')
    print()


def show_help_overview(config: Optional[dict] = None):
    """Print the help table of contents."""
    print(f'\n{ANSI_BOLD}hledger-ai{ANSI_RESET} \u2014 '
          f'AI-powered accounting assistant\n')
    print(f'Type a question in natural language to query your journal,')
    print(f'or use the commands below. Use {ANSI_GREEN}/help <command>'
          f'{ANSI_RESET} for details.\n')

    print(f'{ANSI_BOLD}Session commands:{ANSI_RESET}')
    for cmd_name in ('session', 'sessions', 'new', 'open',
                     'save', 'title', 'delete'):
        e = HELP_COMMANDS[cmd_name]
        print(f'  {ANSI_GREEN}{"/" + cmd_name:12s}{ANSI_RESET} {e["summary"]}')

    print(f'\n{ANSI_BOLD}Settings & tools:{ANSI_RESET}')
    for cmd_name in ('set', 'think', 'mcp', 'ping', 'export', 'clear'):
        e = HELP_COMMANDS[cmd_name]
        print(f'  {ANSI_GREEN}{"/" + cmd_name:12s}{ANSI_RESET} {e["summary"]}')

    print(f'\n{ANSI_BOLD}Other:{ANSI_RESET}')
    for cmd_name in ('help', 'quit'):
        e = HELP_COMMANDS[cmd_name]
        print(f'  {ANSI_GREEN}{"/" + cmd_name:12s}{ANSI_RESET} {e["summary"]}')

    expert_cmds = (config or {}).get('expert_commands', [])
    if expert_cmds:
        print(f'\n{ANSI_BOLD}Expert commands:{ANSI_RESET}')
        for ec in expert_cmds:
            prompts = ec.get('prompt', [])
            if isinstance(prompts, str):
                prompts = [prompts]
            label = prompts[0] if prompts else '?'
            desc = ec.get('description', ec.get('command', ''))
            aliases = ''
            if len(prompts) > 1:
                aliases = (f' {ANSI_DIM}(also: '
                           f'{", ".join(prompts[1:])}){ANSI_RESET}')
            print(f'  {ANSI_CYAN}{label:12s}{ANSI_RESET} {desc}{aliases}')

    print(f'\n{ANSI_BOLD}Help topics:{ANSI_RESET}  '
          f'type {ANSI_GREEN}/help <topic>{ANSI_RESET} for more')
    for tname in HELP_TOPIC_NAMES:
        t = HELP_TOPICS[tname]
        print(f'  {ANSI_CYAN}{tname:16s}{ANSI_RESET} {t["title"]}')
    print()


def show_help(topic: str = '', config: Optional[dict] = None):
    """Dispatch help: overview, command help, or topic help."""
    key = topic.lower().lstrip('/')

    if key and key in HELP_TOPICS:
        entry = HELP_TOPICS[key]
        if entry.get('body') is None:
            text = format_shortcut_help(
                config.get('expert_commands', []) if config else [])
            for line in text.split('\n'):
                if line == '':
                    print()
                else:
                    print(f'  {line}')
            print()
        else:
            show_topic_help(key)
        return
    if key and key in HELP_COMMANDS:
        show_command_help(key)
        return
    if key:
        print(f'\n{ANSI_YELLOW}Unknown help topic: {topic}{ANSI_RESET}')
        print(f'{ANSI_DIM}Available commands: '
              f'{", ".join(HELP_COMMAND_NAMES)}{ANSI_RESET}')
        print(f'{ANSI_DIM}Available topics:   '
              f'{", ".join(HELP_TOPIC_NAMES)}{ANSI_RESET}\n')
        return

    show_help_overview(config)


# ---------------------------------------------------------------------------
# Interactive readline chat
# ---------------------------------------------------------------------------

def run_chat(config: dict):
    """Full readline-based interactive chat loop."""
    detect_terminal_bg()
    endpoint = config['endpoint']
    model = config['model']
    timeout = config['timeout']
    journal_file = config['journal_file']
    input_mode = config.get('input_mode', 'emacs')
    thinking = config.get('thinking', False)
    verbose = config.get('verbose', False)
    log_file = config.get('log_file', '')
    config_path = config.get('config_path', '')

    system_prompt = config.get('system_prompt') or build_system_prompt()

    db = SessionDB(config['db_path'], config['db_max_size'])
    current_session_id = None

    readline.parse_and_bind(f'set editing-mode {input_mode}')
    readline.parse_and_bind('tab: complete')
    readline.parse_and_bind('set show-all-if-ambiguous on')
    readline.parse_and_bind('"\\e[A": history-search-backward')
    readline.parse_and_bind('"\\e[B": history-search-forward')

    def _make_completer():
        def _completer(text, state):
            if text.startswith('/help '):
                sub = text[6:]
                options = [f'/help {s}' for s in HELP_COMPLETIONS
                           if s.startswith(sub)]
            elif text.startswith('/set model '):
                sub = text[11:]
                models = fetch_available_models(endpoint)
                options = [f'/set model {m}' for m in models
                           if m.startswith(sub)]
            elif text.startswith('/set '):
                sub = text[5:]
                options = [f'/set {s}' for s in SET_SUBCOMMANDS
                           if s.startswith(sub)]
            elif text.startswith('/mcp '):
                rest = text[5:]
                parts = rest.split()
                if len(parts) <= 1:
                    sub = parts[0] if parts else ''
                    options = [f'/mcp {s}' for s in MCP_SUBCOMMANDS
                               if s.startswith(sub)]
                elif parts[0] in ('on', 'off', 'set'):
                    srv = parts[1] if len(parts) > 1 else ''
                    prefix = f'/mcp {parts[0]} '
                    options = [f'{prefix}{s}' for s in MCP_SERVERS
                               if s.startswith(srv)]
                else:
                    options = []
            elif (text.startswith('/session open ')
                  or text.startswith('/session load ')):
                prefix_len = 14
                sub = text[prefix_len:]
                verb = text.split()[1]
                try:
                    sessions = db.list_sessions()
                    options = []
                    for idx, s in enumerate(sessions, 1):
                        num = str(idx)
                        if num.startswith(sub):
                            options.append(f'/session {verb} {num}')
                        title = s.get('title', '')
                        if title and title.lower().startswith(sub.lower()):
                            options.append(f'/session {verb} {num}')
                except (OSError, ValueError):
                    options = []
            elif text.startswith('/session delete '):
                sub = text[16:]
                try:
                    sessions = db.list_sessions()
                    options = [f'/session delete {idx}'
                               for idx, s in enumerate(sessions, 1)
                               if str(idx).startswith(sub)]
                except (OSError, ValueError):
                    options = []
            elif text.startswith('/session '):
                sub = text[9:]
                options = [f'/session {s}' for s in SESSION_SUBCOMMANDS
                           if s.startswith(sub)]
            elif text.startswith('/export '):
                sub = text[8:]
                try:
                    options = [f'/export {f}'
                               for f in _glob_mod.glob(sub + '*')
                               if os.path.isfile(f) or f.endswith('/')]
                except OSError:
                    options = []
            elif text.startswith('/'):
                options = [c[0] for c in PALETTE_COMMANDS
                           if c[0].startswith(text)]
            else:
                options = []
            if state < len(options):
                return options[state]
            return None
        return _completer

    readline.set_completer(_make_completer())
    readline.set_completer_delims('')

    messages = [{'role': 'system', 'content': system_prompt}]
    last_response = ''
    log_fh = None

    def _open_log(path):
        nonlocal log_fh
        if log_fh:
            log_fh.close()
        log_fh = open(path, 'a', encoding='utf-8')

    def _log(text):
        if log_fh:
            log_fh.write(text + '\n')
            log_fh.flush()

    if log_file:
        _open_log(log_file)

    print(f'{ANSI_BOLD}hledger-ai{ANSI_RESET} \u2014 '
          f'AI accounting assistant ({ANSI_DIM}{model}{ANSI_RESET})')
    print(f'{ANSI_DIM}Journal: {journal_file}{ANSI_RESET}')
    print(f'{ANSI_DIM}Type /help for commands, '
          f'Ctrl-C or ESC cancels query, '
          f'Ctrl-D to exit{ANSI_RESET}')
    think_label = 'on' if thinking else 'off'
    verbose_label = 'on' if verbose else 'off'
    print(f'{ANSI_DIM}Input mode: {input_mode} '
          f'| Thinking: {think_label} '
          f'| Verbose: {verbose_label} '
          f'| Sessions: {db.session_count()}{ANSI_RESET}')
    print()

    current_session_id = db.create_session()

    def _save_current():
        if current_session_id:
            saveable = [m for m in messages if m['role'] != 'system'
                        and not isinstance(m.get('content'), type(None))]
            db.save_session(current_session_id, saveable)

    _retry_text = None
    while True:
        if _retry_text is not None:
            text = _retry_text
            _retry_text = None
        else:
            try:
                user_input = input(
                    f'\001{ANSI_GREEN}\002ledger query:'
                    f'\001{ANSI_RESET}\002 ')
            except (EOFError, KeyboardInterrupt):
                print()
                _save_current()
                break

            text = user_input.strip()
            if not text:
                continue

        if text.startswith('/'):
            cmd_parts = text.split(None, 2)
            cmd = cmd_parts[0].lower()
            cmd_arg = cmd_parts[1] if len(cmd_parts) > 1 else ''
            cmd_arg2 = cmd_parts[2] if len(cmd_parts) > 2 else ''

            if cmd in ('/quit', '/exit', '/q'):
                _save_current()
                break
            elif cmd == '/help':
                show_help(cmd_arg, config)
                continue
            elif cmd == '/shortcut':
                show_help('shortcut', config)
                continue
            elif cmd == '/clear':
                messages = [{'role': 'system', 'content': system_prompt}]
                last_response = ''
                print(f'{ANSI_DIM}Conversation cleared.{ANSI_RESET}')
                current_session_id = db.create_session()
                continue
            elif cmd == '/think':
                thinking = not thinking
                state = 'on' if thinking else 'off'
                print(f'{ANSI_DIM}Thinking mode: {state}{ANSI_RESET}')
                persist_config(config_path, 'settings.thinking', thinking)
                continue
            elif cmd == '/verbose':
                verbose = not verbose
                state = 'on' if verbose else 'off'
                print(f'{ANSI_DIM}Verbose mode: {state}{ANSI_RESET}')
                persist_config(config_path, 'settings.verbose', verbose)
                continue
            elif cmd == '/export':
                if not last_response:
                    print(f'{ANSI_YELLOW}No response to export.'
                          f'{ANSI_RESET}')
                    continue
                fname = cmd_arg or 'hledger-ai-response.md'
                try:
                    with open(fname, 'w', encoding='utf-8') as f:
                        f.write(last_response + '\n')
                    print(f'{ANSI_DIM}Saved to {fname}{ANSI_RESET}')
                except OSError as e:
                    print(f'{ANSI_YELLOW}Error writing file: '
                          f'{e}{ANSI_RESET}')
                continue
            elif cmd == '/set':
                sub = cmd_arg.lower()
                if sub == 'emacs':
                    input_mode = 'emacs'
                    readline.parse_and_bind('set editing-mode emacs')
                    print(f'{ANSI_DIM}Switched to emacs mode.'
                          f'{ANSI_RESET}')
                    persist_config(config_path, 'settings.input_mode',
                                   'emacs')
                elif sub == 'vi':
                    input_mode = 'vi'
                    readline.parse_and_bind('set editing-mode vi')
                    print(f'{ANSI_DIM}Switched to vi mode.'
                          f'{ANSI_RESET}')
                    persist_config(config_path, 'settings.input_mode',
                                   'vi')
                elif sub == 'model':
                    if cmd_arg2:
                        model = cmd_arg2
                        print(f'{ANSI_DIM}Model: {model}{ANSI_RESET}')
                        persist_config(config_path, 'openai_api.model',
                                       model)
                    else:
                        print(f'{ANSI_DIM}Model: {model}{ANSI_RESET}')
                elif sub == 'endpoint':
                    if cmd_arg2:
                        endpoint = cmd_arg2
                        print(f'{ANSI_DIM}Endpoint: {endpoint}'
                              f'{ANSI_RESET}')
                        persist_config(config_path,
                                       'openai_api.endpoint', endpoint)
                    else:
                        print(f'{ANSI_DIM}Endpoint: {endpoint}'
                              f'{ANSI_RESET}')
                elif sub == 'log':
                    lpath = cmd_arg2 or 'hledger-ai.log'
                    try:
                        _open_log(lpath)
                        log_file = lpath
                        print(f'{ANSI_DIM}Logging to {lpath}'
                              f'{ANSI_RESET}')
                    except OSError as e:
                        print(f'{ANSI_YELLOW}Error opening log: '
                              f'{e}{ANSI_RESET}')
                elif sub == 'timeout':
                    if cmd_arg2:
                        try:
                            val = int(cmd_arg2)
                            if val < 1:
                                raise ValueError('must be positive')
                            timeout = val
                            print(f'{ANSI_DIM}Timeout: {timeout}s'
                                  f'{ANSI_RESET}')
                            persist_config(config_path,
                                           'openai_api.timeout', timeout)
                        except ValueError:
                            print(f'{ANSI_YELLOW}Invalid timeout: '
                                  f'{cmd_arg2} (must be a positive '
                                  f'integer){ANSI_RESET}')
                    else:
                        print(f'{ANSI_DIM}Timeout: {timeout}s'
                              f'{ANSI_RESET}')
                elif sub == 'thinking':
                    thinking = not thinking
                    state = 'on' if thinking else 'off'
                    print(f'{ANSI_DIM}Thinking mode: {state}{ANSI_RESET}')
                    persist_config(config_path, 'settings.thinking',
                                   thinking)
                elif sub == 'verbose':
                    verbose = not verbose
                    state = 'on' if verbose else 'off'
                    print(f'{ANSI_DIM}Verbose mode: {state}{ANSI_RESET}')
                    persist_config(config_path, 'settings.verbose',
                                   verbose)
                elif sub == 'shortcut':
                    if not cmd_arg2:
                        print(f'{ANSI_YELLOW}Usage: /set shortcut '
                              f'<trigger phrase>{ANSI_RESET}')
                    else:
                        trigger = cmd_arg2
                        try:
                            hcmd = input(
                                f'{ANSI_DIM}hledger command for '
                                f'"{trigger}": {ANSI_RESET}')
                        except (EOFError, KeyboardInterrupt):
                            print(f'\n{ANSI_DIM}Cancelled.{ANSI_RESET}')
                            hcmd = ''
                        if hcmd.strip():
                            new_cmd = {
                                'prompt': trigger,
                                'command': hcmd.strip(),
                                'description':
                                    f'User shortcut: {trigger}',
                            }
                            cmds = config.get('expert_commands', [])
                            cmds.append(new_cmd)
                            config['expert_commands'] = cmds
                            persist_expert_command(
                                config_path, new_cmd)
                            print(
                                f'{ANSI_DIM}Shortcut added: '
                                f'"{trigger}" \u2192 '
                                f'{hcmd.strip()}{ANSI_RESET}')
                        else:
                            print(f'{ANSI_DIM}Shortcut cancelled.'
                                  f'{ANSI_RESET}')
                elif sub == 'show-all':
                    think_label = 'on' if thinking else 'off'
                    verbose_label = 'on' if verbose else 'off'
                    log_label = log_file or 'off'
                    print(f'{ANSI_DIM}model:    {model}\n'
                          f'endpoint: {endpoint}\n'
                          f'input:    {input_mode}\n'
                          f'timeout:  {timeout}s\n'
                          f'thinking: {think_label}\n'
                          f'verbose:  {verbose_label}\n'
                          f'log:      {log_label}{ANSI_RESET}')
                elif not sub:
                    think_label = 'on' if thinking else 'off'
                    verbose_label = 'on' if verbose else 'off'
                    log_label = log_file or 'off'
                    print(f'{ANSI_DIM}model:    {model}\n'
                          f'endpoint: {endpoint}\n'
                          f'input:    {input_mode}\n'
                          f'timeout:  {timeout}s\n'
                          f'thinking: {think_label}\n'
                          f'verbose:  {verbose_label}\n'
                          f'log:      {log_label}{ANSI_RESET}')
                else:
                    print(f'{ANSI_YELLOW}Unknown setting: {sub}. '
                          f'Options: '
                          f'{", ".join(SET_SUBCOMMANDS)}'
                          f'{ANSI_RESET}')
                continue
            elif cmd == '/ping':
                info = ping_endpoint(endpoint, model)
                print(format_ping_result(info))
                continue
            elif cmd in ('/vim', '/emacs', '/mode', '/model'):
                print(f'{ANSI_DIM}Use /set instead. '
                      f'Type /help for commands.{ANSI_RESET}')
                continue
            elif cmd == '/mcp':
                mcp_parts = parse_slash_command(text)
                result = handle_mcp_command(mcp_parts)
                print(f'{ANSI_DIM}{result}{ANSI_RESET}')
                continue
            elif cmd == '/session':
                sess_parts = parse_slash_command(text)
                result, current_session_id, messages, last_response = \
                    handle_session_command(
                        sess_parts, db, current_session_id,
                        messages, system_prompt, last_response)
                print(f'{ANSI_DIM}{result}{ANSI_RESET}')
                continue
            elif cmd in ('/sessions', '/new', '/open', '/save',
                         '/title', '/delete'):
                remap = {'sessions': 'list'}
                sub = remap.get(cmd[1:], cmd[1:])
                rtext = f'/session {sub}'
                if cmd_arg:
                    rtext += f' {cmd_arg}'
                    if cmd_arg2:
                        rtext += f' {cmd_arg2}'
                sess_parts = parse_slash_command(rtext)
                result, current_session_id, messages, last_response = \
                    handle_session_command(
                        sess_parts, db, current_session_id,
                        messages, system_prompt, last_response)
                print(f'{ANSI_DIM}{result}{ANSI_RESET}')
                continue
            else:
                resolved, matches = resolve_command_prefix(cmd)
                if resolved:
                    new_text = resolved
                    if cmd_arg:
                        new_text += f' {cmd_arg}'
                        if cmd_arg2:
                            new_text += f' {cmd_arg2}'
                    print(f'{ANSI_DIM}{cmd} \u2192 {resolved}{ANSI_RESET}')
                    _retry_text = new_text
                elif matches:
                    print(f'{ANSI_YELLOW}Ambiguous command: {cmd} '
                          f'(matches: {" ".join(matches)})'
                          f'{ANSI_RESET}')
                else:
                    print(f'{ANSI_YELLOW}Unknown command: {cmd}. '
                          f'Type /help for options.{ANSI_RESET}')
            continue

        if text.lower() in ('quit', 'exit', 'q'):
            _save_current()
            break
        if text.lower() == 'clear':
            messages = [{'role': 'system', 'content': system_prompt}]
            last_response = ''
            print(f'{ANSI_DIM}Conversation cleared.{ANSI_RESET}')
            current_session_id = db.create_session()
            continue

        expert_cmd, extra_args = match_expert_command(
            text, config.get('expert_commands', []))
        if expert_cmd:
            run_expert_command(expert_cmd, extra_args, config)
            continue

        messages.append({'role': 'user', 'content': text})
        _log(f'prompt: {text}')

        t0 = time.time()
        msg_snapshot_len = len(messages)
        tool_call_count = 0
        spinner = Spinner('Thinking')
        try:
            spinner.start()
            tool_rounds = 0
            while True:
                if verbose:
                    spinner.stop()
                    n_msgs = len(messages)
                    _verbose_log(f'Requesting completion from {model} '
                                 f'({n_msgs} messages)')
                    spinner.start()
                response = interruptible_call(
                    chat_completion,
                    endpoint, model, messages, active_tools(),
                    timeout, thinking=thinking,
                    model_params=config.get('model_params'))

                message = response['choices'][0]['message']
                finish_reason = response['choices'][0].get(
                    'finish_reason', '')

                tool_calls = message.get('tool_calls', [])
                if tool_calls:
                    messages.append(message)
                    for tc in tool_calls:
                        func = tc['function']
                        spinner.update_message(
                            f'Calling {func["name"]}')
                    spinner.stop()
                    if verbose:
                        _verbose_log(f'AI requested {len(tool_calls)} '
                                     f'tool call(s)')
                    t_tool = time.time()
                    tool_results = process_tool_calls(
                        response, journal_file)
                    for tc, result in zip(tool_calls, tool_results):
                        func = tc['function']
                        try:
                            args = json.loads(
                                func.get('arguments', '{}'))
                        except (json.JSONDecodeError, TypeError):
                            args = {}
                        output = result.get('content', '')
                        tool_call_count += 1
                        if verbose:
                            formatted = format_tool_output(
                                func['name'], args, output,
                                journal_file,
                                max_lines=999999)
                            print(formatted)
                            tool_elapsed = time.time() - t_tool
                            _verbose_log(
                                f'Tool completed in '
                                f'{format_elapsed(tool_elapsed)}')
                        else:
                            formatted = format_tool_output(
                                func['name'], args, output,
                                journal_file)
                            print(formatted)
                        _log(formatted)
                        t_tool = time.time()
                    messages.extend(tool_results)
                    tool_rounds += 1
                    if tool_rounds >= MAX_TOOL_ROUNDS:
                        spinner.stop()
                        messages.append({
                            'role': 'assistant',
                            'content': ('I reached the tool-call limit for '
                                        'this question. Here is what I found '
                                        'so far — please try a more specific '
                                        'question if you need more detail.'),
                        })
                        print(f'\n{ANSI_YELLOW}Reached tool-call limit '
                              f'({MAX_TOOL_ROUNDS} rounds).{ANSI_RESET}')
                        break
                    if verbose:
                        _verbose_log('Sending tool results back to model')
                    spinner.start()
                    spinner.update_message('Thinking')
                    continue

                spinner.stop()

                reasoning = message.get('reasoning_content', '')
                if not reasoning:
                    reasoning = message.get('thinking', '')
                if reasoning:
                    print()
                    print_wrapped(
                        reasoning,
                        prefix=f'{ANSI_DIM}  ')
                    print()

                content = message.get('content', '')
                if content:
                    messages.append(
                        {'role': 'assistant', 'content': content})
                    last_response = content
                    print()
                    print_wrapped(content,
                                  prefix='')
                    _log(content)
                    elapsed = format_elapsed(time.time() - t0)
                    if verbose and tool_call_count > 0:
                        print_status(
                            f'{elapsed} \u00b7 {tool_call_count} tool '
                            f'call{"s" if tool_call_count != 1 else ""}')
                    else:
                        print_status(elapsed)
                break

        except QueryCancelled:
            spinner.stop()
            messages[:] = messages[:msg_snapshot_len - 1]
            print(f'\n{ANSI_DIM}Query cancelled.{ANSI_RESET}')
        except (urllib.error.URLError, OSError) as e:
            spinner.stop()
            print(f'\n{ANSI_YELLOW}Connection error: {e}{ANSI_RESET}')
            print(f'{ANSI_DIM}Is the AI endpoint running at '
                  f'{endpoint}?{ANSI_RESET}\n')
            messages.pop()
        except (KeyError, ValueError, json.JSONDecodeError) as e:
            spinner.stop()
            print(f'\n{ANSI_YELLOW}Error parsing AI response: '
                  f'{e}{ANSI_RESET}\n')
            logger.exception('Error parsing response')
            messages.pop()

        _save_current()

    if log_fh:
        log_fh.close()
    db.close()


# ---------------------------------------------------------------------------
# Single query mode
# ---------------------------------------------------------------------------

def run_single_query(config: dict, query: str):
    """Non-interactive single query mode — print answer to stdout."""
    endpoint = config['endpoint']
    model = config['model']
    timeout = config['timeout']
    journal_file = config['journal_file']
    thinking = config.get('thinking', False)
    verbose = config.get('verbose', False)
    system_prompt = config.get('system_prompt') or build_system_prompt()

    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': query},
    ]

    try:
        tool_rounds = 0
        while True:
            response = interruptible_call(
                chat_completion,
                endpoint, model, messages, active_tools(),
                timeout, thinking=thinking,
                model_params=config.get('model_params'))

            message = response['choices'][0]['message']
            tool_calls = message.get('tool_calls', [])
            if tool_calls:
                messages.append(message)
                tool_results = process_tool_calls(response, journal_file)
                if verbose:
                    for tc, result in zip(tool_calls, tool_results):
                        func = tc['function']
                        try:
                            args = json.loads(
                                func.get('arguments', '{}'))
                        except (json.JSONDecodeError, TypeError):
                            args = {}
                        output = result.get('content', '')
                        formatted = format_tool_output(
                            func['name'], args, output, journal_file)
                        print(formatted, file=sys.stderr)
                messages.extend(tool_results)
                tool_rounds += 1
                if tool_rounds >= MAX_TOOL_ROUNDS:
                    print('Reached tool-call limit.', file=sys.stderr)
                    break
                continue

            content = message.get('content', '')
            if content:
                print(content)
            break

    except QueryCancelled:
        raise SystemExit(130)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl ai-readline',
        description='Readline-based interactive chat for hl-ai.',
    )
    parser.add_argument(
        '--help-topic', metavar='TOPIC',
        help='Show help for a topic or command and exit',
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.help_topic:
        show_help(args.help_topic)
        return 0
    print('hl ai-readline: interactive readline chat module')
    print('This module is used as a library by hl-ai.')
    print('Run "hl ai" to start the interactive chat.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
