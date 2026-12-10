"""Vim-compatible color scheme definitions for all TUI interfaces.

Each theme maps semantic color pair IDs to (foreground, background) tuples
using standard curses color constants.  TUI modules call ``apply_theme()``
or ``apply_shared_theme()`` during color initialization.

Pair ID ranges:
    1-17   AI TUI pairs (CP_STATUS .. CP_DASH_DIM)
    20-26  Shared TUI pairs (CP_SH_STATUS_BAR .. CP_SH_POPUP_BORDER)

Usage as library:
    from hl.hl_themes import THEMES, apply_theme, apply_shared_theme, list_themes

Usage from CLI:
    python -m hl.hl_themes --list
    python -m hl.hl_themes --preview slate
"""
from __future__ import annotations

import argparse
import curses
import sys
import textwrap

__all__ = [
    "THEMES", "apply_theme", "apply_shared_theme", "list_themes",
    "DEFAULT_THEME",
    "CP_SH_STATUS_BAR", "CP_SH_TREE_BRANCH", "CP_SH_CURSOR",
    "CP_SH_POPUP", "CP_SH_POPUP_SEL", "CP_SH_POPUP_BORDER", "CP_SH_DIM",
    "WEB_THEMES", "generate_web_theme_css",
]

DEFAULT_THEME = "slate"

# AI TUI color pair IDs (must match hl_ai_tui.py constants)
CP_STATUS = 1
CP_USER = 2
CP_ASSISTANT = 3
CP_SYSTEM = 4
CP_TOOL = 5
CP_INPUT_LABEL = 6
CP_RULE = 7
CP_OVERLAY_BG = 8
CP_OVERLAY_SEL = 9
CP_OVERLAY_KEY = 10
CP_OVERLAY_DIM = 11
CP_SCROLL_IND = 12
CP_DASH_LABEL = 13
CP_DASH_BAR_CPU = 14
CP_DASH_BAR_MEM = 15
CP_DASH_BAR_SWP = 16
CP_DASH_DIM = 17

# Shared TUI color pair IDs — used by cal, cat, and main menu TUIs.
# Range 20-26 avoids conflicts with AI TUI pairs (1-17) and dynamic (18+).
CP_SH_STATUS_BAR = 20
CP_SH_TREE_BRANCH = 21
CP_SH_CURSOR = 22
CP_SH_POPUP = 23
CP_SH_POPUP_SEL = 24
CP_SH_POPUP_BORDER = 25
CP_SH_DIM = 26

# Shorthand color constants (resolved at apply time via curses)
BLACK = "BLACK"
RED = "RED"
GREEN = "GREEN"
YELLOW = "YELLOW"
BLUE = "BLUE"
MAGENTA = "MAGENTA"
CYAN = "CYAN"
WHITE = "WHITE"
DEFAULT = "DEFAULT"  # -1 (terminal default)

_COLOR_MAP = {
    "BLACK": 0, "RED": 1, "GREEN": 2, "YELLOW": 3,
    "BLUE": 4, "MAGENTA": 5, "CYAN": 6, "WHITE": 7,
    "DEFAULT": -1,
}

# ── Theme Definitions ─────────────────────────────────────────────────

# Each theme is a dict mapping CP_* pair IDs to (fg, bg) string tuples.
# "DEFAULT" means terminal default background (-1).

_SLATE = {
    CP_STATUS:       (WHITE, BLUE),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (WHITE, DEFAULT),
    CP_SYSTEM:       (YELLOW, DEFAULT),
    CP_TOOL:         (CYAN, DEFAULT),
    CP_INPUT_LABEL:  (CYAN, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, BLUE),
    CP_OVERLAY_SEL:  (WHITE, MAGENTA),
    CP_OVERLAY_KEY:  (YELLOW, BLUE),
    CP_OVERLAY_DIM:  (CYAN, BLUE),
    CP_SCROLL_IND:   (YELLOW, DEFAULT),
    CP_DASH_LABEL:   (CYAN, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (GREEN, DEFAULT),
    CP_DASH_BAR_SWP: (YELLOW, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, WHITE),
    CP_SH_TREE_BRANCH:  (BLUE, DEFAULT),
    CP_SH_CURSOR:       (BLACK, YELLOW),
    CP_SH_POPUP:        (WHITE, BLUE),
    CP_SH_POPUP_SEL:    (BLACK, CYAN),
    CP_SH_POPUP_BORDER: (CYAN, BLUE),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_DESERT = {
    CP_STATUS:       (BLACK, YELLOW),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (YELLOW, DEFAULT),
    CP_SYSTEM:       (RED, DEFAULT),
    CP_TOOL:         (CYAN, DEFAULT),
    CP_INPUT_LABEL:  (YELLOW, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (YELLOW, BLUE),
    CP_OVERLAY_SEL:  (WHITE, RED),
    CP_OVERLAY_KEY:  (YELLOW, BLUE),
    CP_OVERLAY_DIM:  (BLACK, BLUE),
    CP_SCROLL_IND:   (YELLOW, DEFAULT),
    CP_DASH_LABEL:   (YELLOW, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (YELLOW, DEFAULT),
    CP_DASH_BAR_SWP: (RED, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, YELLOW),
    CP_SH_TREE_BRANCH:  (YELLOW, DEFAULT),
    CP_SH_CURSOR:       (BLACK, YELLOW),
    CP_SH_POPUP:        (YELLOW, BLUE),
    CP_SH_POPUP_SEL:    (BLACK, YELLOW),
    CP_SH_POPUP_BORDER: (YELLOW, BLUE),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_ELFLORD = {
    CP_STATUS:       (WHITE, BLUE),
    CP_USER:         (CYAN, DEFAULT),
    CP_ASSISTANT:    (GREEN, DEFAULT),
    CP_SYSTEM:       (YELLOW, DEFAULT),
    CP_TOOL:         (MAGENTA, DEFAULT),
    CP_INPUT_LABEL:  (CYAN, DEFAULT),
    CP_RULE:         (BLUE, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, BLUE),
    CP_OVERLAY_SEL:  (YELLOW, MAGENTA),
    CP_OVERLAY_KEY:  (CYAN, BLUE),
    CP_OVERLAY_DIM:  (WHITE, BLUE),
    CP_SCROLL_IND:   (CYAN, DEFAULT),
    CP_DASH_LABEL:   (CYAN, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (CYAN, DEFAULT),
    CP_DASH_BAR_SWP: (YELLOW, DEFAULT),
    CP_DASH_DIM:     (BLUE, DEFAULT),
    CP_SH_STATUS_BAR:   (WHITE, BLUE),
    CP_SH_TREE_BRANCH:  (BLUE, DEFAULT),
    CP_SH_CURSOR:       (BLACK, CYAN),
    CP_SH_POPUP:        (WHITE, BLUE),
    CP_SH_POPUP_SEL:    (YELLOW, MAGENTA),
    CP_SH_POPUP_BORDER: (CYAN, BLUE),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_MURPHY = {
    CP_STATUS:       (BLACK, GREEN),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (WHITE, DEFAULT),
    CP_SYSTEM:       (YELLOW, DEFAULT),
    CP_TOOL:         (GREEN, DEFAULT),
    CP_INPUT_LABEL:  (GREEN, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, GREEN),
    CP_OVERLAY_SEL:  (WHITE, MAGENTA),
    CP_OVERLAY_KEY:  (YELLOW, GREEN),
    CP_OVERLAY_DIM:  (BLACK, GREEN),
    CP_SCROLL_IND:   (GREEN, DEFAULT),
    CP_DASH_LABEL:   (GREEN, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (CYAN, DEFAULT),
    CP_DASH_BAR_SWP: (YELLOW, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, GREEN),
    CP_SH_TREE_BRANCH:  (GREEN, DEFAULT),
    CP_SH_CURSOR:       (BLACK, GREEN),
    CP_SH_POPUP:        (WHITE, GREEN),
    CP_SH_POPUP_SEL:    (BLACK, CYAN),
    CP_SH_POPUP_BORDER: (GREEN, GREEN),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_PABLO = {
    CP_STATUS:       (BLACK, WHITE),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (WHITE, DEFAULT),
    CP_SYSTEM:       (YELLOW, DEFAULT),
    CP_TOOL:         (CYAN, DEFAULT),
    CP_INPUT_LABEL:  (WHITE, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (BLACK, WHITE),
    CP_OVERLAY_SEL:  (WHITE, BLUE),
    CP_OVERLAY_KEY:  (BLUE, WHITE),
    CP_OVERLAY_DIM:  (BLACK, WHITE),
    CP_SCROLL_IND:   (WHITE, DEFAULT),
    CP_DASH_LABEL:   (WHITE, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (WHITE, DEFAULT),
    CP_DASH_BAR_SWP: (YELLOW, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, WHITE),
    CP_SH_TREE_BRANCH:  (WHITE, DEFAULT),
    CP_SH_CURSOR:       (BLACK, WHITE),
    CP_SH_POPUP:        (BLACK, WHITE),
    CP_SH_POPUP_SEL:    (WHITE, BLUE),
    CP_SH_POPUP_BORDER: (BLACK, WHITE),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_PEACHPUFF = {
    CP_STATUS:       (BLACK, MAGENTA),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (BLACK, DEFAULT),
    CP_SYSTEM:       (RED, DEFAULT),
    CP_TOOL:         (MAGENTA, DEFAULT),
    CP_INPUT_LABEL:  (MAGENTA, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (BLACK, MAGENTA),
    CP_OVERLAY_SEL:  (WHITE, RED),
    CP_OVERLAY_KEY:  (RED, MAGENTA),
    CP_OVERLAY_DIM:  (BLACK, MAGENTA),
    CP_SCROLL_IND:   (MAGENTA, DEFAULT),
    CP_DASH_LABEL:   (MAGENTA, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (MAGENTA, DEFAULT),
    CP_DASH_BAR_SWP: (RED, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, MAGENTA),
    CP_SH_TREE_BRANCH:  (MAGENTA, DEFAULT),
    CP_SH_CURSOR:       (BLACK, MAGENTA),
    CP_SH_POPUP:        (BLACK, MAGENTA),
    CP_SH_POPUP_SEL:    (WHITE, RED),
    CP_SH_POPUP_BORDER: (RED, MAGENTA),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_RON = {
    CP_STATUS:       (WHITE, RED),
    CP_USER:         (CYAN, DEFAULT),
    CP_ASSISTANT:    (YELLOW, DEFAULT),
    CP_SYSTEM:       (RED, DEFAULT),
    CP_TOOL:         (GREEN, DEFAULT),
    CP_INPUT_LABEL:  (CYAN, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, RED),
    CP_OVERLAY_SEL:  (YELLOW, MAGENTA),
    CP_OVERLAY_KEY:  (CYAN, RED),
    CP_OVERLAY_DIM:  (WHITE, RED),
    CP_SCROLL_IND:   (RED, DEFAULT),
    CP_DASH_LABEL:   (CYAN, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (CYAN, DEFAULT),
    CP_DASH_BAR_SWP: (RED, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (WHITE, RED),
    CP_SH_TREE_BRANCH:  (RED, DEFAULT),
    CP_SH_CURSOR:       (WHITE, RED),
    CP_SH_POPUP:        (WHITE, RED),
    CP_SH_POPUP_SEL:    (YELLOW, MAGENTA),
    CP_SH_POPUP_BORDER: (CYAN, RED),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_TORTE = {
    CP_STATUS:       (WHITE, MAGENTA),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (CYAN, DEFAULT),
    CP_SYSTEM:       (YELLOW, DEFAULT),
    CP_TOOL:         (MAGENTA, DEFAULT),
    CP_INPUT_LABEL:  (MAGENTA, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, MAGENTA),
    CP_OVERLAY_SEL:  (WHITE, BLUE),
    CP_OVERLAY_KEY:  (YELLOW, MAGENTA),
    CP_OVERLAY_DIM:  (CYAN, MAGENTA),
    CP_SCROLL_IND:   (MAGENTA, DEFAULT),
    CP_DASH_LABEL:   (MAGENTA, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (MAGENTA, DEFAULT),
    CP_DASH_BAR_SWP: (YELLOW, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (WHITE, MAGENTA),
    CP_SH_TREE_BRANCH:  (MAGENTA, DEFAULT),
    CP_SH_CURSOR:       (BLACK, CYAN),
    CP_SH_POPUP:        (WHITE, MAGENTA),
    CP_SH_POPUP_SEL:    (WHITE, BLUE),
    CP_SH_POPUP_BORDER: (CYAN, MAGENTA),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_DARKBLUE = {
    CP_STATUS:       (WHITE, BLUE),
    CP_USER:         (CYAN, DEFAULT),
    CP_ASSISTANT:    (WHITE, DEFAULT),
    CP_SYSTEM:       (YELLOW, DEFAULT),
    CP_TOOL:         (GREEN, DEFAULT),
    CP_INPUT_LABEL:  (BLUE, DEFAULT),
    CP_RULE:         (BLUE, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, BLUE),
    CP_OVERLAY_SEL:  (YELLOW, MAGENTA),
    CP_OVERLAY_KEY:  (CYAN, BLUE),
    CP_OVERLAY_DIM:  (WHITE, BLUE),
    CP_SCROLL_IND:   (BLUE, DEFAULT),
    CP_DASH_LABEL:   (BLUE, DEFAULT),
    CP_DASH_BAR_CPU: (CYAN, DEFAULT),
    CP_DASH_BAR_MEM: (BLUE, DEFAULT),
    CP_DASH_BAR_SWP: (YELLOW, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (WHITE, BLUE),
    CP_SH_TREE_BRANCH:  (BLUE, DEFAULT),
    CP_SH_CURSOR:       (BLACK, CYAN),
    CP_SH_POPUP:        (WHITE, BLUE),
    CP_SH_POPUP_SEL:    (YELLOW, MAGENTA),
    CP_SH_POPUP_BORDER: (CYAN, BLUE),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_DELEK = {
    CP_STATUS:       (BLACK, CYAN),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (BLACK, DEFAULT),
    CP_SYSTEM:       (RED, DEFAULT),
    CP_TOOL:         (BLUE, DEFAULT),
    CP_INPUT_LABEL:  (BLUE, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (BLACK, CYAN),
    CP_OVERLAY_SEL:  (WHITE, BLUE),
    CP_OVERLAY_KEY:  (RED, CYAN),
    CP_OVERLAY_DIM:  (BLACK, CYAN),
    CP_SCROLL_IND:   (BLUE, DEFAULT),
    CP_DASH_LABEL:   (BLUE, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (BLUE, DEFAULT),
    CP_DASH_BAR_SWP: (RED, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, CYAN),
    CP_SH_TREE_BRANCH:  (CYAN, DEFAULT),
    CP_SH_CURSOR:       (BLACK, CYAN),
    CP_SH_POPUP:        (BLACK, CYAN),
    CP_SH_POPUP_SEL:    (WHITE, BLUE),
    CP_SH_POPUP_BORDER: (RED, CYAN),
    CP_SH_DIM:          (BLACK, DEFAULT),
}

_EVENING = {
    CP_STATUS:       (BLACK, YELLOW),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (CYAN, DEFAULT),
    CP_SYSTEM:       (YELLOW, DEFAULT),
    CP_TOOL:         (MAGENTA, DEFAULT),
    CP_INPUT_LABEL:  (YELLOW, DEFAULT),
    CP_RULE:         (BLUE, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, BLUE),
    CP_OVERLAY_SEL:  (YELLOW, MAGENTA),
    CP_OVERLAY_KEY:  (CYAN, BLUE),
    CP_OVERLAY_DIM:  (WHITE, BLUE),
    CP_SCROLL_IND:   (YELLOW, DEFAULT),
    CP_DASH_LABEL:   (YELLOW, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (YELLOW, DEFAULT),
    CP_DASH_BAR_SWP: (RED, DEFAULT),
    CP_DASH_DIM:     (BLUE, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, YELLOW),
    CP_SH_TREE_BRANCH:  (YELLOW, DEFAULT),
    CP_SH_CURSOR:       (BLACK, YELLOW),
    CP_SH_POPUP:        (WHITE, BLUE),
    CP_SH_POPUP_SEL:    (YELLOW, MAGENTA),
    CP_SH_POPUP_BORDER: (CYAN, BLUE),
    CP_SH_DIM:          (WHITE, DEFAULT),
}

_KOEHLER = {
    CP_STATUS:       (BLACK, GREEN),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (YELLOW, DEFAULT),
    CP_SYSTEM:       (RED, DEFAULT),
    CP_TOOL:         (CYAN, DEFAULT),
    CP_INPUT_LABEL:  (GREEN, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, GREEN),
    CP_OVERLAY_SEL:  (WHITE, RED),
    CP_OVERLAY_KEY:  (YELLOW, GREEN),
    CP_OVERLAY_DIM:  (BLACK, GREEN),
    CP_SCROLL_IND:   (GREEN, DEFAULT),
    CP_DASH_LABEL:   (GREEN, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (YELLOW, DEFAULT),
    CP_DASH_BAR_SWP: (RED, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, GREEN),
    CP_SH_TREE_BRANCH:  (GREEN, DEFAULT),
    CP_SH_CURSOR:       (BLACK, GREEN),
    CP_SH_POPUP:        (WHITE, GREEN),
    CP_SH_POPUP_SEL:    (WHITE, RED),
    CP_SH_POPUP_BORDER: (YELLOW, GREEN),
    CP_SH_DIM:          (BLACK, DEFAULT),
}

_MORNING = {
    CP_STATUS:       (BLACK, CYAN),
    CP_USER:         (BLUE, DEFAULT),
    CP_ASSISTANT:    (BLACK, DEFAULT),
    CP_SYSTEM:       (RED, DEFAULT),
    CP_TOOL:         (MAGENTA, DEFAULT),
    CP_INPUT_LABEL:  (BLUE, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (BLACK, CYAN),
    CP_OVERLAY_SEL:  (WHITE, MAGENTA),
    CP_OVERLAY_KEY:  (BLUE, CYAN),
    CP_OVERLAY_DIM:  (BLACK, CYAN),
    CP_SCROLL_IND:   (BLUE, DEFAULT),
    CP_DASH_LABEL:   (BLUE, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (BLUE, DEFAULT),
    CP_DASH_BAR_SWP: (RED, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, CYAN),
    CP_SH_TREE_BRANCH:  (BLUE, DEFAULT),
    CP_SH_CURSOR:       (BLACK, CYAN),
    CP_SH_POPUP:        (BLACK, CYAN),
    CP_SH_POPUP_SEL:    (WHITE, MAGENTA),
    CP_SH_POPUP_BORDER: (BLUE, CYAN),
    CP_SH_DIM:          (BLACK, DEFAULT),
}

_SHINE = {
    CP_STATUS:       (BLACK, WHITE),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (BLACK, DEFAULT),
    CP_SYSTEM:       (MAGENTA, DEFAULT),
    CP_TOOL:         (CYAN, DEFAULT),
    CP_INPUT_LABEL:  (CYAN, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (BLACK, WHITE),
    CP_OVERLAY_SEL:  (WHITE, CYAN),
    CP_OVERLAY_KEY:  (MAGENTA, WHITE),
    CP_OVERLAY_DIM:  (BLACK, WHITE),
    CP_SCROLL_IND:   (CYAN, DEFAULT),
    CP_DASH_LABEL:   (CYAN, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (CYAN, DEFAULT),
    CP_DASH_BAR_SWP: (MAGENTA, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (BLACK, WHITE),
    CP_SH_TREE_BRANCH:  (CYAN, DEFAULT),
    CP_SH_CURSOR:       (BLACK, WHITE),
    CP_SH_POPUP:        (BLACK, WHITE),
    CP_SH_POPUP_SEL:    (WHITE, CYAN),
    CP_SH_POPUP_BORDER: (MAGENTA, WHITE),
    CP_SH_DIM:          (BLACK, DEFAULT),
}

_ZELLNER = {
    CP_STATUS:       (WHITE, RED),
    CP_USER:         (GREEN, DEFAULT),
    CP_ASSISTANT:    (BLACK, DEFAULT),
    CP_SYSTEM:       (RED, DEFAULT),
    CP_TOOL:         (MAGENTA, DEFAULT),
    CP_INPUT_LABEL:  (RED, DEFAULT),
    CP_RULE:         (BLACK, DEFAULT),
    CP_OVERLAY_BG:   (WHITE, RED),
    CP_OVERLAY_SEL:  (YELLOW, BLUE),
    CP_OVERLAY_KEY:  (YELLOW, RED),
    CP_OVERLAY_DIM:  (WHITE, RED),
    CP_SCROLL_IND:   (RED, DEFAULT),
    CP_DASH_LABEL:   (RED, DEFAULT),
    CP_DASH_BAR_CPU: (GREEN, DEFAULT),
    CP_DASH_BAR_MEM: (RED, DEFAULT),
    CP_DASH_BAR_SWP: (YELLOW, DEFAULT),
    CP_DASH_DIM:     (BLACK, DEFAULT),
    CP_SH_STATUS_BAR:   (WHITE, RED),
    CP_SH_TREE_BRANCH:  (RED, DEFAULT),
    CP_SH_CURSOR:       (WHITE, RED),
    CP_SH_POPUP:        (WHITE, RED),
    CP_SH_POPUP_SEL:    (YELLOW, BLUE),
    CP_SH_POPUP_BORDER: (YELLOW, RED),
    CP_SH_DIM:          (BLACK, DEFAULT),
}


THEMES: dict[str, dict[int, tuple[str, str]]] = {
    "slate": _SLATE,
    "desert": _DESERT,
    "elflord": _ELFLORD,
    "murphy": _MURPHY,
    "pablo": _PABLO,
    "peachpuff": _PEACHPUFF,
    "ron": _RON,
    "torte": _TORTE,
    "darkblue": _DARKBLUE,
    "delek": _DELEK,
    "evening": _EVENING,
    "koehler": _KOEHLER,
    "morning": _MORNING,
    "shine": _SHINE,
    "zellner": _ZELLNER,
}


def list_themes() -> list[str]:
    """Return sorted list of available theme names."""
    return sorted(THEMES.keys())


def _resolve_color(name: str) -> int:
    """Convert color name string to curses color constant."""
    return _COLOR_MAP.get(name, -1)


def apply_theme(theme_name: str) -> bool:
    """Apply a named theme by reinitializing curses color pairs.

    Returns True if the theme was applied, False if not found.
    Must be called after curses.start_color() and curses.use_default_colors().
    """
    theme = THEMES.get(theme_name)
    if theme is None:
        return False
    for pair_id, (fg_name, bg_name) in theme.items():
        fg = _resolve_color(fg_name)
        bg = _resolve_color(bg_name)
        try:
            curses.init_pair(pair_id, fg, bg)
        except curses.error:
            pass
    return True


def get_theme_colors(theme_name: str) -> dict[int, tuple[str, str]] | None:
    """Return the color map for a theme, or None if not found."""
    return THEMES.get(theme_name)


def apply_shared_theme(theme_name: str | None = None) -> bool:
    """Apply only the shared TUI color pairs (CP_SH_*) from a theme.

    This initializes pair IDs 20-26 used by cal/cat/menu TUIs.
    Call after curses.start_color() and curses.use_default_colors().
    If *theme_name* is None, DEFAULT_THEME is used.
    Returns True if the theme was applied, False if not found.
    """
    name = theme_name or DEFAULT_THEME
    theme = THEMES.get(name)
    if theme is None:
        return False
    for pair_id, (fg_name, bg_name) in theme.items():
        if pair_id < CP_SH_STATUS_BAR:
            continue
        fg = _resolve_color(fg_name)
        bg = _resolve_color(bg_name)
        try:
            curses.init_pair(pair_id, fg, bg)
        except curses.error:
            pass
    return True


# ── Web Theme Definitions ─────────────────────────────────────────────

_WEB_COLOR_PROPS = [
    "bg", "bg-surface", "bg-raised",
    "fg", "fg-dim", "fg-muted",
    "border", "status-bg", "status-fg",
    "cursor-bg", "cursor-fg",
    "green", "red", "cyan", "blue",
    "yellow", "magenta", "orange", "teal",
]

WEB_BASE_CSS = (
    "  --font-mono:  'JetBrains Mono', 'Fira Code', 'Cascadia Code',"
    " 'SF Mono', 'Consolas', monospace;\n"
    "  --font-sans:  'Inter', -apple-system, 'Segoe UI',"
    " system-ui, sans-serif;\n"
    "  --radius:     6px;\n"
    "  --radius-lg:  10px;\n"
    "  --transition: 150ms ease;\n"
)

WEB_THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg":         "#1e1e2e",
        "bg-surface": "#252536",
        "bg-raised":  "#2d2d44",
        "fg":         "#cdd6f4",
        "fg-dim":     "#6c7086",
        "fg-muted":   "#9399b2",
        "border":     "#45475a",
        "status-bg":  "#cdd6f4",
        "status-fg":  "#1e1e2e",
        "cursor-bg":  "#f9e2af",
        "cursor-fg":  "#1e1e2e",
        "green":      "#a6e3a1",
        "red":        "#f38ba8",
        "cyan":       "#89dceb",
        "blue":       "#89b4fa",
        "yellow":     "#f9e2af",
        "magenta":    "#cba6f7",
        "orange":     "#fab387",
        "teal":       "#94e2d5",
    },
    "light": {
        "bg":         "#f5f5f5",
        "bg-surface": "#ffffff",
        "bg-raised":  "#e8e8ef",
        "fg":         "#1e1e2e",
        "fg-dim":     "#6c7086",
        "fg-muted":   "#585b70",
        "border":     "#ccd0da",
        "status-bg":  "#1e1e2e",
        "status-fg":  "#cdd6f4",
        "cursor-bg":  "#df8e1d",
        "cursor-fg":  "#ffffff",
        "green":      "#40a02b",
        "red":        "#d20f39",
        "cyan":       "#179299",
        "blue":       "#1e66f5",
        "yellow":     "#df8e1d",
        "magenta":    "#8839ef",
        "orange":     "#fe640b",
        "teal":       "#179299",
    },
    "slate": {
        "bg":         "#282c34",
        "bg-surface": "#2e3340",
        "bg-raised":  "#353b48",
        "fg":         "#abb2bf",
        "fg-dim":     "#636d83",
        "fg-muted":   "#848b98",
        "border":     "#3e4452",
        "status-bg":  "#abb2bf",
        "status-fg":  "#282c34",
        "cursor-bg":  "#e5c07b",
        "cursor-fg":  "#282c34",
        "green":      "#98c379",
        "red":        "#e06c75",
        "cyan":       "#56b6c2",
        "blue":       "#61afef",
        "yellow":     "#e5c07b",
        "magenta":    "#c678dd",
        "orange":     "#d19a66",
        "teal":       "#56b6c2",
    },
}


def generate_web_theme_css() -> str:
    """Build CSS custom-property blocks from *WEB_THEMES*.

    The ``dark`` theme becomes the bare ``:root`` block (default).
    Every other theme becomes ``:root.<name>``.  Non-color base
    properties (fonts, radius, transition) are appended only to the
    ``:root`` block.
    """
    lines: list[str] = []
    for name, colors in WEB_THEMES.items():
        selector = ":root" if name == "dark" else f":root.{name}"
        lines.append(f"{selector} {{")
        for prop in _WEB_COLOR_PROPS:
            val = colors.get(prop, "")
            lines.append(f"  --{prop + ':':14s}{val};")
        if name == "dark":
            lines.append(WEB_BASE_CSS.rstrip("\n"))
        lines.append("}\n")
    return "\n".join(lines)


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_themes",
        description="Vim-compatible color scheme manager for all TUI interfaces.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl_themes --list                   # list available themes
              hl_themes --preview slate           # show theme color map
        """),
    )
    parser.add_argument("--list", action="store_true",
                        help="List all available theme names")
    parser.add_argument("--preview", metavar="THEME",
                        help="Show color pairs for the named theme")
    return parser


_PAIR_NAMES = {
    CP_STATUS: "status bar",
    CP_USER: "user messages",
    CP_ASSISTANT: "assistant messages",
    CP_SYSTEM: "system messages",
    CP_TOOL: "tool output",
    CP_INPUT_LABEL: "input label",
    CP_RULE: "separator rule",
    CP_OVERLAY_BG: "overlay background",
    CP_OVERLAY_SEL: "overlay selection",
    CP_OVERLAY_KEY: "overlay key hint",
    CP_OVERLAY_DIM: "overlay dim text",
    CP_SCROLL_IND: "scroll indicator",
    CP_DASH_LABEL: "dashboard label",
    CP_DASH_BAR_CPU: "CPU bar",
    CP_DASH_BAR_MEM: "memory bar",
    CP_DASH_BAR_SWP: "swap bar",
    CP_DASH_DIM: "dashboard dim",
    CP_SH_STATUS_BAR: "shared status bar",
    CP_SH_TREE_BRANCH: "shared tree branch",
    CP_SH_CURSOR: "shared cursor",
    CP_SH_POPUP: "shared popup",
    CP_SH_POPUP_SEL: "shared popup selection",
    CP_SH_POPUP_BORDER: "shared popup border",
    CP_SH_DIM: "shared dim text",
}


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.list:
        for name in list_themes():
            marker = " (default)" if name == DEFAULT_THEME else ""
            print(f"  {name}{marker}")
        return 0

    if args.preview:
        theme = THEMES.get(args.preview)
        if theme is None:
            print(f"Error: Unknown theme '{args.preview}'", file=sys.stderr)
            print(f"Available: {', '.join(list_themes())}", file=sys.stderr)
            return 1
        print(f"Theme: {args.preview}")
        print(f"{'Pair':<20} {'Element':<22} {'FG':<10} {'BG'}")
        print("-" * 60)
        for pair_id in sorted(theme.keys()):
            fg, bg = theme[pair_id]
            name = _PAIR_NAMES.get(pair_id, f"pair {pair_id}")
            print(f"CP {pair_id:<17} {name:<22} {fg:<10} {bg}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
