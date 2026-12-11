"""web.shell_panels — help overlay + Quick Entry panel."""
from __future__ import annotations

import html

__all__ = ["HELP_HTML", "entry_panel"]


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


HELP_HTML = """<div id="help-overlay" role="dialog"
 aria-modal="true" aria-labelledby="help-title"><div class="help-box">
<h2 id="help-title">Keyboard Shortcuts</h2>
<div class="help-section"><h4>Navigation</h4>
<div class="help-row"><span class="help-key"><kbd>j</kbd>/<kbd>↓</kbd>
</span><span>Move down</span></div>
<div class="help-row"><span class="help-key"><kbd>k</kbd>/<kbd>↑</kbd>
</span><span>Move up</span></div>
<div class="help-row"><span class="help-key"><kbd>g</kbd>/<kbd>G</kbd>
</span><span>First / last item</span></div>
<div class="help-row"><span class="help-key"><kbd>Enter</kbd></span>
<span>Select / expand</span></div></div>
<div class="help-section"><h4>Search &amp; Filter</h4>
<div class="help-row"><span class="help-key"><kbd>/</kbd></span>
<span>Focus search box</span></div>
<div class="help-row"><span class="help-key"><kbd>Esc</kbd></span>
<span>Clear search / close overlay</span></div></div>
<div class="help-section"><h4>Views</h4>
<div class="help-row"><span class="help-key"><kbd>1</kbd>–<kbd>6</kbd>
</span><span>Dashboards / Budget / Burn-down / Transactions /
Calendar / Workflows</span></div>
<div class="help-row"><span class="help-key"><kbd>n</kbd></span>
<span>Quick Entry</span></div>
<div class="help-row"><span class="help-key"><kbd>?</kbd></span>
<span>Toggle this help</span></div></div>
<div class="help-section"><h4>Calendar &amp; Period</h4>
<div class="help-row"><span class="help-key"><kbd>h</kbd>/<kbd>l</kbd>
</span><span>Previous / next month</span></div>
<div class="help-row"><span class="help-key"><kbd>t</kbd></span>
<span>Go to today</span></div>
<div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>←</kbd>
<kbd>→</kbd></span><span>Previous / next period</span></div>
<div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>↑</kbd>
<kbd>↓</kbd></span><span>Zoom period out / in</span></div></div>
<button id="help-close" type="button">Close (Esc)</button>
</div></div>"""


def entry_panel(data: dict) -> str:
    accounts = "".join(f'<option value="{esc(a)}">'
                       for a in data["accounts"])
    descs = sorted({t["description"]
                    for t in data["all_transactions"]})
    desc_opts = "".join(f'<option value="{esc(d)}">' for d in descs)
    return f"""<aside id="entry-panel" aria-label="Quick Entry">
<div class="head"><h3>Quick Entry</h3>
<button id="entry-close" type="button" aria-label="Close">×</button>
</div>
<div class="receipt-drop">Drop receipt here or browse
<p class="not-migrated">Not yet migrated: receipt upload in web
(use <kbd>aledger receipt</kbd>).</p></div>
<form id="entry-form">
<label class="field"><span>Date</span>
<input id="entry-date" type="date"></label>
<label class="field"><span>Description</span>
<input id="entry-desc" type="text" list="entry-desc-list"
 autocomplete="off" required></label>
<datalist id="entry-desc-list">{desc_opts}</datalist>
<label class="field"><span>Amount</span>
<input id="entry-amount" type="text" inputmode="decimal"
 placeholder="0.00" required></label>
<label class="field"><span>Category</span>
<input id="entry-category" type="text" list="entry-cat-list"
 autocomplete="off" required></label>
<datalist id="entry-cat-list">{accounts}</datalist>
<div id="entry-cat-confidence"></div>
<label class="field"><span>From Account</span>
<input id="entry-from" type="text" list="entry-cat-list"
 autocomplete="off" placeholder="assets:bank:checking"></label>
<label class="field"><span>Note / tag (optional)</span>
<input id="entry-note" type="text"></label>
<div id="entry-errors" class="amount-neg"></div>
<pre id="entry-preview"></pre>
<div class="toolbar">
<button class="btn-primary" type="submit">Save (Ctrl+Enter)</button>
<button id="entry-save-continue" type="button">
Save &amp; Continue</button></div></form></aside>"""


