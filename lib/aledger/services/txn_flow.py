"""services.txn_flow — destination/from ("to/from") view of a txn.

Purpose: the one rule every interface uses to say where money went
  and where it came from, instead of each view guessing a "counter"
  account (which breaks for income, transfers, refunds, cards).
Rule: semantic and stable, so labels never flip when a sign does
  (a pending/refund expense row must read like its neighbours).
  Account type decides first, sign only where type cannot:
    expense/refund dest expenses:* (amount signed: refund < 0)
                   from assets:bank:* / liabilities:*
    income         dest assets:bank:*       from income:*
    transfer       dest receiving account   from sending account
    card purchase  dest expenses:*          from liabilities:*
    card payment   dest liabilities:*       from assets:bank:*
    borrowing      dest assets:*            from liabilities:*
    uncategorized  dest expenses:uncategorized, from the bank side
  I.e. any expenses:* posting is a destination; else income:*
  postings are sources into balance accounts (assets/liabilities/
  equity); else (transfers, card payments, borrowing, equity)
  positive effective postings are destinations, negative sources.
  Zero postings are neither destination nor source. When *every*
  posting is zero (a $0.00 entry), the first posting is reported as
  the destination and the second (if any) as the source, so the row
  still names both accounts. A single inferred (amount-less)
  posting is valued as the negation of the others when they share
  one commodity — that is what hledger infers for it.
Public API: flow_dict(txn), flow_from_posting_dicts(postings).
  Both return the same JSON-shaped dict (see _flow); amounts are
  signed Decimal strings, displays are Money strings. Source
  amounts stay negative in ``sources``; tips show magnitudes.
Depends on: core.money only. No HTML, nothing logged.
Invariants: Decimal money; destinations are never summed across
  commodities (``amount`` falls back to the first destination).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from ..core.money import DEFAULT_COMMODITY, Money

__all__ = ["flow_dict", "flow_from_posting_dicts"]


def _entry(account: str, amount: Decimal, commodity: str) -> dict:
    money = Money(amount, commodity)
    return {"account": account, "amount": str(money.amount),
            "commodity": money.commodity, "display": str(money)}


def _label(entries: list[dict]) -> str:
    """Single account name, 'Split (n)' for several, '' for none."""
    if len(entries) == 1:
        return entries[0]["account"]
    if len(entries) > 1:
        return f"Split ({len(entries)})"
    return ""


def _tip(prefix: str, entries: list[dict]) -> str:
    """'From: acct $1.00, acct2 $2.00' — every side listed, with
    magnitudes (the sign is already implied by From/To)."""
    if not entries:
        return ""
    parts = []
    for e in entries:
        magnitude = Money(abs(Decimal(e["amount"])), e["commodity"])
        parts.append(f"{e['account']} {magnitude}")
    return f"{prefix}: " + ", ".join(parts)


def _flow(items: list[tuple[str, Decimal | None, str]],
          posting_count: int) -> dict:
    """items: (account, signed amount|None=inferred, commodity)."""
    # Value a lone inferred posting as the balancing negation.
    inferred = [i for i, (_, amt, _) in enumerate(items)
                if amt is None]
    known = [(amt, com) for _, amt, com in items if amt is not None]
    if len(inferred) == 1 and known \
            and len({com for _, com in known}) == 1:
        commodity = known[0][1]
        total = sum((amt for amt, _ in known), Decimal(0))
        account = items[inferred[0]][0]
        items = list(items)
        items[inferred[0]] = (account, -total, commodity)
    valued = [(acct, amt, com) for acct, amt, com in items
              if amt is not None]
    nonzero = [(a, amt, c) for a, amt, c in valued if amt != 0]
    def root(acct):
        return acct.split(":", 1)[0].strip().lower()
    expenses = [x for x in nonzero if root(x[0]) == "expenses"]
    income = [x for x in nonzero if root(x[0]) == "income"]
    balance = [x for x in nonzero
               if root(x[0]) in ("assets", "liabilities", "equity")]
    if expenses:
        # Purpose account is the destination even when negative
        # (refund/pending reversal): amount stays signed.
        dest_items = expenses
        src_items = [x for x in nonzero if x not in expenses]
    elif income and balance:
        dest_items = balance
        src_items = [x for x in nonzero if x not in balance]
    else:
        dest_items = [x for x in nonzero if x[1] > 0]
        src_items = [x for x in nonzero if x[1] < 0]
    destinations = [_entry(a, amt, c) for a, amt, c in dest_items]
    sources = [_entry(a, amt, c) for a, amt, c in src_items]
    if not destinations and not sources and valued:
        # All-zero entry: expense posting is the destination if
        # present, else first posting; second/other is source.
        dest = next((x for x in valued
                     if root(x[0]) == "expenses"), valued[0])
        destinations = [_entry(*dest)]
        rest = [x for x in valued if x is not dest]
        if rest:
            sources = [_entry(*rest[0])]
    if destinations and len({e["commodity"]
                             for e in destinations}) == 1:
        commodity = destinations[0]["commodity"]
        total = sum((Decimal(e["amount"]) for e in destinations),
                    Decimal(0))
        amount = str(Money(total, commodity))
    elif destinations:
        amount = destinations[0]["display"]
    else:
        amount = ""
    return {
        "destinations": destinations,
        "sources": sources,
        "destination": (destinations[0]["account"]
                        if len(destinations) == 1 else ""),
        "destination_label": _label(destinations),
        "from_account": (sources[0]["account"]
                         if len(sources) == 1 else ""),
        "from_label": _label(sources),
        "split": len(destinations) > 1 or len(sources) > 1,
        "simple": posting_count == 2,
        "amount": amount,
        "from_tip": _tip("From", sources),
        "dest_tip": _tip("To", destinations),
    }


def flow_dict(txn) -> dict:
    """Flow dict for a journal Transaction (effective amounts)."""
    items = []
    for posting in txn.postings:
        eff = posting.effective()
        if eff is None:
            items.append((posting.account, None, DEFAULT_COMMODITY))
        else:
            items.append((posting.account, eff.amount, eff.commodity))
    return _flow(items, len(txn.postings))


def _dict_amount(value) -> Decimal | None:
    """Dashboard posting amount -> Decimal|None. Strings may carry
    '$'/','; floats are rejected (no float money anywhere)."""
    if value is None or value == "":
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("posting amount must be a decimal string")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        cleaned = value.strip().replace("$", "").replace(",", "")
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            raise ValueError(
                "posting amount must be a decimal string") from None
    raise ValueError("posting amount must be a decimal string")


def flow_from_posting_dicts(postings) -> dict:
    """Flow dict for dashboard-compat posting dicts:
    ``{"account": str, "amount": str|int|Decimal|None,
    "commodity": str|None, ...}`` (extra keys ignored; a missing
    commodity defaults to USD, a None amount is the inferred
    balancing posting)."""
    postings = list(postings or [])
    items = []
    symbols = {"$": "USD", "₪": "ILS", "€": "EUR", "£": "GBP"}
    for posting in postings:
        commodity = str(posting.get("commodity")
                        or DEFAULT_COMMODITY).strip()
        commodity = symbols.get(commodity, commodity.upper())
        items.append((str(posting.get("account") or ""),
                      _dict_amount(posting.get("amount")), commodity))
    return _flow(items, len(postings))
