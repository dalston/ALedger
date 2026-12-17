"""services.classify — uncategorized queue + apply + learn.

Purpose: narrow classify-queue eligibility (single counter-account
  is expenses:uncategorized), suggestion per item, applying a
  classification, and saving a learned rule on explicit confirm.
Public API: QueueItem, classify_queue, apply_classification,
  save_learned_rule.
Depends on: categorize, core, journal, rules, services.journal_store.
Depended on by: tui classify, cli recategorize, web categorize.
Invariants: write is backup -> atomic -> re-parse; learned rule
  only when caller confirmed and no specific rule already matches.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..categorize import Categoriser, Categorization
from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.paths import organization_root
from ..journal import Transaction, parse_file
from ..rules import DEFAULT_ACCOUNT, learn_mappings
from .journal_store import (BARE_POST_RE, POST_RE, backup_journal,
                            counter_account, load_journal, load_rules,
                            txn_block_bounds, validate_account)

__all__ = ["QueueItem", "classify_queue", "apply_classification",
           "save_learned_rule"]


@dataclass
class QueueItem:
    index: int  # index into the journal's transaction list
    txn: Transaction
    suggestion: Categorization


def classify_queue(organization: str) -> tuple[list[Transaction],
                                                list[QueueItem]]:
    """(all transactions, queue) for an organization."""
    _, _, txns = load_journal(organization)
    rules = load_rules(organization)
    learned = {k: v for k, (v, _n) in
               learn_mappings(txns, rules).items()}
    cat = Categoriser(rules, learned)
    queue: list[QueueItem] = []
    for i, txn in enumerate(txns):
        if counter_account(txn) == DEFAULT_ACCOUNT:
            queue.append(QueueItem(i, txn, cat.categorise(txn.description)))
    return txns, queue


def apply_classification(organization: str, index: int, account: str,
                         *, learn: bool = False) -> dict:
    """Set the counter-account of transaction `index` to `account`.
    Returns {backup, description_key, rule_saved}. With learn=True,
    also appends a learned rule (caller confirms first — see
    classify.py); rule_saved is False when an existing rule already
    matches the description (no duplicate written)."""
    validate_account(account)
    path, text, txns = load_journal(organization)
    if not 0 <= index < len(txns):
        raise AledgerError("bad-input", f"no transaction {index}")
    txn = txns[index]
    old = counter_account(txn)
    if old is None:
        raise AledgerError(
            "bad-input",
            f"transaction {index} has no single counter-account")
    if old == account:
        return {"backup": "", "description_key": txn.description,
                "rule_saved": False}
    bounds = txn_block_bounds(text)
    if index >= len(bounds):
        raise AledgerError("internal", "transaction block not found")
    lines = text.splitlines()
    start, end = bounds[index]
    changed = False
    for i in range(start, end):
        if lines[i].lstrip().startswith(";"):
            continue
        m = POST_RE.match(lines[i]) or BARE_POST_RE.match(lines[i])
        if m and lines[i].startswith((" ", "\t")):
            if m.group(1).strip() == old:
                indent = lines[i][:len(lines[i]) - len(lines[i].lstrip())]
                rest = m.group(2) if m.lastindex and m.lastindex >= 2 \
                    and m.group(2) else ""
                lines[i] = f"{indent}{account}" + \
                    (f"  {rest}" if rest else "")
                changed = True
    if not changed:
        raise AledgerError("internal", "counter-account line not found")
    backup = backup_journal(path)
    atomic_write(path, "\n".join(lines)
                 + ("\n" if text.endswith("\n") else ""))
    parse_file(path)  # re-parse: raises if the rewrite unbalanced it
    rule_saved = False
    if learn:
        rule_saved = save_learned_rule(
            organization, txn.description, account) is not None
    return {"backup": str(backup), "description_key": txn.description,
            "rule_saved": rule_saved}


def save_learned_rule(organization: str, description: str,
                      account: str) -> Path | None:
    """Append a merchant rule to rules/learned.rules, unless a
    specific existing rule already matches the description. (The
    rules file's bare default does not count — it matches everything,
    so checking it would block every learned rule.) Returns the file
    path, or None when skipped as a duplicate."""
    rules = load_rules(organization)
    if any(r.matches(description) for r in rules.rules):
        return None
    key = re.sub(r"\s+#\S+$", "", description.upper().strip())
    key = re.sub(r"\s+\d+$", "", key)
    key = re.sub(r"\s+", " ", key).replace("|", " ").strip()
    out = organization_root(organization) / "rules" / "learned.rules"
    text = ""
    if out.is_file():
        text = out.read_text(encoding="utf-8")
    else:
        text = ("# Learned rules — confirmed in `aledger classify`.\n"
                "# Edit this file by hand — rules are plain text.\n"
                "fields date,description,amount\n"
                "date-format %m/%d/%Y\n\n")
    text += (f"# {key} — confirmed {date.today().isoformat()}\n"
             f"if {key}\n account2 {account}\n\n")
    atomic_write(out, text)
    return out
