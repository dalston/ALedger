"""Shift+E toggles Editing; selections survive mode switches,
dynamic-search swaps, and session reloads."""
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
WEB = ROOT / "lib" / "aledger" / "web"


def _read(base, name):
    return (base / name).read_text()


def test_shift_e_predicate_vs_plain_e_via_node():
    node = shutil.which("node")
    assert node, "node required for predicate tests"
    script = """
global.window = {};
require(process.argv[1]);
const k = window.hlKeys;
const ev = o => Object.assign({altKey:false, shiftKey:false,
  ctrlKey:false, metaKey:false, key:"", code:""}, o);
const out = {
  shiftE: k.isEditModeToggle(ev({shiftKey:true, key:"E", code:"KeyE"})),
  plainE: k.isEditModeToggle(ev({key:"e", code:"KeyE"})),
  capsE: k.isEditModeToggle(ev({key:"E", code:"KeyE"})),
  altShiftE: k.isEditModeToggle(ev({altKey:true, shiftKey:true, key:"E", code:"KeyE"})),
  ctrlShiftE: k.isEditModeToggle(ev({ctrlKey:true, shiftKey:true, key:"E", code:"KeyE"})),
  shiftT: k.isEditModeToggle(ev({shiftKey:true, key:"T", code:"KeyT"})),
  actionPlainE: k.txnActionKey(ev({key:"e", code:"KeyE"})),
  actionCapsE: k.txnActionKey(ev({key:"E", code:"KeyE"})),
  actionShiftE: k.txnActionKey(ev({shiftKey:true, key:"E", code:"KeyE"})),
  actionShiftT: k.txnActionKey(ev({shiftKey:true, key:"T", code:"KeyT"})),
};
console.log(JSON.stringify(out));
"""
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "keys.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "shiftE": True, "plainE": False, "capsE": False,
        "altShiftE": False, "ctrlShiftE": False,
        "shiftT": False,
        "actionPlainE": "edit", "actionCapsE": "edit",
        "actionShiftE": None, "actionShiftT": "tag",
    }


def test_shift_e_wiring_guards_and_toggle_sync():
    app = _read(STATIC, "app.js")
    keys = _read(STATIC, "keys.js")
    assert "wireEditModeToggle" in app
    assert "isEditModeToggle(ev) || isTyping(ev.target)" in keys
    assert "#journal-editor" in keys and "#vim-canvas" in keys
    assert 'toast("Read-only: viewer role", true)' in app
    assert "setEditMode(!editMode)" in app
    # Button label/state/hovertext sync with the shortcut.
    assert 'editBtn.setAttribute("aria-pressed"' in app
    assert "Toggle Editing mode (Shift+E)" in app
    period = _read(WEB, "period_bar.py")
    assert "Toggle Editing mode (Shift+E)" in period
    assert 'aria-pressed="false"' in period
    # Help + footer mention it.
    assert "Shift</kbd>+<kbd>E" in _read(WEB, "shell_panels.py")
    assert "⇧E</kbd> Editing on/off" in _read(WEB, "shell.py")


def test_selection_persists_across_swaps_and_reloads():
    sel = _read(STATIC, "selection.js")
    assert "aledger-txn-selection:" in sel
    assert "sessionStorage" in sel
    assert "function restore()" in sel
    assert "aledger-selection-restored" in sel
    # Restore runs at wire time (reload) before first sync.
    assert "restore();\n    return" in sel
    interact = _read(STATIC, "interact.js")
    # Content swap restores selection + highlighted row by
    # journal index instead of clearing the cursor.
    assert "window.hlTxnSelection.restore()" in interact
    assert "restoreCursor()" in interact
    assert "aledger-txn-cursor:" in interact
    assert "cursor = -1;\n    if (window.hlSelectionSync)" \
        not in interact
    # Chart subset scope follows restored selection.
    chart = _read(STATIC, "txn-chart.js")
    assert "aledger-selection-restored" in chart
    # Mode switch itself never touches checkboxes/cursor:
    # setEditMode only flips body class/button/disabled.
    app = _read(STATIC, "app.js")
    body = app.split("function setEditMode")[1].split(
        "if (editBtn)")[0]
    assert "txn-select" not in body
    assert "checked" not in body
