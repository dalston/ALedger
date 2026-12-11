"""test_bank_receipts — EXPERIMENTAL bank (Plaid stub, Playwright
download) + receipt OCR. Fakes only: no credentials, no network,
no real tesseract/playwright. Synthetic data throughout."""
from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from aledger.bank import download as bank_download
from aledger.bank.cli import main as bank_main
from aledger.bank.download import (DownloadRequest,
                                   confined_download_path,
                                   download_statement,
                                   sanitise_filename)
from aledger.bank.interface import (BankError, PlaidAdapter,
                                    plaid_transactions_to_journal)
from aledger.core.paths import ensure_organization, journal_file
from aledger.journal import parse_file, render_transaction
from aledger.receipts import ocr as receipt_ocr
from aledger.receipts.cli import (list_receipts,
                                  main as receipt_main,
                                  sanitise_receipt_name, store_receipt)
from aledger.receipts.ocr import (ReceiptError, parse_receipt_text,
                                  run_ocr)

ORG = "organization-1"
JOURNAL = """\
2026-01-01 Opening balances
    assets:bank:checking  $1,000.00
    equity:opening-balances  $-1,000.00
"""
RECEIPT_TEXT = """\
CORNER GROCERY
123 Main St
01/05/2026
Milk            3.50
Bread           2.25
Subtotal        5.75
Tax             0.47
TOTAL           $6.22
Cash           10.00
Change          3.78
"""
FAKE_ENV = {"PLAID_CLIENT_ID": "fake-id", "PLAID_SECRET": "fake-secret"}
PLAID_PAYLOAD = {"added": [
    {"transaction_id": "txn1", "date": "2026-01-03",
     "merchant_name": "Corner Grocery", "name": "POS DEBIT",
     "amount": 6.22, "iso_currency_code": "USD", "pending": False},
    {"transaction_id": "txn2", "date": "2026-01-04",
     "name": "PAYROLL", "amount": -2000, "pending": True},
]}


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    for name in ("PLAID_CLIENT_ID", "PLAID_SECRET",
                 "PLAID_ACCESS_TOKEN", "PLAID_ENV"):
        monkeypatch.delenv(name, raising=False)
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    return tmp_path


# -- filename sanitisation attacks -------------------------------------

@pytest.mark.parametrize("bad", [
    "../evil.csv", "..\\evil.csv", "../../etc/passwd.csv",
    "/etc/passwd.csv", "a/b.csv", "a\\b.csv", "..csv",
    "statement..csv", ".hidden.csv", "", "   ",
    "evil\x00.csv", "evil\n.csv", "evil\x1b[31m.csv",
    "statement.exe", "statement", "noext.",
])
def test_sanitise_filename_rejects_attacks(bad):
    with pytest.raises(BankError) as exc:
        sanitise_filename(bad)
    assert exc.value.code == "bank-bad-filename"


@pytest.mark.parametrize("raw,want", [
    ("statement.csv", "statement.csv"),
    ("Statement (Jan 2026).CSV", "Statement-Jan-2026.csv"),
    ("export_2026-01.ofx", "export_2026-01.ofx"),
])
def test_sanitise_filename_accepts_and_cleans(raw, want):
    assert sanitise_filename(raw) == want


def test_download_target_confined_to_import(org):
    target = confined_download_path(ORG, "jan.csv")
    assert target.parent == org / "organizations" / ORG / "import"
    with pytest.raises(BankError):
        confined_download_path(ORG, "../journal/evil.csv")
    with pytest.raises(BankError):
        confined_download_path(ORG, "evil.csv/../../x.csv")


@pytest.mark.parametrize("bad", ["../r.jpg", "a/b.jpg", "r\x00.jpg",
                                 "r.exe", "..jpg"])
def test_sanitise_receipt_name_rejects_attacks(bad):
    with pytest.raises(ReceiptError) as exc:
        sanitise_receipt_name(bad)
    assert exc.value.code == "receipt-bad-filename"


# -- Plaid mapping + not-configured ------------------------------------

def test_plaid_mapping_signs_tags_and_balance():
    txns = plaid_transactions_to_journal(PLAID_PAYLOAD)
    assert len(txns) == 2
    purchase, payroll = txns
    assert purchase.description == "Corner Grocery"
    assert purchase.comment == "tag:plaid, plaid-id:txn1"
    amounts = {p.account: p.money.amount for p in purchase.postings}
    assert amounts == {"assets:bank:checking": Decimal("-6.22"),
                       "expenses:uncategorized": Decimal("6.22")}
    amounts = {p.account: p.money.amount for p in payroll.postings}
    assert amounts == {"assets:bank:checking": Decimal("2000.00"),
                       "income:uncategorized": Decimal("-2000.00")}
    assert payroll.status == "!"  # pending
    for txn in txns:  # renders balanced, Decimal-exact
        assert "6.22" in render_transaction(txn) or \
            "2,000.00" in render_transaction(txn)


def test_plaid_mapping_bad_payloads_are_coded():
    for payload in ({"nope": []}, [{"amount": "x", "date": "2026-01-01"}],
                    [{"amount": 1, "date": "not-a-date"}],
                    [{"amount": True, "date": "2026-01-01"}]):
        with pytest.raises(BankError) as exc:
            plaid_transactions_to_journal(payload)
        assert exc.value.code == "bank-bad-transaction"


def test_plaid_not_configured_names_vars_never_values():
    adapter = PlaidAdapter(environ={"PLAID_CLIENT_ID": "fake-id"})
    assert not adapter.configured()
    assert adapter.missing_env() == ["PLAID_SECRET"]
    with pytest.raises(BankError) as exc:
        adapter.fetch_transactions(confirmed=True)
    assert exc.value.code == "bank-not-configured"
    assert "PLAID_SECRET" in str(exc.value)
    assert "fake-id" not in str(exc.value)
    assert "fake-id" not in repr(adapter)
    assert "fake" not in json.dumps(adapter.status())


def test_plaid_fetch_gated_on_confirmation_then_fake_transport():
    calls = []

    def fake_transport(url, payload):
        calls.append((url, dict(payload)))
        return PLAID_PAYLOAD

    adapter = PlaidAdapter(environ=dict(FAKE_ENV),
                           transport=fake_transport)
    with pytest.raises(BankError) as exc:
        adapter.fetch_transactions()  # no --yes equivalent
    assert exc.value.code == "bank-not-confirmed"
    assert calls == []  # no network attempted
    txns = adapter.fetch_transactions(confirmed=True)
    assert len(txns) == 2
    url, payload = calls[0]
    assert url == "https://sandbox.plaid.com/transactions/sync"
    assert payload["client_id"] == "fake-id"  # sent only to Plaid


# -- bank CLI -----------------------------------------------------------

def test_bank_status_and_plaid_sync_dry_run(org, capsys):
    assert bank_main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["experimental"] is True
    assert status["plaid"]["configured"] is False
    assert status["plaid"]["missing_env"] == [
        "PLAID_CLIENT_ID", "PLAID_SECRET"]
    assert bank_main(["plaid-sync", "--dry-run",
                      "--organization", ORG]) == 0
    out = capsys.readouterr().out
    assert "EXPERIMENTAL" in out and "no network" in out


def test_bank_plaid_sync_without_credentials_is_coded(org, capsys):
    assert bank_main(["plaid-sync", "--yes",
                      "--organization", ORG]) == 1
    err = capsys.readouterr().err
    assert "bank-not-configured" in err
    assert "PLAID_CLIENT_ID" in err


def test_bank_download_warns_and_playwright_absent_is_coded(
        org, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    rc = bank_main(["download", "--url", "https://bank.example/login",
                    "--username", "someone",
                    "--organization", ORG])
    captured = capsys.readouterr()
    assert rc == 1
    assert "EXPERIMENTAL" in captured.err
    assert "bank-playwright-missing" in captured.err
    assert "aledger[download]" in captured.err


def test_bank_download_has_no_password_flag(org):
    with pytest.raises(SystemExit) as exc:
        bank_main(["download", "--url", "https://bank.example",
                   "--username", "u", "--password", "hunter2"])
    assert exc.value.code == 2  # argparse usage error


def test_download_rejects_non_https_and_credential_urls(org):
    for url in ("http://bank.example/login", "file:///etc/passwd",
                "https://user:pass@bank.example/login"):
        with pytest.raises(BankError) as exc:
            download_statement(
                DownloadRequest(url=url, username="u",
                                organization=ORG),
                password_provider=lambda prompt: "unused",
                playwright_factory=lambda: None)
        assert exc.value.code == "bank-bad-url"


def test_download_fake_playwright_confined_and_getpass_only(org):
    prompts, filled = [], {}

    class FakeDownload:
        suggested_filename = "Statement (Jan).csv"

        def save_as(self, path):
            Path(path).write_text("date,amount\n", encoding="utf-8")

    class Expectation:
        value = FakeDownload()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakePage:
        def goto(self, url, timeout=None):
            filled["url"] = url

        def fill(self, selector, value):
            filled[selector] = value

        def click(self, selector):
            pass

        def expect_download(self, timeout=None):
            return Expectation()

    class FakeBrowser:
        def new_page(self, accept_downloads=False):
            assert accept_downloads
            return FakePage()

        def close(self):
            pass

    class FakePw:
        chromium = type("C", (), {
            "launch": staticmethod(lambda headless=False: FakeBrowser())})()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_getpass(prompt):
        prompts.append(prompt)
        return "fake-password"

    target = download_statement(
        DownloadRequest(url="https://bank.example/login",
                        username="someone", organization=ORG),
        password_provider=fake_getpass,
        playwright_factory=lambda: FakePw())
    assert target.name == "Statement-Jan.csv"
    assert target.parent.name == "import"
    assert target.is_file()
    assert prompts and "never stored" in prompts[0]
    assert "fake-password" in filled.values()  # typed, nowhere else
    assert "fake-password" not in str(target)


# -- receipt OCR parsing -------------------------------------------------

def test_ocr_parse_total_merchant_date():
    data = parse_receipt_text(RECEIPT_TEXT)
    assert data.merchant == "CORNER GROCERY"
    assert data.date.isoformat() == "2026-01-05"
    assert data.amount == Decimal("6.22")  # TOTAL, not cash/change


@pytest.mark.parametrize("text,want_date,want_amount", [
    ("SHOP\n2026-02-03\nAmount due 1,234.56\n",
     "2026-02-03", Decimal("1234.56")),
    ("SHOP\nFeb 3, 2026\nitem 4.00\nitem 9.99\n",
     "2026-02-03", Decimal("9.99")),  # fallback: largest
    ("SHOP\n3 Feb 2026\nGrand Total $42.00\nTax 1.00\n",
     "2026-02-03", Decimal("42.00")),
    ("no fields here\n", None, None),
])
def test_ocr_parse_variants(text, want_date, want_amount):
    data = parse_receipt_text(text)
    assert (data.date.isoformat() if data.date else None) == want_date
    assert data.amount == want_amount


def test_tesseract_absent_is_coded_with_install_hint(
        tmp_path, monkeypatch):
    image = tmp_path / "receipt.jpg"
    image.write_bytes(b"fake-image")
    monkeypatch.setattr(receipt_ocr.shutil, "which",
                        lambda name: None)
    with pytest.raises(ReceiptError) as exc:
        run_ocr(image)
    assert exc.value.code == "receipt-ocr-missing"
    assert "tesseract" in exc.value.hint


def test_tesseract_runs_as_argv_no_shell(tmp_path):
    image = tmp_path / "receipt.jpg"
    image.write_bytes(b"fake-image")
    seen = {}

    class Proc:
        returncode = 0
        stdout = RECEIPT_TEXT.encode()

    def fake_runner(argv, **kwargs):
        seen["argv"], seen["kwargs"] = argv, kwargs
        return Proc()

    text = run_ocr(image, which=lambda name: "/usr/bin/tesseract",
                   runner=fake_runner)
    assert "CORNER GROCERY" in text
    assert seen["argv"][0] == "/usr/bin/tesseract"
    assert seen["kwargs"].get("shell") is not True


# -- receipt store / CLI --------------------------------------------------

def test_receipt_copy_dedupe_and_list(org, tmp_path):
    source = tmp_path / "My Receipt.txt"
    source.write_text(RECEIPT_TEXT, encoding="utf-8")
    first = store_receipt(ORG, source, year=2026)
    second = store_receipt(ORG, source, year=2026)
    assert first["deduped"] is False
    assert second["deduped"] is True
    assert first["path"] == second["path"]
    stored = Path(first["path"])
    assert stored.parent == (org / "organizations" / ORG
                             / "receipts" / "2026")
    assert stored.name == "My-Receipt.txt"
    assert source.is_file()  # copied, never moved
    listed = list_receipts(ORG)
    assert [item["name"] for item in listed] == ["My-Receipt.txt"]


def test_receipt_add_preview_then_yes_creates_tagged_entry(
        org, tmp_path, capsys):
    source = tmp_path / "receipt.txt"
    source.write_text(RECEIPT_TEXT, encoding="utf-8")
    assert receipt_main(["add", str(source),
                         "--organization", ORG]) == 0
    out = capsys.readouterr().out
    assert "preview:" in out and "6.22" in out
    assert "no entry created" in out
    assert len(parse_file(journal_file(ORG))) == 1

    assert receipt_main(["add", str(source), "--yes", "--json",
                         "--account", "expenses:food:grocery",
                         "--organization", ORG]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["stored"]["deduped"] is True  # same content
    assert result["entry"]["tags"] == ["receipt"]
    txns = parse_file(journal_file(ORG))
    assert len(txns) == 2
    assert txns[1].description == "CORNER GROCERY"
    assert "tag:receipt" in journal_file(ORG).read_text()

    assert receipt_main(["list", "--json",
                         "--organization", ORG]) == 0
    listed = json.loads(capsys.readouterr().out)["receipts"]
    assert len(listed) == 1 and listed[0]["year"] == "2026"


def test_receipt_add_image_without_tesseract_stores_and_reports(
        org, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(receipt_ocr.shutil, "which",
                        lambda name: None)
    source = tmp_path / "receipt.jpg"
    source.write_bytes(b"fake-image-bytes")
    assert receipt_main(["add", str(source), "--json",
                         "--organization", ORG]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ocr_error"]["code"] == "receipt-ocr-missing"
    assert Path(result["stored"]["path"]).is_file()
    # --yes with no amount: coded in result, exit 1, no entry.
    assert receipt_main(["add", str(source), "--yes", "--json",
                         "--organization", ORG]) == 1
    result = json.loads(capsys.readouterr().out)
    assert "entry not created" in result["entry_error"]
    assert len(parse_file(journal_file(ORG))) == 1
    # Manual overrides rescue it without tesseract.
    assert receipt_main(["add", str(source), "--yes",
                         "--amount", "6.22", "--date", "2026-01-05",
                         "--description", "CORNER GROCERY",
                         "--organization", ORG]) == 0
    assert len(parse_file(journal_file(ORG))) == 2


def test_receipt_add_missing_file_is_coded(org, capsys):
    assert receipt_main(["add", "/nonexistent/receipt.jpg",
                         "--organization", ORG]) == 1
    assert "receipt-not-found" in capsys.readouterr().err


def test_bank_download_module_never_imports_legacy():
    for module in (bank_download, receipt_ocr):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "lib.hl" not in source and "from hl" not in source
        assert "import hl" not in source
