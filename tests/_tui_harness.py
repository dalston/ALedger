"""PTY-based curses test harness.

Drives a real curses application by allocating a pseudo-terminal,
running the application in a worker thread with stdin/stdout redirected
to the slave end, and feeding scripted keystrokes to the master end.

Use ``run_tui(target, keystrokes)`` from a test marked ``pytest.mark.tui``.

The harness only works on platforms with a working ``pty`` module (Linux,
macOS).  Windows / environments without ``/dev/ptmx`` will raise
``HarnessUnavailable`` which callers convert to a skip.
"""

from __future__ import annotations

import errno
import fcntl
import os
import re
import select
import struct
import sys
import termios
import threading
import time
import traceback
from typing import Any, Callable

# Only one TUI test may run at once: curses uses process-global state and we
# temporarily redirect stdin/stdout to the slave fd.
_HARNESS_LOCK = threading.Lock()

# ANSI / VT100 escape sequence stripper.  Covers CSI, OSC, and single-char
# escape forms commonly emitted by curses.
_ANSI_RE = re.compile(
    r'\x1b\[[\d;?=]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[()][\x20-\x7e]|\x1b[=>]'
)


class HarnessUnavailable(RuntimeError):
    """Raised when the host environment cannot allocate a pty."""


class TUIResult:
    """Captured output and final state from a :func:`run_tui` call."""

    def __init__(self, screen: str, raw: bytes, exception: BaseException | None):
        self.screen = screen
        self.raw = raw
        self.exception = exception

    def __contains__(self, needle: str) -> bool:
        return needle in self.screen

    def __str__(self) -> str:
        return self.screen


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ,
                    struct.pack("HHHH", rows, cols, 0, 0))
    except OSError:
        # Best-effort; some kernels reject on slave fds before open.
        pass


def _strip_ansi(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace")
    return _ANSI_RE.sub("", text)


def _drain(master: int, deadline: float, buf: bytearray,
           idle_timeout: float = 0.05) -> None:
    """Read from master fd until idle for ``idle_timeout`` or deadline hit."""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        wait = min(idle_timeout, remaining)
        try:
            r, _, _ = select.select([master], [], [], wait)
        except (OSError, ValueError):
            return
        if not r:
            return
        try:
            chunk = os.read(master, 4096)
        except OSError as e:
            if e.errno in (errno.EIO, errno.EBADF):
                return
            raise
        if not chunk:
            return
        buf.extend(chunk)


def run_tui(
    target: Callable[..., Any],
    keystrokes: list[bytes],
    rows: int = 40,
    cols: int = 120,
    *,
    setup_delay: float = 0.25,
    key_delay: float = 0.08,
    timeout: float = 10.0,
    final_drain: float = 0.4,
    target_args: tuple = (),
    target_kwargs: dict | None = None,
) -> TUIResult:
    """Run ``target`` under a pty + curses, feed ``keystrokes``, capture screen.

    ``target`` is called via ``curses.wrapper(target, *target_args,
    **target_kwargs)`` inside a worker thread whose stdin/stdout are
    redirected to the pty slave.  Keystrokes are bytes written to the master
    fd; an empty bytes object ``b""`` is interpreted as a delay with no
    input.

    Returns a :class:`TUIResult` whose ``screen`` attribute contains the
    captured pty output with ANSI escape sequences stripped.

    Raises :class:`HarnessUnavailable` if the host cannot allocate a pty.
    """
    if target_kwargs is None:
        target_kwargs = {}

    try:
        import pty
        master, slave = pty.openpty()
    except (ImportError, OSError) as e:
        raise HarnessUnavailable(f"cannot allocate pty: {e}") from e

    _set_winsize(slave, rows, cols)
    # Master must be non-blocking so reads don't hang.
    flags = fcntl.fcntl(master, fcntl.F_GETFL)
    fcntl.fcntl(master, fcntl.F_SETFL, flags | os.O_NONBLOCK)

    captured = bytearray()
    exc_holder: list[BaseException] = []

    saved_in = saved_out = saved_err = -1
    saved_term = os.environ.get("TERM")

    with _HARNESS_LOCK:
        try:
            # Save real fds and redirect to slave for the duration.
            saved_in = os.dup(0)
            saved_out = os.dup(1)
            saved_err = os.dup(2)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            os.environ["TERM"] = "xterm-256color"
            os.environ["LINES"] = str(rows)
            os.environ["COLUMNS"] = str(cols)

            import curses

            def worker() -> None:
                try:
                    curses.wrapper(target, *target_args, **target_kwargs)
                except BaseException as e:  # noqa: BLE001
                    exc_holder.append(e)
                    # Emit traceback to captured stream for debugging.
                    try:
                        sys.stderr.write(traceback.format_exc())
                        sys.stderr.flush()
                    except Exception:
                        pass

            thread = threading.Thread(target=worker, name="tui-harness",
                                      daemon=True)
            thread.start()

            # Initial paint.
            deadline = time.monotonic() + timeout
            time.sleep(setup_delay)
            _drain(master, time.monotonic() + setup_delay, captured)

            for keys in keystrokes:
                if time.monotonic() > deadline:
                    break
                if not thread.is_alive():
                    break
                if keys:
                    try:
                        os.write(master, keys)
                    except OSError:
                        break
                time.sleep(key_delay)
                _drain(master, time.monotonic() + key_delay, captured)

            # Final drain — let app finish painting after last keystroke.
            _drain(master, time.monotonic() + final_drain, captured)

            # Wait for worker to exit (may already be done if we sent quit).
            thread.join(timeout=max(0.1, deadline - time.monotonic()))
            if thread.is_alive():
                # Force quit attempt: send Ctrl-C, then close master to EOF.
                try:
                    os.write(master, b"\x03")
                except OSError:
                    pass
                thread.join(timeout=1.0)

            _drain(master, time.monotonic() + 0.1, captured)
        finally:
            # Restore fds and env first so test output is visible.
            try:
                if saved_in >= 0:
                    os.dup2(saved_in, 0)
                    os.close(saved_in)
                if saved_out >= 0:
                    os.dup2(saved_out, 1)
                    os.close(saved_out)
                if saved_err >= 0:
                    os.dup2(saved_err, 2)
                    os.close(saved_err)
            except OSError:
                pass
            if saved_term is None:
                os.environ.pop("TERM", None)
            else:
                os.environ["TERM"] = saved_term
            for fd in (master, slave):
                try:
                    os.close(fd)
                except OSError:
                    pass

    raw = bytes(captured)
    screen = _strip_ansi(raw)
    return TUIResult(screen=screen, raw=raw,
                     exception=exc_holder[0] if exc_holder else None)


def harness_available() -> bool:
    """Return True iff ``run_tui`` can run on this host."""
    try:
        import pty
        m, s = pty.openpty()
    except (ImportError, OSError):
        return False
    try:
        os.close(m)
        os.close(s)
    except OSError:
        pass
    return True
