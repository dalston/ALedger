"""services.account_colors — algorithmic account colour palette.

Purpose: one deterministic, pleasant, readable colour index per
theme, shared by every interface (Web mirror:
static/account-colors.js, parity-tested).
Public API: PALETTE_SIZE, palette(theme), assign(accounts,
overrides), resolve(account, assignments, overrides),
DEFAULT_OVERRIDES, contrast_ratio(a, b).
Depends on: nothing (core-level pure functions).
Depended on by: web settings/account rendering, tests, TUI legend.

Algorithm: golden-angle hue walk (137.508 degrees) from a fixed
start hue, so consecutive indices are maximally separated and
the 64-entry index only wraps after 64 top-level families —
far beyond any real chart of accounts, so a wrap repeat is
never adjacent/confusing. Saturation/lightness are anchored
per theme: dark/forest get light foregrounds on deep tinted
backgrounds, light gets dark foregrounds on pale tints. Every
8th entry is desaturated (grey family) so neutral accounts
(liabilities) have a true grey index. Foreground/background
pairs and foreground-on-surface are WCAG AA by construction
and test-recomputed for all 64 x 3 entries.
"""
from __future__ import annotations


__all__ = ["PALETTE_SIZE", "THEMES", "TOP_LEVELS",
           "DEFAULT_OVERRIDES", "palette", "assign", "resolve",
           "contrast_ratio", "hue_of"]

PALETTE_SIZE = 64
THEMES = ("dark", "light", "forest")
TOP_LEVELS = ("assets", "liabilities", "equity", "income",
              "expenses")
_START_HUE = 210.0
_GOLDEN = 137.508
# theme -> (fg saturation, fg lightness, bg saturation,
#           bg lightness, surface hex for contrast checks)
_ANCHOR = {
    "dark": (0.72, 0.84, 0.42, 0.20, "#252536"),
    "light": (0.72, 0.24, 0.55, 0.90, "#ffffff"),
    "forest": (0.62, 0.85, 0.38, 0.19, "#1a3022"),
}


def hue_of(index: int) -> float:
    return (_START_HUE + index * _GOLDEN) % 360.0


def _nearest_hue(target: float) -> int:
    return min(range(PALETTE_SIZE),
               key=lambda i: min(abs(hue_of(i) - target),
                                 360 - abs(hue_of(i) - target)))


def _grey_index() -> int:
    return next(i for i in range(PALETTE_SIZE) if i % 8 == 7)


# David's defaults, theme-adjusted by the palette anchors:
# expenses bold yellow, assets bold green, liabilities grey.
DEFAULT_OVERRIDES = {
    "expenses": {"index": _nearest_hue(50), "bold": True},
    "assets": {"index": _nearest_hue(130), "bold": True},
    "liabilities": {"index": _grey_index(), "bold": False},
    "income": {"index": _nearest_hue(190), "bold": True},
    "equity": {"index": _nearest_hue(275), "bold": False},
}


def _hex(h: float, s: float, lightness: float) -> str:
    # Manual HSL, arithmetic identical to the JS mirror
    # (parity-tested byte-for-byte).
    c = (1 - abs(2 * lightness - 1)) * s
    x = c * (1 - abs(((h / 60) % 2) - 1))
    m = lightness - c / 2
    if h < 60:
        rgb = (c, x, 0)
    elif h < 120:
        rgb = (x, c, 0)
    elif h < 180:
        rgb = (0, c, x)
    elif h < 240:
        rgb = (0, x, c)
    elif h < 300:
        rgb = (x, 0, c)
    else:
        rgb = (c, 0, x)
    return "#%02x%02x%02x" % tuple(
        int((v + m) * 255 + 0.5) for v in rgb)


def palette(theme: str) -> list[dict]:
    """64 {index, hue, fg, bg} entries for a theme."""
    if theme not in _ANCHOR:
        theme = "dark"
    fs, fl, bs, bl, _surface = _ANCHOR[theme]
    out = []
    for i in range(PALETTE_SIZE):
        grey = i % 8 == 7
        out.append({
            "index": i, "hue": round(hue_of(i), 2),
            "fg": _hex(hue_of(i), 0.08 if grey else fs, fl),
            "bg": _hex(hue_of(i), 0.06 if grey else bs, bl),
        })
    return out


def _luminance(hex_color: str) -> float:
    vals = [int(hex_color[i:i + 2], 16) / 255.0
            for i in (1, 3, 5)]
    vals = [v / 12.92 if v <= 0.03928
            else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
    return 0.2126 * vals[0] + 0.7152 * vals[1] \
        + 0.0722 * vals[2]


def contrast_ratio(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def surface_of(theme: str) -> str:
    return _ANCHOR.get(theme, _ANCHOR["dark"])[4]


def assign(accounts, overrides=None) -> dict:
    """Stable assignment: top-level families in sorted order
    get palette indices in order (skipping default/override
    indices); descendants inherit their top-level family
    colour so scanning is by family, not rainbow noise."""
    overrides = overrides or {}
    tops = sorted({a.split(":")[0].lower()
                   for a in accounts if a})
    used = {v["index"] for v in DEFAULT_OVERRIDES.values()}
    used |= {v["index"] for v in overrides.values()
             if isinstance(v, dict) and "index" in v}
    out, nxt = {}, 0
    for top in tops:
        if top in overrides:
            out[top] = dict(overrides[top])
        elif top in DEFAULT_OVERRIDES:
            out[top] = dict(DEFAULT_OVERRIDES[top])
        else:
            while nxt in used:
                nxt += 1
            out[top] = {"index": nxt % PALETTE_SIZE,
                        "bold": False}
            used.add(nxt % PALETTE_SIZE)
            nxt += 1
    return out


def resolve(account: str, assignments: dict,
            overrides=None) -> dict:
    """Colour for one account: exact override wins, then the
    nearest ancestor override, then its top-level family."""
    overrides = overrides or {}
    if account in overrides:
        return dict(overrides[account])
    parts = account.split(":")
    for n in range(len(parts) - 1, 0, -1):
        anc = ":".join(parts[:n])
        if anc in overrides:
            return dict(overrides[anc])
    top = parts[0].lower() if parts else ""
    if top in assignments:
        return dict(assignments[top])
    if top in DEFAULT_OVERRIDES:
        return dict(DEFAULT_OVERRIDES[top])
    return {"index": 0, "bold": False}
