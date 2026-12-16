"""rules.checks — validation, conflicts, diff for rule edits.

Pure functions over RuleItem-shaped objects (pattern/account/id);
no file or HTTP knowledge. Category syntax mirrors
tui.logic.validate_account (duplicated: tui imports rules, so
rules must not import tui).
"""
from __future__ import annotations

import re

__all__ = ["validate_pattern", "validate_category",
           "find_conflicts", "diff_rules"]

_ACCOUNT_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9 _\-]*(:[A-Za-z0-9][A-Za-z0-9 _\-]*)*$")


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


def validate_category(account) -> str | None:
    """Error or None (colon-path account syntax)."""
    if not isinstance(account, str) or not account.strip():
        return "category is required"
    if not _ACCOUNT_RE.match(account.strip()):
        return ("invalid category (use colon-separated segments, "
                "e.g. expenses:food:grocery)")
    return None


def find_conflicts(rules: list[RuleItem]) -> list[dict]:
    """Same pattern (case/space-insensitive) -> different
    categories: first match wins, so the later rule is silently
    dead unless surfaced. Same-category repeats are flagged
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
        if (before.pattern, before.account) != \
                (rule.pattern, rule.account):
            changed.append({"pattern": rule.pattern,
                            "old_pattern": before.pattern,
                            "old_account": before.account,
                            "account": rule.account})
    removed = [{"pattern": r.pattern, "account": r.account}
               for r in original if r.id not in kept]
    return {"added": added, "removed": removed,
            "changed": changed,
            "counts": {"added": len(added),
                       "removed": len(removed),
                       "changed": len(changed)}}
