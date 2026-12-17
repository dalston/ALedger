"""test_web_category_links — category + chart-element links.

Category names link to Transactions for that category
(repeatable account=) + the current range (organization,
period/offset, explicit begin/end/month); search/sort/page and
any prior selection are dropped. Chart elements are real links
with Shift/Ctrl accumulate-then-release (chart-links.js static
contract). Synthetic data only.
"""
import re
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from aledger.web.charts import svg_monthly_bars, top_bars
from aledger.web.links import (category_link, month_range,
                               transactions_href)
from aledger.web.static_routes import STATIC_FILES
from aledger.web.views import render_view

STATIC = (Path(__file__).parent.parent / "lib" / "aledger" /
          "web" / "static")
DATA = {
    "organization": "organization-1", "org_display": "Org One",
    "organizations": ["organization-1"], "period": "quarter",
    "offset": -1, "begin": "2026-01-01", "end": "2026-03-31",
    "begin_input": "2026-01-01", "end_input": "2026-03-31",
    "month_input": "", "period_label": "2026-01-01 – 2026-03-31",
    "account_rows": [], "accounts": ["expenses:food:grocery"],
    "account_filters": ["expenses:housing"],
    "account_filter": "expenses:housing", "search": "rent",
    "sort": "description", "page": 1, "pages": 1, "txn_total": 1,
    "filtered_count": 1, "month_filtered_count": 1,
    "month": "2026-02", "journal_ok": True, "txn_count": 1,
    "summary": {"checking": "$1.00", "savings": "",
                "income_month": "$10.00",
                "expenses_month": "$5.00", "net_month": "$5.00"},
    "balances": {"assets:bank:checking": {"USD": "1.00"}},
    "monthly": [{"label": "2026-02", "income": Decimal(10),
                 "expenses": Decimal(0)}],
    "top_categories": [{"label": "expenses:food",
                        "account": "expenses:food",
                        "commodity": "USD", "amount": "$5.00",
                        "count": 2, "pct": 100.0}],
    "top_payees": [{"label": "WALMART", "account": "",
                    "commodity": "USD", "amount": "$5.00",
                    "count": 1, "pct": 100.0}],
    "budget_lines": [{"account": "expenses:food:grocery",
                      "period": "monthly", "budgeted": "$400.00",
                      "actual": "$5.00", "diff": "-$395.00",
                      "pct": 0.0125}],
    "budget_exists": True,
    "burndown": [{"day": 1, "commodity": "USD", "spent": "$5.00",
                  "pace": "$10.00", "remaining": "$5.00"}],
    "workflows": [], "stats": [], "entry_descriptions": [],
    "calendar": {"month": "2026-02", "days": [], "totals": {}},
}
TXN = {"index": 1, "date": "2026-02-02",
       "description": "WALMART", "tags": [],
       "category": "expenses:food:grocery", "amount": "$5.00",
       "postings": [
           {"account": "assets:bank:checking", "amount": "-5",
            "commodity": "USD", "display": "-$5.00"},
           {"account": "expenses:food:grocery", "amount": "5",
            "commodity": "USD", "display": "$5.00"}]}
DATA["page_transactions"] = [TXN]
DATA["all_transactions"] = [TXN]


def _qs(href):
    return parse_qs(urlparse(href.replace("&amp;", "&")).query)


def _hrefs(html, cls):
    return re.findall(
        rf'class="[^"]*{cls}[^"]*" href="([^"]*)"', html)


def test_href_preserves_range_drops_search_sort_prior():
    href = transactions_href(
        DATA, ["expenses:food", "expenses:transport"])
    q = _qs(href)
    assert href.startswith("/transactions?")
    assert q["organization"] == ["organization-1"]
    assert q["period"] == ["quarter"] and q["offset"] == ["-1"]
    assert q["begin"] == ["2026-01-01"]
    assert q["end"] == ["2026-03-31"]
    assert q["account"] == ["expenses:food", "expenses:transport"]
    assert "search" not in q and "sort" not in q
    assert "expenses:housing" not in href
    # Explicit range (budget/chart month) replaces the inputs.
    q = _qs(transactions_href(DATA, "income",
                              begin="2026-02-01",
                              end="2026-02-28"))
    assert q["begin"] == ["2026-02-01"]
    assert q["account"] == ["income"]
    assert month_range("2024-02") == ("2024-02-01", "2024-02-29")
    assert month_range("nope") is None


def test_category_link_escapes_and_labels():
    html = category_link(DATA, 'expenses:<x>"', chart=True)
    assert "<x>" not in html and "&lt;x&gt;" in html
    assert 'class="chart-link"' in html
    assert "data-account=" in html
    assert 'aria-label="View transactions for' in html
    assert "2026-01-01 – 2026-03-31" in html


def test_dashboard_category_payee_monthly_balance_links():
    html = render_view(dict(DATA), "dashboards")
    chart = _hrefs(html, "chart-link")
    assert chart, "chart links present"
    top = [h for h in chart if "expenses%3Afood" in h]
    assert top and _qs(top[0])["period"] == ["quarter"]
    assert "search" not in _qs(top[0])
    assert 'data-account="expenses:food"' in html
    # Accumulation range attrs carry the computed current range.
    assert 'data-begin="2026-01-01"' in html
    assert "bar-row chart-link" in html
    # Monthly bars: own month; legend: current range.
    monthly = [h for h in chart if _qs(h).get("begin") ==
               ["2026-02-01"]]
    assert {tuple(_qs(h)["account"]) for h in monthly} == {
        ("income",), ("expenses",)}
    assert all(_qs(h)["end"] == ["2026-02-28"] for h in monthly)
    assert 'tabindex="0"' in html  # SVG links focusable
    # Payee: search drill-down, not a category/chart link.
    payee = _hrefs(html, "drill-link")
    assert payee and _qs(payee[0])["search"] == ["WALMART"]
    assert "account" not in _qs(payee[0])
    # Balances + recent-txn postings + filter pill are links.
    cats = _hrefs(html, "category-link")
    accounts = {tuple(_qs(h).get("account", [])) for h in cats}
    assert ("assets:bank:checking",) in accounts
    assert ("expenses:food:grocery",) in accounts
    assert ("expenses:housing",) in accounts  # pill name


def test_budget_burndown_transactions_links_use_month():
    html = render_view(dict(DATA), "budget")
    links = [h for h in _hrefs(html, "category-link") +
             _hrefs(html, "chart-link")
             if "expenses%3Afood%3Agrocery" in h]
    assert len(links) >= 2  # account name + progress bar
    for href in links:
        q = _qs(href)
        assert q["begin"] == ["2026-02-01"]  # budget month
        assert q["end"] == ["2026-02-28"]
        assert "search" not in q
    assert "chart-link progress-link" in html
    html = render_view(dict(DATA), "burndown")
    assert "Budget categories:" in html
    assert any(_qs(h).get("begin") == ["2026-02-01"]
               for h in _hrefs(html, "category-link"))
    html = render_view(dict(DATA), "transactions")
    cats = _hrefs(html, "category-link")
    assert any(_qs(h).get("account") ==
               ["expenses:food:grocery"] and
               _qs(h)["period"] == ["quarter"] and
               "search" not in _qs(h) for h in cats)
    assert "press Alt+Shift+A to clear" in render_view(
        dict(DATA, page_transactions=[]), "transactions")


def test_charts_plain_without_data_and_top_bars_empty():
    plain = svg_monthly_bars(DATA["monthly"])
    assert "chart-link" not in plain
    linked = svg_monthly_bars(DATA["monthly"], DATA)
    assert linked.count('class="chart-link"') == 4  # legend+bars
    assert 'class="hit"' in linked  # zero bar still clickable
    assert "No expenses" in top_bars(DATA, [])
    assert "chart-link" in top_bars(DATA, DATA["top_categories"])


def test_chart_links_js_css_rules_contract():
    assert "/static/chart-links.js" in STATIC_FILES
    assert "/static/chart-links.css" in STATIC_FILES
    js = (STATIC / "chart-links.js").read_text()
    for text in ("a.chart-link", "shiftKey", "ctrlKey", "metaKey",
                 "keyup", "Escape", "blur", "visibilitychange",
                 "chart-selected", 'append("account"',
                 "data-begin", "data-end", "ev.button !== 0",
                 "ev.altKey", "textContent", "hlCategoryLink",
                 "preventDefault", "pending"):
        assert text in js, text
    assert "innerHTML" not in js
    # Plain click is not intercepted (native navigation/new tab);
    # accumulate only under a modifier.
    assert "plain click" in js.lower()
    css = (STATIC / "chart-links.css").read_text()
    assert ".chart-selected" in css
    assert "text-decoration:none" in css
    assert ":hover" in css and "text-decoration:underline" in css
    assert "background:var(--bg-hover)" in css
    assert not re.search(r"(?<!-)border\s*:", css)
    rules = (STATIC / "rules.js").read_text()
    assert "hlCategoryLink" in rules
    assert "rules-category-link" in rules and "↗" in rules
    assert 'closest("button,input,a")' in rules
    assert "innerHTML" not in rules
