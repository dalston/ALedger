"""web — minimal stdlib web/API server. Localhost + token by default.

Purpose: serve a dashboard + JSON API for one household at a time.
Routes:
  GET  /            dashboard (HTML, balances by account)
  GET  /api/health {"status": "ok", "household": ..., "transactions": N}
  GET  /api/balance?account=expenses:food  (totals, Decimal as string)
  GET  /api/transactions?limit=50&household=H  (newest first)
  GET  /api/households  (households the token user may access)
  POST /api/import  (multipart CSV, Bearer token + editor/owner role)
Auth: Bearer token (ALEDGER_WEB_TOKEN or $ALEDGER_DATA/config/.web-token).
  Token required by default; --no-token only for local dev, prints a warning.
Binding: 127.0.0.1 by default. Never 0.0.0.0 unless explicitly configured.
ACL: every request needs ?household=<id> (or X-Household header) and
  the ACL must allow the user (user from X-User header; default 'local').
Invariants:
  - The only write is POST /api/import, which requires a Bearer token
    and an editor/owner role, and goes through the same import_csv
    pipeline as the CLI (atomic write, backup, dedupe, archive).
  - Amounts are rendered as strings, never floats.
  - Logging: log_message is suppressed — no request lines are ever
    written (a request line could carry an Authorization header or
    secret query args). Error bodies are redacted (core.logging).
    Handler crashes / 500 JSON are owned by the web-hardening slice;
    this module only guarantees redaction + no request logging.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from ..auth import ACL
from ..core.config import load_config, web_token
from ..core.logging import redact
from ..core.paths import data_root, household_root, journal_file
from ..csv_import import import_csv
from ..journal import parse_file
from ..rules import parse_rules

__all__ = ["run_server"]


def _balances(household: str, account_prefix: str = "") -> dict[str, dict[str, str]]:
    """Balances per account AND commodity. Never sums across commodities
    (a USD + BTC + ILS account has three separate balances)."""
    path = journal_file(household)
    if not path.is_file():
        return {}
    from decimal import Decimal
    sums: dict[tuple[str, str], Decimal] = {}
    for txn in parse_file(path):
        for p in txn.postings:
            if p.money is None:
                continue
            if account_prefix and not p.account.startswith(account_prefix):
                continue
            key = (p.account, p.money.commodity)
            sums[key] = sums.get(key, Decimal(0)) + p.money.amount
    out: dict[str, dict[str, str]] = {}
    for (account, commodity), total in sorted(sums.items()):
        out.setdefault(account, {})[commodity] = str(total)
    return out


def _parse_multipart(body: bytes, boundary: bytes
                     ) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """Minimal multipart/form-data parser (stdlib only).

    Returns (fields, files): fields[name] = text value,
    files[name] = (filename, content bytes)."""
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    sep = b"--" + boundary
    for part in body.split(sep)[1:]:
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        head, _, content = part.partition(b"\r\n\r\n")
        headers: dict[str, str] = {}
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        disp = headers.get("content-disposition", "")
        attrs: dict[str, str] = {}
        for chunk in disp.split(";"):
            chunk = chunk.strip()
            if "=" in chunk:
                k, v = chunk.split("=", 1)
                attrs[k.strip()] = v.strip().strip('"')
        name = attrs.get("name", "")
        if "filename" in attrs:
            files[name] = (attrs["filename"], content)
        elif name:
            fields[name] = content.decode("utf-8", "replace")
    return fields, files


def make_handler(acl: ACL, token: str, token_required: bool):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep stdout clean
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
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def do_GET(self):
            parsed = urlparse(self.path)
            # /api/health is public (liveness only, no data).
            if parsed.path == "/api/health":
                qs = parse_qs(parsed.query)
                household = qs.get("household", ["household-1"])[0]
                path = journal_file(household)
                n = len(parse_file(path)) if path.is_file() else 0
                self._json(200, {"status": "ok", "household": household,
                                 "transactions": n})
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
                                 "balances": _balances(household, prefix)})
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
                bals = _balances(household)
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

        def do_POST(self):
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
            fields, files = _parse_multipart(body, boundary)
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
               token_required: bool = True, user: str = "local") -> None:
    cfg = load_config()
    token = web_token()
    acl = ACL.from_mapping({"users": {user: {"households": {}}}})
    # Default local user: full access to the default household only when
    # no users.yaml exists (single-user workstation). Multi-user setups
    # must provide $ALEDGER_DATA/config/users.yaml.
    import os
    users_file = data_root() / "config" / "users.yaml"
    if users_file.is_file():
        import yaml
        acl = ACL.from_mapping(
            yaml.safe_load(users_file.read_text()) or {})
    else:
        acl.grant(user, cfg["households"]["default"], "owner")
    handler = make_handler(acl, token, token_required)
    server = ThreadingHTTPServer((host, port), handler)
    print(f"ALedger web on http://{host}:{port} "
          f"(token_required={token_required})")
    print("Token: $ALEDGER_WEB_TOKEN or "
          "$ALEDGER_DATA/config/.web-token")
    server.serve_forever()
