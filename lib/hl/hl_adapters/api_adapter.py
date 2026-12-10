"""API adapter — Plaid integration for automated transaction download.

Connects to the Plaid API to fetch bank transactions and writes them
to CSV files compatible with the hledger import pipeline.

Requires the ``plaid-python`` package::

    pip install plaid-python

Configuration in ``etc/import.yaml``::

    institutions:
      mybank:
        export_method: api
        api:
          provider: plaid
          client_id: "<your-client-id>"
          secret: "<your-secret>"
          access_token: "<your-access-token>"
          environment: sandbox   # sandbox | development | production
"""
from __future__ import annotations

import csv
import json
import logging
import os
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from hl.hl_adapters import BaseAdapter

logger = logging.getLogger(__name__)

try:
    import plaid
    from plaid.api import plaid_api
    from plaid.model.country_code import CountryCode
    from plaid.model.transactions_sync_request import TransactionsSyncRequest

    _HAS_PLAID = True
except ImportError:
    _HAS_PLAID = False

try:
    from hl.hl_classify import auto_detect_columns as _detect
    _HAS_CLASSIFY = True
except ImportError:
    _HAS_CLASSIFY = False


# ── Plaid Client ──────────────────────────────────────────────────────


_PLAID_ENVIRONMENTS = {
    "sandbox": "sandbox",
    "development": "development",
    "production": "production",
}


def _build_plaid_client(
    client_id: str,
    secret: str,
    environment: str = "sandbox",
) -> Any:
    """Create a configured Plaid API client.

    Raises ``RuntimeError`` if ``plaid-python`` is not installed.
    """
    if not _HAS_PLAID:
        raise RuntimeError(
            "plaid-python is required for API adapter. "
            "Install with: pip install plaid-python"
        )

    env_name = _PLAID_ENVIRONMENTS.get(environment, "sandbox")
    host = getattr(plaid.Environment, env_name.capitalize(), plaid.Environment.Sandbox)

    configuration = plaid.Configuration(
        host=host,
        api_key={
            "clientId": client_id,
            "secret": secret,
        },
    )
    api_client = plaid.ApiClient(configuration)
    return plaid_api.PlaidApi(api_client)


# ── Transaction Sync ──────────────────────────────────────────────────


def _sync_transactions(
    client: Any,
    access_token: str,
    *,
    cursor: str = "",
) -> tuple[list[dict], str]:
    """Fetch all available transactions using Plaid's transaction sync.

    Returns ``(transactions, next_cursor)`` where each transaction is a
    dict with ``date``, ``description``, ``amount``, ``category``,
    ``merchant_name``, ``transaction_id``.

    Uses pagination to retrieve all pages.
    """
    transactions: list[dict] = []
    has_more = True
    current_cursor = cursor

    while has_more:
        if _HAS_PLAID:
            request = TransactionsSyncRequest(
                access_token=access_token,
                cursor=current_cursor,
            )
        else:
            request = {"access_token": access_token, "cursor": current_cursor}
        response = client.transactions_sync(request)

        for txn in response.added:
            transactions.append({
                "date": txn.date.isoformat() if hasattr(txn.date, "isoformat") else str(txn.date),
                "description": txn.name or "",
                "amount": str(Decimal(str(txn.amount)) * -1),
                "category": " > ".join(txn.category) if txn.category else "",
                "merchant_name": txn.merchant_name or "",
                "transaction_id": txn.transaction_id or "",
            })

        has_more = response.has_more
        current_cursor = response.next_cursor

    logger.info("Synced %d transactions from Plaid", len(transactions))
    return transactions, current_cursor


def _write_transactions_csv(
    transactions: list[dict],
    output_path: str,
) -> str:
    """Write Plaid transactions to a CSV file.

    Uses the standard Date/Description/Amount format plus extra columns
    for category and merchant_name.
    """
    with open(output_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "Date", "Description", "Amount", "Category", "Merchant",
        ])
        for txn in transactions:
            writer.writerow([
                txn.get("date", ""),
                txn.get("description", ""),
                txn.get("amount", ""),
                txn.get("category", ""),
                txn.get("merchant_name", ""),
            ])

    logger.info("Wrote %d transactions to: %s", len(transactions), output_path)
    return output_path


# ── Cursor Persistence ────────────────────────────────────────────────


def _load_cursor(state_dir: str, access_token: str) -> str:
    """Load the last sync cursor from the state directory."""
    token_hash = access_token[-8:]
    cursor_file = os.path.join(state_dir, f"plaid_cursor_{token_hash}.json")
    if os.path.isfile(cursor_file):
        try:
            with open(cursor_file, "r") as fh:
                data = json.load(fh)
            return data.get("cursor", "")
        except (OSError, json.JSONDecodeError):
            return ""
    return ""


def _save_cursor(state_dir: str, access_token: str, cursor: str) -> None:
    """Persist the sync cursor for incremental fetches."""
    os.makedirs(state_dir, exist_ok=True)
    token_hash = access_token[-8:]
    cursor_file = os.path.join(state_dir, f"plaid_cursor_{token_hash}.json")
    try:
        with open(cursor_file, "w") as fh:
            json.dump({"cursor": cursor, "updated": datetime.now().isoformat()}, fh)
    except OSError as exc:
        logger.warning("Failed to save Plaid cursor: %s", exc)


# ── Adapter ───────────────────────────────────────────────────────────


class ApiAdapter(BaseAdapter):
    """Plaid API adapter for automated transaction download.

    Configuration via ``institution.api`` dict in ``etc/import.yaml``::

        api:
          provider: plaid
          client_id: "<id>"
          secret: "<secret>"
          access_token: "<token>"
          environment: sandbox
    """

    def acquire(
        self,
        institution: dict[str, Any],
        account: dict[str, Any],
        output_dir: str,
        *,
        begin: Any | None = None,
        end: Any | None = None,
        dry_run: bool = False,
        headed: bool = False,
    ) -> str | None:
        api_cfg = institution.get("api", {})
        provider = api_cfg.get("provider", "plaid")

        if provider != "plaid":
            raise NotImplementedError(
                f"API provider {provider!r} is not supported. "
                f"Currently only 'plaid' is implemented."
            )

        client_id = api_cfg.get("client_id", "")
        secret = api_cfg.get("secret", "")
        access_token = api_cfg.get("access_token", "")
        environment = api_cfg.get("environment", "sandbox")

        if not client_id or not secret:
            raise ValueError(
                "Plaid client_id and secret are required. "
                "Set them in etc/import.yaml under institution.api."
            )
        if not access_token:
            raise ValueError(
                "Plaid access_token is required. "
                "Use Plaid Link to create one first, then add it to etc/import.yaml."
            )

        state_dir = api_cfg.get("state_dir", "cache/import-state")
        cursor = _load_cursor(state_dir, access_token)

        if dry_run:
            print(f"[DRY-RUN] Would sync transactions from Plaid ({environment})")
            if cursor:
                print(f"[DRY-RUN] Resuming from cursor: {cursor[:16]}...")
            else:
                print("[DRY-RUN] Initial sync (all available transactions)")
            return None

        if not _HAS_PLAID:
            raise RuntimeError(
                "plaid-python is required for Plaid integration. "
                "Install with: pip install plaid-python"
            )

        client = _build_plaid_client(client_id, secret, environment)
        transactions, next_cursor = _sync_transactions(
            client, access_token, cursor=cursor,
        )

        if not transactions:
            logger.info("No new transactions from Plaid")
            if next_cursor and next_cursor != cursor:
                _save_cursor(state_dir, access_token, next_cursor)
            return None

        os.makedirs(output_dir, exist_ok=True)
        inst_name = institution.get("name", "plaid").replace(" ", "_")
        acct_id = account.get("id", "account")
        today = date.today().isoformat()
        csv_filename = f"{inst_name}-{acct_id}-{today}.csv"
        csv_path = os.path.join(output_dir, csv_filename)

        _write_transactions_csv(transactions, csv_path)
        _save_cursor(state_dir, access_token, next_cursor)

        print(f"Downloaded {len(transactions)} transactions to: {csv_path}")
        return csv_path

    def detect_columns(self, csv_path: str) -> dict[str, str]:
        """Return column mappings for Plaid-generated CSV files.

        Plaid CSV always has: Date, Description, Amount, Category, Merchant.
        """
        mapping = {
            "date": "Date",
            "description": "Description",
            "amount": "Amount",
        }
        if _HAS_CLASSIFY:
            try:
                with open(csv_path, "r", encoding="utf-8") as fh:
                    reader = csv.reader(fh)
                    headers = next(reader, [])
                detected = _detect(headers)
                if detected:
                    return detected
            except OSError:
                pass
        return mapping
