"""hl_expert -- Standalone expert system for hledger shorthand commands.

Provides matching, flag expansion, command execution, and persistence
for expert system commands that bypass the LLM and run hledger directly.

Usage as library:
    from hl.hl_expert import match_command, expand_flags, run_command

Usage from CLI:
    hl expert --help
    hl expert --list
    hl expert bal -M
"""
from __future__ import annotations

import argparse
import logging
import os
import shlex
import subprocess
import sys
import textwrap

__all__ = [
    "SHORTHAND_FLAGS",
    "PRETTY_SUBCOMMANDS",
    "expand_flags",
    "match_command",
    "run_command",
    "persist_command",
    "load_commands",
    "main",
]

logger = logging.getLogger(__name__)


# ── Shorthand flag expansion ──────────────────────────────────────────

SHORTHAND_FLAGS: dict[str, str] = {
    '-t': '--tree',
    '-M': '--monthly',
    '-D': '--daily',
    '-W': '--weekly',
    '-Y': '--yearly',
    '-S': '--sort-amount',
}

PRETTY_SUBCOMMANDS: frozenset[str] = frozenset({
    'bal', 'balance', 'register', 'reg',
    'incomestatement', 'is',
    'balancesheet', 'bs',
    'cashflow', 'cf',
})


def expand_flags(extra_args: str) -> list[str]:
    """Expand shorthand flags like -M to --monthly and depth:N to --depth N.

    >>> expand_flags('-M -t depth:2')
    ['--monthly', '--tree', '--depth', '2']
    >>> expand_flags('')
    []
    >>> expand_flags('-b 2026-01')
    ['--begin', '2026-01']
    """
    if not extra_args or not extra_args.strip():
        return []
    tokens = extra_args.split()
    result: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in SHORTHAND_FLAGS:
            result.append(SHORTHAND_FLAGS[tok])
        elif tok.startswith('depth:'):
            parts = tok.split(':', 1)
            result.extend(['--depth', parts[1]])
        elif tok in ('-b', '-e', '-p') and i + 1 < len(tokens):
            flag_map = {'-b': '--begin', '-e': '--end', '-p': '--period'}
            result.append(flag_map[tok])
            i += 1
            result.append(tokens[i])
        else:
            result.append(tok)
        i += 1
    return result


# ── Command matching ──────────────────────────────────────────────────

def match_command(
    text: str,
    expert_commands: list[dict],
) -> tuple[dict | None, str | None]:
    """Match user input against expert system commands.

    Returns ``(command_dict, extra_args_string)`` on match, or
    ``(None, None)`` when nothing matches.

    Matching is case-insensitive and selects the longest prompt that
    matches as a prefix of *text*.

    >>> cmds = [{'prompt': ['bal'], 'command': 'hledger bal'}]
    >>> match_command('bal -M', cmds)
    ({'prompt': ['bal'], 'command': 'hledger bal'}, '-M')
    >>> match_command('unknown', cmds)
    (None, None)
    """
    if not expert_commands:
        return None, None
    text_lower = text.lower()
    best_match: dict | None = None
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


# ── Command execution ─────────────────────────────────────────────────

def run_command(
    cmd_dict: dict,
    extra_args: str = '',
    *,
    timeout: int = 60,
    pretty: bool = True,
    shell: bool = False,
) -> tuple[int, str]:
    """Execute an expert system command and return ``(returncode, output)``.

    When *shell* is True the command string is passed to the shell
    (used by the TUI for simple invocations).  Otherwise ``shlex.split``
    is used to build an argv list.

    Returns ``(-1, error_message)`` on timeout or missing executable.
    """
    base_cmd = cmd_dict.get('command', '')
    if not base_cmd:
        return -1, 'Expert command has no command defined.'

    expanded = expand_flags(extra_args)

    if shell:
        if expanded:
            cmd_str = f'{base_cmd} {" ".join(expanded)}'
        else:
            cmd_str = base_cmd
        run_args: str | list[str] = cmd_str
    else:
        parts = shlex.split(base_cmd)
        parts.extend(expanded)
        hledger_subcmd = parts[1] if len(parts) > 1 and parts[0] == 'hledger' else ''
        if pretty and not cmd_dict.get('output_to_ai') and hledger_subcmd in PRETTY_SUBCOMMANDS:
            if '--pretty' not in parts:
                parts.append('--pretty')
        run_args = parts

    try:
        proc = subprocess.run(
            run_args,
            shell=shell,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        output = proc.stdout
        if proc.stderr:
            output += proc.stderr
        return proc.returncode, output.strip() if output else ''
    except FileNotFoundError:
        cmd_name = run_args[0] if isinstance(run_args, list) else run_args.split()[0]
        return -1, f'Command not found: {cmd_name}'
    except subprocess.TimeoutExpired:
        return -1, 'Command timed out.'


# ── Persistence ───────────────────────────────────────────────────────

def load_commands(config_path: str) -> list[dict]:
    """Load expert commands from a YAML config file.

    Returns an empty list if the file doesn't exist or has no commands.
    """
    try:
        import yaml
    except ImportError:
        logger.debug('PyYAML not available, cannot load expert commands')
        return []
    if not config_path or not os.path.isfile(config_path):
        return []
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            ydata = yaml.safe_load(f) or {}
        expert = ydata.get('expert_system', {})
        cmds = expert.get('commands', [])
        return cmds if isinstance(cmds, list) else []
    except (OSError, ValueError) as exc:
        logger.warning('Failed to load expert commands from %s: %s',
                       config_path, exc)
        return []


def persist_command(config_path: str, cmd: dict) -> bool:
    """Append an expert command to the YAML config file.

    Returns True on success, False on failure.
    """
    try:
        import yaml
    except ImportError:
        return False
    if not config_path or not config_path.endswith('.yaml'):
        return False
    if not os.path.isfile(config_path):
        return False
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            ydata = yaml.safe_load(f) or {}
        expert = ydata.setdefault('expert_system', {})
        cmds = expert.setdefault('commands', [])
        cmds.append(cmd)
        with open(config_path, 'w', encoding='utf-8') as f:
            yaml.dump(ydata, f, default_flow_style=False, sort_keys=False)
        return True
    except (OSError, ValueError) as exc:
        logger.warning('Failed to persist expert command to %s: %s',
                       config_path, exc)
        return False


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl expert',
        description='Run expert system hledger commands with shorthand flags.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl expert --list                      # list configured commands
              hl expert --list -f config.yaml       # from specific config
              hl expert bal -M                      # run 'bal' with monthly flag
              hl expert is -M -t                    # income statement, monthly tree
              hl expert --expand '-M -t depth:2'    # show expanded flags
        """),
    )
    parser.add_argument('-f', '--file', metavar='YAML',
                        help='Path to hledger-ai.yaml config file')
    parser.add_argument('--list', action='store_true',
                        help='List configured expert commands')
    parser.add_argument('--expand', metavar='FLAGS',
                        help='Show expanded form of shorthand flags')
    parser.add_argument('-v', '--verbose', action='store_true',
                        help='Enable verbose logging')
    parser.add_argument('command_args', nargs='*', metavar='ARGS',
                        help='Expert command and arguments (e.g. bal -M)')
    return parser


def _resolve_config(explicit: str | None) -> str:
    """Resolve YAML config path using standard resolution chain."""
    if explicit and os.path.isfile(explicit):
        return explicit
    env = os.environ.get('HLEDGER_AI_CONFIG')
    if env and os.path.isfile(env):
        return env
    local = os.path.join(os.getcwd(), 'etc', 'hledger-ai.yaml')
    if os.path.isfile(local):
        return local
    xdg = os.environ.get('XDG_CONFIG_HOME', os.path.expanduser('~/.config'))
    xdg_path = os.path.join(xdg, 'hledger-ai', 'config.yaml')
    if os.path.isfile(xdg_path):
        return xdg_path
    return ''


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, stream=sys.stderr)

    if args.expand:
        expanded = expand_flags(args.expand)
        print(' '.join(expanded) if expanded else '(no flags)')
        return 0

    config_path = _resolve_config(args.file)
    commands = load_commands(config_path) if config_path else []

    if args.list:
        if not commands:
            print('No expert commands configured.', file=sys.stderr)
            if not config_path:
                print('No config file found. Use -f to specify one.',
                      file=sys.stderr)
            return 1
        for cmd in commands:
            prompts = cmd.get('prompt', [])
            if isinstance(prompts, str):
                prompts = [prompts]
            command = cmd.get('command', '')
            desc = cmd.get('description', '')
            prompt_str = ', '.join(prompts)
            print(f'  {prompt_str:30s} {desc or command}')
        return 0

    if not args.command_args:
        parser.print_help()
        return 0

    text = ' '.join(args.command_args)
    matched, extra = match_command(text, commands)

    if matched:
        rc, output = run_command(matched, extra or '')
        if output:
            print(output)
        return max(rc, 0)

    expanded = expand_flags(text)
    if expanded:
        parts = expanded
        hledger_subcmd = parts[0] if parts else ''
        if hledger_subcmd in PRETTY_SUBCOMMANDS:
            cmd_parts = ['hledger'] + parts + ['--pretty']
        else:
            cmd_parts = ['hledger'] + parts
        try:
            result = subprocess.run(cmd_parts, text=True, timeout=60)
            return result.returncode
        except FileNotFoundError:
            print(f'Error: hledger not found', file=sys.stderr)
            return 1
        except subprocess.TimeoutExpired:
            print('Error: Command timed out', file=sys.stderr)
            return 1

    print(f'No matching expert command for: {text}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
