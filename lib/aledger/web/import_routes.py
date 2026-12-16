"""web.import_routes — CSV import APIs.

POST /api/import          legacy multipart, writes immediately
                          (kept working for the remote client).
POST /api/import/preview  JSON {organization, filename, content,
                          mapping?, date_format?} -> categorised
                          preview; writes nothing.
POST /api/import/confirm  same + {rows:[{index, category,
                          include}], learn_rules: bool} -> summary
                          + import_id. Re-parses/re-dedupes;
                          learn_rules is explicit permission,
                          off unless exactly true.
POST /api/import/undo     {organization, import_id} -> removes
                          exactly that confirm's transactions.

Auth: token/cookie + editor/owner (write) ACL on every route —
preview too, since it dedupes against the journal. Archived
orgs excluded. Content only: no client-supplied paths are ever
read or written; filenames are sanitised; 5 MB cap; errors are
coded and carry no row data; nothing is logged but counts the
caller already sees.
"""
from __future__ import annotations

import json
from urllib.parse import parse_qs

from ..core.logging import redact
from ..core.paths import journal_file, organization_root
from ..csv_import import (MAX_CSV_BYTES, CsvImportError,
                          confirm_import, import_csv, preview_import,
                          sanitize_filename, undo_import)
from ..org import require_writable
from ..rules import parse_rules
from .util import parse_multipart

__all__ = ["handle_import", "IMPORT_PATHS"]

IMPORT_PATHS = ("/api/import", "/api/import/preview",
                "/api/import/confirm", "/api/import/undo")
# JSON envelope overhead above the 5 MB content cap.
_MAX_BODY = MAX_CSV_BYTES + 1024 * 1024


def _fail(handler, code, error, err_code=None):
    body = {"error": error}
    if err_code:
        body["code"] = err_code
    handler._json(code, body)


def _read_body(handler) -> bytes | None:
    """Body bytes, or None after a 400/413 was already sent."""
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        _fail(handler, 400, "bad Content-Length")
        return None
    if length < 0 or length > _MAX_BODY:
        # Drain a merely-oversize body so the client sees the 413
        # instead of a broken pipe; refuse absurd lengths outright.
        remaining = min(length, 32 * 1024 * 1024)
        while remaining > 0:
            chunk = handler.rfile.read(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)
        _fail(handler, 413, "CSV exceeds the 5 MB import limit",
              "csv-too-large")
        return None
    return handler.rfile.read(length) if length else b""


def _authorize(handler, parsed, org_from, fields=None):
    """(user, organization) or None after 403/400 was sent."""
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, fields or {})
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, organization, "write")
        require_writable(organization)
    except PermissionError as exc:
        _fail(handler, 403, str(exc))
        return None
    except ValueError as exc:
        _fail(handler, 400, redact(str(exc)))
        return None
    return user, organization


def _rules(organization):
    path = organization_root(organization) / "rules" \
        / "prosperity.rules"
    learned = organization_root(organization) / "rules" \
        / "learned.rules"
    text = ""
    for candidate in (path, learned):
        if candidate.is_file():
            text += candidate.read_text(encoding="utf-8") + "\n"
    return parse_rules(text)


def _journal_or_400(handler, organization):
    jpath = journal_file(organization)
    if not jpath.is_file():
        _fail(handler, 400,
              f"no journal for organization {organization!r}; "
              "run: aledger init --example")
        return None
    return jpath


def _legacy(handler, parsed, org_from) -> None:
    body = _read_body(handler)
    if body is None:
        return
    ctype = handler.headers.get("Content-Type", "")
    if "multipart/form-data" not in ctype or "boundary=" not in ctype:
        _fail(handler, 400, "multipart/form-data with a CSV file "
                            "is required")
        return
    boundary = ctype.split("boundary=", 1)[1].strip().encode()
    fields, files = parse_multipart(body, boundary)
    auth = _authorize(handler, parsed, org_from, fields)
    if auth is None:
        return
    _user, organization = auth
    if "file" not in files:
        _fail(handler, 400, "no file part in upload")
        return
    filename, content = files["file"]
    if len(content) > MAX_CSV_BYTES:
        _fail(handler, 413, "CSV exceeds the 5 MB import limit",
              "csv-too-large")
        return
    jpath = _journal_or_400(handler, organization)
    if jpath is None:
        return
    upload = organization_root(organization) / "import" \
        / sanitize_filename(filename)
    upload.parent.mkdir(parents=True, exist_ok=True)
    upload.write_bytes(content)
    try:
        result = import_csv(upload, jpath, _rules(organization),
                            write=True)
    except ValueError as exc:
        _fail(handler, 400, redact(str(exc)),
              getattr(exc, "code", None))
        return
    handler._json(200, {"organization": organization,
                        "household": organization,
                        "imported": result["imported"],
                        "skipped_duplicates":
                            result["skipped_duplicates"],
                        "uncategorised": result["uncategorised"],
                        "archived_to": result["archived_to"],
                        "preview": result["preview"]})


def _json_body(handler) -> dict | None:
    body = _read_body(handler)
    if body is None:
        return None
    try:
        data = json.loads(body) if body else {}
    except (ValueError, TypeError):
        _fail(handler, 400, "body must be JSON")
        return None
    if not isinstance(data, dict):
        _fail(handler, 400, "body must be a JSON object")
        return None
    return data


def _content_or_400(handler, data) -> str | None:
    content = data.get("content")
    if not isinstance(content, str) or not content.strip():
        _fail(handler, 400, "content (CSV text) is required",
              "csv-empty")
        return None
    if len(content.encode("utf-8")) > MAX_CSV_BYTES:
        _fail(handler, 413, "CSV exceeds the 5 MB import limit",
              "csv-too-large")
        return None
    return content


def _overrides(data) -> dict:
    rows = data.get("rows")
    if isinstance(rows, list):
        return {r["index"]: r for r in rows
                if isinstance(r, dict)
                and isinstance(r.get("index"), int)}
    cats = data.get("categories")
    return cats if isinstance(cats, dict) else {}


def _preview_or_confirm(handler, parsed, org_from, confirm):
    data = _json_body(handler)
    if data is None:
        return
    auth = _authorize(handler, parsed, org_from, data)
    if auth is None:
        return
    _user, organization = auth
    content = _content_or_400(handler, data)
    jpath = _journal_or_400(handler, organization)
    if content is None or jpath is None:
        return
    org_root = organization_root(organization)
    filename = sanitize_filename(data.get("filename"))
    mapping = data.get("mapping") \
        if isinstance(data.get("mapping"), dict) else None
    date_format = data.get("date_format") \
        if isinstance(data.get("date_format"), str) else None
    try:
        if confirm:
            result = confirm_import(
                content, jpath, _rules(organization),
                org_root=org_root, filename=filename,
                mapping=mapping, date_format=date_format,
                overrides=_overrides(data),
                learn_rules=data.get("learn_rules") is True)
        else:
            result = preview_import(
                content, jpath, _rules(organization),
                filename=filename, mapping=mapping,
                date_format=date_format,
                config_dir=org_root / "config")
    except CsvImportError as exc:
        _fail(handler, 400, redact(str(exc)), exc.code)
        return
    except ValueError as exc:
        _fail(handler, 400, redact(str(exc)))
        return
    handler._json(200, {"organization": organization, **result})


def _undo(handler, parsed, org_from) -> None:
    data = _json_body(handler)
    if data is None:
        return
    auth = _authorize(handler, parsed, org_from, data)
    if auth is None:
        return
    _user, organization = auth
    jpath = _journal_or_400(handler, organization)
    if jpath is None:
        return
    try:
        result = undo_import(organization_root(organization), jpath,
                             str(data.get("import_id") or ""))
    except CsvImportError as exc:
        status = 404 if exc.code == "import-not-found" else 409 \
            if "undo" in exc.code or "conflict" in exc.code else 400
        _fail(handler, status, redact(str(exc)), exc.code)
        return
    handler._json(200, {"organization": organization, **result})


def handle_import(handler, parsed, org_from) -> bool:
    """True when this module owned the request."""
    if parsed.path not in IMPORT_PATHS:
        handler._json(501, {"error": "not implemented"})
        return True
    if not handler._check_token():
        return True
    if parsed.path == "/api/import":
        _legacy(handler, parsed, org_from)
    elif parsed.path == "/api/import/preview":
        _preview_or_confirm(handler, parsed, org_from, False)
    elif parsed.path == "/api/import/confirm":
        _preview_or_confirm(handler, parsed, org_from, True)
    else:
        _undo(handler, parsed, org_from)
    return True
