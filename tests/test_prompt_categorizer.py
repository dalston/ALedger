"""Tests for hl_prompt_categorizer module."""
from __future__ import annotations

import pytest

from hl.hl_prompt_categorizer import (
    augment_messages,
    build_context_hint,
    categorize_prompt,
    detect_execute_request,
    main,
)


# ── Fixtures ─────────────────────────────────────────────────────────


WORKFLOW_CATEGORIES = {
    "accounts": {
        "title": "Account Workflows",
        "keywords": ["accounts", "categories", "show accounts", "show categories"],
        "examples": [("show accounts", "List all account names")],
    },
    "balances": {
        "title": "Balance & Report Workflows",
        "keywords": [
            "bal",
            "balance",
            "bs",
            "balancesheet",
            "is",
            "income",
            "incomestatement",
            "cf",
            "cashflow",
        ],
        "examples": [("bal", "Account balances")],
    },
    "transactions": {
        "title": "Transaction Workflows",
        "keywords": ["reg", "register", "print", "txns"],
        "examples": [("reg", "Register of all postings")],
    },
    "journal": {
        "title": "Journal Info Workflows",
        "keywords": ["stats", "tags", "budget"],
        "examples": [("stats", "Journal statistics")],
    },
    "analysis": {
        "title": "AI Analysis Workflows",
        "keywords": ["analyze", "review", "output_to_ai"],
        "examples": [("analyze spending", "AI analysis of spending")],
    },
}

EXPERT_COMMANDS = [
    {
        "prompt": "show accounts",
        "command": "hledger accounts",
        "description": "List all account names",
    },
    {
        "prompt": "show categories",
        "command": "hledger accounts expenses",
        "description": "List expense categories",
    },
    {
        "prompt": ["bal", "balance"],
        "command": "hledger bal",
        "description": "Show account balances",
    },
    {
        "prompt": "reg",
        "command": "hledger register",
        "description": "Show register of postings",
    },
    {
        "prompt": ["is", "income"],
        "command": "hledger incomestatement",
        "description": "Show income statement",
    },
    {
        "prompt": "stats",
        "command": "hledger stats",
        "description": "Show journal statistics",
    },
    {
        "prompt": "budget",
        "command": "hledger bal --budget -M",
        "description": "Budget vs actuals",
    },
    {
        "prompt": "analyze spending",
        "command": "hledger bal expenses -M --tree --depth 2",
        "description": "Analyze spending",
        "output_to_ai": True,
        "output_to_ai_prompt": "Analyze this spending breakdown.",
    },
]


# ── categorize_prompt ────────────────────────────────────────────────


class TestCategorizePrompt:
    def test_empty_input(self):
        result = categorize_prompt("", WORKFLOW_CATEGORIES, EXPERT_COMMANDS)
        assert result["category"] is None
        assert result["confidence"] == 0.0
        assert result["needs_ai"] is False

    def test_whitespace_only(self):
        result = categorize_prompt("   ", WORKFLOW_CATEGORIES, EXPERT_COMMANDS)
        assert result["category"] is None
        assert result["needs_ai"] is False

    def test_exact_expert_match(self):
        result = categorize_prompt("bal", WORKFLOW_CATEGORIES, EXPERT_COMMANDS)
        assert result["expert_match"] is not None
        cmd, extra = result["expert_match"]
        assert cmd["command"] == "hledger bal"
        assert extra == ""
        assert result["confidence"] == 1.0
        assert result["needs_ai"] is False

    def test_exact_expert_match_case_insensitive(self):
        result = categorize_prompt("BAL", WORKFLOW_CATEGORIES, EXPERT_COMMANDS)
        assert result["expert_match"] is not None
        assert result["confidence"] == 1.0

    def test_expert_match_with_extra_args(self):
        result = categorize_prompt(
            "bal expenses -M", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["expert_match"] is not None
        cmd, extra = result["expert_match"]
        assert cmd["command"] == "hledger bal"
        assert extra == "expenses -M"
        assert result["needs_ai"] is False

    def test_expert_match_output_to_ai(self):
        result = categorize_prompt(
            "analyze spending", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["expert_match"] is not None
        assert result["needs_ai"] is True
        assert result["category"] == "analysis"

    def test_keyword_match_no_expert(self):
        result = categorize_prompt(
            "show me the balance sheet", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["expert_match"] is None
        assert result["category"] == "balances"
        assert result["confidence"] > 0.0
        assert result["needs_ai"] is True

    def test_keyword_match_accounts(self):
        result = categorize_prompt(
            "what accounts do I have?", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["category"] == "accounts"
        assert result["needs_ai"] is True

    def test_no_match(self):
        result = categorize_prompt(
            "tell me a joke about penguins", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["category"] is None
        assert result["needs_ai"] is True

    def test_related_commands_populated(self):
        result = categorize_prompt(
            "bal", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert len(result["related_commands"]) > 0
        for cmd in result["related_commands"]:
            assert "command" in cmd

    def test_longest_expert_match_wins(self):
        result = categorize_prompt(
            "show accounts", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["expert_match"] is not None
        cmd, extra = result["expert_match"]
        assert cmd["command"] == "hledger accounts"

    def test_empty_categories(self):
        result = categorize_prompt("bal", {}, EXPERT_COMMANDS)
        assert result["expert_match"] is not None
        assert result["category"] is None

    def test_empty_expert_commands(self):
        result = categorize_prompt("balance something", WORKFLOW_CATEGORIES, [])
        assert result["expert_match"] is None
        assert result["category"] == "balances"
        assert result["needs_ai"] is True
        assert result["related_commands"] == []

    def test_multi_keyword_category(self):
        result = categorize_prompt(
            "how is my cashflow this month?", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["category"] == "balances"

    def test_analysis_keyword(self):
        result = categorize_prompt(
            "can you analyze my expenses?", WORKFLOW_CATEGORIES, EXPERT_COMMANDS
        )
        assert result["category"] == "analysis"
        assert result["needs_ai"] is True


# ── build_context_hint ───────────────────────────────────────────────


class TestBuildContextHint:
    def test_empty_commands(self):
        assert build_context_hint("balances", []) == ""

    def test_none_category(self):
        hint = build_context_hint(None, EXPERT_COMMANDS[:1])
        assert "EXECUTE:" in hint
        assert "show accounts" in hint

    def test_with_category(self):
        hint = build_context_hint("balances", EXPERT_COMMANDS[2:3])
        assert "'balances'" in hint
        assert "bal / balance" in hint
        assert "EXECUTE:" in hint

    def test_multi_prompt_format(self):
        cmd = {
            "prompt": ["is", "income"],
            "command": "hledger incomestatement",
            "description": "Income statement",
        }
        hint = build_context_hint("balances", [cmd])
        assert "is / income" in hint

    def test_description_included(self):
        hint = build_context_hint("accounts", EXPERT_COMMANDS[:1])
        assert "List all account names" in hint


# ── detect_execute_request ───────────────────────────────────────────


class TestDetectExecuteRequest:
    def test_empty_text(self):
        assert detect_execute_request("", EXPERT_COMMANDS) == []

    def test_no_execute_pattern(self):
        result = detect_execute_request(
            "You should try running bal", EXPERT_COMMANDS
        )
        assert result == []

    def test_single_execute(self):
        result = detect_execute_request(
            "Let me check that.\nEXECUTE: bal\nHere are results.",
            EXPERT_COMMANDS,
        )
        assert result == ["bal"]

    def test_multiple_execute(self):
        result = detect_execute_request(
            "EXECUTE: bal\nSome text\nEXECUTE: stats",
            EXPERT_COMMANDS,
        )
        assert "bal" in result
        assert "stats" in result

    def test_execute_with_extra_args(self):
        result = detect_execute_request(
            "EXECUTE: bal expenses -M", EXPERT_COMMANDS
        )
        assert result == ["bal expenses -M"]

    def test_unknown_command_filtered(self):
        result = detect_execute_request(
            "EXECUTE: rm -rf /", EXPERT_COMMANDS
        )
        assert result == []

    def test_case_insensitive(self):
        result = detect_execute_request(
            "execute: BAL", EXPERT_COMMANDS
        )
        assert result == ["BAL"]

    def test_no_expert_commands(self):
        result = detect_execute_request("EXECUTE: bal", [])
        assert result == []


# ── augment_messages ─────────────────────────────────────────────────


class TestAugmentMessages:
    def test_no_related_commands(self):
        msgs = [{"role": "user", "content": "hello"}]
        result = augment_messages(
            msgs, {"category": None, "related_commands": []}
        )
        assert len(result) == 1

    def test_inserts_before_user_message(self):
        msgs = [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "show me balances"},
        ]
        cat_result = {
            "category": "balances",
            "related_commands": EXPERT_COMMANDS[2:3],
        }
        result = augment_messages(msgs, cat_result)
        assert len(result) == 3
        assert result[1]["role"] == "system"
        assert "EXECUTE:" in result[1]["content"]
        assert result[2]["role"] == "user"

    def test_no_user_message_appends(self):
        msgs = [{"role": "system", "content": "hi"}]
        cat_result = {
            "category": "balances",
            "related_commands": EXPERT_COMMANDS[2:3],
        }
        result = augment_messages(msgs, cat_result)
        assert len(result) == 2
        assert result[-1]["role"] == "system"
        assert "EXECUTE:" in result[-1]["content"]

    def test_does_not_mutate_on_empty(self):
        msgs = [{"role": "user", "content": "hi"}]
        original_len = len(msgs)
        augment_messages(msgs, {"category": None, "related_commands": []})
        assert len(msgs) == original_len


# ── CLI main ─────────────────────────────────────────────────────────


class TestMain:
    def test_no_args_shows_help(self, capsys):
        rc = main([])
        assert rc == 1

    def test_categorize_text(self, capsys):
        rc = main(["hello world"])
        captured = capsys.readouterr()
        assert "Category:" in captured.out
        assert rc == 0

    def test_detect_no_config(self, capsys):
        rc = main(["--detect", "EXECUTE: bal"])
        captured = capsys.readouterr()
        assert rc == 0

    def test_hint_no_config(self, capsys):
        rc = main(["--hint", "balances"])
        captured = capsys.readouterr()
        assert rc == 0

    def test_config_not_found(self, capsys):
        rc = main(["--config", "/nonexistent/path.yaml", "bal"])
        captured = capsys.readouterr()
        assert "Category:" in captured.out
        assert rc == 0

    def test_detect_with_config(self, tmp_path, capsys):
        cfg = tmp_path / "config.yaml"
        cfg.write_text(
            "expert_system:\n"
            "  commands:\n"
            '    - prompt: "bal"\n'
            '      command: "hledger bal"\n'
            '      description: "Balances"\n'
        )
        rc = main(["--config", str(cfg), "--detect", "EXECUTE: bal"])
        captured = capsys.readouterr()
        assert "bal" in captured.out
        assert rc == 0
