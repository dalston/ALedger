"""web.import_page — GET /import page body (coordinator wires
the route + nav entry + static whitelist for import.js/css).

Shell-consistent: renders inside web.shell.render_page. Two
tabs: Upload (default; file/paste/drop, unchanged) and Imports
(pick a CSV already in the org import/ folder; same mapping ->
preview -> confirm/undo flow, source archived to imported/ on
confirm). All strings escaped; account candidates ride in a
JSON script block with < escaped. Viewer (can_write=False)
sees the page read-only: controls disabled, API enforces it.
"""
from __future__ import annotations

import json
from urllib.parse import quote

from .shell import NAV, STATIC_VERSION, esc, render_page

__all__ = ["render_import_page", "render_import_content"]

_FIELDS = (("date", "Date"), ("description", "Description"),
           ("amount", "Amount"), ("debit", "Debit (out)"),
           ("credit", "Credit (in)"), ("balance", "Balance"),
           ("check_number", "Check #"), ("category", "Account"))


def _accounts(data: dict) -> list[str]:
    accounts = data.get("accounts") or []
    cats = [a for a in accounts if isinstance(a, str)
            and not a.startswith(("assets:bank:", "equity:"))
            and a != "assets:bank"]
    for fallback in ("expenses:food:grocery",
                     "expenses:transportation:fuel",
                     "income:salary", "expenses:uncategorized"):
        if fallback not in cats:
            cats.append(fallback)
    return sorted(set(cats))


def render_import_content(data: dict, can_write: bool = False) -> str:
    """Import workflow markup for the shell content section."""
    dis = "" if can_write else " disabled"
    org = esc(data.get("organization", ""))
    org_q = esc(quote(str(data.get("organization", "")), safe=""))
    cats_json = json.dumps(_accounts(data)).replace(
        "<", "\\u003c")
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
<h1>Import bank CSV — auto &amp; manual account assignment</h1>
<p class="import-steps">1 · Add a CSV &nbsp;→&nbsp; 2 · Check the
preview &nbsp;→&nbsp; 3 · Confirm. Nothing is written until you
confirm, and you can undo the import afterwards.</p>
<p class="import-how"><strong>How account assignment works:</strong>
each row gets an account automatically from your
<a href="/rules?organization={org_q}">Rules</a>, past journal
entries, and keywords, with its source and confidence shown.
Rows flagged <em>check me</em> (low confidence or uncategorized)
need your eye: type in the Account box to pick or create an
account (fuzzy search, ↑↓ + Enter, Esc reverts), or press
<em>AI Suggestion</em> and Apply only if you agree.</p>
<p class="import-error" id="import-error" role="alert"
 tabindex="-1"></p>
{viewer}
<div class="import-tabs" role="tablist" aria-label="Import source">
<button type="button" role="tab" id="import-tab-btn-upload"
 aria-selected="true" aria-controls="import-tab-upload">Upload</button>
<button type="button" role="tab" id="import-tab-btn-imports"
 aria-selected="false" aria-controls="import-tab-imports">Imports</button>
</div>
<div id="import-tab-upload" role="tabpanel"
 aria-labelledby="import-tab-btn-upload">
<div class="import-card" id="import-drop">
<label class="import-field"><span>CSV file from your bank (max 5 MB)</span>
<input type="file" id="import-file"
 accept=".csv,.txt,text/csv,text/plain"{dis}></label>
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
<button type="button" id="import-sample-btn"{dis}>
Try a sample CSV</button>
<span id="import-file-name" class="import-hint" role="status"></span>
</div></div></div>
<div id="import-tab-imports" role="tabpanel" hidden
 aria-labelledby="import-tab-btn-imports">
<div class="import-card">
<h2>Files in the Imports folder</h2>
<p class="import-hint">Pick a CSV already in this organization's
<code>import/</code> folder — for example one a bank download or
another tool dropped there. It goes through the same mapping,
preview, and confirm steps as an upload; after a successful
import the file moves to <code>imported/</code> (undo moves it
back).</p>
<div class="import-actions">
<button type="button" id="import-files-refresh"{dis}>Refresh list</button>
<span id="import-files-status" class="import-hint" role="status"></span>
</div>
<div id="import-files-list" role="listbox"
 aria-label="Files in the import folder"></div>
<p class="import-empty-files" id="import-files-empty" hidden>
No CSV files in the <code>import/</code> folder yet. Files get
there when you or another tool copy a bank CSV into the
organization's <code>import/</code> directory on disk, or use the
Upload tab instead.</p>
</div></div>
<div class="import-card" id="import-mapping" hidden>
<h2>Column mapping</h2>
<p class="import-hint" id="import-mapping-note"></p>
<div class="import-mapping-grid">{mapping_selects}
<label class="import-field"><span>Date format (blank = auto)</span>
<input type="text" id="import-date-format" placeholder="%m/%d/%Y"
 autocomplete="off" maxlength="32"{dis}></label></div>
<p class="import-note" id="import-mapping-dirty" hidden>
Mapping changed — press <em>Re-preview with this mapping</em>
before confirming, so the rows you checked are the rows written.
Your account edits are kept.</p>
<div class="import-actions">
<button type="button" id="import-remap-btn"{dis}>
Re-preview with this mapping</button></div></div>
<div class="import-card" id="import-preview" hidden>
<h2>Preview — check accounts, then confirm</h2>
<p class="import-summary" id="import-counts" role="status"
 aria-live="polite"></p>
<label class="import-check">
<input type="checkbox" id="import-attention-only"{dis}>
<span>Show only rows needing attention (low confidence or
uncategorized)</span></label>
<div class="table-wrap import-table-wrap"><table class="import-table">
<thead><tr><th class="check-col import-check-col" data-no-resize="1" data-fixed-width="30"><input type="checkbox" class="select-all-check" id="import-select-all" aria-label="Select all visible import rows" title="Select all visible import rows (include)"{dis}><span class="import-select-all-label">Select all visible</span></th><th>Date</th><th>Description</th>
<th class="num">Amount</th><th>Account (type to change)</th>
<th>Source</th><th>AI</th></tr></thead>
<tbody id="import-rows"></tbody></table></div>
<label class="import-check">
<input type="checkbox" id="import-learn"{dis}>
<span>Learn rules from the accounts I confirm (off by default;
only with this ticked will ALedger save merchant rules)</span></label>
<div class="import-actions">
<button type="button" class="btn-primary" id="import-confirm-btn"{dis}>
Confirm import</button>
<button type="button" id="import-conflicts-btn" hidden{dis}>
Resolve duplicate conflicts</button>
<button type="button" id="import-ai-all-btn"{dis}
 title="Ask AI for every included row, determined individually (proposal per row; click again to cancel)">✦ AI suggestions for included rows</button>
<button type="button" id="import-start-over">Start over</button>
</div></div>
<div class="import-card" id="import-result" hidden aria-live="polite">
<h2>Done</h2>
<p class="import-summary" id="import-result-text"></p>
<div class="import-actions">
<button type="button" id="import-undo-btn"{dis}>Undo this import</button>
<a href="/transactions?organization={org_q}">View transactions</a>
<a href="/import?organization={org_q}">Import another CSV</a>
</div></div>
<div class="import-empty" id="import-empty">
<p><strong>New here?</strong> Download a CSV statement from your
bank, add it above, and press <em>Preview import</em> — or press
<em>Try a sample CSV</em> to see the whole flow safely. You will
see every row with its suggested account before anything is
saved; exact duplicates already in your journal are marked
and skipped, and near-duplicates that differ in any field
open a chooser — keep existing, replace, modify values, or
add as new — before anything is written.</p>
</div>
<dialog class="import-conflict-dialog" id="import-conflict-dialog"
 aria-labelledby="import-conflict-title">
<div class="import-conflict-head">
<h2 id="import-conflict-title">Duplicate conflicts</h2>
<p class="import-conflict-progress" id="import-conflict-progress"
 role="status" aria-live="polite"></p>
<p class="import-conflict-help">Exact duplicates were skipped
automatically. These rows nearly match a transaction already
in your journal but differ — choose for each card. Nothing is
written until you confirm the import.</p>
<div class="import-conflict-applyall">
<button type="button" id="import-conflict-all-existing">
Use existing for all remaining</button>
<button type="button" id="import-conflict-all-replace">
Use new (replace) for all remaining</button>
</div></div>
<div class="import-conflict-cards" id="import-conflict-cards"></div>
<div class="import-conflict-foot">
<p class="import-conflict-keys">Keys: 1–4 choose · j/k or ↑/↓
card · h/l or Tab option · gg/G first/last · PgUp/PgDn or
Ctrl+U/D page · Home/End · Enter apply · Esc cancel</p>
<p class="import-conflict-summary" id="import-conflict-summary"
 role="status" aria-live="polite"></p>
<div class="import-actions">
<button type="button" id="import-conflict-cancel">
Cancel — write nothing</button>
<button type="button" class="btn-primary"
 id="import-conflict-confirm" disabled>
Confirm import with these choices</button>
</div></div>
</dialog>
<script type="application/json" id="import-accounts">{cats_json}</script>
<script src="/static/import-conflict-render.js?v={STATIC_VERSION}"></script>
<script src="/static/import-conflicts.js?v={STATIC_VERSION}"></script>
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
