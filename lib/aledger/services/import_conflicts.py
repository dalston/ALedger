"""services.import_conflicts — duplicate-import conflict engine.

One shared matcher/renderer/merger for Web, CLI, TUI and OFX.
Definitions (never auto-merge a differing transaction):
  exact    same date, raw description, status, comment/tags and
           posting multiset (account, signed Decimal amount,
           commodity, cost) as an unconsumed journal transaction
           Auto-skipped, counted. Multiset-aware: N copies in
           the journal absorb N exact incoming copies; copy
           N+1 is new. Identical rows within one file are
           distinct bank purchases (both import); near variants
           within one file conflict against the earlier row.
  conflict a near match that differs in any field: date within
           3 days + same signed bank amount/commodity + similar
           normalised description; OR amount changed + very
           similar description within 3 days; OR same FITID /
           check number (bank identity) with any difference.
           Differing account/status/comment/tags/date/
           description/amount/pending(!)-vs-posted all surface
           as a chooser card. Nothing differing is merged or
           skipped silently by this module.
  clean    everything else (recurring same-amount purchases
           4+ days apart, same-day different merchants, ...).
Resolutions: 1 existing (keep journal, skip row), 2 new
replaces existing, 3 modified (merged, editable, replaces
existing), 4 not a duplicate (add new, keep existing).
Modified default merge: new date/description/amount/accounts,
existing comment parts + tags preserved, cleared (*) status
preserved, pending (!) cleared (the bank row has posted),
FITID preserved. Amounts are Decimal; errors carry no
financial data; nothing here logs or writes files.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..entry.journal_text import comment_tags
from ..journal import Transaction
from .description import normalize_description
from .import_conflict_values import (  # noqa: F401  (re-exported)
    CHOICES, ConflictError, bank_posting, build_modified,
    conflict_dict, counter_accounts, diff_fields,
    merged_transaction, posting_key,
    txn_render, valid_import_account)

__all__ = ["ConflictError", "ConflictMatcher", "classify_imports",
           "conflict_dict", "txn_render", "diff_fields",
           "merged_transaction", "build_modified",
           "normalize_resolutions", "valid_import_account",
           "extract_fitid", "CHOICES"]

_FITID_RE = re.compile(r"fitid:([^\s,;]+)", re.I)
_CHECK_RE = re.compile(r"check:([^\s,;]+)", re.I)
NEAR_DAYS = 3
_CHOICE_WORDS = {v: k for k, v in CHOICES.items()}
_CHOICE_WORDS.update({"skip": 1, "keep": 1, "new": 2,
                      "modify": 3, "not-duplicate": 4})


def extract_fitid(txn: Transaction, explicit: str = "") -> str:
    if explicit:
        return str(explicit).strip()
    m = _FITID_RE.search(txn.comment or "")
    return m.group(1) if m else ""


def _check_of(txn, explicit=""):
    if explicit:
        return str(explicit).strip()
    m = _CHECK_RE.search(txn.comment or "")
    return m.group(1) if m else ""


def _exact(a: Transaction, b: Transaction) -> bool:
    return (a.date == b.date and a.description == b.description
            and (a.status or "") == (b.status or "")
            and (a.comment or "") == (b.comment or "")
            and posting_key(a) == posting_key(b))


def _similarity(a: str, b: str) -> float:
    na, nb = normalize_description(a), normalize_description(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    jaccard = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    return max(jaccard, SequenceMatcher(None, na, nb).ratio())


class ConflictMatcher:
    """Sequential classification against journal + earlier rows."""

    def __init__(self, existing: list[Transaction],
                 bank_account: str):
        self.existing = list(existing)
        self.bank_account = bank_account
        self._consumed: set[int] = set()
        self._virtual: list[tuple[int, Transaction, str, str]] = []

    def _candidate(self, new, fitid, check):
        """Best conflict candidate or None. (score, kind, ref,
        txn, reasons) kind: 'journal'|'incoming'."""
        new_bank = bank_posting(new, self.bank_account)
        if new_bank is None:
            return None
        pool = [(i, t, "journal") for i, t in
                enumerate(self.existing)]
        pool += [(i, t, "incoming") for i, t, _f, _c
                 in self._virtual]
        best = None
        for ref, txn, kind in pool:
            if _exact(txn, new):
                continue  # exact copy: absorbed or a distinct
                # identical purchase, never a conflict
            bank = bank_posting(txn, self.bank_account)
            if bank is None:
                continue
            reasons = []
            days = abs((new.date - txn.date).days)
            same_amount = bank.money.amount == new_bank.money.amount \
                and bank.money.commodity == new_bank.money.commodity
            sim = _similarity(txn.description, new.description)
            fitid_match = bool(fitid) and fitid == extract_fitid(txn)
            check_match = bool(check) and check == _check_of(txn)
            if fitid_match:
                reasons.append("fitid")
            elif check_match and same_amount and days <= NEAR_DAYS:
                reasons.append("check-number")
            elif days <= NEAR_DAYS and same_amount and sim >= 0.72:
                reasons.append("near-date-same-amount")
            elif days <= NEAR_DAYS and not same_amount \
                    and bank.money.commodity == new_bank.money.commodity \
                    and (bank.money.amount == 0
                         or new_bank.money.amount == 0
                         or (bank.money.amount < 0)
                         == (new_bank.money.amount < 0)) \
                    and sim >= 0.88:
                reasons.append("amount-changed")
            else:
                continue
            if days:
                reasons.append("date-shift")
            if not same_amount:
                reasons.append("amount-changed")
            if txn.description != new.description:
                reasons.append("description")
            if counter_accounts(txn, self.bank_account) != \
                    counter_accounts(new, self.bank_account) \
                    or bank.account != new_bank.account:
                reasons.append("account")
            if (txn.status or "") != (new.status or ""):
                reasons.append("pending-posted"
                               if "!" in (txn.status, new.status)
                               else "status")
            if comment_tags(txn.comment or "") != \
                    comment_tags(new.comment or ""):
                reasons.append("tags")
            elif (txn.comment or "") != (new.comment or ""):
                reasons.append("comment")
            score = (3 if fitid_match else 0) \
                + (2 if same_amount else 0) + sim - days / 100.0
            if best is None or score > best[0]:
                best = (score, kind, ref, txn, reasons)
        return best

    def classify(self, index: int, new: Transaction, *,
                 fitid: str = "", check_number: str = "") -> dict:
        """{kind: exact|conflict|clean, ...}; records the row
        as a virtual candidate for later rows in the same file."""
        fitid = extract_fitid(new, fitid)
        check = _check_of(new, check_number)
        result = {"index": index, "kind": "clean",
                  "existing_index": None,
                  "existing_incoming_index": None, "conflict": None}
        for i, txn in enumerate(self.existing):
            if i not in self._consumed and _exact(txn, new):
                self._consumed.add(i)
                result.update(kind="exact", existing_index=i)
                break
        if result["kind"] == "clean":
            found = self._candidate(new, fitid, check)
            if found:
                _score, kind, ref, txn, reasons = found
                result["kind"] = "conflict"
                if kind == "journal":
                    result["existing_index"] = ref
                else:
                    result["existing_incoming_index"] = ref
                result["conflict"] = conflict_dict(
                    index, txn, new, self.bank_account,
                    existing_index=result["existing_index"],
                    existing_incoming_index=result[
                        "existing_incoming_index"],
                    reasons=reasons)
        self._virtual.append((index, new, fitid, check))
        return result


def classify_imports(existing, incoming, bank_account):
    """incoming: [(index, txn)] or [(index, txn, fitid, check)]."""
    matcher = ConflictMatcher(existing, bank_account)
    out = []
    for item in incoming:
        index, txn = item[0], item[1]
        fitid = item[2] if len(item) > 2 else ""
        check = item[3] if len(item) > 3 else ""
        out.append(matcher.classify(index, txn, fitid=fitid,
                                    check_number=check))
    return out


def normalize_resolutions(raw) -> dict[int, dict]:
    """{index: {choice, modified}} from API/CLI shapes:
    {i: 1..4 | 'existing'.. | {choice, modified}}."""
    if raw is None:
        return {}
    if isinstance(raw, list):
        raw = {r.get("index"): r for r in raw
               if isinstance(r, dict)}
    if not isinstance(raw, dict):
        raise ConflictError("import-conflict-resolution",
                            "conflict resolutions must be an object")
    out = {}
    for key, value in raw.items():
        try:
            index = int(key)
        except (TypeError, ValueError):
            raise ConflictError(
                "import-conflict-resolution",
                "conflict resolution index is invalid") from None
        if isinstance(value, bool):
            raise ConflictError("import-conflict-resolution",
                                "conflict choice is invalid")
        if isinstance(value, (int, str)):
            value = {"choice": value}
        if not isinstance(value, dict):
            raise ConflictError("import-conflict-resolution",
                                "conflict choice is invalid")
        choice = value.get("choice", value.get("resolution"))
        if isinstance(choice, str) and choice.strip().isdigit():
            choice = int(choice.strip())
        if isinstance(choice, str):
            choice = _CHOICE_WORDS.get(choice.strip().lower())
        if choice not in CHOICES:
            raise ConflictError(
                "import-conflict-resolution",
                "conflict choice must be 1, 2, 3 or 4")
        modified = value.get("modified")
        if modified is not None and not isinstance(modified, dict):
            raise ConflictError("import-conflict-resolution",
                                "modified values must be an object")
        out[index] = {"choice": choice, "modified": modified}
    return out
