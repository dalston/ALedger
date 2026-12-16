"""test_web_font — font/readability contract.

Proportional friendly-coding Nerd Font stack (local only,
never bundled/downloaded), 16px default root, rem scaling,
period-bar -/+ buttons right of Read-Only (writer toggle and
viewer badge), persisted 14-22px in 1px steps, WCAG AA text
contrast in dark/light/forest (forest replaces slate; a
stored "slate" migrates to "forest"), per-theme background
art (dark = colourful nebula space scene, full-page cover
with a portrait phone variant; light/forest = SVG tiles;
Settings checkbox, default ON) that keeps text AA,
chart labels in the theme text colour, tabular money in a
mono stack. CSS/JS-contract tests; no browser here.
"""
import colorsys
import re
from decimal import Decimal
from pathlib import Path

from aledger.web.charts import svg_monthly_bars
from aledger.web.login import LOGIN_HTML
from aledger.web.shell import STATIC_VERSION, _detail, _period_bar
from aledger.web.static_routes import STATIC_FILES

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
CSS = {n: (STATIC / n).read_text() for n in (
    "themes.css", "layout.css", "components.css",
    "responsive.css")}
ALL_CSS = "\n".join(CSS.values())
THEME_JS = (STATIC / "theme.js").read_text()
APP_JS = (STATIC / "app.js").read_text()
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
    # No font bundled/fetched: no @font-face; the only url()s
    # are the in-repo per-theme background SVGs (offline).
    assert "@font-face" not in ALL_CSS
    assert set(re.findall(r'url\("([^"]+)"\)', ALL_CSS)) == {
        "bg-dark.svg", "bg-dark-phone.svg",
        "bg-light.svg", "bg-forest.svg"}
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


def _rgb(hexv):
    return tuple(int(hexv[i:i + 2], 16) for i in (1, 3, 5))


def _lum_rgb(rgb):
    rgb = [c / 255 for c in rgb]
    rgb = [c / 12.92 if c <= 0.03928
           else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2]


def _contrast(a, b):
    la = _lum_rgb(_rgb(a) if isinstance(a, str) else a)
    lb = _lum_rgb(_rgb(b) if isinstance(b, str) else b)
    return (max(la, lb) + .05) / (min(la, lb) + .05)


def _theme_vars():
    blocks = re.findall(r"(:root(?:\.\w+)?)\{([^}]*)\}",
                        CSS["themes.css"])[:3]
    return [(sel, dict(re.findall(
        r"(--[\w-]+):(#[0-9a-f]{6})", body)))
        for sel, body in blocks]


TEXT_VARS = ("--fg", "--fg-dim", "--fg-muted", "--green",
             "--red", "--cyan", "--blue", "--yellow",
             "--magenta", "--orange", "--teal")


def test_aa_contrast_all_themes_all_surfaces():
    blocks = _theme_vars()
    assert [b[0] for b in blocks] == [
        ":root", ":root.light", ":root.forest"]
    assert "slate" not in CSS["themes.css"].split(
        "former slate")[1].split("*/")[1]  # no slate rules
    for selector, var in blocks:
        surfaces = [var[k] for k in (
            "--bg", "--bg-surface", "--bg-raised", "--bg-inset")]
        for key in TEXT_VARS:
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
    # Forest account states: selected = canopy-sky --blue
    # (fg --bg), highlighted = bark-amber --cursor-bg (fg
    # --cursor-fg) — complementary hues, both pairs AA above.
    forest = blocks[2][1]
    hues = [colorsys.rgb_to_hsv(
        *[c / 255 for c in _rgb(forest[k])])[0]
        for k in ("--blue", "--cursor-bg")]
    gap = abs(hues[0] - hues[1]) % 1.0
    assert min(gap, 1 - gap) > 0.25  # >90 degrees apart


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
    # Forest + migration: stored "slate" -> "forest", written
    # back to both keys pre-paint; no slate class ever added.
    assert '"hl-theme"' in THEME_JS
    assert 'if (theme === "slate")' in THEME_JS
    assert 'theme = "forest"' in THEME_JS
    assert 'localStorage.setItem("hl-theme", theme)' in THEME_JS
    assert 'theme === "light" || theme === "forest"' in THEME_JS
    # Background image: default ON (only stored "0" disables),
    # pre-paint theme-bg class, checkbox sync + immediate
    # toggle persisting aledger-background-image.
    assert '"aledger-background-image") !== "0"' in THEME_JS
    assert 'classList.add("theme-bg")' in THEME_JS
    assert 'getElementById("cfg-theme-bg")' in THEME_JS
    assert "bgBox.checked = bgImage" in THEME_JS
    assert '.toggle("theme-bg", bgImage)' in THEME_JS
    assert 'bgImage ? "1" : "0"' in THEME_JS
    # Header cycle dark -> light -> forest; select synced.
    assert '["dark", "light", "forest"]' in APP_JS
    assert 'forest: "🌲"' in APP_JS
    assert 'sel.value = theme' in APP_JS
    assert '"slate"]' not in APP_JS and "slate:" not in APP_JS


def test_background_assets_checkbox_and_media():
    themes = CSS["themes.css"]
    for name in ("dark", "light", "forest"):
        asset = f"bg-{name}.svg"
        assert f'--bg-image:url("{asset}")' in themes
        assert STATIC_FILES[f"/static/{asset}"] == (
            asset, "image/svg+xml")
        svg = (STATIC / asset).read_text()
        assert len(svg.splitlines()) <= 300
        # Offline + static: no script/animation/external ref
        # (the xmlns namespace URI is not a fetch).
        assert "<script" not in svg and "<animate" not in svg
        assert "http" not in svg.replace(
            "http://www.w3.org/2000/svg", "")
        assert 'href="#' in svg or "href=" not in svg
    # Dark nebula: full-page cover scene + portrait phone
    # variant; light/forest keep their 480px tiles.
    assert '--bg-image-phone:url("bg-dark-phone.svg")' in themes
    assert "--bg-size:cover;--bg-repeat:no-repeat" in themes
    assert themes.count("--bg-size:480px 480px") == 2
    assert STATIC_FILES["/static/bg-dark-phone.svg"] == (
        "bg-dark-phone.svg", "image/svg+xml")
    for asset, dims in (("bg-dark.svg", 'width="1600"'),
                        ("bg-dark-phone.svg", 'width="720"')):
        svg = (STATIC / asset).read_text()
        assert dims in svg and "nebula" in svg
        # Layered nebula clouds, galaxy, planet limb, stars.
        for marker in ('id="neb-violet"', 'id="neb-magenta"',
                       'id="neb-teal"', 'id="neb-amber"',
                       'id="galaxy-core"', 'id="planet-rim"',
                       'preserveAspectRatio="xMidYMid slice"'):
            assert marker in svg, (asset, marker)
        assert svg.count("<circle") >= 100  # star field
    # Applied only under the pre-paint class; panes opaque.
    assert ":root.theme-bg body{background-image:" \
        "var(--bg-image)" in CSS["layout.css"]
    assert "background-size:var(--bg-size,480px 480px)" \
        in CSS["layout.css"]
    resp = CSS["responsive.css"]
    # Distinct phone vs large-monitor presentation: tiles
    # scale for light/forest; dark swaps in the portrait
    # nebula on phones and stays cover on large monitors.
    assert ":root.light.theme-bg body,:root.forest.theme-bg" \
        " body{\n    background-size:260px 260px" in resp
    assert "background-position:-70px top" in resp
    assert "background-size:720px 720px" in resp
    assert "background-position:center -140px" in resp
    assert ":root:not(.light):not(.forest).theme-bg body{" \
        in resp
    assert "background-image:var(--bg-image-phone)" in resp
    assert "background-size:cover" in resp
    # Print excludes backgrounds; reduced motion kills motion
    # (the art itself never animates).
    print_css = resp.split("@media print")[1]
    assert ":root.theme-bg body{background-image:" \
        "none!important}" in print_css
    assert "prefers-reduced-motion:reduce" in resp
    assert "animation" not in CSS["layout.css"] + themes
    # Settings: forest option, checkbox immediately next to
    # the select, checked by default (default ON).
    detail = _detail({**DATA, "stats": [],
                      "all_transactions": []}, True)
    assert '<option value="forest">forest</option>' in detail
    assert "slate" not in detail
    assert re.search(
        r'</select><label class="theme-bg-toggle">'
        r'<input type="checkbox"\s+id="cfg-theme-bg" checked>'
        r' Background image</label>', detail)


def test_background_motifs_keep_text_aa():
    # Light/forest tiles: blend every motif colour (fill at
    # its fill-opacity) over the theme --bg: text stays AA.
    for (selector, var), name in zip(
            _theme_vars()[1:], ("light", "forest")):
        svg = (STATIC / f"bg-{name}.svg").read_text()
        motifs = re.findall(
            r'fill="(#[0-9a-f]{6})" fill-opacity="([\d.]+)"',
            svg)
        assert motifs, name
        bg = _rgb(var["--bg"])
        for colour, opacity in motifs:
            alpha = float(opacity)
            assert alpha <= 0.06, (name, colour, alpha)
            fg = _rgb(colour)
            blended = tuple(fg[i] * alpha + bg[i] * (1 - alpha)
                            for i in range(3))
            for key in TEXT_VARS:
                ratio = _contrast(var[key], blended)
                assert ratio >= 4.5, (
                    selector, name, colour, key, round(ratio, 2))
    # Dark nebula scene: composite gradient stops over the
    # deep-space base, then the dark veil rect over the
    # clouds. Every stop alone, every pair of distinct cloud
    # peaks overlapping, and the galaxy core must keep all
    # dark text colours AA (panes/header/period/footer are
    # opaque; this covers text in the content gaps).
    import itertools
    var = _theme_vars()[0][1]
    base = _rgb("#0a0d1f")

    def blend(fg, alpha, bg):
        return tuple(fg[i] * alpha + bg[i] * (1 - alpha)
                     for i in range(3))

    for asset in ("bg-dark.svg", "bg-dark-phone.svg"):
        svg = (STATIC / asset).read_text()
        veil = float(re.search(
            r'fill="#0a0d1f" opacity="([\d.]+)"/>', svg).group(1))
        stops = [(c, float(o)) for c, o in re.findall(
            r'stop-color="(#[0-9a-f]{6})" '
            r'stop-opacity="([\d.]+)"', svg)]
        assert stops and veil >= 0.4, asset
        scenes = [blend(base, veil,
                        blend(_rgb(c), a, base))
                  for c, a in stops if a > 0]
        # Cloud peaks only (neb-* gradients), not the galaxy
        # core / planet rim strokes checked as single stops.
        peaks = sorted(set(re.findall(
            r'id="neb-\w+">\s*<stop offset="0" '
            r'stop-color="(#[0-9a-f]{6})"', svg)))
        assert len(peaks) >= 6, (asset, peaks)  # colourful
        for first, second in itertools.combinations(peaks, 2):
            peak_alpha = max(a for c, a in stops if c == first)
            scenes.append(blend(
                base, veil, blend(
                    _rgb(second), peak_alpha,
                    blend(_rgb(first), peak_alpha, base))))
        for scene in scenes:
            for key in TEXT_VARS:
                ratio = _contrast(var[key], scene)
                assert ratio >= 4.5, (
                    asset, key, round(ratio, 2))


def test_chart_labels_use_theme_text_colour():
    html = svg_monthly_bars([{
        "label": "2026-01", "income": Decimal("10"),
        "expenses": Decimal("4")}])
    assert '<svg class="chart" fill="var(--fg)"' in html
    assert "Income" in html and "2026-01" in html
    # No hard-coded label fill (grey/black) anywhere in chart.
    assert not re.search(r'<text[^>]*fill=', html)
    assert "svg.chart text{fill:var(--fg)}" in \
        CSS["components.css"]
    assert "color:var(--fg)" in CSS["components.css"]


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
            "responsive.css", "theme.js", "app.js",
            "bg-dark.svg", "bg-dark-phone.svg",
            "bg-light.svg", "bg-forest.svg")]:
        assert len(path.read_text().splitlines()) <= 300, path
    readme = (ROOT / "README.md").read_text()
    assert "zypper install mozilla-fira-fonts" in readme
    assert "FiraSans Nerd Font" in readme
