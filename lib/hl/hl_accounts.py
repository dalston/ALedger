"""hl_accounts — flat Account view over the institution registry.

Wraps :mod:`hl.hl_import_config` to expose a flat list of :class:`Account`
records.  Each account combines fields from its institution and account
entry into a single immutable dataclass for use throughout the codebase
where a "current account" handle is needed.

Usage as library::

    from hl.hl_accounts import load_accounts, primary_account, dispatch_csv

    accounts = load_accounts()
    primary = primary_account(accounts)
    acct = dispatch_csv(accounts, "import/Prosperity_Bank-Checking-foo.csv")
"""
from __future__ import annotations

import fnmatch
import logging
import os
from dataclasses import dataclass
from typing import Any

from hl.hl_import_config import (
    ImportConfigError,
    load_import_config,
)

__all__ = [
    "Account",
    "load_accounts",
    "primary_account",
    "find_by_name",
    "dispatch_csv",
    "ImportConfigError",
]

logger = logging.getLogger(__name__)

_VALID_KINDS = ("checking", "savings", "credit", "cash")


@dataclass(frozen=True)
class Account:
    """Flat view of a single bank account from the import registry."""
    name: str
    institution_key: str
    institution_name: str
    account_id: str
    journal_account: str
    rules_file: str
    csv_patterns: tuple[str, ...]
    kind: str
    primary: bool

    # ── Spec-mandated aliases ──
    @property
    def journal_path_account(self) -> str:
        """Spec alias for :attr:`journal_account`."""
        return self.journal_account

    @property
    def csv_glob(self) -> tuple[str, ...]:
        """Spec alias for :attr:`csv_patterns`."""
        return self.csv_patterns


# ── Loaders ──────────────────────────────────────────────────────────


def _flatten(config: dict[str, Any]) -> list[Account]:
    """Convert the ``institutions`` registry into a flat Account list."""
    out: list[Account] = []
    institutions = config.get("institutions", {}) or {}

    explicit_primary = False
    for inst_key, inst in institutions.items():
        if not isinstance(inst, dict):
            continue
        inst_name = str(inst.get("name", inst_key))
        inst_rules = str(inst.get("rules_file", inst_key))
        for acct in inst.get("accounts", []) or []:
            if not isinstance(acct, dict):
                continue
            kind = str(acct.get("type", "checking")).lower()
            if kind not in _VALID_KINDS:
                logger.debug(
                    "Unknown account kind %r for %s/%s; using 'checking'",
                    kind, inst_key, acct.get("id", ""),
                )
                kind = "checking"
            patterns = acct.get("csv_patterns", []) or []
            if isinstance(patterns, str):
                patterns = [patterns]
            primary = bool(acct.get("primary", False))
            if primary:
                explicit_primary = True
            rules = str(acct.get("rules_file", inst_rules))
            out.append(Account(
                name=str(acct.get("name", acct.get("id", ""))),
                institution_key=str(inst_key),
                institution_name=inst_name,
                account_id=str(acct.get("id", "")),
                journal_account=str(acct.get("ledger_account", "")),
                rules_file=rules,
                csv_patterns=tuple(str(p) for p in patterns),
                kind=kind,
                primary=primary,
            ))

    if not explicit_primary and out:
        first = out[0]
        out[0] = Account(
            name=first.name,
            institution_key=first.institution_key,
            institution_name=first.institution_name,
            account_id=first.account_id,
            journal_account=first.journal_account,
            rules_file=first.rules_file,
            csv_patterns=first.csv_patterns,
            kind=first.kind,
            primary=True,
        )

    return out


def load_accounts(
    config_path: str | None = None,
    config: dict[str, Any] | None = None,
) -> list[Account]:
    """Load accounts from import config.

    Parameters
    ----------
    config_path:
        Optional explicit path to ``etc/import.yaml``.  Forwarded to
        :func:`load_import_config`.
    config:
        Already-loaded config dict.  Skips the file load.

    Raises
    ------
    ImportConfigError
        If the config cannot be loaded.
    """
    if config is None:
        config = load_import_config(config_path)
    return _flatten(config)


# ── Helpers ──────────────────────────────────────────────────────────


def primary_account(accounts: list[Account]) -> Account | None:
    """Return the account flagged as primary, else the first, else None."""
    for a in accounts:
        if a.primary:
            return a
    return accounts[0] if accounts else None


def find_by_name(accounts: list[Account], name: str) -> Account | None:
    """Find an account by display name, account id, or ``inst:id``.

    Matching is case-insensitive.  Returns ``None`` if no match.
    """
    if not name:
        return None
    needle = name.strip().lower()
    for a in accounts:
        if needle == a.name.lower():
            return a
        if needle == a.account_id.lower():
            return a
        if needle == f"{a.institution_key}:{a.account_id}".lower():
            return a
        if needle == a.institution_key.lower():
            return a
    return None


def dispatch_csv(
    accounts: list[Account],
    csv_path: str,
    account_name: str | None = None,
) -> Account:
    """Choose the right Account for a CSV file.

    Resolution order:

    1. Explicit ``account_name`` → :func:`find_by_name`.
    2. Match basename against each account's ``csv_patterns``.
    3. If only one account is configured, return it.

    Raises
    ------
    ImportConfigError
        If no account can be resolved or the match is ambiguous.
    """
    if not accounts:
        raise ImportConfigError(
            "No accounts configured. Add an institutions: section "
            "to etc/import.yaml"
        )

    if account_name:
        match = find_by_name(accounts, account_name)
        if match is None:
            available = ", ".join(
                f"{a.institution_key}:{a.account_id}" for a in accounts
            )
            raise ImportConfigError(
                f"Account {account_name!r} not found. "
                f"Available: {available}"
            )
        return match

    basename = os.path.basename(csv_path)
    matches: list[Account] = []
    for a in accounts:
        for pat in a.csv_patterns:
            if fnmatch.fnmatch(basename, pat):
                matches.append(a)
                break

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(
            f"{a.institution_key}:{a.account_id}" for a in matches
        )
        raise ImportConfigError(
            f"CSV {basename!r} matches multiple accounts: {names}. "
            f"Use --account to disambiguate."
        )

    if len(accounts) == 1:
        return accounts[0]

    available = ", ".join(
        f"{a.institution_key}:{a.account_id}" for a in accounts
    )
    raise ImportConfigError(
        f"Cannot determine account for {basename!r}. "
        f"Use --account to specify one of: {available}"
    )
