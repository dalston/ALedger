"""pipeline.ofx — parse OFX/QFX bank statements (SGML-ish or XML).

Purpose: turn an OFX/QFX statement into normalised transactions for
the import pipeline (reconcile / import), Decimal amounts only.
Inputs: OFX text or Path. Outputs: list[OfxTransaction].
Invariants:
  - OFX 1.x SGML (unclosed leaf tags) and OFX 2.x XML (closed tags)
    both parse: a field value runs to the next ``<`` or newline.
  - DTPOSTED is YYYYMMDD[HHMMSS[.fff]][[tz]]; only the date is kept.
  - Description is NAME, else MEMO; a generic NAME (e.g. "DEBIT CARD
    PURCHASE") yields to a present MEMO. MEMO is kept separately.
  - Errors name the STMTTRN block index only — never amounts,
    descriptions, or FITIDs (no financial data in error output).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

__all__ = ["OfxTransaction", "OfxError", "parse_ofx", "parse_ofx_file",
           "is_ofx_text"]

_BLOCK_RE = re.compile(r"<STMTTRN>(.*?)</STMTTRN>", re.S | re.I)
_OPEN_RE = re.compile(r"<STMTTRN>", re.I)
# NAME values that carry no merchant information; MEMO wins over these.
_GENERIC_NAMES = {
    "DEBIT CARD PURCHASE", "POS DEBIT", "POS PURCHASE", "CHECKCARD",
    "VISA PURCHASE", "VISA DEBIT", "ACH DEBIT", "ACH CREDIT",
    "PURCHASE", "DEBIT", "CREDIT", "WITHDRAWAL", "DEPOSIT",
    "BILL PAY", "ONLINE PAYMENT", "RECURRING PAYMENT", "CHECK",
}


class OfxError(ValueError):
    """OFX/QFX input is malformed (message carries no financial data)."""


@dataclass(frozen=True)
class OfxTransaction:
    date: date
    amount: Decimal  # signed as the bank wrote it; never float
    description: str
    name: str = ""
    memo: str = ""
    fitid: str = ""
    trntype: str = ""
    check_number: str = ""
    currency: str = "USD"


def is_ofx_text(text: str) -> bool:
    """True if the text looks like OFX/QFX (header or STMTTRN blocks)."""
    head = text[:2048].upper()
    return "OFXHEADER" in head or "<OFX" in head or "<STMTTRN>" in head


def _field(block: str, tag: str) -> str:
    """First <TAG>value in a block; value ends at '<' or newline."""
    m = re.search(rf"<{tag}>([^<\r\n]*)", block, re.I)
    if not m:
        return ""
    return " ".join(html.unescape(m.group(1)).split())


def _parse_date(raw: str, index: int) -> date:
    digits = re.match(r"(\d{4})(\d{2})(\d{2})", raw.strip())
    if not digits:
        raise OfxError(f"STMTTRN #{index}: bad DTPOSTED")
    try:
        return date(int(digits.group(1)), int(digits.group(2)),
                    int(digits.group(3)))
    except ValueError as exc:
        raise OfxError(f"STMTTRN #{index}: bad DTPOSTED") from exc


def _parse_amount(raw: str, index: int) -> Decimal:
    cleaned = raw.strip().replace(",", "").replace("$", "").replace(" ", "")
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise OfxError(f"STMTTRN #{index}: bad TRNAMT") from exc


def _blocks(text: str) -> list[str]:
    blocks = _BLOCK_RE.findall(text)
    if blocks:
        return blocks
    # SGML files occasionally omit </STMTTRN>; split on the open tag
    # and cut each chunk at the next aggregate close.
    parts = _OPEN_RE.split(text)[1:]
    return [re.split(r"</(?:BANKTRANLIST|STMTRS|CCSTMTRS)>", p,
                     flags=re.I)[0] for p in parts]


def parse_ofx(text: str) -> list[OfxTransaction]:
    """Parse OFX/QFX text into transactions, in file order.

    Raises OfxError when there are no STMTTRN blocks or a block lacks
    a usable DTPOSTED/TRNAMT.
    """
    currency = (_field(text, "CURDEF") or "USD").upper()
    blocks = _blocks(text)
    if not blocks:
        raise OfxError("no STMTTRN transactions found")
    out: list[OfxTransaction] = []
    for index, block in enumerate(blocks, 1):
        posted = _field(block, "DTPOSTED") or _field(block, "DTUSER")
        amount_raw = _field(block, "TRNAMT")
        if not posted:
            raise OfxError(f"STMTTRN #{index}: missing DTPOSTED")
        if not amount_raw:
            raise OfxError(f"STMTTRN #{index}: missing TRNAMT")
        name = _field(block, "NAME")
        memo = _field(block, "MEMO")
        if name and name.upper() in _GENERIC_NAMES and memo:
            description = memo
        else:
            description = name or memo
        out.append(OfxTransaction(
            date=_parse_date(posted, index),
            amount=_parse_amount(amount_raw, index),
            description=description,
            name=name, memo=memo,
            fitid=_field(block, "FITID"),
            trntype=_field(block, "TRNTYPE").upper(),
            check_number=_field(block, "CHECKNUM"),
            currency=currency))
    return out


def parse_ofx_file(path: str | Path) -> list[OfxTransaction]:
    """Parse an OFX/QFX file. Banks emit UTF-8 or latin-1; try both."""
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return parse_ofx(raw.decode(encoding))
        except UnicodeDecodeError:
            continue
    raise OfxError("cannot decode statement file")  # pragma: no cover
