"""tui — interactive terminal screens (curses) for ALedger.

Commands: `aledger accounts` (legacy `categories`), `aledger calendar`, `aledger classify`.
Each screen has a headless mode (--list / --print / --dry-run) so it
works in scripts and without a TTY. Logic lives in tui/logic.py
(TTY-free, tested); the screens in this package are thin curses
wrappers around it. Never import lib/hl/ from here.
"""
from __future__ import annotations
