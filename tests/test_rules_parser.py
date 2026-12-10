"""Tests for hl.hl_rules_parser — canonical hledger CSV rules file parser."""
from __future__ import annotations

import pytest

from hl.hl_rules_parser import (
    RuleBlock,
    ParsedRulesFile,
    parse_rules_file,
    has_regex_chars,
    KNOWN_SETTINGS,
)


# ── has_regex_chars ──────────────────────────────────────────────


class TestHasRegexChars:
    def test_plain_text(self):
        assert has_regex_chars("walmart") is False

    def test_with_backslash(self):
        assert has_regex_chars("wal\\-mart") is True

    def test_with_brackets(self):
        assert has_regex_chars("[Ww]almart") is True

    def test_with_pipe(self):
        assert has_regex_chars("walmart|target") is True

    def test_with_star(self):
        assert has_regex_chars("wal*mart") is True

    def test_with_plus(self):
        assert has_regex_chars("wal+mart") is True

    def test_with_caret(self):
        assert has_regex_chars("^walmart") is True

    def test_with_dollar(self):
        assert has_regex_chars("walmart$") is True

    def test_empty(self):
        assert has_regex_chars("") is False


# ── RuleBlock ────────────────────────────────────────────────────


class TestRuleBlock:
    def test_matches_substring(self):
        rb = RuleBlock(patterns=["walmart"], account="expenses:food")
        assert rb.matches("Debit Card - Walmart #1234") is True

    def test_matches_case_insensitive(self):
        rb = RuleBlock(patterns=["WALMART"], account="expenses:food")
        assert rb.matches("walmart supercenter") is True

    def test_no_match(self):
        rb = RuleBlock(patterns=["target"], account="expenses:shopping")
        assert rb.matches("walmart supercenter") is False

    def test_multi_pattern_any_match(self):
        rb = RuleBlock(
            patterns=["walmart", "wal-mart"], account="expenses:food"
        )
        assert rb.matches("WAL-MART STORES") is True

    def test_empty_patterns(self):
        rb = RuleBlock(patterns=[], account="expenses:food")
        assert rb.matches("anything") is False

    def test_skips_field_reference(self):
        rb = RuleBlock(patterns=["%category", "walmart"], account="expenses:food")
        assert rb.matches("%category") is False
        assert rb.matches("walmart") is True

    def test_regex_match(self):
        rb = RuleBlock(
            patterns=["wal.*mart"], account="expenses:food", is_regex=True
        )
        assert rb.matches("WALMART SUPERCENTER") is True

    def test_regex_invalid_falls_back(self):
        rb = RuleBlock(
            patterns=["wal[mart"], account="expenses:food", is_regex=True
        )
        assert rb.matches("wal[mart stores") is True

    def test_key_property(self):
        rb = RuleBlock(patterns=["a", "b"], account="x")
        assert rb.key == "a\nb"

    def test_action_text(self):
        rb = RuleBlock(
            patterns=["a"],
            account="x",
            actions=["  account2 expenses:food", "  comment merchant"],
        )
        assert rb.action_text() == "account2 expenses:food\ncomment merchant"


# ── parse_rules_file ─────────────────────────────────────────────


class TestParseRulesFile:
    def test_header_directives(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "skip 1\n"
            "fields date, description, amount\n"
            "date-format %m/%d/%Y\n"
            "account1 assets:bank:checking\n"
            "account2 expenses:uncategorized\n"
        )
        result = parse_rules_file(str(rf))
        assert result.settings["skip"] == "1"
        assert result.settings["fields"] == "date, description, amount"
        assert result.settings["date-format"] == "%m/%d/%Y"
        assert result.source_account == "assets:bank:checking"
        assert result.default_account == "expenses:uncategorized"

    def test_single_pattern_rule(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if walmart\n"
            "  account2 expenses:food:grocery\n"
        )
        result = parse_rules_file(str(rf))
        assert len(result.rules) == 1
        assert result.rules[0].patterns == ["walmart"]
        assert result.rules[0].account == "expenses:food:grocery"

    def test_multi_pattern_rule(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if\n"
            "walmart\n"
            "wal-mart\n"
            "  account2 expenses:food:grocery\n"
        )
        result = parse_rules_file(str(rf))
        assert len(result.rules) == 1
        assert result.rules[0].patterns == ["walmart", "wal-mart"]
        assert result.rules[0].account == "expenses:food:grocery"

    def test_inline_pattern_rule(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if target\n"
            "  account2 expenses:shopping\n"
            "\n"
            "if costco\n"
            "  account2 expenses:food\n"
        )
        result = parse_rules_file(str(rf))
        assert len(result.rules) == 2
        assert result.rules[0].patterns == ["target"]
        assert result.rules[1].patterns == ["costco"]

    def test_field_reference_preserved(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if %category .\n"
            "  account2 %category\n"
        )
        result = parse_rules_file(str(rf))
        assert len(result.rules) == 1
        assert result.rules[0].patterns == ["%category ."]

    def test_multiple_actions(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if amazon\n"
            "  account2 expenses:shopping:online\n"
            "  comment Amazon purchase\n"
        )
        result = parse_rules_file(str(rf))
        r = result.rules[0]
        assert len(r.actions) == 2
        assert "account2 expenses:shopping:online" in r.action_text()
        assert "comment Amazon purchase" in r.action_text()

    def test_confidence_tier_detection(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "# HIGH CONFIDENCE\n"
            "if walmart\n"
            "  account2 expenses:food\n"
            "\n"
            "# MEDIUM CONFIDENCE\n"
            "if amazon\n"
            "  account2 expenses:shopping\n"
            "\n"
            "# LOW CONFIDENCE\n"
            "if unknown vendor\n"
            "  account2 expenses:uncategorized\n"
        )
        result = parse_rules_file(str(rf))
        assert len(result.rules) == 3
        assert result.rules[0].confidence_tier == "HIGH"
        assert result.rules[1].confidence_tier == "MEDIUM"
        assert result.rules[2].confidence_tier == "LOW"

    def test_confidence_decorated_header(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "# ############################################################################\n"
            "# HIGH CONFIDENCE - Income & Transfers\n"
            "# ############################################################################\n"
            "if payroll\n"
            "  account2 income:salary\n"
        )
        result = parse_rules_file(str(rf))
        assert result.rules[0].confidence_tier == "HIGH"

    def test_regex_detection(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if wal.*mart\n"
            "  account2 expenses:food\n"
            "\n"
            "if target\n"
            "  account2 expenses:shopping\n"
        )
        result = parse_rules_file(str(rf))
        assert result.rules[0].is_regex is True
        assert result.rules[1].is_regex is False

    def test_line_numbers(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "skip 1\n"
            "\n"
            "if walmart\n"
            "  account2 expenses:food\n"
        )
        result = parse_rules_file(str(rf))
        assert result.rules[0].line_number == 3

    def test_comments_ignored(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "# this is a comment\n"
            "if walmart\n"
            "  account2 expenses:food\n"
        )
        result = parse_rules_file(str(rf))
        assert len(result.rules) == 1

    def test_empty_file(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text("")
        result = parse_rules_file(str(rf))
        assert result.rules == []
        assert result.settings == {}

    def test_real_prosperity_rules(self):
        """Smoke test against the real prosperity-checking-x0697.rules file."""
        import os

        path = os.path.join(
            os.path.dirname(__file__), "..", "rules", "prosperity-checking-x0697.rules"
        )
        if not os.path.exists(path):
            pytest.skip("prosperity-checking-x0697.rules not found")
        result = parse_rules_file(path)
        assert len(result.rules) > 100
        assert result.source_account != ""
        assert result.default_account == "expenses:uncategorized"

    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            parse_rules_file(str(tmp_path / "missing.rules"))

    def test_path_preserved(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text("skip 1\n")
        result = parse_rules_file(str(rf))
        assert result.path == str(rf)

    def test_multi_pattern_with_field_ref(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if\n"
            "%description .\n"
            "walmart\n"
            "  account2 expenses:food\n"
        )
        result = parse_rules_file(str(rf))
        assert len(result.rules) == 1
        r = result.rules[0]
        assert "%description ." in r.patterns
        assert "walmart" in r.patterns
        assert r.matches("walmart") is True
        assert r.matches("%description .") is False
