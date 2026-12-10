"""Tests for hl.hl_completions — BASH auto-complete generation."""

from __future__ import annotations

import os
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

from hl.hl_completions import (
    _HL_COMMANDS,
    _HL_COMMAND_OPTIONS,
    _HL_FILE_FLAGS,
    _HL_GLOBAL_FLAGS,
    _HLEDGER_COMMANDS,
    _discover_hledger_commands,
    _hledger_word_list,
    _hl_word_list,
    generate_bash,
    generate_fish,
    generate_hledger_bash,
    generate_hledger_fish,
    generate_hledger_zsh,
    generate_hl_bash,
    generate_hl_fish,
    generate_hl_zsh,
    generate_zsh,
    main,
)


# ── hl completion output ─────────────────────────────────────────────


class TestGenerateHlBash:
    def test_contains_function_definition(self):
        output = generate_hl_bash()
        assert "_hl_complete()" in output

    def test_contains_complete_registration(self):
        output = generate_hl_bash()
        assert "complete -o default -F _hl_complete hl" in output

    def test_contains_known_commands(self):
        output = generate_hl_bash()
        for cmd in ("categories", "import", "dedupe", "completions"):
            assert cmd in output

    def test_contains_known_aliases(self):
        output = generate_hl_bash()
        for alias in ("cat", "recat", "prep", "complete"):
            assert alias in output

    def test_contains_global_flags(self):
        output = generate_hl_bash()
        for flag in _HL_GLOBAL_FLAGS:
            assert flag in output

    def test_valid_bash_syntax(self):
        output = generate_hl_bash()
        result = subprocess.run(
            ["bash", "-n"],
            input=output, capture_output=True, text=True,
        )
        assert result.returncode == 0, f"bash syntax error: {result.stderr}"


# ── hledger completion output ────────────────────────────────────────


class TestGenerateHledgerBash:
    def test_contains_function_definition(self):
        output = generate_hledger_bash()
        assert "_hledger_complete()" in output

    def test_contains_complete_registration(self):
        output = generate_hledger_bash()
        assert "complete -o default -F _hledger_complete hledger" in output

    def test_contains_known_subcommands(self):
        output = generate_hledger_bash()
        for cmd in ("accounts", "balance", "register", "print", "import"):
            assert cmd in output

    def test_contains_file_completion_for_f_flag(self):
        output = generate_hledger_bash()
        assert "compgen -f" in output

    def test_contains_flag_completion(self):
        output = generate_hledger_bash()
        assert "--begin" in output
        assert "--monthly" in output

    def test_valid_bash_syntax(self):
        output = generate_hledger_bash()
        result = subprocess.run(
            ["bash", "-n"],
            input=output, capture_output=True, text=True,
        )
        assert result.returncode == 0, f"bash syntax error: {result.stderr}"


# ── Combined output ──────────────────────────────────────────────────


class TestGenerateBash:
    def test_contains_both_functions(self):
        output = generate_bash()
        assert "_hl_complete()" in output
        assert "_hledger_complete()" in output

    def test_contains_header_comment(self):
        output = generate_bash()
        assert "# hl + hledger BASH completions" in output

    def test_contains_eval_hint(self):
        output = generate_bash()
        assert 'eval "$(hl completions)"' in output

    def test_valid_bash_syntax(self):
        output = generate_bash()
        result = subprocess.run(
            ["bash", "-n"],
            input=output, capture_output=True, text=True,
        )
        assert result.returncode == 0, f"bash syntax error: {result.stderr}"


# ── Dynamic discovery ────────────────────────────────────────────────


class TestDiscoverHledgerCommands:
    def test_returns_list_when_hledger_available(self):
        result = _discover_hledger_commands()
        if result is not None:
            assert isinstance(result, list)
            assert "accounts" in result
            assert "balance" in result

    def test_returns_none_when_hledger_missing(self):
        with patch("hl.hl_completions.shutil.which", return_value=None):
            assert _discover_hledger_commands() is None

    def test_returns_none_on_subprocess_failure(self):
        with patch("hl.hl_completions.shutil.which", return_value="/usr/bin/hledger"):
            with patch("hl.hl_completions.subprocess.run",
                       side_effect=OSError("not found")):
                assert _discover_hledger_commands() is None

    def test_returns_none_on_nonzero_exit(self):
        mock_result = MagicMock()
        mock_result.returncode = 1
        with patch("hl.hl_completions.shutil.which", return_value="/usr/bin/hledger"):
            with patch("hl.hl_completions.subprocess.run", return_value=mock_result):
                assert _discover_hledger_commands() is None

    def test_fallback_uses_static_list(self):
        with patch("hl.hl_completions._discover_hledger_commands", return_value=None):
            words = _hledger_word_list()
            for cmd in ("accounts", "balance", "register"):
                assert cmd in words


# ── Word lists ───────────────────────────────────────────────────────


class TestWordLists:
    def test_hl_word_list_contains_all_commands(self):
        words = _hl_word_list()
        for cmd in _HL_COMMANDS:
            assert cmd["name"] in words

    def test_hl_word_list_contains_all_aliases(self):
        words = _hl_word_list()
        for cmd in _HL_COMMANDS:
            for alias in cmd["aliases"]:
                assert alias in words

    def test_hledger_word_list_nonempty(self):
        words = _hledger_word_list()
        assert len(words) > 0


# ── CLI main() ───────────────────────────────────────────────────────


class TestMain:
    def test_returns_zero(self):
        assert main([]) == 0

    def test_hl_only_flag(self, capsys):
        ret = main(["--hl-only"])
        assert ret == 0
        out = capsys.readouterr().out
        assert "_hl_complete()" in out
        assert "_hledger_complete()" not in out

    def test_hledger_only_flag(self, capsys):
        ret = main(["--hledger-only"])
        assert ret == 0
        out = capsys.readouterr().out
        assert "_hledger_complete()" in out
        assert "_hl_complete()" not in out

    def test_default_outputs_both(self, capsys):
        ret = main([])
        assert ret == 0
        out = capsys.readouterr().out
        assert "_hl_complete()" in out
        assert "_hledger_complete()" in out

    def test_verbose_flag(self):
        assert main(["--verbose"]) == 0

    def test_mutual_exclusion(self):
        with pytest.raises(SystemExit):
            main(["--hl-only", "--hledger-only"])


# ── HL_COMMANDS consistency ──────────────────────────────────────────


class TestHlCommandsConsistency:
    def test_completions_command_present(self):
        names = [c["name"] for c in _HL_COMMANDS]
        assert "completions" in names

    def test_all_commands_have_name(self):
        for cmd in _HL_COMMANDS:
            assert "name" in cmd
            assert isinstance(cmd["name"], str)
            assert len(cmd["name"]) > 0

    def test_aliases_are_lists(self):
        for cmd in _HL_COMMANDS:
            assert "aliases" in cmd
            assert isinstance(cmd["aliases"], list)


# ── Per-subcommand flag completion ───────────────────────────────────


class TestPerSubcommandFlags:
    def test_subcommand_flags_in_output(self):
        output = generate_hl_bash()
        for flag in ("--rules", "--csv", "--no-llm", "--model"):
            assert flag in output, f"classify flag {flag} missing from output"

    def test_classify_case_arm_exists(self):
        output = generate_hl_bash()
        assert "classify|csv-categories)" in output

    def test_categories_case_arm_exists(self):
        output = generate_hl_bash()
        assert "categories|cat)" in output

    def test_file_flags_generate_compgen_f(self):
        output = generate_hl_bash()
        assert "compgen -f" in output

    def test_all_command_options_have_matching_command(self):
        cmd_names = {cmd["name"] for cmd in _HL_COMMANDS}
        for name in _HL_COMMAND_OPTIONS:
            assert name in cmd_names, f"_HL_COMMAND_OPTIONS key '{name}' not in _HL_COMMANDS"

    def test_all_file_flags_have_matching_command(self):
        cmd_names = {cmd["name"] for cmd in _HL_COMMANDS}
        for name in _HL_FILE_FLAGS:
            assert name in cmd_names, f"_HL_FILE_FLAGS key '{name}' not in _HL_COMMANDS"

    def test_file_flags_are_subset_of_options(self):
        for name, file_flags in _HL_FILE_FLAGS.items():
            options = set(_HL_COMMAND_OPTIONS.get(name, []))
            for ff in file_flags:
                assert ff in options, f"File flag '{ff}' for '{name}' not in _HL_COMMAND_OPTIONS"


# ── Zsh completion output ────────────────────────────────────────────


class TestGenerateHlZsh:
    def test_contains_compdef(self):
        output = generate_hl_zsh()
        assert "#compdef hl" in output

    def test_contains_function_definition(self):
        output = generate_hl_zsh()
        assert "_hl()" in output

    def test_contains_known_commands(self):
        output = generate_hl_zsh()
        for cmd in ("categories", "import", "dedupe", "completions"):
            assert cmd in output

    def test_contains_describe(self):
        output = generate_hl_zsh()
        assert "_describe" in output

    def test_contains_arguments(self):
        output = generate_hl_zsh()
        assert "_arguments" in output


class TestGenerateHledgerZsh:
    def test_contains_compdef(self):
        output = generate_hledger_zsh()
        assert "#compdef hledger" in output

    def test_contains_function_definition(self):
        output = generate_hledger_zsh()
        assert "_hledger()" in output

    def test_contains_known_subcommands(self):
        output = generate_hledger_zsh()
        for cmd in ("accounts", "balance", "register", "print"):
            assert cmd in output

    def test_contains_file_completion(self):
        output = generate_hledger_zsh()
        assert "_files" in output


class TestGenerateZsh:
    def test_contains_both_functions(self):
        output = generate_zsh()
        assert "_hl()" in output
        assert "_hledger()" in output

    def test_contains_header_comment(self):
        output = generate_zsh()
        assert "# hl + hledger Zsh completions" in output

    def test_contains_eval_hint(self):
        output = generate_zsh()
        assert 'eval "$(hl completions --shell zsh)"' in output


# ── Fish completion output ───────────────────────────────────────────


class TestGenerateHlFish:
    def test_contains_complete_commands(self):
        output = generate_hl_fish()
        assert "complete -c hl" in output

    def test_contains_needs_command_function(self):
        output = generate_hl_fish()
        assert "__hl_needs_command" in output

    def test_contains_known_commands(self):
        output = generate_hl_fish()
        for cmd in ("categories", "import", "dedupe", "completions"):
            assert f"-a '{cmd}'" in output

    def test_contains_subcommand_flags(self):
        output = generate_hl_fish()
        assert "'dry-run'" in output


class TestGenerateHledgerFish:
    def test_contains_complete_commands(self):
        output = generate_hledger_fish()
        assert "complete -c hledger" in output

    def test_contains_needs_command_function(self):
        output = generate_hledger_fish()
        assert "__hledger_needs_command" in output

    def test_contains_known_subcommands(self):
        output = generate_hledger_fish()
        for cmd in ("accounts", "balance", "register", "print"):
            assert f"-a '{cmd}'" in output

    def test_contains_file_flag(self):
        output = generate_hledger_fish()
        assert "-F" in output


class TestGenerateFish:
    def test_contains_both_sections(self):
        output = generate_fish()
        assert "complete -c hl" in output
        assert "complete -c hledger" in output

    def test_contains_header_comment(self):
        output = generate_fish()
        assert "# hl + hledger Fish completions" in output

    def test_contains_source_hint(self):
        output = generate_fish()
        assert "hl completions --shell fish | source" in output


# ── CLI shell flag routing ──────────────────────────────────────────


class TestShellFlag:
    def test_zsh_flag(self, capsys):
        ret = main(["--shell", "zsh"])
        assert ret == 0
        out = capsys.readouterr().out
        assert "#compdef hl" in out
        assert "#compdef hledger" in out

    def test_fish_flag(self, capsys):
        ret = main(["--shell", "fish"])
        assert ret == 0
        out = capsys.readouterr().out
        assert "complete -c hl" in out
        assert "complete -c hledger" in out

    def test_zsh_hl_only(self, capsys):
        ret = main(["--shell", "zsh", "--hl-only"])
        assert ret == 0
        out = capsys.readouterr().out
        assert "_hl()" in out
        assert "_hledger()" not in out

    def test_fish_hledger_only(self, capsys):
        ret = main(["--shell", "fish", "--hledger-only"])
        assert ret == 0
        out = capsys.readouterr().out
        assert "complete -c hledger" in out
        assert "__hl_needs_command" not in out

    def test_default_is_bash(self, capsys):
        ret = main([])
        assert ret == 0
        out = capsys.readouterr().out
        assert "_hl_complete()" in out
