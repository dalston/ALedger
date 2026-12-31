"""Settings gear: right of font -/+, toggles right panel
into Settings mode (Appearance/General sub-tabs); Settings
is no longer a normal detail tab. Alt+, toggles too."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from aledger.web.shell import _detail, _period_bar
from aledger.web.static_routes import STATIC_FILES

STATIC = (Path(__file__).parent.parent / "lib" / "aledger"
          / "web" / "static")
DATA = {"organization": "org", "period": "month", "offset": 0,
        "begin": "", "end": "", "period_label": "Jan 2026",
        "uncategorized_only": False, "uncategorized_count": 0}
DETAIL = _detail({**DATA, "stats": [], "all_transactions": []},
                 True)


def test_gear_immediately_right_of_font_buttons():
    for active in ("dashboards", "transactions"):
        bar = _period_bar(DATA, active, True)
        order = [bar.index(x) for x in (
            'id="edit-mode-btn"', 'id="font-decrease"',
            'id="font-increase"', 'id="settings-gear"')]
        assert order == sorted(order), active
        gear = bar[bar.index('id="settings-gear"'):]
        assert 'aria-pressed="false"' in gear
        assert 'aria-label="Settings"' in gear
        assert 'title="Settings (Alt+,)"' in gear
        assert "<svg" in gear  # inline gear, not emoji
    bar = _period_bar(DATA, "transactions", True)
    assert bar.index("Uncategorized only") < bar.index(
        'id="font-decrease"') < bar.index('id="settings-gear"')


def test_settings_not_a_normal_tab_but_a_panel_mode():
    normal = DETAIL.split('id="detail-settings"')[0]
    tabs = re.findall(r'data-detail-tab="([^"]+)"', normal)
    assert tabs == ["details", "stats", "chart",
                    "chart-txns", "agent"]
    assert 'data-detail-panel="settings"' not in DETAIL
    assert 'id="detail-normal"' in DETAIL
    assert 'data-panel-mode="normal"' in DETAIL
    settings = DETAIL.split('id="detail-settings"')[1]
    assert 'id="detail-settings" hidden>' in DETAIL
    subtabs = re.findall(r'data-settings-tab="([^"]+)"',
                         settings)
    assert subtabs == ["appearance", "ai", "general"]
    # Nothing from the old Settings tab was lost.
    for marker in ('id="cfg-theme"', 'id="cfg-theme-bg" checked',
                   "Background image", 'data-settings-tab="ai"',
                   'action="/logout"', "Log out",
                   'value="forest"'):
        assert marker in settings, marker
    # Theme controls live in Appearance, logout in General.
    appearance, general = settings.split(
        'data-settings-panel="general"')
    assert 'id="cfg-theme"' in appearance
    assert "Log out" in general
    # Roving tabindex + aria-selected on sub-tabs.
    assert 'aria-selected="true" tabindex="0"' in settings
    assert 'aria-selected="false" tabindex="-1"' in settings


def test_settings_js_toggle_and_drawer_contract():
    js = (STATIC / "settings.js").read_text()
    for marker in ('aria-pressed', 'data-panel-mode',
                   "normal.hidden = on",
                   "settings.hidden = !on",
                   "window.innerWidth <= 1100",
                   "openedDrawer", "sessionStorage",
                   "ArrowRight", "ArrowLeft", "Home", "End",
                   "isSettingsToggle", "hlSettings",
                   "focusActiveTab"):
        assert marker in js, marker
    app = (STATIC / "app.js").read_text()
    assert "hlSettings.isOn()" in app  # Alt+] respects mode
    assert "/static/settings.css" in STATIC_FILES
    assert "/static/settings.js" in STATIC_FILES


def test_gear_css_touch_target_no_borders():
    css = (STATIC / "settings.css").read_text()
    assert "min-width:44px;min-height:44px" in css
    assert "border:" not in css
    assert '[aria-pressed="true"]' in css
    assert "var(--selected-bg)" in css
    assert "#detail-settings[hidden]" in css
    assert "order:9" in css  # phone: after font controls


def test_alt_comma_predicate_via_node():
    node = shutil.which("node")
    assert node, "node required for predicate tests"
    script = """
global.window = {};
require(process.argv[1]);
const k = window.hlKeys;
const ev = o => Object.assign({altKey:false, shiftKey:false,
  ctrlKey:false, metaKey:false, key:"", code:""}, o);
console.log(JSON.stringify({
  altComma: k.isSettingsToggle(ev(
    {altKey:true, key:",", code:"Comma"})),
  plainComma: k.isSettingsToggle(ev(
    {key:",", code:"Comma"})),
  ctrlComma: k.isSettingsToggle(ev(
    {ctrlKey:true, key:",", code:"Comma"})),
  altShiftComma: k.isSettingsToggle(ev(
    {altKey:true, shiftKey:true, key:"<", code:"Comma"})),
}));
"""
    result = subprocess.run(
        [node, "-e", script, str(STATIC / "keys.js")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "altComma": True, "plainComma": False,
        "ctrlComma": False, "altShiftComma": False}
