"""receipts.ocr — EXPERIMENTAL receipt OCR + field heuristics.

Purpose: extract merchant / date / total from a receipt image so
`receipt add` can preview (and optionally create) a journal entry.
Inputs: image/PDF/text path, or raw OCR text.
Outputs: ReceiptData (Decimal amount or None, date or None).
Invariants:
  - EXPERIMENTAL heuristics: OCR quality varies; every field may
    be None and the CLI preview is the human check. Nothing here
    writes the journal.
  - Tesseract runs as an argv subprocess (never shell=True). If it
    is absent, ReceiptError code "receipt-ocr-missing" names the
    install hint instead of failing obscurely.
  - Amounts are Decimal, parsed from text; never float.
  - Plain-text receipts (.txt) are read directly, no OCR needed.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

__all__ = ["ReceiptError", "ReceiptData", "parse_receipt_text",
           "run_ocr", "ocr_receipt", "tesseract_available",
           "INSTALL_HINT"]

INSTALL_HINT = ("install tesseract: `sudo apt install "
                "tesseract-ocr` (Debian/Ubuntu) or "
                "`brew install tesseract` (macOS)")

_MONEY_RE = re.compile(
    r"\(?\$?\s*(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})\)?")
_TOTAL_RE = re.compile(
    r"\b(grand\s+total|total\s+due|amount\s+due|balance\s+due|"
    r"total)\b", re.I)
_NOT_TOTAL_RE = re.compile(
    r"\b(sub\s*-?\s*total|tax|change|cash|tender(?:ed)?|tip|"
    r"discount|savings?)\b", re.I)
_DATE_RES = (
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"), "%m/%d/%Y"),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2})\b"), "%m/%d/%y"),
    (re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{4})\b"), "%m-%d-%Y"),
)
_MONTH_DATE_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)
_DAY_MONTH_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"[a-z]*\.?\s+(\d{4})\b", re.I)


class ReceiptError(Exception):
    """Coded experimental-receipt failure; str() is safe to show
    (no amounts/descriptions from the receipt)."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.exit_code = 1


@dataclass(frozen=True)
class ReceiptData:
    merchant: str | None
    date: date | None
    amount: Decimal | None  # positive total paid, Decimal only
    currency: str = "USD"
    raw_text: str = ""

    def as_dict(self) -> dict:
        return {"merchant": self.merchant,
                "date": self.date.isoformat() if self.date else None,
                "amount": (str(self.amount)
                           if self.amount is not None else None),
                "currency": self.currency}


def _amounts_in(line: str) -> list[Decimal]:
    out = []
    for match in _MONEY_RE.finditer(line):
        try:
            out.append(Decimal(
                match.group(1).replace(",", "") + "."
                + match.group(2)))
        except InvalidOperation:  # pragma: no cover - regex shape
            continue
    return out


def _parse_amount(lines: list[str]) -> Decimal | None:
    """Prefer the last TOTAL/AMOUNT DUE line; else the largest
    amount outside subtotal/tax/change/cash lines."""
    total: Decimal | None = None
    fallback: list[Decimal] = []
    for line in lines:
        amounts = _amounts_in(line)
        if not amounts:
            continue
        if _TOTAL_RE.search(line) and not _NOT_TOTAL_RE.search(line):
            total = amounts[-1]
        elif not _NOT_TOTAL_RE.search(line):
            fallback.extend(amounts)
    if total is not None:
        return total
    return max(fallback) if fallback else None


def _valid(day: date | None) -> date | None:
    if day is not None and 2000 <= day.year <= 2099:
        return day
    return None


def _parse_date(text: str) -> date | None:
    for pattern, fmt in _DATE_RES:
        for match in pattern.finditer(text):
            try:
                parsed = datetime.strptime(match.group(0), fmt).date()
            except ValueError:
                continue
            if _valid(parsed):
                return parsed
    for pattern, fmt in ((_MONTH_DATE_RE, "%b %d %Y"),
                         (_DAY_MONTH_RE, "%d %b %Y")):
        match = pattern.search(text)
        if match:
            raw = " ".join(match.groups())
            try:
                return _valid(datetime.strptime(
                    raw, fmt.replace("%b", "%b")).date())
            except ValueError:
                continue
    return None


def _parse_merchant(lines: list[str]) -> str | None:
    """First line that looks like a name: >=2 letters, not a
    total/date/amount line, not mostly digits."""
    for line in lines:
        cleaned = " ".join(line.replace(";", " ").split())
        cleaned = cleaned.strip(" *#=-_").lstrip("*! ").strip()
        if len(re.findall(r"[A-Za-z]", cleaned)) < 2:
            continue
        if _TOTAL_RE.search(cleaned) or _NOT_TOTAL_RE.search(cleaned):
            continue
        if _parse_date(cleaned) is not None and \
                len(re.findall(r"[A-Za-z]", cleaned)) < 6:
            continue
        digits = len(re.findall(r"\d", cleaned))
        if digits > len(cleaned) // 2:
            continue
        return cleaned[:80]
    return None


def parse_receipt_text(text: str) -> ReceiptData:
    """Heuristic merchant/date/total from OCR (or plain) text."""
    raw = text or ""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    return ReceiptData(merchant=_parse_merchant(lines),
                       date=_parse_date(raw),
                       amount=_parse_amount(lines),
                       raw_text=raw)


def tesseract_available(which: Callable = shutil.which) -> bool:
    return which("tesseract") is not None


def run_ocr(path: str | Path, *, which: Callable = shutil.which,
            runner: Callable = subprocess.run) -> str:
    """OCR one file with tesseract (argv subprocess, no shell).

    Raises ReceiptError "receipt-ocr-missing" (with install hint)
    when tesseract is absent, "receipt-ocr-failed" on a bad run.
    """
    target = Path(path)
    if not target.is_file():
        raise ReceiptError("receipt-not-found",
                           "receipt file does not exist",
                           hint="pass an existing receipt file path")
    exe = which("tesseract")
    if not exe:
        raise ReceiptError(
            "receipt-ocr-missing",
            "tesseract is not installed; receipt OCR unavailable",
            hint=INSTALL_HINT)
    try:
        proc = runner([exe, str(target), "stdout", "--psm", "6"],
                      capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ReceiptError(
            "receipt-ocr-failed", "tesseract could not run",
            hint=INSTALL_HINT) from None
    if proc.returncode != 0:
        raise ReceiptError(
            "receipt-ocr-failed",
            f"tesseract failed (exit {proc.returncode})",
            hint="check the file is a readable image/PDF")
    out = proc.stdout
    return out.decode("utf-8", "replace") \
        if isinstance(out, bytes) else str(out or "")


def ocr_receipt(path: str | Path, **kwargs) -> ReceiptData:
    """ReceiptData for a file: .txt read directly, else tesseract."""
    target = Path(path)
    if target.suffix.lower() == ".txt":
        if not target.is_file():
            raise ReceiptError("receipt-not-found",
                               "receipt file does not exist",
                               hint="pass an existing receipt file")
        text = target.read_text(encoding="utf-8", errors="replace")
        return parse_receipt_text(text)
    return parse_receipt_text(run_ocr(target, **kwargs))
