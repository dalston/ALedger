"""Tests for hl.hl_import_categorize — categorization cascade."""
from __future__ import annotations

import dataclasses
import textwrap
from collections import OrderedDict
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_import_categorize import (
    CascadeConfig,
    CascadeResult,
    CsvTransactionCategorizable,
    SOURCE_LABELS,
    TransactionRecordCategorizable,
    categorize_cascade,
    categorize_single,
    load_category_aliases,
)


# ── Fake transaction classes ──────────────────────────────────────────


@dataclasses.dataclass
class FakeCsvTransaction:
    """Minimal stand-in for CsvTransaction."""
    description: str = ''
    payee: str = ''
    notes: str = ''
    category: str = ''
    csv_category: str = ''
    rule_category: str = ''
    llm_category: str = ''
    category_source: str = ''


@dataclasses.dataclass
class FakeTransactionRecord:
    """Minimal stand-in for TransactionRecord."""
    raw_description: str = ''
    description: str = ''
    account: str = ''
    category_source: str = ''
    confidence: Any = None
    confidence_score: float = 0.0
    matched_rule: str = ''


class FakeRule:
    """Minimal rule mock for categorize_single tests."""
    def __init__(self, pattern, account, tier='HIGH'):
        self.patterns = [pattern]
        self.account = account
        self.confidence_tier = tier

    def matches(self, text):
        return any(p.lower() in text.lower() for p in self.patterns)


# ── SOURCE_LABELS ────────────────────────────────────────────────────


class TestSourceLabels:
    def test_known_sources(self):
        assert SOURCE_LABELS['csv'] == 'csv'
        assert SOURCE_LABELS['rule'] == 'rule'
        assert SOURCE_LABELS['history'] == 'hist'
        assert SOURCE_LABELS['llm'] == 'llm'
        assert SOURCE_LABELS['manual'] == 'man'

    def test_empty_source(self):
        assert SOURCE_LABELS[''] == '--'

    def test_all_values_are_strings(self):
        for k, v in SOURCE_LABELS.items():
            assert isinstance(v, str)


# ── load_category_aliases ────────────────────────────────────────────


class TestLoadCategoryAliases:
    def test_valid_yaml(self, tmp_path):
        p = tmp_path / 'aliases.yaml'
        p.write_text(textwrap.dedent("""\
            Groceries: expenses:food:grocery
            Dining Out: expenses:food:dining
            Gas: expenses:transportation:fuel
        """))
        aliases = load_category_aliases(str(p))
        assert aliases['groceries'] == 'expenses:food:grocery'
        assert aliases['dining out'] == 'expenses:food:dining'
        assert aliases['gas'] == 'expenses:transportation:fuel'

    def test_keys_lowercased(self, tmp_path):
        p = tmp_path / 'aliases.yaml'
        p.write_text('GROCERIES: expenses:food:grocery\n')
        aliases = load_category_aliases(str(p))
        assert 'groceries' in aliases
        assert 'GROCERIES' not in aliases

    def test_nonexistent_path(self, tmp_path):
        aliases = load_category_aliases(str(tmp_path / 'nope.yaml'))
        assert aliases == {}

    def test_empty_file(self, tmp_path):
        p = tmp_path / 'empty.yaml'
        p.write_text('')
        aliases = load_category_aliases(str(p))
        assert aliases == {}

    def test_non_dict_yaml(self, tmp_path):
        p = tmp_path / 'list.yaml'
        p.write_text('- item1\n- item2\n')
        aliases = load_category_aliases(str(p))
        assert aliases == {}

    def test_whitespace_stripped(self, tmp_path):
        p = tmp_path / 'aliases.yaml'
        p.write_text('  Groceries  :   expenses:food:grocery  \n')
        aliases = load_category_aliases(str(p))
        assert aliases['groceries'] == 'expenses:food:grocery'


# ── CascadeResult ────────────────────────────────────────────────────


class TestCascadeResult:
    def test_uncategorized_count(self):
        cr = CascadeResult(total=10, by_source={'rule': 5, '': 3, 'csv': 2})
        assert cr.uncategorized == 3

    def test_uncategorized_zero(self):
        cr = CascadeResult(total=5, by_source={'rule': 5})
        assert cr.uncategorized == 0

    def test_summary_format(self):
        cr = CascadeResult(
            total=10, by_source={'csv': 3, 'rule': 5, '': 2},
        )
        s = cr.summary()
        assert '10 transactions' in s
        assert 'csv=3' in s
        assert 'rule=5' in s

    def test_summary_empty(self):
        cr = CascadeResult()
        assert '0 transactions' in cr.summary()


# ── CsvTransactionCategorizable adapter ──────────────────────────────


class TestCsvTransactionCategorizable:
    def test_description_text(self):
        txn = FakeCsvTransaction(
            description='Walmart', payee='merchant', notes='card',
        )
        adapter = CsvTransactionCategorizable(txn)
        assert 'Walmart' in adapter.description_text
        assert 'merchant' in adapter.description_text
        assert 'card' in adapter.description_text

    def test_current_category(self):
        txn = FakeCsvTransaction(rule_category='expenses:food:grocery')
        adapter = CsvTransactionCategorizable(txn)
        assert adapter.current_category == ''

    def test_current_source(self):
        txn = FakeCsvTransaction(category_source='rule')
        adapter = CsvTransactionCategorizable(txn)
        assert adapter.current_source == 'rule'

    def test_set_category_csv(self):
        txn = FakeCsvTransaction()
        adapter = CsvTransactionCategorizable(txn)
        adapter.set_category('expenses:food:grocery', 'csv')
        assert txn.csv_category == 'expenses:food:grocery'
        assert txn.category_source == 'csv'

    def test_set_category_rule(self):
        txn = FakeCsvTransaction()
        adapter = CsvTransactionCategorizable(txn)
        adapter.set_category('expenses:food:dining', 'rule')
        assert txn.rule_category == 'expenses:food:dining'
        assert txn.category_source == 'rule'

    def test_set_category_llm(self):
        txn = FakeCsvTransaction()
        adapter = CsvTransactionCategorizable(txn)
        adapter.set_category('expenses:shopping', 'llm')
        assert txn.llm_category == 'expenses:shopping'
        assert txn.category_source == 'llm'


# ── TransactionRecordCategorizable adapter ───────────────────────────


class TestTransactionRecordCategorizable:
    def test_description_text_raw(self):
        txn = FakeTransactionRecord(
            raw_description='Walmart BENTONVILLE', description='Walmart',
        )
        adapter = TransactionRecordCategorizable(txn)
        assert adapter.description_text == 'Walmart BENTONVILLE'

    def test_description_text_fallback(self):
        txn = FakeTransactionRecord(
            raw_description='', description='Walmart',
        )
        adapter = TransactionRecordCategorizable(txn)
        assert adapter.description_text == 'Walmart'

    def test_current_category(self):
        txn = FakeTransactionRecord(account='expenses:food:grocery')
        adapter = TransactionRecordCategorizable(txn)
        assert adapter.current_category == 'expenses:food:grocery'

    def test_set_category(self):
        txn = FakeTransactionRecord()
        adapter = TransactionRecordCategorizable(txn)
        adapter.set_category('expenses:food:grocery', 'rule')
        assert txn.account == 'expenses:food:grocery'
        assert txn.category_source == 'rule'

    def test_set_category_with_kwargs(self):
        txn = FakeTransactionRecord()
        adapter = TransactionRecordCategorizable(txn)
        adapter.set_category(
            'expenses:food', 'rule',
            confidence='RULE_EXACT',
            confidence_score=0.95,
            matched_rule='Walmart',
        )
        assert txn.confidence == 'RULE_EXACT'
        assert txn.confidence_score == 0.95
        assert txn.matched_rule == 'Walmart'


# ── categorize_single ────────────────────────────────────────────────


class TestCategorizeSingle:
    def test_already_categorized(self):
        txn = FakeTransactionRecord(
            account='expenses:food:grocery', category_source='rule',
        )
        adapter = TransactionRecordCategorizable(txn)
        config = CascadeConfig()
        source = categorize_single(adapter, config)
        assert source == 'rule'

    def test_csv_category_with_alias(self):
        txn = FakeCsvTransaction(
            description='Walmart',
            csv_category='groceries',
            category_source='csv',
        )
        adapter = CsvTransactionCategorizable(txn)
        config = CascadeConfig(
            category_aliases={'groceries': 'expenses:food:grocery'},
        )
        source = categorize_single(adapter, config)
        assert source == 'csv'
        assert txn.csv_category == 'expenses:food:grocery'

    def test_csv_category_no_alias(self):
        txn = FakeCsvTransaction(
            description='Walmart',
            csv_category='groceries',
            category_source='csv',
        )
        adapter = CsvTransactionCategorizable(txn)
        config = CascadeConfig()
        source = categorize_single(adapter, config)
        assert source == 'csv'

    def test_rule_match(self):
        txn = FakeTransactionRecord(
            raw_description='Debit Card - Walmart BENTONVILLE',
        )
        adapter = TransactionRecordCategorizable(txn)
        rule = FakeRule('Walmart', 'expenses:food:grocery', tier='HIGH')
        config = CascadeConfig(rules=[rule])
        source = categorize_single(adapter, config)
        assert source == 'rule'
        assert txn.account == 'expenses:food:grocery'

    def test_rule_no_match(self):
        txn = FakeTransactionRecord(
            raw_description='Debit Card - Target',
        )
        adapter = TransactionRecordCategorizable(txn)
        rule = FakeRule('Walmart', 'expenses:food:grocery')
        config = CascadeConfig(rules=[rule])
        source = categorize_single(adapter, config)
        assert source == ''

    def test_no_rules_no_history(self):
        txn = FakeTransactionRecord(raw_description='Unknown Merchant')
        adapter = TransactionRecordCategorizable(txn)
        config = CascadeConfig()
        source = categorize_single(adapter, config)
        assert source == ''


# ── categorize_cascade ───────────────────────────────────────────────


class TestCategorizeCascade:
    def test_empty_list(self):
        result = categorize_cascade([], CascadeConfig())
        assert result.total == 0
        assert result.by_source == {}

    def test_all_rule_matched(self):
        txns = [
            FakeTransactionRecord(raw_description='Walmart Store'),
            FakeTransactionRecord(raw_description='Walmart Online'),
        ]
        rule = FakeRule('Walmart', 'expenses:food:grocery')
        config = CascadeConfig(rules=[rule])
        result = categorize_cascade(
            txns, config,
            adapter_cls=TransactionRecordCategorizable,
        )
        assert result.total == 2
        assert result.by_source.get('rule') == 2

    def test_mixed_results(self):
        txns = [
            FakeTransactionRecord(raw_description='Walmart Store'),
            FakeTransactionRecord(raw_description='Unknown Place'),
        ]
        rule = FakeRule('Walmart', 'expenses:food:grocery')
        config = CascadeConfig(rules=[rule])
        result = categorize_cascade(
            txns, config,
            adapter_cls=TransactionRecordCategorizable,
        )
        assert result.total == 2
        assert result.by_source.get('rule') == 1
        assert result.by_source.get('', 0) == 1

    def test_fallback_sets_default_account(self):
        txns = [
            FakeTransactionRecord(raw_description='Unknown'),
        ]
        config = CascadeConfig(
            default_account='expenses:uncategorized',
        )
        result = categorize_cascade(
            txns, config,
            adapter_cls=TransactionRecordCategorizable,
        )
        assert txns[0].account == 'expenses:uncategorized'
        assert result.uncategorized == 1

    def test_auto_detect_adapter_transaction_record(self):
        txns = [FakeTransactionRecord(raw_description='Test')]
        config = CascadeConfig()
        result = categorize_cascade(txns, config)
        assert result.total == 1

    def test_auto_detect_adapter_csv_transaction(self):
        txns = [FakeCsvTransaction(
            description='Test', rule_category='expenses:food',
        )]
        config = CascadeConfig()
        result = categorize_cascade(txns, config)
        assert result.total == 1

    def test_pre_categorized_respected(self):
        txns = [
            FakeTransactionRecord(
                raw_description='Walmart',
                account='expenses:food:grocery',
                category_source='csv',
            ),
        ]
        config = CascadeConfig(
            rules=[FakeRule('Walmart', 'expenses:shopping:online')],
        )
        result = categorize_cascade(
            txns, config,
            adapter_cls=TransactionRecordCategorizable,
        )
        assert result.by_source.get('csv') == 1
        assert txns[0].account == 'expenses:food:grocery'


# ── Tier-priority ordering ───────────────────────────────────────────


class TestTierOrdering:
    """HIGH-tier rules must win over MEDIUM/LOW even when later in list."""

    def test_high_beats_low_when_listed_after(self):
        # Rules deliberately authored out of order: LOW first, HIGH last.
        low = FakeRule('walmart', 'expenses:misc', tier='LOW')
        high = FakeRule('walmart', 'expenses:food:grocery', tier='HIGH')
        config = CascadeConfig(rules=[low, high])
        txn = FakeCsvTransaction(description='Walmart Supercenter')
        adapted = CsvTransactionCategorizable(txn)
        source = categorize_single(adapted, config)
        assert source == 'rule'
        assert txn.rule_category == 'expenses:food:grocery'

    def test_medium_beats_low(self):
        low = FakeRule('amazon', 'expenses:shopping:misc', tier='LOW')
        med = FakeRule('amazon', 'expenses:shopping:online', tier='MEDIUM')
        config = CascadeConfig(rules=[low, med])
        txn = FakeCsvTransaction(description='AMAZON.COM*RT4Y')
        adapted = CsvTransactionCategorizable(txn)
        categorize_single(adapted, config)
        assert txn.rule_category == 'expenses:shopping:online'


# ── CsvTransaction adapter: embed/history sources ───────────────────


class TestEmbedHistorySetCategory:
    """``set_category`` must store account for embed/history sources so
    the fallback pass does not overwrite to ``expenses:uncategorized``.
    """

    def test_embed_writes_to_rule_category(self):
        txn = FakeCsvTransaction(description='unknown merchant')
        adapted = CsvTransactionCategorizable(txn)
        adapted.set_category('expenses:food:dining', 'embed')
        assert txn.category_source == 'embed'
        assert txn.rule_category == 'expenses:food:dining'

    def test_history_writes_to_rule_category(self):
        txn = FakeCsvTransaction(description='unknown merchant')
        adapted = CsvTransactionCategorizable(txn)
        adapted.set_category('expenses:food:coffee', 'history')
        assert txn.category_source == 'history'
        assert txn.rule_category == 'expenses:food:coffee'
