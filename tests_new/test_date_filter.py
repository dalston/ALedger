"""test_date_filter — period-bar date range filter.

Range shown once; click / Tab / Alt+T turns it into an
editable field; fuzzy text round-trips to the shared
core.fuzzy_dates parser (no JS mirror). Fixed today for the
parser table: Thursday 2026-12-17 (week Mon 14th..Sun 20th).
Synthetic journal only; JS asserted via node predicates +
static contract (no browser here).
"""
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from aledger.core.fuzzy_dates import (parse_fuzzy_date,
                                      parse_fuzzy_range,
                                      parse_fuzzy_range_text)
from aledger.core.paths import journal_file
from aledger.org import create_organization
from aledger.web.date_range import range_label, resolve_date_range
from aledger.web.parity_data import build_page_data
from aledger.web.shell import _period_bar, page_qs
from aledger.web.static_routes import STATIC_FILES

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
TODAY = date(2026, 12, 17)  # Thursday
D = date

# --- fuzzy parser table: phrase -> inclusive range ----------

@pytest.mark.parametrize("text,expected", [
    ("today", (D(2026, 12, 17), D(2026, 12, 17))),
    ("yesterday", (D(2026, 12, 16), D(2026, 12, 16))),
    ("tomorrow", (D(2026, 12, 18), D(2026, 12, 18))),
    ("this week", (D(2026, 12, 14), D(2026, 12, 20))),
    ("last week", (D(2026, 12, 7), D(2026, 12, 13))),
    ("next week", (D(2026, 12, 21), D(2026, 12, 27))),
    ("wtd", (D(2026, 12, 14), TODAY)),
    ("WTD", (D(2026, 12, 14), TODAY)),
    ("last two weeks", (D(2026, 12, 4), TODAY)),  # rolling 14d
    ("last 2 weeks", (D(2026, 12, 4), TODAY)),
    ("last 30 days", (D(2026, 11, 18), TODAY)),
    ("last 7 days", (D(2026, 12, 11), TODAY)),
    ("past three days", (D(2026, 12, 15), TODAY)),
    ("this month", (D(2026, 12, 1), D(2026, 12, 31))),
    ("last month", (D(2026, 11, 1), D(2026, 11, 30))),
    ("previous month", (D(2026, 11, 1), D(2026, 11, 30))),
    ("next month", (D(2027, 1, 1), D(2027, 1, 31))),
    ("mtd", (D(2026, 12, 1), TODAY)),
    ("MTD", (D(2026, 12, 1), TODAY)),
    ("this quarter", (D(2026, 10, 1), D(2026, 12, 31))),
    ("last quarter", (D(2026, 7, 1), D(2026, 9, 30))),
    ("qtd", (D(2026, 10, 1), TODAY)),
    ("this year", (D(2026, 1, 1), D(2026, 12, 31))),
    ("last year", (D(2025, 1, 1), D(2025, 12, 31))),
    ("ytd", (D(2026, 1, 1), TODAY)),
    ("YTD", (D(2026, 1, 1), TODAY)),
    ("last 3 months", (D(2026, 9, 1), D(2026, 11, 30))),
    ("last 6 months", (D(2026, 6, 1), D(2026, 11, 30))),
    ("last 2 quarters", (D(2026, 4, 1), D(2026, 9, 30))),
    ("last 2 years", (D(2024, 1, 1), D(2025, 12, 31))),
    ("2026-01-15", (D(2026, 1, 15), D(2026, 1, 15))),
    ("2026-01", (D(2026, 1, 1), D(2026, 1, 31))),
    ("2026", (D(2026, 1, 1), D(2026, 12, 31))),
    ("jan", (D(2026, 1, 1), D(2026, 1, 31))),
    ("January 2025", (D(2025, 1, 1), D(2025, 1, 31))),
    ("2026-Q4", (D(2026, 10, 1), D(2026, 12, 31))),
    ("Q1 2026", (D(2026, 1, 1), D(2026, 3, 31))),
    ("all", (None, None)),
    ("All Time", (None, None)),
    ("2026-01-01 to 2026-01-31", (D(2026, 1, 1), D(2026, 1, 31))),
    ("2026-01..2026-06", (D(2026, 1, 1), D(2026, 6, 30))),
    ("2026-01-01..2026-01-31", (D(2026, 1, 1), D(2026, 1, 31))),
    ("2026-12-01 – 2026-12-31", (D(2026, 12, 1), D(2026, 12, 31))),
    ("2026-01-01 - 2026-01-31", (D(2026, 1, 1), D(2026, 1, 31))),
    ("last month to today", (D(2026, 11, 1), TODAY)),
    ("jan to mar", (D(2026, 1, 1), D(2026, 3, 31))),
    ("  LAST   Two   Weeks ", (D(2026, 12, 4), TODAY)),
    ("  YtD  ", (D(2026, 1, 1), TODAY)),
])
def test_fuzzy_range_text_table(text, expected):
    assert parse_fuzzy_range_text(text, today=TODAY) == expected


@pytest.mark.parametrize("text", [
    "banana", "", "   ", "2026-13-01", "2026-02-30",
    "2026-06 to 2026-01", "last 0 days", "last banana weeks",
    "next fortnight", "all to today", "2026-01-01 to banana",
])
def test_fuzzy_range_text_rejects(text):
    with pytest.raises(ValueError):
        parse_fuzzy_range_text(text, today=TODAY)


def test_fuzzy_legacy_entry_points_unchanged():
    assert parse_fuzzy_date("last 3 months", today=TODAY) == \
        D(2026, 9, 1)
    assert parse_fuzzy_range("2026-01", "2026-06",
                             today=TODAY) == (D(2026, 1, 1),
                                              D(2026, 6, 30))
    with pytest.raises(ValueError):
        parse_fuzzy_date("all", today=TODAY)  # no single start


# --- resolve_date_range: valid / invalid / explicit ---------

FALLBACK = (D(2026, 12, 1), D(2026, 12, 31))  # month preset


def test_resolve_valid_range_wins_and_propagates_effective():
    r = resolve_date_range(
        {"range": "last month", "begin": "2026-12-01",
         "end": "2026-12-31"}, FALLBACK, today=TODAY)
    assert (r["begin"], r["end"]) == (D(2026, 11, 1), D(2026, 11, 30))
    assert r["begin_input"] == "2026-11-01"  # links freeze this
    assert r["end_input"] == "2026-11-30"
    assert r["range_custom"] and r["range_error"] == ""
    assert r["period_label"] == "2026-11-01 – 2026-11-30"


def test_resolve_invalid_keeps_previous_and_reports():
    r = resolve_date_range(
        {"range": "banana", "begin": "2026-11-01",
         "end": "2026-11-30"}, FALLBACK, today=TODAY)
    assert (r["begin"], r["end"]) == (D(2026, 11, 1), D(2026, 11, 30))
    assert "banana" in r["range_error"]
    assert "previous range kept" in r["range_error"]
    assert r["range_input"] == "banana"  # field reopens with it


def test_resolve_invalid_without_previous_keeps_preset():
    r = resolve_date_range({"range": "banana"}, FALLBACK,
                           today=TODAY)
    assert (r["begin"], r["end"]) == FALLBACK
    assert r["range_error"] and not r["range_custom"]


def test_resolve_explicit_and_all_and_label_once():
    r = resolve_date_range({"begin": "2026-01-15"}, FALLBACK,
                           today=TODAY)
    assert (r["begin"], r["end"]) == (D(2026, 1, 15), None)
    assert r["period_label"] == "from 2026-01-15"
    r = resolve_date_range({"range": "all"}, FALLBACK, today=TODAY)
    assert (r["begin"], r["end"]) == (None, None)
    assert r["period_label"] == "All Time" and r["range_custom"]
    assert range_label(TODAY, TODAY) == "2026-12-17"  # once
    assert range_label(None, TODAY) == "until 2026-12-17"


# --- build_page_data integration + filter composition -------

ORG = "organization-1"
_JOURNAL = (
    "2026-01-02 WALMART\n"
    "    assets:bank:checking         $-10.00\n"
    "    expenses:uncategorized       $10.00\n"
    "2026-01-20 CAFE\n"
    "    assets:bank:checking         $-5.00\n"
    "    expenses:food:cafe           $5.00\n"
    "2026-02-01 WALMART\n"
    "    assets:bank:checking         $-7.00\n"
    "    expenses:uncategorized       $7.00\n")


def _org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(_JOURNAL)
    return ORG


def test_page_data_range_applies_and_composes(tmp_path, monkeypatch):
    _org(tmp_path, monkeypatch)
    data = build_page_data(ORG, {"range": "2026-01"})
    assert (data["begin"], data["end"]) == ("2026-01-01",
                                            "2026-01-31")
    assert data["txn_total"] == 2 and data["range_custom"]
    assert "begin=2026-01-01" in page_qs(data)  # nav keeps it
    # Account + search + uncategorized compose with the range.
    data = build_page_data(ORG, {
        "range": "2026-01", "account": ["expenses:uncategorized"],
        "search": "walmart", "uncategorized": "1"})
    assert data["txn_total"] == 1
    assert data["page_transactions"][0]["date"] == "2026-01-02"


def test_page_data_invalid_range_keeps_previous(tmp_path,
                                                monkeypatch):
    _org(tmp_path, monkeypatch)
    data = build_page_data(ORG, {
        "range": "banana", "begin": "2026-01-01",
        "end": "2026-01-31"})
    assert (data["begin"], data["end"]) == ("2026-01-01",
                                            "2026-01-31")
    assert data["txn_total"] == 2
    assert "previous range kept" in data["range_error"]


def test_page_data_range_all_pins_period_all(tmp_path, monkeypatch):
    _org(tmp_path, monkeypatch)
    data = build_page_data(ORG, {"period": "month",
                                 "range": "all"})
    assert data["period"] == "all" and data["txn_total"] == 3
    assert "period=all" in page_qs(data)


# --- period-bar markup: range once, editable contract -------

DATA = {"organization": "org", "period": "month", "offset": 0,
        "begin": "2026-12-01", "end": "2026-12-31",
        "begin_input": "", "end_input": "", "month_input": "",
        "period_label": "2026-12-01 – 2026-12-31",
        "search": "rent", "sort": "description",
        "account_filters": ["expenses:housing"],
        "account_filter": "expenses:housing"}


def test_period_bar_range_once_no_begin_end_inputs():
    bar = _period_bar(DATA, "transactions", can_write=True)
    # One visible range button; the old begin/end text inputs
    # and their duplicate range display are gone.
    assert bar.count('id="tp-range"') == 1
    assert "tp-date-input" not in bar
    assert 'name="range"' in bar and 'id="tp-range-input"' in bar
    assert bar.count("2026-12-01 – 2026-12-31") == 3  # button
    # text + aria-label + hidden-field prefill, shown once.
    # Presets remain; preset name is not a second range.
    for p in ("day", "week", "month", "quarter", "year", "all"):
        assert f'data-period="{p}"' in bar
    assert ">month</button>" in bar
    # Previous range + filters ride along hidden for apply.
    assert 'name="begin" value="2026-12-01"' in bar
    assert 'name="end" value="2026-12-31"' in bar
    # search/account sync from the live URL in date-range.js,
    # never stale server copies in the bar.
    assert 'name="search"' not in bar
    assert 'name="account"' not in bar
    assert 'aria-keyshortcuts="Alt+T"' in bar
    assert not re.search(r"Alt\+D(?![A-Za-z])", bar)  # no alias


def test_period_bar_custom_label_and_error_state():
    data = dict(DATA, range_custom=True, range_input="banana",
                range_error="Could not read date range 'banana'.")
    bar = _period_bar(data, "dashboards", can_write=False)
    assert ">custom</button>" in bar
    assert 'value="banana"' in bar  # prefill = typed text
    assert 'role="alert"' in bar and "banana" in bar
    assert 'aria-invalid="true"' in bar


# --- shortcut predicate (node) + JS/CSS contract ------------

def test_alt_t_predicate_via_node():
    node = shutil.which("node")
    assert node, "node required for predicate tests"
    script = """
global.window = {};
require(process.argv[1]);
const k = window.hlKeys;
const ev = o => Object.assign({altKey:false, shiftKey:false,
  ctrlKey:false, metaKey:false, key:"", code:""}, o);
const out = {
  altT: k.isDateRangeKey(ev({altKey:true, key:"t", code:"KeyT"})),
  altTCodeOnly: k.isDateRangeKey(ev({altKey:true, key:"†",
    code:"KeyT"})),  // macOS Option+T glyph
  plainT: k.isDateRangeKey(ev({key:"t", code:"KeyT"})),
  shiftT: k.isDateRangeKey(ev({shiftKey:true, key:"T",
    code:"KeyT"})),
  altShiftT: k.isDateRangeKey(ev({altKey:true, shiftKey:true,
    key:"T", code:"KeyT"})),  // send-transactions, not range
  ctrlT: k.isDateRangeKey(ev({ctrlKey:true, key:"t",
    code:"KeyT"})),
  altD: k.isDateRangeKey(ev({altKey:true, key:"d", code:"KeyD"})),
  altA: k.isDateRangeKey(ev({altKey:true, key:"a", code:"KeyA"})),
  tagStill: k.txnActionKey(ev({key:"t", code:"KeyT"})),
  altTNotTag: k.txnActionKey(ev({altKey:true, key:"t",
    code:"KeyT"})),
  clearStill: k.isClearFilters(ev({altKey:true, shiftKey:true,
    key:"A", code:"KeyA"})),
};
console.log(JSON.stringify(out));
"""
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "keys.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "altT": True, "altTCodeOnly": True, "plainT": False,
        "shiftT": False, "altShiftT": False, "ctrlT": False,
        "altD": False, "altA": False, "tagStill": "tag",
        "altTNotTag": None, "clearStill": True}


def test_date_range_js_css_contract():
    js = (STATIC / "date-range.js").read_text()
    for marker in ("isDateRangeKey", '"Escape"', "cancel",
                   "focusout", "syncHidden", "hlDateRange",
                   "error.textContent.trim()) open()"):
        assert marker in js, marker
    # Preset/shift/zoom navigation drops the fuzzy range.
    app = (STATIC / "app.js").read_text()
    assert app.count('q.delete("range")') == 3
    # Alt+Shift+A keeps the range: clear handlers never delete
    # range/begin/end/period.
    for name in ("accounts.js", "uncategorized.js"):
        text = (STATIC / name).read_text()
        assert 'delete("range")' not in text
        assert 'delete("begin")' not in text
    assert "/static/date-range.js" in STATIC_FILES
    assert "/static/date-range.css" in STATIC_FILES
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    assert "/static/date-range.js" in shell
    assert "/static/date-range.css" in shell
    panels = (ROOT / "lib/aledger/web/shell_panels.py").read_text()
    assert "Alt</kbd>+<kbd>T</kbd>" in panels  # help overlay
    assert "Alt</kbd>+<kbd>T</kbd> date range" in shell  # footer
    css = (STATIC / "date-range.css").read_text()
    # Alt+T only: no Alt+D alias left in any surface.
    for text in (js, css, shell, panels,
                 (STATIC / "keys.js").read_text(),
                 (ROOT / "lib/aledger/web/period_bar.py")
                 .read_text()):
        assert not re.search(r"Alt\+D(?![A-Za-z])", text)
        assert "Alt</kbd>+<kbd>D</kbd>" not in text
    assert ".tp-date-group[hidden]{display:none}" in css
    assert "min-height:44px" in css
    for decl in re.findall(r"border(?:-[a-z]+)?:[^;}]+" , css):
        assert decl.startswith(("border:0", "border-radius")), decl
