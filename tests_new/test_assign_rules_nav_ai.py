"""Assign list navigation + Rules inline/nav/Ask AI/
related-transactions. Synthetic data only."""
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import pytest

from aledger.auth import ACL
from aledger.core.paths import journal_file
from aledger.journal import parse_journal
from aledger.org import create_organization
from aledger.services.rules_suggest import (
    group_uncategorized, suggest_rules)
from aledger.web.panel_routes import panel_transactions
from aledger.web.rules_page import render_rules_content
from aledger.web.rules_routes import handle_rules

ORG = "organization-1"
STATIC = Path(__file__).parent.parent / \
    "lib/aledger/web/static"
JOURNAL = """2026-01-02 WALMART SUPERCENTER #4521
    assets:bank:checking  $-10.00
    expenses:uncategorized  $10.00
2026-01-03 WALMART SUPERCENTER #99
    assets:bank:checking  $-20.00
    expenses:uncategorized  $20.00
2026-01-04 NETFLIX.COM
    assets:bank:checking  $-15.00
    expenses:uncategorized  $15.00
2026-01-05 MYSTERY SHOP
    assets:bank:checking  $-7.00
    expenses:uncategorized  $7.00
2026-01-06 ACME STORE
    assets:bank:checking  $-5.00
    expenses:household:supplies  $5.00
"""


@pytest.fixture()
def org(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(JOURNAL)
    return tmp_path


def _txns():
    return parse_journal(JOURNAL)


# -- navigation predicates (node, shared keys.js) ----------

def test_list_nav_predicates_and_page_math():
    script = """
global.window = {};
const k = require(process.argv[1]);
const ev = (key, o={}) => ({key, ...o});
const out = {
  down: k.listNav(ev("ArrowDown")),
  j: k.listNav(ev("j")), K: k.listNav(ev("K", {shiftKey:true})),
  pgdn: k.listNav(ev("PageDown")),
  home: k.listNav(ev("Home")), end: k.listNav(ev("End")),
  g: k.listNav(ev("g")),
  G: k.listNav(ev("G", {shiftKey:true})),
  cd: k.listNav(ev("d", {ctrlKey:true})),
  cu: k.listNav(ev("u", {ctrlKey:true})),
  cf: k.listNav(ev("f", {ctrlKey:true})),
  cb: k.listNav(ev("b", {ctrlKey:true})),
  alt: k.listNav(ev("j", {altKey:true})),
  shiftArrow: k.listNav(ev("ArrowDown", {shiftKey:true})),
  page: k.pageStep(480, 48, false),
  half: k.pageStep(480, 48, true),
  tiny: k.pageStep(10, 48, false),
};
console.log(JSON.stringify(out));
"""
    got = json.loads(subprocess.run(
        ["node", "-e", script, str(STATIC / "keys.js")],
        capture_output=True, text=True, check=True).stdout)
    assert got["down"] == {"kind": "delta", "delta": 1}
    assert got["j"]["delta"] == 1 and got["K"] is None
    assert got["pgdn"] == {"kind": "page", "dir": 1,
                           "half": False}
    assert got["home"]["kind"] == "top"
    assert got["end"]["kind"] == "bottom"
    assert got["g"]["kind"] == "g"
    assert got["G"]["kind"] == "bottom"
    assert got["cd"] == {"kind": "page", "dir": 1,
                         "half": True}
    assert got["cu"]["dir"] == -1 and got["cf"]["half"] is False
    assert got["cb"]["dir"] == -1
    assert got["alt"] is None
    assert got["shiftArrow"]["delta"] == 1  # extend selection
    assert got["page"] == 10 and got["half"] == 5
    assert got["tiny"] == 1


def test_assign_and_rules_nav_wiring_contract():
    assign = (STATIC / "assign.js").read_text()
    # motions via shared predicate, clamp, visual extends,
    # never while typing / over dialog
    assert "hlKeys.listNav(ev)" in assign
    assert "moveTo(queue.length - 1)" in assign
    assert 'document.querySelector("dialog[open]")' in assign
    assert "pageSize(nav.half)" in assign
    assert "scroll-margin-top" in \
        (STATIC / "assign.css").read_text()
    rules = (STATIC / "rules.js").read_text()
    assert "hlKeys.listNav(ev)" in rules
    assert "pageStep(viewH, rowH, nav.half)" in rules
    # Ctrl+D must not duplicate a rule
    assert '!ev.ctrlKey && !ev.metaKey && editable()' in rules
    # Tab field-to-field inline editing
    assert 'const order = ["pattern", "account", "comment"]' \
        in rules
    assert "ev.shiftKey ? -1 : 1" in rules


# -- Rules Ask AI service ----------------------------------

class _FakeClient:
    """Answers per prompt description, like Ollama JSON."""
    def __init__(self):
        self.prompts = []

    def chat(self, prompt):
        self.prompts.append(prompt)
        if "NETFLIX" in prompt:
            return json.dumps({
                "account": "expenses:subscriptions:streaming",
                "confidence": 0.92,
                "rationale": "streaming service"})
        if "MYSTERY" in prompt:
            return json.dumps({
                "account": "expenses:shopping:mystery",
                "confidence": 0.8, "rationale": "retail"})
        return json.dumps({
            "account": "expenses:food:grocery",
            "confidence": 0.9, "rationale": "grocery"})


ACCOUNTS = ["expenses:food:grocery",
            "expenses:subscriptions:streaming",
            "expenses:household:supplies"]


def test_group_uncategorized_by_merchant():
    groups = group_uncategorized(_txns())
    assert groups[0]["key"] == "WALMART SUPERCENTER"
    assert groups[0]["count"] == 2
    assert len(groups[0]["examples"]) == 2


def test_ai_proposals_new_extend_and_no_duplicates():
    existing = [
        {"id": 0, "pattern": "COSTCO",
         "account": "expenses:food:grocery"},
        {"id": 1, "pattern": "NETFLIX.COM",
         "account": "expenses:subscriptions:streaming"}]
    client = _FakeClient()
    out = suggest_rules(_txns(), existing, ACCOUNTS,
                        client=client)
    assert out["uncategorized"] == 4
    assert out["ai_error"] is None
    by_pattern = {p["pattern"]: p for p in out["proposals"]}
    # WALMART extends the existing grocery rule
    ext = by_pattern["COSTCO|WALMART SUPERCENTER"]
    assert ext["kind"] == "extend"
    assert ext["target_index"] == 0
    assert ext["count"] == 2 and ext["source"] == "ai"
    # NETFLIX already a rule: merged away, no duplicate
    assert not any("NETFLIX" in p["pattern"]
                   for p in out["proposals"])
    # MYSTERY is a new rule, new account flagged
    new = by_pattern["MYSTERY SHOP"]
    assert new["kind"] == "new" and new["is_new"] is True
    # prompts carry descriptions + accounts only, no amounts
    assert all("$" not in p for p in client.prompts)


def test_heuristic_fallback_labelled_when_ai_down():
    class Down:
        def chat(self, prompt):
            from aledger.ai import OllamaUnreachable
            raise OllamaUnreachable("down")
    out = suggest_rules(_txns(), [], ACCOUNTS, client=Down())
    assert out["ai_error"]["code"] == "ollama-unreachable"
    assert out["proposals"]
    assert all(p["source"] == "heuristic"
               for p in out["proposals"])
    patterns = {p["pattern"] for p in out["proposals"]}
    assert "WALMART SUPERCENTER" in patterns
    assert "NETFLIX.COM" in patterns
    # MYSTERY has no keyword guess: skipped, not invented
    assert "MYSTERY SHOP" not in patterns


def test_shadow_warning():
    existing = [{"id": 0, "pattern": "WALMART",
                 "account": "expenses:household:supplies"}]
    out = suggest_rules(_txns(), existing, ACCOUNTS,
                        client=_FakeClient())
    walmart = [p for p in out["proposals"]
               if "WALMART" in p["pattern"]]
    assert walmart and any("shadowed" in w
                           for w in walmart[0]["warnings"])


# -- route: write ACL, scope, proposals only ----------------

class _Handler:
    verbose = False

    def __init__(self, user, body):
        self.command = "POST"
        self.headers = {"X-User": user}
        self._body = body
        self._acl = ACL()
        self._acl.grant("editor", ORG, "editor")
        self._acl.grant("viewer", ORG, "viewer")
        self.status = self.payload = None

    def _check_token(self):
        return True

    def _require(self, user, organization, action):
        self._acl.require(user, organization, action)

    def _read_json(self):
        return self._body, None

    def _json(self, code, obj):
        self.status, self.payload = code, obj

    def _error_response(self, exc):  # pragma: no cover
        raise exc


def test_ai_suggest_route_viewer_disabled(org, monkeypatch):
    body = {"file": "prosperity.rules", "rules": [],
            "period": "all"}
    handler = _Handler("viewer", body)
    assert handle_rules(
        handler, urlparse("/api/rules/ai-suggest"),
        lambda qs, headers, data=None: ORG)
    assert handler.status == 403
    # editor: heuristic path (no Ollama in tests) still
    # returns labelled proposals, writes nothing
    import aledger.services.rules_suggest as svc
    real = svc.suggest_rules
    monkeypatch.setattr(
        svc, "suggest_rules",
        lambda txns, existing, accounts, **kw: real(
            txns, existing, accounts, use_ai=False))
    handler = _Handler("editor", body)
    assert handle_rules(
        handler, urlparse("/api/rules/ai-suggest"),
        lambda qs, headers, data=None: ORG)
    assert handler.status == 200
    assert handler.payload["uncategorized"] == 4
    assert handler.payload["proposals"]
    assert all(p["source"] == "heuristic"
               for p in handler.payload["proposals"])


def test_rules_page_ask_ai_button_editor_only():
    assert 'id="rules-ai"' in render_rules_content(True)
    assert 'id="rules-ai"' not in render_rules_content(False)
    ai_js = (STATIC / "rules-ai.js").read_text()
    assert "Accept all" in ai_js and "AbortController" in ai_js
    assert "Heuristic (non-AI" in ai_js
    assert "Save to write" in ai_js


# -- related transactions panel scope -----------------------

def test_panel_rule_pattern_union(org):
    seen = {}

    class Handler:
        def _require(self, *a):
            pass

        def _json(self, code, payload):
            seen.update(code=code, payload=payload)
    parsed = urlparse(
        "/api/panel/transactions?period=all"
        "&rule_pattern=WALMART&rule_pattern=NETFLIX")
    panel_transactions(Handler(), parsed, "editor", ORG)
    assert seen["code"] == 200
    assert seen["payload"]["count"] == 3  # 2 Walmart + Netflix
    assert seen["payload"]["shown"] == 3
    assert seen["payload"]["rule_patterns"] == \
        ["WALMART", "NETFLIX"]
    assert "WALMART" in seen["payload"]["html"]
    # no match: count 0, JS shows No related transactions
    parsed = urlparse(
        "/api/panel/transactions?period=all"
        "&rule_pattern=ZZZZZ")
    panel_transactions(Handler(), parsed, "editor", ORG)
    assert seen["payload"]["count"] == 0
    rp = (STATIC / "right-panel.js").read_text()
    assert "rule_pattern" in rp
    assert "No related transactions" in rp
    rules = (STATIC / "rules.js").read_text()
    assert "syncRelated" in rules
    assert "openTransactions" in rules
    assert "priorPanel" in rules  # deselect restores


def test_post_dispatch_wires_rules_routes():
    # Live-server regression: _handle_post must dispatch
    # handle_rules (save/undo/ai-suggest), not fall through
    # to the import fallback 404.
    handlers = (STATIC.parent / "handlers.py").read_text()
    post = handlers.split("def _handle_post")[1]
    assert "from .rules_routes import handle_rules" in post
    assert post.index("handle_rules") < \
        post.index("handle_import")
