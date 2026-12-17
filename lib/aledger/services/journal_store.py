"""services.journal_store — journal/rules loading + text rewrites.

Purpose: the one place interfaces load an organization's journal
  and rules, validate account names, back up before writes, and
  locate transaction blocks for text-level rewrites.
Public API: load_journal, load_rules, validate_account,
  backup_journal, counter_account, txn_block_bounds, POST_RE,
  BARE_POST_RE.
Depends on: core, journal, rules. Depended on by: services.*,
  cli, tui, web, entry, mcp.
Invariants: writes elsewhere are backup -> atomic -> re-parse;
  includes/comments/directives survive text rewrites; no amounts
  or descriptions in errors/logs.
"""
from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path

from ..core.accounts import is_valid_account
from ..core.dates import backup_stamp
from ..core.errors import AledgerError
from ..core.paths import journal_file, organization_root
from ..journal import Transaction, parse_journal
from ..rules import Rules, parse_rules

__all__ = ["load_journal", "load_rules", "validate_account",
           "backup_journal", "counter_account", "txn_block_bounds",
           "POST_RE", "BARE_POST_RE"]

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+(.*)$")
POST_RE = re.compile(r"^\s+(\S.*?)\s{2,}(\S.*)$")
BARE_POST_RE = re.compile(r"^\s+(\S.*?)\s*$")
_RULES_GLOB = "*.rules"


def load_journal(organization: str) -> tuple[Path, str, list[Transaction]]:
    """(path, raw text, parsed transactions) for an organization."""
    path = journal_file(organization)
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    text = path.read_text(encoding="utf-8")
    return path, text, parse_journal(text)


def load_rules(organization: str) -> Rules:
    """Merged rules for an organization (all *.rules, first file wins
    per rule order — same single parser, same syntax)."""
    rules_dir = organization_root(organization) / "rules"
    text = ""
    for f in sorted(rules_dir.glob(_RULES_GLOB)):
        text += f.read_text(encoding="utf-8") + "\n"
    return parse_rules(text) if text.strip() else Rules()


def validate_account(account: str) -> None:
    """Raise AledgerError('bad-input') unless the account is a valid
    hledger-style account name (colon-separated segments)."""
    if not is_valid_account(account):
        raise AledgerError(
            "bad-input",
            f"invalid account {account!r} (hint: use "
            "colon-separated segments, e.g. expenses:food:grocery)")


def backup_journal(path: Path) -> Path:
    """Copy the journal to main.journal.bak-YYYYMMDD-HHMMSS."""
    stamp = backup_stamp()
    backup = path.with_name(f"{path.name}.bak-{stamp}")
    shutil.copy2(path, backup)
    return backup


def counter_account(txn: Transaction) -> str | None:
    """The single non-bank counter-account, or None (split / bank-only
    / opening). Bank postings are assets:bank:*; everything else is a
    counter-account."""
    counter = {p.account for p in txn.postings
               if not p.account.startswith("assets:bank:")}
    return next(iter(counter)) if len(counter) == 1 else None


def txn_block_bounds(text: str) -> list[tuple[int, int]]:
    """(start_line, end_line) of each transaction block in the text."""
    starts = [i for i, line in enumerate(text.splitlines())
              if _DATE_RE.match(line)]
    bounds = []
    for j, start in enumerate(starts):
        end = starts[j + 1] if j + 1 < len(starts) else len(text.splitlines())
        bounds.append((start, end))
    return bounds
