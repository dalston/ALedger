"""Transactions vim motions (txn-vim.js) contract tests."""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
JS = (STATIC / "txn-vim.js").read_text()


def test_file_registered_and_sized():
    assert len(JS.splitlines()) <= 300
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    assert "/static/txn-vim.js" in shell
    # Loads after txn-edit.js (its commit path is reused).
    assert shell.index("txn-edit.js") < shell.index("txn-vim.js")
    routes = (ROOT / "lib/aledger/web/static_routes.py").read_text()
    assert '"/static/txn-vim.js"' in routes
    css = (STATIC / "selection.css").read_text()
    assert "tr.vim-visual" in css


def test_node_check():
    node = shutil.which("node")
    if not node:
        return
    subprocess.run([node, "--check", str(STATIC / "txn-vim.js")],
                   check=True)


def test_cursor_hooks_and_live_rows():
    # Prefers coordinator hooks, falls back to live DOM query.
    for marker in ("window.hlTxnCursor", "hlTxnCursor.rows()",
                   "hlTxnCursor.setCursor", "hlTxnCursor.getCursor",
                   "hlSelectionSync", '"#txn-table tbody tr"',
                   "aledger:content"):
        assert marker in JS, marker


def test_autocomplete_precedence():
    # Native datalist: typed-in list= input owns arrows.
    for marker in ('getAttribute("list")', '"focusin"', '"input"',
                   '"change"', "menu.dirty", "menu.base",
                   "menuOpen(t)", ".uncat-editor",
                   'aria-expanded'):
        assert marker in JS, marker


def test_motions():
    for marker in ('key === "j"', 'key === "k"',
                   '"ArrowDown"', '"ArrowUp"',
                   'key === "g"', 'key === "G"', "gTimer",
                   'ev.key === "d"', 'ev.key === "u"',
                   "halfPage", 'key === "h"', 'key === "l"',
                   'key === "i"', 'key === "Enter"',
                   'key === "v"', 'key === "V"',
                   'key === " "', "vim-visual", "visual.anchor",
                   'key === "y"', "navigator.clipboard",
                   'key === "d"', "hlConfirmDelete",
                   '{key: "Delete"', 'key === "u"', "undo-btn",
                   'key === "."', "aledger-last-to-account",
                   "localStorage", ".flow-from", ".flow-to",
                   "hlTxnEdit.start"):
        assert marker in JS, marker


def test_typing_and_scope_guards():
    # Letters never fire while typing; Esc/Ctrl+D/U excepted.
    # Sidebar/right-panel/overlays/dialogs keep their keys.
    for marker in ("isTyping", '"Escape"', "ev.ctrlKey",
                   "#sidebar,#detail,#help-overlay,#entry-panel,dialog",
                   "overlayOpen", "ev.defaultPrevented",
                   "}, true);"):  # capture phase
        assert marker in JS, marker
    # u is undo only in Editing; Read-Only keeps Uncategorized.
    assert "if (!editing()) return;" in JS


def test_help_overlay_lists_motions():
    panels = (ROOT / "lib/aledger/web/shell_panels.py").read_text()
    assert "Transactions — Vim Motions" in panels
    for marker in ("Half-page", "Visual select", "Yank",
                   "repeat the last To-account",
                   "autocomplete menu is open"):
        assert marker in panels, marker
