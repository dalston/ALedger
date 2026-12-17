"""csv_import.generic — header-mapped CSV for any bank.
Auto-detect/explicit mapping, debit/credit, date detection.
Decimal only; coded errors carrying no row data."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.money import Money
from ..journal import clean_description

__all__ = ["BankRow", "CsvImportError", "FIELDS", "detect_mapping",  # noqa: F401
           "parse_generic", "parse_amount", "detect_date_format",
           "csv_headers", "mapping_signature", "sanitize_filename",
           "load_remembered_mapping", "remember_mapping",
           "MAX_CSV_BYTES"]

MAX_CSV_BYTES = 5 * 1024 * 1024
FIELDS = ("date description amount debit credit balance "
          "check_number category").split()

_ALIASES = {k: v.split("|") for k, v in {
    "date": "date|posted|transaction date|posting date|posted date|"
            "trans date|value date|effective date",
    "description": "description|payee|name|memo|details|"
                   "transaction|merchant|narrative|particulars",
    "amount": "amount|transaction amount|value|net amount|amt",
    "debit": "debit|withdrawal|withdrawals|money out|paid out",
    "credit": "credit|deposit|deposits|money in|paid in",
    "balance": "balance|running balance|available balance|"
               "ending balance|current balance",
    "check_number": "check number|check|check #|check no|"
                    "cheque number|checknumber",
    "category": "category|account",
}.items()}
_DATE_FORMATS = ("%Y-%m-%d %Y/%m/%d %m/%d/%Y %d/%m/%Y %m-%d-%Y "
                 "%d-%m-%Y %m/%d/%y %d/%m/%y %d-%b-%Y").split() + \
    ["%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%Y-%m-%dT%H:%M:%S",
     "%m/%d/%Y %H:%M"]

class CsvImportError(ValueError):
    """Coded CSV failure (stable ``code``, one-line message)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

@dataclass(frozen=True)
class BankRow:
    date: date
    description: str
    check_number: str
    amount: Money
    balance: Money | None
    order: str
    account: str  # bank CSV account column value

    @property
    def category(self) -> str:  # legacy alias
        return self.account

def sanitize_filename(name: str | None) -> str:
    """Basename, safe chars, .csv suffix. Never a path."""
    base = re.sub(r"[^A-Za-z0-9._-]+", "-",
                  Path(str(name or "")).name.strip())
    base = re.sub(r"-+\.", ".", base).strip(".-")
    base = base or "upload"
    if not base.lower().endswith(".csv"): base += ".csv"
    return base[:120]

def _norm(header: str) -> str:
    return re.sub(r"\s+", " ", (header or "").lower()
                  .replace("_", " ")).strip()

def _reader(text: str):
    if text is None or not str(text).strip():
        raise CsvImportError("csv-empty", "CSV is empty")
    if len(str(text).encode("utf-8", "ignore")) > MAX_CSV_BYTES:
        raise CsvImportError("csv-too-large", "CSV over 5 MB limit")
    sample = str(text).lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(sample[:4096], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    # Skip bank preamble: first line mapping date+desc+money.
    lines = sample.splitlines()
    for skip in range(min(10, len(lines))):
        probe = next(csv.reader([lines[skip]], dialect=dialect), [])
        found = detect_mapping([h.strip() for h in probe])
        if found["date"] and found["description"] and any(
                found[k] for k in ("amount", "debit", "credit")):
            sample = "\n".join(lines[skip:])
            break
    reader = csv.DictReader(io.StringIO(sample), dialect=dialect)
    if not reader.fieldnames or not any(
            (h or "").strip() for h in reader.fieldnames):
        raise CsvImportError("csv-no-header", "CSV has no header")
    headers = [(h or "").strip() for h in reader.fieldnames]
    reader.fieldnames = headers
    return headers, reader

def csv_headers(text: str) -> list[str]:
    return _reader(text)[0]  # headers only, for mapping memory

def detect_mapping(headers: list[str]) -> dict[str, str | None]:
    """Best header per field (alias match, first wins)."""
    by_norm = {}
    for h in headers:
        by_norm.setdefault(_norm(h), h)
    mapping, used = {}, set()
    for field in FIELDS:
        found = next((by_norm[_norm(a)] for a in _ALIASES[field]
                      if by_norm.get(_norm(a)) not in (None, *used)),
                     None)
        mapping[field] = found
        if found:
            used.add(found)
    return mapping

def _resolve_mapping(headers, override):
    mapping = detect_mapping(headers)
    if override:
        if not isinstance(override, dict):
            raise CsvImportError("csv-bad-mapping", "mapping object")
        by_norm = {_norm(h): h for h in headers}
        for field, header in override.items():
            if field not in FIELDS:
                raise CsvImportError(
                    "csv-bad-mapping", f"unknown mapping field: {field}")
            if header in (None, ""):
                mapping[field] = None
            elif isinstance(header, str) and _norm(header) in by_norm:
                mapping[field] = by_norm[_norm(header)]
            else:
                raise CsvImportError("csv-bad-mapping",
                    f"mapping for {field} names no CSV column")
    missing = [f for f in ("date", "description") if not mapping[f]]
    if not mapping["amount"] and not (mapping["debit"]
                                      or mapping["credit"]):
        missing.append("amount (or debit/credit)")
    if missing:
        raise CsvImportError(
            "csv-missing-column",
            "could not detect CSV columns: " + ", ".join(missing)
            + " — map them explicitly")
    return mapping

def parse_amount(text: str) -> Decimal:
    """Decimal from '$1,234.56', '(45.00)', '45.00-', '45 DR'."""
    raw = (text or "").strip()
    if not raw:
        raise CsvImportError("csv-bad-amount", "empty amount")
    neg = False
    upper = raw.upper()
    if upper.endswith(" DR"):
        neg, raw = True, raw[:-3]
    elif upper.endswith(" CR"):
        raw = raw[:-3]
    if raw.startswith("(") and raw.endswith(")"):
        neg, raw = True, raw[1:-1]
    if raw.rstrip().endswith("-"):
        neg, raw = True, raw.rstrip()[:-1]
    cleaned = re.sub(r"[^0-9.\-+]", "", raw.replace(",", ""))
    try:
        value = Decimal(cleaned)
    except (InvalidOperation, ValueError) as exc:
        raise CsvImportError("csv-bad-amount", "bad amount") from exc
    return -abs(value) if neg else value

def detect_date_format(values: list[str]) -> str:
    """Format parsing every sample; slash order disambiguated by
    any component > 12, else US month-first (Prosperity canon)."""
    samples = [v.strip() for v in values if v and v.strip()][:50]
    if not samples:
        raise CsvImportError("csv-bad-date", "no dates")
    formats = list(_DATE_FORMATS)
    first_big = any(re.match(r"(\d{1,2})/", s)
                    and int(s.split("/")[0]) > 12 for s in samples)
    if first_big:  # day-first bank: try %d/%m before %m/%d
        formats.sort(key=lambda f: 0 if f.startswith("%d/") else 1)
    for fmt in formats:
        try:
            for s in samples:
                datetime.strptime(s, fmt)
            return fmt
        except ValueError:
            continue
    raise CsvImportError("csv-bad-date",
        "could not detect date format — set it explicitly")

def parse_generic(text: str, mapping: dict | None = None,
                  date_format: str | None = None,
                  errors: list | None = None
                  ) -> tuple[list[BankRow], dict, str, list[str]]:
    """(rows, mapping, date_format, headers). Debit = out
    (negative), credit = in; amount column wins when present.
    errors list given: bad rows are skipped and reported as
    {line, code, message} instead of raising on the first."""
    headers, reader = _reader(text)
    used = _resolve_mapping(headers, mapping)
    try:
        raw_rows = [(n, r) for n, r in enumerate(reader, 2) if any(
            (v or "").strip() for v in r.values()
            if isinstance(v, str))]
    except csv.Error as exc:
        raise CsvImportError("csv-bad-format",
                             f"CSV unreadable: {exc}") from exc
    if not raw_rows:
        raise CsvImportError("csv-empty", "CSV has no data rows")
    if date_format:
        fmt = date_format
    elif errors is None:
        fmt = detect_date_format(
            [r.get(used["date"]) or "" for _, r in raw_rows])
    else:  # one bad date must not hide the rest: detect per row
        fmt = None
        for _, r in raw_rows:
            try:
                fmt = detect_date_format([r.get(used["date"]) or ""])
                break
            except CsvImportError:
                continue
        if fmt is None:
            raise CsvImportError("csv-bad-date", "no parseable dates")
    rows: list[BankRow] = []
    for lineno, raw in raw_rows:
        def cell(field):
            head = used[field]
            return (raw.get(head) or "").strip() if head else ""
        if not cell("date") and "total" in cell(
                "description").lower():
            continue  # bank footer total row, not a transaction
        try:
            day = datetime.strptime(cell("date"), fmt).date()
        except ValueError as exc:
            err = CsvImportError("csv-bad-date",
                f"line {lineno}: bad date (expected {fmt})")
            if errors is None:
                raise err from exc
            errors.append({"line": lineno, "code": err.code,
                           "message": str(err)})
            continue
        try:
            if cell("amount"):
                amount = parse_amount(cell("amount"))
            elif used["debit"] or used["credit"]:
                amount = Decimal(0)
                if cell("credit"):
                    amount += abs(parse_amount(cell("credit")))
                if cell("debit"):
                    amount -= abs(parse_amount(cell("debit")))
            else:
                raise CsvImportError("csv-bad-amount", "empty amount")
            balance = (Money(parse_amount(cell("balance")))
                       if cell("balance") else None)
            money = Money(amount)
        except CsvImportError as exc:
            err = CsvImportError(exc.code, f"line {lineno}: {exc}")
            if errors is None:
                raise err from exc
            errors.append({"line": lineno, "code": err.code,
                           "message": str(err)})
            continue
        except InvalidOperation as exc:  # absurd magnitude
            err = CsvImportError("csv-bad-amount",
                                 f"line {lineno}: bad amount")
            if errors is None:
                raise err from exc
            errors.append({"line": lineno, "code": err.code,
                           "message": str(err)})
            continue
        check = clean_description(cell("check_number"))
        desc = clean_description(cell("description")) or (
            f"Check {check}" if check else "Bank transaction")
        rows.append(BankRow(day, desc, check, money, balance,
                            "", cell("category")))
    return rows, used, fmt, headers

# Mapping memory lives in .mapping_memory (size cap); re-exported
# lazily to avoid a circular import at module load.
def __getattr__(name):
    if name in ("mapping_signature", "load_remembered_mapping",
                "remember_mapping"):
        from . import mapping_memory
        return getattr(mapping_memory, name)
    raise AttributeError(name)
