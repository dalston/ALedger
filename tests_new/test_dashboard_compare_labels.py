"""Dashboard compare labels/grouping + Summary range widget.

David: sections are Years/Quarters/Months/Weeks (never
"... compared"); Months use the month name, Weeks/Days the
weekday name, year subtle in parentheses below, numerical
identity on hover and in the table. Chart is the default
view, Table secondary and remembered per section. All Time
shows every unit the data spans (>=2 units), Months grouped
by month-of-year. Summary summarises the selected range.
Synthetic data only.
"""
import html as html_mod
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from aledger.journal import parse_journal
from aledger.services.period_compare import comparisons
from aledger.services.period_summary import range_summary

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "lib/aledger/web/static"

JOURNAL = """
2024-11-05 GROCERY
    assets:bank:checking  $-100.00
    expenses:food  $100.00
2025-11-05 PAYROLL
    assets:bank:checking  $1000.00
    income:salary  $-1000.00
2026-10-05 PAYROLL
    assets:bank:checking  $500.00
    income:salary  $-500.00
2026-11-16 MYSTERY
    assets:bank:checking  $-50.00
    expenses:uncategorized  $50.00
2026-11-16 ILS SHOP
    assets:cash:ils  ₪-70.00
    expenses:food  ₪70.00
2026-11-17 TRANSFER
    assets:bank:checking  $-10.00
    assets:cash  $10.00
"""


def txns():
    return parse_journal(JOURNAL)


def _dashboard(tmp_path, monkeypatch, qs):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    from aledger.core.paths import journal_file
    from aledger.org import create_organization
    from aledger.web.parity_data import build_page_data
    from aledger.web.views import render_view
    try:
        create_organization(None, "organization-1", name="One")
    except FileExistsError:
        pass
    journal_file("organization-1").write_text(JOURNAL)
    data = build_page_data("organization-1", qs)
    return data, render_view(data, "dashboards", can_write=True)


def test_month_and_week_labels_hover_and_table():
    secs = comparisons(txns(), "month", date(2026, 11, 16),
                       today=date(2026, 11, 16))
    assert [s["title"] for s in secs] == ["Months", "Weeks"]
    november = secs[0]["buckets"][-1]
    assert november["label"] == "November"
    assert november["sublabel"] == "(2026)"
    assert november["numeric_label"] == "2026-11"
    assert november["table_label"] == \
        "2026-11 · November (2026)"
    assert "2026-11" in november["hover_label"]
    assert "2026-11-01 – 2026-11-30" in november["hover_label"]
    week = [b for b in secs[1]["buckets"]
            if b["begin"] == date(2026, 11, 16)][0]
    assert week["label"] == "Monday"
    assert week["sublabel"] == "(2026)"
    assert week["numeric_label"] == "2026-W47"
    assert week["table_label"] == "2026-W47 · Monday (2026)"
    assert "2026-W47" in week["hover_label"]
    assert "2026-11-16 – 2026-11-22" in week["hover_label"]
    # ISO year wins at the boundary: Mon 2025-12-29 is 2026-W01.
    boundary = comparisons(
        txns(), "month", date(2026, 1, 15),
        today=date(2026, 1, 15))[1]["buckets"][0]
    assert boundary["begin"] == date(2025, 12, 29)
    assert boundary["numeric_label"] == "2026-W01"
    assert boundary["sublabel"] == "(2026)"


def test_day_quarter_year_titles_have_no_compared():
    for period in ("week", "month", "quarter", "year", "all"):
        secs = comparisons(txns(), period, date(2026, 11, 16),
                           today=date(2026, 11, 16))
        assert secs
        for section in secs:
            assert "compared" not in section["title"].lower()
    days = comparisons(txns(), "week", date(2026, 11, 16),
                       today=date(2026, 11, 16))[0]
    assert days["title"] == "Days"
    assert [b["label"] for b in days["buckets"]] == [
        "Monday", "Tuesday", "Wednesday", "Thursday",
        "Friday", "Saturday", "Sunday"]
    assert days["buckets"][0]["table_label"] == \
        "2026-11-16 · Monday (2026)"


def test_all_thresholds_at_least_two_spanned_units():
    def titles(journal):
        secs = comparisons(parse_journal(journal), "all",
                           date(2026, 1, 1),
                           today=date(2026, 1, 1))
        return [s["title"] for s in secs]
    one_week = """
2026-06-08 A
    assets:bank:checking  $-1.00
    expenses:food  $1.00
2026-06-10 B
    assets:bank:checking  $-2.00
    expenses:food  $2.00
"""
    assert titles(one_week) == []
    crossing_month = one_week.replace("2026-06-08", "2026-01-30") \
        .replace("2026-06-10", "2026-02-02")
    assert titles(crossing_month) == ["Months", "Weeks"]
    crossing_year = one_week.replace("2026-06-08", "2025-12-31") \
        .replace("2026-06-10", "2026-01-05")
    assert titles(crossing_year) == [
        "Years", "Quarters", "Months", "Weeks"]


def test_all_grouping_rules():
    secs = {s["title"]: s for s in comparisons(
        txns(), "all", date(2026, 11, 16),
        today=date(2026, 11, 16))}
    assert secs["Months"]["grouped"] is True
    assert secs["Months"]["series"] == [2024, 2025, 2026]
    assert secs["Quarters"]["grouped"] is True  # 9 > 4
    assert secs["Weeks"]["grouped"] is True  # 107 > 52
    assert secs["Years"]["grouped"] is False
    # Table order stays chronological while chart groups.
    numeric = [b["numeric_label"]
               for b in secs["Months"]["buckets"]]
    assert numeric == sorted(numeric)
    # Short spans stay ungrouped (Quarters <=4, Weeks <=52).
    short = {s["title"]: s for s in comparisons(
        parse_journal("""
2024-11-05 A
    assets:bank:checking  $-1.00
    expenses:food  $1.00
2025-02-05 X
    assets:bank:checking  $-1.00
    expenses:food  $1.00
"""), "all", date(2025, 2, 5), today=date(2025, 2, 5))}
    assert short["Quarters"]["grouped"] is False
    assert short["Weeks"]["grouped"] is False
    assert short["Months"]["grouped"] is True


def test_summary_range_presets_custom_and_all():
    all_sum = range_summary(txns(), "all", None, None)
    assert all_sum["label"] == "All Time"
    assert all_sum["count"] == 6
    assert all_sum["uncategorized_count"] == 1
    assert all_sum["totals"]["USD"]["income"] == Decimal("1500")
    assert all_sum["totals"]["ILS"]["expenses"] == Decimal("70")
    assert all_sum["previous"] is None
    assert all_sum["delta"] == {}

    month = range_summary(txns(), "month", date(2026, 11, 1),
                          date(2026, 11, 30))
    assert month["label"].startswith("November (2026)")
    assert month["count"] == 3  # incl. transfer-only row
    assert month["uncategorized_count"] == 1
    assert month["delta_label"] == "vs previous month"
    assert month["previous"]["begin"] == date(2026, 10, 1)
    assert month["delta"]["USD"]["net"] == Decimal("-550")

    cases = [
        ("day", date(2026, 11, 16), date(2026, 11, 16),
         date(2026, 11, 15), "Monday (2026)"),
        ("week", date(2026, 11, 16), date(2026, 11, 22),
         date(2026, 11, 9), "Monday (2026)"),
        ("quarter", date(2026, 10, 1), date(2026, 12, 31),
         date(2026, 7, 1), "Q4 (2026)"),
        ("year", date(2026, 1, 1), date(2026, 12, 31),
         date(2025, 1, 1), "2026"),
    ]
    for period, begin, end, prev_begin, label in cases:
        summary = range_summary(txns(), period, begin, end)
        assert summary["label"].startswith(label), period
        assert summary["previous"]["begin"] == prev_begin, period

    custom = range_summary(txns(), "month", date(2026, 11, 1),
                           date(2026, 11, 30), custom=True)
    assert custom["delta_label"] == "vs previous 30 days"
    assert custom["previous"]["begin"] == date(2026, 10, 2)
    assert custom["previous"]["end"] == date(2026, 10, 31)
    open_custom = range_summary(txns(), "month",
                                date(2026, 11, 1), None,
                                custom=True)
    assert open_custom["previous"] is None


def test_dashboard_chart_default_grouped_months_and_links(
        tmp_path, monkeypatch):
    _data, page = _dashboard(tmp_path, monkeypatch,
                             {"period": "all"})
    assert "Monthly Spending" not in page
    assert "compared" not in page.lower()
    for title in ("Years", "Quarters", "Months", "Weeks"):
        assert f"<h3>{title}</h3>" in page
    # Chart default, Table secondary + hidden.
    assert page.index('data-compare-view="chart"') < \
        page.index('data-compare-view="table"')
    assert 'data-compare-view="chart" aria-pressed="true"' in page
    assert 'class="compare-table table-wrap" hidden' in page
    assert 'class="compare-chart-wrap" hidden' not in page
    # Two-line month label + numerical table label + hover.
    assert ">November</text>" in page
    # Grouped axis: year is the legend/bar colour, not a
    # single sublabel; ungrouped Months carry (2026) below.
    assert "2026-11 · November (2026)" in page
    assert "2026-W47 · Monday (2026)" in page
    # Grouped November: adjacent bars per year, no spacing
    # within the group, different colours, year legend.
    chart = page.split(
        'data-compare-chart="compare-months"')[1] \
        .split("</svg>")[0]
    bars = re.findall(
        r'class="bar compare-bar" x="(\d+)"[^>]*width="(\d+)"'
        r'[^>]*fill="([^"]+)"[^>]*data-series-year="(\d+)"'
        r' data-group="November"', chart)
    assert [b[3] for b in bars] == ["2024", "2025", "2026"]
    assert len({b[2] for b in bars}) == 3
    for first, second in zip(bars, bars[1:]):
        assert int(second[0]) == int(first[0]) + int(first[1])
    for year in ("2024", "2025", "2026"):
        assert f'data-legend-year="{year}"' in chart
    # Grouped bar click: exact month-year range, real href,
    # chart-link routing, period carrier is not "all" (the
    # right-panel scope would drop begin/end for period=all).
    hrefs = [html_mod.unescape(h) for h in re.findall(
        r'href="([^"]*begin=2025-11-01[^"]*)"', page)]
    assert hrefs
    query = parse_qs(urlparse(hrefs[0]).query)
    assert query["begin"] == ["2025-11-01"]
    assert query["end"] == ["2025-11-30"]
    assert query["period"] != ["all"]
    assert "chart-link compare-bucket" in page
    # The href scope resolves (panel/Transactions filtering)
    # to exactly that month-year's transactions.
    from aledger.web.parity_data import build_page_data
    qs = {k: v[0] for k, v in query.items()}
    scoped = build_page_data("organization-1", qs)
    assert scoped["txn_total"] == 1
    assert scoped["page_transactions"][0]["description"] == \
        "PAYROLL"
    # Hover carries name + numerical + values.
    assert "November (2025) · 2025-11 · Income" in page


def test_chart_value_links_narrow_and_filters_ride(
        tmp_path, monkeypatch):
    _data, page = _dashboard(tmp_path, monkeypatch,
                             {"period": "month"})
    assert ">November</text>" in page
    assert ">(2026)</text>" in page
    assert ">Monday</text>" in page
    hrefs = [html_mod.unescape(h) for h in re.findall(
        r'href="([^"]*begin=2026-11-01[^"]*)"', page)]
    accounts = [parse_qs(urlparse(h).query).get("account", [])
                for h in hrefs]
    assert ["income"] in accounts  # income bar/value
    assert ["expenses"] in accounts  # expenses bar/value
    assert [] in accounts  # axis/table bucket link: whole bucket
    # Search + uncategorized filters ride the bucket href.
    _data, page = _dashboard(
        tmp_path, monkeypatch,
        {"period": "month", "search": "mystery",
         "uncategorized": "1"})
    hrefs = [html_mod.unescape(h) for h in re.findall(
        r'href="([^"]*begin=2026-11-01[^"]*)"', page)]
    assert hrefs
    query = parse_qs(urlparse(hrefs[0]).query)
    assert query["search"] == ["mystery"]
    assert query["uncategorized"] == ["1"]


def test_summary_widget_rendered_for_range(tmp_path,
                                           monkeypatch):
    _data, page = _dashboard(tmp_path, monkeypatch,
                             {"period": "month"})
    assert "<h3>Summary</h3>" in page
    assert "November (2026) · 2026-11-01 – 2026-11-30" in page
    assert ">Transactions</div>" in page
    assert ">Uncategorized</div>" in page
    assert "vs previous month:" in page
    assert "₪70.00" in page  # per-commodity, never summed
    _data, page = _dashboard(tmp_path, monkeypatch,
                             {"period": "all"})
    assert "All Time" in page
    assert "No previous comparable range" in page


def test_compare_js_remembers_per_section():
    js = (STATIC / "compare.js").read_text()
    assert "aledger-compare-view:" in js
    assert "localStorage.getItem" in js
    assert "localStorage.setItem" in js
    assert "aledger:content" in js
    node = shutil.which("node")
    assert node, "node required"
    subprocess.run([node, "--check", str(STATIC / "compare.js")],
                   check=True)
    script = """
global.window = {};
const store = {};
global.localStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = v; }};
global.document = {readyState: "complete",
  addEventListener: () => {},
  querySelectorAll: () => []};
require(process.argv[1]);
const p = window.hlComparePure;
store[p.key("compare-months")] = "table";
store[p.key("compare-weeks")] = "bogus";
console.log([p.key("compare-months"), p.valid("chart"),
  p.valid("nope"), p.stored("compare-months"),
  p.stored("compare-weeks")].join("|"));
"""
    out = subprocess.run(
        [node, "-e", script, str(STATIC / "compare.js")],
        capture_output=True, text=True, check=True)
    assert out.stdout.strip() == \
        "aledger-compare-view:compare-months|chart||table|"
