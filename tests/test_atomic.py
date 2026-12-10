"""Tests for hl.hl_atomic."""

from __future__ import annotations

import json
import os

import pytest

from hl.hl_atomic import (
    atomic_write_bytes,
    atomic_write_json,
    atomic_write_text,
)


# ── atomic_write_text ─────────────────────────────────────────────────


def test_text_writes_content(tmp_path):
    target = tmp_path / "out.txt"
    atomic_write_text(str(target), "hello\nworld\n")
    assert target.read_text() == "hello\nworld\n"


def test_text_creates_parent_dirs(tmp_path):
    target = tmp_path / "nested" / "deep" / "x.txt"
    atomic_write_text(str(target), "ok")
    assert target.read_text() == "ok"


def test_text_overwrites_existing(tmp_path):
    target = tmp_path / "out.txt"
    target.write_text("old contents")
    atomic_write_text(str(target), "new")
    assert target.read_text() == "new"


def test_text_rejects_bytes(tmp_path):
    with pytest.raises(TypeError):
        atomic_write_text(str(tmp_path / "x"), b"bytes")


def test_text_no_temp_files_left_after_success(tmp_path):
    atomic_write_text(str(tmp_path / "a.txt"), "content")
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.startswith(".tmp")]
    assert leftovers == []


def test_text_cleans_up_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "x.txt"

    def boom(*_a, **_k):
        raise OSError("simulated rename failure")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="simulated"):
        atomic_write_text(str(target), "data")
    # Original target absent and no .tmp leftovers
    assert not target.exists()
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.startswith(".tmp")]
    assert leftovers == []


def test_text_preserves_original_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "x.txt"
    target.write_text("ORIGINAL")

    def boom(*_a, **_k):
        raise OSError("nope")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic_write_text(str(target), "REPLACEMENT")
    assert target.read_text() == "ORIGINAL"


def test_text_unicode(tmp_path):
    target = tmp_path / "u.txt"
    atomic_write_text(str(target), "héllo — 世界\n")
    assert target.read_text(encoding="utf-8") == "héllo — 世界\n"


def test_text_no_newline_translation(tmp_path):
    target = tmp_path / "n.txt"
    atomic_write_text(str(target), "a\nb\n")
    raw = target.read_bytes()
    assert raw == b"a\nb\n"


# ── atomic_write_bytes ────────────────────────────────────────────────


def test_bytes_roundtrip(tmp_path):
    target = tmp_path / "data.bin"
    payload = bytes(range(256))
    atomic_write_bytes(str(target), payload)
    assert target.read_bytes() == payload


def test_bytes_rejects_str(tmp_path):
    with pytest.raises(TypeError):
        atomic_write_bytes(str(tmp_path / "x"), "not bytes")


def test_bytes_accepts_bytearray(tmp_path):
    target = tmp_path / "ba.bin"
    atomic_write_bytes(str(target), bytearray(b"abc"))
    assert target.read_bytes() == b"abc"


# ── atomic_write_json ─────────────────────────────────────────────────


def test_json_roundtrip(tmp_path):
    target = tmp_path / "x.json"
    obj = {"a": 1, "b": [1, 2, 3], "c": "hi"}
    atomic_write_json(str(target), obj)
    assert json.loads(target.read_text()) == obj


def test_json_trailing_newline(tmp_path):
    target = tmp_path / "x.json"
    atomic_write_json(str(target), {"k": "v"})
    assert target.read_text().endswith("\n")


def test_json_uses_default_str_for_non_serializable(tmp_path):
    from decimal import Decimal
    target = tmp_path / "d.json"
    atomic_write_json(str(target), {"amt": Decimal("1.23")})
    assert json.loads(target.read_text()) == {"amt": "1.23"}


# ── atomic_write_yaml ─────────────────────────────────────────────────


def test_yaml_roundtrip(tmp_path):
    yaml = pytest.importorskip("yaml")
    from hl.hl_atomic import atomic_write_yaml
    target = tmp_path / "x.yaml"
    obj = {"name": "foo", "items": [1, 2]}
    atomic_write_yaml(str(target), obj)
    assert yaml.safe_load(target.read_text()) == obj


def test_yaml_trailing_newline(tmp_path):
    pytest.importorskip("yaml")
    from hl.hl_atomic import atomic_write_yaml
    target = tmp_path / "x.yaml"
    atomic_write_yaml(str(target), {"k": "v"})
    assert target.read_text().endswith("\n")
