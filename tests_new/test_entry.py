"""test_entry — manual entry add/edit/delete/undo + tags, CLI, and
the /api/entry web routes (fake handler context; handlers.py wiring
is the coordinator's). Synthetic journal only, no network."""
from __future__ import annotations

import json
import os
import stat
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import pytest

from aledger.auth import ACL
from aledger.core.errors import AledgerError
from aledger.core.paths import ensure_organization, journal_file
from aledger.entry import logic
from aledger.entry.cli import main as entry_main
from aledger.entry.undo import undo_path
from aledger.journal import parse_file
from aledger.org import archive_organization
from aledger.web.entry_routes import handle_entry

ORG = "organization-1"
JOURNAL = """\
; synthetic header comment
include other.journal
commodity $1,000.00
P 2026-01-01 ILS $0.27

2026-01-01 Opening balances
    assets:bank:checking  $1,000.00
    equity:opening-balances  $-1,000.00

; a comment between transactions
2026-01-03 WALMART SUPERCENTER  ; tag:household, note:weekly
    assets:bank:checking  $-367.32
    expenses:food:grocery  $367.32

2026-01-04 PAYROLL
    assets:bank:checking  $2,000.00
    assets:retirement:401k  $500.00
    income:salary  $-2,500.00
"""


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    return tmp_path


def _text() -> str:
    return journal_file(ORG).read_text(encoding="utf-8")


def _add(**kw):
    kw.setdefault("description", "COFFEE SHOP")
    kw.setdefault("account", "expenses:food:dining")
    kw.setdefault("amount", "12.50")
    kw.setdefault("date", "2026-01-05")
    return logic.add_transaction(ORG, **kw)


# -- add / list -------------------------------------------------------

def test_add_appends_balanced_entry_and_preserves_journal(org):
    result = _add(tags=["reimbursable", "work"])
    assert result["entry"]["index"] == 4
    assert result["entry"]["tags"] == ["reimbursable", "work"]
    text = _text()
    assert text.startswith(JOURNAL)  # includes/comments untouched
    assert "2026-01-05 COFFEE SHOP  ; tag:reimbursable, tag:work" in text
    assert "assets:bank:checking  $-12.50" in text
    assert "expenses:food:dining  $12.50" in text
    assert Path(result["backup"]).is_file()
    assert len(parse_file(journal_file(ORG))) == 4


def test_add_custom_from_account_and_negative_amount(org):
    result = _add(description="REFUND", amount="-5.00",
                  from_account="assets:bank:savings")
    postings = {p["account"]: p["amount"]
                for p in result["entry"]["postings"]}
    assert postings == {"assets:bank:savings": "5.00",
                        "expenses:food:dining": "-5.00"}


@pytest.mark.parametrize("amount", ["0", "0.00", "abc", "1.005",
                                    "1e3", "", None, 1.5, True])
def test_add_rejects_bad_amounts(org, amount):
    with pytest.raises(AledgerError) as exc:
        _add(amount=amount)
    assert exc.value.code == "bad-input"
    assert _text() == JOURNAL  # nothing written


@pytest.mark.parametrize("kw", [
    {"description": ""}, {"description": "a; tag:injected"},
    {"description": "two\nlines"}, {"description": "* cleared"},
    {"account": "not an account!"}, {"account": "assets:bank:checking"},
    {"from_account": "bad acct!"}, {"date": "2026-13-01"},
    {"date": "01/05/2026"}, {"tags": ["bad tag"]},
])
def test_add_rejects_bad_fields(org, kw):
    with pytest.raises(AledgerError):
        _add(**kw)
    assert _text() == JOURNAL


def test_list_entries_global_indexes_and_limit(org):
    _add()
    entries = logic.list_entries(ORG, limit=2)
    assert [e["index"] for e in entries] == [3, 4]
    assert entries[0]["description"] == "PAYROLL"
    assert logic.list_entries(ORG)[1]["tags"] == ["household"]
    with pytest.raises(AledgerError):
        logic.list_entries(ORG, limit=0)


def test_missing_journal_is_coded_error(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    with pytest.raises(AledgerError) as exc:
        _add()
    assert exc.value.code == "no-journal"


# -- edit -------------------------------------------------------------

def test_edit_description_date_account_amount(org):
    result = logic.edit_transaction(
        ORG, 2, description="WALMART MARKET", date="2026-01-06",
        account="expenses:food:market", amount="400.00")
    entry = result["entry"]
    assert entry["description"] == "WALMART MARKET"
    assert entry["date"] == "2026-01-06"
    assert entry["tags"] == ["household"]  # comment preserved
    postings = {p["account"]: p["amount"] for p in entry["postings"]}
    assert postings == {"assets:bank:checking": "-400.00",
                        "expenses:food:market": "400.00"}
    assert "; a comment between transactions" in _text()
    assert "include other.journal" in _text()


def test_edit_amount_only_keeps_account_and_commodity(org):
    logic.edit_transaction(ORG, 2, amount=Decimal("10.00"))
    assert "expenses:food:grocery  $10.00" in _text()
    assert "assets:bank:checking  $-10.00" in _text()


def test_edit_split_entry_header_only(org):
    result = logic.edit_transaction(ORG, 3, description="PAYROLL JAN")
    assert result["changed"]
    with pytest.raises(AledgerError) as exc:
        logic.edit_transaction(ORG, 3, amount="1.00")
    assert exc.value.code == "bad-input"


def test_edit_noop_and_nothing_and_bad_index(org):
    assert logic.edit_transaction(ORG, 2,
                                  description="WALMART SUPERCENTER"
                                  )["changed"] is False
    with pytest.raises(AledgerError):
        logic.edit_transaction(ORG, 2)
    for bad in (0, 4, -1, "2"):
        with pytest.raises(AledgerError) as exc:
            logic.edit_transaction(ORG, bad, description="X")
        assert exc.value.code == "not-found"


# -- delete / undo ----------------------------------------------------

def test_delete_and_undo_restores_exactly(org):
    logic.delete_transaction(ORG, 2)
    text = _text()
    assert "WALMART" not in text
    assert "; a comment between transactions" in text  # not swallowed
    assert "include other.journal" in text
    result = logic.undo_last(ORG)
    assert result["undone"] == "delete"
    assert _text() == JOURNAL


def test_undo_add_edit_tag_in_lifo_order(org):
    _add()
    logic.edit_transaction(ORG, 4, amount="20.00")
    logic.tag_transaction(ORG, 4, "work")
    assert logic.undo_last(ORG)["undone"] == "tag"
    assert "tag:work" not in _text()
    assert logic.undo_last(ORG)["undone"] == "edit"
    assert "$12.50" in _text()
    assert logic.undo_last(ORG)["undone"] == "add"
    assert _text() == JOURNAL
    with pytest.raises(AledgerError) as exc:
        logic.undo_last(ORG)
    assert exc.value.code == "not-found"


def test_undo_stack_file_is_private(org):
    _add()
    path = undo_path(ORG)
    assert path.parent.name == "config"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    json.loads(path.read_text())  # valid JSON


def test_undo_refuses_when_journal_changed(org):
    logic.edit_transaction(ORG, 2, description="CHANGED")
    journal_file(ORG).write_text(
        _text().replace("CHANGED", "TAMPERED"), encoding="utf-8")
    with pytest.raises(AledgerError):
        logic.undo_last(ORG)
    assert "TAMPERED" in _text()  # left alone, record kept for retry


def test_delete_last_entry_and_undo(org):
    logic.delete_transaction(ORG, 3)
    assert "PAYROLL" not in _text()
    logic.undo_last(ORG)
    assert [t.description for t in parse_file(journal_file(ORG))] == \
        ["Opening balances", "WALMART SUPERCENTER", "PAYROLL"]


# -- tags -------------------------------------------------------------

def test_tag_untag_round_trip_and_noops(org):
    result = logic.tag_transaction(ORG, 3, "income")
    assert result["entry"]["tags"] == ["income"]
    assert "2026-01-04 PAYROLL  ; tag:income" in _text()
    assert logic.tag_transaction(ORG, 3, "income")["changed"] is False
    result = logic.untag_transaction(ORG, 2, "household")
    assert result["entry"]["tags"] == []
    assert "note:weekly" in _text()  # other comment parts survive
    assert logic.untag_transaction(ORG, 2, "household")["changed"] \
        is False
    with pytest.raises(AledgerError):
        logic.tag_transaction(ORG, 3, "bad tag!")


# -- archived ---------------------------------------------------------

def test_archived_org_blocks_all_writes(org):
    archive_organization(None, ORG)
    for fn in (lambda: _add(),
               lambda: logic.edit_transaction(ORG, 1, description="X"),
               lambda: logic.delete_transaction(ORG, 1),
               lambda: logic.tag_transaction(ORG, 1, "x"),
               lambda: logic.undo_last(ORG)):
        with pytest.raises(AledgerError) as exc:
            fn()
        assert exc.value.code == "archived"
    assert logic.list_entries(ORG)  # reads still work


# -- CLI --------------------------------------------------------------

def test_cli_add_list_edit_tag_delete_undo(org, capsys):
    assert entry_main(["add", "--description", "COFFEE",
                       "--account", "expenses:food:dining",
                       "--amount", "4.25", "--date", "2026-01-05",
                       "--tag", "work", "--yes", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["entry"]["index"] == 4
    assert entry_main(["list", "--limit", "1"]) == 0
    assert "COFFEE" in capsys.readouterr().out
    assert entry_main(["edit", "4", "--amount", "5.00", "--yes"]) == 0
    capsys.readouterr()
    assert entry_main(["untag", "4", "work", "--yes"]) == 0
    capsys.readouterr()
    assert entry_main(["delete", "4", "--yes"]) == 0
    capsys.readouterr()
    assert entry_main(["undo", "--yes"]) == 0
    assert "COFFEE" in _text()


def test_cli_mutation_without_yes_non_tty_fails(org, capsys):
    assert entry_main(["delete", "1"]) != 0
    assert "Opening balances" in _text()


def test_cli_bad_amount_coded_error_no_financial_data(org, capsys):
    assert entry_main(["add", "--description", "SECRET MERCHANT",
                       "--account", "expenses:food:dining",
                       "--amount", "0", "--yes"]) != 0
    err = capsys.readouterr().err
    assert "bad-input" in err and "SECRET MERCHANT" not in err


# -- web routes (fake handler) ----------------------------------------

class _Headers(dict):
    def get(self, key, default=""):
        return super().get(key, default)


class _FakeHandler:
    """The web.handlers.Handler surface handle_entry needs, with the
    real ACL behind _require (viewer must get 403)."""

    def __init__(self, method, body=None, user="editor",
                 token_ok=True):
        self.command = method
        self.headers = _Headers({"X-User": user})
        self._body = body or {}
        self._token_ok = token_ok
        self.acl = ACL()
        self.acl.grant("owner", ORG, "owner")
        self.acl.grant("editor", ORG, "editor")
        self.acl.grant("viewer", ORG, "viewer")
        self.response = None

    def _check_token(self):
        if not self._token_ok:
            self._json(401, {"error": "unauthorized"})
            return False
        return True

    def _require(self, user, organization, action):
        self.acl.require(user, organization, action)

    def _read_json(self):
        return self._body, None

    def _json(self, code, obj):
        self.response = (code, obj)


def _org_from(qs, headers, fields=None):
    fields = fields or {}
    return (fields.get("organization") or qs.get("organization",
            [None])[0] or headers.get("X-Organization") or ORG)


def _call(method, path, body=None, **kw):
    handler = _FakeHandler(method, body, **kw)
    assert handle_entry(handler, urlparse(path), _org_from) is True
    return handler.response


def test_web_add_edit_tag_delete_undo(org):
    code, body = _call("POST", "/api/entry", {
        "description": "COFFEE", "account": "expenses:food:dining",
        "amount": "4.25", "date": "2026-01-05", "tags": ["work"]})
    assert code == 201 and body["entry"]["index"] == 4
    assert "backup" not in body  # no filesystem paths in responses
    code, body = _call("PATCH", "/api/entry/4", {"amount": "5.00"})
    assert code == 200 and body["changed"]
    code, body = _call("POST", "/api/entry/4/tags",
                       {"tag": "work", "action": "remove"})
    assert code == 200 and body["entry"]["tags"] == []
    code, _ = _call("DELETE", "/api/entry/4")
    assert code == 200 and "COFFEE" not in _text()
    code, body = _call("POST", "/api/entry/undo", {})
    assert code == 200 and body["undone"] == "delete"
    assert "COFFEE" in _text()


def test_web_viewer_forbidden_and_token_required(org):
    body = {"description": "X", "account": "expenses:food",
            "amount": "1.00"}
    assert _call("POST", "/api/entry", body, user="viewer")[0] == 403
    assert _call("DELETE", "/api/entry/1", {}, user="viewer")[0] == 403
    assert _call("POST", "/api/entry", body, token_ok=False)[0] == 401
    assert _text() == JOURNAL


def test_web_validation_and_status_codes(org):
    assert _call("POST", "/api/entry",
                 {"description": "X", "account": "expenses:food",
                  "amount": 1.5})[0] == 400  # JSON float money
    assert _call("POST", "/api/entry",
                 {"description": "X", "account": "expenses:food",
                  "amount": "0"})[0] == 400
    assert _call("POST", "/api/entry",
                 {"description": "X", "account": "expenses:food",
                  "amount": "1.00", "surprise": 1})[0] == 400
    assert _call("PATCH", "/api/entry/99",
                 {"description": "X"})[0] == 404
    assert _call("GET", "/api/entry")[0] == 405
    handler = _FakeHandler("GET")
    assert handle_entry(handler, urlparse("/api/balance"),
                        _org_from) is False  # not our route
    archive_organization(None, ORG)
    code, body = _call("POST", "/api/entry",
                       {"description": "X", "account": "expenses:food",
                        "amount": "1.00"})
    assert code == 409 and body["code"] == "archived"
