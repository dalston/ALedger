"""Destination-only account column + inline row editing."""
from pathlib import Path

from aledger.web.txn_actions import (destination_html,
                                     flow_fields_html,
                                     mini_txn_rows)

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
TXN = {"index": 3, "date": "2026-01-02", "description": "SHOP",
       "account": "expenses:food", "amount": "$10.00",
       "amount_value": "10.00", "status": "*", "tags": ["food"],
       "comment": "weekly",
       "flow": {"destinations": [{"account": "expenses:food",
                                  "amount": "10.00",
                                  "commodity": "USD",
                                  "display": "$10.00"}],
                "sources": [{"account": "assets:bank:checking",
                             "amount": "-10.00",
                             "commodity": "USD",
                             "display": "$-10.00"}],
                "destination": "expenses:food",
                "destination_label": "expenses:food",
                "from_account": "assets:bank:checking",
                "from_label": "assets:bank:checking",
                "split": False, "simple": True,
                "amount": "$10.00",
                "from_tip": "From: assets:bank:checking $-10.00",
                "dest_tip": "To: expenses:food $10.00"}}


def test_destination_only_with_from_tip():
    html = destination_html(TXN, "<a>expenses:food</a>")
    assert "expenses:food" in html and "$10.00" in html
    assert 'data-tip="From: assets:bank:checking' in html
    assert "assets:bank:checking" not in html.split("data-tip")[0]
    assert 'tabindex="0"' in html  # keyboard-focus tip


def test_editing_fields_from_to_stacked():
    html = flow_fields_html(TXN, True)
    assert 'class="flow-from"' in html
    assert 'value="assets:bank:checking"' in html
    assert 'class="flow-to"' in html
    assert 'value="expenses:food"' in html
    assert flow_fields_html(TXN, False) == ""  # viewer: none
    css = (STATIC / "txn-edit.css").read_text()
    assert "body.editing .dest-only{display:none}" in css
    assert "body.editing .flow-edit{display:grid" in css


def test_mini_rows_destination_and_fields():
    html = mini_txn_rows([TXN], True)
    assert 'data-tip="From: assets:bank:checking' in html
    assert "flow-from" in html and "flow-to" in html
    viewer = mini_txn_rows([TXN], False)
    assert "flow-from" not in viewer
    assert "expenses:food" in viewer


def test_inline_edit_no_prompt_dialog():
    actions = (STATIC / "txn-actions.js").read_text()
    assert 'prompt("Description:"' not in actions
    assert "hlTxnEdit.start" in actions
    js = (STATIC / "txn-edit.js").read_text()
    for marker in ("ie-date", "ie-description", "ie-from",
                   "ie-to", "ie-amount", "ie-status",
                   "ie-tags", "ie-comment", '"Enter"',
                   '"Escape"', "inline-editing",
                   "/api/entry/", "from_account",
                   "touchstart"):  # long-press From tip
        assert marker in js, marker
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    assert "txn-edit.js" in shell and "txn-edit.css" in shell
    routes = (ROOT / "lib/aledger/web/static_routes.py").read_text()
    assert "/static/txn-edit.js" in routes
    views = (ROOT / "lib/aledger/web/views.py").read_text()
    assert "<th>Account</th>" in views
    assert "<th>Postings</th>" not in views
