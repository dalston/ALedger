"""hl_import_rules — rules file validation and completion.

Validates an hledger ``.rules`` file against a CSV, detecting missing
or incomplete settings and offering auto-detection where possible.

Usage as library::

    from hl.hl_import_rules import validate_rules_file, RulesValidation

    validation = validate_rules_file('rules/bank.rules', 'import/data.csv')
    if validation.errors:
        for err in validation.errors:
            print(f"Error: {err}")
    if validation.can_auto_complete:
        completed = validation.auto_completed_settings
"""
from __future__ import annotations

import dataclasses
import logging
import os

__all__ = [
    "RulesValidation",
    "validate_rules_file",
    "format_rules_error",
    "generate_minimal_rules",
]

logger = logging.getLogger(__name__)


# ── Data model ───────────────────────────────────────────────────────


@dataclasses.dataclass
class FieldIssue:
    """A single missing or incomplete rules file field."""

    field: str
    severity: str = 'error'
    message: str = ''
    suggestion: str = ''
    can_auto_detect: bool = False
    auto_detected_value: str = ''


@dataclasses.dataclass
class RulesValidation:
    """Result of rules file validation."""

    path: str = ''
    issues: list[FieldIssue] = dataclasses.field(default_factory=list)
    auto_completed_settings: dict[str, str] = dataclasses.field(
        default_factory=dict,
    )

    @property
    def errors(self) -> list[str]:
        return [i.message for i in self.issues if i.severity == 'error']

    @property
    def warnings(self) -> list[str]:
        return [i.message for i in self.issues if i.severity == 'warning']

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == 'error' for i in self.issues)

    @property
    def can_auto_complete(self) -> bool:
        return all(
            i.can_auto_detect
            for i in self.issues
            if i.severity == 'error'
        )

    @property
    def missing_fields(self) -> list[str]:
        return [i.field for i in self.issues if i.severity == 'error']


# ── Validation ───────────────────────────────────────────────────────


def validate_rules_file(
    rules_path: str,
    csv_path: str = '',
) -> RulesValidation:
    """Validate a rules file and suggest auto-detectable completions.

    Parameters
    ----------
    rules_path
        Path to the hledger ``.rules`` file.
    csv_path
        Path to the CSV file (used for auto-detection of missing
        fields).

    Returns
    -------
    RulesValidation
        Validation result with issues and auto-completed settings.
    """
    validation = RulesValidation(path=rules_path)

    if not os.path.isfile(rules_path):
        validation.issues.append(FieldIssue(
            field='file',
            severity='error',
            message=f"Rules file not found: {rules_path}",
        ))
        return validation

    try:
        from hl.hl_rules_parser import parse_rules_file
        parsed = parse_rules_file(rules_path)
    except (OSError, ValueError) as exc:
        validation.issues.append(FieldIssue(
            field='file',
            severity='error',
            message=f"Cannot parse rules file: {exc}",
        ))
        return validation

    settings = parsed.settings

    detected = None
    csv_headers: list[str] = []
    if csv_path and os.path.isfile(csv_path):
        try:
            from hl.hl_import_detect import (
                detect_columns_from_csv,
                read_csv_headers,
            )
            csv_headers = read_csv_headers(csv_path)
            detected = detect_columns_from_csv(csv_path)
        except (OSError, ImportError) as exc:
            logger.debug("CSV auto-detection failed: %s", exc)

    # Check: fields
    if 'fields' not in settings:
        issue = FieldIssue(
            field='fields',
            severity='error',
            message="Missing 'fields' setting (column mapping).",
            suggestion=_fields_example(csv_headers),
        )
        if csv_headers:
            issue.can_auto_detect = True
            fields_str = ', '.join(csv_headers)
            issue.auto_detected_value = fields_str
            validation.auto_completed_settings['fields'] = fields_str
        validation.issues.append(issue)

    # Check: date-format
    if 'date-format' not in settings:
        issue = FieldIssue(
            field='date-format',
            severity='error',
            message="Missing 'date-format' setting.",
            suggestion="date-format %m/%d/%Y",
        )
        if detected and detected.date_format:
            issue.can_auto_detect = True
            issue.auto_detected_value = detected.date_format
            validation.auto_completed_settings['date-format'] = (
                detected.date_format
            )
        validation.issues.append(issue)

    # Check: account1
    if 'account1' not in settings:
        issue = FieldIssue(
            field='account1',
            severity='warning',
            message=(
                "Missing 'account1' setting (source account). "
                "Can be provided via --account flag."
            ),
            suggestion="account1 assets:bank:checking",
        )
        validation.issues.append(issue)

    # Check: skip
    if 'skip' not in settings:
        issue = FieldIssue(
            field='skip',
            severity='warning',
            message=(
                "Missing 'skip' setting. CSV files with headers "
                "usually need 'skip 1'."
            ),
            suggestion="skip 1",
            can_auto_detect=True,
            auto_detected_value='1',
        )
        if csv_headers:
            validation.auto_completed_settings['skip'] = '1'
        validation.issues.append(issue)

    # Check: amount or amount-in/amount-out
    has_amount = any(
        k in settings
        for k in ('amount', 'amount-in', 'amount-out')
    )
    if not has_amount and 'fields' not in settings:
        issue = FieldIssue(
            field='amount',
            severity='warning',
            message=(
                "No amount column specified. Will be inferred from "
                "'fields' setting if present."
            ),
        )
        if detected and (detected.amount_col or detected.has_split_amounts):
            issue.can_auto_detect = True
            if detected.amount_col:
                issue.auto_detected_value = detected.amount_col
            else:
                issue.auto_detected_value = (
                    f"{detected.amount_in_col}, "
                    f"{detected.amount_out_col}"
                )
        validation.issues.append(issue)

    return validation


# ── Error formatting ─────────────────────────────────────────────────


def format_rules_error(validation: RulesValidation) -> str:
    """Format validation errors as a user-friendly message.

    Includes an example rules file snippet showing what's needed.
    """
    lines: list[str] = []

    if validation.errors:
        lines.append(f"Rules file has {len(validation.errors)} error(s):")
        for msg in validation.errors:
            lines.append(f"  - {msg}")

    if validation.warnings:
        lines.append(f"Rules file has {len(validation.warnings)} warning(s):")
        for msg in validation.warnings:
            lines.append(f"  - {msg}")

    if validation.can_auto_complete and validation.missing_fields:
        lines.append("")
        lines.append(
            "These can be auto-detected from the CSV. "
            "Use --auto-detect to apply."
        )

    if validation.missing_fields:
        lines.append("")
        lines.append("Example rules file:")
        lines.append("  # Bank CSV import rules")
        lines.append("  skip 1")
        lines.append(
            "  fields Date, Description, Amount, Balance"
        )
        lines.append("  date-format %m/%d/%Y")
        lines.append("  currency $")
        lines.append("  account1 assets:bank:checking")
        lines.append("  account2 expenses:uncategorized")
        lines.append("")
        lines.append("  if Walmart")
        lines.append("    account2 expenses:food:grocery")

    return '\n'.join(lines)


# ── Minimal rules generation ────────────────────────────────────────


def generate_minimal_rules(
    csv_path: str,
    account1: str = '',
) -> str:
    """Generate a minimal rules file content from CSV auto-detection.

    Parameters
    ----------
    csv_path
        Path to the CSV file to analyze.
    account1
        Source account (``account1`` setting).

    Returns
    -------
    str
        Complete rules file content ready to write.
    """
    try:
        from hl.hl_import_detect import detect_columns_from_csv, read_csv_headers
    except ImportError:
        return ''

    headers = read_csv_headers(csv_path)
    if not headers:
        return ''

    detected = detect_columns_from_csv(csv_path)

    lines: list[str] = []
    lines.append("# Auto-generated CSV import rules")
    lines.append("skip 1")
    lines.append(f"fields {', '.join(headers)}")

    if detected.date_format:
        lines.append(f"date-format {detected.date_format}")

    lines.append("currency $")

    if account1:
        lines.append(f"account1 {account1}")

    lines.append("account2 expenses:uncategorized")
    lines.append("")

    return '\n'.join(lines)


# ── Helpers ──────────────────────────────────────────────────────────


def _fields_example(headers: list[str]) -> str:
    """Build an example ``fields`` directive from CSV headers."""
    if headers:
        return f"fields {', '.join(headers)}"
    return "fields Date, Description, Amount, Balance"
