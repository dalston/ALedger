"""mcp.hledger — allowlisted hledger query (no shell, ever).

Purpose: let an MCP client run read-only hledger reports against one
organization's journal without flag injection (legacy S5: the old MCP
split an LLM string and passed flags through, so `-f /etc/...` or
`-o file` were reachable).
Invariants (attack cases in tests_new/test_mcp.py):
  - argv list only; the journal is injected by us as `-f <org journal>`
    and callers cannot supply -f/--file/-o/--output/--rules-file or
    any flag outside {--begin,--end,--period,-p,--depth}.
  - Subcommands allowlisted: bal, reg, print, check, accounts.
  - Flag values regex-validated; query terms are single argv entries
    (a string is ONE term, never split on whitespace), each matching
    a strict account/query pattern, never starting with '-'.
  - Missing binary is a coded ToolError, not a crash; output capped;
    environment scrubbed to PATH + HOME=<data root>.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

__all__ = ["validate_hledger_args", "run_hledger",
           "HLEDGER_COMMANDS"]

HLEDGER_COMMANDS = frozenset({"bal", "reg", "print", "check", "accounts"})
_TERM_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_:.\-/*+()\[\]|^$<>=!]*$")
_DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
_PERIOD_RE = re.compile(
    r"^(daily|weekly|monthly|quarterly|yearly|\d{4}(-\d{2}(-\d{2})?)?"
    r"(\.\.\d{4}(-\d{2}(-\d{2})?)?)?)$")
_OUTPUT_CAP = 200_000


class HledgerError(Exception):
    """Coded refusal; message carries no user input/financial data."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _bad(message: str) -> HledgerError:
    return HledgerError("hledger_not_allowed", message)


def _flag_pairs(flags) -> list[tuple[str, object]]:
    if flags is None:
        return []
    if isinstance(flags, dict):
        return [(str(k), v) for k, v in flags.items()]
    if not isinstance(flags, list):
        raise _bad("flags must be object/array")
    pairs, i = [], 0
    while i < len(flags):
        item = flags[i]
        if not isinstance(item, str):
            raise _bad("flags must be strings")
        if "=" in item and item.startswith("--"):
            pairs.append(tuple(item.split("=", 1)))
            i += 1
        elif item.startswith("-") and i + 1 < len(flags):
            pairs.append((item, flags[i + 1]))
            i += 2
        else:
            raise _bad("unrecognised flag form")
    return pairs


def validate_hledger_args(command, flags, terms) -> list[str]:
    """Validate caller input; return argv tail [command, flags, terms]."""
    if not isinstance(command, str) or command not in HLEDGER_COMMANDS:
        raise _bad("command must be bal|reg|print|check|accounts")
    argv = [command]
    for flag, value in _flag_pairs(flags):
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise _bad("flag value must be scalar")
        value = str(value)
        if flag in ("--begin", "--end"):
            if not _DATE_RE.match(value):
                raise _bad("bad date value")
            argv += [flag, value]
        elif flag in ("--period", "-p"):
            if not _PERIOD_RE.match(value):
                raise _bad("bad period value")
            argv += ["--period", value]
        elif flag == "--depth":
            if not re.match(r"^\d{1,2}$", value) or int(value) > 10:
                raise _bad("bad depth value")
            argv += [flag, value]
        else:  # -f/--file/-o/--output/--rules-file/anything else
            raise _bad("flag is not allowlisted")
    if terms is None:
        term_list: list = []
    elif isinstance(terms, str):
        term_list = [terms]  # one term; never split on whitespace
    elif isinstance(terms, list):
        term_list = terms
    else:
        raise _bad("terms must be array/string")
    if len(term_list) > 20:
        raise _bad("too many query terms")
    for term in term_list:
        if not isinstance(term, str) or len(term) > 200 \
                or not _TERM_RE.match(term):
            raise _bad("invalid query term")
        argv.append(term)
    return argv


def run_hledger(journal: Path, root: Path, command, flags, terms,
                binary: str | None = None, runner=subprocess.run) -> dict:
    """Run one validated query. ``binary=''`` forces 'absent' (tests);
    ``binary=None`` looks hledger up on PATH."""
    tail = validate_hledger_args(command, flags, terms)
    if not journal.is_file():
        raise HledgerError("journal_not_found",
                           "no journal for organization")
    if binary is None:
        binary = shutil.which("hledger") or ""
    if not binary:
        raise HledgerError("hledger_not_found",
                           "hledger binary not found on PATH (optional; "
                           "built-in reports/check do not need it)")
    argv = [binary, "-f", str(journal), *tail]  # -f injected by us only
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(root)}
    try:
        proc = runner(argv, capture_output=True, text=True, timeout=30,
                      shell=False, env=env, cwd=str(root))
    except FileNotFoundError:
        raise HledgerError("hledger_not_found",
                           "hledger binary not found on PATH (optional; "
                           "built-in reports/check do not need it)") from None
    except subprocess.TimeoutExpired:
        raise HledgerError("hledger_timeout",
                           "hledger query timed out") from None
    return {"command": tail[0], "exit_code": proc.returncode,
            "stdout": proc.stdout[:_OUTPUT_CAP],
            "stderr": proc.stderr[:_OUTPUT_CAP],
            "truncated": len(proc.stdout) > _OUTPUT_CAP
            or len(proc.stderr) > _OUTPUT_CAP}
