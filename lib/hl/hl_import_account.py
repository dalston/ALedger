"""hl_import_account — account resolution cascade for bank imports.

Resolves the hledger source account (``account1``) for imported
transactions using a 4-tier cascade:

1. CLI flag (``--account``)
2. Rules file ``account1`` setting
3. Filename pattern match against ``import.yaml`` institutions
4. Interactive picker (skippable for workflow automation)

Usage as library::

    from hl.hl_import_account import resolve_account, AccountResolution

    result = resolve_account(
        cli_account='assets:bank:checking',
        rules_path='rules/bank.rules',
        csv_path='import/export_123.csv',
        import_config_path='etc/import.yaml',
    )
    print(result.account, result.source)
"""
from __future__ import annotations

import dataclasses
import logging
import os
import subprocess
import sys

__all__ = [
    "AccountResolution",
    "resolve_account",
]

logger = logging.getLogger(__name__)


# ── Data model ───────────────────────────────────────────────────────


@dataclasses.dataclass
class AccountResolution:
    """Result of account resolution cascade."""

    account: str = ''
    source: str = ''
    institution: str = ''
    account_id: str = ''

    @property
    def resolved(self) -> bool:
        return bool(self.account)


# ── Resolution cascade ───────────────────────────────────────────────


def resolve_account(
    cli_account: str = '',
    rules_path: str = '',
    csv_path: str = '',
    import_config_path: str = '',
    interactive: bool = True,
) -> AccountResolution:
    """Resolve the source account for imported transactions.

    Tries each tier in order and returns the first successful match.

    Parameters
    ----------
    cli_account
        Account provided via ``--account`` CLI flag.
    rules_path
        Path to the hledger rules file (may contain ``account1``).
    csv_path
        Path to the CSV file (used for filename pattern matching).
    import_config_path
        Path to ``etc/import.yaml`` (or ``None`` to auto-detect).
    interactive
        Whether to allow interactive account selection as fallback.

    Returns
    -------
    AccountResolution
        Resolved account and metadata about how it was determined.
    """
    # Tier 1: CLI flag
    if cli_account:
        logger.debug("Account resolved from CLI flag: %s", cli_account)
        return AccountResolution(account=cli_account, source='cli')

    # Tier 2: Rules file account1
    if rules_path and os.path.isfile(rules_path):
        account = _account_from_rules(rules_path)
        if account:
            logger.debug(
                "Account resolved from rules file: %s", account,
            )
            return AccountResolution(
                account=account, source='rules',
            )

    # Tier 3: Filename pattern match against import.yaml
    if csv_path:
        result = _account_from_import_config(
            csv_path, import_config_path,
        )
        if result.resolved:
            logger.debug(
                "Account resolved from import config: %s "
                "(institution=%s)",
                result.account, result.institution,
            )
            return result

    # Tier 4: Interactive picker
    if interactive and sys.stdin.isatty():
        account = _interactive_account_picker(
            import_config_path=import_config_path,
        )
        if account:
            return AccountResolution(
                account=account, source='interactive',
            )

    return AccountResolution()


# ── Tier implementations ─────────────────────────────────────────────


def _account_from_rules(rules_path: str) -> str:
    """Extract ``account1`` from an hledger rules file."""
    try:
        from hl.hl_rules_parser import parse_rules_file
        parsed = parse_rules_file(rules_path)
        return parsed.source_account
    except (OSError, ImportError) as exc:
        logger.debug("Could not read rules file %s: %s", rules_path, exc)
        return ''


def _account_from_import_config(
    csv_path: str,
    config_path: str = '',
) -> AccountResolution:
    """Match CSV filename against import.yaml institutions."""
    try:
        from hl.hl_import_config import (
            load_import_config,
            resolve_institution,
        )
    except ImportError:
        return AccountResolution()

    try:
        cfg = load_import_config(config_path or None)
        inst_key, acct_dict = resolve_institution(cfg, csv_path=csv_path)
        ledger_account = acct_dict.get('ledger_account', '')
        if ledger_account:
            return AccountResolution(
                account=ledger_account,
                source='import_config',
                institution=inst_key,
                account_id=acct_dict.get('id', ''),
            )
    except (ValueError, OSError) as exc:
        logger.debug("Import config resolution failed: %s", exc)

    return AccountResolution()


def _gather_accounts(import_config_path: str = '') -> list[str]:
    """Collect known asset accounts from import config and hledger.

    Returns a deduplicated, sorted list of ``assets:`` accounts.
    """
    accounts: set[str] = set()

    # Source 1: import.yaml institutions
    try:
        from hl.hl_import_config import load_import_config
        cfg = load_import_config(import_config_path or None)
        for inst in cfg.get('institutions', {}).values():
            for acct in inst.get('accounts', []):
                la = acct.get('ledger_account', '')
                if la:
                    accounts.add(la)
    except (ImportError, OSError, ValueError) as exc:
        logger.debug("Could not load import config: %s", exc)

    # Source 2: hledger accounts (asset accounts only)
    try:
        result = subprocess.run(
            ['hledger', 'accounts', '--flat', 'assets'],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            for line in result.stdout.strip().splitlines():
                line = line.strip()
                if line:
                    accounts.add(line)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        logger.debug("hledger accounts lookup failed: %s", exc)

    return sorted(accounts)


def _interactive_account_picker(
    import_config_path: str = '',
) -> str:
    """Show a numbered list of known accounts and prompt for selection.

    Falls back to free-text entry when no accounts are found or the
    user types a value not on the list.
    """
    try:
        accounts = _gather_accounts(import_config_path)
        print(
            "\nSource account could not be determined automatically.",
            file=sys.stderr,
        )
        if accounts:
            print("\nAvailable accounts:", file=sys.stderr)
            print(file=sys.stderr)
            for i, acct in enumerate(accounts, 1):
                print(f"  {i}) {acct}", file=sys.stderr)
            print(file=sys.stderr)
            print(
                "Select an account [1-{}] or enter a new one "
                "(q to cancel):".format(len(accounts)),
                file=sys.stderr,
            )
        else:
            print(
                "Enter the hledger account for these transactions "
                "(e.g. assets:bank:checking):",
                file=sys.stderr,
            )
        reply = input("> ").strip()
        if not reply or reply.lower() in ('q', 'quit'):
            return ''
        # Numeric selection from the menu
        if accounts and reply.isdigit():
            idx = int(reply)
            if 1 <= idx <= len(accounts):
                return accounts[idx - 1]
            print(
                f"Selection out of range: {idx}",
                file=sys.stderr,
            )
            return ''
        # Free-text account name
        return reply
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
    return ''
