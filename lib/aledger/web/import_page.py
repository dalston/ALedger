"""web.import_page — GET /import page body (coordinator wires
the route + nav entry + static whitelist for import.js/css).

Shell-consistent: renders inside web.shell.render_page (header,
period bar, sidebar, detail pane untouched). The import assets
are linked from the content so no shell edit is needed for them.
All strings escaped; category candidates ride in a JSON script
block with </ escaped. Viewer (can_write=False) sees the page
read-only: controls disabled, and the API enforces it anyway.
"""
from __future__ import annotations

import json

from .shell import NAV, STATIC_VERSION, esc, render_page

__all__ = ["render_import_page", "render_import_content"]

_FIELDS = (("date", "Date"), ("description", "Description"),
           ("amount", "Amount"), ("debit", "Debit (out)"),
           ("credit", "Credit (in)"), ("balance", "Balance"),
           ("check_number", "Check #"), ("category", "Category"))


def _categories(data: dict) -> list[str]:
    accounts = data.get("accounts") or []
    cats = [a for a in accounts
            if not a.startswith(("assets:bank:", "equity:"))]
    for fallback in ("expenses:food:grocery",
                     "expenses:transportation:fuel",
                     "income:salary", "expenses:uncategorized"):
        if fallback not in cats:
            cats.append(fallback)
    return sorted(cats)


def render_import_content(data: dict, can_write: bool = False) -> str:
    """Import workflow markup for the shell content section."""
    dis = "" if can_write else " disabled"
    org = esc(data.get("organization", ""))
    cats_json = json.dumps(_categories(data)).replace(
        "</", "<\\/")
    mapping_selects = "".join(
        f'<label class="import-field"><span>{label}</span>'
        f'<select data-map-field="{field}"{dis}>'
        f'<option value="">(auto / none)</option></select></label>'
        for field, label in _FIELDS)
    viewer = "" if can_write else (
        '<p class="import-note" role="note">Read-only: your '
        'viewer role can look, but importing needs an editor or '
        'owner. Ask an owner to upgrade your role.</p>')
    return f"""<link rel="stylesheet" href="/static/import.css?v={STATIC_VERSION}">
<section class="import-page" id="import-page" data-organization="{org}"
 data-can-write="{'1' if can_write else '0'}">
<h1>Import bank CSV</h1>
<p class="import-steps">1 · Add a CSV &nbsp;→&nbsp; 2 · Check the
preview &nbsp;→&nbsp; 3 · Confirm. Nothing is written until you
confirm, and you can undo the import afterwards.</p>
{viewer}
<div class="import-card" id="import-drop">
<label class="import-field"><span>CSV file from your bank</span>
<input type="file" id="import-file" accept=".csv,text/csv"{dis}></label>
<p class="import-hint">…or drop the file here, or paste the CSV
below. Any bank works — columns are detected, and the mapping you
confirm is remembered for next time.</p>
<label class="import-field"><span>Paste CSV text</span>
<textarea id="import-paste" rows="6" spellcheck="false"
 placeholder="Date,Description,Amount&#10;2026-01-02,WALMART,-90.41"
{dis}></textarea></label>
<div class="import-actions">
<button type="button" class="btn-primary" id="import-preview-btn"{dis}>
Preview import</button>
<span id="import-file-name" class="import-hint" role="status"></span>
</div></div>
<div class="import-card" id="import-mapping" hidden>
<h2>Column mapping</h2>
<p class="import-hint" id="import-mapping-note"></p>
<div class="import-mapping-grid">{mapping_selects}
<label class="import-field"><span>Date format (blank = auto)</span>
<input type="text" id="import-date-format" placeholder="%m/%d/%Y"
 autocomplete="off"{dis}></label></div>
<div class="import-actions">
<button type="button" id="import-remap-btn"{dis}>
Re-preview with this mapping</button></div></div>
<div class="import-card" id="import-preview" hidden>
<h2>Preview</h2>
<p class="import-summary" id="import-counts" role="status"></p>
<label class="import-check">
<input type="checkbox" id="import-attention-only"{dis}>
<span>Show only rows needing attention (low confidence)</span></label>
<div class="table-wrap import-table-wrap"><table class="import-table">
<thead><tr><th>Include</th><th>Date</th><th>Description</th>
<th class="num">Amount</th><th>Category</th><th>Source</th>
<th>AI</th></tr></thead>
<tbody id="import-rows"></tbody></table></div>
<label class="import-check">
<input type="checkbox" id="import-learn"{dis}>
<span>Learn rules from the categories I confirm (off by default;
only with this ticked will ALedger save merchant rules)</span></label>
<div class="import-actions">
<button type="button" class="btn-primary" id="import-confirm-btn"{dis}>
Confirm import</button>
<button type="button" id="import-start-over">Start over</button>
</div></div>
<div class="import-card" id="import-result" hidden aria-live="polite">
<h2>Done</h2>
<p class="import-summary" id="import-result-text"></p>
<div class="import-actions">
<button type="button" id="import-undo-btn"{dis}>Undo this import</button>
<a href="/transactions?organization={org}">View transactions</a>
</div></div>
<div class="import-empty" id="import-empty">
<p><strong>New here?</strong> Download a CSV statement from your
bank, add it above, and press <em>Preview import</em>. You will see
every row with its suggested category before anything is saved —
duplicates already in your journal are marked and skipped.</p>
</div>
<p class="import-error" id="import-error" role="alert"></p>
<script type="application/json" id="import-categories">{cats_json}</script>
<script src="/static/import.js?v={STATIC_VERSION}" defer></script>
</section>"""


def render_import_page(data: dict, can_write: bool = False) -> str:
    """Full /import page. Until the coordinator adds the Import
    nav entry, falls back to the Transactions highlight so the
    shell period bar still renders (it keys off NAV)."""
    active = "import" if any(k == "import" for k, _l, _p in NAV) \
        else "transactions"
    return render_page(data, active, "Import",
                       render_import_content(data, can_write),
                       can_write)
