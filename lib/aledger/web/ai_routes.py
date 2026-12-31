"""web.ai_routes — POST /api/ai/suggest (proposals) +
POST /api/ai/auto-assign {index|indexes} (write ACL; applies
at confidence threshold, one undo; services.ai_assign).
Multi-select: each entry determined individually. With
{"async": true} the run is a cancellable job (202 {job_id,
completed, total}); GET /api/ai/auto-assign/jobs/<id> polls
progress/result, POST .../jobs/<id>/cancel cancels before
the single commit (nothing written).

Body: {"description": "..."} XOR {"descriptions": ["...", ...]},
optional "candidates": ["expenses:...", ...] (default: the
organization's own expenses:/income: leaf accounts), optional
"allow_new": bool, optional "per_item": bool (with descriptions:
one proposal per description instead of one common account),
optional "organization"/"household" like every other route.
Response 200: {"organization", "applied": false, "suggestion":
{suggestion, confidence, source: "ai", rationale, is_new, cached}}
or, per_item, "suggestions": [...] aligned with the input.

Auth/ACL decision: token/cookie required (401 JSON without), then
ACL "read" — a viewer MAY request a proposal. Rationale: this is
read-only compute; it mutates nothing (applied is always false and
there is no write path in this module), and a viewer can already
read the descriptions via /api/transactions. Requiring "read" (not
mere token) still stops the endpoint being a free LLM proxy and
stops probing another organization's account list. Applying a
proposal stays on the existing write-gated routes (entry/edit),
so viewer read-only enforcement is unchanged.

Privacy: only description(s) + candidates reach the local model
(ai.suggest scrubs amounts/long digit runs; no balances/history).
Logs are counts only, and only in --verbose. Errors carry a stable
code + generic message + hint; never the description.
Error map: bad-input 400, ollama-unreachable / ollama-model-missing
/ ollama-disabled 503 (code distinguishes them; hint says start vs
`ollama pull <model>` vs enable), ai-invalid-output 502,
ollama-error 502. Unknown body fields are rejected (edit_routes
convention). Suggestions are cached per organization for the server
session (memory only) so repeats cost no model call.

Integration (handlers.py, coordinator — not owned by this slice):
in _handle_post, beside the edit_routes dispatch:
    from .ai_routes import handle_ai
    if handle_ai(self, parsed, self._org_from):
        return
(POST only; other verbs on the path get 405 from handle_ai, so no
GET/PATCH/DELETE wiring is needed, but adding it there too is
harmless.) Also add the route to the handlers.py docstring list.
"""
from __future__ import annotations

import re
import sys
from urllib.parse import parse_qs

from ..ai.suggest import (SuggestionCache, SuggestError,
                          default_candidates, suggest_category,
                          suggest_each)
from ..core.logging import redact
__all__ = ["handle_ai", "clear_caches"]
_PATH = "/api/ai/suggest"
_ASSIGN_PATH = "/api/ai/auto-assign"
_HEALTH_PATH = "/api/ai/health"
_FIELDS = {"organization", "household", "description",
           "descriptions", "candidates", "allow_new", "per_item",
           "ai_operation_id"}
_STATUS = {"bad-input": 400, "ollama-unreachable": 503,
           "ollama-model-missing": 503, "ollama-disabled": 503,
           "ai-invalid-output": 502, "ollama-error": 502,
           "ai-cancelled": 409}
# Per-organization session caches (memory only; descriptions are
# never persisted). Keyed by org so one org's proposals can never
# be served to another, even with identical candidates.
_CACHES: dict[str, SuggestionCache] = {}

def clear_caches() -> None:
    """Drop all session suggestion caches (tests / config reload)."""
    _CACHES.clear()
    from .ai_assign_jobs import clear_jobs
    clear_jobs()

_JOB_RE = re.compile(
    r"^/api/ai/auto-assign/jobs/([0-9a-f]+)(/cancel)?$")
_OP_RE = re.compile(r"^/api/ai/operations/([0-9a-f]+)/cancel$")

def _validate(data: dict) -> str | None:
    """Error message or None. Type/shape checks only; the message
    never echoes a description or candidate value."""
    unknown = set(data) - _FIELDS
    if unknown:
        return f"unknown field(s): {', '.join(sorted(unknown))}"
    has_one, has_many = "description" in data, "descriptions" in data
    if has_one == has_many:
        return "send exactly one of description / descriptions"
    if has_one and (not isinstance(data["description"], str)
                    or not data["description"].strip()):
        return "description is required (non-empty string)"
    if has_many:
        descs = data["descriptions"]
        if not isinstance(descs, list) or not descs or any(
                not isinstance(d, str) or not d.strip() for d in descs):
            return "descriptions must be a non-empty list of strings"
    if "candidates" in data:
        cands = data["candidates"]
        if not isinstance(cands, list) or any(
                not isinstance(c, str) or not c.strip() for c in cands):
            return "candidates must be a list of account strings"
    for field in ("allow_new", "per_item"):
        if field in data and not isinstance(data[field], bool):
            return f"{field} must be a boolean"
    if data.get("per_item") and not has_many:
        return "per_item needs descriptions (list)"
    return None


def handle_ai(handler, parsed, org_from, client_factory=None) -> bool:
    """Handle POST /api/ai/suggest. True when the path matched
    (response sent), False to fall through. `handler` needs the
    web.handlers surface (_check_token/_require/_read_json/_json/
    headers/command/verbose). `client_factory` (tests only) is a
    zero-arg callable returning a chat(prompt)->str client; default
    builds one from config per request (cheap; no connection)."""
    job_match = _JOB_RE.match(parsed.path)
    op_match = _OP_RE.match(parsed.path)
    if parsed.path not in (_PATH, _ASSIGN_PATH, _HEALTH_PATH) \
            and not job_match and not op_match:
        return False
    if op_match:
        from .ai_operations import handle_cancel
        return handle_cancel(handler, parsed, org_from, op_match)
    if job_match:
        from .ai_assign_jobs import handle_job
        return handle_job(handler, parsed, org_from, job_match)
    if parsed.path == _HEALTH_PATH:
        if getattr(handler, "command", "") != "GET":
            handler._json(405, {"error": "method not allowed"})
            return True
        if not handler._check_token():
            return True
        from ..services.ollama_health import ollama_health
        handler._json(200, ollama_health())
        return True
    if getattr(handler, "command", "") != "POST":
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data, err = handler._read_json()
    if err:
        handler._json(400, {"error": err})
        return True
    assign = parsed.path == _ASSIGN_PATH
    if assign:
        unknown = set(data) - {"organization", "household",
                               "index", "indexes", "async",
                               "ai_operation_id"}
        indexes = data.get("indexes") or (
            [data["index"]] if "index" in data else None)
        if unknown or not isinstance(indexes, list) or not indexes \
                or ("async" in data
                    and not isinstance(data["async"], bool)):
            handler._json(400, {"error": "send index or indexes",
                                "code": "bad-input"})
            return True
    else:
        err = _validate(data)
        if err:
            handler._json(400, {"error": err, "code": "bad-input"})
            return True
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    try:  # suggest=read-only compute; auto-assign writes
        handler._require(user, organization,
                         "write" if assign else "read")
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc))})
        return True
    from .ai_operations import finish as _op_finish
    from .ai_operations import register as _op_register
    op_id = data.get("ai_operation_id")
    op_event = _op_register(op_id, organization, user)
    cancelled = op_event.is_set if op_event else None
    if assign:
        from ..core.errors import AledgerError
        from ..entry import logic as _logic
        from ..services.ai_assign import ai_auto_assign
        cache = _CACHES.setdefault(organization,
                                   SuggestionCache())
        try:
            client = client_factory() if client_factory else None
            if client is None and not data.get("async") \
                    and cancelled is not None:
                from ..ai.suggest import client_from_config
                client = client_from_config(cancelled=cancelled)
            if data.get("async"):
                from .ai_assign_jobs import start_job
                view = start_job(organization, user, indexes,
                                 client=client, cache=cache)
                handler._json(202, view)
                return True
            result = ai_auto_assign(
                organization, indexes, client=client,
                cache=cache, cancelled=cancelled)
        except SuggestError as exc:
            _op_finish(op_id)
            handler._json(_STATUS.get(exc.code, 502),
                          {"error": exc.message, "code": exc.code,
                           "hint": exc.hint,
                           "ai_events": list(getattr(
                               client, "events", []) or [])})
            return True
        except AledgerError as exc:
            handler._json(409 if exc.code == "archived" else 400,
                          {"error": redact(exc.message),
                           "code": exc.code})
            return True
        except Exception as exc:
            handler._error_response(exc)
            return True
        _op_finish(op_id)
        handler._json(200, {"organization": organization,
                            **result,
                            "history": _logic.history_state(
                                organization)})
        return True
    descriptions = data.get("descriptions") or [data["description"]]
    candidates = data.get("candidates") \
        or default_candidates(organization)
    allow_new = bool(data.get("allow_new"))
    per_item = bool(data.get("per_item"))
    if getattr(handler, "verbose", False):  # counts only, no text
        print(f"ai suggest: descriptions={len(descriptions)} "
              f"candidates={len(candidates)} per_item={per_item} "
              f"allow_new={allow_new}", file=sys.stderr)
    cache = _CACHES.setdefault(organization, SuggestionCache())
    try:
        client = client_factory() if client_factory else None
        if client is None:
            from ..ai.suggest import client_from_config
            client = client_from_config(cancelled=cancelled)
        if per_item:
            # One determination per description; one entry's
            # failure is an aligned error object, never a
            # failed batch (fatal codes repeat per remaining
            # entry without more model calls via cache-less
            # short-circuit below).
            suggestions = []
            fatal = None
            for desc in descriptions:
                if fatal is not None:
                    suggestions.append(dict(fatal))
                    continue
                try:
                    one = suggest_each(
                        [desc], candidates, client=client,
                        allow_new=allow_new, cache=cache)[0]
                    suggestions.append(one.to_dict())
                except SuggestError as exc:
                    entry = {"suggestion": None, "confidence": 0,
                             "source": "ai", "rationale": "",
                             "is_new": False, "cached": False,
                             "error": exc.message,
                             "code": exc.code, "hint": exc.hint}
                    suggestions.append(entry)
                    if exc.code in ("ollama-unreachable",
                                    "ollama-model-missing",
                                    "ollama-disabled",
                                    "ai-cancelled"):
                        fatal = entry
            payload = {"organization": organization,
                       "applied": False,
                       "ai_used": getattr(client, "used", None),
                       "ai_events": list(getattr(
                           client, "events", []) or []),
                       "suggestions": suggestions}
        else:
            found = suggest_category(descriptions, candidates,
                                     client=client,
                                     allow_new=allow_new, cache=cache)
            payload = {"organization": organization, "applied": False,
                       "ai_used": found.ai_used,
                       "ai_events": list(found.ai_events),
                       "suggestion": found.to_dict()}
    except SuggestError as exc:
        _op_finish(op_id)
        handler._json(_STATUS.get(exc.code, 502),
                      {"error": exc.message, "code": exc.code,
                       "hint": exc.hint,
                       "ai_events": list(getattr(
                           client, "events", []) or [])})
        return True
    except Exception as exc:  # never leak body/journal content
        _op_finish(op_id)
        handler._error_response(exc)
        return True
    _op_finish(op_id)
    handler._json(200, payload)
    return True
