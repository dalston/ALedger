"""web.ai_settings_routes — Settings -> AI endpoints API.

GET  /api/ai/settings   priority list + presets (read ACL;
                        viewer view-only)
POST /api/ai/settings   {endpoints, enabled} save (write ACL:
                        owner/editor; viewer 403). Persists to
                        $ALEDGER_DATA/config/aledger.yaml only.
POST /api/ai/endpoints/test {endpoint, model, refresh?}
                        /api/tags probe + model browse (write
                        ACL: it makes the server dial a
                        user-supplied URL, so viewers cannot).
Validation (services.ai_endpoints): http/https only, no
credentials/query/fragment in URLs; nothing secret is logged.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from ..core.logging import redact

__all__ = ["handle_ai_settings"]

_PATHS = {"/api/ai/settings": ("GET", "POST"),
          "/api/ai/endpoints/test": ("POST",)}


def handle_ai_settings(handler, parsed, org_from) -> bool:
    methods = _PATHS.get(parsed.path)
    if methods is None:
        return False
    if getattr(handler, "command", "") not in methods:
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data: dict = {}
    if handler.command == "POST":
        data, err = handler._read_json()
        if err:
            handler._json(400, {"error": err, "code": "bad-input"})
            return True
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    write = handler.command == "POST"
    try:
        handler._require(user, organization,
                         "write" if write else "read")
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc)),
                            "code": "forbidden"})
        return True
    from ..services.ai_endpoints import (
        EndpointError, probe_endpoint, public_endpoints,
        save_endpoints)
    try:
        if parsed.path == "/api/ai/settings" \
                and handler.command == "GET":
            from .handler_base import can_write
            payload = public_endpoints()
            payload["can_write"] = can_write(
                handler, user, organization)
            payload["organization"] = organization
            handler._json(200, payload)
        elif parsed.path == "/api/ai/settings":
            if set(data) - {"organization", "household",
                            "endpoints", "enabled"}:
                raise EndpointError("unknown field(s)")
            if "enabled" in data \
                    and not isinstance(data["enabled"], bool):
                raise EndpointError("enabled must be boolean")
            save_endpoints(data.get("endpoints"),
                           enabled=data.get("enabled", True))
            from .ai_routes import clear_caches
            clear_caches()
            payload = public_endpoints()
            payload.update(can_write=True,
                           organization=organization,
                           saved=True)
            handler._json(200, payload)
        else:
            if set(data) - {"organization", "household",
                            "endpoint", "model", "refresh"}:
                raise EndpointError("unknown field(s)")
            result = probe_endpoint(
                {"endpoint": data.get("endpoint"),
                 "model": data.get("model") or ""},
                refresh=data.get("refresh") is True)
            handler._json(200, result)
    except EndpointError as exc:
        handler._json(400, {"error": str(exc),
                            "code": "bad-input"})
    except Exception as exc:  # never leak config/body content
        handler._error_response(exc)
    return True
