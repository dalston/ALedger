"""test_web_font — font/readability contract.

Proportional friendly-coding Nerd Font stack (local only,
never bundled/downloaded), 16px default root, rem scaling,
period-bar -/+ buttons right of Read-Only (writer toggle and
viewer badge), persisted 14-22px in 1px steps, WCAG AA text
contrast in dark/light/slate, tabular money in a mono stack.
CSS/JS-contract tests; no browser here.
"""
import re
from pathlib import Path

from aledger.web.login import LOGIN_HTML
from aledger.web.shell import STATIC_VERSION, _period_bar

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
CSS = {n: (STATIC / n).read_text() for n in (
    "themes.css", "layout.css", "components.css",
    "responsive.css")}
ALL_CSS = "\n".join(CSS.values())
THEME_JS = (STATIC / "theme.js").read_text()
DATA = {"organization": "org", "period": "month", "offset": 0,
        "begin": "", "end": "", "period_label": "Jan 2026"}


def test_font_stack_local_proportional_no_download():
    themes = CSS["themes.css"]
    sans = re.search(r"--font-sans:([^;]+);", themes).group(1)
    order = ['"FiraSans Nerd Font"', '"Ubuntu Nerd Font"',
             '"NotoSans Nerd Font"', '"Fira Sans"', ",Ubuntu",
             '"Noto Sans"', "system-ui", "sans-serif"]
    assert [sans.index(x) for x in order] == sorted(
        sans.index(x) for x in order)
    assert "Mono" not in sans  # proportional, not fixed-width
    mono = re.search(r"--font-mono:([^;]+);", themes).group(1)
    assert '"FiraCode Nerd Font"' in mono
    assert mono.rstrip().endswith("monospace")
    # Nothing bundled or fetched: no @font-face, no url().
    assert "@font-face" not in ALL_CSS
    assert "url(" not in ALL_CSS
    # Body/controls use sans; mono only for money/code/dates.
    layout = CSS["layout.css"]
    assert "font-family:var(--font-sans);font-size:1rem" in layout
    assert "button,select,input,textarea{font-family:" \
        "var(--font-sans)" in layout
    assert ".num,.amount,.bal,.big,.total" in CSS["components.css"]
    assert "font-family:var(--font-mono)" in CSS["components.css"]
    assert "font-variant-numeric:tabular-nums" in ALL_CSS


def test_root_16px_line_height_rem_scaling():
    assert "html{font-size:16px}" in CSS["layout.css"]
    assert "line-height:1.55" in CSS["layout.css"]
    # Every other text size is rem, so +/- scales coherently;
    # no breakpoint overrides the user's root size on screen.
    for name, css in CSS.items():
        screen = css.split("@media print")[0]
        for decl in re.findall(r"font-size:([^;}]+)", screen):
            assert decl == "16px" or "rem" in decl, (name, decl)
    assert "html,body{font-size:" not in CSS["responsive.css"]
    # Print pins its own size, ignoring the screen choice.
    assert "html{font-size:11pt!important}" in \
        CSS["responsive.css"]


def _lum(hexv):
    rgb = [int(hexv[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    rgb = [c / 12.92 if c <= 0.03928
           else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2]


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + .05) / (min(la, lb) + .05)


def test_aa_contrast_all_themes_all_surfaces():
    blocks = re.findall(r"(:root(?:\.\w+)?)\{([^}]*)\}",
                        CSS["themes.css"])[:3]
    assert [b[0] for b in blocks] == [
        ":root", ":root.light", ":root.slate"]
    text = ("--fg", "--fg-dim", "--fg-muted", "--green",
            "--red", "--cyan", "--blue", "--yellow",
            "--magenta", "--orange", "--teal")
    for selector, body in blocks:
        var = dict(re.findall(r"(--[\w-]+):(#[0-9a-f]{6})", body))
        surfaces = [var[k] for k in (
            "--bg", "--bg-surface", "--bg-raised", "--bg-inset")]
        for key in text:
            worst = min(_contrast(var[key], s) for s in surfaces)
            assert worst >= 4.5, (selector, key, round(worst, 2))
        # Inverted / filled pairs: header, cursor/editing,
        # primary + login buttons (bg text on blue).
        assert _contrast(var["--status-fg"],
                         var["--status-bg"]) >= 4.5, selector
        assert _contrast(var["--cursor-fg"],
                         var["--cursor-bg"]) >= 4.5, selector
        assert _contrast(var["--bg"], var["--blue"]) >= 4.5, \
            selector


def test_plus_minus_right_of_read_only_both_roles():
    writer = _period_bar(DATA, "dashboards", can_write=True)
    viewer = _period_bar(DATA, "dashboards", can_write=False)
    # Immediately right of the toggle / the viewer badge.
    assert 'Read-Only</button><span class="font-controls"' \
        in writer
    assert 'Read-Only</span><span class="font-controls"' \
        in viewer
    for html in (writer, viewer):
        assert 'role="group" aria-label="Font size"' in html
        # Native buttons: keyboard reachable, exact labels.
        assert '<button class="font-btn" id="font-decrease" ' \
            'type="button" aria-label="Decrease font size"' in html
        assert '<button class="font-btn" id="font-increase" ' \
            'type="button" aria-label="Increase font size"' in html
        assert html.index("font-decrease") < \
            html.index("font-increase")
        assert 'aria-hidden="true"' in html  # decorative icons
        assert 'id="font-size-status"' in html
        assert 'aria-live="polite"' in html


def test_theme_js_steps_bounds_persistence():
    assert "var MIN = 14, MAX = 22, STEP = 1, DEFAULT = 16" \
        in THEME_JS
    assert '"aledger-font-size"' in THEME_JS
    assert "localStorage.getItem(KEY)" in THEME_JS
    assert "localStorage.setItem(KEY, String(size))" in THEME_JS
    assert "document.documentElement.style.fontSize" in THEME_JS
    # Disabled at the bounds; focus handed to the sibling.
    assert "down.disabled = size <= MIN" in THEME_JS
    assert "up.disabled = size >= MAX" in THEME_JS
    assert "up.focus()" in THEME_JS and "down.focus()" in THEME_JS
    # Theme behaviour unchanged.
    assert '"hl-theme"' in THEME_JS and '"slate"' in THEME_JS


def test_phone_touch_and_no_overflow_at_max():
    resp = CSS["responsive.css"]
    coarse = resp.split("@media (pointer:coarse)")[1]
    assert ".font-btn{min-width:44px;min-height:44px}" in coarse
    # Period bar wraps; controls keep priority order on phones,
    # header wraps instead of overflowing at 22px.
    assert ".time-period-bar>.font-controls{order:8}" in resp
    assert ".time-period-bar>.read-only-badge{order:7" in resp
    assert "#header{padding:6px 9px;gap:6px;flex-wrap:wrap}" \
        in resp
    layout = CSS["layout.css"]
    assert ".time-period-bar,#time-period-bar{position:sticky" \
        in layout
    assert "flex-wrap:wrap" in layout
    # Date group can wrap/shrink; inputs are rem-capped.
    assert ".tp-date-group{display:flex" in layout
    assert "max-width:100%" in layout
    # No borders; underline only on hover/focus; shadow focus.
    for decl in re.findall(r"border(?:-[a-z]+)?:[^;}]+", ALL_CSS):
        assert decl.startswith((
            "border:0", "border-radius", "border-spacing")), decl
    for sel in re.findall(
            r"([^{}]+)\{[^}]*text-decoration:underline", ALL_CSS):
        assert ":hover" in sel or ":focus" in sel, sel
    assert ".font-btn{" in layout
    assert "box-shadow:var(--ring)" in layout  # :focus-visible


def test_login_inherits_font_and_assets_within_budget():
    # Same stylesheets + blocking theme.js: login gets the
    # stack and the persisted root size before paint.
    for asset in ("themes.css", "layout.css", "theme.js"):
        assert f"/static/{asset}?v={STATIC_VERSION}" in LOGIN_HTML
    for path in [STATIC / n for n in (
            "themes.css", "layout.css", "components.css",
            "responsive.css", "theme.js")]:
        assert len(path.read_text().splitlines()) <= 300, path
    readme = (ROOT / "README.md").read_text()
    assert "zypper install mozilla-fira-fonts" in readme
    assert "FiraSans Nerd Font" in readme
