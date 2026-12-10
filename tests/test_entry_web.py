"""Tests for Quick Data Entry endpoints on WebDataProvider.

Uses a real on-disk journal under tmp_path so commit/undo round-trips
exercise the full hl_entry write path. Follows tests/test_web_api.py
patterns (mock resolve_journal/collect_all_transactions for cheap
init), but for entry tests we re-point ``_journal_path`` to a real
file and call ``reload()``.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from hl.hl_web_api import WebDataProvider


# ── helpers ─────────────────────────────────────────────────────────


def _make_root(tmp_path) -> str:
    """Create data/<year>.journal under tmp_path; return year-file path.

    ``resolve_year_file`` only routes between year-named siblings, so the
    provider's journal_path must itself be the year file (not a
    main.journal wrapper) for writes to land in the expected location.
    """
    year = date.today().year
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    journal = data_dir / f"{year}.journal"
    journal.write_text("; year file\n", encoding="utf-8")
    return str(journal)


def _make_provider(journal_path: str) -> WebDataProvider:
    """Init provider then re-bind journal path to the real file."""
    with patch(
        "hl.hl_web_api.resolve_journal", return_value=journal_path,
    ), patch(
        "hl.hl_web_api.collect_all_transactions", return_value=[],
    ), patch(
        "hl.hl_web_api.collect_accounts", return_value=[],
    ):
        provider = WebDataProvider(journal_path=journal_path)
    return provider


def _good_body(**overrides) -> dict:
    body = {
        "date": date.today().isoformat(),
        "description": "Test Coffee Shop",
        "amount": "4.50",
        "asset_account": "assets:bank:prosperity:YMaximum-x0697",
        "expense_account": "expenses:food:coffee",
        "note": "",
    }
    body.update(overrides)
    return body


# ── get_entry_defaults ─────────────────────────────────────────────


def test_defaults_returns_draft(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.get_entry_defaults()
    assert out["ok"] is True
    assert "draft" in out and isinstance(out["draft"], dict)
    assert out["draft"]["date"] == date.today().isoformat()


def test_defaults_with_category(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.get_entry_defaults(category="expenses:food:dining")
    assert out["ok"] is True
    assert out["draft"]["expense_account"] == "expenses:food:dining"


def test_defaults_with_date(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    d = (date.today() - timedelta(days=3)).isoformat()
    out = p.get_entry_defaults(date_str=d)
    assert out["ok"] is True
    assert out["draft"]["date"] == d


# ── entry_autocomplete ─────────────────────────────────────────────


def test_autocomplete_unknown_field(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_autocomplete("bogus", "x")
    assert out["ok"] is False
    assert "Unknown" in out["error"]


def test_autocomplete_description(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_autocomplete("description", "test")
    assert out["ok"] is True
    assert out["field"] == "description"
    assert isinstance(out["suggestions"], list)


def test_autocomplete_account_uses_prefix(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_autocomplete(
        "account", "food", context={"prefix": "expenses:"},
    )
    assert out["ok"] is True
    assert isinstance(out["suggestions"], list)


def test_autocomplete_amount_returns_list(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_autocomplete(
        "amount", "", context={"description": "Nothing matches"},
    )
    assert out["ok"] is True
    assert isinstance(out["suggestions"], list)


# ── entry_preview ──────────────────────────────────────────────────


def test_preview_valid_returns_journal_text(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_preview(_good_body())
    assert out["ok"] is True
    assert out["journal_text"]
    assert "Test Coffee Shop" in out["journal_text"]
    assert out["errors"] == []


def test_preview_invalid_returns_errors(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_preview(_good_body(description="", amount="0"))
    assert out["ok"] is False
    fields = {e["field"] for e in out["errors"]}
    assert "description" in fields
    assert "amount" in fields


# ── entry_commit + reload ──────────────────────────────────────────


def test_commit_writes_to_journal(tmp_path):
    root = _make_root(tmp_path)
    p = _make_provider(root)
    out = p.entry_commit(_good_body())
    assert out["ok"] is True
    assert "transaction" in out
    assert "undo_token" in out and out["undo_token"]
    year_file = (
        tmp_path / "data" / f"{date.today().year}.journal"
    )
    text = year_file.read_text(encoding="utf-8")
    assert "Test Coffee Shop" in text
    assert "manual:true" in text


def test_commit_invalid_returns_error(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_commit(_good_body(amount="0"))
    assert out["ok"] is False
    assert "amount" in out["error"].lower()


def test_commit_no_journal_returns_error(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    p._journal_path = ""
    out = p.entry_commit(_good_body())
    assert out["ok"] is False


def test_commit_tags_manual_default(tmp_path):
    root = _make_root(tmp_path)
    p = _make_provider(root)
    body = _good_body()
    body.pop("tags", None)
    out = p.entry_commit(body)
    assert out["ok"] is True
    year_file = tmp_path / "data" / f"{date.today().year}.journal"
    text = year_file.read_text(encoding="utf-8")
    assert "manual:true" in text
    assert "source:manual" in text


# ── entry_undo ─────────────────────────────────────────────────────


def test_undo_empty_ring(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.entry_undo()
    assert out["ok"] is False
    assert "undo" in out["error"].lower() or "nothing" in out["error"].lower()


def test_undo_after_commit_round_trip(tmp_path):
    root = _make_root(tmp_path)
    p = _make_provider(root)
    commit = p.entry_commit(_good_body())
    assert commit["ok"]
    token = commit["undo_token"]
    out = p.entry_undo(token)
    assert out["ok"] is True
    year_file = tmp_path / "data" / f"{date.today().year}.journal"
    text = year_file.read_text(encoding="utf-8")
    assert "Test Coffee Shop" not in text


def test_undo_bad_token_rejected(tmp_path):
    root = _make_root(tmp_path)
    p = _make_provider(root)
    p.entry_commit(_good_body())
    out = p.entry_undo("not-a-real-token:9999")
    assert out["ok"] is False
    assert "token" in out["error"].lower()


def test_undo_no_token_pops_latest(tmp_path):
    root = _make_root(tmp_path)
    p = _make_provider(root)
    p.entry_commit(_good_body(description="First"))
    p.entry_commit(_good_body(description="Second"))
    out = p.entry_undo()
    assert out["ok"] is True
    year_file = tmp_path / "data" / f"{date.today().year}.journal"
    text = year_file.read_text(encoding="utf-8")
    assert "Second" not in text
    assert "First" in text


# ── get_recent_entries ─────────────────────────────────────────────


def test_recent_entries_empty(tmp_path):
    p = _make_provider(_make_root(tmp_path))
    out = p.get_recent_entries()
    assert out["ok"] is True
    assert out["entries"] == []


def test_recent_entries_after_commits(tmp_path):
    root = _make_root(tmp_path)
    p = _make_provider(root)
    p.entry_commit(_good_body(description="Alpha"))
    p.entry_commit(_good_body(description="Beta"))
    out = p.get_recent_entries()
    assert out["ok"] is True
    assert len(out["entries"]) == 2
    descs = [e["description"] for e in out["entries"]]
    assert "Alpha" in descs and "Beta" in descs


def test_recent_entries_limit(tmp_path):
    root = _make_root(tmp_path)
    p = _make_provider(root)
    for i in range(5):
        p.entry_commit(_good_body(description=f"Entry {i}"))
    out = p.get_recent_entries(limit=3)
    assert out["ok"] is True
    assert len(out["entries"]) == 3


def test_recent_entries_excludes_non_manual(tmp_path):
    """Entries without manual:true tag are filtered out."""
    root = _make_root(tmp_path)
    p = _make_provider(root)
    year_file = tmp_path / "data" / f"{date.today().year}.journal"
    with year_file.open("a", encoding="utf-8") as fh:
        fh.write("\n2026-01-01 Imported Vendor\n")
        fh.write("    expenses:food:grocery   $12.34\n")
        fh.write("    assets:bank:prosperity:YMaximum-x0697   $-12.34\n")
    p.reload()
    out = p.get_recent_entries()
    assert out["ok"] is True
    descs = [e["description"] for e in out["entries"]]
    assert "Imported Vendor" not in descs
