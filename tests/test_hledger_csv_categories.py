"""Tests for hl_classify (CSV categories)."""

import pytest

from hl import hl_classify as cats


# ---------------------------------------------------------------------------
# RuleBlock
# ---------------------------------------------------------------------------

class TestRuleBlock:
    def test_matches_case_insensitive(self):
        rule = cats.RuleBlock(patterns=['walmart'], account='expenses:food:grocery')
        assert rule.matches('Debit Card - Sig WALMART BENTONVILLE')

    def test_matches_substring(self):
        rule = cats.RuleBlock(patterns=['shell'], account='expenses:transportation:fuel')
        assert rule.matches('SHELL OIL Station #123')

    def test_no_match(self):
        rule = cats.RuleBlock(patterns=['walmart'], account='expenses:food:grocery')
        assert not rule.matches('Target Store')

    def test_multi_pattern(self):
        rule = cats.RuleBlock(patterns=['shell', 'exxon'],
                              account='expenses:transportation:fuel')
        assert rule.matches('Exxon Gas Station')
        assert rule.matches('SHELL OIL')
        assert not rule.matches('BP Gas')


# ---------------------------------------------------------------------------
# CsvTransaction
# ---------------------------------------------------------------------------

class TestCsvTransaction:
    def _txn(self, **overrides):
        from collections import OrderedDict
        defaults = dict(
            row_number=1, raw=OrderedDict(), description='Walmart',
            payee='', notes='', rule_category='', llm_category='',
        )
        defaults.update(overrides)
        return cats.CsvTransaction(**defaults)

    def test_category_prefers_rule(self):
        txn = self._txn(rule_category='expenses:food', llm_category='expenses:shopping')
        assert txn.category == 'expenses:food'

    def test_category_fallback_llm(self):
        txn = self._txn(rule_category='', llm_category='expenses:shopping')
        assert txn.category == 'expenses:shopping'

    def test_category_empty(self):
        txn = self._txn()
        assert txn.category == ''

    def test_match_text(self):
        txn = self._txn(description='Walmart', payee='Store', notes='groceries')
        assert txn.match_text == 'Walmart Store groceries'


# ---------------------------------------------------------------------------
# parse_rules_file
# ---------------------------------------------------------------------------

class TestParseRulesFile:
    def test_parses_single_line_rules(self, sample_rules_file):
        rules, default, _src = cats.parse_rules_file(sample_rules_file)
        assert default == 'expenses:uncategorized'
        accounts = [r.account for r in rules]
        assert 'expenses:food:grocery' in accounts
        assert 'expenses:shopping:online' in accounts

    def test_parses_multi_line_rules(self, sample_rules_file):
        rules, _, _src = cats.parse_rules_file(sample_rules_file)
        fuel_rules = [r for r in rules if r.account == 'expenses:transportation:fuel']
        assert len(fuel_rules) == 1
        assert 'SHELL' in fuel_rules[0].patterns
        assert 'Exxon' in fuel_rules[0].patterns

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            cats.parse_rules_file(str(tmp_path / 'no.rules'))


# ---------------------------------------------------------------------------
# extract_accounts_from_rules
# ---------------------------------------------------------------------------

class TestExtractAccounts:
    def test_extracts_all_unique(self, sample_rules_file):
        rules, default, _src = cats.parse_rules_file(sample_rules_file)
        accounts = cats.extract_accounts_from_rules(rules, default)
        assert 'expenses:uncategorized' in accounts
        assert 'expenses:food:grocery' in accounts
        assert len(accounts) == len(set(accounts))


# ---------------------------------------------------------------------------
# match_rules
# ---------------------------------------------------------------------------

class TestMatchRules:
    def test_matches_first_rule(self, sample_rules_file):
        rules, _, _src = cats.parse_rules_file(sample_rules_file)
        assert cats.match_rules('Debit Card Walmart BENTONVILLE', rules) == 'expenses:food:grocery'

    def test_no_match(self, sample_rules_file):
        rules, _, _src = cats.parse_rules_file(sample_rules_file)
        assert cats.match_rules('Totally Unknown Merchant XYZ', rules) == ''


# ---------------------------------------------------------------------------
# detect_column
# ---------------------------------------------------------------------------

class TestDetectColumn:
    def test_finds_description(self):
        headers = ['Date', 'Description', 'Amount']
        assert cats.detect_column(headers, cats.DESCRIPTION_ALIASES) == 'Description'

    def test_finds_memo(self):
        headers = ['Date', 'Memo', 'Amount']
        assert cats.detect_column(headers, cats.DESCRIPTION_ALIASES) == 'Memo'

    def test_not_found(self):
        headers = ['Date', 'Amount']
        assert cats.detect_column(headers, cats.DESCRIPTION_ALIASES) == ''


# ---------------------------------------------------------------------------
# auto_detect_columns
# ---------------------------------------------------------------------------

class TestAutoDetectColumns:
    def test_detects_all(self):
        headers = ['Date', 'Description', 'Payee', 'Notes', 'Amount']
        result = cats.auto_detect_columns(headers)
        assert result['description'] == 'Description'
        assert result['payee'] == 'Payee'
        assert result['notes'] == 'Notes'


# ---------------------------------------------------------------------------
# parse_llm_response
# ---------------------------------------------------------------------------

class TestParseLlmResponse:
    def test_json_array(self):
        text = '["expenses:food:grocery", "expenses:shopping:online"]'
        result = cats.parse_llm_response(text, 2)
        assert result == ['expenses:food:grocery', 'expenses:shopping:online']

    def test_json_with_extra_text(self):
        text = 'Here are the categories:\n["expenses:food:grocery"]\nDone.'
        result = cats.parse_llm_response(text, 1)
        assert result == ['expenses:food:grocery']

    def test_pads_short_result(self):
        text = '["expenses:food:grocery"]'
        result = cats.parse_llm_response(text, 3)
        assert len(result) == 3
        assert result[0] == 'expenses:food:grocery'
        assert result[1] == ''

    def test_truncates_long_result(self):
        text = '["expenses:a", "expenses:b", "expenses:c"]'
        result = cats.parse_llm_response(text, 2)
        assert len(result) == 2

    def test_line_based_parsing(self):
        text = "1. expenses:food:grocery\n2. income:salary\n"
        result = cats.parse_llm_response(text, 2)
        assert result[0] == 'expenses:food:grocery'
        assert result[1] == 'income:salary'

    def test_empty_text(self):
        result = cats.parse_llm_response('', 3)
        assert result == ['', '', '']
