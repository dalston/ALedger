#!/usr/bin/env python3
"""hl_atomic — atomic file write helpers.

Centralizes the tempfile → fsync → rename pattern used everywhere a
journal, config, or state file is mutated. Truncate-then-write is
forbidden across the codebase because a partial write to
``data/2026.journal`` corrupts the entire ledger.

All writers in this module:

1. Create the parent directory if missing (``os.makedirs(..., exist_ok=True)``).
2. Write to a unique temporary file in the *same* directory as the target
   (so ``os.replace`` is guaranteed atomic on POSIX).
3. ``flush()`` and ``os.fsync()`` to push contents to disk.
4. ``os.replace()`` the temp file over the destination — atomic on POSIX
   and Windows (Python ≥ 3.3).
5. On any exception, the partial temp file is unlinked and the original
   destination is left untouched.

Usage::

    from hl.hl_atomic import (
        atomic_write_text, atomic_write_bytes,
        atomic_write_json, atomic_write_yaml,
    )

    atomic_write_text("etc/foo.conf", "key = value\\n")
    atomic_write_json("state/ring.json", {"items": [1, 2, 3]})

The YAML helper requires ``PyYAML``; it raises ``RuntimeError`` if PyYAML
is unavailable so callers can choose to fall back gracefully.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Union

try:
    import yaml
    _HAS_YAML = True
except ImportError:          # pragma: no cover
    _HAS_YAML = False

__all__ = [
    "atomic_write_bytes",
    "atomic_write_text",
    "atomic_write_json",
    "atomic_write_yaml",
]

PathLike = Union[str, "os.PathLike[str]"]


def _resolve_dir(path: PathLike) -> str:
    """Return the parent directory of *path*, defaulting to ``"."``.

    Ensures the directory exists so the temp file can be created next to
    the target.
    """
    parent = os.path.dirname(os.fspath(path))
    if not parent:
        parent = "."
    os.makedirs(parent, exist_ok=True)
    return parent


def atomic_write_bytes(path: PathLike, data: bytes) -> None:
    """Atomically write *data* (bytes) to *path*.

    Raises:
        OSError: If the temp file cannot be created or rename fails.
        TypeError: If *data* is not bytes.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(
            f"atomic_write_bytes expects bytes, got {type(data).__name__}"
        )
    target = os.fspath(path)
    parent = _resolve_dir(target)
    fd, tmp_path = tempfile.mkstemp(
        prefix=".tmp-", suffix=".part", dir=parent,
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(bytes(data))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def atomic_write_text(
    path: PathLike,
    content: str,
    *,
    encoding: str = "utf-8",
    newline: str = "\n",
) -> None:
    """Atomically write *content* (str) to *path*.

    Args:
        path: Destination file path.
        content: Text to write.
        encoding: Character encoding (default ``utf-8``).
        newline: Line terminator passed to :func:`open`. Defaults to
            ``"\\n"`` so the file is written verbatim without
            platform-specific line-ending translation.

    Raises:
        OSError: On I/O failure.
        TypeError: If *content* is not a string.
    """
    if not isinstance(content, str):
        raise TypeError(
            f"atomic_write_text expects str, got {type(content).__name__}"
        )
    target = os.fspath(path)
    parent = _resolve_dir(target)
    fd, tmp_path = tempfile.mkstemp(
        prefix=".tmp-", suffix=".part", dir=parent,
    )
    try:
        # Wrap the raw fd as a text stream we control.
        with os.fdopen(
            fd, "w", encoding=encoding, newline=newline,
        ) as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def atomic_write_json(
    path: PathLike,
    obj: Any,
    *,
    indent: int = 2,
    sort_keys: bool = False,
    ensure_ascii: bool = False,
) -> None:
    """Atomically serialize *obj* as JSON and write to *path*.

    Trailing newline is appended for POSIX cleanliness.

    Raises:
        OSError: On I/O failure.
        TypeError / ValueError: If *obj* is not JSON-serializable.
    """
    payload = json.dumps(
        obj,
        indent=indent,
        sort_keys=sort_keys,
        ensure_ascii=ensure_ascii,
        default=str,
    )
    if not payload.endswith("\n"):
        payload += "\n"
    atomic_write_text(path, payload)


def atomic_write_yaml(
    path: PathLike,
    obj: Any,
    *,
    default_flow_style: bool = False,
    sort_keys: bool = False,
) -> None:
    """Atomically serialize *obj* as YAML and write to *path*.

    Raises:
        RuntimeError: If PyYAML is not installed.
        OSError: On I/O failure.
    """
    if not _HAS_YAML:
        raise RuntimeError(
            "PyYAML is required for atomic_write_yaml; install pyyaml"
        )
    payload = yaml.dump(
        obj,
        default_flow_style=default_flow_style,
        sort_keys=sort_keys,
        allow_unicode=True,
    )
    if payload is None:
        payload = ""
    if not payload.endswith("\n"):
        payload += "\n"
    atomic_write_text(path, payload)
