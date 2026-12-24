"""test_pie_chart_flash — pie must not flash away after
rendering (David, Dec 24 2026), especially the right-panel
Chart tab.

Root causes pinned:
1. Kind was re-auto-decided on every render from width /
   row count / categorize. The right panel is ~320px, so
   auto is always bar there; anything resetting the user
   override flipped a chosen pie to bar on next render.
2. Categorize/commodity change nulled the override.
3. Cross-instance sync copied override=null (auto pie at
   full width) plus data/chartUrl into the other instance,
   clobbering the panel pie and its widget scope whenever
   the central chart toggled/changed.
4. A malformed refresh payload (no rows array) replaced
   the rendered chart with the empty state.
Fix: sticky kind (core.resolveKind) — established once
shown with data, changed only by the kind toggle; sync
shares preferences only; malformed refresh keeps chart."""
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
CORE = (STATIC / "txn-chart-core.js").read_text()
JS = (STATIC / "txn-chart.js").read_text()
SEND = (STATIC / "panel-send.js").read_text()


def _node(script):
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node unavailable")
    got = subprocess.run(
        [node, "-e", script,
         str(STATIC / "txn-chart-core.js")],
        capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stderr
    return json.loads(got.stdout)


def test_kind_state_machine_pie_persists():
    """Node-evaluated lifecycle: hidden -> shown -> refresh
    / tab switch / resize / search swap / categorize."""
    out = _node("""
const c = require(process.argv[1]);
function step(state, n, cat, width) {
  const r = c.resolveKind(state, Array(n).fill(1), cat, width);
  state.kind = r.kind; state.established = r.established;
  return r.kind;
}
// Right panel: created in hidden tab (width 0), shown
// narrow (~320px) -> bar; user toggles pie (override);
// then every disturbance must keep pie.
const panel = {kind: "bar", override: null, established: false};
const seq = [];
seq.push(step(panel, 5, "account", 0));    // hidden tab
seq.push(String(panel.established));       // not established
seq.push(step(panel, 5, "account", 320));  // tab shown
panel.override = "pie";                    // user toggle
seq.push(step(panel, 5, "account", 320));  // render
seq.push(step(panel, 9, "account", 320));  // refresh, >7 rows
seq.push(step(panel, 5, "date", 320));     // categorize change
seq.push(step(panel, 5, "account", 0));    // tab hidden again
seq.push(step(panel, 5, "account", 320));  // tab re-shown
seq.push(step(panel, 5, "account", 1200)); // fullscreen/resize
seq.push(step(panel, 0, "account", 320));  // empty refresh
seq.push(step(panel, 3, "account", 320));  // data returns
// Central: opened wide -> auto pie, then narrow/search
// swap data (9 rows) / hidden must keep pie.
const central = {kind: "bar", override: null,
                 established: false};
seq.push(step(central, 5, "account", 0));    // hidden panel
seq.push(step(central, 5, "account", 900));  // opened: pie
seq.push(step(central, 9, "account", 900));  // refresh >7
seq.push(step(central, 5, "account", 300));  // resize narrow
seq.push(step(central, 5, "date", 900));     // categorize
seq.push(step(central, 1, "account", 900));  // selection subset
// Empty first render establishes nothing: pie can still
// auto-decide when data arrives wide.
const late = {kind: "bar", override: null, established: false};
seq.push(step(late, 0, "account", 900));
seq.push(String(late.established));
seq.push(step(late, 4, "account", 900));
// User-chosen bar is equally sticky at pie width.
const chosen = {kind: "pie", override: "bar",
                established: true};
seq.push(step(chosen, 4, "account", 900));
console.log(JSON.stringify(seq));
""")
    assert out == [
        "bar", "false", "bar",
        "pie", "pie", "pie", "pie", "pie", "pie", "pie",
        "pie",
        "bar", "pie", "pie", "pie", "pie", "pie",
        "bar", "false", "pie",
        "bar",
    ]


def test_categorize_change_keeps_override():
    # The change handler must not null the user kind.
    handler = JS.split('addEventListener("change"', 1)[1]
    handler = handler.split("kindBtn", 1)[0]
    assert "state.override = null" not in handler
    assert "core.resolveKind(state" in JS
    assert "resolveKind: resolveKind" in CORE


def test_sync_shares_preferences_not_scope_or_null_kind():
    # applyState: data/chartUrl only for a full snapshot
    # (send-to-main clone); a null override never clears
    # an established/chosen kind; fresh instances inherit
    # the established kind (search-swap rewire).
    assert "if (full && snap.data)" in JS
    assert "if (full && snap.chartUrl)" in JS
    assert "if (snap.override)" in JS
    assert "!state.established && snap.kind" in JS
    assert "established: state.established" in JS
    assert "fullState: true" in SEND
    # Sync echo: applyState never notifies, guard always
    # released even on error.
    assert "finally { syncing = false; }" in JS
    apply_body = JS.split("function applyState", 1)[1]
    apply_body = apply_body.split("function setFilterSource", 1)[0]
    assert "notify" not in apply_body


def test_refresh_stale_and_malformed_keep_chart():
    # Stale responses dropped on both paths; malformed
    # payload (no rows array) keeps last good chart while
    # a legit empty set (rows: []) still renders empty.
    assert JS.count("seq !== state.seq") >= 2
    assert "Array.isArray(chart.rows)" in JS
    assert "failUpdate" in JS
    assert "body.replaceChildren" not in JS


def test_search_swap_and_tab_switch_keep_kind():
    # Content swap: panel adopts fresh filter source (kind
    # state untouched, stale widget indices cleared),
    # central rewires from previous snapshot.
    assert 'addEventListener("aledger:content"' in JS
    assert "panel.setFilterSource(fresh)" in JS
    assert "central.applyState(prev)" in JS
    assert "state.scopeIndices = null" in JS
    # Tab activation + resize only re-render (sticky kind
    # makes both no-ops for bar/pie choice).
    assert '[data-detail-tab="chart"]' in JS
    assert 'addEventListener("resize"' in JS
