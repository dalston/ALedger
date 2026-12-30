"""web.shell_settings — gear button + Settings panel mode.

Settings is not a normal right-panel tab: the gear (right of
the font -/+ in the period bar) toggles the panel into a
Settings view mode showing only these controls, grouped in
sub-tabs by type. Sections hold only settings that exist:
Appearance (theme select + background-image checkbox beside
it, wired by theme.js/app.js as before) and General (the
not-yet-migrated config note + Log out). Toggle/sub-tab
behaviour: static/settings.js; styles: static/settings.css.
"""
from __future__ import annotations

__all__ = ["GEAR_HTML", "settings_panel"]

# Inline SVG gear: no emoji-font dependence.
GEAR_HTML = (
    '<button class="gear-btn" id="settings-gear" type="button" '
    'aria-pressed="false" aria-controls="detail" '
    'aria-label="Settings" title="Settings (Alt+,)">'
    '<svg viewBox="0 0 16 16" aria-hidden="true" '
    'focusable="false"><g fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round">'
    '<circle cx="8" cy="8" r="2.4"/>'
    '<path d="M8 1.2v2.6M8 12.2v2.6M1.2 8h2.6M12.2 8h2.6'
    'M3.2 3.2l1.8 1.8M11 11l1.8 1.8M12.8 3.2L11 5'
    'M5 11l-1.8 1.8"/></g></svg></button>')


def settings_panel() -> str:
    """Settings view mode of the right panel (hidden at rest;
    settings.js shows it and hides #detail-normal)."""
    from ..ai import DEFAULT_MODEL
    from ..core.config import load_config
    from .html import esc
    ollama = load_config().get("ollama") or {}
    endpoint = esc(ollama.get("endpoint") or "http://127.0.0.1:11434")
    model = esc(ollama.get("model") or DEFAULT_MODEL)
    return f"""<div id="detail-settings" hidden>
<div class="settings-head">Settings</div>
<div class="detail-tabs settings-tabs" role="tablist"
 aria-label="Settings sections">
<button class="detail-tab settings-tab active" type="button"
 role="tab" aria-selected="true" tabindex="0"
 data-settings-tab="appearance">
<span class="tab-label">Appearance</span></button>
<button class="detail-tab settings-tab" type="button"
 role="tab" aria-selected="false" tabindex="-1"
 data-settings-tab="general">
<span class="tab-label">General</span></button>
</div>
<div class="detail-body">
<section data-settings-panel="appearance" role="tabpanel">
<div class="field"><span>Color Theme</span><span class="theme-controls">
<select id="cfg-theme"><option value="dark">dark</option>
<option value="light">light</option><option value="forest">forest</option>
</select><label class="theme-bg-toggle"><input type="checkbox"
 id="cfg-theme-bg" checked> Background image</label></span></div>
<p>Dark, light, or forest; background image on by default.</p>
<p>Font size: the −/+ buttons beside the gear in the
period bar.</p>
<p>Column widths: drag any column header edge (arrows when
focused, double-click resets).
<button type="button" id="reset-col-widths">
Reset all column widths</button></p>
<div class="txn-colors"><h4>Transaction Colors</h4>
<p>Account colour index per top-level account; add any
account. Personal appearance, saved in this browser,
applied by index in every theme.</p>
<div id="txn-colors"></div></div></section>
<section data-settings-panel="general" role="tabpanel" hidden>
<div class="field"><span>Ollama endpoint</span>
<code id="ollama-endpoint">{endpoint}</code></div>
<div class="field"><span>Ollama model</span>
<code id="ollama-model">{model}</code></div>
<button type="button" id="ollama-test">Test connection</button>
<p id="ollama-test-result" role="status" aria-live="polite"></p>
<p>Container reaches host Ollama at
host.docker.internal. If Ollama binds host loopback only,
<code>bin/refresh.sh -d</code> on the host auto-starts a
bridge-only proxy (:11435, never LAN-exposed); detail:
<code>bin/refresh.sh --diagnose</code>.</p>
<p class="not-migrated">Not yet migrated: saving AI endpoint /
model / date-format settings from the web (edit
$ALEDGER_DATA/config/aledger.yaml).</p>
<form method="post" action="/logout">
<button type="submit">Log out</button></form></section>
</div></div>"""
