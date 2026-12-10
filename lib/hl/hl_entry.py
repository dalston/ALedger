"""hl_entry — domain logic for the Quick Data Entry feature.

Provides the :class:`EntryDraft` model, autocomplete helpers,
validation, commit/undo flows, and journal-routing logic.  The
companion module :mod:`hl.hl_entry_tui` consumes this via callbacks.

Usage as library::

    from hl.hl_entry import (
        EntryDraft,
        build_autocomplete_index,
        autocomplete_description,
        autocomplete_account,
        autocomplete_amount,
        validate_draft,
        commit_draft,
        undo_last_commit,
    )

Stdlib only.  No external dependencies.
"""
from __future__ import annotations

import json
import logging
import os
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date as _date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from hl.hl_atomic import atomic_write_text
from hl.hl_models import Posting, Transaction

logger = logging.getLogger(__name__)

__all__ = [
    "EntryDraft",
    "build_autocomplete_index",
    "autocomplete_description",
    "autocomplete_account",
    "autocomplete_amount",
    "categorize",
    "validate_draft",
    "commit_draft",
    "undo_last_commit",
    "DEFAULT_ASSET_ACCOUNT",
    "DEFAULT_EXPENSE_ACCOUNT",
]

def _compute_default_asset_account() -> str:
    """Resolve the default asset account from the account registry.

    Falls back to a generic ``assets:checking`` if the registry is
    unavailable or misconfigured so that this module remains importable
    in test environments without ``etc/import.yaml``.
    """
    try:
        from hl.hl_accounts import load_accounts, primary_account
        accounts = load_accounts()
        primary = primary_account(accounts)
        if primary and primary.journal_account:
            return primary.journal_account
    except Exception:
        logger.debug("Could not resolve primary account; using fallback", exc_info=True)
    return "assets:checking"


DEFAULT_ASSET_ACCOUNT = _compute_default_asset_account()
DEFAULT_EXPENSE_ACCOUNT = "expenses:uncategorized"
_UNDO_RING_MAX = 50


# ── EntryDraft ──────────────────────────────────────────────────────────


@dataclass
class EntryDraft:
    """Working transaction state edited by :class:`EntryFormUI`.

    Defaults represent a typical expense: today, blank description,
    no amount, default checking account, uncategorized expense.
    The ``manual:true`` tag is always set so :func:`undo_last_commit`
    can identify entries it owns.
    """
    date: _date = field(default_factory=_date.today)
    description: str = ""
    amount: Optional[Decimal] = None
    asset_account: str = DEFAULT_ASSET_ACCOUNT
    expense_account: str = ""
    note: str = ""
    tags: dict[str, str] = field(
        default_factory=lambda: {"manual": "true", "source": "manual"}
    )
    source_hint: str = ""
    confidence: float = 0.0
    suggested_account: str = ""


# ── Autocomplete index ─────────────────────────────────────────────────


def build_autocomplete_index(transactions: list) -> dict:
    """Build an in-memory index from the journal's transactions.

    Returns dict with keys:
      * ``descriptions`` : list[str] — unique descriptions, recency-weighted
      * ``desc_to_accounts`` : dict[str, Counter[str]]
      * ``desc_to_amounts`` : dict[str, list[Decimal]]
      * ``accounts`` : Counter[str] — account → frequency
      * ``recent_descriptions`` : set[str] (last 90 days)
    """
    today = _date.today()
    cutoff = today - timedelta(days=90)
    descriptions: Counter[str] = Counter()
    recent: set[str] = set()
    desc_to_accounts: dict[str, Counter[str]] = defaultdict(Counter)
    desc_to_amounts: dict[str, list[Decimal]] = defaultdict(list)
    accounts: Counter[str] = Counter()

    for txn in transactions:
        desc = (txn.description or "").strip()
        if not desc:
            continue
        descriptions[desc] += 1
        try:
            d = datetime.strptime(txn.date, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            d = None
        if d and d >= cutoff:
            recent.add(desc)
            descriptions[desc] += 1  # recency boost
        for p in txn.postings:
            accounts[p.account] += 1
            if not p.account.startswith("assets:") and \
               not p.account.startswith("liabilities:") and \
               not p.account.startswith("equity:"):
                desc_to_accounts[desc][p.account] += 1
            if p.account.startswith("assets:") or \
               p.account.startswith("liabilities:"):
                amt = abs(p.numeric_amount)
                if amt > 0:
                    desc_to_amounts[desc].append(amt)

    return {
        "descriptions": [d for d, _ in descriptions.most_common()],
        "desc_to_accounts": desc_to_accounts,
        "desc_to_amounts": desc_to_amounts,
        "accounts": accounts,
        "recent_descriptions": recent,
    }


# Module-level cache keyed by (root_file, mtime).
_index_cache: dict[tuple[str, float], dict] = {}


def get_index(root_file: str, transactions: list) -> dict:
    """Return cached autocomplete index, rebuilding when file mtime changes."""
    try:
        mtime = os.path.getmtime(root_file)
    except OSError:
        mtime = 0.0
    key = (os.path.abspath(root_file), mtime)
    cached = _index_cache.get(key)
    if cached is not None:
        return cached
    idx = build_autocomplete_index(transactions)
    _index_cache.clear()
    _index_cache[key] = idx
    return idx


# ── Autocomplete callbacks ─────────────────────────────────────────────


def autocomplete_description(query: str, index: dict, limit: int = 8) -> list:
    """Case-insensitive substring match, recency-weighted, top ``limit``."""
    if index is None:
        return []
    q = (query or "").strip().lower()
    descriptions = index.get("descriptions", [])
    if not q:
        return descriptions[:limit]
    results = [d for d in descriptions if q in d.lower()]
    return results[:limit]


def autocomplete_account(
    query: str, prefix: str, index: dict, limit: int = 12,
) -> list:
    """Filter accounts by prefix and substring match, sort by frequency."""
    if index is None:
        return []
    q = (query or "").strip().lower()
    accounts: Counter = index.get("accounts", Counter())
    candidates = []
    for acct, count in accounts.most_common():
        if prefix and not acct.startswith(prefix):
            continue
        if q and q not in acct.lower():
            continue
        candidates.append(acct)
        if len(candidates) >= limit:
            break
    return candidates


def autocomplete_amount(description: str, index: dict) -> Optional[Decimal]:
    """Suggest amount from history.  Exact mode if ≥3 same; else median of last 5."""
    if not description or index is None:
        return None
    amounts = index.get("desc_to_amounts", {}).get(description.strip(), [])
    if not amounts:
        return None
    counter = Counter(amounts)
    most_common, count = counter.most_common(1)[0]
    if count >= 3:
        return most_common
    recent = amounts[-5:]
    try:
        return Decimal(str(statistics.median(recent)))
    except statistics.StatisticsError:
        return None


def categorize(
    draft: EntryDraft, index: dict,
) -> tuple[str, float, list]:
    """Suggest expense account from frequency of (description → account) pairs.

    Returns ``(account, confidence, alternates)``.  Confidence is
    ``count / total`` over postings to non-asset accounts for the
    matching description.  Falls back to ``expenses:uncategorized``.
    """
    if index is None:
        return (DEFAULT_EXPENSE_ACCOUNT, 0.0, [])
    desc = (draft.description or "").strip()
    desc_to_accounts: dict = index.get("desc_to_accounts", {})
    counter: Counter = desc_to_accounts.get(desc, Counter())
    if not counter:
        return (DEFAULT_EXPENSE_ACCOUNT, 0.0, [])
    total = sum(counter.values())
    ranked = counter.most_common()
    top, top_count = ranked[0]
    confidence = top_count / total if total else 0.0
    alternates = [a for a, _ in ranked[1:4]]
    return (top, confidence, alternates)


# ── Validation ──────────────────────────────────────────────────────────


def validate_draft(draft: EntryDraft) -> list:
    """Return a list of ``(field, message)`` tuples for invalid fields."""
    errors: list[tuple[str, str]] = []

    # Date
    d = getattr(draft, "date", None)
    if not isinstance(d, _date):
        errors.append(("date", "Date is required (YYYY-MM-DD)"))
    else:
        today = _date.today()
        if d < today - timedelta(days=730):
            errors.append(("date", "Date more than 2 years in the past"))
        if d > today + timedelta(days=30):
            errors.append(("date", "Date more than 30 days in the future"))

    # Description
    desc = (draft.description or "").strip()
    if not desc:
        errors.append(("description", "Description is required"))
    elif len(desc) > 200:
        errors.append(("description", "Description too long (max 200)"))

    # Amount
    amt = draft.amount
    if amt is None:
        errors.append(("amount", "Amount is required"))
    elif not isinstance(amt, Decimal):
        errors.append(("amount", "Invalid amount"))
    elif amt <= 0:
        errors.append(("amount", "Amount must be positive"))
    elif amt > Decimal("1000000"):
        errors.append(("amount", "Amount exceeds 1,000,000"))

    # Accounts
    expense = (draft.expense_account or "").strip()
    if not expense:
        errors.append(("expense_account", "Category is required"))
    elif ":" not in expense:
        errors.append(("expense_account", "Use full account path (a:b:c)"))

    asset = (draft.asset_account or "").strip()
    if not asset:
        errors.append(("asset_account", "Source account is required"))
    elif not (asset.startswith("assets:") or asset.startswith("liabilities:")):
        errors.append(
            ("asset_account",
             "Source must start with 'assets:' or 'liabilities:'")
        )

    return errors


# ── Commit / Undo ──────────────────────────────────────────────────────


def _format_transaction(draft: EntryDraft) -> str:
    """Render an EntryDraft as journal text (header + 2 postings + blank)."""
    amt = draft.amount or Decimal("0")
    note_part = ""
    tag_parts = []
    for k, v in (draft.tags or {}).items():
        tag_parts.append(f"{k}:{v}")
    note = (draft.note or "").strip()
    comment_bits = []
    if note:
        comment_bits.append(note)
    if tag_parts:
        comment_bits.append(" ".join(tag_parts))
    if comment_bits:
        note_part = "  ; " + "  ".join(comment_bits)
    header = f"{draft.date.isoformat()} {draft.description.strip()}{note_part}\n"
    asset_amt = f"$-{amt:,.2f}"
    expense_amt = f"${amt:,.2f}"
    asset_acct = draft.asset_account.strip()
    expense_acct = draft.expense_account.strip()
    width = max(len(asset_acct), len(expense_acct))
    pad_asset = max(4, 50 - len(asset_acct))
    pad_expense = max(4, 50 - len(expense_acct))
    line1 = f"    {asset_acct}{' ' * pad_asset}{asset_amt}\n"
    line2 = f"    {expense_acct}{' ' * pad_expense}{expense_amt}\n"
    _ = width  # silence unused
    return header + line1 + line2


def _draft_to_transaction(draft: EntryDraft) -> Transaction:
    """Convert EntryDraft to a Transaction (for hl_journal.insert_transaction)."""
    amt = draft.amount or Decimal("0")
    asset_amt = f"$-{amt:,.2f}"
    expense_amt = f"${amt:,.2f}"
    raw_text = _format_transaction(draft)
    raw_lines = raw_text.splitlines(keepends=True)
    txn = Transaction(
        date=draft.date.isoformat(),
        description=draft.description.strip(),
        status="",
        code="",
        postings=[
            Posting(account=draft.asset_account.strip(),
                    amount=asset_amt, raw=""),
            Posting(account=draft.expense_account.strip(),
                    amount=expense_amt, raw=""),
        ],
        raw_lines=raw_lines,
        tags=dict(draft.tags or {}),
    )
    return txn


def _undo_path(journal_root: str) -> str:
    base = os.path.dirname(os.path.abspath(journal_root)) or "."
    return os.path.join(base, "state", "entry-undo.json")


def _load_undo_ring(path: str) -> list:
    try:
        with open(path, "r") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except (OSError, ValueError):
        pass
    return []


def _save_undo_ring(path: str, ring: list) -> None:
    payload = json.dumps(ring[-_UNDO_RING_MAX:], indent=2)
    atomic_write_text(path, payload)


def commit_draft(
    draft: EntryDraft, journal_root: str,
) -> Transaction:
    """Validate and append the draft to the journal.

    Raises :class:`ValueError` on validation errors.  Returns the
    inserted :class:`Transaction` with ``file_path``, ``line_number``,
    and ``end_line`` populated.
    """
    errors = validate_draft(draft)
    if errors:
        raise ValueError(f"Invalid draft: {errors}")

    from hl.hl_journal import insert_transaction, resolve_year_file
    target_file = resolve_year_file(draft.date, journal_root)
    txn = _draft_to_transaction(draft)
    line_no, end_line = insert_transaction(target_file, txn)
    txn.file_path = target_file
    txn.line_number = line_no
    txn.end_line = end_line

    # Snapshot for undo.
    snapshot = "".join(txn.raw_lines)
    ring = _load_undo_ring(_undo_path(journal_root))
    ring.append({
        "ts": datetime.now().isoformat(timespec="seconds"),
        "file": target_file,
        "line": line_no,
        "end_line": end_line,
        "date": txn.date,
        "description": txn.description,
        "snapshot": snapshot,
    })
    try:
        _save_undo_ring(_undo_path(journal_root), ring)
    except OSError as exc:
        logger.warning("Failed to persist undo ring: %s", exc)

    return txn


def undo_last_commit(journal_root: str) -> Optional[Transaction]:
    """Pop the newest manual commit and remove it from its journal file.

    Returns the deleted Transaction (with original line numbers) or
    ``None`` if the ring is empty or the target block can't be located.
    """
    path = _undo_path(journal_root)
    ring = _load_undo_ring(path)
    if not ring:
        return None
    entry = ring.pop()
    snapshot = entry.get("snapshot", "")
    target = entry.get("file", "")
    if not snapshot or not target or not os.path.isfile(target):
        _save_undo_ring(path, ring)
        return None

    try:
        with open(target, "r") as f:
            content = f.read()
    except OSError as exc:
        logger.error("Failed to read %s for undo: %s", target, exc)
        return None

    idx = content.find(snapshot)
    if idx < 0:
        # Try with trailing newline trimmed.
        idx = content.find(snapshot.rstrip() + "\n")
    if idx < 0:
        logger.warning("Undo snapshot not found in %s; skipping.", target)
        _save_undo_ring(path, ring)
        return None

    new_content = content[:idx] + content[idx + len(snapshot):]
    atomic_write_text(target, new_content)
    _save_undo_ring(path, ring)

    # Build a synthetic Transaction representing what was removed.
    txn = Transaction(
        date=str(entry.get("date", "")),
        description=str(entry.get("description", "")),
        status="",
        code="",
        file_path=target,
        line_number=int(entry.get("line", 0)),
        end_line=int(entry.get("end_line", 0)),
        raw_lines=snapshot.splitlines(keepends=True),
    )
    return txn


# ── CLI ─────────────────────────────────────────────────────────────────


def main(argv: Optional[list] = None) -> int:
    import argparse
    p = argparse.ArgumentParser(
        prog="python -m hl.hl_entry",
        description="Foundations for Quick Data Entry",
    )
    p.add_argument("--check", action="store_true",
                   help="self-check and exit 0/1")
    args = p.parse_args(argv)
    if args.check:
        d = EntryDraft(
            description="Test", amount=Decimal("12.34"),
            expense_account="expenses:food:grocery",
        )
        errs = validate_draft(d)
        if errs:
            print(f"validate_draft failed: {errs}", flush=True)
            return 1
        idx = build_autocomplete_index([])
        if "descriptions" not in idx:
            return 1
        print("ok")
        return 0
    p.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
