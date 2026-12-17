"""services.accounts — account rename/merge, tree, balances.

Purpose: account-level domain operations shared by CLI, TUI, and
  Web: rename/merge everywhere, account tree with per-commodity
  ancestor rollup, flat per-account/per-commodity balances.
Public API: rename_account, merge_accounts, TreeNode, build_tree,
  flatten_tree, balances.
Depends on: core, journal, services.journal_store.
Depended on by: cli, tui, web.
Invariants: never sum across commodities; rename/merge write is
  backup -> atomic -> re-parse; balances() preserves the legacy
  web shape {account: {commodity: str}} and p.money semantics
  (inferred postings skipped) for API compatibility — tree uses
  effective() (cost) semantics. Named, not accidental.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.paths import journal_file, organization_root
from ..journal import Transaction, parse_file
from .journal_store import (BARE_POST_RE, POST_RE, backup_journal,
                            load_journal, validate_account)

__all__ = ["rename_account", "merge_accounts", "TreeNode",
           "build_tree", "flatten_tree", "balances"]

_POST_RE = POST_RE
_BARE_POST_RE = BARE_POST_RE
_RULES_GLOB = "*.rules"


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


def balances(organization: str, account_prefix: str = ""
             ) -> dict[str, dict[str, str]]:
    """Balances per account AND commodity. Never sums across commodities
    (a USD + BTC + ILS account has three separate balances)."""
    path = journal_file(organization)
    if not path.is_file():
        return {}
    from decimal import Decimal
    sums: dict[tuple[str, str], Decimal] = {}
    for txn in parse_file(path):
        for p in txn.postings:
            if p.money is None:
                continue
            if account_prefix and not p.account.startswith(account_prefix):
                continue
            key = (p.account, p.money.commodity)
            sums[key] = sums.get(key, Decimal(0)) + p.money.amount
    out: dict[str, dict[str, str]] = {}
    for (account, commodity), total in sorted(sums.items()):
        out.setdefault(account, {})[commodity] = str(total)
    return out
