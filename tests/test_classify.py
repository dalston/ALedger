"""Tests for hl.hl_classify — CSV categorization engine."""
from __future__ import annotations

import json
from collections import OrderedDict
from decimal import Decimal
from unittest.mock import patch

import pytest

from hl.hl_classify import (
    RuleBlock,
    CsvTransaction,
    classify_transactions,
    parse_rules_file,
    extract_accounts_from_rules,
    match_rules,
    detect_column,
    auto_detect_columns,
    parse_llm_response,
    query_llm_batch,
    query_llm_batch_with_confidence,
    _parse_llm_confidence_response,
    _build_history_index,
    _DEFAULT_OLLAMA_URL,
    DESCRIPTION_ALIASES,
    PAYEE_ALIASES,
    NOTES_ALIASES,
)
from hl.hl_pipeline import Confidence, ImportRun, TransactionRecord, ReviewStatus
from hl.hl_rules_parser import ParsedRulesFile, RuleBlock as PRuleBlock


# ── RuleBlock ─────────────────────────────────────────────────────


class TestRuleBlock:
    def test_matches_case_insensitive(self):
        rb = RuleBlock(patterns=["walmart"], account="expenses:food")
        assert rb.matches("WALMART Supercenter") is True

    def test_no_match(self):
        rb = RuleBlock(patterns=["target"], account="expenses:shopping")
        assert rb.matches("Walmart") is False

    def test_multiple_patterns_any_match(self):
        rb = RuleBlock(patterns=["walmart", "wal-mart"], account="expenses:food")
        assert rb.matches("wal-mart store") is True

    def test_empty_patterns(self):
        rb = RuleBlock(patterns=[], account="expenses:food")
        assert rb.matches("anything") is False


# ── CsvTransaction ────────────────────────────────────────────────


class TestCsvTransaction:
    def test_category_prefers_rule(self):
        t = CsvTransaction(
            row_number=1, raw=OrderedDict(), description="test",
            payee="", notes="", rule_category="expenses:food",
            llm_category="expenses:shopping",
        )
        assert t.category == "expenses:food"

    def test_category_falls_back_to_llm(self):
        t = CsvTransaction(
            row_number=1, raw=OrderedDict(), description="test",
            payee="", notes="", rule_category="", llm_category="expenses:food",
        )
        assert t.category == "expenses:food"

    def test_category_empty_when_none(self):
        t = CsvTransaction(
            row_number=1, raw=OrderedDict(), description="test",
            payee="", notes="",
        )
        assert t.category == ""

    def test_match_text_combines_fields(self):
        t = CsvTransaction(
            row_number=1, raw=OrderedDict(), description="Walmart",
            payee="Walmart Inc", notes="groceries",
        )
        assert t.match_text == "Walmart Walmart Inc groceries"

    def test_match_text_skips_empty(self):
        t = CsvTransaction(
            row_number=1, raw=OrderedDict(), description="Walmart",
            payee="", notes="",
        )
        assert t.match_text == "Walmart"


# ── parse_rules_file ──────────────────────────────────────────────


class TestParseRulesFile:
    def test_basic_rules(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "account1 assets:bank:checking\n"
            "account2 expenses:uncategorized\n"
            "\n"
            "if walmart\n"
            "  account2 expenses:food:grocery\n"
            "\n"
            "if target\n"
            "  account2 expenses:shopping\n"
        )
        rules, default, source = parse_rules_file(str(rf))
        assert source == "assets:bank:checking"
        assert default == "expenses:uncategorized"
        assert len(rules) == 2
        assert rules[0].patterns == ["walmart"]
        assert rules[0].account == "expenses:food:grocery"

    def test_multiline_if_block(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if\n"
            "walmart\n"
            "wal-mart\n"
            "  account2 expenses:food\n"
        )
        rules, _, _ = parse_rules_file(str(rf))
        assert len(rules) == 1
        assert set(rules[0].patterns) == {"walmart", "wal-mart"}

    def test_inline_if(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text(
            "if chick-fil-a\n"
            "  account2 expenses:food:dining\n"
        )
        rules, _, _ = parse_rules_file(str(rf))
        assert len(rules) == 1
        assert rules[0].patterns == ["chick-fil-a"]

    def test_empty_file(self, tmp_path):
        rf = tmp_path / "test.rules"
        rf.write_text("")
        rules, default, source = parse_rules_file(str(rf))
        assert len(rules) == 0
        assert default == ""
        assert source == ""

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            parse_rules_file(str(tmp_path / "missing.rules"))


# ── extract_accounts_from_rules ───────────────────────────────────


class TestExtractAccounts:
    def test_collects_unique_accounts(self):
        rules = [
            RuleBlock(patterns=["a"], account="expenses:food"),
            RuleBlock(patterns=["b"], account="expenses:shopping"),
            RuleBlock(patterns=["c"], account="expenses:food"),
        ]
        accounts = extract_accounts_from_rules(rules, "expenses:uncategorized")
        assert "expenses:uncategorized" in accounts
        assert "expenses:food" in accounts
        assert "expenses:shopping" in accounts
        assert len(accounts) == 3

    def test_empty_default(self):
        accounts = extract_accounts_from_rules([], "")
        assert accounts == []

    def test_sorted_output(self):
        rules = [
            RuleBlock(patterns=["b"], account="z:account"),
            RuleBlock(patterns=["a"], account="a:account"),
        ]
        accounts = extract_accounts_from_rules(rules, "m:middle")
        assert accounts == ["a:account", "m:middle", "z:account"]


# ── match_rules ───────────────────────────────────────────────────


class TestMatchRules:
    def test_first_match_wins(self):
        rules = [
            RuleBlock(patterns=["walmart"], account="expenses:food"),
            RuleBlock(patterns=["walmart"], account="expenses:shopping"),
        ]
        assert match_rules("Walmart Store", rules) == "expenses:food"

    def test_no_match_returns_empty(self):
        rules = [RuleBlock(patterns=["target"], account="expenses:shopping")]
        assert match_rules("Walmart", rules) == ""

    def test_empty_rules(self):
        assert match_rules("anything", []) == ""


# ── detect_column ─────────────────────────────────────────────────


class TestDetectColumn:
    def test_exact_match(self):
        assert detect_column(["Date", "Description", "Amount"], DESCRIPTION_ALIASES) == "Description"

    def test_case_insensitive(self):
        assert detect_column(["DATE", "DESCRIPTION", "AMOUNT"], DESCRIPTION_ALIASES) == "DESCRIPTION"

    def test_no_match(self):
        assert detect_column(["Date", "Value", "Amount"], DESCRIPTION_ALIASES) == ""

    def test_payee_detection(self):
        assert detect_column(["Date", "Merchant", "Amount"], PAYEE_ALIASES) == "Merchant"

    def test_notes_detection(self):
        assert detect_column(["Date", "Notes", "Amount"], NOTES_ALIASES) == "Notes"


# ── auto_detect_columns ──────────────────────────────────────────


class TestAutoDetectColumns:
    def test_detects_all_three(self):
        headers = ["Date", "Description", "Merchant", "Notes", "Amount"]
        result = auto_detect_columns(headers)
        assert result["description"] == "Description"
        assert result["payee"] == "Merchant"
        assert result["notes"] == "Notes"

    def test_missing_columns(self):
        headers = ["Date", "Amount"]
        result = auto_detect_columns(headers)
        assert result["description"] == ""
        assert result["payee"] == ""
        assert result["notes"] == ""


# ── parse_llm_response ───────────────────────────────────────────


class TestParseLlmResponse:
    def test_json_array(self):
        text = '["expenses:food", "expenses:shopping"]'
        result = parse_llm_response(text, 2)
        assert result == ["expenses:food", "expenses:shopping"]

    def test_json_array_with_extra(self):
        text = 'Here are the categories:\n["expenses:food", "expenses:shopping", "expenses:gas"]'
        result = parse_llm_response(text, 2)
        assert result == ["expenses:food", "expenses:shopping"]

    def test_json_array_pads_short(self):
        text = '["expenses:food"]'
        result = parse_llm_response(text, 3)
        assert len(result) == 3
        assert result[0] == "expenses:food"
        assert result[1] == ""

    def test_numbered_list(self):
        text = "1. expenses:food:grocery\n2. expenses:shopping:general"
        result = parse_llm_response(text, 2)
        assert result == ["expenses:food:grocery", "expenses:shopping:general"]

    def test_numbered_list_with_dots(self):
        text = "1) expenses:food\n2) income:salary"
        result = parse_llm_response(text, 2)
        assert result == ["expenses:food", "income:salary"]

    def test_mixed_invalid_lines_skipped(self):
        text = "Here are the results:\n1. expenses:food\nSome random text\n2. expenses:shopping"
        result = parse_llm_response(text, 2)
        assert result == ["expenses:food", "expenses:shopping"]

    def test_empty_response(self):
        result = parse_llm_response("", 3)
        assert result == ["", "", ""]

    def test_pads_when_fewer_than_expected(self):
        text = "1. expenses:food"
        result = parse_llm_response(text, 3)
        assert len(result) == 3
        assert result[0] == "expenses:food"


# ── Helpers ────────────────────────────────────────────────────────


def _make_txn(row_number=1, desc='Test Transaction', amount='-45.23'):
    """Create a minimal TransactionRecord for testing."""
    return TransactionRecord(
        row_number=row_number,
        date='2026-03-01',
        raw_description=desc,
        description=desc,
        amount=Decimal(amount),
        raw=OrderedDict(),
    )


def _make_run(transactions=None):
    """Create a minimal ImportRun for testing."""
    import datetime
    return ImportRun(
        run_id=datetime.datetime.now().strftime('%Y%m%d-%H%M%S'),
        institution='prosperity',
        account_id='YMaximum-x0697',
        csv_path='import/test.csv',
        rules_path='rules/prosperity-checking-x0697.rules',
        journal_path='main.journal',
        ledger_account='assets:bank:prosperity:YMaximum-x0697',
        transactions=transactions or [],
    )


def _make_rules(*rule_defs, default_account='expenses:uncategorized'):
    """Build a ParsedRulesFile from (patterns, account, tier) tuples."""
    rules = []
    for patterns, account, tier in rule_defs:
        if isinstance(patterns, str):
            patterns = [patterns]
        rules.append(PRuleBlock(
            patterns=patterns,
            account=account,
            confidence_tier=tier,
        ))
    return ParsedRulesFile(
        path='rules/test.rules',
        rules=rules,
        default_account=default_account,
    )


# ── ParseLlmConfidenceResponse ────────────────────────────────────


class TestParseLlmConfidenceResponse:
    def test_valid_json_with_confidence(self):
        text = json.dumps([
            {"account": "expenses:food:grocery", "confidence": 0.92},
            {"account": "expenses:shopping:online", "confidence": 0.75},
        ])
        result = _parse_llm_confidence_response(text, 2)
        assert result[0] == {"account": "expenses:food:grocery",
                              "confidence": 0.92}
        assert result[1] == {"account": "expenses:shopping:online",
                              "confidence": 0.75}

    def test_plain_string_array_fallback(self):
        text = '["expenses:food:grocery", "expenses:shopping:online"]'
        result = _parse_llm_confidence_response(text, 2)
        assert result[0] == {"account": "expenses:food:grocery",
                              "confidence": 0.5}
        assert result[1] == {"account": "expenses:shopping:online",
                              "confidence": 0.5}

    def test_pads_short_results(self):
        text = json.dumps([
            {"account": "expenses:food", "confidence": 0.9},
        ])
        result = _parse_llm_confidence_response(text, 3)
        assert len(result) == 3
        assert result[0]["account"] == "expenses:food"
        assert result[1] == {"account": "", "confidence": 0.0}
        assert result[2] == {"account": "", "confidence": 0.0}

    def test_truncates_long_results(self):
        text = json.dumps([
            {"account": f"expenses:cat{i}", "confidence": 0.8}
            for i in range(5)
        ])
        result = _parse_llm_confidence_response(text, 2)
        assert len(result) == 2

    def test_clamps_confidence_range(self):
        text = json.dumps([
            {"account": "expenses:food", "confidence": 1.5},
            {"account": "expenses:shop", "confidence": -0.3},
        ])
        result = _parse_llm_confidence_response(text, 2)
        assert result[0]["confidence"] == 1.0
        assert result[1]["confidence"] == 0.0

    def test_empty_response(self):
        result = _parse_llm_confidence_response("", 2)
        assert len(result) == 2
        assert all(r["account"] == "" for r in result)

    def test_invalid_json_falls_back_to_line_parsing(self):
        text = "1. expenses:food:grocery\n2. expenses:shopping:online"
        result = _parse_llm_confidence_response(text, 2)
        assert result[0]["account"] == "expenses:food:grocery"
        assert result[0]["confidence"] == 0.5
        assert result[1]["account"] == "expenses:shopping:online"

    def test_mixed_dict_and_string_items(self):
        text = json.dumps([
            {"account": "expenses:food", "confidence": 0.9},
            "expenses:gas",
        ])
        result = _parse_llm_confidence_response(text, 2)
        assert result[0] == {"account": "expenses:food", "confidence": 0.9}
        assert result[1] == {"account": "expenses:gas", "confidence": 0.5}

    def test_missing_confidence_key(self):
        text = json.dumps([{"account": "expenses:food"}])
        result = _parse_llm_confidence_response(text, 1)
        assert result[0]["confidence"] == 0.0

    def test_non_numeric_confidence(self):
        text = json.dumps([{"account": "expenses:food", "confidence": "high"}])
        result = _parse_llm_confidence_response(text, 1)
        assert result[0]["confidence"] == 0.0


# ── classify_transactions — Rules matching ────────────────────────


class TestClassifyRules:
    def test_high_confidence_rule(self):
        txn = _make_txn(desc='Debit Card - Sig Walmart')
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food:grocery', 'HIGH'))

        classify_transactions(run, rules)

        assert txn.account == 'expenses:food:grocery'
        assert txn.confidence == Confidence.RULE_EXACT
        assert txn.confidence_score == 0.95
        assert txn.matched_rule == 'walmart'

    def test_medium_confidence_rule(self):
        txn = _make_txn(desc='Debit Card - Sig Walmart')
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food:grocery', 'MEDIUM'))

        classify_transactions(run, rules)

        assert txn.confidence == Confidence.RULE_FUZZY
        assert txn.confidence_score == 0.80

    def test_low_confidence_rule(self):
        txn = _make_txn(desc='Debit Card - Sig Walmart')
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food:grocery', 'LOW'))

        classify_transactions(run, rules)

        assert txn.confidence == Confidence.RULE_FUZZY
        assert txn.confidence_score == 0.80

    def test_no_tier_defaults_to_fuzzy(self):
        txn = _make_txn(desc='Debit Card - Sig Walmart')
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food:grocery', ''))

        classify_transactions(run, rules)

        assert txn.confidence == Confidence.RULE_FUZZY
        assert txn.confidence_score == 0.80

    def test_first_matching_rule_wins(self):
        txn = _make_txn(desc='Walmart Grocery')
        run = _make_run([txn])
        rules = _make_rules(
            ('walmart', 'expenses:food:grocery', 'HIGH'),
            ('grocery', 'expenses:food:dining', 'MEDIUM'),
        )

        classify_transactions(run, rules)

        assert txn.account == 'expenses:food:grocery'

    def test_no_rules_match_leaves_unmatched(self):
        txn = _make_txn(desc='Unknown Merchant XYZ')
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food', 'HIGH'))

        classify_transactions(run, rules)

        assert txn.confidence == Confidence.UNMATCHED
        assert txn.account == 'expenses:uncategorized'
        assert txn.confidence_score == 0.0

    def test_custom_default_account(self):
        txn = _make_txn(desc='Unknown Merchant XYZ')
        run = _make_run([txn])
        rules = _make_rules(
            ('walmart', 'expenses:food', 'HIGH'),
            default_account='expenses:misc',
        )

        classify_transactions(run, rules)

        assert txn.account == 'expenses:misc'

    def test_multiple_transactions(self):
        txns = [
            _make_txn(row_number=1, desc='Walmart Purchase'),
            _make_txn(row_number=2, desc='Shell Gas Station'),
            _make_txn(row_number=3, desc='Unknown Store'),
        ]
        run = _make_run(txns)
        rules = _make_rules(
            ('walmart', 'expenses:food:grocery', 'HIGH'),
            ('shell', 'expenses:transportation:fuel', 'MEDIUM'),
        )

        classify_transactions(run, rules)

        assert txns[0].confidence == Confidence.RULE_EXACT
        assert txns[1].confidence == Confidence.RULE_FUZZY
        assert txns[2].confidence == Confidence.UNMATCHED

    def test_stages_completed_updated(self):
        run = _make_run([_make_txn()])
        rules = _make_rules(('walmart', 'expenses:food', 'HIGH'))

        classify_transactions(run, rules)

        assert 'classify' in run.stages_completed

    def test_stages_completed_not_duplicated(self):
        run = _make_run([_make_txn()])
        run.stages_completed.append('classify')
        rules = _make_rules(('walmart', 'expenses:food', 'HIGH'))

        classify_transactions(run, rules)

        assert run.stages_completed.count('classify') == 1

    def test_empty_transactions(self):
        run = _make_run([])
        rules = _make_rules(('walmart', 'expenses:food', 'HIGH'))

        classify_transactions(run, rules)

        assert 'classify' in run.stages_completed

    def test_uses_raw_description(self):
        txn = TransactionRecord(
            row_number=1,
            date='2026-03-01',
            raw_description='Debit Card - Sig Walmart BENTONVILLE',
            description='Walmart',
            amount=Decimal('-45.23'),
            raw=OrderedDict(),
        )
        run = _make_run([txn])
        rules = _make_rules(('bentonville', 'expenses:food', 'HIGH'))

        classify_transactions(run, rules)

        assert txn.account == 'expenses:food'

    def test_falls_back_to_description_when_no_raw(self):
        txn = TransactionRecord(
            row_number=1,
            date='2026-03-01',
            raw_description='',
            description='Walmart Purchase',
            amount=Decimal('-45.23'),
            raw=OrderedDict(),
        )
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food', 'HIGH'))

        classify_transactions(run, rules)

        assert txn.account == 'expenses:food'


# ── classify_transactions — History matching ──────────────────────


class TestClassifyHistory:
    def test_history_match_sets_confidence(self):
        txn = _make_txn(desc='Debit Card - Sig Target Minneapolis')
        run = _make_run([txn])
        rules = _make_rules()

        fake_history = {'target': 'expenses:shopping:general'}

        with patch('hl.hl_classify._build_history_index',
                   return_value=fake_history):
            with patch('hl.hl_rules_gen.find_minimal_match',
                       return_value='Target'):
                classify_transactions(run, rules, journal_path='/fake.journal')

        assert txn.account == 'expenses:shopping:general'
        assert txn.confidence == Confidence.HISTORY
        assert txn.confidence_score == 0.70
        assert txn.matched_rule == 'history:Target'

    def test_history_skipped_without_journal_path(self):
        txn = _make_txn(desc='Target Purchase')
        run = _make_run([txn])
        rules = _make_rules()

        classify_transactions(run, rules, journal_path='')

        assert txn.confidence == Confidence.UNMATCHED

    def test_history_skips_already_matched(self):
        txn = _make_txn(desc='Walmart Purchase')
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food:grocery', 'HIGH'))

        fake_history = {'walmart': 'expenses:shopping:general'}

        with patch('hl.hl_classify._build_history_index',
                   return_value=fake_history):
            classify_transactions(run, rules, journal_path='/fake.journal')

        assert txn.account == 'expenses:food:grocery'
        assert txn.confidence == Confidence.RULE_EXACT


# ── classify_transactions — LLM matching ──────────────────────────


class TestClassifyLLM:
    def test_llm_high_confidence(self):
        txn = _make_txn(desc='Unknown Merchant ABC')
        run = _make_run([txn])
        rules = _make_rules()

        mock_results = [{'account': 'expenses:shopping:online',
                         'confidence': 0.92}]

        with patch('hl.hl_classify.query_llm_batch_with_confidence',
                   return_value=(mock_results, 1.5)):
            classify_transactions(
                run, rules,
                llm_enabled=True, llm_model='test-model',
                llm_api_url='http://localhost:11434',
            )

        assert txn.account == 'expenses:shopping:online'
        assert txn.confidence == Confidence.LLM_HIGH
        assert txn.confidence_score == 0.92

    def test_llm_low_confidence(self):
        txn = _make_txn(desc='Unknown Merchant ABC')
        run = _make_run([txn])
        rules = _make_rules()

        mock_results = [{'account': 'expenses:shopping:online',
                         'confidence': 0.60}]

        with patch('hl.hl_classify.query_llm_batch_with_confidence',
                   return_value=(mock_results, 1.5)):
            classify_transactions(
                run, rules,
                llm_enabled=True, llm_model='test-model',
                llm_api_url='http://localhost:11434',
            )

        assert txn.confidence == Confidence.LLM_LOW
        assert txn.confidence_score == 0.60

    def test_llm_empty_result_stays_unmatched(self):
        txn = _make_txn(desc='Unknown Merchant ABC')
        run = _make_run([txn])
        rules = _make_rules()

        mock_results = [{'account': '', 'confidence': 0.0}]

        with patch('hl.hl_classify.query_llm_batch_with_confidence',
                   return_value=(mock_results, 1.5)):
            classify_transactions(
                run, rules,
                llm_enabled=True, llm_model='test-model',
                llm_api_url='http://localhost:11434',
            )

        assert txn.confidence == Confidence.UNMATCHED
        assert txn.account == 'expenses:uncategorized'

    def test_llm_skipped_when_disabled(self):
        txn = _make_txn(desc='Unknown Merchant ABC')
        run = _make_run([txn])
        rules = _make_rules()

        with patch('hl.hl_classify.query_llm_batch_with_confidence') as mock:
            classify_transactions(run, rules, llm_enabled=False)

        mock.assert_not_called()

    def test_llm_skips_rule_matched(self):
        txn = _make_txn(desc='Walmart Purchase')
        run = _make_run([txn])
        rules = _make_rules(('walmart', 'expenses:food', 'HIGH'))

        with patch('hl.hl_classify.query_llm_batch_with_confidence') as mock:
            classify_transactions(
                run, rules,
                llm_enabled=True, llm_model='test-model',
                llm_api_url='http://localhost:11434',
            )

        mock.assert_not_called()
        assert txn.confidence == Confidence.RULE_EXACT

    def test_llm_batching(self):
        txns = [_make_txn(row_number=i, desc=f'Unknown {i}')
                for i in range(5)]
        run = _make_run(txns)
        rules = _make_rules()

        batch_results = [
            {'account': f'expenses:cat{i}', 'confidence': 0.88}
            for i in range(3)
        ]
        batch_results2 = [
            {'account': f'expenses:cat{i}', 'confidence': 0.88}
            for i in range(3, 5)
        ]

        call_count = [0]
        def mock_llm(descs, accts, model, api_url, timeout, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                return batch_results, 1.0
            return batch_results2, 1.0

        with patch('hl.hl_classify.query_llm_batch_with_confidence',
                   side_effect=mock_llm):
            classify_transactions(
                run, rules,
                llm_enabled=True, llm_model='test-model',
                llm_api_url='http://localhost:11434',
                llm_batch_size=3,
            )

        assert call_count[0] == 2
        assert all(t.confidence == Confidence.LLM_HIGH for t in txns)

    def test_llm_sets_matched_rule(self):
        txn = _make_txn(desc='Unknown Merchant ABC')
        run = _make_run([txn])
        rules = _make_rules()

        mock_results = [{'account': 'expenses:shopping', 'confidence': 0.9}]

        with patch('hl.hl_classify.query_llm_batch_with_confidence',
                   return_value=(mock_results, 1.5)):
            classify_transactions(
                run, rules,
                llm_enabled=True, llm_model='qwen2.5:3b',
                llm_api_url='http://localhost:11434',
            )

        assert txn.matched_rule == 'llm:qwen2.5:3b'


# ── classify_transactions — Full cascade ──────────────────────────


class TestClassifyCascade:
    def test_full_cascade_rules_then_history_then_llm(self):
        txns = [
            _make_txn(row_number=1, desc='Walmart Purchase'),
            _make_txn(row_number=2, desc='Target Minneapolis'),
            _make_txn(row_number=3, desc='Unknown Merchant XYZ'),
        ]
        run = _make_run(txns)
        rules = _make_rules(('walmart', 'expenses:food:grocery', 'HIGH'))

        fake_history = {'target': 'expenses:shopping:general'}

        mock_llm_results = [
            {'account': 'expenses:entertainment', 'confidence': 0.88}
        ]

        with patch('hl.hl_classify._build_history_index',
                   return_value=fake_history):
            with patch('hl.hl_rules_gen.find_minimal_match',
                       side_effect=lambda d: 'Target' if 'target' in d.lower() else ''):
                with patch('hl.hl_classify.query_llm_batch_with_confidence',
                           return_value=(mock_llm_results, 1.0)):
                    classify_transactions(
                        run, rules,
                        llm_enabled=True, llm_model='test',
                        llm_api_url='http://localhost:11434',
                        journal_path='/fake.journal',
                    )

        assert txns[0].confidence == Confidence.RULE_EXACT
        assert txns[0].account == 'expenses:food:grocery'

        assert txns[1].confidence == Confidence.HISTORY
        assert txns[1].account == 'expenses:shopping:general'

        assert txns[2].confidence == Confidence.LLM_HIGH
        assert txns[2].account == 'expenses:entertainment'

    def test_returns_run(self):
        run = _make_run([_make_txn()])
        rules = _make_rules(('walmart', 'expenses:food', 'HIGH'))

        result = classify_transactions(run, rules)

        assert result is run


# ── _build_history_index ──────────────────────────────────────────


class TestBuildHistoryIndex:
    def test_builds_index_from_mappings(self):
        mappings = [
            ('Debit Card Walmart', 'expenses:food:grocery', 5),
            ('Debit Card Walmart', 'expenses:shopping', 2),
            ('Shell Gas', 'expenses:transportation:fuel', 3),
        ]

        with patch('hl.hl_rules_gen.extract_mappings',
                   return_value=mappings):
            with patch('hl.hl_rules_gen.find_minimal_match',
                       side_effect=lambda d: 'Walmart' if 'walmart' in d.lower()
                       else 'Shell' if 'shell' in d.lower() else ''):
                result = _build_history_index('/fake.journal')

        assert result['walmart'] == 'expenses:food:grocery'
        assert result['shell'] == 'expenses:transportation:fuel'

    def test_empty_when_extract_fails(self):
        with patch('hl.hl_rules_gen.extract_mappings',
                   side_effect=SystemExit(1)):
            result = _build_history_index('/fake.journal')

        assert result == {}

    def test_empty_when_no_mappings(self):
        with patch('hl.hl_rules_gen.extract_mappings', return_value=[]):
            result = _build_history_index('/fake.journal')

        assert result == {}

    def test_prefers_most_frequent_account(self):
        mappings = [
            ('Target Purchase', 'expenses:food', 1),
            ('Target Purchase', 'expenses:shopping', 10),
        ]

        with patch('hl.hl_rules_gen.extract_mappings',
                   return_value=mappings):
            with patch('hl.hl_rules_gen.find_minimal_match',
                       return_value='Target'):
                result = _build_history_index('/fake.journal')

        assert result['target'] == 'expenses:shopping'


# ── LLM URL safety tests ────────────────────────────────────────────


class TestLlmUrlSafety:
    """Verify that bad/empty LLM URLs don't crash the pipeline."""

    def test_query_llm_batch_empty_url_returns_empty(self):
        results, elapsed = query_llm_batch(
            ['Walmart purchase'], ['expenses:food'], 'qwen2.5:3b', '', 5,
        )
        assert results == ['']
        assert elapsed >= 0

    def test_query_llm_batch_bad_url_returns_empty(self):
        results, elapsed = query_llm_batch(
            ['Walmart purchase'], ['expenses:food'], 'qwen2.5:3b',
            'not-a-url', 5,
        )
        assert results == ['']
        assert elapsed >= 0

    def test_query_llm_batch_with_confidence_empty_url(self):
        results, elapsed = query_llm_batch_with_confidence(
            ['Walmart purchase'], ['expenses:food'], 'qwen2.5:3b', '', 5,
        )
        assert len(results) == 1
        assert results[0]['account'] == ''
        assert results[0]['confidence'] == 0.0

    def test_query_llm_batch_with_confidence_bad_url(self):
        results, elapsed = query_llm_batch_with_confidence(
            ['Walmart purchase'], ['expenses:food'], 'qwen2.5:3b',
            'not-a-url', 5,
        )
        assert len(results) == 1
        assert results[0]['account'] == ''

    def test_default_ollama_url_constant(self):
        assert _DEFAULT_OLLAMA_URL == 'http://localhost:11434'

    def test_classify_transactions_default_url_no_crash(self):
        run = ImportRun(
            run_id='test', institution='test', account_id='',
            csv_path='test.csv', rules_path='test.rules',
            journal_path='', ledger_account='assets:bank:checking',
        )
        run.transactions = [
            TransactionRecord(
                row_number=1, date='2026-01-01',
                raw_description='Walmart', description='Walmart',
                amount=Decimal('-50.00'), raw=OrderedDict(),
                account='expenses:uncategorized',
            ),
        ]
        rules = ParsedRulesFile([], [], [], {})
        with patch('hl.hl_classify.query_llm_batch_with_confidence',
                   return_value=([{'account': 'expenses:food',
                                   'confidence': 0.9}], 1.0)):
            classify_transactions(
                run, rules, llm_enabled=True,
            )
        assert run.transactions[0].account == 'expenses:food'

    def test_pipeline_config_has_llm_defaults(self):
        from hl.hl_import_pipeline import PipelineConfig
        cfg = PipelineConfig()
        assert cfg.llm_api_url == 'http://localhost:11434'
        assert cfg.llm_model == ''
        assert cfg.llm_batch_size == 15
        assert cfg.llm_timeout == 120

    def test_cascade_config_has_llm_default_url(self):
        from hl.hl_import_categorize import CascadeConfig
        cfg = CascadeConfig()
        assert cfg.llm_api_url == 'http://localhost:11434'
