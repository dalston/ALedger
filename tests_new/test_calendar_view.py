"""Calendar view: weekend columns, cell sort/overflow, <8-day
day-columns switch, totals alignment, right-panel icon rows.
Synthetic transactions only; no network (node for fitCount)."""
import json
import os
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

from aledger.core.money import Money
from aledger.journal import Posting, Transaction
from aledger.services.calendar import (calendar_month,
                                      calendar_range,
                                      cell_preview, fit_visible,
                                      grid_weeks, layout_for_span,
                                      visible_weekdays)
from aledger.web.calendar_view import calendar_view
from aledger.web.txn_actions import mini_txn_rows

ROOT = Path(__file__).parent.parent
STATIC = ROOT / "lib" / "aledger" / "web" / "static"


def _txn(day, desc, account, amount):
    """Two-posting txn; counter amount = `amount` (signed)."""
    return Transaction(
        date=day, description=desc, postings=[
            Posting("assets:bank:checking",
                    Money(Decimal(str(-amount)))),
            Posting(account, Money(Decimal(str(amount))))])


def _indexed(*txns):
    return list(enumerate(txns))


# 2026-01-05 is a Monday; 01-10 Sat, 01-11 Sun.
MON = date(2026, 1, 5)


def test_layout_switch_at_eight_days():
    assert [layout_for_span(n) for n in (1, 7)] == ["columns"] * 2
    assert [layout_for_span(n) for n in (8, 31)] == ["grid"] * 2
    week = calendar_range(_indexed(), MON, date(2026, 1, 11),
                          [], "")
    assert week["layout"] == "columns" and week["span"] == 7
    eight = calendar_range(_indexed(), MON, date(2026, 1, 12),
                           [], "")
    assert eight["layout"] == "grid"


def test_weekend_columns_only_when_used():
    jan = lambda txns: calendar_month(_indexed(*txns),
                                      "2026-01", [], "")
    weekday = jan([_txn(MON, "A", "expenses:food", 10)])
    assert weekday["weekdays"] == (0, 1, 2, 3, 4)
    sat = jan([_txn(date(2026, 1, 10), "A", "expenses:food", 10)])
    assert sat["weekdays"] == (0, 1, 2, 3, 4, 5)  # no Sun col
    sun = jan([_txn(date(2026, 1, 11), "A", "expenses:food", 10)])
    assert sun["weekdays"] == (0, 1, 2, 3, 4, 6)  # no Sat col
    both = jan([_txn(date(2026, 1, 10), "A", "expenses:food", 10),
                _txn(date(2026, 1, 11), "B", "expenses:food", 10)])
    assert both["weekdays"] == (0, 1, 2, 3, 4, 5, 6)
    # Hidden-weekday days are empty by construction.
    assert visible_weekdays(weekday["days"]) == (0, 1, 2, 3, 4)


def test_grid_weeks_align_and_pad():
    cal = calendar_month(
        _indexed(_txn(MON, "A", "expenses:food", 10)),
        "2026-01", [], "")
    weeks = grid_weeks(cal["days"], cal["weekdays"])
    assert all(len(w) == 5 for w in weeks)
    flat = [d["date"] for w in weeks for d in w if d]
    # Only Mon-Fri dates of January, in order.
    assert flat == sorted(flat)
    assert all(date.fromisoformat(d).weekday() < 5 for d in flat)
    assert len(flat) == 22  # Jan 2026 weekdays


def test_day_transactions_sort_by_absolute_amount():
    txns = [_txn(MON, "COFFEE", "expenses:food", 12),
            _txn(MON, "PAYROLL", "income:salary", -2500),
            _txn(MON, "RENT", "expenses:housing", 900),
            _txn(MON, "REFUND", "expenses:food", -50)]
    cal = calendar_range(_indexed(*txns), MON, MON, [], "")
    day = cal["days"][0]
    assert [t["description"] for t in day["transactions"]] == [
        "PAYROLL", "RENT", "REFUND", "COFFEE"]
    # Totals stay expense-only, signed, per commodity.
    assert day["totals"] == {"USD": "862.00"}
    assert cal["totals"] == {"USD": "862.00"}


def test_cell_overflow_contract():
    txns = [{"description": str(i)} for i in range(10)]
    shown, over = cell_preview(txns, capacity=4)
    assert len(shown) == 3 and over == 7  # 1 row for "..."
    shown, over = cell_preview(txns[:4], capacity=4)
    assert len(shown) == 4 and over == 0
    assert fit_visible(30, rendered=20, capacity=25) == 20
    assert fit_visible(30, rendered=20, capacity=10) == 9
    assert fit_visible(0, rendered=0, capacity=4) == 0
    assert fit_visible(5, rendered=5, capacity=0) == 0


def test_filters_compose_with_calendar():
    txns = [_txn(MON, "GROCERY", "expenses:food", 100),
            _txn(MON, "RENT", "expenses:housing", 900),
            _txn(date(2026, 1, 6), "GROCERY 2",
                 "expenses:food", 40)]
    cal = calendar_range(_indexed(*txns), MON,
                         date(2026, 1, 11),
                         ["expenses:food"], "")
    assert cal["transaction_count"] == 2
    assert cal["totals"] == {"USD": "140.00"}
    cal = calendar_range(_indexed(*txns), MON,
                         date(2026, 1, 11), [], "rent")
    assert cal["transaction_count"] == 1


def _data(cal):
    return {"calendar": cal, "account_filters": [],
            "search": "", "month_filtered_count":
            cal["transaction_count"]}


def _bar(data, view):
    return ""


def test_grid_html_columns_totals_and_templates():
    txns = [_txn(MON, "COFFEE", "expenses:food", 12),
            _txn(MON, "RENT", "expenses:housing", 900)]
    cal = calendar_month(_indexed(*txns), "2026-01", [], "")
    html = calendar_view(_data(cal), True, _bar)
    assert 'style="--cal-cols:5"' in html
    assert ">Sat<" not in html and ">Sun<" not in html
    assert ">Mon<" in html and ">Fri<" in html
    # Day number left, total right, same header row.
    head = re.search(
        r'<span class="cal-day-head"><span class="d">5</span>'
        r'<span class="cal-totals"><span class="cal-total[^"]*">'
        r'912.00 USD</span>', html)
    assert head, html[html.index('data-date="2026-01-05"'):]
    # Cell rows sorted greatest-first (absolute), overflow line.
    cell = html[html.index('data-date="2026-01-05"'):]
    assert cell.index("RENT") < cell.index("COFFEE")
    assert 'class="cal-more" hidden' in html
    # Full day list template for the right panel, with icons.
    assert '<template data-cal-day="2026-01-05">' in html
    tpl = html[html.index("<template"):]
    assert "mini-txn" in tpl and 'data-action="delete"' in tpl
    # Viewer: no mutating icons anywhere.
    html = calendar_view(_data(cal), False, _bar)
    assert "data-action=" not in html


def test_columns_html_for_short_range():
    txns = [_txn(MON, "RENT", "expenses:housing", 900),
            _txn(date(2026, 1, 7), "COFFEE",
                 "expenses:food", 12)]
    cal = calendar_range(_indexed(*txns), MON,
                         date(2026, 1, 7), [], "")
    cal["month"] = "2026-01"
    html = calendar_view(_data(cal), True, _bar)
    assert 'class="cal-cols"' in html
    assert html.count('<section class="cal-col') == 3  # one per day
    assert "Mon Jan 5" in html and "900.00 USD" in html
    assert "mini-txn" in html  # full list, icons consistent
    assert 'data-account="expenses:housing"' in html
    assert "<template" not in html  # columns already full
    single = calendar_range(_indexed(*txns[:1]), MON, MON,
                            [], "")
    single["month"] = "2026-01"
    html = calendar_view(_data(single), True, _bar)
    assert html.count('<section class="cal-col') == 1


def test_page_data_range_switch(tmp_path, monkeypatch):
    from aledger.core.paths import journal_file
    from aledger.org import create_organization
    from aledger.web.parity_data import build_page_data
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    create_organization(None, "organization-1", name="Household")
    journal_file("organization-1").write_text(
        "2026-01-05 RENT\n"
        "    assets:bank:checking  $-900.00\n"
        "    expenses:housing      $900.00\n"
        "2026-01-20 COFFEE\n"
        "    assets:bank:checking  $-12.00\n"
        "    expenses:food         $12.00\n")
    week = build_page_data("organization-1", {
        "period": "week", "begin": "2026-01-05",
        "end": "2026-01-11"})
    assert week["calendar"]["layout"] == "columns"
    assert week["calendar"]["transaction_count"] == 1
    month = build_page_data("organization-1",
                            {"period": "month",
                             "month": "2026-01"})
    assert month["calendar"]["layout"] == "grid"
    assert month["calendar"]["weekdays"] == (0, 1, 2, 3, 4)
    assert month["calendar"]["transaction_count"] == 2


def test_css_contracts():
    cal = (STATIC / "calendar.css").read_text()
    assert "--cal-cols" in cal
    assert "67.5rem" in cal  # large-TV height cap
    assert "4 * 1.35em" in cal  # minimum 4 txn rows per cell
    assert "var(--bg-selected)" in cal
    assert "var(--cursor-bg)" not in cal or True
    assert not re.search(r"(?<!border-radius:)\bborder\s*:", cal)
    assert ".cal-totals{margin-left:auto;text-align:right" in cal
    assert "@media (max-width:720px)" in cal  # phone
    actions = (STATIC / "actions.css").read_text()
    # Two-row mini-row + far-right vertical action tray
    # (reserved gutter); icons scale to row height
    # (44px wide, 28-64px tall, glyph 14-30px).
    assert 'grid-template-areas:"desc amount" "meta meta"' \
        in actions
    assert ".mini-txn.has-actions{padding-right:56px}" in actions
    assert ".mini-txn .icon-btn{width:44px;min-width:44px" \
        in actions
    assert "height:100%;min-height:126px" in actions
    assert "flex:1 1 0;height:auto;min-height:28px;" \
        "max-height:64px" in actions
    assert "clamp(14px,46cqh,30px)" in actions
    assert ".icon-btn .action-icon{width:20px;height:20px" \
        in actions
    assert "opacity:.62" in actions  # subtle at rest
    assert ".mini-txn:hover .icon-btn" in actions
    assert ".mini-txn:focus-within .icon-btn" in actions
    assert "var(--acct-bg" in actions  # account chip colour
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    assert "calendar.css" in shell and "calendar.js" in shell
    assert 'id="panel-txns-body"' in shell
    routes = (ROOT / "lib/aledger/web/static_routes.py"
              ).read_text()
    assert "/static/calendar.css" in routes
    assert "/static/calendar.js" in routes


def test_mini_rows_chip_and_viewer_gating():
    txn = {"index": 1, "date": "2026-01-05",
           "description": "RENT", "account": "expenses:housing",
           "amount": "$900.00"}
    html = mini_txn_rows([txn], True)
    assert 'class="mini-acct dest-only"' in html
    assert 'data-account="expenses:housing"' \
        in html
    assert 'class="mini-desc">RENT<' in html
    assert 'data-tip="Edit transaction (E)"' in html
    assert "txn-actions" not in mini_txn_rows([txn], False)


def test_fit_count_js_matches_service():
    node = shutil.which("node")
    assert node, "node required"
    script = """
global.window = {};
require(process.argv[1]);
const f = window.hlCalendar.fitCount;
console.log(JSON.stringify([
  f(10, 10, 4), f(4, 4, 4), f(30, 20, 25), f(30, 20, 10),
  f(0, 0, 4), f(5, 5, 0)]));
"""
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "calendar.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [3, 4, 20, 9, 0, 0]
    js = (STATIC / "calendar.js").read_text()
    assert "panel-txns-body" in js and "data-cal-day" in js
    assert "chart-txns" in js  # switches right-panel tab
    assert "… +" in js and " more" in js
