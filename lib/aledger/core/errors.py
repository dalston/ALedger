"""errors — central error handling for the `aledger` CLI.

Every user-facing failure is an AledgerError: a short machine-stable
``code``, a one-line ``message`` (no prose, no stack dump), and a
``hint`` naming the fix. CLI entry points report it as one line::

    aledger: <code>: <message> (hint: <hint>)

Exit codes: 1 for a runtime failure, 2 for a usage error (bad flags,
bad dates, unknown mode). argparse already exits 2 on its own usage
errors; the ``usage`` code here matches that.

Unexpected exceptions are NOT re-raised to the user as tracebacks:
``report_unexpected`` prints one concise line, and only adds a
traceback when verbose mode is on. ``guard`` wraps a ``main(argv)``
entry point so every command gets this behaviour for free.

Verbose mode is process-global state in this module: ``set_verbose``
/ ``is_verbose``. Sources, in priority order: the ``--verbose`` /
``-v`` flag (see cli.main), ``ALEDGER_VERBOSE=1``, a subcommand's own
``--verbose`` flag. Library code (e.g. journal) reads ``is_verbose``
to decide whether an error message may carry detail that would
otherwise be withheld (raw journal lines, tracebacks).
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

__all__ = [
    "AledgerError", "ERROR_CODES", "is_verbose", "set_verbose",
    "verbose_enabled", "vlog", "timed", "format_error", "report_error",
    "report_unexpected", "from_exception", "guard",
    "extract_verbose", "report_missing_package",
]

# code -> (default hint, exit code). Hints are short fix commands.
ERROR_CODES: dict[str, tuple[str, int]] = {
    "usage": ("run `aledger --help`", 2),
    "no-journal": ("run `aledger init --example` or "
                   "`aledger quickstart FILE.csv`", 1),
    "no-rules": ("check `aledger rules list`; seed with "
                 "`aledger init --example`", 1),
    "no-csv": ("pass an existing CSV file path", 1),
    "bad-csv": ("check the CSV header and date format (%m/%d/%Y)", 1),
    "bad-journal": ("open the journal at the reported line; "
                    "every transaction must balance", 1),
    "bad-rules": ("check the rules file at the reported line", 1),
    "bad-date": ("use a fuzzy date like `last 6 months` or "
                 "`2026-01-01`", 2),
    "bad-config": ("check $ALEDGER_DATA/config/aledger.yaml", 1),
    "bad-household": ("use a slug id: letters, digits, `-`, `_`", 2),
    "bad-organization": ("use a slug id: letters, digits, `-`, `_`", 2),
    "archived": ("restore it first: `aledger org restore <id>`", 1),
    "bad-input": ("check the reported value and retry", 1),
    "not-found": ("check the path exists", 1),
    "init-exists": ("re-run with `--force` to overwrite", 1),
    "init-usage": ("pick exactly one of `--example` or `--empty`", 2),
    "no-example-data": ("check out the repo data-example/ directory", 1),
    "seed-missing": ("check out the repo data-example/ directory", 1),
    "ambiguous-rules": ("pass the full path of the rules file", 1),
    "editor": ("set EDITOR to an installed editor, or pass the "
               "file path and edit it by hand", 1),
    "remote-unreachable": ("start the server: `docker compose up`", 1),
    "remote-auth": ("check ALEDGER_WEB_TOKEN or "
                    "$ALEDGER_DATA/config/.web-token", 1),
    "remote-forbidden": ("the token user may not access that organization", 1),
    "remote-error": ("check the server log and retry", 1),
    "ollama": ("start Ollama: `ollama serve`", 1),
    "ollama-model": ("pull the model: `ollama pull <model>`", 1),
    "web-token": ("fix ownership: `sudo chown -R $(id -u):$(id -g) "
                  "$ALEDGER_DATA`, or set ALEDGER_WEB_TOKEN", 1),
    "io-error": ("check the path exists and is writable; if a "
                 "container wrote it as another user, fix ownership: "
                 "`sudo chown -R $(id -u):$(id -g) $ALEDGER_DATA`", 1),
    "bad-path": ("use a path inside $ALEDGER_DATA", 1),
    "locked-file": ("secret files are never editor-opened", 1),
    "binary-file": ("only text files are editable", 1),
    "file-too-large": ("split it or edit outside ALedger", 1),
    "no-tty": ("use the headless flag (--list / --print / --dry-run)", 1),
    "no-curses": ("use the headless flag (--list / --print / --dry-run)", 1),
    "broken-install": ("run `git fetch origin && git checkout "
                       "overhaul/vibe-coding-architecture && git pull`", 1),
    "internal": ("re-run with `--verbose` and report the traceback", 1),
}

_VERBOSE = os.environ.get("ALEDGER_VERBOSE", "").strip() in ("1", "true",
                                                             "yes", "on")


def set_verbose(value: bool) -> None:
    """Enable/disable verbose mode for this process."""
    global _VERBOSE
    _VERBOSE = bool(value)


def is_verbose() -> bool:
    """True when verbose output is enabled (flag or ALEDGER_VERBOSE)."""
    return _VERBOSE


def verbose_enabled() -> bool:
    """Alias for is_verbose, for call sites that read better with it."""
    return _VERBOSE


def vlog(message: str) -> None:
    """Verbose-only diagnostic line (stderr, redacted by the caller).

    Terse by default: nothing is printed unless verbose is on.
    """
    if _VERBOSE:
        print(f"aledger: verbose: {message}", file=sys.stderr)


@contextmanager
def timed(label: str) -> Iterator[None]:
    """Verbose-only timing: ``aledger: verbose: <label> took 0.12s``."""
    start = time.monotonic()
    try:
        yield
    finally:
        if _VERBOSE:
            print(f"aledger: verbose: {label} took "
                  f"{time.monotonic() - start:.2f}s", file=sys.stderr)


class AledgerError(Exception):
    """One-line, coded, actionable failure.

    ``code`` must be a key of ERROR_CODES; the default hint and exit
    code come from there unless overridden. ``message`` is a single
    line, already redacted by the raiser (see core.logging.redact).
    """

    def __init__(self, code: str, message: str, hint: str | None = None):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code {code!r}")
        self.code = code
        self.message = message
        self.hint = hint if hint is not None else ERROR_CODES[code][0]
        super().__init__(message)

    @property
    def exit_code(self) -> int:
        return ERROR_CODES[self.code][1]


def format_error(err: AledgerError) -> str:
    """The one line the user sees: code, message, hint."""
    return f"aledger: {err.code}: {err.message} (hint: {err.hint})"


def report_error(err: AledgerError) -> int:
    """Print an AledgerError (redacted) to stderr; return exit code."""
    from .logging import redact  # local import: no import cycle
    print(redact(format_error(err)), file=sys.stderr)
    return err.exit_code


def report_unexpected(exc: BaseException) -> int:
    """Concise line for an unexpected exception; traceback iff verbose.

    Never leaks a stack dump in normal use. The message is redacted
    (secrets/financial data) before printing.
    """
    from .logging import redact  # local import: no import cycle
    detail = f"{type(exc).__name__}: {exc}"
    print(redact(f"aledger: internal: unexpected {detail} "
                 f"(hint: {ERROR_CODES['internal'][0]})"),
          file=sys.stderr)
    if _VERBOSE:
        traceback.print_exception(type(exc), exc, exc.__traceback__)
    return 1


def from_exception(exc: Exception) -> AledgerError:
    """Map a library exception to the closest AledgerError.

    Call sites that know the context (CSV parse, journal parse, date
    parse) should raise AledgerError directly; this is the safety net
    for anything that escapes to a command boundary.
    """
    # Local imports: these packages must not import core.errors at
    # module load in a way that cycles; importing here is safe.
    from ..journal import JournalError
    from ..remote import RemoteError
    from ..ai import OllamaError, OllamaModelMissing, OllamaUnreachable
    if isinstance(exc, AledgerError):
        return exc
    if isinstance(exc, JournalError):
        return AledgerError("bad-journal", str(exc))
    if isinstance(exc, RemoteError):
        code = getattr(exc, "code", None) or "remote-error"
        if code not in ERROR_CODES:
            code = "remote-error"
        return AledgerError(code, str(exc))
    if isinstance(exc, OllamaModelMissing):
        return AledgerError("ollama-model", str(exc))
    if isinstance(exc, OllamaUnreachable):
        return AledgerError("ollama", str(exc))
    if isinstance(exc, OllamaError):
        return AledgerError("ollama", str(exc))
    if isinstance(exc, FileNotFoundError):
        return AledgerError("not-found", str(exc))
    if isinstance(exc, PermissionError):
        return AledgerError("io-error", str(exc))
    if isinstance(exc, OSError):
        return AledgerError("io-error", str(exc))
    if isinstance(exc, ValueError):
        return AledgerError("bad-input", str(exc))
    return AledgerError("internal", f"{type(exc).__name__}: {exc}")


def extract_verbose(argv: list[str]) -> tuple[bool, list[str]]:
    """Pull global ``-v``/``--verbose`` flags out of argv.

    Accepts ``aledger --verbose <cmd>`` and ``aledger <cmd> --verbose``
    (ALEDGER_VERBOSE=1 is read at import). Removed before dispatch
    so subcommand parsers — which also accept their own ``--verbose``
    when run directly — never see a stray flag.
    """
    verbose = False
    kept: list[str] = []
    for tok in argv:
        if tok in ("-v", "--verbose"):
            verbose = True
        else:
            kept.append(tok)
    return verbose, kept


def report_missing_package(exc: Exception) -> None:
    """Actionable error when an `aledger` subpackage cannot import.

    Happens on a partial checkout (e.g. lib/aledger/rules/ was never
    committed because .gitignore hid it). Prints where the `aledger`
    package actually came from so the fix is obvious. First line is
    the coded error; the rest is diagnostics (kept: existing tests
    assert on "git pull", "aledger package:" and "PYTHONPATH:").
    """
    from pathlib import Path
    from .logging import redact  # local import: no import cycle
    try:
        import aledger as _pkg
        pkg_file = getattr(_pkg, "__file__", None) or "not found"
    except Exception:
        pkg_file = "not found"
    provider = "(none)"
    if pkg_file != "not found":
        target = Path(pkg_file).resolve()
        for entry in sys.path:
            if not entry:
                continue
            cand = Path(entry) / "aledger" / "__init__.py"
            if cand.exists() and cand.resolve() == target:
                provider = entry
                break
    print(f"aledger: broken-install: cannot import subpackage: "
          f"{redact(str(exc))}", file=sys.stderr)
    print(f"aledger package: {pkg_file}", file=sys.stderr)
    print(f"PYTHONPATH: {os.environ.get('PYTHONPATH', '(unset)')}",
          file=sys.stderr)
    print(f"sys.path entry that supplied it: {provider}", file=sys.stderr)
    print("hint: this usually means the checkout is missing a package "
          "directory (e.g. lib/aledger/rules/). Fix:", file=sys.stderr)
    print("  git fetch origin && git checkout "
          "overhaul/vibe-coding-architecture && git pull",
          file=sys.stderr)
    print("  ls lib/aledger/rules/", file=sys.stderr)
    print("  git ls-files lib/aledger/rules/", file=sys.stderr)


F = TypeVar("F", bound=Callable[..., int])


def guard(fn: F) -> F:
    """Wrap a ``main(argv) -> int`` entry point in central handling.

    AledgerError -> one coded line, exit 1 (2 for usage). Any other
    exception -> one concise line, traceback only when verbose.
    SystemExit (argparse usage errors, exit 2) and KeyboardInterrupt
    pass through untouched.
    """
    def wrapper(*args, **kwargs) -> int:  # type: ignore[no-untyped-def]
        try:
            return fn(*args, **kwargs)
        except AledgerError as exc:
            return report_error(exc)
        except Exception as exc:  # noqa: BLE001 — central handler
            mapped = from_exception(exc)
            if mapped.code == "internal":
                return report_unexpected(exc)
            return report_error(mapped)
    return wrapper  # type: ignore[return-value]
