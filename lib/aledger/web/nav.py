"""web.nav — primary navigation: entries, glyphs, link HTML.

One nav definition for the parity shell, the Files editor page,
and the degraded page (previously three hand-copied lists).
The Files view (shortcut 0, owner/editor only) was "Journal"
until Dec 17, 2026; canonical URL /files, /journal redirects
there (web.journal_routes). Internal module/element names keep
"journal" (the file format); only the view label changed.
Narrow widths: ten text labels wrap the header between the
phone dropdown breakpoint and ~1280px, so responsive.css
switches to Nerd Font glyphs there (font stack already leads
with Nerd Fonts, themes.css). Glyphs are aria-hidden; every
link always carries aria-label + title with the text label,
and the label span stays in the accessibility tree
(visually-hidden, never display:none) — never icon-only
without an accessible name. Phone dropdown shows glyph+text.
Glyph choices (Font Awesome codepoints in Nerd Fonts):
  Dashboards f0e4 tachometer · Budget f0d6 money ·
  Burn-down f201 line-chart · Transactions f0ec exchange ·
  Accounts f14a check-square (rapid assign) ·
  Calendar f073 calendar · Workflows f0e8 sitemap ·
  Rules f0ae tasks · Import f019 download ·
  Files f07c folder-open. Shortcuts 1-9 in NAV order,
  then 0 = Files (ten views, one digit each).
"""
from __future__ import annotations

from .html import esc

__all__ = ["NAV", "NAV_GLYPHS", "nav_html"]

NAV = (("dashboards", "Dashboards", "/"),
       ("budget", "Budget", "/budget"),
       ("burndown", "Burn-down", "/burndown"),
       ("transactions", "Transactions", "/transactions"),
       ("accounts", "Accounts", "/accounts"),
       ("calendar", "Calendar", "/calendar"),
       ("workflows", "Workflows", "/workflows"),
       ("rules", "Rules", "/rules"),
       ("import", "Import", "/import"),
       ("files", "Files", "/files"))

NAV_GLYPHS = {
    "dashboards": "\uf0e4", "budget": "\uf0d6",
    "burndown": "\uf201", "transactions": "\uf0ec",
    "accounts": "\uf14a",
    "calendar": "\uf073", "workflows": "\uf0e8",
    "rules": "\uf0ae", "import": "\uf019", "files": "\uf07c",
}


def nav_html(active: str = "", suffix: str = "",
             can_write: bool = True) -> str:
    """Nav links. Files (raw-file access) is owner/editor only:
    viewers get no entry at all (server also 403s). `suffix`
    is appended to each href (query string preserving state)."""
    entries = NAV if can_write else tuple(
        e for e in NAV if e[0] != "files")
    out = []
    for key, label, path in entries:
        cls = "nav-btn active" if key == active else "nav-btn"
        current = ' aria-current="page"' if key == active else ""
        out.append(
            f'<a class="{cls}" data-view="{key}" '
            f'href="{path}{esc(suffix)}" '
            f'aria-label="{label}" title="{label}"{current}>'
            f'<span class="nav-glyph" aria-hidden="true">'
            f'{NAV_GLYPHS[key]}</span>'
            f'<span class="nav-label">{label}</span></a>')
    return "".join(out)
