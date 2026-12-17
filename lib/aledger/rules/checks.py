"""rules.checks — validation, conflicts, diff for rule edits.

Pure functions over RuleItem-shaped objects (pattern/account/id);
no file or HTTP knowledge. Account syntax is core.accounts
(the one definition, shared with services.validate_account raises).
"""
from __future__ import annotations

import re

from ..core.accounts import is_valid_account

__all__ = ["validate_pattern", "check_account",
           "validate_category", "validate_comment",
           "find_conflicts", "diff_rules"]


def validate_pattern(pattern) -> str | None:
    """Error or None. Plain = substrings with `|` alternation;
    `re:` must compile; an empty alternative matches everything."""
    if not isinstance(pattern, str) or not pattern.strip():
        return "pattern is required"
    if "\n" in pattern or "\r" in pattern:
        return "pattern must be one line"
    pat = pattern.strip()
    if pat.startswith("re:"):
        if not pat[3:].strip():
            return "regular expression is empty"
        try:
            re.compile(pat[3:], re.I)
        except re.error:
            return "regular expression does not compile"
    elif any(not alt.strip() for alt in pat.split("|")):
        return "pattern has an empty alternative (matches all)"
    return None


def check_account(account) -> str | None:
    """Error or None (colon-path hledger account syntax)."""
    if not isinstance(account, str) or not account.strip():
        return "account is required"
    if not is_valid_account(account.strip()):
        return ("invalid account (use colon-separated segments, "
                "e.g. expenses:food:grocery)")
    return None


# Legacy name, kept for existing imports; prefer check_account.
validate_category = check_account


def validate_comment(comment) -> str | None:
    """Error or None. None = preserve existing; "" clears."""
    if comment is None:
        return None
    if not isinstance(comment, str) or len(comment) > 500 \
            or "\r" in comment:
        return "comment must be short plain text"
    return None


def find_conflicts(rules: list[RuleItem]) -> list[dict]:
    """Same pattern (case/space-insensitive) -> different
    accounts: first match wins, so the later rule is silently
    dead unless surfaced. Same-account repeats are flagged
    duplicate=True instead."""
    seen: dict[str, RuleItem] = {}
    out = []
    for rule in rules:
        key = " ".join(rule.pattern.strip().lower().split())
        first = seen.get(key)
        if first is None:
            seen[key] = rule
        elif first.account == rule.account:
            out.append({"pattern": rule.pattern,
                        "accounts": [rule.account],
                        "duplicate": True})
        else:
            out.append({"pattern": rule.pattern,
                        "accounts": [first.account, rule.account]})
    return out


def diff_rules(original: list[RuleItem],
               submitted: list[RuleItem]) -> dict:
    """added/removed/changed lists + counts (save preview)."""
    orig = {r.id: r for r in original}
    added, changed, kept = [], [], set()
    for rule in submitted:
        if rule.id is None or rule.id not in orig:
            added.append({"pattern": rule.pattern,
                          "account": rule.account})
            continue
        kept.add(rule.id)
        before = orig[rule.id]
        comment = before.comment if rule.comment is None \
            else rule.comment
        if (before.pattern, before.account, before.comment) != \
                (rule.pattern, rule.account, comment):
            changed.append({"pattern": rule.pattern,
                            "old_pattern": before.pattern,
                            "old_account": before.account,
                            "account": rule.account,
                            "old_comment": before.comment or "",
                            "comment": comment or ""})
    removed = [{"pattern": r.pattern, "account": r.account}
               for r in original if r.id not in kept]
    submitted_ids = [r.id for r in submitted if r.id in orig]
    reordered = submitted_ids != [r.id for r in original
                                  if r.id in set(submitted_ids)]
    return {"added": added, "removed": removed,
            "changed": changed, "reordered": reordered,
            "counts": {"added": len(added),
                       "removed": len(removed),
                       "changed": len(changed)}}
