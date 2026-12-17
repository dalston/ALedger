"""web.html — HTML escaping (one definition for every view).

Purpose: esc() for all server-rendered HTML/SVG. Presentation
  only; no domain logic.
Public API: esc.
Depends on: stdlib html. Depended on by: web views/shell/charts.
Invariant: None -> '', everything else str() + quote=True escape.
"""
from __future__ import annotations

import html

__all__ = ["esc"]


def esc(value) -> str:
    """Escape a value for HTML text/attribute context."""
    return html.escape("" if value is None else str(value),
                       quote=True)
