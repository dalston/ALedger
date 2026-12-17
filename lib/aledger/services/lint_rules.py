"""services.lint_rules — .rules lint checks.

Purpose: multi-diagnostic scan mirroring rules.parse_rules
  grammar (header keys, `if PATTERN` / `account2 <account>`,
  bare account2 = default) while collecting every problem.
Checks: unparseable lines, pattern with no account2, invalid
  pattern (empty alternative / bad `re:`), invalid account,
  duplicate pattern (same account: warning; different account:
  warning — first match wins, so the later rule is dead),
  duplicate bare-account2 default, unknown header key, fields
  sanity, missing default (info), empty file (warning).
  Patterns and account names are never embedded in messages.
Depends on: rules.checks (the one pattern/account validation),
  lint_diag. Called by services.lint; never imports interfaces.
"""
from __future__ import annotations

from ..rules.checks import check_account, validate_pattern
from .lint_diag import diag

__all__ = ["lint_rules"]

_RULE_HEADERS = {"fields", "date-format", "date-format2",
                 "separator", "decimal-mark", "currency",
                 "account1", "skip", "balance-type", "new-files",
                 "source", "description", "comment", "end",
                 "include"}
_RULE_FIELDS = {"date", "date2", "description", "amount",
                "amount-in", "amount-out", "balance", "account1",
                "account2", "comment", "status", "code",
                "check_number", "category", "order", "payee",
                "memo", "currency"}

def lint_rules(relpath: str, text: str) -> list[dict]:
    items: list[dict] = []

    def add(line, severity, code, message, hint=""):
        items.append(diag(relpath, line, 1, severity, code,
                          message, hint))

    pattern: tuple[int, str] | None = None  # (line, pattern)
    seen: dict[str, tuple[int, str]] = {}
    default_line: int | None = None
    rule_count = 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("if "):
            if pattern is not None:
                add(pattern[0], "error", "rules-missing-account2",
                    "rule pattern has no account2 line",
                    "add 'account2 <account>' after the pattern")
            pattern = (lineno, line[3:].strip())
            err = validate_pattern(pattern[1])
            if err:
                add(lineno, "error", "rules-bad-pattern", err)
            continue
        if line.startswith("account2 "):
            account = line[9:].strip()
            if check_account(account):
                add(lineno, "error", "rules-bad-account",
                    "invalid account in account2 line",
                    "use colon-separated segments, e.g. "
                    "expenses:food:grocery")
            if pattern is None:  # bare account2 = default
                if default_line is not None:
                    add(lineno, "warning", "rules-duplicate-default",
                        "second default account2 line (first on "
                        f"line {default_line}); the last one wins")
                default_line = lineno
                continue
            rule_count += 1
            key = " ".join(pattern[1].lower().split())
            first = seen.get(key)
            if first is None:
                seen[key] = (pattern[0], account)
            elif first[1] == account:
                add(pattern[0], "warning", "rules-duplicate",
                    "duplicate rule pattern (first defined on "
                    f"line {first[0]})",
                    "delete one of the duplicates")
            else:
                add(pattern[0], "warning", "rules-shadowed",
                    "rule pattern already defined with a different "
                    f"account (line {first[0]}); first match "
                    "wins, so this rule never fires",
                    "delete or merge the two rules")
            pattern = None
            continue
        if " " in line and pattern is None:
            key, _, val = line.partition(" ")
            key = key.strip().lower()
            if key not in _RULE_HEADERS:
                add(lineno, "warning", "rules-unknown-header",
                    f"unknown rules header '{key}'",
                    "known headers: fields, date-format, "
                    "account1, skip, currency, decimal-mark")
            elif key == "account1" and check_account(val.strip()):
                add(lineno, "error", "rules-bad-account",
                    "invalid account in account1 header")
            elif key == "fields":
                fields = [f.strip().lower()
                          for f in val.split(",") if f.strip()]
                if any(f not in _RULE_FIELDS for f in fields):
                    add(lineno, "warning", "rules-unknown-field",
                        "fields list names an unknown field")
                if "date" not in fields or not (
                        {"amount", "amount-in", "amount-out"}
                        & set(fields)):
                    add(lineno, "warning", "rules-fields",
                        "fields list has no date or amount field",
                        "CSV import needs date and amount columns")
            elif key == "date-format" and "%" not in val:
                add(lineno, "warning", "rules-date-format",
                    "date-format has no % directives",
                    "use e.g. 'date-format %m/%d/%Y'")
            continue
        add(lineno, "error", "rules-parse", "cannot parse line",
            "lines must be a header, 'if PATTERN', "
            "'account2 <account>', or a '#' comment")
    if pattern is not None:
        add(pattern[0], "error", "rules-missing-account2",
            "rule pattern has no account2 line",
            "add 'account2 <account>' after the pattern")
    if rule_count == 0:
        add(1, "warning", "rules-empty", "rules file defines "
            "no rules")
    if default_line is None:
        add(1, "info", "rules-no-default",
            "no default account2 line; unmatched rows go to "
            "expenses:uncategorized",
            "add a bare 'account2 <account>' line to choose")
    return items


