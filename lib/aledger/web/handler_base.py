"""web.handler_base — shared handler surface (split from handlers).

Auth/ACL/send/json helpers as a mixin; make_handler sets the
class attributes (acl, token, token_required, verbose,
single_user, default_org). Route modules duck-type exactly
these names — do not rename. Token is never logged.
"""
from __future__ import annotations

import json
import sys
from urllib.parse import parse_qs, urlparse

from ..org import organization_exists
from .util import token_ok

__all__ = ["HandlerBase", "can_write"]


class HandlerBase:
    acl = None
    token = ""
    token_required = True
    verbose = False
    single_user = False
    default_org = "organization-1"

    def log_message(self, *args):  # suppressed by default
        if not self.verbose:
            return
        # Request line only, query stripped (it can carry account
        # names); to stderr, never stdout.
        try:
            print(f"{args[0].split('?')[0]}", file=sys.stderr)
        except Exception:
            pass

    def _org_from(self, qs: dict, headers,
                  fields: dict | None = None) -> str:
        """?organization=/X-Organization, else deprecated
        ?household=/X-Household (note in --verbose only)."""
        fields = fields or {}
        org = (fields.get("organization")
               or qs.get("organization", [None])[0]
               or headers.get("X-Organization"))
        if org:
            return org
        legacy = (fields.get("household")
                  or qs.get("household", [None])[0]
                  or headers.get("X-Household"))
        if legacy:
            if self.verbose:
                print("deprecated: ?household= / X-Household is "
                      "deprecated; use ?organization= / "
                      "X-Organization", file=sys.stderr)
            return legacy
        return self.default_org

    def _require(self, user: str, organization: str,
                 action: str) -> None:
        """ACL check; single-user: local owns every org on disk."""
        if self.single_user and user == "local" \
                and organization_exists(organization):
            return
        self.acl.require(user, organization, action)

    def _can_create(self, user: str) -> bool:
        if self.single_user and user == "local":
            return True
        return any(role == "owner"
                   for role in self.acl.grants.get(user, {}).values())

    def _auth(self) -> tuple[str, str] | None:
        if self.token_required and not token_ok(self.headers,
                                                 self.token):
            return None
        qs = parse_qs(urlparse(self.path).query)
        organization = self._org_from(qs, self.headers)
        user = self.headers.get("X-User", "local")
        return user, organization

    def _send(self, code: int, body: bytes, ctype: str,
              headers: dict | None = None):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                for value in (v if isinstance(v, list) else [v]):
                    self.send_header(k, value)
            self.end_headers()
            if body:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, "bad Content-Length"
        body = self.rfile.read(length) if length else b""
        if not body:
            return {}, None
        try:
            data = json.loads(body)
        except (ValueError, TypeError):
            return None, "body must be JSON"
        if not isinstance(data, dict):
            return None, "body must be a JSON object"
        return data, None

    def _check_token(self) -> bool:
        if self.token_required and not token_ok(self.headers,
                                                 self.token):
            self._json(401, {"error":
                             "unauthorized: Bearer token required"})
            return False
        return True

    def _org_id_from_path(self, parsed) -> list | None:
        rest = parsed.path[len("/api/organizations/"):]
        parts = [p for p in rest.split("/") if p]
        return parts if parts else None

    def _error_response(self, exc, verb=""):
        """Coded JSON, or HTML page for browser page loads.
        Always logs one redacted line (docker logs)."""
        from .errors import error_body, error_html, log_error
        status, body = error_body(exc)
        log_error(verb or getattr(self, "command", "?"),
                  self.path, status, body["code"], exc,
                  verbose=self.verbose)
        accept = self.headers.get("Accept", "")
        path = self.path.split("?")[0]
        # Ignore-errors session flag: degraded notice, not 422.
        # Editor/API file routes are exempt (always reachable).
        if body["code"] in ("bad-journal", "bad-rules") \
                and not path.startswith(
                    ("/files", "/journal", "/api/files", "/api/lint")):
            from .degraded import (degraded_html, degraded_json,
                                   ignore_errors)
            if ignore_errors(self.headers):
                if path.startswith("/api/"):
                    self._json(200, degraded_json(
                        body["code"], body["message"],
                        body["hint"]))
                else:
                    self._send(200, degraded_html(
                        body["code"], body["message"],
                        body["hint"]),
                        "text/html; charset=utf-8",
                        {"Cache-Control": "no-store"})
                return
        try:
            if "text/html" in accept \
                    and not path.startswith("/api/"):
                self._send(status, error_html(
                    status, body["code"], body["message"],
                    body["hint"]), "text/html; charset=utf-8",
                    {"Cache-Control": "no-store"})
            else:
                self._json(status, body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _safe(self, verb, fn):
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # never a bare connection reset
            self._error_response(exc, verb)


def can_write(handler, user: str, organization: str) -> bool:
    """True when the ACL allows write; never raises."""
    try:
        handler._require(user, organization, "write")
        return True
    except PermissionError:
        return False
