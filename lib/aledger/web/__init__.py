"""web — minimal stdlib web/API server. Localhost + token by default.

Purpose: serve a dashboard + JSON API for one household at a time.
Routes:
  GET  /            dashboard (HTML, balances by account)
  GET  /api/health {"status": "ok", "household": ..., "transactions": N,
                    "journal_ok": bool}
  GET  /api/balance?account=expenses:food  (totals, Decimal as string)
  GET  /api/transactions?limit=50&household=H  (newest first)
  GET  /api/households  (households the token user may access)
  POST /api/import  (multipart CSV, Bearer token + editor/owner role)
Auth: Bearer token (ALEDGER_WEB_TOKEN or $ALEDGER_DATA/config/.web-token).
  Token required by default; --no-token only for local dev, prints a warning.
Binding: 127.0.0.1 by default (native). Inside Docker the image defaults
  to 0.0.0.0 (ALEDGER_WEB_HOST / ALEDGER_IN_DOCKER): Docker port-mapping
  forwards to the container's eth0, not its loopback, so a 127.0.0.1 bind
  inside the container resets proxied connections. Host exposure is still
  limited by the -p mapping (127.0.0.1:8080:8080 in docker-compose.yml).
ACL: every request needs ?household=<id> (or X-Household header) and
  the ACL must allow the user (user from X-User header; default 'local').
Errors: any unexpected handler failure returns 500
  {"error": "internal_error"} — never a stack trace, never journal
  content, never a bare connection reset. In verbose mode
  (ALEDGER_WEB_VERBOSE=1) only the exception class + route are logged
  to stderr; exception messages are never logged because they can embed
  raw journal lines (descriptions, amounts, accounts).
Invariants:
  - The only write is POST /api/import, which requires a Bearer token
    and an editor/owner role, and goes through the same import_csv
    pipeline as the CLI (atomic write, backup, dedupe, archive).
  - Amounts are rendered as strings, never floats.
  - /api/health never raises, even on a missing/corrupt journal.
  - Logging: log_message is suppressed by default — no request lines
    are ever written (a request line could carry an Authorization
    header or secret query args). Error bodies are redacted
    (core.logging).
"""
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from ..auth import ACL
from ..core.config import load_config, web_token
from ..core.logging import redact
from ..core.paths import data_root, household_root, journal_file
from ..csv_import import import_csv
from ..journal import parse_file
from ..rules import parse_rules
from .balances import balances
from .multipart import parse_multipart

__all__ = ["run_server"]


def make_handler(acl: ACL, token: str, token_required: bool,
                 verbose: bool = False):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep stdout clean
            if not verbose:
                return
            # Request line only, query string stripped (it can carry
            # account names); to stderr, never stdout.
            msg = (args[0] % args[1:]) if len(args) > 1 else str(args[0])
            try:
                line = msg.split('"')[1]
                sys.stderr.write(
                    f"web: {line.split()[1].split('?')[0]}\n")
            except (IndexError, ValueError):
                pass

        def _auth(self) -> tuple[str, str] | None:
            if token_required:
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {token}":
                    return None
            qs = parse_qs(urlparse(self.path).query)
            household = (qs.get("household", [None])[0]
                         or self.headers.get("X-Household", "household-1"))
            user = self.headers.get("X-User", "local")
            return user, household

        def _send(self, code: int, body: bytes, ctype: str):
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # client went away; nothing to return to

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _internal_error(self, method: str, exc: Exception) -> None:
            # Log only the exception class + route in verbose mode.
            # Never str(exc): journal errors embed raw journal lines.
            if verbose:
                route = urlparse(self.path).path
                sys.stderr.write(
                    f"web: {method} {route} -> 500 "
                    f"({type(exc).__name__})\n")
            try:
                self._json(500, {"error": "internal_error"})
            except Exception:
                pass  # connection already dead

        def do_GET(self):
            try:
                self._do_GET()
            except Exception as exc:  # noqa: BLE001 — wrapper: 500, not reset
                self._internal_error("GET", exc)

        def do_POST(self):
            try:
                self._do_POST()
            except Exception as exc:  # noqa: BLE001 — wrapper: 500, not reset
                self._internal_error("POST", exc)

        def _do_GET(self):
            parsed = urlparse(self.path)
            # /api/health is public (liveness only, no data) and must
            # never raise: a missing/corrupt journal reports
            # journal_ok=false with 0 transactions, still HTTP 200.
            if parsed.path == "/api/health":
                qs = parse_qs(parsed.query)
                household = qs.get("household", ["household-1"])[0]
                path = journal_file(household)
                if path.is_file():
                    try:
                        n = len(parse_file(path))
                        ok = True
                    except Exception:
                        n, ok = 0, False
                else:
                    n, ok = 0, False
                self._json(200, {"status": "ok", "household": household,
                                 "transactions": n, "journal_ok": ok})
                return
            auth = self._auth()
            if auth is None:
                self._json(401, {"error": "unauthorized: Bearer token required"})
                return
            user, household = auth
            try:
                acl.require(user, household, "read")
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
                return
            qs = parse_qs(parsed.query)
            if parsed.path == "/api/balance":
                prefix = qs.get("account", [""])[0]
                self._json(200, {"household": household,
                                 "balances": balances(household, prefix)})
                return
            if parsed.path == "/api/households":
                # Households the token user may access (ACL grants).
                # Sorted by id; role is the user's role on that household.
                grants = acl.grants.get(user, {})
                out = [{"household": h, "role": grants[h]}
                       for h in sorted(grants)]
                self._json(200, {"user": user, "households": out})
                return
            if parsed.path == "/api/transactions":
                try:
                    limit = int(qs.get("limit", ["50"])[0])
                except ValueError:
                    self._json(400, {"error": "limit must be an integer"})
                    return
                limit = max(1, min(limit, 500))
                path = journal_file(household)
                txns = parse_file(path) if path.is_file() else []
                # Newest first: journal is chronological, so take the
                # last `limit` and reverse.
                out = [{"date": str(t.date), "description": t.description,
                        "postings": [{"account": p.account,
                                      "amount": str(p.money.amount)
                                      if p.money else None,
                                      "commodity": p.money.commodity
                                      if p.money else None}
                                     for p in t.postings]}
                       for t in reversed(txns[-limit:])]
                self._json(200, {"household": household,
                                 "transactions": out})
                return
            if parsed.path in ("/", "/index.html"):
                bals = balances(household)
                rows = "".join(
                    f"<tr><td>{a}</td><td>{c}: {v}</td></tr>"
                    for a, by_cur in bals.items()
                    for c, v in by_cur.items())
                html = (f"<!doctype html><title>ALedger — {household}</title>"
                        f"<h1>ALedger — {household}</h1>"
                        f"<table>{rows}</table>")
                self._send(200, html.encode(), "text/html")
                return
            self._json(404, {"error": "not found"})

        def _do_POST(self):
            parsed = urlparse(self.path)
            if parsed.path != "/api/import":
                self._json(501, {"error": "not implemented"})
                return
            if token_required:
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {token}":
                    self._json(401, {"error":
                                     "unauthorized: Bearer token required"})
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
            household = (fields.get("household")
                         or qs.get("household", [None])[0]
                         or self.headers.get("X-Household", "household-1"))
            user = self.headers.get("X-User", "local")
            try:
                acl.require(user, household, "write")
            except PermissionError as exc:
                self._json(403, {"error": str(exc)})
                return
            if "file" not in files:
                self._json(400, {"error": "no file part in upload"})
                return
            filename, content = files["file"]
            jpath = journal_file(household)
            if not jpath.is_file():
                self._json(400, {"error":
                                 f"no journal for household {household!r}; "
                                 "run: aledger init --example"})
                return
            hroot = household_root(household)
            upload = hroot / "import" / (filename or "upload.csv")
            upload.parent.mkdir(parents=True, exist_ok=True)
            upload.write_bytes(content)
            rules_path = hroot / "rules" / "prosperity.rules"
            rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
                if rules_path.is_file() else parse_rules("")
            try:
                result = import_csv(upload, jpath, rules, write=True)
            except ValueError as exc:
                # Redacted: an import error can embed CSV/journal
                # content (descriptions, amounts, accounts).
                self._json(400, {"error": redact(str(exc))})
                return
            self._json(200, {"household": household,
                             "imported": result["imported"],
                             "skipped_duplicates":
                                 result["skipped_duplicates"],
                             "uncategorised": result["uncategorised"],
                             "archived_to": result["archived_to"],
                             "preview": result["preview"]})
            return

    return Handler


def run_server(host: str = "127.0.0.1", port: int = 8080,
               token_required: bool = True, user: str = "local",
               verbose: bool | None = None) -> None:
    if verbose is None:
        verbose = os.environ.get("ALEDGER_WEB_VERBOSE", "").strip().lower() \
            in ("1", "true", "yes")
    cfg = load_config()
    token = web_token()
    acl = ACL.from_mapping({"users": {user: {"households": {}}}})
    # Default local user: full access to the default household only when
    # no users.yaml exists (single-user workstation). Multi-user setups
    # must provide $ALEDGER_DATA/config/users.yaml.
    users_file = data_root() / "config" / "users.yaml"
    if users_file.is_file():
        import yaml
        acl = ACL.from_mapping(
            yaml.safe_load(users_file.read_text()) or {})
    else:
        acl.grant(user, cfg["households"]["default"], "owner")
    handler = make_handler(acl, token, token_required, verbose=verbose)
    server = ThreadingHTTPServer((host, port), handler)
    bound_host, bound_port = server.server_address
    print(f"ALedger web on http://{host}:{port} "
          f"(bound {bound_host}:{bound_port}, "
          f"token_required={token_required})")
    if host == "0.0.0.0":
        print("ALedger web: listening on all interfaces (container mode); "
              "host exposure is limited by the Docker -p mapping.")
    print("Token: $ALEDGER_WEB_TOKEN or "
          "$ALEDGER_DATA/config/.web-token")
    server.serve_forever()
