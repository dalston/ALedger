#!/usr/bin/env python3
"""hl_completions — Generate shell auto-complete functions for hl and hledger.

Prints shell completion functions to stdout. Source the output in your
shell profile to enable tab-completion for both the ``hl`` launcher and
the ``hledger`` command.  Supports bash, zsh, and fish.

Usage as CLI:
    hl completions                       # print bash completions
    hl completions --shell zsh           # print zsh completions
    hl completions --shell fish          # print fish completions
    hl completions --hl-only             # only hl completions
    hl completions --hledger-only        # only hledger completions
    eval "$(hl completions)"             # enable in current shell

Usage as library:
    from hl.hl_completions import generate_bash, generate_zsh, generate_fish, main
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

__all__ = [
    "generate_hl_bash",
    "generate_hledger_bash",
    "generate_bash",
    "generate_hl_zsh",
    "generate_hledger_zsh",
    "generate_zsh",
    "generate_hl_fish",
    "generate_hledger_fish",
    "generate_fish",
    "main",
]

logger = logging.getLogger(__name__)

VERSION = "1.0.0"

# ── hl commands (kept in sync with bin/hl _COMMANDS) ──────────────────

_HL_COMMANDS: list[dict[str, object]] = [
    {"name": "categories", "aliases": ["cat"]},
    {"name": "ai", "aliases": []},
    {"name": "calendar", "aliases": ["cal"]},
    {"name": "recategorize", "aliases": ["recat"]},
    {"name": "classify", "aliases": ["csv-categories"]},
    {"name": "chart", "aliases": ["csv-chart"]},
    {"name": "import", "aliases": ["import-bank"]},
    {"name": "journal-diff", "aliases": ["jdiff"]},
    {"name": "merge", "aliases": []},
    {"name": "preprocess", "aliases": ["prep"]},
    {"name": "overlap", "aliases": []},
    {"name": "dedupe", "aliases": []},
    {"name": "reconcile", "aliases": ["recon"]},
    {"name": "latest", "aliases": []},
    {"name": "rules-diff", "aliases": ["rdiff"]},
    {"name": "rules-generate", "aliases": ["rgen"]},
    {"name": "forecast-generate", "aliases": ["fgen"]},
    {"name": "expert", "aliases": []},
    {"name": "web", "aliases": []},
    {"name": "mcp-server", "aliases": ["mcp"]},
    {"name": "download", "aliases": ["bank-download"]},
    {"name": "record", "aliases": ["bank-record"]},
    {"name": "completions", "aliases": ["complete"]},
    {"name": "git", "aliases": []},
    {"name": "backup", "aliases": ["bak"]},
    {"name": "budget", "aliases": []},
    {"name": "report", "aliases": ["rpt"]},
    {"name": "status", "aliases": []},
]

_HL_GLOBAL_FLAGS = ["--help", "--version"]

# ── Per-subcommand options ────────────────────────────────────────────

_HL_COMMAND_OPTIONS: dict[str, list[str]] = {
    "categories": ["-f", "--file", "-b", "--begin", "-e", "--end", "-p", "--period", "--account", "--uncategorized", "--view", "--batch", "--verbose", "-v", "--dry-run"],
    "ai": ["-f", "--file", "--endpoint", "--model", "--make-accountant", "--num-ctx", "--system-prompt", "--list-tools", "--think", "--no-think", "--input-mode", "--log", "-t", "--timeout", "--verbose", "--no-verbose", "--readline"],
    "calendar": [],
    "recategorize": ["-s", "--source", "-r", "--rules", "-o", "--output", "--mode", "--backup", "--no-backup", "--dry-run", "--verbose", "--diff", "--date-begin", "--date-end", "--account", "--version"],
    "classify": ["-c", "--csv", "-f", "--file", "-r", "--rules", "-o", "--output", "--desc-col", "--payee-col", "--notes-col", "--model", "--api-url", "--batch-size", "--timeout", "--no-llm", "--dry-run", "--show-uncategorized", "-u", "--verbose", "-v"],
    "chart": ["--type", "--x-column", "--y-column", "--output", "--title", "--xlabel", "--ylabel", "--format", "--no-stdin", "-v", "--verbose"],
    "import": ["-f", "--file", "-r", "--rules", "-d", "--dry-run", "-l", "--list", "--config", "-v", "--verbose", "--version"],
    "journal-diff": ["-a", "--show-only-in-a", "-b", "--show-only-in-b", "-m", "--show-modified", "-A", "--show-account-diff", "--show-all", "--match-strategy", "--fuzzy-threshold", "--account-filter", "--date-range", "--ignore-accounts", "-v", "--verbose", "-n", "--dry-run", "-o", "--output-format", "--no-color"],
    "merge": ["-o", "--output", "--dry-run", "--verbose", "-v"],
    "preprocess": ["-f", "--file", "-o", "--output", "-t", "--threshold", "--interactive", "-i", "--keep-flagged", "--dry-run", "--verbose", "-v"],
    "overlap": ["-f", "--file", "-t", "--threshold", "--interactive", "-i", "--batch", "--dry-run", "--verbose", "-v"],
    "dedupe": ["-f", "--file", "-t", "--threshold", "--batch", "--interactive", "-i", "--auto", "--dry-run", "--verbose", "-v"],
    "reconcile": ["-f", "--file", "-a", "--account", "--interactive", "-i", "--batch", "--dry-run", "--verbose", "-v"],
    "latest": ["-d", "--dir", "-f", "--file", "--interactive", "-i", "--dry-run", "--verbose", "-v"],
    "rules-diff": ["--no-color", "-q", "--quiet", "--verbose", "-v", "--dry-run", "-f", "--first", "-s", "--second", "-y", "--side-by-side"],
    "rules-generate": ["-f", "--journal", "-t", "--template", "-o", "--output", "--csv", "--min-count", "--no-dedup", "--dry-run", "-n", "--verbose", "-v"],
    "forecast-generate": ["-f", "--file", "-o", "--output", "--min-months", "--min-regularity", "--bank-account", "-v", "--verbose", "--dry-run"],
    "expert": ["-f", "--file", "--list", "--expand", "-v", "--verbose"],
    "web": ["start", "stop", "restart", "reload", "log", "status", "url", "open", "--port", "-p", "--allow-ip", "--daemon", "-d", "-f", "--journal", "-v", "--verbose"],
    "mcp-server": ["-f", "--file", "--project-root", "-v", "--verbose"],
    "download": ["--begin", "--end", "--output", "--url", "--username", "--date-format", "--selectors", "--nav-steps", "--headed", "--slow-mo", "--timeout", "--dry-run", "--config", "--record", "--institution", "--account", "-v", "--verbose", "--version"],
    "record": ["--institution", "--account", "--output-config", "--timeout", "--slow-mo", "--dry-run", "-v", "--verbose", "--version"],
    "completions": ["--hl-only", "--hledger-only", "--shell", "-v", "--verbose", "--version"],
    "git": ["status", "commit", "log", "diff", "restore", "-v", "--verbose"],
    "backup": ["-f", "--file", "--dir", "--all", "--list", "--rotate", "--max-count", "--dry-run", "-v", "--verbose"],
    "budget": ["new", "rollover", "status", "-v", "--verbose"],
    "report": ["budget", "monthly", "burndown", "-f", "--file", "-o", "--output", "--format", "-v", "--verbose", "--dry-run", "--version", "--no-overview", "--no-dashboards", "--no-comparisons", "--no-details", "--no-recurring", "--month", "--category", "--threshold"],
}

_HL_FILE_FLAGS: dict[str, list[str]] = {
    "categories": ["-f", "--file"],
    "ai": ["-f", "--file", "--log"],
    "recategorize": ["-s", "--source", "-r", "--rules", "-o", "--output"],
    "classify": ["-c", "--csv", "-f", "--file", "-r", "--rules", "-o", "--output"],
    "chart": ["--output"],
    "import": ["-f", "--file", "-r", "--rules", "--config"],
    "merge": ["-o", "--output"],
    "preprocess": ["-f", "--file", "-o", "--output"],
    "overlap": ["-f", "--file"],
    "dedupe": ["-f", "--file"],
    "reconcile": ["-f", "--file"],
    "latest": ["-d", "--dir", "-f", "--file"],
    "rules-diff": ["-f", "--first", "-s", "--second"],
    "rules-generate": ["-f", "--journal", "-t", "--template", "-o", "--output", "--csv"],
    "forecast-generate": ["-f", "--file", "-o", "--output"],
    "expert": ["-f", "--file"],
    "web": ["-f", "--journal"],
    "mcp-server": ["-f", "--file"],
    "download": ["--output", "--config"],
    "record": ["--output-config"],
    "backup": ["-f", "--file", "--dir"],
    "report": ["-f", "--file", "-o", "--output"],
}

_HL_DYNAMIC_COMPLETIONS: dict[str, dict[str, str]] = {
    "ai": {
        "--make-accountant": "ollama list 2>/dev/null | awk '!/NAME/{print $1}'",
    },
}

# ── hledger known commands and flags ──────────────────────────────────

_HLEDGER_COMMANDS = [
    "commands", "demo", "help", "repl", "run", "ui",
    "add", "import",
    "accounts", "codes", "commodities", "descriptions", "files",
    "notes", "payees", "prices", "stats", "tags",
    "print", "aregister", "areg", "register", "reg",
    "balancesheet", "bs", "balancesheetequity", "bse",
    "cashflow", "cf", "incomestatement", "is",
    "balance", "bal", "roi",
    "activity",
    "close", "rewrite",
    "check", "diff", "setup", "test",
]

_HLEDGER_GENERAL_FLAGS = [
    "--conf", "--no-conf",
    "-f", "--file", "--rules", "--alias", "--auto",
    "--forecast", "-I", "--ignore-assertions",
    "--infer-costs", "--infer-equity", "--infer-market-prices",
    "--pivot", "-s", "--strict", "--verbose-tags",
    "--txn-balancing",
]

_HLEDGER_OUTPUT_FLAGS = [
    "-b", "--begin", "-e", "--end",
    "-D", "--daily", "-W", "--weekly", "-M", "--monthly",
    "-Q", "--quarterly", "-Y", "--yearly",
    "-p", "--period", "--today", "--date2",
    "-U", "--unmarked", "-P", "--pending", "-C", "--cleared",
    "-R", "--real", "-E", "--empty",
    "--depth",
    "-B", "--cost", "-V", "--market",
    "-X", "--exchange", "--value",
    "-c", "--commodity-style", "--pretty",
]

_HLEDGER_HELP_FLAGS = [
    "-h", "--help", "--tldr", "--info", "--man",
    "--version", "--debug", "--pager", "--color", "--colour",
]


# ── Dynamic command discovery ─────────────────────────────────────────


def _discover_hledger_commands() -> list[str] | None:
    """Run ``hledger commands`` and return the command list, or None on failure."""
    hledger = shutil.which("hledger")
    if not hledger:
        return None
    try:
        result = subprocess.run(
            [hledger, "commands"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return None
        commands: list[str] = []
        for raw_line in result.stdout.splitlines():
            if not (len(raw_line) > 1 and raw_line[0] == " "
                    and raw_line[1] != " " and raw_line[1].isalpha()):
                continue
            line = raw_line.strip()
            parts = line.split()
            cmd = parts[0]
            if cmd and (cmd.isidentifier() or cmd.replace("-", "").isalpha()):
                commands.append(cmd)
                if len(parts) > 1 and parts[1].startswith("("):
                    alias = parts[1].strip("()")
                    if alias:
                        commands.append(alias)
        return sorted(set(commands)) if commands else None
    except (OSError, subprocess.TimeoutExpired):
        return None


# ── Generators ────────────────────────────────────────────────────────


def _hl_word_list() -> str:
    """Build the space-separated word list for hl completions."""
    words: list[str] = []
    for cmd in _HL_COMMANDS:
        words.append(cmd["name"])  # type: ignore[arg-type]
        words.extend(cmd["aliases"])  # type: ignore[arg-type]
    words.extend(_HL_GLOBAL_FLAGS)
    return " ".join(sorted(set(words)))


def _hledger_word_list() -> str:
    """Build the space-separated word list for hledger completions."""
    dynamic = _discover_hledger_commands()
    commands = dynamic if dynamic else _HLEDGER_COMMANDS
    words = list(commands)
    words.extend(_HLEDGER_GENERAL_FLAGS)
    words.extend(_HLEDGER_OUTPUT_FLAGS)
    words.extend(_HLEDGER_HELP_FLAGS)
    return " ".join(sorted(set(words)))


def generate_hl_bash() -> str:
    """Return BASH completion function text for the ``hl`` command."""
    words = _hl_word_list()

    # Build alias→canonical mapping so aliases share the same flag set
    alias_map: dict[str, str] = {}
    for cmd in _HL_COMMANDS:
        for alias in cmd["aliases"]:  # type: ignore[union-attr]
            alias_map[alias] = cmd["name"]  # type: ignore[index]

    # Build the case statement arms
    case_arms: list[str] = []
    for cmd in _HL_COMMANDS:
        name = cmd["name"]
        aliases = cmd["aliases"]  # type: ignore[assignment]
        opts = _HL_COMMAND_OPTIONS.get(name, [])  # type: ignore[arg-type]
        file_flags = _HL_FILE_FLAGS.get(name, [])  # type: ignore[arg-type]
        dynamic = _HL_DYNAMIC_COMPLETIONS.get(name, {})  # type: ignore[arg-type]
        if not opts:
            continue

        patterns = [str(name)] + [str(a) for a in aliases]
        pattern_str = "|".join(patterns)
        opts_str = " ".join(sorted(set(opts)))

        arm = f"                {pattern_str})\n"
        if file_flags or dynamic:
            arm += f"                    case \"$prev\" in\n"
            if file_flags:
                file_case = "|".join(file_flags)
                arm += f"                        {file_case})\n"
                arm += f"                            COMPREPLY=( $(compgen -f -- \"$cur\") )\n"
                arm += f"                            return\n"
                arm += f"                            ;;\n"
            for flag, shell_cmd in dynamic.items():
                arm += f"                        {flag})\n"
                arm += f"                            local _dyn\n"
                arm += f"                            _dyn=$({shell_cmd})\n"
                arm += f"                            COMPREPLY=( $(compgen -W \"$_dyn\" -- \"$cur\") )\n"
                arm += f"                            return\n"
                arm += f"                            ;;\n"
            arm += f"                    esac\n"
        arm += f"                    COMPREPLY=( $(compgen -W '{opts_str}' -- \"$cur\") )\n"
        arm += f"                    ;;"
        case_arms.append(arm)

    case_body = "\n".join(case_arms)

    return textwrap.dedent(f"""\
        _hl_complete() {{
            local cur prev subcmd
            cur="${{COMP_WORDS[COMP_CWORD]}}"
            prev="${{COMP_WORDS[COMP_CWORD-1]}}"
            subcmd="${{COMP_WORDS[1]}}"
            if [[ $COMP_CWORD -eq 1 ]]; then
                COMPREPLY=( $(compgen -W '{words}' -- "$cur") )
            else
                case "$subcmd" in
{case_body}
                    *)
                        COMPREPLY=()
                        ;;
                esac
            fi
        }}
        complete -o default -F _hl_complete hl
    """)


def generate_hledger_bash() -> str:
    """Return BASH completion function text for the ``hledger`` command."""
    words = _hledger_word_list()
    return textwrap.dedent(f"""\
        _hledger_complete() {{
            local cur prev
            cur="${{COMP_WORDS[COMP_CWORD]}}"
            prev="${{COMP_WORDS[COMP_CWORD-1]}}"
            case "$prev" in
                -f|--file|--rules|--conf)
                    COMPREPLY=( $(compgen -f -- "$cur") )
                    return
                    ;;
                -b|--begin|-e|--end|--today|-p|--period)
                    return
                    ;;
                -X|--exchange|-c|--commodity-style)
                    return
                    ;;
            esac
            if [[ "$cur" == -* ]]; then
                local flags='{" ".join(sorted(set(_HLEDGER_GENERAL_FLAGS + _HLEDGER_OUTPUT_FLAGS + _HLEDGER_HELP_FLAGS)))}'
                COMPREPLY=( $(compgen -W "$flags" -- "$cur") )
            elif [[ $COMP_CWORD -eq 1 ]]; then
                COMPREPLY=( $(compgen -W '{words}' -- "$cur") )
            else
                COMPREPLY=( $(compgen -W '{words}' -- "$cur") )
            fi
        }}
        complete -o default -F _hledger_complete hledger
    """)


def generate_bash() -> str:
    """Return combined BASH completion functions for both hl and hledger."""
    bin_path = str(Path(__file__).resolve().parent.parent.parent / "bin")
    path_setup = (
        f'_hl_bin="{bin_path}"\n'
        '[[ ":$PATH:" != *":$_hl_bin:"* ]] && export PATH="$_hl_bin:$PATH"\n'
        'unset _hl_bin'
    )
    parts = [
        "# hl + hledger BASH completions",
        f"# Generated by hl completions v{VERSION}",
        "# Add to .bashrc:  eval \"$(hl completions)\"",
        "",
        path_setup,
        "",
        generate_hl_bash(),
        generate_hledger_bash(),
    ]
    return "\n".join(parts)


# ── Zsh generators ────────────────────────────────────────────────────


def generate_hl_zsh() -> str:
    """Return Zsh completion function text for the ``hl`` command."""
    alias_map: dict[str, str] = {}
    for cmd in _HL_COMMANDS:
        for alias in cmd["aliases"]:  # type: ignore[union-attr]
            alias_map[alias] = cmd["name"]  # type: ignore[index]

    subcmd_list: list[str] = []
    for cmd in _HL_COMMANDS:
        name = cmd["name"]
        aliases = cmd["aliases"]  # type: ignore[assignment]
        desc = str(name).replace("-", " ")
        subcmd_list.append(f"    '{name}:{desc}'")
        for a in aliases:
            subcmd_list.append(f"    '{a}:alias for {name}'")
    subcmd_block = "\n".join(subcmd_list)

    case_arms: list[str] = []
    for cmd in _HL_COMMANDS:
        name = cmd["name"]
        aliases = cmd["aliases"]  # type: ignore[assignment]
        opts = _HL_COMMAND_OPTIONS.get(name, [])  # type: ignore[arg-type]
        file_flags = _HL_FILE_FLAGS.get(name, [])  # type: ignore[arg-type]
        if not opts:
            continue

        patterns = [str(name)] + [str(a) for a in aliases]
        pattern_str = "|".join(patterns)

        args_specs: list[str] = []
        for opt in sorted(set(opts)):
            if opt in file_flags:
                args_specs.append(f"'{opt}[]:file:_files'")
            elif opt.startswith("--"):
                args_specs.append(f"'{opt}[]'")
            else:
                args_specs.append(f"'{opt}[]'")
        args_str = " \\\n                ".join(args_specs)

        arm = f"        {pattern_str})\n"
        arm += f"            _arguments -s \\\n                {args_str}\n"
        arm += f"            ;;"
        case_arms.append(arm)

    case_body = "\n".join(case_arms)
    global_flags = " ".join(sorted(set(_HL_GLOBAL_FLAGS)))

    return textwrap.dedent(f"""\
        #compdef hl
        _hl() {{
            local -a subcmds
            subcmds=(
        {subcmd_block}
            )

            if (( CURRENT == 2 )); then
                _describe 'hl command' subcmds
                compadd -- {global_flags}
            else
                local subcmd="${{words[2]}}"
                case "$subcmd" in
        {case_body}
                    *)
                        _files
                        ;;
                esac
            fi
        }}
        _hl "$@"
    """)


def generate_hledger_zsh() -> str:
    """Return Zsh completion function text for the ``hledger`` command."""
    dynamic = _discover_hledger_commands()
    commands = dynamic if dynamic else _HLEDGER_COMMANDS
    subcmd_list = "\n".join(f"    '{c}:{c}'" for c in sorted(commands))

    all_flags = sorted(set(
        _HLEDGER_GENERAL_FLAGS + _HLEDGER_OUTPUT_FLAGS + _HLEDGER_HELP_FLAGS,
    ))
    file_flags = {"-f", "--file", "--rules", "--conf"}
    flag_specs: list[str] = []
    for f in all_flags:
        if f in file_flags:
            flag_specs.append(f"'{f}[]:file:_files'")
        else:
            flag_specs.append(f"'{f}[]'")
    flags_str = " \\\n            ".join(flag_specs)

    return textwrap.dedent(f"""\
        #compdef hledger
        _hledger() {{
            local -a subcmds
            subcmds=(
        {subcmd_list}
            )

            if (( CURRENT == 2 )); then
                _describe 'hledger command' subcmds
            else
                _arguments -s \\
            {flags_str}
            fi
        }}
        _hledger "$@"
    """)


def generate_zsh() -> str:
    """Return combined Zsh completion functions for both hl and hledger."""
    bin_path = str(Path(__file__).resolve().parent.parent.parent / "bin")
    parts = [
        "# hl + hledger Zsh completions",
        f"# Generated by hl completions v{VERSION}",
        "# Add to .zshrc:  eval \"$(hl completions --shell zsh)\"",
        "",
        f'path=("{bin_path}" $path)',
        "",
        generate_hl_zsh(),
        generate_hledger_zsh(),
    ]
    return "\n".join(parts)


# ── Fish generators ───────────────────────────────────────────────────


def generate_hl_fish() -> str:
    """Return Fish completion commands for the ``hl`` command."""
    lines: list[str] = []

    for cmd in _HL_COMMANDS:
        name = cmd["name"]
        desc = str(name).replace("-", " ")
        lines.append(
            f"complete -c hl -f -n '__hl_needs_command' "
            f"-a '{name}' -d '{desc}'"
        )
        for alias in cmd["aliases"]:  # type: ignore[union-attr]
            lines.append(
                f"complete -c hl -f -n '__hl_needs_command' "
                f"-a '{alias}' -d 'alias for {name}'"
            )

    for flag in sorted(set(_HL_GLOBAL_FLAGS)):
        short = flag.lstrip("-")
        if flag.startswith("--"):
            lines.append(f"complete -c hl -l '{short}'")
        else:
            lines.append(f"complete -c hl -s '{short}'")

    for cmd in _HL_COMMANDS:
        name = cmd["name"]
        aliases = cmd["aliases"]  # type: ignore[assignment]
        opts = _HL_COMMAND_OPTIONS.get(name, [])  # type: ignore[arg-type]
        file_flags = set(_HL_FILE_FLAGS.get(name, []))  # type: ignore[arg-type]
        if not opts:
            continue

        conditions = [f"__fish_seen_subcommand_from {name}"]
        for a in aliases:
            conditions.append(f"__fish_seen_subcommand_from {a}")
        cond_str = "; or ".join(conditions)

        for opt in sorted(set(opts)):
            short_name = opt.lstrip("-")
            force_file = "-F" if opt in file_flags else ""
            if opt.startswith("--"):
                flag_part = f"-l '{short_name}'"
            else:
                flag_part = f"-s '{short_name}'"
            parts = [f"complete -c hl -n '{cond_str}'"]
            parts.append(flag_part)
            if force_file:
                parts.append(force_file)
            lines.append(" ".join(parts))

    needs_cmd_fn = textwrap.dedent("""\
        function __hl_needs_command
            set -l cmd (commandline -opc)
            test (count $cmd) -eq 1
        end
    """)

    return needs_cmd_fn + "\n".join(lines) + "\n"


def generate_hledger_fish() -> str:
    """Return Fish completion commands for the ``hledger`` command."""
    lines: list[str] = []
    dynamic = _discover_hledger_commands()
    commands = dynamic if dynamic else _HLEDGER_COMMANDS

    for cmd in sorted(commands):
        lines.append(
            f"complete -c hledger -f -n '__hledger_needs_command' "
            f"-a '{cmd}' -d '{cmd}'"
        )

    file_flags = {"-f", "--file", "--rules", "--conf"}
    all_flags = sorted(set(
        _HLEDGER_GENERAL_FLAGS + _HLEDGER_OUTPUT_FLAGS + _HLEDGER_HELP_FLAGS,
    ))
    for flag in all_flags:
        short_name = flag.lstrip("-")
        force_file = "-F" if flag in file_flags else ""
        if flag.startswith("--"):
            flag_part = f"-l '{short_name}'"
        else:
            flag_part = f"-s '{short_name}'"
        parts = ["complete -c hledger", flag_part]
        if force_file:
            parts.append(force_file)
        lines.append(" ".join(parts))

    needs_cmd_fn = textwrap.dedent("""\
        function __hledger_needs_command
            set -l cmd (commandline -opc)
            test (count $cmd) -eq 1
        end
    """)

    return needs_cmd_fn + "\n".join(lines) + "\n"


def generate_fish() -> str:
    """Return combined Fish completion commands for both hl and hledger."""
    bin_path = str(Path(__file__).resolve().parent.parent.parent / "bin")
    parts = [
        "# hl + hledger Fish completions",
        f"# Generated by hl completions v{VERSION}",
        "# Add to config.fish:  hl completions --shell fish | source",
        "",
        f'fish_add_path -g "{bin_path}"',
        "",
        generate_hl_fish(),
        generate_hledger_fish(),
    ]
    return "\n".join(parts)


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="hl completions",
        description="Print shell auto-complete functions for hl and hledger.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl completions                    # print bash completions
              hl completions --shell zsh        # print zsh completions
              hl completions --shell fish       # print fish completions
              hl completions --hl-only          # hl completions only
              hl completions --hledger-only     # hledger completions only
              eval "$(hl completions)"          # enable in current shell
        """),
    )


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--hl-only", action="store_true",
        help="Print only hl completions",
    )
    group.add_argument(
        "--hledger-only", action="store_true",
        help="Print only hledger completions",
    )
    parser.add_argument(
        "--shell", choices=["bash", "zsh", "fish"], default="bash",
        help="Shell format to generate (default: bash)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Enable verbose logging",
    )
    parser.add_argument(
        "--version", action="version",
        version=f"%(prog)s {VERSION}",
    )


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        _add_arguments(parser)
        args = parser.parse_args(argv)

        if args.verbose:
            logging.basicConfig(level=logging.DEBUG, format="%(levelname)s: %(message)s")

        generators = {
            "bash": (generate_hl_bash, generate_hledger_bash, generate_bash),
            "zsh": (generate_hl_zsh, generate_hledger_zsh, generate_zsh),
            "fish": (generate_hl_fish, generate_hledger_fish, generate_fish),
        }
        gen_hl, gen_hledger, gen_both = generators[args.shell]

        if args.hl_only:
            output = gen_hl()
        elif args.hledger_only:
            output = gen_hledger()
        else:
            output = gen_both()

        sys.stdout.write(output)
        return 0
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
