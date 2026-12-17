"""Account colours (palette/contrast/parity/assignment) +
draggable column widths contract."""
import json
import shutil
import subprocess
from pathlib import Path

from aledger.services import account_colors as ac

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "lib/aledger/web/static"


def test_palette_length_determinism_and_contrast():
    assert ac.PALETTE_SIZE == 64
    for theme in ac.THEMES:
        pal = ac.palette(theme)
        assert pal == ac.palette(theme)
        assert len(pal) == 64
        surface = ac.surface_of(theme)
        for e in pal:
            assert ac.contrast_ratio(e["fg"], e["bg"]) >= 4.5
            assert ac.contrast_ratio(e["fg"], surface) >= 4.5
        hues = [e["hue"] for e in pal]
        assert len(set(hues)) == 64  # no early wrap repeat


def test_defaults_match_david_examples():
    d = ac.DEFAULT_OVERRIDES
    assert d["expenses"]["bold"] and d["assets"]["bold"]
    # expenses hue is yellow-family, assets green-family,
    # liabilities is a desaturated grey index
    assert 35 <= ac.hue_of(d["expenses"]["index"]) <= 70
    assert 100 <= ac.hue_of(d["assets"]["index"]) <= 160
    assert d["liabilities"]["index"] % 8 == 7


def test_assignment_order_inheritance_override():
    accounts = ["expenses:food", "assets:bank:checking",
                "custom:thing", "aaa:first", "income:salary"]
    a = ac.assign(accounts)
    # unknown top-levels in sorted order, sequential indices
    assert a["aaa"]["index"] < a["custom"]["index"]
    # descendants inherit family; exact override wins
    assert ac.resolve("expenses:food", a) == \
        ac.DEFAULT_OVERRIDES["expenses"]
    ov = {"expenses:food": {"index": 3, "bold": False}}
    assert ac.resolve("expenses:food:groceries", a, ov) == \
        {"index": 3, "bold": False}
    assert ac.resolve("assets:bank", a, ov) == \
        ac.DEFAULT_OVERRIDES["assets"]


def test_js_palette_parity():
    node = shutil.which("node")
    if not node:
        return
    script = (
        "global.window={};global.document={"
        "documentElement:{classList:{contains:()=>false}},"
        "querySelectorAll:()=>[],body:{}};"
        "global.localStorage={getItem:()=>null};"
        "global.MutationObserver=class{observe(){}};"
        + (STATIC / "account-colors.js").read_text()
        + ";console.log(JSON.stringify({"
          "dark:window.hlAccountColors.palette('dark'),"
          "light:window.hlAccountColors.palette('light'),"
          "forest:window.hlAccountColors.palette('forest'),"
          "defaults:window.hlAccountColors.DEFAULTS}))")
    out = subprocess.run([node, "-e", script],
                         capture_output=True, text=True,
                         timeout=30)
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    for theme in ac.THEMES:
        for js, py in zip(data[theme], ac.palette(theme)):
            assert js["fg"] == py["fg"], (theme, js, py)
            assert js["bg"] == py["bg"], (theme, js, py)
    for name, spec in ac.DEFAULT_OVERRIDES.items():
        assert data["defaults"][name]["index"] == spec["index"]


def test_columns_and_settings_contract():
    cols = (STATIC / "columns.js").read_text()
    for needle in ("pointerdown", "ArrowRight", "Home", "End",
                   "dblclick", "aledger-col-widths:",
                   "resetAll", "touch-action"):
        assert needle in cols or needle in \
            (STATIC / "columns.css").read_text()
    shell = (REPO / "lib/aledger/web/shell.py").read_text()
    for asset in ("account-colors.js", "columns.js",
                  "transaction-colors.js", "account-colors.css",
                  "columns.css"):
        assert asset in shell
    settings = (REPO / "lib/aledger/web/shell_settings.py") \
        .read_text()
    assert "Transaction Colors" in settings
    assert 'id="txn-colors"' in settings
    assert 'id="reset-col-widths"' in settings
    tc = (STATIC / "transaction-colors.js").read_text()
    for needle in ("txn-swatch", "Reset to auto",
                   "Export overrides", "Add account"):
        assert needle in tc
    css = (STATIC / "account-colors.css").read_text()
    # selection wins over account colour; print drops chips
    assert "tr.selected .acct-colored" in css
    assert "@media print" in css
