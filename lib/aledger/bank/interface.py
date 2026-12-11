"""bank.interface — EXPERIMENTAL bank adapters (Plaid stub).

Purpose: a small adapter protocol plus a Plaid implementation that
maps Plaid transaction JSON to balanced journal Transactions.
Inputs: env PLAID_CLIENT_ID / PLAID_SECRET (required), optional
  PLAID_ACCESS_TOKEN and PLAID_ENV (sandbox|production, default
  sandbox). Outputs: list[journal.Transaction], status dicts.
Invariants:
  - EXPERIMENTAL: mapping is unit-tested with fakes; the live Plaid
    call has never run against real credentials.
  - Credentials come from the environment only. They are never
    stored on the adapter, written to disk, logged, or included in
    errors/reprs; they are read transiently at call time and sent
    only to Plaid over HTTPS by the default transport.
  - No network without credentials AND an explicit confirmed=True
    (the CLI's --yes). Missing credentials raise BankError with
    code "bank-not-configured" naming the missing variables only.
  - Plaid sign convention: amount > 0 is money OUT of the account
    (a purchase), amount < 0 is money IN. The bank posting is the
    negation; the counter posting carries Plaid's amount as-is, so
    a purchase lands positive on expenses:uncategorized and income
    lands negative on income:uncategorized. Decimal only: JSON
    numbers go through Decimal(str(x)), never Decimal(float).
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Callable, Mapping, Protocol, runtime_checkable

from ..core.money import Money
from ..journal import Posting, Transaction

__all__ = ["BankError", "BankAdapter", "PlaidAdapter",
           "plaid_transactions_to_journal", "REQUIRED_ENV",
           "DEFAULT_BANK_ACCOUNT"]

DEFAULT_BANK_ACCOUNT = "assets:bank:checking"
REQUIRED_ENV = ("PLAID_CLIENT_ID", "PLAID_SECRET")
_ENV_HOSTS = {"sandbox": "https://sandbox.plaid.com",
              "production": "https://production.plaid.com"}


class BankError(Exception):
    """Coded experimental-bank failure. str() is safe to show: it
    never carries credentials, amounts, or descriptions."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.exit_code = 1


@runtime_checkable
class BankAdapter(Protocol):
    """What a bank adapter must provide. fetch_transactions must
    refuse to touch the network unless confirmed is True."""

    name: str

    def configured(self) -> bool: ...
    def status(self) -> dict: ...
    def fetch_transactions(self, *, confirmed: bool = False
                           ) -> list[Transaction]: ...


def _clean_description(raw: object) -> str:
    text = " ".join(str(raw or "").replace(";", " ").split())
    text = text.lstrip("*! ").strip()
    return text[:120] or "Plaid transaction"


def _plaid_amount(raw: object, index: int) -> Decimal:
    if isinstance(raw, bool) or raw is None:
        raise BankError("bank-bad-transaction",
                        f"Plaid transaction #{index}: missing amount")
    try:
        amount = Decimal(str(raw).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        raise BankError("bank-bad-transaction",
                        f"Plaid transaction #{index}: bad amount") \
            from None
    if not amount.is_finite():
        raise BankError("bank-bad-transaction",
                        f"Plaid transaction #{index}: bad amount")
    return amount


def _plaid_date(item: Mapping, index: int) -> date:
    raw = item.get("date") or item.get("authorized_date") or ""
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError:
        raise BankError("bank-bad-transaction",
                        f"Plaid transaction #{index}: bad date") \
            from None


def plaid_transactions_to_journal(
        payload: object, *,
        bank_account: str = DEFAULT_BANK_ACCOUNT,
        expense_account: str = "expenses:uncategorized",
        income_account: str = "income:uncategorized",
) -> list[Transaction]:
    """Map Plaid JSON to balanced journal entries (pure, no I/O).

    Accepts a /transactions/sync body ({"added": [...]}), a
    /transactions/get body ({"transactions": [...]}), or a bare
    list of transaction objects. Pending transactions get the
    hledger "!" status; each entry is tagged tag:plaid and carries
    the Plaid transaction_id in its comment for later dedupe.
    """
    if isinstance(payload, Mapping):
        items = payload.get("added")
        if items is None:
            items = payload.get("transactions")
        if items is None:
            raise BankError(
                "bank-bad-transaction",
                "Plaid payload has no 'added'/'transactions' list")
    else:
        items = payload
    if not isinstance(items, list):
        raise BankError("bank-bad-transaction",
                        "Plaid transactions payload is not a list")
    out: list[Transaction] = []
    for index, item in enumerate(items, 1):
        if not isinstance(item, Mapping):
            raise BankError("bank-bad-transaction",
                            f"Plaid transaction #{index}: not an object")
        amount = _plaid_amount(item.get("amount"), index)
        currency = str(item.get("iso_currency_code")
                       or item.get("unofficial_currency_code")
                       or "USD").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise BankError("bank-bad-transaction",
                            f"Plaid transaction #{index}: bad currency")
        counter = expense_account if amount >= 0 else income_account
        description = _clean_description(
            item.get("merchant_name") or item.get("name"))
        txn_id = re.sub(r"[^A-Za-z0-9_-]", "",
                        str(item.get("transaction_id") or ""))
        comment = "tag:plaid" + (f", plaid-id:{txn_id}" if txn_id
                                 else "")
        out.append(Transaction(
            date=_plaid_date(item, index),
            description=description,
            postings=[Posting(bank_account,
                              Money(-amount, currency)),
                      Posting(counter, Money(amount, currency))],
            comment=comment,
            status="!" if item.get("pending") else ""))
    return out


def _default_transport(url: str, payload: dict) -> dict:
    """POST JSON to Plaid. The payload carries credentials: it is
    never logged, and error bodies (which could echo request data)
    are never surfaced — status code only."""
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise BankError(
            "bank-plaid-error",
            f"Plaid request failed (HTTP {exc.code})",
            hint="check PLAID_ENV and that the credentials match it"
        ) from None
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise BankError(
            "bank-plaid-error", "Plaid request failed (network/JSON)",
            hint="check connectivity and PLAID_ENV") from None


class PlaidAdapter:
    """EXPERIMENTAL Plaid adapter (stub: sync endpoint only).

    ``environ`` is injectable for tests; credential values are read
    from it transiently inside fetch_transactions and are not kept
    as attributes. ``transport(url, payload) -> dict`` is injectable
    so tests never touch the network.
    """

    name = "plaid"

    def __init__(self, environ: Mapping | None = None,
                 transport: Callable[[str, dict], dict] | None = None,
                 bank_account: str = DEFAULT_BANK_ACCOUNT):
        self._environ = os.environ if environ is None else environ
        self._transport = transport or _default_transport
        self.bank_account = bank_account

    def __repr__(self) -> str:  # never include credential values
        return (f"PlaidAdapter(configured={self.configured()}, "
                f"bank_account={self.bank_account!r})")

    def missing_env(self) -> list[str]:
        """Required variable NAMES that are unset/blank (no values)."""
        return [name for name in REQUIRED_ENV
                if not str(self._environ.get(name) or "").strip()]

    def configured(self) -> bool:
        return not self.missing_env()

    def status(self) -> dict:
        return {"adapter": self.name, "experimental": True,
                "configured": self.configured(),
                "missing_env": self.missing_env(),
                "required_env": list(REQUIRED_ENV),
                "plaid_env": self._plaid_env()}

    def _plaid_env(self) -> str:
        raw = str(self._environ.get("PLAID_ENV") or "sandbox") \
            .strip().lower()
        return raw if raw in _ENV_HOSTS else "sandbox"

    def fetch_transactions(self, *, confirmed: bool = False
                           ) -> list[Transaction]:
        """Fetch + map one /transactions/sync page. Refuses without
        credentials (bank-not-configured) or without confirmed=True
        (bank-not-confirmed); in both cases no network is attempted.
        Does not write the journal — the caller reviews the entries.
        """
        missing = self.missing_env()
        if missing:
            raise BankError(
                "bank-not-configured",
                "Plaid is not configured (missing "
                + ", ".join(missing) + ")",
                hint="set " + " and ".join(missing)
                     + " in the environment; never commit them")
        if not confirmed:
            raise BankError(
                "bank-not-confirmed",
                "Plaid sync not confirmed; no network attempted",
                hint="re-run with --yes to contact Plaid")
        payload = {
            "client_id": str(self._environ["PLAID_CLIENT_ID"]).strip(),
            "secret": str(self._environ["PLAID_SECRET"]).strip(),
        }
        access_token = str(
            self._environ.get("PLAID_ACCESS_TOKEN") or "").strip()
        if access_token:
            payload["access_token"] = access_token
        url = _ENV_HOSTS[self._plaid_env()] + "/transactions/sync"
        try:
            body = self._transport(url, payload)
        finally:
            payload.clear()  # drop credential refs promptly
        return plaid_transactions_to_journal(
            body, bank_account=self.bank_account)
