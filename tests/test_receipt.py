"""Tests for hl.hl_receipt and hl.hl_receipt_parse (Step 6.4)."""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

import pytest

from hl.hl_receipt import (
    OCRUnavailableError,
    RECEIPTS_SUBDIR,
    SUPPORTED_EXTENSIONS,
    extract_text,
    save_receipt_image,
    slugify_merchant,
)
from hl.hl_receipt_parse import ReceiptCandidate, parse_receipt


# ── slugify_merchant ──────────────────────────────────────────────────


def test_slugify_basic():
    assert slugify_merchant("Walmart") == "walmart"


def test_slugify_special_chars():
    assert slugify_merchant("Trader Joe's #123") == "trader-joe-s-123"


def test_slugify_collapses_runs():
    assert slugify_merchant("  ---FOO!!!BAR---  ") == "foo-bar"


def test_slugify_empty():
    assert slugify_merchant("") == "receipt"


def test_slugify_only_punctuation():
    assert slugify_merchant("!!!") == "receipt"


def test_slugify_truncates_to_40_chars():
    long = "A" * 100
    out = slugify_merchant(long)
    assert len(out) <= 40
    assert out == "a" * 40


def test_slugify_no_trailing_dash_after_truncate():
    name = "x" * 39 + "----yyyy"
    out = slugify_merchant(name)
    assert not out.endswith("-")


def test_slugify_lowercases():
    assert slugify_merchant("ABC DEF") == "abc-def"


# ── save_receipt_image ────────────────────────────────────────────────


def _make_image(parent, name="r.jpg", content=b"FAKE-IMAGE-DATA"):
    parent.mkdir(parents=True, exist_ok=True)
    p = parent / name
    p.write_bytes(content)
    return str(p)


def test_save_receipt_image_creates_year_subdir(tmp_path):
    src = _make_image(tmp_path / "src", "receipt.jpg")
    journal = tmp_path / "journal"
    journal.mkdir()
    abs_path, rel = save_receipt_image(
        src, str(journal), date(2026, 4, 30), "Walmart",
    )
    assert os.path.isfile(abs_path)
    assert rel == os.path.join(RECEIPTS_SUBDIR, "2026", "2026-04-30-walmart.jpg")
    assert abs_path.startswith(str(journal))


def test_save_receipt_image_preserves_bytes(tmp_path):
    payload = b"\x00\x01\x02image-bytes\xff"
    src = _make_image(tmp_path / "src", "in.png", payload)
    journal = tmp_path / "j"
    journal.mkdir()
    abs_path, _ = save_receipt_image(
        src, str(journal), date(2026, 1, 5), "Costco",
    )
    assert open(abs_path, "rb").read() == payload


def test_save_receipt_image_default_date_is_today(tmp_path):
    src = _make_image(tmp_path / "src", "x.jpg")
    journal = tmp_path / "j"
    journal.mkdir()
    _, rel = save_receipt_image(src, str(journal), None, "Foo")
    assert f"/{date.today().year:04d}/" in rel.replace(os.sep, "/")
    assert date.today().isoformat() in rel


def test_save_receipt_image_collision_appends_counter(tmp_path):
    src = _make_image(tmp_path / "src", "a.jpg")
    journal = tmp_path / "j"
    journal.mkdir()
    _, rel1 = save_receipt_image(src, str(journal), date(2026, 4, 30), "Walmart")
    _, rel2 = save_receipt_image(src, str(journal), date(2026, 4, 30), "Walmart")
    _, rel3 = save_receipt_image(src, str(journal), date(2026, 4, 30), "Walmart")
    assert rel1.endswith("2026-04-30-walmart.jpg")
    assert rel2.endswith("2026-04-30-walmart-2.jpg")
    assert rel3.endswith("2026-04-30-walmart-3.jpg")


def test_save_receipt_image_unsupported_ext_falls_back_to_jpg(tmp_path):
    src = _make_image(tmp_path / "src", "weird.xyz")
    journal = tmp_path / "j"
    journal.mkdir()
    _, rel = save_receipt_image(src, str(journal), date(2026, 4, 30), "M")
    assert rel.endswith(".jpg")


def test_save_receipt_image_supported_extensions_kept(tmp_path):
    journal = tmp_path / "j"
    journal.mkdir()
    for i, ext in enumerate(SUPPORTED_EXTENSIONS):
        src = _make_image(tmp_path / "src", f"r{i}{ext}", b"x")
        _, rel = save_receipt_image(
            src, str(journal), date(2026, 4, 30), f"merch{i}",
        )
        assert rel.endswith(ext), f"{ext} not preserved: {rel}"


def test_save_receipt_image_missing_source_raises(tmp_path):
    journal = tmp_path / "j"
    journal.mkdir()
    with pytest.raises(FileNotFoundError):
        save_receipt_image(
            str(tmp_path / "nope.jpg"), str(journal), date(2026, 4, 30), "x",
        )


def test_save_receipt_image_journal_root_as_file(tmp_path):
    """journal_root may be a file path (e.g. main.journal); use parent dir."""
    src = _make_image(tmp_path / "src", "a.jpg")
    journal_file = tmp_path / "main.journal"
    journal_file.write_text("; empty\n")
    abs_path, rel = save_receipt_image(
        src, str(journal_file), date(2026, 4, 30), "X",
    )
    assert abs_path.startswith(str(tmp_path))
    assert "data/receipts/2026" in abs_path.replace(os.sep, "/")
    assert os.path.isfile(abs_path)


def test_save_receipt_image_no_partial_on_fsync_error(tmp_path):
    """If copy fails mid-way, no leftover destination file should remain."""
    src = _make_image(tmp_path / "src", "a.jpg")
    journal = tmp_path / "j"
    journal.mkdir()

    real_copyfileobj = __import__("shutil").copyfileobj

    def boom(*a, **kw):
        raise OSError("disk full")

    with mock.patch("hl.hl_receipt.shutil.copyfileobj", side_effect=boom):
        with pytest.raises(OSError):
            save_receipt_image(
                src, str(journal), date(2026, 4, 30), "Walmart",
            )
    year_dir = journal / RECEIPTS_SUBDIR / "2026"
    if year_dir.exists():
        # No final file, no leftover .tmp
        leftovers = list(year_dir.iterdir())
        assert leftovers == [], f"leftovers: {leftovers}"

    # Sanity: real copyfileobj still imported (no global pollution)
    assert __import__("shutil").copyfileobj is real_copyfileobj


# ── extract_text ──────────────────────────────────────────────────────


def test_extract_text_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        extract_text(str(tmp_path / "nope.png"))


def test_extract_text_ocr_unavailable(tmp_path, monkeypatch):
    src = tmp_path / "x.jpg"
    src.write_bytes(b"data")
    # Force ImportError for pytesseract
    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) \
        else __builtins__.__import__

    def fake_import(name, *args, **kwargs):
        if name in ("pytesseract", "PIL"):
            raise ImportError(f"no {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    with pytest.raises(OCRUnavailableError):
        extract_text(str(src))


def test_extract_text_uses_pytesseract(tmp_path, monkeypatch):
    src = tmp_path / "x.jpg"
    src.write_bytes(b"data")

    fake_pytesseract = mock.MagicMock()
    fake_pytesseract.image_to_string.return_value = "RECEIPT TEXT\n"
    fake_pytesseract.TesseractError = Exception

    fake_image_obj = mock.MagicMock()
    fake_image_obj.__enter__ = lambda self: self
    fake_image_obj.__exit__ = lambda *a: False
    fake_pil = mock.MagicMock()
    fake_pil.Image.open.return_value = fake_image_obj

    monkeypatch.setitem(sys.modules, "pytesseract", fake_pytesseract)
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", fake_pil.Image)

    out = extract_text(str(src))
    assert out == "RECEIPT TEXT\n"
    fake_pytesseract.image_to_string.assert_called_once()


def test_extract_text_pdf_path(tmp_path, monkeypatch):
    src = tmp_path / "x.pdf"
    src.write_bytes(b"%PDF-1.4")

    fake_pytesseract = mock.MagicMock()
    fake_pytesseract.image_to_string.return_value = "PDF TEXT"
    fake_pytesseract.TesseractError = Exception

    fake_pil = mock.MagicMock()

    monkeypatch.setitem(sys.modules, "pytesseract", fake_pytesseract)
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", fake_pil.Image)

    out = extract_text(str(src))
    assert out == "PDF TEXT"
    # PDF path passes the path string directly, not a PIL Image
    fake_pytesseract.image_to_string.assert_called_once_with(str(src))


def test_extract_text_pdf_failure_raises_oserror(tmp_path, monkeypatch):
    src = tmp_path / "x.pdf"
    src.write_bytes(b"%PDF-1.4")

    class TessErr(Exception):
        pass

    fake_pytesseract = mock.MagicMock()
    fake_pytesseract.TesseractError = TessErr
    fake_pytesseract.image_to_string.side_effect = TessErr("boom")

    fake_pil = mock.MagicMock()

    monkeypatch.setitem(sys.modules, "pytesseract", fake_pytesseract)
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", fake_pil.Image)

    with pytest.raises(OSError):
        extract_text(str(src))


# ── parse_receipt: empty / trivial ────────────────────────────────────


def test_parse_empty_returns_empty_candidate():
    c = parse_receipt("")
    assert isinstance(c, ReceiptCandidate)
    assert c.merchant == ""
    assert c.date is None
    assert c.amount is None
    assert c.line_items == []
    assert all(v == 0.0 for v in c.confidence.values()) or c.confidence == {}


def test_parse_whitespace_only():
    c = parse_receipt("   \n\n  \t\n")
    assert c.merchant == ""
    assert c.amount is None


# ── parse_receipt: amount ─────────────────────────────────────────────


def test_parse_total_line_high_confidence():
    text = "Some store\nItem A   1.00\nTOTAL  $42.99\n"
    c = parse_receipt(text)
    assert c.amount == Decimal("42.99")
    assert c.confidence["amount"] >= 0.9


def test_parse_amount_due_recognized():
    text = "Foo\nAmount Due:  $12.34\n"
    c = parse_receipt(text)
    assert c.amount == Decimal("12.34")


def test_parse_balance_due_recognized():
    text = "X\nBalance Due  $5.00\n"
    c = parse_receipt(text)
    assert c.amount == Decimal("5.00")


def test_parse_grand_total_recognized():
    text = "X\nGrand Total  $99.95\n"
    c = parse_receipt(text)
    assert c.amount == Decimal("99.95")


def test_parse_amount_with_thousands_separator():
    text = "X\nTOTAL  $1,234.56\n"
    c = parse_receipt(text)
    assert c.amount == Decimal("1234.56")


def test_parse_falls_back_to_largest_amount_in_tail():
    # No explicit TOTAL line; largest amount in last third should win.
    text = (
        "Header\nItem A  $1.00\nItem B  $2.00\n"
        "Item C  $3.00\nFooter1 $4.00\nFooter2 $50.00\nFooter3 $10.00\n"
    )
    c = parse_receipt(text)
    assert c.amount == Decimal("50.00")
    assert c.confidence["amount"] < 0.9


def test_parse_no_amount_when_none():
    c = parse_receipt("just words\nno numbers here\n")
    assert c.amount is None
    assert c.confidence["amount"] == 0.0


# ── parse_receipt: date ───────────────────────────────────────────────


def test_parse_iso_date():
    today = date.today()
    iso = (today - timedelta(days=3)).isoformat()
    c = parse_receipt(f"X\nDate: {iso}\nTOTAL $1.00\n")
    assert c.date == date.fromisoformat(iso)
    assert c.confidence["date"] >= 0.8


def test_parse_us_date_4digit_year():
    today = date.today()
    d = today - timedelta(days=10)
    text = f"X\n{d.month:02d}/{d.day:02d}/{d.year}\nTOTAL $1.00\n"
    c = parse_receipt(text)
    assert c.date == d


def test_parse_us_date_2digit_year():
    today = date.today()
    d = date(today.year, max(1, today.month - 1), 15) if today.month > 1 \
        else date(today.year - 1, 12, 15)
    yy = d.year % 100
    text = f"X\n{d.month}/{d.day}/{yy:02d}\nTOTAL $1.00\n"
    c = parse_receipt(text)
    assert c.date == d


def test_parse_month_name_date():
    today = date.today()
    d = today - timedelta(days=20)
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    text = f"X\n{months[d.month-1]} {d.day}, {d.year}\nTOTAL $1.00\n"
    c = parse_receipt(text)
    assert c.date == d


def test_parse_rejects_far_future_date():
    far = (date.today() + timedelta(days=365)).isoformat()
    c = parse_receipt(f"X\n{far}\nTOTAL $1.00\n")
    assert c.date is None


def test_parse_rejects_pre_2000_date():
    c = parse_receipt("X\n1999-12-31\nTOTAL $1.00\n")
    assert c.date is None


def test_parse_rejects_old_date():
    c = parse_receipt("X\n2000-01-01\nTOTAL $1.00\n")
    # >5 years old from "today"; must be rejected
    assert c.date is None


def test_parse_invalid_date_components():
    # 13/45/2026 has invalid month/day; should be skipped
    c = parse_receipt("X\n13/45/2026\nTOTAL $1.00\n")
    assert c.date is None


# ── parse_receipt: merchant ───────────────────────────────────────────


def test_parse_merchant_picks_first_textual_line():
    text = "WALMART SUPERCENTER\n123 Main St\nTOTAL $5.00\n"
    c = parse_receipt(text)
    assert c.merchant == "WALMART SUPERCENTER"
    assert c.confidence["merchant"] >= 0.55


def test_parse_merchant_skips_addresses():
    text = "456 Maple Ave\nTrader Joes\nCity TX 78701\nTOTAL $5.00\n"
    c = parse_receipt(text)
    assert c.merchant == "Trader Joes"


def test_parse_merchant_skips_amount_lines():
    text = "$$$ JUNK $$$\nItem  $9.99\nReal Store\nTOTAL $1.00\n"
    c = parse_receipt(text)
    # First textual non-amount line wins
    assert "Real" in c.merchant or c.merchant == "$$$ JUNK $$$"


def test_parse_merchant_uppercase_higher_confidence():
    text_upper = "BIG MART\nItem A  $1.00\nTOTAL $1.00\n"
    text_lower = "Big Mart and friends co\nItem A  $1.00\nTOTAL $1.00\n"
    cu = parse_receipt(text_upper)
    cl = parse_receipt(text_lower)
    assert cu.confidence["merchant"] >= cl.confidence["merchant"]


def test_parse_merchant_empty_when_unparseable():
    text = "\n\n12345\n   \n"
    c = parse_receipt(text)
    assert c.merchant == ""
    assert c.confidence["merchant"] == 0.0


# ── parse_receipt: line items ─────────────────────────────────────────


def test_parse_line_items_basic():
    text = (
        "STORE NAME\n"
        "Apples         2.50\n"
        "Bread          3.99\n"
        "Milk           4.25\n"
        "TOTAL         10.74\n"
    )
    c = parse_receipt(text)
    descs = [d for d, _ in c.line_items]
    amts = [a for _, a in c.line_items]
    assert "Apples" in descs
    assert "Bread" in descs
    assert "Milk" in descs
    assert Decimal("2.50") in amts
    assert c.confidence["line_items"] > 0.0


def test_parse_line_items_skips_total_subtotal_tax():
    text = (
        "STORE\n"
        "Apples         2.50\n"
        "Subtotal       2.50\n"
        "Tax            0.20\n"
        "TOTAL          2.70\n"
    )
    c = parse_receipt(text)
    descs = [d.lower() for d, _ in c.line_items]
    assert "apples" in descs
    assert "subtotal" not in descs
    assert "tax" not in descs
    assert "total" not in descs


def test_parse_line_items_empty_when_none():
    c = parse_receipt("STORE\nTOTAL $5.00\n")
    assert c.line_items == []
    assert c.confidence["line_items"] == 0.0


# ── parse_receipt: full happy path & to_dict ──────────────────────────


def test_parse_full_walmart_like_receipt():
    today = date.today() - timedelta(days=2)
    text = (
        "WALMART SUPERCENTER\n"
        "123 Main St\n"
        "Bentonville AR 72712\n"
        f"{today.isoformat()}\n"
        "Bananas        1.29\n"
        "Bread          2.50\n"
        "Eggs           3.99\n"
        "Subtotal       7.78\n"
        "Tax            0.62\n"
        "TOTAL  $8.40\n"
        "Thank you for shopping\n"
    )
    c = parse_receipt(text)
    assert c.merchant == "WALMART SUPERCENTER"
    assert c.date == today
    assert c.amount == Decimal("8.40")
    assert len(c.line_items) >= 3
    # All confidences populated
    assert set(c.confidence.keys()) == {
        "merchant", "date", "amount", "line_items",
    }
    # Round-trip via to_dict
    d = c.to_dict()
    assert d["merchant"] == "WALMART SUPERCENTER"
    assert d["date"] == today.isoformat()
    assert d["amount"] == "8.40"
    assert isinstance(d["line_items"], list)
    assert all(
        set(it.keys()) == {"description", "amount"} for it in d["line_items"]
    )


def test_to_dict_handles_none_fields():
    c = ReceiptCandidate()
    d = c.to_dict()
    assert d["date"] is None
    assert d["amount"] is None
    assert d["line_items"] == []
    assert d["merchant"] == ""


def test_parse_preserves_raw_text():
    text = "Some receipt text\nTOTAL $1.00\n"
    c = parse_receipt(text)
    assert c.raw_text == text


# ── parse_receipt._parse: cli main ────────────────────────────────────


def test_parse_cli_help(capsys):
    from hl.hl_receipt_parse import main
    rc = main(["--help"])
    assert rc == 0


def test_parse_cli_missing_file(tmp_path, capsys):
    from hl.hl_receipt_parse import main
    rc = main([str(tmp_path / "nope.txt")])
    assert rc == 1


def test_parse_cli_round_trip(tmp_path, capsys):
    from hl.hl_receipt_parse import main
    text_file = tmp_path / "ocr.txt"
    text_file.write_text("STORE\nTOTAL $9.99\n")
    rc = main([str(text_file)])
    assert rc == 0
    captured = capsys.readouterr()
    assert "9.99" in captured.out
