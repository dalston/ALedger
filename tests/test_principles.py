"""Tests for hl_principles — Cross-Cutting Principles enforcement helpers."""

from __future__ import annotations

import io
import os
from decimal import Decimal

import pytest

from hl.hl_principles import (
    atomic_write_bytes,
    atomic_write_text,
    guard,
    log_error,
    quantize_cents,
    require_commit,
    should_use_csv,
    to_money,
    write_csv,
)


# --- Principle 2: atomic writes ----------------------------------------------

def test_atomic_write_text_creates_file(tmp_path):
    p = tmp_path / "j.journal"
    atomic_write_text(str(p), "hello\nworld\n")
    assert p.read_text() == "hello\nworld\n"


def test_atomic_write_text_overwrites(tmp_path):
    p = tmp_path / "j.journal"
    p.write_text("old")
    atomic_write_text(str(p), "new")
    assert p.read_text() == "new"


def test_atomic_write_text_no_tempfile_left_on_success(tmp_path):
    p = tmp_path / "j.journal"
    atomic_write_text(str(p), "x")
    leftovers = [n for n in os.listdir(tmp_path) if n.endswith(".tmp")]
    assert leftovers == []


def test_atomic_write_text_cleans_up_on_failure(tmp_path, monkeypatch):
    p = tmp_path / "j.journal"

    def boom(_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        atomic_write_text(str(p), "x")
    assert not p.exists()
    leftovers = [n for n in os.listdir(tmp_path) if n.endswith(".tmp")]
    assert leftovers == []


def test_atomic_write_text_preserves_original_on_failure(tmp_path, monkeypatch):
    p = tmp_path / "j.journal"
    p.write_text("ORIGINAL")

    def boom(_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        atomic_write_text(str(p), "REPLACEMENT")
    assert p.read_text() == "ORIGINAL"


def test_atomic_write_bytes(tmp_path):
    p = tmp_path / "blob.bin"
    atomic_write_bytes(str(p), b"\x00\x01\x02")
    assert p.read_bytes() == b"\x00\x01\x02"


# --- Principle 6: error logging ----------------------------------------------

def test_log_error_format(capsys):
    log_error("op-x", "/tmp/f", FileNotFoundError("nope"))
    err = capsys.readouterr().err
    assert err.startswith("[ERROR] op-x: /tmp/f: FileNotFoundError: nope")


def test_log_error_no_message(capsys):
    log_error("op", "/p", OSError())
    err = capsys.readouterr().err
    assert "(no message)" in err


def test_guard_logs_and_reraises(capsys):
    with pytest.raises(OSError):
        with guard("read-config", "/etc/x", catch=OSError):
            raise OSError("boom")
    err = capsys.readouterr().err
    assert "[ERROR] read-config: /etc/x: OSError: boom" in err


def test_guard_swallows_when_reraise_false(capsys):
    with guard("read-config", "/etc/x", catch=OSError, reraise=False):
        raise OSError("ignored")
    assert "[ERROR]" in capsys.readouterr().err


def test_guard_does_not_catch_unrelated(capsys):
    with pytest.raises(ValueError):
        with guard("op", "/p", catch=OSError):
            raise ValueError("not OSError")
    assert capsys.readouterr().err == ""


def test_guard_multiple_catch_classes(capsys):
    with pytest.raises(ValueError):
        with guard("op", "/p", catch=(OSError, ValueError)):
            raise ValueError("v")
    assert "[ERROR] op: /p: ValueError: v" in capsys.readouterr().err


# --- Principle 5: Decimal-only money -----------------------------------------

def test_to_money_decimal_passthrough():
    d = Decimal("1.23")
    assert to_money(d) is d


def test_to_money_int():
    assert to_money(5) == Decimal(5)


def test_to_money_str():
    assert to_money(" 1.23 ") == Decimal("1.23")


def test_to_money_rejects_float():
    with pytest.raises(TypeError, match="no floats"):
        to_money(1.23)


def test_to_money_rejects_bool():
    with pytest.raises(TypeError):
        to_money(True)


def test_to_money_rejects_none():
    with pytest.raises(TypeError):
        to_money(None)


def test_quantize_cents_rounds():
    assert quantize_cents(Decimal("1.005")) == Decimal("1.00")  # banker's
    assert quantize_cents(Decimal("1.015")) == Decimal("1.02")


def test_quantize_cents_rejects_non_decimal():
    with pytest.raises(TypeError):
        quantize_cents(1.23)  # type: ignore[arg-type]


# --- Principle 7: CSV-first bulk output --------------------------------------

class _FakeStream:
    def __init__(self, tty: bool):
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def test_should_use_csv_pipe_yes():
    assert should_use_csv(_FakeStream(False)) is True


def test_should_use_csv_tty_small_no():
    assert should_use_csv(_FakeStream(True), row_count=10) is False


def test_should_use_csv_tty_large_yes():
    assert should_use_csv(_FakeStream(True), row_count=200) is True


def test_should_use_csv_custom_threshold():
    assert should_use_csv(_FakeStream(True), row_count=11, threshold_rows=10) is True


def test_should_use_csv_handles_streams_without_isatty():
    s = io.StringIO()
    assert should_use_csv(s) is True  # no isatty / not a TTY


def test_write_csv_basic():
    s = io.StringIO()
    n = write_csv(s, ["a", "b"], [(1, 2), (3, 4)])
    assert n == 2
    out = s.getvalue().splitlines()
    assert out[0] == "a,b"
    assert out[1] == "1,2"
    assert out[2] == "3,4"


def test_write_csv_decimal_preserves_precision():
    s = io.StringIO()
    write_csv(s, ["amt"], [(Decimal("0.10"),), (Decimal("1.005"),)])
    assert "0.10" in s.getvalue()
    assert "1.005" in s.getvalue()


def test_write_csv_empty_rows():
    s = io.StringIO()
    n = write_csv(s, ["a"], [])
    assert n == 0
    assert s.getvalue().strip() == "a"


# --- Principle 3: dry-run default --------------------------------------------

def test_require_commit_true_proceeds(capsys):
    assert require_commit(True, operation="op") is True
    assert capsys.readouterr().err == ""


def test_require_commit_false_blocks(capsys):
    assert require_commit(False, operation="hl alerts purge") is False
    err = capsys.readouterr().err
    assert "[DRY-RUN]" in err
    assert "hl alerts purge" in err
    assert "--commit" in err


def test_require_commit_invokes_preview():
    called = []
    require_commit(False, operation="op", on_dry_run=lambda: called.append(1))
    assert called == [1]


def test_require_commit_skips_preview_on_commit():
    called = []
    require_commit(True, operation="op", on_dry_run=lambda: called.append(1))
    assert called == []
