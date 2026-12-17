"""services.recategorize — bulk re-categorization plan/apply/history.

Purpose: plan bulk category changes from the categoriser, apply
  them as one text-level journal rewrite, and append hash-only
  correction history. Shared by CLI recategorize and Web edit.
Public API: plan_changes, apply_changes, history_record,
  append_history (legacy private aliases kept for adapters).
Depends on: categorize, core, journal, rules, services.journal_store.
Depended on by: recategorize_cmd (CLI adapter), web.edit_routes.
Invariants: keyword guess only fills uncategorized; replacing a
  real category needs rules/learned confidence; never moves to
  uncategorized; no descriptions/amounts in history (SHA-256 only).
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ..categorize import Categoriser, Categorization
from ..core.atomic import atomic_write
from ..core.paths import organization_root
from ..journal import Transaction
from ..rules import DEFAULT_ACCOUNT
from .journal_store import (BARE_POST_RE, POST_RE, counter_account,
                            txn_block_bounds)

__all__ = ["plan_changes", "apply_changes", "history_record",
           "append_history"]

# Keyword suggestions (0.7) may fill uncategorized only; replacing a
# real category requires rules/learned confidence.
_MIN_CONFIDENCE = {"uncategorized": 0.7, "categorized": 0.9}


def _merchant_key(description: str) -> str:
    """Normalised merchant key, matching rules.learn_mappings keys
    (uppercase, trailing store number dropped)."""
    key = re.sub(r"\s+#\S+$", "", (description or "").upper().strip())
    key = re.sub(r"\s+\d+$", "", key)
    return re.sub(r"\s+", " ", key).replace("|", " ").strip()


def _suggest(cat: Categoriser, learned: dict[str, str],
             description: str) -> Categorization:
    """Categoriser suggestion, with a learned-map fallback keyed by
    merchant key (the categoriser itself keys learned by exact
    description, which misses store-number variants)."""
    result = cat.categorise(description)
    if result.account == DEFAULT_ACCOUNT:
        account = learned.get(_merchant_key(description))
        if account and account != DEFAULT_ACCOUNT:
            return Categorization(account, "learned", 0.9)
    return result


def plan_changes(txns: list[Transaction], cat: Categoriser,
                 learned: dict[str, str], *, all_: bool = False
                 ) -> list[dict]:
    """Planned changes: {index, date, description, old_account,
    new_account, source, confidence}. Pure; writes nothing."""
    changes: list[dict] = []
    for i, txn in enumerate(txns):
        old = counter_account(txn)
        if old is None:
            continue  # split / bank-only / opening: never touched
        if old == DEFAULT_ACCOUNT:
            floor = _MIN_CONFIDENCE["uncategorized"]
        elif all_ and old.startswith("expenses:"):
            floor = _MIN_CONFIDENCE["categorized"]
        else:
            continue
        suggestion = _suggest(cat, learned, txn.description)
        if suggestion.account in (old, DEFAULT_ACCOUNT):
            continue
        if suggestion.confidence < floor:
            continue
        changes.append({
            "index": i, "date": txn.date.isoformat(),
            "description": txn.description, "old_account": old,
            "new_account": suggestion.account,
            "source": suggestion.source,
            "confidence": suggestion.confidence,
        })
    return changes


def _apply(text: str, txns: list[Transaction],
           changes: list[dict]) -> str:
    """Text-level rewrite of the planned counter-accounts, so
    comments, includes and formatting survive."""
    bounds = txn_block_bounds(text)
    if len(bounds) != len(txns):
        raise AledgerError(
            "internal",
            "transaction blocks do not align with parsed journal; "
            "nothing written")
    lines = text.splitlines()
    for change in changes:
        start, end = bounds[change["index"]]
        for i in range(start, end):
            if lines[i].lstrip().startswith(";"):
                continue
            m = POST_RE.match(lines[i]) or BARE_POST_RE.match(lines[i])
            if m and lines[i].startswith((" ", "\t")) \
                    and m.group(1).strip() == change["old_account"]:
                indent = lines[i][:len(lines[i])
                                   - len(lines[i].lstrip())]
                rest = m.group(2) if m.lastindex and m.lastindex >= 2 \
                    and m.group(2) else ""
                lines[i] = f"{indent}{change['new_account']}" + \
                    (f"  {rest}" if rest else "")
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def _history_record(change: dict, ts: str) -> dict:
    """One corrections.jsonl record: no description, no amount."""
    digest = hashlib.sha256(
        change["description"].encode("utf-8")).hexdigest()
    return {"ts": ts, "date": change["date"],
            "old_account": change["old_account"],
            "new_account": change["new_account"],
            "source": change["source"],
            "confidence": change["confidence"],
            "description_sha256": digest}


def _append_history(path: Path, records: list[dict]) -> None:
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    atomic_write(path, existing + "".join(
        json.dumps(r, sort_keys=True) + "\n" for r in records))


# Public names (adapters use these; privates above are the impl).
apply_changes = _apply
history_record = _history_record
append_history = _append_history
