"""web.ai_operations — cancellable synchronous AI operations.

The browser generates an operation id per AI request and sends
it as `ai_operation_id`; the route registers it here bound to
org+user, and the global "using AI" icon cancels through
POST /api/ai/operations/<id>/cancel. The FailoverClient checks
the event between attempts and abandons an in-flight attempt,
so a cancelled operation writes nothing partial. In-memory
only; ids are client-generated hex, pruned by age.
"""
from __future__ import annotations

import re
import threading
import time

__all__ = ["register", "finish", "cancel", "handle_cancel",
           "valid_id", "clear"]

_LOCK = threading.Lock()
_OPS: dict[str, dict] = {}
_ID_RE = re.compile(r"^[0-9a-f]{16,64}$")
_TTL = 600


def valid_id(value) -> bool:
    return isinstance(value, str) and bool(_ID_RE.match(value))


def _prune(now: float) -> None:
    for oid in [k for k, v in _OPS.items()
                if now - v["started"] > _TTL]:
        del _OPS[oid]


def register(op_id, organization: str, user: str):
    """-> threading.Event cancel flag, or None for bad/absent
    id (operation simply is not server-cancellable)."""
    if not valid_id(op_id):
        return None
    event = threading.Event()
    with _LOCK:
        _prune(time.time())
        _OPS[op_id] = {"organization": organization,
                       "user": user, "event": event,
                       "started": time.time()}
    return event


def finish(op_id) -> None:
    if valid_id(op_id):
        with _LOCK:
            _OPS.pop(op_id, None)


def cancel(op_id, organization: str, user: str) -> bool:
    with _LOCK:
        _prune(time.time())
        op = _OPS.get(op_id) if valid_id(op_id) else None
        if op is None or op["organization"] != organization \
                or op["user"] != user:
            return False
        op["event"].set()
        return True


def clear() -> None:
    with _LOCK:
        _OPS.clear()


def handle_cancel(handler, parsed, org_from, match) -> bool:
    """POST /api/ai/operations/<id>/cancel (token + read ACL;
    bound to the org+user that started the operation)."""
    from urllib.parse import parse_qs
    from ..core.logging import redact
    if getattr(handler, "command", "") != "POST":
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data, err = handler._read_json()
    if err:
        handler._json(400, {"error": err})
        return True
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, organization, "read")
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc))})
        return True
    if not cancel(match.group(1), organization, user):
        handler._json(404, {"error": "no such AI operation",
                            "code": "not-found"})
        return True
    handler._json(200, {"cancelled": True})
    return True
