"""multipart — minimal multipart/form-data parser (stdlib only)."""
from __future__ import annotations

__all__ = ["parse_multipart"]


def parse_multipart(body: bytes, boundary: bytes
                    ) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """Parse multipart/form-data.

    Returns (fields, files): fields[name] = text value,
    files[name] = (filename, content bytes)."""
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    sep = b"--" + boundary
    for part in body.split(sep)[1:]:
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        head, _, content = part.partition(b"\r\n\r\n")
        headers: dict[str, str] = {}
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        disp = headers.get("content-disposition", "")
        attrs: dict[str, str] = {}
        for chunk in disp.split(";"):
            chunk = chunk.strip()
            if "=" in chunk:
                k, v = chunk.split("=", 1)
                attrs[k.strip()] = v.strip().strip('"')
        name = attrs.get("name", "")
        if "filename" in attrs:
            files[name] = (attrs["filename"], content)
        elif name:
            fields[name] = content.decode("utf-8", "replace")
    return fields, files
