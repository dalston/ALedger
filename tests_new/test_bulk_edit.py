"""test_bulk_edit — services.bulk_edit + /api/transactions/bulk-edit.

Bulk edit applies any field except amount/description (rejected),
only set fields change, splits skip From/To, one undo restores
the batch, and the Web refresh/flash contract is wired.
Synthetic journal in tmp data only.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import pytest

from aledger.core.errors import AledgerError
from aledger.core.paths import ensure_organization, journal_file
from aledger.entry import logic
from aledger.journal import parse_file
from aledger.services.bulk_edit import bulk_edit
from aledger.web.entry_routes import handle_entry

ORG = "organization-1"
JOURNAL = """\
2026-01-03 * WALMART SUPERCENTER  ; tag:household, weekly shop
    assets:bank:checking  $-367.32
    expenses:food:grocery  $367.32

2026-01-04 TARGET
    assets:bank:checking  $-50.00
    expenses:household  $50.00

2026-01-05 PAYROLL  ; tag:income
    assets:bank:checking  $2,000.00
    assets:retirement:401k  $500.00
    income:salary  $-2,500.00

2026-01-06 REFUND STORE
    assets:bank:checking  $12.34
    expenses:household  $-12.34
"""
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    return tmp_path


def _txns():
    return parse_file(journal_file(ORG))


def test_all_fields_applied_untouched_preserved(org):
    result = bulk_edit(ORG, [1, 2], {
        "date": "2026-02-01", "from_account": "assets:bank:savings",
        "to_account": "expenses:food:market", "status": "pending",
        "tags": {"mode": "add", "values": ["reviewed"]},
        "comment": {"mode": "append", "value": "checked"}})
    assert result["changed_indexes"] == [1, 2]
    assert result["resolved_date"] == "2026-02-01"
    assert result["fields_changed"] == [
        "date", "from_account", "to_account", "status", "tags",
        "comment"]
    for txn in _txns()[:2]:
        assert txn.date.isoformat() == "2026-02-01"
        assert txn.status == "!"
        accounts = [p.account for p in txn.postings]
        assert accounts == ["assets:bank:savings",
                            "expenses:food:market"]
        assert "reviewed" in txn.comment
        assert "checked" in txn.comment
    # Amounts + descriptions never touched; other rows untouched.
    assert _txns()[0].description == "WALMART SUPERCENTER"
    assert str(_txns()[0].postings[1].money.amount) == "367.32"
    assert "household" in _txns()[0].comment  # old tag kept (add)
    assert "weekly shop" in _txns()[0].comment  # append keeps text
    assert _txns()[2].date.isoformat() == "2026-01-05"


def test_only_set_fields_change(org):
    bulk_edit(ORG, [2], {"status": "cleared"})
    txn = _txns()[1]
    assert txn.status == "*"
    assert txn.date.isoformat() == "2026-01-04"
    assert [p.account for p in txn.postings] == [
        "assets:bank:checking", "expenses:household"]


def test_amount_and_description_rejected(org):
    for fields in ({"amount": "1.00"}, {"description": "X"},
                   {"amount": "1.00", "status": "cleared"},
                   {"bogus": 1}, {}):
        with pytest.raises(AledgerError) as exc:
            bulk_edit(ORG, [1], fields)
        assert exc.value.code == "bad-input"
    assert journal_file(ORG).read_text() == JOURNAL


def test_tag_and_comment_modes(org):
    bulk_edit(ORG, [1], {"tags": {"mode": "replace",
                                  "values": ["food"]},
                         "comment": {"mode": "replace",
                                     "value": "new note"}})
    txn = _txns()[0]
    assert "tag:food" in txn.comment
    assert "household" not in txn.comment
    assert "new note" in txn.comment
    assert "weekly shop" not in txn.comment
    bulk_edit(ORG, [1], {"tags": {"mode": "remove",
                                  "values": ["food"]},
                         "comment": {"mode": "clear"}})
    assert _txns()[0].comment == ""
    bulk_edit(ORG, [1], {"tags": {"mode": "replace", "values": []}})
    assert _txns()[0].comment == ""


def test_split_skips_accounts_but_applies_header(org):
    result = bulk_edit(ORG, [3], {
        "to_account": "expenses:food", "status": "cleared",
        "tags": {"mode": "add", "values": ["payday"]}})
    assert result["skipped"] == [{
        "index": 3, "field": "accounts",
        "reason": "split transaction: From/To skipped"}]
    txn = _txns()[2]
    assert txn.status == "*"
    assert "payday" in txn.comment
    assert [p.account for p in txn.postings] == [
        "assets:bank:checking", "assets:retirement:401k",
        "income:salary"]


def test_refund_to_from_semantic(org):
    # Refund row: To is expenses:* even though its amount is < 0.
    bulk_edit(ORG, [4], {"to_account": "expenses:returns",
                         "from_account": "assets:bank:savings"})
    assert [p.account for p in _txns()[3].postings] == [
        "assets:bank:savings", "expenses:returns"]
    assert str(_txns()[3].postings[1].money.amount) == "-12.34"


def test_fuzzy_date_and_bad_inputs(org):
    result = bulk_edit(ORG, [2], {"date": "yesterday"})
    assert result["resolved_date"] == \
        result["updated"][0]["date"]
    for indexes, fields in (
            ([], {"status": "cleared"}), ([99], {"status": "x"}),
            ([1], {"date": "not a date"}),
            ([1], {"to_account": "bad acct!"}),
            ([1], {"tags": {"mode": "add", "values": []}}),
            ([1], {"comment": {"mode": "append", "value": ""}}),
            ([1], {"from_account": "expenses:x",
                   "to_account": "expenses:x"})):
        with pytest.raises(AledgerError):
            bulk_edit(ORG, indexes, fields)


def test_one_undo_restores_whole_batch(org):
    bulk_edit(ORG, [1, 2, 4], {"status": "pending",
                               "to_account": "expenses:misc"})
    assert journal_file(ORG).read_text() != JOURNAL
    result = logic.undo_last(ORG)
    assert result["undone"] == "bulk-edit"
    assert journal_file(ORG).read_text() == JOURNAL


def test_unchanged_rows_reported_no_write(org):
    result = bulk_edit(ORG, [1], {"status": "cleared",
                                  "to_account":
                                  "expenses:food:grocery"})
    assert result["changed"] is False
    assert result["unchanged_indexes"] == [1]
    assert journal_file(ORG).read_text() == JOURNAL


class _Handler:
    command = "POST"
    headers = {"X-User": "local"}

    def __init__(self, body, role="write"):
        self._body, self._role = body, role
        self.sent = None

    def _check_token(self):
        return True

    def _read_json(self):
        return self._body, None

    def _require(self, user, organization, action):
        if self._role != "write":
            raise PermissionError("viewer is read-only")

    def _json(self, status, payload):
        self.sent = (status, payload)

    def _error_response(self, exc):  # pragma: no cover
        raise AssertionError(exc)


def _post(body, role="write"):
    handler = _Handler(body, role)
    assert handle_entry(
        handler, urlparse("/api/transactions/bulk-edit"),
        lambda qs, headers, data: data.get("organization", ORG))
    return handler.sent


def test_endpoint_updated_rows_and_rejections(org):
    status, payload = _post({
        "organization": ORG, "indexes": [1, 2],
        "fields": {"to_account": "expenses:food:market",
                   "tags": {"mode": "add", "values": ["done"]}}})
    assert status == 200
    assert payload["changed_indexes"] == [1, 2]
    assert [e["flow"]["destination"]
            for e in payload["updated"]] == [
                "expenses:food:market"] * 2
    assert all("done" in e["tags"] for e in payload["updated"])
    for body in ({"indexes": [1], "fields": {"amount": "5"}},
                 {"indexes": [1], "fields": {"description": "x"}},
                 {"indexes": "1", "fields": {"status": "cleared"}},
                 {"indexes": [1], "fields": {"status": "cleared"},
                  "extra": 1}):
        status, _ = _post({"organization": ORG, **body})
        assert status == 400
    status, _ = _post({"organization": ORG, "indexes": [1],
                       "fields": {"status": "cleared"}},
                      role="read")
    assert status == 403


def test_web_refresh_flash_contract():
    static = ROOT / "lib/aledger/web/static"
    bulk = (static / "bulk-edit.js").read_text()
    search = (static / "search.js").read_text()
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    css = (static / "selection.css").read_text()
    # In-place refresh (not reload) + flash + filter departures.
    assert "hlRefreshView" in search
    assert "hlRefreshView" in bulk
    assert "bulk-updated" in bulk and "bulk-updated" in css
    assert "no longer match the current filter" in bulk
    assert "prefers-reduced-motion" in css
    # Panel fields: every field but amount/description.
    for field_id in ("bulk-date", "bulk-from-account",
                     "bulk-account", "bulk-status", "bulk-tags",
                     "bulk-comment", "bulk-ai", "bulk-apply"):
        assert field_id in shell
    assert "bulk-amount" not in shell
    assert "bulk-description" not in shell
    # Old per-row PATCH chain + reload path is gone.
    interact = (static / "interact.js").read_text()
    assert '"/api/entry/" + box.value' not in interact
    # B shortcut + Enter/Esc in panel.
    assert 'ev.key === "B"' in bulk
    assert '"Enter"' in bulk and '"Escape"' in bulk
