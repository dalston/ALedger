"""test_entry_edit_fields — edit_transaction from_account/status/
tags/comment + $0.00 amounts, and the /api/entry PATCH fields.
Synthetic journal in tmp data only (pattern: test_entry.py)."""
from __future__ import annotations

from decimal import Decimal
from urllib.parse import urlparse

import pytest

from aledger.auth import ACL
from aledger.core.errors import AledgerError
from aledger.core.paths import ensure_organization, journal_file
from aledger.entry import logic
from aledger.journal import parse_file
from aledger.web.entry_routes import handle_entry

ORG = "organization-1"
JOURNAL = """\
2026-01-03 * WALMART SUPERCENTER  ; tag:household, note:weekly
    assets:bank:checking  $-367.32
    ; receipt in the glove box
    expenses:food:grocery  $367.32

2026-01-04 PAYROLL  ; tag:income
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


def _txn(index=1):
    return parse_file(journal_file(ORG))[index - 1]


# -- from_account -------------------------------------------------------

def test_edit_from_account_only_preserves_order_and_comments(org):
    result = logic.edit_transaction(
        ORG, 1, from_account="liabilities:credit:visa")
    postings = result["entry"]["postings"]
    assert [(p["account"], p["amount"]) for p in postings] == [
        ("liabilities:credit:visa", "-367.32"),
        ("expenses:food:grocery", "367.32")]
    text = _text()
    assert "; receipt in the glove box" in text  # indented comment
    assert "tag:household, note:weekly" in text  # header comment
    assert text.index("liabilities:credit:visa") < \
        text.index("expenses:food:grocery")


def test_edit_account_from_and_amount_together(org):
    result = logic.edit_transaction(
        ORG, 1, account="expenses:food:market",
        from_account="assets:bank:savings", amount="400.00")
    assert [(p["account"], p["amount"])
            for p in result["entry"]["postings"]] == [
        ("assets:bank:savings", "-400.00"),
        ("expenses:food:market", "400.00")]


def test_edit_from_account_rejections(org):
    for kw in ({"from_account": "expenses:food:grocery"},
               {"account": "assets:bank:checking"},
               {"account": "expenses:food",
                "from_account": "expenses:food"},
               {"from_account": "bad acct!"}):
        with pytest.raises(AledgerError) as exc:
            logic.edit_transaction(ORG, 1, **kw)
        assert exc.value.code == "bad-input"
    # Split entries: header edits fine, posting edits are not.
    with pytest.raises(AledgerError):
        logic.edit_transaction(
            ORG, 2, from_account="assets:bank:savings")
    assert _text() == JOURNAL  # nothing written by any rejection


def test_edit_income_counter_is_source_from_is_destination(org):
    # Established add/edit pair: account=counter, from_account=other.
    # For income that is source/destination respectively — the
    # entry's "flow" (txn_flow sign rule) names the flow sides.
    added = logic.add_transaction(
        ORG, description="BONUS", account="income:salary",
        amount="-2000.00", date="2026-01-05",
        from_account="assets:bank:checking")
    flow = added["entry"]["flow"]
    assert flow["destination"] == "assets:bank:checking"
    assert flow["from_account"] == "income:salary"
    assert flow["amount"] == "$2,000.00"
    result = logic.edit_transaction(
        ORG, 3, account="income:bonus",
        from_account="assets:bank:savings", amount="-2100.00")
    assert [(p["account"], p["amount"])
            for p in result["entry"]["postings"]] == [
        ("assets:bank:savings", "2100.00"),
        ("income:bonus", "-2100.00")]
    assert result["entry"]["flow"]["destination"] == \
        "assets:bank:savings"


# -- status -------------------------------------------------------------

def test_edit_status_set_clear_and_split(org):
    result = logic.edit_transaction(ORG, 1, status="!")
    assert result["entry"]["status"] == "!"
    assert _txn(1).status == "!"
    assert "2026-01-03 ! WALMART" in _text()
    result = logic.edit_transaction(ORG, 1, status="")
    assert result["entry"]["status"] == "" and _txn(1).status == ""
    # Header-only edit works on a split entry.
    assert logic.edit_transaction(ORG, 2, status="*")["changed"]
    assert _txn(2).status == "*"
    for bad in ("x", "**", 1, True):
        with pytest.raises(AledgerError):
            logic.edit_transaction(ORG, 1, status=bad)


# -- tags / comment -----------------------------------------------------

def test_edit_tags_replaces_preserving_other_comment(org):
    result = logic.edit_transaction(ORG, 1, tags=["work", "work",
                                                   "food"])
    assert result["entry"]["tags"] == ["work", "food"]
    assert "note:weekly" in _text()
    assert "tag:household" not in _text()
    result = logic.edit_transaction(ORG, 1, tags=[])
    assert result["entry"]["tags"] == []
    assert "note:weekly" in _text()
    for bad in ("work", ["bad tag"], [1], 3):
        with pytest.raises(AledgerError):
            logic.edit_transaction(ORG, 1, tags=bad)


def test_edit_comment_replaces_preserving_tags(org):
    result = logic.edit_transaction(
        ORG, 1, comment="big shop, mostly food")
    assert result["entry"]["tags"] == ["household"]
    assert result["entry"]["comment"] == \
        "big shop, mostly food, tag:household"
    assert "note:weekly" not in _text()
    result = logic.edit_transaction(ORG, 1, comment="")
    assert result["entry"]["comment"] == "tag:household"
    for bad in ("two\nlines", "semi;colon", "tag:injected",
                "note:x, tag:injected", 5):
        with pytest.raises(AledgerError):
            logic.edit_transaction(ORG, 1, comment=bad)


def test_edit_tags_and_comment_together(org):
    result = logic.edit_transaction(
        ORG, 2, tags=["salary"], comment="january pay")
    assert result["entry"]["tags"] == ["salary"]
    assert result["entry"]["comment"] == "january pay, tag:salary"
    assert _txn(2).comment == "january pay, tag:salary"


# -- zero amount --------------------------------------------------------

@pytest.mark.parametrize("amount", ["0", "0.00", "$0.00", 0,
                                    Decimal("0.00")])
def test_edit_amount_zero_allowed(org, amount):
    result = logic.edit_transaction(ORG, 1, amount=amount)
    assert [p["amount"] for p in result["entry"]["postings"]] == \
        ["0.00", "0.00"]
    assert _txn(1).postings[1].money.amount == Decimal("0.00")
    # ...and back again; accounts still editable at $0.00.
    logic.edit_transaction(ORG, 1, account="expenses:food:market",
                           from_account="assets:bank:savings")
    result = logic.edit_transaction(ORG, 1, amount="12.50")
    assert [p["amount"] for p in result["entry"]["postings"]] == \
        ["-12.50", "12.50"]


def test_edit_amount_zero_still_validates(org):
    for bad in (0.0, "0.000", True, "abc"):
        with pytest.raises(AledgerError):
            logic.edit_transaction(ORG, 1, amount=bad)
    # Add still rejects zero (only inline edit allows it).
    with pytest.raises(AledgerError):
        logic.add_transaction(
            ORG, description="X", account="expenses:food",
            amount="0.00", date="2026-01-05")


def test_edit_nothing_includes_new_fields(org):
    with pytest.raises(AledgerError):
        logic.edit_transaction(ORG, 1)
    # Clearing fields count as edits, and no-ops report unchanged.
    assert logic.edit_transaction(ORG, 1, status="*")["changed"] \
        is False
    assert logic.edit_transaction(
        ORG, 1, tags=["household"])["changed"] is True  # reordered


# -- web routes ---------------------------------------------------------

class _Headers(dict):
    def get(self, key, default=""):
        return super().get(key, default)


class _FakeHandler:
    def __init__(self, method, body=None):
        self.command = method
        self.headers = _Headers({"X-User": "editor"})
        self._body = body or {}
        self.acl = ACL()
        self.acl.grant("editor", ORG, "editor")
        self.response = None

    def _check_token(self):
        return True

    def _require(self, user, organization, action):
        self.acl.require(user, organization, action)

    def _read_json(self):
        return self._body, None

    def _json(self, code, obj):
        self.response = (code, obj)


def _org_from(qs, headers, fields=None):
    return (fields or {}).get("organization") or ORG


def _patch(index, body):
    handler = _FakeHandler("PATCH", body)
    assert handle_entry(handler, urlparse(f"/api/entry/{index}"),
                        _org_from) is True
    return handler.response


def test_web_patch_new_fields_round_trip(org):
    code, body = _patch(1, {
        "from_account": "liabilities:credit:visa", "status": "!",
        "tags": ["work"], "comment": "card shop",
        "amount": "0.00"})
    assert code == 200 and body["changed"]
    entry = body["entry"]
    assert entry["status"] == "!" and entry["tags"] == ["work"]
    assert entry["comment"] == "card shop, tag:work"
    assert [(p["account"], p["amount"]) for p in entry["postings"]] \
        == [("liabilities:credit:visa", "0.00"),
            ("expenses:food:grocery", "0.00")]
    # Clearing via empty values is an edit, not "nothing to edit".
    code, body = _patch(1, {"status": "", "tags": [],
                            "comment": ""})
    assert code == 200 and body["entry"]["status"] == ""
    assert body["entry"]["tags"] == []
    assert body["entry"]["comment"] == ""


def test_web_patch_new_field_type_validation(org):
    for body in ({"status": 1}, {"comment": ["x"]},
                 {"from_account": 5}, {"tags": "work"},
                 {"tags": [1]}, {"status": "x"},
                 {"comment": "a;b"}, {"surprise": 1},
                 {"status": None, "tags": None}):
        assert _patch(1, body)[0] == 400, body
    assert _text() == JOURNAL
