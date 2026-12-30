"""test_ai_assign_undo_status — Ask AI tray action + bulk AI
auto-assign (threshold apply, one undo), From-never-AI,
session undo/redo stack, AI prompt account-list rule,
long-account fit, status-bar messages, import catch-all =
expenses:uncategorized (never expenses:household)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from aledger.ai.suggest import build_prompt, default_candidates
from aledger.categorize import Categoriser
from aledger.core.paths import ensure_organization, journal_file
from aledger.csv_import.pipeline import preview_import
from aledger.entry import logic
from aledger.journal import parse_file
from aledger.rules import parse_rules
from aledger.services.ai_assign import ai_auto_assign
from aledger.services.bulk_edit import bulk_edit
from aledger.web.txn_actions import ACTIONS, txn_actions_html

ORG = "organization-1"
ROOT = Path(__file__).resolve().parents[1]
JOURNAL = """\
2026-01-03 MYSTERY SHOP
    assets:bank:checking  $-42.00
    expenses:uncategorized  $42.00

2026-01-04 WALMART SUPERCENTER
    assets:bank:checking  $-367.32
    expenses:food:grocery  $367.32

2026-01-05 SPLIT STORE
    assets:bank:checking  $-30.00
    expenses:food:grocery  $10.00
    expenses:household  $20.00
"""


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    return tmp_path


class Fake:
    model = "qwen4:latest"
    timeout = 5

    def __init__(self, account, confidence):
        self.reply = json.dumps({
            "account": account, "confidence": confidence,
            "rationale": "fits"})
        self.prompts = []

    def chat(self, prompt):
        self.prompts.append(prompt)
        return self.reply


def _accounts(index):
    txn = parse_file(journal_file(ORG))[index - 1]
    return [p.account for p in txn.postings]


# --- AI auto-assign threshold + prompt ----------------------

def test_ai_assign_applies_existing_at_threshold(org):
    fake = Fake("expenses:food:grocery", 0.82)
    result = ai_auto_assign(ORG, [1], client=fake)
    assert result["changed_indexes"] == [1]
    assert result["assigned"][0]["applied"] is True
    assert "expenses:food:grocery" in _accounts(1)
    # Full current account list fed as primary options.
    prompt = fake.prompts[0]
    assert "PRIMARY options" in prompt
    assert "- assets:bank:checking" in prompt
    assert "- expenses:household" in prompt
    assert "ONLY if none of the current accounts" in prompt
    assert "lowercase colon hierarchy" in prompt
    state = logic.history_state(ORG)
    assert state["undo_label"] == \
        "AI assign to expenses:food:grocery"


def test_ai_assign_below_threshold_proposal_only(org):
    result = ai_auto_assign(
        ORG, [1], client=Fake("expenses:food:grocery", 0.4))
    assert result["changed_indexes"] == []
    assert result["proposals"][0]["applied"] is False
    assert "below 60%" in result["proposals"][0]["reason"]
    assert "expenses:uncategorized" in _accounts(1)


def test_ai_assign_new_account_needs_80(org):
    low = ai_auto_assign(
        ORG, [1], client=Fake("expenses:food:bakery", 0.7))
    assert low["changed_indexes"] == []
    assert low["proposals"][0]["is_new"] is True
    high = ai_auto_assign(
        ORG, [1], client=Fake("expenses:food:bakery", 0.9))
    assert high["changed_indexes"] == [1]
    assert "expenses:food:bakery" in _accounts(1)


def test_ai_assign_bulk_one_undo_split_skipped(org):
    result = ai_auto_assign(
        ORG, [1, 3], client=Fake("expenses:household", 0.9))
    assert result["changed_indexes"] == [1]
    assert result["skipped"][0]["reason"] == "split transaction"
    logic.undo_last(ORG)
    assert "expenses:uncategorized" in _accounts(1)
    logic.redo_last(ORG)
    assert "expenses:household" in _accounts(1)


def test_prompt_and_candidates_full_list(org):
    cands = default_candidates(ORG)
    assert "assets:bank:checking" in cands
    assert "expenses:uncategorized" not in cands
    prompt = build_prompt(["SHOP"], cands, allow_new=True)
    assert "never a bank account" in prompt


# --- undo/redo stack ----------------------------------------

def test_undo_redo_walk_and_new_edit_clears_redo(org):
    bulk_edit(ORG, [2], {"to_account": "expenses:food:market"})
    logic.tag_transaction(ORG, 2, "reviewed")
    assert logic.history_state(ORG)["undo_depth"] == 2
    undone = logic.undo_last(ORG)
    assert undone["label"] == "tag transaction"
    assert undone["history"]["can_redo"] is True
    redone = logic.redo_last(ORG)
    assert redone["label"] == "tag transaction"
    logic.undo_last(ORG)
    logic.undo_last(ORG)
    assert "expenses:food:grocery" in _accounts(2)
    # New edit clears redo.
    logic.edit_transaction(ORG, 2, status="*")
    state = logic.history_state(ORG)
    assert state["can_redo"] is False
    with pytest.raises(Exception):
        logic.redo_last(ORG)


def test_undo_redo_delete_and_add(org):
    logic.delete_transaction(ORG, 2)
    assert len(parse_file(journal_file(ORG))) == 2
    logic.undo_last(ORG)
    assert len(parse_file(journal_file(ORG))) == 3
    logic.redo_last(ORG)
    assert len(parse_file(journal_file(ORG))) == 2
    logic.undo_last(ORG)
    logic.add_transaction(ORG, description="NEW SHOP",
                          account="expenses:household",
                          amount="9.99", date="2026-01-07")
    assert len(parse_file(journal_file(ORG))) == 4
    logic.undo_last(ORG)
    assert len(parse_file(journal_file(ORG))) == 3
    logic.redo_last(ORG)
    assert len(parse_file(journal_file(ORG))) == 4


# --- import catch-all ---------------------------------------

LEGACY_RULES = """\
if WALMART
 account2 expenses:food:grocery

account2 expenses:household
"""


def test_categoriser_default_never_household():
    cat = Categoriser(parse_rules(LEGACY_RULES))
    hit = cat.categorise("WALMART SUPERCENTER")
    assert (hit.account, hit.source) == \
        ("expenses:food:grocery", "rules")
    miss = cat.categorise("ZZZ UNKNOWN MERCHANT")
    assert (miss.account, miss.source) == \
        ("expenses:uncategorized", "uncategorized")


def test_import_preview_catch_all(org):
    csv = ("date,description,check_number,amount,balance,"
           "order,category\n"
           "01/06/2026,ZZZ UNKNOWN,, -12.00,100.00,1,\n")
    result = preview_import(csv, journal_file(ORG),
                            parse_rules(LEGACY_RULES))
    assert result["catch_all"] == "expenses:uncategorized"
    assert result["rules_default"] == "expenses:household"
    assert result["rows"][0]["account"] == \
        "expenses:uncategorized"
    assert result["counts"]["uncategorised"] == 1


def test_example_rules_fallback_uncategorized():
    text = (ROOT / "data-example" / "prosperity.rules") \
        .read_text(encoding="utf-8")
    assert parse_rules(text).default_account == \
        "expenses:uncategorized"


# --- web wiring contracts -----------------------------------

def _static(name):
    return (ROOT / "lib/aledger/web/static" / name) \
        .read_text(encoding="utf-8")


def test_tray_has_ask_ai_action():
    assert ("ai", "Ask AI — auto-assign account", "I") in ACTIONS
    html = txn_actions_html({
        "index": 1, "description": "SHOP", "date": "2026-01-03",
        "amount": "$42.00", "postings": []})
    assert 'data-action="ai"' in html
    assert "Ask AI" in html
    js = _static("txn-actions.js")
    assert "hlAiAssign.run" in js  # shared runner (ai-assign.js)
    assert "/api/ai/auto-assign" in _static("ai-assign.js")
    assert 'actionLabel: assigned ? "Undo" : null' in \
        _static("ai-assign.js")


def test_from_never_ai():
    js = _static("ai-suggest.js")
    for forbidden in ("entry-from", "flow-from", "flow-to",
                      "ie-from", "bulk-from"):
        assert forbidden not in js
    assert '["#entry-account", "to"]' in js
    assert '[".ie-to", "to"]' not in js  # row field: tray Ask AI only


def test_bulk_ai_and_status_bar_wiring():
    bulk = _static("bulk-edit.js")
    assert "bulk-ai-assign" in bulk
    assert "hlAiAssign.run" in bulk
    shell = (ROOT / "lib/aledger/web/shell.py") \
        .read_text(encoding="utf-8")
    assert 'id="bulk-ai-assign"' in shell
    assert 'id="status-bar"' in shell
    assert 'id="status-messages"' in shell
    assert 'aria-live="polite"' in shell
    status = _static("status-bar.js")
    assert "sessionStorage" in status
    assert "Ctrl+Z" in status and "redo" in status
    assert "10000" in status and "6000" in status
    css = _static("status.css")
    assert "#status-messages{margin-left:auto" in css
    assert "color:var(--fg)" in css
    # Unreadable inline feedback is gone everywhere.
    for name in ("ai-suggest.js", "assign.js", "bulk-edit.js",
                 "rules.js", "uncategorized.js"):
        assert "AI suggestion unavailable" not in _static(name)
    assert "color:var(--teal)" not in _static("assign.css")


def test_long_account_fit_contract():
    js = _static("account-fit.js")
    assert "acct-fit-overlay" in js
    assert "stepFor" in js
    css = _static("status.css")
    assert "-webkit-line-clamp:2" in css
    assert ".acct-fit-1" in css and ".acct-fit-3" in css
    assert "overflow-wrap:anywhere" in css
