"""Canonical parser for hledger CSV rules files.

Consolidates the three separate parsers that existed in hl_classify,
hl_recategorize, and hl_rules_diff into a single implementation.
"""
from __future__ import annotations

import dataclasses
import logging
import re

__all__ = [
    "RuleBlock",
    "ParsedRulesFile",
    "parse_rules_file",
    "has_regex_chars",
    "KNOWN_SETTINGS",
]

logger = logging.getLogger(__name__)

KNOWN_SETTINGS = {
    "skip", "fields", "date-format", "newest-first", "separator",
    "currency", "status", "account1", "account2", "balance",
    "description", "comment", "amount", "amount-in", "amount-out",
}

_CONFIDENCE_RE = re.compile(
    r"#\s*(?:#+\s*)?(HIGH|MEDIUM|LOW)\s+CONFIDENCE",
    re.IGNORECASE,
)

_REGEX_CHARS_RE = re.compile(r"[\\+*?\[\]{}|^$]")


# ── Data Model ─────────────────────────────────────────────────────


@dataclasses.dataclass
class RuleBlock:
    """A single if/account2 rule from an hledger .rules file."""

    patterns: list[str]
    account: str
    actions: list[str] = dataclasses.field(default_factory=list)
    line_number: int = 0
    is_regex: bool = False
    confidence_tier: str = ""

    @property
    def key(self) -> str:
        return "\n".join(self.patterns)

    def action_text(self) -> str:
        return "\n".join(a.strip() for a in self.actions)

    def matches(self, text: str) -> bool:
        """Test if text matches any pattern (case-insensitive substring)."""
        text_lower = text.lower()
        for pat in self.patterns:
            if pat.startswith("%"):
                continue
            pat_lower = pat.lower()
            if self.is_regex:
                try:
                    if re.search(pat_lower, text_lower):
                        return True
                except re.error:
                    if pat_lower in text_lower:
                        return True
            else:
                if pat_lower in text_lower:
                    return True
        return False


@dataclasses.dataclass
class ParsedRulesFile:
    """Complete parsed representation of an hledger CSV rules file."""

    path: str
    settings: dict[str, str] = dataclasses.field(default_factory=dict)
    rules: list[RuleBlock] = dataclasses.field(default_factory=list)
    source_account: str = ""
    default_account: str = ""


# ── Helpers ────────────────────────────────────────────────────────


def has_regex_chars(pattern: str) -> bool:
    """Return True if *pattern* contains regex metacharacters."""
    return bool(_REGEX_CHARS_RE.search(pattern))


# ── Parser ─────────────────────────────────────────────────────────


def parse_rules_file(path: str) -> ParsedRulesFile:
    """Parse an hledger CSV rules file — single canonical implementation."""
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()

    parsed = ParsedRulesFile(path=path)
    current_tier = ""
    i = 0

    while i < len(lines):
        line = lines[i].rstrip("\n\r")

        # Blank line — skip
        if not line.strip():
            i += 1
            continue

        # Comment — check for confidence tier marker
        if line.lstrip().startswith("#"):
            m = _CONFIDENCE_RE.search(line)
            if m:
                current_tier = m.group(1).upper()
            i += 1
            continue

        # if-block (rule)
        if line.startswith("if ") or line == "if":
            rule_line = i + 1
            patterns: list[str] = []
            actions: list[str] = []

            if line.startswith("if "):
                patterns.append(line[3:].strip())

            i += 1
            while i < len(lines):
                cont = lines[i].rstrip("\n\r")
                # blank line or comment terminates block
                if not cont.strip() or cont.lstrip().startswith("#"):
                    break
                if cont.startswith(" ") or cont.startswith("\t"):
                    actions.append(cont)
                else:
                    if not actions:
                        patterns.append(cont.strip())
                    else:
                        break
                i += 1

            account = ""
            for a in actions:
                stripped = a.strip()
                if stripped.startswith("account2 "):
                    account = stripped.split(None, 1)[1]
                    break
            if not account:
                for a in actions:
                    stripped = a.strip()
                    if stripped.startswith("account1 "):
                        account = stripped.split(None, 1)[1]
                        break

            any_regex = any(
                has_regex_chars(p) for p in patterns if not p.startswith("%")
            )

            if patterns or actions:
                parsed.rules.append(RuleBlock(
                    patterns=patterns,
                    account=account,
                    actions=actions,
                    line_number=rule_line,
                    is_regex=any_regex,
                    confidence_tier=current_tier,
                ))
            continue

        # Setting directive
        m = re.match(r"^(\S+)\s*(.*)", line)
        if m:
            key, value = m.group(1), m.group(2).strip()
            if key in KNOWN_SETTINGS:
                parsed.settings[key] = value
                if key == "account1":
                    parsed.source_account = value
                elif key == "account2":
                    parsed.default_account = value
        i += 1

    return parsed
