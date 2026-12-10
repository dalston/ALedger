"""Tests for hl.hl_recategorize — journal recategorization engine."""
from __future__ import annotations

import textwrap
from collections import Counter
from decimal import Decimal

import pytest

from hl.hl_recategorize import (
    Posting,
    Transaction,
    CategorizationRule,
    CategoryChange,
    Stats,
    parse_journal,
    parse_rules,
    _has_regex_chars,
    match_description,
    compute_changes,
    apply_changes,
    _rewrite_posting_line,
    compute_stats,
    validate_args,
    _build_parser,
)


# ── Posting ────────────────────────────────────────────────────────


class TestPosting:
    def test_amount_parses_dollar(self):
        p = Posting(account="expenses:food", amount_raw="$90.41", line_number=1)
        assert p.amount == Decimal("90.41")

    def test_amount_parses_negative(self):
        p = Posting(account="assets:bank", amount_raw="$-90.41", line_number=1)
        assert p.amount == Decimal("-90.41")

    def test_amount_parses_comma(self):
        p = Posting(account="expenses:rent", amount_raw="$1,200.00", line_number=1)
        assert p.amount == Decimal("1200.00")

    def test_amount_invalid_returns_zero(self):
        p = Posting(account="expenses:food", amount_raw="bad", line_number=1)
        assert p.amount == Decimal("0")

    def test_amount_empty_returns_zero(self):
        p = Posting(account="expenses:food", amount_raw="", line_number=1)
        assert p.amount == Decimal("0")


# ── Transaction ────────────────────────────────────────────────────


class TestTransaction:
    def _make_txn(self):
        return Transaction(
            date="2026-01-15",
            description="Walmart",
            postings=[
                Posting(account="assets:bank:checking", amount_raw="$-50.00", line_number=2),
                Posting(account="expenses:food:grocery", amount_raw="$50.00", line_number=3),
            ],
            header_line=1,
        )

    def test_categorizable_postings_excludes_balance_sheet(self):
        txn = self._make_txn()
        assert len(txn.categorizable_postings) == 1
        assert txn.categorizable_postings[0].account == "expenses:food:grocery"

    def test_total_amount(self):
        txn = self._make_txn()
        assert txn.total_amount == Decimal("50.00")

    def test_total_amount_no_categorizable_postings(self):
        txn = Transaction(
            date="2026-01-15",
            description="Transfer",
            postings=[
                Posting(account="assets:bank:a", amount_raw="$-100", line_number=2),
                Posting(account="assets:bank:b", amount_raw="$100", line_number=3),
            ],
        )
        assert txn.total_amount == Decimal("0")

    def test_categorizable_postings_includes_income(self):
        txn = Transaction(
            date="2026-01-15",
            description="Payroll",
            postings=[
                Posting(account="assets:bank:checking", amount_raw="$2000", line_number=2),
                Posting(account="income:salary", amount_raw="$-2000", line_number=3),
            ],
        )
        assert len(txn.categorizable_postings) == 1
        assert txn.categorizable_postings[0].account == "income:salary"

    def test_categorizable_postings_includes_transfers(self):
        txn = Transaction(
            date="2026-01-15",
            description="Zelle",
            postings=[
                Posting(account="assets:bank:checking", amount_raw="$-50", line_number=2),
                Posting(account="transfers:zelle", amount_raw="$50", line_number=3),
            ],
        )
        assert len(txn.categorizable_postings) == 1
        assert txn.categorizable_postings[0].account == "transfers:zelle"


# ── CategorizationRule ────────────────────────────────────────────


class TestCategorizationRule:
    def test_plain_match_case_insensitive(self):
        rule = CategorizationRule(patterns=["walmart"], account="expenses:food", line_number=1)
        assert rule.matches("Debit Card WALMART Supercenter") is True

    def test_plain_no_match(self):
        rule = CategorizationRule(patterns=["target"], account="expenses:food", line_number=1)
        assert rule.matches("Walmart Supercenter") is False

    def test_regex_match(self):
        rule = CategorizationRule(
            patterns=["wal.*mart"], account="expenses:food", line_number=1, is_regex=True,
        )
        assert rule.matches("Debit Card Walmart Store") is True

    def test_regex_bad_pattern_falls_back_to_substring(self):
        rule = CategorizationRule(
            patterns=["wal[mart"], account="expenses:food", line_number=1, is_regex=True,
        )
        assert rule.matches("has wal[mart in it") is True


# ── _has_regex_chars ──────────────────────────────────────────────


class TestHasRegexChars:
    def test_plain_text(self):
        assert _has_regex_chars("walmart") is False

    def test_with_backslash(self):
        assert _has_regex_chars("wal\\d+") is True

    def test_with_star(self):
        assert _has_regex_chars("wal.*mart") is True

    def test_with_brackets(self):
        assert _has_regex_chars("[Ww]almart") is True


# ── parse_journal ─────────────────────────────────────────────────


class TestParseJournal:
    def test_basic_parse(self, tmp_path):
        journal = tmp_path / "test.journal"
        journal.write_text(
            "2026-01-15 Walmart\n"
            "    assets:bank:checking         $-50.00\n"
            "    expenses:food:grocery          $50.00\n"
            "\n"
            "2026-01-16 Target\n"
            "    assets:bank:checking         $-30.00\n"
            "    expenses:shopping:general      $30.00\n"
        )
        txns, lines = parse_journal(str(journal))
        assert len(txns) == 2
        assert txns[0].description == "Walmart"
        assert txns[1].description == "Target"
        assert len(txns[0].postings) == 2

    def test_transaction_with_status(self, tmp_path):
        journal = tmp_path / "test.journal"
        journal.write_text(
            "2026-01-15 * Cleared Purchase\n"
            "    assets:bank         $-10.00\n"
            "    expenses:misc        $10.00\n"
        )
        txns, _ = parse_journal(str(journal))
        assert txns[0].status == "*"
        assert txns[0].description == "Cleared Purchase"

    def test_transaction_with_code(self, tmp_path):
        journal = tmp_path / "test.journal"
        journal.write_text(
            "2026-01-15 (1234) Some Purchase\n"
            "    assets:bank         $-10.00\n"
            "    expenses:misc        $10.00\n"
        )
        txns, _ = parse_journal(str(journal))
        assert txns[0].code == "1234"

    def test_comments_preserved_in_raw_lines(self, tmp_path):
        journal = tmp_path / "test.journal"
        journal.write_text(
            "2026-01-15 Walmart\n"
            "    ; a comment\n"
            "    assets:bank         $-10.00\n"
            "    expenses:food        $10.00\n"
        )
        txns, _ = parse_journal(str(journal))
        assert len(txns) == 1
        assert any("; a comment" in l for l in txns[0].raw_lines)

    def test_eof_without_trailing_blank(self, tmp_path):
        journal = tmp_path / "test.journal"
        journal.write_text(
            "2026-01-15 Walmart\n"
            "    assets:bank         $-10.00\n"
            "    expenses:food        $10.00"
        )
        txns, _ = parse_journal(str(journal))
        assert len(txns) == 1


# ── parse_rules ───────────────────────────────────────────────────


class TestParseRules:
    def test_basic_rules(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        rules_file.write_text(
            "account2 expenses:uncategorized\n"
            "\n"
            "if walmart\n"
            "  account2 expenses:food:grocery\n"
            "\n"
            "if target\n"
            "  account2 expenses:shopping:general\n"
        )
        rules, default = parse_rules(str(rules_file))
        assert default == "expenses:uncategorized"
        assert len(rules) == 2
        assert rules[0].patterns[0] == "walmart"
        assert rules[0].account == "expenses:food:grocery"

    def test_multiline_if(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        rules_file.write_text(
            "if\n"
            "walmart\n"
            "wal-mart\n"
            "  account2 expenses:food:grocery\n"
        )
        rules, _ = parse_rules(str(rules_file))
        assert len(rules) == 1
        assert rules[0].patterns == ["walmart", "wal-mart"]
        assert rules[0].matches("walmart") is True
        assert rules[0].matches("wal-mart") is True

    def test_regex_detection(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        rules_file.write_text(
            "if wal.*mart\n"
            "  account2 expenses:food\n"
        )
        rules, _ = parse_rules(str(rules_file))
        assert rules[0].is_regex is True

    def test_skips_percent_prefixed_patterns(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        rules_file.write_text(
            "if %amount > 100\n"
            "  account2 expenses:large\n"
        )
        rules, _ = parse_rules(str(rules_file))
        assert len(rules) == 1
        assert rules[0].matches("some text") is False


# ── match_description ─────────────────────────────────────────────


class TestMatchDescription:
    def test_matches_first_rule(self):
        rules = [
            CategorizationRule(patterns=["walmart"], account="expenses:food", line_number=1),
            CategorizationRule(patterns=["target"], account="expenses:shopping", line_number=2),
        ]
        assert match_description("Walmart #1234", rules, "expenses:uncategorized") == "expenses:food"

    def test_returns_default_when_no_match(self):
        rules = [
            CategorizationRule(patterns=["walmart"], account="expenses:food", line_number=1),
        ]
        assert match_description("Costco", rules, "expenses:uncategorized") == "expenses:uncategorized"

    def test_empty_rules(self):
        assert match_description("anything", [], "expenses:uncategorized") == "expenses:uncategorized"

    def test_use_embeddings_off_returns_default(self, monkeypatch):
        # When the embeddings flag is off, embeddings must NOT be consulted
        # even if hl_embed is importable.  Rebuilds stay deterministic.
        import sys
        import types
        called = {"n": 0}

        def fake_suggest(desc):
            called["n"] += 1
            return "expenses:embedded"

        fake_mod = types.ModuleType("hl.hl_embed")
        fake_mod.suggest_account = fake_suggest
        monkeypatch.setitem(sys.modules, "hl.hl_embed", fake_mod)

        result = match_description("Costco", [], "expenses:uncategorized")
        assert result == "expenses:uncategorized"
        assert called["n"] == 0

    def test_use_embeddings_on_uses_suggestion(self, monkeypatch):
        import sys
        import types

        fake_mod = types.ModuleType("hl.hl_embed")
        fake_mod.suggest_account = lambda desc: "expenses:food:grocery"
        monkeypatch.setitem(sys.modules, "hl.hl_embed", fake_mod)

        result = match_description(
            "Costco", [], "expenses:uncategorized", use_embeddings=True,
        )
        assert result == "expenses:food:grocery"

    def test_use_embeddings_regex_wins(self, monkeypatch):
        import sys
        import types

        fake_mod = types.ModuleType("hl.hl_embed")
        fake_mod.suggest_account = lambda desc: "expenses:embedded"
        monkeypatch.setitem(sys.modules, "hl.hl_embed", fake_mod)

        rules = [
            CategorizationRule(
                patterns=["walmart"], account="expenses:food", line_number=1,
            ),
        ]
        result = match_description(
            "Walmart #1234", rules, "expenses:uncategorized",
            use_embeddings=True,
        )
        assert result == "expenses:food"

    def test_use_embeddings_none_falls_back_to_default(self, monkeypatch):
        import sys
        import types

        fake_mod = types.ModuleType("hl.hl_embed")
        fake_mod.suggest_account = lambda desc: None
        monkeypatch.setitem(sys.modules, "hl.hl_embed", fake_mod)

        result = match_description(
            "Costco", [], "expenses:uncategorized", use_embeddings=True,
        )
        assert result == "expenses:uncategorized"

    def test_use_embeddings_missing_module_falls_back(self, monkeypatch):
        import sys
        # Ensure any cached import is cleared and re-import fails.
        monkeypatch.setitem(sys.modules, "hl.hl_embed", None)
        result = match_description(
            "Costco", [], "expenses:uncategorized", use_embeddings=True,
        )
        assert result == "expenses:uncategorized"

    def test_use_embeddings_runtime_error_falls_back(self, monkeypatch):
        import sys
        import types

        def boom(desc):
            raise RuntimeError("model unavailable")

        fake_mod = types.ModuleType("hl.hl_embed")
        fake_mod.suggest_account = boom
        monkeypatch.setitem(sys.modules, "hl.hl_embed", fake_mod)

        result = match_description(
            "Costco", [], "expenses:uncategorized", use_embeddings=True,
        )
        assert result == "expenses:uncategorized"


# ── compute_changes ───────────────────────────────────────────────


class TestComputeChanges:
    def _make_txn(self, desc="Walmart", account="expenses:uncategorized", date="2026-01-15"):
        return Transaction(
            date=date,
            description=desc,
            postings=[
                Posting(account="assets:bank", amount_raw="$-50.00", line_number=1),
                Posting(account=account, amount_raw="$50.00", line_number=2),
            ],
        )

    def test_detects_change(self):
        txns = [self._make_txn()]
        rules = [CategorizationRule(patterns=["walmart"], account="expenses:food:grocery", line_number=1)]
        changes = compute_changes(txns, rules, "expenses:uncategorized")
        assert len(changes) == 1
        assert changes[0].new_account == "expenses:food:grocery"
        assert changes[0].old_account == "expenses:uncategorized"

    def test_no_change_when_already_correct(self):
        txns = [self._make_txn(account="expenses:food:grocery")]
        rules = [CategorizationRule(patterns=["walmart"], account="expenses:food:grocery", line_number=1)]
        changes = compute_changes(txns, rules, "expenses:uncategorized")
        assert len(changes) == 0

    def test_date_begin_filter(self):
        txns = [
            self._make_txn(date="2026-01-01"),
            self._make_txn(date="2026-02-01"),
        ]
        rules = [CategorizationRule(patterns=["walmart"], account="expenses:food", line_number=1)]
        changes = compute_changes(txns, rules, "expenses:uncategorized", date_begin="2026-02-01")
        assert len(changes) == 1

    def test_date_end_filter(self):
        txns = [
            self._make_txn(date="2026-01-01"),
            self._make_txn(date="2026-02-01"),
        ]
        rules = [CategorizationRule(patterns=["walmart"], account="expenses:food", line_number=1)]
        changes = compute_changes(txns, rules, "expenses:uncategorized", date_end="2026-02-01")
        assert len(changes) == 1

    def test_account_filter(self):
        txn = Transaction(
            date="2026-01-15",
            description="Walmart",
            postings=[
                Posting(account="assets:bank", amount_raw="$-80", line_number=1),
                Posting(account="expenses:food", amount_raw="$50", line_number=2),
                Posting(account="expenses:household", amount_raw="$30", line_number=3),
            ],
        )
        rules = [CategorizationRule(patterns=["walmart"], account="expenses:grocery", line_number=1)]
        changes = compute_changes([txn], rules, "expenses:uncategorized", account_filter="expenses:food")
        assert len(changes) == 1
        assert changes[0].old_account == "expenses:food"

    def test_income_postings_included(self):
        txn = Transaction(
            date="2026-01-15",
            description="Payroll Acme Corp",
            postings=[
                Posting(account="assets:bank", amount_raw="$2000", line_number=1),
                Posting(account="income:uncategorized", amount_raw="$-2000", line_number=2),
            ],
        )
        rules = [CategorizationRule(patterns=["acme"], account="income:salary", line_number=1)]
        changes = compute_changes([txn], rules, "expenses:uncategorized")
        assert len(changes) == 1
        assert changes[0].old_account == "income:uncategorized"
        assert changes[0].new_account == "income:salary"


# ── apply_changes ─────────────────────────────────────────────────


class TestApplyChanges:
    def test_rewrites_correct_line(self):
        lines = [
            "2026-01-15 Walmart\n",
            "    assets:bank:checking         $-50.00\n",
            "    expenses:uncategorized         $50.00\n",
            "\n",
        ]
        posting = Posting(account="expenses:uncategorized", amount_raw="$50.00", line_number=3)
        change = CategoryChange(
            transaction=Transaction(date="2026-01-15", description="Walmart"),
            posting=posting,
            old_account="expenses:uncategorized",
            new_account="expenses:food:grocery",
            amount=Decimal("50.00"),
        )
        result = apply_changes(lines, [change])
        assert "expenses:food:grocery" in result[2]
        assert "expenses:uncategorized" not in result[2]

    def test_preserves_non_changed_lines(self):
        lines = [
            "2026-01-15 Walmart\n",
            "    assets:bank         $-50.00\n",
            "    expenses:food        $50.00\n",
        ]
        result = apply_changes(lines, [])
        assert result == lines


# ── _rewrite_posting_line ─────────────────────────────────────────


class TestRewritePostingLine:
    def test_basic_rewrite(self):
        line = "    expenses:uncategorized         $50.00\n"
        result = _rewrite_posting_line(line, "expenses:uncategorized", "expenses:food:grocery")
        assert "expenses:food:grocery" in result
        assert "$50.00" in result

    def test_preserves_indent(self):
        line = "    expenses:uncategorized         $50.00\n"
        result = _rewrite_posting_line(line, "expenses:uncategorized", "expenses:food")
        assert result.startswith("    ")

    def test_no_match_returns_original(self):
        line = "    expenses:food         $50.00\n"
        result = _rewrite_posting_line(line, "expenses:shopping", "expenses:food")
        assert result == line


# ── compute_stats ─────────────────────────────────────────────────


class TestComputeStats:
    def _make_change(self, old="expenses:uncategorized", new="expenses:food", amount="50.00"):
        posting = Posting(account=old, amount_raw=f"${amount}", line_number=1)
        return CategoryChange(
            transaction=Transaction(date="2026-01-15", description="Test"),
            posting=posting,
            old_account=old,
            new_account=new,
            amount=Decimal(amount),
        )

    def test_basic_stats(self):
        txns = [Transaction(date="2026-01-15", description="T")]
        changes = [self._make_change()]
        stats = compute_stats(txns, changes, None, None, None)
        assert stats.total_transactions == 1
        assert stats.changes_count == 1
        assert stats.total_amount_moved == Decimal("50.00")

    def test_flow_counter(self):
        changes = [self._make_change(), self._make_change()]
        stats = compute_stats([], changes, None, None, None)
        assert stats.flow_counter[("expenses:uncategorized", "expenses:food")] == 2

    def test_category_delta(self):
        changes = [self._make_change()]
        stats = compute_stats([], changes, None, None, None)
        assert stats.category_delta["expenses:uncategorized"] == -1
        assert stats.category_delta["expenses:food"] == 1

    def test_date_filter_in_stats(self):
        txns = [
            Transaction(date="2026-01-01", description="A"),
            Transaction(date="2026-02-01", description="B"),
            Transaction(date="2026-03-01", description="C"),
        ]
        stats = compute_stats(txns, [], None, "2026-02-01", "2026-03-01")
        assert stats.total_filtered == 1

    def test_no_changes(self):
        txns = [Transaction(date="2026-01-15", description="T")]
        stats = compute_stats(txns, [], None, None, None)
        assert stats.changes_count == 0
        assert stats.total_amount_moved == Decimal("0")


# ── validate_args ─────────────────────────────────────────────────


class TestValidateArgs:
    def test_valid_args(self, tmp_path):
        journal = tmp_path / "test.journal"
        journal.write_text("2026-01-01 test\n    a  $1\n    b  $-1\n")
        rules = tmp_path / "test.rules"
        rules.write_text("if test\n  account2 expenses:food\n")
        parser = _build_parser()
        args = parser.parse_args(["-s", str(journal), "-r", str(rules)])
        assert validate_args(args) is True

    def test_missing_journal(self, tmp_path):
        rules = tmp_path / "test.rules"
        rules.write_text("")
        parser = _build_parser()
        args = parser.parse_args(["-s", "/nonexistent.journal", "-r", str(rules)])
        assert validate_args(args) is False

    def test_missing_rules(self, tmp_path):
        journal = tmp_path / "test.journal"
        journal.write_text("")
        parser = _build_parser()
        args = parser.parse_args(["-s", str(journal), "-r", "/nonexistent.rules"])
        assert validate_args(args) is False
