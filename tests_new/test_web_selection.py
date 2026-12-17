"""Space selection, checkbox reveal, shared selection colours,
panel shortcuts, Alt+Shift+A (distinguishable from Shift+A)."""
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

from aledger.tui.common import selection_attr, toggle_in_set

STATIC = (Path(__file__).parent.parent / "lib" / "aledger"
          / "web" / "static")


def _read(name):
    return (STATIC / name).read_text()


def test_keyboard_predicates_via_node():
    node = shutil.which("node")
    assert node, "node required for predicate tests"
    script = """
global.window = {};
require(process.argv[1]);
const k = window.hlKeys;
const ev = o => Object.assign({altKey:false, shiftKey:false,
  ctrlKey:false, metaKey:false, key:"", code:""}, o);
const out = {
  clearAltShiftA: k.isClearFilters(ev({altKey:true, shiftKey:true, key:"A", code:"KeyA"})),
  clearShiftA: k.isClearFilters(ev({shiftKey:true, key:"A", code:"KeyA"})),
  clearAltA: k.isClearFilters(ev({altKey:true, key:"a", code:"KeyA"})),
  clearCtrlAltShiftA: k.isClearFilters(ev({altKey:true, shiftKey:true, ctrlKey:true, key:"A", code:"KeyA"})),
  accounts: k.panelFocus(ev({altKey:true, key:"[", code:"BracketLeft"})),
  detail: k.panelFocus(ev({altKey:true, key:"]", code:"BracketRight"})),
  mainPipe: k.panelFocus(ev({altKey:true, shiftKey:true, key:"|", code:"Backslash"})),
  mainFallback: k.panelFocus(ev({altKey:true, shiftKey:true, key:"\\u00ab", code:"Backslash"})),
  plainBracket: k.panelFocus(ev({key:"[", code:"BracketLeft"})),
  altShiftBracket: k.panelFocus(ev({altKey:true, shiftKey:true, key:"{", code:"BracketLeft"})),
  space: k.isSpaceToggle(ev({key:" ", code:"Space"})),
  shiftSpace: k.isSpaceToggle(ev({shiftKey:true, key:" ", code:"Space"})),
  altSpace: k.isSpaceToggle(ev({altKey:true, key:" ", code:"Space"})),
  typingInput: k.isTyping({tagName:"INPUT"}),
  typingRow: k.isTyping({tagName:"TR"}),
};
console.log(JSON.stringify(out));
"""
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "keys.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out == {
        "clearAltShiftA": True, "clearShiftA": False,
        "clearAltA": False, "clearCtrlAltShiftA": False,
        "accounts": "accounts", "detail": "detail",
        "mainPipe": "main", "mainFallback": "main",
        "plainBracket": None, "altShiftBracket": None,
        "space": True, "shiftSpace": False, "altSpace": False,
        "typingInput": True, "typingRow": False,
    }


def test_shared_selection_colour_vars():
    themes = _read("themes.css")
    for var in ("--selected-bg:var(--blue)",
                "--selected-fg:var(--bg)",
                "--highlighted-bg:var(--cursor-bg)",
                "--highlighted-fg:var(--cursor-fg)",
                "--selected-ring:inset 0 0 0 2px var(--blue)"):
        assert var in themes, var
    # Accounts, Transactions/Import, Rules all consume the vars;
    # none paints row state with raw blue/cursor colours.
    for name in ("accounts.css", "selection.css", "rules.css"):
        css = _read(name)
        assert "var(--selected-bg)" in css, name
        assert "var(--highlighted-bg)" in css, name
        assert "var(--selected-ring)" in css, name
    assert "#txn-table tbody tr.selected" in _read("selection.css")
    assert "#txn-table tbody tr.cursor" in _read("selection.css")
    assert ".rules-row.selected" in _read("rules.css")


def test_checkbox_reveal_no_layout_shift():
    comp, rules, imp = (_read("selection.css"),
                        _read("rules.css"), _read("import.css"))
    for css, cls in ((comp, ".txn-select"), (rules, ".rules-check"),
                     (imp, ".import-include")):
        assert f"{cls}" in css and "opacity:0" in css, cls
        assert ":checked" in css, cls
    # Reveal states: hover, selected, cursor/focus, selection mode.
    for marker in ("tr:hover .txn-select",
                   "tr.selected .txn-select",
                   "tr.cursor .txn-select",
                   "tr:focus-within .txn-select",
                   "#txn-table.selection-mode .txn-select"):
        assert marker in comp, marker
    for marker in (".rules-row:hover .rules-check",
                   ".rules-row.selected .rules-check",
                   "#rules-app.has-selection .rules-check"):
        assert marker in rules, marker
    # No display:none checkbox reflow; column always reserved.
    assert ".rules-check{display:none" not in rules.replace(" ", "")
    assert "grid-template-columns:34px" in rules
    assert "display:none" not in comp.split(".txn-select")[1][:200]


def test_space_wiring_and_aria():
    sel = _read("selection.js")
    for marker in ("wireTransactions", "isSpaceToggle",
                   "isTyping", "isInteractive", "aria-selected",
                   "selection-mode", "bulk", "ctrlKey",
                   "shiftKey", "preventDefault"):
        assert marker in sel, marker
    assert "isSpaceToggle" in _read("rules.js")
    assert "isSpaceToggle" in _read("import.js")
    assert "has-selection" in _read("rules.js")
    shell = (STATIC.parent / "shell.py").read_text()
    assert "keys.js" in shell and "selection.js" in shell
    assert "Alt" in shell and "clear filters" in shell
    assert "bulk-count" in shell
    views = (STATIC.parent / "views.py").read_text()
    assert 'aria-selected="false"' in views
    assert "Alt+Shift+A" in views


def test_panel_focus_wiring():
    app, keys = _read("app.js"), _read("keys.js")
    for marker in ("focusAccounts", "focusDetail", "focusMain",
                   "wirePanelFocus", "acct-search", "detail-tab",
                   '"content"'):
        assert marker in app, marker
    assert "wirePanelFocus" in keys
    assert "panelFocus" in keys
    panels = (STATIC.parent / "shell_panels.py").read_text()
    for marker in ("Alt</kbd>+<kbd>[", "Alt</kbd>+<kbd>]",
                   "Alt</kbd>+<kbd>|", "Space</kbd>"):
        assert marker in panels, marker


def test_tui_space_toggle_logic():
    marked = set()
    assert toggle_in_set(marked, 3) is True
    assert toggle_in_set(marked, 5) is True
    assert marked == {3, 5}
    assert toggle_in_set(marked, 3) is False
    assert marked == {5}
    fake = SimpleNamespace(A_REVERSE=1, A_BOLD=2)
    assert selection_attr(fake, False, False) == 0
    assert selection_attr(fake, True, False) == 1
    assert selection_attr(fake, False, True) == 2
    assert selection_attr(fake, True, True) == 3
    classify = (STATIC.parent.parent / "tui"
                / "classify.py").read_text()
    assert 'ord(" ")' in classify
    assert "toggle_in_set" in classify
    assert "selection_attr" in classify
    assert 'ord("A")' in classify  # bulk accept selected
