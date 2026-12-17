"""web.degraded — "ignore errors and continue" session flag.

When the journal does not parse, the HTML error page offers
Open Journal Editor / Ignore errors and continue. Ignore sets
a SESSION cookie (no Max-Age/Expires: dies with the browser
session, cleared on logout, never persisted across logins).
While set, journal-dependent pages/APIs render a degraded
notice/banner instead of 422 (handler_base funnel), and every
rendered page carries a visible banner with Revoke / fix now.
The editor routes never consult this flag: they must work
regardless of journal state.
"""
from __future__ import annotations

from .html import esc

__all__ = ["IGNORE_COOKIE", "ignore_errors", "set_cookie",
           "clear_cookie", "banner_html", "degraded_html",
           "degraded_json"]

IGNORE_COOKIE = "aledger-ignore-errors"


def ignore_errors(headers) -> bool:
    for part in headers.get("Cookie", "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == IGNORE_COOKIE and value == "1":
            return True
    return False


def set_cookie() -> str:
    # Session cookie on purpose: no Max-Age / Expires.
    return (f"{IGNORE_COOKIE}=1; HttpOnly; SameSite=Strict; "
            "Path=/")


def clear_cookie() -> str:
    return (f"{IGNORE_COOKIE}=; HttpOnly; SameSite=Strict; "
            "Path=/; Max-Age=0")


def banner_html() -> str:
    return ('<div class="degraded-banner" role="alert">'
            "<strong>Degraded:</strong> journal errors are being "
            "ignored for this session; figures may be missing. "
            '<a href="/journal">Fix now in Journal Editor</a> · '
            '<form method="post" action="/journal/revoke" '
            'class="degraded-revoke">'
            '<button type="submit">Revoke ignore</button>'
            "</form></div>")


def degraded_json(code: str, message: str, hint: str) -> dict:
    return {"degraded": True, "error": code, "code": code,
            "message": message, "hint": hint,
            "balances": {}, "transactions": []}


def degraded_html(code: str, message: str, hint: str) -> bytes:
    """App page shell as far as possible without journal data."""
    css = "".join(
        f'<link rel="stylesheet" href="/static/{n}.css">'
        for n in ("themes", "layout", "components",
                  "responsive", "journal"))
    nav = "".join(
        f'<a class="nav-btn" href="{p}">{label}</a>'
        for label, p in (
            ("Dashboards", "/"), ("Budget", "/budget"),
            ("Burn-down", "/burndown"),
            ("Transactions", "/transactions"),
            ("Calendar", "/calendar"),
            ("Workflows", "/workflows"), ("Rules", "/rules"),
            ("Import", "/import"), ("Journal", "/journal")))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>hl — ALedger (degraded)</title>{css}
<script src="/static/theme.js"></script></head>
<body><div id="app"><header id="header">
<span class="logo">hl <small>ALedger</small></span>
<nav class="nav" aria-label="Primary">{nav}</nav></header>
{banner_html()}
<main class="degraded-main"><section class="login-card">
<h1>Journal data unavailable</h1>
<p role="alert">{esc(code)}: {esc(message)}</p>
<p>Hint: {esc(hint)}</p>
<p>This page needs the journal, which does not parse yet.
Nothing was changed. Fix the reported line in the editor,
then revoke the ignore flag.</p>
<p><a href="/journal">Open Journal Editor</a> ·
<a href="/api/health">Health check</a></p>
</section></main></div></body></html>""".encode()
