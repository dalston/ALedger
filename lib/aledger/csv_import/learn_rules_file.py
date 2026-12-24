"""csv_import.learn_rules_file — merge learned rules into
rules/learned.rules. Caller checked explicit permission;
never called by default."""
from __future__ import annotations

from pathlib import Path

from ..core.atomic import atomic_write
from ..rules import Rules, generate_rules_text, learn_mappings, \
    parse_rules

__all__ = ["learn_rules_file"]


def learn_rules_file(org_root: Path, txns, rules: Rules) -> int:
    """Merge learned rules; caller checked explicit permission."""
    mappings = learn_mappings(
        txns, existing_rules=rules, min_count=1,
        confirmed={t.description for t in txns})
    if not mappings:
        return 0
    path = org_root / "rules" / "learned.rules"
    merged: dict[str, tuple[str, int]] = {}
    if path.is_file():
        for rule in parse_rules(
                path.read_text(encoding="utf-8")).rules:
            if not rule.regex:
                merged[rule.pattern] = (rule.account, 0)
    merged.update(mappings)
    atomic_write(path, generate_rules_text(
        merged, source="web import (explicitly confirmed)"))
    return len(mappings)

