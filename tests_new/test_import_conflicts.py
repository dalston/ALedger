"""test_import_conflicts — duplicate-import conflict engine.
Exact auto-skip (multiset), near-match conflicts never
auto-merged, resolutions 1-4 + modified merge/edits, cancel
untouched, atomic apply + one undo (incl. included journal
files), CLI --on-conflict + text/TUI choosers, OFX FITID,
web chooser keyboard/CSS contract. Synthetic data only."""
from __future__ import annotations

import argparse
import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from aledger.core.money import Money
from aledger.core.paths import (ensure_organization, journal_file,
                                organization_root)
from aledger.csv_import import (CsvImportError, confirm_import,
                                import_csv, preview_import,
                                undo_import)
from aledger.csv_import.cli_flags import add_import_arguments
from aledger.journal import Posting, Transaction, parse_file
from aledger.pipeline.ofx import parse_ofx
from aledger.pipeline.ofx_import import ofx_import_plan_full
from aledger.rules import parse_rules
from aledger.services.import_apply import (load_journal_tree,
                                           write_plan)
from aledger.services.import_chooser import (choose_conflicts,
                                             format_conflict)
from aledger.services.import_conflicts import (
    ConflictMatcher, build_modified, merged_transaction,
    normalize_resolutions)
from aledger.tui.import_conflicts import move_cursor

BANK = "assets:bank:checking"
STATIC = Path(__file__).parent.parent / "lib" / "aledger" \
    / "web" / "static"
RULES = parse_rules("if WALMART\naccount2 expenses:food:grocery\n")
JOURNAL = """2026-01-02 * WALMART SUPERCENTER #4521  ; tag:groceries, fitid:F1
    assets:bank:checking  $-90.41
    expenses:food:grocery  $90.41

2026-01-03 CAFE
    assets:bank:checking  $-5.00
    expenses:food:cafe  $5.00
"""
CSV = """Date,Description,Amount
2026-01-03,POS DEBIT WALMART SUPERCENTER,-90.41
2026-01-04,NEW SHOP,-12.00
"""


def txn(day, desc, amount, account="expenses:food:grocery",
        status="", comment="", bank=BANK):
    money = Money(Decimal(amount))
    return Transaction(date.fromisoformat(day), desc,
                       [Posting(bank, money),
                        Posting(account, -money)],
                       comment=comment, status=status)


def _org(tmp_path, journal=JOURNAL):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_organization("organization-1")
    journal_file("organization-1").write_text(journal)
    return organization_root("organization-1")


# --- matcher definitions ---------------------------------------------

def test_exact_requires_every_field_and_is_multiset():
    existing = [txn("2026-01-02", "SHOP", "-10.00"),
                txn("2026-01-02", "SHOP", "-10.00")]
    matcher = ConflictMatcher(existing, BANK)
    kinds = [matcher.classify(i, txn("2026-01-02", "SHOP", "-10.00"))
             ["kind"] for i in range(3)]
    # Two journal copies absorb two exact rows; third is new.
    assert kinds == ["exact", "exact", "clean"]


@pytest.mark.parametrize("new,reasons", [
    # date shift + description variant, same amount
    (txn("2026-01-04", "POS DEBIT WALMART SUPERCENTER", "-90.41"),
     {"date-shift", "description", "status", "tags"}),
    # amount changed (tip/pending final), very similar desc
    (txn("2026-01-03", "WALMART SUPERCENTER #4521", "-95.00"),
     {"amount-changed"}),
    # differing counter account only
    (txn("2026-01-02", "WALMART SUPERCENTER #4521", "-90.41",
         account="expenses:household", status="*",
         comment="tag:groceries, fitid:F1"), {"account"}),
    # pending -> posted
    (txn("2026-01-02", "WALMART SUPERCENTER #4521", "-90.41",
         comment="tag:groceries, fitid:F1"), {"pending-posted"}
     if False else {"status"}),
])
def test_conflict_variants(new, reasons):
    existing = [txn("2026-01-02", "WALMART SUPERCENTER #4521",
                    "-90.41", status="*",
                    comment="tag:groceries, fitid:F1")]
    result = ConflictMatcher(existing, BANK).classify(0, new)
    assert result["kind"] == "conflict"
    assert reasons <= set(result["conflict"]["reasons"])
    card = result["conflict"]
    assert set(card) >= {"existing", "new", "modified", "diffs",
                         "options"}
    assert [o["choice"] for o in card["options"]] == [1, 2, 3, 4]
    # Transactions-pane rendering: destination + amount + tags.
    assert card["existing"]["flow"]["destination"] == \
        "expenses:food:grocery"
    assert card["existing"]["tags"] == ["groceries"]
    assert card["diffs"]


def test_pending_status_reason_and_fitid_identity():
    existing = [txn("2026-01-02", "SHOP", "-10.00", status="!",
                    comment="fitid:ABC")]
    posted = ConflictMatcher(existing, BANK).classify(
        0, txn("2026-01-03", "SHOP", "-10.00"))
    assert "pending-posted" in posted["conflict"]["reasons"]
    # FITID identity conflicts even far apart / amount changed.
    far = ConflictMatcher(existing, BANK).classify(
        0, txn("2026-03-01", "OTHER NAME", "-99.00",
               comment="fitid:ABC"), fitid="ABC")
    assert far["kind"] == "conflict"
    assert "fitid" in far["conflict"]["reasons"]


def test_clean_recurring_and_different_merchant():
    existing = [txn("2026-01-02", "SHOP", "-10.00")]
    matcher = ConflictMatcher(existing, BANK)
    assert matcher.classify(
        0, txn("2026-01-06", "SHOP", "-10.00"))["kind"] == "clean"
    assert matcher.classify(
        1, txn("2026-01-02", "COMPLETELY DIFFERENT", "-10.00",
               account="expenses:other"))["kind"] == "clean"
    # Same merchant, very different amount, same day: conflict
    # card (user can pick 4), never auto-merged or skipped.
    assert matcher.classify(
        2, txn("2026-01-02", "SHOP", "-200.00"))["kind"] == \
        "conflict"


def test_within_file_duplicates():
    matcher = ConflictMatcher([], BANK)
    first = matcher.classify(0, txn("2026-01-02", "SHOP", "-10.00"))
    exact = matcher.classify(1, txn("2026-01-02", "SHOP", "-10.00"))
    near = matcher.classify(2, txn("2026-01-03", "SHOP", "-10.00",
                                   account="expenses:other"))
    # Identical rows in one file are distinct purchases.
    assert (first["kind"], exact["kind"], near["kind"]) == \
        ("clean", "clean", "conflict")
    assert near["existing_incoming_index"] == 0


def test_modified_merge_and_edits():
    existing = txn("2026-01-02", "SHOP #1", "-10.00", status="*",
                   comment="tag:keep, fitid:F9, note")
    new = txn("2026-01-03", "SHOP", "-11.00",
              account="expenses:household")
    merged = merged_transaction(existing, new)
    assert merged.date.isoformat() == "2026-01-03"
    assert merged.status == "*"  # cleared preserved
    assert "tag:keep" in merged.comment
    assert "fitid:F9" in merged.comment
    pending = merged_transaction(
        txn("2026-01-02", "SHOP", "-10.00", status="!"), new)
    assert pending.status == ""  # pending cleared by bank row
    edited = build_modified(existing, new, {
        "date": "2026-01-04", "amount": "-12.50",
        "account": "expenses:food:cafe", "tags": ["new"],
        "comment": "edited"}, BANK)
    assert edited.date.isoformat() == "2026-01-04"
    assert edited.postings[0].money.amount == Decimal("-12.50")
    assert edited.postings[1].account == "expenses:food:cafe"
    assert "tag:new" in edited.comment
    assert "fitid:F9" in edited.comment  # identity survives edit
    with pytest.raises(ValueError):
        build_modified(existing, new, {"amount": 1.5}, BANK)
    with pytest.raises(ValueError):
        build_modified(existing, new, {"account": "bad account!"},
                       BANK)


def test_normalize_resolutions_shapes():
    assert normalize_resolutions({"2": "add"}) == \
        {2: {"choice": 4, "modified": None}}
    assert normalize_resolutions(
        [{"index": 0, "choice": 3, "modified": {"amount": "-1"}}]
    )[0]["choice"] == 3
    with pytest.raises(ValueError):
        normalize_resolutions({0: 9})


# --- preview / confirm / undo ----------------------------------------

def test_preview_conflicts_and_unresolved_confirm_writes_nothing(
        tmp_path):
    root = _org(tmp_path)
    jpath = journal_file("organization-1")
    before = jpath.read_text()
    preview = preview_import(CSV, jpath, RULES)
    assert preview["conflict_count"] == 1
    assert preview["rows"][0]["duplicate"] is False
    assert preview["rows"][0]["conflict"]["existing"]["date"] == \
        "2026-01-02"
    assert preview["counts"]["duplicates"] == 0
    with pytest.raises(CsvImportError) as exc:
        confirm_import(CSV, jpath, RULES, org_root=root)
    assert exc.value.code == "import-conflict-unresolved"
    assert jpath.read_text() == before  # cancel/chooser path


@pytest.mark.parametrize("choice,descriptions,kept", [
    (1, ["WALMART SUPERCENTER #4521", "CAFE", "NEW SHOP"], True),
    (2, ["POS DEBIT WALMART SUPERCENTER", "CAFE", "NEW SHOP"],
     False),
    (4, ["WALMART SUPERCENTER #4521", "CAFE",
         "POS DEBIT WALMART SUPERCENTER", "NEW SHOP"], True),
])
def test_confirm_resolutions_and_undo(tmp_path, choice,
                                      descriptions, kept):
    root = _org(tmp_path)
    jpath = journal_file("organization-1")
    before = jpath.read_text()
    result = confirm_import(
        CSV, jpath, RULES, org_root=root,
        conflict_resolutions={0: {"choice": choice}})
    assert [t.description for t in parse_file(jpath)] == \
        descriptions
    assert result["conflicts"] == 1
    assert result["undo_available"] is True
    undone = undo_import(root, jpath, result["import_id"])
    assert undone["removed"] == (2 if choice == 4 else 1)
    assert undone["restored"] == (0 if choice in (1, 4) else 1)
    assert jpath.read_text() == before  # one undo, exact restore


def test_confirm_modified_edits_replace_and_undo(tmp_path):
    root = _org(tmp_path)
    jpath = journal_file("organization-1")
    result = confirm_import(
        CSV, jpath, RULES, org_root=root,
        conflict_resolutions={0: {"choice": 3, "modified": {
            "amount": "-91.00", "account": "expenses:household",
            "tags": ["groceries", "checked"]}}})
    walmart = parse_file(jpath)[0]
    assert walmart.postings[0].money.amount == Decimal("-91.00")
    assert walmart.postings[1].account == "expenses:household"
    assert walmart.status == "*"  # merge kept cleared
    assert "tag:checked" in walmart.comment
    assert "fitid:F1" in walmart.comment
    assert result["modified"] == 1
    undo_import(root, jpath, result["import_id"])
    assert parse_file(jpath)[0].postings[0].money.amount == \
        Decimal("-90.41")


def test_confirm_on_conflict_defaults_and_excluded_row(tmp_path):
    root = _org(tmp_path)
    jpath = journal_file("organization-1")
    result = confirm_import(CSV, jpath, RULES, org_root=root,
                            on_conflict="skip")
    assert result["kept_existing"] == 1
    assert result["skipped_duplicates"] == 1
    # Excluded conflict row never blocks confirm.
    root2 = _org(tmp_path / "b")
    jpath2 = journal_file("organization-1")
    result2 = confirm_import(
        CSV, jpath2, RULES, org_root=root2,
        overrides={0: {"include": False}})
    assert result2["excluded"] == 1
    assert result2["imported"] == 1


def test_replace_in_included_journal_file(tmp_path):
    root = _org(tmp_path, journal="include 2026.journal\n")
    jdir = journal_file("organization-1").parent
    (jdir / "2026.journal").write_text(JOURNAL)
    tree = load_journal_tree(journal_file("organization-1"))
    assert [t.description for t in tree.transactions][0] == \
        "WALMART SUPERCENTER #4521"
    result = confirm_import(
        CSV, journal_file("organization-1"), RULES, org_root=root,
        conflict_resolutions={0: {"choice": 2}})
    assert "POS DEBIT" in (jdir / "2026.journal").read_text()
    assert "POS DEBIT" not in \
        journal_file("organization-1").read_text().split(
            "NEW SHOP")[0]
    undo_import(root, journal_file("organization-1"),
                result["import_id"])
    assert (jdir / "2026.journal").read_text() == JOURNAL


def test_apply_failure_restores_backups(tmp_path, monkeypatch):
    jpath = tmp_path / "main.journal"
    jpath.write_text(JOURNAL)
    tree = load_journal_tree(jpath)
    import aledger.services.import_apply as apply_mod
    real = apply_mod.atomic_write
    calls = {"n": 0}

    def flaky(path, text, mode=0o600):
        calls["n"] += 1
        if calls["n"] == 1:
            real(path, "2026-01-09 BROKEN\n"
                       "    assets:bank:checking  $-1.00\n")
            raise OSError("simulated write failure")
        return real(path, text, mode=mode)

    monkeypatch.setattr(apply_mod, "atomic_write", flaky)
    with pytest.raises(OSError):
        write_plan(tree, [txn("2026-01-04", "NEW", "-1.00")], {})
    assert jpath.read_text() == JOURNAL


# --- legacy import_csv + CLI chooser ---------------------------------

def _csv_file(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "bank.csv"
    path.write_text(CSV)
    journal = tmp_path / "journal" / "main.journal"
    journal.parent.mkdir()
    journal.write_text(JOURNAL)
    return path, journal


def test_import_csv_skip_replace_add_and_cancel(tmp_path):
    path, journal = _csv_file(tmp_path)
    preview = import_csv(path, journal, RULES)
    assert preview["conflict_count"] == 1
    assert preview["imported"] == 1  # clean only, conflict kept
    cancelled = import_csv(path, journal, RULES, write=True,
                           on_conflict="ask",
                           chooser=lambda conflicts: None)
    assert cancelled["cancelled"] is True
    assert journal.read_text() == JOURNAL
    assert path.is_file()  # not archived on cancel
    result = import_csv(path, journal, RULES, write=True,
                        on_conflict="replace")
    assert result["replaced"] == 1
    assert "POS DEBIT" in journal.read_text()
    assert not path.exists()  # archived


def test_import_csv_ask_chooser_and_headless(tmp_path, monkeypatch):
    path, journal = _csv_file(tmp_path)
    seen = {}

    def chooser(conflicts):
        seen["n"] = len(conflicts)
        return {conflicts[0]["index"]: {"choice": 4}}

    result = import_csv(path, journal, RULES, write=True,
                        on_conflict="ask", chooser=chooser)
    assert seen["n"] == 1
    assert result["added_not_duplicate"] == 1
    # Headless ask: skip + report, never hang.
    path2, journal2 = _csv_file(tmp_path / "h")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    headless = import_csv(path2, journal2, RULES, write=True,
                          on_conflict="ask")
    assert headless["headless_conflicts_skipped"] == 1
    assert headless["kept_existing"] == 1


def test_text_chooser_keys_modified_and_apply_all():
    conflict = ConflictMatcher(
        [txn("2026-01-02", "SHOP", "-10.00", status="*",
             comment="tag:keep")], BANK).classify(
        0, txn("2026-01-03", "SHOP", "-11.00"))["conflict"]
    assert "1 Existing" in format_conflict(conflict)
    assert "3 Modified" in format_conflict(conflict)
    answers = iter(["3", "", "", "-12.00", "", "", "", "", ""])
    out = []
    resolutions = choose_conflicts(
        [conflict], input_fn=lambda prompt="": next(answers),
        print_fn=out.append)
    assert resolutions[0]["choice"] == 3
    assert resolutions[0]["modified"]["amount"] == "-12.00"
    two = [conflict, {**conflict, "index": 5}]
    answers = iter(["a1"])
    resolutions = choose_conflicts(
        two, input_fn=lambda prompt="": next(answers),
        print_fn=lambda *a: None)
    assert resolutions == {0: {"choice": 1, "modified": None},
                           5: {"choice": 1, "modified": None}}
    assert choose_conflicts(
        [conflict], input_fn=lambda prompt="": "q",
        print_fn=lambda *a: None) is None


def test_cli_flags_on_conflict():
    parser = argparse.ArgumentParser()
    add_import_arguments(parser)
    args = parser.parse_args(["--on-conflict", "replace",
                              "--conflict-ui", "tui"])
    assert args.on_conflict == "replace"
    assert args.conflict_ui == "tui"
    assert parser.parse_args([]).on_conflict == "ask"


def test_tui_cursor_movement():
    assert move_cursor(0, 10, "j") == 1
    assert move_cursor(0, 10, "k") == 0
    assert move_cursor(3, 10, "g") == 0
    assert move_cursor(3, 10, "G") == 9
    assert move_cursor(3, 10, "pagedown", page=5) == 8
    assert move_cursor(3, 10, "ctrl-u", page=5) == 0
    assert move_cursor(3, 10, "end") == 9
    assert move_cursor(3, 10, "home") == 0


# --- OFX FITID --------------------------------------------------------

OFX = """OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD
<BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260103<TRNAMT>-95.00
<FITID>F1<NAME>WALMART SUPERCENTER #4521</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260104<TRNAMT>-12.00
<FITID>F2<NAME>NEW SHOP</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""


def test_ofx_fitid_conflict_not_auto_skipped():
    journal = [txn("2026-01-02", "WALMART SUPERCENTER #4521",
                   "-90.41", status="*",
                   comment="tag:groceries, fitid:F1")]
    full = ofx_import_plan_full(parse_ofx(OFX), journal, RULES,
                                on_conflict="ask")
    assert full["report"]["conflict_count"] == 1
    assert full["unresolved"] == [0]
    assert full["report"]["skipped_duplicates"] == 0
    replaced = ofx_import_plan_full(parse_ofx(OFX), journal, RULES,
                                    on_conflict="replace")
    assert replaced["report"]["replaced"] == 1
    assert replaced["replacements"][0].comment == "fitid:F1"


# --- web chooser contract ---------------------------------------------

def test_web_chooser_keyboard_css_and_page():
    js = (STATIC / "import-conflicts.js").read_text()
    render = (STATIC / "import-conflict-render.js").read_text()
    css = (STATIC / "import.css").read_text()
    page = (STATIC.parent / "import_page.py").read_text()
    for token in ('"1", "2", "3", "4"', '"j"', '"k"', '"g"',
                  '"G"', "PageDown", "PageUp", "Home", "End",
                  '"h"', '"l"', "Tab", "Escape", "Enter",
                  "ArrowDown", "ArrowUp", "ArrowLeft",
                  "ArrowRight", "ctrlKey", "showModal",
                  "applyAll", "Final summary", "advance",
                  "scrollIntoView", "stopImmediatePropagation"):
        assert token in js, token
    for token in ("data-modified-field", "conflict-txn-head",
                  "diff", "Use modified values"):
        assert token in render, token
    for token in ("min-height:48px", "@media (max-width:720px)",
                  "100dvh", "position:sticky",
                  "grid-template-columns:repeat(3",
                  "grid-template-columns:minmax(0,1fr)",
                  ".diff{", "prefers-reduced-motion"):
        assert token in css, token
    assert 'id="import-conflict-dialog"' in page
    assert "import-conflict-render.js" in page
    assert "import-conflicts.js" in page
    assert "Cancel — write nothing" in page
    for name in ("import.js", "import-conflicts.js",
                 "import-conflict-render.js", "import.css"):
        assert len((STATIC / name).read_text().splitlines()) <= 300


def test_web_request_parsing_and_static_whitelist():
    from aledger.web.import_request import conflict_resolutions
    from aledger.web.static_routes import STATIC_FILES
    resolutions, on_conflict, error = conflict_resolutions({
        "conflict_resolutions": {"0": {"choice": 3,
                                       "modified": {"amount": "-1"}}},
        "on_conflict": "ask"})
    assert error is None and on_conflict == "ask"
    assert resolutions[0]["choice"] == 3
    assert conflict_resolutions(
        {"conflict_resolutions": {"0": {"choice": 9}}})[2]
    assert conflict_resolutions({"on_conflict": "merge"})[2]
    assert "/static/import-conflicts.js" in STATIC_FILES
    assert "/static/import-conflict-render.js" in STATIC_FILES
