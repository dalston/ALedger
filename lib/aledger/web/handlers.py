"""web.handlers — HTTP handler factory + dispatch.

Pages (original-POC parity, web.shell/views/parity_routes):
  GET / /budget /burndown /transactions /calendar /workflows
Static: GET /static/* (whitelist, web.static_routes, pre-auth
  so the login page is styled; assets carry no data).
API: /api/health, /api/balance, /api/transactions,
  /api/organizations[/<id>] (web.org_routes), POST /api/import,
  /api/entry* (web.entry_routes), POST /api/recategorize,
  POST /api/accounts/rename, GET /api/calendar
  (web.edit_routes), POST /api/agent, POST /api/workflows/run,
  GET /api/report (web.parity_routes).
Deprecated aliases: GET /api/households, ?household= / X-Household.
Auth: Bearer token or login cookie. ACL: ?organization=<id>
  (or X-Organization) + X-User (default 'local'); single-user
  mode: local owns every org on disk. Shared helpers live in
  web.handler_base (this module stays under 300 lines).
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from ..auth import ACL
from ..core.config import load_config
from ..core.paths import journal_file
from ..journal import parse_file
from .handler_base import HandlerBase
from .login import LOGIN_HTML, cookie_name, handle_login
from .org_routes import OrgRoutesMixin
from .parity_routes import PAGE_PATHS, handle_page, handle_parity_api
from .static_routes import handle_static
from ..services.accounts import balances
from .util import token_ok

__all__ = ["make_handler"]


def make_handler(acl: ACL, token: str, token_required: bool,
                 verbose: bool = False, single_user: bool = False):
    class Handler(OrgRoutesMixin, HandlerBase, BaseHTTPRequestHandler):
        def _handle_get(self):
            parsed = urlparse(self.path)
            if handle_static(self, parsed):
                return
            from .journal_routes import handle_journal
            if handle_journal(self, parsed):
                return
            if parsed.path == "/accounts":
                q = ("?" + parsed.query) if parsed.query else ""
                self._send(303, b"", "text/plain",
                           {"Location": "/assign" + q})
                return
            if parsed.path == "/api/health":
                # No ?organization= -> configured default org.
                # Shared verdict: degraded always carries a
                # populated journal_error + next_command.
                qs = parse_qs(parsed.query)
                organization = self._org_from(qs, self.headers)
                from ..services.journal_health import journal_health
                verdict = journal_health(organization)
                self._json(200, {**verdict,
                                 "household": organization})
                return
            if (parsed.path in PAGE_PATHS
                    or parsed.path in ("/login", "/files", "/journal")) \
                    and token_required \
                    and not token_ok(self.headers, token):
                # Browser, no token: login page (200 HTML), not
                # 401 JSON — browsers cannot send Bearer on
                # navigation. API clients still get 401 JSON.
                accept = self.headers.get("Accept", "")
                if "text/html" in accept or parsed.path == "/login":
                    self._send(200, LOGIN_HTML.encode(),
                               "text/html; charset=utf-8",
                               {"Cache-Control": "no-store"})
                    return
            from .ai_settings_routes import handle_ai_settings
            if handle_ai_settings(self, parsed, self._org_from):
                return
            if handle_parity_api(self, parsed, self._org_from):
                return
            from .rules_routes import handle_rules
            if handle_rules(self, parsed, self._org_from):
                return
            from .ai_routes import handle_ai
            if handle_ai(self, parsed, self._org_from):
                return
            if parsed.path == "/api/import/files":
                from .import_routes import handle_import
                handle_import(self, parsed, self._org_from)
                return
            auth = self._auth()
            if auth is None:
                self._json(401, {"error":
                                 "unauthorized: Bearer token required"})
                return
            user, organization = auth
            qs = parse_qs(parsed.query)
            from .rules_routes import handle_rules
            if handle_rules(self, parsed, self._org_from):
                return
            from .edit_routes import handle_edit
            if handle_edit(self, parsed, self._org_from):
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
                                 "balances": balances(organization,
                                                      prefix)})
                return
            if parsed.path == "/api/transactions":
                try:
                    limit = int(qs.get("limit", ["50"])[0])
                except ValueError:
                    self._json(400,
                               {"error": "limit must be an integer"})
                    return
                limit = max(1, min(limit, 500))
                path = journal_file(organization)
                txns = parse_file(path) if path.is_file() else []
                out = [{"date": str(t.date),
                        "description": t.description,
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
            if handle_page(self, parsed, user, organization):
                return
            self._json(404, {"error": "not found"})

        def _handle_post(self):
            parsed = urlparse(self.path)
            from .journal_routes import handle_journal
            if handle_journal(self, parsed):
                return
            if parsed.path == "/login":
                handle_login(self, token)
                return
            if parsed.path == "/logout":
                from .degraded import clear_cookie
                self._send(303, b"", "text/plain",
                           {"Set-Cookie": [
                               f"{cookie_name}=; HttpOnly; "
                               "SameSite=Strict; Path=/; Max-Age=0",
                               clear_cookie()],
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
            from .ai_settings_routes import handle_ai_settings
            if handle_ai_settings(self, parsed, self._org_from):
                return
            from .demo_routes import handle_demo
            if handle_demo(self, parsed, self._org_from):
                return
            if handle_parity_api(self, parsed, self._org_from):
                return
            from .assign_routes import handle_assign
            if handle_assign(self, parsed, self._org_from):
                return
            from .rules_routes import handle_rules
            if handle_rules(self, parsed, self._org_from):
                return
            from .ai_routes import handle_ai
            if handle_ai(self, parsed, self._org_from):
                return
            from .edit_routes import handle_edit
            if handle_edit(self, parsed, self._org_from):
                return
            from .entry_routes import handle_entry
            if handle_entry(self, parsed, self._org_from):
                return
            from .import_routes import handle_import
            handle_import(self, parsed, self._org_from)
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
            if handle_edit(self, parsed, self._org_from):
                return
            from .entry_routes import handle_entry
            if handle_entry(self, parsed, self._org_from):
                return
            self._json(404, {"error": "not found"})

        def _handle_delete(self):
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/organizations/"):
                parts = self._org_id_from_path(parsed)
                if parts and len(parts) == 1:
                    user = self.headers.get("X-User", "local")
                    self.handle_org_delete(user, parts[0])
                    return
            from .edit_routes import handle_edit
            if handle_edit(self, parsed, self._org_from):
                return
            from .entry_routes import handle_entry
            if handle_entry(self, parsed, self._org_from):
                return
            self._json(404, {"error": "not found"})

    Handler.do_GET = lambda self: self._safe("GET", self._handle_get)
    Handler.do_POST = lambda self: self._safe(
        "POST", self._handle_post)
    Handler.do_PATCH = lambda self: self._safe(
        "PATCH", self._handle_patch)
    Handler.do_DELETE = lambda self: self._safe(
        "DELETE", self._handle_delete)

    Handler.acl = acl
    Handler.token = token
    Handler.token_required = token_required
    Handler.verbose = verbose
    Handler.single_user = single_user
    Handler.default_org = load_config()["organizations"]["default"]
    return Handler
