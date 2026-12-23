"""Checkbox column width + header select-all (tri-state,
visible-rows scope) across Transactions/Dashboard, Accounts
list, Rules, Import. Right-panel/Calendar mini-rows have no
checkbox column (audited: mini_txn_rows has no checkbox)."""
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
WEB = ROOT / "lib" / "aledger" / "web"


def _s(name):
    return (STATIC / name).read_text()


def _w(name):
    return (WEB / name).read_text()


def test_column_only_as_wide_as_checkbox():
    sel, imp, rules, assign = (_s("selection.css"),
                               _s("import.css"), _s("rules.css"),
                               _s("assign.css"))
    # 20px box + 4px padding each side = 28px, pinned.
    assert "th.check-col,td.check-col{width:28px" in sel
    assert "min-width:28px" in sel and "max-width:28px" in sel
    assert ".txn-select{width:20px" in sel
    # Import: 22px box + 4+4 = 30px.
    assert "width:30px;min-width:30px;max-width:30px" in imp
    assert ".import-include{width:22px" in imp
    # Rules grid track 28px desktop (34px coarse/phone where
    # the box is 26px).
    assert "grid-template-columns:28px" in rules
    assert ".rules-check{width:26px" in rules
    # Accounts list: 24px box, flex basis pinned.
    assert "flex:0 0 24px" in assign
    # No resize handle / saved width can widen table columns:
    # data-no-resize + fixed width, columns.js honours both.
    views, imp_page = _w("views.py"), _w("import_page.py")
    assert 'class="check-col" data-no-resize="1"' in views
    assert 'data-fixed-width="28"' in views
    assert 'data-no-resize="1" data-fixed-width="30"' in imp_page
    cols = _s("columns.js")
    assert "th.dataset.noResize" in cols
    assert "th.dataset.fixedWidth" in cols


def test_select_all_in_every_checkbox_header():
    views, imp_page = _w("views.py"), _w("import_page.py")
    rules_page, assign_view = _w("rules_page.py"), _w(
        "assign_view.py")
    assert 'class="select-all-check"' in views
    assert 'aria-label="Select all visible transactions"' \
        in views
    assert 'title="Select all visible transactions"' in views
    assert 'id="import-select-all"' in imp_page
    assert 'aria-label="Select all visible import rows"' \
        in imp_page
    assert 'id="rules-select-all"' in rules_page
    assert 'aria-label="Select all visible rules"' in rules_page
    assert 'id="assign-select-all"' in assign_view
    assert 'aria-label="Select all visible transactions"' \
        in assign_view
    # Header box discoverable at rest; row boxes stay
    # invisible-at-rest (opacity 0, space reserved).
    sel = _s("selection.css")
    assert ".select-all-check{" in sel and "opacity:.6" in sel
    assert ".select-all-check:indeterminate{opacity:1}" in sel
    assert "opacity:0" in sel.split(".txn-select{")[1][:200]


def test_tri_state_helper_via_node():
    node = shutil.which("node")
    assert node, "node required"
    script = """
global.window = {};
global.document = {body:{getAttribute:()=>"org"},
  addEventListener:()=>{}, getElementById:()=>null,
  dispatchEvent:()=>{}};
global.sessionStorage = {getItem:()=>"[]", setItem:()=>{}};
require(process.argv[1]);
const h = window.hlSelectAll;
function box(){ return {checked:false, indeterminate:false,
  disabled:false, attrs:{},
  setAttribute(k,v){ this.attrs[k]=v; }}; }
const out = {states:[h.state(0,0), h.state(5,0), h.state(5,2),
  h.state(5,5), h.state(5,9)]};
for (const [t,s] of [[5,0],[5,2],[5,5],[0,0]]) {
  const b = box(); h.sync(b,t,s);
  out[t+":"+s] = [b.checked, b.indeterminate,
                  b.attrs["aria-checked"], b.disabled];
}
console.log(JSON.stringify(out));
"""
    r = subprocess.run([node, "-e", script,
                        str(STATIC / "selection.js")],
                       capture_output=True, text=True,
                       timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["states"] == ["none", "none", "some", "all",
                             "all"]
    assert out["5:0"] == [False, False, "false", False]
    assert out["5:2"] == [False, True, "mixed", False]
    assert out["5:5"] == [True, False, "true", False]
    assert out["0:0"] == [False, False, "false", True]


def test_visible_scope_and_selection_sync_wiring():
    sel = _s("selection.js")
    # Txn select-all: visible rows only, sync mirrors bulk
    # count/classes/persistence, chart follows restored event.
    assert 'contains("select-all-check")' in sel
    assert "aledger-selection-restored" in sel
    assert "syncSelectAll(" in sel
    assert "rows().length, n" in sel
    # Rules: visible (search-filtered) only, Read-Only select
    # allowed (no editable() gate on the header handler).
    rules = _s("rules.js")
    assert '$("rules-select-all")?.addEventListener' in rules
    assert "vis.forEach(i => ev.target.checked" in rules
    assert "hlSelectAll.sync(" in rules
    # Import: visible non-duplicate rows, counts refreshed.
    imp = _s("import.js")
    assert 'ev.target.id !== "import-select-all"' in sel
    assert ".import-include:not(:disabled)" in sel
    assert "hlSelectAll.sync(head," in imp
    # Accounts list: whole visible queue, count via progress.
    assign = _s("assign.js")
    assert 'hit("#assign-select-all")' in assign
    assert "hlSelectAll.sync(" in assign
    # Phone: Import/Rules headers stay reachable (not
    # display:none with the rest of the head).
    assert "th.import-check-col{display:flex" in _s("import.css")
    assert ".rules-head span:not(.rules-check-col)" in _s(
        "rules.css")
