"""Tests for hl_output -- ANSI color helpers and status message functions."""
from __future__ import annotations

import importlib
import sys

import pytest


@pytest.fixture(autouse=True)
def _fresh_module(monkeypatch):
    """Ensure hl_output is re-imported each test so module-level constants
    recalculate based on patched env/stdout."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    yield


def _reload():
    """Force-reload hl.hl_output so module-level IS_TTY/color constants reset."""
    mod = sys.modules.pop("hl.hl_output", None)
    import hl.hl_output
    return hl.hl_output


class TestColorConstants:
    def test_exports_all_names(self):
        from hl.hl_output import __all__
        assert "IS_TTY" in __all__
        assert "RED" in __all__
        assert "NC" in __all__

    def test_no_color_env_disables_colors(self, monkeypatch):
        monkeypatch.setenv("NO_COLOR", "1")
        mod = _reload()
        assert mod.RED == ""
        assert mod.GREEN == ""
        assert mod.YELLOW == ""
        assert mod.BLUE == ""
        assert mod.BOLD == ""
        assert mod.DIM == ""
        assert mod.NC == ""
        assert not mod.IS_TTY

    def test_non_tty_disables_colors(self, monkeypatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        mod = _reload()
        assert mod.RED == ""
        assert mod.IS_TTY is False


class TestInfo:
    def test_writes_to_stdout(self, capsys):
        from hl.hl_output import info
        info("hello world")
        out = capsys.readouterr().out
        assert "[INFO]" in out
        assert "hello world" in out

    def test_no_stderr(self, capsys):
        from hl.hl_output import info
        info("test")
        assert capsys.readouterr().err == ""


class TestSuccess:
    def test_writes_to_stdout(self, capsys):
        from hl.hl_output import success
        success("done")
        out = capsys.readouterr().out
        assert "[OK]" in out
        assert "done" in out


class TestWarn:
    def test_writes_to_stdout(self, capsys):
        from hl.hl_output import warn
        warn("careful")
        out = capsys.readouterr().out
        assert "[WARN]" in out
        assert "careful" in out


class TestError:
    def test_writes_to_stderr(self, capsys):
        from hl.hl_output import error
        error("bad thing")
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "[ERROR]" in captured.err
        assert "bad thing" in captured.err


class TestAllExports:
    def test_all_exports_resolve(self):
        import hl.hl_output as mod
        for name in mod.__all__:
            assert hasattr(mod, name), f"Missing export: {name}"
