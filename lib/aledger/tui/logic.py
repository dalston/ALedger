"""tui.logic — TTY-free logic for the TUIs. No curses here.

Purpose: journal reads/writes + account-tree computation that the
curses screens call. Classify-queue logic lives in tui/queue.py,
calendar computation in tui/calendar.py. Every function here is
unit-testable headless.
Invariants:
  - Writes are text-level rewrites of main.journal (posting account
    lines only), so includes, comments, commodity/D/P directives and
    formatting survive. A write is: backup -> atomic_write -> re-parse
    (balance check). Never sum across commodities.
  - No financial data in errors/logs: messages carry counts and
    account names only when the user typed them, never amounts or
    descriptions (see core/logging.redact).
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.money import Money
from ..core.paths import journal_file, organization_root
from ..journal import Transaction, parse_file, parse_journal
from ..rules import Rules, parse_rules

__all__ = ["TreeNode", "load_journal", "build_tree",
           "flatten_tree", "format_balances", "validate_account",
           "rename_account", "merge_accounts", "load_rules",
           "backup_journal", "counter_account", "txn_block_bounds",
           "POST_RE", "BARE_POST_RE"]

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+(.*)$")
POST_RE = re.compile(r"^\s+(\S.*?)\s{2,}(\S.*)$")
BARE_POST_RE = re.compile(r"^\s+(\S.*?)\s*$")
# Private aliases (same regexes; logic.py itself uses the short names).
_POST_RE = POST_RE
_BARE_POST_RE = BARE_POST_RE
_ACCOUNT_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9 _\-]*(:[A-Za-z0-9][A-Za-z0-9 _\-]*)*$")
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
    if not account or not _ACCOUNT_RE.match(account):
        raise AledgerError(
            "bad-input",
            f"invalid account {account!r} (hint: use "
            "colon-separated segments, e.g. expenses:food:grocery)")


def backup_journal(path: Path) -> Path:
    """Copy the journal to main.journal.bak-YYYYMMDD-HHMMSS."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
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


def _rewrite_posting_accounts(text: str, mapping: dict[str, str]) -> str:
    """Replace posting accounts by exact account or account prefix
    (old -> new, and old:child -> new:child). Non-posting lines pass
    through untouched."""
    out: list[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith(";"):
            out.append(line)
            continue
        m = _POST_RE.match(line) or _BARE_POST_RE.match(line)
        if m and (line.startswith((" ", "\t"))):
            acct = m.group(1).strip()
            new = _remap(acct, mapping)
            if new != acct:
                # Rebuild with the original spacing: indent + account
                # + the original separator/amount (group 2, if any).
                indent = line[:len(line) - len(line.lstrip())]
                rest = m.group(2) if m.lastindex and m.lastindex >= 2 \
                    and m.group(2) else ""
                line = f"{indent}{new}" + (f"  {rest}" if rest else "")
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def _remap(account: str, mapping: dict[str, str]) -> str:
    for old, new in mapping.items():
        if account == old:
            return new
        if account.startswith(old + ":"):
            return new + account[len(old):]
    return account


def _rewrite_rules_file(path: Path, mapping: dict[str, str]) -> int:
    """Rewrite account2 lines in one rules file. Returns rules changed."""
    if not path.is_file():
        return 0
    changed = 0
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(\s*account2\s+)(\S.*?)(\s*)$", line)
        if m:
            new = _remap(m.group(2).strip(), mapping)
            if new != m.group(2).strip():
                changed += 1
                line = f"{m.group(1)}{new}{m.group(3)}"
        out.append(line)
    if changed:
        atomic_write(path, "\n".join(out) + "\n")
    return changed


def rename_account(organization: str, old: str, new: str,
                   *, update_rules: bool = True) -> dict:
    """Rename an account everywhere (journal postings + rules files).
    Returns {backup, postings, rules_changed}. Raises AledgerError
    on a missing account or an invalid new name."""
    validate_account(new)
    path, text, txns = load_journal(organization)
    count = sum(1 for t in txns for p in t.postings
                if p.account == old or p.account.startswith(old + ":"))
    if count == 0:
        raise AledgerError("not-found", f"account {old!r} not in journal")
    backup = backup_journal(path)
    new_text = _rewrite_posting_accounts(text, {old: new})
    atomic_write(path, new_text)
    parse_file(path)  # re-parse: raises if the rewrite unbalanced it
    rules_changed = 0
    if update_rules:
        rules_dir = organization_root(organization) / "rules"
        for f in sorted(rules_dir.glob(_RULES_GLOB)):
            rules_changed += _rewrite_rules_file(f, {old: new})
    return {"backup": str(backup), "postings": count,
            "rules_changed": rules_changed}


def merge_accounts(organization: str, source: str, target: str) -> dict:
    """Merge source into target (same rewrite as rename)."""
    validate_account(target)
    return rename_account(organization, source, target)


# --- categories: account tree --------------------------------------------

@dataclass
class TreeNode:
    name: str  # full account path, "" for the root
    balances: dict[str, Decimal] = field(default_factory=dict)
    count: int = 0
    children: dict[str, "TreeNode"] = field(default_factory=dict)


def build_tree(txns: list[Transaction]) -> TreeNode:
    """Account tree; every ancestor accumulates its postings' balances
    per commodity (never summed across commodities)."""
    root = TreeNode("")
    for txn in txns:
        for p in txn.postings:
            eff = p.effective()
            if eff is None:
                continue
            node = root
            for seg in p.account.split(":"):
                node = node.children.setdefault(
                    seg, TreeNode(
                        f"{node.name}:{seg}" if node.name else seg))
                node.balances[eff.commodity] = node.balances.get(
                    eff.commodity, Decimal(0)) + eff.amount
                node.count += 1
    return root


def flatten_tree(root: TreeNode, collapsed: set[str] | None = None
                 ) -> list[tuple[TreeNode, int]]:
    """Depth-first (account, depth) rows. `collapsed` holds the
    accounts whose children are hidden (None = all expanded)."""
    collapsed = collapsed if collapsed is not None else set()
    rows: list[tuple[TreeNode, int]] = []

    def walk(node: TreeNode, depth: int) -> None:
        for child in sorted(node.children.values(), key=lambda n: n.name):
            rows.append((child, depth))
            if child.name not in collapsed:
                walk(child, depth + 1)
    walk(root, 0)
    return rows


def format_balances(balances: dict[str, Decimal]) -> str:
    """'USD $1,234.56 · ILS ₪100.00' — one part per commodity."""
    return " · ".join(str(Money(amount, commodity))
                      for commodity, amount in sorted(balances.items()))
