"""web.txn_actions — transaction-line action icons.

Purpose: one definition of the actions on a transaction row
(icon, label, shortcut) so Transactions, Dashboard recent, and
the right-panel Transactions tab cannot drift apart. Hovertext
(data-tip, shown by static/txn-actions.js on hover AND focus)
and aria-label both carry "Action (Shortcut)".
Depends on: web.html esc only. Depended on by: web.views,
web.shell. Action logic lives in entry.logic via the API;
this module is presentation only.
"""
from __future__ import annotations

from .html import esc

__all__ = ["ACTIONS", "icon_svg", "icon_button",
           "txn_actions_html", "mini_txn_rows", "flow_of",
           "destination_html", "flow_fields_html"]


def flow_of(t: dict) -> dict:
    """Destination/from flow for a txn dict (services.txn_flow
    canonical; dicts built before it existed derive here)."""
    if t.get("flow"):
        return t["flow"]
    try:
        from ..services.txn_flow import flow_from_posting_dicts
        flow = flow_from_posting_dicts(t.get("postings") or [])
        if not flow["destination"] and t.get("account"):
            # Legacy dicts with only a counter account/amount.
            flow.update(destination=t["account"],
                        destination_label=t["account"],
                        amount=t.get("amount") or "")
        return flow
    except Exception:
        acct = t.get("account") or ""
        return {"destinations": [], "sources": [],
                "destination": acct,
                "destination_label": acct,
                "from_account": "", "from_label": "",
                "split": False, "simple": True,
                "amount": t.get("amount") or "",
                "from_tip": "", "dest_tip": ""}


def flow_fields_html(t: dict, can_write: bool) -> str:
    """Editing-mode From/To fields stacked in the Account
    column (hidden until body.editing; txn-edit.js commits
    on Enter/blur, Esc reverts). Splits are read-only here —
    their postings are edited in Files."""
    if not can_write:
        return ""
    flow = flow_of(t)
    dis = "" if flow.get("simple") else " disabled"
    note = ("" if flow.get("simple") else
            '<span class="flow-split-note">split — edit '
            'postings in Files</span>')
    return (
        f'<span class="flow-edit" data-index="{t["index"]}" '
        f'data-amount-value="{esc(t.get("amount_value") or next((d["amount"] for d in flow.get("destinations") or [] if d["account"] == flow.get("destination")), ""))}">'
        f'<label>From <input class="flow-from" '
        f'list="entry-account-list" autocomplete="off" '
        f'value="{esc(flow.get("from_account") or "")}"{dis} '
        f'aria-label="From account"></label>'
        f'<label>To <input class="flow-to" '
        f'list="entry-account-list" autocomplete="off" '
        f'value="{esc(flow.get("destination") or "")}"{dis} '
        f'aria-label="To account"></label>{note}</span>')


def amount_label(t: dict) -> str:
    """Row amount: destination total; multi-commodity splits
    show first commodity + " +…" (tip lists every posting;
    never summed across commodities)."""
    flow = flow_of(t)
    amount = flow.get("amount") or t.get("amount") or ""
    comms = {d.get("commodity") for d in flow.get("destinations") or []}
    return amount + " +…" if len(comms) > 1 else amount


def destination_html(t: dict, inner: str) -> str:
    """Destination-only account cell content: destination
    account (inner = link/button markup) + amount, hover/
    focus tip naming the From account(s). Editing fields
    ride alongside, revealed by body.editing (actions.css).
    """
    flow = flow_of(t)
    tip = flow.get("from_tip") or ""
    dest = flow.get("destination") or ""
    label = flow.get("destination_label") or dest
    shown = inner if label == dest else (
        f'<span class="dest-label" data-account="{esc(dest)}">'
        f'{esc(label)}</span>')
    return (
        f'<span class="dest-only" tabindex="0" '
        f'data-account="{esc(dest)}" '
        f'data-tip="{esc(tip)}" '
        f'aria-label="{esc("To " + label + (". " + tip if tip else ""))}">'
        f'{shown} <span class="num">'
        f'{esc(amount_label(t))}'
        f'</span></span>')

# Inline SVG (stroke=currentColor, theme colours via CSS).
_PATHS = {
    "edit": '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 '
            '0 1 3 3L7 19l-4 1 1-4Z"/>',
    "tag": '<path d="M12.6 2.6 21.4 11.4a2 2 0 0 1 0 2.8l-7.2 '
           '7.2a2 2 0 0 1-2.8 0L2.6 12.6A2 2 0 0 1 2 11.2V4a2 '
           '2 0 0 1 2-2h7.2a2 2 0 0 1 1.4.6Z"/>'
           '<circle cx="7.5" cy="7.5" r="1.3"/>',
    "delete": '<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 '
              '1-1h6a1 1 0 0 1 1 1v2"/><path d="M6 6l1 14a1 1 '
              '0 0 0 1 1h8a1 1 0 0 0 1-1l1-14"/>'
              '<path d="M10 11v6M14 11v6"/>',
    "ai": '<path d="M11 3l1.7 4.8L17.5 9.5l-4.8 1.7L11 16l-1.7-'
          '4.8L4.5 9.5l4.8-1.7Z"/><path d="M18.5 14.5l.8 2.2 2.2'
          '.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8Z"/>',
    "note": '<path d="M6 2h9l5 5v15H6Z"/><path d="M14 2v6h6"/>'
            '<path d="M9 13h6M9 17h4"/>',
}

# (action, label, shortcut) — shortcut acts on the
# focused/highlighted transaction row. Delete prompts;
# Alt+Shift+Delete is the no-prompt bypass (keys.js).
ACTIONS = (
    ("edit", "Edit transaction", "E"),
    ("ai", "Ask AI — auto-assign account", "I"),
    ("tag", "Tag transaction", "T"),
    ("note", "Add note", "N"),
    ("delete", "Delete transaction",
     "Delete; Alt+Shift+Delete skips the prompt"),
)


def icon_svg(name: str) -> str:
    return (f'<svg class="action-icon" viewBox="0 0 24 24" '
            f'fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round" '
            f'aria-hidden="true" focusable="false">'
            f'{_PATHS[name]}</svg>')


def icon_button(action: str, label: str, shortcut: str,
                note: str = "") -> str:
    # Existing note: hovertext IS the note (prefix stripped in
    # the parser); aria-label keeps action + note for AT.
    if action == "note" and note:
        tip, aria = note, f"Note (N): {note}"
        cls = "icon-btn has-note"
    elif action == "note":
        tip = aria = "Add note (N)"
        cls = "icon-btn"
    else:
        tip = aria = f"{label} ({shortcut})"
        cls = "icon-btn"
    return (f'<button type="button" class="{cls}" '
            f'data-action="{action}" data-tip="{esc(tip)}" '
            f'aria-label="{esc(aria)}">{icon_svg(action)}</button>')


def txn_actions_html(t: dict, can_write: bool = True) -> str:
    """Icon action group for one transaction row. Viewer sees
    only the Note button (and only when a note exists) for
    view-only reading; Read-Only disables mutating icons but
    never Note (app.js setEditMode)."""
    note = t.get("note") or ""
    if not can_write and not note:
        return ""
    actions = ACTIONS if can_write else (ACTIONS[3],)
    buttons = "".join(icon_button(*a, note=note)
                      for a in actions)
    flow = flow_of(t)
    return (f'<span class="txn-actions" data-index="{t["index"]}" '
            f'data-description="{esc(t["description"])}" '
            f'data-account="{esc(flow.get("destination") or "")}" '
            f'data-from="{esc(flow.get("from_account") or "")}" '
            f'data-simple="{"1" if flow.get("simple") else "0"}" '
            f'data-status="{esc(t.get("status") or "")}" '
            f'data-tags="{esc(",".join(t.get("tags") or []))}" '
            f'data-comment="{esc(t.get("comment") or "")}" '
            f'data-note="{esc(note)}" '
            f'data-date="{esc(t["date"])}" '
            f'data-amount="{esc(flow.get("amount") or t.get("amount") or "")}" '
            f'data-amount-value="{esc(t.get("amount_value") or next((d["amount"] for d in flow.get("destinations") or [] if d["account"] == flow.get("destination")), ""))}">'
            f'{buttons}</span>')


def mini_txn_rows(txns, can_write: bool) -> str:
    """Right-panel Transactions tab rows (same icon actions).

    Two-row layout (actions.css): description + amount on the
    first row, date/account chip on the second, with the
    action icons vertically stacked in a far-right tray that
    fades in on the selected/focused mini-row (identical
    treatment to the main Transactions table, adapted to the
    narrow panel). The account chip carries data-account
    so account colours match every other view. Viewer
    (can_write False) sees no mutating icons at all."""
    if not txns:
        return '<div class="empty">No transactions</div>'
    rows = []
    for t in txns:
        actions = txn_actions_html(t, can_write)
        flow = flow_of(t)
        account = flow.get("destination") or ""
        label = flow.get("destination_label") or account
        tip = flow.get("from_tip") or ""
        chip = (f'<span class="mini-acct dest-only" tabindex="0" '
                f'data-account="{esc(account)}" '
                f'data-tip="{esc(tip)}" '
                f'aria-label="{esc("To " + label + (". " + tip if tip else ""))}">'
                f'{esc(label)}</span>' if account else "")
        rows.append(
            f'<div class="mini-txn'
            f'{" has-actions" if actions else ""}" tabindex="0" '
            f'data-index="{t["index"]}" '
            f'data-date="{esc(t["date"])}" '
            f'data-description="{esc(t["description"])}" '
            f'data-amount="{esc(amount_label(t))}">'
            f'<span class="mini-desc">{esc(t["description"])}</span>'
            f'<span class="num mini-amount">'
            f'{esc(amount_label(t))}</span>'
            f'<span class="mini-meta">'
            f'<span class="mini-date">{esc(t["date"])}</span>'
            f'{chip}</span>'
            f'{flow_fields_html(t, can_write)}{actions}</div>')
    return "".join(rows)
