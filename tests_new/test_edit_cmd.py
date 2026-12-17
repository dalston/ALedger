"""test_edit_cmd — `aledger edit` (slice C: TUI/console + syntax).

services.lint is slice A's contract (lint_tree/format_quickfix);
stubbed here so this slice tests standalone and at merge time.
No real nvim/vim needed: editor discovery uses stubbed PATH,
launch uses a fake editor script.
"""
from __future__ import annotations

import os
import sys
import types
from pathlib import Path

import pytest

from aledger import edit_cmd
from aledger.edit_cmd import build_vimscript, find_editor, main

REPO = Path(__file__).resolve().parents[1]
ITEMS = [
    {"file": "organizations/org1/rules/x.rules", "line": 3, "col": 1,
     "severity": "warning", "code": "rules-x", "message": "warn one",
     "hint": ""},
    {"file": "organizations/org1/journal/main.journal", "line": 735,
     "col": 1, "severity": "error", "code": "journal-parse",
     "message": "cannot parse line", "hint": ""},
    {"file": "config/.web-token", "line": 1, "col": 1,
     "severity": "error", "code": "x", "message": "secret", "hint": ""},
]


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    root = tmp_path / "data"
    journal = root / "organizations/org1/journal"
    journal.mkdir(parents=True)
    (journal / "main.journal").write_text("2026-01-01 x\n")
    (root / "config").mkdir()
    (root / "config/.web-token").write_text("tok")
    (root / "config/users.yaml").write_text("users: []\n")
    monkeypatch.setenv("ALEDGER_DATA", str(root))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("EDITOR", raising=False)
    return root


@pytest.fixture
def stub_lint(monkeypatch):
    mod = types.ModuleType("aledger.services.lint")
    mod.lint_tree = lambda root: list(ITEMS)
    mod.format_quickfix = lambda items: "".join(
        f"{i['file']}:{i['line']}:{i['col']}: "
        f"{i['severity']}: {i['message']}\n" for i in items)
    monkeypatch.setitem(sys.modules, "aledger.services.lint", mod)
    import aledger.services as services_pkg
    monkeypatch.setattr(services_pkg, "lint", mod, raising=False)
    return mod


def test_vimscript_layout(data_root, stub_lint, capsys):
    assert main(["--print-vimscript"]) == 0
    script = capsys.readouterr().out
    assert "share/vim" in script or "share\\vim" in script
    assert "runtimepath" in script
    assert "Lexplore" in script                      # tree left
    assert "cgetexpr" in script                      # quickfix fill
    assert "botright copen" in script                # quickfix bottom
    assert "main.journal:735:1: error: cannot parse line" in script
    assert ".web-token:1" not in script              # secret filtered
    assert r"\.web-token$" in script                 # tree hide
    assert r"users\.yaml$" in script
    assert "cc 2" in script          # first ERROR (warning is #1)
    assert "aledger lint --fix --quickfix" in script  # :make
    assert "checktime" in script  # reload after reorder
    assert "BufWritePost" in script                  # re-lint on save
    assert "backupcopy=yes" in script
    assert str(data_root) in script
    # Session artefacts in cache, not data dir.
    assert "cache" in script.split("backupdir")[1].splitlines()[0]


def test_vimscript_ignore_errors_no_jump(data_root, stub_lint, capsys):
    assert main(["--print-vimscript", "--ignore-errors"]) == 0
    script = capsys.readouterr().out
    assert "cc 2" not in script
    assert "IGNORING-ERRORS" in script
    assert "cgetexpr" in script      # quickfix still shown


def test_lint_only_exit_1_on_errors(data_root, stub_lint, capsys):
    assert main(["--lint-only"]) == 1
    out = capsys.readouterr().out
    assert "main.journal:735:1: error: cannot parse line" in out
    assert ".web-token" not in out


def test_lint_only_clean_exit_0(data_root, stub_lint, monkeypatch,
                                 capsys):
    stub_lint.lint_tree = lambda root: [ITEMS[0]]   # warning only
    assert main(["--lint-only"]) == 0
    assert "warning: warn one" in capsys.readouterr().out


def test_lint_only_real_service(data_root, capsys):
    # Real services.lint (merged): one-line journal warns, no errors.
    assert main(["--lint-only"]) == 0
    out = capsys.readouterr().out
    assert "main.journal:1:1: warning:" in out
    assert main(["--print-vimscript"]) == 0
    assert "cgetexpr" in capsys.readouterr().out


def test_secret_and_outside_file_refused(data_root, stub_lint, capsys):
    assert main(["config/.web-token"]) == 1
    assert "secret" in capsys.readouterr().err
    assert main(["config/users.yaml"]) == 1
    assert main(["/etc/hostname"]) == 1
    assert "outside data root" in capsys.readouterr().err


def test_editor_discovery_order():
    which = lambda name: {"nvim": "/bin/nvim",
                          "vim": "/bin/vim"}.get(name)
    assert find_editor({}, which)[0] == ["/bin/nvim"]
    assert find_editor({"EDITOR": "vim"}, which)[0] == ["/bin/vim"]
    argv, note = find_editor({"EDITOR": "code --wait"}, which)
    assert argv == ["/bin/nvim"] and "ignored" in note
    only_vim = lambda name: "/bin/vim" if name == "vim" else None
    argv, note = find_editor({"EDITOR": "nvim"}, only_vim)
    assert argv == ["/bin/vim"] and "not found" in note


def test_no_editor_coded_error(data_root, stub_lint, tmp_path,
                               monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert main([]) == 1
    err = capsys.readouterr().err
    assert "aledger: editor:" in err and "install neovim" in err


def test_launch_fake_editor_flag_lifecycle(data_root, stub_lint,
                                           tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    record = tmp_path / "record"
    fake = bindir / "nvim"
    flag = tmp_path / "cache/aledger/edit-ignore-errors.json"
    fake.write_text(
        "#!/bin/sh\n"
        f"echo \"$@\" > {record}\n"
        f"test -f {flag} && echo flag-present >> {record}\n"
        "exit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    assert main(["--ignore-errors"]) == 0
    text = record.read_text()
    assert "-S" in text and "edit-session-" in text
    assert "main.journal" in text
    assert "flag-present" in text          # visible during session
    assert not flag.exists()               # removed on exit
    assert not list((tmp_path / "cache/aledger").glob("edit-session-*"))


def test_no_ignore_errors_revokes_flag(data_root, tmp_path, capsys):
    flag = tmp_path / "cache/aledger/edit-ignore-errors.json"
    flag.parent.mkdir(parents=True)
    flag.write_text("{}")
    assert main(["--no-ignore-errors"]) == 0
    assert not flag.exists()
    assert "cleared" in capsys.readouterr().out


def test_build_vimscript_escapes_quotes(tmp_path):
    script = build_vimscript(
        root=tmp_path, main_file=tmp_path / "it's.journal", items=[],
        qf_lines=["a.journal:1:1: error: can't parse"],
        runtime=None, cache=tmp_path / "c", ignore_errors=False)
    assert "it''s.journal" in script
    assert "can''t parse" in script
    assert "cgetexpr" in script


def test_vim_runtime_assets():
    vim = REPO / "share/vim"
    for rel in ("syntax/hledger.vim", "syntax/aledger-rules.vim",
                "ftdetect/aledger.vim", "ftplugin/hledger.vim",
                "ftplugin/aledger-rules.vim"):
        assert (vim / rel).is_file(), rel
    journal = (vim / "syntax/hledger.vim").read_text()
    for needle in ("hledgerDate", "hledgerAccount", "hledgerAmount",
                   "hledgerComment", "hledgerDirective",
                   "hledgerPeriodic", "include", "commodity",
                   "b:current_syntax"):
        assert needle in journal, needle
    rules = (vim / "syntax/aledger-rules.vim").read_text()
    for needle in ("aledgerRulesIf", "aledgerRulesDirective",
                   "account1", "date-format", "b:current_syntax"):
        assert needle in rules, needle
    detect = (vim / "ftdetect/aledger.vim").read_text()
    assert "*.journal" in detect and "*.rules" in detect
    for path in vim.rglob("*.vim"):      # self-contained, portable
        text = path.read_text()
        assert "/home/" not in text and str(REPO) not in text
    assert edit_cmd.vim_runtime() == vim
