"""
hl_principles — Enforcement helpers for the 20-improvements Cross-Cutting Principles.

See docs/cross-cutting-principles.md for the full ten-principle spec.

This module provides stdlib-only helpers that subsequent feature steps in the
20-improvements plan can import to enforce principles 2 (atomic writes),
6 (specific exceptions / error logging), and 7 (CSV-first bulk output).

It deliberately stays small. Heavier surface area (feature flags, state
ring buffers) lives in dedicated modules created in Step 0 — `hl_atomic`,
`hl_state`, and the loader extensions in `hl_config`.
"""

from __future__ import annotations

import csv
import os
import sys
import tempfile
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Callable, Iterable, Iterator, Sequence


# ---------------------------------------------------------------------------
# Principle 2: Atomic writes
# ---------------------------------------------------------------------------

def atomic_write_text(path: str, content: str, *, encoding: str = "utf-8") -> None:
    """Write ``content`` to ``path`` atomically.

    Uses tempfile-in-same-directory → fsync → rename. On any failure the
    tempfile is removed and the original file at ``path`` is untouched.

    Raises:
        OSError: if the target directory is not writable, the rename fails,
            or fsync fails. The exception propagates with the original
            filepath in its message via ``OSError.filename``.
    """
    target_dir = os.path.dirname(os.path.abspath(path)) or "."
    tmp = tempfile.NamedTemporaryFile(
        mode="w",
        dir=target_dir,
        delete=False,
        suffix=".tmp",
        encoding=encoding,
    )
    try:
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        os.rename(tmp.name, path)
    except BaseException:
        try:
            tmp.close()
        except OSError:
            pass
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise


def atomic_write_bytes(path: str, content: bytes) -> None:
    """Binary equivalent of :func:`atomic_write_text`."""
    target_dir = os.path.dirname(os.path.abspath(path)) or "."
    tmp = tempfile.NamedTemporaryFile(
        mode="wb",
        dir=target_dir,
        delete=False,
        suffix=".tmp",
    )
    try:
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        os.rename(tmp.name, path)
    except BaseException:
        try:
            tmp.close()
        except OSError:
            pass
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Principle 6: Specific exceptions / error logging
# ---------------------------------------------------------------------------

def log_error(operation: str, path: str, exc: BaseException) -> None:
    """Emit a single ``[ERROR] op: path: ExcClass: msg`` line to stderr.

    Used by feature modules in their narrow ``except`` arms. Does not
    re-raise. Callers decide whether to recover or propagate.
    """
    cls = exc.__class__.__name__
    msg = str(exc) or "(no message)"
    print(f"[ERROR] {operation}: {path}: {cls}: {msg}", file=sys.stderr)


@contextmanager
def guard(
    operation: str,
    path: str,
    *,
    catch: type[BaseException] | tuple[type[BaseException], ...] = OSError,
    reraise: bool = True,
) -> Iterator[None]:
    """Wrap an I/O block, log specific exceptions to stderr.

    Example::

        with guard("reconcile-manual", journal_path, catch=(OSError, ValueError)):
            do_the_thing()

    By default the exception is logged then re-raised. Set ``reraise=False``
    to swallow it (rare — only when the caller has an explicit fallback).
    Bare ``except:`` is forbidden; this helper exists so feature code never
    has to write one.
    """
    try:
        yield
    except catch as exc:  # narrow: only the classes the caller declared
        log_error(operation, path, exc)
        if reraise:
            raise


# ---------------------------------------------------------------------------
# Principle 5: Decimal-only money helpers
# ---------------------------------------------------------------------------

_CENT = Decimal("0.01")


def to_money(value: Any) -> Decimal:
    """Coerce ``value`` to a :class:`Decimal` suitable for currency math.

    Accepts ``Decimal``, ``int``, or ``str``. Rejects ``float`` outright —
    floats lose precision and Principle 5 forbids them in money paths.

    Raises:
        TypeError: if ``value`` is a ``float`` or otherwise not coercible.
        decimal.InvalidOperation: if the string is not a valid number.
    """
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):  # bool is an int subclass — exclude explicitly
        raise TypeError("bool is not a money value")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        return Decimal(value.strip())
    raise TypeError(
        f"to_money() refuses {type(value).__name__}; "
        "use Decimal/int/str (Principle 5: no floats in money)"
    )


def quantize_cents(value: Decimal) -> Decimal:
    """Round ``value`` to two decimal places, banker's rounding."""
    if not isinstance(value, Decimal):
        raise TypeError("quantize_cents requires Decimal")
    return value.quantize(_CENT)


# ---------------------------------------------------------------------------
# Principle 7: CSV-first bulk output
# ---------------------------------------------------------------------------

def should_use_csv(stream: Any = None, *, threshold_rows: int | None = None,
                   row_count: int | None = None) -> bool:
    """Decide whether bulk output should default to CSV.

    Rules (Principle 7):

    * If stdout is **not** a TTY → CSV (piped/automated).
    * If row_count is given and exceeds threshold_rows (default 100) → CSV.
    * Otherwise → False (caller may use pretty/text).
    """
    stream = stream if stream is not None else sys.stdout
    threshold = threshold_rows if threshold_rows is not None else 100
    try:
        is_tty = bool(stream.isatty())
    except (AttributeError, ValueError):
        is_tty = False
    if not is_tty:
        return True
    if row_count is not None and row_count > threshold:
        return True
    return False


def write_csv(
    stream: Any,
    header: Sequence[str],
    rows: Iterable[Sequence[Any]],
) -> int:
    """Write ``header`` + ``rows`` as CSV to ``stream``. Returns row count.

    Uses :class:`csv.writer` with the dialect ``excel`` (the stdlib default).
    Decimal values are written via ``str()`` to preserve precision.
    """
    writer = csv.writer(stream)
    writer.writerow(list(header))
    n = 0
    for row in rows:
        writer.writerow([str(c) if isinstance(c, Decimal) else c for c in row])
        n += 1
    return n


# ---------------------------------------------------------------------------
# Principle 3: Dry-run default
# ---------------------------------------------------------------------------

def require_commit(
    commit: bool,
    *,
    operation: str,
    on_dry_run: Callable[[], None] | None = None,
) -> bool:
    """Enforce dry-run-by-default semantics for a CLI/MCP/web mutation.

    Returns True if the caller should proceed with the mutation, False if
    it must stop (dry-run). When stopping, prints a single-line notice to
    stderr and invokes the optional ``on_dry_run`` preview callback.

    Usage::

        if not require_commit(args.commit, operation="hl alerts purge"):
            return 0
        do_the_mutation()
    """
    if commit:
        return True
    print(
        f"[DRY-RUN] {operation}: re-run with --commit to apply changes.",
        file=sys.stderr,
    )
    if on_dry_run is not None:
        on_dry_run()
    return False


__all__ = [
    "atomic_write_text",
    "atomic_write_bytes",
    "log_error",
    "guard",
    "to_money",
    "quantize_cents",
    "should_use_csv",
    "write_csv",
    "require_commit",
]
