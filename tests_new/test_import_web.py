"""test_import_web — generic CSV import, preview/confirm/undo
API, mapping memory, learn-rules permission, ACL, size cap.
Synthetic data only; hermetic (tmp ALEDGER_DATA, loopback)."""
from __future__ import annotations

import argparse
import json
import os
import threading
import urllib.error
import urllib.request
from decimal import Decimal
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from aledger.auth import ACL
from aledger.core.paths import (ensure_organization, journal_file,
                                organization_root)
from aledger.csv_import import (CsvImportError, confirm_import,
                                parse_generic, preview_import,
                                sanitize_filename, undo_import)
from aledger.csv_import.cli_flags import (add_import_arguments,
                                          annotate_ai_suggestions,
                                          mapping_from_args)
from aledger.journal import parse_file
from aledger.org import save_metadata
from aledger.rules import parse_rules
from aledger.web import make_handler
from aledger.web.import_page import render_import_content

GENERIC = """Posted Date,Payee,Debit,Credit,Balance,Check #
2026-01-02,WALMART SUPERCENTER,90.41,,5000.00,
2026-01-03,EXAMPLE CORP PAYROLL,,1000.00,6000.00,
2026-01-04,UNKNOWN MERCHANT XYZ,10.00,,5990.00,101
"""
PROSPERITY = """date,description,check_number,amount,balance,order,category
01/02/2026,WALMART SUPERCENTER,,-90.41,5000.00,1,groceries
01/05/2026,TARGET STORE,,-25.00,4975.00,2,household
"""
JOURNAL = """2026-01-02 WALMART SUPERCENTER
    assets:bank:checking  $-90.41
    expenses:food:grocery  $90.41
"""
RULES = parse_rules("if EXAMPLE CORP PAYROLL\n"
                    "account2 income:salary\n")


def _org(tmp_path, journal=JOURNAL):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_organization("organization-1")
    journal_file("organization-1").write_text(journal)
    return organization_root("organization-1")


# --- generic parsing -------------------------------------------------

def test_generic_debit_credit_check_and_decimal():
    rows, mapping, fmt, headers = parse_generic(GENERIC)
    assert fmt == "%Y-%m-%d"
    assert mapping["debit"] == "Debit"
    assert mapping["check_number"] == "Check #"
    assert rows[0].amount.amount == Decimal("-90.41")
    assert rows[1].amount.amount == Decimal("1000.00")
    assert rows[2].check_number == "101"
    assert isinstance(rows[0].amount.amount, Decimal)


def test_generic_explicit_mapping_and_day_first_dates():
    text = "When,What,Value\n13/01/2026,SHOP,(45.00)\n"
    rows, mapping, fmt, _ = parse_generic(
        text, {"date": "When", "description": "What",
               "amount": "Value"})
    assert rows[0].date.isoformat() == "2026-01-13"
    assert rows[0].amount.amount == Decimal("-45.00")
    assert fmt == "%d/%m/%Y"


def test_generic_coded_errors_no_row_data():
    with pytest.raises(CsvImportError) as exc:
        parse_generic("Foo,Bar\n1,2\n")
    assert exc.value.code == "csv-missing-column"
    with pytest.raises(CsvImportError) as exc:
        parse_generic("Date,Description,Amount\n"
                      "2026-13-40,SECRET SHOP,1.00\n",
                      date_format="%Y-%m-%d")
    assert exc.value.code == "csv-bad-date"
    assert "SECRET" not in str(exc.value)
    with pytest.raises(CsvImportError) as exc:
        parse_generic(GENERIC, {"date": "Nope"})
    assert exc.value.code == "csv-bad-mapping"


def test_generic_preamble_and_footer_total():
    text = ("Account: Checking\nExported today\n"
            "Date,Description,Amount\n2026-01-02,SHOP,-1.00\n"
            ",Total,-1.00\n")
    rows, _m, _f, _h = parse_generic(text)
    assert [r.description for r in rows] == ["SHOP"]


def test_sanitize_filename_blocks_traversal():
    assert sanitize_filename("../../etc/passwd") == "passwd.csv"
    assert sanitize_filename("my bank (jan).csv") == \
        "my-bank-jan.csv"
    assert sanitize_filename("") == "upload.csv"


# --- preview / confirm / undo ----------------------------------------

def test_preview_categorises_dedupes_writes_nothing(tmp_path):
    root = _org(tmp_path)
    before = journal_file("organization-1").read_text()
    result = preview_import(GENERIC, journal_file("organization-1"),
                            RULES, filename="bank-2026-01.csv",
                            config_dir=root / "config")
    rows = {r["description"]: r for r in result["rows"]}
    assert rows["WALMART SUPERCENTER"]["duplicate"] is True
    payroll = rows["EXAMPLE CORP PAYROLL"]
    assert (payroll["category"], payroll["source"],
            payroll["confidence"]) == ("income:salary", "rules", 1.0)
    unknown = rows["UNKNOWN MERCHANT XYZ"]
    assert unknown["low_confidence"] is True
    assert result["counts"] == {"rows": 3, "duplicates": 1,
                                "low_confidence": 1,
                                "uncategorised": 1, "errors": 0,
                                "to_import": 2}
    assert journal_file("organization-1").read_text() == before
    assert not (root / "config" / "import-mappings.json").exists()


def test_prosperity_preview_learned_source(tmp_path):
    _org(tmp_path)
    result = preview_import(PROSPERITY,
                            journal_file("organization-1"), RULES)
    walmart = result["rows"][0]
    assert walmart["duplicate"] is True
    assert walmart["source"] in ("learned", "keyword", "csv")


def test_confirm_undo_and_mapping_memory(tmp_path):
    root = _org(tmp_path)
    jpath = journal_file("organization-1")
    result = confirm_import(
        GENERIC, jpath, RULES, org_root=root,
        filename="bank-2026-01.csv",
        overrides={2: {"category": "expenses:household"}})
    assert result["imported"] == 2
    assert result["skipped_duplicates"] == 1
    assert result["learned_rules"] == 0
    assert not (root / "rules" / "learned.rules").exists()
    descriptions = [t.description for t in parse_file(jpath)]
    assert descriptions.count("WALMART SUPERCENTER") == 1
    # Next month's file: same headers, new filename date ->
    # remembered mapping is the smart default.
    again = preview_import(GENERIC, jpath, RULES,
                           filename="bank-2026-02.csv",
                           config_dir=root / "config")
    assert again["mapping_source"] == "remembered"
    assert again["counts"]["duplicates"] == 3
    undone = undo_import(root, jpath, result["import_id"])
    assert undone["removed"] == 2
    assert [t.description for t in parse_file(jpath)] == \
        ["WALMART SUPERCENTER"]
    with pytest.raises(CsvImportError):
        undo_import(root, jpath, result["import_id"])
    with pytest.raises(CsvImportError):
        undo_import(root, jpath, "../../etc/passwd")


def test_learn_rules_only_with_explicit_permission(tmp_path):
    root = _org(tmp_path)
    jpath = journal_file("organization-1")
    result = confirm_import(
        GENERIC, jpath, RULES, org_root=root, learn_rules=True,
        overrides={2: {"category": "expenses:household"}})
    assert result["learned_rules"] >= 1
    learned = (root / "rules" / "learned.rules").read_text()
    assert "expenses:household" in learned
    assert parse_rules(learned).match("UNKNOWN MERCHANT XYZ") == \
        "expenses:household"


def test_confirm_rejects_bad_category(tmp_path):
    root = _org(tmp_path)
    with pytest.raises(CsvImportError) as exc:
        confirm_import(GENERIC, journal_file("organization-1"),
                       RULES, org_root=root,
                       overrides={1: {"category": "not a category!"}})
    assert exc.value.code == "csv-bad-category"


# --- CLI flags (disjoint helper) -------------------------------------

def test_cli_flags_and_ai_suggest_never_applies():
    parser = argparse.ArgumentParser()
    add_import_arguments(parser)
    args = parser.parse_args(
        ["--map", "date=Posted", "--ai-suggest"])
    assert mapping_from_args(args) == {"date": "Posted"}
    assert args.ai_suggest is True
    rows = [{"description": "X", "category": "expenses:uncategorized",
             "confidence": 0.0, "duplicate": False}]
    annotate_ai_suggestions(rows, lambda d, c: "expenses:food")
    assert rows[0]["ai_suggestion"] == "expenses:food"
    assert rows[0]["category"] == "expenses:uncategorized"


# --- web API ----------------------------------------------------------

def _serve(tmp_path, role="owner"):
    root = _org(tmp_path)
    acl = ACL()
    acl.grant("local", "organization-1", role)
    handler = make_handler(acl, "test-token", True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, root


def _post(srv, path, body, token="test-token"):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}",
        data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_api_preview_confirm_undo_round_trip(tmp_path):
    srv, _root = _serve(tmp_path)
    try:
        body = {"organization": "organization-1",
                "filename": "../bank-2026-01.csv",
                "content": GENERIC}
        code, preview = _post(srv, "/api/import/preview", body)
        assert code == 200, preview
        assert preview["filename"] == "bank-2026-01.csv"
        assert preview["counts"]["to_import"] == 2
        code, done = _post(srv, "/api/import/confirm", {
            **body, "learn_rules": False,
            "rows": [{"index": 2,
                      "category": "expenses:household",
                      "include": True}]})
        assert code == 200, done
        assert done["imported"] == 2 and done["undo_available"]
        code, undone = _post(srv, "/api/import/undo", {
            "organization": "organization-1",
            "import_id": done["import_id"]})
        assert code == 200 and undone["removed"] == 2
        boundary = "aledger-test-boundary"
        payload = (
            f"--{boundary}\r\nContent-Disposition: form-data; "
            'name="file"; filename="../../prosperity.csv"\r\n'
            "Content-Type: text/csv\r\n\r\n" + PROSPERITY +
            f"\r\n--{boundary}--\r\n").encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv.server_address[1]}/api/import"
            "?organization=organization-1", data=payload,
            method="POST", headers={
                "Authorization": "Bearer test-token",
                "Content-Type":
                    f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            legacy = json.loads(resp.read())
        assert legacy["imported"] == 1  # TARGET; WALMART deduped
        assert legacy["preview"][0]["confidence"] >= 0.7
    finally:
        srv.shutdown()


def test_api_viewer_read_only_and_size_cap(tmp_path):
    srv, _root = _serve(tmp_path, role="viewer")
    try:
        code, _ = _post(srv, "/api/import/preview", {
            "organization": "organization-1", "content": GENERIC})
        assert code == 403
        code, _ = _post(srv, "/api/import/confirm", {
            "organization": "organization-1", "content": GENERIC})
        assert code == 403
    finally:
        srv.shutdown()
    srv, _root = _serve(tmp_path)
    try:
        big = "Date,Description,Amount\n" + \
            "2026-01-02,X,1.00\n" * 400_000
        code, body = _post(srv, "/api/import/preview", {
            "organization": "organization-1", "content": big})
        assert code == 413 and body["code"] == "csv-too-large"
        code, _ = _post(srv, "/api/import/preview", {
            "organization": "organization-1", "content": GENERIC},
            token=None)
        assert code == 401
        save_metadata("organization-1",
                      {"archived_at": "2026-01-01T00:00:00"})
        code, body = _post(srv, "/api/import/preview", {
            "organization": "organization-1", "content": GENERIC})
        assert code == 400 and "archived" in body["message"]
    finally:
        srv.shutdown()


def test_import_page_markup_and_viewer_state():
    data = {"organization": "organization-1",
            "accounts": ["expenses:food:grocery",
                         "assets:bank:checking"]}
    html = render_import_content(data, can_write=True)
    for needle in ("import-file", "import-paste",
                   "data-map-field", "Confirm import",
                   "import-learn",
                   "/static/import.css", "New here?"):
        assert needle in html
    # import.js is loaded once by the shell, not duplicated here.
    assert "/static/import.js" not in html
    assert 'id="import-learn" disabled' not in html
    viewer = render_import_content(data, can_write=False)
    assert "Read-only" in viewer
    assert 'id="import-confirm-btn" disabled' in viewer
    # Learn-rules checkbox is off by default.
    assert "checked" not in html.split('id="import-learn"')[1] \
        .split(">")[0]


def test_assets_invariants():
    static = Path(__file__).parent.parent / "lib" / "aledger" \
        / "web" / "static"
    css = (static / "import.css").read_text()
    js = (static / "import.js").read_text() + (static / "import-ai.js").read_text()
    assert "border:" not in css.replace("border:none", "") \
        .replace("border-radius", "")
    assert "min-height:44px" in css
    assert "/api/ai/suggest" in js
    assert "learn_rules" in js
    for name in ("import.js", "import.css"):
        assert len((static / name).read_text().splitlines()) <= 300
