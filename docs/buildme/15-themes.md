# 15 — Theme System

Color scheme definitions for all interfaces — TUI and Web (`lib/hl/hl_themes.py`).

---

## Module Signature

```python
"""Vim-compatible color scheme definitions for all TUI interfaces.

Each theme maps semantic color pair IDs to (foreground, background) tuples
using standard curses color constants.  TUI modules call apply_theme()
or apply_shared_theme() during color initialization.
"""
from __future__ import annotations

__all__ = [
    "THEMES", "apply_theme", "apply_shared_theme", "list_themes",
    "DEFAULT_THEME",
    "CP_SH_STATUS_BAR", "CP_SH_TREE_BRANCH", "CP_SH_CURSOR",
    "CP_SH_POPUP", "CP_SH_POPUP_SEL", "CP_SH_POPUP_BORDER", "CP_SH_DIM",
    "WEB_THEMES", "generate_web_theme_css",
]

DEFAULT_THEME = "slate"
```

---

## Shared Color Pairs

Semantic constants used by all TUI modules (categories, calendar, AI chat):

| Constant | ID | Purpose |
|----------|----|---------|
| `CP_SH_STATUS_BAR` | — | Status bar background |
| `CP_SH_TREE_BRANCH` | — | Tree branch lines (`├──`) |
| `CP_SH_CURSOR` | — | Selected/highlighted row |
| `CP_SH_POPUP` | — | Popup window background |
| `CP_SH_POPUP_SEL` | — | Popup selected item |
| `CP_SH_POPUP_BORDER` | — | Popup border |
| `CP_SH_DIM` | — | Dimmed/secondary text |

The AI TUI defines its own color pair IDs (`CP_STATUS = 1`, etc.) that map to the same shared pairs via `apply_theme()`.

---

## Theme Dictionary

```python
THEMES: dict[str, dict[int, tuple[int, int]]] = { ... }
```

Each theme maps color pair IDs to `(foreground, background)` tuples using `curses.COLOR_*` constants. 15 themes available:

| Theme | Character |
|-------|-----------|
| darkblue | Dark blue background, bright foreground |
| delek | Light background, dark text |
| desert | Warm tones on dark background |
| elflord | High contrast dark |
| evening | Dark with muted colors |
| koehler | Classic dark terminal |
| morning | Light background |
| murphy | Dark with green accents |
| pablo | Minimal dark |
| peachpuff | Warm light background |
| ron | Dark with red accents |
| shine | Bright light background |
| **slate** | Default — balanced dark theme |
| torte | Dark chocolate |
| zellner | Light with strong colors |

---

## Theme Application

```python
def apply_theme(theme_name: str = DEFAULT_THEME) -> None:
    """Apply a theme to the AI TUI color pairs.

    Initialises curses color pairs for the AI chat interface
    based on the named theme.
    """

def apply_shared_theme(theme_name: str = DEFAULT_THEME) -> None:
    """Apply a theme to the shared color pairs (CP_SH_*).

    Used by the categories TUI, calendar, and other shared
    curses components.
    """

def list_themes() -> list[str]:
    """Return sorted list of available theme names."""
```

### Theme Resolution

Theme name is resolved from: CLI `--theme` flag → `etc/ai.yaml` `web.theme` → `DEFAULT_THEME` ("slate").

---

## Integration Points

- `hl_curses_ui.init_colors()` calls `apply_shared_theme()` for categories/calendar TUIs
- `hl_ai_tui.py` calls `apply_theme()` for the AI chat TUI
- `hl_web_templates.py` calls `generate_web_theme_css()` to build CSS custom-property blocks for the web interface
- `hledger.conf` can set `--color` for hledger's own output

---

## Web Themes

The web interface has its own theme system using CSS custom properties.

### Architecture

```python
WEB_THEMES: dict[str, dict[str, str]]  # theme_name -> {css_property: value}
WEB_BASE_CSS: str                       # non-color properties (fonts, radius, transition)

def generate_web_theme_css() -> str:
    """Build CSS custom-property blocks from WEB_THEMES.

    - 'dark' theme → bare :root {} (default)
    - Other themes → :root.<name> {} (activated by adding class to <html>)
    - Base CSS (fonts, radius, transition) appended only to :root
    """
```

### Available Web Themes

| Theme | Activation | Character |
|-------|------------|-----------|
| **dark** | Default (no class on `<html>`) | Dark background, light text |
| **light** | `<html class="light">` | Light background, dark text |
| **slate** | `<html class="slate">` | Blue-gray mid-tone |

### Theme Cycling

The web UI cycles themes via a toggle button: dark → light → slate → dark. Theme preference is persisted in `localStorage`.

### Integration

`hl_web_templates.py` uses lazy initialization:

```python
_INDEX_HTML: str | None = None

def get_index_html() -> str:
    global _INDEX_HTML
    if _INDEX_HTML is None:
        _INDEX_HTML = (
            _HTML_BEFORE_THEMES
            + generate_web_theme_css()
            + "\n\n"
            + _HTML_AFTER_THEMES
        )
    return _INDEX_HTML
```

The generated CSS is injected between the reset rules and the layout CSS. `WEB_THEMES` in `hl_themes.py` is the single source of truth for all web colors.
