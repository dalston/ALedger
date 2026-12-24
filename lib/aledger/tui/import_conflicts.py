"""tui.import_conflicts — curses duplicate-conflict chooser.
Parity with web/text choosers: same conflict dicts, same
resolutions shape {index:{choice,modified}}, None = cancel
(caller writes nothing). Cards show existing/new/modified
like the Transactions pane + option 4. Keys: 1-4 choose and
advance, h/l/Tab move option, Enter apply option, j/k and
arrows move card, gg/G first/last, PgUp/PgDn and Ctrl+U/D
page, Home/End, a then 1/2 apply to all remaining (confirm),
q/Esc cancel. Mouse click selects a card where supported.
Modified (3) prompts each merged field, Esc cancels.
"""
from __future__ import annotations

from ..services.import_chooser import format_conflict
from . import common

__all__ = ["choose_conflicts_tui", "move_cursor"]

_FIELDS = ("date", "description", "amount", "account",
           "status", "comment", "tags")


def move_cursor(cursor: int, total: int, key: str,
                page: int = 5) -> int:
    """Pure cursor movement (vim + arrows + paging)."""
    if total <= 0:
        return 0
    moves = {"j": cursor + 1, "down": cursor + 1,
             "k": cursor - 1, "up": cursor - 1,
             "g": 0, "home": 0, "G": total - 1,
             "end": total - 1, "pagedown": cursor + page,
             "ctrl-d": cursor + page, "pageup": cursor - page,
             "ctrl-u": cursor - page}
    return max(0, min(total - 1, moves.get(key, cursor)))


def _blocks(conflicts, resolutions, option):
    blocks = []
    for i, conflict in enumerate(conflicts):
        chosen = resolutions.get(conflict["index"], {}).get("choice")
        mark = f" [chosen: {chosen}]" if chosen else ""
        lines = format_conflict(conflict, i + 1,
                                len(conflicts)).splitlines()
        lines[0] += mark
        lines.append(f"Option: {option if i == _blocks.cursor else ''}"
                     "  1 existing · 2 replace · 3 modify · 4 add")
        blocks.append(lines)
    return blocks


_blocks.cursor = 0


def _prompt_modified(stdscr, conflict):
    render = conflict["modified"]
    edits = {}
    for field in _FIELDS:
        default = ", ".join(render.get("tags") or []) \
            if field == "tags" else str(render.get(field) or "")
        value = common.prompt(
            stdscr, f"Modified {field} [{default}]: ", "")
        if value is None:
            return None
        if value:
            edits[field] = [t.strip() for t in value.split(",")
                            if t.strip()] if field == "tags" \
                else value
    return edits


def _screen(stdscr, conflicts):
    import curses
    curses.curs_set(0)
    try:
        curses.mousemask(curses.ALL_MOUSE_EVENTS)
    except Exception:
        pass
    resolutions: dict = {}
    cursor = offset = 0
    option = 1
    pending_g = pending_a = False
    message = ""
    while True:
        _blocks.cursor = cursor
        blocks = _blocks(conflicts, resolutions, option)
        heights = [len(b) + 1 for b in blocks]
        starts, pos = [], 0
        for height in heights:
            starts.append(pos)
            pos += height
        h, w = stdscr.getmaxyx()
        body = max(1, h - 3)
        # Keep cursor card visible, plus the next if it fits.
        if starts[cursor] < offset:
            offset = starts[cursor]
        if starts[cursor] + heights[cursor] > offset + body:
            offset = starts[cursor] + heights[cursor] - body
        offset = max(0, offset)
        stdscr.erase()
        done = len(resolutions)
        common.addstr(
            stdscr, 0, 0,
            f"Duplicate conflicts — {done}/{len(conflicts)} "
            f"resolved · card {cursor + 1} of {len(conflicts)}",
            curses.A_BOLD)
        y = 1
        for i, lines in enumerate(blocks):
            for j, line in enumerate(lines + [""]):
                line_no = starts[i] + j
                if offset <= line_no < offset + body:
                    attr = curses.A_REVERSE if i == cursor \
                        and j == 0 else 0
                    common.addstr(stdscr, y + line_no - offset, 0,
                                  common.truncate(line, w - 1),
                                  attr)
        common.help_line(
            stdscr, "1-4 choose+advance · h/l option · Enter "
                    "apply · j/k move · gg/G · PgUp/PgDn · "
                    "Home/End · a1/a2 all remaining · q cancel")
        common.status(stdscr, message or
                      f"option {option} — Enter applies, "
                      "1-4 chooses directly")
        stdscr.refresh()
        key = stdscr.getch()
        message = ""
        if key == curses.KEY_MOUSE:
            try:
                _id, _x, my, _z, _state = curses.getmouse()
            except Exception:
                continue
            line_no = offset + my - 1
            for i, start in enumerate(starts):
                if start <= line_no < start + heights[i]:
                    cursor = i
            continue
        if pending_a:
            pending_a = False
            if key in (ord("1"), ord("2")):
                choice = key - ord("0")
                if common.confirm(
                        stdscr, f"Apply choice {choice} to all "
                                "remaining conflicts?"):
                    for conflict in conflicts:
                        resolutions.setdefault(
                            conflict["index"],
                            {"choice": choice, "modified": None})
                    cursor = len(conflicts) - 1
                continue
            message = "a1 = existing for all, a2 = replace for all"
            continue
        if key in (ord("q"), 27):
            if not resolutions or common.confirm(
                    stdscr, "Cancel import? Nothing will be "
                            "written."):
                return None
            continue
        if key == ord("a"):
            pending_a = True
            message = "apply to all remaining: press 1 or 2"
            continue
        named = {curses.KEY_DOWN: "down", curses.KEY_UP: "up",
                 curses.KEY_NPAGE: "pagedown",
                 curses.KEY_PPAGE: "pageup",
                 curses.KEY_HOME: "home", curses.KEY_END: "end",
                 4: "ctrl-d", 21: "ctrl-u"}.get(key)
        if named:
            cursor = move_cursor(cursor, len(conflicts), named,
                                 page=max(1, body // 8))
            pending_g = False
            continue
        if key == ord("g"):
            if pending_g:
                cursor = 0
                pending_g = False
            else:
                pending_g = True
            continue
        pending_g = False
        if key == ord("G"):
            cursor = len(conflicts) - 1
        elif key in (ord("j"), ord("k")):
            cursor = move_cursor(cursor, len(conflicts), chr(key))
        elif key in (ord("h"), curses.KEY_LEFT):
            option = 1 + (option + 2) % 4
        elif key in (ord("l"), curses.KEY_RIGHT, 9):  # Tab
            option = 1 + option % 4
        elif key in (ord("1"), ord("2"), ord("3"), ord("4")) \
                or key in (10, 13):
            choice = option if key in (10, 13) else key - ord("0")
            conflict = conflicts[cursor]
            modified = None
            if choice == 3:
                modified = _prompt_modified(stdscr, conflict)
                if modified is None:
                    return None
            resolutions[conflict["index"]] = {
                "choice": choice, "modified": modified}
            option = choice
            remaining = [i for i, c in enumerate(conflicts)
                         if c["index"] not in resolutions]
            if not remaining:
                if common.confirm(
                        stdscr, "All conflicts resolved — "
                                "confirm import?"):
                    return resolutions
                message = "edit any card, Enter to re-confirm"
            else:
                nxt = [i for i in remaining if i > cursor]
                cursor = nxt[0] if nxt else remaining[0]


def choose_conflicts_tui(conflicts: list) -> dict | None:
    """Run the curses chooser; None cancels the import."""
    if not conflicts:
        return {}
    common.require_tty("use --conflict-ui text or "
                       "--on-conflict skip|replace|add")
    curses = common.curses_or_error(
        "use --conflict-ui text or --on-conflict skip|replace|add")
    return curses.wrapper(_screen, conflicts)
