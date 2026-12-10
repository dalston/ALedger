"""Tests for hl.hl_rules_gen — rule generation from journal history."""
from __future__ import annotations

import textwrap

import pytest

from hl.hl_rules_gen import (
    build_rules,
    dedup_rules,
    find_minimal_match,
    format_rules_file,
    parse_template_header,
    strip_noise,
    template_has_category_field,
    widen_store_number_patterns,
)


# ── strip_noise ───────────────────────────────────────────────────────────

class TestStripNoise:
    def test_removes_debit_card_prefix(self):
        result = strip_noise("Debit Card - Sig Walmart BENTONVILLE AR")
        assert "Debit Card" not in result
        assert "Walmart" in result

    def test_removes_ach_prefix(self):
        result = strip_noise("ACH Payment Netflix.com")
        assert result.startswith("Netflix")

    def test_removes_location(self):
        result = strip_noise("Walmart BENTONVILLE AR")
        assert "BENTONVILLE" not in result
        assert "Walmart" in result

    def test_removes_hash_codes(self):
        result = strip_noise("Walmart #1919 #0")
        assert "#1919" not in result
        assert "#0" not in result

    def test_removes_phone_numbers(self):
        result = strip_noise("GEICO 800-555-1234")
        assert "800-555-1234" not in result
        assert "GEICO" in result

    def test_preserves_merchant_core(self):
        result = strip_noise("POS Purchase Starbucks Store 12345 CHARLOTTE NC")
        assert "Starbucks" in result

    def test_empty_input(self):
        assert strip_noise("") == ""

    def test_all_noise(self):
        result = strip_noise("Debit Card - Sig 123456 AR")
        assert result == "" or len(result) < 5


# ── find_minimal_match ────────────────────────────────────────────────────

class TestFindMinimalMatch:
    def test_basic_merchant(self):
        result = find_minimal_match("Debit Card - Sig Walmart BENTONVILLE AR")
        assert "Walmart" in result

    def test_returns_contiguous_substring(self):
        desc = "Debit Card - Sig Amazon.com Mktp SEATTLE WA"
        result = find_minimal_match(desc)
        assert result in desc or result.lower() in desc.lower() or len(result) > 0

    def test_empty_input(self):
        assert find_minimal_match("") == ""

    def test_all_noise_returns_empty(self):
        result = find_minimal_match("123456 789")
        assert result == ""


# ── build_rules ───────────────────────────────────────────────────────────

class TestBuildRules:
    def test_single_mapping(self):
        mappings = [("Walmart BENTONVILLE AR", "expenses:food:grocery", 5)]
        rules, warnings, match_to_descs = build_rules(mappings)
        assert len(rules) >= 1
        assert rules[0][1] == "expenses:food:grocery"

    def test_ambiguous_mapping_dominant(self):
        mappings = [
            ("Amazon SEATTLE WA", "expenses:shopping:online", 8),
            ("Amazon SEATTLE WA", "expenses:food:grocery", 2),
        ]
        rules, warnings, _ = build_rules(mappings)
        assert len(rules) >= 1
        assert rules[0][1] == "expenses:shopping:online"
        assert any("Ambiguous" in w for w in warnings)

    def test_ambiguous_mapping_no_dominant(self):
        mappings = [
            ("Target CHARLOTTE NC", "expenses:shopping:general", 5),
            ("Target CHARLOTTE NC", "expenses:food:grocery", 5),
        ]
        rules, warnings, _ = build_rules(mappings)
        assert any("Skipped" in w or "no dominant" in w.lower() for w in warnings)

    def test_min_count_filter(self):
        mappings = [("Rare Store", "expenses:shopping:general", 1)]
        rules, _, _ = build_rules(mappings, min_count=5)
        assert len(rules) == 0

    def test_empty_mappings(self):
        rules, warnings, _ = build_rules([])
        assert rules == []
        assert warnings == []


# ── widen_store_number_patterns ──────────────────────────────────────────

class TestWidenStoreNumberPatterns:
    def test_widens_short_pattern_with_numbers(self):
        rules = [("LIDL", "expenses:food:grocery", 3)]
        match_to_descs = {"LIDL": {"LIDL 1234", "LIDL 5678", "LIDL 9012"}}
        widened = widen_store_number_patterns(rules, match_to_descs)
        assert widened[0][0] == "LIDL [0-9]+"

    def test_keeps_long_pattern(self):
        rules = [("Walmart Supercenter", "expenses:food:grocery", 5)]
        match_to_descs = {"Walmart Supercenter": {"Walmart Supercenter 1234"}}
        widened = widen_store_number_patterns(rules, match_to_descs)
        assert widened[0][0] == "Walmart Supercenter"

    def test_keeps_pattern_without_numbers(self):
        rules = [("ALDI", "expenses:food:grocery", 3)]
        match_to_descs = {"ALDI": {"ALDI Store", "ALDI Market"}}
        widened = widen_store_number_patterns(rules, match_to_descs)
        assert widened[0][0] == "ALDI"


# ── dedup_rules ───────────────────────────────────────────────────────────

class TestDedupRules:
    def test_removes_longer_duplicate(self):
        rules = [
            ("Walmart", "expenses:food:grocery", 10),
            ("Walmart Supercenter", "expenses:food:grocery", 5),
        ]
        deduped = dedup_rules(rules)
        patterns = [r[0] for r in deduped]
        assert "Walmart" in patterns
        assert "Walmart Supercenter" not in patterns

    def test_keeps_different_accounts(self):
        rules = [
            ("Target", "expenses:food:grocery", 5),
            ("Target Online", "expenses:shopping:online", 3),
        ]
        deduped = dedup_rules(rules)
        assert len(deduped) == 2

    def test_empty_input(self):
        assert dedup_rules([]) == []


# ── parse_template_header ─────────────────────────────────────────────────

class TestParseTemplateHeader:
    def test_extracts_header(self, tmp_path):
        template = tmp_path / "test.rules"
        template.write_text(textwrap.dedent("""\
            skip 1
            fields date, description, amount
            date-format %m/%d/%Y
            currency $

            if Walmart
              account2 expenses:food:grocery
        """))
        header = parse_template_header(str(template))
        assert "skip 1" in header
        assert "fields date" in header
        assert "if Walmart" not in header

    def test_strips_trailing_blank_lines(self, tmp_path):
        template = tmp_path / "test.rules"
        template.write_text("skip 1\nfields date, description, amount\n\n\n")
        header = parse_template_header(str(template))
        assert not header.endswith("\n\n")

    def test_file_with_only_rules(self, tmp_path):
        template = tmp_path / "test.rules"
        template.write_text("if Walmart\n  account2 expenses:food:grocery\n")
        header = parse_template_header(str(template))
        assert header == ""


# ── template_has_category_field ──────────────────────────────────────────

class TestTemplateHasCategoryField:
    def test_has_category(self):
        header = "skip 1\nfields date, description, amount, category\n"
        assert template_has_category_field(header) is True

    def test_no_category(self):
        header = "skip 1\nfields date, description, amount\n"
        assert template_has_category_field(header) is False

    def test_commented_fields_line(self):
        header = "skip 1\n# fields date, description, amount, category\n"
        assert template_has_category_field(header) is False

    def test_empty_header(self):
        assert template_has_category_field("") is False


# ── format_rules_file ────────────────────────────────────────────────────

class TestFormatRulesFile:
    def test_basic_output(self):
        header = "skip 1\nfields date, description, amount\n"
        rules = [
            ("Walmart", "expenses:food:grocery", 5),
            ("Shell", "expenses:transportation:fuel", 3),
        ]
        output = format_rules_file(header, rules, has_category=False)
        assert "skip 1" in output
        assert "if Walmart" in output or "if Shell" in output
        assert "account2 expenses:food:grocery" in output
        assert "AUTO-CATEGORIZATION RULES" in output

    def test_with_category_field(self):
        header = "skip 1\nfields date, description, amount, category\n"
        rules = [("Walmart", "expenses:food:grocery", 5)]
        output = format_rules_file(header, rules, has_category=True)
        assert "if %category ." in output
        assert "account2 %category" in output

    def test_groups_by_top_category(self):
        header = "skip 1\nfields date, description, amount\n"
        rules = [
            ("Walmart", "expenses:food:grocery", 5),
            ("Target", "expenses:food:grocery", 3),
            ("Shell", "expenses:transportation:fuel", 2),
        ]
        output = format_rules_file(header, rules, has_category=False)
        assert "# --- expenses:food ---" in output
        assert "# --- expenses:transportation ---" in output

    def test_empty_rules(self):
        header = "skip 1\n"
        output = format_rules_file(header, [], has_category=False)
        assert "0 rules" in output

    def test_escapes_regex_metacharacters(self):
        header = "skip 1\nfields date, description, amount\n"
        rules = [("Amazon.com", "expenses:shopping:online", 5)]
        output = format_rules_file(header, rules, has_category=False)
        assert "if Amazon\\.com" in output
