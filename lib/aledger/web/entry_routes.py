"""web.entry_routes — manual entry API (split like import_routes).

Routes (all mutating, all token/cookie + ACL "write" = owner/editor;
viewer gets 403; archived orgs get 409):
  POST   /api/entry                 add    -> 201 {entry}
  PATCH  /api/entry/<n>             edit   -> 200 {entry, changed}
  DELETE /api/entry/<n>             delete -> 200 {index, changed}
  POST   /api/entry/undo|redo       -> 200 {undone,label,history}
  POST   /api/entry/history         -> 200 {history} (labels/depths)
  POST   /api/entry/<n>/tags        tag/untag -> 200 {entry, changed}
  POST   /api/entry/<n>/note        note set/clear -> 200
  POST   /api/transactions/bulk-edit bulk edit -> 200 {updated, ...}
         (services.bulk_edit; amount/description rejected)
<n> is the 1-based journal index (`aledger entry list`).
Organization: JSON body "organization", else ?organization= /
X-Organization (deprecated household spellings via org_from).
Body fields: description/account/from_account/date/tag/status/
comment (strings; edit-only status is ""/"*"/"!", comment is the
non-tag header comment), amount (decimal string or int — JSON
floats rejected, no float money; edit may set "0.00"), tags
(list of strings; on edit it replaces the tag set), action
"add"|"remove" (tags route). Null means "leave unchanged" on
edit, so status=""/tags=[]/comment="" clear theirs.
Unknown fields are rejected. Errors carry a code + generic message,
never descriptions/amounts/accounts from the journal or body.

Integration (handlers.py, coordinator-owned): in _handle_post,
before the import fallback; likewise _handle_patch/_handle_delete
before their 501s:

    from .entry_routes import handle_entry
    if handle_entry(self, parsed, _org_from):
        return
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs

from ..core.errors import AledgerError
from ..core.logging import redact
from ..entry import logic
from ..services import bulk_edit as _bulk

__all__ = ["handle_entry"]

_ENTRY_RE = re.compile(r"^/api/entry/(\d+)(/tags|/note)?$")
_STATUS = {"bad-input": 400, "bad-date": 400, "usage": 400,
           "not-found": 404, "no-journal": 404, "archived": 409}
_FIELDS = {
    "add": {"organization", "household", "description", "account",
            "amount", "date", "from_account", "tags"},
    "edit": {"organization", "household", "description", "account",
             "amount", "date", "from_account", "status", "tags",
             "comment"},
    "delete": {"organization", "household"},
    "undo": {"organization", "household"},
    "redo": {"organization", "household"},
    "history": {"organization", "household"},
    "tags": {"organization", "household", "tag", "action"},
    "note": {"organization", "household", "note"},
    "bulk": {"organization", "household", "indexes", "fields"},
}
_STR_FIELDS = ("description", "account", "from_account", "date",
               "tag", "status", "comment", "note")


def _route(method: str, path: str):
    """(action, index|None) or None when the path is not ours.
    A known path with a wrong method returns ("method", None)."""
    if path == "/api/entry":
        return ("add", None) if method == "POST" else ("method", None)
    if path == "/api/transactions/bulk-edit":
        return ("bulk", None) if method == "POST" else ("method", None)
    if path in ("/api/entry/undo", "/api/entry/redo",
                "/api/entry/history"):
        action = path.rsplit("/", 1)[1]
        return (action, None) if method == "POST" else ("method", None)
    m = _ENTRY_RE.match(path)
    if m:
        index = int(m.group(1))
        if m.group(2):
            return (m.group(2)[1:], index) if method == "POST" \
                else ("method", None)
        if method == "PATCH":
            return ("edit", index)
        if method == "DELETE":
            return ("delete", index)
        return ("method", None)
    return None


def _validate(action: str, data: dict) -> str | None:
    """Error message or None. Type checks only — value validation
    (amount, account, tag, date) lives in entry.logic."""
    unknown = set(data) - _FIELDS[action]
    if unknown:
        return f"unknown field(s): {', '.join(sorted(unknown))}"
    for field in _STR_FIELDS:
        if field in data and data[field] is not None \
                and not isinstance(data[field], str):
            return f"{field} must be a string"
    if "amount" in data and data["amount"] is not None \
            and not isinstance(data["amount"], (str, int)):
        return "amount must be a decimal string"
    if isinstance(data.get("amount"), bool):
        return "amount must be a decimal string"
    if "tags" in data and data["tags"] is not None:
        if not isinstance(data["tags"], list) or not all(
                isinstance(t, str) for t in data["tags"]):
            return "tags must be a list of strings"
    if action == "add":
        for field in ("description", "account", "amount"):
            if data.get(field) is None:
                return f"{field} is required"
    if action == "edit" and not any(
            data.get(f) is not None
            for f in ("description", "account", "amount", "date",
                      "from_account", "status", "tags",
                      "comment")):
        return "nothing to edit"
    if action == "bulk":
        if not isinstance(data.get("indexes"), list):
            return "indexes must be a list"
        if not isinstance(data.get("fields"), dict):
            return "fields must be an object"
    if action == "note":
        if not isinstance(data.get("note"), str):
            return "note is required (string; '' clears)"
    if action == "tags":
        if not data.get("tag"):
            return "tag is required"
        if data.get("action", "add") not in ("add", "remove"):
            return "action must be 'add' or 'remove'"
    return None


def _dispatch(action: str, index, organization: str, data: dict):
    """(status, payload-without-organization) via entry.logic."""
    if action == "add":
        result = logic.add_transaction(
            organization, description=data["description"],
            account=data["account"], amount=data["amount"],
            date=data.get("date"),
            from_account=data.get("from_account")
            or logic.DEFAULT_FROM_ACCOUNT,
            tags=data.get("tags") or ())
        return 201, {"entry": result["entry"], "changed": True}
    if action == "edit":
        result = logic.edit_transaction(
            organization, index, description=data.get("description"),
            account=data.get("account"), amount=data.get("amount"),
            date=data.get("date"),
            from_account=data.get("from_account"),
            status=data.get("status"), tags=data.get("tags"),
            comment=data.get("comment"))
        return 200, {"entry": result["entry"],
                     "changed": result["changed"]}
    if action == "delete":
        result = logic.delete_transaction(organization, index)
        return 200, {"index": result["index"], "changed": True}
    if action in ("undo", "redo"):
        result = (logic.undo_last if action == "undo"
                  else logic.redo_last)(organization)
        return 200, {"undone": result["undone"],
                     "label": result["label"],
                     "index": result["index"], "changed": True,
                     "history": result["history"]}
    if action == "history":
        return 200, {"history": logic.history_state(organization)}
    if action == "bulk":
        result = _bulk.bulk_edit(organization, data["indexes"],
                                 data["fields"])
        return 200, {k: result[k] for k in (
            "updated", "changed_indexes", "unchanged_indexes",
            "skipped", "fields_changed", "resolved_date",
            "changed")}
    if action == "note":
        result = logic.set_note(organization, index, data["note"])
        return 200, {"entry": result["entry"],
                     "changed": result["changed"],
                     "history": logic.history_state(organization)}
    fn = logic.tag_transaction if data.get("action", "add") == "add" \
        else logic.untag_transaction
    result = fn(organization, index, data["tag"])
    return 200, {"entry": result["entry"],
                 "changed": result["changed"]}


def handle_entry(handler, parsed, org_from) -> bool:
    """Handle one /api/entry* request. True when the path matched
    (response sent), False to fall through to other routes.
    `handler` needs _check_token/_require/_read_json/_json/headers/
    command — the web.handlers.Handler surface."""
    route = _route(getattr(handler, "command", ""), parsed.path)
    if route is None:
        return False
    action, index = route
    if action == "method":
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data, err = handler._read_json()
    if err:
        handler._json(400, {"error": err})
        return True
    err = _validate(action, data)
    if err:
        handler._json(400, {"error": err})
        return True
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, organization, "write")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return True
    try:
        status, payload = _dispatch(action, index, organization, data)
    except AledgerError as exc:
        handler._json(_STATUS.get(exc.code, 500),
                      {"error": redact(exc.message), "code": exc.code})
        return True
    except Exception as exc:  # never leak journal/body content
        handler._error_response(exc)
        return True
    handler._json(status, {"organization": organization, **payload})
    return True
