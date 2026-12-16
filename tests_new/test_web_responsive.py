"""test_web_responsive — responsive/aesthetic contract.

CSS-contract tests (no device/browser here): breakpoints down
to Moto G5 360px and 320px, orientation queries, phone nav
dropdown + floating drawers, always-visible period bar,
shortcut footer hidden when tight, no border lines, underlines
only on hover/focus, shadow-only focus emphasis, tabular
right-aligned numbers. Synthetic journal only.
"""
import os
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from aledger.auth import ACL
from aledger.core.paths import journal_file
from aledger.org import create_organization
from aledger.web import make_handler

ORG = "organization-1"
TOKEN = "responsive-test-token"
STATIC = (Path(__file__).resolve().parents[1]
          / "lib" / "aledger" / "web" / "static")
_JOURNAL = (
    "2026-01-15 ACME PAYROLL\n"
    "    assets:bank:checking         $2500.00\n"
    "    income:salary               $-2500.00\n")


def _serve(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(_JOURNAL)
    acl = ACL()
    acl.grant("local", ORG, "owner")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, TOKEN, True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _get(srv, path, token=TOKEN):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("X-User", "local")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def _css(name):
    return (STATIC / name).read_text()


def _all_css():
    return "\n".join(_css(n) for n in (
        "themes.css", "layout.css", "components.css",
        "responsive.css"))


def test_shell_responsive_contract(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, html = _get(srv, "/")
        assert code == 200
        assert ('<meta name="viewport" content="width=device-width, '
                'initial-scale=1">') in html
        # Skip link is the first thing in <body>.
        body = html.split("<body", 1)[1].split(">", 1)[1]
        assert body.lstrip().startswith(
            '<a class="skip-link" href="#content">')
        for marker in (
                'id="nav-toggle"', 'aria-controls="primary-nav"',
                'id="primary-nav"', 'id="accounts-toggle"',
                'aria-controls="sidebar"', 'id="detail-toggle"',
                'aria-controls="detail"', 'class="panel-toggles"',
                'id="drawer-backdrop"', 'class="drawer-close"',
                'id="help-open"', 'aria-controls="help-overlay"',
                'id="time-period-bar"', 'id="tp-range"',
                'id="entry-open"', 'id="edit-mode-btn"',
                'id="org-switcher"', 'id="theme-toggle"',
                "/static/responsive.css"):
            assert marker in html, marker
        assert html.count('aria-expanded="false"') >= 4
        # responsive.css loads last so it can override.
        assert (html.index("components.css")
                < html.index("responsive.css"))
        code, css = _get(srv, "/static/responsive.css", token=None)
        assert code == 200 and "max-width:380px" in css
        code, _ = _get(srv, "/static/nope.css", token=None)
        assert code == 404
    finally:
        srv.shutdown()


def test_breakpoints_orientation_and_phone_layout():
    css = _css("responsive.css")
    for query in ("min-width:1601px", "max-width:1100px",
                  "max-width:900px", "max-width:720px",
                  "max-width:480px", "max-width:380px",
                  "max-width:340px", "orientation:portrait",
                  "orientation:landscape", "max-height:520px",
                  "pointer:coarse", "prefers-reduced-motion"):
        assert query in css, query
    # Phone: nav is a dropdown, panes are floating drawers.
    assert "body.nav-open #primary-nav" in css
    assert "body.accounts-open #sidebar" in css
    assert "body.detail-open #detail" in css
    assert "translateX(-105%)" in css
    assert "translateX(105%)" in css
    assert ".drawer-backdrop" in css
    # Floating thumb-edge panel access on phones.
    assert re.search(r"\.panel-toggles\{position:fixed", css)
    # Grids stack, tables scroll in their wrap, no page x-scroll.
    assert ".widget-grid,.cards{grid-template-columns:minmax(0,1fr)}" \
        in css
    assert ".table-wrap table{min-width:" in css
    # Touch targets.
    assert "min-height:44px" in css
    assert "min-width:44px" in css


def test_period_bar_always_visible_footer_lowest_priority():
    layout, resp = _css("layout.css"), _css("responsive.css")
    assert re.search(
        r"\.time-period-bar,#time-period-bar\{position:sticky",
        layout)
    # Never hidden on screen (print may hide it).
    screen = resp.split("@media print")[0]
    assert not re.search(
        r"\.time-period-bar[^{]*\{[^}]*display:none", screen)
    # Range is ordered onto the first phone line, not scrolled away.
    assert ".time-period-bar>.tp-range{order:3" in resp
    # Shortcut footer hides when tight; help stays reachable.
    assert re.search(
        r"@media \(max-width:720px\),\s*"
        r"\(max-width:900px\) and \(orientation:portrait\)\{"
        r"\s*#footer\{display:none\}", resp)


def test_aesthetic_no_borders_no_underlines_shadow_focus():
    css = _all_css()
    # No border lines: only border:0 resets, radius, spacing.
    for decl in re.findall(r"border(?:-[a-z]+)?:[^;}]+", css):
        assert decl.startswith((
            "border:0", "border-radius", "border-spacing")), decl
    assert "var(--border)" not in css
    # Underlines only on hover/focus of clickable links.
    assert "a{color:var(--blue);text-decoration:none}" in css
    assert "a:hover,a:focus-visible{text-decoration:underline" in css
    for sel in re.findall(r"([^{}]+)\{[^}]*text-decoration:underline",
                          css):
        assert ":hover" in sel or ":focus" in sel, sel
    # Separation + focus emphasis by shadow only (no layout shift).
    assert "--shadow:" in css and "--shadow-lg:" in css
    assert ".widget:focus-within" in css
    assert "#sidebar:focus-within" in css
    assert "transition:box-shadow" in css
    # Numbers first; dark/light palette retained, forest bg.
    from aledger.web.dashboard import SHARED_CSS
    assert "max-width:380px" in SHARED_CSS
    assert "font-variant-numeric:tabular-nums" in css
    assert ".num,.amount,.total{text-align:right}" in css
    for hexvalue in ("#1e1e2e", "#252536", "#cdd6f4", "#12241a"):
        assert hexvalue in css
