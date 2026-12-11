"""test_pipeline — import pipeline: OFX, compare, ops, cli.

Synthetic fixtures only (inline OFX/CSV/journal text, tmp org under
$ALEDGER_DATA). No network, no real financial data.
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from aledger.journal import parse_journal
from aledger.pipeline.cli import main
from aledger.pipeline.compare import (Entry, dedupe_transactions,
                                      fingerprint, journal_diff_report,
                                      normalize_description,
                                      overlap_report)
from aledger.pipeline.ofx import OfxError, parse_ofx
from aledger.pipeline.ops import (clean_description, has_directives,
                                  latest_report,
                                  merge_journals, ofx_import_plan,
                                  preprocess_csv, reconcile_report,
                                  rules_diff_report)
from aledger.rules import parse_rules

JOURNAL = """\
2026-01-02 WALMART SUPERCENTER #4521
    assets:bank:checking  $-90.41
    expenses:food:grocery  $90.41

2026-01-03 SHELL OIL
    assets:bank:checking  $-45.00
    expenses:transportation:fuel  $45.00

2026-01-15 EMPLOYER PAYROLL
    assets:bank:checking  $1000.00
    income:salary  $-1000.00
"""

CSV = """\
date,description,check_number,amount,balance,order,category
01/02/2026,WALMART SUPERCENTER,,-90.41,909.59,1,groceries
01/03/2026,SHELL OIL,,-45.00,864.59,2,fuel
01/20/2026,NETFLIX.COM,,-15.49,849.10,3,subscriptions
"""

OFX_SGML = """\
OFXHEADER:100
DATA:OFXSGML
VERSION:102

<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD
<BANKACCTFROM><BANKID>123456789<ACCTID>987654321<ACCTTYPE>CHECKING
</BANKACCTFROM><BANKTRANLIST><DTSTART>20260101<DTEND>20260131
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260102120000[-6:CST]
<TRNAMT>-90.41<FITID>fit-001<NAME>WALMART SUPERCENTER<MEMO>POS purchase
</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260120<TRNAMT>-15.49
<FITID>fit-002<NAME>DEBIT CARD PURCHASE<MEMO>NETFLIX.COM</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260115<TRNAMT>1000.00
<FITID>fit-003<NAME>EMPLOYER PAYROLL</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""

OFX_XML = """\
<?xml version="1.0"?><OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS>
<CURDEF>USD</CURDEF><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260201</DTPOSTED>
<TRNAMT>-12.00</TRNAMT><FITID>x1</FITID><NAME>COFFEE &amp; CO</NAME>
</STMTTRN></BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""

RULES_A = """\
fields date,description,amount
date-format %m/%d/%Y

if WALMART
account2 expenses:food:grocery

if SHELL
account2 expenses:transportation:fuel

account2 expenses:uncategorized
"""

RULES_B = """\
fields date,description,amount
date-format %Y-%m-%d

if WALMART
account2 expenses:food:grocery

if NETFLIX
account2 expenses:entertainment

account2 expenses:household
"""


@pytest.fixture()
def org(tmp_path, monkeypatch):
    """Tmp $ALEDGER_DATA with org 'testorg' holding JOURNAL."""
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    root = tmp_path / "organizations" / "testorg"
    (root / "journal").mkdir(parents=True)
    (root / "rules").mkdir(parents=True)
    (root / "journal" / "main.journal").write_text(JOURNAL)
    return root


def run(capsys, argv):
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def run_json(capsys, argv):
    code, out, err = run(capsys, argv + ["--json"])
    assert code == 0, err
    return json.loads(out)


# --- OFX parser -----------------------------------------------------------

def test_ofx_sgml_fields_decimal_and_dates():
    txns = parse_ofx(OFX_SGML)
    assert len(txns) == 3
    first = txns[0]
    assert first.date == date(2026, 1, 2)
    assert first.amount == Decimal("-90.41")
    assert isinstance(first.amount, Decimal)
    assert first.description == "WALMART SUPERCENTER"
    assert first.memo == "POS purchase"
    assert first.fitid == "fit-001"
    assert first.trntype == "DEBIT"
    assert txns[2].amount == Decimal("1000.00")


def test_ofx_generic_name_yields_to_memo():
    assert parse_ofx(OFX_SGML)[1].description == "NETFLIX.COM"


def test_ofx_xml_closed_tags_and_entities():
    txns = parse_ofx(OFX_XML)
    assert len(txns) == 1
    assert txns[0].description == "COFFEE & CO"
    assert txns[0].amount == Decimal("-12.00")


def test_ofx_errors_carry_no_financial_data():
    with pytest.raises(OfxError, match="missing TRNAMT") as exc:
        parse_ofx("<STMTTRN><DTPOSTED>20260102<NAME>SECRET SHOP"
                  "</STMTTRN>")
    assert "SECRET" not in str(exc.value)
    with pytest.raises(OfxError, match="no STMTTRN"):
        parse_ofx("OFXHEADER:100\n<OFX></OFX>")
    with pytest.raises(OfxError, match="bad DTPOSTED"):
        parse_ofx("<STMTTRN><DTPOSTED>20261340<TRNAMT>-1.00</STMTTRN>")


# --- compare --------------------------------------------------------------

def test_normalize_and_fingerprint_ignore_noise():
    assert normalize_description(
        "POS DEBIT Walmart Supercenter #4521") == "WALMART SUPERCENTER"
    a = Entry(date(2026, 1, 2), "WALMART SUPERCENTER #4521",
              Decimal("-90.41"))
    b = Entry(date(2026, 1, 2), "walmart supercenter", Decimal("-90.410"))
    assert fingerprint(a) == fingerprint(b)


def test_dedupe_transactions_first_copy_wins():
    dup = JOURNAL + "\n" + JOURNAL.split("\n\n")[0] + "\n"
    kept, duplicates = dedupe_transactions(parse_journal(dup))
    assert len(kept) == 3
    assert len(duplicates) == 1


def test_overlap_is_multiset_aware():
    entry = Entry(date(2026, 1, 2), "COFFEE", Decimal("-5.00"))
    report = overlap_report([entry, entry], [entry])
    assert report["common_count"] == 1
    assert report["only_a_count"] == 1
    assert report["only_b_count"] == 0
    assert report["overlap_range"] == {"from": "2026-01-02",
                                       "to": "2026-01-02"}


def test_journal_diff_added_removed():
    other = parse_journal(JOURNAL.replace("SHELL OIL", "CHEVRON"))
    report = journal_diff_report(parse_journal(JOURNAL), other)
    assert report["common_count"] == 2
    assert report["added_count"] == 1
    assert report["removed_count"] == 1
    assert report["added"][0]["description"] == "CHEVRON"


# --- ops ------------------------------------------------------------------

def test_reconcile_matched_missing_extra():
    statement = [Entry(date(2026, 1, 2), "WALMART SUPERCENTER",
                       Decimal("-90.41")),
                 Entry(date(2026, 1, 20), "NETFLIX.COM",
                       Decimal("-15.49"))]
    report = reconcile_report(parse_journal(JOURNAL), statement)
    assert report["matched_count"] == 1
    assert report["missing_count"] == 1
    assert report["extra_count"] == 2
    assert report["missing"][0]["description"] == "NETFLIX.COM"


def test_merge_deduped_sorted():
    extra = parse_journal(
        "2026-01-01 OPENING\n"
        "    assets:bank:checking  $100.00\n"
        "    equity:opening-balances  $-100.00\n\n"
        + JOURNAL.split("\n\n")[0] + "\n")
    merged, added, skipped = merge_journals(parse_journal(JOURNAL), extra)
    assert len(merged) == 4
    assert len(added) == 1
    assert skipped == 1
    assert merged[0].date == date(2026, 1, 1)
    assert [t.date for t in merged] == sorted(t.date for t in merged)


def test_latest_report():
    assert latest_report(parse_journal(JOURNAL)) == {
        "latest": "2026-01-15", "transactions": 3}
    assert latest_report([]) == {"latest": None, "transactions": 0}


def test_preprocess_csv_normalises_and_preserves_order():
    messy = CSV.replace("WALMART SUPERCENTER",
                        "POS DEBIT WALMART SUPERCENTER #4521")
    new_text, report = preprocess_csv(messy)
    assert report["rows"] == 3
    assert report["changed_count"] == 1
    assert "01/02/2026,WALMART SUPERCENTER,,-90.41" in new_text
    assert new_text.index("WALMART") < new_text.index("NETFLIX")
    assert clean_description("CHECKCARD SHELL OIL 57442") == "SHELL OIL"
    with pytest.raises(ValueError, match="description column"):
        preprocess_csv("date,amount\n01/02/2026,-1.00\n")
    generic, _report = preprocess_csv(
        "date,description,amount\n2026-01-02,POS DEBIT SHELL OIL,-45\n")
    assert "SHELL OIL" in generic and "POS DEBIT" not in generic


def test_rules_diff():
    report = rules_diff_report(parse_rules(RULES_A), parse_rules(RULES_B))
    assert [r["pattern"] for r in report["added"]] == ["NETFLIX"]
    assert [r["pattern"] for r in report["removed"]] == ["SHELL"]
    assert report["changed_count"] == 0
    assert report["default_change"] == {
        "from": "expenses:uncategorized", "to": "expenses:household"}
    assert report["header_changes"]["date-format"] == {
        "from": "%m/%d/%Y", "to": "%Y-%m-%d"}


def test_ofx_import_plan_dedupes_and_categorises():
    new_txns, report = ofx_import_plan(
        parse_ofx(OFX_SGML), parse_journal(JOURNAL), parse_rules(RULES_A))
    # Walmart + payroll already in journal; only Netflix is new.
    assert report["rows"] == 3
    assert report["to_import"] == 1
    assert report["skipped_duplicates"] == 2
    assert new_txns[0].description == "NETFLIX.COM"
    assert new_txns[0].comment == "fitid:fit-002"
    accounts = {p.account for p in new_txns[0].postings}
    assert "assets:bank:checking" in accounts


# --- cli: read-only ---------------------------------------------------------

def test_cli_reconcile_csv_json(org, tmp_path, capsys):
    csv_path = tmp_path / "stmt.csv"
    csv_path.write_text(CSV)
    report = run_json(capsys, ["reconcile", str(csv_path),
                               "--organization", "testorg"])
    assert report["matched_count"] == 2
    assert report["missing_count"] == 1
    assert report["extra_count"] == 1
    assert report["extra"][0]["description"] == "EMPLOYER PAYROLL"


def test_cli_reconcile_ofx_and_overlap(org, tmp_path, capsys):
    ofx_path = tmp_path / "stmt.ofx"
    ofx_path.write_text(OFX_SGML)
    report = run_json(capsys, ["reconcile", str(ofx_path),
                               "--organization", "testorg"])
    assert (report["matched_count"], report["missing_count"],
            report["extra_count"]) == (2, 1, 1)
    overlap = run_json(capsys, ["overlap", str(ofx_path),
                                "--organization", "testorg"])
    assert overlap["common_count"] == 2
    assert overlap["only_b_count"] == 1


def test_cli_latest_journal_diff_rules_diff(org, tmp_path, capsys):
    latest = run_json(capsys, ["latest", "--organization", "testorg"])
    assert latest == {"latest": "2026-01-15", "transactions": 3}
    other = tmp_path / "other.journal"
    other.write_text(JOURNAL.replace("SHELL OIL", "CHEVRON"))
    diff = run_json(capsys, ["journal-diff", str(other),
                             "--organization", "testorg"])
    assert diff["added_count"] == diff["removed_count"] == 1
    a, b = tmp_path / "a.rules", tmp_path / "b.rules"
    a.write_text(RULES_A)
    b.write_text(RULES_B)
    rules = run_json(capsys, ["rules-diff", str(a), str(b)])
    assert rules["added_count"] == 1
    assert rules["removed_count"] == 1


def test_cli_organization_flag_and_household_alias(org, tmp_path, capsys):
    # A second org with an empty journal: --organization selects it.
    other = tmp_path / "organizations" / "otherorg" / "journal"
    other.mkdir(parents=True)
    (other / "main.journal").write_text("")
    report = run_json(capsys, ["latest", "--organization", "otherorg"])
    assert report["latest"] is None
    report = run_json(capsys, ["latest", "--household", "testorg"])
    assert report["latest"] == "2026-01-15"


def test_cli_missing_file_is_coded_error(org, capsys):
    code, _out, err = run(capsys, ["reconcile", "/nonexistent.csv",
                                   "--organization", "testorg"])
    assert code == 1
    assert err.startswith("aledger: not-found:")


# --- cli: writes need --write/--out + --yes --------------------------------

def test_cli_dedupe_preview_then_write(org, capsys):
    journal = org / "journal" / "main.journal"
    journal.write_text(JOURNAL + "\n" + JOURNAL.split("\n\n")[0] + "\n")
    before = journal.read_text()
    report = run_json(capsys, ["dedupe", "--organization", "testorg"])
    assert report["duplicate_count"] == 1
    assert journal.read_text() == before  # preview wrote nothing
    code, _out, err = run(capsys, ["dedupe", "--organization", "testorg",
                                   "--write"])
    assert code == 2
    assert "usage" in err
    assert journal.read_text() == before
    report = run_json(capsys, ["dedupe", "--organization", "testorg",
                               "--write", "--yes"])
    assert report["kept"] == 3
    assert Path(report["backup"]).read_text() == before
    assert len(parse_journal(journal.read_text())) == 3


def test_has_directives():
    assert has_directives("include other.journal\n")
    assert has_directives("~ monthly\n")
    assert not has_directives(JOURNAL)


def test_cli_dedupe_refuses_directives_unless_out(org, tmp_path, capsys):
    journal = org / "journal" / "main.journal"
    journal.write_text("include other.journal\n\n" + JOURNAL)
    code, _out, err = run(capsys, ["dedupe", "--organization", "testorg",
                                   "--write", "--yes"])
    assert code == 1
    assert "bad-input" in err
    out = tmp_path / "deduped.journal"
    code, _out, err = run(capsys, ["dedupe", "--organization", "testorg",
                                   "--out", str(out), "--yes"])
    assert code == 0, err
    assert len(parse_journal(out.read_text())) == 3


def test_cli_merge_append_and_out(org, tmp_path, capsys):
    other = tmp_path / "other.journal"
    other.write_text(
        "2026-01-20 NETFLIX.COM\n"
        "    assets:bank:checking  $-15.49\n"
        "    expenses:entertainment  $15.49\n\n"
        + JOURNAL.split("\n\n")[0] + "\n")
    journal = org / "journal" / "main.journal"
    report = run_json(capsys, ["merge", str(other),
                               "--organization", "testorg"])
    assert report["added_count"] == 1
    assert report["skipped_duplicates"] == 1
    assert "NETFLIX" not in journal.read_text()
    report = run_json(capsys, ["merge", str(other),
                               "--organization", "testorg",
                               "--write", "--yes"])
    assert Path(report["backup"]).exists()
    assert len(parse_journal(journal.read_text())) == 4
    merged_out = tmp_path / "merged.journal"
    run_json(capsys, ["merge", str(other), "--organization", "testorg",
                      "--out", str(merged_out), "--yes"])
    dates = [t.date for t in parse_journal(merged_out.read_text())]
    assert dates == sorted(dates)
    assert len(dates) == 4  # Netflix now already in journal: deduped


def test_cli_preprocess_write_with_backup(org, tmp_path, capsys):
    csv_path = tmp_path / "stmt.csv"
    csv_path.write_text(CSV.replace(
        "WALMART SUPERCENTER", "POS DEBIT WALMART SUPERCENTER #4521"))
    report = run_json(capsys, ["preprocess", str(csv_path)])
    assert report["changed_count"] == 1
    assert "POS DEBIT" in csv_path.read_text()  # preview only
    report = run_json(capsys, ["preprocess", str(csv_path),
                               "--write", "--yes"])
    assert "POS DEBIT" not in csv_path.read_text()
    assert "POS DEBIT" in Path(report["backup"]).read_text()


def test_cli_ofx_preview_import_and_reimport(org, tmp_path, capsys):
    (org / "rules" / "prosperity.rules").write_text(RULES_A)
    ofx_path = tmp_path / "stmt.qfx"
    ofx_path.write_text(OFX_SGML)
    journal = org / "journal" / "main.journal"
    report = run_json(capsys, ["ofx", str(ofx_path),
                               "--organization", "testorg"])
    assert report["to_import"] == 1
    assert "NETFLIX" not in journal.read_text()
    code, _out, _err = run(capsys, ["ofx", str(ofx_path),
                                    "--organization", "testorg",
                                    "--write"])
    assert code == 2  # --write without --yes
    report = run_json(capsys, ["ofx", str(ofx_path),
                               "--organization", "testorg",
                               "--write", "--yes"])
    assert Path(report["backup"]).exists()
    txns = parse_journal(journal.read_text())
    assert len(txns) == 4
    netflix = [t for t in txns if t.description == "NETFLIX.COM"][0]
    assert netflix.comment == "fitid:fit-002"
    # Re-import: everything is a duplicate now.
    report = run_json(capsys, ["ofx", str(ofx_path),
                               "--organization", "testorg",
                               "--write", "--yes"])
    assert report["to_import"] == 0
    assert report["skipped_duplicates"] == 3
    assert len(parse_journal(journal.read_text())) == 4
