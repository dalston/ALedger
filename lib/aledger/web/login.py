"""web.login — browser login page + cookie login.

Purpose: a browser hitting GET / with no token must get a login page
(200 HTML), not a 401 JSON body — browsers cannot send a Bearer
header on navigation. Flow:
  GET / (no token, Accept: text/html) -> login page
  POST /login {token} -> 200 + Set-Cookie: aledger-token=... (HttpOnly,
    SameSite=Strict, Path=/) -> browser reloads / as a dashboard
  GET /logout -> clear cookie, redirect to /login
API clients are unaffected: /api/* still returns 401 JSON, and the
Bearer header still works everywhere. The cookie value is the same
web token; it is never logged (see core/logging).
"""
from __future__ import annotations

import hmac
from urllib.parse import parse_qs

from .dashboard import login_css

__all__ = ["LOGIN_HTML", "handle_login", "cookie_name"]

cookie_name = "aledger-token"

# Same stylesheet as the dashboard (web/dashboard.SHARED_CSS), so
# the login page looks like the app it signs into.
LOGIN_HTML = (
    "<!doctype html><meta charset=utf-8>"
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    f"<style>{login_css()}</style>"
    "<title>ALedger — sign in</title>"
    "<h1>ALedger</h1>"
    "<p>Enter the web token to continue.</p>"
    "<p>Token: <code>$ALEDGER_WEB_TOKEN</code> or "
    "<code>$ALEDGER_DATA/config/.web-token</code></p>"
    '<form id="f" method="post" action="/login">'
    '<input id="t" name="token" type="password" '
    'autocomplete="current-password" placeholder="web token" autofocus>'
    "<button>Sign in</button></form>"
    '<p id="err"></p>'
    "<script>"
    "document.getElementById('f').addEventListener('submit', async (e) => {"
    "  e.preventDefault();"
    "  const token = document.getElementById('t').value;"
    "  const r = await fetch('/login', {method: 'POST',"
    "    headers: {'Content-Type': 'application/json'},"
    "    body: JSON.stringify({token})});"
    "  if (r.ok) { location.href = '/'; }"
    "  else { document.getElementById('err').textContent ="
    "    'Wrong token — try again.'; }"
    "});"
    "</script>"
)


def handle_login(handler, token: str) -> None:
    """POST /login: validate the token, set the cookie, return JSON."""
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        handler._json(400, {"error": "bad Content-Length"})
        return
    body = handler.rfile.read(length) if length else b""
    supplied = ""
    ctype = handler.headers.get("Content-Type", "")
    if "application/json" in ctype:
        try:
            import json
            supplied = json.loads(body or b"{}").get("token", "")
        except (ValueError, TypeError):
            supplied = ""
    else:
        supplied = parse_qs(body.decode("utf-8", "replace")
                            ).get("token", [""])[0]
    if not isinstance(supplied, str) or not hmac.compare_digest(
            supplied, token):
        handler._json(401, {"error": "unauthorized: Bearer token required"})
        return
    headers = {"Set-Cookie": f"{cookie_name}={token}; HttpOnly; "
                             "SameSite=Strict; Path=/"}
    if "application/json" in ctype:
        handler._send(200, b'{"ok": true}', "application/json", headers)
    else:
        handler._send(303, b"", "text/plain",
                      {**headers, "Location": "/"})
