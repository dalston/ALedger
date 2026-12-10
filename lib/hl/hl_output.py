"""hl_output -- shared ANSI color helpers for CLI status messages.

Provides TTY-aware color constants and status-prefixed output functions
used across multiple hl modules.  Respects the ``NO_COLOR`` environment
variable (https://no-color.org/).
"""
from __future__ import annotations

import os
import sys

__all__ = [
    "IS_TTY",
    "RED",
    "GREEN",
    "YELLOW",
    "BLUE",
    "BOLD",
    "DIM",
    "NC",
    "info",
    "success",
    "warn",
    "error",
]

# ── Color constants ──────────────────────────────────────────────────

IS_TTY = hasattr(sys.stdout, "isatty") and sys.stdout.isatty() and not os.environ.get("NO_COLOR")

RED = "\033[0;31m" if IS_TTY else ""
GREEN = "\033[0;32m" if IS_TTY else ""
YELLOW = "\033[0;33m" if IS_TTY else ""
BLUE = "\033[0;34m" if IS_TTY else ""
BOLD = "\033[1m" if IS_TTY else ""
DIM = "\033[2m" if IS_TTY else ""
NC = "\033[0m" if IS_TTY else ""


# ── Status helpers ───────────────────────────────────────────────────


def info(msg: str) -> None:
    print(f"{BLUE}[INFO]{NC} {msg}")


def success(msg: str) -> None:
    print(f"{GREEN}[OK]{NC} {msg}")


def warn(msg: str) -> None:
    print(f"{YELLOW}[WARN]{NC} {msg}")


def error(msg: str) -> None:
    print(f"{RED}[ERROR]{NC} {msg}", file=sys.stderr)
