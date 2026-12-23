"""categorize — rules -> heuristics -> optional LLM. Rules are the core.

Purpose: assign an expense account to a bank description.
Order (never skip a step):
  1. rules file (exact/substring/regex) — deterministic, auditable.
  2. heuristics: learned merchant map (from journal history) + keyword
     table in this module (e.g. WALMART -> grocery).
  3. LLM (optional, Ollama) — only if enabled AND reachable AND the
     first two steps returned uncategorized. LLM output is a suggestion,
     never auto-applied without a confidence threshold.
Outputs: Categorization(account, source, confidence).
Invariants:
  - Works fully with AI disabled. AI failure never breaks categorization.
  - Confidence: rules 1.0, learned 0.9, keyword 0.7, LLM as returned.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..rules import Rules, DEFAULT_ACCOUNT

__all__ = ["Categorization", "Categoriser", "KEYWORD_TABLE"]

KEYWORD_TABLE: tuple[tuple[str, str], ...] = (
    ("walmart", "expenses:food:grocery"),
    ("costco", "expenses:food:grocery"),
    ("kroger", "expenses:food:grocery"),
    ("heb", "expenses:food:grocery"),
    ("shell", "expenses:transportation:fuel"),
    ("chevron", "expenses:transportation:fuel"),
    ("exxon", "expenses:transportation:fuel"),
    ("netflix", "expenses:subscriptions:streaming"),
    ("spotify", "expenses:subscriptions:streaming"),
    ("amazon", "expenses:shopping:online"),
    ("mortgage", "expenses:housing:mortgage"),
    ("electric", "expenses:utilities:electric"),
    ("water", "expenses:utilities:water"),
    ("verizon", "expenses:utilities:phone"),
    ("at&t", "expenses:utilities:phone"),
    ("comcast", "expenses:utilities:internet"),
    ("spectrum", "expenses:utilities:internet"),
)


@dataclass(frozen=True)
class Categorization:
    account: str
    source: str  # 'rules' | 'learned' | 'keyword' | 'llm' | 'uncategorized'
    confidence: float


class Categoriser:
    """Deterministic categoriser. LLM is injected, never imported here."""

    def __init__(self, rules: Rules | None = None,
                 learned: dict[str, str] | None = None):
        self.rules = rules or Rules()
        self.learned = {k.lower(): v for k, v in (learned or {}).items()}

    def categorise(self, description: str) -> Categorization:
        desc = (description or "").strip()
        if not desc:
            return Categorization(DEFAULT_ACCOUNT, "uncategorized", 0.0)
        # Explicit rule match only. A rules-file bare-account2
        # default (e.g. legacy expenses:household) is never the
        # catch-all: no match -> learned -> keyword ->
        # expenses:uncategorized (David, Dec 22 2026).
        account = self.rules.match_rule(desc)
        if account:
            return Categorization(account, "rules", 1.0)
        learned = self.learned.get(desc.lower())
        if learned:
            return Categorization(learned, "learned", 0.9)
        lowered = desc.lower()
        for keyword, account in KEYWORD_TABLE:
            if keyword in lowered:
                return Categorization(account, "keyword", 0.7)
        return Categorization(DEFAULT_ACCOUNT, "uncategorized", 0.0)

    def learn(self, description: str, account: str) -> None:
        """Record a manual correction. Caller persists it (rules file)."""
        self.learned[description.lower()] = account
