"""Assign full-width list — Dec 29 duplicate-card removal.

David: the left section duplicated the selected
transaction already in the list; remove it and let the
transaction list expand across the entire center panel.
Left Accounts picker sidebar and the floating search +
assignment bar stay; every queue behaviour is preserved
anchored to the highlighted row.
"""
import pathlib

from aledger.web.assign_view import render_assign_content

STATIC = (pathlib.Path(__file__).parent.parent
          / "lib/aledger/web/static")
QUEUE = [{
    "index": 0, "date": "2026-01-02",
    "description": "WALMART SUPERCENTER", "amount": "$367.32",
    "from_account": "assets:bank:checking",
    "account": "expenses:uncategorized", "tags": ["tmp-trip"],
    "suggestion": "expenses:food:grocery",
    "source": "rules", "confidence": 0.9},
    {"index": 1, "date": "2026-01-03",
     "description": "NETFLIX", "amount": "$15.49",
     "from_account": "liabilities:visa",
     "account": "expenses:uncategorized", "tags": [],
     "suggestion": "expenses:subscriptions",
     "source": "keyword", "confidence": 0.7}]


def _html(queue=QUEUE, can_write=True):
    return render_assign_content({
        "organization": "organization-1", "period": "month",
        "search": "", "accounts": ["expenses:food:grocery"],
        "assign_queue": queue, "assign_total": len(queue)},
        can_write=can_write)


def test_no_duplicate_card_list_is_only_section():
    html = _html()
    for gone in ('id="assign-card"', "assign-card",
                 "assign-layout", "assign-queue",
                 'id="assign-mode"', "list-only",
                 'id="assign-desc"', 'id="assign-current"'):
        assert gone not in html, gone
    # Floating search + assignment bar, then full list.
    assert (html.index('class="floating-stack assign-stack"')
            < html.index('class="assign-bar"')
            < html.index('class="assign-list-wrap"')
            < html.index('id="assign-list"'))
    assert html.count('<li class="assign-row') == 2
    assert 'class="assign-row cursor"' in html
    # From account (was only on the card) now in the row.
    assert 'class="assign-row-from"' in html
    assert "assets:bank:checking" in html
    assert "liabilities:visa" in html
    # Top-bar suggestion/progress preserved.
    assert "Suggested: expenses:food:grocery" in html
    assert "1 of 2" in html and "2 remaining" in html


def test_empty_queue_full_width_graceful():
    html = _html(queue=[])
    assert "Queue clear" in html
    assert 'class="empty assign-empty"' in html
    assert "0 of 0" in html


def test_full_width_css_contract():
    css = (STATIC / "assign.css").read_text()
    assert ".assign-list-wrap{width:100%;max-width:100%" in css
    assert "grid-template-columns:24px 7.5rem" in css
    assert "minmax(180px,2fr)" in css  # description shares width
    assert ".assign-row .num{text-align:right" in css
    for gone in ("assign-card", "assign-layout",
                 "assign-queue", "list-only", "5fr) 7fr"):
        assert gone not in css, gone
    # Phone: date/from drop, list still full width, no
    # page-level horizontal scroll (view clips x).
    assert ".assign-row-date,.assign-row-from{display:none}" in css
    assert ".assign-view{max-width:100%;overflow-x:hidden}" in css


def test_js_current_row_wiring_no_card():
    js = (STATIC / "assign.js").read_text()
    for gone in ("assign-card", "assign-mode", "list-only",
                 "renderCard"):
        assert gone not in js, gone
    # Preserved behaviours anchored to highlighted row.
    for needle in ("function renderCurrent()",
                   "scrollIntoView",  # proposal/cursor scroll
                   'startTyping(k)', '"expenses:" + ch',
                   "revertField(f)", "aiSuggest()",
                   "hlAiAssign.run(indexes",
                   "openAssignNote(current())",
                   "selectTagged", "assign-select-all",
                   "Queue clear"):
        assert needle in js, needle
