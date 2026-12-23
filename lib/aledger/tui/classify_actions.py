"""tui.classify_actions — transaction actions for classify.
Quick-tag (t) + bulk-assign-by-tag (T) via services.rapid_assign.

Purpose: glyph legend + delete/undo for the classify queue,
kept out of classify.py (300-line cap). Delete prompts unless
bypassed; action logic is entry.logic (shared back-end).
Depends on: entry.logic, org, tui.common. Depended on by:
tui.classify.
"""
from __future__ import annotations

from . import common

__all__ = ["ACTION_LEGEND", "delete_item", "undo_delete",
           "is_delete_key", "peek_bypass", "quick_tag",
           "bulk_assign_tag"]

# Glyph = action = key. Unicode symbols with ASCII fallback
# in parentheses; meaning never carried by colour alone.
ACTION_LEGEND = (
    "✓ accept (a) · ✎ edit account (e) · ⚑ accept+learn (l) · "
    "✦ AI proposal (i) · ⤼ skip (s) · "
    "🗑 delete (Delete, prompted; Alt+Shift+Delete no prompt) · "
    "↩ undo delete (u) · Space select · A accept selected · "
    "🏷 quick-tag (t, default tmp-review) · "
    "⇶ bulk-assign tag (T)")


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


def quick_tag(stdscr, organization: str, item, marked,
              items) -> tuple[str, bool]:
    """`t`: tag marked transactions (or current) with a quick
    tag (default tmp-review staging convention). Returns
    (message, clear_marked). Writes via rapid_assign.apply_tag
    (one bulk write, one undo)."""
    from ..org import require_writable
    from ..services.rapid_assign import DEFAULT_QUICK_TAG, apply_tag
    tag = common.prompt(stdscr, "Quick tag: ", DEFAULT_QUICK_TAG)
    if not tag:
        return "cancelled — nothing tagged", False
    targets = sorted(marked) if marked else [item.index]
    try:
        require_writable(organization)
        # classify indexes are 0-based; rapid_assign is 1-based.
        result = apply_tag(organization,
                           [i + 1 for i in targets], tag, "add")
    except Exception as exc:  # noqa: BLE001 — status line
        return f"tag failed: {exc}", False
    changed = len(result["changed_indexes"])
    return (f"tagged {changed} as {result['tag']}"
            + (f" ({len(targets) - changed} already tagged)"
               if changed < len(targets) else "")
            + " — T bulk-assigns a tag", True)


def bulk_assign_tag(stdscr, organization: str) -> str:
    """`T`: assign every transaction carrying a chosen tmp tag
    to one account (prompt tag, prompt account, confirm, offer
    to remove the tag after). Returns status message."""
    from ..org import require_writable
    from ..services.journal_store import load_journal
    from ..services.rapid_assign import (DEFAULT_QUICK_TAG,
                                         apply_assign, apply_tag,
                                         quick_tags, tag_indexes)
    tag = common.prompt(stdscr, "Bulk-assign tag: ",
                        DEFAULT_QUICK_TAG)
    if not tag:
        return "cancelled — nothing assigned"
    try:
        _path, _text, txns = load_journal(organization)
        indexes = tag_indexes(txns, tag)
    except Exception as exc:  # noqa: BLE001 — status line
        return f"bulk-assign failed: {exc}"
    if not indexes:
        known = ", ".join(f"{t} ({n})" for t, n in
                          quick_tags(txns)[:5])
        return (f"no transactions tagged {tag}"
                + (f" — tags: {known}" if known else ""))
    account = common.prompt(
        stdscr, f"Account for {len(indexes)} tagged {tag}: ")
    if not account:
        return "cancelled — nothing assigned"
    if not common.confirm(
            stdscr, f"Assign {len(indexes)} tagged {tag} "
                    f"-> {account}?"):
        return "cancelled — nothing assigned"
    done, failed = 0, 0
    try:
        require_writable(organization)
        for index in indexes:
            try:
                apply_assign(organization, index, account)
                done += 1
            except Exception:  # noqa: BLE001 — count, keep going
                failed += 1
    except Exception as exc:  # noqa: BLE001 — status line
        return f"bulk-assign failed: {exc}"
    message = f"assigned {done} tagged {tag} -> {account}"
    if failed:
        message += f" ({failed} failed: split/invalid)"
    if done and common.confirm(
            stdscr, f"Remove tag {tag} from {len(indexes)}?"):
        try:
            apply_tag(organization, indexes, tag, "remove")
            message += f"; tag {tag} removed"
        except Exception as exc:  # noqa: BLE001
            message += f"; tag remove failed: {exc}"
    return message
