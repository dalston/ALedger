"""web.demo_routes — POST /api/demo/reset.

Resets ONLY the Demo organization to the synthetic example
dataset (prior Demo state -> trash/organizations/). Token +
write ACL on the Demo org; body must carry {"confirm": true}
(the UI confirmation prompt). Real organizations untouched.
"""
from __future__ import annotations

from ..core.logging import redact

__all__ = ["handle_demo"]


def handle_demo(handler, parsed, org_from) -> bool:
    if parsed.path != "/api/demo/reset":
        return False
    if getattr(handler, "command", "") != "POST":
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data, err = handler._read_json()
    if err:
        handler._json(400, {"error": err, "code": "bad-input"})
        return True
    if set(data) - {"organization", "household", "confirm"}:
        handler._json(400, {"error": "unknown field(s)",
                            "code": "bad-input"})
        return True
    if data.get("confirm") is not True:
        handler._json(400, {
            "error": "Demo reset needs confirmation",
            "code": "bad-input",
            "hint": "confirm in the prompt, then retry"})
        return True
    from ..services.demo import DEMO_ID, reset_demo
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, DEMO_ID, "write")
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc)),
                            "code": "forbidden"})
        return True
    try:
        result = reset_demo()
    except Exception as exc:
        handler._error_response(exc)
        return True
    handler._json(200, {"organization": DEMO_ID, "reset": True,
                        "transactions": result["transactions"],
                        "trashed_to": result["trashed_to"]})
    return True
