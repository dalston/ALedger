"""Tests for /api/receipt route and WebDataProvider.process_receipt."""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

from hl.hl_web_api import WebDataProvider
from hl.hl_receipt import OCRUnavailableError


def _make_journal(tmp_path):
    year = date.today().year
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    journal = data_dir / f"{year}.journal"
    journal.write_text("; year file\n", encoding="utf-8")
    return str(journal)


def _make_provider(journal_path):
    with patch("hl.hl_web_api.resolve_journal", return_value=journal_path), \
         patch("hl.hl_web_api.collect_all_transactions", return_value=[]), \
         patch("hl.hl_web_api.collect_accounts", return_value=[]):
        return WebDataProvider(journal_path=journal_path)


def test_process_receipt_returns_candidate(tmp_path, monkeypatch):
    p = _make_provider(_make_journal(tmp_path))
    sample = (
        "WALMART STORE #1234\n"
        "01/15/2026\n"
        "Bread       $3.49\n"
        "Milk        $4.50\n"
        "TOTAL       $7.99\n"
    )
    monkeypatch.setattr("hl.hl_receipt.extract_text", lambda path: sample)
    out = p.process_receipt(b"\xff\xd8\xff\xe0fake-jpeg-bytes", "receipt.jpg")
    assert out["ok"] is True
    assert "candidate" in out
    assert "receipt_path" in out
    assert out["receipt_path"].startswith("data/receipts/")
    assert out["receipt_path"].endswith(".jpg")
    cand = out["candidate"]
    assert "7.99" in str(cand.get("amount"))


def test_process_receipt_ocr_unavailable(tmp_path, monkeypatch):
    p = _make_provider(_make_journal(tmp_path))

    def boom(path):
        raise OCRUnavailableError("pytesseract missing")

    monkeypatch.setattr("hl.hl_receipt.extract_text", boom)
    out = p.process_receipt(b"\xff\xd8\xff\xe0fake", "receipt.jpg")
    assert out["ok"] is False
    assert out.get("code") == "ocr_unavailable"


def test_process_receipt_unsupported_ext(tmp_path):
    p = _make_provider(_make_journal(tmp_path))
    out = p.process_receipt(b"hello", "notes.txt")
    assert out["ok"] is False
    assert "Unsupported" in out["error"]


def test_process_receipt_empty_upload(tmp_path):
    p = _make_provider(_make_journal(tmp_path))
    out = p.process_receipt(b"", "receipt.jpg")
    assert out["ok"] is False
    assert "Empty" in out["error"]


def test_process_receipt_no_journal(tmp_path):
    with patch("hl.hl_web_api.resolve_journal", return_value=""), \
         patch("hl.hl_web_api.collect_all_transactions", return_value=[]), \
         patch("hl.hl_web_api.collect_accounts", return_value=[]):
        p = WebDataProvider(journal_path="")
    out = p.process_receipt(b"x", "receipt.jpg")
    assert out["ok"] is False


def test_receipt_path_added_as_tag(tmp_path):
    """_dict_to_draft should embed receipt_path into tags['receipt']."""
    p = _make_provider(_make_journal(tmp_path))
    draft = p._dict_to_draft({
        "date": date.today().isoformat(),
        "description": "Test",
        "amount": "5.00",
        "expense_account": "expenses:food",
        "asset_account": "assets:bank:test",
        "receipt_path": "data/receipts/2026/2026-01-15-walmart.jpg",
    })
    assert draft.tags.get("receipt") == \
        "data/receipts/2026/2026-01-15-walmart.jpg"
    assert draft.tags.get("manual") == "true"


def test_receipt_path_omitted_when_blank(tmp_path):
    p = _make_provider(_make_journal(tmp_path))
    draft = p._dict_to_draft({
        "date": date.today().isoformat(),
        "description": "Test",
        "amount": "5.00",
        "expense_account": "expenses:food",
        "asset_account": "assets:bank:test",
    })
    assert "receipt" not in draft.tags
