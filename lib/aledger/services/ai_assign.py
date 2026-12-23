"""services.ai_assign — AI Auto-Assign (single + bulk).

Ask AI on a transaction row / Bulk Edit AI option: the model
is fed the FULL current account list as primary options and
may propose a new account only when none fits (ai.suggest
prompt + validation). Apply rule (documented, David Dec 22):
existing account applies at confidence >= 0.60; a NEW account
applies only at >= 0.80; below threshold the recommendation
is returned as a proposal and NOTHING is written. Applied
assignments go through services.bulk_edit account_map: one
commit, one undo record labelled 'AI assign to <account>'
(single) / 'AI auto-assign N transactions' (bulk), so the
status-bar Undo and Ctrl+Z restore the whole batch.
Counter-account side only (destination for expenses, source
for income); splits are skipped, never partially edited.
Only scrubbed descriptions + account names reach Ollama.
"""
from __future__ import annotations

from ..ai.suggest import (SuggestError, default_candidates,
                          suggest_account)
from ..core.errors import AledgerError
from .bulk_edit import bulk_edit
from .journal_store import counter_account, load_journal

__all__ = ["ai_auto_assign", "APPLY_CONFIDENCE",
           "NEW_ACCOUNT_CONFIDENCE", "MAX_INDEXES"]
APPLY_CONFIDENCE = 0.60
NEW_ACCOUNT_CONFIDENCE = 0.80
MAX_INDEXES = 200


def _bad(message: str):
    raise AledgerError("bad-input", message)


def ai_auto_assign(organization: str, indexes, *,
                   client=None) -> dict:
    """Recommend + (threshold permitting) assign each index.

    Returns {assigned:[{index,account,confidence,is_new,
    rationale}], proposals:[...below threshold, not applied],
    skipped:[{index,reason}], changed_indexes, history_label}.
    SuggestError propagates (coded Ollama failures)."""
    if not isinstance(indexes, (list, tuple)) or not indexes:
        _bad("indexes must be a non-empty list")
    if len(indexes) > MAX_INDEXES:
        _bad(f"too many transactions (max {MAX_INDEXES})")
    wanted = []
    for value in indexes:
        if isinstance(value, bool) or not isinstance(value, int):
            _bad("indexes must be integers")
        if value not in wanted:
            wanted.append(value)
    _path, _text, txns = load_journal(organization)
    candidates = default_candidates(organization)
    assigned, proposals, skipped, amap = [], [], [], {}
    for index in wanted:
        if not 1 <= index <= len(txns):
            skipped.append({"index": index,
                            "reason": "no such transaction"})
            continue
        txn = txns[index - 1]
        counter = counter_account(txn)
        if counter is None:
            skipped.append({"index": index,
                            "reason": "split transaction"})
            continue
        s = suggest_account(txn.description, candidates,
                            client=client, allow_new=True)
        item = {"index": index, "account": s.suggestion,
                "confidence": s.confidence, "is_new": s.is_new,
                "rationale": s.rationale, "applied": False}
        threshold = NEW_ACCOUNT_CONFIDENCE if s.is_new \
            else APPLY_CONFIDENCE
        if s.suggestion.startswith(("assets:bank:", "equity:")) \
                or s.suggestion == counter:
            item["reason"] = ("already assigned" if
                              s.suggestion == counter else
                              "not a destination account")
            proposals.append(item)
        elif s.confidence < threshold:
            item["reason"] = (f"confidence {s.confidence:.0%} "
                              f"below {threshold:.0%} apply "
                              "threshold")
            proposals.append(item)
        else:
            amap[index] = s.suggestion
            item["applied"] = True
            assigned.append(item)
    changed = []
    if amap:
        label = (f"AI assign to {next(iter(amap.values()))}"
                 if len(amap) == 1 else
                 f"AI auto-assign {len(amap)} transactions")
        result = bulk_edit(organization, sorted(amap), {},
                           account_map=amap, undo_label=label,
                           undone="ai-assign")
        changed = result["changed_indexes"]
        for item in assigned:
            if item["index"] not in changed:
                item["applied"] = False
                proposals.append(item)
        assigned = [i for i in assigned if i["applied"]]
        skipped += result["skipped"]
    return {"assigned": assigned, "proposals": proposals,
            "skipped": skipped, "changed_indexes": changed,
            "candidates": len(candidates)}
