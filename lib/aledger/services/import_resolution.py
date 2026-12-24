"""services.import_resolution — classifications + resolutions
-> appends/replacements/summary (split from import_apply for
the 300-line cap). Choices: 1 existing, 2 replace, 3 modified,
4 add. on_conflict skip|replace|add supplies a default;
ask/None leaves rows unresolved for the chooser. A conflict
against an earlier row in the same file replaces that row's
planned append/replacement, or imports if it was kept/skipped.
"""
from __future__ import annotations

from ..journal import Transaction
from .import_conflict_values import build_modified

__all__ = ["resolve_plan"]


def resolve_plan(classifications, incoming: dict, existing: list,
                 bank_account: str, *, resolutions=None,
                 on_conflict: str | None = None,
                 included: dict | None = None) -> dict:
    """Classifications + resolutions -> appends/replacements/
    summary. on_conflict skip|replace|add = default choice;
    ask/None leaves unresolved. included False never blocks."""
    resolutions = resolutions or {}
    included = included or {}
    default = {"skip": 1, "replace": 2, "add": 4}.get(on_conflict)
    appended: dict[int, Transaction] = {}
    replacements: dict[int, Transaction] = {}
    target: dict[int, tuple] = {}
    summary = dict.fromkeys(
        ("exact_skipped", "conflicts", "kept_existing", "replaced",
         "modified", "added_not_duplicate", "clean_added",
         "excluded"), 0)
    unresolved = []
    for item in classifications:
        index, kind = item["index"], item["kind"]
        new = incoming[index]
        if kind == "exact":
            summary["exact_skipped"] += 1
            target[index] = ("none", None)
            continue
        if included.get(index, True) is False:
            summary["excluded"] += 1
            target[index] = ("none", None)
            continue
        if kind == "clean":
            appended[index] = new
            target[index] = ("append", index)
            summary["clean_added"] += 1
            continue
        summary["conflicts"] += 1
        resolution = resolutions.get(index)
        choice = resolution["choice"] if resolution else default
        if choice is None:
            unresolved.append(index)
            target[index] = ("none", None)
            continue
        if choice == 1:
            summary["kept_existing"] += 1
            target[index] = ("none", None)
            continue
        if choice == 4:
            appended[index] = new
            target[index] = ("append", index)
            summary["added_not_duplicate"] += 1
            continue
        existing_index = item.get("existing_index")
        incoming_index = item.get("existing_incoming_index")
        old = existing[existing_index] \
            if existing_index is not None else incoming[incoming_index]
        repl = new if choice == 2 else build_modified(
            old, new, (resolution or {}).get("modified"),
            bank_account)
        summary["replaced" if choice == 2 else "modified"] += 1
        if existing_index is not None:
            replacements[existing_index] = repl
            target[index] = ("journal", existing_index)
        else:
            prior = target.get(incoming_index, ("none", None))
            if prior[0] == "append":
                appended[prior[1]] = repl
                target[index] = prior
            elif prior[0] == "journal":
                replacements[prior[1]] = repl
                target[index] = prior
            else:  # earlier row was kept/skipped: import this one
                appended[index] = repl
                target[index] = ("append", index)
    summary["appended"] = len(appended)
    summary["replacements"] = len(replacements)
    summary["imported"] = summary["clean_added"] \
        + summary["added_not_duplicate"] + summary["replaced"] \
        + summary["modified"]
    return {"appends": [appended[i] for i in sorted(appended)],
            "replacements": replacements, "summary": summary,
            "unresolved": unresolved}

