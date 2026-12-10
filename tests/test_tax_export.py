"""Tests for Step 9 — Tax-Time Export Bundle."""
from __future__ import annotations

import csv
import os
import sys
from decimal import Decimal

import pytest

PROJECT_LIB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib",
)
if PROJECT_LIB not in sys.path:
    sys.path.insert(0, PROJECT_LIB)

from hl.hl_models import Posting, Transaction  # noqa: E402
from hl.hl_tax_export import build_tax_bundle  # noqa: E402
from hl.hl_tax_render import (  # noqa: E402
    copy_receipts,
    render_bundle,
    render_csv_files,
    render_summary_text,
)


def _txn(date, payee, postings, tags=None):
    t = Transaction(date=date, description=payee, status="", code="")
    t.postings = [Posting(account=a, amount=amt, raw="") for a, amt in postings]
    if tags:
        t.tags = dict(tags)
    return t


@pytest.fixture
def sample_txns():
    return [
        _txn("2025-01-15", "Red Cross",
             [("assets:bank:checking", "$-100.00"),
              ("expenses:giving:charity", "$100.00")]),
        _txn("2025-06-20", "Red Cross",
             [("assets:bank:checking", "$-50.00"),
              ("expenses:giving:charity", "$50.00")]),
        _txn("2025-03-01", "Local Food Bank",
             [("assets:bank:checking", "$-200.00"),
              ("expenses:giving:charity", "$200.00")]),
        _txn("2025-02-10", "City Hospital",
             [("assets:bank:checking", "$-450.00"),
              ("expenses:health:medical", "$450.00")],
             tags={"receipt": "receipts/hospital.pdf"}),
        _txn("2025-04-05", "Bank of America",
             [("assets:bank:checking", "$25.10"),
              ("income:interest", "$-25.10")]),
        _txn("2025-07-15", "Acme Consulting",
             [("assets:bank:checking", "$-750.00"),
              ("expenses:contractor:services", "$750.00")]),
        _txn("2025-08-01", "Smith Legal",
             [("assets:bank:checking", "$-599.00"),
              ("expenses:legal", "$599.00")]),
        _txn("2025-09-01", "Big Law LLP",
             [("assets:bank:checking", "$-2000.00"),
              ("expenses:legal", "$2000.00")]),
        _txn("2024-12-31", "Red Cross",
             [("assets:bank:checking", "$-999.00"),
              ("expenses:giving:charity", "$999.00")]),
    ]


def test_build_bundle_basic(sample_txns):
    b = build_tax_bundle(sample_txns, 2025)
    assert b.year == 2025
    assert b.charity_total == Decimal("350.00")
    assert b.medical_total == Decimal("450.00")
    assert b.interest_income == Decimal("25.10")
    payees_1099 = [a.payee for a in b.candidates_1099]
    assert "Acme Consulting" in payees_1099
    assert "Big Law LLP" in payees_1099
    assert "Smith Legal" not in payees_1099


def test_payee_dedup(sample_txns):
    b = build_tax_bundle(sample_txns, 2025)
    red_cross = [a for a in b.charity if a.payee == "Red Cross"][0]
    assert red_cross.total == Decimal("150.00")
    assert red_cross.count == 2


def test_1099_threshold(sample_txns):
    b = build_tax_bundle(sample_txns, 2025, threshold=Decimal("600"))
    totals = {a.payee: a.total for a in b.candidates_1099}
    assert totals.get("Acme Consulting") == Decimal("750.00")
    assert "Smith Legal" not in totals

    b2 = build_tax_bundle(sample_txns, 2025, threshold=Decimal("599"))
    totals2 = {a.payee: a.total for a in b2.candidates_1099}
    assert "Smith Legal" in totals2

    b3 = build_tax_bundle(sample_txns, 2025, threshold=Decimal("600.01"))
    payees3 = [a.payee for a in b3.candidates_1099]
    assert "Acme Consulting" in payees3
    assert "Smith Legal" not in payees3


def test_year_filter(sample_txns):
    b = build_tax_bundle(sample_txns, 2024)
    assert b.charity_total == Decimal("999.00")
    assert b.medical_total == Decimal("0")


def test_custom_accounts_1099(sample_txns):
    b = build_tax_bundle(
        sample_txns, 2025, accounts_1099=("expenses:contractor",),
    )
    payees = [a.payee for a in b.candidates_1099]
    assert payees == ["Acme Consulting"]


def test_charity_sorted_desc(sample_txns):
    b = build_tax_bundle(sample_txns, 2025)
    totals = [a.total for a in b.charity]
    assert totals == sorted(totals, reverse=True)


def test_render_csv_files_writes_all(tmp_path, sample_txns):
    b = build_tax_bundle(sample_txns, 2025)
    paths = render_csv_files(b, str(tmp_path))
    assert len(paths) == 4
    names = {os.path.basename(p) for p in paths}
    assert names == {
        "charity.csv", "medical.csv",
        "interest.csv", "1099_candidates.csv",
    }
    for p in paths:
        with open(p, newline="", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
            assert rows[0] == [
                "payee", "total", "count", "first_date",
                "last_date", "accounts", "receipts",
            ]


def test_csv_charity_content(tmp_path, sample_txns):
    b = build_tax_bundle(sample_txns, 2025)
    render_csv_files(b, str(tmp_path))
    with open(tmp_path / "charity.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    payees = {r["payee"]: r for r in rows}
    assert payees["Red Cross"]["total"] == "150.00"
    assert payees["Red Cross"]["count"] == "2"
    assert payees["Local Food Bank"]["total"] == "200.00"


def test_render_summary_text(tmp_path, sample_txns):
    b = build_tax_bundle(sample_txns, 2025)
    path = render_summary_text(b, str(tmp_path))
    text = open(path, encoding="utf-8").read()
    assert "2025" in text
    assert "350.00" in text
    assert "450.00" in text
    assert "25.10" in text
    assert "Acme Consulting" in text


def test_summary_is_plaintext_no_pdf(tmp_path, sample_txns):
    b = build_tax_bundle(sample_txns, 2025)
    render_summary_text(b, str(tmp_path))
    files = os.listdir(tmp_path)
    assert "summary.txt" in files
    assert not any(f.endswith(".pdf") for f in files)


def test_copy_receipts_roundtrip(tmp_path, sample_txns):
    journal_dir = tmp_path / "journal"
    journal_dir.mkdir()
    receipts_src = journal_dir / "receipts"
    receipts_src.mkdir()
    (receipts_src / "hospital.pdf").write_bytes(b"%PDF-1.4 stub")

    out_dir = tmp_path / "out"
    out_dir.mkdir()

    b = build_tax_bundle(sample_txns, 2025)
    copied, missing = copy_receipts(b, str(journal_dir), str(out_dir))
    assert copied == 1
    assert missing == []
    rcv_dir = out_dir / "receipts"
    files = list(rcv_dir.iterdir())
    assert len(files) == 1
    assert files[0].read_bytes() == b"%PDF-1.4 stub"


def test_missing_receipt_warning(tmp_path, sample_txns, capsys):
    journal_dir = tmp_path / "journal"
    journal_dir.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    b = build_tax_bundle(sample_txns, 2025)
    copied, missing = copy_receipts(b, str(journal_dir), str(out_dir))
    assert copied == 0
    assert any("hospital.pdf" in m for m in missing)
    err = capsys.readouterr().err
    assert "WARN" in err and "hospital.pdf" in err


def test_render_bundle_full(tmp_path, sample_txns):
    journal_dir = tmp_path / "journal"
    journal_dir.mkdir()
    (journal_dir / "receipts").mkdir()
    (journal_dir / "receipts" / "hospital.pdf").write_bytes(b"X")

    out_dir = tmp_path / "out"

    b = build_tax_bundle(sample_txns, 2025)
    result = render_bundle(
        b, str(out_dir), include_receipts=True,
        journal_dir=str(journal_dir),
    )
    assert os.path.isfile(result["summary"])
    assert len(result["csv_files"]) == 4
    assert result["receipts_copied"] == 1


def test_cli_smoke(tmp_path):
    journal = tmp_path / "main.journal"
    journal.write_text(
        "2025-01-15 Red Cross\n"
        "    assets:bank:checking         $-100.00\n"
        "    expenses:giving:charity       $100.00\n"
        "\n"
        "2025-09-01 Big Law LLP\n"
        "    assets:bank:checking        $-2000.00\n"
        "    expenses:legal               $2000.00\n"
    )
    out_dir = tmp_path / "out"

    from hl.hl_tax_export_cli import main
    rc = main([
        "2025",
        "--journal", str(journal),
        "--out", str(out_dir),
        "--quiet",
    ])
    assert rc == 0
    assert (out_dir / "summary.txt").is_file()
    assert (out_dir / "charity.csv").is_file()
    assert (out_dir / "1099_candidates.csv").is_file()
    text = (out_dir / "summary.txt").read_text()
    assert "Big Law LLP" in text


def test_cli_invalid_year(tmp_path):
    from hl.hl_tax_export_cli import main
    rc = main(["1800", "--journal", str(tmp_path / "x.journal")])
    assert rc == 2


def test_aggregate_payee_normalization():
    txns = [
        _txn("2025-01-01", "Acme  Co",
             [("assets:cash", "$-10.00"),
              ("expenses:giving:charity", "$10.00")]),
        _txn("2025-02-01", "Acme Co",
             [("assets:cash", "$-15.00"),
              ("expenses:giving:charity", "$15.00")]),
    ]
    b = build_tax_bundle(txns, 2025)
    assert len(b.charity) == 1
    assert b.charity[0].total == Decimal("25.00")
