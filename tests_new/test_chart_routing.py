"""test_chart_routing — central chart/widget -> right panel.

Chart-element click opens right-panel Transactions scoped
to the element (centre unchanged); Shift/Ctrl accumulate,
release opens the union; widget background click selects
the widget and shows its transactions in Chart-or-
Transactions (neither open -> Chart, Transactions fallback
until the Chart tab exists). Scope resolution reuses
build_page_data + mini_txn_rows via /api/panel/transactions.
Synthetic data only; node for pure JS helpers.
"""
import html as html_mod
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from decimal import Decimal
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from aledger.auth import ACL
from aledger.core.paths import journal_file
from aledger.org import create_organization
from aledger.web import make_handler
from aledger.web.static_routes import STATIC_FILES
from aledger.web.views import render_view
from aledger.web.widget_scope import widget_html, widget_scopes

STATIC = (Path(__file__).parent.parent / "lib" / "aledger" /
          "web" / "static")
ORG = "organization-1"
TOKEN = "test-token"
DATA = {
    "organization": ORG, "org_display": "Org One",
    "organizations": [ORG], "period": "quarter", "offset": -1,
    "begin": "2026-01-01", "end": "2026-03-31",
    "begin_input": "2026-01-01", "end_input": "2026-03-31",
    "month_input": "", "period_label": "2026-01-01 – 2026-03-31",
    "account_rows": [], "accounts": [], "account_filters": [],
    "account_filter": "", "search": "", "sort": "date",
    "page": 1, "pages": 1, "txn_total": 1, "filtered_count": 1,
    "month_filtered_count": 1, "month": "2026-02",
    "journal_ok": True, "txn_count": 1,
    "summary": {"checking": "$1.00", "savings": "",
                "income_month": "$10.00",
                "expenses_month": "$5.00", "net_month": "$5.00"},
    "balances": {"assets:bank:checking": {"USD": "1.00"},
                 "liabilities:card": {"USD": "-2.00"},
                 "expenses:food": {"USD": "5.00"}},
    "monthly": [{"label": "2026-01", "income": Decimal(10),
                 "expenses": Decimal(5)},
                {"label": "2026-02", "income": Decimal(10),
                 "expenses": Decimal(0)}],
    "top_accounts": [{"label": "expenses:food",
                      "account": "expenses:food",
                      "commodity": "USD", "amount": "$5.00",
                      "count": 2, "pct": 100.0}],
    "top_payees": [{"label": "WALMART", "account": "",
                    "commodity": "USD", "amount": "$5.00",
                    "count": 1, "pct": 100.0},
                   {"label": "CAFE #9", "account": "",
                    "commodity": "USD", "amount": "$2.00",
                    "count": 1, "pct": 40.0}],
    "budget_lines": [], "budget_exists": False, "burndown": [],
    "workflows": [], "stats": [], "entry_descriptions": [],
    "calendar": {"month": "2026-02", "days": [], "totals": {}},
}
TXN = {"index": 1, "date": "2026-02-02", "description": "WALMART",
       "tags": [], "account": "expenses:food:grocery",
       "amount": "$5.00",
       "postings": [
           {"account": "assets:bank:checking", "amount": "-5",
            "commodity": "USD", "display": "-$5.00"},
           {"account": "expenses:food:grocery", "amount": "5",
            "commodity": "USD", "display": "$5.00"}]}
DATA["page_transactions"] = [TXN]
DATA["all_transactions"] = [TXN]
_JOURNAL = (
    "2026-01-02 WALMART SUPERCENTER\n"
    "    assets:bank:checking         $-10.00\n"
    "    expenses:food:grocery        $10.00\n"
    "2026-01-03 ACME PAYROLL\n"
    "    assets:bank:checking         $100.00\n"
    "    income:salary              $-100.00\n"
    "2026-02-04 CAFE\n"
    "    assets:bank:checking         $-5.00\n"
    "    expenses:food:cafe           $5.00\n")


def test_widget_scope_mapping_table():
    scopes = widget_scopes(dict(DATA))
    assert set(scopes) == {"balances", "summary",
                           "period-totals", "monthly-spending",
                           "top-accounts", "top-payees"}
    bal = scopes["balances"]
    assert bal["period"] == "all" and not bal["begin"]
    assert bal["accounts"] == ["assets:bank:checking",
                               "liabilities:card"]
    assert not bal["search"] and not bal["uncategorized"]
    for key in ("summary", "period-totals"):
        assert scopes[key]["accounts"] == ["income", "expenses"]
        assert scopes[key]["begin"] == "2026-01-01"
        assert scopes[key]["end"] == "2026-03-31"
    monthly = scopes["monthly-spending"]
    assert (monthly["begin"], monthly["end"]) == (
        "2026-01-01", "2026-02-28")
    assert scopes["top-accounts"]["accounts"] == ["expenses:food"]
    payees = scopes["top-payees"]
    assert payees["accounts"] == ["expenses"]
    assert payees["search"] == r"/^(?:WALMART|CAFE\ \#9)$/"
    for scope in scopes.values():
        q = parse_qs(urlparse(scope["href"]).query)
        assert q["organization"] == [ORG]
        assert q.get("account") == scope["accounts"]
        assert scope["source"] == "widget" and scope["label"]


def test_widget_scope_respects_current_filters():
    data = dict(DATA, account_filters=["expenses:food"],
                account_filter="expenses:food", search="rent",
                uncategorized_only=True)
    scopes = widget_scopes(data)
    assert scopes["summary"]["accounts"] == ["expenses:food"]
    assert scopes["summary"]["search"] == "rent"
    assert scopes["summary"]["uncategorized"] is True
    assert scopes["top-payees"]["search"].startswith("rent /")
    # Balances ignore date/search/uncategorized by design.
    assert scopes["balances"]["search"] == ""
    empty = widget_scopes(dict(DATA, balances={}, monthly=[],
                               top_accounts=[], top_payees=[]))
    assert empty["balances"]["accounts"] == ["assets",
                                             "liabilities"]
    assert empty["top-accounts"]["accounts"] == ["expenses"]
    assert empty["monthly-spending"]["begin"] == "2026-01-01"


def test_dashboard_widgets_carry_scope_and_focus():
    page = render_view(dict(DATA), "dashboards")
    raw = re.findall(r'data-widget-scope="([^"]*)"', page)
    assert len(raw) == 6
    scopes = [json.loads(html_mod.unescape(r)) for r in raw]
    assert {s["widget"] for s in scopes} == {
        "balances", "summary", "period-totals",
        "monthly-spending", "top-accounts", "top-payees"}
    assert page.count('data-widget-scope=') == 6
    assert page.count('aria-pressed="false"') >= 6
    assert 'tabindex="0"' in page
    assert 'id="panel-txns-scope"' in page
    for asset in ("right-panel.js", "chart-links.js",
                  "widget-select.js"):
        assert f"/static/{asset}" in STATIC_FILES
        assert f"/static/{asset}?v=" in page
    # Order: shared API before its consumers.
    assert page.index("right-panel.js") < \
        page.index("chart-links.js") < \
        page.index("widget-select.js")
    evil = widget_html('<x>"', "body", scope={
        "widget": "summary", "label": '<x>"'})
    assert "<x>" not in evil and "&lt;x&gt;" in evil


def _serve(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Org One")
    journal_file(ORG).write_text(_JOURNAL)
    acl = ACL()
    acl.grant("local", ORG, "owner")
    acl.grant("viewer", ORG, "viewer")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, TOKEN, True))
    threading.Thread(target=srv.serve_forever,
                     daemon=True).start()
    return srv


def _get(srv, path, user="local", token=TOKEN):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if user:
        req.add_header("X-User", user)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_panel_transactions_scope_endpoint(tmp_path):
    srv = _serve(tmp_path)
    try:
        base = "/api/panel/transactions?organization=" + ORG
        code, raw = _get(
            srv, base + "&period=all&account=expenses%3Afood")
        assert code == 200
        data = json.loads(raw)
        assert data["count"] == data["shown"] == 2
        assert "WALMART SUPERCENTER" in data["html"]
        assert "CAFE" in data["html"]
        assert "ACME PAYROLL" not in data["html"]
        assert "mini-txn" in data["html"]
        assert "txn-actions" in data["html"]  # writer icons
        # Range + search compose (chart-element scope).
        code, raw = _get(
            srv, base + "&period=month&begin=2026-02-01"
            "&end=2026-02-28&search=cafe")
        data = json.loads(raw)
        assert data["count"] == 1 and "CAFE" in data["html"]
        # Accumulated accounts union.
        code, raw = _get(
            srv, base + "&period=all&account=income"
            "&account=expenses%3Afood%3Acafe")
        assert json.loads(raw)["count"] == 2
        # Selected-subset indices intersect the filtered set.
        code, raw = _get(srv, base + "&period=all&indices=1,3")
        data = json.loads(raw)
        assert data["count"] == 2
        assert "ACME" not in data["html"]
        code, _ = _get(srv, base + "&indices=nope")
        assert code == 400
        # Viewer: rows render, no mutating icons. No token: 401.
        code, raw = _get(srv, base + "&period=all",
                         user="viewer")
        data = json.loads(raw)
        assert code == 200 and data["count"] == 3
        assert "txn-actions" not in data["html"]
        code, _ = _get(srv, base, token=None)
        assert code == 401
    finally:
        srv.shutdown()


def test_right_panel_pure_helpers_node():
    node = shutil.which("node")
    assert node, "node required"
    script = """
global.window = {};
require(process.argv[1]);
const p = window.hlRightPanelPure;
const out = [
  p.chooseTab("transactions", "chart", true, true),
  p.chooseTab("chart", "transactions", false, true),
  p.chooseTab(null, "chart", true, true),
  p.chooseTab(null, "transactions", true, true),
  p.chooseTab(null, "details", true, true),
  p.chooseTab(null, "details", false, true),
  p.chooseTab(null, null, false, false),
  p.scopeParams({period:"all",begin:"2026-01-01",
    accounts:["income","expenses"],search:"x",
    uncategorized:true,indices:[1,2]}, "org1").toString(),
  p.scopeFromHref("/transactions?organization=o&period=month"
    + "&begin=2026-02-01&end=2026-02-28"
    + "&account=expenses%3Afood&account=income",
    "Food", "http://x/"),
];
console.log(JSON.stringify(out));
"""
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "right-panel.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out[:7] == ["transactions", "transactions", "chart",
                       "transactions", "chart", "transactions",
                       None]
    q = parse_qs(out[7])
    assert q["period"] == ["all"] and "begin" not in q
    assert q["account"] == ["income", "expenses"]
    assert q["uncategorized"] == ["1"]
    assert q["indices"] == ["1,2"]
    scope = out[8]
    assert scope["accounts"] == ["expenses:food", "income"]
    assert scope["begin"] == "2026-02-01"
    assert scope["label"] == "Food"


def test_routing_js_contracts():
    chart = (STATIC / "chart-links.js").read_text()
    panel = (STATIC / "right-panel.js").read_text()
    widget = (STATIC / "widget-select.js").read_text()
    # Chart elements route right, never centre-navigate;
    # middle-click (button 1) stays native new-tab.
    assert 'openRightPanel("transactions"' in chart
    assert "a.chart-link, a.drill-link" in chart
    assert "ev.button !== 0" in chart
    assert "location.href = url" not in chart
    assert "innerHTML" not in chart
    # Accumulate-then-release + keyboard Space + Esc/blur.
    for text in ("shiftKey", "ctrlKey", "metaKey", "keyup",
                 "Escape", "blur", "visibilitychange",
                 "chart-selected", 'ev.key === " "',
                 "accumulatedScope", "txn-select:checked"):
        assert text in chart, text
    # Shared API + event + graceful Chart-tab fallback.
    for text in ("window.openRightPanel", "hlRightPanel",
                 "aledger:right-panel",
                 "aledger:panel-transactions",
                 "/api/panel/transactions", "panel-txns-scope",
                 "openChartOrTransactions", "chooseTab"):
        assert text in panel, text
    # Widget boundaries: inner interactive keeps behaviour,
    # keyboard only on the widget itself, Esc/empty deselect.
    for text in ("data-widget-scope", "aria-pressed",
                 "widget.contains(inner)", "ev.target === widget",
                 "Escape", "#content", "getSelection",
                 "openChartOrTransactions"):
        assert text in widget, text
    assert "innerHTML" not in widget
    css = (STATIC / "chart-links.css").read_text()
    assert ".widget.selected[data-widget-scope]" in css
    assert ".panel-scope" in css
    assert not re.search(r"(?<!-)border\s*:", css)
    for name in ("chart-links.js", "right-panel.js",
                 "widget-select.js"):
        assert len((STATIC / name).read_text()
                   .splitlines()) <= 300, name


def test_widget_scope_drives_right_panel_chart():
    js = (STATIC / "txn-chart.js").read_text()
    assert 'addEventListener("aledger:right-panel"' in js
    assert "panel.setScope(ev.detail.scope)" in js
    assert "scopeIndices" in js and "scopeLabel" in js
    shell = (STATIC.parent / "shell.py").read_text()
    assert 'data-detail-tab="chart"' in shell
    for asset in ("right-panel.js", "widget-select.js",
                  "txn-chart-core.js", "panel-send.js"):
        assert asset in shell
