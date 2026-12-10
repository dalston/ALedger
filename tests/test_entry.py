"""Tests for hl.hl_entry -- EntryDraft, validation, autocomplete, commit/undo."""

from __future__ import annotations

import json
import os
import textwrap
from datetime import date, timedelta
from decimal import Decimal

import pytest

from hl.hl_entry import (
    DEFAULT_ASSET_ACCOUNT,
    DEFAULT_EXPENSE_ACCOUNT,
    EntryDraft,
    autocomplete_account,
    autocomplete_amount,
    autocomplete_description,
    build_autocomplete_index,
    categorize,
    commit_draft,
    undo_last_commit,
    validate_draft,
    _format_transaction,
    _undo_path,
)
from hl.hl_models import Posting, Transaction


# ── EntryDraft defaults ────────────────────────────────────────────────


def test_entrydraft_defaults():
    d = EntryDraft()
    assert d.date == date.today()
    assert d.description == ""
    assert d.amount is None
    assert d.asset_account == DEFAULT_ASSET_ACCOUNT
    assert d.expense_account == ""
    assert d.tags == {"manual": "true", "source": "manual"}


def test_entrydraft_tags_independent():
    """Tags dict must be a fresh instance per draft (default_factory)."""
    a = EntryDraft()
    b = EntryDraft()
    a.tags["extra"] = "x"
    assert "extra" not in b.tags


# ── validate_draft ─────────────────────────────────────────────────────


def _good_draft() -> EntryDraft:
    return EntryDraft(
        date=date.today(),
        description="Test",
        amount=Decimal("12.34"),
        expense_account="expenses:food:grocery",
    )


def test_validate_good():
    assert validate_draft(_good_draft()) == []


def test_validate_missing_date():
    d = _good_draft()
    d.date = None
    errs = validate_draft(d)
    assert any(f == "date" for f, _ in errs)


def test_validate_date_too_old():
    d = _good_draft()
    d.date = date.today() - timedelta(days=731)
    errs = validate_draft(d)
    assert any(f == "date" for f, _ in errs)


def test_validate_date_too_future():
    d = _good_draft()
    d.date = date.today() + timedelta(days=31)
    errs = validate_draft(d)
    assert any(f == "date" for f, _ in errs)


def test_validate_missing_description():
    d = _good_draft()
    d.description = ""
    errs = validate_draft(d)
    assert any(f == "description" for f, _ in errs)


def test_validate_description_too_long():
    d = _good_draft()
    d.description = "x" * 201
    errs = validate_draft(d)
    assert any(f == "description" for f, _ in errs)


def test_validate_amount_none():
    d = _good_draft()
    d.amount = None
    errs = validate_draft(d)
    assert any(f == "amount" for f, _ in errs)


def test_validate_amount_zero():
    d = _good_draft()
    d.amount = Decimal("0")
    errs = validate_draft(d)
    assert any(f == "amount" for f, _ in errs)


def test_validate_amount_negative():
    d = _good_draft()
    d.amount = Decimal("-1")
    errs = validate_draft(d)
    assert any(f == "amount" for f, _ in errs)


def test_validate_amount_too_large():
    d = _good_draft()
    d.amount = Decimal("1000001")
    errs = validate_draft(d)
    assert any(f == "amount" for f, _ in errs)


def test_validate_missing_expense():
    d = _good_draft()
    d.expense_account = ""
    errs = validate_draft(d)
    assert any(f == "expense_account" for f, _ in errs)


def test_validate_expense_no_colon():
    d = _good_draft()
    d.expense_account = "food"
    errs = validate_draft(d)
    assert any(f == "expense_account" for f, _ in errs)


def test_validate_missing_asset():
    d = _good_draft()
    d.asset_account = ""
    errs = validate_draft(d)
    assert any(f == "asset_account" for f, _ in errs)


def test_validate_asset_bad_prefix():
    d = _good_draft()
    d.asset_account = "expenses:food"
    errs = validate_draft(d)
    assert any(f == "asset_account" for f, _ in errs)


def test_validate_asset_liabilities_ok():
    d = _good_draft()
    d.asset_account = "liabilities:credit"
    assert validate_draft(d) == []


# ── _format_transaction ────────────────────────────────────────────────


def test_format_transaction_includes_tag():
    d = EntryDraft(
        date=date(2026, 4, 1),
        description="Walmart",
        amount=Decimal("12.34"),
        expense_account="expenses:food:grocery",
    )
    text = _format_transaction(d)
    assert text.startswith("2026-04-01 Walmart")
    assert "manual:true" in text
    assert "source:manual" in text
    # asset posting negative; expense positive
    assert "$-12.34" in text
    assert "$12.34" in text
    # 4-space indent on postings
    lines = text.splitlines()
    assert lines[1].startswith("    ")
    assert lines[2].startswith("    ")


def test_format_transaction_with_note():
    d = EntryDraft(
        date=date(2026, 4, 1),
        description="Walmart",
        amount=Decimal("12.34"),
        expense_account="expenses:food:grocery",
        note="weekly shop",
    )
    text = _format_transaction(d)
    assert "weekly shop" in text
    assert "manual:true" in text


# ── Autocomplete index ─────────────────────────────────────────────────


def _sample_txns():
    today = date.today().isoformat()
    return [
        Transaction(
            date=today, description="Walmart", status="", code="",
            postings=[
                Posting("expenses:food:grocery", "$10.00", ""),
                Posting("assets:bank:checking", "$-10.00", ""),
            ],
        ),
        Transaction(
            date=today, description="Walmart", status="", code="",
            postings=[
                Posting("expenses:food:grocery", "$10.00", ""),
                Posting("assets:bank:checking", "$-10.00", ""),
            ],
        ),
        Transaction(
            date=today, description="Walmart", status="", code="",
            postings=[
                Posting("expenses:food:grocery", "$10.00", ""),
                Posting("assets:bank:checking", "$-10.00", ""),
            ],
        ),
        Transaction(
            date=today, description="Shell Gas", status="", code="",
            postings=[
                Posting("expenses:transportation:fuel", "$45.00", ""),
                Posting("assets:bank:checking", "$-45.00", ""),
            ],
        ),
    ]


def test_build_autocomplete_index():
    idx = build_autocomplete_index(_sample_txns())
    assert "Walmart" in idx["descriptions"]
    assert "Shell Gas" in idx["descriptions"]
    # Walmart appears 3x => more frequent than Shell Gas
    assert idx["descriptions"][0] == "Walmart"
    assert "expenses:food:grocery" in idx["accounts"]
    # asset filtered out of desc_to_accounts
    assert "expenses:food:grocery" in idx["desc_to_accounts"]["Walmart"]
    assert "assets:bank:checking" not in idx["desc_to_accounts"]["Walmart"]


def test_autocomplete_description():
    idx = build_autocomplete_index(_sample_txns())
    res = autocomplete_description("walm", idx)
    assert "Walmart" in res
    res = autocomplete_description("", idx)
    assert "Walmart" in res


def test_autocomplete_account_filters_prefix():
    idx = build_autocomplete_index(_sample_txns())
    res = autocomplete_account("", "expenses:food:", idx)
    assert "expenses:food:grocery" in res
    assert all(a.startswith("expenses:food:") for a in res)


def test_autocomplete_amount_exact_majority():
    """When ≥3 txns share an amount, that amount wins."""
    idx = build_autocomplete_index(_sample_txns())
    amt = autocomplete_amount("Walmart", idx)
    assert amt == Decimal("10.00")


def test_autocomplete_amount_unknown_returns_none():
    idx = build_autocomplete_index(_sample_txns())
    assert autocomplete_amount("Nowhere", idx) is None


# ── categorize ─────────────────────────────────────────────────────────


def test_categorize_known():
    idx = build_autocomplete_index(_sample_txns())
    d = EntryDraft(description="Walmart")
    acct, conf, alts = categorize(d, idx)
    assert acct == "expenses:food:grocery"
    assert conf == 1.0
    assert alts == []


def test_categorize_unknown():
    idx = build_autocomplete_index(_sample_txns())
    d = EntryDraft(description="Stranger")
    acct, conf, alts = categorize(d, idx)
    assert acct == DEFAULT_EXPENSE_ACCOUNT
    assert conf == 0.0


# ── commit_draft / undo_last_commit ────────────────────────────────────


def _make_root(tmp_path) -> str:
    """Create tmp/data/<this-year>.journal and return the path."""
    data = tmp_path / "data"
    data.mkdir()
    root = data / f"{date.today().year}.journal"
    root.write_text("; year journal\n")
    return str(root)


def test_commit_draft_round_trip(tmp_path):
    root = _make_root(tmp_path)
    d = EntryDraft(
        date=date.today(),
        description="Walmart",
        amount=Decimal("9.99"),
        expense_account="expenses:food:grocery",
    )
    txn = commit_draft(d, root)
    assert txn.file_path == root
    assert txn.line_number > 0
    assert txn.end_line >= txn.line_number
    text = open(root).read()
    assert "Walmart" in text
    assert "manual:true" in text
    # Undo ring populated under <root_dir>/state/entry-undo.json
    ring_path = _undo_path(root)
    assert os.path.isfile(ring_path)
    ring = json.load(open(ring_path))
    assert len(ring) == 1
    assert ring[0]["description"] == "Walmart"


def test_commit_draft_invalid_raises(tmp_path):
    root = _make_root(tmp_path)
    d = EntryDraft()  # blank desc, no amount, no category
    with pytest.raises(ValueError):
        commit_draft(d, root)


def test_commit_draft_year_routing(tmp_path):
    """Commit dated 2025 with root=2026.journal writes to 2025.journal."""
    data = tmp_path / "data"
    data.mkdir()
    root = data / "2026.journal"
    root.write_text("; 2026\n")
    d = EntryDraft(
        date=date(2025, 6, 15),
        description="Old txn",
        amount=Decimal("5.00"),
        expense_account="expenses:food:grocery",
    )
    txn = commit_draft(d, str(root))
    expected = str(data / "2025.journal")
    assert txn.file_path == expected
    assert os.path.isfile(expected)
    assert "Old txn" in open(expected).read()
    # 2026.journal untouched (still just header)
    assert "Old txn" not in open(root).read()


def test_undo_last_commit(tmp_path):
    root = _make_root(tmp_path)
    d = EntryDraft(
        date=date.today(),
        description="ToUndo",
        amount=Decimal("1.23"),
        expense_account="expenses:food:grocery",
    )
    commit_draft(d, root)
    assert "ToUndo" in open(root).read()
    removed = undo_last_commit(root)
    assert removed is not None
    assert removed.description == "ToUndo"
    assert "ToUndo" not in open(root).read()
    # Ring now empty
    ring = json.load(open(_undo_path(root)))
    assert ring == []


def test_undo_empty_ring_returns_none(tmp_path):
    root = _make_root(tmp_path)
    assert undo_last_commit(root) is None


def test_undo_multi_commit_pop_order(tmp_path):
    root = _make_root(tmp_path)
    for i, desc in enumerate(["First", "Second", "Third"]):
        commit_draft(
            EntryDraft(
                date=date.today(),
                description=desc,
                amount=Decimal(f"{i + 1}.00"),
                expense_account="expenses:food:grocery",
            ),
            root,
        )
    # Pop in reverse order
    a = undo_last_commit(root)
    assert a.description == "Third"
    b = undo_last_commit(root)
    assert b.description == "Second"
    c = undo_last_commit(root)
    assert c.description == "First"
    text = open(root).read()
    for desc in ("First", "Second", "Third"):
        assert desc not in text
