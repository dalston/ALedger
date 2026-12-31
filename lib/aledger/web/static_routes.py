"""web.static_routes — whitelist static asset serving.

Assets contain no data/secrets, so they are served before auth
(the login page needs its CSS/JS). User input is never joined
to a filesystem path: only the fixed whitelist below resolves.
ETag + Cache-Control; If-None-Match -> 304.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

__all__ = ["handle_static", "STATIC_FILES"]

_DIR = Path(__file__).parent / "static"
STATIC_FILES = {
    # AL site icon (pre-auth; login/error pages link it too).
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/static/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/static/themes.css": ("themes.css", "text/css; charset=utf-8"),
    "/static/layout.css": ("layout.css", "text/css; charset=utf-8"),
    "/static/components.css": (
        "components.css", "text/css; charset=utf-8"),
    "/static/responsive.css": (
        "responsive.css", "text/css; charset=utf-8"),
    "/static/accounts.css": (
        "accounts.css", "text/css; charset=utf-8"),
    "/static/selection.css": (
        "selection.css", "text/css; charset=utf-8"),
    "/static/actions.css": (
        "actions.css", "text/css; charset=utf-8"),
    "/static/calendar.css": (
        "calendar.css", "text/css; charset=utf-8"),
    "/static/calendar.js": (
        "calendar.js", "text/javascript; charset=utf-8"),
    "/static/txn-actions.js": (
        "txn-actions.js", "text/javascript; charset=utf-8"),
    "/static/settings.css": (
        "settings.css", "text/css; charset=utf-8"),
    "/static/settings.js": ("settings.js",
                            "text/javascript; charset=utf-8"),
    "/static/org-picker.css": ("org-picker.css",
                               "text/css; charset=utf-8"),
    "/static/org-picker.js": ("org-picker.js",
                              "text/javascript; charset=utf-8"),
    "/static/theme.js": ("theme.js",
                         "text/javascript; charset=utf-8"),
    "/static/search-core.js": ("search-core.js",
                               "text/javascript; charset=utf-8"),
    "/static/search.js": ("search.js",
                          "text/javascript; charset=utf-8"),
    "/static/keys.js": ("keys.js",
                        "text/javascript; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/entry.js": ("entry.js",
                         "text/javascript; charset=utf-8"),
    "/static/selection.js": ("selection.js",
                             "text/javascript; charset=utf-8"),
    "/static/interact.js": ("interact.js",
                            "text/javascript; charset=utf-8"),
    "/static/accounts.js": ("accounts.js",
                            "text/javascript; charset=utf-8"),
    "/static/rules.css": ("rules.css", "text/css; charset=utf-8"),
    "/static/rules-ai.js": ("rules-ai.js",
                            "text/javascript; charset=utf-8"),
    "/static/rules.js": ("rules.js",
                        "text/javascript; charset=utf-8"),
    "/static/import.css": ("import.css",
                           "text/css; charset=utf-8"),
    "/static/import.js": ("import.js",
                          "text/javascript; charset=utf-8"),
    "/static/import-ai.js": (
        "import-ai.js", "text/javascript; charset=utf-8"),
    "/static/import-conflicts.js": (
        "import-conflicts.js", "text/javascript; charset=utf-8"),
    "/static/import-conflict-render.js": (
        "import-conflict-render.js",
        "text/javascript; charset=utf-8"),
    "/static/login.js": ("login.js",
                         "text/javascript; charset=utf-8"),
    "/static/chart-links.js": (
        "chart-links.js", "text/javascript; charset=utf-8"),
    "/static/uncategorized.js": (
        "uncategorized.js", "text/javascript; charset=utf-8"),
    "/static/chart-links.css": (
        "chart-links.css", "text/css; charset=utf-8"),
    "/static/right-panel.js": (
        "right-panel.js", "text/javascript; charset=utf-8"),
    "/static/widget-select.js": (
        "widget-select.js", "text/javascript; charset=utf-8"),
    # Per-theme background art (themes.css --bg-image);
    # dark nebula scene has a portrait phone variant.
    "/static/bg-dark.svg": ("bg-dark.svg", "image/svg+xml"),
    "/static/bg-dark-phone.svg": (
        "bg-dark-phone.svg", "image/svg+xml"),
    "/static/bg-light.svg": ("bg-light.svg", "image/svg+xml"),
    "/static/bg-forest.svg": (
        "bg-forest.svg", "image/svg+xml"),
    "/static/account-colors.css": (
        "account-colors.css", "text/css; charset=utf-8"),
    "/static/account-colors.js": (
        "account-colors.js", "text/javascript; charset=utf-8"),
    "/static/transaction-colors.js": (
        "transaction-colors.js",
        "text/javascript; charset=utf-8"),
    "/static/columns.css": ("columns.css",
                            "text/css; charset=utf-8"),
    "/static/columns.js": ("columns.js",
                           "text/javascript; charset=utf-8"),
    "/static/journal.css": ("journal.css",
                            "text/css; charset=utf-8"),
    "/static/journal.js": ("journal.js",
                           "text/javascript; charset=utf-8"),
    "/static/journal-core.js": (
        "journal-core.js", "text/javascript; charset=utf-8"),
    "/static/journal-cursor.js": (
        "journal-cursor.js", "text/javascript; charset=utf-8"),
    "/static/journal-editor.js": (
        "journal-editor.js", "text/javascript; charset=utf-8"),
    "/static/journal-vim.js": (
        "journal-vim.js", "text/javascript; charset=utf-8"),
    "/static/date-range.css": (
        "date-range.css", "text/css; charset=utf-8"),
    "/static/date-range.js": (
        "date-range.js", "text/javascript; charset=utf-8"),
    "/static/txn-edit.css": (
        "txn-edit.css", "text/css; charset=utf-8"),
    "/static/txn-edit.js": (
        "txn-edit.js", "text/javascript; charset=utf-8"),
    "/static/txn-vim.js": (
        "txn-vim.js", "text/javascript; charset=utf-8"),
    "/static/bulk-edit.js": (
        "bulk-edit.js", "text/javascript; charset=utf-8"),
    "/static/txn-chart.css": (
        "txn-chart.css", "text/css; charset=utf-8"),
    "/static/txn-chart.js": (
        "txn-chart.js", "text/javascript; charset=utf-8"),
    "/static/txn-chart-core.js": (
        "txn-chart-core.js", "text/javascript; charset=utf-8"),
    "/static/panel-send.js": (
        "panel-send.js", "text/javascript; charset=utf-8"),
    "/static/assign.js": (
        "assign.js", "text/javascript; charset=utf-8"),
    "/static/assign.css": (
        "assign.css", "text/css; charset=utf-8"),
    "/static/agent-chat.js": (
        "agent-chat.js", "text/javascript; charset=utf-8"),
    "/static/ai-suggest.js": (
        "ai-suggest.js", "text/javascript; charset=utf-8"),
    "/static/ai-assign.js": (
        "ai-assign.js", "text/javascript; charset=utf-8"),
    "/static/ai-activity.js": (
        "ai-activity.js", "text/javascript; charset=utf-8"),
    "/static/ai-settings.js": (
        "ai-settings.js", "text/javascript; charset=utf-8"),
    "/static/status-bar.js": (
        "status-bar.js", "text/javascript; charset=utf-8"),
    "/static/status.css": (
        "status.css", "text/css; charset=utf-8"),
    "/static/compare.css": ("compare.css", "text/css; charset=utf-8"),
    "/static/compare.js": ("compare.js", "text/javascript; charset=utf-8"),
    "/static/account-fit.js": (
        "account-fit.js", "text/javascript; charset=utf-8"),
}
_cache: dict[str, tuple[bytes, str]] = {}


def _load(name: str) -> tuple[bytes, str]:
    if name not in _cache:
        body = (_DIR / name).read_bytes()
        etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
        _cache[name] = (body, etag)
    return _cache[name]


def handle_static(handler, parsed) -> bool:
    """True when the path was a static-asset request."""
    entry = STATIC_FILES.get(parsed.path)
    if entry is None:
        if parsed.path.startswith("/static/"):
            handler._json(404, {"error": "not found"})
            return True
        return False
    name, ctype = entry
    body, etag = _load(name)
    headers = {"ETag": etag,
               "Cache-Control": "public, max-age=86400",
               "X-Content-Type-Options": "nosniff"}
    if handler.headers.get("If-None-Match") == etag:
        handler._send(304, b"", ctype, headers)
        return True
    handler._send(200, body, ctype, headers)
    return True
