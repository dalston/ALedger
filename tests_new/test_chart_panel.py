"""test_chart_panel — chart flash fix + right-panel Chart
tab + send-to-main/fullscreen (David, Dec 18 2026).

Regressions pinned:
1. API envelope {organization, chart:{rows}} was read as the
   chart itself -> initial chart flashed, refresh emptied it.
2. Dynamic search swaps #content, destroying the open chart
   panel and orphaning its JS closures -> chart vanished on
   typing and the toggle died.
3. Scope was "Filtered N" with no definition of the set.
Plus: Chart tab markup, send/fullscreen buttons on both
right-panel tabs, route scope, JS pure-helper behaviour
(node), static wiring (shell tags + whitelist)."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from aledger.web.shell import _detail, render_page
from aledger.web.static_routes import STATIC_FILES
from aledger.web.txn_chart_panel import (chart_scope,
                                         chart_tab_html,
                                         panel_actions_html,
                                         scope_text)

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
CORE = (STATIC / "txn-chart-core.js").read_text()
JS = (STATIC / "txn-chart.js").read_text()
SEND = (STATIC / "panel-send.js").read_text()
CSS = (STATIC / "txn-chart.css").read_text()

CHART = {"categorize": "account", "commodity": "USD",
         "commodities": ["USD"], "total": "15.00",
         "total_display": "$15.00", "count": 2, "bucket": None,
         "rows": [{"label": "expenses:food",
                   "account": "expenses:food", "value": "15.00",
                   "display": "$15.00", "count": 2,
                   "pct": 100.0, "share": 1.0,
                   "begin": "", "end": ""}]}
DATA = {"organization": "org-1", "period": "month",
        "offset": 0, "begin": "2026-01-01", "end": "2026-01-31",
        "begin_input": "", "end_input": "", "month_input": "",
        "period_label": "Jan 2026", "search": "rent",
        "uncategorized_only": True,
        "account_filters": ["expenses:food"],
        "txn_chart": CHART, "stats": [],
        "all_transactions": [], "org_display": "Org",
        "txn_count": 2, "journal_ok": True,
        "account_rows": [], "accounts": [],
        "entry_descriptions": []}


def test_scope_names_exact_filtered_set():
    scope = chart_scope(DATA, 2)
    assert scope == {"selected": False, "count": 2,
                     "period": "month",
                     "period_label": "Jan 2026",
                     "begin": "2026-01-01",
                     "end": "2026-01-31",
                     "accounts": ["expenses:food"],
                     "search": "rent",
                     "uncategorized": True}
    assert scope_text(scope, "$15.00") == (
        'Filtered 2 transactions · Jan 2026 · '
        'accounts: expenses:food · search: "rent" · '
        'uncategorized only · total $15.00')
    sel = chart_scope(DATA, 1, selected=True)
    assert scope_text(sel).startswith(
        "Selected 1 transaction · checkbox selection · ")
    empty = chart_scope({"period": "all"}, 0)
    assert scope_text(empty) == "Filtered 0 transactions · all"


def test_chart_tab_markup_same_component():
    html = chart_tab_html(DATA)
    assert 'id="panel-chart-panel"' in html
    assert 'class="txn-chart-panel"' in html
    assert "hidden" not in html.split(">")[0]
    # Same controls as the toolbar instance.
    for cls in ("txn-chart-by", "txn-chart-kind",
                "txn-chart-commodity", "txn-chart-scope",
                "txn-chart-body", "txn-chart-legend",
                "txn-chart-data"):
        assert cls in html, cls
    assert 'data-chart-url="/api/transactions/chart?' in html
    assert "search=rent" in html
    assert "uncategorized=1" in html
    assert "account=expenses%3Afood" in html
    assert "Filtered 2 transactions" in html
    # Send + fullscreen ride in the tab controls.
    assert 'data-panel-send="chart"' in html
    assert 'data-panel-fullscreen="chart"' in html


def test_panel_actions_both_tabs():
    for kind, send_tip in (
            ("chart", "Send chart to main panel (Alt+Shift+C)"),
            ("transactions",
             "Send transactions to main panel (Alt+Shift+T)")):
        html = panel_actions_html(kind)
        assert f'data-panel-send="{kind}"' in html
        assert f'data-panel-fullscreen="{kind}"' in html
        assert f'data-tip="{send_tip}"' in html
        assert f'aria-label="{send_tip}"' in html
        assert "(Alt+Shift+F)" in html
        assert "<svg" in html  # icon, not emoji/text


def test_detail_panel_has_chart_tab_and_txns_actions():
    detail = _detail(DATA, True)
    tabs = re.findall(r'data-detail-tab="([^"]+)"', detail)
    assert tabs == ["details", "stats", "chart",
                    "chart-txns", "agent"]
    assert '<span class="tab-label">Chart</span>' in detail
    assert 'data-detail-panel="chart" hidden' in detail
    assert 'id="panel-chart-panel"' in detail
    # Transactions tab: send/fullscreen + scope line.
    assert 'data-panel-send="transactions"' in detail
    assert 'data-panel-fullscreen="transactions"' in detail
    assert 'id="panel-txns-scope"' in detail
    assert "most recent matching transactions" in detail
    # Settings gear mode unchanged (separate panel).
    assert 'id="detail-settings" hidden' in detail


def test_shell_wires_scripts_and_whitelist():
    page = render_page(DATA, "transactions", "Transactions",
                       "<p>x</p>", True)
    for asset in ("txn-chart-core.js", "txn-chart.js",
                  "panel-send.js", "txn-chart.css"):
        assert f"/static/{asset}?v=" in page, asset
        assert f"/static/{asset}" in STATIC_FILES
    # Core loads before the instances that use it.
    assert (page.index("txn-chart-core.js")
            < page.index("txn-chart.js")
            < page.index("panel-send.js"))


def test_route_returns_envelope_with_scope(monkeypatch):
    """Route contract the JS unwraps: {organization, chart}
    with chart.scope naming the set; indices = selected."""
    import aledger.web.txn_chart_routes as routes

    seen = {}

    class Handler:
        def _require(self, *a):
            pass

        def _json(self, code, payload):
            seen.update(code=code, payload=payload)
    parsed = urlparse(
        "/api/transactions/chart?categorize=account"
        "&indices=2&search=rent")
    # Empty pairs: empty set stays graceful (rows=[], scope
    # count 0) rather than vanishing.
    monkeypatch.setattr(routes, "build_page_data",
                        lambda org, qs: {**DATA,
                                         "chart_pairs": []})
    routes.txn_chart(Handler(), parsed, "user", "org-1")
    assert seen["code"] == 200
    chart = seen["payload"]["chart"]
    assert seen["payload"]["organization"] == "org-1"
    assert chart["rows"] == [] and chart["count"] == 0
    assert chart["selected"] is True
    assert chart["scope"]["selected"] is True
    assert chart["scope"]["count"] == 0
    assert chart["scope"]["search"] == "rent"


def test_js_no_flash_and_search_survival_contract():
    # Refresh swaps only when data lands; stale dropped;
    # error keeps last good chart.
    assert "core.unwrapChart(data)" in JS
    assert "seq !== state.seq" in JS
    assert "never vanish on error" in JS
    assert "body.replaceChildren" not in JS  # render-only
    # #content swap: rebind preserving open state, adopt
    # fresh filter URL for both instances.
    assert 'addEventListener("aledger:content"' in JS
    assert "central.setFilterSource(root)" in JS
    assert "panel.setFilterSource(fresh)" in JS
    assert "if (prev.open) central.open()" in JS
    # Selection re-charts; tab activation renders/refreshes.
    assert 'classList.contains("txn-select")' in JS
    assert '[data-detail-tab="chart"]' in JS
    # Empty set graceful, panel stays.
    assert "No transactions to chart for this set." in CORE


def test_send_and_fullscreen_contract():
    # Send chart: snapshot (same set/kind) into central view
    # with Back; transactions: clone displayed rows.
    assert "panel.snapshot()" in SEND
    assert "snap.override = snap.override || snap.kind" in SEND
    assert "cloneNode(true)" in SEND
    assert "panel-central-view" in SEND
    assert "Back to previous main panel (Esc)" in SEND
    assert "closeCentral" in SEND
    # Fullscreen API + fallback + Esc.
    assert "requestFullscreen" in SEND
    assert "fullscreenElement" in SEND
    assert "panel-fullscreen-fallback" in SEND
    assert 'ev.key === "Escape"' in SEND
    # Shortcuts.
    for code in ('"KeyC"', '"KeyT"', '"KeyF"'):
        assert code in SEND
    assert "altKey" in SEND and "shiftKey" in SEND
    # 44px targets, theme colours, fullscreen styling.
    assert "min-height:44px" in CSS
    assert ":fullscreen" in CSS
    assert ".panel-fullscreen-fallback" in CSS
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", CSS)


def test_js_pure_helpers_in_node():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node unavailable")
    script = """
const c = require(process.argv[1]);
const out = {
  env: c.unwrapChart({organization: "o",
    chart: {rows: [1, 2], count: 2}}),
  bare: c.unwrapChart({rows: []}),
  junk: c.unwrapChart(null),
  scope: c.scopeText({selected: false, count: 2,
    period_label: "Jan 2026", accounts: ["expenses:food"],
    search: "rent", uncategorized: true}, "$15.00"),
  sel: c.scopeText({selected: true, count: 1,
    period: "month"}, ""),
  empty: c.scopeText({selected: false, count: 0,
    period: "all"}, ""),
  pie: c.autoKind([1, 2], "account", 800),
  narrow: c.autoKind([1, 2], "account", 320),
  date: c.autoKind([1, 2], "date", 800),
};
console.log(JSON.stringify(out));
"""
    got = subprocess.run(
        [node, "-e", script,
         str(STATIC / "txn-chart-core.js")],
        capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stderr
    out = json.loads(got.stdout)
    assert out["env"] == {"rows": [1, 2], "count": 2}
    assert out["bare"] == {"rows": []}
    assert out["junk"] == {}
    # JS scope line matches the Python mirror exactly.
    assert out["scope"] == scope_text(chart_scope(DATA, 2),
                                      "$15.00")
    assert out["sel"] == ("Selected 1 transaction · "
                          "checkbox selection · month")
    assert out["empty"] == "Filtered 0 transactions · all"
    assert out["pie"] == "pie"
    assert out["narrow"] == "bar" and out["date"] == "bar"


def test_date_rows_carry_drill_range():
    from datetime import date
    from decimal import Decimal

    from aledger.core.money import Money
    from aledger.journal import Posting, Transaction
    from aledger.services.txn_chart import aggregate
    txn = Transaction(
        date(2026, 1, 15), "SHOP",
        [Posting("expenses:food", Money(Decimal("10"), "USD")),
         Posting("assets:bank:checking",
                 Money(Decimal("-10"), "USD"))])
    chart = aggregate([txn], "date")
    assert chart["rows"][0]["begin"] == "2026-01-15"
    assert chart["rows"][0]["end"] == "2026-01-15"
    acct = aggregate([txn], "account")
    assert acct["rows"][0]["begin"] == ""
