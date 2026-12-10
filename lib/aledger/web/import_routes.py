"""web.import_routes — POST /api/import handler (split from handlers.py).

Purpose: accept a multipart CSV upload, run the same import_csv
pipeline as the CLI (atomic write, backup, dedupe, archive).
Auth: Bearer token + editor/owner role; archived orgs are excluded.
Errors: 400 with a redacted message, never journal/CSV content.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from ..csv_import import import_csv
from ..core.logging import redact
from ..core.paths import journal_file, organization_root
from ..org import require_writable
from ..rules import parse_rules
from .util import parse_multipart

__all__ = ["handle_import"]


def handle_import(handler, parsed, _org_from) -> None:
    if parsed.path != "/api/import":
        handler._json(501, {"error": "not implemented"})
        return
    if not handler._check_token():
        return
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        handler._json(400, {"error": "bad Content-Length"})
        return
    body = handler.rfile.read(length) if length else b""
    ctype = handler.headers.get("Content-Type", "")
    if "multipart/form-data" not in ctype or "boundary=" not in ctype:
        handler._json(400, {"error":
                         "multipart/form-data with a CSV file "
                         "is required"})
        return
    boundary = ctype.split("boundary=", 1)[1].strip().encode()
    fields, files = parse_multipart(body, boundary)
    qs = parse_qs(parsed.query)
    organization = _org_from(qs, handler.headers, fields)
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, organization, "write")
        require_writable(organization)
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return
    except ValueError as exc:
        handler._json(400, {"error": str(exc)})
        return
    if "file" not in files:
        handler._json(400, {"error": "no file part in upload"})
        return
    filename, content = files["file"]
    jpath = journal_file(organization)
    if not jpath.is_file():
        handler._json(400, {"error":
                         f"no journal for organization {organization!r}; "
                         "run: aledger init --example"})
        return
    hroot = organization_root(organization)
    upload = hroot / "import" / (filename or "upload.csv")
    upload.parent.mkdir(parents=True, exist_ok=True)
    upload.write_bytes(content)
    rules_path = hroot / "rules" / "prosperity.rules"
    rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
        if rules_path.is_file() else parse_rules("")
    try:
        result = import_csv(upload, jpath, rules, write=True)
    except ValueError as exc:
        handler._json(400, {"error": redact(str(exc))})
        return
    handler._json(200, {"organization": organization,
                     "household": organization,
                     "imported": result["imported"],
                     "skipped_duplicates":
                         result["skipped_duplicates"],
                     "uncategorised": result["uncategorised"],
                     "archived_to": result["archived_to"],
                     "preview": result["preview"]})
    return

