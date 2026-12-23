"""AL branding: hl logo/site icon replaced with AL (David).

User-facing only: header logo, page titles, login/error/degraded/
Files pages, favicon. Legacy lib/hl code, hledger compatibility
mentions, journal data, and internal keys (hl-theme localStorage,
hl-* syntax-highlight classes) are deliberately untouched.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WEB = REPO / "lib" / "aledger" / "web"


def test_no_user_facing_hl_logo_or_title():
    for py in WEB.glob("*.py"):
        text = py.read_text()
        assert ">hl <small>" not in text, py
        assert "<title>hl" not in text, py
    for name in ("shell.py", "login.py", "errors.py",
                 "degraded.py", "journal_page.py"):
        text = (WEB / name).read_text()
        assert ">AL <small>ALedger</small>" in text, name
        assert 'rel="icon"' in text and "/favicon.svg" in text, name
        assert "apple-touch-icon" in text, name


def test_favicon_is_al_svg_and_whitelisted():
    svg = (WEB / "static" / "favicon.svg").read_text()
    assert "<svg" in svg and ">A</tspan>" in svg and ">L</tspan>" in svg
    assert "hl" not in re.sub(r"<!--.*?-->", "", svg, flags=re.S)
    routes = (WEB / "static_routes.py").read_text()
    assert '"/favicon.svg": ("favicon.svg", "image/svg+xml")' in routes
    assert '"/static/favicon.svg"' in routes
