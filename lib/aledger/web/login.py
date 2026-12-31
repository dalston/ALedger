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

__all__ = ["LOGIN_HTML", "handle_login", "cookie_name"]

cookie_name = "aledger-token"

# Same static stylesheets as the parity pages, so the login page
# looks like the app it signs into (original POC shell language).
LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AL — ALedger sign in</title><link rel="icon" type="image/svg+xml" href="/favicon.svg"><link rel="apple-touch-icon" href="/favicon.svg">
<link rel="stylesheet" href="/static/themes.css?v=aiendpoints1">
<link rel="stylesheet" href="/static/layout.css?v=aiendpoints1">
<link rel="stylesheet" href="/static/components.css?v=aiendpoints1">
<link rel="stylesheet" href="/static/responsive.css?v=aiendpoints1">
<script src="/static/theme.js?v=aiendpoints1"></script></head>
<body><main class="login-wrap"><section class="login-card">
<div class="logo">AL <small>ALedger</small></div>
<h1>ALedger</h1>
<p>Enter the web token to continue.</p>
<p>Token: <code>$ALEDGER_WEB_TOKEN</code> or
<code>$ALEDGER_DATA/config/.web-token</code></p>
<form id="f" method="post" action="/login">
<input id="t" name="token" type="password"
 autocomplete="current-password" placeholder="web token" autofocus>
<button>Sign in</button></form>
<p id="err" class="err" role="alert"></p>
</section></main>
<script src="/static/login.js?v=aiendpoints1" defer></script>
</body></html>"""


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
