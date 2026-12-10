"""atomic — crash-safe file writes. One place for all journal writes.

Purpose: write a file atomically (temp + fsync + rename).
Inputs: path, bytes/str content.
Outputs: None. Raises OSError on failure; original file untouched.
Invariants:
  - Never write a journal in place. Always atomic_write().
  - Temp file is in the same directory (same filesystem -> rename is atomic).
  - Caller keeps a backup (see backup policy in docs) before overwriting.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

__all__ = ["atomic_write", "atomic_write_bytes"]


def atomic_write_bytes(path: str | Path, data: bytes,
                       mode: int = 0o600) -> None:
    """Write bytes atomically. mode 0o600: financial data is private."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".aledger-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write(path: str | Path, text: str, mode: int = 0o600) -> None:
    """Write text (UTF-8) atomically."""
    atomic_write_bytes(path, text.encode("utf-8"), mode=mode)
