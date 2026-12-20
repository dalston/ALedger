"""Editing mode persists across commit reloads + dynamic
search swaps; search live in both modes (contract tests)."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "lib/aledger/web/static"


def _read(name):
    return (STATIC / name).read_text()


def test_edit_mode_persisted_in_session_storage():
    app = _read("app.js")
    assert 'sessionStorage.setItem("aledger-edit-mode"' in app
    assert "sessionStorage.getItem(" in app
    assert '"aledger-edit-mode") === "1"' in app
    # Restored on load, not forced Read-Only.
    assert "setEditMode(savedEdit)" in app
    assert "setEditMode(false)" not in app
    # Re-applied after dynamic-search content swap.
    assert 'addEventListener("aledger:content"' in app


def test_search_swap_preserves_scroll_and_mode():
    search = _read("search.js")
    assert "contentScroll" in search
    assert "aledger:content" in search
    # No mode gate on live search.
    assert "editMode" not in search


def test_rows_are_live_after_content_swap():
    interact = _read("interact.js")
    assert "function rows()" in interact
    assert "window.hlTxnCursor" in interact
    selection = _read("selection.js")
    assert 'typeof rowsIn === "function"' in selection
    # Delegated, so swapped-in rows work without rewiring.
    assert 'closest("#txn-table tbody tr")' in selection
