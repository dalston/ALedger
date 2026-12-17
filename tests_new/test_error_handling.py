"""Error surfacing: coded JSON/HTML, one log line, no poison."""
import json

import pytest

from aledger.csv_import import confirm_import, preview_import
from aledger.csv_import.generic import CsvImportError, parse_generic
from aledger.journal import JournalError, clean_description, parse_journal
from aledger.rules import parse_rules
from aledger.web.errors import classify, error_body, error_html, log_error

MULTILINE = (
    "date,description,check_number,amount,balance,order,category\n"
    '01/02/2026,"FIRST LINE\nSECOND LINE SHOP",,-10.00,100,1,'
    "expenses:misc\n")


def test_multiline_description_cannot_poison_journal(tmp_path):
    journal = tmp_path / "main.journal"
    journal.write_text("")
    preview = preview_import(MULTILINE, journal, parse_rules(""),
                             config_dir=tmp_path)
    assert preview["rows"][0]["description"] == \
        "FIRST LINE SECOND LINE SHOP"
    result = confirm_import(MULTILINE, journal, parse_rules(""),
                            org_root=tmp_path)
    assert result["imported"] == 1
    txns = parse_journal(journal.read_text())  # re-parses cleanly
    assert txns[0].description == "FIRST LINE SECOND LINE SHOP"


def test_clean_description_collapses_all_line_breaks():
    assert clean_description("A\r\nB\x0bC\x85D\u2028E\x00F") == \
        "A B C D EF"


def test_preview_reports_row_errors_confirm_writes_nothing(tmp_path):
    csv = ("date,description,amount\n"
           "2026-01-02,OK SHOP,-1.00\n"
           "not-a-date,BAD DATE,-2.00\n"
           "2026-01-03,BAD AMOUNT,xyz\n")
    journal = tmp_path / "main.journal"
    journal.write_text("")
    preview = preview_import(csv, journal, parse_rules(""),
                             config_dir=tmp_path)
    assert [e["line"] for e in preview["errors"]] == [3, 4]
    assert preview["counts"]["errors"] == 2
    with pytest.raises(CsvImportError) as exc:
        confirm_import(csv, journal, parse_rules(""),
                       org_root=tmp_path)
    assert "line 3" in str(exc.value) and "+1 more" in str(exc.value)
    assert journal.read_text() == ""


def test_huge_amount_is_coded_not_internal():
    errors = []
    rows, *_ = parse_generic(
        "date,description,amount\n"
        "2026-01-02,SHOP,9999999999999999999999999999.99\n",
        errors=errors)
    assert rows == [] and errors[0]["code"] == "csv-bad-amount"


def test_classify_shapes():
    status, body = error_body(JournalError("line 7: cannot parse line"))
    assert status == 422
    assert body["error"] == "bad-journal"
    assert "line 7" in body["message"] and ".bak" in body["hint"]
    status, body = error_body(RuntimeError("WALMART $367.32 secret"))
    assert status == 500 and body["error"] == "internal"
    assert "WALMART" not in json.dumps(body)
    assert classify(PermissionError("x"))[0] == 403
    assert classify(FileNotFoundError("x"))[0] == 404


def test_log_line_one_redacted_line(capsys):
    log_error("GET", "/transactions?account=expenses:food", 422,
              "bad-journal", JournalError("line 7: cannot parse line"))
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "GET /transactions 422 bad-journal JournalError" in err
    assert "expenses:food" not in err


def test_error_html_escapes_and_links():
    page = error_html(422, "bad-journal", "<script>x</script>",
                      "restore .bak").decode()
    assert "<script>x" not in page and "&lt;script&gt;" in page
    assert 'href="/"' in page and "docker logs aledger" in page
