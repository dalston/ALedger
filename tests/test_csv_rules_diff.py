"""Tests for hl_rules_diff."""

import pytest

from hl import hl_rules_diff as mod


class TestParseRulesFile:
    def test_extracts_settings(self, tmp_path):
        f = tmp_path / "test.rules"
        f.write_text("skip 1\nfields date,amount\ndate-format %Y-%m-%d\n")
        parsed = mod.parse_rules_file(str(f))
        assert parsed.settings["skip"] == "1"
        assert parsed.settings["fields"] == "date,amount"
        assert parsed.settings["date-format"] == "%Y-%m-%d"

    def test_extracts_rules(self, tmp_path):
        f = tmp_path / "test.rules"
        f.write_text("if WALMART\n account2 expenses:food\n\nif TARGET\n account2 expenses:food\n")
        parsed = mod.parse_rules_file(str(f))
        assert len(parsed.rules) == 2
        assert parsed.rules[0].patterns == ["WALMART"]
        assert parsed.rules[1].patterns == ["TARGET"]

    def test_empty_file(self, tmp_path):
        f = tmp_path / "test.rules"
        f.write_text("")
        parsed = mod.parse_rules_file(str(f))
        assert parsed.rules == []
        assert parsed.settings == {}

    def test_ignores_comments(self, tmp_path):
        f = tmp_path / "test.rules"
        f.write_text("# comment\nif WALMART\n account2 food\n")
        parsed = mod.parse_rules_file(str(f))
        assert len(parsed.rules) == 1

    def test_rule_account_property(self, tmp_path):
        f = tmp_path / "test.rules"
        f.write_text("if WALMART\n account2 expenses:food:grocery\n")
        parsed = mod.parse_rules_file(str(f))
        assert parsed.rules[0].account == "expenses:food:grocery"

    def test_preserves_order(self, tmp_path):
        f = tmp_path / "test.rules"
        f.write_text("if ZZZ\n account2 a\n\nif AAA\n account2 b\n\nif MMM\n account2 c\n")
        parsed = mod.parse_rules_file(str(f))
        assert [r.patterns[0] for r in parsed.rules] == ["ZZZ", "AAA", "MMM"]


class TestFormatConditionDiff:
    @pytest.fixture
    def parsed_files(self, tmp_path):
        f1 = tmp_path / "file1.rules"
        f2 = tmp_path / "file2.rules"
        f1.write_text(
            "skip 1\n"
            "if WALMART\n account2 expenses:food\n\n"
            "if TARGET\n account2 expenses:food\n\n"
            "if COSTCO\n account2 expenses:food\n"
        )
        f2.write_text(
            "skip 1\n"
            "if TARGET\n account2 expenses:food\n\n"
            "if COSTCO\n account2 expenses:food\n\n"
            "if H-E-B\n account2 expenses:food\n"
        )
        a = mod.parse_rules_file(str(f1))
        b = mod.parse_rules_file(str(f2))
        return a, b

    def test_first_mode(self, parsed_files):
        a, b = parsed_files
        result = mod.format_condition_diff(a, b, mode="first")
        assert "WALMART" in result
        assert "TARGET" not in result
        assert "COSTCO" not in result
        assert "H-E-B" not in result

    def test_second_mode(self, parsed_files):
        a, b = parsed_files
        result = mod.format_condition_diff(a, b, mode="second")
        assert "H-E-B" in result
        assert "WALMART" not in result
        assert "TARGET" not in result
        assert "COSTCO" not in result

    def test_side_by_side_contains_all(self, parsed_files):
        a, b = parsed_files
        result = mod.format_condition_diff(a, b, mode="side-by-side")
        assert "WALMART" in result
        assert "TARGET" in result
        assert "COSTCO" in result
        assert "H-E-B" in result

    def test_side_by_side_markers(self, parsed_files):
        a, b = parsed_files
        result = mod.format_condition_diff(a, b, mode="side-by-side")
        lines = result.strip().split("\n")
        walmart_line = [l for l in lines if "WALMART" in l][0]
        heb_line = [l for l in lines if "H-E-B" in l][0]
        assert walmart_line.rstrip().endswith("<")
        assert heb_line.lstrip().startswith(">")

    def test_identical_files(self, tmp_path):
        f = tmp_path / "same.rules"
        f.write_text("if WALMART\n account2 food\n\nif TARGET\n account2 food\n")
        parsed = mod.parse_rules_file(str(f))
        assert mod.format_condition_diff(parsed, parsed, mode="first") == ""
        assert mod.format_condition_diff(parsed, parsed, mode="second") == ""

    def test_completely_disjoint(self, tmp_path):
        f1 = tmp_path / "a.rules"
        f2 = tmp_path / "b.rules"
        f1.write_text("if AAA\n account2 a\n\nif BBB\n account2 b\n")
        f2.write_text("if CCC\n account2 c\n\nif DDD\n account2 d\n")
        a = mod.parse_rules_file(str(f1))
        b = mod.parse_rules_file(str(f2))
        first = mod.format_condition_diff(a, b, mode="first")
        second = mod.format_condition_diff(a, b, mode="second")
        assert "AAA" in first and "BBB" in first
        assert "CCC" not in first and "DDD" not in first
        assert "CCC" in second and "DDD" in second
        assert "AAA" not in second and "BBB" not in second

    def test_empty_first_file(self, tmp_path):
        f1 = tmp_path / "empty.rules"
        f2 = tmp_path / "full.rules"
        f1.write_text("")
        f2.write_text("if WALMART\n account2 food\n")
        a = mod.parse_rules_file(str(f1))
        b = mod.parse_rules_file(str(f2))
        assert mod.format_condition_diff(a, b, mode="first") == ""
        assert "WALMART" in mod.format_condition_diff(a, b, mode="second")

    def test_empty_second_file(self, tmp_path):
        f1 = tmp_path / "full.rules"
        f2 = tmp_path / "empty.rules"
        f1.write_text("if WALMART\n account2 food\n")
        f2.write_text("")
        a = mod.parse_rules_file(str(f1))
        b = mod.parse_rules_file(str(f2))
        assert "WALMART" in mod.format_condition_diff(a, b, mode="first")
        assert mod.format_condition_diff(a, b, mode="second") == ""

    def test_preserves_file1_order_in_first_mode(self, tmp_path):
        f1 = tmp_path / "ordered.rules"
        f2 = tmp_path / "other.rules"
        f1.write_text("if ZZZ\n account2 a\n\nif AAA\n account2 b\n\nif MMM\n account2 c\n")
        f2.write_text("if AAA\n account2 b\n")
        a = mod.parse_rules_file(str(f1))
        b = mod.parse_rules_file(str(f2))
        result = mod.format_condition_diff(a, b, mode="first")
        lines = result.strip().split("\n")
        assert lines[0] == "ZZZ"
        assert lines[1] == "MMM"


class TestDiffRulesFunction:
    def test_changed_actions_detected(self, tmp_path):
        f1 = tmp_path / "a.rules"
        f2 = tmp_path / "b.rules"
        f1.write_text("if WALMART\n account2 expenses:food:grocery\n")
        f2.write_text("if WALMART\n account2 expenses:food:dining\n")
        a = mod.parse_rules_file(str(f1))
        b = mod.parse_rules_file(str(f2))
        only_a, only_b, changed = mod.diff_rules(a, b)
        assert len(changed) == 1
        assert changed[0][0].patterns == ["WALMART"]

    def test_no_differences(self, tmp_path):
        f = tmp_path / "same.rules"
        f.write_text("if WALMART\n account2 expenses:food\n")
        parsed = mod.parse_rules_file(str(f))
        only_a, only_b, changed = mod.diff_rules(parsed, parsed)
        assert only_a == []
        assert only_b == []
        assert changed == []


class TestFormatReport:
    def test_equivalent_files(self, tmp_path):
        f = tmp_path / "same.rules"
        f.write_text("skip 1\nif WALMART\n account2 food\n")
        parsed = mod.parse_rules_file(str(f))
        report, has_diff = mod.format_report(parsed, parsed, color=False)
        assert not has_diff
        assert "equivalent" in report.lower()

    def test_different_files_has_diff(self, tmp_path):
        f1 = tmp_path / "a.rules"
        f2 = tmp_path / "b.rules"
        f1.write_text("if WALMART\n account2 food\n")
        f2.write_text("if TARGET\n account2 food\n")
        a = mod.parse_rules_file(str(f1))
        b = mod.parse_rules_file(str(f2))
        report, has_diff = mod.format_report(a, b, color=False)
        assert has_diff
