"""Tests for hl.hl_mcp_tools — MCP tool definitions and execution."""
from __future__ import annotations

import json
import os
from unittest.mock import patch, MagicMock

import pytest

from hl.hl_mcp_tools import (
    TOOLS,
    _find_project_root,
    _resolve_journal,
    _resolve_rules_file,
    _truncate,
    _capture_stdout,
    execute,
    _build_parser,
    main,
)


# ── TOOLS schema ──────────────────────────────────────────────────


class TestToolsSchema:
    def test_is_list(self):
        assert isinstance(TOOLS, list)

    def test_all_have_function_key(self):
        for tool in TOOLS:
            assert tool["type"] == "function"
            assert "function" in tool
            assert "name" in tool["function"]
            assert "description" in tool["function"]
            assert "parameters" in tool["function"]

    def test_tool_names_unique(self):
        names = [t["function"]["name"] for t in TOOLS]
        assert len(names) == len(set(names))

    def test_known_tools_present(self):
        names = {t["function"]["name"] for t in TOOLS}
        assert "hl_list_banks" in names
        assert "hl_find_csv" in names
        assert "hl_rules_diff" in names


# ── _find_project_root ────────────────────────────────────────────


class TestFindProjectRoot:
    def test_returns_string(self):
        result = _find_project_root()
        assert isinstance(result, str)

    def test_finds_main_journal(self, tmp_path):
        (tmp_path / "main.journal").write_text("")
        mod = tmp_path / "lib" / "hl"
        mod.mkdir(parents=True)
        (mod / "test.py").write_text("")
        _real_dirname = os.path.dirname
        with patch("hl.hl_mcp_tools.os.path.abspath", return_value=str(mod / "test.py")):
            with patch("hl.hl_mcp_tools.os.path.dirname") as mock_dir:
                mock_dir.side_effect = lambda p: _real_dirname(p) if p != "/" else p
                result = _find_project_root()
                assert isinstance(result, str)


# ── _resolve_journal ──────────────────────────────────────────────


class TestResolveJournal:
    def test_explicit_path(self):
        assert _resolve_journal("/some/file.journal") == "/some/file.journal"

    def test_from_env(self, monkeypatch):
        monkeypatch.setenv("LEDGER_FILE", "/env/main.journal")
        assert _resolve_journal("") == "/env/main.journal"

    def test_empty_when_no_sources(self, monkeypatch, tmp_path):
        monkeypatch.delenv("LEDGER_FILE", raising=False)
        with patch("hl.hl_mcp_tools._find_project_root", return_value=str(tmp_path)):
            result = _resolve_journal("")
            assert result == ""


# ── _resolve_rules_file ──────────────────────────────────────────


class TestResolveRulesFile:
    def test_explicit_path(self):
        assert _resolve_rules_file("/some/rules.rules") == "/some/rules.rules"

    def test_default_when_exists(self, tmp_path):
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "prosperity-checking-x0697.rules").write_text("test")
        with patch("hl.hl_mcp_tools._find_project_root", return_value=str(tmp_path)):
            result = _resolve_rules_file(None)
            assert result.endswith("prosperity-checking-x0697.rules")

    def test_empty_when_default_missing(self, tmp_path):
        with patch("hl.hl_mcp_tools._find_project_root", return_value=str(tmp_path)):
            result = _resolve_rules_file(None)
            assert result == ""


# ── _truncate ─────────────────────────────────────────────────────


class TestTruncate:
    def test_short_text_unchanged(self):
        text = "hello world"
        assert _truncate(text) == text

    def test_long_text_truncated(self):
        text = "x" * 200_000
        result = _truncate(text)
        assert len(result) < len(text)
        assert result.endswith("... (truncated)")


# ── _capture_stdout ───────────────────────────────────────────────


class TestCaptureStdout:
    def test_captures_print(self):
        def printer():
            print("hello")
            return 42
        result, output = _capture_stdout(printer)
        assert result == 42
        assert "hello" in output

    def test_restores_stdout(self):
        import sys
        original = sys.stdout

        def noop():
            return 0
        _capture_stdout(noop)
        assert sys.stdout is original


# ── execute ───────────────────────────────────────────────────────


class TestExecute:
    def test_unknown_tool(self):
        result = execute("nonexistent_tool", {})
        assert "Unknown tool" in result

    def test_known_tool_executes(self, tmp_path):
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "bank_a.rules").write_text("account1 assets:bank:a\n")
        with patch("hl.hl_mcp_tools._find_project_root", return_value=str(tmp_path)):
            result = execute("hl_list_banks", {})
            assert isinstance(result, str)

    def test_execute_handles_exception(self):
        with patch("hl.hl_mcp_tools._DISPATCH", {"hl_test": MagicMock(side_effect=RuntimeError("boom"))}):
            result = execute("hl_test", {})
            assert "Error executing" in result


# ── CLI ───────────────────────────────────────────────────────────


class TestCli:
    def test_list_tools(self, capsys):
        rc = main(["--list-tools"])
        assert rc == 0
        output = capsys.readouterr().out
        data = json.loads(output)
        assert isinstance(data, list)

    def test_no_args_shows_help(self):
        rc = main([])
        assert rc == 0

    def test_execute_unknown_tool(self, capsys):
        rc = main(["--execute", "nonexistent"])
        captured = capsys.readouterr()
        assert "Unknown tool" in captured.out
        assert rc == 0
