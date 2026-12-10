"""hl_receipt_parse — heuristic regex parser for receipt OCR text.

Pure parsing module; no I/O.  Given text already extracted from a
receipt image (via :mod:`hl.hl_receipt`), :func:`parse_receipt`
returns a :class:`ReceiptCandidate` with best-effort merchant, date,
total amount, line items, and a per-field confidence map.

Stdlib only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as _date
from decimal import Decimal, InvalidOperation
from typing import Optional

__all__ = ["ReceiptCandidate", "parse_receipt"]


# ── Data model ─────────────────────────────────────────────────────────


@dataclass
class ReceiptCandidate:
    merchant: str = ""
    date: Optional[_date] = None
    amount: Optional[Decimal] = None
    line_items: list[tuple[str, Decimal]] = field(default_factory=list)
    confidence: dict[str, float] = field(default_factory=dict)
    raw_text: str = ""

    def to_dict(self) -> dict:
        return {
            "merchant": self.merchant,
            "date": self.date.isoformat() if self.date else None,
            "amount": str(self.amount) if self.amount is not None else None,
            "line_items": [
                {"description": d, "amount": str(a)}
                for d, a in self.line_items
            ],
            "confidence": dict(self.confidence),
        }


# ── Regexes ────────────────────────────────────────────────────────────

_AMOUNT_RE = re.compile(r"\$?\s*(-?\d{1,6}(?:[,]\d{3})*(?:\.\d{2}))")
_TOTAL_RE = re.compile(
    r"(?im)^\s*(?:grand\s+)?(?:total|amount\s+due|balance\s+due|total\s+due)"
    r"[\s:.\-]*\$?\s*(-?\d{1,6}(?:[,]\d{3})*(?:\.\d{2}))"
)
_DATE_PATTERNS = [
    # ISO: 2026-04-30
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "iso"),
    # US: 04/30/2026 or 4/30/26
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b"), "us"),
    # MMM DD YYYY (Jan 5 2026)
    (
        re.compile(
            r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
            r"(\d{1,2}),?\s+(\d{2,4})\b",
            re.IGNORECASE,
        ),
        "mon",
    ),
]
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_LINE_ITEM_RE = re.compile(
    r"^\s*(?P<desc>.{2,60}?)\s{2,}\$?\s*(?P<amt>-?\d{1,5}\.\d{2})\s*$"
)
_NOISE_LINE = re.compile(
    r"(?i)^\s*(?:total|subtotal|tax|change|cash|tend|debit|credit|"
    r"visa|mastercard|amex|disc(?:over)?|balance|payment|amount\s+due|"
    r"thank|receipt|approval|auth|ref|merchant|store|tel|phone|"
    r"\d{3,}|.+\d{4})\b"
)
_ADDRESS_HINT = re.compile(
    r"(?i)\b(?:st(?:reet)?|ave(?:nue)?|blvd|rd|road|ste|suite|"
    r"hwy|highway|drive|dr|lane|ln)\b"
    r"|^\s*\d+\s+\w+"
    r"|\b[a-z]{2}\s+\d{5}(?:-\d{4})?\b"
)


# ── Helpers ────────────────────────────────────────────────────────────


def _to_decimal(s: str) -> Optional[Decimal]:
    try:
        return Decimal(s.replace(",", "").strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None


def _normalize_year(y: int) -> int:
    if y < 100:
        # Two-digit year: assume 2000s for 0..69, 1900s for 70..99
        return 2000 + y if y < 70 else 1900 + y
    return y


def _parse_date_match(m: re.Match, kind: str) -> Optional[_date]:
    try:
        if kind == "iso":
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        elif kind == "us":
            mo, d = int(m.group(1)), int(m.group(2))
            y = _normalize_year(int(m.group(3)))
        elif kind == "mon":
            mo = _MONTHS.get(m.group(1)[:3].lower())
            if mo is None:
                return None
            d = int(m.group(2))
            y = _normalize_year(int(m.group(3)))
        else:
            return None
        return _date(y, mo, d)
    except (ValueError, TypeError):
        return None


def _extract_date(text: str) -> tuple[Optional[_date], float]:
    today = _date.today()
    for pat, kind in _DATE_PATTERNS:
        for m in pat.finditer(text):
            d = _parse_date_match(m, kind)
            if d is None:
                continue
            # Sanity bounds: between 2000-01-01 and ~30 days in future
            if d.year < 2000:
                continue
            if (d - today).days > 30:
                continue
            if (today - d).days > 365 * 5:
                continue
            return d, 0.85 if kind == "iso" else 0.75
    return None, 0.0


def _extract_amount(text: str) -> tuple[Optional[Decimal], float]:
    # Strongest signal: explicit TOTAL line
    m = _TOTAL_RE.search(text)
    if m:
        amt = _to_decimal(m.group(1))
        if amt is not None and amt > 0:
            return amt, 0.9
    # Fallback: largest dollar amount in last third of text
    lines = text.splitlines()
    if not lines:
        return None, 0.0
    tail = lines[max(0, len(lines) * 2 // 3):]
    candidates: list[Decimal] = []
    for line in tail:
        for am in _AMOUNT_RE.finditer(line):
            amt = _to_decimal(am.group(1))
            if amt is not None and amt > 0:
                candidates.append(amt)
    if candidates:
        return max(candidates), 0.4
    return None, 0.0


def _extract_merchant(text: str) -> tuple[str, float]:
    for raw in text.splitlines():
        line = raw.strip()
        if len(line) < 3 or len(line) > 60:
            continue
        if _AMOUNT_RE.search(line):
            continue
        if any(p.search(line) for p, _ in _DATE_PATTERNS):
            continue
        if _ADDRESS_HINT.search(line):
            continue
        if not re.search(r"[A-Za-z]", line):
            continue
        # Reject lines that are mostly digits/punctuation
        letters = sum(c.isalpha() for c in line)
        if letters < max(3, len(line) // 3):
            continue
        # Confidence: stronger when uppercase-dominant (typical headers)
        upper = sum(c.isupper() for c in line if c.isalpha())
        ratio = upper / max(1, letters)
        conf = 0.8 if ratio > 0.6 else 0.55
        return line, conf
    return "", 0.0


def _extract_line_items(text: str) -> list[tuple[str, Decimal]]:
    items: list[tuple[str, Decimal]] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if _NOISE_LINE.match(line):
            continue
        m = _LINE_ITEM_RE.match(line)
        if not m:
            continue
        desc = m.group("desc").strip()
        amt = _to_decimal(m.group("amt"))
        if amt is None or amt <= 0:
            continue
        if not re.search(r"[A-Za-z]", desc):
            continue
        items.append((desc, amt))
    return items


# ── Public API ─────────────────────────────────────────────────────────


def parse_receipt(text: str) -> ReceiptCandidate:
    """Parse OCR text into a :class:`ReceiptCandidate`.

    All fields are best-effort; consumers should check
    ``confidence[<field>]`` before treating a value as authoritative.
    Empty input returns an empty candidate (confidence all zero).
    """
    if not text or not text.strip():
        return ReceiptCandidate(raw_text=text or "")

    merchant, mc = _extract_merchant(text)
    d, dc = _extract_date(text)
    amt, ac = _extract_amount(text)
    items = _extract_line_items(text)
    items_conf = 0.6 if items else 0.0

    return ReceiptCandidate(
        merchant=merchant,
        date=d,
        amount=amt,
        line_items=items,
        confidence={
            "merchant": mc,
            "date": dc,
            "amount": ac,
            "line_items": items_conf,
        },
        raw_text=text,
    )


# ── CLI (debugging) ────────────────────────────────────────────────────


def main(argv: Optional[list[str]] = None) -> int:
    """Print parse output for a text file (debug helper)."""
    import sys
    args = list(argv if argv is not None else sys.argv[1:])
    if not args or args[0] in ("-h", "--help"):
        sys.stderr.write(
            "usage: python -m hl.hl_receipt_parse <text-file>\n"
        )
        return 0
    try:
        with open(args[0], "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError as exc:
        sys.stderr.write(f"[ERROR] {exc}\n")
        return 1
    cand = parse_receipt(text)
    import json
    print(json.dumps(cand.to_dict(), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
