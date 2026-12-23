"""web.errors — one funnel for every web/API failure.

Classify -> log one redacted line -> coded JSON or HTML page.
Body: {"error": <code>, "message": <concise problem>,
"hint": <what to do>}. Never amounts, descriptions, account
names, tokens, or raw journal lines: messages come from coded
errors (already content-free) and pass redact() regardless.
Logging: every 5xx and every caught exception logs ONE line to
stderr, flushed, so `docker logs aledger` always shows it:
  <iso-time> <verb> <path-no-query> <status> <code> <ExcType>
4xx domain errors answered inside routes are not logged (client
noise); verbose adds a traceback. Depends on core only.
"""
from __future__ import annotations

import sys
import traceback
from datetime import datetime, timezone

from ..core.errors import AledgerError
from ..core.logging import redact
from .html import esc

__all__ = ["classify", "error_body", "error_html", "log_error"]

# AledgerError code -> HTTP status (default 500).
_STATUS = {
    "usage": 400, "bad-input": 400, "bad-csv": 400,
    "bad-date": 400, "bad-organization": 400,
    "bad-household": 400, "bad-config": 422,
    "bad-journal": 422, "bad-rules": 422,
    "no-journal": 404, "no-rules": 404, "no-csv": 404,
    "not-found": 404, "archived": 409, "init-exists": 409,
    "remote-auth": 403, "remote-forbidden": 403,
    "ollama": 503, "ollama-model": 503, "remote-unreachable": 503,
}
_JOURNAL_HINT = ("journal does not parse; fix the reported line "
                 "or restore the newest .bak beside it in "
                 "organizations/<id>/journal/, then reload")
_CSV_HINT = "fix the reported CSV row/column and re-import; nothing was written"


def classify(exc: Exception) -> tuple[int, str, str, str]:
    """(status, code, message, hint) — concise, content-free."""
    from ..csv_import.generic import CsvImportError
    from ..journal import JournalError
    if isinstance(exc, AledgerError):
        return (_STATUS.get(exc.code, 500), exc.code,
                redact(exc.message), exc.hint)
    if isinstance(exc, JournalError):
        return 422, "bad-journal", redact(str(exc)), _JOURNAL_HINT
    if isinstance(exc, CsvImportError):
        return 400, exc.code, redact(str(exc)), _CSV_HINT
    code = getattr(exc, "code", None)
    message = getattr(exc, "message", None)
    if isinstance(code, str) and isinstance(message, str):
        return (_STATUS.get(code, 400), code, redact(message),
                getattr(exc, "hint", "check the request and retry"))
    if isinstance(exc, PermissionError):
        return 403, "forbidden", "not allowed for this user/organization", \
            "sign in as an owner/editor, or pick another organization"
    if isinstance(exc, FileNotFoundError):
        return 404, "not-found", "requested file does not exist", \
            "check the organization was initialized: aledger status"
    if isinstance(exc, UnicodeDecodeError):
        return 422, "bad-encoding", "file is not valid UTF-8 text", \
            "re-export as UTF-8 CSV / fix the journal encoding"
    if isinstance(exc, ValueError):
        return 400, "bad-input", redact(str(exc)) or "bad input", \
            "check the reported value and retry"
    if isinstance(exc, OSError):
        return 500, "io-error", f"file access failed ({type(exc).__name__})", \
            "check $ALEDGER_DATA ownership/permissions; see docker logs"
    return 500, "internal", f"unexpected {type(exc).__name__}", \
        "check `docker logs aledger`; re-run with ALEDGER_VERBOSE=1 for a traceback"


def error_body(exc: Exception) -> tuple[int, dict]:
    status, code, message, hint = classify(exc)
    return status, {"error": code, "code": code,
                    "message": message, "hint": hint}


def log_error(verb: str, path: str, status: int, code: str,
              exc: Exception, verbose: bool = False) -> None:
    """One redacted line to stderr, flushed (docker logs)."""
    when = datetime.now(timezone.utc).isoformat(timespec="seconds")
    clean = redact(path.split("?")[0])
    print(f"{when} aledger-web {verb} {clean} {status} {code} "
          f"{type(exc).__name__}", file=sys.stderr, flush=True)
    if verbose:
        traceback.print_exception(type(exc), exc,
                                  exc.__traceback__, file=sys.stderr)


def _journal_actions(code: str) -> str:
    """Broken journal/rules: fix it, or ignore for this session."""
    if code not in ("bad-journal", "bad-rules"):
        return ""
    return ('<p class="error-actions">'
            '<a class="btn-primary" href="/files">'
            "Open Files Editor</a> "
            '<form method="post" action="/files/ignore">'
            '<button type="submit">Ignore errors and continue'
            "</button></form></p>"
            "<p>Ignoring lasts for this browser session only; "
            "pages render degraded until the journal parses."
            "</p>")


def error_html(status: int, code: str, message: str,
               hint: str) -> bytes:
    """Browser error page in the app shell/theme (login pattern)."""
    css = "".join(
        f'<link rel="stylesheet" href="/static/{n}.css">'
        for n in ("themes", "layout", "components", "responsive"))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ALedger — {esc(code)}</title><link rel="icon" type="image/svg+xml" href="/favicon.svg"><link rel="apple-touch-icon" href="/favicon.svg">{css}
<script src="/static/theme.js"></script></head>
<body><main class="login-wrap"><section class="login-card">
<div class="logo">AL <small>ALedger</small></div>
<h1>{status} · {esc(code)}</h1>
<p role="alert">{esc(message)}</p>
<p>Hint: {esc(hint)}</p>
{_journal_actions(code)}
<p><a href="/">Back to dashboard</a> ·
<a href="/api/health">Health check</a></p>
<p>Details: <code>docker logs aledger</code> ·
<code>bin/refresh.sh --diagnose</code></p>
</section></main></body></html>""".encode()
