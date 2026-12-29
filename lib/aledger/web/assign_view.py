"""web.assign_view — Assign rapid-assign view (shortcut 5).

Server render only; behaviour in static/assign.js +
static/assign.css. Route GET /assign -> render_assign_view
(/accounts redirects); data from services.rapid_assign.
Layout (Dec 29): search row + ONE assignment bar (account/
quick-tag/actions) float together in .floating-stack at
the top; card/list below carry transaction content only.

Signature follows views.py: renderers take (data: dict,
can_write: bool) -> content str; render_page wraps it.
Data contract (all optional except the shell's own keys):
  assign_queue: services.rapid_assign.build_queue items
    [{index, date, description, amount, commodity,
      from_account, to_account, suggestion (account str),
      source, confidence, tags}] (dict-suggestion and
    account/current_account aliases also accepted)
  assign_total: int (defaults to len(queue))
  assign_filter: "uncategorized" (default) | "all" | tag
    (or assign_mode + assign_tag, build_queue's names)
  assign_tag_counts: {tag: n} | [(tag, n)] | [{tag, count}]
  quick_tags: services.rapid_assign.quick_tags [(tag, n)]
    (tmp- first) or [str]
  accounts: [str] (shell datalist; also rendered here)
  search / organization / period: shell keys, reused.
Everything escaped; queue JSON is \\u003c-escaped so a
description can never break out of the script element.
Viewer: read-only notice + every control disabled (the
write routes stay server-enforced regardless).
"""
from __future__ import annotations

import json

from .html import esc
from .shell import page_qs, render_page

__all__ = ["render_assign_content", "render_assign_view", "render_accounts_view"]

def _suggestion(item: dict) -> dict:
    raw = item.get("suggestion") or item.get("suggested") or {}
    if isinstance(raw, str):
        # services.rapid_assign item: suggestion is the
        # account string; source/confidence ride top-level.
        raw = {"suggestion": raw, "source": item.get("source"),
               "confidence": item.get("confidence")}
    return {"account": str(raw.get("suggestion")
                           or raw.get("account") or ""),
            "confidence": raw.get("confidence"),
            "source": str(raw.get("source") or ""),
            "rationale": str(raw.get("rationale") or ""),
            "is_new": bool(raw.get("is_new"))}

def _item(raw: dict) -> dict:
    return {"index": raw.get("index"),
            "date": str(raw.get("date") or ""),
            "description": str(raw.get("description") or ""),
            "amount": (str(raw.get("amount") or "") +
                       (f" {raw['commodity']}" if raw.get("commodity")
                        and str(raw.get("commodity")) not in
                        str(raw.get("amount") or "") else "")).strip(),
            "from_account": str(raw.get("from_account")
                                or raw.get("from") or ""),
            "account": str(raw.get("account")
                           or raw.get("current_account")
                           or raw.get("to_account") or ""),
            "tags": [str(t) for t in raw.get("tags") or []],
            "note": str(raw.get("note") or ""),
            "suggestion": _suggestion(raw)}

def _tag_counts(data: dict) -> list:
    raw = data.get("assign_tag_counts") or {}
    if isinstance(raw, dict):
        pairs = sorted(raw.items(), key=lambda kv: (-kv[1], kv[0]))
        return [(str(t), int(n)) for t, n in pairs]
    out = []
    for r in raw:  # dicts or (tag, count) tuples (quick_tags)
        if isinstance(r, (list, tuple)) and len(r) == 2:
            out.append((str(r[0]), int(r[1])))
        elif isinstance(r, dict) and r.get("tag"):
            out.append((str(r["tag"]), int(r.get("count") or 0)))
    return out

def _quick_tags(data: dict) -> list:
    out = []
    for r in data.get("quick_tags") or []:
        tag = (r if isinstance(r, str) else
               r[0] if isinstance(r, (list, tuple)) and r
               else r.get("tag"))
        if tag and str(tag) not in out:
            out.append(str(tag))
    for tag, _n in _tag_counts(data):
        if tag.startswith("tmp-") and tag not in out:
            out.append(tag)
    return out

def _conf(sug: dict) -> str:
    bits = []
    if sug["source"]:
        bits.append(sug["source"])
    if isinstance(sug["confidence"], (int, float)):
        bits.append(f"{round(sug['confidence'] * 100)}%")
    if sug["is_new"]:
        bits.append("new account")
    return " · ".join(bits)

def _card(item, dis: str) -> str:
    """Queue card: transaction content ONLY. Every control
    (account/tags/actions) lives in the floating top bar
    (_top_bar) so nothing is duplicated or scattered."""
    if item is None:
        return ('<div class="assign-card assign-empty" '
                'id="assign-card"><p class="assign-desc">'
                'Queue clear 🎉</p><p>Nothing left to assign '
                'for this filter.</p></div>')
    return f"""<div class="assign-card" id="assign-card"
 data-index="{esc(item['index'])}">
<div class="assign-meta"><span id="assign-date">{esc(item['date'])}</span>
<span id="assign-amount" class="num">{esc(item['amount'])}</span></div>
<p class="assign-desc" id="assign-desc">{esc(item['description'])}</p>
<p class="assign-from">From <span id="assign-from">{esc(item['from_account'] or '—')}</span>
· now <span id="assign-current">{esc(item['account'] or '—')}</span></p>
</div>"""

def _top_bar(item, dis: str, quick_chips: str,
             progress: str = "") -> str:
    """ONE streamlined assignment bar (David Dec 29): account,
    quick tag, and every assignment action in a single bar
    across the top, directly under the search row, inside
    the floating stack. One account field serves current +
    selected rows (Accept assigns the selection when any)."""
    sug = item["suggestion"] if item else {
        "account": "", "confidence": None, "source": "",
        "rationale": "", "is_new": False}
    value = sug["account"] or (item["account"] if item else "")
    meta = " · ".join(x for x in (_conf(sug), sug["rationale"]) if x)
    sugg = (("Suggested: " + sug["account"] +
             ((" — " + meta) if meta else ""))
            if sug["account"] else "")
    return f"""<div class="assign-bar" role="toolbar"
 aria-label="Assign account, quick tag, and actions">
<div class="assign-bar-row assign-bar-main">
<label class="field assign-account-field"><span>ASSIGN TO ACCOUNT</span>
<input id="assign-account" type="text" list="assign-account-list"
 autocomplete="off" value="{esc(value)}"
 placeholder="expenses:…" {dis}></label>
<div class="assign-actions">
<button id="assign-accept" class="btn-primary" type="button" {dis}
 title="Accept account and advance (Enter); assigns every selected row when a selection exists">✓ Accept</button>
<button id="assign-ai" type="button" {dis}
 title="Ask AI — auto-assign account (Shift+I); with a selection, each selected entry is determined individually">✦ Ask AI</button>
<button id="assign-note" type="button"
 title="Note (Shift+N)">✎ Note</button>
<button id="assign-skip" type="button" {dis}
 title="Skip for now (s)">Skip</button>
<button id="assign-undo" type="button" {dis}
 title="Undo last entry (u)">Undo</button>
</div></div>
<div class="assign-bar-row assign-bar-sub">
<p class="assign-suggestion" id="assign-suggestion">{esc(sugg)}</p>
<span id="assign-ai-proposal" class="assign-proposal"></span>
<label class="assign-learn"><input type="checkbox"
 id="assign-learn" {dis}> Learn rule</label>
<span class="assign-progress" id="assign-progress" role="status">{esc(progress)}</span>
</div>
<div class="assign-bar-row assign-bar-tag" aria-label="Quick tag">
<span class="assign-bar-label">Quick tag</span>
<span id="assign-quick-chips">{quick_chips}</span>
<input id="assign-tag-input" type="text" autocomplete="off"
 placeholder="new tag (T)" aria-label="Quick tag name" {dis}>
<button id="assign-tag-apply" type="button" {dis}
 title="Tag current / selected rows">Tag</button>
<span id="assign-selected-count" role="status">0 selected</span>
<button id="assign-select-tagged" type="button" {dis}
 title="Select every row carrying the quick-tag">Select all tagged</button>
</div></div>"""

def _rows(queue: list, dis: str) -> str:
    out = []
    for i, t in enumerate(queue):
        tags = "".join(
            f'<button type="button" class="assign-tag-chip" '
            f'data-assign-tag="{esc(x)}" {dis} '
            f'title="Select all rows tagged {esc(x)}">'
            f'{esc(x)}</button>' for x in t["tags"])
        sug = t["suggestion"]["account"]
        out.append(
            f'<li class="assign-row{" cursor" if i == 0 else ""}" '
            f'tabindex="0" aria-selected="false" '
            f'data-index="{esc(t["index"])}" '
            f'data-description="{esc(t["description"])}" '
            f'data-tags="{esc(",".join(t["tags"]))}">'
            f'<input type="checkbox" class="assign-select" '
            f'value="{esc(t["index"])}" {dis} '
            f'aria-label="Select transaction">'
            f'<span class="assign-row-date">{esc(t["date"])}</span>'
            f'<span class="assign-row-desc">{esc(t["description"])} {tags}</span>'
            f'<span class="assign-row-acct">{esc(sug or t["account"])}</span>'
            f'<span class="num">{esc(t["amount"])}</span>'
            f'<button type="button" class="icon-btn assign-note-btn'
            f'{" has-note" if t.get("note") else ""}" '
            f'data-assign-note="{esc(t["index"])}" '
            f'data-tip="{esc(t.get("note") or "Add note (Shift+N)")}" '
            f'aria-label="{esc("Note (Shift+N): " + t["note"] if t.get("note") else "Add note (Shift+N)")}">✎</button></li>')
    return "".join(out) or ('<li class="empty">No transactions '
                             'in this queue</li>')

def render_assign_content(data: dict,
                          can_write: bool = False) -> str:
    queue = [_item(r) for r in data.get("assign_queue") or []]
    total = int(data.get("assign_total") or len(queue))
    filt = str(data.get("assign_filter") or
               (data.get("assign_tag")
                if data.get("assign_mode") == "tag" else
                data.get("assign_mode")) or "uncategorized")
    dis = "" if can_write else "disabled"
    counts = _tag_counts(data)
    quick = _quick_tags(data)
    accounts = "".join(f'<option value="{esc(a)}">'
                       for a in data.get("accounts") or [])
    chips = []
    for key, label, over in (
            ("uncategorized", "Uncategorized",
             {"uncategorized": "1", "search": ""}),
            ("all", "All", {"uncategorized": "", "search": ""})):
        chips.append(
            f'<a class="assign-filter{" active" if filt == key else ""}" '
            f'href="/assign{esc(page_qs(data, **over))}">{label}</a>')
    for tag, n in counts:
        chips.append(
            f'<a class="assign-filter{" active" if filt == tag else ""}" '
            f'href="/assign{esc(page_qs(data, uncategorized="", search=tag))}" '
            f'title="Filter to tag {esc(tag)}">{esc(tag)} ({n})</a>')
    quick_chips = "".join(
        f'<button type="button" class="assign-quick-chip" '
        f'data-quick-tag="{esc(t)}" {dis} '
        f'title="Tag current / selected as {esc(t)}">{esc(t)}</button>'
        for t in quick)
    payload = json.dumps({"queue": queue, "total": total,
                          "filter": filt}).replace(
        "<", "\\u003c").replace(">", "\\u003e").replace(
        "&", "\\u0026")
    notice = ("" if can_write else
              '<p class="assign-readonly" role="note">Read-only: '
              'viewer role — queue is visible, assigning is '
              'disabled.</p>')
    return f"""<div class="assign-view" id="assign-view"
 data-can-write="{'1' if can_write else '0'}">
<h2 class="assign-title">Assign — rapid assign</h2>{notice}
<div class="floating-stack assign-stack">
<div class="assign-filters" role="group" aria-label="Queue filter">
{''.join(chips)}
<form class="assign-search" method="get" action="/assign">
<input type="hidden" name="organization" value="{esc(data.get('organization') or '')}">
<input type="hidden" name="period" value="{esc(data.get('period') or '')}">
<input id="search-box" type="search" name="search"
 value="{esc(data.get('search') or '')}" placeholder="Search… (/)"
 aria-label="Search queue (unified search language)"
 title="Fuzzy · &quot;exact phrase&quot; · /regex/ · -exclude · $amount">
<button type="submit">Search</button></form>
<button id="assign-mode" type="button" aria-pressed="false"
 title="Toggle list-only mode">☰ List</button></div>
{_top_bar(queue[0] if queue else None, dis, quick_chips,
 f"{1 if queue else 0} of {total} · {len(queue)} remaining")}
</div>
<div class="assign-layout">
<section class="assign-queue" aria-label="Assign queue">
{_card(queue[0] if queue else None, dis)}
<p class="assign-help">Type to assign (starts
<kbd>expenses:</kbd>) · <kbd>Enter</kbd> assign selected/current ·
<kbd>Esc</kbd> revert field · <kbd>⇧I</kbd> Ask AI ·
<kbd>⇧N</kbd> note · <kbd>j</kbd>/<kbd>k</kbd> next/prev ·
<kbd>E</kbd>/<kbd>B</kbd> edit account · <kbd>T</kbd> quick-tag ·
<kbd>s</kbd> skip · <kbd>u</kbd> undo ·
<kbd>Space</kbd>/<kbd>v</kbd> select · <kbd>⇧E</kbd> Editing ·
<kbd>Alt</kbd>+<kbd>T</kbd> date range</p>
</section>
<section class="assign-list-wrap" aria-label="Queue list">
<div class="assign-list-head"><input type="checkbox"
 class="select-all-check assign-select-all" id="assign-select-all"
 aria-label="Select all visible transactions"
 title="Select all visible transactions" {dis}><span>Select all visible</span></div>
<ul class="assign-list" id="assign-list">{_rows(queue, dis)}</ul>
</section></div>
<datalist id="assign-account-list">{accounts}</datalist>
<script type="application/json" id="assign-data">{payload}</script>
</div>"""

def render_assign_view(data: dict,
                         can_write: bool = False) -> str:
    """Full page (coordinator route target)."""
    return render_page(data, "assign", "Assign",
                       render_assign_content(data, can_write),
                       can_write)

render_accounts_view = render_assign_view  # legacy alias
