"""Tests for hl.hl_state.RingBuffer."""

from __future__ import annotations

import json

import pytest

from hl.hl_state import RingBuffer


def test_empty_when_missing(tmp_path):
    buf = RingBuffer(str(tmp_path / "missing.json"), maxlen=5)
    assert buf.read() == []
    assert len(buf) == 0
    assert buf.latest() is None


def test_append_and_read(tmp_path):
    path = tmp_path / "ring.json"
    buf = RingBuffer(str(path), maxlen=10)
    buf.append({"n": 1})
    buf.append({"n": 2})
    assert buf.read() == [{"n": 1}, {"n": 2}]
    assert json.loads(path.read_text()) == [{"n": 1}, {"n": 2}]


def test_truncates_to_maxlen(tmp_path):
    buf = RingBuffer(str(tmp_path / "r.json"), maxlen=3)
    for i in range(10):
        buf.append(i)
    assert buf.read() == [7, 8, 9]
    assert len(buf) == 3


def test_persists_across_instances(tmp_path):
    path = str(tmp_path / "r.json")
    a = RingBuffer(path, maxlen=5)
    a.append("x")
    a.append("y")
    b = RingBuffer(path, maxlen=5)
    assert b.read() == ["x", "y"]
    assert b.latest() == "y"


def test_contains_finds_match(tmp_path):
    buf = RingBuffer(str(tmp_path / "r.json"), maxlen=5)
    buf.append({"name": "alpha"})
    buf.append({"name": "beta"})
    assert buf.contains(lambda e: e.get("name") == "beta")
    assert not buf.contains(lambda e: e.get("name") == "gamma")


def test_contains_requires_callable(tmp_path):
    buf = RingBuffer(str(tmp_path / "r.json"), maxlen=2)
    with pytest.raises(TypeError):
        buf.contains("not callable")


def test_clear_truncates(tmp_path):
    path = tmp_path / "r.json"
    buf = RingBuffer(str(path), maxlen=5)
    buf.append(1)
    buf.append(2)
    buf.clear()
    assert buf.read() == []
    assert json.loads(path.read_text()) == []


def test_corrupt_file_treated_as_empty(tmp_path):
    path = tmp_path / "r.json"
    path.write_text("not json {{{")
    buf = RingBuffer(str(path), maxlen=5)
    assert buf.read() == []
    # After corruption, append should overwrite cleanly.
    buf.append("new")
    assert buf.read() == ["new"]


def test_non_list_payload_treated_as_empty(tmp_path):
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"not": "a list"}))
    buf = RingBuffer(str(path), maxlen=5)
    assert buf.read() == []


def test_maxlen_validation():
    with pytest.raises(ValueError):
        RingBuffer("/tmp/x", maxlen=0)
    with pytest.raises(ValueError):
        RingBuffer("/tmp/x", maxlen=-1)
    with pytest.raises(ValueError):
        RingBuffer("/tmp/x", maxlen="five")  # type: ignore[arg-type]


def test_read_returns_copy(tmp_path):
    buf = RingBuffer(str(tmp_path / "r.json"), maxlen=5)
    buf.append(1)
    snap = buf.read()
    snap.append(999)
    # Mutating the snapshot does not affect the on-disk ring.
    assert buf.read() == [1]


def test_atomic_write_no_partial_on_failure(tmp_path, monkeypatch):
    """If the underlying write fails, the file is unchanged."""
    path = tmp_path / "r.json"
    buf = RingBuffer(str(path), maxlen=3)
    buf.append("good")

    import os
    real_replace = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("boom")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    with pytest.raises(OSError):
        buf.append("BAD")
    monkeypatch.setattr(os, "replace", real_replace)
    # Original entry intact
    assert buf.read() == ["good"]
