"""Transaction-line action icons, hovertext, shortcuts,
delete prompt vs Alt+Shift+Delete bypass (Web + TUI)."""
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

from aledger.tui import classify, classify_actions
from aledger.web.txn_actions import (ACTIONS, icon_button,
                                     mini_txn_rows,
                                     txn_actions_html)

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
TXN = {"index": 3, "date": "2026-01-02", "description": "SHOP",
       "account": "expenses:food", "amount": "$-10.00"}


def _read(name):
    return (STATIC / name).read_text()


def test_icon_markup_hovertext_aria_no_text_labels():
    html = txn_actions_html(TXN)
    for action, label, shortcut in ACTIONS:
        tip = f"{label} ({shortcut})"
        assert f'data-action="{action}"' in html
        assert f'data-tip="{tip}"' in html
        assert f'aria-label="{tip}"' in html
    assert html.count("<svg") == 5  # Edit/Ask AI/Tag/Note/Delete
    assert ">Edit<" not in html and ">Tag<" not in html
    assert ">Delete<" not in html
    assert 'data-amount="$-10.00"' in html  # for delete dialog
    assert "Alt+Shift+Delete skips the prompt" in html
    one = icon_button("ai", "AI Suggestion", "I")
    assert 'data-tip="AI Suggestion (I)"' in one


def test_mini_rows_icons_and_viewer_gating():
    assert "txn-actions" in mini_txn_rows([TXN], True)
    assert "txn-actions" not in mini_txn_rows([TXN], False)
    assert "No transactions" in mini_txn_rows([], True)
    views = (ROOT / "lib/aledger/web/views.py").read_text()
    assert "txn_actions_html(t, can_write)" in views
    app = _read("app.js")  # Read-Only disables row icons
    assert ".txn-actions button" in app and "b.disabled" in app


def test_delete_predicates_via_node():
    node = shutil.which("node")
    assert node, "node required for predicate tests"
    script = """
global.window = {};
require(process.argv[1]);
const k = window.hlKeys;
const ev = o => Object.assign({altKey:false, shiftKey:false,
  ctrlKey:false, metaKey:false, key:"", code:""}, o);
const out = {
  del: k.txnActionKey(ev({key:"Delete"})),
  bypass: k.txnActionKey(ev({altKey:true, shiftKey:true, key:"Delete"})),
  shiftDel: k.txnActionKey(ev({shiftKey:true, key:"Delete"})),
  altDel: k.txnActionKey(ev({altKey:true, key:"Delete"})),
  ctrlBypass: k.txnActionKey(ev({altKey:true, shiftKey:true,
    ctrlKey:true, key:"Delete"})),
  edit: k.txnActionKey(ev({key:"e"})), editCap: k.txnActionKey(ev({key:"E"})), shiftE: k.txnActionKey(ev({key:"E", shiftKey:true})),
  tag: k.txnActionKey(ev({key:"t"})), ai: k.txnActionKey(ev({key:"i"})),
  altE: k.txnActionKey(ev({altKey:true, key:"e"})),
  typing: k.isTyping({tagName:"INPUT"}),
};
console.log(JSON.stringify(out));
"""
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "keys.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "del": "delete", "bypass": "delete-bypass",
        "shiftDel": None, "altDel": None, "ctrlBypass": None,
        "edit": "edit", "editCap": "edit", "shiftE": None,
        "tag": "tag",
        "ai": "ai", "altE": None, "typing": True}


def test_tooltip_and_delete_dialog_contract():
    js = _read("txn-actions.js")
    for marker in ("data-tip", "mouseover", "focusin",
                   "action-tip", "innerWidth",  # viewport clamp
                   "confirmDelete", "cancel.focus()",
                   '"cancel"', "delete-bypass", "isTyping",
                   "hlConfirmDelete", "hlActionIcon"):
        assert marker in js, marker
    css = _read("actions.css")
    assert "width:44px" in css and "height:44px" in css
    assert "border:0" in css
    assert ":focus-visible" in css
    assert "opacity:.62" in css  # subtle at rest, discoverable
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    assert "actions.css" in shell and "txn-actions.js" in shell
    routes = (ROOT / "lib/aledger/web/static_routes.py").read_text()
    assert "/static/actions.css" in routes
    assert "/static/txn-actions.js" in routes
    help_html = (ROOT / "lib/aledger/web/shell_panels.py").read_text()
    assert "Alt</kbd>+<kbd>⇧</kbd>+<kbd>Delete</kbd>" in help_html


def test_action_tray_vertical_fade_no_actions_label():
    views = (ROOT / "lib/aledger/web/views.py").read_text()
    assert "<th>Actions</th>" not in views  # no label
    assert 'class="txn-actions-head" data-no-resize="1"' in views
    assert 'data-fixed-width="52"' in views
    assert 'class="txn-actions-cell"' in views
    assert "has-txn-actions" in views
    css = _read("actions.css")
    # Vertical stack, far right, hidden at rest, rapid fade.
    assert "flex-direction:column" in css
    assert "position:absolute;right:0" in css
    assert "opacity:0;visibility:hidden;pointer-events:none" in css
    assert "transition:opacity .15s ease" in css
    assert "prefers-reduced-motion" in css
    # Reveal triggers: cursor, hover, focus-within, touch.
    for sel in ("tr.cursor .txn-actions",
                "tr:hover .txn-actions",
                "tr:focus-within .txn-actions",
                "tr.tray-open .txn-actions",
                ".mini-txn:hover .txn-actions",
                ".mini-txn:focus-within .txn-actions",
                ".mini-txn.tray-open .txn-actions"):
        assert sel in css, sel
    # Tray background = row state vars, no border/seam.
    assert "background:var(--selected-bg)" in css
    assert "background:var(--highlighted-bg)" in css
    assert "border:0" in css
    # Reserved gutter, no layout shift, phone fits viewport.
    assert "width:52px;min-width:52px" in css
    assert ".mini-txn.has-actions{padding-right:56px}" in css
    assert ".table-wrap #txn-table{min-width:0}" in css
    assert "tr:first-child .txn-actions" in css
    assert "tr:last-child .txn-actions" in css
    assert "tr:only-child .txn-actions" in css
    assert ".mini-txn:only-child .txn-actions" in css
    # Icons scale to row height: tray = row height (100% of
    # cell/mini-row), 156px floor (5 icons); buttons share it equally,
    # 28-64px tall (44px touch height once row >=232px,
    # width 44px always); glyph 46% of button, 14-30px.
    assert "height:100%;min-height:156px" in css
    assert "justify-content:center" in css
    assert "flex:1 1 0;height:auto;min-height:28px;" \
        "max-height:64px" in css
    assert "container-type:size" in css
    assert "clamp(14px,46cqh,30px)" in css
    # No fixed 44px height pinning tray/mini buttons anymore.
    assert ".mini-txn .icon-btn{width:44px;min-width:44px" in css
    assert "min-height:44px;border-radius:12px" not in css
    # Tray column is not draggable; other columns unaffected.
    cols = _read("columns.js")
    assert "th.dataset.noResize" in cols
    assert "th.dataset.fixedWidth" in cols
    # Touch/click reveal + Esc close in JS.
    js = _read("txn-actions.js")
    for marker in ("tray-open", "closeTrays",
                   "#txn-table tbody tr, .mini-txn",
                   '"Escape"'):
        assert marker in js, marker
    # Right-panel mini-rows: same tray, has-actions gutter,
    # viewer gets neither icons nor gutter class.
    assert "mini-txn has-actions" in mini_txn_rows([TXN], True)
    assert "has-actions" not in mini_txn_rows([TXN], False)


def test_ai_icons_everywhere_no_text_buttons():
    for name in ("import-ai.js", "rules.js"):  # uncat row: tray only
        js = _read(name)
        assert "hlActionIcon" in js, name
        assert '"AI Suggestion"' not in js.replace(
            '"AI Suggestion (', '"AI Suggestion('), name
    rules = _read("rules.js")
    assert "Alt+Shift+Delete skips the prompt" in rules
    assert "isBypassDelete" in rules
    assert "hlConfirmDelete" in rules


class _FakeScr:
    def __init__(self, keys):
        self.keys = list(keys)

    def getmaxyx(self):
        return (24, 100)

    def addstr(self, *a):
        pass

    def refresh(self):
        pass

    def timeout(self, _ms):
        pass

    def getch(self):
        return self.keys.pop(0) if self.keys else -1


def test_tui_legend_and_delete_prompt_bypass(monkeypatch):
    legend = classify_actions.ACTION_LEGEND
    for marker in ("✓ accept (a)", "✎ edit", "✦ AI",
                   "delete (Delete, prompted",
                   "Alt+Shift+Delete no prompt", "undo"):
        assert marker in legend, marker
    assert "Del delete" in classify.HELP
    assert classify_actions.is_delete_key(330)
    assert not classify_actions.is_delete_key(ord("x"))
    # ESC-peek: DC/SDC = bypass, timeout/plain = no bypass.
    assert classify_actions.peek_bypass(_FakeScr([330]))
    assert classify_actions.peek_bypass(_FakeScr([383]))
    assert not classify_actions.peek_bypass(_FakeScr([-1]))
    assert not classify_actions.peek_bypass(_FakeScr([ord("q")]))

    deleted = []
    monkeypatch.setattr("aledger.entry.logic.delete_transaction",
                        lambda org, idx: deleted.append((org, idx)))
    monkeypatch.setattr("aledger.org.require_writable",
                        lambda org: None)
    item = SimpleNamespace(
        index=2, txn=SimpleNamespace(date="2026-01-02",
                                     description="SHOP"))
    # Prompted + cancelled: nothing deleted.
    msg = classify_actions.delete_item(
        _FakeScr([ord("n")]), "org-1", item)
    assert "cancelled" in msg and deleted == []
    # Prompted + confirmed: 0-based queue -> 1-based entry idx.
    msg = classify_actions.delete_item(
        _FakeScr([ord("y")]), "org-1", item)
    assert "deleted" in msg and deleted == [("org-1", 3)]
    # Bypass: no prompt read at all.
    msg = classify_actions.delete_item(
        _FakeScr([]), "org-1", item, bypass=True)
    assert "deleted" in msg and deleted[-1] == ("org-1", 3)
