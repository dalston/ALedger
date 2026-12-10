"""Tests for hl_rules_diff."""

import os
import sys
import textwrap

import pytest

from hl import hl_rules_diff as mod

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROSPERITY_RULES = os.path.join(PROJECT_ROOT, 'rules', 'prosperity-checking-x0697.rules')
TEMPLATE_RULES = os.path.join(PROJECT_ROOT, 'rules', 'prosperity-checking-x0697.rules.template')


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_rules(tmp_path, name, text):
    """Write a rules file from dedented text."""
    p = tmp_path / name
    p.write_text(textwrap.dedent(text))
    return str(p)


# ---------------------------------------------------------------------------
# ParsedRules / parse_rules_file
# ---------------------------------------------------------------------------

class TestParseRulesFile:
    def test_parses_settings(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            skip 1
            fields Date, Description, Amount
            date-format %m/%d/%Y
            currency $
            account1 assets:bank:checking
            account2 expenses:uncategorized
        """)
        parsed = mod.parse_rules_file(path)
        assert parsed.settings["skip"] == "1"
        assert parsed.settings["fields"] == "Date, Description, Amount"
        assert parsed.settings["date-format"] == "%m/%d/%Y"
        assert parsed.settings["currency"] == "$"
        assert parsed.settings["account1"] == "assets:bank:checking"
        assert parsed.settings["account2"] == "expenses:uncategorized"

    def test_parses_single_line_rules(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery

            if Kroger
              account2 expenses:food:grocery
        """)
        parsed = mod.parse_rules_file(path)
        assert len(parsed.rules) == 2
        assert parsed.rules[0].patterns == ["Walmart"]
        assert "account2 expenses:food:grocery" in parsed.rules[0].actions[0]
        assert parsed.rules[1].patterns == ["Kroger"]

    def test_parses_multi_line_if_block(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if
            SHELL
            Exxon
            Chevron
              account2 expenses:transportation:fuel
        """)
        parsed = mod.parse_rules_file(path)
        assert len(parsed.rules) == 1
        r = parsed.rules[0]
        assert r.patterns == ["SHELL", "Exxon", "Chevron"]
        assert "account2 expenses:transportation:fuel" in r.actions[0]
        assert r.key == "SHELL\nExxon\nChevron"

    def test_ignores_comments_and_blanks(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            # This is a comment
            skip 1

            # Another comment
            fields Date, Amount

            # Rule comment
            if Walmart
              account2 expenses:food:grocery
        """)
        parsed = mod.parse_rules_file(path)
        assert len(parsed.settings) == 2
        assert len(parsed.rules) == 1

    def test_real_prosperity_rules(self):
        if not os.path.isfile(PROSPERITY_RULES):
            pytest.skip("prosperity-checking-x0697.rules not available")
        parsed = mod.parse_rules_file(PROSPERITY_RULES)
        assert len(parsed.rules) >= 280
        assert "fields" in parsed.settings
        assert "account1" in parsed.settings

    def test_real_template(self):
        if not os.path.isfile(TEMPLATE_RULES):
            pytest.skip("prosperity-checking-x0697.rules.template not available")
        parsed = mod.parse_rules_file(TEMPLATE_RULES)
        assert len(parsed.rules) >= 14
        assert "fields" in parsed.settings

    def test_multiple_actions_per_rule(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Payroll
              account2 income:salary
              comment payroll deposit
        """)
        parsed = mod.parse_rules_file(path)
        assert len(parsed.rules) == 1
        assert len(parsed.rules[0].actions) == 2

    def test_rule_account_property(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        parsed = mod.parse_rules_file(path)
        assert parsed.rules[0].account == "expenses:food:grocery"

    def test_rule_account_from_account1(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if TRANSFER
              account1 income:transfers
        """)
        parsed = mod.parse_rules_file(path)
        assert parsed.rules[0].account == "income:transfers"

    def test_rule_key_single_pattern(self, tmp_path):
        path = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        parsed = mod.parse_rules_file(path)
        assert parsed.rules[0].key == "Walmart"


# ---------------------------------------------------------------------------
# diff_settings
# ---------------------------------------------------------------------------

class TestDiffSettings:
    def test_identical_settings(self, tmp_path):
        text = """\
            skip 1
            fields Date, Amount
            currency $
        """
        pa = _write_rules(tmp_path, "a.rules", text)
        pb = _write_rules(tmp_path, "b.rules", text)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        assert mod.diff_settings(a, b) == []

    def test_added_setting(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            fields Date, Amount
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1
            fields Date, Amount
            currency $
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        diffs = mod.diff_settings(a, b)
        assert len(diffs) == 1
        kind, key, va, vb = diffs[0]
        assert kind == "added"
        assert key == "currency"
        assert vb == "$"

    def test_removed_setting(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            fields Date, Amount
            currency $
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1
            fields Date, Amount
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        diffs = mod.diff_settings(a, b)
        assert len(diffs) == 1
        kind, key, va, vb = diffs[0]
        assert kind == "removed"
        assert key == "currency"
        assert va == "$"

    def test_changed_setting(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            fields Date, Amount
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1
            fields Date, Description, Amount
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        diffs = mod.diff_settings(a, b)
        assert len(diffs) == 1
        kind, key, va, vb = diffs[0]
        assert kind == "changed"
        assert key == "fields"
        assert va == "Date, Amount"
        assert vb == "Date, Description, Amount"

    def test_multiple_diffs(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            fields Date, Amount
            currency $
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 2
            fields Date, Amount
            date-format %Y-%m-%d
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        diffs = mod.diff_settings(a, b)
        kinds = {d[1]: d[0] for d in diffs}
        assert kinds["skip"] == "changed"
        assert kinds["currency"] == "removed"
        assert kinds["date-format"] == "added"


# ---------------------------------------------------------------------------
# diff_rules
# ---------------------------------------------------------------------------

class TestDiffRules:
    def test_identical_rules(self, tmp_path):
        text = """\
            skip 1

            if Walmart
              account2 expenses:food:grocery

            if Kroger
              account2 expenses:food:grocery
        """
        pa = _write_rules(tmp_path, "a.rules", text)
        pb = _write_rules(tmp_path, "b.rules", text)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        only_a, only_b, changed = mod.diff_rules(a, b)
        assert only_a == []
        assert only_b == []
        assert changed == []

    def test_only_in_a(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery

            if Kroger
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        only_a, only_b, changed = mod.diff_rules(a, b)
        assert len(only_a) == 1
        assert only_a[0].patterns == ["Kroger"]
        assert only_b == []
        assert changed == []

    def test_only_in_b(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery

            if Target
              account2 expenses:food:grocery
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        only_a, only_b, changed = mod.diff_rules(a, b)
        assert only_a == []
        assert len(only_b) == 1
        assert only_b[0].patterns == ["Target"]
        assert changed == []

    def test_changed_action(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:shopping:general
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        only_a, only_b, changed = mod.diff_rules(a, b)
        assert only_a == []
        assert only_b == []
        assert len(changed) == 1
        ra, rb = changed[0]
        assert ra.patterns == ["Walmart"]
        assert "food:grocery" in ra.action_text()
        assert "shopping:general" in rb.action_text()

    def test_duplicate_patterns(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account1 income:transfers

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account1 income:transfers

            if Walmart
              account2 expenses:food:grocery
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        only_a, only_b, changed = mod.diff_rules(a, b)
        assert only_a == []
        assert only_b == []
        assert changed == []

    def test_multi_pattern_rules_diff(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if
            SHELL
            Exxon
              account2 expenses:transportation:fuel
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if
            SHELL
            Chevron
              account2 expenses:transportation:fuel
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        only_a, only_b, changed = mod.diff_rules(a, b)
        assert len(only_a) == 1
        assert len(only_b) == 1
        assert changed == []


# ---------------------------------------------------------------------------
# format_report
# ---------------------------------------------------------------------------

class TestFormatReport:
    def test_equivalent_files(self, tmp_path):
        text = """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """
        pa = _write_rules(tmp_path, "a.rules", text)
        pb = _write_rules(tmp_path, "b.rules", text)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, has_diff = mod.format_report(a, b, color=False)
        assert "Files are equivalent." in report
        assert has_diff is False

    def test_no_color_flag(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            currency $

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:shopping:general
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, _ = mod.format_report(a, b, color=False)
        assert "\033[" not in report

    def test_color_enabled(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            currency $
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, _ = mod.format_report(a, b, color=True)
        assert "\033[" in report

    def test_settings_diff_shown(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            currency $
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1
            currency CAD
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, has_diff = mod.format_report(a, b, color=False)
        assert "Settings" in report
        assert "- currency" in report
        assert "+ currency" in report
        assert "$" in report
        assert "CAD" in report
        assert has_diff is True

    def test_rules_diff_shown(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:shopping:general
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, has_diff = mod.format_report(a, b, color=False)
        assert "Changed:" in report
        assert "food:grocery" in report
        assert "shopping:general" in report
        assert has_diff is True

    def test_only_in_sections(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Target
              account2 expenses:food:grocery
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, has_diff = mod.format_report(a, b, color=False)
        assert "Only in a.rules:" in report
        assert "Only in b.rules:" in report
        assert "Walmart" in report
        assert "Target" in report
        assert has_diff is True

    def test_account_coverage_shown(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Target
              account2 expenses:shopping:general
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, _ = mod.format_report(a, b, color=False, quiet=False)
        assert "Account coverage" in report
        assert "expenses:food:grocery" in report
        assert "expenses:shopping:general" in report

    def test_quiet_mode(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:shopping:general
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, has_diff = mod.format_report(a, b, color=False, quiet=True)
        assert "Account coverage" not in report
        assert "Rules  (" not in report
        assert "Changed:" in report
        assert has_diff is True

    def test_return_value_has_diff_true(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            currency $
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        _, has_diff = mod.format_report(a, b, color=False)
        assert has_diff is True

    def test_return_value_has_diff_false(self, tmp_path):
        text = """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """
        pa = _write_rules(tmp_path, "a.rules", text)
        pb = _write_rules(tmp_path, "b.rules", text)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        _, has_diff = mod.format_report(a, b, color=False)
        assert has_diff is False

    def test_header_shows_filenames(self, tmp_path):
        text = "skip 1\n"
        pa = _write_rules(tmp_path, "a.rules", text)
        pb = _write_rules(tmp_path, "b.rules", text)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, _ = mod.format_report(a, b, color=False)
        assert "--- a.rules" in report
        assert "+++ b.rules" in report

    def test_settings_only_diff_no_rules_section(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            currency $

            if Walmart
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, has_diff = mod.format_report(a, b, color=False)
        assert "Settings" in report
        assert "Conditional rules are identical." in report
        assert has_diff is True

    def test_summary_counts(self, tmp_path):
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1

            if Walmart
              account2 expenses:food:grocery

            if Kroger
              account2 expenses:food:grocery
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1

            if Walmart
              account2 expenses:shopping:general

            if Target
              account2 expenses:food:grocery
        """)
        a = mod.parse_rules_file(pa)
        b = mod.parse_rules_file(pb)
        report, _ = mod.format_report(a, b, color=False)
        assert "1 changed" in report
        assert "1 only in a.rules" in report
        assert "1 only in b.rules" in report


# ---------------------------------------------------------------------------
# End-to-end with real files
# ---------------------------------------------------------------------------

class TestEndToEnd:
    def test_real_files_diff(self):
        if not os.path.isfile(PROSPERITY_RULES) or not os.path.isfile(TEMPLATE_RULES):
            pytest.skip("Real rules files not available")
        a = mod.parse_rules_file(TEMPLATE_RULES)
        b = mod.parse_rules_file(PROSPERITY_RULES)
        report, has_diff = mod.format_report(a, b, color=False)
        assert has_diff is True
        assert "fields" in report
        assert "Changed:" in report or "Only in" in report

    def test_identical_files(self):
        if not os.path.isfile(PROSPERITY_RULES):
            pytest.skip("prosperity-checking-x0697.rules not available")
        a = mod.parse_rules_file(PROSPERITY_RULES)
        b = mod.parse_rules_file(PROSPERITY_RULES)
        report, has_diff = mod.format_report(a, b, color=False)
        assert has_diff is False
        assert "Files are equivalent." in report

    def test_conftest_sample_rules(self, sample_rules_file):
        """Parse the shared conftest fixture which has a multi-line if block."""
        parsed = mod.parse_rules_file(sample_rules_file)
        assert len(parsed.rules) == 6
        fuel_rules = [r for r in parsed.rules if "fuel" in r.action_text()]
        assert len(fuel_rules) == 1
        assert fuel_rules[0].patterns == ["SHELL", "Exxon", "Chevron"]

    def test_cli_exit_code_diff(self, tmp_path):
        """Test that CLI returns exit code 1 when files differ."""
        import subprocess
        pa = _write_rules(tmp_path, "a.rules", """\
            skip 1
            currency $
        """)
        pb = _write_rules(tmp_path, "b.rules", """\
            skip 1
        """)
        result = subprocess.run(
            [sys.executable, '-m', 'hl.hl_rules_diff', '--no-color', pa, pb],
            capture_output=True, text=True,
            env={**os.environ, 'PYTHONPATH': os.path.join(PROJECT_ROOT, 'lib')},
        )
        assert result.returncode == 1

    def test_cli_exit_code_equivalent(self, tmp_path):
        """Test that CLI returns exit code 0 when files are identical."""
        import subprocess
        text = "skip 1\n"
        pa = _write_rules(tmp_path, "a.rules", text)
        pb = _write_rules(tmp_path, "b.rules", text)
        result = subprocess.run(
            [sys.executable, '-m', 'hl.hl_rules_diff', '--no-color', pa, pb],
            capture_output=True, text=True,
            env={**os.environ, 'PYTHONPATH': os.path.join(PROJECT_ROOT, 'lib')},
        )
        assert result.returncode == 0

    def test_cli_exit_code_file_not_found(self, tmp_path):
        """Test that CLI returns exit code 2 for missing file."""
        import subprocess
        pa = _write_rules(tmp_path, "a.rules", "skip 1\n")
        result = subprocess.run(
            [sys.executable, '-m', 'hl.hl_rules_diff', '--no-color', pa,
             str(tmp_path / "missing.rules")],
            capture_output=True, text=True,
            env={**os.environ, 'PYTHONPATH': os.path.join(PROJECT_ROOT, 'lib')},
        )
        assert result.returncode == 2
