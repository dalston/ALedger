"""rules — ONE rules parser. All importers/categorisers use this.

Purpose: parse hledger-style CSV rules + merchant rules.
Inputs: rules text. Format:
  fields date,description,amount
  date-format %m/%d/%Y
  if <PATTERN>
  account2 <account>
  (blank line separates rules; `if` lines match description, case-insensitive)
  - Patterns support hledger `|` alternation ('WALMART|COSTCO').
  - A bare `account2` line (no `if`) is the default for unmatched rows.
Outputs: Rules (header dict, list[Rule], default_account).
Invariants:
  - One parser only. Do not write a second one anywhere.
  - First matching rule wins; no match -> expenses:uncategorized.
  - Patterns are plain substrings unless prefixed `re:`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..journal import Transaction

__all__ = ["Rule", "Rules", "parse_rules", "match_account",
           "learn_mappings", "learn_rules", "generate_rules_text",
           "rules_from_history"]

DEFAULT_ACCOUNT = "expenses:uncategorized"


@dataclass
class Rule:
    pattern: str
    account: str
    regex: bool = False
    _compiled: re.Pattern | None = field(default=None, repr=False)

    def matches(self, description: str) -> bool:
        # hledger `|` alternation: 'WALMART|COSTCO' matches either.
        alternatives = self.pattern.split("|") if not self.regex \
            else [self.pattern]
        for alt in alternatives:
            if self.regex:
                if self._compiled is None:
                    object.__setattr__(self, "_compiled",
                                       re.compile(self.pattern, re.I))
                if self._compiled.search(description):
                    return True
            elif alt.lower() in description.lower():
                return True
        return False


@dataclass
class Rules:
    header: dict[str, str] = field(default_factory=dict)
    rules: list[Rule] = field(default_factory=list)
    default_account: str = DEFAULT_ACCOUNT

    def match(self, description: str) -> str:
        return match_account(self, description)

    def match_rule(self, description: str) -> str | None:
        """Explicit `if` rule match only; None when no rule
        matches (the bare-account2 default is NOT a match:
        import catch-all is expenses:uncategorized)."""
        for rule in self.rules:
            if rule.matches(description):
                return rule.account
        return None


def match_account(rules: Rules, description: str) -> str:
    """First matching rule's account, else the rules file's default
    (bare `account2` line), else expenses:uncategorized."""
    for rule in rules.rules:
        if rule.matches(description):
            return rule.account
    return rules.default_account


def parse_rules(text: str) -> Rules:
    """Parse rules text. Raises ValueError on a rule without an account."""
    out = Rules()
    pattern: str | None = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("if "):
            pattern = line[3:].strip()
            continue
        if line.startswith("account2 "):
            if pattern is None:
                # Bare account2 (no preceding `if`) is the hledger
                # default account for unmatched rows.
                out.default_account = line[9:].strip()
                continue
            regex = pattern.startswith("re:")
            pat = pattern[3:] if regex else pattern
            out.rules.append(Rule(pat, line[9:].strip(), regex))
            pattern = None
            continue
        if " " in line and pattern is None:
            key, _, val = line.partition(" ")
            out.header[key.strip()] = val.strip()
            continue
        raise ValueError(f"line {lineno}: cannot parse line")
    if pattern is not None:
        raise ValueError("a rule pattern has no account2 line")
    return out


# --- learning: journal history -> merchant rules -------------------------

def merchant_key(description: str) -> str:
    """Normalise a description to a matchable merchant key.

    Uppercase, drop a trailing store number ('WALMART SUPERCENTER
    #4521' -> 'WALMART SUPERCENTER'), collapse whitespace. The key
    is a plain substring pattern, so it still matches every branch.
    """
    key = (description or "").upper().strip()
    key = re.sub(r"\s+#\S+$", "", key)
    key = re.sub(r"\s+\d+$", "", key)
    key = re.sub(r"\s+", " ", key)
    return key.replace("|", " ").strip()


def learn_mappings(transactions: list["Transaction"],
                   existing_rules: Rules | None = None,
                   *, min_count: int = 2,
                   confirmed: set[str] | None = None
                   ) -> dict[str, tuple[str, int]]:
    """Merchant -> (account, count) learned from journal history.

    Only merchants whose most-common counter-account was seen
    `min_count` times (default 2) — or that are in `confirmed` —
    are included. Merchants already covered by `existing_rules`
    are skipped (no duplicates). Transactions with no single
    counter-account (splits, bank-only, opening balances) or an
    uncategorised counter-account cannot be learned from.
    """
    confirmed_keys = {merchant_key(c) for c in (confirmed or ())}
    per_merchant: dict[str, dict[str, int]] = {}
    order: list[str] = []
    for txn in transactions:
        counter = {p.account for p in txn.postings
                   if not p.account.startswith("assets:bank:")}
        if len(counter) != 1:
            continue
        account = next(iter(counter))
        if account == DEFAULT_ACCOUNT:
            continue
        key = merchant_key(txn.description)
        if not key:
            continue
        if existing_rules is not None and any(
                r.matches(key) for r in existing_rules.rules):
            continue
        if key not in per_merchant:
            per_merchant[key] = {}
            order.append(key)
        per_merchant[key][account] = per_merchant[key].get(account, 0) + 1
    out: dict[str, tuple[str, int]] = {}
    for key in order:
        # Most common account wins; ties keep first-seen order.
        account, n = max(per_merchant[key].items(), key=lambda kv: kv[1])
        if n >= min_count or key in confirmed_keys:
            out[key] = (account, n)
    return out


def learn_rules(transactions: list["Transaction"],
                existing_rules: Rules | None = None,
                *, min_count: int = 2,
                confirmed: set[str] | None = None) -> Rules:
    """Learn merchant -> account rules from journal transactions.

    Returns a Rules object (same parser reads it back). Use
    generate_rules_text() to render it as editable .rules text.
    """
    out = Rules()
    if existing_rules is not None:
        out.default_account = existing_rules.default_account
    for merchant, (account, _n) in learn_mappings(
            transactions, existing_rules,
            min_count=min_count, confirmed=confirmed).items():
        out.rules.append(Rule(merchant, account))
    return out


def generate_rules_text(mappings: dict[str, str | tuple[str, int]],
                        source: str,
                        counts: dict[str, int] | None = None) -> str:
    """Render merchant -> account mappings as editable .rules text.

    mappings values are either an account or an (account, count)
    tuple; `counts` supplies the counts separately. The header says
    the file is auto-generated and plain text — edit it by hand.
    The text re-parses with parse_rules().
    """
    lines = [
        f"# Auto-generated rules — {date.today().isoformat()}",
        f"# Source: {source}",
        "# Edit this file by hand — rules are plain text.",
        "# Only merchants seen 2+ times (or explicitly confirmed) are",
        "# included; counts are shown in the comments. Delete any",
        "# rule you don't want.",
        "fields date,description,amount",
        "date-format %m/%d/%Y",
        "",
    ]
    for merchant in sorted(mappings):
        value = mappings[merchant]
        if isinstance(value, tuple):
            account, count = value
        else:
            account = value
            count = (counts or {}).get(merchant)
        comment = f"# {merchant}"
        if count is not None:
            comment += f" — seen {count} time{'s' if count != 1 else ''}"
        lines += [comment, f"if {merchant}", f" account2 {account}", ""]
    lines.append(f"account2 {DEFAULT_ACCOUNT}")
    return "\n".join(lines) + "\n"


def rules_from_history(journal_transactions: list["Transaction"],
                       source: str = "journal history") -> str:
    """Learn rules from journal history, rendered as .rules text."""
    return generate_rules_text(
        learn_mappings(journal_transactions), source)
