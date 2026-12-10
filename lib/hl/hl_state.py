#!/usr/bin/env python3
"""hl_state — typed ring-buffer access for ``state/*.json`` files.

Persistent bounded-history stores (undo rings, recently-used templates,
import audit trails) all share the same shape: a JSON array on disk
truncated to the most-recent ``maxlen`` entries. This module provides
:class:`RingBuffer`, a thin file-backed wrapper that:

* Loads the existing array on demand.
* ``append()`` adds an entry and persists atomically via
  :mod:`hl.hl_atomic`.
* ``read()`` returns the current contents (newest last) without mutating
  the file.
* ``contains(predicate)`` scans the buffer for membership without loading
  the file twice.

Entries are arbitrary JSON-serializable values. Corrupt/missing files are
treated as empty buffers (logged via :class:`Warning` would be too
chatty; callers that need diagnostics should pre-validate the file).

Usage::

    from hl.hl_state import RingBuffer
    buf = RingBuffer("state/templates_recent.json", maxlen=20)
    buf.append({"name": "rent", "applied_at": "2026-04-01"})
    if buf.contains(lambda e: e.get("name") == "rent"):
        ...
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable, List, Optional, Union

from hl.hl_atomic import atomic_write_json

__all__ = ["RingBuffer"]

PathLike = Union[str, "os.PathLike[str]"]


class RingBuffer:
    """File-backed bounded-history store.

    Args:
        path: Destination JSON file.  Created on first ``append`` if
            missing.
        maxlen: Maximum number of entries kept on disk.  Older entries
            are discarded oldest-first when ``append`` would exceed the
            cap.

    Raises:
        ValueError: If ``maxlen`` is not a positive integer.
    """

    def __init__(self, path: PathLike, maxlen: int) -> None:
        if not isinstance(maxlen, int) or maxlen <= 0:
            raise ValueError(
                f"maxlen must be a positive int, got {maxlen!r}"
            )
        self._path = os.fspath(path)
        self._maxlen = maxlen

    # ── Properties ─────────────────────────────────────────────────────
    @property
    def path(self) -> str:
        return self._path

    @property
    def maxlen(self) -> int:
        return self._maxlen

    # ── Internal IO ────────────────────────────────────────────────────
    def _load(self) -> List[Any]:
        """Return the current on-disk contents.

        Returns an empty list if the file is missing, empty, or contains
        invalid JSON / a non-list value.  Missing-file is the common
        first-use case and is intentionally not an error.
        """
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return []
        except (OSError, ValueError, json.JSONDecodeError):
            # Treat unreadable/corrupt rings as empty rather than
            # exploding the caller's hot path.  Operators can inspect
            # the file directly.
            return []
        if not isinstance(data, list):
            return []
        return data

    # ── Public API ─────────────────────────────────────────────────────
    def read(self) -> List[Any]:
        """Return a fresh copy of the buffer (oldest first)."""
        return list(self._load())

    def append(self, entry: Any) -> List[Any]:
        """Append *entry* and persist; return the new buffer state.

        Truncates from the front so the buffer never exceeds ``maxlen``.

        Raises:
            OSError: If the underlying atomic write fails.
            TypeError / ValueError: If *entry* is not JSON-serializable.
        """
        data = self._load()
        data.append(entry)
        if len(data) > self._maxlen:
            data = data[-self._maxlen:]
        atomic_write_json(self._path, data)
        return data

    def contains(self, predicate: Callable[[Any], bool]) -> bool:
        """Return True if any entry matches *predicate*.

        Args:
            predicate: Callable invoked once per entry.  Exceptions
                raised by the predicate propagate to the caller.
        """
        if not callable(predicate):
            raise TypeError("predicate must be callable")
        for entry in self._load():
            if predicate(entry):
                return True
        return False

    def clear(self) -> None:
        """Truncate the ring to empty (atomic write of ``[]``)."""
        atomic_write_json(self._path, [])

    def latest(self) -> Optional[Any]:
        """Return the newest entry, or ``None`` if the ring is empty."""
        data = self._load()
        return data[-1] if data else None

    def __len__(self) -> int:
        return len(self._load())
