"""web.import_source — Imports-tab endpoints/helpers for
web.import_routes: GET /api/import/files listing and resolving
a preview/confirm source_file to CSV text. Thin adapter over
services.import_files (confinement/size/symlink safety there);
the write-ACL/archived gate is import_routes._authorize, passed
in so listing and reading match the upload gate exactly.
"""
from __future__ import annotations

from ..core.paths import organization_root
from ..services.import_files import (ImportFileError,
                                     list_import_files,
                                     read_import_file)

__all__ = ["handle_import_files", "resolve_source"]


def handle_import_files(handler, parsed, org_from, authorize,
                        fail) -> None:
    """GET /api/import/files — same write gate as upload, so a
    viewer (or archived org) cannot enumerate import/."""
    auth = authorize(handler, parsed, org_from)
    if auth is None:
        return
    _user, organization = auth
    files = list_import_files(organization_root(organization))
    handler._json(200, {"organization": organization,
                        "files": files, "count": len(files)})


def resolve_source(handler, organization, data, fail):
    """(source_file, content, data) or (None, None, data) after
    an error response. No source_file -> (None, None, data) and
    the caller falls back to uploaded content."""
    source_file = data.get("source_file")
    if source_file is None:
        return None, None, data
    try:
        name, content = read_import_file(
            organization_root(organization), source_file)
    except ImportFileError as exc:
        code = 413 if exc.code == "csv-too-large" else \
            404 if exc.code == "import-file-not-found" else 400
        fail(handler, code, str(exc), exc.code)
        return None, None, data
    return name, content, {**data, "filename": name}
