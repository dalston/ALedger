"""Tests for hl.hl_ai_markdown — ANSI rendering of Markdown text.

Extracted from the former test_hledger_ai.py (which imported a deleted
bin/ script).  These tests cover render_markdown, _render_inline,
_render_code_block, _syntax_highlight, _render_mermaid_block, Spinner,
terminal_width, print_status, and print_wrapped — none of which had
coverage elsewhere.
"""

from __future__ import annotations

import os
from unittest import mock

from hl.hl_ai_markdown import (
    ANSI_BG_CODE,
    ANSI_BG_GRAY,
    ANSI_BOLD,
    ANSI_DIM,
    ANSI_ITALIC,
    ANSI_SYN_ACCOUNT,
    ANSI_SYN_AMOUNT,
    ANSI_SYN_BUILTIN,
    ANSI_SYN_COMMENT,
    ANSI_SYN_DATE,
    ANSI_SYN_KEYWORD,
    ANSI_SYN_NUMBER,
    ANSI_SYN_STRING,
    ANSI_UNDERLINE,
    Spinner,
    _render_code_block,
    _render_inline,
    _render_mermaid_block,
    _syntax_highlight,
    print_status,
    print_wrapped,
    render_markdown,
    terminal_width,
)


# ── render_markdown ──────────────────────────────────────


class TestRenderMarkdown:
    def test_plain_text(self):
        result = render_markdown("Hello world")
        assert "Hello world" in result

    def test_bold(self):
        result = render_markdown("This is **bold** text")
        assert ANSI_BOLD in result
        assert "bold" in result

    def test_italic(self):
        result = render_markdown("This is *italic* text")
        assert ANSI_ITALIC in result
        assert "italic" in result

    def test_inline_code(self):
        result = render_markdown("Use `print()` here")
        assert ANSI_BG_GRAY in result
        assert "print()" in result

    def test_header_h1(self):
        result = render_markdown("# Main Title")
        assert ANSI_BOLD in result
        assert "\033[38;5;176m" in result
        assert "Main Title" in result

    def test_header_h2(self):
        result = render_markdown("## Section")
        assert ANSI_BOLD in result
        assert "\033[38;5;111m" in result
        assert "Section" in result

    def test_header_h3(self):
        result = render_markdown("### Subsection")
        assert ANSI_BOLD in result
        assert ANSI_UNDERLINE in result
        assert "Subsection" in result

    def test_code_block(self):
        text = '```\nprint("hello")\n```'
        result = render_markdown(text)
        assert ANSI_BG_CODE in result
        assert "print" in result
        assert "hello" in result

    def test_code_block_with_language(self):
        text = "```python\nx = 1\n```"
        result = render_markdown(text)
        assert "python" in result
        assert ANSI_BG_CODE in result

    def test_bullet_list(self):
        result = render_markdown("- Item one")
        assert ANSI_DIM in result
        assert "Item one" in result

    def test_numbered_list(self):
        result = render_markdown("1. First item")
        assert ANSI_DIM in result
        assert "First item" in result

    def test_horizontal_rule(self):
        result = render_markdown("---")
        assert "\u2500" in result

    def test_mermaid_block_fallback(self):
        text = "```mermaid\ngraph TD\n  A-->B\n```"
        result = render_markdown(text)
        assert "Mermaid diagram" in result
        assert "/export" in result

    def test_unclosed_code_block(self):
        text = "```python\nx = 1\ny = 2"
        result = render_markdown(text)
        assert "x" in result
        assert ANSI_BG_CODE in result

    def test_bold_underscores(self):
        result = render_markdown("This is __bold__ too")
        assert ANSI_BOLD in result

    def test_italic_underscores(self):
        result = render_markdown("This is _italic_ too")
        assert ANSI_ITALIC in result

    def test_multiline(self):
        text = "# Title\n\nSome **text**\n\n- Item\n\n```\ncode\n```"
        result = render_markdown(text)
        assert "\033[38;5;176m" in result
        assert ANSI_BOLD in result
        assert ANSI_BG_CODE in result


# ── _render_inline ───────────────────────────────────────


class TestRenderInline:
    def test_plain_text_unchanged(self):
        result = _render_inline("no formatting here")
        assert result == "no formatting here"

    def test_backtick_code(self):
        result = _render_inline("use `foo` bar")
        assert ANSI_BG_GRAY in result
        assert "foo" in result

    def test_double_star_bold(self):
        result = _render_inline("**strong**")
        assert ANSI_BOLD in result

    def test_single_star_italic(self):
        result = _render_inline("*emphasis*")
        assert ANSI_ITALIC in result


# ── _render_code_block ───────────────────────────────────


class TestRenderCodeBlock:
    def test_basic_block(self):
        result = _render_code_block(["line1", "line2"])
        assert ANSI_BG_CODE in result
        assert "line1" in result
        assert "line2" in result

    def test_with_language(self):
        result = _render_code_block(["x = 1"], lang="python")
        assert "python" in result

    def test_empty_block(self):
        result = _render_code_block([])
        assert ANSI_BG_CODE in result


# ── _syntax_highlight ────────────────────────────────────


class TestSyntaxHighlight:
    def test_hledger_date_line(self):
        result = _syntax_highlight("2026-03-01 Grocery Store", "hledger")
        assert ANSI_SYN_DATE in result
        assert "2026-03-01" in result

    def test_hledger_account_posting(self):
        result = _syntax_highlight(
            "    expenses:food:grocery    $42.00", "hledger"
        )
        assert ANSI_SYN_ACCOUNT in result
        assert ANSI_SYN_AMOUNT in result
        assert "$42.00" in result

    def test_hledger_dollar_amount_in_prose(self):
        result = _syntax_highlight("Total: $1,234.56", "hledger")
        assert ANSI_SYN_AMOUNT in result

    def test_hledger_colon_account_in_prose(self):
        result = _syntax_highlight(
            "Check expenses:food:grocery balance", "hledger"
        )
        assert ANSI_SYN_ACCOUNT in result

    def test_python_keywords(self):
        result = _syntax_highlight("def foo(x):", "python")
        assert ANSI_SYN_KEYWORD in result
        assert "def" in result

    def test_python_strings(self):
        result = _syntax_highlight('x = "hello"', "python")
        assert ANSI_SYN_STRING in result

    def test_python_numbers(self):
        result = _syntax_highlight("y = 42", "python")
        assert ANSI_SYN_NUMBER in result

    def test_python_comments(self):
        result = _syntax_highlight("x = 1  # note", "python")
        assert ANSI_SYN_COMMENT in result

    def test_bash_keywords(self):
        result = _syntax_highlight("if [ -f x ]; then", "bash")
        assert ANSI_SYN_KEYWORD in result

    def test_bash_variables(self):
        result = _syntax_highlight("echo $HOME", "bash")
        assert ANSI_SYN_BUILTIN in result

    def test_bash_strings(self):
        result = _syntax_highlight('echo "hello"', "bash")
        assert ANSI_SYN_STRING in result

    def test_bash_comments(self):
        result = _syntax_highlight("# this is a comment", "sh")
        assert ANSI_SYN_COMMENT in result

    def test_generic_strings(self):
        result = _syntax_highlight('key: "value"', "yaml")
        assert ANSI_SYN_STRING in result

    def test_generic_numbers(self):
        result = _syntax_highlight("count: 99", "json")
        assert ANSI_SYN_NUMBER in result

    def test_plain_text_passthrough(self):
        result = _syntax_highlight("just plain text")
        assert "just plain text" in result

    def test_empty_lang_with_accounts(self):
        result = _syntax_highlight("    assets:bank:checking    $-100.00")
        assert ANSI_SYN_ACCOUNT in result


# ── _render_mermaid_block ────────────────────────────────


class TestRenderMermaidBlock:
    def test_placeholder_shown(self):
        result = _render_mermaid_block(["graph TD", "  A-->B"])
        assert "Mermaid diagram" in result
        assert "2 lines" in result
        assert "/export" in result

    def test_placeholder_line_count(self):
        result = _render_mermaid_block(["pie", '  "A": 50', '  "B": 50'])
        assert "3 lines" in result


# ── Spinner ──────────────────────────────────────────────


class TestSpinner:
    def test_start_stop(self):
        import time

        spinner = Spinner("Testing")
        spinner.start()
        time.sleep(0.15)
        spinner.stop()
        assert spinner._running is False
        assert spinner._thread is None

    def test_update_message(self):
        spinner = Spinner("Initial")
        assert spinner._message == "Initial"
        spinner.update_message("Updated")
        assert spinner._message == "Updated"

    def test_frames_defined(self):
        assert len(Spinner._FRAMES) == 10
        assert all(isinstance(f, str) for f in Spinner._FRAMES)


# ── terminal_width ───────────────────────────────────────


class TestTerminalWidth:
    def test_returns_int(self):
        result = terminal_width()
        assert isinstance(result, int)
        assert result > 0

    def test_fallback_on_error(self, monkeypatch):
        monkeypatch.setattr(
            os, "get_terminal_size", mock.Mock(side_effect=OSError)
        )
        assert terminal_width() == 80


# ── print_status ─────────────────────────────────────────


class TestPrintStatus:
    def test_writes_to_stderr(self, capsys):
        print_status("test message")
        captured = capsys.readouterr()
        assert captured.out == ""


# ── print_wrapped ────────────────────────────────────────


class TestPrintWrapped:
    def test_renders_markdown(self, capsys):
        print_wrapped("**bold text**")
        captured = capsys.readouterr()
        assert "bold text" in captured.out
        assert ANSI_BOLD in captured.out

    def test_with_prefix(self, capsys):
        print_wrapped("hello", prefix=">> ")
        captured = capsys.readouterr()
        assert ">> hello" in captured.out
