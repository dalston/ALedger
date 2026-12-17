"""ops.completions — `aledger completions bash|zsh`.

Prints a shell completion script to stdout for the user to install
(e.g. `aledger completions bash > ~/.local/share/bash-completion/
completions/aledger`). The command list is hardcoded here — keep it
in sync with cli.py dispatch when commands are added. Nothing is
written to disk by this module.
"""
from __future__ import annotations

from ..core.errors import AledgerError

__all__ = ["COMMANDS", "FLAGS", "SUBCOMMANDS", "generate"]

COMMANDS = (
    "status", "doctor", "check", "init", "quickstart", "import",
    "categorize", "rules", "budget", "remote", "org",
    "organizations", "households", "accounts", "categories",
    "calendar",
    "classify", "forecast", "recategorize", "pipeline",
    "reconcile", "dedupe", "overlap", "merge", "preprocess",
    "latest", "journal-diff", "rules-diff", "ofx", "report",
    "chart", "tax-export", "burndown", "entry", "ai", "anomaly",
    "mcp-server", "web", "git", "backup", "restore",
    "completions", "workflow", "template",
)

FLAGS = (
    "--help", "--version", "--verbose", "-v", "--organization",
    "--household", "--json", "--yes", "--out", "--date",
    "--description", "--account", "--amount", "--from-account",
    "--tag", "--limit", "--daily", "--step", "--message",
    "--single-user", "--port", "--no-token", "--write",
    "--learn-rules", "--example", "--empty", "--force",
    "--install", "--uninstall", "--system", "--month", "--year",
    "--months", "--format", "--dry-run", "--all", "--learn",
    "--prefix", "--today", "--ascii", "--commodity", "--strict",
    "--ask", "--name", "--list", "--print", "--apply",
)

SUBCOMMANDS = {
    "git": ("init", "status", "commit", "log"),
    "workflow": ("list", "run", "add", "schedule"),
    "template": ("list", "add", "apply", "delete"),
    "entry": ("add", "list", "edit", "delete", "undo", "tag",
              "untag"),
    "org": ("create", "list", "show", "rename", "archive",
            "restore", "delete", "migrate"),
    "rules": ("list", "show", "generate", "edit"),
    "budget": ("init", "show", "rollover"),
    "completions": ("bash", "zsh"),
    "ai": ("expert", "anomaly"),
}


def _bash() -> str:
    commands = " ".join(COMMANDS)
    flags = " ".join(FLAGS)
    cases = "\n".join(
        f'        {cmd}) subs="{" ".join(subs)}" ;;'
        for cmd, subs in sorted(SUBCOMMANDS.items()))
    return f"""# aledger bash completion — install:
#   aledger completions bash > ~/.local/share/bash-completion/completions/aledger
_aledger() {{
    local cur prev words cword
    _init_completion 2>/dev/null || {{
        cur="${{COMP_WORDS[COMP_CWORD]}}"
        prev="${{COMP_WORDS[COMP_CWORD-1]}}"
        cword=$COMP_CWORD
    }}
    local commands="{commands}"
    local flags="{flags}"
    local subs=""
    if [ "$cword" -eq 1 ]; then
        COMPREPLY=( $(compgen -W "$commands $flags" -- "$cur") )
        return
    fi
    case "${{COMP_WORDS[1]}}" in
{cases}
    esac
    if [ "$cword" -eq 2 ] && [ -n "$subs" ]; then
        COMPREPLY=( $(compgen -W "$subs $flags" -- "$cur") )
    else
        COMPREPLY=( $(compgen -W "$flags" -- "$cur") )
        # fall back to filename completion for path arguments
        [ ${{#COMPREPLY[@]}} -eq 0 ] && _filedir 2>/dev/null
    fi
}}
complete -F _aledger aledger
"""


def _zsh() -> str:
    commands = " ".join(COMMANDS)
    flags = " ".join(FLAGS)
    cases = "\n".join(
        f"        {cmd}) subs=({' '.join(subs)}) ;;"
        for cmd, subs in sorted(SUBCOMMANDS.items()))
    return f"""#compdef aledger
# aledger zsh completion — install:
#   aledger completions zsh > "${{fpath[1]}}/_aledger"
_aledger() {{
    local -a commands flags subs
    commands=({commands})
    flags=({flags})
    if (( CURRENT == 2 )); then
        _describe 'aledger command' commands
        _describe 'aledger flag' flags
        return
    fi
    case "${{words[2]}}" in
{cases}
    esac
    if (( CURRENT == 3 )) && (( ${{#subs}} )); then
        _describe 'subcommand' subs
    fi
    _describe 'aledger flag' flags
    _files
}}
_aledger "$@"
"""


def generate(shell: str) -> str:
    if shell == "bash":
        return _bash()
    if shell == "zsh":
        return _zsh()
    raise AledgerError("usage",
                       f"unknown shell {shell!r}; use bash or zsh")
