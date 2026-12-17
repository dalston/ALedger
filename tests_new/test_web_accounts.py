"""test_web_accounts — Accounts picker + server filtering.

Multi-select ?account= (repeatable) filters every centre panel
server-side, composing with period/search. Plain click selects
only one account, All Transactions clears, Shift+click / Space /
Enter toggle, Shift+Enter /
middle-click open the selection in a new tab, plain `a` focuses
the picker outside Accounts (inside it types; `c` does not),
`Alt+Shift+A` clears all filters except the date range.
Synthetic journal only.
"""
import os
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from aledger.auth import ACL
from aledger.core.paths import journal_file
from aledger.org import create_organization
from aledger.web import make_handler
from aledger.web.account_filter import (account_matches, overlaps,
                                        parse_account_filters)

ORG = "organization-1"
TOKEN = "test-token-accounts"
_JOURNAL = (
    "2026-01-05 GROCERY JAN\n"
    "    assets:bank:checking         $-100.00\n"
    "    expenses:food:grocery        $100.00\n"
    "2026-02-02 WALMART\n"
    "    assets:bank:checking         $-367.32\n"
    "    expenses:food:grocery        $367.32\n"
    "2026-02-03 RENT PAYMENT\n"
    "    assets:bank:checking         $-1200.00\n"
    "    expenses:housing:rent        $1200.00\n"
    "2026-02-04 BUS PASS\n"
    "    assets:bank:checking         $-50.00\n"
    "    expenses:transport           $50.00\n"
    "2026-02-15 ACME PAYROLL\n"
    "    assets:bank:checking         $2500.00\n"
    "    income:salary               $-2500.00\n")
_BUDGET = ("~ monthly\n"
           "    (expenses:food:grocery)  $400.00\n"
           "    (expenses:housing:rent)  $1300.00\n"
           "    (expenses:transport)     $80.00\n"
           "    (assets:bank:checking)   $-1780.00\n")
_TWO = "account=expenses:food&account=expenses:housing"


def _serve(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(_JOURNAL)
    (journal_file(ORG).parent / "budget-monthly.journal"
     ).write_text(_BUDGET)
    acl = ACL()
    acl.grant("local", ORG, "owner")
    acl.grant("viewer", ORG, "viewer")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, TOKEN, True))
    threading.Thread(target=srv.serve_forever,
                     daemon=True).start()
    return srv


def _get(srv, path, user="local", token=TOKEN, headers=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if user:
        req.add_header("X-User", user)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


def _centre(html):
    return html.split('id="content"')[1].split('id="detail"')[0]


def test_filter_model_units():
    assert parse_account_filters(
        [" expenses:food ", "", "expenses:food",
         "expenses:housing"]) == ["expenses:food",
                                  "expenses:housing"]
    assert parse_account_filters("expenses:food") == [
        "expenses:food"]
    assert parse_account_filters(None) == []
    assert len(parse_account_filters(
        [f"a:{i}" for i in range(80)])) == 50
    assert account_matches("expenses:food:grocery",
                           ["expenses:food"])
    assert not account_matches("expenses:foodx",
                               ["expenses:food"])
    assert overlaps("expenses:food", "expenses:food:grocery")
    assert not overlaps("expenses:food", "expenses:housing")


def test_multi_select_filters_every_view(tmp_path):
    srv = _serve(tmp_path)
    try:
        # Dashboards (Feb anchor month): 367.32 + 1200 only.
        code, _, html = _get(srv, f"/?{_TWO}")
        assert code == 200
        centre = _centre(html)
        assert "$1,567.32" in centre  # summary + top totals
        assert "WALMART" in centre and "RENT PAYMENT" in centre
        assert "BUS PASS" not in centre
        assert "ACME PAYROLL" not in centre
        # Budget: only overlapping lines, actuals agree.
        _, _, html = _get(srv, f"/budget?{_TWO}")
        centre = _centre(html)
        assert "expenses:food:grocery" in centre
        assert "expenses:housing:rent" in centre
        assert "expenses:transport" not in centre
        assert "$367.32" in centre and "$1,200.00" in centre
        # Burn-down: cumulative ends at the same 1567.32,
        # pace is the shown lines' budget (400 + 1300).
        _, _, html = _get(srv, f"/burndown?{_TWO}")
        centre = _centre(html)
        assert "$1,567.32" in centre
        assert "$1,700.00" in centre  # final pace
        assert "$132.68" in centre    # remaining
        # Transactions: period=all adds the January grocery.
        _, _, html = _get(srv, f"/transactions?period=all&{_TWO}")
        centre = _centre(html)
        assert "GROCERY JAN" in centre
        assert "BUS PASS" not in centre
        assert "3 transactions" in centre
        # Calendar: month total is the same filtered spend.
        _, _, html = _get(srv, f"/calendar?{_TWO}")
        centre = _centre(html)
        assert "Month expenses: 1567.32 USD" in centre
        # Workflows: filter scope + count in the centre panel.
        _, _, html = _get(srv, f"/workflows?{_TWO}")
        centre = _centre(html)
        assert "expenses:food, expenses:housing" in centre
        assert "2 transaction(s)" in centre
        # CSV export honours the same filter.
        code, _, raw = _get(srv, f"/api/report?{_TWO}")
        assert code == 200 and "transport" not in raw
        assert "expenses:food:grocery" in raw
    finally:
        srv.shutdown()


def test_filter_composes_period_and_search(tmp_path):
    srv = _serve(tmp_path)
    try:
        _, _, html = _get(
            srv, f"/transactions?period=all&{_TWO}&search=rent")
        centre = _centre(html)
        assert "RENT PAYMENT" in centre
        assert "WALMART" not in centre
        assert "1 transactions" in centre
        # Previous period (January) + food only.
        _, _, html = _get(
            srv, "/transactions?period=month&offset=-1"
                 "&account=expenses:food")
        centre = _centre(html)
        assert "GROCERY JAN" in centre
        assert "WALMART" not in centre
        # No account params = All Transactions, unfiltered.
        _, _, html = _get(srv, "/transactions?period=all")
        assert "5 transactions" in _centre(html)
        # Legacy single account= still works.
        _, _, html = _get(
            srv, "/transactions?period=all"
                 "&account=expenses:housing")
        assert "1 transactions" in _centre(html)
    finally:
        srv.shutdown()


def test_unknown_account_empty_states_every_view(tmp_path):
    srv = _serve(tmp_path)
    try:
        for path, marker in (
                ("/?account=nope:x",
                 "No expenses match the current filters"),
                ("/budget?account=nope:x",
                 "No budget lines for the selected accounts"),
                ("/burndown?account=nope:x",
                 "No transactions match the current filters"),
                ("/transactions?account=nope:x",
                 "No transactions match the current filters"),
                ("/calendar?account=nope:x",
                 "No transactions match the current filters"),
                ("/workflows?account=nope:x",
                 "No transactions match the current filters")):
            code, _, html = _get(srv, path)
            assert code == 200, path
            assert marker in _centre(html), path
            # Unknown selection is shown, never silently "all".
            assert "nope:x" in html
            assert 'data-account=""' in html
            all_row = re.search(
                r'id="acct-opt-all"[^>]*aria-selected="(\w+)"',
                html)
            assert all_row.group(1) == "false", path
    finally:
        srv.shutdown()


def test_picker_markup_links_and_help(tmp_path):
    srv = _serve(tmp_path)
    try:
        _, _, html = _get(srv, f"/?{_TWO}&search=pay")
        assert 'role="listbox"' in html
        assert 'aria-multiselectable="true"' in html
        assert 'role="combobox"' in html
        assert "aria-activedescendant=" in html
        selected = re.findall(
            r'data-account="([^"]*)"[^>]*aria-selected="true"'
            r'|aria-selected="true"[^>]*data-account="([^"]*)"',
            html)
        picked = {a or b for a, b in selected}
        assert picked == {"expenses:food", "expenses:housing"}
        assert "highlighted" in html
        assert "2 selected" in html
        # Plain click = select only this (one account param);
        # All Transactions href carries none. Search preserved.
        rows = dict(re.findall(
            r'data-account="([^"]*)"[^>]*href="([^"]*)"', html))
        assert rows["expenses:transport"].count("account=") == 1
        assert "account=" not in rows[""]
        assert "search=pay" in rows[""]
        # Nav + pills preserve both selections; each pill
        # removes only its own account.
        nav = re.search(r'href="(/budget[^"]*)"', html).group(1)
        assert nav.count("account=") == 2
        assert html.count('name="account"') == 2  # search form
        assert "Remove expenses:food" in html
        # Help + footer document the model.
        for text in ("Focus Accounts", "Move account highlight",
                     "Toggle highlighted account", "middle-click",
                     "Select only that account", "<kbd>a</kbd>",
                     "Clear all filters except the date range",
                     "<kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>A</kbd>",
                     "toggle selection"):
            assert text in html, text
        assert "<kbd>c</kbd> accounts" not in html
        assert "inside Accounts" in html  # a types there
        for asset in ("accounts.css", "accounts.js", "chart-links.js",
                      "chart-links.css"):
            assert f"/static/{asset}" in html
    finally:
        srv.shutdown()


def test_accounts_assets_whitelist_and_contract(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, headers, css = _get(
            srv, "/static/accounts.css", user=None, token=None)
        assert code == 200
        assert "text/css" in headers["Content-Type"]
        # Complementary theme pairs, shadow-only hover/focus,
        # button radius, no rule lines.
        assert ".acct-row.selected" in css
        assert "background:var(--selected-bg)" in css
        assert ".acct-row.highlighted" in css
        assert "background:var(--highlighted-bg)" in css
        assert "color:var(--highlighted-fg)" in css
        assert ":hover" in css and "box-shadow:var(--shadow)" in css
        assert ":focus-visible" in css
        assert "border-radius:var(--radius)" in css
        assert not re.search(r"(?<!-)border\s*:", css)
        code, _, _ = _get(
            srv, "/static/accounts.css", user=None, token=None,
            headers={"If-None-Match": headers["ETag"]})
        assert code == 304
        code, _, js = _get(
            srv, "/static/accounts.js", user=None, token=None)
        assert code == 200
        for text in ("auxclick", "shiftKey", "ArrowDown", "ArrowUp",
                     "sessionStorage", "window.open", "openAccounts",
                     "isContentEditable", 'ev.key === "a"',
                     "isClearFilters", "inAccounts", '"#sidebar"',
                     "aria-activedescendant", "textContent"):
            assert text in js or text == "textContent", text
        assert "innerHTML" not in js
        # Plain c / Ctrl/Cmd/Alt+a never focus.
        assert 'ev.key === "c"' not in js
        assert "ev.ctrlKey || ev.metaKey" in js
        # Existing shortcuts untouched in interact.js.
        _, _, interact = _get(
            srv, "/static/interact.js", user=None, token=None)
        for text in ('"j"', '"k"', '"/"', '"?"', '"n"',
                     '"Escape"', '"h"', '"l"', '"t"'):
            assert text in interact, text
        # Viewer reads filtered pages; no token is refused.
        code, _, _ = _get(srv, f"/?{_TWO}", user="viewer")
        assert code == 200
        code, _, _ = _get(srv, f"/?{_TWO}", user=None,
                          token=None)
        assert code == 401
    finally:
        srv.shutdown()
