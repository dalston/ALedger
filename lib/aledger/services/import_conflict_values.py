"""services.import_conflict_values — chooser renderings, diffs,
modified-merge construction and resolution validation for
services.import_conflicts (split for the 300-line cap).
Transactions-pane rendering: date, description + tags,
destination account + amount (services.txn_flow), full
postings, status/comment, journal text. Decimal only; coded
errors carry no financial data; nothing logs or writes.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from ..core.money import Money
from ..entry.journal_text import comment_tags
from ..journal import Posting, Transaction, clean_description, \
    render_transaction
from .txn_flow import flow_dict

__all__ = ["ConflictError", "txn_render", "diff_fields",
           "merged_transaction", "build_modified",
           "conflict_dict",
           "valid_import_account", "CHOICES", "bank_posting",
           "counter_accounts", "posting_key"]

CHOICES = {1: "existing", 2: "replace", 3: "modified", 4: "add"}
_CHOICE_WORDS = {v: k for k, v in CHOICES.items()}
_CHOICE_WORDS.update({"skip": 1, "keep": 1, "new": 2,
                      "modify": 3, "not-duplicate": 4})
_ACCOUNT_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9_-]*(:[A-Za-z0-9][A-Za-z0-9_-]*)*$")
_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class ConflictError(ValueError):
    """Coded conflict failure; message carries no row data."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def valid_import_account(account) -> bool:
    return isinstance(account, str) and len(account) <= 120 \
        and bool(_ACCOUNT_RE.match(account.strip()))


def _is_bank_like(account: str) -> bool:
    return account.startswith(("assets:bank:", "liabilities:"))


def bank_posting(txn: Transaction, bank_account: str):
    """Bank-side posting: import account, else first bank/card."""
    fallback = None
    for p in txn.postings:
        if p.money is None:
            continue
        if p.account == bank_account:
            return p
        if fallback is None and _is_bank_like(p.account):
            fallback = p
    return fallback


def counter_accounts(txn, bank_account):
    return sorted({p.account for p in txn.postings
                   if p.account != bank_account
                   and not _is_bank_like(p.account)})


def posting_key(txn):
    from collections import Counter
    return Counter(
        (p.account,
         str(p.money.amount) if p.money else None,
         p.money.commodity if p.money else None,
         str(p.cost.amount) if p.cost else None,
         p.cost.commodity if p.cost else None,
         p.comment or "")
        for p in txn.postings)


def txn_render(txn: Transaction, bank_account: str) -> dict:
    """Transactions-pane rendering: date, description + tags,
    destination account + amount (flow), plus full postings,
    status/comment and journal text for the chooser cards."""
    bank = bank_posting(txn, bank_account)
    counters = counter_accounts(txn, bank_account)
    return {
        "date": txn.date.isoformat(),
        "description": txn.description,
        "status": txn.status or "",
        "comment": txn.comment or "",
        "tags": comment_tags(txn.comment or ""),
        "bank_account": bank.account if bank else bank_account,
        "amount": str(bank.money.amount) if bank else "",
        "commodity": bank.money.commodity if bank else "USD",
        "account": counters[0] if len(counters) == 1 else
                   ("Split (%d)" % len(counters) if counters else ""),
        "accounts": counters,
        "postings": [{"account": p.account,
                      "amount": str(p.money.amount)
                      if p.money else None,
                      "commodity": p.money.commodity
                      if p.money else None,
                      "display": str(p.money) if p.money else ""}
                     for p in txn.postings],
        "flow": flow_dict(txn),
        "journal_text": render_transaction(txn),
    }


def diff_fields(existing: Transaction, new: Transaction,
                bank_account: str,
                modified: Transaction | None = None) -> dict:
    """{field: {existing, new[, modified]}} for differing fields."""
    er, nr = txn_render(existing, bank_account), \
        txn_render(new, bank_account)
    mr = txn_render(modified, bank_account) if modified else None
    out = {}
    for field in ("date", "description", "amount", "commodity",
                  "bank_account", "account", "status", "comment",
                  "tags"):
        if er[field] != nr[field] or (mr and mr[field] != er[field]):
            entry = {"existing": er[field], "new": nr[field]}
            if mr:
                entry["modified"] = mr[field]
            out[field] = entry
    if posting_key(existing) != posting_key(new):
        entry = {"existing": er["journal_text"],
                 "new": nr["journal_text"]}
        if mr:
            entry["modified"] = mr["journal_text"]
        out["postings"] = entry
    return out


def _comment_parts(comment: str) -> list[str]:
    return [p.strip() for p in (comment or "").split(",")
            if p.strip()]


def merged_transaction(existing: Transaction,
                       new: Transaction) -> Transaction:
    """Option-3 default: new bank values, existing comment/tags,
    cleared status kept, pending cleared (bank row posted)."""
    parts = _comment_parts(existing.comment)
    for part in _comment_parts(new.comment):
        if part not in parts:
            parts.append(part)
    status = new.status or ("*" if existing.status == "*" else "")
    return Transaction(date=new.date, description=new.description,
                       postings=list(new.postings),
                       comment=", ".join(parts), status=status)


def build_modified(existing: Transaction, new: Transaction,
                   edits: dict | None,
                   bank_account: str) -> Transaction:
    """Merged transaction with user edits applied + validated.
    Edits: date, description, amount (signed bank amount),
    commodity, account, bank_account, status, comment, tags.
    FITID comment parts always survive an edit."""
    base = merged_transaction(existing, new)
    edits = edits or {}
    if not isinstance(edits, dict):
        raise ConflictError("import-conflict-modified",
                            "modified values must be an object")
    bank = bank_posting(base, bank_account)
    amount = bank.money.amount if bank else Decimal(0)
    commodity = bank.money.commodity if bank else "USD"
    counters = counter_accounts(base, bank_account)
    account = counters[0] if len(counters) == 1 else ""
    day, desc = base.date, base.description
    status, comment = base.status, base.comment
    bank_acct = bank.account if bank else bank_account
    if "date" in edits:
        try:
            day = date.fromisoformat(str(edits["date"]))
        except ValueError:
            raise ConflictError(
                "import-conflict-modified",
                "modified date must be YYYY-MM-DD") from None
    if "description" in edits:
        raw = str(edits["description"] or "")
        if ";" in raw or "\n" in raw or "\r" in raw:
            raise ConflictError("import-conflict-modified",
                                "modified description is invalid")
        desc = clean_description(raw)
        if not desc:
            raise ConflictError("import-conflict-modified",
                                "modified description is required")
    if "amount" in edits:
        value = edits["amount"]
        if isinstance(value, bool) or isinstance(value, float):
            raise ConflictError("import-conflict-modified",
                                "modified amount must be a "
                                "decimal string")
        try:
            amount = Decimal(str(value).replace("$", "")
                             .replace(",", "").strip())
        except InvalidOperation:
            raise ConflictError("import-conflict-modified",
                                "modified amount is not a number"
                                ) from None
        if not amount.is_finite():
            raise ConflictError("import-conflict-modified",
                                "modified amount is not a number")
    if "commodity" in edits:
        commodity = str(edits["commodity"] or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3,10}", commodity):
            raise ConflictError("import-conflict-modified",
                                "modified commodity is invalid")
    if "account" in edits:
        account = str(edits["account"] or "").strip()
    if "bank_account" in edits:
        bank_acct = str(edits["bank_account"] or "").strip()
    if not valid_import_account(account) \
            or not valid_import_account(bank_acct) \
            or account == bank_acct:
        raise ConflictError("import-conflict-modified",
                            "modified account is invalid")
    if "status" in edits:
        status = str(edits["status"] or "")
        if status not in ("", "*", "!"):
            raise ConflictError("import-conflict-modified",
                                "modified status must be '', "
                                "'*' or '!'")
    if "comment" in edits or "tags" in edits:
        if "comment" in edits:
            raw = str(edits["comment"] or "")
            if any(c in raw for c in "\n\r;"):
                raise ConflictError("import-conflict-modified",
                                    "modified comment is invalid")
            parts = [p for p in _comment_parts(raw)
                     if not p.startswith("tag:")]
        else:
            parts = [p for p in _comment_parts(comment)
                     if not p.startswith("tag:")]
        tags = edits.get("tags", comment_tags(comment))
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        if not isinstance(tags, (list, tuple)):
            raise ConflictError("import-conflict-modified",
                                "modified tags must be a list")
        for tag in tags:
            if not _TAG_RE.match(str(tag).strip()):
                raise ConflictError("import-conflict-modified",
                                    "modified tag is invalid")
            parts.append(f"tag:{str(tag).strip()}")
        for part in _comment_parts(base.comment):
            if part.lower().startswith("fitid:") \
                    and part not in parts:
                parts.append(part)
        comment = ", ".join(dict.fromkeys(parts))
    money = Money(amount, commodity)
    return Transaction(date=day, description=desc, status=status,
                       comment=comment,
                       postings=[Posting(bank_acct, money),
                                 Posting(account, -money)])


def conflict_dict(index: int, existing: Transaction,
                  new: Transaction, bank_account: str, *,
                  existing_index=None, existing_incoming_index=None,
                  reasons=()) -> dict:
    modified = merged_transaction(existing, new)
    return {
        "index": index,
        "existing_index": existing_index,
        "existing_incoming_index": existing_incoming_index,
        "reasons": list(reasons),
        "existing": txn_render(existing, bank_account),
        "new": txn_render(new, bank_account),
        "modified": txn_render(modified, bank_account),
        "diffs": diff_fields(existing, new, bank_account, modified),
        "options": [
            {"choice": 1, "key": "existing",
             "label": "Keep existing — skip the new row"},
            {"choice": 2, "key": "replace",
             "label": "New replaces existing"},
            {"choice": 3, "key": "modified",
             "label": "Modify values, then replace existing"},
            {"choice": 4, "key": "add",
             "label": "Not a duplicate — add as new"}],
    }
