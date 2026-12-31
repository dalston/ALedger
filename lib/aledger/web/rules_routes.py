"""web.rules_routes — Rules tab API (GUI editor over .rules).

Routes (token/cookie gated like web.edit_routes; reads need ACL
"read", mutations "write" so viewers get 403; archived 409):
  GET  /api/rules/files    basenames in org rules/ + rule counts
  GET  /api/rules?file=N   rules, accounts (legacy alias:
                           categories), aggregated journal
                           descriptions (live match counts),
                           conflicts, hash, can_write, can_undo
  POST /api/rules/save     {file, rules:[{id,pattern,account,
                           comment?}] (order = priority; comment
                           absent preserves, "" clears),
                           base_hash?, confirm_conflicts?}
  POST /api/rules/undo     {file} restore newest backup
File work (confinement, round-trip render, backup, atomic
write, re-parse) is rules.store; validation is rules.checks.
Logs carry counts only — never patterns or accounts.
Integration (handlers.py): handle_rules(self, parsed,
_org_from) in GET and POST, before the entry/import fallback.
"""
from __future__ import annotations

from .handler_base import can_write

import sys
from urllib.parse import parse_qs

from ..core.logging import redact
from ..rules.checks import (check_account, validate_comment,
                            validate_pattern)
from ..rules.document import RuleItem
from ..rules.store import (StoreError, list_rule_files,
                           load_rules_file, save_rules_file,
                           undo_rules_file)

__all__ = ["handle_rules"]

_ROUTES = {"/api/rules/files": "GET", "/api/rules": "GET",
           "/api/rules/save": "POST", "/api/rules/undo": "POST",
           "/api/rules/ai-suggest": "POST"}
_STATUS = {"bad-input": 400, "not-found": 404, "stale": 409,
           "conflict": 409, "archived": 409, "internal": 500}
_MAX_RULES = 5000


def _log(handler, verb: str, **counts) -> None:
    if getattr(handler, "verbose", False):
        print("rules " + verb + " " + " ".join(
            f"{k}={v}" for k, v in counts.items()),
            file=sys.stderr)


def _submitted(data: dict):
    """(list[RuleItem], error-dict|None). Per-row errors carry
    index+field+reason so the GUI can point at the bad row."""
    raw = data.get("rules")
    if not isinstance(raw, list) or len(raw) > _MAX_RULES:
        return None, {"error": "rules must be a list",
                      "code": "bad-input"}
    rules, errors = [], []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict) or set(entry) - {
                "id", "pattern", "account", "comment"}:
            errors.append({"index": i, "field": "rule",
                           "error": "malformed rule"})
            continue
        pattern, account = entry.get("pattern"), \
            entry.get("account")
        pattern = pattern.strip() if isinstance(pattern, str) \
            else pattern
        account = account.strip() if isinstance(account, str) \
            else account
        for field_name, value, check in (
                ("pattern", pattern, validate_pattern),
                ("account", account, check_account)):
            problem = check(value)
            if problem:
                errors.append({"index": i, "field": field_name,
                               "error": problem})
        rid = entry.get("id")
        if rid is not None and (not isinstance(rid, int)
                                or isinstance(rid, bool)):
            errors.append({"index": i, "field": "id",
                           "error": "id must be an integer or null"})
            rid = None
        comment = entry.get("comment")  # absent -> preserve
        problem = validate_comment(comment)
        if problem:
            errors.append({"index": i, "field": "comment",
                           "error": problem})
        rules.append(RuleItem(rid, pattern or "", account or "",
                              comment.strip()
                              if isinstance(comment, str)
                              else None))
    if errors:
        return None, {"error": "invalid rules",
                      "code": "bad-input", "errors": errors}
    return rules, None


def _payload(handler, user, organization, name) -> dict:
    payload = load_rules_file(organization, name)
    payload["can_write"] = can_write(handler, user, organization)
    return payload


def handle_rules(handler, parsed, org_from) -> bool:
    """True when this module owned the request (response sent).
    Handler surface: _check_token/_require/_read_json/_json/
    headers/command — same duck type as web.edit_routes."""
    method = _ROUTES.get(parsed.path)
    if method is None:
        return False
    if getattr(handler, "command", "") != method:
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    qs = parse_qs(parsed.query)
    data: dict = {}
    if method == "POST":
        data, err = handler._read_json()
        if err:
            handler._json(400, {"error": err})
            return True
        if set(data) - {"organization", "household", "file",
                        "rules", "base_hash", "confirm_conflicts",
                        "period", "offset", "begin", "end",
                        "month", "range", "search", "account",
                        "ai_operation_id"}:
            handler._json(400, {"error": "unknown field(s)"})
            return True
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, organization,
                         "write" if method == "POST" else "read")
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc))})
        return True
    try:
        if parsed.path == "/api/rules/files":
            files = list_rule_files(organization)
            _log(handler, "files", files=len(files))
            handler._json(200, {"organization": organization,
                                "files": files})
        elif parsed.path == "/api/rules":
            name = qs.get("file", [None])[0]
            files = list_rule_files(organization)
            if not name and files:
                name = files[0]["file"]
            if not name:
                handler._json(200, {
                    "organization": organization, "file": None,
                    "files": [], "rules": [], "accounts": [],
                    "categories": [],
                    "descriptions": [], "conflicts": [],
                    "cross_file_conflicts": [],
                    "can_write": can_write(handler, user,
                                            organization),
                    "can_undo": False})
            else:
                payload = _payload(handler, user, organization,
                                   name)
                _log(handler, "load", rules=len(payload["rules"]))
                handler._json(200, payload)
        elif parsed.path == "/api/rules/save":
            submitted, problem = _submitted(data)
            if problem:
                handler._json(400, problem)
                return True
            result = save_rules_file(
                organization, data.get("file"), submitted,
                base_hash=data.get("base_hash"),
                confirm_conflicts=
                data.get("confirm_conflicts") is True)
            _log(handler, "save", rules=len(submitted),
                 **result["diff"]["counts"],
                 conflicts=len(result["conflicts"]))
            payload = _payload(handler, user, organization,
                               data.get("file"))
            payload.update(result)
            payload["can_undo"] = True
            handler._json(200, payload)
        elif parsed.path == "/api/rules/ai-suggest":
            # Ask AI: analyze uncategorized in the current
            # period/account/search scope; proposals only,
            # accepted ones edit unsaved GUI state (Save
            # diff writes). Write ACL: viewer disabled.
            from ..ai.suggest import default_candidates
            from ..services.rules_suggest import suggest_rules
            from .parity_data import build_page_data
            submitted, problem = _submitted(
                {"rules": data.get("rules") or []})
            if problem:
                handler._json(400, problem)
                return True
            qs = {k: str(data[k]) for k in
                  ("period", "offset", "begin", "end",
                   "month", "range", "search")
                  if data.get(k) not in (None, "")}
            qs["account"] = [a for a in
                             data.get("account") or []
                             if isinstance(a, str)]
            page = build_page_data(organization, qs)
            txns = [t for _i, t in
                    page.get("chart_pairs") or []]
            existing = [{"id": r.id, "pattern": r.pattern,
                         "account": r.account}
                        for r in submitted]
            accounts = sorted(
                set(default_candidates(organization)) |
                {r["account"] for r in existing if r["account"]})
            from .ai_operations import finish, register
            op_id = data.get("ai_operation_id")
            event = register(op_id, organization, user)
            try:
                result = suggest_rules(
                    txns, existing, accounts,
                    cancelled=event.is_set if event else None)
            finally:
                finish(op_id)
            _log(handler, "ai-suggest",
                 proposals=len(result["proposals"]),
                 uncategorized=result["uncategorized"])
            handler._json(200, {"organization": organization,
                                "file": data.get("file"),
                                **result})
        else:
            result = undo_rules_file(organization,
                                     data.get("file"))
            _log(handler, "undo", rules=result["rules"])
            payload = _payload(handler, user, organization,
                               data.get("file"))
            payload.update(result)
            handler._json(200, payload)
    except StoreError as exc:
        handler._json(_STATUS.get(exc.code, 500),
                      {"error": exc.message, "code": exc.code,
                       **exc.extra})
    except ValueError:
        handler._json(422, {"error": "rules file does not parse; "
                            "fix it as text first",
                            "code": "unparseable"})
    except Exception as exc:
        handler._error_response(exc)
    return True
