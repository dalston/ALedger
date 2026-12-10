"""web.handlers — HTTP handler factory (dashboard + JSON API).

Routes (org CRUD in web.org_routes.OrgRoutesMixin): GET / (dashboard),
/api/health, /api/balance, /api/transactions, /api/organizations[/<id>]
(GET/POST/PATCH/DELETE, archive/restore), POST /api/import.
Deprecated aliases: GET /api/households, ?household= / X-Household.
Auth: Bearer token. ACL: ?organization=<id> (or X-Organization) +
  X-User (default 'local'); single-user mode (no users.yaml): local
  owns every org on disk.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from ..auth import ACL
from ..core.config import load_config
from ..core.paths import journal_file, organization_root
from ..csv_import import import_csv
from ..journal import parse_file
from ..org import organization_exists, require_writable
from ..rules import parse_rules
from .org_routes import OrgRoutesMixin
from .util import balances, parse_multipart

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
        def log_message(self, *args):  # keep stdout clean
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
            if token_required:
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {token}":
                    return None
            qs = parse_qs(urlparse(self.path).query)
            organization = _org_from(qs, self.headers)
            user = self.headers.get("X-User", "local")
            return user, organization

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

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
            if token_required:
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {token}":
                    self._json(401, {"error":
                                     "unauthorized: Bearer token required"})
                    return False
            return True

        def _org_id_from_path(self, parsed) -> str | None:
            """Org id from /api/organizations/<id>[/...], else None."""
            rest = parsed.path[len("/api/organizations/"):]
            parts = [p for p in rest.split("/") if p]
            return parts if parts else None

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/api/health":
                qs = parse_qs(parsed.query)
                organization = _org_from(qs, self.headers)
                path = journal_file(organization)
                n = len(parse_file(path)) if path.is_file() else 0
                self._json(200, {"status": "ok",
                                 "organization": organization,
                                 "household": organization,
                                 "transactions": n})
                return
            auth = self._auth()
            if auth is None:
                self._json(401, {"error": "unauthorized: Bearer token required"})
                return
            user, organization = auth
            qs = parse_qs(parsed.query)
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
                bals = balances(organization)
                rows = "".join(
                    f"<tr><td>{a}</td><td>{c}: {v}</td></tr>"
                    for a, by_cur in bals.items()
                    for c, v in by_cur.items())
                html = (f"<!doctype html><title>ALedger — {organization}</title>"
                        f"<h1>ALedger — {organization}</h1>"
                        f"<table>{rows}</table>")
                self._send(200, html.encode(), "text/html")
                return
            self._json(404, {"error": "not found"})

        def do_POST(self):
            parsed = urlparse(self.path)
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
            if parsed.path != "/api/import":
                self._json(501, {"error": "not implemented"})
                return
            if not self._check_token():
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json(400, {"error": "bad Content-Length"})
                return
            body = self.rfile.read(length) if length else b""
            ctype = self.headers.get("Content-Type", "")
            if "multipart/form-data" not in ctype or "boundary=" not in ctype:
                self._json(400, {"error":
                                 "multipart/form-data with a CSV file "
                                 "is required"})
                return
            boundary = ctype.split("boundary=", 1)[1].strip().encode()
            fields, files = parse_multipart(body, boundary)
            qs = parse_qs(parsed.query)
            organization = _org_from(qs, self.headers, fields)
            user = self.headers.get("X-User", "local")
            try:
                self._require(user, organization, "write")
                require_writable(organization)
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
                return
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            if "file" not in files:
                self._json(400, {"error": "no file part in upload"})
                return
            filename, content = files["file"]
            jpath = journal_file(organization)
            if not jpath.is_file():
                self._json(400, {"error":
                                 f"no journal for organization {organization!r}; "
                                 "run: aledger init --example"})
                return
            hroot = organization_root(organization)
            upload = hroot / "import" / (filename or "upload.csv")
            upload.parent.mkdir(parents=True, exist_ok=True)
            upload.write_bytes(content)
            rules_path = hroot / "rules" / "prosperity.rules"
            rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
                if rules_path.is_file() else parse_rules("")
            try:
                result = import_csv(upload, jpath, rules, write=True)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, {"organization": organization,
                             "household": organization,
                             "imported": result["imported"],
                             "skipped_duplicates":
                                 result["skipped_duplicates"],
                             "uncategorised": result["uncategorised"],
                             "archived_to": result["archived_to"],
                             "preview": result["preview"]})
            return

        def do_PATCH(self):
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/organizations/"):
                parts = self._org_id_from_path(parsed)
                if parts and len(parts) == 1:
                    user = self.headers.get("X-User", "local")
                    self.handle_org_patch(user, parts[0])
                    return
            self._json(501, {"error": "not implemented"})

        def do_DELETE(self):
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/organizations/"):
                parts = self._org_id_from_path(parsed)
                if parts and len(parts) == 1:
                    user = self.headers.get("X-User", "local")
                    self.handle_org_delete(user, parts[0])
                    return
            self._json(501, {"error": "not implemented"})

    Handler.acl = acl
    Handler.single_user = single_user
    return Handler
