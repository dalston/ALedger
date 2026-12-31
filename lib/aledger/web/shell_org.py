"""web.shell_org — Organization picker menu + CRUD dialogs.

Purpose: header organization dropdown with owner CRUD (add /
  rename / delete-to-trash), replacing the plain <select>.
Inputs: page data dict (organization, organizations, org_rows,
  org_can_create). org_rows: [{organization, name, role,
  archived}] for orgs the user may access; rows the user owns
  get pencil/trash icons, others get none. Add row only when
  org_can_create. Behaviour: static/org-picker.js; mutations
  go to the existing /api/organizations routes (owner-gated
  server-side). CRUD controls are disabled in Read-Only mode,
  like other destructive actions, until Editing is on.
"""
from __future__ import annotations

from .html import esc

__all__ = ["org_picker"]

_PENCIL = ('<svg viewBox="0 0 16 16" aria-hidden="true" '
           'focusable="false"><path d="M11.3 2.3a1.8 1.8 0 0 1 2.4 2.4'
           'L6 12.4 2.6 13.4 3.6 10Z" fill="none" '
           'stroke="currentColor" stroke-width="1.6" '
           'stroke-linejoin="round"/></svg>')
_TRASH = ('<svg viewBox="0 0 16 16" aria-hidden="true" '
          'focusable="false"><path d="M2.5 4h11M6.5 4V2.5h3V4'
          'm-5.5 0 .7 9.5h6.6L12 4M6.7 6.5v4.5M9.3 6.5v4.5" '
          'fill="none" stroke="currentColor" stroke-width="1.5" '
          'stroke-linecap="round" stroke-linejoin="round"/></svg>')


def _rows(data: dict) -> list[dict]:
    rows = data.get("org_rows")
    if rows:
        return rows
    return [{"organization": o, "name": o, "role": None,
             "archived": False} for o in data.get("organizations", [])]


def org_picker(data: dict) -> str:
    current = data["organization"]
    rows = _rows(data)
    if current not in [r["organization"] for r in rows]:
        rows = [{"organization": current,
                 "name": data.get("org_display") or current,
                 "role": None, "archived": False}] + rows
    label = next((r.get("name") or r["organization"] for r in rows
                  if r["organization"] == current), current)
    items = []
    for r in rows:
        oid, name = r["organization"], r.get("name") or r["organization"]
        cur = oid == current
        icons = ""
        if r.get("role") == "owner":
            icons = (
                f'<button class="org-icon-btn org-rename-btn" '
                f'type="button" data-org="{esc(oid)}" '
                f'data-name="{esc(name)}" disabled '
                f'aria-label="Rename organization {esc(name)}" '
                f'title="Rename organization">{_PENCIL}</button>'
                f'<button class="org-icon-btn org-delete-btn" '
                f'type="button" data-org="{esc(oid)}" '
                f'data-name="{esc(name)}" disabled '
                f'aria-label="Delete organization {esc(name)}" '
                f'title="Delete organization">{_TRASH}</button>')
        if oid == "demo" and r.get("role") in ("owner", "editor"):
            icons += (
                '<button class="org-icon-btn org-demo-reset-btn" '
                'type="button" data-org="demo" disabled '
                'aria-label="Reset Demo data to the example '
                'dataset" title="Reset Demo data">↺</button>')
        sub = esc(oid) + (" · archived" if r.get("archived") else "")
        items.append(
            f'<div class="org-row{" current" if cur else ""}" '
            f'role="none">'
            f'<button class="org-row-main" type="button" '
            f'role="menuitemradio" aria-checked="{"true" if cur else "false"}" '
            f'data-org="{esc(oid)}">'
            f'<span class="org-row-name">{esc(name)}'
            f'{" ✓" if cur else ""}</span>'
            f'<span class="org-row-id">{sub}</span></button>'
            f'{icons}</div>')
    add = ('<button class="org-add-btn" id="org-add-btn" type="button" '
           'role="menuitem" disabled>+ Add a new Organization</button>'
           if data.get("org_can_create") else "")
    return f"""<div class="org-picker" id="org-picker">
<button id="org-switcher" class="org-switcher" type="button"
 aria-haspopup="menu" aria-expanded="false" aria-controls="org-menu"
 aria-label="Organization: {esc(label)}. Switch or manage organizations"
 title="Organization">{esc(label)} <span aria-hidden="true">▾</span></button>
<div class="org-menu" id="org-menu" role="menu"
 aria-label="Organizations" hidden>
{''.join(items)}{add}
<p class="org-menu-hint" id="org-menu-hint" hidden>Turn on Editing
to add, rename, or delete organizations.</p>
</div></div>
<dialog class="org-dialog" id="org-add-dialog"
 aria-labelledby="org-add-title">
<form method="dialog" id="org-add-form" novalidate>
<h2 id="org-add-title">Add a new Organization</h2>
<label class="field"><span>Name</span>
<input id="org-add-name" autocomplete="off" required></label>
<label class="field"><span>Organization ID (directory name)</span>
<input id="org-add-id" autocomplete="off" required
 pattern="[a-z0-9][a-z0-9_-]{{0,63}}"></label>
<p class="org-dialog-note">Creates the organization directory,
metadata, and an empty journal, and switches to it.</p>
<p class="org-dialog-error" id="org-add-error" role="alert" hidden></p>
<div class="org-dialog-actions">
<button type="button" class="org-cancel">Cancel</button>
<button type="submit" class="btn-primary">Add Organization</button>
</div></form></dialog>
<dialog class="org-dialog" id="org-rename-dialog"
 aria-labelledby="org-rename-title">
<form method="dialog" id="org-rename-form" novalidate>
<h2 id="org-rename-title">Rename Organization</h2>
<label class="field"><span>Name</span>
<input id="org-rename-name" autocomplete="off" required></label>
<label class="field"><span>Organization ID (directory name)</span>
<input id="org-rename-id" autocomplete="off" required
 pattern="[a-z0-9][a-z0-9_-]{{0,63}}"></label>
<p class="org-dialog-note">Changing the ID renames the directory
and updates metadata, access grants, and the default organization.</p>
<p class="org-dialog-error" id="org-rename-error" role="alert" hidden></p>
<div class="org-dialog-actions">
<button type="button" class="org-cancel">Cancel</button>
<button type="submit" class="btn-primary">Save</button>
</div></form></dialog>
<dialog class="org-dialog" id="org-delete-dialog"
 aria-labelledby="org-delete-title">
<form method="dialog" id="org-delete-form">
<h2 id="org-delete-title">Delete Organization?</h2>
<p id="org-delete-text"></p>
<p class="org-dialog-error" id="org-delete-error" role="alert" hidden></p>
<div class="org-dialog-actions">
<button type="button" class="org-cancel" id="org-delete-cancel">Cancel</button>
<button type="submit" class="btn-danger" id="org-delete-confirm">Delete</button>
</div></form></dialog>"""
