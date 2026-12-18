"""test_txn_chart_ui — transaction chart panel contract.

Markup from web.txn_chart_panel (toolbar toggle + hidden
panel + safely embedded initial JSON + filter-carrying
data-chart-url), static contract of txn-chart.js (fetch
params, auto-kind rule, toggle/shortcut, drill-down links)
and txn-chart.css (theme vars, no borders, phone layout).
Synthetic data only; coordinator wiring (static_routes /
shell tags / toolbar placement) is asserted nowhere here.
"""
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from aledger.web.txn_chart_panel import chart_panel_html

STATIC = (Path(__file__).parent.parent / "lib" / "aledger" /
          "web" / "static")
JS = (STATIC / "txn-chart.js").read_text()
CORE = (STATIC / "txn-chart-core.js").read_text()
SEND = (STATIC / "panel-send.js").read_text()
CSS = (STATIC / "txn-chart.css").read_text()

CHART = {
    "categorize": "tag", "commodity": "USD",
    "commodities": ["USD", "EUR"], "total": "$15.00",
    "count": 3, "bucket": None,
    "rows": [
        {"label": "food", "account": "", "value": "10.00",
         "display": "$10.00", "count": 2, "pct": 66.7,
         "share": 0.667},
        {"label": "rent", "account": "", "value": "5.00",
         "display": "$5.00", "count": 1, "pct": 33.3,
         "share": 0.333},
    ],
}
DATA = {
    "organization": "organization-1", "period": "quarter",
    "offset": -1, "begin": "2026-01-01", "end": "2026-03-31",
    "begin_input": "2026-01-05", "end_input": "2026-03-20",
    "month_input": "", "search": "rent",
    "uncategorized_only": True,
    "account_filters": ["expenses:food", "expenses:housing"],
    "account_filter": "expenses:food",
    "txn_chart": CHART,
}


def _panel(data=None):
    return chart_panel_html(DATA if data is None else data)


def test_markup_contract():
    html = _panel()
    assert 'id="txn-chart-toggle"' in html
    assert 'aria-expanded="false"' in html
    assert 'aria-controls="txn-chart-panel"' in html
    assert 'data-tip="Show transaction chart (C)"' in html
    assert ('<section id="txn-chart-panel" '
            'class="txn-chart-panel" hidden '
            'aria-label="Transaction chart"') in html
    # Categorize select: exact options, initial selected.
    by = re.search(r'<select id="txn-chart-by"[^>]*>(.*?)</select>',
                   html).group(1)
    assert re.findall(r'value="([^"]+)"', by) == [
        "account", "date", "description", "tag", "status",
        "amount"]
    assert '<option value="tag" selected>Tag</option>' in by
    # Kind toggle: icon button, hovertext + aria name the
    # OTHER chart type (JS keeps both in sync).
    assert 'id="txn-chart-kind"' in html
    assert 'data-tip="Switch to pie chart"' in html
    assert 'aria-label="Switch to pie chart"' in html
    # Commodity select visible only with >1 commodity.
    comm = re.search(
        r'<select id="txn-chart-commodity"[^>]*>(.*?)</select>',
        html)
    assert "hidden" not in comm.group(0).split(">")[0]
    assert '<option value="USD" selected>USD</option>' in html
    assert '<option value="EUR">EUR</option>' in html
    single = _panel({**DATA, "txn_chart": {
        **CHART, "commodities": ["USD"]}})
    assert re.search(r'<select id="txn-chart-commodity"[^>]*'
                     r' hidden>', single)
    for fragment in ('id="txn-chart-body"',
                     'id="txn-chart-legend"',
                     'id="txn-chart-scope"',
                     # Scope line names the exact set: count +
                     # range + accounts + search + uncat.
                     'Filtered 3 transactions · '
                     '2026-01-01 – 2026-03-31 · accounts: '
                     'expenses:food, expenses:housing · '
                     'search: &quot;rent&quot; · '
                     'uncategorized only</p>'):
        assert fragment in html
    # Drill-down range attrs come from the computed range.
    assert 'data-begin="2026-01-01"' in html
    assert 'data-end="2026-03-31"' in html
    assert 'data-organization="organization-1"' in html


def test_chart_url_carries_filter_query():
    url = re.search(r'data-chart-url="([^"]+)"',
                    _panel()).group(1).replace("&amp;", "&")
    parsed = urlparse(url)
    assert parsed.path == "/api/transactions/chart"
    qs = parse_qs(parsed.query)
    assert qs["organization"] == ["organization-1"]
    assert qs["period"] == ["quarter"]
    assert qs["offset"] == ["-1"]
    # Explicit inputs win over the computed range (page_qs).
    assert qs["begin"] == ["2026-01-05"]
    assert qs["end"] == ["2026-03-20"]
    assert qs["search"] == ["rent"]
    assert qs["uncategorized"] == ["1"]
    assert qs["account"] == ["expenses:food",
                              "expenses:housing"]
    assert "sort" not in qs and "page" not in qs
    # Fallback keys (no *_input / account_filters) also work.
    bare = _panel({"organization": "o", "period": "month",
                   "begin": "2026-02-01", "end": "2026-02-28",
                   "month": "2026-02",
                   "account": "expenses:food"})
    qs = parse_qs(urlparse(re.search(
        r'data-chart-url="([^"]+)"', bare).group(1)
        .replace("&amp;", "&")).query)
    assert qs["begin"] == ["2026-02-01"]
    assert qs["month"] == ["2026-02"]
    assert qs["account"] == ["expenses:food"]


def test_initial_json_embedded_and_escaped():
    evil = "</script><script>alert(1)</script><!-- & <>"
    chart = {**CHART, "rows": [{**CHART["rows"][0],
                                "label": evil}]}
    html = _panel({**DATA, "txn_chart": chart})
    # Only the real closing tag survives; no breakout.
    assert html.count("</script>") == 1
    assert "<script>alert" not in html
    payload = re.search(
        r'<script type="application/json" '
        r'class="txn-chart-data" id="txn-chart-data">'
        r'(.*?)</script>', html).group(1)
    loaded = json.loads(payload)
    assert loaded["rows"] == chart["rows"]
    assert loaded["scope"]["count"] == 3
    assert loaded["scope"]["search"] == "rent"
    # Missing/odd initial data degrades to an empty chart.
    empty = _panel({"organization": "o", "period": "month"})
    loaded = json.loads(re.search(
        r'id="txn-chart-data">(.*?)</script>',
        empty).group(1))
    assert loaded["scope"]["count"] is None
    assert "rows" not in loaded
    assert '<option value="account" selected>' in empty


def test_js_contract():
    # Public API + toggle/aria + plain-c shortcut (guarded).
    assert "window.hlTxnChart" in JS
    for name in ("open:", "close:", "toggle:", "refresh:"):
        assert name in JS
    assert 'setAttribute("aria-expanded"' in JS
    assert 'ev.key !== "c"' in JS
    assert "isTyping" in JS
    # Fetch: hlApi GET on data-chart-url with categorize /
    # commodity / selected indices as csv.
    assert 'window.hlApi("GET", path)' in JS
    assert 'getAttribute("data-chart-url")' in JS
    assert 'searchParams.set("categorize", categorize())' in JS
    assert 'searchParams.set("commodity", commSel.value)' in JS
    assert 'document.querySelectorAll(".txn-select:checked")' in JS
    assert 'searchParams.set("indices", indices.join(","))' in JS
    assert '"Selected "' in CORE and '"Filtered "' in CORE
    # Envelope unwrap: the flash-and-vanish regression.
    assert "payload.chart" in CORE
    assert "core.unwrapChart(data)" in JS
    # Auto-kind rule + toggle shows the other type.
    assert 'categorize !== "date"' in CORE
    assert "list.length >= 2" in CORE
    assert "list.length <= 7" in CORE
    assert "width >= 560" in CORE
    assert '"Switch to " + other + " chart"' in JS
    assert "ICONS[other]" in JS
    # Drill-down: account rows are chart links (accumulate),
    # others search; date buckets use row begin/end.
    assert '"chart-link txn-chart-link"' in CORE
    assert 'setAttribute("data-account", row.account)' in CORE
    assert 'q.append("account", row.account)' in JS
    assert 'q.set("search",' in JS
    assert "row.begin" in JS and "row.end" in JS
    # Account colours with palette fallback; theme text.
    assert "var(--acct-bg, " in CORE
    assert "var(--blue)" in CORE
    # Focusable, labelled shapes; graceful empty state.
    assert 'setAttribute("tabindex", "0")' in CORE
    assert "ariaFor(row)" in CORE
    assert "No transactions to chart for this set." in CORE
    # Data text never becomes markup.
    assert "textContent" in CORE
    assert ".innerHTML = core.ICONS" in JS  # static icons only
    # Search-swap survival + no-blank refresh.
    assert "aledger:content" in JS
    assert "setFilterSource" in JS
    assert "stale response" in JS


def test_css_contract():
    # No border lines (border-radius is fine), theme vars
    # only: no hard-coded colours.
    assert not re.search(r"border(?!-radius)\s*[:-]", CSS)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", CSS)
    assert "rgb(" not in CSS and "rgba(" not in CSS
    assert "fill:var(--fg)" in CSS
    assert "var(--bg-surface)" in CSS
    assert ".txn-chart-panel[hidden]" in CSS
    assert "flex:1 1 100%" in CSS  # own toolbar row
    assert "@media (max-width:640px)" in CSS  # phone layout
