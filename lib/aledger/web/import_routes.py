"""web.import_routes — CSV import APIs: legacy multipart POST
/api/import, JSON preview/confirm/undo, GET /api/import/files
(Imports tab; source_file read from org import/, archived to
imported/ on confirm). Token + write ACL; 5 MB cap; coded
errors {error:code,message,hint}. "account" ("category" alias)."""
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
from .import_source import handle_import_files, resolve_source
from .util import parse_multipart

__all__ = ["handle_import", "IMPORT_PATHS"]

IMPORT_PATHS = ("/api/import", "/api/import/preview",
                "/api/import/confirm", "/api/import/undo",
                "/api/import/files")
_MAX_BODY = MAX_CSV_BYTES + 1024 * 1024  # JSON envelope slack

def _fail(handler, code, error, err_code=None):
    body = {"error": err_code or "bad-input",
            "message": error,
            "hint": "fix the reported CSV/request problem and "
                    "retry; nothing was written"}
    if err_code:
        body["code"] = err_code
    handler._json(code, body)

def _bad(handler, error, code): _fail(handler, 400, error, code)
def _read_body(handler) -> bytes | None:
    """Body bytes, or None after a 400/413 was already sent."""
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        _fail(handler, 400, "bad Content-Length")
        return None
    if length < 0:
        _fail(handler, 400, "bad Content-Length"); return None
    if length > _MAX_BODY:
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
        _fail(handler, 403, str(exc)); return None
    except ValueError as exc:
        _fail(handler, 400, redact(str(exc))); return None
    return user, organization
def _rules(organization):
    """Every *.rules file auto-categorizes (Rules tab may create
    any name). Explicit files first (prosperity, then the rest
    A-Z), learned.rules last: first match wins, so hand-written
    rules beat learned ones, which only fill gaps."""
    rules_dir = organization_root(organization) / "rules"
    files = sorted(rules_dir.glob("*.rules")) \
        if rules_dir.is_dir() else []
    files.sort(key=lambda f: (f.name == "learned.rules",
                   f.name != "prosperity.rules", f.name))
    text = "".join(f.read_text(encoding="utf-8") + "\n"
                   for f in files if f.is_file())
    return parse_rules(text)
def _journal_or_400(handler, organization):
    jpath = journal_file(organization)
    if not jpath.is_file():
        _fail(handler, 400, f"no journal for organization "
              f"{organization!r}; run: aledger init --example")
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
        _fail(handler, 400, "no file part in upload"); return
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
    n = 1
    while upload.exists():  # never overwrite a prior upload
        upload = upload.with_name(f"{upload.stem}-{n}{upload.suffix}")
        n += 1
    upload.write_bytes(content)
    try:
        result = import_csv(upload, jpath, _rules(organization),
                            write=True)
    except ValueError as exc:
        _fail(handler, 400, redact(str(exc)),
              getattr(exc, "code", None))
        return
    handler._json(200, {"organization": organization,
        "household": organization, "imported": result["imported"],
        "skipped_duplicates": result["skipped_duplicates"],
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
        _fail(handler, 400, "body must be JSON"); return None
    if not isinstance(data, dict):
        _fail(handler, 400, "body must be a JSON object")
        return None
    return data
def _content_or_400(handler, data) -> str | None:
    content = data.get("content")
    if not isinstance(content, str) or not content.strip():
        _bad(handler, "content (CSV text) is required", "csv-empty")
        return None
    if len(content.encode("utf-8")) > MAX_CSV_BYTES:
        _fail(handler, 413, "CSV exceeds the 5 MB import limit",
              "csv-too-large")
        return None
    return content
def _overrides(data):
    """({index: override}, None) or (None, error). Strict types:
    a string "false" include or a numeric account must 400,
    never silently import or 500. bool is not an index.
    "account" is the field; "category" is a legacy alias."""
    rows = data.get("rows")
    if rows is not None:
        if not isinstance(rows, list):
            return None, "rows must be a list"
        out = {}
        for r in rows:
            if not isinstance(r, dict) \
                    or not isinstance(r.get("index"), int) \
                    or isinstance(r.get("index"), bool) \
                    or r["index"] < 0:
                return None, "each row needs a non-negative " \
                    "integer index"
            for key in ("account", "category"):
                if key in r and r[key] is not None \
                        and not isinstance(r[key], str):
                    return None, "row account must be a string"
            if "include" in r and not isinstance(r["include"], bool):
                return None, "row include must be true or false"
            out[r["index"]] = {k: r[k] for k in
                               ("account", "category", "include")
                               if k in r}
        return out, None
    cats = data.get("accounts", data.get("categories"))
    if cats is None:
        return {}, None
    if not isinstance(cats, dict) or not all(
            isinstance(v, str) for v in cats.values()):
        return None, "accounts must map index to account string"
    return cats, None
def _preview_or_confirm(handler, parsed, org_from, confirm):
    data = _json_body(handler)
    if data is None:
        return
    auth = _authorize(handler, parsed, org_from, data)
    if auth is None:
        return
    _user, organization = auth
    org_root = organization_root(organization)
    source_file, content, data = resolve_source(
        handler, organization, data, _fail)
    if data.get("source_file") is not None and content is None:
        return  # resolve_source already sent the error
    if content is None:
        content = _content_or_400(handler, data)
    jpath = _journal_or_400(handler, organization)
    if content is None or jpath is None:
        return
    if data.get("filename") is not None and not isinstance(
            data.get("filename"), str):
        _bad(handler, "filename must be a string",
             "csv-bad-filename"); return
    filename = sanitize_filename(data.get("filename"))
    mapping = data.get("mapping")
    if mapping is not None and (not isinstance(mapping, dict)
            or not all(isinstance(k, str) and
                       (v is None or isinstance(v, str))
                       for k, v in mapping.items())):
        _bad(handler, "mapping must map field to column name",
             "csv-bad-mapping"); return
    date_format = data.get("date_format")
    if date_format is not None and (not isinstance(date_format, str)
            or len(date_format) > 32):
        _bad(handler, "date_format must be a short string like "
             "%m/%d/%Y", "csv-bad-date-format"); return
    overrides, error = _overrides(data)
    if error:
        _bad(handler, error, "csv-bad-rows"); return
    try:
        if confirm:
            result = confirm_import(
                content, jpath, _rules(organization),
                org_root=org_root, filename=filename,
                mapping=mapping, date_format=date_format,
                overrides=overrides, source_file=source_file,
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
    if source_file:
        result = {**result, "source_file": source_file}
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
        status = 404 if exc.code == "import-not-found" else \
            409 if "undo" in exc.code or "conflict" in exc.code \
            else 400
        _fail(handler, status, redact(str(exc)), exc.code)
        return
    handler._json(200, {"organization": organization, **result})

def handle_import(handler, parsed, org_from) -> bool:
    """True when this module owned the request."""
    if not handler._check_token():
        return True
    if parsed.path not in IMPORT_PATHS:
        handler._json(501, {"error": "not implemented"})
        return True
    if parsed.path == "/api/import/files":
        if getattr(handler, "command", "GET") != "GET":
            _fail(handler, 405, "method not allowed")
        else:
            handle_import_files(handler, parsed, org_from,
                                _authorize, _fail)
    elif parsed.path == "/api/import":
        _legacy(handler, parsed, org_from)
    elif parsed.path == "/api/import/preview":
        _preview_or_confirm(handler, parsed, org_from, False)
    elif parsed.path == "/api/import/confirm":
        _preview_or_confirm(handler, parsed, org_from, True)
    else:
        _undo(handler, parsed, org_from)
    return True
