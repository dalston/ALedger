"""services.txn_flow — destination/from ("to/from") view of a txn.

Purpose: the one rule every interface uses to say where money went
  and where it came from, instead of each view guessing a "counter"
  account (which breaks for income, transfers, refunds, cards).
Rule: positive *effective* postings (``Posting.effective()`` — the
  @ cost when present, else the amount) are destinations; negative
  effective postings are sources. That one sign rule covers every
  shape with no account-prefix special cases:
    expense        dest expenses:*          from assets:bank:*
    income         dest assets:bank:*       from income:*
    transfer       dest receiving account   from sending account
    refund         dest assets:bank:*       from expenses:*
    card purchase  dest expenses:*          from liabilities:*
    card payment   dest liabilities:*       from assets:bank:*
    uncategorized  dest expenses:uncategorized, from the bank side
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
    destinations = [_entry(a, amt, c) for a, amt, c in valued
                    if amt > 0]
    sources = [_entry(a, amt, c) for a, amt, c in valued if amt < 0]
    if not destinations and not sources and valued:
        # All-zero entry: first posting is the destination, the
        # second the source; any further zero postings are neither.
        destinations = [_entry(*valued[0])]
        if len(valued) > 1:
            sources = [_entry(*valued[1])]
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
