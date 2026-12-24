"""services.import_chooser — terminal duplicate-conflict chooser.
Shared text UI for CLI import / OFX import (TUI curses chooser
in tui.import_conflicts returns the same resolutions shape).
Per conflict: existing / new / modified renderings like the
Transactions pane (date, description + tags, destination +
amount, status/comment, journal postings) plus differing
fields, then 1 existing, 2 new replaces, 3 modify values,
4 not a duplicate. a1/a2 apply existing/replace to all
remaining; q/EOF/Ctrl-C cancels the whole import (caller
writes nothing). Modified prompts each field, blank keeps
the merged default. Input/print injectable for tests.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from .import_conflicts import valid_import_account

__all__ = ["format_conflict", "choose_conflicts",
           "prompt_modified"]

_FIELDS = ("date", "description", "amount", "account",
           "status", "comment", "tags")


def _render_line(label: str, render: dict) -> list[str]:
    flow = render.get("flow") or {}
    dest = flow.get("destination_label") or render.get("account")
    amount = flow.get("amount") or render.get("amount")
    tags = " ".join(f"[{t}]" for t in render.get("tags") or [])
    status = {"*": "cleared", "!": "pending"}.get(
        render.get("status"), "")
    head = (f"{label}: {render['date']} {render['description']}"
            f"{' ' + tags if tags else ''} -> {dest} {amount}"
            f"{' (' + status + ')' if status else ''}")
    lines = [head]
    if render.get("comment"):
        lines.append(f"  comment: {render['comment']}")
    lines += [f"  {line}" for line in
              render["journal_text"].splitlines()[1:]]
    return lines


def format_conflict(conflict: dict, position: int = 1,
                    total: int = 1) -> str:
    lines = [f"Duplicate conflict {position} of {total} "
             f"(row {conflict['index'] + 1}; "
             f"{', '.join(conflict.get('reasons') or [])})"]
    for label, key in (("1 Existing", "existing"),
                       ("2 New", "new"),
                       ("3 Modified", "modified")):
        lines += _render_line(label, conflict[key])
    lines.append("4 Not a duplicate — add the new transaction, "
                 "keep existing")
    diffs = conflict.get("diffs") or {}
    if diffs:
        lines.append("Differs: " + ", ".join(sorted(diffs)))
    return "\n".join(lines)


def _valid_field(field: str, value: str) -> bool:
    if field == "amount":
        try:
            return Decimal(value.replace("$", "")
                           .replace(",", "")).is_finite()
        except InvalidOperation:
            return False
    if field == "account":
        return valid_import_account(value)
    if field == "status":
        return value in ("", "*", "!")
    if field == "date":
        parts = value.split("-")
        return len(parts) == 3 and all(p.isdigit() for p in parts)
    if field in ("description", "comment"):
        return ";" not in value and bool(value.strip()) \
            if field == "description" else ";" not in value
    return True


def prompt_modified(conflict: dict, input_fn=input,
                    print_fn=print) -> dict | None:
    """Edit merged values; blank keeps default. None = cancel."""
    render = conflict["modified"]
    defaults = {**{k: str(render.get(k) or "") for k in _FIELDS},
                "tags": ", ".join(render.get("tags") or [])}
    edits = {}
    for field in _FIELDS:
        while True:
            try:
                value = input_fn(
                    f"  {field} [{defaults[field]}]: ").strip()
            except (EOFError, KeyboardInterrupt):
                return None
            if value.lower() == "q":
                return None
            if not value:
                break
            if not _valid_field(field, value):
                print_fn(f"  invalid {field}; try again or blank")
                continue
            edits[field] = [t.strip() for t in value.split(",")
                            if t.strip()] if field == "tags" \
                else value
            break
    return edits


def choose_conflicts(conflicts: list, input_fn=input,
                     print_fn=print) -> dict | None:
    """Resolutions {index:{choice,modified}} or None (cancel)."""
    resolutions = {}
    apply_all = None
    for position, conflict in enumerate(conflicts, 1):
        if apply_all is not None:
            resolutions[conflict["index"]] = {"choice": apply_all,
                                              "modified": None}
            continue
        print_fn(format_conflict(conflict, position,
                                 len(conflicts)))
        while True:
            try:
                answer = input_fn(
                    "Choice [1 existing, 2 replace, 3 modify, "
                    "4 add, a1/a2 all remaining, q cancel]: "
                ).strip().lower()
            except (EOFError, KeyboardInterrupt):
                return None
            if answer in ("q", "quit", "cancel", ""):
                if answer == "":
                    print_fn("Pick 1-4, or q to cancel the import.")
                    continue
                return None
            if answer in ("a1", "a2"):
                apply_all = int(answer[1])
                resolutions[conflict["index"]] = {
                    "choice": apply_all, "modified": None}
                break
            if answer not in ("1", "2", "3", "4"):
                print_fn("Pick 1, 2, 3, 4, a1, a2 or q.")
                continue
            choice = int(answer)
            modified = None
            if choice == 3:
                modified = prompt_modified(conflict, input_fn,
                                           print_fn)
                if modified is None:
                    return None
            resolutions[conflict["index"]] = {
                "choice": choice, "modified": modified}
            break
    return resolutions
