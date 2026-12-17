"""web.journal_routes — Files Editor page + files/lint API.
(View renamed Journal -> Files Dec 17, 2026: canonical
/files, GET /journal 303-redirects there preserving the
query; /journal/ignore|revoke|vimrc|vim-wasm/* stay as
aliases. Module name kept.)

Thin adapter over services.files / services.lint (slice A
contract; imported lazily so this module loads before they
land, and tests can mock them):
  lint_text(relpath, text), lint_file(root, relpath),
  lint_tree(root), format_quickfix(items)
  file_tree(root), read_file(root, relpath),
  write_file(root, relpath, text) -> {relpath, backup, lint}
ACL: raw files span the whole $ALEDGER_DATA, so access needs
WRITE on the current organization (owner/editor). Viewers get
403 and no nav entry. Files under an archived organization
are read-only. Editor routes never parse the journal, so the
editor is reachable however broken the journal is. Errors go
through web.errors funnel; logs carry counts/codes only.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from ..core.paths import data_root
from .degraded import (clear_cookie, ignore_errors, set_cookie)
from .journal_page import (VIM_WASM_FILES, build_vimrc,
                           render_journal_page)
from .journal_support import (COOP_COEP, archived_org, coded,
                              counts, log_counts, norm_lint,
                              norm_tree,
                              vim_asset)
from .util import token_ok

__all__ = ["handle_journal", "JOURNAL_PATHS", "FILES_PATHS"]

FILES_PATHS = {"/files", "/files/ignore", "/files/revoke"}
JOURNAL_PATHS = FILES_PATHS | {"/journal", "/journal/ignore",
                               "/journal/revoke"}
_API = {"/api/files/tree", "/api/files/read",
        "/api/files/write", "/api/lint"}


def _services():
    from ..services import files as files_svc
    from ..services import lint as lint_svc
    return files_svc, lint_svc


def _auth_write(handler, parsed, fields=None):
    """(user, org) with write ACL, or None (response sent)."""
    if handler.token_required and not token_ok(
            handler.headers, handler.token):
        if parsed.path == "/files" and "text/html" in \
                handler.headers.get("Accept", ""):
            from .login import LOGIN_HTML
            handler._send(200, LOGIN_HTML.encode(),
                          "text/html; charset=utf-8",
                          {"Cache-Control": "no-store"})
        else:
            coded(handler, 401, "unauthorized",
                   "sign-in required",
                   "sign in, then open the Files Editor")
        return None
    qs = parse_qs(parsed.query)
    org = handler._org_from(qs, handler.headers, fields)
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, org, "write")
    except PermissionError:
        coded(handler, 403, "forbidden",
               "raw file access needs owner/editor role",
               "viewers cannot open raw files; sign in as an "
               "owner/editor or pick another organization")
        return None
    return user, org


def _api(handler, parsed) -> None:
    files_svc, lint_svc = _services()
    root = data_root()
    qs = parse_qs(parsed.query)
    if parsed.path == "/api/files/tree":
        tree = norm_tree(files_svc.file_tree(root))
        lint = norm_lint(lint_svc.lint_tree(root))
        log_counts("GET", parsed.path, lint)
        handler._json(200, {"tree": tree, "lint": lint,
                            "counts": counts(lint)})
    elif parsed.path == "/api/files/read":
        rel = qs.get("path", [""])[0]
        result = files_svc.read_file(root, rel)
        if isinstance(result, dict):
            text = result.get("text", result.get("content", ""))
            rel = result.get("relpath", rel)
            locked = bool(result.get("locked"))
            binary = bool(result.get("binary"))
        else:
            text, locked, binary = str(result), False, False
        lint = norm_lint(lint_svc.lint_file(root, rel))
        handler._json(200, {
            "relpath": rel, "text": text, "locked": locked,
            "binary": binary,
            "readonly": archived_org(rel), "lint": lint})
    elif parsed.path == "/api/lint" and \
            handler.command == "GET":
        rel = qs.get("path", [""])[0]
        lint = norm_lint(lint_svc.lint_file(root, rel)
                          if rel else lint_svc.lint_tree(root))
        log_counts("GET", parsed.path, lint)
        handler._json(200, {"lint": lint,
                            "counts": counts(lint),
                            "quickfix": lint_svc
                            .format_quickfix(lint)})
    elif parsed.path == "/api/lint":
        data, error = handler._read_json()
        if error:
            coded(handler, 400, "bad-input", error,
                   "send JSON {path, text}")
            return
        lint = norm_lint(lint_svc.lint_text(
            str(data.get("path") or ""),
            str(data.get("text") or "")))
        handler._json(200, {"lint": lint,
                            "counts": counts(lint)})
    elif parsed.path == "/api/files/write":
        data, error = handler._read_json()
        if error:
            coded(handler, 400, "bad-input", error,
                   "send JSON {path, text}")
            return
        rel = str(data.get("path") or data.get("relpath")
                  or "")
        if archived_org(rel):
            coded(handler, 409, "archived",
                   "organization is archived; files read-only",
                   "restore the organization to edit its files")
            return
        result = files_svc.write_file(
            root, rel, str(data.get("text") or ""))
        lint = norm_lint((result or {}).get("lint"))
        log_counts("POST", parsed.path, lint)
        handler._json(200, {
            "relpath": (result or {}).get("relpath", rel),
            "backup": (result or {}).get("backup"),
            # text = what was written (date order auto-fixed);
            # editor refreshes its buffer when it differs.
            "text": (result or {}).get("text"),
            "reordered": (result or {}).get("reordered", 0),
            "undated_moved": (result or {}).get(
                "undated_moved", 0),
            "lint": lint, "counts": counts(lint),
            "saved_with_errors": any(
                i["severity"] == "error" for i in lint)})


def handle_journal(handler, parsed) -> bool:
    """True when this module owned the request."""
    path = parsed.path
    if path == "/journal":
        # Renamed view: old URL keeps working via redirect,
        # query (organization/path/line) preserved.
        location = "/files" + ("?" + parsed.query
                                if parsed.query else "")
        handler._send(303, b"", "text/plain",
                      {"Location": location})
        return True
    if path.startswith(("/files/vim-wasm/",
                        "/journal/vim-wasm/")):
        name = path.rsplit("/", 1)[-1]
        if name not in VIM_WASM_FILES:
            coded(handler, 404, "not-found", "no such asset",
                   "vim-wasm assets are whitelist-served")
            return True
        if _auth_write(handler, parsed) is None:
            return True
        vim_asset(handler, name)
        return True
    if path in ("/files/ignore", "/files/revoke",
                "/journal/ignore", "/journal/revoke"):
        if handler.command != "POST":
            coded(handler, 405, "method-not-allowed",
                   "POST required", "use the error-page button")
            return True
        if handler.token_required and not token_ok(
                handler.headers, handler.token):
            coded(handler, 401, "unauthorized",
                   "sign-in required", "sign in first")
            return True
        if path.endswith("/ignore"):
            handler._send(303, b"", "text/plain",
                          {"Set-Cookie": set_cookie(),
                           "Location": "/"})
        else:
            handler._send(303, b"", "text/plain",
                          {"Set-Cookie": clear_cookie(),
                           "Location": "/files"})
        return True
    if path in ("/files/vimrc", "/journal/vimrc"):
        if _auth_write(handler, parsed) is None:
            return True
        qs = parse_qs(parsed.query)
        ro = qs.get("readonly", [""])[0] == "1"
        handler._send(200, build_vimrc(ro).encode(),
                      "text/plain; charset=utf-8",
                      dict(COOP_COEP))
        return True
    if path == "/files":
        auth = _auth_write(handler, parsed)
        if auth is None:
            return True
        qs = parse_qs(parsed.query)
        try:
            line = int(qs.get("line", ["0"])[0])
        except ValueError:
            line = 0
        html = render_journal_page(
            auth[1], True, ignore_errors(handler.headers),
            qs.get("path", [""])[0], line)
        handler._send(200, html.encode(),
                      "text/html; charset=utf-8",
                      dict(COOP_COEP))
        return True
    if path in _API:
        if _auth_write(handler, parsed) is None:
            return True
        try:
            _api(handler, parsed)
        except ImportError:
            coded(handler, 503, "lint-unavailable",
                   "file/lint services are not installed yet",
                   "merge services.files/services.lint "
                   "(slice A), then reload")
        except Exception as exc:
            handler._error_response(exc)
        return True
    return False
