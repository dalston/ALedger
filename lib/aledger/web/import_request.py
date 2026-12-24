"""web.import_request — strict import request parsing.
Row overrides + duplicate-conflict resolutions. Types are
checked strictly: a string "false" include, a numeric account
or a bogus conflict choice must 400, never silently import.
"account" is the field; "category" is a legacy alias.
Resolutions: {index: {choice 1-4, modified {...}}} or a list
of {index, choice, modified}; modified values are validated
by services.import_conflicts.build_modified at confirm.
"""
from __future__ import annotations

__all__ = ["overrides", "conflict_resolutions"]


def overrides(data):
    """({index: override}, None) or (None, error). Strict types:
    a string "false" include or a numeric account must 400,
    never silently import or 500. bool is not an index.
    "account" is the field; "category" is a legacy alias."""
    rows = data.get("rows")
    if rows is not None:
        if not isinstance(rows, list):
            return None, "rows must be a list"
        out = {}
        for r in rows:
            if not isinstance(r, dict) \
                    or not isinstance(r.get("index"), int) \
                    or isinstance(r.get("index"), bool) \
                    or r["index"] < 0:
                return None, "each row needs a non-negative " \
                    "integer index"
            for key in ("account", "category"):
                if key in r and r[key] is not None \
                        and not isinstance(r[key], str):
                    return None, "row account must be a string"
            if "include" in r and not isinstance(r["include"], bool):
                return None, "row include must be true or false"
            out[r["index"]] = {k: r[k] for k in
                               ("account", "category", "include")
                               if k in r}
        return out, None
    cats = data.get("accounts", data.get("categories"))
    if cats is None:
        return {}, None
    if not isinstance(cats, dict) or not all(
            isinstance(v, str) for v in cats.values()):
        return None, "accounts must map index to account string"
    return cats, None

def conflict_resolutions(data):
    """(resolutions dict|None, on_conflict|None, error|None)."""
    raw = data.get("conflict_resolutions",
                   data.get("resolutions"))
    on_conflict = data.get("on_conflict")
    if on_conflict is not None and on_conflict not in (
            "skip", "replace", "add", "ask"):
        return None, None, "on_conflict must be skip, replace, add or ask"
    if raw is None:
        return None, on_conflict, None
    if isinstance(raw, list):
        items = [(r.get("index"), r) for r in raw
                 if isinstance(r, dict)]
        if len(items) != len(raw):
            return None, None, "each resolution needs an index"
        raw = dict(items)
    if not isinstance(raw, dict):
        return None, None, "conflict_resolutions must be an object"
    out = {}
    for key, value in raw.items():
        try:
            index = int(key)
        except (TypeError, ValueError):
            return None, None, "resolution index is invalid"
        if isinstance(value, (int, str)) and not isinstance(
                value, bool):
            value = {"choice": value}
        if not isinstance(value, dict):
            return None, None, "resolution must be an object"
        choice = value.get("choice", value.get("resolution"))
        if isinstance(choice, str) and choice.strip().isdigit():
            choice = int(choice.strip())
        if choice not in (1, 2, 3, 4, "existing", "replace",
                          "modified", "add"):
            return None, None, "conflict choice must be 1, 2, 3 or 4"
        modified = value.get("modified")
        if modified is not None and not isinstance(modified, dict):
            return None, None, "modified values must be an object"
        out[index] = {"choice": choice, "modified": modified}
    return out, on_conflict, None
