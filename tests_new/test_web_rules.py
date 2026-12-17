"""test_web_rules — Rules tab: round-trip document, store
save/undo/conflicts, API ACL/confinement, page/JS/CSS contract.
Synthetic org only; routes tested via handle_rules directly
(coordinator wires it into handlers.py)."""
import os
from pathlib import Path
from urllib.parse import urlparse

import pytest

from aledger.auth import ACL
from aledger.core.paths import journal_file, organization_root
from aledger.org import create_organization
from aledger.rules import parse_rules
from aledger.rules.checks import (diff_rules, find_conflicts,
                                  validate_category,
                                  validate_pattern)
from aledger.rules.document import RuleItem, parse_document
from aledger.rules.store import (StoreError, list_rule_files,
                                 load_rules_file, safe_rules_path,
                                 save_rules_file, undo_rules_file)
from aledger.web.rules_page import (RULES_HELP_HTML,
                                    render_rules_content)
from aledger.web.rules_routes import handle_rules

ORG = "organization-1"
STATIC = Path(__file__).parent.parent / "lib/aledger/web/static"
_RULES = """# header comment
fields date,description,amount
date-format %m/%d/%Y
account1 assets:bank:checking

# --- groceries ---
if WALMART|COSTCO
 account2 expenses:food:grocery
# ACME — seen 3 times
if ACME STORE
 account2 expenses:household:supplies

# --- fallback ---
account2 expenses:uncategorized
"""
_JOURNAL = ("2026-01-02 WALMART SUPERCENTER\n"
            "    assets:bank:checking $-10.00\n"
            "    expenses:food:grocery $10.00\n"
            "2026-01-03 ACME STORE\n"
            "    assets:bank:checking $-5.00\n"
            "    expenses:household:supplies $5.00\n")


@pytest.fixture()
def org(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(_JOURNAL)
    rules = organization_root(ORG) / "rules"
    rules.mkdir(parents=True, exist_ok=True)
    (rules / "prosperity.rules").write_text(_RULES)
    (rules / "learned.rules").write_text(
        "if ACME STORE\n account2 expenses:other\n")
    return rules


def _submitted(doc, **over):
    out = [RuleItem(r.id, r.pattern, r.account)
           for r in doc.rules]
    for i, changes in over.items():
        for k, v in changes.items():
            setattr(out[int(i)], k, v)
    return out


# -- round-trip document -------------------------------------------------

def test_round_trip_byte_identical():
    doc = parse_document(_RULES)
    assert doc.render(doc.rules) == _RULES
    assert doc.default_account == "expenses:uncategorized"
    assert doc.header["fields"] == "date,description,amount"
    assert doc.rules[0].comment == "--- groceries ---"
    assert doc.rules[1].comment == "ACME — seen 3 times"


def test_edit_preserves_comments_order_header_default():
    doc = parse_document(_RULES)
    out = doc.render(_submitted(
        doc, **{"0": {"account": "expenses:food:groceries"}}))
    assert "# --- groceries ---" in out
    assert "fields date,description,amount" in out
    assert out.rstrip().endswith("account2 expenses:uncategorized")
    assert " account2 expenses:food:groceries" in out
    assert parse_rules(out).rules[0].account == \
        "expenses:food:groceries"


def test_add_lands_before_default_delete_keeps_comment():
    doc = parse_document(_RULES)
    sub = _submitted(doc)[1:] + [RuleItem(
        None, "NEW SHOP", "expenses:household")]
    out = doc.render(sub)
    assert "# --- groceries ---" in out  # section header survives
    assert out.index("if NEW SHOP") < out.index(
        "account2 expenses:uncategorized")
    assert "# --- fallback ---" in out.split("if NEW SHOP")[1]
    assert [r.pattern for r in parse_rules(out).rules] == \
        ["ACME STORE", "NEW SHOP"]


def test_validation_and_conflicts():
    assert validate_pattern("WALMART|COSTCO") is None
    assert validate_pattern("A|") is not None
    assert validate_pattern("re:[unclosed") is not None
    assert validate_pattern("re:^acme.*") is None
    assert validate_category("expenses:food:grocery") is None
    assert validate_category("expenses::food") is not None
    assert validate_category("") is not None
    rules = [RuleItem(0, "ACME", "expenses:a"),
             RuleItem(1, "acme", "expenses:b"),
             RuleItem(2, "ACME", "expenses:a")]
    found = find_conflicts(rules)
    assert any(c["accounts"] == ["expenses:a", "expenses:b"]
               for c in found)
    assert any(c.get("duplicate") for c in found)
    d = diff_rules(rules[:1], rules[1:])
    assert d["counts"] == {"added": 2, "removed": 1,
                           "changed": 0}


# -- store: save / undo / confinement ------------------------------------

def test_save_backup_undo_round_trip(org):
    payload = load_rules_file(ORG, "prosperity.rules")
    assert payload["categories"] and payload["descriptions"]
    assert payload["cross_file_conflicts"][0]["file"] == \
        "learned.rules"
    doc = parse_document(_RULES)
    result = save_rules_file(
        ORG, "prosperity.rules",
        _submitted(doc, **{"1": {"account": "expenses:home"}}),
        base_hash=payload["hash"])
    assert result["saved"] and result["diff"]["counts"] == {
        "added": 0, "removed": 0, "changed": 1}
    path = org / "prosperity.rules"
    assert "expenses:home" in path.read_text()
    assert list(org.glob("prosperity.rules.bak-*"))
    assert undo_rules_file(ORG, "prosperity.rules")["undone"]
    assert path.read_text() == _RULES
    # Undo is itself undoable (pre-undo state was backed up).
    undo_rules_file(ORG, "prosperity.rules")
    assert "expenses:home" in path.read_text()


def test_save_refuses_conflict_stale_and_bad_names(org):
    doc = parse_document(_RULES)
    conflicting = _submitted(doc) + [RuleItem(
        None, "walmart|costco", "expenses:other")]
    with pytest.raises(StoreError) as exc:
        save_rules_file(ORG, "prosperity.rules", conflicting)
    assert exc.value.code == "conflict"
    assert (org / "prosperity.rules").read_text() == _RULES
    ok = save_rules_file(ORG, "prosperity.rules", conflicting,
                         confirm_conflicts=True)
    assert ok["saved"]
    with pytest.raises(StoreError) as exc:
        save_rules_file(ORG, "prosperity.rules", _submitted(doc),
                        base_hash="deadbeefdeadbeef")
    assert exc.value.code == "stale"
    for bad in ("../prosperity.rules", "sub/x.rules", "x.txt",
                "/etc/passwd.rules", "..rules", ""):
        assert safe_rules_path(ORG, bad) is None
    assert [f["file"] for f in list_rule_files(ORG)] == \
        ["learned.rules", "prosperity.rules"]


# -- API: ACL + shapes ----------------------------------------------------

class _Handler:
    verbose = False

    def __init__(self, command, user, body=None, token=True):
        self.command = command
        self.headers = {"X-User": user}
        self._body, self._token = body or {}, token
        acl = ACL()
        acl.grant("editor", ORG, "editor")
        acl.grant("viewer", ORG, "viewer")
        self._acl = acl
        self.status, self.payload = None, None

    def _check_token(self):
        if not self._token:
            self._json(401, {"error": "unauthorized"})
            return False
        return True

    def _require(self, user, organization, action):
        self._acl.require(user, organization, action)

    def _read_json(self):
        return self._body, None

    def _json(self, code, obj):
        self.status, self.payload = code, obj


def _call(command, path, user="editor", body=None, token=True):
    handler = _Handler(command, user, body, token)
    handled = handle_rules(handler, urlparse(path),
                           lambda qs, headers, data=None: ORG)
    assert handled
    return handler.status, handler.payload


def test_api_read_write_acl(org):
    code, body = _call("GET", "/api/rules/files", user="viewer")
    assert code == 200 and len(body["files"]) == 2
    code, body = _call("GET", "/api/rules?file=prosperity.rules",
                       user="viewer")
    assert code == 200 and body["can_write"] is False
    assert body["rules"][0]["pattern"] == "WALMART|COSTCO"
    save = {"file": "prosperity.rules", "rules": [
        {"id": 0, "pattern": "WALMART|COSTCO",
         "account": "expenses:food:grocery"},
        {"id": 1, "pattern": "ACME STORE",
         "account": "expenses:home"}]}
    code, _ = _call("POST", "/api/rules/save", user="viewer",
                    body=save)
    assert code == 403  # viewer read-only, server-enforced
    code, body = _call("POST", "/api/rules/save", body=save)
    assert code == 200 and body["saved"] and body["can_undo"]
    code, body = _call("POST", "/api/rules/undo",
                       body={"file": "prosperity.rules"})
    assert code == 200 and body["undone"]
    code, _ = _call("GET", "/api/rules?file=../secret.rules")
    assert code in (400, 404)
    code, _ = _call("GET", "/api/rules/files", token=False)
    assert code == 401
    code, body = _call("POST", "/api/rules/save", body={
        "file": "prosperity.rules", "rules": [
            {"id": None, "pattern": "X", "account": "bad::cat"}]})
    assert code == 400 and body["errors"][0]["field"] == "account"


# -- page / JS / CSS contract ----------------------------------------------

def test_toolbar_order_and_dirty_save_hook():
    html = render_rules_content(can_write=True)
    order = [html.index('id="rules-search"'),
             html.index('id="rules-file"'),
             html.index('id="rules-save"')]
    assert order == sorted(order)  # Search, dropdown, Save
    assert 'id="rules-save" class="btn-primary" type="button" ' \
        'hidden' in html  # visible only when dirty (JS unhides)
    for hook in ("rules-add", "rules-select-mode", "rules-undo",
                 "rules-bulk-account", "rules-bulk-ai",
                 "rules-diff", "rules-list"):
        assert f'id="{hook}"' in html
    viewer = render_rules_content(can_write=False)
    assert "rules-save" not in viewer
    assert "rules-bulk" not in viewer
    assert 'data-can-write="0"' in viewer
    assert "Ctrl" in RULES_HELP_HTML and "7" in RULES_HELP_HTML


def test_js_css_interaction_contract():
    js = (STATIC / "rules.js").read_text()
    css = (STATIC / "rules.css").read_text()
    for needle in ("/api/rules/save", "/api/rules/undo",
                   "/api/ai/suggest", "descriptions", "candidates",
                   "aledger-rules-file:", "localStorage",
                   "beforeunload", "guardLeave", "ctrlKey",
                   "shiftKey", "selectRange", "attachAutocomplete",
                   "new account", "rules-new-badge", "pointerdown",
                   "select-mode", "openDiff", "matchInfo",
                   "isContentEditable"):
        assert needle in js, needle
    assert 'ev.key.toLowerCase() === "s"' in js  # Ctrl+S
    assert "border:" not in css  # shadows/background steps only
    assert "min-height:44px" in css
    assert "@media (max-width:720px)" in css
    assert "var(--bg-surface)" in css and "var(--shadow" in css


# -- Account terminology, read-only gate, every-column edit -------

def test_comment_edit_clear_preserve_and_reorder():
    doc = parse_document(_RULES)
    sub = [RuleItem(r.id, r.pattern, r.account) for r in doc.rules]
    assert "# --- groceries ---" in doc.render(sub)  # None preserves
    sub[0].comment = "weekly shop"
    out = doc.render(sub)
    assert "# weekly shop" in out
    assert "# --- groceries ---" not in out
    sub[0].comment = ""
    assert "# weekly shop" not in doc.render(sub)  # "" clears
    moved = [RuleItem(1, "ACME STORE",
                      "expenses:household:supplies"),
             RuleItem(0, "WALMART|COSTCO",
                      "expenses:food:grocery")]
    out = doc.render(moved)  # priority = file order
    assert [r.pattern for r in parse_rules(out).rules] == \
        ["ACME STORE", "WALMART|COSTCO"]
    assert "# ACME — seen 3 times" in out  # comment travels
    assert out.rstrip().endswith("account2 expenses:uncategorized")
    d = diff_rules(doc.rules, moved)
    assert d["reordered"] is True


def test_api_comment_round_trip_and_accounts_alias(org):
    code, body = _call("GET", "/api/rules?file=prosperity.rules")
    assert code == 200 and body["accounts"] == body["categories"]
    save = {"file": "prosperity.rules", "rules": [
        {"id": 1, "pattern": "ACME STORE",
         "account": "expenses:home", "comment": "moved up"},
        {"id": 0, "pattern": "WALMART|COSTCO",
         "account": "expenses:food:grocery", "comment": ""}]}
    code, body = _call("POST", "/api/rules/save", body=save)
    assert code == 200 and body["saved"]
    text = (org / "prosperity.rules").read_text()
    assert text.index("if ACME") < text.index("if WALMART")
    assert "# moved up" in text and "groceries" not in text
    code, body = _call("POST", "/api/rules/save", user="viewer",
                       body=save)
    assert code == 403  # viewer denied server-side


def test_page_account_column_and_readonly_hooks():
    html = render_rules_content(can_write=True)
    assert "<span>Account</span>" in html
    assert "Category" not in html
    assert 'id="rules-add" type="button" hidden' in html
    assert 'id="rules-select-mode" type="button" hidden' in html
    assert "Account for selected" in html
    assert "account" in RULES_HELP_HTML
    assert "category" not in RULES_HELP_HTML.lower()


def test_checkbox_and_pattern_layout_regression():
    """Stray-letter bug: global text-input padding squeezed the
    20px checkbox; the comment flex-sibling was clipped to one
    letter; negative margins reached into the checkbox column."""
    css = (STATIC / "rules.css").read_text()
    layout = (STATIC / "layout.css").read_text()
    assert 'input[type="checkbox"]{padding:0' in layout
    check = css.split(".rules-check{")[1].split("}")[0]
    assert "padding:0" in check and "background:none" in check
    assert "box-shadow:none" in check and "opacity:0" in check
    assert "margin:-" not in css  # value never overlaps neighbour
    pattern = css.split(".rules-pattern{")[1].split("}")[0]
    assert "flex-direction:column" in pattern  # comment below
    for name in ("selection.css", "import.css"):
        text = (STATIC / name).read_text()
        assert "padding:0" in text, name


def test_js_readonly_vs_editing_contract():
    js = (STATIC / "rules.js").read_text()
    assert 'document.body.classList.contains("editing")' in js
    assert "aledger-edit-mode" in js
    assert "editable()" in js
    # Mutations all gate on editable(), not just canWrite.
    for needle in ("if (!editable()) return",
                   "hidden = !dirty() || !editable()",
                   "hidden = !editable() || S.selected.size < 2",
                   "moveRule", "Edit comment",
                   "comment: r.comment"):
        assert needle in js, needle
    assert "Category" not in js
