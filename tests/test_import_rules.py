"""Tests for hl.hl_import_rules — rules file validation and completion."""
from __future__ import annotations

import textwrap
from unittest.mock import patch

import pytest

from hl.hl_import_rules import (
    FieldIssue,
    RulesValidation,
    format_rules_error,
    generate_minimal_rules,
    validate_rules_file,
)


# ── RulesValidation properties ────────────────────────────────────────


class TestRulesValidation:
    def test_errors_filters_severity(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='fields', severity='error', message='Missing fields'),
            FieldIssue(field='skip', severity='warning', message='Missing skip'),
        ])
        assert rv.errors == ['Missing fields']
        assert len(rv.errors) == 1

    def test_warnings_filters_severity(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='fields', severity='error', message='Missing fields'),
            FieldIssue(field='skip', severity='warning', message='Missing skip'),
        ])
        assert rv.warnings == ['Missing skip']

    def test_is_valid_no_errors(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='skip', severity='warning', message='Missing skip'),
        ])
        assert rv.is_valid is True

    def test_is_valid_with_errors(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='fields', severity='error', message='Missing fields'),
        ])
        assert rv.is_valid is False

    def test_can_auto_complete_all_detectable(self):
        rv = RulesValidation(issues=[
            FieldIssue(
                field='fields', severity='error',
                message='Missing fields', can_auto_detect=True,
            ),
            FieldIssue(
                field='date-format', severity='error',
                message='Missing date-format', can_auto_detect=True,
            ),
        ])
        assert rv.can_auto_complete is True

    def test_can_auto_complete_some_not_detectable(self):
        rv = RulesValidation(issues=[
            FieldIssue(
                field='fields', severity='error',
                message='Missing fields', can_auto_detect=False,
            ),
        ])
        assert rv.can_auto_complete is False

    def test_can_auto_complete_no_errors(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='skip', severity='warning', message='w'),
        ])
        assert rv.can_auto_complete is True

    def test_missing_fields_only_errors(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='fields', severity='error', message='x'),
            FieldIssue(field='skip', severity='warning', message='y'),
        ])
        assert rv.missing_fields == ['fields']

    def test_empty_issues(self):
        rv = RulesValidation()
        assert rv.is_valid is True
        assert rv.errors == []
        assert rv.warnings == []
        assert rv.can_auto_complete is True
        assert rv.missing_fields == []


# ── validate_rules_file ──────────────────────────────────────────────


class TestValidateRulesFile:
    def test_nonexistent_file(self):
        result = validate_rules_file('/nonexistent/file.rules')
        assert not result.is_valid
        assert any('not found' in e for e in result.errors)
        assert any(i.field == 'file' for i in result.issues)

    def test_complete_rules_file(self, sample_rules_file):
        result = validate_rules_file(sample_rules_file)
        assert result.is_valid is True
        assert result.errors == []

    def test_complete_rules_may_have_warnings(self, sample_rules_file):
        """A complete rules file might still have warnings (e.g., skip)."""
        result = validate_rules_file(sample_rules_file)
        assert not result.errors

    def test_missing_fields_with_csv(self, tmp_path):
        rules_path = tmp_path / 'minimal.rules'
        rules_path.write_text(textwrap.dedent("""\
            account1 assets:bank:checking
            account2 expenses:uncategorized
        """))
        csv_path = tmp_path / 'data.csv'
        csv_path.write_text(textwrap.dedent("""\
            Date,Description,Amount,Balance
            01/15/2024,Walmart,-90.41,1234.56
        """))

        result = validate_rules_file(str(rules_path), str(csv_path))
        assert any(i.field == 'fields' for i in result.issues)
        assert any(i.field == 'date-format' for i in result.issues)
        fields_issue = next(
            i for i in result.issues if i.field == 'fields'
        )
        assert fields_issue.can_auto_detect is True
        assert 'Date' in fields_issue.auto_detected_value

    def test_missing_fields_no_csv(self, tmp_path):
        rules_path = tmp_path / 'minimal.rules'
        rules_path.write_text('account1 assets:bank:checking\n')

        result = validate_rules_file(str(rules_path))
        fields_issue = next(
            i for i in result.issues if i.field == 'fields'
        )
        assert fields_issue.can_auto_detect is False

    def test_missing_account1_is_warning(self, tmp_path):
        rules_path = tmp_path / 'no_account.rules'
        rules_path.write_text(textwrap.dedent("""\
            skip 1
            fields Date, Description, Amount
            date-format %m/%d/%Y
        """))

        result = validate_rules_file(str(rules_path))
        account_issue = next(
            i for i in result.issues if i.field == 'account1'
        )
        assert account_issue.severity == 'warning'

    def test_auto_completed_settings_populated(self, tmp_path):
        rules_path = tmp_path / 'empty.rules'
        rules_path.write_text('account1 assets:bank\n')
        csv_path = tmp_path / 'data.csv'
        csv_path.write_text('Date,Description,Amount\n01/15/2024,Test,100\n')

        result = validate_rules_file(str(rules_path), str(csv_path))
        assert 'fields' in result.auto_completed_settings
        assert 'date-format' in result.auto_completed_settings


# ── format_rules_error ───────────────────────────────────────────────


class TestFormatRulesError:
    def test_includes_error_count(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='fields', severity='error', message='Missing fields'),
            FieldIssue(field='date-format', severity='error', message='Missing date-format'),
        ])
        output = format_rules_error(rv)
        assert '2 error(s)' in output

    def test_includes_warning_count(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='skip', severity='warning', message='Missing skip'),
        ])
        output = format_rules_error(rv)
        assert '1 warning(s)' in output

    def test_includes_example(self):
        rv = RulesValidation(issues=[
            FieldIssue(field='fields', severity='error', message='Missing fields'),
        ])
        output = format_rules_error(rv)
        assert 'Example rules file' in output
        assert 'skip 1' in output
        assert 'date-format' in output
        assert 'account1' in output

    def test_auto_complete_message(self):
        rv = RulesValidation(issues=[
            FieldIssue(
                field='fields', severity='error',
                message='Missing', can_auto_detect=True,
            ),
        ])
        output = format_rules_error(rv)
        assert 'auto-detect' in output.lower()

    def test_empty_validation(self):
        rv = RulesValidation()
        output = format_rules_error(rv)
        assert output == ''


# ── generate_minimal_rules ───────────────────────────────────────────


class TestGenerateMinimalRules:
    def test_basic_generation(self, tmp_path):
        csv_path = tmp_path / 'data.csv'
        csv_path.write_text(textwrap.dedent("""\
            Date,Description,Amount,Balance
            01/15/2024,Walmart,-90.41,1234.56
        """))
        output = generate_minimal_rules(str(csv_path))
        assert 'skip 1' in output
        assert 'fields Date, Description, Amount, Balance' in output
        assert 'date-format %m/%d/%Y' in output
        assert 'currency $' in output
        assert 'expenses:uncategorized' in output

    def test_with_account1(self, tmp_path):
        csv_path = tmp_path / 'data.csv'
        csv_path.write_text('Date,Amount\n2024-01-15,100\n')
        output = generate_minimal_rules(
            str(csv_path), account1='assets:bank:checking',
        )
        assert 'account1 assets:bank:checking' in output

    def test_without_account1(self, tmp_path):
        csv_path = tmp_path / 'data.csv'
        csv_path.write_text('Date,Amount\n2024-01-15,100\n')
        output = generate_minimal_rules(str(csv_path))
        assert 'account1' not in output

    def test_empty_csv(self, tmp_path):
        csv_path = tmp_path / 'empty.csv'
        csv_path.write_text('')
        assert generate_minimal_rules(str(csv_path)) == ''

    def test_iso_dates(self, tmp_path):
        csv_path = tmp_path / 'iso.csv'
        csv_path.write_text('Date,Description,Amount\n2024-01-15,Test,100\n')
        output = generate_minimal_rules(str(csv_path))
        assert 'date-format %Y-%m-%d' in output
