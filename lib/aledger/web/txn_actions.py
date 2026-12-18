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
           "txn_actions_html", "mini_txn_rows"]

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
}

# (action, label, shortcut) — shortcut acts on the
# focused/highlighted transaction row. Delete prompts;
# Alt+Shift+Delete is the no-prompt bypass (keys.js).
ACTIONS = (
    ("edit", "Edit transaction", "E"),
    ("tag", "Tag transaction", "T"),
    ("delete", "Delete transaction",
     "Delete; Alt+Shift+Delete skips the prompt"),
)


def icon_svg(name: str) -> str:
    return (f'<svg class="action-icon" viewBox="0 0 24 24" '
            f'fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round" '
            f'aria-hidden="true" focusable="false">'
            f'{_PATHS[name]}</svg>')


def icon_button(action: str, label: str, shortcut: str) -> str:
    tip = f"{label} ({shortcut})"
    return (f'<button type="button" class="icon-btn" '
            f'data-action="{action}" data-tip="{esc(tip)}" '
            f'aria-label="{esc(tip)}">{icon_svg(action)}</button>')


def txn_actions_html(t: dict) -> str:
    """Icon action group for one transaction row. Caller gates
    on can_write (viewer sees no mutating icons at all);
    Read-Only mode disables them (app.js setEditMode)."""
    buttons = "".join(icon_button(*a) for a in ACTIONS)
    return (f'<span class="txn-actions" data-index="{t["index"]}" '
            f'data-description="{esc(t["description"])}" '
            f'data-account="{esc(t.get("account") or "")}" '
            f'data-date="{esc(t["date"])}" '
            f'data-amount="{esc(t.get("amount") or "")}">'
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
        actions = txn_actions_html(t) if can_write else ""
        account = t.get("account") or ""
        chip = (f'<span class="mini-acct" '
                f'data-account="{esc(account)}">'
                f'{esc(account)}</span>' if account else "")
        rows.append(
            f'<div class="mini-txn'
            f'{" has-actions" if can_write else ""}" tabindex="0" '
            f'data-index="{t["index"]}" '
            f'data-date="{esc(t["date"])}" '
            f'data-description="{esc(t["description"])}" '
            f'data-amount="{esc(t.get("amount") or "")}">'
            f'<span class="mini-desc">{esc(t["description"])}</span>'
            f'<span class="num mini-amount">'
            f'{esc(t.get("amount") or "")}</span>'
            f'<span class="mini-meta">'
            f'<span class="mini-date">{esc(t["date"])}</span>'
            f'{chip}</span>{actions}</div>')
    return "".join(rows)
