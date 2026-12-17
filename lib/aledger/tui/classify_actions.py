"""tui.classify_actions — transaction actions for classify.

Purpose: glyph legend + delete/undo for the classify queue,
kept out of classify.py (300-line cap). Delete prompts unless
bypassed; action logic is entry.logic (shared back-end).
Depends on: entry.logic, org, tui.common. Depended on by:
tui.classify.
"""
from __future__ import annotations

from . import common

__all__ = ["ACTION_LEGEND", "delete_item", "undo_delete",
           "is_delete_key", "peek_bypass"]

# Glyph = action = key. Unicode symbols with ASCII fallback
# in parentheses; meaning never carried by colour alone.
ACTION_LEGEND = (
    "✓ accept (a) · ✎ edit account (e) · ⚑ accept+learn (l) · "
    "✦ AI proposal (i) · ⤼ skip (s) · "
    "🗑 delete (Delete, prompted; Alt+Shift+Delete no prompt) · "
    "↩ undo delete (u) · Space select · A accept selected")


def is_delete_key(key: int) -> bool:
    """curses KEY_DC (330) for the Delete key."""
    return key == 330


def peek_bypass(stdscr) -> bool:
    """After Esc: Alt+Delete arrives as ESC then KEY_DC on
    most terminals; Alt+Shift+Delete as ESC then KEY_SDC
    (383) where the terminal distinguishes Shift. Peek with
    a short timeout; True only for those sequences, so a
    plain Esc still quits/rejects. Terminals that send
    neither sequence cannot bypass — Delete still prompts,
    which is the safe fallback."""
    stdscr.timeout(60)
    try:
        nxt = stdscr.getch()
    finally:
        stdscr.timeout(-1)
    return nxt in (330, 383)


def delete_item(stdscr, organization: str, item,
                bypass: bool = False) -> str:
    """Delete one queue transaction. Prompts (naming date +
    description) unless bypass. Returns status message."""
    from ..entry import logic
    from ..org import require_writable
    if not bypass and not common.confirm(
            stdscr, f"Delete {item.txn.date} "
                    f"{item.txn.description[:40]}?"):
        return "cancelled — nothing deleted"
    try:
        require_writable(organization)
        # classify queue index is 0-based; entry API is 1-based.
        logic.delete_transaction(organization, item.index + 1)
    except Exception as exc:  # noqa: BLE001 — status line, no crash
        return f"delete failed: {exc}"
    return "deleted (u undo)"


def undo_delete(organization: str) -> str:
    from ..entry import logic
    try:
        logic.undo_last(organization)
    except Exception as exc:  # noqa: BLE001
        return f"undo failed: {exc}"
    return "delete undone"
