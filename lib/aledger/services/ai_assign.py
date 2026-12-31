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

Multi-select semantics (David Dec 29): EVERY selected entry
gets its own determination — one model call (or session-cache
hit) per entry, its own threshold decision, its own proposal
when below threshold. Determinations are collected first and
committed once (one Undo); cancelling before that commit
writes nothing. One entry's model failure never discards the
others (fatal Ollama codes stop the remaining entries).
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


_FATAL = {"ollama-unreachable", "ollama-model-missing",
          "ollama-disabled", "ai-cancelled"}


def _summary(assigned, proposals, skipped, errors, total):
    return {
        "requested": total,
        "assigned": len(assigned),
        "below_threshold": sum(
            1 for p in proposals
            if "below" in str(p.get("reason", ""))),
        "proposals": len(proposals),
        "new_accounts": sum(1 for a in assigned if a["is_new"]),
        "skipped": len(skipped),
        "errors": len(errors),
    }


class _DisabledClient:
    """Re-raises the disabled error per entry (bulk summary)."""
    def chat(self, prompt):
        raise SuggestError(
            "ollama-disabled",
            "AI is disabled in config (ollama.enabled: false)",
            "set ollama.enabled: true in "
            "$ALEDGER_DATA/config/aledger.yaml")


def ai_auto_assign(organization: str, indexes, *,
                   client=None, cache=None, progress=None,
                   cancelled=None, on_event=None) -> dict:
    """Recommend + (threshold permitting) assign each index.

    One determination per entry. Returns {assigned, proposals
    (below threshold / not applied), skipped, errors,
    changed_indexes, summary, cancelled}. `progress(done,
    total, index)` fires after each entry; `cancelled()` is
    checked before each entry and again before the single
    commit — a cancelled run writes nothing. A SuggestError
    for one entry is collected in errors and the rest still
    run, except fatal Ollama codes (unreachable / model
    missing / disabled), which stop the remaining entries;
    a single-entry run re-raises, preserving the old coded
    error surface."""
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
    total = len(wanted)
    if client is None:
        # One operation client: failover once, then sticky.
        from ..ai.suggest import client_from_config
        try:
            client = client_from_config(
                cancelled=cancelled, on_event=on_event)
        except SuggestError:
            if total == 1:
                raise
            client = _DisabledClient()
    assigned, proposals, skipped, errors, amap = [], [], [], [], {}
    was_cancelled = False
    for done, index in enumerate(wanted, 1):
        if cancelled is not None and cancelled():
            was_cancelled = True
            break
        try:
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
                                client=client, allow_new=True,
                                cache=cache)
        except SuggestError as exc:
            if exc.code == "ai-cancelled":
                was_cancelled = True
                break
            if total == 1:
                raise
            errors.append({"index": index, "code": exc.code,
                           "message": exc.message,
                           "hint": exc.hint})
            if exc.code in _FATAL:
                for rest in wanted[done:]:
                    errors.append({
                        "index": rest, "code": exc.code,
                        "message": exc.message,
                        "hint": exc.hint})
                if progress is not None:
                    progress(total, total, index)
                break
            continue
        finally:
            if progress is not None and not was_cancelled:
                # Fatal path already reported total; a duplicate
                # done<=total report is harmless for pollers.
                progress(min(done, total), total, index)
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
    if not was_cancelled and cancelled is not None \
            and cancelled():
        was_cancelled = True
    changed = []
    if was_cancelled:
        # Determinations were collected but nothing commits.
        for item in assigned:
            item["applied"] = False
            item["reason"] = "cancelled before commit"
        proposals = assigned + proposals
        assigned = []
        amap = {}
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
            "skipped": skipped, "errors": errors,
            "changed_indexes": changed,
            "ai_used": getattr(client, "used", None),
            "ai_events": list(getattr(client, "events", [])
                              or []),
            "candidates": len(candidates),
            "cancelled": was_cancelled,
            "summary": _summary(assigned, proposals, skipped,
                                 errors, total)}
