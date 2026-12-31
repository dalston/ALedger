"""services.rules_suggest — suggested rules from the
uncategorized pile (Rules view "Ask AI").

Purpose: group uncategorized transactions by merchant and
propose NEW rules or additions (pattern broadening) to
existing rules. AI (local Ollama) proposes the account per
merchant group when reachable; the expert-system fallback
(learned merchant history -> keyword table) is clearly
labelled source="heuristic", never dressed up as AI.
Invariants: proposal only — writes NOTHING (accepting in
the GUI edits unsaved state; Save diff writes the file);
only scrubbed example descriptions + candidate accounts
reach the model (ai.suggest scrubs amounts/digit runs; no
amounts/dates/balances); duplicates against the current
(possibly unsaved) rules are merged into extend/conflict
proposals, never blind duplicates; shadowing by an
earlier first-match rule is warned, not hidden.
"""
from __future__ import annotations

from collections import Counter, OrderedDict

from ..categorize import Categoriser
from ..rules import Rule, merchant_key
from .filtering import txn_is_uncategorized

__all__ = ["group_uncategorized", "suggest_rules",
           "MAX_GROUPS"]
MAX_GROUPS = 12  # model calls per Ask AI run, biggest first


def group_uncategorized(txns) -> list[dict]:
    """Merchant groups over uncategorized txns, biggest
    first: {key, count, examples[<=3 distinct]}."""
    groups: OrderedDict[str, dict] = OrderedDict()
    for txn in txns:
        if not txn_is_uncategorized(txn):
            continue
        key = merchant_key(txn.description)
        if not key:
            continue
        g = groups.setdefault(
            key, {"key": key, "count": 0, "examples": []})
        g["count"] += 1
        if txn.description not in g["examples"] \
                and len(g["examples"]) < 3:
            g["examples"].append(txn.description)
    return sorted(groups.values(),
                  key=lambda g: -g["count"])


def _learned(txns) -> dict[str, str]:
    """Merchant -> most-common categorized counter-account
    from journal history (expert system, no AI)."""
    per: dict[str, Counter] = {}
    for txn in txns:
        if txn_is_uncategorized(txn):
            continue
        counter = {p.account for p in txn.postings
                   if not p.account.startswith("assets:bank:")
                   and not p.account.startswith("equity:")}
        if len(counter) != 1:
            continue
        key = merchant_key(txn.description)
        if key:
            per.setdefault(key, Counter())[
                next(iter(counter))] += 1
    return {k: c.most_common(1)[0][0]
            for k, c in per.items()}


def _rule_obj(raw: dict) -> Rule:
    pattern = str(raw.get("pattern") or "")
    regex = pattern.startswith("re:")
    return Rule(pattern[3:] if regex else pattern,
                str(raw.get("account") or ""), regex)


def _proposal(group, account, source, confidence,
              rationale, is_new, existing):
    """One proposal dict, merged against existing rules:
    same pattern+account -> None (already covered);
    same account, pattern not covering -> extend that rule
    (pattern|KEY); same pattern, other account -> conflict
    warning; earlier rule matching the key -> shadowed."""
    key = group["key"]
    warnings = []
    for i, raw in enumerate(existing):
        rule = _rule_obj(raw)
        same_pattern = rule.pattern.strip().lower() == \
            key.lower()
        if same_pattern and rule.account == account:
            return None  # duplicate: already a rule
        if same_pattern:
            warnings.append(
                f"pattern already maps to {rule.account} "
                "(first match wins)")
        elif rule.matches(key):
            if rule.account == account:
                return None  # already covered by this rule
            warnings.append(
                f"shadowed by earlier rule "
                f"“{raw.get('pattern')}” → {rule.account} "
                "(first match wins)")
    for i, raw in enumerate(existing):
        # Addition to an existing rule for the same account:
        # broaden its pattern instead of a second rule.
        if raw.get("account") == account and \
                not str(raw.get("pattern") or "").startswith("re:"):
            return {
                "kind": "extend", "target_index": i,
                "target_id": raw.get("id"),
                "pattern": f"{raw['pattern']}|{key}",
                "account": account, "is_new": is_new,
                "source": source, "confidence": confidence,
                "rationale": rationale,
                "count": group["count"],
                "examples": group["examples"],
                "warnings": warnings}
    return {"kind": "new", "target_index": None,
            "target_id": None, "pattern": key,
            "account": account, "is_new": is_new,
            "source": source, "confidence": confidence,
            "rationale": rationale, "count": group["count"],
            "examples": group["examples"],
            "warnings": warnings}


def suggest_rules(txns, existing_rules, accounts,
                  client=None, use_ai=True, cancelled=None,
                  on_event=None) -> dict:
    """{proposals, uncategorized, groups, ai_error}.
    `txns` is the already period/filter-scoped set;
    `existing_rules` is the GUI's current (possibly
    unsaved) rule list [{id,pattern,account}]."""
    groups = group_uncategorized(txns)
    total = sum(g["count"] for g in groups)
    learned = _learned(txns)
    keyword = Categoriser(learned=learned)
    accounts = [a for a in accounts
                if a != "expenses:uncategorized"]
    proposals, ai_error = [], None
    ai_by_key = {}
    if use_ai and groups:
        from ..ai.suggest import (SuggestError, suggest_each)
        top = groups[:MAX_GROUPS]
        try:
            if client is None:
                from ..ai.suggest import client_from_config
                client = client_from_config(
                    cancelled=cancelled, on_event=on_event)
            found = suggest_each(
                [g["examples"][0] for g in top], accounts,
                client=client, allow_new=True,
                cancelled=cancelled, on_event=on_event)
            ai_by_key = {g["key"]: s
                         for g, s in zip(top, found)}
        except SuggestError as exc:
            if exc.code == "ai-cancelled":
                return {"proposals": [],
                        "uncategorized": total,
                        "groups": len(groups),
                        "ai_error": {"code": exc.code,
                                     "message": exc.message,
                                     "hint": exc.hint},
                        "cancelled": True,
                        "ai_used": getattr(client, "used", None),
                        "ai_events": list(getattr(
                            client, "events", []) or [])}
            # Ollama down/disabled/model missing: expert
            # fallback, labelled heuristic, error named.
            ai_error = {"code": exc.code,
                        "message": exc.message,
                        "hint": exc.hint}
    for group in groups[:MAX_GROUPS]:
        sug = ai_by_key.get(group["key"])
        if sug is not None:
            account, source = sug.suggestion, "ai"
            confidence, rationale = sug.confidence, \
                sug.rationale
            is_new = sug.is_new
        else:
            guess = keyword.categorise(group["examples"][0])
            if guess.account == "expenses:uncategorized":
                continue  # no expert guess either: skip
            account, source = guess.account, "heuristic"
            confidence = guess.confidence
            rationale = ("learned from categorized history"
                         if guess.source == "learned"
                         else "keyword expert rule (non-AI)")
            is_new = account not in accounts
        prop = _proposal(group, account, source, confidence,
                         rationale, is_new, existing_rules)
        if prop is not None:
            proposals.append(prop)
    return {"proposals": proposals,
            "uncategorized": total,
            "groups": len(groups),
            "ai_error": ai_error,
            "ai_used": getattr(client, "used", None),
            "ai_events": list(getattr(client, "events", [])
                              or [])}
