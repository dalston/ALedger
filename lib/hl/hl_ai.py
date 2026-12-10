"""Entry point for the hl-ai accounting assistant.

Handles CLI argument parsing, loads configuration, and dispatches to the
appropriate UI mode (TUI, readline, or single-query).

Usage (standalone)::

    python -m hl.hl_ai [OPTIONS] [run QUERY]

As ``hl`` subcommand::

    hl ai [OPTIONS] [run QUERY]
"""
from __future__ import annotations

import argparse
import logging
import sys
import textwrap

from hl.hl_ai_config import load_config
from hl.hl_ai_engine import active_tools

__all__ = ['main']

logger = logging.getLogger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl ai',
        description='AI-powered accounting assistant for hledger',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            The AI assistant can query your hledger journal using tools
            (balance, register, income statement, etc.) and answer
            accounting questions in natural language.

            Configuration is read from (first found):
              $HLEDGER_AI_CONF                          (env override)
              $XDG_CONFIG_HOME/hledger/hledger-ai.yaml  (preferred)
              ~/.config/hledger/hledger-ai.yaml
              ~/.hledger/hledger-ai.yaml

            Falls back to legacy INI format:
              $XDG_CONFIG_HOME/hledger/categories-ui.conf
              ~/.hledger/categories-ui.conf

            Use 'run' subcommand for non-interactive queries:
              hl ai run "How much did I spend on groceries?"
              echo "Show my balance" | hl ai run
        """),
    )
    parser.add_argument(
        '-f', '--file',
        help='Path to the hledger journal file',
    )
    parser.add_argument(
        '--endpoint',
        help='AI API endpoint (overrides config)',
    )
    parser.add_argument(
        '--model',
        help='AI model name (overrides config)',
    )
    parser.add_argument(
        '--make-accountant', metavar='MODEL',
        help='Create an optimized Ollama accountant from MODEL and configure it',
    )
    parser.add_argument(
        '--num-ctx', type=int, default=8192,
        help='Context window size for --make-accountant (default: 8192)',
    )
    parser.add_argument(
        '--system-prompt',
        help='Override the system prompt',
    )
    parser.add_argument(
        '--list-tools', action='store_true',
        help='List available hledger tools and exit',
    )
    parser.add_argument(
        '--think', action='store_true', default=None,
        help='Enable thinking mode for this invocation',
    )
    parser.add_argument(
        '--no-think', action='store_true', default=None,
        help='Disable thinking mode for this invocation',
    )
    parser.add_argument(
        '--input-mode', choices=['emacs', 'vi'],
        help='Set readline editing mode (emacs or vi)',
    )
    parser.add_argument(
        '--log',
        help='Log all prompts and responses to a file',
    )
    parser.add_argument(
        '-t', '--timeout', type=int, default=None,
        help='API request timeout in seconds (default: 300)',
    )
    parser.add_argument(
        '--verbose', action='store_true', default=None,
        help='Show detailed tool call and API request information',
    )
    parser.add_argument(
        '--no-verbose', action='store_true', default=None,
        help='Disable verbose mode for this invocation',
    )
    parser.add_argument(
        '--readline', action='store_true',
        help='Use readline interface instead of curses TUI',
    )
    parser.add_argument(
        'command', nargs='?', default=None,
        help="Subcommand: 'run' for non-interactive query",
    )
    parser.add_argument(
        'query', nargs='*',
        help='Query string (used with run subcommand)',
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.make_accountant:
        from hl.hl_ai_accountant import make_accountant, accountant_model_name, OLLAMA_ENDPOINT
        from hl.hl_ai_config import persist_config, ensure_yaml_config_path
        ok, new_name = make_accountant(
            args.make_accountant,
            num_ctx=args.num_ctx,
            dry_run=False,
            verbose=False,
        )
        if not ok:
            return 1
        config_path = ensure_yaml_config_path()
        persist_config(config_path, "openai_api.model", new_name)
        persist_config(config_path, "openai_api.endpoint", OLLAMA_ENDPOINT)
        print(f"\n  Config updated: {config_path}")
        print(f"  Run 'hl ai' to start chatting with your accountant.")
        return 0

    config = load_config()

    if args.file:
        config['journal_file'] = args.file
    if args.endpoint:
        config['endpoint'] = args.endpoint
    if args.model:
        config['model'] = args.model
    if args.system_prompt:
        config['system_prompt'] = args.system_prompt
    if args.think:
        config['thinking'] = True
    elif args.no_think:
        config['thinking'] = False
    if args.input_mode:
        config['input_mode'] = args.input_mode
    if args.log:
        config['log_file'] = args.log
    if args.timeout is not None:
        config['timeout'] = args.timeout
    if args.verbose:
        config['verbose'] = True
    elif args.no_verbose:
        config['verbose'] = False

    if args.list_tools:
        for tool in active_tools():
            func = tool['function']
            print(f"  {func['name']:30s} {func['description'][:60]}")
        return 0

    if args.command == 'run':
        from hl.hl_ai_readline import run_single_query
        query = ' '.join(args.query) if args.query else ''
        if not query:
            if not sys.stdin.isatty():
                query = sys.stdin.read().strip()
        if not query:
            print('Error: no query provided. Pass a query after "run" '
                  'or pipe input via stdin.', file=sys.stderr)
            return 1
        run_single_query(config, query)
        return 0

    if args.command and args.command != 'run':
        parser.error(f"Unknown command: {args.command}")

    if args.readline:
        from hl.hl_ai_readline import run_chat
        run_chat(config)
        return 0

    try:
        from hl.hl_ai_tui import run_chat_tui
        run_chat_tui(config)
    except ImportError:
        from hl.hl_ai_readline import run_chat
        run_chat(config)

    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except SystemExit:
        raise
    except BaseException:
        try:
            import curses
            curses.endwin()
        except (ImportError, curses.error):
            pass
        raise
