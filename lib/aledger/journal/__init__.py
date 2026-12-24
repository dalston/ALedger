"""journal — parse/write hledger journals. hledger stays the reader.

Purpose: parse transactions, check balancing, render back to journal text.
Inputs: journal text / Path. Outputs: list[Transaction].
Invariants:
  - Every transaction balances to zero per commodity (Decimal).
  - Never invent postings; an unbalanced transaction raises.
  - Rendering is hledger-compatible: YYYY-MM-DD desc / 4-space postings.
  - Comments (`; key:value`) are preserved on the description line.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..core.money import Money, parse_money

__all__ = ["Posting", "Transaction", "parse_journal", "parse_file",
           "render_transaction", "check_balanced", "JournalError",
           "clean_description"]

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+(.*)$")
_POST_RE = re.compile(r"^\s+(\S.*?)\s{2,}(\S.*)$")
_INCLUDE_RE = re.compile(r"^include\s+(.+)$")


class JournalError(ValueError):
    """Journal is malformed or unbalanced."""


def clean_description(text: str) -> str:
    """One-line journal-safe description: every whitespace run
    (incl. embedded newlines/CR/VT/FF/NEL/U+2028 from quoted CSV
    memos) collapses to one space; NUL/surrogates dropped. An
    embedded newline written verbatim orphans a line in the
    journal and poisons every later parse — never allow it."""
    cleaned = "".join(c for c in str(text or "")
                      if c != "\x00" and not 0xD800 <= ord(c) <= 0xDFFF)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_error(lineno: int, line: str) -> str:
    """Parse-failure message: line number only. The raw line is
    journal content (descriptions/amounts/accounts) and must
    never reach an error body or a log, verbose or not."""
    return f"line {lineno}: cannot parse line"


@dataclass
class Posting:
    account: str
    money: Money | None = None  # None = inferred (balancing) posting
    comment: str = ""
    cost: Money | None = None  # @ cost: effective value for balancing

    def effective(self) -> Money | None:
        """Value used for balancing: @ cost if present, else amount."""
        return self.cost if self.cost is not None else self.money


@dataclass
class Transaction:
    date: date
    description: str
    postings: list[Posting] = field(default_factory=list)
    comment: str = ""
    status: str = ""  # '', '*', '!'
    note: str = ""  # # NOTE: lines after header, prefix stripped

    def total_by_commodity(self) -> dict[str, Decimal]:
        totals: dict[str, Decimal] = {}
        for p in self.postings:
            eff = p.effective()
            if eff is None:
                continue
            totals[eff.commodity] = totals.get(
                eff.commodity, Decimal(0)) + eff.amount
        return totals


def check_balanced(txn: Transaction) -> None:
    """Raise JournalError if postings do not sum to zero per commodity.

    The message carries the date + commodity only — never the
    description or the amount (no financial data in error output).
    """
    for commodity, total in txn.total_by_commodity().items():
        if total != 0:
            raise JournalError(
                f"{txn.date}: unbalanced {commodity}")


def parse_journal(text: str) -> list[Transaction]:
    """Parse journal text. Skips include lines, comments, blank lines,
    periodic rules (~ ...) and price directives (P ...)."""
    txns: list[Transaction] = []
    current: Transaction | None = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith(";"):
            continue
        if line.startswith("# NOTE:") or line == "# NOTE":
            # Personal note belonging to the open transaction
            # (canonical placement: after header, before
            # postings; after postings also accepted).
            if current is not None:
                text_note = line[7:].lstrip() if len(line) > 7 else ""
                current.note = (current.note + "\n" + text_note
                                if current.note or text_note
                                else "")
                if current.note.startswith("\n"):
                    current.note = current.note[1:]
            continue
        if line.startswith("#"):
            continue  # plain comment line
        if line.startswith("~") or line.startswith("P ") or \
                _INCLUDE_RE.match(line) or line.startswith("D ") or \
                line.startswith("Y ") or line.startswith("alias ") or \
                line.startswith("commodity ") or line.startswith("account ") or \
                line.startswith("apply ") or line.startswith("end "):
            # Flush first: a directive after a transaction must
            # not discard it (lint_fix verify caught this).
            if current is not None:
                check_balanced(current)
                txns.append(current)
                current = None
            continue
        m = _DATE_RE.match(line)
        if m:
            if current is not None:
                check_balanced(current)
                txns.append(current)
            year, month, day = (int(m.group(i)) for i in (1, 2, 3))
            rest = m.group(4)
            status = ""
            if rest.startswith(("* ", "! ")):
                status, rest = rest[0], rest[2:]
            comment = ""
            if " ; " in rest or rest.startswith(";"):
                rest, _, comment = rest.partition(";")
                comment = comment.strip()
            current = Transaction(date(year, month, day),
                                  rest.strip(), [], comment, status)
            continue
        if current is not None and line.startswith((" ", "\t")):
            pm = _POST_RE.match(line)
            if not pm:
                # Posting with no amount (balancing posting).
                acct = line.strip()
                current.postings.append(Posting(acct))
                continue
            acct, amt = pm.group(1).strip(), pm.group(2).strip()
            # Amount may be '$1.00', 'ILS 100', '0.01 BTC', '($5.00)',
            # or costed '0.005 BTC @ $98,000.00' (cost = effective value).
            money, cost = _parse_amount(amt)
            current.postings.append(Posting(acct, money, cost=cost))
            continue
        raise JournalError(_parse_error(lineno, line))
    if current is not None:
        check_balanced(current)
        txns.append(current)
    return txns


def _parse_amount(text: str) -> tuple[Money, Money | None]:
    """Parse an amount. Returns (money, cost-or-None).

    Costed posting '0.005 BTC @ $98,000.00' -> (0.005 BTC, $490.00):
    the @ price is per-unit, so cost = amount * unit price.
    """
    neg = text.startswith("(") and text.endswith(")")
    if neg:
        text = text[1:-1]
    cost: Money | None = None
    if "@" in text:
        amount_text, _, price_text = text.partition("@")
        money = _parse_plain(amount_text.strip())
        unit = _parse_plain(price_text.strip().lstrip("@").strip())
        cost = Money(money.amount * unit.amount, unit.commodity)
        if neg:
            money, cost = -money, -cost
        return money, cost
    money = _parse_plain(text)
    return (-money if neg else money), None


def _parse_plain(text: str) -> Money:
    # '0.01 BTC' or 'BTC 0.01' or '$1.00' or 'ILS 100'. No sign handling
    # here — the caller (_parse_amount) handles parentheses/negation.
    parts = text.replace("$", "USD ").replace("₪", "ILS ").split()
    if len(parts) == 2:
        if parts[0].isalpha():
            return parse_money(parts[1], parts[0])
        return parse_money(parts[0], parts[1])
    return parse_money(text)


def parse_file(path: str | Path) -> list[Transaction]:
    return parse_journal(Path(path).read_text(encoding="utf-8"))


def render_transaction(txn: Transaction) -> str:
    """Render one transaction in hledger format."""
    check_balanced(txn)
    for field in (txn.description, txn.comment or "",
                  *(p.account for p in txn.postings)):
        if any(c in field for c in "\n\r\x0b\x0c\x85\u2028\u2029"):
            raise JournalError(
                "description/account contains a line break; "
                "collapse whitespace before writing")
    head = f"{txn.date.isoformat()}"
    if txn.status:
        head += f" {txn.status}"
    head += f" {txn.description}"
    if txn.comment:
        head += f"  ; {txn.comment}"
    lines = [head]
    for note_line in (txn.note or "").splitlines():
        lines.append("# NOTE: " + note_line if note_line
                     else "# NOTE:")
    for p in txn.postings:
        if p.money is None:
            amt = ""
        elif p.cost is not None:
            # Costed posting: '0.005 BTC @ $98,000.00' (unit price).
            unit = Money(p.cost.amount / p.money.amount,
                         p.cost.commodity) if p.money.amount != 0 else p.cost
            amt = f"  {p.money} @ {unit}"
        else:
            amt = f"  {p.money}"
        lines.append(f"    {p.account}{amt}")
    return "\n".join(lines)
