"""hl_import_detect — CSV column auto-detection for bank imports.

Detects column roles (date, amount, description, category, etc.) from
CSV headers using alias matching and content sampling.  Used by both
``hl classify`` and ``hl import`` to avoid requiring manual column
specification when headers are recognizable.

Usage as library::

    from hl.hl_import_detect import detect_columns, detect_date_format

    detected = detect_columns(headers)
    if detected.date_col:
        fmt = detect_date_format(sample_dates)
"""
from __future__ import annotations

import csv
import dataclasses
import logging
import re

__all__ = [
    "DetectedColumns",
    "detect_columns",
    "detect_date_format",
    "detect_split_amounts",
    "read_csv_headers",
    "sample_csv_values",
]

logger = logging.getLogger(__name__)


# ── Alias lists ──────────────────────────────────────────────────────

DATE_ALIASES = [
    'date', 'transaction date', 'transaction_date', 'posted date',
    'posted_date', 'posting date', 'posting_date', 'trans date',
    'trans_date', 'value date', 'value_date', 'effective date',
]

AMOUNT_ALIASES = [
    'amount', 'total', 'transaction amount',
    'transaction_amount', 'sum', 'value',
]

AMOUNT_IN_ALIASES = [
    'amount-in', 'amount_in', 'credit', 'deposit', 'credits',
    'deposits', 'money in', 'money_in',
]

AMOUNT_OUT_ALIASES = [
    'amount-out', 'amount_out', 'debit', 'withdrawal', 'debits',
    'withdrawals', 'money out', 'money_out',
]

DESCRIPTION_ALIASES = [
    'description', 'desc', 'memo', 'narrative', 'details',
    'transaction', 'transaction description', 'transaction_description',
    'product name', 'product_name', 'item', 'item description',
]

PAYEE_ALIASES = [
    'payee', 'merchant', 'vendor', 'name', 'merchant name',
    'merchant_name', 'company', 'store', 'retailer',
]

CATEGORY_ALIASES = [
    'category', 'type', 'transaction type', 'transaction_type',
    'classification', 'expense type', 'expense_type',
]

NOTES_ALIASES = [
    'notes', 'note', 'comment', 'comments', 'reference', 'ref',
    'additional info', 'additional_info',
]

BALANCE_ALIASES = [
    'balance', 'running balance', 'running_balance', 'available',
    'available balance', 'available_balance', 'ledger balance',
]

CHECK_ALIASES = [
    'check number', 'check_number', 'check', 'cheque', 'check no',
    'check_no', 'cheque number', 'cheque_number',
]


# ── Date format detection ────────────────────────────────────────────

_DATE_FORMATS = [
    ('%m/%d/%Y', re.compile(r'^\d{1,2}/\d{1,2}/\d{4}$')),
    ('%d/%m/%Y', re.compile(r'^\d{1,2}/\d{1,2}/\d{4}$')),
    ('%Y-%m-%d', re.compile(r'^\d{4}-\d{1,2}-\d{1,2}$')),
    ('%m-%d-%Y', re.compile(r'^\d{1,2}-\d{1,2}-\d{4}$')),
    ('%d-%m-%Y', re.compile(r'^\d{1,2}-\d{1,2}-\d{4}$')),
    ('%Y/%m/%d', re.compile(r'^\d{4}/\d{1,2}/\d{1,2}$')),
    ('%m/%d/%y', re.compile(r'^\d{1,2}/\d{1,2}/\d{2}$')),
    ('%d/%m/%y', re.compile(r'^\d{1,2}/\d{1,2}/\d{2}$')),
    ('%m.%d.%Y', re.compile(r'^\d{1,2}\.\d{1,2}\.\d{4}$')),
    ('%d.%m.%Y', re.compile(r'^\d{1,2}\.\d{1,2}\.\d{4}$')),
]


# ── Data model ───────────────────────────────────────────────────────


@dataclasses.dataclass
class DetectedColumns:
    """Result of CSV column auto-detection."""

    date_col: str = ''
    date_format: str = ''
    amount_col: str = ''
    amount_in_col: str = ''
    amount_out_col: str = ''
    description_col: str = ''
    category_col: str = ''
    balance_col: str = ''
    check_col: str = ''
    notes_col: str = ''
    payee_col: str = ''
    skip_rows: int = 0

    @property
    def has_split_amounts(self) -> bool:
        return bool(self.amount_in_col and self.amount_out_col)

    @property
    def is_complete(self) -> bool:
        has_amount = bool(self.amount_col) or self.has_split_amounts
        return bool(self.date_col and self.description_col and has_amount)

    def summary(self) -> str:
        parts: list[str] = []
        if self.date_col:
            parts.append(f'date={self.date_col}')
        if self.date_format:
            parts.append(f'date-format={self.date_format}')
        if self.amount_col:
            parts.append(f'amount={self.amount_col}')
        if self.amount_in_col:
            parts.append(f'amount-in={self.amount_in_col}')
        if self.amount_out_col:
            parts.append(f'amount-out={self.amount_out_col}')
        if self.description_col:
            parts.append(f'description={self.description_col}')
        if self.category_col:
            parts.append(f'category={self.category_col}')
        if self.balance_col:
            parts.append(f'balance={self.balance_col}')
        if self.check_col:
            parts.append(f'check={self.check_col}')
        if self.notes_col:
            parts.append(f'notes={self.notes_col}')
        if self.payee_col:
            parts.append(f'payee={self.payee_col}')
        return ', '.join(parts)

    def missing_fields(self) -> list[str]:
        missing: list[str] = []
        if not self.date_col:
            missing.append('date')
        if not self.amount_col and not self.has_split_amounts:
            missing.append('amount')
        if not self.description_col:
            missing.append('description')
        return missing


# ── Column detection ─────────────────────────────────────────────────


def _detect_column(headers: list[str], aliases: list[str]) -> str:
    header_lower = {h.lower().strip(): h for h in headers}
    for alias in aliases:
        if alias in header_lower:
            return header_lower[alias]
    return ''


def detect_columns(headers: list[str]) -> DetectedColumns:
    """Auto-detect column roles from CSV header names.

    Parameters
    ----------
    headers
        List of CSV header strings exactly as they appear in the file.

    Returns
    -------
    DetectedColumns
        Populated with detected column mappings.
    """
    result = DetectedColumns(
        date_col=_detect_column(headers, DATE_ALIASES),
        amount_col=_detect_column(headers, AMOUNT_ALIASES),
        amount_in_col=_detect_column(headers, AMOUNT_IN_ALIASES),
        amount_out_col=_detect_column(headers, AMOUNT_OUT_ALIASES),
        description_col=_detect_column(headers, DESCRIPTION_ALIASES),
        payee_col=_detect_column(headers, PAYEE_ALIASES),
        category_col=_detect_column(headers, CATEGORY_ALIASES),
        notes_col=_detect_column(headers, NOTES_ALIASES),
        balance_col=_detect_column(headers, BALANCE_ALIASES),
        check_col=_detect_column(headers, CHECK_ALIASES),
    )

    if result.amount_in_col == result.amount_col:
        result.amount_in_col = ''
    if result.amount_out_col == result.amount_col:
        result.amount_out_col = ''

    return result


def detect_split_amounts(
    headers: list[str],
) -> tuple[str, str] | None:
    """Check if CSV uses separate credit/debit columns.

    Returns ``(amount_in_col, amount_out_col)`` or ``None``.
    """
    in_col = _detect_column(headers, AMOUNT_IN_ALIASES)
    out_col = _detect_column(headers, AMOUNT_OUT_ALIASES)
    if in_col and out_col and in_col != out_col:
        return (in_col, out_col)
    return None


# ── Date format detection ────────────────────────────────────────────


def detect_date_format(sample_values: list[str]) -> str:
    """Guess the date format from sample date strings.

    Checks each candidate format against all samples; returns the first
    format where every sample matches the regex pattern.  Falls back to
    ``%m/%d/%Y`` (US format) when ambiguous.

    Parameters
    ----------
    sample_values
        List of raw date strings from the CSV.

    Returns
    -------
    str
        strftime-style format string, e.g. ``'%m/%d/%Y'``.
    """
    cleaned = [v.strip() for v in sample_values if v.strip()]
    if not cleaned:
        return '%m/%d/%Y'

    candidates: list[str] = []
    for fmt, pattern in _DATE_FORMATS:
        if all(pattern.match(v) for v in cleaned):
            candidates.append(fmt)

    if not candidates:
        return '%m/%d/%Y'

    if len(candidates) == 1:
        return candidates[0]

    has_high_day = any(_first_segment(v) > 12 for v in cleaned)
    if has_high_day:
        for fmt in candidates:
            if fmt.startswith('%d'):
                return fmt

    for fmt in candidates:
        if fmt.startswith('%m'):
            return fmt

    return candidates[0]


def _first_segment(date_str: str) -> int:
    """Extract the first numeric segment of a date string."""
    m = re.match(r'(\d+)', date_str)
    return int(m.group(1)) if m else 0


# ── CSV reading helpers ──────────────────────────────────────────────


def read_csv_headers(filepath: str) -> list[str]:
    """Read just the header row from a CSV file."""
    with open(filepath, 'r', newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        for row in reader:
            return [col.strip() for col in row]
    return []


def sample_csv_values(
    filepath: str, column: str, max_rows: int = 10,
) -> list[str]:
    """Read sample values from a specific column of a CSV.

    Parameters
    ----------
    filepath
        Path to the CSV file.
    column
        Header name of the column to sample.
    max_rows
        Maximum number of data rows to read.

    Returns
    -------
    list[str]
        Up to *max_rows* non-empty values from the column.
    """
    values: list[str] = []
    with open(filepath, 'r', newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            val = row.get(column, '').strip()
            if val:
                values.append(val)
            if len(values) >= max_rows:
                break
    return values


# ── Full detection from file ─────────────────────────────────────────


def detect_columns_from_csv(filepath: str) -> DetectedColumns:
    """Detect columns and date format from a CSV file.

    Reads headers, detects column roles, then samples the date column
    to determine the date format.
    """
    headers = read_csv_headers(filepath)
    if not headers:
        logger.warning("No headers found in %s", filepath)
        return DetectedColumns()

    detected = detect_columns(headers)

    if detected.date_col:
        date_samples = sample_csv_values(filepath, detected.date_col)
        if date_samples:
            detected.date_format = detect_date_format(date_samples)

    return detected
