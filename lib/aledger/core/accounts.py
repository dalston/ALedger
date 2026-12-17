"""core.accounts — account-name syntax (one definition).

Purpose: colon-path account validation shared by services, rules
  checks, entry, TUI, and Web — no interface owns the regex.
Public API: ACCOUNT_RE, is_valid_account.
Depends on: stdlib only. Depended on by: services, rules, entry.
"""
from __future__ import annotations

import re

__all__ = ["ACCOUNT_RE", "is_valid_account"]

ACCOUNT_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9 _\-]*(:[A-Za-z0-9][A-Za-z0-9 _\-]*)*$")


def is_valid_account(account: object) -> bool:
    """True for 'expenses:food:grocery' style colon paths."""
    return isinstance(account, str) and bool(
        ACCOUNT_RE.match(account))
