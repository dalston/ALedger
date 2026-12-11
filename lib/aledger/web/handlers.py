"""web.handlers — HTTP handler factory (dashboard + JSON API).

Routes (org CRUD in web.org_routes.OrgRoutesMixin): GET / (dashboard),
/api/health, /api/balance, /api/transactions, /api/organizations[/<id>]
(GET/POST/PATCH/DELETE, archive/restore), POST /api/import,
/api/entry* (web.entry_routes), POST /api/recategorize,
POST /api/categories/rename, GET /api/calendar (web.edit_routes).
Deprecated aliases: GET /api/households, ?household= / X-Household.
Auth: Bearer token. ACL: ?organization=<id> (or X-Organization) +
  X-User (default 'local'); single-user mode (no users.yaml): local
  owns every org on disk.
"""
from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from ..auth import ACL
from ..core.config import load_config
from ..core.paths import journal_file
from ..journal import parse_file
from ..org import organization_exists
from .login import LOGIN_HTML, cookie_name, handle_login
from .org_routes import OrgRoutesMixin
from .util import balances, token_ok

__all__ = ["make_handler"]


def make_handler(acl: ACL, token: str, token_required: bool,
                 verbose: bool = False, single_user: bool = False):
    default_org = load_config()["organizations"]["default"]

    def _org_from(qs: dict, headers, fields: dict | None = None) -> str:
        """?organization=/X-Organization, else deprecated ?household=/
        X-Household (note in --verbose only)."""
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
            if verbose:
                import sys
                print("deprecated: ?household= / X-Household is "
                      "deprecated; use ?organization= / X-Organization",
                      file=sys.stderr)
            return legacy
        return default_org

    class Handler(OrgRoutesMixin, BaseHTTPRequestHandler):
        def log_message(self, *args):  # suppressed by default
            if not verbose:
                return
            # Request line only, query stripped (it can carry account
            # names); to stderr, never stdout.
            try:
                print(f"{args[0].split('?')[0]}", file=sys.stderr)
            except Exception:
                pass

        def _require(self, user: str, organization: str,
                     action: str) -> None:
            """ACL check; single-user mode: local owns every org on disk."""
            if single_user and user == "local" \
                    and organization_exists(organization):
                return
            acl.require(user, organization, action)

        def _can_create(self, user: str) -> bool:
            if single_user and user == "local":
                return True
            return any(role == "owner"
                       for role in acl.grants.get(user, {}).values())

        def _auth(self) -> tuple[str, str] | None:
            if token_required and not token_ok(self.headers, token):
                return None
            qs = parse_qs(urlparse(self.path).query)
            organization = _org_from(qs, self.headers)
            user = self.headers.get("X-User", "local")
            return user, organization

        def _send(self, code: int, body: bytes, ctype: str,
                  headers: dict | None = None):
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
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
            if token_required and not token_ok(self.headers, token):
                self._json(401, {"error":
                                 "unauthorized: Bearer token required"})
                return False
            return True

        def _org_id_from_path(self, parsed) -> str | None:
            """Org id from /api/organizations/<id>[/...], else None."""
            rest = parsed.path[len("/api/organizations/"):]
            parts = [p for p in rest.split("/") if p]
            return parts if parts else None

        def _handle_get(self):
            parsed = urlparse(self.path)
            if parsed.path == "/api/health":
                qs = parse_qs(parsed.query)
                organization = _org_from(qs, self.headers)
                path = journal_file(organization)
                n, journal_ok = 0, False
                if path.is_file():
                    try:
                        n = len(parse_file(path))
                        journal_ok = True
                    except Exception:
                        n, journal_ok = 0, False
                self._json(200, {"status": "ok",
                                 "organization": organization,
                                 "household": organization,
                                 "transactions": n,
                                 "journal_ok": journal_ok})
                return
            if parsed.path in ("/", "/index.html", "/login") \
                    and token_required \
                    and not token_ok(self.headers, token):
                # Browser, no token: a login page (200 HTML), not a
                # 401 JSON body — browsers cannot send Bearer on
                # navigation. API clients (Accept: application/json
                # or curl) still get the 401 JSON below.
                accept = self.headers.get("Accept", "")
                if "text/html" in accept or parsed.path == "/login":
                    self._send(200, LOGIN_HTML.encode(), "text/html")
                    return
            auth = self._auth()
            if auth is None:
                self._json(401, {"error": "unauthorized: Bearer token required"})
                return
            user, organization = auth
            qs = parse_qs(parsed.query)
            from .edit_routes import handle_edit
            if handle_edit(self, parsed, _org_from):
                return
            if parsed.path == "/api/organizations":
                self.handle_org_list(user, qs)
                return
            if parsed.path == "/api/households":
                self.handle_org_list_legacy(user, qs)
                return
            if parsed.path.startswith("/api/organizations/"):
                parts = self._org_id_from_path(parsed)
                if not parts or len(parts) != 1:
                    self._json(404, {"error": "not found"})
                    return
                self.handle_org_get(user, parts[0])
                return
            try:
                self._require(user, organization, "read")
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
                return
            if parsed.path == "/api/balance":
                prefix = qs.get("account", [""])[0]
                self._json(200, {"organization": organization,
                                 "household": organization,
                                 "balances": balances(organization, prefix)})
                return
            if parsed.path == "/api/transactions":
                try:
                    limit = int(qs.get("limit", ["50"])[0])
                except ValueError:
                    self._json(400, {"error": "limit must be an integer"})
                    return
                limit = max(1, min(limit, 500))
                path = journal_file(organization)
                txns = parse_file(path) if path.is_file() else []
                out = [{"date": str(t.date), "description": t.description,
                        "postings": [{"account": p.account,
                                      "amount": str(p.money.amount)
                                      if p.money else None,
                                      "commodity": p.money.commodity
                                      if p.money else None}
                                     for p in t.postings]}
                       for t in reversed(txns[-limit:])]
                self._json(200, {"organization": organization,
                                 "household": organization,
                                 "transactions": out})
                return
            if parsed.path in ("/", "/index.html"):
                from .dashboard import render_dashboard
                from .dashboard_data import build_dashboard_data
                data = build_dashboard_data(organization)
                html = render_dashboard(
                    data["org_display"], data["balances"],
                    data["summary"], data["monthly"], data["budget"],
                    data["transactions"], data["journal_ok"],
                    data["organizations"])
                self._send(200, html.encode(), "text/html")
                return
            self._json(404, {"error": "not found"})

        def _handle_post(self):
            parsed = urlparse(self.path)
            if parsed.path == "/login":
                handle_login(self, token)
                return
            if parsed.path == "/logout":
                self._send(303, b"", "text/plain",
                           {"Set-Cookie": f"{cookie_name}=; HttpOnly; "
                            "SameSite=Strict; Path=/; Max-Age=0",
                            "Location": "/login"})
                return
            if parsed.path == "/api/organizations":
                user = self.headers.get("X-User", "local")
                self.handle_org_create(user)
                return
            if parsed.path.startswith("/api/organizations/"):
                parts = self._org_id_from_path(parsed)
                if parts and len(parts) == 2 \
                        and parts[1] in ("archive", "restore"):
                    user = self.headers.get("X-User", "local")
                    self.handle_org_action(user, parts[0], parts[1])
                    return
                self._json(404, {"error": "not found"})
                return
            from .edit_routes import handle_edit
            if handle_edit(self, parsed, _org_from):
                return
            from .entry_routes import handle_entry
            if handle_entry(self, parsed, _org_from):
                return
            from .import_routes import handle_import
            handle_import(self, parsed, _org_from)
            return

        def _handle_patch(self):
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/organizations/"):
                parts = self._org_id_from_path(parsed)
                if parts and len(parts) == 1:
                    user = self.headers.get("X-User", "local")
                    self.handle_org_patch(user, parts[0])
                    return
            from .edit_routes import handle_edit
            if handle_edit(self, parsed, _org_from):
                return
            from .entry_routes import handle_entry
            if handle_entry(self, parsed, _org_from):
                return
            self._json(501, {"error": "not implemented"})

        def _handle_delete(self):
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/organizations/"):
                parts = self._org_id_from_path(parsed)
                if parts and len(parts) == 1:
                    user = self.headers.get("X-User", "local")
                    self.handle_org_delete(user, parts[0])
                    return
            from .edit_routes import handle_edit
            if handle_edit(self, parsed, _org_from):
                return
            from .entry_routes import handle_entry
            if handle_entry(self, parsed, _org_from):
                return
            self._json(501, {"error": "not implemented"})

        def _safe(self, verb, fn):
            try:
                fn()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:  # never a bare connection reset
                if verbose:
                    print(f"{verb} {self.path.split('?')[0]} -> 500 "
                          f"({type(exc).__name__})", file=sys.stderr)
                try:
                    self._json(500, {"error": "internal_error"})
                except (BrokenPipeError, ConnectionResetError):
                    pass

    Handler.do_GET = lambda self: self._safe("GET", self._handle_get)
    Handler.do_POST = lambda self: self._safe("POST", self._handle_post)
    Handler.do_PATCH = lambda self: self._safe("PATCH", self._handle_patch)
    Handler.do_DELETE = lambda self: self._safe("DELETE", self._handle_delete)

    Handler.acl = acl
    Handler.single_user = single_user
    return Handler

