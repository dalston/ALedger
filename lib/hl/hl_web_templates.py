#!/usr/bin/env python3
"""hl_web_templates — embedded HTML/CSS/JS for the hledger web interface.

Returns the complete single-page application as a string.  No external
template engine; all assets are inlined for zero-dependency deployment.

Usage as library:
    from hl.hl_web_templates import get_index_html
"""
from __future__ import annotations

from hl.hl_themes import generate_web_theme_css

__all__ = ["get_index_html"]

_INDEX_HTML: str | None = None


def get_index_html() -> str:
    """Return the complete SPA HTML document."""
    global _INDEX_HTML  # noqa: PLW0603
    if _INDEX_HTML is None:
        _INDEX_HTML = _HTML_BEFORE_THEMES + generate_web_theme_css() + "\n\n" + _HTML_AFTER_THEMES
    return _INDEX_HTML


_HTML_BEFORE_THEMES = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>hl — hledger interactive</title>
<style>
/* ── Reset & Variables ─────────────────────────────────── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

"""

_HTML_AFTER_THEMES = r"""html, body {
  height: 100%;
  background: var(--bg);
  color: var(--fg);
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.5;
  overflow: hidden;
}

/* ── Layout Shell ──────────────────────────────────────── */
#app {
  display: grid;
  grid-template-rows: auto auto 1fr auto;
  height: 100vh;
  width: 100vw;
}

#header {
  background: var(--status-bg);
  color: var(--status-fg);
  padding: 6px 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-weight: 600;
  font-size: 13px;
  z-index: 100;
  user-select: none;
}
#header .logo { letter-spacing: 1px; }
#header .nav { display: flex; gap: 4px; }
#header .nav-btn {
  background: transparent;
  border: 1px solid transparent;
  color: var(--status-fg);
  padding: 3px 12px;
  border-radius: var(--radius);
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  transition: background var(--transition);
}
#header .nav-btn:hover { background: rgba(0,0,0,.1); }
#header .nav-btn.active {
  background: var(--bg);
  color: var(--fg);
  border-color: var(--border);
}
#header .status-info {
  font-weight: 400;
  font-size: 11px;
  opacity: .7;
}

#main {
  display: grid;
  grid-template-columns: clamp(180px, 18vw, 260px) 1fr clamp(220px, 20vw, 300px);
  overflow: hidden;
}

#footer {
  background: var(--bg-surface);
  border-top: 1px solid var(--border);
  padding: 4px 16px;
  font-size: 11px;
  color: var(--fg-dim);
  display: flex;
  align-items: center;
  gap: 16px;
  user-select: none;
}
#footer kbd {
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: 3px;
  padding: 0 5px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--yellow);
  margin-right: 3px;
}

/* ── Sidebar (left) ────────────────────────────────────── */
#sidebar {
  background: var(--bg-surface);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
#sidebar .sidebar-header {
  padding: 10px 14px 8px;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 1px;
  color: var(--fg-dim);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
#sidebar .sidebar-search {
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
}
#sidebar .sidebar-search input {
  width: 100%;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 5px 10px;
  color: var(--fg);
  font-family: var(--font-mono);
  font-size: 12px;
  outline: none;
}
#sidebar .sidebar-search input:focus {
  border-color: var(--blue);
}
#account-list {
  flex: 1;
  overflow-y: auto;
  padding: 4px 0;
}
.acct-item {
  padding: 3px 8px 3px 0;
  cursor: pointer;
  display: flex;
  align-items: center;
  font-size: 12px;
  transition: background var(--transition);
  white-space: nowrap;
}
.acct-item:hover { background: var(--bg-raised); }
.acct-item.active {
  background: var(--cursor-bg);
  color: var(--cursor-fg);
}
.acct-item .acct-name {
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
  text-align: left;
}
.acct-item .acct-count {
  font-size: 10px;
  color: var(--fg-dim);
  margin-left: 8px;
  flex-shrink: 0;
}
.acct-item.active .acct-count { color: var(--cursor-fg); opacity: .7; }
.acct-indent { display: inline-block; }
.tree-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  cursor: pointer;
  flex-shrink: 0;
  margin-right: 2px;
  transition: transform .15s ease;
  color: var(--fg-dim);
}
.tree-toggle svg { width: 10px; height: 10px; fill: currentColor; }
.tree-toggle.expanded { transform: rotate(90deg); }
.tree-toggle.leaf { visibility: hidden; }
.acct-children { overflow: hidden; }
.acct-children.collapsed { display: none; }

/* ── Content (center) ──────────────────────────────────── */
#content {
  display: flex;
  flex-direction: column;
  overflow-x: auto;
  overflow-y: hidden;
  min-width: 0;
}
#content-toolbar {
  padding: 8px 14px;
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
#search-box {
  flex: 1;
  min-width: 180px;
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 5px 10px;
  color: var(--fg);
  font-family: var(--font-mono);
  font-size: 12px;
  outline: none;
}
#search-box:focus { border-color: var(--blue); }
#search-box::placeholder { color: var(--fg-dim); }

.global-search-bar {
  padding: 6px 14px;
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  gap: 8px;
}
.reset-filters-btn {
  background: none;
  border: 1px solid var(--border);
  color: var(--fg-dim);
  width: 26px;
  height: 26px;
  border-radius: 50%;
  cursor: pointer;
  font-size: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all var(--transition);
  flex-shrink: 0;
}
.reset-filters-btn:hover { color: var(--accent); border-color: var(--accent); }

.toolbar-btn {
  background: var(--bg-surface);
  border: 1px solid var(--border);
  color: var(--fg-muted);
  padding: 4px 10px;
  border-radius: var(--radius);
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 11px;
  transition: all var(--transition);
}
.toolbar-btn:hover { border-color: var(--fg-dim); color: var(--fg); }
.toolbar-btn.active { border-color: var(--blue); color: var(--blue); }

.sort-indicator { color: var(--yellow); font-size: 10px; margin-left: 3px; }

#txn-scroll {
  flex: 1;
  overflow-y: auto;
}

/* ── Transaction Table ─────────────────────────────────── */
#txn-table {
  width: 100%;
  border-collapse: collapse;
}
#txn-table thead th {
  position: sticky;
  top: 0;
  background: var(--bg-surface);
  border-bottom: 2px solid var(--border);
  padding: 6px 12px;
  text-align: left;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
  cursor: pointer;
  user-select: none;
  white-space: nowrap;
  z-index: 10;
}
#txn-table thead th:hover { color: var(--fg); }
#txn-table tbody tr {
  border-bottom: 1px solid var(--border);
  cursor: pointer;
  transition: background var(--transition);
}
#txn-table tbody tr:hover { background: var(--bg-raised); }
#txn-table tbody tr.selected {
  background: var(--cursor-bg);
  color: var(--cursor-fg);
}
#txn-table tbody tr.selected td { color: var(--cursor-fg); }
#txn-table tbody td {
  padding: 5px 12px;
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 300px;
}
.col-sel {
  width: 28px;
  min-width: 28px;
  max-width: 28px;
  padding: 0 4px !important;
  text-align: center;
}
.col-sel input[type=checkbox] {
  accent-color: var(--cyan);
  cursor: pointer;
  margin: 0;
}
.col-date { width: 90px; color: var(--fg-muted); }
.col-desc { min-width: 200px; }
.col-amount {
  width: 100px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.col-category {
  width: 200px;
  color: var(--cyan);
}
td.col-amount { color: var(--green); }
tr.selected td.col-amount { color: var(--cursor-fg); }
.uncat { color: var(--red); font-style: italic; }
tr.selected .uncat { color: var(--cursor-fg); }

/* ── Edit Mode Toggle ────────────────────────────────────── */
.edit-mode-btn {
  background: var(--bg-surface);
  border: 1px solid var(--border);
  color: var(--fg-dim);
  padding: 4px 14px;
  border-radius: var(--radius);
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: .3px;
  transition: all var(--transition);
  user-select: none;
  margin-left: auto;
}
.edit-mode-btn:hover {
  border-color: var(--fg-dim);
  color: var(--fg);
}
.edit-mode-btn.active {
  background: var(--bg);
  border-color: var(--yellow);
  color: var(--yellow);
  box-shadow: inset 1px 1px 4px rgba(0,0,0,.45);
}
.edit-mode-btn.active:hover {
  border-color: var(--yellow);
  color: #ffff87;
}

/* ── Chart Dropdown ──────────────────────────────────────── */
.chart-dropdown { position: relative; }
.chart-menu {
  display: none;
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 4px 0;
  z-index: 100;
  min-width: 170px;
  box-shadow: 0 4px 16px rgba(0,0,0,.35);
}
.chart-menu.open { display: block; }
.chart-menu button {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 6px 14px;
  background: none;
  border: none;
  color: var(--fg);
  font-family: var(--font-mono);
  font-size: 12px;
  cursor: pointer;
  text-align: left;
  white-space: nowrap;
}
.chart-menu button:hover { background: var(--bg-raised); color: var(--blue); }
.chart-menu kbd {
  display: inline-block;
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: 3px;
  padding: 1px 5px;
  font-size: 10px;
  font-family: var(--font-mono);
  color: var(--fg-dim);
  min-width: 22px;
  text-align: center;
}
.temp-chart-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--border);
}
.temp-chart-toolbar .toolbar-btn { font-size: 12px; }
.temp-chart-title {
  flex: 1;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 600;
  color: var(--fg);
}
.temp-chart-subtitle {
  font-size: 11px;
  color: var(--fg-dim);
  margin-left: 10px;
  font-weight: 400;
}
.quick-chart-container {
  padding: 24px;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  overflow-y: auto;
  flex: 1;
}
.quick-chart-container svg { max-width: 100%; height: auto; }
.heatmap-grid {
  display: grid;
  gap: 2px;
  font-family: var(--font-mono);
  font-size: 10px;
}
.heatmap-cell {
  border-radius: 3px;
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 28px;
  min-height: 22px;
  cursor: default;
}
.heatmap-label {
  color: var(--fg-dim);
  font-size: 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: right;
  padding-right: 4px;
}

/* ── Inline Edit ─────────────────────────────────────────── */
.col-edit {
  width: 28px;
  min-width: 28px;
  max-width: 28px;
  padding: 0 4px !important;
  text-align: center;
  overflow: visible !important;
}
.edit-icon {
  display: none;
  cursor: pointer;
  font-size: 13px;
  color: var(--fg-dim);
  opacity: 0;
  transition: opacity .15s;
  user-select: none;
  line-height: 1;
}
body.edit-mode tr:hover .edit-icon,
body.edit-mode tr.selected .edit-icon {
  display: inline;
  opacity: .6;
}
body.edit-mode tr:hover .edit-icon:hover,
body.edit-mode tr.selected .edit-icon:hover {
  opacity: 1;
  color: var(--cyan);
}
tr.editing .edit-icon { display: none; }
tr.editing td {
  padding-top: 2px;
  padding-bottom: 2px;
}
.edit-input {
  width: 100%;
  box-sizing: border-box;
  background: var(--bg);
  color: var(--fg);
  border: 1px solid var(--cyan);
  border-radius: 3px;
  padding: 2px 5px;
  font-family: var(--font-mono);
  font-size: 12px;
  outline: none;
}
.edit-input:focus { border-color: var(--green); box-shadow: 0 0 0 1px var(--green); }
.edit-input.edit-date { width: 95px; }
.edit-input.edit-amount { width: 90px; text-align: right; }
.edit-actions {
  display: flex;
  gap: 2px;
  justify-content: center;
}
.edit-actions button {
  background: none;
  border: none;
  cursor: pointer;
  font-size: 14px;
  padding: 0 3px;
  line-height: 1;
}
.edit-actions .btn-save { color: var(--green); }
.edit-actions .btn-save:hover { color: #5fff5f; }
.edit-actions .btn-cancel { color: var(--red); }
.edit-actions .btn-cancel:hover { color: #ff5f5f; }
.cat-autocomplete {
  position: absolute;
  z-index: 100;
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  max-height: 200px;
  overflow-y: auto;
  box-shadow: 0 4px 12px rgba(0,0,0,.4);
  font-size: 12px;
  min-width: 200px;
}
.cat-autocomplete-item {
  padding: 4px 10px;
  cursor: pointer;
  color: var(--fg);
  white-space: nowrap;
}
.cat-autocomplete-item:hover,
.cat-autocomplete-item.active {
  background: var(--cursor-bg);
  color: var(--cursor-fg);
}

.pagination {
  padding: 8px 14px;
  border-top: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
  color: var(--fg-dim);
}
.pagination button {
  background: var(--bg-surface);
  border: 1px solid var(--border);
  color: var(--fg-muted);
  padding: 3px 10px;
  border-radius: var(--radius);
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 11px;
}
.pagination button:hover:not(:disabled) { border-color: var(--fg-dim); color: var(--fg); }
.pagination button:disabled { opacity: .4; cursor: default; }

/* ── Detail Panel (right) ──────────────────────────────── */
#detail {
  background: var(--bg-surface);
  border-left: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  position: relative;
}
#detail-resize-handle {
  position: absolute;
  left: 0; top: 0; bottom: 0;
  width: 5px;
  cursor: col-resize;
  z-index: 10;
  background: transparent;
  transition: background .15s;
}
#detail-resize-handle:hover, #detail-resize-handle.dragging {
  background: var(--accent);
  opacity: .5;
}
#detail .detail-header {
  padding: 0;
  display: flex;
  border-bottom: 1px solid var(--border);
}
.detail-tab {
  flex: 1;
  background: none;
  border: none;
  padding: 10px 6px 8px;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 1px;
  color: var(--fg-dim);
  cursor: pointer;
  border-bottom: 2px solid transparent;
  transition: all var(--transition);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
}
.detail-tab:hover { color: var(--fg); }
.detail-tab.active { color: var(--accent); border-bottom-color: var(--accent); }
.tab-icon { width: 14px; height: 14px; flex-shrink: 0; }
.tab-label { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
#detail.narrow .tab-label { display: none; }
#stats-content { overflow-y: auto; flex: 1; padding: 0; }
#detail-content {
  flex: 1;
  overflow-y: auto;
  padding: 12px 14px;
}
.detail-empty {
  color: var(--fg-dim);
  font-style: italic;
  padding: 20px 0;
  text-align: center;
}
.detail-field {
  margin-bottom: 12px;
}
.detail-label {
  font-size: 10px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
  margin-bottom: 2px;
}
.detail-value {
  font-size: 13px;
}
.detail-amount {
  font-size: 18px;
  font-weight: 700;
  color: var(--green);
  font-variant-numeric: tabular-nums;
}
.detail-postings {
  margin-top: 8px;
}
.posting-row {
  display: flex;
  justify-content: space-between;
  padding: 3px 0;
  font-size: 12px;
  border-bottom: 1px solid var(--border);
}
.posting-account { color: var(--cyan); }
.posting-amount { font-variant-numeric: tabular-nums; }

/* ── Detail Panel Edit Mode ───────────────────────────── */
.detail-edit-input {
  width: 100%;
  box-sizing: border-box;
  background: var(--bg);
  color: var(--fg);
  border: 1px solid var(--cyan);
  border-radius: 3px;
  padding: 4px 6px;
  font-family: var(--font-mono);
  font-size: 12px;
  outline: none;
  margin-top: 2px;
}
.detail-edit-input:focus { border-color: var(--green); box-shadow: 0 0 0 1px var(--green); }
.detail-edit-input.edit-amount { text-align: right; }
.detail-edit-cat-wrap { position: relative; }
.detail-cat-ac {
  position: absolute;
  z-index: 100;
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  max-height: 180px;
  overflow-y: auto;
  box-shadow: 0 4px 12px rgba(0,0,0,.4);
  font-size: 12px;
  min-width: 180px;
  left: 0; right: 0;
}
.detail-cat-ac-item {
  padding: 4px 10px;
  cursor: pointer;
  color: var(--fg);
  white-space: nowrap;
}
.detail-cat-ac-item:hover,
.detail-cat-ac-item.active {
  background: var(--cursor-bg);
  color: var(--cursor-fg);
}
.detail-actions {
  display: flex;
  gap: 8px;
  margin-top: 14px;
  justify-content: flex-end;
}
.detail-actions button {
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 4px 14px;
  font-family: var(--font-mono);
  font-size: 11px;
  cursor: pointer;
  font-weight: 600;
}
.detail-actions .btn-detail-save { color: var(--green); border-color: var(--green); }
.detail-actions .btn-detail-save:hover { background: var(--green); color: var(--bg); }
.detail-actions .btn-detail-cancel { color: var(--fg-dim); }
.detail-actions .btn-detail-cancel:hover { color: var(--fg); border-color: var(--fg-dim); }
.batch-count {
  font-size: 13px;
  font-weight: 700;
  color: var(--yellow);
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
  margin-bottom: 10px;
}
.batch-hint {
  font-size: 11px;
  color: var(--fg-dim);
  font-style: italic;
  margin-bottom: 8px;
}

/* ── Chart Detail List ────────────────────────────────── */
.chart-detail-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
  margin-bottom: 8px;
}
.chart-detail-header .count { font-size: 13px; font-weight: 700; color: var(--blue); }
.chart-detail-header .total { font-size: 13px; font-weight: 600; color: var(--green); font-variant-numeric: tabular-nums; }
.chart-detail-back {
  font-size: 11px;
  color: var(--accent);
  cursor: pointer;
  padding: 4px 0 8px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 8px;
}
.chart-detail-back:hover { text-decoration: underline; }
.chart-detail-list {
  overflow-y: auto;
  max-height: calc(100vh - 260px);
}
.chart-detail-row {
  display: grid;
  grid-template-columns: 80px 1fr auto;
  gap: 8px;
  padding: 6px 4px;
  border-bottom: 1px solid var(--border);
  font-size: 12px;
  cursor: pointer;
  border-radius: 3px;
  transition: background var(--transition);
}
.chart-detail-row:hover { background: var(--cursor-bg); }
.chart-detail-row .cdr-date { color: var(--fg-dim); font-family: var(--font-mono); }
.chart-detail-row .cdr-desc { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--fg); }
.chart-detail-row .cdr-amt { text-align: right; font-variant-numeric: tabular-nums; font-family: var(--font-mono); color: var(--green); }
.chart-batch-toggle {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 0;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
  cursor: pointer;
  user-select: none;
}
.chart-batch-toggle:hover { color: var(--fg); }
.chart-batch-toggle .arrow { transition: transform .15s; }
.chart-batch-toggle .arrow.open { transform: rotate(90deg); }
.chart-batch-section {
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 10px;
  margin-bottom: 10px;
  background: var(--bg);
}
.chart-batch-section.collapsed { display: none; }

/* ── Category Rename (sidebar) ───────────────────────── */
.rename-input {
  width: 100%;
  box-sizing: border-box;
  background: var(--bg);
  color: var(--fg);
  border: 1px solid var(--yellow);
  border-radius: 3px;
  padding: 2px 5px;
  font-family: var(--font-mono);
  font-size: 11px;
  outline: none;
}
.rename-input:focus { border-color: var(--green); box-shadow: 0 0 0 1px var(--green); }
.rename-ac {
  position: absolute;
  z-index: 200;
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  max-height: 160px;
  overflow-y: auto;
  box-shadow: 0 4px 12px rgba(0,0,0,.4);
  font-size: 11px;
  min-width: 180px;
}
.rename-ac-item {
  padding: 3px 8px;
  cursor: pointer;
  color: var(--fg);
  white-space: nowrap;
}
.rename-ac-item:hover,
.rename-ac-item.active {
  background: var(--cursor-bg);
  color: var(--cursor-fg);
}
body.edit-mode .acct-item .rename-btn {
  display: inline;
  opacity: 0;
  cursor: pointer;
  font-size: 11px;
  color: var(--fg-dim);
  margin-left: 4px;
  transition: opacity .15s;
}
body.edit-mode .acct-item:hover .rename-btn {
  opacity: .6;
}
body.edit-mode .acct-item:hover .rename-btn:hover {
  opacity: 1;
  color: var(--yellow);
}
.rename-btn { display: none; }

/* ── Sliding Detail Panels ─────────────────────────────── */
.detail-panel {
  border-bottom: 1px solid var(--border);
}
.detail-panel:last-child { border-bottom: none; }
.detail-panel-header {
  display: flex;
  align-items: center;
  padding: 8px 14px;
  cursor: pointer;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
  background: var(--bg-raised);
  user-select: none;
  transition: color .15s;
}
.detail-panel-header:hover { color: var(--fg); }
.detail-panel-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  margin-right: 6px;
  transition: transform .2s ease;
  flex-shrink: 0;
}
.detail-panel-toggle svg { width: 8px; height: 8px; fill: currentColor; }
.detail-panel.expanded .detail-panel-toggle { transform: rotate(90deg); }
.detail-panel-badge {
  margin-left: auto;
  font-size: 10px;
  background: var(--accent);
  color: #fff;
  border-radius: 8px;
  padding: 1px 6px;
  font-weight: 600;
}
.detail-panel-body {
  overflow: hidden;
  max-height: 0;
  transition: max-height .25s ease;
  padding: 0 14px;
}
.detail-panel.expanded .detail-panel-body {
  max-height: 2000px;
  padding: 10px 14px;
}
.detail-panel.hidden { display: none; }

/* ── Mini Transaction List ─────────────────────────────── */
.mini-txn-list { max-height: 300px; overflow-y: auto; }
.mini-txn-row {
  display: flex;
  align-items: center;
  padding: 4px 0;
  font-size: 11px;
  border-bottom: 1px solid var(--border);
  cursor: pointer;
  transition: background .1s;
}
.mini-txn-row:hover { background: var(--bg-raised); }
.mini-txn-row.selected { background: var(--cursor-bg); color: var(--cursor-fg); }
.mini-txn-check { margin-right: 6px; flex-shrink: 0; }
.mini-txn-date { width: 70px; flex-shrink: 0; color: var(--fg-dim); }
.mini-txn-desc { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mini-txn-amt { width: 70px; text-align: right; font-variant-numeric: tabular-nums; flex-shrink: 0; }

/* ── Dashboard Widget Selection ────────────────────────── */
.dash-widget { cursor: pointer; transition: border-color .15s, box-shadow .15s; position: relative; }
.dash-widget:hover { border-color: var(--accent); }
.dash-widget.selected { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }

/* ── Stats section in detail ───────────────────────────── */
.stats-section {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}
.stats-section h4 {
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
  margin-bottom: 8px;
}
.stat-row {
  display: flex;
  justify-content: space-between;
  padding: 2px 0;
  font-size: 11px;
}
.stat-label { color: var(--fg-muted); }
.stat-value { color: var(--fg); font-variant-numeric: tabular-nums; }

.bar-chart-row {
  display: flex;
  align-items: center;
  margin-bottom: 4px;
  font-size: 11px;
}
.bar-chart-label {
  width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--fg-muted);
  flex-shrink: 0;
}
.bar-chart-bar {
  flex: 1;
  height: 12px;
  background: var(--bg);
  border-radius: 2px;
  margin: 0 8px;
  overflow: hidden;
}
.bar-chart-fill {
  height: 100%;
  border-radius: 2px;
  transition: width var(--transition);
}
.bar-chart-value {
  width: 70px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  color: var(--fg-dim);
  flex-shrink: 0;
}

/* ── Time Period Indicator ────────────────────────────── */
.time-period-bar {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 6px 16px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border);
  font-size: 12px;
  color: var(--fg-muted);
}
.time-period-bar .tp-label {
  font-weight: 600;
  color: var(--yellow);
  text-transform: uppercase;
  letter-spacing: .5px;
}
.time-period-bar .tp-range {
  color: var(--fg);
  cursor: pointer;
  border-bottom: 1px dashed transparent;
  transition: border-color var(--transition);
}
.time-period-bar .tp-range:hover {
  border-bottom-color: var(--fg-dim);
}
.time-period-bar .tp-nav {
  display: flex;
  gap: 4px;
}
.time-period-bar .tp-btn {
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: 3px;
  color: var(--fg-muted);
  padding: 1px 8px;
  cursor: pointer;
  font-size: 11px;
  font-family: var(--font-mono);
}
.time-period-bar .tp-btn:hover { color: var(--fg); border-color: var(--fg-dim); }
.time-period-bar .tp-btn:disabled { opacity: .35; cursor: default; pointer-events: none; }

.tp-period-wrap { position: relative; }
.tp-period-select {
  position: absolute; top: 100%; left: 50%; transform: translateX(-50%);
  background: var(--bg-raised); border: 1px solid var(--border);
  border-radius: 4px; padding: 4px 0; z-index: 100; min-width: 100px;
  box-shadow: 0 4px 12px rgba(0,0,0,.4);
  display: none;
}
.tp-period-select.open { display: block; }
.tp-period-option {
  padding: 4px 14px; cursor: pointer; font-size: 12px;
  color: var(--fg-muted); text-transform: uppercase; letter-spacing: .5px;
}
.tp-period-option:hover { background: var(--bg-surface); color: var(--fg); }
.tp-period-option.active { color: var(--yellow); font-weight: 600; }

/* ── SVG Line Chart ───────────────────────────────────── */
.line-chart-wrap {
  position: relative;
  width: 100%;
  overflow: hidden;
}
.line-chart-wrap svg {
  display: block;
  width: 100%;
  height: 220px;
}
.line-chart-wrap .lc-axis-label {
  font-size: 10px;
  fill: var(--fg-dim);
  font-family: var(--font-mono);
}
.line-chart-wrap .lc-grid {
  stroke: var(--border);
  stroke-width: 0.5;
}
.line-chart-wrap .lc-line {
  fill: none;
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
}
.line-chart-wrap .lc-area {
  opacity: 0.12;
}
.line-chart-wrap .lc-dot {
  r: 3;
  opacity: 0;
  transition: opacity 150ms;
}
.line-chart-wrap:hover .lc-dot { opacity: 1; }
.line-chart-tooltip {
  position: absolute;
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 4px 8px;
  font-size: 11px;
  color: var(--fg);
  pointer-events: none;
  white-space: nowrap;
  display: none;
  z-index: 10;
}

/* ── Calendar View ─────────────────────────────────────── */
#calendar-view { display: none; flex-direction: column; height: 100%; }
#calendar-view.active { display: flex; }

.cal-body {
  flex: 1;
  display: flex;
  overflow: hidden;
}
.cal-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  min-width: 0;
}
.cal-panel {
  width: 300px;
  flex-shrink: 0;
  border-left: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-surface);
}
.cal-panel-header {
  padding: 10px 14px;
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.cal-panel-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--fg-muted);
  text-transform: uppercase;
  letter-spacing: .5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
}
.cal-panel-action {
  background: none;
  border: 1px solid var(--border);
  color: var(--fg-muted);
  border-radius: var(--radius);
  padding: 2px 8px;
  font-size: 11px;
  cursor: pointer;
  white-space: nowrap;
}
.cal-panel-action:hover { border-color: var(--fg-dim); color: var(--fg); }
.cal-panel-body {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px;
}
.cal-panel-empty {
  padding: 24px 12px;
  text-align: center;
  color: var(--fg-dim);
  font-size: 12px;
}
.cal-panel-row {
  display: flex;
  align-items: baseline;
  padding: 5px 4px;
  border-bottom: 1px solid var(--border);
  gap: 6px;
  cursor: pointer;
  font-size: 11px;
  transition: background .1s;
}
.cal-panel-row:hover { background: var(--bg-raised); }
.cal-panel-row:last-child { border-bottom: none; }
.cal-panel-row-date {
  width: 64px;
  flex-shrink: 0;
  color: var(--fg-dim);
  font-variant-numeric: tabular-nums;
}
.cal-panel-row-desc {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cal-panel-row-amt {
  width: 68px;
  text-align: right;
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}
.cal-panel-row-cat {
  font-size: 10px;
  color: var(--fg-dim);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 80px;
  flex-shrink: 0;
}
.cal-panel-section {
  padding: 4px 4px 2px;
  font-size: 10px;
  font-weight: 600;
  color: var(--fg-dim);
  text-transform: uppercase;
  letter-spacing: .5px;
  border-bottom: 1px solid var(--border);
  margin-top: 6px;
}
.cal-panel-section:first-child { margin-top: 0; }
.cal-panel-total {
  padding: 6px 4px;
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  font-weight: 600;
  border-top: 1px solid var(--border);
  margin-top: 2px;
  color: var(--fg-muted);
}
.cal-day.selected { background: var(--bg-raised); outline: 2px solid var(--accent); outline-offset: -2px; }
.cal-day.selected .cal-day-num { color: var(--accent); }

.cal-header {
  padding: 12px 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--border);
}
.cal-header h3 { font-size: 15px; font-weight: 600; }
.cal-nav { display: flex; gap: 8px; }
.cal-nav button {
  background: var(--bg-surface);
  border: 1px solid var(--border);
  color: var(--fg-muted);
  padding: 4px 12px;
  border-radius: var(--radius);
  cursor: pointer;
  font-family: var(--font-mono);
  font-size: 12px;
}
.cal-nav button:hover { border-color: var(--fg-dim); color: var(--fg); }

.cal-grid {
  flex: 1;
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  grid-template-rows: auto repeat(6, 1fr);
  gap: 1px;
  background: var(--border);
  overflow: hidden;
  margin: 1px;
}
.cal-dow {
  background: var(--bg-surface);
  padding: 6px;
  text-align: center;
  font-size: 10px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
}
.cal-day {
  background: var(--bg);
  padding: 4px 6px;
  overflow: hidden;
  cursor: pointer;
  transition: background var(--transition);
  display: flex;
  flex-direction: column;
  min-height: 60px;
}
.cal-day:hover { background: var(--bg-raised); }
.cal-day.today { outline: 2px solid var(--blue); outline-offset: -2px; }
.cal-day.empty { background: var(--bg-surface); cursor: default; }
.cal-day-num {
  font-size: 11px;
  font-weight: 600;
  color: var(--fg-muted);
  margin-bottom: 2px;
}
.cal-day.today .cal-day-num { color: var(--blue); }
.cal-day-txns {
  flex: 1;
  overflow: hidden;
}
.cal-day-txn {
  font-size: 9px;
  padding: 1px 3px;
  border-radius: 2px;
  margin-bottom: 1px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cal-day-total {
  font-size: 10px;
  font-weight: 600;
  color: var(--green);
  margin-top: auto;
  font-variant-numeric: tabular-nums;
}
.cal-forecast {
  border: 1px dashed var(--fg-dim);
  opacity: 0.55;
  font-style: italic;
}
.cal-summary {
  padding: 12px 16px;
  border-top: 1px solid var(--border);
  display: flex;
  gap: 24px;
  font-size: 12px;
}
.cal-summary-item {
  display: flex;
  flex-direction: column;
}
.cal-summary-label { font-size: 10px; color: var(--fg-dim); text-transform: uppercase; letter-spacing: .5px; }
.cal-summary-value { font-size: 16px; font-weight: 700; font-variant-numeric: tabular-nums; }

/* ── Dashboard View ────────────────────────────────────── */
#dashboard-view { display: none; padding: 24px; overflow-y: auto; }
#dashboard-view.active { display: block; }

.dash-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
  margin-bottom: 24px;
}
.dash-card {
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 16px 20px;
}
.dash-card h3 {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
  margin-bottom: 8px;
}
.dash-metric {
  font-size: 28px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
}
.dash-metric-sub {
  font-size: 12px;
  color: var(--fg-dim);
  margin-top: 4px;
}
.dash-card-list {
  list-style: none;
}
.dash-card-list li {
  display: flex;
  justify-content: space-between;
  padding: 3px 0;
  font-size: 12px;
  border-bottom: 1px solid var(--border);
}
.dash-card-list li:last-child { border: none; }

/* ── Dashboard Tabs & Widget System ───────────────────── */
.dash-tabs { display: flex; gap: 0; border-bottom: 1px solid var(--border); margin-bottom: 16px; align-items: center; }
.dash-tab { padding: 8px 16px; cursor: pointer; font-size: 13px; color: var(--fg-dim); border: none; background: none; border-bottom: 2px solid transparent; transition: color .15s, border-color .15s; white-space: nowrap; }
.dash-tab:hover { color: var(--fg); }
.dash-tab.active { color: var(--accent); border-bottom-color: var(--accent); font-weight: 600; }
.dash-tab-add { font-size: 16px; padding: 6px 12px; color: var(--fg-dim); cursor: pointer; background: none; border: none; }
.dash-tab-add:hover { color: var(--accent); }
.dash-toolbar { display: flex; align-items: center; gap: 8px; margin-left: auto; padding-right: 4px; }
.dash-edit-toggle { font-size: 12px; padding: 4px 12px; border-radius: 4px; cursor: pointer; border: 1px solid var(--border); background: var(--bg-surface); color: var(--fg-dim); transition: all .15s; }
.dash-edit-toggle:hover { border-color: var(--accent); color: var(--accent); }
.dash-edit-toggle.active { background: var(--accent); color: #fff; border-color: var(--accent); }
.dash-page-name { font-size: 14px; font-weight: 600; color: var(--fg); margin-bottom: 12px; display: none; }
.dash-page-name.editing { display: block; background: var(--bg-surface); border: 1px solid var(--border); border-radius: 4px; padding: 4px 8px; outline: none; cursor: text; }
.dash-page-name.editing:focus { border-color: var(--accent); }
.dash-widgets { display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; }
.dash-widgets.single-widget { grid-template-columns: 1fr; }
.dash-widget { background: var(--bg-surface); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 16px 20px; position: relative; min-height: 120px; }
.dash-widget.no-border { border-color: transparent; }
.dash-widget h3 { margin: 0 0 12px; font-size: 13px; font-weight: 600; text-transform: uppercase; letter-spacing: .5px; color: var(--fg-dim); }
.dash-widget-body { min-height: 80px; }
.dash-widget-actions { position: absolute; top: 8px; right: 8px; display: flex; gap: 4px; }
.dash-widget-actions button { width: 24px; height: 24px; border-radius: 4px; border: 1px solid var(--border); background: var(--bg-surface); color: var(--fg-dim); cursor: pointer; font-size: 12px; display: flex; align-items: center; justify-content: center; }
.dash-widget-actions button:hover { border-color: var(--accent); color: var(--accent); }
.dash-widget-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.dash-widget-header h3 { margin: 0; }
.dash-chart-type-ctrl { display: flex; align-items: center; gap: 4px; margin-left: auto; margin-right: 8px; }
.dash-chart-select { font-size: 10px; padding: 2px 4px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--bg-surface); color: var(--fg-dim); cursor: pointer; outline: none; }
.dash-chart-select:hover, .dash-chart-select:focus { border-color: var(--accent); color: var(--fg); }
.dash-chart-save { font-size: 11px; width: 20px; height: 20px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--bg-surface); color: var(--accent); cursor: pointer; display: flex; align-items: center; justify-content: center; opacity: 0.7; transition: opacity var(--transition); }
.dash-chart-save:hover { opacity: 1; border-color: var(--accent); }
.dash-chart-save.hidden { display: none; }
.dash-widget-btn { width: 24px; height: 24px; border-radius: 4px; border: 1px solid var(--border); background: var(--bg-surface); color: var(--fg-dim); cursor: pointer; font-size: 12px; display: flex; align-items: center; justify-content: center; }
.dash-widget-btn:hover { border-color: var(--accent); color: var(--accent); }
.dash-add-widget { border: 2px dashed var(--border); border-radius: var(--radius-lg); min-height: 120px; display: flex; cursor: pointer; align-items: center; justify-content: center; color: var(--fg-dim); font-size: 14px; transition: border-color .15s, color .15s; grid-column: 1 / -1; }
.dash-add-widget:hover { border-color: var(--accent); color: var(--accent); }

/* ── Widget Expand / Fullscreen / Export ──────────────── */
.dash-widget-hover-actions {
  position: absolute; top: 8px; right: 8px; display: flex; gap: 4px;
  opacity: 0; transition: opacity .15s; z-index: 5; pointer-events: none;
}
.dash-widget:hover .dash-widget-hover-actions,
.dash-widget.widget-expanded .dash-widget-hover-actions { opacity: 1; pointer-events: auto; }
.dash-widget-hover-actions button {
  width: 26px; height: 26px; border-radius: 4px; border: 1px solid var(--border);
  background: var(--bg-surface); color: var(--fg-dim); cursor: pointer; font-size: 13px;
  display: flex; align-items: center; justify-content: center; transition: all .15s;
}
.dash-widget-hover-actions button:hover { border-color: var(--accent); color: var(--accent); }
.dash-widget.widget-expanded {
  grid-column: 1 / -1; z-index: 10;
}
body.widget-fullscreen #header,
body.widget-fullscreen #time-period-bar,
body.widget-fullscreen #sidebar,
body.widget-fullscreen .global-search-bar,
body.widget-fullscreen .dash-tabs,
body.widget-fullscreen .dash-toolbar { display: none !important; }
body.widget-fullscreen #main { grid-template-columns: 1fr !important; }
body.widget-fullscreen #detail {
  position: fixed; right: 0; top: 0; bottom: 0; width: clamp(220px, 20vw, 300px);
  z-index: 200; transform: translateX(calc(100% - 6px)); transition: transform .25s ease;
}
body.widget-fullscreen #detail:hover,
body.widget-fullscreen #detail.panel-pinned { transform: translateX(0); }
body.widget-fullscreen #detail .detail-peek-edge {
  position: absolute; left: 0; top: 0; bottom: 0; width: 6px;
  background: var(--accent); opacity: .3; cursor: pointer;
}
body.widget-fullscreen .dash-widgets { grid-template-columns: 1fr !important; }
body.widget-fullscreen .dash-widget:not(.widget-fullscreen-target) { display: none !important; }
body.widget-fullscreen .dash-widget.widget-fullscreen-target {
  min-height: calc(100vh - 20px); border: none; border-radius: 0;
}
.widget-chart-nav {
  position: fixed; bottom: 0; left: 0; right: 0; height: 48px; z-index: 180;
  display: flex; justify-content: space-between; align-items: center;
  padding: 0 32px; pointer-events: none; opacity: 0; transition: opacity .2s;
}
body.widget-fullscreen .widget-chart-nav.nav-visible { opacity: 1; pointer-events: auto; }
.widget-chart-nav button {
  background: var(--bg-surface); border: 1px solid var(--border); border-radius: 6px;
  color: var(--fg-dim); padding: 6px 16px; font-size: 13px; cursor: pointer;
  transition: all .15s; pointer-events: auto;
}
.widget-chart-nav button:hover { border-color: var(--accent); color: var(--accent); }
.widget-chart-nav button:disabled { opacity: .3; cursor: default; }
.widget-export-menu {
  position: absolute; top: 36px; right: 0; z-index: 50;
  background: var(--bg-surface); border: 1px solid var(--border); border-radius: 6px;
  padding: 4px 0; min-width: 140px; box-shadow: 0 4px 12px rgba(0,0,0,.15);
  display: none;
}
.widget-export-menu.open { display: block; }
.widget-export-menu button {
  display: block; width: 100%; text-align: left; padding: 6px 14px;
  border: none; background: none; color: var(--fg); font-size: 12px;
  cursor: pointer; white-space: nowrap;
}
.widget-export-menu button:hover { background: var(--bg-hover); color: var(--accent); }

/* ── Widget Config Modal ──────────────────────────────── */
.widget-modal-overlay { display: flex; position: fixed; inset: 0; background: rgba(0,0,0,.5); z-index: 900; align-items: center; justify-content: center; }
.widget-modal { background: var(--bg); border: 1px solid var(--border); border-radius: 12px; padding: 24px; min-width: 420px; max-width: 560px; max-height: 80vh; overflow-y: auto; }
.widget-modal h3 { margin: 0 0 16px; font-size: 16px; }
.widget-modal .wm-field { margin-bottom: 12px; }
.widget-modal .wm-field label { display: block; font-size: 12px; color: var(--fg-dim); text-transform: uppercase; letter-spacing: .5px; margin-bottom: 4px; }
.widget-modal .wm-field input, .widget-modal .wm-field select { width: 100%; padding: 8px 10px; background: var(--bg-surface); color: var(--fg); border: 1px solid var(--border); border-radius: 6px; font-size: 13px; font-family: inherit; box-sizing: border-box; }
.widget-modal .wm-field input:focus, .widget-modal .wm-field select:focus { outline: none; border-color: var(--accent); }
.widget-modal .wm-actions { display: flex; gap: 8px; margin-top: 16px; justify-content: flex-end; }
.widget-modal .wm-actions button { padding: 8px 20px; border-radius: 6px; font-size: 13px; cursor: pointer; border: 1px solid var(--border); }
.widget-modal .wm-actions .btn-primary { background: var(--accent); color: #fff; border-color: var(--accent); }
.widget-modal .wm-actions .btn-danger { background: var(--red, #e55); color: #fff; border-color: var(--red, #e55); }

/* ── Color Picker ─────────────────────────────────────── */
.color-picker-row { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }
.color-swatch { width: 24px; height: 24px; border-radius: 4px; cursor: pointer; border: 2px solid transparent; transition: border-color .15s; }
.color-swatch:hover, .color-swatch.selected { border-color: var(--fg); }
.color-custom-input { display: flex; gap: 6px; margin-top: 6px; align-items: center; }
.color-custom-input input { width: 80px; padding: 4px 8px; font-size: 12px; font-family: var(--font-mono); background: var(--bg-surface); color: var(--fg); border: 1px solid var(--border); border-radius: 4px; }
.color-preview { width: 24px; height: 24px; border-radius: 4px; border: 1px solid var(--border); }

/* ── Settings (in detail panel) ────────────────────────── */
#settings-content { flex: 1; overflow-y: auto; padding: 12px 14px; }
#chart-txns-content { flex: 1; overflow-y: auto; padding: 8px 12px; }
#agent-content { display:flex; flex-direction:column; flex:1; overflow:hidden; }
.agent-messages { flex:1; overflow-y:auto; padding:8px 12px; }
.agent-msg { margin-bottom:12px; padding:8px 12px; border-radius:8px; font-size:13px; line-height:1.5; white-space:pre-wrap; word-break:break-word; }
.agent-msg.user { background:var(--accent-bg, rgba(100,150,255,0.1)); margin-left:24px; border:1px solid var(--border); }
.agent-msg.assistant { background:var(--bg-alt, rgba(255,255,255,0.03)); margin-right:24px; border:1px solid var(--border); }
.agent-msg .msg-role { font-size:11px; font-weight:600; color:var(--fg-dim); margin-bottom:4px; text-transform:uppercase; }
.agent-msg code { background:var(--bg); padding:1px 4px; border-radius:3px; font-size:12px; }
.agent-msg pre { background:var(--bg); padding:8px; border-radius:4px; overflow-x:auto; margin:4px 0; }
.agent-msg pre code { padding:0; background:none; }
.agent-input-area { display:flex; flex-direction:column; gap:4px; padding:8px 12px; border-top:1px solid var(--border); }
.agent-input-area textarea { flex:1; resize:none; background:var(--bg); color:var(--fg); border:1px solid var(--border); border-radius:6px; padding:6px 8px; font-size:13px; font-family:inherit; }
.agent-input-area textarea:focus { outline:none; border-color:var(--accent); }
.agent-input-actions { display:flex; justify-content:space-between; align-items:center; min-height:28px; }
.agent-cancel-btn, .agent-submit-btn { display:inline-flex; align-items:center; justify-content:center; width:28px; height:28px; border:none; border-radius:6px; cursor:pointer; padding:0; transition:transform .2s ease, opacity .2s ease; }
.agent-cancel-btn { background:var(--red, #e74c3c); color:#fff; }
.agent-cancel-btn:hover { opacity:0.85; }
.agent-submit-btn { background:var(--accent); color:var(--bg); margin-left:auto; }
.agent-submit-btn:hover { opacity:0.85; }
.agent-submit-btn:disabled { opacity:0.4; cursor:not-allowed; }
.agent-submit-btn.slide-out { transform:translateX(40px); opacity:0; pointer-events:none; }
.agent-typing { color:var(--fg-dim); font-style:italic; padding:8px 12px; font-size:12px; }
.chart-txn-item { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding: 5px 0; border-bottom: 1px solid var(--border); font-size: 12px; }
.chart-txn-item .txn-desc { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chart-txn-item .txn-amt { white-space: nowrap; font-variant-numeric: tabular-nums; font-weight: 600; }
.chart-txn-item .txn-date { color: var(--fg-dim); font-size: 11px; white-space: nowrap; }
.chart-txn-item .txn-cat { font-size: 11px; white-space: nowrap; color: var(--fg-dim); }
.settings-form { display: flex; flex-direction: column; gap: 16px; }
.settings-field { display: flex; flex-direction: column; gap: 4px; }
.settings-field label { font-size: 12px; color: var(--fg-dim); text-transform: uppercase; letter-spacing: .5px; }
.settings-field input { padding: 8px 12px; background: var(--bg-surface); color: var(--fg); border: 1px solid var(--border); border-radius: 6px; font-size: 14px; font-family: inherit; }
.settings-field input:focus { outline: none; border-color: var(--accent); }
.settings-field .field-hint { font-size: 11px; color: var(--fg-dim); }
.settings-actions { display: flex; gap: 8px; margin-top: 8px; }
.settings-actions button { padding: 8px 20px; border-radius: 6px; font-size: 13px; cursor: pointer; border: 1px solid var(--border); }
.settings-actions .btn-save { background: var(--accent); color: #fff; border-color: var(--accent); }
.settings-actions .btn-save:hover { opacity: .9; }
.settings-actions .btn-reset { background: var(--bg-surface); color: var(--fg); }
.settings-actions .btn-reset:hover { border-color: var(--fg-dim); }
.settings-select { padding: 8px 12px; background: var(--bg-surface); color: var(--fg); border: 1px solid var(--border); border-radius: 6px; font-size: 14px; font-family: inherit; appearance: auto; }
.settings-select:focus { outline: none; border-color: var(--accent); }

/* ── Date Inputs in Time Period Bar ───────────────────── */
.tp-date-group { display: none; align-items: center; gap: 4px; }
.tp-date-group.editing { display: flex; }
.tp-range.editing { display: none; }
.tp-date-wrap { position: relative; display: inline-flex; align-items: center; }
.tp-date-input { width: 108px; padding: 2px 6px; background: var(--bg-raised); color: var(--fg); border: 1px solid var(--border); border-radius: 3px; font-size: 11px; font-family: var(--font-mono); }
.tp-date-input:focus { outline: none; border-color: var(--accent); }
.tp-date-input::placeholder { color: var(--fg-dim); opacity: .6; font-size: 10px; }
.tp-date-cal-btn { background: none; border: none; color: var(--fg-dim); cursor: pointer; padding: 1px 3px; font-size: 13px; line-height: 1; }
.tp-date-cal-btn:hover { color: var(--fg); }
.tp-date-hidden { position: absolute; width: 0; height: 0; opacity: 0; pointer-events: none; }
.tp-date-sep { color: var(--fg-dim); font-size: 11px; margin: 0 2px; }

/* ── Budget View ───────────────────────────────────────── */
#budget-view { display: none; padding: 24px; overflow-y: auto; }
#budget-view.active { display: block; }
.budget-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
.budget-header h2 { margin: 0; font-size: 18px; }
.budget-toggle { padding: 5px 14px; border-radius: 6px; font-size: 12px; cursor: pointer; border: 1px solid var(--border); background: var(--bg-surface); color: var(--fg-dim); transition: all .15s; }
.budget-toggle:hover { border-color: var(--fg-dim); color: var(--fg); }
.budget-toggle.active { background: var(--accent); color: #fff; border-color: var(--accent); }
.budget-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.budget-table th { padding: 8px 10px; text-align: left; font-size: 11px; color: var(--fg-dim); text-transform: uppercase; letter-spacing: .5px; border-bottom: 2px solid var(--border); white-space: nowrap; }
.budget-table th.num { text-align: right; }
.budget-table th.month-start { border-left: 1px solid var(--border); }
.budget-table td { padding: 6px 10px; border-bottom: 1px solid var(--border); }
.budget-table td.num { text-align: right; font-variant-numeric: tabular-nums; font-family: 'SF Mono', 'Fira Code', monospace; }
.budget-table td.month-start { border-left: 1px solid var(--border); }
.budget-table tr.unbudgeted td { color: var(--fg-dim); font-style: italic; }
.budget-table tr.totals-row { font-weight: 600; border-top: 2px solid var(--border); }
.budget-table tr.totals-row td { padding-top: 10px; }
.bgt-over { color: var(--red, #e55); }
.bgt-under { color: var(--green, #5b5); }
.bgt-bar { display: block; height: 5px; border-radius: 3px; background: var(--accent); margin-top: 4px; }
.bgt-bar-wrap { display: block; width: 100%; height: 5px; border-radius: 3px; background: var(--border); margin-top: 4px; }
.bgt-var-cell { cursor: default; min-width: 90px; }
.bgt-pct { display: none; font-size: 10px; color: var(--fg-dim); margin-left: 6px; font-weight: 400; }
.bgt-var-cell:hover .bgt-pct { display: inline; }
.bgt-acct-link { cursor: pointer; color: var(--fg); text-decoration: none; border-bottom: 1px dashed transparent; transition: border-color .15s; }
.bgt-acct-link:hover { color: var(--accent); border-bottom-color: var(--accent); }
.bgt-forecast-input { width: 80px; padding: 2px 6px; font-size: 12px; text-align: right; background: var(--bg-surface); color: var(--fg); border: 1px solid var(--border); border-radius: 4px; font-family: 'SF Mono', 'Fira Code', monospace; }
.bgt-forecast-input:focus { border-color: var(--accent); outline: none; }
.budget-export-bar { display: flex; gap: 8px; margin-left: auto; }
.budget-export-bar button { padding: 6px 14px; border-radius: 6px; font-size: 12px; cursor: pointer; border: 1px solid var(--border); background: var(--bg-surface); color: var(--fg); }
.budget-export-bar button:hover { border-color: var(--fg-dim); }
#forecast-controls { display: flex; align-items: center; gap: 6px; }
#forecast-controls select { padding: 4px 8px; border-radius: 6px; font-size: 12px; border: 1px solid var(--border); background: var(--bg-surface); color: var(--fg); cursor: pointer; min-width: 140px; }
#forecast-controls select:focus { border-color: var(--accent); outline: none; }

/* ── Workflow View ────────────────────────────────────── */
#workflow-view { display: none; padding: 24px; overflow-y: auto; }
#workflow-view.active { display: block; }
.wf-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
.wf-header h2 { margin: 0; font-size: 18px; }
.wf-btn { padding: 5px 14px; border-radius: 6px; font-size: 12px; cursor: pointer; border: 1px solid var(--border); background: var(--bg-surface); color: var(--fg-dim); transition: all .15s; }
.wf-btn:hover { border-color: var(--fg-dim); color: var(--fg); }
.wf-btn.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
.wf-btn.danger { color: var(--red, #e55); border-color: var(--red, #e55); }
.wf-btn.danger:hover { background: var(--red, #e55); color: #fff; }
.wf-list { width: 100%; border-collapse: collapse; font-size: 13px; }
.wf-list th { padding: 8px 10px; text-align: left; font-size: 11px; color: var(--fg-dim); text-transform: uppercase; letter-spacing: .5px; border-bottom: 2px solid var(--border); white-space: nowrap; }
.wf-list td { padding: 8px 10px; border-bottom: 1px solid var(--border); }
.wf-list tr { cursor: pointer; transition: background .1s; }
.wf-list tr:hover { background: var(--bg-hover, rgba(128,128,128,.08)); }
.wf-list tr.selected { background: var(--bg-selected, rgba(100,149,237,.12)); }
.wf-badge { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 11px; font-weight: 500; }
.wf-badge.enabled { background: rgba(80,200,120,.15); color: var(--green, #5b5); }
.wf-badge.disabled { background: rgba(200,80,80,.12); color: var(--fg-dim); }
.wf-detail { margin-top: 20px; border: 1px solid var(--border); border-radius: 8px; padding: 16px; background: var(--bg-surface); }
.wf-detail h3 { margin: 0 0 4px; font-size: 16px; }
.wf-detail .wf-desc { color: var(--fg-dim); font-size: 13px; margin-bottom: 12px; }
.wf-detail .wf-meta { display: flex; gap: 16px; font-size: 12px; color: var(--fg-dim); margin-bottom: 16px; flex-wrap: wrap; }
.wf-detail .wf-meta span { display: flex; align-items: center; gap: 4px; }
.wf-steps-list { list-style: none; padding: 0; margin: 0 0 16px; counter-reset: step; }
.wf-steps-list li { counter-increment: step; padding: 8px 10px 8px 36px; border: 1px solid var(--border); border-radius: 6px; margin-bottom: 6px; font-size: 13px; position: relative; background: var(--bg); }
.wf-steps-list li::before { content: counter(step); position: absolute; left: 10px; top: 8px; width: 20px; height: 20px; border-radius: 50%; background: var(--accent); color: #fff; font-size: 11px; font-weight: 600; display: flex; align-items: center; justify-content: center; }
.wf-steps-list li .step-type { font-weight: 600; text-transform: uppercase; font-size: 10px; color: var(--accent); letter-spacing: .5px; }
.wf-steps-list li .step-cmd { font-family: 'SF Mono', 'Fira Code', monospace; font-size: 12px; }
.wf-steps-list li .step-meta { font-size: 11px; color: var(--fg-dim); margin-top: 2px; }
.wf-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.wf-run-output { margin-top: 16px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 12px; font-family: 'SF Mono', 'Fira Code', monospace; font-size: 12px; white-space: pre-wrap; max-height: 400px; overflow-y: auto; display: none; }
.wf-modal-overlay { position: fixed; top: 0; left: 0; right: 0; bottom: 0; background: rgba(0,0,0,.45); z-index: 900; display: flex; align-items: center; justify-content: center; }
.wf-modal { background: var(--bg-surface); border: 1px solid var(--border); border-radius: 10px; padding: 24px; min-width: 400px; max-width: 600px; box-shadow: 0 8px 32px rgba(0,0,0,.25); }
.wf-modal h3 { margin: 0 0 16px; font-size: 16px; }
.wf-modal label { display: block; font-size: 12px; color: var(--fg-dim); margin-bottom: 4px; margin-top: 10px; }
.wf-modal input, .wf-modal select, .wf-modal textarea { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--fg); font-size: 13px; box-sizing: border-box; }
.wf-modal textarea { min-height: 60px; font-family: inherit; resize: vertical; }
.wf-modal .wf-modal-actions { display: flex; gap: 8px; margin-top: 16px; justify-content: flex-end; }

/* ── Charts (widget reuse) ─────────────────────────────── */
.charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }
@media (max-width: 900px) { .charts-grid { grid-template-columns: 1fr; } }
.chart-card svg { max-height: 250px; }
.chart-card { background: var(--bg-surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; }
.chart-card h3 { margin: 0 0 12px; font-size: 14px; color: var(--fg-dim); text-transform: uppercase; letter-spacing: .5px; }
.chart-card svg { width: 100%; }
.cat-bar-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; font-size: 13px; }
.cat-bar-label { width: 180px; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--fg); }
.cat-bar-track { flex: 1; height: 16px; background: var(--border); border-radius: 3px; overflow: hidden; }
.cat-bar-fill { height: 100%; border-radius: 3px; background: var(--accent); }
.cat-bar-value { width: 80px; font-variant-numeric: tabular-nums; font-family: 'SF Mono', 'Fira Code', monospace; font-size: 12px; color: var(--fg-dim); }

[data-chart-key] { transition: outline-color .15s, opacity .15s; }
[data-chart-key].chart-selected { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 3px; }
svg [data-chart-key].chart-selected { outline: none; stroke: var(--accent); stroke-width: 2.5; stroke-opacity: 1; opacity: 1; transform: translateY(-3px); filter: drop-shadow(0 3px 6px rgba(0,0,0,0.3)); }
svg [data-chart-key] { transition: transform .2s, filter .2s; }
.heatmap-cell[data-chart-key].chart-selected { outline: 2px solid var(--accent); outline-offset: -1px; transform: scale(1.08); filter: drop-shadow(0 2px 4px rgba(0,0,0,0.3)); z-index: 1; position: relative; }
.cat-bar-row[data-chart-key] { padding: 2px 4px; border-radius: 4px; cursor: pointer; }
.cat-bar-row[data-chart-key].chart-selected { outline: 2px solid var(--accent); outline-offset: 1px; }
.chart-legend-item { display: flex; align-items: center; gap: 8px; font-size: 12px; font-family: var(--font-mono); padding: 2px 4px; border-radius: 4px; cursor: pointer; transition: font-weight .15s, outline-color .15s; }
.chart-legend-item.chart-selected { font-weight: 700; }
.chart-legend-item:hover { background: var(--bg-hover); }
.chart-tree-legend { margin-top: 8px; }
.chart-tree-legend .tree-node { }
.chart-tree-legend .tree-node-row { display: flex; align-items: center; gap: 6px; font-size: 12px; font-family: var(--font-mono); padding: 2px 4px; border-radius: 4px; cursor: pointer; transition: font-weight .15s; }
.chart-tree-legend .tree-node-row:hover { background: var(--bg-hover); }
.chart-tree-legend .tree-node-row.chart-selected { font-weight: 700; }
.chart-tree-legend .tree-toggle-legend { display: inline-flex; align-items: center; justify-content: center; width: 14px; height: 14px; cursor: pointer; flex-shrink: 0; font-size: 8px; color: var(--fg-dim); transition: transform .15s ease; }
.chart-tree-legend .tree-toggle-legend.expanded { transform: rotate(90deg); }
.chart-tree-legend .tree-toggle-legend.leaf { visibility: hidden; }
.chart-tree-legend .tree-children { overflow: hidden; }
.chart-tree-legend .tree-children.collapsed { display: none; }
.sidebar-ctrl-icons { display: flex; gap: 2px; }
.sidebar-ctrl-icons button { background: none; border: none; color: var(--fg-dim); cursor: pointer; padding: 2px 4px; font-size: 13px; line-height: 1; border-radius: 3px; }
.sidebar-ctrl-icons button:hover { color: var(--accent); background: var(--bg-hover); }
.sidebar-ctrl-icons button.active { color: var(--yellow); }
.filter-tags { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.filter-pill { display: inline-flex; align-items: center; gap: 3px; padding: 1px 8px; border-radius: 10px; font-size: 11px; font-family: var(--font-mono); color: var(--fg); background: var(--bg-hover); cursor: pointer; border: 1px solid var(--border); }
.filter-pill:hover { border-color: var(--accent); }
.filter-pill .pill-close { font-size: 9px; opacity: 0.6; }
.filter-pill .pill-close:hover { opacity: 1; }
.chart-selection-header { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; padding: 6px 0; border-bottom: 1px solid var(--border); }
.chart-sel-tag { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 10px; font-size: 11px; font-family: var(--font-mono); color: var(--fg); background: var(--bg-hover); }
.chart-sel-tag .swatch { width: 8px; height: 8px; border-radius: 2px; flex-shrink: 0; }
.chart-expand-btn { background: none; border: 1px solid var(--border); border-radius: var(--radius); color: var(--fg-dim); cursor: pointer; font-size: 14px; padding: 2px 6px; margin-left: auto; line-height: 1; }
.chart-expand-btn:hover { color: var(--accent); border-color: var(--accent); }
tr[data-chart-key] { transition: outline-color .15s; }
tr[data-chart-key].chart-selected { outline: 2px solid var(--accent); outline-offset: -1px; }

/* ── Help Overlay ──────────────────────────────────────── */
#help-overlay {
  display: none;
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,.6);
  z-index: 1000;
  align-items: center;
  justify-content: center;
}
#help-overlay.active { display: flex; }

/* ── Toast Notifications ─────────────────────────────────── */
.toast {
  position: fixed;
  bottom: 24px;
  right: 24px;
  background: var(--bg-surface);
  color: var(--fg);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 8px 16px;
  font-family: var(--font-mono);
  font-size: 12px;
  z-index: 2000;
  box-shadow: 0 4px 12px rgba(0,0,0,.4);
  opacity: 0;
  transform: translateY(10px);
  transition: opacity .2s, transform .2s;
}
.toast.visible { opacity: 1; transform: translateY(0); }
.toast.error { border-color: var(--red); color: var(--red); }
.help-box {
  background: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 24px 32px;
  max-width: 520px;
  width: 90%;
  max-height: 80vh;
  overflow-y: auto;
}
.help-box h2 {
  font-size: 16px;
  margin-bottom: 16px;
  color: var(--fg);
}
.help-section {
  margin-bottom: 16px;
}
.help-section h4 {
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: .5px;
  color: var(--fg-dim);
  margin-bottom: 6px;
}
.help-row {
  display: flex;
  padding: 2px 0;
  font-size: 12px;
}
.help-key {
  width: 100px;
  flex-shrink: 0;
}
.help-key kbd {
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: 3px;
  padding: 1px 6px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--yellow);
}
.help-desc { color: var(--fg-muted); }

/* ── Loading State ─────────────────────────────────────── */
.loading {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 200px;
  color: var(--fg-dim);
}
.spinner {
  display: inline-block;
  width: 16px;
  height: 16px;
  border: 2px solid var(--border);
  border-top-color: var(--blue);
  border-radius: 50%;
  animation: spin .6s linear infinite;
  margin-right: 8px;
}
@keyframes spin { to { transform: rotate(360deg); } }

/* ── Toast Notification ────────────────────────────────── */
#toast {
  position: fixed;
  bottom: 48px;
  right: 16px;
  background: var(--bg-raised);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 8px 16px;
  font-size: 12px;
  color: var(--fg);
  z-index: 2000;
  transform: translateY(20px);
  opacity: 0;
  transition: all .2s ease;
  pointer-events: none;
}
#toast.show { transform: translateY(0); opacity: 1; }

/* ── Scrollbar ─────────────────────────────────────────── */
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: var(--border); border-radius: 4px; }
::-webkit-scrollbar-thumb:hover { background: var(--fg-dim); }

/* ── Responsive ────────────────────────────────────────── */
@media (max-width: 1024px) {
  #main { grid-template-columns: 1fr; }
  #sidebar, #detail { display: none; }
  #sidebar.mobile-open, #detail.mobile-open { display: flex; position: fixed; inset: 0; z-index: 500; width: 280px; }
  #detail.mobile-open { left: auto; right: 0; }
  .col-sel { display: none; }
}
@media (max-width: 600px) {
  #txn-table .col-category { display: none; }
  #txn-table .col-edit { display: none; }
  .col-sel { display: none; }
  .dash-grid { grid-template-columns: 1fr; }
  #header { flex-wrap: wrap; padding: 4px 8px; gap: 4px; }
  #header .logo { font-size: 14px; }
  #header .nav { gap: 2px; flex-wrap: wrap; }
  #header .nav-btn { font-size: 11px; padding: 3px 6px; }
  .time-period-bar { flex-wrap: wrap; gap: 4px; padding: 4px 8px; }
  .tp-date-group { width: 100%; }
  .tp-date-input { width: 90px; font-size: 12px; }
  .dash-card { padding: 8px; }
  #txn-table td, #txn-table th { padding: 3px 4px; font-size: 12px; }
}

@media print {
  #header, #time-period-bar, .sidebar, #settings-content,
  .nav, .tp-btn, .print-hide, #theme-toggle { display: none !important; }
  body, html { background: #fff !important; color: #000 !important; font-size: 11pt; }
  .main-content, #app { padding: 0 !important; margin: 0 !important; }
  table { border-collapse: collapse; width: 100%; page-break-inside: auto; }
  tr { page-break-inside: avoid; }
  th, td { border: 1px solid #999 !important; padding: 3px 6px !important;
    color: #000 !important; background: #fff !important; }
  th { background: #eee !important; font-weight: bold; }
  .dash-card { break-inside: avoid; border: 1px solid #ccc !important;
    background: #fff !important; margin-bottom: 12px; }
  .amount-neg { color: #c00 !important; }
  .amount-pos { color: #060 !important; }
  a { color: #000 !important; text-decoration: none !important; }
  @page { margin: 1.5cm; }
}
</style>
</head>
<body>
<div id="app">
  <!-- Header -->
  <header id="header">
    <span class="logo">hl</span>
    <nav class="nav">
      <button class="nav-btn active" data-view="dashboards" onclick="switchView('dashboards');pushView()">Dashboards</button>
      <button class="nav-btn" data-view="budget" onclick="switchView('budget');pushView()">Budget</button>
      <button class="nav-btn" data-view="burndown" onclick="switchView('burndown');pushView()">Burn-down</button>
      <button class="nav-btn" data-view="transactions" onclick="switchView('transactions');pushView()">Transactions</button>
      <button class="nav-btn" data-view="calendar" onclick="switchView('calendar');pushView()">Calendar</button>
      <button class="nav-btn" data-view="workflows" onclick="switchView('workflows');pushView()">Workflows</button>
    </nav>
    <span class="status-info" id="status-info"></span>
    <button class="nav-btn print-hide" id="print-btn" onclick="window.print()" title="Print / Save as PDF" style="font-size:14px;padding:2px 8px">&#x1F5B6;</button>
    <button class="nav-btn" id="theme-toggle" onclick="toggleTheme()" title="Cycle color theme" style="font-size:16px;padding:2px 8px">&#x263E;</button>
  </header>

  <!-- Time Period Bar -->
  <div id="time-period-bar" class="time-period-bar">
    <span class="tp-nav">
      <button class="tp-btn" id="tp-prev" onclick="shiftTimePeriod(-1)" title="Previous period (Shift+←)">◀</button>
    </span>
    <span class="tp-period-wrap">
      <span class="tp-label" id="tp-label" onclick="togglePeriodDropdown()" style="cursor:pointer" title="Click to change period">all</span>
      <div class="tp-period-select" id="tp-period-select"></div>
    </span>
    <span class="tp-range" id="tp-range" onclick="enterDateEdit()">All Time</span>
    <span class="tp-date-group">
      <span class="tp-date-wrap">
        <input type="text" class="tp-date-input" id="tp-date-begin" placeholder="YYYY-MM-DD" title="Begin date" autocomplete="off">
        <input type="date" class="tp-date-hidden" id="tp-cal-begin" tabindex="-1">
        <button class="tp-date-cal-btn" onclick="document.getElementById('tp-cal-begin').showPicker()" title="Pick date">&#x1f4c5;</button>
      </span>
      <span class="tp-date-sep">&ndash;</span>
      <span class="tp-date-wrap">
        <input type="text" class="tp-date-input" id="tp-date-end" placeholder="YYYY-MM-DD" title="End date" autocomplete="off">
        <input type="date" class="tp-date-hidden" id="tp-cal-end" tabindex="-1">
        <button class="tp-date-cal-btn" onclick="document.getElementById('tp-cal-end').showPicker()" title="Pick date">&#x1f4c5;</button>
      </span>
    </span>
    <span class="tp-nav">
      <button class="tp-btn" id="tp-next" onclick="shiftTimePeriod(1)" title="Next period (Shift+→)">▶</button>
      <button class="tp-btn" onclick="zoomTimePeriod(-1)" title="Zoom out (Shift+↑)">−</button>
      <button class="tp-btn" onclick="zoomTimePeriod(1)" title="Zoom in (Shift+↓)">+</button>
    </span>
  </div>

  <!-- Main Content Area -->
  <div id="main">
    <!-- Sidebar -->
    <aside id="sidebar">
      <div class="sidebar-header"><span>Accounts</span><div class="sidebar-ctrl-icons"><button id="btn-tree-lock" onclick="toggleTreeLock()" title="Lock/unlock category tree">&#x1F512;</button><button onclick="expandAllTree()" title="Expand all categories">&#x2795;</button><button onclick="collapseOneLevel()" title="Collapse one level">&#x2796;</button></div></div>
      <div class="sidebar-search">
        <input type="text" id="acct-search" placeholder="Filter accounts…">
      </div>
      <div id="account-list"></div>
    </aside>

    <!-- Center Content -->
    <section id="content">
      <!-- Global Search Bar -->
      <div id="global-search-bar" class="global-search-bar">
        <button class="reset-filters-btn" onclick="resetAllFilters()" title="Reset all filters to this month">&#x21BA;</button>
        <input type="text" id="search-box" placeholder="Search… (/)">
        <div id="filter-tags" class="filter-tags"></div>
      </div>
      <!-- Transactions View -->
      <div id="txn-view" style="display:none">
        <div id="content-toolbar">
          <div class="chart-dropdown" id="chart-dropdown" style="margin-left:auto">
            <button class="toolbar-btn" id="btn-chart" onclick="toggleChartMenu(event)">Chart ▾</button>
            <div class="chart-menu" id="chart-menu">
              <button onclick="quickChart('bar')"><kbd>cb</kbd> Bar Chart</button>
              <button onclick="quickChart('pie')"><kbd>cp</kbd> Pie Chart</button>
              <button onclick="quickChart('line')"><kbd>cl</kbd> Line Chart</button>
              <button onclick="quickChart('scatter')"><kbd>cs</kbd> Scatter Plot</button>
              <button onclick="quickChart('heatmap')"><kbd>ch</kbd> Heatmap</button>
            </div>
          </div>
          <button class="edit-mode-btn" id="edit-mode-btn" onclick="toggleEditMode()">Read-Only</button>
        </div>
        <div id="txn-scroll">
          <table id="txn-table">
            <thead>
              <tr>
                <th class="col-sel"></th>
                <th class="col-date" onclick="setSort('date')">Date</th>
                <th class="col-desc" onclick="setSort('description')">Description</th>
                <th class="col-amount" onclick="setSort('amount')">Amount</th>
                <th class="col-category" onclick="setSort('category')">Category</th>
                <th class="col-edit"></th>
              </tr>
            </thead>
            <tbody id="txn-body"></tbody>
          </table>
        </div>
        <div class="pagination" id="pagination">
          <button onclick="prevPage()">← Prev</button>
          <span id="page-info"></span>
          <button onclick="nextPage()">Next →</button>
        </div>
      </div>

      <!-- Calendar View -->
      <div id="calendar-view">
        <div class="cal-header">
          <h3 id="cal-title"></h3>
          <div class="cal-nav">
            <button id="btn-cal-forecast" class="budget-toggle" onclick="toggleCalForecast()">Forecast</button>
            <button onclick="calNav(-1)">◀ Prev</button>
            <button onclick="calNavToday()">Today</button>
            <button onclick="calNav(1)">Next ▶</button>
          </div>
        </div>
        <div class="cal-body">
          <div class="cal-main">
            <div class="cal-grid" id="cal-grid"></div>
            <div class="cal-summary" id="cal-summary"></div>
          </div>
        </div>
      </div>

      <!-- Dashboard View -->
      <div id="dashboard-view"></div>

      <!-- Budget View -->
      <div id="budget-view">
        <div class="budget-header">
          <h2>Budget vs Actual</h2>
          <button id="btn-budget-forecast" class="budget-toggle" onclick="toggleBudgetForecast()">Forecast</button>
          <button id="btn-budget-edit" class="budget-toggle" onclick="toggleBudgetEditing()" style="display:none">Edit</button>
          <div id="forecast-controls" style="display:none">
            <select id="forecast-name-select" onchange="selectForecast(this.value)" title="Choose forecast">
              <option value="">— select forecast —</option>
            </select>
            <button class="budget-toggle" onclick="newForecast()" title="New forecast">New</button>
            <button class="budget-toggle" onclick="saveForecast()" title="Save forecast">Save</button>
            <button class="budget-toggle" onclick="deleteForecast()" title="Delete forecast">Delete</button>
          </div>
          <div class="budget-export-bar">
            <button onclick="exportData('csv')">Export CSV</button>
            <button onclick="exportData('journal')">Export Journal</button>
          </div>
        </div>
        <div id="budget-content"></div>
      </div>

      <!-- Workflow View -->
      <div id="workflow-view">
        <div class="wf-header">
          <h2>Workflows</h2>
          <button class="wf-btn primary" onclick="wfShowCreateModal()">+ New Workflow</button>
          <button class="wf-btn" onclick="wfImportWorkflow()">Import</button>
        </div>
        <table class="wf-list" id="wf-list-table">
          <thead><tr>
            <th>Name</th><th>Steps</th><th>Schedule</th><th>Status</th><th>Modified</th>
          </tr></thead>
          <tbody id="wf-list-body"></tbody>
        </table>
        <div id="wf-detail-area"></div>
        <div id="wf-run-output" class="wf-run-output"></div>
      </div>


    </section>

    <!-- Detail Panel -->
    <aside id="detail" class="narrow">
      <div class="detail-peek-edge" onclick="toggleFullscreenPanel()" style="display:none"></div>
      <div id="detail-resize-handle"></div>
      <div class="detail-header">
        <button class="detail-tab active" data-detail-tab="details" onclick="switchDetailTab('details')"><svg class="tab-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2" y="2" width="12" height="12" rx="2"/><line x1="5" y1="5" x2="11" y2="5"/><line x1="5" y1="8" x2="11" y2="8"/><line x1="5" y1="11" x2="9" y2="11"/></svg><span class="tab-label">Details</span></button>
        <button class="detail-tab" data-detail-tab="stats" onclick="switchDetailTab('stats')"><svg class="tab-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2" y="9" width="3" height="5"/><rect x="6.5" y="5" width="3" height="9"/><rect x="11" y="2" width="3" height="12"/></svg><span class="tab-label">Statistics</span></button>
        <button class="detail-tab" data-detail-tab="settings" onclick="switchDetailTab('settings')"><svg class="tab-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="2.5"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.1 3.1l1.4 1.4M11.5 11.5l1.4 1.4M3.1 12.9l1.4-1.4M11.5 4.5l1.4-1.4"/></svg><span class="tab-label">Settings</span></button>
        <button class="detail-tab" data-detail-tab="chart-txns" id="btn-detail-chart-txns" onclick="switchDetailTab('chart-txns')" style="display:none"><svg class="tab-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2" y="2" width="12" height="12" rx="1"/><line x1="5" y1="6" x2="5" y2="11"/><line x1="8" y1="4" x2="8" y2="11"/><line x1="11" y1="8" x2="11" y2="11"/></svg><span class="tab-label">Transactions</span></button>
        <button class="detail-tab" data-detail-tab="agent" onclick="switchDetailTab('agent')"><svg class="tab-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="3" y="2" width="10" height="8" rx="2"/><path d="M6 13l2-3 2 3"/><circle cx="6" cy="6" r="1" fill="currentColor"/><circle cx="10" cy="6" r="1" fill="currentColor"/></svg><span class="tab-label">Agent</span></button>
      </div>
      <div id="detail-content">
        <div class="detail-panel expanded hidden" id="panel-bulk-edit">
          <div class="detail-panel-header" onclick="toggleDetailPanel('panel-bulk-edit')">
            <span class="detail-panel-toggle">&#9654;</span> Bulk Edit <span class="detail-panel-badge" id="panel-bulk-edit-badge"></span>
          </div>
          <div class="detail-panel-body" id="panel-bulk-edit-body">
          </div>
        </div>
        <div class="detail-panel expanded" id="panel-txn-details">
          <div class="detail-panel-header" onclick="toggleDetailPanel('panel-txn-details')">
            <span class="detail-panel-toggle">&#9654;</span> Transaction Details <span class="detail-panel-badge" id="panel-txn-details-badge"></span>
          </div>
          <div class="detail-panel-body" id="panel-txn-details-body">
            <div class="detail-empty">Select a transaction</div>
          </div>
        </div>
      </div>
      <div id="stats-content" style="display:none">
        <div id="panel-stats-body" style="padding:10px 14px">
          <div class="detail-empty">Loading statistics...</div>
        </div>
      </div>
      <div id="chart-txns-content" style="display:none"></div>
      <div id="agent-content" style="display:none">
        <div id="agent-messages" class="agent-messages"></div>
        <div class="agent-input-area">
          <textarea id="agent-input" placeholder="Ask the AI agent..." rows="2"></textarea>
          <div class="agent-input-actions">
            <button id="agent-cancel-btn" onclick="cancelAgentMessage()" class="agent-cancel-btn" style="display:none" title="Cancel query"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2"><circle cx="8" cy="8" r="6"/><line x1="5.5" y1="5.5" x2="10.5" y2="10.5"/><line x1="10.5" y1="5.5" x2="5.5" y2="10.5"/></svg></button>
            <button id="agent-submit-btn" onclick="sendAgentMessage()" class="agent-submit-btn" title="Submit"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="3" y1="8" x2="13" y2="8"/><polyline points="9,4 13,8 9,12"/></svg></button>
          </div>
        </div>
      </div>
      <div id="settings-content" style="display:none">
        <form class="settings-form" onsubmit="event.preventDefault();saveSettings()">
          <div class="settings-field">
            <label for="cfg-theme">Color Theme</label>
            <select id="cfg-theme" class="settings-select" onchange="applyTheme(this.value)">
              <option value="dark">Dark</option>
              <option value="light">Light</option>
              <option value="slate">Slate</option>
            </select>
            <span class="field-hint">Switch between dark, light, and slate color themes</span>
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:4px 0">
          <div class="settings-field">
            <label for="cfg-endpoint">API Endpoint</label>
            <input id="cfg-endpoint" type="text" placeholder="https://api.openai.com/v1">
            <span class="field-hint">OpenAI-compatible API endpoint URL</span>
          </div>
          <div class="settings-field">
            <label for="cfg-model">Model</label>
            <input id="cfg-model" type="text" list="model-options" placeholder="gpt-4o-mini">
            <datalist id="model-options">
              <option value="gpt-4o">
              <option value="gpt-4o-mini">
              <option value="gpt-4.1">
              <option value="gpt-4.1-mini">
              <option value="gpt-4.1-nano">
              <option value="o4-mini">
              <option value="o3">
              <option value="o3-mini">
              <option value="claude-sonnet-4-20250514">
              <option value="claude-opus-4-20250514">
              <option value="claude-3-7-sonnet-20250219">
              <option value="claude-3-5-haiku-20241022">
              <option value="gemini-2.5-pro">
              <option value="gemini-2.5-flash">
              <option value="gemini-2.0-flash">
              <option value="deepseek-chat">
              <option value="deepseek-reasoner">
            </datalist>
            <span class="field-hint">Model name for AI operations</span>
          </div>
          <div class="settings-field">
            <label for="cfg-timeout">Timeout (seconds)</label>
            <input id="cfg-timeout" type="number" min="1" max="600" placeholder="60" oninput="this.value=this.value.replace(/[^0-9]/g,'')">
            <span class="field-hint">API request timeout in seconds</span>
          </div>
          <div class="settings-field">
            <label for="cfg-web-port">Web Dashboard Port</label>
            <input id="cfg-web-port" type="number" min="1024" max="65535" placeholder="5000" oninput="this.value=this.value.replace(/[^0-9]/g,'')">
            <span class="field-hint">Port for the web interface (requires restart)</span>
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:4px 0">
          <div class="settings-field">
            <label for="cfg-date-format">Date Format</label>
            <select id="cfg-date-format" class="settings-select">
              <option value="YYYY-MM-DD">YYYY-MM-DD</option>
              <option value="MM/DD/YYYY">MM/DD/YYYY</option>
              <option value="DD/MM/YYYY">DD/MM/YYYY</option>
              <option value="DD-Mon-YYYY">DD-Mon-YYYY</option>
            </select>
            <span class="field-hint">Date format for display and input fields</span>
          </div>
          <div class="settings-field">
            <label for="cfg-default-period">Default Time Period</label>
            <select id="cfg-default-period" class="settings-select">
              <option value="all">All Time</option>
              <option value="day">Day</option>
              <option value="week">Week</option>
              <option value="month" selected>Month</option>
              <option value="quarter">Quarter</option>
              <option value="year">Year</option>
            </select>
            <span class="field-hint">Time period shown when the page first loads</span>
          </div>
          <div class="settings-actions">
            <button type="submit" class="btn-save">Save</button>
            <button type="button" class="btn-reset" onclick="loadSettings()">Reset</button>
          </div>
        </form>
      </div>
    </aside>
  </div>

  <!-- Chart Nav (fullscreen presentation mode) -->
  <div class="widget-chart-nav" id="widget-chart-nav">
    <button onclick="widgetNavPrev()" id="widget-nav-prev" disabled>&#9664; Previous</button>
    <button onclick="widgetNavNext()" id="widget-nav-next" disabled>Next &#9654;</button>
  </div>

  <!-- Quick Entry Panel -->
  <aside id="entry-panel" style="position:fixed;top:0;right:0;width:420px;height:100vh;background:var(--bg,#1e1e1e);border-left:1px solid var(--border,#444);box-shadow:-4px 0 12px rgba(0,0,0,0.4);transform:translateX(100%);transition:transform 0.2s ease;z-index:1000;overflow-y:auto;padding:16px;font-size:13px;">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
      <h3 style="margin:0;">Quick Entry</h3>
      <button onclick="closeEntryPanel()" style="background:none;border:none;color:inherit;font-size:18px;cursor:pointer;">&times;</button>
    </div>
    <div id="entry-form">
      <div id="entry-receipt-drop" style="display:none;border:2px dashed #666;border-radius:4px;padding:10px;margin-bottom:10px;text-align:center;font-size:11px;color:#aaa;cursor:pointer;">
        Drop receipt here or <a href="#" id="entry-receipt-pick" style="color:#6af;">browse</a>
        <input id="entry-receipt-file" type="file" accept="image/*,application/pdf" style="display:none;">
        <div id="entry-receipt-status" style="margin-top:4px;color:#888;"></div>
      </div>
      <input type="hidden" id="entry-receipt-path" value="">
      <label style="display:block;margin-bottom:8px;">Date<br><input id="entry-date" type="date" style="width:100%;padding:4px;"></label>
      <label style="display:block;margin-bottom:8px;">Description<br><input id="entry-desc" type="text" list="entry-desc-list" autocomplete="off" style="width:100%;padding:4px;"></label>
      <datalist id="entry-desc-list"></datalist>
      <label style="display:block;margin-bottom:8px;">Amount<br><input id="entry-amount" type="text" inputmode="decimal" placeholder="0.00" style="width:100%;padding:4px;"></label>
      <label style="display:block;margin-bottom:8px;">Category<br><input id="entry-category" type="text" list="entry-cat-list" autocomplete="off" style="width:100%;padding:4px;"></label>
      <datalist id="entry-cat-list"></datalist>
      <div id="entry-cat-confidence" style="font-size:11px;color:#888;margin-bottom:8px;"></div>
      <label style="display:block;margin-bottom:8px;">From Account<br><input id="entry-from" type="text" list="entry-from-list" autocomplete="off" style="width:100%;padding:4px;"></label>
      <datalist id="entry-from-list"></datalist>
      <label style="display:block;margin-bottom:8px;">Note (optional)<br><input id="entry-note" type="text" style="width:100%;padding:4px;"></label>
      <div id="entry-errors" style="color:#e66;font-size:12px;margin-bottom:8px;"></div>
      <pre id="entry-preview" style="background:rgba(255,255,255,0.05);padding:6px;border-radius:3px;font-size:11px;white-space:pre-wrap;"></pre>
      <div style="display:flex;gap:8px;margin-top:12px;">
        <button onclick="entrySave(false)" style="flex:1;padding:6px;">Save (Ctrl+Enter)</button>
        <button onclick="entrySave(true)" style="flex:1;padding:6px;">Save &amp; Continue</button>
      </div>
    </div>
  </aside>

  <!-- Footer -->
  <footer id="footer">
    <span><kbd>j</kbd><kbd>k</kbd> navigate</span>
    <span><kbd>/</kbd> search</span>
    <span><kbd>Enter</kbd> select</span>
    <span><kbd>g</kbd><kbd>G</kbd> top/bottom</span>
    <span><kbd>Esc</kbd> clear</span>
    <span><kbd>?</kbd> help</span>
    <span><kbd>⇧</kbd><kbd>↑↓←→</kbd> period</span>
    <span><kbd>1</kbd><kbd>2</kbd><kbd>3</kbd><kbd>4</kbd><kbd>5</kbd> views</span>
  </footer>
</div>

<!-- Help Overlay -->
<div id="help-overlay">
  <div class="help-box">
    <h2>Keyboard Shortcuts</h2>
    <div class="help-section">
      <h4>Navigation</h4>
      <div class="help-row"><span class="help-key"><kbd>j</kbd> / <kbd>↓</kbd></span><span class="help-desc">Move down</span></div>
      <div class="help-row"><span class="help-key"><kbd>k</kbd> / <kbd>↑</kbd></span><span class="help-desc">Move up</span></div>
      <div class="help-row"><span class="help-key"><kbd>g</kbd></span><span class="help-desc">Go to first item</span></div>
      <div class="help-row"><span class="help-key"><kbd>G</kbd></span><span class="help-desc">Go to last item</span></div>
      <div class="help-row"><span class="help-key"><kbd>Enter</kbd></span><span class="help-desc">Select / expand</span></div>
      <div class="help-row"><span class="help-key"><kbd>PgUp</kbd> / <kbd>PgDn</kbd></span><span class="help-desc">Page up / down</span></div>
    </div>
    <div class="help-section">
      <h4>Search &amp; Filter</h4>
      <div class="help-row"><span class="help-key"><kbd>/</kbd></span><span class="help-desc">Focus search box</span></div>
      <div class="help-row"><span class="help-key"><kbd>Esc</kbd></span><span class="help-desc">Clear search / close overlay</span></div>
    </div>
    <div class="help-section">
      <h4>Views</h4>
      <div class="help-row"><span class="help-key"><kbd>1</kbd></span><span class="help-desc">Dashboards view</span></div>
      <div class="help-row"><span class="help-key"><kbd>2</kbd></span><span class="help-desc">Budget view</span></div>
      <div class="help-row"><span class="help-key"><kbd>3</kbd></span><span class="help-desc">Transactions view</span></div>
      <div class="help-row"><span class="help-key"><kbd>4</kbd></span><span class="help-desc">Calendar view</span></div>
      <div class="help-row"><span class="help-key"><kbd>5</kbd></span><span class="help-desc">Workflows view</span></div>
      <div class="help-row"><span class="help-key"><kbd>?</kbd></span><span class="help-desc">Toggle this help</span></div>
    </div>
    <div class="help-section">
      <h4>Calendar</h4>
      <div class="help-row"><span class="help-key"><kbd>h</kbd> / <kbd>l</kbd></span><span class="help-desc">Previous / next month</span></div>
      <div class="help-row"><span class="help-key"><kbd>t</kbd></span><span class="help-desc">Go to today</span></div>
    </div>
    <div class="help-section">
      <h4>Time Period</h4>
      <div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>↑</kbd> / <kbd>K</kbd></span><span class="help-desc">Zoom out (day→week→…→all)</span></div>
      <div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>↓</kbd> / <kbd>J</kbd></span><span class="help-desc">Zoom in (all→…→week→day)</span></div>
      <div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>←</kbd> / <kbd>H</kbd></span><span class="help-desc">Previous period</span></div>
      <div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>→</kbd> / <kbd>L</kbd></span><span class="help-desc">Next period</span></div>
    </div>
    <p style="margin-top:16px;font-size:11px;color:var(--fg-dim)">Press <kbd style="background:var(--bg-raised);border:1px solid var(--border);border-radius:3px;padding:1px 6px;font-family:var(--font-mono);font-size:11px;color:var(--yellow)">Esc</kbd> or <kbd style="background:var(--bg-raised);border:1px solid var(--border);border-radius:3px;padding:1px 6px;font-family:var(--font-mono);font-size:11px;color:var(--yellow)">?</kbd> to close</p>
  </div>
</div>

<!-- Toast -->
<div id="toast"></div>

<script>
/* ── Currency ─────────────────────────────────────────── */
let CURRENCY_SYMBOL = '$';

/* ── State ─────────────────────────────────────────────── */
const S = {
  view: 'dashboards',
  txns: [],
  txnTotal: 0,
  offset: 0,
  limit: 100,
  search: '',
  sort: 'date',
  sortDir: 'desc',
  category: '',
  dateBegin: '',
  dateEnd: '',
  selectedIdx: -1,
  selectedTxn: null,
  accounts: [],
  tree: null,
  stats: null,
  calYear: new Date().getFullYear(),
  calMonth: new Date().getMonth() + 1,
  calData: null,
  helpOpen: false,
  editMode: false,
  editingIdx: -1,
  timePeriod: 'all',
  budgetForecast: false,
  budgetEditing: false,
  timePeriodOffset: 0,
  selectedTxns: new Set(),
  dashboards: [],
  currentDashPage: 0,
  dashEditing: false,
  agentHistory: [],
  dateFormat: 'YYYY-MM-DD',
  expandedCategories: new Set(),
  selectedWidget: null,
  filteredCategoryPaths: null,
  _dashData: null,
  detailPanels: { stats: false, bulkEdit: true, txnDetails: true },
  detailWidth: null,
  chartSelections: new Set(),
  _chartSelectionData: {},
  _forecasts: JSON.parse(localStorage.getItem('hl-forecasts') || '{}'),
  _currentForecastName: '',
  calForecast: false,
  calSelectedDays: new Set(),
  calAnchorDay: null,
  categoryTreeLocked: false,
  chartLegendExpanded: new Set(),
  _chartLegendInitialized: false,
  expandedWidgetIdx: null,
  fullscreenWidgetIdx: null,
  fullscreenPanelPinned: false,
  entryPanelOpen: false,
  entryDraft: null,
  entryUndoToken: null,
  entryAutoTimer: null,
};

const DEFAULT_DASHBOARDS = [
  {
    name: 'Overview',
    widgets: [
      { type: 'balance-chart', title: 'Bank Account Balances' },
      { type: 'stats-summary', title: 'Summary' },
      { type: 'latest-month', title: 'Latest Month' },
      { type: 'monthly-chart', title: 'Monthly Spending' },
      { type: 'category-bars', title: 'Top Categories' },
      { type: 'top-payees', title: 'Top Payees' },
    ],
  },
];

function loadDashboardConfig() {
  try {
    const raw = localStorage.getItem('hl-dashboards');
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length) { S.dashboards = parsed; return; }
    }
  } catch (e) { console.warn('Failed to load dashboard config:', e); }
  S.dashboards = JSON.parse(JSON.stringify(DEFAULT_DASHBOARDS));
}

function saveDashboards() {
  try { localStorage.setItem('hl-dashboards', JSON.stringify(S.dashboards)); }
  catch (e) { console.warn('Failed to save dashboard config:', e); }
}

function addDashboardPage(name) {
  S.dashboards.push({ name: name || 'Dashboard ' + (S.dashboards.length + 1), widgets: [] });
  S.currentDashPage = S.dashboards.length - 1;
  saveDashboards();
  loadDashboards();
}

function deleteDashboardPage(idx) {
  if (S.dashboards.length <= 1) { toast('Cannot delete the last dashboard'); return; }
  S.dashboards.splice(idx, 1);
  if (S.currentDashPage >= S.dashboards.length) S.currentDashPage = S.dashboards.length - 1;
  saveDashboards();
  loadDashboards();
}

function switchDashboardPage(idx) {
  S.currentDashPage = idx;
  loadDashboards();
}

function toggleDashboardEditing() {
  S.dashEditing = !S.dashEditing;
  loadDashboards();
}

function addWidget(config) {
  const page = S.dashboards[S.currentDashPage];
  if (!page) return;
  page.widgets.push(config);
  saveDashboards();
  loadDashboards();
}

function removeWidget(widgetIdx) {
  const page = S.dashboards[S.currentDashPage];
  if (!page) return;
  page.widgets.splice(widgetIdx, 1);
  saveDashboards();
  loadDashboards();
}

function moveWidget(fromIdx, toIdx) {
  const page = S.dashboards[S.currentDashPage];
  if (!page) return;
  const [w] = page.widgets.splice(fromIdx, 1);
  page.widgets.splice(toIdx, 0, w);
  saveDashboards();
  loadDashboards();
}

const WIDGET_TYPES = {
  'stats-summary': { label: 'Summary Stats', dataKeys: ['stats', 'status'], chartTypes: ['table'], defaultChartType: 'table' },
  'latest-month': { label: 'Latest Month', dataKeys: ['monthly'], chartTypes: ['table'], defaultChartType: 'table' },
  'monthly-chart': { label: 'Monthly Spending', dataKeys: ['monthly'], chartTypes: ['bar','line','table'], defaultChartType: 'bar' },
  'category-bars': { label: 'Top Categories', dataKeys: ['stats'], chartTypes: ['bar','pie','table'], defaultChartType: 'bar' },
  'balance-chart': { label: 'Balance Chart', dataKeys: ['balances'], chartTypes: ['line','bar','table'], defaultChartType: 'line' },
  'top-payees': { label: 'Top Payees', dataKeys: ['stats'], chartTypes: ['bar','table'], defaultChartType: 'table' },
};

function showWidgetModal(mode, widgetIdx) {
  let existing = null;
  if (mode === 'edit' && widgetIdx !== undefined) {
    existing = S.dashboards[S.currentDashPage]?.widgets[widgetIdx];
  }
  const types = Object.entries(WIDGET_TYPES);
  let typeOpts = types.map(([k, v]) =>
    `<option value="${k}" ${existing && existing.type === k ? 'selected' : ''}>${esc(v.label)}</option>`
  ).join('');
  const title = existing ? existing.title || '' : '';
  const border = existing ? existing.borderColor || '' : '';
  const overlay = document.createElement('div');
  overlay.className = 'widget-modal-overlay';
  overlay.innerHTML = `
    <div class="widget-modal">
      <h3>${mode === 'edit' ? 'Edit Widget' : 'Add Widget'}</h3>
      <div class="wm-field"><label>Type</label><select id="wm-type">${typeOpts}</select></div>
      <div class="wm-field"><label>Title (optional)</label><input id="wm-title" value="${esc(title)}" placeholder="Auto from type"></div>
      <div class="wm-field"><label>Border Color</label><input id="wm-border" type="color" value="${border || '#444444'}"></div>
      <div class="wm-actions">
        <button class="btn-primary" onclick="saveWidgetModal('${mode}', ${widgetIdx !== undefined ? widgetIdx : -1})">Save</button>
        <button onclick="closeWidgetModal()">Cancel</button>
        ${mode === 'edit' ? `<button class="btn-danger" onclick="removeWidget(${widgetIdx});closeWidgetModal()">Delete</button>` : ''}
      </div>
    </div>`;
  document.body.appendChild(overlay);
}

function saveWidgetModal(mode, widgetIdx) {
  const type = document.getElementById('wm-type').value;
  const title = document.getElementById('wm-title').value;
  const borderColor = document.getElementById('wm-border').value;
  const config = { type, title, borderColor };
  if (mode === 'edit' && widgetIdx >= 0) {
    const page = S.dashboards[S.currentDashPage];
    if (page) { Object.assign(page.widgets[widgetIdx], config); }
  } else {
    addWidget(config);
    closeWidgetModal();
    return;
  }
  saveDashboards();
  closeWidgetModal();
  loadDashboards();
}

function closeWidgetModal() {
  const el = document.querySelector('.widget-modal-overlay');
  if (el) el.remove();
}

/* ── Quick Chart ─────────────────────────────────────────── */
const QUICK_CHART_TYPES = {
  bar:     { label: 'Bar Chart',    icon: '▮' },
  pie:     { label: 'Pie Chart',    icon: '◔' },
  line:    { label: 'Line Chart',   icon: '📈' },
  scatter: { label: 'Scatter Plot', icon: '⁘' },
  heatmap: { label: 'Heatmap',     icon: '▦' },
};

function toggleChartMenu(e) {
  if (e) e.stopPropagation();
  const menu = document.getElementById('chart-menu');
  const isOpen = menu.classList.contains('open');
  menu.classList.toggle('open', !isOpen);
  if (!isOpen) {
    const close = (ev) => {
      if (!menu.contains(ev.target) && ev.target.id !== 'btn-chart') {
        menu.classList.remove('open');
        document.removeEventListener('click', close);
      }
    };
    setTimeout(() => document.addEventListener('click', close), 0);
  }
}

function buildChartSubtitle() {
  const parts = [];
  if (S.category) parts.push(S.category.replace(/^expenses:/, ''));
  if (S.search) parts.push('"' + S.search + '"');
  if (S.dateBegin) {
    let range = S.dateBegin;
    if (S.dateEnd) range += ' – ' + S.dateEnd;
    parts.push(range);
  }
  return parts.join(', ');
}

async function quickChart(type, opts) {
  const menu = document.getElementById('chart-menu');
  if (menu) menu.classList.remove('open');

  const label = (QUICK_CHART_TYPES[type] || {}).label || type;
  const subtitle = buildChartSubtitle();

  try {
    const fp = { limit: 10000 };
    if (S.dateBegin) fp.date_begin = S.dateBegin;
    if (S.dateEnd) fp.date_end = S.dateEnd;
    if (S.category) fp.category = S.category;
    if (S.search) fp.search = S.search;
    if (opts && opts.search) fp.search = opts.search;
    if (opts && opts.category) fp.category = opts.category;
    if (opts && opts.date_begin) fp.date_begin = opts.date_begin;
    if (opts && opts.date_end) fp.date_end = opts.date_end;

    const data = await api('/api/transactions', fp);
    const txns = data.transactions || [];
    if (!txns.length) { toast('No transactions to chart'); return; }

    S._tempChartType = type;
    S._tempChartTxns = txns;
    S._tempChartPrevView = S.view;
    S._chartLegendInitialized = false;
    S.chartLegendExpanded.clear();

    const el = document.getElementById('dashboard-view');
    let html = '<div class="temp-chart-toolbar">';
    html += '<span class="temp-chart-title">' + esc(label);
    if (subtitle) html += '<span class="temp-chart-subtitle">' + esc(subtitle) + ' \u00B7 ' + txns.length + ' transactions</span>';
    else html += '<span class="temp-chart-subtitle">' + txns.length + ' transactions</span>';
    html += '</span>';
    html += '<div class="dash-chart-type-ctrl" onclick="event.stopPropagation()" style="margin-right:auto">';
    html += '<select class="dash-chart-select" onchange="switchTempChartType(this.value)" title="Chart type">';
    Object.entries(QUICK_CHART_TYPES).forEach(([k, v]) => {
      html += '<option value="' + k + '"' + (k === type ? ' selected' : '') + '>' + esc(v.label) + '</option>';
    });
    html += '</select></div>';
    html += '<button class="toolbar-btn" onclick="pinTempChart()">Pin to Dashboard</button>';
    html += '<button class="toolbar-btn" onclick="dismissTempChart()">Back</button>';
    html += '</div>';
    html += '<div class="quick-chart-container" id="quick-chart-area"></div>';
    el.innerHTML = html;

    S.view = 'dashboards';
    document.getElementById('txn-view').style.display = 'none';
    document.getElementById('calendar-view').className = '';
    document.getElementById('budget-view').className = '';
    el.className = 'active';
    const toolbar = document.getElementById('content-toolbar');
    if (toolbar) toolbar.style.display = 'none';

    const area = document.getElementById('quick-chart-area');
    if (type === 'bar') renderQuickBarChart(txns, area);
    else if (type === 'pie') renderQuickPieChart(txns, area);
    else if (type === 'line') renderQuickLineChart(txns, area);
    else if (type === 'scatter') renderQuickScatterChart(txns, area);
    else if (type === 'heatmap') renderQuickHeatmap(txns, area);
  } catch (e) {
    console.error('Quick chart error:', e);
    toast('Error generating chart');
  }
}

function dismissTempChart() {
  S._tempChartType = null;
  S._tempChartTxns = null;
  S._chartLegendInitialized = false;
  S.chartLegendExpanded.clear();
  const prev = S._tempChartPrevView || 'transactions';
  S._tempChartPrevView = null;
  switchView(prev);
  pushView();
}

function switchTempChartType(type) {
  if (!S._tempChartTxns) return;
  S._tempChartType = type;
  const area = document.getElementById('quick-chart-area');
  if (!area) return;
  S.chartSelections.clear();
  S._chartSelectionData = {};
  S._chartDetailTxns = null;
  if (type === 'bar') renderQuickBarChart(S._tempChartTxns, area);
  else if (type === 'pie') renderQuickPieChart(S._tempChartTxns, area);
  else if (type === 'line') renderQuickLineChart(S._tempChartTxns, area);
  else if (type === 'scatter') renderQuickScatterChart(S._tempChartTxns, area);
  else if (type === 'heatmap') renderQuickHeatmap(S._tempChartTxns, area);
  const titleEl = document.querySelector('.temp-chart-title');
  if (titleEl) {
    const label = (QUICK_CHART_TYPES[type] || {}).label || type;
    const sub = titleEl.querySelector('.temp-chart-subtitle');
    titleEl.childNodes[0].textContent = label;
  }
}

function pinTempChart() {
  if (!S._tempChartType || !S._tempChartTxns) return;
  const label = (QUICK_CHART_TYPES[S._tempChartType] || {}).label || S._tempChartType;
  const sub = buildChartSubtitle();
  const title = label + (sub ? ' — ' + sub : '');
  const typeMap = { bar: 'category-bars', pie: 'category-bars', line: 'monthly-chart', scatter: 'category-bars', heatmap: 'category-bars' };
  const chartTypeMap = { bar: 'bar', pie: 'pie', line: 'line', scatter: 'bar', heatmap: 'bar' };
  const wType = typeMap[S._tempChartType] || 'category-bars';
  const wChartType = chartTypeMap[S._tempChartType] || 'bar';
  addWidget({ type: wType, title: title, chartType: wChartType });
  toast('Pinned to dashboard');
  dismissTempChart();
}

function aggregateByCategory(txns) {
  const cats = {};
  txns.forEach(t => {
    const cat = t.category || 'uncategorized';
    if (cat.startsWith('income:') || cat.startsWith('assets:') || cat.startsWith('equity:') || cat.startsWith('transfers:')) return;
    const amt = Math.abs(parseFloat(t.numeric_amount || t.amount || '0'));
    cats[cat] = (cats[cat] || 0) + amt;
  });
  return Object.entries(cats).sort((a, b) => b[1] - a[1]);
}

function aggregateByMonth(txns) {
  const months = {};
  txns.forEach(t => {
    if (!t.date) return;
    const m = t.date.substring(0, 7);
    const amt = Math.abs(parseFloat(t.numeric_amount || t.amount || '0'));
    const cat = t.category || '';
    if (cat.startsWith('income:') || cat.startsWith('assets:') || cat.startsWith('equity:') || cat.startsWith('transfers:')) return;
    months[m] = (months[m] || 0) + amt;
  });
  const keys = Object.keys(months).sort();
  return keys.map(k => ({ month: k, total: months[k] }));
}

function aggregateByWeekCategory(txns) {
  const map = {};
  const catSet = new Set();
  const weekSet = new Set();
  txns.forEach(t => {
    if (!t.date) return;
    const cat = t.category || 'uncategorized';
    if (cat.startsWith('income:') || cat.startsWith('assets:') || cat.startsWith('equity:') || cat.startsWith('transfers:')) return;
    const d = new Date(t.date + 'T00:00');
    const day = d.getDay();
    const mon = new Date(d);
    mon.setDate(d.getDate() - ((day + 6) % 7));
    const wk = mon.toISOString().substring(0, 10);
    const amt = Math.abs(parseFloat(t.numeric_amount || t.amount || '0'));
    const key = wk + '|' + cat;
    map[key] = (map[key] || 0) + amt;
    catSet.add(cat);
    weekSet.add(wk);
  });
  const weeks = Array.from(weekSet).sort();
  const cats = Array.from(catSet);
  const totals = cats.map(c => {
    let s = 0;
    weeks.forEach(w => { s += map[w + '|' + c] || 0; });
    return [c, s];
  });
  totals.sort((a, b) => b[1] - a[1]);
  const topCats = totals.slice(0, 15).map(x => x[0]);
  return { weeks, cats: topCats, map };
}

const CHART_COLORS = ['var(--blue)','var(--teal)','var(--cyan)','var(--magenta)','var(--orange)',
  'var(--yellow)','var(--green)','var(--red)','#7c8dab','#c69ac5','#6db0a3','#e09070'];

function buildCategoryTree(flatCats) {
  const root = { children: {}, amount: 0, full_path: '' };
  flatCats.forEach(([name, amt]) => {
    const parts = name.split(':');
    let node = root;
    for (let i = 0; i < parts.length; i++) {
      const seg = parts[i];
      if (!node.children[seg]) node.children[seg] = { children: {}, amount: 0, full_path: parts.slice(0, i + 1).join(':') };
      node = node.children[seg];
    }
    node.amount += amt;
  });
  function rollUp(n) {
    let sum = n.amount;
    for (const c of Object.values(n.children)) sum += rollUp(c);
    n.total = sum;
    return sum;
  }
  rollUp(root);
  return root;
}

function getVisibleChartCats(tree) {
  const result = [];
  function walk(node) {
    const kids = Object.entries(node.children).sort(([,a],[,b]) => b.total - a.total);
    for (const [, child] of kids) {
      const hasKids = Object.keys(child.children).length > 0;
      const isExpanded = S.chartLegendExpanded.has(child.full_path);
      if (hasKids && isExpanded) {
        walk(child);
      } else {
        result.push([child.full_path, child.total]);
      }
    }
  }
  walk(tree);
  return result;
}

let _chartTreeRoot = null;
let _chartRerenderFn = null;

function _expandAllChartLegend(node) {
  for (const child of Object.values(node.children)) {
    if (Object.keys(child.children).length > 0) {
      S.chartLegendExpanded.add(child.full_path);
      _expandAllChartLegend(child);
    }
  }
}

function renderTreeLegend(flatCats, colorMap, chartType, rerenderFn) {
  _chartTreeRoot = buildCategoryTree(flatCats);
  _chartRerenderFn = rerenderFn;
  if (!S._chartLegendInitialized) {
    _expandAllChartLegend(_chartTreeRoot);
    S._chartLegendInitialized = true;
  }
  let html = '<div class="chart-tree-legend">';
  function renderLegendNode(node, depth) {
    const kids = Object.entries(node.children).sort(([,a],[,b]) => b.total - a.total);
    for (const [seg, child] of kids) {
      const indent = depth * 14;
      const hasKids = Object.keys(child.children).length > 0;
      const isExpanded = S.chartLegendExpanded.has(child.full_path);
      const toggleCls = hasKids ? (isExpanded ? 'tree-toggle-legend expanded' : 'tree-toggle-legend') : 'tree-toggle-legend leaf';
      const color = colorMap[child.full_path] || 'var(--fg-dim)';
      const sel = S.chartSelections.has('cat:' + child.full_path) ? ' chart-selected' : '';
      html += '<div class="tree-node">';
      html += `<div class="tree-node-row${sel}" data-chart-key="cat:${esc(child.full_path)}" style="padding-left:${indent}px">`;
      html += `<span class="${toggleCls}" onclick="event.stopPropagation();toggleChartLegendNode('${esc(child.full_path)}')">&#9654;</span>`;
      html += `<span style="width:10px;height:10px;border-radius:2px;background:${color};flex-shrink:0"></span>`;
      const label = child.full_path.replace(/^expenses:/, '');
      html += `<span style="color:var(--fg-muted);flex:1;overflow:hidden;text-overflow:ellipsis">${esc(label)}</span>`;
      html += `<span style="color:var(--fg-dim);font-size:11px;flex-shrink:0">${CURRENCY_SYMBOL}${child.total.toLocaleString(undefined,{minimumFractionDigits:2})}</span>`;
      html += '</div>';
      if (hasKids) {
        html += `<div class="tree-children${isExpanded ? '' : ' collapsed'}">`;
        renderLegendNode(child, depth + 1);
        html += '</div>';
      }
      html += '</div>';
    }
  }
  renderLegendNode(_chartTreeRoot, 0);
  html += '</div>';
  return html;
}

function toggleChartLegendNode(fullPath) {
  if (S.chartLegendExpanded.has(fullPath)) {
    S.chartLegendExpanded.delete(fullPath);
  } else {
    S.chartLegendExpanded.add(fullPath);
  }
  if (_chartRerenderFn) _chartRerenderFn();
}

function renderQuickBarChart(txns, el) {
  const allCats = aggregateByCategory(txns);
  if (!allCats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No expense data</p>'; return; }
  const tree = buildCategoryTree(allCats);
  const visCats = getVisibleChartCats(tree).slice(0, 20);
  if (!visCats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No expense data</p>'; return; }
  const colorMap = {};
  visCats.forEach(([name], i) => { colorMap[name] = CHART_COLORS[i % CHART_COLORS.length]; });
  allCats.forEach(([name], i) => { if (!colorMap[name]) colorMap[name] = CHART_COLORS[i % CHART_COLORS.length]; });
  const max = visCats[0][1];
  const W = 800, rowH = 28, PAD = { top: 10, left: 220, right: 80, bottom: 10 };
  const H = PAD.top + visCats.length * rowH + PAD.bottom;
  const bW = W - PAD.left - PAD.right;
  let svg = '';
  visCats.forEach(([name, amt], i) => {
    const y = PAD.top + i * rowH;
    const w = (amt / max) * bW;
    const label = name.replace(/^expenses:/, '');
    svg += `<text x="${PAD.left - 8}" y="${y + rowH/2 + 4}" text-anchor="end" fill="var(--fg-muted)" font-size="11" font-family="var(--font-mono)">${esc(label.length > 28 ? label.substring(0,28) + '…' : label)}</text>`;
    svg += `<rect class="chart-click" data-cat="${esc(name)}" data-chart-key="cat:${esc(name)}" x="${PAD.left}" y="${y + 4}" width="${Math.max(w, 2)}" height="${rowH - 8}" rx="3" fill="${colorMap[name]}" opacity="0.85" style="cursor:pointer"><title>${esc(name)}: ${CURRENCY_SYMBOL}${amt.toLocaleString(undefined,{minimumFractionDigits:2})}</title></rect>`;
    svg += `<text x="${PAD.left + w + 6}" y="${y + rowH/2 + 4}" fill="var(--fg-dim)" font-size="11" font-family="var(--font-mono)">${CURRENCY_SYMBOL}${amt.toLocaleString(undefined,{minimumFractionDigits:2})}</text>`;
  });
  const legend = renderTreeLegend(allCats, colorMap, 'bar', () => renderQuickBarChart(txns, el));
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W}px;height:auto">${svg}</svg>${legend}`;
  const srcTxns = S._tempChartTxns || txns;
  el.querySelectorAll('[data-chart-key]').forEach(r => {
    r.addEventListener('click', (e) => {
      const ck = r.dataset.chartKey;
      const cat = ck.replace(/^cat:/, '');
      const filtered = srcTxns.filter(t => (t.category || '').startsWith(cat));
      const ci = visCats.findIndex(c => c[0] === cat);
      handleChartElementClick(ck, e, { txns: filtered, label: cat.replace(/^expenses:/, ''), color: colorMap[cat] || CHART_COLORS[(ci >= 0 ? ci : 0) % CHART_COLORS.length] });
    });
  });
}

function renderQuickPieChart(txns, el) {
  const allCats = aggregateByCategory(txns);
  if (!allCats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No expense data</p>'; return; }
  const tree = buildCategoryTree(allCats);
  const visCats = getVisibleChartCats(tree).slice(0, 12);
  if (!visCats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No expense data</p>'; return; }
  const colorMap = {};
  visCats.forEach(([name], i) => { colorMap[name] = CHART_COLORS[i % CHART_COLORS.length]; });
  allCats.forEach(([name], i) => { if (!colorMap[name]) colorMap[name] = CHART_COLORS[i % CHART_COLORS.length]; });
  const total = visCats.reduce((s, c) => s + c[1], 0);
  const cx = 200, cy = 200, R = 160, r = 90;
  let angle = -Math.PI / 2;
  let paths = '';
  visCats.forEach(([name, amt], i) => {
    const pct = amt / total;
    const a1 = angle;
    const a2 = angle + pct * 2 * Math.PI;
    const large = pct > 0.5 ? 1 : 0;
    const x1 = cx + R * Math.cos(a1), y1 = cy + R * Math.sin(a1);
    const x2 = cx + R * Math.cos(a2), y2 = cy + R * Math.sin(a2);
    const ix1 = cx + r * Math.cos(a1), iy1 = cy + r * Math.sin(a1);
    const ix2 = cx + r * Math.cos(a2), iy2 = cy + r * Math.sin(a2);
    const color = colorMap[name] || CHART_COLORS[i % CHART_COLORS.length];
    paths += `<path class="chart-click" data-cat="${esc(name)}" data-chart-key="cat:${esc(name)}" d="M${x1},${y1} A${R},${R} 0 ${large} 1 ${x2},${y2} L${ix2},${iy2} A${r},${r} 0 ${large} 0 ${ix1},${iy1} Z" fill="${color}" opacity="0.85" stroke="var(--bg-surface)" stroke-width="1.5" style="cursor:pointer"><title>${esc(name)}: ${CURRENCY_SYMBOL}${amt.toLocaleString(undefined,{minimumFractionDigits:2})} (${(pct*100).toFixed(1)}%)</title></path>`;
    angle = a2;
  });
  const centerText = `<text x="${cx}" y="${cy - 6}" text-anchor="middle" fill="var(--fg-dim)" font-size="12" font-family="var(--font-mono)">Total</text>`;
  const centerAmt = `<text x="${cx}" y="${cy + 16}" text-anchor="middle" fill="var(--fg)" font-size="18" font-weight="700" font-family="var(--font-mono)">${CURRENCY_SYMBOL}${total.toLocaleString(undefined,{minimumFractionDigits:2})}</text>`;
  const legendHtml = renderTreeLegend(allCats, colorMap, 'pie', () => renderQuickPieChart(txns, el));
  el.innerHTML = `<div style="display:flex;align-items:center;gap:32px;flex-wrap:wrap;justify-content:center"><svg viewBox="0 0 400 400" style="width:400px;height:400px;flex-shrink:0">${paths}${centerText}${centerAmt}</svg><div style="display:flex;flex-direction:column;gap:6px">${legendHtml}</div></div>`;
  const srcTxns = S._tempChartTxns || txns;
  el.querySelectorAll('[data-chart-key]').forEach(r => {
    r.addEventListener('click', (e) => {
      const ck = r.dataset.chartKey;
      const cat = ck.replace(/^cat:/, '');
      const filtered = srcTxns.filter(t => (t.category || '').startsWith(cat));
      const ci = visCats.findIndex(c => c[0] === cat);
      handleChartElementClick(ck, e, { txns: filtered, label: cat.replace(/^expenses:/, ''), color: colorMap[cat] || CHART_COLORS[(ci >= 0 ? ci : 0) % CHART_COLORS.length] });
    });
  });
}

function renderQuickLineChart(txns, el) {
  const monthly = aggregateByMonth(txns);
  if (monthly.length < 2) { el.innerHTML = '<p style="color:var(--fg-dim)">Need at least 2 months of data</p>'; return; }
  const W = 800, H = 350, PAD = { top: 20, right: 30, bottom: 50, left: 80 };
  const cW = W - PAD.left - PAD.right;
  const cH = H - PAD.top - PAD.bottom;
  const pts = monthly.map(m => ({ month: m.month, val: m.total }));
  const yMax = Math.max(...pts.map(p => p.val));
  const yMin = 0;
  const x = i => PAD.left + (i / (pts.length - 1)) * cW;
  const y = v => PAD.top + cH - ((v - yMin) / ((yMax - yMin) || 1)) * cH;
  let grid = '';
  for (let i = 0; i <= 5; i++) {
    const gY = PAD.top + (i / 5) * cH;
    const gVal = yMax - (i / 5) * (yMax - yMin);
    grid += `<line x1="${PAD.left}" y1="${gY}" x2="${W - PAD.right}" y2="${gY}" stroke="var(--border)" stroke-dasharray="4"/>`;
    grid += `<text x="${PAD.left - 8}" y="${gY + 4}" text-anchor="end" fill="var(--fg-dim)" font-size="10" font-family="var(--font-mono)">${CURRENCY_SYMBOL}${Math.round(gVal).toLocaleString()}</text>`;
  }
  let path = `M${x(0)},${y(pts[0].val)}`;
  for (let i = 1; i < pts.length; i++) path += ` L${x(i)},${y(pts[i].val)}`;
  let area = path + ` L${x(pts.length-1)},${PAD.top + cH} L${x(0)},${PAD.top + cH} Z`;
  let dots = '';
  let labels = '';
  pts.forEach((p, i) => {
    dots += `<circle class="chart-click" data-month="${p.month}" data-chart-key="month:${p.month}" cx="${x(i)}" cy="${y(p.val)}" r="4" fill="var(--blue)" stroke="var(--bg-surface)" stroke-width="2" style="cursor:pointer"><title>${p.month}: ${CURRENCY_SYMBOL}${p.val.toLocaleString(undefined,{minimumFractionDigits:2})}</title></circle>`;
    if (pts.length <= 12 || i % Math.ceil(pts.length / 12) === 0) {
      labels += `<text x="${x(i)}" y="${H - 5}" text-anchor="middle" fill="var(--fg-dim)" font-size="10" font-family="var(--font-mono)">${p.month.slice(5)}</text>`;
    }
  });
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W}px;height:auto">${grid}<path d="${area}" fill="var(--blue)" opacity="0.1"/><path d="${path}" fill="none" stroke="var(--blue)" stroke-width="2.5" stroke-linejoin="round"/>${dots}${labels}</svg>`;
  const srcTxns = S._tempChartTxns || txns;
  el.querySelectorAll('[data-chart-key]').forEach(c => {
    c.addEventListener('click', (e) => {
      const ck = c.dataset.chartKey;
      const mo = ck.replace(/^month:/, '');
      const filtered = srcTxns.filter(t => t.date.substring(0,7) === mo);
      handleChartElementClick(ck, e, { txns: filtered, label: mo, color: 'var(--blue)' });
    });
  });
}

function renderQuickScatterChart(txns, el) {
  const srcTxns = txns.filter(t => {
    const cat = t.category || '';
    return !cat.startsWith('income:') && !cat.startsWith('assets:') && !cat.startsWith('equity:') && !cat.startsWith('transfers:');
  });
  const pts = srcTxns.map(t => ({
    date: t.date,
    amount: Math.abs(parseFloat(t.numeric_amount || t.amount || '0')),
    desc: t.description || '',
    cat: t.category || '',
  }));
  if (!pts.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No expense data</p>'; return; }
  const dates = pts.map(p => new Date(p.date + 'T00:00').getTime());
  const dMin = Math.min(...dates), dMax = Math.max(...dates);
  const aMax = Math.max(...pts.map(p => p.amount));
  const W = 800, H = 400, PAD = { top: 20, right: 30, bottom: 50, left: 80 };
  const cW = W - PAD.left - PAD.right;
  const cH = H - PAD.top - PAD.bottom;
  const x = d => PAD.left + ((d - dMin) / ((dMax - dMin) || 1)) * cW;
  const y = a => PAD.top + cH - (a / (aMax || 1)) * cH;
  let grid = '';
  for (let i = 0; i <= 5; i++) {
    const gY = PAD.top + (i / 5) * cH;
    const gVal = aMax - (i / 5) * aMax;
    grid += `<line x1="${PAD.left}" y1="${gY}" x2="${W - PAD.right}" y2="${gY}" stroke="var(--border)" stroke-dasharray="4"/>`;
    grid += `<text x="${PAD.left - 8}" y="${gY + 4}" text-anchor="end" fill="var(--fg-dim)" font-size="10" font-family="var(--font-mono)">${CURRENCY_SYMBOL}${Math.round(gVal).toLocaleString()}</text>`;
  }
  const uniqueCats = [...new Set(pts.map(p => p.cat))];
  let dots = '';
  pts.forEach((p, i) => {
    const d = new Date(p.date + 'T00:00').getTime();
    const ci = uniqueCats.indexOf(p.cat);
    const color = CHART_COLORS[ci % CHART_COLORS.length];
    const r = Math.min(2 + Math.sqrt(p.amount / (aMax || 1)) * 6, 10);
    dots += `<circle class="chart-click" data-idx="${i}" data-chart-key="cat:${esc(p.cat)}" cx="${x(d)}" cy="${y(p.amount)}" r="${r}" fill="${color}" opacity="0.6" stroke="${color}" stroke-width="0.5" style="cursor:pointer"><title>${p.date}: ${CURRENCY_SYMBOL}${p.amount.toFixed(2)}\n${esc(p.desc)}\n${esc(p.cat)}</title></circle>`;
  });
  const step = Math.max(1, Math.floor((dMax - dMin) / (86400000 * 7)) / 8);
  let xLabels = '';
  for (let i = 0; i <= 8; i++) {
    const t = dMin + (i / 8) * (dMax - dMin);
    const d = new Date(t);
    xLabels += `<text x="${x(t)}" y="${H - 5}" text-anchor="middle" fill="var(--fg-dim)" font-size="10" font-family="var(--font-mono)">${d.toLocaleDateString('en-US',{month:'short',day:'numeric'})}</text>`;
  }
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W}px;height:auto">${grid}${dots}${xLabels}</svg>`;
  el.querySelectorAll('[data-chart-key]').forEach(dot => {
    dot.addEventListener('click', (e) => {
      const ck = dot.dataset.chartKey;
      const cat = ck.replace(/^cat:/, '');
      const filtered = srcTxns.filter(t => (t.category || '') === cat);
      const ci = uniqueCats.indexOf(cat);
      handleChartElementClick(ck, e, { txns: filtered, label: cat.replace(/^expenses:/, ''), color: CHART_COLORS[(ci >= 0 ? ci : 0) % CHART_COLORS.length] });
    });
  });
}

function renderQuickHeatmap(txns, el) {
  const { weeks, cats, map } = aggregateByWeekCategory(txns);
  if (!weeks.length || !cats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">Not enough data for heatmap</p>'; return; }
  let allVals = [];
  cats.forEach(c => weeks.forEach(w => {
    const v = map[w + '|' + c] || 0;
    if (v > 0) allVals.push(v);
  }));
  const vMax = allVals.length ? Math.max(...allVals) : 1;
  const labelW = 160;
  const cellW = Math.max(28, Math.min(50, (700 - labelW) / weeks.length));
  const cellH = 24;
  const cols = weeks.length + 1;
  let html = `<div class="heatmap-grid" style="grid-template-columns: ${labelW}px repeat(${weeks.length}, ${cellW}px)">`;
  html += `<div class="heatmap-label"></div>`;
  weeks.forEach(w => {
    const d = new Date(w + 'T00:00');
    html += `<div class="heatmap-label" style="text-align:center">${d.toLocaleDateString('en-US',{month:'short',day:'numeric'})}</div>`;
  });
  cats.forEach(c => {
    const label = c.replace(/^expenses:/, '');
    html += `<div class="heatmap-label" title="${esc(c)}">${esc(label.length > 20 ? label.substring(0,20) + '…' : label)}</div>`;
    weeks.forEach(w => {
      const v = map[w + '|' + c] || 0;
      const intensity = v > 0 ? 0.15 + 0.85 * (v / vMax) : 0;
      const bg = v > 0 ? `rgba(137,180,250,${intensity.toFixed(2)})` : 'transparent';
      const fg = intensity > 0.5 ? 'var(--bg)' : 'var(--fg-dim)';
      const text = v > 0 ? CURRENCY_SYMBOL + (v >= 1000 ? Math.round(v / 1000) + 'k' : Math.round(v)) : '';
      html += `<div class="heatmap-cell chart-click" data-cat="${esc(c)}" data-week="${w}" data-chart-key="heat:${esc(c)}|${w}" style="background:${bg};color:${fg};width:${cellW}px;height:${cellH}px;cursor:pointer" title="${esc(c)}, ${w}: ${CURRENCY_SYMBOL}${v.toFixed(2)}">${text}</div>`;
    });
  });
  html += '</div>';
  el.innerHTML = html;
  const srcTxns = S._tempChartTxns || txns;
  el.querySelectorAll('[data-chart-key]').forEach(cell => {
    cell.addEventListener('click', (e) => {
      const ck = cell.dataset.chartKey;
      const cat = cell.getAttribute('data-cat');
      const weekStart = cell.getAttribute('data-week');
      if (!cat || !weekStart) return;
      const ws = new Date(weekStart + 'T00:00');
      const we = new Date(ws.getTime() + 7 * 86400000);
      const wEnd = we.toISOString().substring(0, 10);
      const filtered = srcTxns.filter(t => {
        return (t.category || '') === cat && t.date >= weekStart && t.date < wEnd;
      });
      if (filtered.length) handleChartElementClick(ck, e, { txns: filtered, label: cat.replace(/^expenses:/, '') + ' (' + weekStart + ')', color: 'var(--blue)' });
    });
  });
}

/* ── Time Period ──────────────────────────────────────── */
const PERIODS = ['day', 'week', 'month', 'quarter', 'year', 'all'];

const MONTH_ABBR = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];

function formatDateForDisplay(isoDate) {
  if (!isoDate) return '';
  const [y, m, d] = isoDate.split('-');
  if (!y || !m || !d) return isoDate;
  const fmt = S.dateFormat;
  if (fmt === 'MM/DD/YYYY') return m + '/' + d + '/' + y;
  if (fmt === 'DD/MM/YYYY') return d + '/' + m + '/' + y;
  if (fmt === 'DD-Mon-YYYY') return d + '-' + MONTH_ABBR[parseInt(m,10)-1] + '-' + y;
  return isoDate;
}

function parseDateInput(val) {
  if (!val) return '';
  val = val.trim();
  const fmt = S.dateFormat;
  let m;
  if (fmt === 'MM/DD/YYYY' && (m = val.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/))) {
    return m[3] + '-' + m[1].padStart(2,'0') + '-' + m[2].padStart(2,'0');
  }
  if (fmt === 'DD/MM/YYYY' && (m = val.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/))) {
    return m[3] + '-' + m[2].padStart(2,'0') + '-' + m[1].padStart(2,'0');
  }
  if (fmt === 'DD-Mon-YYYY' && (m = val.match(/^(\d{1,2})-(\w{3})-(\d{4})$/i))) {
    const mi = MONTH_ABBR.findIndex(a => a.toLowerCase() === m[2].toLowerCase());
    if (mi >= 0) return m[3] + '-' + String(mi+1).padStart(2,'0') + '-' + m[1].padStart(2,'0');
  }
  if ((m = val.match(/^(\d{4})-(\d{2})-(\d{2})$/))) return val;
  return null;
}

function updateDatePlaceholders() {
  const ph = S.dateFormat;
  const b = document.getElementById('tp-date-begin');
  const e = document.getElementById('tp-date-end');
  if (b) b.placeholder = ph;
  if (e) e.placeholder = ph;
}

const THEME_NAMES = ['dark', 'light', 'slate'];
const THEME_ICONS = {dark: '\u263E', light: '\u263D', slate: '\u25D1'};

function applyTheme(theme) {
  THEME_NAMES.forEach(t => document.documentElement.classList.remove(t));
  if (theme !== 'dark') document.documentElement.classList.add(theme);
  localStorage.setItem('hl-theme', theme);
  const sel = document.getElementById('cfg-theme');
  if (sel && sel.value !== theme) sel.value = theme;
  const btn = document.getElementById('theme-toggle');
  if (btn) btn.textContent = THEME_ICONS[theme] || THEME_ICONS.dark;
}

function toggleTheme() {
  const cur = localStorage.getItem('hl-theme') || 'dark';
  const idx = THEME_NAMES.indexOf(cur);
  applyTheme(THEME_NAMES[(idx + 1) % THEME_NAMES.length]);
}

function loadLocalSettings() {
  const savedTheme = localStorage.getItem('hl-theme') ||
    (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
  applyTheme(savedTheme);
  const savedFmt = localStorage.getItem('hl-date-format');
  if (savedFmt) S.dateFormat = savedFmt;
  const savedPeriod = localStorage.getItem('hl-default-period');
  if (savedPeriod && [...PERIODS, 'custom'].indexOf(savedPeriod) >= 0) {
    S.timePeriod = savedPeriod;
  }
  S.timePeriodOffset = 0;
  if (S.timePeriod !== 'all' && S.timePeriod !== 'custom') {
    const range = getTimePeriodRange(S.timePeriod, 0);
    S.dateBegin = range.begin;
    S.dateEnd = range.end;
  }
  updateDatePlaceholders();
}

function saveLocalSettings() {
  const fmtSel = document.getElementById('cfg-date-format');
  const periodSel = document.getElementById('cfg-default-period');
  if (fmtSel) {
    S.dateFormat = fmtSel.value;
    localStorage.setItem('hl-date-format', fmtSel.value);
  }
  if (periodSel) {
    localStorage.setItem('hl-default-period', periodSel.value);
  }
  updateDatePlaceholders();
  updateTimePeriodDisplay();
}

async function parseFuzzyDate(input) {
  try {
    const data = await api('/api/parse-date', { q: input });
    if (data.ok && data.date) return data.date;
  } catch (e) { /* fall through */ }
  return null;
}

async function handleDateInput(which) {
  const inp = document.getElementById(which === 'begin' ? 'tp-date-begin' : 'tp-date-end');
  if (!inp) return;
  const raw = inp.value.trim();
  if (!raw) {
    if (which === 'begin') S.dateBegin = '';
    else S.dateEnd = '';
    if (!S.dateBegin && !S.dateEnd) { pickPeriod('all'); return; }
    applyCustomDates();
    return;
  }
  let iso = parseDateInput(raw);
  if (!iso) {
    iso = await parseFuzzyDate(raw);
  }
  if (iso) {
    if (which === 'begin') S.dateBegin = iso;
    else S.dateEnd = iso;
    inp.value = formatDateForDisplay(iso);
    applyCustomDates();
  } else {
    toast('Could not parse date: ' + raw);
    inp.focus();
  }
}

function handleCalendarPick(which) {
  const cal = document.getElementById(which === 'begin' ? 'tp-cal-begin' : 'tp-cal-end');
  if (!cal || !cal.value) return;
  const iso = cal.value;
  if (which === 'begin') S.dateBegin = iso;
  else S.dateEnd = iso;
  applyCustomDates();
}

function applyCustomDates() {
  S.timePeriod = 'custom';
  S.timePeriodOffset = 0;
  updateTimePeriodDisplay();
  S.offset = 0;
  refreshCurrentView();
  pushView();
}

function enterDateEdit() {
  const rng = document.getElementById('tp-range');
  const grp = document.querySelector('.tp-date-group');
  if (!rng || !grp) return;
  rng.classList.add('editing');
  grp.classList.add('editing');
  const beginInp = document.getElementById('tp-date-begin');
  if (beginInp) beginInp.focus();
}

function exitDateEdit() {
  const rng = document.getElementById('tp-range');
  const grp = document.querySelector('.tp-date-group');
  if (!rng || !grp) return;
  rng.classList.remove('editing');
  grp.classList.remove('editing');
  updateTimePeriodDisplay();
}

function _dateGroupBlur() {
  const grp = document.querySelector('.tp-date-group');
  if (!grp) return;
  setTimeout(() => {
    if (!grp.contains(document.activeElement)) exitDateEdit();
  }, 0);
}

function initDateInputs() {
  const beginInp = document.getElementById('tp-date-begin');
  const endInp = document.getElementById('tp-date-end');
  const calBegin = document.getElementById('tp-cal-begin');
  const calEnd = document.getElementById('tp-cal-end');
  if (beginInp) {
    beginInp.addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); handleDateInput('begin'); }
      if (e.key === 'Escape') { e.preventDefault(); exitDateEdit(); }
    });
    beginInp.addEventListener('blur', () => { handleDateInput('begin'); _dateGroupBlur(); });
  }
  if (endInp) {
    endInp.addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); handleDateInput('end'); }
      if (e.key === 'Escape') { e.preventDefault(); exitDateEdit(); }
    });
    endInp.addEventListener('blur', () => { handleDateInput('end'); _dateGroupBlur(); });
  }
  if (calBegin) {
    calBegin.addEventListener('change', () => handleCalendarPick('begin'));
    calBegin.addEventListener('blur', _dateGroupBlur);
  }
  if (calEnd) {
    calEnd.addEventListener('change', () => handleCalendarPick('end'));
    calEnd.addEventListener('blur', _dateGroupBlur);
  }
  document.querySelectorAll('.tp-date-cal-btn').forEach(btn => {
    btn.addEventListener('blur', _dateGroupBlur);
  });
}

function getTimePeriodRange(period, offset) {
  if (period === 'all') return { begin: '', end: '' };
  if (period === 'custom') return { begin: S.dateBegin, end: S.dateEnd };
  const now = new Date();
  let start, end;
  if (period === 'day') {
    start = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
    end = new Date(start); end.setDate(end.getDate() + 1);
  } else if (period === 'week') {
    const dow = now.getDay();
    const mon = new Date(now.getFullYear(), now.getMonth(), now.getDate() - ((dow + 6) % 7));
    start = new Date(mon); start.setDate(start.getDate() + offset * 7);
    end = new Date(start); end.setDate(end.getDate() + 7);
  } else if (period === 'month') {
    start = new Date(now.getFullYear(), now.getMonth() + offset, 1);
    end = new Date(start.getFullYear(), start.getMonth() + 1, 1);
  } else if (period === 'quarter') {
    const q = Math.floor(now.getMonth() / 3);
    start = new Date(now.getFullYear(), (q + offset) * 3, 1);
    end = new Date(start.getFullYear(), start.getMonth() + 3, 1);
  } else if (period === 'year') {
    start = new Date(now.getFullYear() + offset, 0, 1);
    end = new Date(start.getFullYear() + 1, 0, 1);
  }
  const fmt = d => d.toISOString().slice(0, 10);
  return { begin: fmt(start), end: fmt(end) };
}

function updateTimePeriodDisplay() {
  const bar = document.getElementById('time-period-bar');
  const lbl = document.getElementById('tp-label');
  const rng = document.getElementById('tp-range');
  const prevBtn = document.getElementById('tp-prev');
  const nextBtn = document.getElementById('tp-next');
  const beginInp = document.getElementById('tp-date-begin');
  const endInp = document.getElementById('tp-date-end');
  bar.style.display = '';
  lbl.textContent = S.timePeriod;
  if (S.timePeriod === 'custom') {
    rng.textContent = 'Custom Range';
    prevBtn.disabled = true;
    nextBtn.disabled = true;
    if (beginInp) beginInp.value = formatDateForDisplay(S.dateBegin);
    if (endInp) endInp.value = formatDateForDisplay(S.dateEnd);
    return;
  }
  if (S.timePeriod === 'all') {
    rng.textContent = 'All Time';
    prevBtn.disabled = true;
    nextBtn.disabled = true;
    if (beginInp) beginInp.value = '';
    if (endInp) endInp.value = '';
    return;
  }
  prevBtn.disabled = false;
  nextBtn.disabled = false;
  const range = getTimePeriodRange(S.timePeriod, S.timePeriodOffset);
  const opts = { month: 'short', day: 'numeric', year: 'numeric' };
  const b = new Date(range.begin + 'T00:00'), e = new Date(range.end + 'T00:00');
  const bStr = b.toLocaleDateString('en-US', opts);
  const eAdj = new Date(e); eAdj.setDate(eAdj.getDate() - 1);
  const eStr = eAdj.toLocaleDateString('en-US', opts);
  rng.textContent = bStr === eStr ? bStr : bStr + ' — ' + eStr;
  if (beginInp) beginInp.value = formatDateForDisplay(range.begin);
  if (endInp) endInp.value = formatDateForDisplay(range.end);
}

function applyTimePeriod() {
  const range = getTimePeriodRange(S.timePeriod, S.timePeriodOffset);
  S.dateBegin = range.begin;
  S.dateEnd = range.end;
  updateTimePeriodDisplay();
  S.offset = 0;
  refreshCurrentView();
  pushView();
}

function shiftTimePeriod(dir) {
  if (S.timePeriod === 'all' || S.timePeriod === 'custom') return;
  S.timePeriodOffset += dir;
  applyTimePeriod();
}

function zoomTimePeriod(dir) {
  if (S.timePeriod === 'custom') return;
  const idx = PERIODS.indexOf(S.timePeriod);
  const next = idx + dir;
  if (next < 0 || next >= PERIODS.length) return;
  S.timePeriod = PERIODS[next];
  S.timePeriodOffset = 0;
  applyTimePeriod();
}

/* ── Browser History ──────────────────────────────────── */
const HISTORY_MAX = 200;
let _historyCount = 0;
let _restoringState = false;

function _viewState() {
  return {
    view: S.view, category: S.category, search: S.search,
    sort: S.sort, sortDir: S.sortDir, offset: S.offset,
    dateBegin: S.dateBegin, dateEnd: S.dateEnd,
    calYear: S.calYear, calMonth: S.calMonth,
  };
}

function pushView() {
  if (_restoringState) return;
  const st = _viewState();
  if (_historyCount >= HISTORY_MAX) {
    history.replaceState(st, '');
  } else {
    history.pushState(st, '');
    _historyCount++;
  }
}

function _restoreState(st) {
  if (!st) return;
  _restoringState = true;
  S.view = st.view || 'dashboards';
  S.category = st.category || '';
  S.search = st.search || '';
  S.sort = st.sort || 'date';
  S.sortDir = st.sortDir || 'desc';
  S.offset = st.offset || 0;
  S.dateBegin = st.dateBegin || '';
  S.dateEnd = st.dateEnd || '';
  S.calYear = st.calYear || new Date().getFullYear();
  S.calMonth = st.calMonth || new Date().getMonth() + 1;
  document.getElementById('search-box').value = S.search;
  updateFilterTags();
  switchView(S.view);
  updateSortButtons();
  if (S.view === 'transactions') {
    loadTransactions();
    loadAccounts();
    loadStats();
  }
  _restoringState = false;
}

window.addEventListener('popstate', function(e) { _restoreState(e.state); });

/* ── API Helpers ───────────────────────────────────────── */
async function api(path, params = {}) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== '' && v !== undefined && v !== null) qs.set(k, v);
  }
  const sep = path.includes('?') ? '&' : '?';
  const url = qs.toString() ? `${path}${sep}${qs}` : path;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`API ${res.status}: ${res.statusText}`);
  return res.json();
}

function toast(msg, duration = 2000) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.remove('show'), duration);
}

/* ── View Switching ────────────────────────────────────── */
function switchView(name) {
  S.view = name;
  if (S.fullscreenWidgetIdx !== null) exitWidgetFullscreen();
  if (S.expandedWidgetIdx !== null) { S.expandedWidgetIdx = null; }
  clearChartSelections();
  document.querySelectorAll('.nav-btn').forEach(b =>
    b.classList.toggle('active', b.dataset.view === name));

  const txnView = document.getElementById('txn-view');
  const calView = document.getElementById('calendar-view');
  const dashView = document.getElementById('dashboard-view');
  const budgetView = document.getElementById('budget-view');
  const workflowView = document.getElementById('workflow-view');

  txnView.style.display = name === 'transactions' ? '' : 'none';
  calView.className = name === 'calendar' ? 'active' : '';
  dashView.className = name === 'dashboards' ? 'active' : '';
  budgetView.className = name === 'budget' ? 'active' : '';
  workflowView.className = name === 'workflows' ? 'active' : '';
  document.getElementById('time-period-bar').style.display = name === 'workflows' ? 'none' : '';

  const toolbar = document.getElementById('content-toolbar');
  if (toolbar) toolbar.style.display = name === 'transactions' ? '' : 'none';
  const searchBar = document.getElementById('global-search-bar');
  if (searchBar) searchBar.style.display = '';

  if (name === 'transactions') { loadTransactions(); loadStats(); }
  if (name === 'calendar') loadCalendar();
  if (name === 'dashboards') loadDashboards();
  if (name === 'budget') loadBudget();
  if (name === 'workflows') loadWorkflows();

  const chartTxnBtn = document.getElementById('btn-detail-chart-txns');
  if (name === 'dashboards') {
    chartTxnBtn.style.display = '';
  } else {
    chartTxnBtn.style.display = 'none';
    if (chartTxnBtn.classList.contains('active')) switchDetailTab('details');
  }
}

/* ── Transactions ──────────────────────────────────────── */
async function loadTransactions() {
  try {
    const data = await api('/api/transactions', {
      search: S.search, sort: S.sort, sort_dir: S.sortDir,
      offset: S.offset, limit: S.limit, category: S.category,
      date_begin: S.dateBegin, date_end: S.dateEnd,
    });
    S.txns = data.transactions;
    S.txnTotal = data.total;
    S.selectedIdx = S.txns.length > 0 ? 0 : -1;
    computeFilteredCategories();
    renderTransactions();
    renderPagination();
    renderAccountTree();
    if (S.selectedIdx >= 0) showDetail(S.txns[0]);
    else clearDetail();
  } catch (e) {
    console.error('Failed to load transactions:', e);
    toast('Error loading transactions');
  }
}

function renderTransactions() {
  const tbody = document.getElementById('txn-body');
  if (!S.txns.length) {
    tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:var(--fg-dim);padding:40px">No transactions found</td></tr>';
    return;
  }
  tbody.innerHTML = S.txns.map((t, i) => {
    const catClass = t.is_uncategorized ? ' uncat' : '';
    const selClass = i === S.selectedIdx ? ' selected' : '';
    const cat = t.is_uncategorized ? 'uncategorized' : t.category;
    const chk = S.editMode ? `<td class="col-sel"><input type="checkbox" ${S.selectedTxns.has(i) ? 'checked' : ''} onclick="event.stopPropagation();toggleSelectTxn(${i},event)"></td>` : '<td class="col-sel"></td>';
    return `<tr class="${selClass}" data-idx="${i}" onclick="selectTxn(${i})">
      ${chk}
      <td class="col-date">${esc(t.date)}</td>
      <td class="col-desc">${esc(t.description)}</td>
      <td class="col-amount">${esc(t.amount)}</td>
      <td class="col-category${catClass}"><a class="cat-link" onclick="event.stopPropagation();filterByCategory('${esc(cat).replace(/'/g,"\\'")}')"> ${esc(cat)}</a></td>
      <td class="col-edit"><span class="edit-icon" onclick="event.stopPropagation();startEdit(${i})" title="Edit">&#9998;</span></td>
    </tr>`;
  }).join('');
}

function renderPagination() {
  const info = document.getElementById('page-info');
  const start = S.txnTotal > 0 ? S.offset + 1 : 0;
  const end = Math.min(S.offset + S.limit, S.txnTotal);
  info.textContent = `${start}–${end} of ${S.txnTotal}`;
  const btns = document.querySelectorAll('.pagination button');
  btns[0].disabled = S.offset === 0;
  btns[1].disabled = S.offset + S.limit >= S.txnTotal;
}

function prevPage() { if (S.offset > 0) { S.offset -= S.limit; S.selectedTxns.clear(); loadTransactions(); pushView(); } }
function nextPage() { if (S.offset + S.limit < S.txnTotal) { S.offset += S.limit; S.selectedTxns.clear(); loadTransactions(); pushView(); } }

function selectTxn(idx) {
  if (!S.selectedTxns.has(idx)) S.selectedTxns.clear();
  S.selectedIdx = idx;
  S.selectedTxn = S.txns[idx];
  renderTransactions();
  if (S.selectedTxns.size > 1) {
    showDetailBatch();
  } else {
    showDetail(S.txns[idx]);
  }
  scrollSelectedIntoView();
}

function scrollSelectedIntoView() {
  const row = document.querySelector(`#txn-body tr[data-idx="${S.selectedIdx}"]`);
  if (row) row.scrollIntoView({ block: 'nearest' });
}

function handleChartElementClick(key, event, data) {
  if (event.ctrlKey || event.metaKey) {
    if (S.chartSelections.has(key)) {
      S.chartSelections.delete(key);
      delete S._chartSelectionData[key];
    } else {
      S.chartSelections.add(key);
      S._chartSelectionData[key] = data;
    }
  } else {
    S.chartSelections.clear();
    S._chartSelectionData = {};
    S.chartSelections.add(key);
    S._chartSelectionData[key] = data;
  }
  updateChartSelectionHighlights();
  showChartSelectionDetail();
}

function updateChartSelectionHighlights() {
  document.querySelectorAll('[data-chart-key]').forEach(el => {
    el.classList.toggle('chart-selected', S.chartSelections.has(el.dataset.chartKey));
  });
}

function showChartSelectionDetail() {
  if (!S.chartSelections.size) { clearDetail(); return; }
  let allTxns = [];
  const tags = [];
  for (const key of S.chartSelections) {
    const d = S._chartSelectionData[key];
    if (!d) continue;
    if (d.txns && d.txns.length) allTxns = allTxns.concat(d.txns);
    tags.push({ label: d.label || key, color: d.color || 'var(--accent)' });
  }
  if (!allTxns.length) return;
  switchDetailTab('details');
  S._chartDetailTxns = allTxns;
  const el = document.getElementById('panel-txn-details-body');
  const total = allTxns.reduce((s, t) => s + Math.abs(parseFloat(t.numeric_amount || t.amount || '0')), 0);
  let selHdr = '<div class="chart-selection-header">';
  tags.forEach(t => { selHdr += `<span class="chart-sel-tag"><span class="swatch" style="background:${t.color}"></span>${esc(t.label)}</span>`; });
  selHdr += '</div>';
  let batchHtml = '';
  if (S.editMode) {
    batchHtml = `
      <div class="chart-batch-toggle" onclick="toggleChartBatch()">
        <span class="arrow" id="chart-batch-arrow">&#9654;</span> Batch Edit
      </div>
      <div class="chart-batch-section collapsed" id="chart-batch-body">
        <div class="detail-field">
          <div class="detail-label">Category</div>
          <div style="position:relative">
            <input class="detail-edit-input" id="chart-batch-cat" placeholder="new category" autocomplete="off">
            <div id="detail-cat-ac" class="detail-cat-ac"></div>
          </div>
        </div>
        <div class="detail-actions">
          <button class="btn-detail-save" onclick="applyChartBatchEdit()">Apply to ${allTxns.length}</button>
        </div>
      </div>`;
  }
  let rows = allTxns.map((t, i) => `
    <div class="chart-detail-row" onclick="showChartDetailSingle(${i})">
      <span class="cdr-date">${esc(t.date)}</span>
      <span class="cdr-desc">${esc(t.description)}</span>
      <span class="cdr-amt">${esc(t.amount)}</span>
    </div>`).join('');
  el.innerHTML = `
    ${selHdr}
    <div class="chart-detail-header">
      <span class="count">${allTxns.length} transactions</span>
      <span class="total">${CURRENCY_SYMBOL}${total.toLocaleString(undefined,{minimumFractionDigits:2})}</span>
      <button class="chart-expand-btn" onclick="openChartTxnsInList()" title="View in transaction list">&#x2197;</button>
    </div>
    ${batchHtml}
    <div class="chart-detail-list">${rows}</div>`;
  document.getElementById('panel-txn-details-badge').textContent = allTxns.length;
  if (S.editMode) {
    const catInp = document.getElementById('chart-batch-cat');
    if (catInp) {
      catInp.addEventListener('input', detailCatInput);
      catInp.addEventListener('keydown', detailCatKeydown);
      catInp.addEventListener('blur', function() { setTimeout(closeDetailCatAc, 150); });
    }
  }
}

function clearChartSelections() {
  S.chartSelections.clear();
  S._chartSelectionData = {};
  document.querySelectorAll('[data-chart-key].chart-selected').forEach(el => el.classList.remove('chart-selected'));
}

function openChartTxnsInList() {
  const txns = S._chartDetailTxns;
  if (!txns || !txns.length) return;
  const descs = [...new Set(txns.map(t => t.description).filter(Boolean))];
  const cats = [...new Set(txns.map(t => t.category).filter(Boolean))];
  const dates = txns.map(t => t.date).filter(Boolean).sort();
  if (cats.length === 1) {
    S.category = cats[0];
    document.getElementById('category-select').value = cats[0];
  }
  if (dates.length) {
    S.dateBegin = dates[0];
    S.dateEnd = dates[dates.length - 1];
    document.getElementById('date-begin').value = dates[0];
    document.getElementById('date-end').value = dates[dates.length - 1];
  }
  if (cats.length !== 1 && descs.length <= 5) {
    S.search = descs[0] || '';
    document.getElementById('search-input').value = S.search;
  }
  switchView('transactions');
  loadTransactions();
}

function showChartDetail(txns) {
  if (!txns || !txns.length) return;
  switchDetailTab('details');
  if (txns.length === 1) {
    S.selectedTxn = txns[0];
    showDetailReadOnly(txns[0]);
    return;
  }
  S._chartDetailTxns = txns;
  const el = document.getElementById('panel-txn-details-body');
  const total = txns.reduce((s, t) => s + Math.abs(parseFloat(t.numeric_amount || t.amount || '0')), 0);
  let batchHtml = '';
  if (S.editMode) {
    batchHtml = `
      <div class="chart-batch-toggle" onclick="toggleChartBatch()">
        <span class="arrow" id="chart-batch-arrow">&#9654;</span> Batch Edit
      </div>
      <div class="chart-batch-section collapsed" id="chart-batch-body">
        <div class="detail-field">
          <div class="detail-label">Category</div>
          <div style="position:relative">
            <input class="detail-edit-input" id="chart-batch-cat" placeholder="new category" autocomplete="off">
            <div id="detail-cat-ac" class="detail-cat-ac"></div>
          </div>
        </div>
        <div class="detail-actions">
          <button class="btn-detail-save" onclick="applyChartBatchEdit()">Apply to ${txns.length}</button>
        </div>
      </div>`;
  }
  let rows = txns.map((t, i) => `
    <div class="chart-detail-row" onclick="showChartDetailSingle(${i})">
      <span class="cdr-date">${esc(t.date)}</span>
      <span class="cdr-desc">${esc(t.description)}</span>
      <span class="cdr-amt">${esc(t.amount)}</span>
    </div>`).join('');
  el.innerHTML = `
    <div class="chart-detail-header">
      <span class="count">${txns.length} transactions</span>
      <span class="total">${CURRENCY_SYMBOL}${total.toLocaleString(undefined,{minimumFractionDigits:2})}</span>
      <button class="chart-expand-btn" onclick="openChartTxnsInList()" title="View in transaction list">&#x2197;</button>
    </div>
    ${batchHtml}
    <div class="chart-detail-list">${rows}</div>`;
  document.getElementById('panel-txn-details-badge').textContent = txns.length;
  if (S.editMode) {
    const catInp = document.getElementById('chart-batch-cat');
    if (catInp) {
      catInp.addEventListener('input', detailCatInput);
      catInp.addEventListener('keydown', detailCatKeydown);
      catInp.addEventListener('blur', function() { setTimeout(closeDetailCatAc, 150); });
    }
  }
}

function showChartDetailSingle(idx) {
  const txns = S._chartDetailTxns;
  if (!txns || !txns[idx]) return;
  const txn = txns[idx];
  S.selectedTxn = txn;
  const el = document.getElementById('panel-txn-details-body');
  const backLink = `<div class="chart-detail-back" onclick="showChartDetail(S._chartDetailTxns)">&larr; Back to list</div>`;
  const catDisplay = txn.is_uncategorized
    ? '<span class="uncat">uncategorized</span>'
    : '<a class="cat-link" onclick="filterByCategory(\'' + esc(txn.category).replace(/'/g, "\\'") + '\')"> ' + esc(txn.category) + '</a>';
  let postingsHtml = txn.postings.map(p => `
    <div class="posting-row">
      <span class="posting-account">${esc(p.account)}</span>
      <span class="posting-amount">${esc(p.amount)}</span>
    </div>`).join('');
  el.innerHTML = backLink + `
    <div class="detail-field">
      <div class="detail-label">Date</div>
      <div class="detail-value">${esc(txn.date)}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Description</div>
      <div class="detail-value">${esc(txn.description)}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Amount</div>
      <div class="detail-amount">${esc(txn.amount)}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Category</div>
      <div class="detail-value">${catDisplay}</div>
    </div>
    ${txn.comment ? `<div class="detail-field"><div class="detail-label">Comment</div><div class="detail-value">${esc(txn.comment)}</div></div>` : ''}
    <div class="detail-field">
      <div class="detail-label">Postings</div>
      <div class="detail-postings">${postingsHtml}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Location</div>
      <div class="detail-value" style="font-size:11px;color:var(--fg-dim)">${esc(txn.file_path)}:${txn.line_number}</div>
    </div>`;
}

function toggleChartBatch() {
  const body = document.getElementById('chart-batch-body');
  const arrow = document.getElementById('chart-batch-arrow');
  if (!body) return;
  body.classList.toggle('collapsed');
  arrow.classList.toggle('open');
}

function applyChartBatchEdit() {
  const cat = document.getElementById('chart-batch-cat')?.value.trim();
  if (!cat) return;
  const txns = S._chartDetailTxns;
  if (!txns || !txns.length) return;
  const edits = txns.map(t => ({
    line_number: t.line_number,
    file_path: t.file_path,
    category: cat,
  }));
  fetch('/api/batch-edit', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ edits }),
  }).then(r => r.json()).then(d => {
    if (d.success) {
      S.toast('Updated ' + txns.length + ' transactions', 'success');
      fetchTransactions();
    } else {
      S.toast(d.error || 'Batch edit failed', 'error');
    }
  }).catch(() => S.toast('Batch edit failed', 'error'));
}

function showDetail(txn) {
  S.selectedTxn = txn;
  if (S.editMode && S.selectedTxns.size <= 1) {
    showDetailEditable(txn);
  } else {
    showDetailReadOnly(txn);
  }
  renderStats();
}

function showDetailReadOnly(txn) {
  const el = document.getElementById('panel-txn-details-body');
  const catDisplay = txn.is_uncategorized
    ? '<span class="uncat">uncategorized</span>'
    : '<a class="cat-link" onclick="filterByCategory(\'' + esc(txn.category).replace(/'/g, "\\'") + '\')"> ' + esc(txn.category) + '</a>';

  let postingsHtml = txn.postings.map(p => `
    <div class="posting-row">
      <span class="posting-account">${esc(p.account)}</span>
      <span class="posting-amount">${esc(p.amount)}</span>
    </div>`).join('');

  el.innerHTML = `
    <div class="detail-field">
      <div class="detail-label">Date</div>
      <div class="detail-value">${esc(txn.date)}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Description</div>
      <div class="detail-value">${esc(txn.description)}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Amount</div>
      <div class="detail-amount">${esc(txn.amount)}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Category</div>
      <div class="detail-value">${catDisplay}</div>
    </div>
    ${txn.comment ? `<div class="detail-field"><div class="detail-label">Comment</div><div class="detail-value">${esc(txn.comment)}</div></div>` : ''}
    <div class="detail-field">
      <div class="detail-label">Postings</div>
      <div class="detail-postings">${postingsHtml}</div>
    </div>
    <div class="detail-field">
      <div class="detail-label">Location</div>
      <div class="detail-value" style="font-size:11px;color:var(--fg-dim)">${esc(txn.file_path)}:${txn.line_number}</div>
    </div>
  `;
}

function showDetailEditable(txn) {
  const el = document.getElementById('panel-txn-details-body');
  const catVal = txn.is_uncategorized ? 'expenses:uncategorized' : txn.category;
  el.innerHTML = `
    <div class="detail-field">
      <div class="detail-label">Date</div>
      <input class="detail-edit-input" id="detail-date" value="${esc(txn.date)}" data-orig="${esc(txn.date)}">
    </div>
    <div class="detail-field">
      <div class="detail-label">Description</div>
      <input class="detail-edit-input" id="detail-desc" value="${esc(txn.description)}" data-orig="${esc(txn.description)}">
    </div>
    <div class="detail-field">
      <div class="detail-label">Amount</div>
      <input class="detail-edit-input edit-amount" id="detail-amount" value="${esc(txn.amount)}" data-orig="${esc(txn.amount)}">
    </div>
    <div class="detail-field">
      <div class="detail-label">Category</div>
      <div style="position:relative">
        <input class="detail-edit-input" id="detail-cat" value="${esc(catVal)}" data-orig="${esc(catVal)}" autocomplete="off">
        <div id="detail-cat-ac" class="detail-cat-ac"></div>
      </div>
    </div>
    <div class="detail-actions">
      <button class="btn-detail-save" onclick="saveDetailEdit()">Save</button>
      <button class="btn-detail-cancel" onclick="showDetailReadOnly(S.selectedTxn)">Cancel</button>
    </div>
    <div class="detail-field">
      <div class="detail-label">Location</div>
      <div class="detail-value" style="font-size:11px;color:var(--fg-dim)">${esc(txn.file_path)}:${txn.line_number}</div>
    </div>
  `;
  const catInp = document.getElementById('detail-cat');
  if (catInp) {
    catInp.addEventListener('input', detailCatInput);
    catInp.addEventListener('keydown', detailCatKeydown);
    catInp.addEventListener('blur', function() { setTimeout(closeDetailCatAc, 150); });
  }
  const allInputs = el.querySelectorAll('.detail-edit-input');
  allInputs.forEach(inp => {
    inp.addEventListener('keydown', function(e) {
      if (e.key === 'Enter') { e.preventDefault(); saveDetailEdit(); }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); showDetailReadOnly(S.selectedTxn); }
    });
  });
}

function showDetailBatch() {
  const el = document.getElementById('panel-bulk-edit-body');
  const n = S.selectedTxns.size;
  el.innerHTML = `
    <div class="batch-count">${n} transactions selected</div>
    <div class="batch-hint">Fill in fields to change. Empty fields are left unchanged.</div>
    <div class="detail-field">
      <div class="detail-label">Date</div>
      <input class="detail-edit-input" id="batch-date" placeholder="unchanged">
    </div>
    <div class="detail-field">
      <div class="detail-label">Description</div>
      <input class="detail-edit-input" id="batch-desc" placeholder="unchanged">
    </div>
    <div class="detail-field">
      <div class="detail-label">Amount</div>
      <input class="detail-edit-input edit-amount" id="batch-amount" placeholder="unchanged">
    </div>
    <div class="detail-field">
      <div class="detail-label">Category</div>
      <div style="position:relative">
        <input class="detail-edit-input" id="batch-cat" placeholder="unchanged" autocomplete="off">
        <div id="detail-cat-ac" class="detail-cat-ac"></div>
      </div>
    </div>
    <div class="detail-actions">
      <button class="btn-detail-save" onclick="saveBatchEdit()">Apply to ${n} transactions</button>
      <button class="btn-detail-cancel" onclick="clearSelections()">Cancel</button>
    </div>
  `;
  const bulkPanel = document.getElementById('panel-bulk-edit');
  if (bulkPanel) { bulkPanel.classList.remove('hidden'); bulkPanel.classList.add('expanded'); }
  document.getElementById('panel-bulk-edit-badge').textContent = n;
  const catInp = document.getElementById('batch-cat');
  if (catInp) {
    catInp.addEventListener('input', detailCatInput);
    catInp.addEventListener('keydown', detailCatKeydown);
    catInp.addEventListener('blur', function() { setTimeout(closeDetailCatAc, 150); });
  }
  renderMiniTxnList();
}

function toggleSelectTxn(idx, event) {
  if (event && event.shiftKey && S.selectedIdx >= 0) {
    const from = Math.min(S.selectedIdx, idx);
    const to = Math.max(S.selectedIdx, idx);
    for (let i = from; i <= to; i++) S.selectedTxns.add(i);
  } else {
    if (S.selectedTxns.has(idx)) S.selectedTxns.delete(idx);
    else S.selectedTxns.add(idx);
  }
  S.selectedIdx = idx;
  S.selectedTxn = S.txns[idx];
  renderTransactions();
  if (S.selectedTxns.size > 1) { showDetailBatch(); renderMiniTxnList(); }
  else if (S.selectedTxns.size === 1) showDetail(S.txns[S.selectedTxns.values().next().value]);
  else clearDetail();
}

function clearSelections() {
  S.selectedTxns.clear();
  renderTransactions();
  const bulkPanel = document.getElementById('panel-bulk-edit');
  if (bulkPanel && !S.editMode) bulkPanel.classList.add('hidden');
  document.getElementById('panel-bulk-edit-body').innerHTML = '';
  const bulkBadge = document.getElementById('panel-bulk-edit-badge');
  if (bulkBadge) bulkBadge.textContent = '';
  if (S.selectedTxn) showDetail(S.selectedTxn);
  else clearDetail();
}

function saveDetailEdit() {
  if (!S.selectedTxn) return;
  const txn = S.selectedTxn;
  const payload = { line_number: txn.line_number, file_path: txn.file_path };
  const dateVal = document.getElementById('detail-date')?.value.trim();
  const descVal = document.getElementById('detail-desc')?.value.trim();
  const amtVal = document.getElementById('detail-amount')?.value.trim();
  const catVal = document.getElementById('detail-cat')?.value.trim();
  if (dateVal && dateVal !== txn.date) payload.date = dateVal;
  if (descVal && descVal !== txn.description) payload.description = descVal;
  if (amtVal && amtVal !== txn.amount) payload.amount = amtVal;
  const origCat = txn.is_uncategorized ? 'expenses:uncategorized' : txn.category;
  if (catVal && catVal !== origCat) payload.account = catVal;
  if (Object.keys(payload).length <= 2) { showToast('No changes to save'); return; }
  fetch('/api/update_transaction', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  })
  .then(r => r.json())
  .then(d => {
    if (d.ok) {
      showToast('Transaction updated');
      loadTransactions();
      loadStats();
    } else {
      showToast('Error: ' + (d.error || 'Update failed'), true);
    }
  })
  .catch(err => showToast('Error: ' + err.message, true));
}

function saveBatchEdit() {
  const dateVal = document.getElementById('batch-date')?.value.trim();
  const descVal = document.getElementById('batch-desc')?.value.trim();
  const amtVal = document.getElementById('batch-amount')?.value.trim();
  const catVal = document.getElementById('batch-cat')?.value.trim();
  if (!dateVal && !descVal && !amtVal && !catVal) { showToast('No changes to apply'); return; }
  const transactions = [];
  for (const idx of S.selectedTxns) {
    const txn = S.txns[idx];
    if (!txn) continue;
    const item = { line_number: txn.line_number, file_path: txn.file_path };
    if (dateVal) item.date = dateVal;
    if (descVal) item.description = descVal;
    if (amtVal) item.amount = amtVal;
    if (catVal) item.account = catVal;
    transactions.push(item);
  }
  fetch('/api/batch_update', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ transactions }),
  })
  .then(r => r.json())
  .then(d => {
    if (d.ok) {
      showToast(`Updated ${d.count || transactions.length} transactions`);
      S.selectedTxns.clear();
      loadTransactions();
      loadAccounts();
      loadStats();
    } else {
      showToast('Error: ' + (d.error || 'Batch update failed'), true);
    }
  })
  .catch(err => showToast('Error: ' + err.message, true));
}

let _detailAcIdx = -1;
function detailCatInput(e) {
  const q = e.target.value.toLowerCase();
  const ac = document.getElementById('detail-cat-ac');
  if (!q || q.length < 2) { ac.style.display = 'none'; return; }
  const matches = S.accounts.filter(a => a.toLowerCase().includes(q)).slice(0, 15);
  if (!matches.length) { ac.style.display = 'none'; return; }
  _detailAcIdx = -1;
  ac.innerHTML = matches.map((m, i) =>
    `<div class="detail-cat-ac-item" data-idx="${i}" onmousedown="event.preventDefault();detailPickCat('${esc(m)}')">${esc(m)}</div>`
  ).join('');
  ac.style.display = 'block';
}

function detailCatKeydown(e) {
  const ac = document.getElementById('detail-cat-ac');
  if (ac.style.display === 'none' || ac.style.display === '') return;
  const items = ac.querySelectorAll('.detail-cat-ac-item');
  if (e.key === 'ArrowDown') { e.preventDefault(); _detailAcIdx = Math.min(_detailAcIdx + 1, items.length - 1); _updateDetailAcHL(items); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); _detailAcIdx = Math.max(_detailAcIdx - 1, 0); _updateDetailAcHL(items); }
  else if (e.key === 'Enter' && _detailAcIdx >= 0) { e.preventDefault(); e.stopPropagation(); detailPickCat(items[_detailAcIdx].textContent); }
  else if (e.key === 'Escape') { e.stopPropagation(); closeDetailCatAc(); }
  else if (e.key === 'Tab' && _detailAcIdx >= 0) { e.preventDefault(); detailPickCat(items[_detailAcIdx].textContent); }
}

function _updateDetailAcHL(items) {
  items.forEach((el, i) => el.classList.toggle('active', i === _detailAcIdx));
}

function detailPickCat(val) {
  const inp = document.getElementById('detail-cat') || document.getElementById('batch-cat');
  if (inp) inp.value = val;
  closeDetailCatAc();
}

function closeDetailCatAc() {
  const ac = document.getElementById('detail-cat-ac');
  if (ac) ac.style.display = 'none';
  _detailAcIdx = -1;
}

function togglePeriodDropdown() {
  const dd = document.getElementById('tp-period-select');
  const isOpen = dd.classList.contains('open');
  if (isOpen) { dd.classList.remove('open'); return; }
  dd.innerHTML = PERIODS.map(p =>
    `<div class="tp-period-option${p === S.timePeriod ? ' active' : ''}" onclick="pickPeriod('${p}')">${p}</div>`
  ).join('');
  dd.classList.add('open');
  setTimeout(() => {
    document.addEventListener('click', _closePeriodDD, { once: true });
  }, 0);
}

function _closePeriodDD() {
  document.getElementById('tp-period-select').classList.remove('open');
}

function pickPeriod(period) {
  S.timePeriod = period;
  S.timePeriodOffset = 0;
  document.getElementById('tp-period-select').classList.remove('open');
  if (period === 'all') {
    S.dateBegin = ''; S.dateEnd = '';
    updateTimePeriodDisplay();
    S.offset = 0;
    if (S.view === 'transactions') { loadTransactions(); loadAccounts(); loadStats(); }
    else if (S.view === 'dashboards') {
      if (S._tempChartType) quickChart(S._tempChartType);
      else loadDashboards();
    }
    else if (S.view === 'calendar') { loadCalendar(); }
    pushView();
  } else {
    applyTimePeriod();
  }
}

function startCategoryRename(fullPath, event) {
  if (event) event.stopPropagation();
  const el = event.target.closest('.acct-item');
  if (!el) return;
  const nameSpan = el.querySelector('.acct-name');
  const oldHTML = nameSpan.innerHTML;
  el.onclick = null;
  nameSpan.innerHTML = `<div style="position:relative;display:inline-block;width:100%"><input class="rename-input" id="rename-input" value="${esc(fullPath)}" autocomplete="off"><div id="rename-ac" class="rename-ac"></div></div>`;
  const inp = document.getElementById('rename-input');
  inp.focus();
  inp.select();
  inp.addEventListener('input', renameCatInput);
  inp.addEventListener('keydown', function(e) {
    if (e.key === 'Enter') { e.preventDefault(); saveCategoryRename(fullPath); }
    if (e.key === 'Escape') { e.preventDefault(); renderAccountTree(); }
  });
  inp.addEventListener('keydown', renameCatKeydown);
  inp.addEventListener('blur', function() {
    setTimeout(() => { if (document.getElementById('rename-input')) renderAccountTree(); }, 200);
  });
}

function saveCategoryRename(oldName) {
  const inp = document.getElementById('rename-input');
  if (!inp) return;
  const newName = inp.value.trim();
  if (!newName || newName === oldName) { renderAccountTree(); return; }
  fetch('/api/rename_category', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ old_name: oldName, new_name: newName }),
  })
  .then(r => r.json())
  .then(d => {
    if (d.ok) {
      showToast(`Renamed ${d.count || 0} transactions`);
      if (S.category === oldName) S.category = newName;
      loadTransactions();
      loadAccounts();
      loadStats();
    } else {
      showToast('Error: ' + (d.error || 'Rename failed'), true);
    }
  })
  .catch(err => showToast('Error: ' + err.message, true));
}

let _renameAcIdx = -1;
function renameCatInput(e) {
  const q = e.target.value.toLowerCase();
  const ac = document.getElementById('rename-ac');
  if (!q || q.length < 2) { ac.style.display = 'none'; return; }
  const matches = S.accounts.filter(a => a.toLowerCase().includes(q)).slice(0, 15);
  if (!matches.length) { ac.style.display = 'none'; return; }
  _renameAcIdx = -1;
  ac.innerHTML = matches.map((m, i) =>
    `<div class="rename-ac-item" data-idx="${i}" onmousedown="event.preventDefault();renamePickCat('${esc(m)}')">${esc(m)}</div>`
  ).join('');
  ac.style.display = 'block';
}

function renameCatKeydown(e) {
  const ac = document.getElementById('rename-ac');
  if (!ac || ac.style.display === 'none' || ac.style.display === '') return;
  const items = ac.querySelectorAll('.rename-ac-item');
  if (e.key === 'ArrowDown') { e.preventDefault(); _renameAcIdx = Math.min(_renameAcIdx + 1, items.length - 1); _updateRenameAcHL(items); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); _renameAcIdx = Math.max(_renameAcIdx - 1, 0); _updateRenameAcHL(items); }
  else if (e.key === 'Enter' && _renameAcIdx >= 0) { e.preventDefault(); e.stopPropagation(); renamePickCat(items[_renameAcIdx].textContent); }
  else if (e.key === 'Escape') { e.stopPropagation(); closeRenameCatAc(); }
  else if (e.key === 'Tab' && _renameAcIdx >= 0) { e.preventDefault(); renamePickCat(items[_renameAcIdx].textContent); }
}

function _updateRenameAcHL(items) {
  items.forEach((el, i) => el.classList.toggle('active', i === _renameAcIdx));
}

function renamePickCat(val) {
  const inp = document.getElementById('rename-input');
  if (inp) inp.value = val;
  closeRenameCatAc();
}

function closeRenameCatAc() {
  const ac = document.getElementById('rename-ac');
  if (ac) ac.style.display = 'none';
  _renameAcIdx = -1;
}

function clearDetail() {
  document.getElementById('panel-txn-details-body').innerHTML = '<div class="detail-empty">Select a transaction</div>';
  const txnBadge = document.getElementById('panel-txn-details-badge');
  if (txnBadge) txnBadge.textContent = '';
  const bulkPanel = document.getElementById('panel-bulk-edit');
  if (bulkPanel && !S.editMode) bulkPanel.classList.add('hidden');
  document.getElementById('panel-bulk-edit-body').innerHTML = '';
  const bulkBadge = document.getElementById('panel-bulk-edit-badge');
  if (bulkBadge) bulkBadge.textContent = '';
}

/* ── Edit Mode & Inline Editing ────────────────────────── */
function toggleEditMode() {
  S.editMode = !S.editMode;
  const btn = document.getElementById('edit-mode-btn');
  btn.textContent = S.editMode ? 'Editing..' : 'Read-Only';
  btn.classList.toggle('active', S.editMode);
  document.body.classList.toggle('edit-mode', S.editMode);
  const bulkPanel = document.getElementById('panel-bulk-edit');
  if (!S.editMode) {
    cancelEdit(); S.selectedTxns.clear();
    if (bulkPanel) bulkPanel.classList.add('hidden');
    document.getElementById('panel-bulk-edit-body').innerHTML = '';
    const bulkBadge = document.getElementById('panel-bulk-edit-badge');
    if (bulkBadge) bulkBadge.textContent = '';
  } else {
    if (bulkPanel) bulkPanel.classList.remove('hidden');
  }
  renderTransactions();
  if (S.selectedTxn) showDetail(S.selectedTxn);
}

function startEdit(idx) {
  if (!S.editMode) return;
  if (S.editingIdx === idx) return;
  cancelEdit();
  S.editingIdx = idx;
  const txn = S.txns[idx];
  const row = document.querySelector(`tr[data-idx="${idx}"]`);
  if (!row) return;
  row.classList.add('editing');
  const cells = row.querySelectorAll('td');
  cells[0].innerHTML = `<input class="edit-input edit-date" value="${esc(txn.date)}" data-field="date">`;
  cells[1].innerHTML = `<input class="edit-input" value="${esc(txn.description)}" data-field="description">`;
  cells[2].innerHTML = `<input class="edit-input edit-amount" value="${esc(txn.amount)}" data-field="amount">`;
  const catVal = txn.is_uncategorized ? 'expenses:uncategorized' : txn.category;
  cells[3].innerHTML = `<div style="position:relative"><input class="edit-input" value="${esc(catVal)}" data-field="account" id="edit-cat-input" autocomplete="off"><div id="cat-ac" class="cat-autocomplete" style="display:none"></div></div>`;
  cells[4].innerHTML = `<div class="edit-actions"><button class="btn-save" onclick="event.stopPropagation();saveEdit()" title="Save">&#10003;</button><button class="btn-cancel" onclick="event.stopPropagation();cancelEdit()" title="Cancel">&#10007;</button></div>`;
  const dateInput = cells[0].querySelector('input');
  if (dateInput) dateInput.focus();
  const catInput = document.getElementById('edit-cat-input');
  if (catInput) {
    catInput.addEventListener('input', onCatInput);
    catInput.addEventListener('keydown', onCatKeydown);
    catInput.addEventListener('blur', function() { setTimeout(closeCatAc, 150); });
  }
  row.onclick = null;
}

function saveEdit() {
  if (S.editingIdx < 0) return;
  const txn = S.txns[S.editingIdx];
  const row = document.querySelector(`tr[data-idx="${S.editingIdx}"]`);
  if (!row) return;
  const inputs = row.querySelectorAll('.edit-input');
  const vals = {};
  inputs.forEach(inp => { vals[inp.dataset.field] = inp.value.trim(); });
  const payload = { line_number: txn.line_number, file_path: txn.file_path };
  if (vals.date && vals.date !== txn.date) payload.date = vals.date;
  if (vals.description && vals.description !== txn.description) payload.description = vals.description;
  if (vals.amount && vals.amount !== txn.amount) payload.amount = vals.amount;
  const origCat = txn.is_uncategorized ? 'expenses:uncategorized' : txn.category;
  if (vals.account && vals.account !== origCat) payload.account = vals.account;
  if (Object.keys(payload).length <= 2) { cancelEdit(); return; }
  fetch('/api/update_transaction', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  })
  .then(r => r.json())
  .then(d => {
    if (d.ok) {
      S.editingIdx = -1;
      showToast('Transaction updated');
      loadTransactions();
      loadStats();
    } else {
      showToast('Error: ' + (d.error || 'Update failed'), true);
    }
  })
  .catch(err => showToast('Error: ' + err.message, true));
}

function cancelEdit() {
  if (S.editingIdx < 0) return;
  S.editingIdx = -1;
  closeCatAc();
  renderTransactions();
}

let _acIdx = -1;
function onCatInput(e) {
  const q = e.target.value.toLowerCase();
  const ac = document.getElementById('cat-ac');
  if (!q || q.length < 2) { ac.style.display = 'none'; return; }
  const matches = S.accounts.filter(a => a.toLowerCase().includes(q)).slice(0, 15);
  if (!matches.length) { ac.style.display = 'none'; return; }
  _acIdx = -1;
  ac.innerHTML = matches.map((m, i) =>
    `<div class="cat-autocomplete-item" data-idx="${i}" onmousedown="event.preventDefault();pickCat('${esc(m)}')">${esc(m)}</div>`
  ).join('');
  ac.style.display = 'block';
}

function onCatKeydown(e) {
  const ac = document.getElementById('cat-ac');
  if (ac.style.display === 'none') return;
  const items = ac.querySelectorAll('.cat-autocomplete-item');
  if (e.key === 'ArrowDown') { e.preventDefault(); _acIdx = Math.min(_acIdx + 1, items.length - 1); updateAcHighlight(items); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); _acIdx = Math.max(_acIdx - 1, 0); updateAcHighlight(items); }
  else if (e.key === 'Enter' && _acIdx >= 0) { e.preventDefault(); e.stopPropagation(); pickCat(items[_acIdx].textContent); }
  else if (e.key === 'Escape') { e.stopPropagation(); closeCatAc(); }
  else if (e.key === 'Tab' && _acIdx >= 0) { e.preventDefault(); pickCat(items[_acIdx].textContent); }
}

function updateAcHighlight(items) {
  items.forEach((el, i) => el.classList.toggle('active', i === _acIdx));
}

function pickCat(val) {
  const inp = document.getElementById('edit-cat-input');
  if (inp) inp.value = val;
  closeCatAc();
}

function closeCatAc() {
  const ac = document.getElementById('cat-ac');
  if (ac) ac.style.display = 'none';
  _acIdx = -1;
}

/* ── Sorting ───────────────────────────────────────────── */
function setSort(field) {
  if (S.sort === field) {
    S.sortDir = S.sortDir === 'desc' ? 'asc' : 'desc';
  } else {
    S.sort = field;
    S.sortDir = field === 'amount' ? 'desc' : (field === 'date' ? 'desc' : 'asc');
  }
  S.offset = 0;
  updateSortButtons();
  loadTransactions();
  pushView();
}

function updateSortButtons() {
  const arrow = S.sortDir === 'desc' ? ' ▼' : ' ▲';
  const colMap = {date:'col-date', amount:'col-amount', description:'col-desc', category:'col-category'};
  Object.entries(colMap).forEach(([field, cls]) => {
    const th = document.querySelector(`#txn-table thead th.${cls}`);
    if (!th) return;
    const ind = th.querySelector('.sort-indicator');
    if (S.sort === field) {
      if (!ind) {
        const sp = document.createElement('span');
        sp.className = 'sort-indicator';
        sp.textContent = arrow;
        th.appendChild(sp);
      } else {
        ind.textContent = arrow;
      }
    } else {
      if (ind) ind.remove();
    }
  });
}

/* ── Account Sidebar ───────────────────────────────────── */
async function loadAccounts() {
  try {
    const data = await api('/api/accounts');
    S.accounts = data.accounts;
    S.tree = data.tree;
    if (!S._categoriesInitialized) {
      expandAllCategories(S.tree);
      S._categoriesInitialized = true;
    }
    renderAccountTree();
  } catch (e) {
    console.error('Failed to load accounts:', e);
  }
}

function expandAllCategories(node) {
  if (!node || !node.children) return;
  for (const [, child] of Object.entries(node.children)) {
    if (child.full_path) S.expandedCategories.add(child.full_path);
    expandAllCategories(child);
  }
}

function updateFilterTags() {
  const el = document.getElementById('filter-tags');
  if (!el) return;
  let html = '';
  if (S.category) {
    html += `<span class="filter-pill" data-filter="category">${esc(S.category)} <span class="pill-close" onclick="event.stopPropagation();clearFilterPill('category')">&times;</span></span>`;
  }
  if (S.search) {
    html += `<span class="filter-pill" data-filter="search">search: ${esc(S.search)} <span class="pill-close" onclick="event.stopPropagation();clearFilterPill('search')">&times;</span></span>`;
  }
  if (S.dateBegin) {
    const label = S.dateEnd && S.dateEnd !== S.dateBegin ? S.dateBegin + '..' + S.dateEnd : S.dateBegin;
    html += `<span class="filter-pill" data-filter="date">${esc(label)} <span class="pill-close" onclick="event.stopPropagation();clearFilterPill('date')">&times;</span></span>`;
  }
  el.innerHTML = html;
}

function clearFilterPill(type) {
  if (type === 'category') { S.category = ''; renderAccountTree(); }
  else if (type === 'search') { S.search = ''; document.getElementById('search-box').value = ''; }
  else if (type === 'date') { S.dateBegin = ''; S.dateEnd = ''; }
  S.offset = 0;
  updateFilterTags();
  refreshCurrentView();
  pushView();
}

function toggleTreeLock() {
  S.categoryTreeLocked = !S.categoryTreeLocked;
  const btn = document.getElementById('btn-tree-lock');
  if (btn) {
    btn.classList.toggle('active', S.categoryTreeLocked);
    btn.innerHTML = S.categoryTreeLocked ? '&#x1F513;' : '&#x1F512;';
  }
}

function expandAllTree() {
  if (!S.tree) return;
  expandAllCategories(S.tree);
  renderAccountTree();
}

function collapseOneLevel() {
  if (!S.expandedCategories.size) return;
  let maxDepth = 0;
  for (const p of S.expandedCategories) {
    const d = p.split(':').length;
    if (d > maxDepth) maxDepth = d;
  }
  const toRemove = [];
  for (const p of S.expandedCategories) {
    if (p.split(':').length === maxDepth) toRemove.push(p);
  }
  toRemove.forEach(p => S.expandedCategories.delete(p));
  renderAccountTree();
}

function renderAccountTree() {
  if (S.categoryTreeLocked) return;
  const el = document.getElementById('account-list');
  const filter = document.getElementById('acct-search').value.toLowerCase();

  if (!S.tree || !S.tree.children) {
    el.innerHTML = '<div class="detail-empty">No accounts</div>';
    return;
  }

  function hasFilteredDescendant(node) {
    if (!S.filteredCategoryPaths) return true;
    if (S.filteredCategoryPaths.has(node.full_path)) return true;
    const children = node.children || {};
    for (const key of Object.keys(children)) {
      if (hasFilteredDescendant(children[key])) return true;
    }
    return false;
  }

  function getFilteredCount(node) {
    if (!S._filteredCategoryCounts) return node.transaction_count;
    return S._filteredCategoryCounts[node.full_path] || 0;
  }

  function renderNode(node, depth) {
    let html = '';
    const children = Object.entries(node.children || {}).sort(([a], [b]) => a.localeCompare(b));
    for (const [name, child] of children) {
      if (S.filteredCategoryPaths && !hasFilteredDescendant(child)) continue;
      if (filter && !child.full_path.toLowerCase().includes(filter) && !name.toLowerCase().includes(filter)) {
        const subHtml = renderNode(child, depth + 1);
        if (subHtml) html += subHtml;
        continue;
      }
      const indent = depth * 14;
      const isActive = S.category === child.full_path;
      const hasKids = Object.keys(child.children || {}).length > 0;
      const isExpanded = S.expandedCategories.has(child.full_path);
      const toggleCls = hasKids ? (isExpanded ? 'tree-toggle expanded' : 'tree-toggle') : 'tree-toggle leaf';
      const toggleHtml = `<span class="${toggleCls}" onclick="event.stopPropagation();toggleCategoryExpand('${esc(child.full_path)}')">&#9654;</span>`;
      const count = getFilteredCount(child);
      html += `<div class="acct-item${isActive ? ' active' : ''}" onclick="filterByCategory('${esc(child.full_path)}')" style="padding-left:${14 + indent}px">
        ${toggleHtml}<span class="acct-name">${esc(name)}</span>
        ${S.editMode ? `<span class="rename-btn" onclick="startCategoryRename('${esc(child.full_path)}', event)" title="Rename category">&#9998;</span>` : ''}
        <span class="acct-count">${count || ''}</span>
      </div>`;
      if (hasKids) {
        const childHtml = renderNode(child, depth + 1);
        html += `<div class="acct-children${isExpanded ? '' : ' collapsed'}">${childHtml}</div>`;
      }
    }
    return html;
  }

  const allActive = S.category === '';
  const totalCount = S._filteredCategoryCounts ? (S.txnTotal || S.tree.transaction_count || '') : (S.tree.transaction_count || '');
  let html = `<div class="acct-item${allActive ? ' active' : ''}" onclick="filterByCategory('')">
    <span class="acct-name">All Transactions</span>
    <span class="acct-count">${totalCount}</span>
  </div>`;
  html += renderNode(S.tree, 0);
  el.innerHTML = html;
}

function toggleCategoryExpand(fullPath) {
  if (S.expandedCategories.has(fullPath)) {
    S.expandedCategories.delete(fullPath);
  } else {
    S.expandedCategories.add(fullPath);
  }
  renderAccountTree();
}

function computeFilteredCategories() {
  if (!S.txns || !S.txns.length) { S.filteredCategoryPaths = null; S._filteredCategoryCounts = null; return; }
  const hasFilters = S.search || S.category || S.dateBegin || S.dateEnd || (S.timePeriod && S.timePeriod !== 'all');
  if (!hasFilters) { S.filteredCategoryPaths = null; S._filteredCategoryCounts = null; return; }
  const paths = new Set();
  const counts = {};
  for (const txn of S.txns) {
    const cat = txn.is_uncategorized ? 'expenses:uncategorized' : txn.category;
    if (!cat) continue;
    paths.add(cat);
    counts[cat] = (counts[cat] || 0) + 1;
    const parts = cat.split(':');
    for (let i = 1; i < parts.length; i++) {
      const ancestor = parts.slice(0, i).join(':');
      paths.add(ancestor);
      counts[ancestor] = (counts[ancestor] || 0) + 1;
    }
  }
  S.filteredCategoryPaths = paths;
  S._filteredCategoryCounts = counts;
}

function filterByCategory(cat) {
  S.category = cat;
  S.offset = 0;
  renderAccountTree();
  refreshCurrentView();
  pushView();
  updateFilterTags();
}

function clearCategoryFilter() {
  S.dateBegin = ''; S.dateEnd = '';
  filterByCategory('');
}

function refreshCurrentView() {
  if (S.view === 'transactions') { loadTransactions(); loadStats(); }
  else if (S.view === 'dashboards') {
    if (S._tempChartType) quickChart(S._tempChartType);
    else loadDashboards();
  }
  else if (S.view === 'budget') { loadBudget(); }
  else if (S.view === 'calendar') { loadCalendar(); }
}

function resetAllFilters() {
  S.timePeriod = 'month';
  S.timePeriodOffset = 0;
  S.search = '';
  S.category = '';
  S.offset = 0;
  document.getElementById('search-box').value = '';
  updateFilterTags();
  applyTimePeriod();
  renderAccountTree();
}

/* ── Detail Panel Helpers ──────────────────────────────── */
function toggleDetailPanel(panelId) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  panel.classList.toggle('expanded');
  const key = panelId.replace('panel-', '').replace(/-([a-z])/g, (_, c) => c.toUpperCase());
  S.detailPanels[key] = panel.classList.contains('expanded');
}

/* ── Detail Panel Resize ─────────────────────────────── */
(function initDetailResize() {
  const handle = document.getElementById('detail-resize-handle');
  if (!handle) return;
  let dragging = false, startX = 0, startW = 0;
  handle.addEventListener('mousedown', function(e) {
    e.preventDefault();
    dragging = true;
    startX = e.clientX;
    const detail = document.getElementById('detail');
    startW = detail.getBoundingClientRect().width;
    handle.classList.add('dragging');
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
  });
  document.addEventListener('mousemove', function(e) {
    if (!dragging) return;
    const sidebar = document.getElementById('sidebar');
    const sidebarW = sidebar ? sidebar.getBoundingClientRect().width : 180;
    const minContent = 200;
    const maxW = window.innerWidth - sidebarW - minContent;
    const newW = Math.max(180, Math.min(maxW, startW + (startX - e.clientX)));
    S.detailWidth = newW;
    const detail = document.getElementById('detail');
    detail.classList.toggle('narrow', newW < 300);
    document.getElementById('main').style.gridTemplateColumns =
      `clamp(180px, 18vw, 260px) 1fr ${newW}px`;
  });
  document.addEventListener('mouseup', function() {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove('dragging');
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
  });
})();

function renderMiniTxnList() {
  const el = document.getElementById('panel-txn-details-body');
  if (!el) return;
  const idxs = Array.from(S.selectedTxns).sort((a, b) => a - b);
  if (!idxs.length) { el.innerHTML = '<div class="detail-empty">No transactions selected</div>'; return; }
  const badge = document.getElementById('panel-txn-details-badge');
  if (badge) badge.textContent = idxs.length;
  const allSelected = idxs.length === S.txns.length;
  let html = '<div class="mini-txn-list">';
  html += '<div class="mini-txn-header">';
  html += `<label style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:0.82rem;color:var(--fg-dim)"><input type="checkbox" ${allSelected ? 'checked' : ''} onchange="miniTxnToggleAll(this.checked)"> ${idxs.length} selected</label>`;
  html += '</div>';
  idxs.forEach(idx => {
    const txn = S.txns[idx];
    if (!txn) return;
    const amt = parseFloat((txn.amount || '0').replace(/[$,]/g, '')) || 0;
    const color = amt < 0 ? 'var(--red)' : 'var(--green)';
    const fmtVal = CURRENCY_SYMBOL + Math.abs(amt).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
    html += `<div class="mini-txn-row" onclick="selectTxn(${idx})">`;
    html += `<input type="checkbox" checked onchange="event.stopPropagation();miniTxnToggle(${idx}, this.checked)" onclick="event.stopPropagation()">`;
    html += `<span class="mini-txn-date">${esc(txn.date || '')}</span>`;
    html += `<span class="mini-txn-desc">${esc((txn.description || '').substring(0, 35))}</span>`;
    html += `<span class="mini-txn-amt" style="color:${color}">${fmtVal}</span>`;
    html += '</div>';
  });
  html += '</div>';
  el.innerHTML = html;
}

function miniTxnToggle(idx, checked) {
  if (checked) S.selectedTxns.add(idx);
  else S.selectedTxns.delete(idx);
  renderTransactions();
  if (S.selectedTxns.size > 1) { showDetailBatch(); renderMiniTxnList(); }
  else if (S.selectedTxns.size === 1) showDetail(S.txns[S.selectedTxns.values().next().value]);
  else clearDetail();
}

function miniTxnToggleAll(checked) {
  if (checked) {
    S.txns.forEach((_, i) => S.selectedTxns.add(i));
  } else {
    S.selectedTxns.clear();
  }
  renderTransactions();
  if (S.selectedTxns.size > 1) { showDetailBatch(); renderMiniTxnList(); }
  else clearDetail();
}

/* ── Stats ─────────────────────────────────────────────── */
async function loadStats() {
  try {
    if (S._chartDetailTxns && S._chartDetailTxns.length > 0) {
      const txns = S._chartDetailTxns;
      const amounts = txns.map(t => Math.abs(parseFloat(t.numeric_amount || t.amount || '0')));
      const total = amounts.reduce((s, a) => s + a, 0);
      const avg = total / amounts.length;
      const largest = Math.max(...amounts);
      const smallest = Math.min(...amounts);
      const variance = amounts.reduce((s, a) => s + (a - avg) ** 2, 0) / amounts.length;
      const stddev = Math.sqrt(variance);
      const catMap = {};
      txns.forEach(t => {
        const cat = t.category || 'uncategorized';
        catMap[cat] = (catMap[cat] || 0) + Math.abs(parseFloat(t.numeric_amount || t.amount || '0'));
      });
      const top = Object.entries(catMap).sort((a, b) => b[1] - a[1]).slice(0, 10);
      const dates = txns.map(t => t.date).filter(Boolean).sort();
      S.stats = {
        count: txns.length,
        amounts: { total, average: avg, largest, smallest, stddev, stddev_pct: avg ? (stddev / avg) * 100 : 0 },
        categories: { top, count: Object.keys(catMap).length },
        dates: { earliest: dates[0] || '', latest: dates[dates.length - 1] || '' },
      };
      renderStats();
      return;
    }
    const data = await api('/api/stats', {
      search: S.search, category: S.category,
      date_begin: S.dateBegin, date_end: S.dateEnd,
    });
    S.stats = data;
    renderStats();
  } catch (e) {
    console.error('Failed to load stats:', e);
  }
}

function renderStats() {
  const el = document.getElementById('panel-stats-body');
  if (!el) return;
  const tabBtn = document.querySelector('[data-detail-tab="stats"]');
  if (!S.stats || !S.stats.count) {
    el.innerHTML = '<div class="detail-empty">No statistics available</div>';
    if (tabBtn) tabBtn.title = 'Statistics';
    return;
  }
  if (tabBtn) tabBtn.title = 'Statistics (' + S.stats.count + ' transactions)';

  const a = S.stats.amounts || {};
  const c = S.stats.categories || {};
  const d = S.stats.dates || {};
  let html = '';

  html += '<div class="stats-section" style="margin-top:0;padding-top:0;border-top:none">';
  html += '<h4>Summary (' + S.stats.count + ' transactions)</h4>';
  html += '<div class="stat-row"><span class="stat-label">Total</span><span class="stat-value">' + fmtAmt(a.total) + '</span></div>';
  html += '<div class="stat-row"><span class="stat-label">Average</span><span class="stat-value">' + fmtAmt(a.average) + '</span></div>';
  html += '<div class="stat-row"><span class="stat-label">Largest</span><span class="stat-value">' + fmtAmt(a.largest) + '</span></div>';
  html += '<div class="stat-row"><span class="stat-label">Smallest</span><span class="stat-value">' + fmtAmt(a.smallest) + '</span></div>';
  if (a.stddev !== undefined) {
    html += '<div class="stat-row"><span class="stat-label">Std Dev</span><span class="stat-value">' + fmtAmt(a.stddev) + '</span></div>';
    if (a.stddev_pct !== undefined) {
      html += '<div class="stat-row"><span class="stat-label">Std Dev %</span><span class="stat-value">' + Number(a.stddev_pct).toFixed(1) + '%</span></div>';
    }
  }
  html += '</div>';

  if (c.top && c.top.length) {
    html += '<div class="stats-section"><h4>Top Categories by Amount</h4>';
    const topCats = c.top.slice(0, 3);
    topCats.forEach(function(cat, i) {
      const name = cat[0] || cat.name || '';
      const amt = cat[1] !== undefined ? cat[1] : (cat.amount || 0);
      const colors = ['var(--red)', 'var(--yellow)', 'var(--cyan)'];
      html += '<div class="stat-row"><span class="stat-label">' + (i + 1) + '. ' + esc(name.replace(/^expenses:/, '')) + '</span><span class="stat-value" style="color:' + colors[i] + '">' + fmtAmt(amt) + '</span></div>';
    });
    html += '</div>';
  }

  if (c.most_common) {
    html += '<div class="stats-section"><h4>Most Common</h4>';
    if (Array.isArray(c.most_common) && Array.isArray(c.most_common[0])) {
      c.most_common.slice(0, 3).forEach(function(cat) {
        html += '<div class="stat-row"><span class="stat-label">' + esc((cat[0] || '').replace(/^expenses:/, '')) + '</span><span class="stat-value" style="color:var(--cyan)">' + cat[1] + ' txns</span></div>';
      });
    } else if (c.most_common[0]) {
      html += '<div class="stat-row"><span class="stat-label">' + esc(String(c.most_common[0]).replace(/^expenses:/, '')) + '</span><span class="stat-value" style="color:var(--cyan)">' + (c.most_common[1] || '') + ' txns</span></div>';
    }
    html += '</div>';
  }

  if (S.txns && S.txns.length) {
    html += '<div class="stats-section"><h4>Top 15 Highest Amounts</h4>';
    const sorted = S.txns.slice().sort(function(x, y) {
      const ax = Math.abs(parseFloat((x.amount || '0').replace(/[$,]/g, '')) || 0);
      const bx = Math.abs(parseFloat((y.amount || '0').replace(/[$,]/g, '')) || 0);
      return bx - ax;
    });
    sorted.slice(0, 15).forEach(function(txn) {
      const amt = parseFloat((txn.amount || '0').replace(/[$,]/g, '')) || 0;
      const color = amt < 0 ? 'var(--red)' : 'var(--green)';
      html += '<div class="stat-row" style="cursor:pointer" onclick="selectTxnByLine(' + (txn.line_number || 0) + ')">';
      html += '<span class="stat-label" style="font-size:0.78rem">' + esc(txn.date || '') + ' ' + esc((txn.description || '').substring(0, 25)) + '</span>';
      html += '<span class="stat-value" style="color:' + color + '">' + fmtAmt(txn.amount) + '</span>';
      html += '</div>';
    });
    html += '</div>';
  }

  el.innerHTML = html;
}

function selectTxnByLine(lineNum) {
  if (!lineNum || !S.txns) return;
  const idx = S.txns.findIndex(function(t) { return t.line_number === lineNum; });
  if (idx >= 0) selectTxn(idx);
}

/* ── Calendar ──────────────────────────────────────────── */
async function loadCalendar() {
  try {
    const data = await api('/api/calendar', {
      year: S.calYear, month: S.calMonth,
      forecast: S.calForecast ? '1' : '',
    });
    S.calData = data;
    renderCalendar();
  } catch (e) {
    console.error('Failed to load calendar:', e);
    toast('Error loading calendar');
  }
}

function renderCalendar() {
  const d = S.calData;
  if (!d) return;

  const MONTHS = ['','January','February','March','April','May','June',
    'July','August','September','October','November','December'];
  document.getElementById('cal-title').textContent = `${MONTHS[d.month]} ${d.year}`;

  const grid = document.getElementById('cal-grid');
  const DAYS = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
  let html = DAYS.map(n => `<div class="cal-dow">${n}</div>`).join('');

  const firstDay = new Date(d.year, d.month - 1, 1).getDay();
  const daysInMonth = new Date(d.year, d.month, 0).getDate();
  const today = new Date();
  const isCurrentMonth = d.year === today.getFullYear() && d.month === today.getMonth() + 1;

  for (let i = 0; i < firstDay; i++) {
    html += '<div class="cal-day empty"></div>';
  }

  const CAT_COLORS = {
    'expenses': 'var(--red)', 'income': 'var(--green)',
    'transfers': 'var(--blue)', 'assets': 'var(--cyan)',
  };

  for (let day = 1; day <= daysInMonth; day++) {
    const dateStr = `${d.year}-${String(d.month).padStart(2,'0')}-${String(day).padStart(2,'0')}`;
    const dayTxns = d.by_day[dateStr] || [];
    const isToday = isCurrentMonth && day === today.getDate();
    const isSelected = S.calSelectedDays.has(dateStr);

    let txnHtml = '';
    let dayTotal = 0;
    for (let i = 0; i < Math.min(dayTxns.length, 3); i++) {
      const t = dayTxns[i];
      const topCat = (t.category || '').split(':')[0];
      const color = CAT_COLORS[topCat] || 'var(--fg-dim)';
      const fcCls = t.is_forecast ? ' cal-forecast' : '';
      txnHtml += `<div class="cal-day-txn${fcCls}" style="background:${color}22;color:${color}">${esc(t.description).substring(0,20)}</div>`;
      const amt = parseFloat(t.amount.replace(/[$,]/g, '')) || 0;
      dayTotal += amt;
    }
    if (dayTxns.length > 3) {
      txnHtml += `<div class="cal-day-txn" style="color:var(--fg-dim)">+${dayTxns.length - 3} more</div>`;
    }
    const totalHtml = dayTotal > 0 ? `<div class="cal-day-total">${CURRENCY_SYMBOL}${dayTotal.toFixed(0)}</div>` : '';

    html += `<div class="cal-day${isToday ? ' today' : ''}${isSelected ? ' selected' : ''}" onclick="calDaySelect(event, '${dateStr}')">
      <div class="cal-day-num">${day}</div>
      <div class="cal-day-txns">${txnHtml}</div>
      ${totalHtml}
    </div>`;
  }

  const totalCells = firstDay + daysInMonth;
  const remaining = (7 - (totalCells % 7)) % 7;
  for (let i = 0; i < remaining; i++) {
    html += '<div class="cal-day empty"></div>';
  }

  grid.innerHTML = html;

  const summary = document.getElementById('cal-summary');
  const catHtml = Object.entries(d.category_totals || {}).slice(0, 6).map(([cat, amt]) =>
    `<div class="cal-summary-item"><span class="cal-summary-label">${esc(cat)}</span><span class="cal-summary-value">${fmtAmt(amt)}</span></div>`
  ).join('');
  summary.innerHTML = `
    <div class="cal-summary-item"><span class="cal-summary-label">Transactions</span><span class="cal-summary-value">${d.total_transactions}</span></div>
    <div class="cal-summary-item"><span class="cal-summary-label">Total</span><span class="cal-summary-value">${fmtAmt(d.total_amount)}</span></div>
    ${catHtml}
  `;
}

function calNav(delta) {
  S.calMonth += delta;
  if (S.calMonth > 12) { S.calMonth = 1; S.calYear++; }
  if (S.calMonth < 1) { S.calMonth = 12; S.calYear--; }
  S.calSelectedDays = new Set(); S.calAnchorDay = null;
  loadCalendar();
  pushView();
}

function calNavToday() {
  const now = new Date();
  S.calYear = now.getFullYear();
  S.calMonth = now.getMonth() + 1;
  S.calSelectedDays = new Set(); S.calAnchorDay = null;
  loadCalendar();
  pushView();
}

function toggleCalForecast() {
  S.calForecast = !S.calForecast;
  document.getElementById('btn-cal-forecast').classList.toggle('active', S.calForecast);
  loadCalendar();
}

function calDaySelect(event, dateStr) {
  const d = S.calData;
  if (!d) return;
  const daysInMonth = new Date(d.year, d.month, 0).getDate();

  if (event.shiftKey && S.calAnchorDay) {
    // Range select: fill from anchor to clicked day (inclusive, any order)
    const allDates = [];
    for (let day = 1; day <= daysInMonth; day++) {
      allDates.push(`${d.year}-${String(d.month).padStart(2,'0')}-${String(day).padStart(2,'0')}`);
    }
    const anchorIdx = allDates.indexOf(S.calAnchorDay);
    const clickIdx = allDates.indexOf(dateStr);
    if (anchorIdx >= 0 && clickIdx >= 0) {
      const lo = Math.min(anchorIdx, clickIdx);
      const hi = Math.max(anchorIdx, clickIdx);
      S.calSelectedDays = new Set(allDates.slice(lo, hi + 1));
    }
  } else if (event.ctrlKey || event.metaKey) {
    // Toggle individual day, update anchor
    if (S.calSelectedDays.has(dateStr)) {
      S.calSelectedDays.delete(dateStr);
    } else {
      S.calSelectedDays.add(dateStr);
      S.calAnchorDay = dateStr;
    }
  } else {
    // Plain click: select only this day
    S.calSelectedDays = new Set([dateStr]);
    S.calAnchorDay = dateStr;
  }

  renderCalendar();
  renderCalPanel();
}

function renderCalPanel() {
  const el = document.getElementById('panel-txn-details-body');
  const badge = document.getElementById('panel-txn-details-badge');
  if (!el) return;

  const selected = Array.from(S.calSelectedDays).sort();
  if (!selected.length) {
    el.innerHTML = '<div class="detail-empty">Click a day to see transactions</div>';
    if (badge) badge.textContent = '';
    return;
  }

  switchDetailTab('details');

  const CAT_COLORS = {
    'expenses': 'var(--red)', 'income': 'var(--green)',
    'transfers': 'var(--blue)', 'assets': 'var(--cyan)',
  };

  const d = S.calData;
  const byDay = (d && d.by_day) || {};

  let allTxns = [];
  for (const dateStr of selected) {
    const dayTxns = byDay[dateStr] || [];
    for (const t of dayTxns) allTxns.push({ ...t, _date: dateStr });
  }

  const title = selected.length === 1
    ? selected[0]
    : `${selected.length} days selected`;

  if (!allTxns.length) {
    el.innerHTML = `
      <div class="chart-detail-header">
        <span class="count">${esc(title)}</span>
        <span class="total">No transactions</span>
      </div>`;
    if (badge) badge.textContent = '0';
    return;
  }

  let grandTotal = 0;
  for (const t of allTxns) {
    grandTotal += parseFloat((t.amount || '0').replace(/[$,]/g, '')) || 0;
  }

  const rowHtml = (t) => {
    const amt = parseFloat((t.amount || '0').replace(/[$,]/g, '')) || 0;
    const topCat = (t.category || '').split(':')[0];
    const color = CAT_COLORS[topCat] || 'var(--fg-dim)';
    const fcStyle = t.is_forecast
      ? ' style="opacity:0.6;font-style:italic"' : '';
    return `<div class="chart-detail-row"${fcStyle}>` +
      `<span class="cdr-date">${esc(t._date)}</span>` +
      `<span class="cdr-desc" title="${esc(t.description || '')}">` +
      `${esc(t.description || '')}</span>` +
      `<span class="cdr-amt" style="color:${color}">` +
      `${fmtAmt(amt)}</span></div>`;
  };

  let rows = '';
  const multiDay = selected.length > 1;
  if (multiDay) {
    for (const dateStr of selected) {
      const dayTxns = byDay[dateStr] || [];
      if (!dayTxns.length) continue;
      rows += `<div class="cal-panel-section">${esc(dateStr)}</div>`;
      for (const t of dayTxns) rows += rowHtml({ ...t, _date: dateStr });
    }
  } else {
    for (const t of allTxns) rows += rowHtml(t);
  }

  el.innerHTML = `
    <div class="chart-detail-header">
      <span class="count">${esc(title)} &middot; ${allTxns.length} txn${allTxns.length !== 1 ? 's' : ''}</span>
      <span class="total">${fmtAmt(grandTotal)}</span>
      <button class="chart-expand-btn" onclick="calViewSelectedInList()" title="View in transaction list">&#x2197;</button>
    </div>
    <div class="chart-detail-list">${rows}</div>`;
  if (badge) badge.textContent = String(allTxns.length);
}

function calViewSelectedInList() {
  const selected = Array.from(S.calSelectedDays).sort();
  if (!selected.length) return;
  S.dateBegin = selected[0];
  // end = day after last selected
  const last = new Date(selected[selected.length - 1] + 'T00:00:00');
  last.setDate(last.getDate() + 1);
  S.dateEnd = last.toISOString().slice(0, 10);
  S.search = '';
  S.category = '';
  S.offset = 0;
  document.getElementById('search-box').value = '';
  updateFilterTags();
  switchView('transactions');
  pushView();
}

/* ── Dashboard ─────────────────────────────────────────── */
async function loadDashboards() {
  if (!S.dashboards.length) loadDashboardConfig();
  const page = S.dashboards[S.currentDashPage];
  if (!page) return;
  const needed = new Set();
  page.widgets.forEach(w => {
    const wt = WIDGET_TYPES[w.type];
    if (wt) wt.dataKeys.forEach(k => needed.add(k));
  });
  try {
    const fp = {};
    if (S.dateBegin) fp.date_begin = S.dateBegin;
    if (S.dateEnd) fp.date_end = S.dateEnd;
    if (S.category) fp.category = S.category;
    if (S.search) fp.search = S.search;
    const fetches = {};
    if (needed.has('stats')) fetches.stats = api('/api/stats', fp);
    if (needed.has('monthly')) fetches.monthly = api('/api/monthly', fp);
    if (needed.has('status')) fetches.status = api('/api/status');
    if (needed.has('balances')) fetches.balances = api('/api/balances', fp);
    if (S.category && needed.has('stats')) fetches.transactions = api('/api/transactions', fp);
    const keys = Object.keys(fetches);
    const results = await Promise.all(keys.map(k => fetches[k]));
    const data = {};
    keys.forEach((k, i) => { data[k] = results[i]; });
    S._dashData = data;
    renderDashboardPage(data);
  } catch (e) {
    console.error('Failed to load dashboards:', e);
    toast('Error loading dashboards');
  }
}

function renderDashboardPage(data) {
  const el = document.getElementById('dashboard-view');
  const pages = S.dashboards;
  const pageIdx = S.currentDashPage;
  const page = pages[pageIdx];
  if (!page) { el.innerHTML = ''; return; }

  let tabs = '<div class="dash-tabs">';
  pages.forEach((p, i) => {
    tabs += `<button class="dash-tab${i === pageIdx ? ' active' : ''}" onclick="switchDashboardPage(${i})">${esc(p.name)}</button>`;
  });
  if (S.dashEditing) {
    tabs += `<button class="dash-tab" onclick="addDashboardPage(prompt('Dashboard name:'))">+</button>`;
  }
  tabs += '</div>';

  let toolbar = '<div class="dash-toolbar">';
  toolbar += `<button class="dash-edit-toggle${S.dashEditing ? ' active' : ''}" onclick="toggleDashboardEditing()">${S.dashEditing ? 'Done' : 'Edit'}</button>`;
  if (S.dashEditing && pages.length > 1) {
    toolbar += `<button class="dash-edit-toggle" onclick="deleteDashboardPage(${pageIdx})">Delete Page</button>`;
    toolbar += `<button class="dash-edit-toggle" onclick="showWidgetModal('add')">Add Widget</button>`;
    const newName = (page.name || '').replace(/'/g, "\\'");
    toolbar += `<button class="dash-edit-toggle" onclick="renameDashboardPage(${pageIdx}, prompt('New name:', '${newName}'))">Rename</button>`;
  } else if (S.dashEditing) {
    toolbar += `<button class="dash-edit-toggle" onclick="showWidgetModal('add')">Add Widget</button>`;
    const newName = (page.name || '').replace(/'/g, "\\'");
    toolbar += `<button class="dash-edit-toggle" onclick="renameDashboardPage(${pageIdx}, prompt('New name:', '${newName}'))">Rename</button>`;
  }
  toolbar += '</div>';

  const singleWidget = page.widgets.length === 1;
  let widgets = `<div class="dash-widgets${singleWidget ? ' single-widget' : ''}">`;
  page.widgets.forEach((w, wi) => {
    const borderStyle = (!singleWidget && w.borderColor) ? `border-color:${w.borderColor}` : '';
    const isSelected = S.selectedWidget && S.selectedWidget.widgetIdx === wi;
    const expCls = S.expandedWidgetIdx === wi ? ' widget-expanded' : '';
    const fsCls = S.fullscreenWidgetIdx === wi ? ' widget-fullscreen-target' : '';
    widgets += `<div class="dash-widget${singleWidget ? ' full-width' : ''}${isSelected ? ' selected' : ''}${expCls}${fsCls}" style="${borderStyle};cursor:pointer" onclick="selectDashWidget(${wi}, event)">`;
    const wTitle = w.title || (WIDGET_TYPES[w.type] || {}).label || w.type;
    const wt = WIDGET_TYPES[w.type] || {};
    const chartTypes = wt.chartTypes || [];
    const currentChartType = w.chartType || wt.defaultChartType || chartTypes[0] || 'table';
    widgets += `<div class="dash-widget-header"><h3>${esc(wTitle)}</h3>`;
    if (chartTypes.length > 1) {
      const isDefault = !w.chartType || w.chartType === wt.defaultChartType;
      widgets += `<div class="dash-chart-type-ctrl" onclick="event.stopPropagation()">`;
      widgets += `<select class="dash-chart-select" onchange="changeWidgetChartType(${wi},this.value)" title="Chart type">`;
      chartTypes.forEach(ct => {
        const labels = {bar:'Bar',line:'Line',pie:'Pie',table:'Table',scatter:'Scatter',heatmap:'Heatmap'};
        widgets += `<option value="${ct}"${ct === currentChartType ? ' selected' : ''}>${labels[ct] || ct}</option>`;
      });
      widgets += `</select>`;
      widgets += `<button class="dash-chart-save${isDefault ? ' hidden' : ''}" id="dash-save-ct-${wi}" onclick="saveWidgetChartDefault(${wi})" title="Save as default">\u2713</button>`;
      widgets += `</div>`;
    }
    if (S.category && w.type === 'category-bars') {
      const gm = w._catGroupMode || 'description';
      widgets += `<div class="dash-chart-type-ctrl" onclick="event.stopPropagation()">`;
      widgets += `<select class="dash-chart-select" onchange="changeCatGroupMode(${wi},this.value)" title="Group by">`;
      widgets += `<option value="description"${gm === 'description' ? ' selected' : ''}>By Description</option>`;
      widgets += `<option value="amount"${gm === 'amount' ? ' selected' : ''}>By Amount</option>`;
      widgets += `</select></div>`;
    }
    if (S.dashEditing) {
      widgets += `<div class="dash-widget-actions">`;
      if (wi > 0) widgets += `<button onclick="moveWidget(${wi},${wi - 1})" title="Move left">\u2190</button>`;
      if (wi < page.widgets.length - 1) widgets += `<button onclick="moveWidget(${wi},${wi + 1})" title="Move right">\u2192</button>`;
      widgets += `<button onclick="showWidgetModal('edit',${wi})" title="Edit">\u270E</button>`;
      widgets += `<button onclick="removeWidget(${wi})" title="Remove">\u00D7</button>`;
      widgets += `</div>`;
    }
    widgets += `</div>`;
    const isExpanded = S.expandedWidgetIdx === wi;
    const isFullscreen = S.fullscreenWidgetIdx === wi;
    widgets += `<div class="dash-widget-hover-actions">`;
    widgets += `<button onclick="event.stopPropagation();toggleWidgetExpand(${wi})" title="${isExpanded ? 'Collapse' : 'Expand'}">${isExpanded ? '\u2906' : '\u2922'}</button>`;
    if (isExpanded) widgets += `<button onclick="event.stopPropagation();toggleWidgetFullscreen(${wi})" title="${isFullscreen ? 'Exit Fullscreen' : 'Fullscreen'}">${isFullscreen ? '\u2716' : '\u26F6'}</button>`;
    widgets += `<button onclick="event.stopPropagation();toggleWidgetExportMenu(${wi},event)" title="Export">\u2913</button>`;
    widgets += `<div class="widget-export-menu" id="widget-export-menu-${wi}">`;
    ['PNG','SVG','CSV','Mermaid','FODS','Excel'].forEach(fmt => {
      widgets += `<button onclick="event.stopPropagation();exportWidget(${wi},'${fmt.toLowerCase()}')">${fmt}</button>`;
    });
    widgets += `</div></div>`;
    widgets += `<div class="dash-widget-body" id="dash-widget-${wi}"></div>`;
    widgets += `</div>`;
  });
  if (!page.widgets.length) {
    widgets += `<div class="dash-add-widget" onclick="showWidgetModal('add')">+ Add a widget</div>`;
  }
  widgets += '</div>';

  el.innerHTML = (pages.length > 1 || S.dashEditing ? tabs : '') + toolbar + widgets;

  page.widgets.forEach((w, wi) => {
    const container = document.getElementById('dash-widget-' + wi);
    if (container) renderWidgetContent(w, data, container);
  });
}

function selectDashWidget(wi, event) {
  if (event && (event.target.closest('.dash-widget-actions') || event.target.closest('button'))) return;
  const page = S.dashboards[S.currentDashPage];
  if (!page || !page.widgets[wi]) return;
  const w = page.widgets[wi];
  const data = S._dashData || {};
  if (S.selectedWidget && S.selectedWidget.widgetIdx === wi) {
    S.selectedWidget = null;
    document.querySelectorAll('.dash-widget.selected').forEach(el => el.classList.remove('selected'));
    clearDetail();
    return;
  }
  S.selectedWidget = { widgetIdx: wi, widget: w, data: data };
  document.querySelectorAll('.dash-widget.selected').forEach(el => el.classList.remove('selected'));
  const allWidgets = document.querySelectorAll('.dash-widget');
  if (allWidgets[wi]) allWidgets[wi].classList.add('selected');
  switchDetailTab('details');

  const wType = WIDGET_TYPES[w.type] || {};
  const wTitle = w.title || wType.label || w.type;
  const el = document.getElementById('panel-txn-details-body');
  const badge = document.getElementById('panel-txn-details-badge');
  if (badge) badge.textContent = '1';

  let html = '<div class="stats-section" style="margin-top:0;padding-top:0;border-top:none">';
  html += '<h4>' + esc(wTitle) + '</h4>';
  html += '<div class="stat-row"><span class="stat-label">Type</span><span class="stat-value">' + esc(wType.label || w.type) + '</span></div>';
  if (w.borderColor) html += '<div class="stat-row"><span class="stat-label">Color</span><span class="stat-value" style="color:' + w.borderColor + '">' + esc(w.borderColor) + '</span></div>';
  html += '</div>';

  const statsData = data.stats;
  if (w.type === 'stats-summary' && statsData) {
    const a = statsData.amounts || {};
    html += '<div class="stats-section"><h4>Summary</h4>';
    html += '<div class="stat-row"><span class="stat-label">Total</span><span class="stat-value">' + fmtAmt(a.total) + '</span></div>';
    html += '<div class="stat-row"><span class="stat-label">Average</span><span class="stat-value">' + fmtAmt(a.average) + '</span></div>';
    html += '<div class="stat-row"><span class="stat-label">Count</span><span class="stat-value">' + (statsData.count || 0) + '</span></div>';
    html += '</div>';
  } else if (w.type === 'category-bars' && statsData && statsData.categories) {
    const cats = statsData.categories.top || [];
    html += '<div class="stats-section"><h4>Top Categories</h4>';
    cats.slice(0, 10).forEach(function(cat) {
      const name = cat[0] || cat.name || '';
      const amt = cat[1] !== undefined ? cat[1] : (cat.amount || 0);
      html += '<div class="stat-row"><span class="stat-label">' + esc(name.replace(/^expenses:/, '')) + '</span><span class="stat-value" style="color:var(--red)">' + fmtAmt(amt) + '</span></div>';
    });
    html += '</div>';
  } else if (w.type === 'top-payees' && statsData && statsData.descriptions) {
    const payees = statsData.descriptions.top_10 || [];
    html += '<div class="stats-section"><h4>Top Payees</h4>';
    payees.slice(0, 10).forEach(function(p) {
      html += '<div class="stat-row"><span class="stat-label">' + esc((p[0] || '').substring(0, 30)) + '</span><span class="stat-value" style="color:var(--cyan)">' + (p[1] || 0) + ' txns</span></div>';
    });
    html += '</div>';
  } else if (w.type === 'monthly-chart' && data.monthly) {
    const months = data.monthly.months || [];
    html += '<div class="stats-section"><h4>Monthly Totals</h4>';
    months.slice(-6).forEach(function(m) {
      html += '<div class="stat-row"><span class="stat-label">' + esc(m.month || '') + '</span><span class="stat-value" style="color:var(--red)">' + fmtAmt(m.total) + '</span></div>';
    });
    html += '</div>';
  } else if (w.type === 'balance-chart' && data.balances) {
    const bals = data.balances.accounts || data.balances || [];
    html += '<div class="stats-section"><h4>Balances</h4>';
    if (Array.isArray(bals)) {
      bals.forEach(function(b) {
        html += '<div class="stat-row"><span class="stat-label">' + esc((b.account || '').replace(/^assets:/, '')) + '</span><span class="stat-value" style="color:var(--green)">' + fmtAmt(b.balance || b.amount) + '</span></div>';
      });
    }
    html += '</div>';
  }

  if (el) el.innerHTML = html;
}

function renameDashboardPage(idx, newName) {
  if (!newName) return;
  S.dashboards[idx].name = newName;
  saveDashboards();
  loadDashboards();
}

function showChartTxns(opts) {
  if (opts.category) S.category = opts.category;
  if (opts.date_begin) S.dateBegin = opts.date_begin;
  if (opts.date_end) S.dateEnd = opts.date_end;
  S.offset = 0;
  updateFilterTags();
  switchDetailTab('chart-txns');
  refreshCurrentView();
  pushView();
}

function renderWidgetContent(widget, data, el) {
  const type = widget.type;
  const wt = WIDGET_TYPES[type] || {};
  const chartType = widget.chartType || wt.defaultChartType || 'table';
  if (type === 'stats-summary') {
    const stats = data.stats || {};
    const status = data.status || {};
    const a = stats.amounts || {};
    el.innerHTML = `
      <div class="dash-grid">
        <div class="dash-card">
          <h3>Total Transactions</h3>
          <div class="dash-metric">${(stats.count || 0).toLocaleString()}</div>
          <div class="dash-metric-sub">${status.account_count || 0} accounts${status.load_time_ms ? ' \u00B7 loaded in ' + status.load_time_ms + 'ms' : ''}</div>
        </div>
        <div class="dash-card">
          <h3>Total Amount</h3>
          <div class="dash-metric" style="color:var(--green)">${fmtAmt(a.total)}</div>
          <div class="dash-metric-sub">avg ${fmtAmt(a.average)} \u00B7 largest ${fmtAmt(a.largest)}</div>
        </div>
      </div>`;
  } else if (type === 'latest-month') {
    const monthly = data.monthly || {};
    const months = monthly.months || [];
    if (!months.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
    const m = months[months.length - 1];
    el.innerHTML = `
      <div class="dash-card">
        <h3>Latest Month: ${m}</h3>
        <div class="stat-row"><span class="stat-label">Expenses</span><span class="stat-value" style="color:var(--red)">${fmtAmt(monthly.expenses?.[m])}</span></div>
        <div class="stat-row"><span class="stat-label">Income</span><span class="stat-value" style="color:var(--green)">${fmtAmt(monthly.income?.[m])}</span></div>
        <div class="stat-row"><span class="stat-label">Transactions</span><span class="stat-value">${monthly.counts?.[m] || 0}</span></div>
      </div>`;
  } else if (type === 'monthly-chart') {
    const monthly = data.monthly || {};
    if (chartType === 'table') {
      renderMonthlyTable(monthly, el);
    } else if (chartType === 'line') {
      renderMonthlyLine(monthly, el);
    } else {
      renderMonthlyChart(monthly, el);
    }
  } else if (type === 'category-bars') {
    if (S.category && data.transactions && data.transactions.transactions) {
      const txns = data.transactions.transactions;
      const groupMode = widget._catGroupMode || 'description';
      if (groupMode === 'amount') {
        renderTransactionsByAmount(txns, el, S.category);
      } else {
        renderTransactionsByDescription(txns, el, S.category);
      }
    } else {
      const stats = data.stats || {};
      if (chartType === 'table') {
        renderCategoryTable(stats, el);
      } else if (chartType === 'pie') {
        renderCategoryPie(stats, el);
      } else {
        renderCategoryBars(stats, el);
      }
    }
  } else if (type === 'balance-chart') {
    if (chartType === 'table') {
      renderBalanceTable(data.balances || {}, el);
    } else if (chartType === 'bar') {
      renderBalanceBar(data.balances || {}, el);
    } else {
      el.innerHTML = renderBalanceChart(data.balances || {});
    }
  } else if (type === 'top-payees') {
    const stats = data.stats || {};
    const desc = stats.descriptions || {};
    if (!desc.top_10 || !desc.top_10.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
    if (chartType === 'bar') {
      renderPayeeBars(desc, el);
    } else {
      el.innerHTML = `<div class="dash-card"><h3>Top Payees</h3><ul class="dash-card-list">
        ${desc.top_10.slice(0, 8).map(([d, n]) => `<li><span style="color:var(--fg)">${esc(d).substring(0,35)}</span><span style="color:var(--fg-dim)">${n}</span></li>`).join('')}
      </ul></div>`;
    }
  } else {
    el.innerHTML = `<p style="color:var(--fg-dim)">Unknown widget type: ${esc(type)}</p>`;
  }
}

function changeWidgetChartType(wi, chartType) {
  const page = S.dashboards[S.currentDashPage];
  if (!page || !page.widgets[wi]) return;
  page.widgets[wi].chartType = chartType;
  const wt = WIDGET_TYPES[page.widgets[wi].type] || {};
  const isDefault = chartType === wt.defaultChartType;
  const saveBtn = document.getElementById('dash-save-ct-' + wi);
  if (saveBtn) saveBtn.classList.toggle('hidden', isDefault);
  const container = document.getElementById('dash-widget-' + wi);
  if (container && S._dashData) renderWidgetContent(page.widgets[wi], S._dashData, container);
}

function saveWidgetChartDefault(wi) {
  const page = S.dashboards[S.currentDashPage];
  if (!page || !page.widgets[wi]) return;
  saveDashboards();
  const saveBtn = document.getElementById('dash-save-ct-' + wi);
  if (saveBtn) saveBtn.classList.add('hidden');
  toast('Chart default saved');
}

function changeCatGroupMode(wi, mode) {
  const page = S.dashboards[S.currentDashPage];
  if (!page || !page.widgets[wi]) return;
  page.widgets[wi]._catGroupMode = mode;
  const container = document.getElementById('dash-widget-' + wi);
  if (container && S._dashData) renderWidgetContent(page.widgets[wi], S._dashData, container);
}

function normalizeDescription(desc) {
  const stopWords = new Set(['to','from','for','the','a','an','in','at','of','by','with','on','and','or','is','was','are','were','be','been','being','has','have','had','do','does','did','will','would','shall','should','may','might','can','could','must','not','no','nor','but','so','yet','both','either','neither','each','every','all','any','few','more','most','other','some','such','than','too','very','just','also','now','then','up','out','into','over','after','before','between','under','about','above','below','through','during','upon','per','pos','payment','purchase','debit','card','sig','sale','store','online','transaction','transfer']);
  let s = desc.toLowerCase();
  s = s.replace(/\.(com|net|org|co|io|us|edu|gov)\b/gi, '');
  s = s.replace(/[^a-z\s]/g, ' ');
  const words = s.split(/\s+/).filter(w => w.length > 1 && !stopWords.has(w));
  words.sort();
  return words.join(' ');
}

function groupTransactionsByDescription(txns) {
  const groups = {};
  txns.forEach(t => {
    const desc = t.description || '';
    const key = normalizeDescription(desc);
    if (!key) return;
    if (!groups[key]) groups[key] = { total: 0, count: 0, originals: [], key: key };
    const amt = Math.abs(parseFloat(t.numeric_amount || t.amount || '0'));
    groups[key].total += amt;
    groups[key].count += 1;
    if (!groups[key].originals.includes(desc)) groups[key].originals.push(desc);
  });
  const arr = Object.values(groups);
  arr.sort((a, b) => b.total - a.total);
  arr.forEach(g => {
    const freq = {};
    txns.forEach(t => {
      const d = t.description || '';
      if (normalizeDescription(d) === g.key) freq[d] = (freq[d] || 0) + 1;
    });
    let best = g.originals[0], bestN = 0;
    for (const [d, n] of Object.entries(freq)) { if (n > bestN) { best = d; bestN = n; } }
    g.label = best;
  });
  return arr;
}

function renderTransactionsByDescription(txns, el, category) {
  if (!txns.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No transactions</p>'; return; }
  const groups = groupTransactionsByDescription(txns);
  if (!groups.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No transactions</p>'; return; }
  const max = Math.max(...groups.map(g => g.total), 1);
  const top = groups.slice(0, 15);
  let html = `<div style="margin-bottom:8px;font-size:11px;color:var(--fg-dim)">${esc((category || '').replace(/^expenses:/, ''))} \u2014 ${txns.length} transactions grouped by description</div>`;
  top.forEach((g, i) => {
    const pct = (g.total / max) * 100;
    const allDescs = g.originals.map(d => esc(d)).join('\\n');
    html += `<div class="cat-bar-row">`;
    html += `<div class="cat-bar-label" title="${allDescs}">${esc(g.label.length > 28 ? g.label.substring(0,28) + '\u2026' : g.label)}</div>`;
    html += `<div class="cat-bar-track"><div class="cat-bar-fill" style="width:${pct.toFixed(1)}%;background:${CHART_COLORS[i % CHART_COLORS.length]}"></div></div>`;
    html += `<div class="cat-bar-value" title="${g.count} txn${g.count > 1 ? 's' : ''}">${CURRENCY_SYMBOL}${g.total.toLocaleString(undefined,{minimumFractionDigits:2})}</div>`;
    html += `</div>`;
  });
  if (groups.length > 15) {
    html += `<div style="color:var(--fg-dim);font-size:11px;margin-top:4px">\u2026 and ${groups.length - 15} more groups</div>`;
  }
  el.innerHTML = html;
}

function renderTransactionsByAmount(txns, el, category) {
  if (!txns.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No transactions</p>'; return; }
  const sorted = txns.map(t => ({
    desc: t.description || '',
    amount: Math.abs(parseFloat(t.numeric_amount || t.amount || '0')),
    date: t.date || ''
  })).sort((a, b) => b.amount - a.amount);
  const top = sorted.slice(0, 20);
  const max = Math.max(...top.map(t => t.amount), 1);
  let html = `<div style="margin-bottom:8px;font-size:11px;color:var(--fg-dim)">${esc((category || '').replace(/^expenses:/, ''))} \u2014 ${txns.length} transactions by amount</div>`;
  top.forEach((t, i) => {
    const pct = (t.amount / max) * 100;
    html += `<div class="cat-bar-row">`;
    html += `<div class="cat-bar-label" title="${esc(t.desc)}"><span style="color:var(--fg-dim);font-size:10px;margin-right:4px">${t.date.slice(5)}</span>${esc(t.desc.length > 22 ? t.desc.substring(0,22) + '\u2026' : t.desc)}</div>`;
    html += `<div class="cat-bar-track"><div class="cat-bar-fill" style="width:${pct.toFixed(1)}%;background:${CHART_COLORS[i % CHART_COLORS.length]}"></div></div>`;
    html += `<div class="cat-bar-value">${CURRENCY_SYMBOL}${t.amount.toLocaleString(undefined,{minimumFractionDigits:2})}</div>`;
    html += `</div>`;
  });
  if (sorted.length > 20) {
    html += `<div style="color:var(--fg-dim);font-size:11px;margin-top:4px">\u2026 and ${sorted.length - 20} more transactions</div>`;
  }
  el.innerHTML = html;
}

function renderBalanceChart(balances) {
  if (!balances || !balances.dates || balances.dates.length < 2) return '';
  const dates = balances.dates;
  const total = balances.total;
  const accounts = balances.accounts || {};
  const acctNames = Object.keys(accounts);

  const W = 900, H = 320, PAD = { top: 20, right: 20, bottom: 50, left: 80 };
  const cW = W - PAD.left - PAD.right;
  const cH = H - PAD.top - PAD.bottom;

  const vals = total.map(Number);
  let yMin = Math.min(...vals), yMax = Math.max(...vals);
  if (yMin === yMax) { yMin -= 100; yMax += 100; }
  const yPad = (yMax - yMin) * 0.08;
  yMin -= yPad; yMax += yPad;

  const x = i => PAD.left + (i / (dates.length - 1)) * cW;
  const y = v => PAD.top + cH - ((v - yMin) / (yMax - yMin)) * cH;

  const gridLines = 5;
  let gridSvg = '';
  for (let i = 0; i <= gridLines; i++) {
    const gY = PAD.top + (i / gridLines) * cH;
    const gVal = yMax - (i / gridLines) * (yMax - yMin);
    gridSvg += `<line x1="${PAD.left}" y1="${gY}" x2="${W - PAD.right}" y2="${gY}" class="lc-grid"/>`;
    gridSvg += `<text x="${PAD.left - 8}" y="${gY + 4}" class="lc-axis-label" text-anchor="end">${fmtAmt(gVal)}</text>`;
  }

  const maxLabels = 10;
  const step = Math.max(1, Math.floor(dates.length / maxLabels));
  let xLabels = '';
  for (let i = 0; i < dates.length; i += step) {
    const d = new Date(dates[i] + 'T00:00');
    const label = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    xLabels += `<text x="${x(i)}" y="${H - 5}" class="lc-axis-label" text-anchor="middle">${label}</text>`;
  }

  const colors = ['var(--blue)', 'var(--teal)', 'var(--cyan)', 'var(--magenta)', 'var(--orange)', 'var(--yellow)'];

  let areaPath = `M${x(0)},${y(vals[0])}`;
  for (let i = 1; i < vals.length; i++) areaPath += ` L${x(i)},${y(vals[i])}`;
  areaPath += ` L${x(vals.length - 1)},${PAD.top + cH} L${x(0)},${PAD.top + cH} Z`;

  let totalLine = '';
  {
    let d = `M${x(0)},${y(vals[0])}`;
    for (let i = 1; i < vals.length; i++) d += ` L${x(i)},${y(vals[i])}`;
    totalLine = `<path d="${d}" class="lc-line" style="stroke:var(--green);stroke-width:2.5" fill="none"/>`;
  }

  let acctLines = '';
  if (acctNames.length > 1) {
    acctNames.forEach((name, ci) => {
      const av = accounts[name];
      if (!av || av.length < 2) return;
      let d = `M${x(0)},${y(Number(av[0]))}`;
      for (let i = 1; i < av.length; i++) d += ` L${x(i)},${y(Number(av[i]))}`;
      acctLines += `<path d="${d}" class="lc-line" style="stroke:${colors[ci % colors.length]};opacity:0.5" fill="none"/>`;
    });
  }

  let dots = '';
  const dotStep = Math.max(1, Math.floor(vals.length / 30));
  for (let i = 0; i < vals.length; i += dotStep) {
    dots += `<circle cx="${x(i)}" cy="${y(vals[i])}" r="3" class="lc-dot" style="fill:var(--green);cursor:pointer" onclick="showChartTxns({date_begin:'${dates[i]}',date_end:'${dates[i]}'})">
      <title>${dates[i]}: ${fmtAmt(vals[i])}</title></circle>`;
  }

  let legend = '';
  if (acctNames.length > 1) {
    const items = acctNames.map((n, ci) => {
      const short = n.split(':').slice(-1)[0];
      return `<span style="display:inline-flex;align-items:center;gap:4px;margin-right:12px"><span style="width:12px;height:3px;background:${colors[ci % colors.length]};display:inline-block;border-radius:1px"></span><span style="font-size:11px;color:var(--fg-dim)">${esc(short)}</span></span>`;
    }).join('');
    legend = `<div style="margin-top:8px;text-align:center">${items}<span style="display:inline-flex;align-items:center;gap:4px"><span style="width:12px;height:3px;background:var(--green);display:inline-block;border-radius:1px"></span><span style="font-size:11px;color:var(--fg-dim)">total</span></span></div>`;
  }

  const lastVal = vals[vals.length - 1];
  const firstVal = vals[0];
  const change = lastVal - firstVal;
  const changePct = firstVal !== 0 ? ((change / Math.abs(firstVal)) * 100).toFixed(1) : '0.0';
  const changeColor = change >= 0 ? 'var(--green)' : 'var(--red)';
  const changeSign = change >= 0 ? '+' : '';
  const subtitle = `<span style="font-size:13px;color:var(--fg-dim);margin-left:12px">${fmtAmt(lastVal)} <span style="color:${changeColor}">(${changeSign}${changePct}%)</span></span>`;

  return `<div class="dash-card line-chart-wrap" style="grid-column:1/-1">
    <h3>Bank Account Balances${subtitle}</h3>
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" style="width:100%;height:auto;max-height:360px">
      ${gridSvg}
      ${xLabels}
      <path d="${areaPath}" class="lc-area"/>
      ${acctLines}
      ${totalLine}
      ${dots}
    </svg>
    ${legend}
  </div>`;
}

/* ── Settings ──────────────────────────────────────────── */
function switchDetailTab(tab) {
  document.querySelectorAll('.detail-tab').forEach(b =>
    b.classList.toggle('active', b.dataset.detailTab === tab));
  document.getElementById('detail-content').style.display = tab === 'details' ? '' : 'none';
  document.getElementById('stats-content').style.display = tab === 'stats' ? '' : 'none';
  document.getElementById('settings-content').style.display = tab === 'settings' ? '' : 'none';
  document.getElementById('chart-txns-content').style.display = tab === 'chart-txns' ? '' : 'none';
  document.getElementById('agent-content').style.display = tab === 'agent' ? '' : 'none';
  if (tab === 'stats') loadStats();
  if (tab === 'settings') loadSettings();
  if (tab === 'chart-txns') loadChartTransactions();
  if (tab === 'agent') renderAgentMessages();
}

async function loadChartTransactions() {
  const el = document.getElementById('chart-txns-content');
  el.innerHTML = '<p style="color:var(--fg-dim)">Loading...</p>';
  try {
    const fp = {};
    if (S.dateBegin) fp.date_begin = S.dateBegin;
    if (S.dateEnd) fp.date_end = S.dateEnd;
    if (S.category) fp.category = S.category;
    if (S.search) fp.search = S.search;
    const data = await api('/api/transactions', fp);
    if (!data.ok) { el.innerHTML = '<p>Error loading transactions</p>'; return; }
    const txns = data.transactions || [];
    if (!txns.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No transactions</p>'; return; }
    let html = '';
    txns.forEach(t => {
      const amt = parseFloat(t.amount || '0');
      const color = amt < 0 ? 'var(--red, #e55)' : 'var(--green, #5b5)';
      const fmtAmt = CURRENCY_SYMBOL + Math.abs(amt).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
      html += '<div class="chart-txn-item">';
      html += '<span class="txn-date">' + esc(t.date || '') + '</span>';
      const tCat = t.category || '';
      const tCatLink = tCat && !t.is_uncategorized ? '<span class="cat-link" onclick="filterByCategory(\'' + esc(tCat).replace(/'/g, "\\'") + '\')"> ' + esc(tCat.replace(/^expenses:/, '')) + '</span> ' : '';
      html += '<span class="txn-desc">' + esc(t.description || '') + '</span>';
      html += tCatLink ? '<span class="txn-cat">' + tCatLink + '</span>' : '';
      html += '<span class="txn-amt" style="color:' + color + '">' + (amt < 0 ? '-' : '') + fmtAmt + '</span>';
      html += '</div>';
    });
    el.innerHTML = html;
  } catch(e) {
    el.innerHTML = '<p>Failed to load transactions</p>';
  }
}

/* ── Agent Chat ───────────────────────────────────────── */
function renderAgentMessages() {
  const el = document.getElementById('agent-messages');
  if (!S.agentHistory || !S.agentHistory.length) {
    el.innerHTML = '<p style="color:var(--fg-dim);padding:12px">Ask the AI agent about your finances, transactions, budgets, or anything in your ledger.</p>';
    return;
  }
  let html = '';
  S.agentHistory.forEach(msg => {
    if (msg.role === 'system') return;
    const cls = msg.role === 'user' ? 'user' : 'assistant';
    const label = msg.role === 'user' ? 'You' : 'Agent';
    html += '<div class="agent-msg ' + cls + '">';
    html += '<div class="msg-role">' + label + '</div>';
    html += formatAgentContent(msg.content || '');
    html += '</div>';
  });
  el.innerHTML = html;
  el.scrollTop = el.scrollHeight;
}

function formatAgentContent(text) {
  let s = esc(text);
  s = s.replace(/```(\w*)\n([\s\S]*?)```/g, '<pre><code>$2</code></pre>');
  s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  return s;
}

function executeAgentCommand(cmd) {
  switch (cmd.action) {
    case 'switchView':
      switchView(cmd.view); pushView(); break;
    case 'setFilter':
      S.search = cmd.search || '';
      S.category = cmd.category || '';
      S.dateBegin = cmd.date_begin || '';
      S.dateEnd = cmd.date_end || '';
      document.getElementById('search-box').value = S.search;
      updateFilterTags();
      refreshCurrentView(); pushView(); break;
    case 'showTransactions':
      S.search = cmd.search || '';
      S.category = cmd.category || '';
      S.dateBegin = cmd.date_begin || '';
      S.dateEnd = cmd.date_end || '';
      S.sortCol = cmd.sort || 'date';
      S.sortDir = cmd.sort_dir || 'desc';
      document.getElementById('search-box').value = S.search;
      switchView('transactions'); pushView(); break;
    case 'showChartTxns':
      showChartTxns({category: cmd.category, date_begin: cmd.date_begin, date_end: cmd.date_end}); break;
    case 'addWidget':
      addWidget(cmd.widget_type, cmd.title, cmd.page); break;
    case 'toast':
      toast(cmd.message, cmd.duration || 2000); break;
    case 'getState':
      break;
    case 'showChart':
      quickChart(cmd.chart_type, {
        search: cmd.search, category: cmd.category,
        date_begin: cmd.date_begin, date_end: cmd.date_end
      });
      break;
  }
}

let _agentAbort = null;

function _agentThinking(on) {
  const cancelBtn = document.getElementById('agent-cancel-btn');
  const submitBtn = document.getElementById('agent-submit-btn');
  if (on) {
    cancelBtn.style.display = '';
    submitBtn.classList.add('slide-out');
    submitBtn.disabled = true;
  } else {
    cancelBtn.style.display = 'none';
    submitBtn.classList.remove('slide-out');
    submitBtn.disabled = false;
  }
}

function cancelAgentMessage() {
  if (_agentAbort) { _agentAbort.abort(); _agentAbort = null; }
  const msgEl = document.getElementById('agent-messages');
  const typing = msgEl.querySelector('.agent-typing');
  if (typing) typing.remove();
  S.agentHistory.push({role: 'assistant', content: '*(query cancelled)*'});
  renderAgentMessages();
  _agentThinking(false);
  document.getElementById('agent-input').focus();
}

async function sendAgentMessage() {
  const input = document.getElementById('agent-input');
  const msg = input.value.trim();
  if (!msg) return;
  input.value = '';
  if (!S.agentHistory) S.agentHistory = [];
  S.agentHistory.push({role: 'user', content: msg});
  renderAgentMessages();
  _agentThinking(true);
  const msgEl = document.getElementById('agent-messages');
  msgEl.insertAdjacentHTML('beforeend', '<div class="agent-typing">Agent is thinking...</div>');
  msgEl.scrollTop = msgEl.scrollHeight;
  _agentAbort = new AbortController();
  try {
    const res = await fetch('/api/agent', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({message: msg, history: S.agentHistory}),
      signal: _agentAbort.signal,
    });
    _agentAbort = null;
    const resp = await res.json();
    const typing = msgEl.querySelector('.agent-typing');
    if (typing) typing.remove();
    if (resp.ok && resp.response) {
      S.agentHistory.push({role: 'assistant', content: resp.response});
    } else {
      S.agentHistory.push({role: 'assistant', content: 'Error: ' + (resp.error || 'Unknown error')});
    }
    renderAgentMessages();
    if (resp.commands && resp.commands.length) {
      resp.commands.forEach(cmd => executeAgentCommand(cmd));
    }
  } catch(e) {
    _agentAbort = null;
    if (e.name === 'AbortError') return;
    const typing = msgEl.querySelector('.agent-typing');
    if (typing) typing.remove();
    S.agentHistory.push({role: 'assistant', content: 'Error: Failed to reach agent endpoint.'});
    renderAgentMessages();
  }
  _agentThinking(false);
  input.focus();
}

async function loadSettings() {
  try {
    const data = await api('/api/config');
    if (!data.ok) { toast('Error loading settings'); return; }
    const cfg = data.config || {};
    document.getElementById('cfg-endpoint').value = cfg.endpoint || '';
    document.getElementById('cfg-model').value = cfg.model || '';
    document.getElementById('cfg-timeout').value = cfg.timeout || '';
    document.getElementById('cfg-web-port').value = cfg.web_port || '';
  } catch (e) {
    console.error('Failed to load settings:', e);
    toast('Error loading settings');
  }
  const fmtSel = document.getElementById('cfg-date-format');
  const periodSel = document.getElementById('cfg-default-period');
  if (fmtSel) fmtSel.value = localStorage.getItem('hl-date-format') || 'YYYY-MM-DD';
  if (periodSel) periodSel.value = localStorage.getItem('hl-default-period') || 'month';
  const themeSel = document.getElementById('cfg-theme');
  if (themeSel) themeSel.value = localStorage.getItem('hl-theme') || 'dark';
}

async function saveSettings() {
  saveLocalSettings();
  const updates = {};
  const endpoint = document.getElementById('cfg-endpoint').value.trim();
  const model = document.getElementById('cfg-model').value.trim();
  const timeout = document.getElementById('cfg-timeout').value.trim();
  const webPort = document.getElementById('cfg-web-port').value.trim();
  if (endpoint) updates.endpoint = endpoint;
  if (model) updates.model = model;
  if (timeout) updates.timeout = parseInt(timeout, 10);
  if (webPort) updates.web_port = parseInt(webPort, 10);
  if (Object.keys(updates).length) {
    try {
      const data = await api('/api/config', updates);
      if (data.ok) {
        toast('Settings saved');
      } else {
        toast(data.error || 'Error saving settings');
        return;
      }
    } catch (e) {
      console.error('Failed to save settings:', e);
      toast('Error saving settings');
      return;
    }
  } else {
    toast('Settings saved');
  }
}

/* ── Budget ────────────────────────────────────────────── */
async function loadBudget() {
  const el = document.getElementById('budget-content');
  el.innerHTML = '<p style="color:var(--fg-dim)">Loading budget\u2026</p>';
  try {
    const params = {};
    if (S.dateBegin && S.dateEnd) {
      params.date_begin = S.dateBegin;
      params.date_end = S.dateEnd;
    } else if (S.timePeriod === 'day' || S.timePeriod === 'week') {
      const now = new Date();
      const y = now.getFullYear();
      const m = String(now.getMonth() + 1).padStart(2, '0');
      params.date_begin = y + '-' + m + '-01';
      const last = new Date(y, now.getMonth() + 1, 0);
      params.date_end = y + '-' + m + '-' + String(last.getDate()).padStart(2, '0');
    } else {
      params.months = 6;
    }
    if (S.category) params.category = S.category;
    const data = await api('/api/budget', params);
    if (!data.ok) { el.innerHTML = '<p class="bgt-over">Error: ' + (data.error || 'unknown') + '</p>'; return; }
    if (!data.months || data.months.length === 0) { el.innerHTML = '<p style="color:var(--fg-dim)">No budget data available.</p>'; return; }
    renderBudgetTable(data, el);
  } catch(e) {
    el.innerHTML = '<p class="bgt-over">Failed to load budget data.</p>';
  }
}

function renderBudgetTable(data, el) {
  const months = data.months;
  const fmt = v => {
    const n = parseFloat(v || '0');
    if (n === 0) return '\u2014';
    return CURRENCY_SYMBOL + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };
  const pct = (actual, budget) => {
    const a = parseFloat(actual || '0'), b = parseFloat(budget || '0');
    if (b === 0) return '';
    return Math.round((a / b) * 100) + '%';
  };
  const barHtml = (actual, budget) => {
    const a = parseFloat(actual || '0'), b = parseFloat(budget || '0');
    if (b === 0) return '';
    const ratio = Math.min(a / b, 1.5);
    const w = Math.round(ratio * 60);
    const color = ratio > 1 ? 'var(--red, #e55)' : 'var(--accent)';
    return '<span class="bgt-bar-wrap"><span class="bgt-bar" style="width:' + w + 'px;background:' + color + '"></span></span>';
  };
  const variance = (actual, budget) => {
    const a = parseFloat(actual || '0'), b = parseFloat(budget || '0');
    if (b === 0 && a === 0) return '\u2014';
    const diff = a - b;
    const cls = diff > 0 ? 'bgt-over' : 'bgt-under';
    const sign = diff > 0 ? '+' : '';
    return '<span class="' + cls + '">' + sign + CURRENCY_SYMBOL + Math.abs(diff).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + '</span>';
  };
  const showForecast = S.budgetForecast;
  const showEdit = S.budgetForecast && S.budgetEditing;
  const colsPerMonth = showForecast ? 4 : 3;

  let html = '<table class="budget-table"><thead><tr><th>Account</th>';
  months.forEach((m, mi) => {
    const ms = mi > 0 ? ' month-start' : '';
    html += '<th class="num' + ms + '">Actual<br><small>' + m + '</small></th>';
    html += '<th class="num">Budget</th>';
    html += '<th class="num">Var</th>';
    if (showForecast) html += '<th class="num">Forecast</th>';
  });
  html += '</tr></thead><tbody>';

  const accts = data.accounts.filter(a => !a.unbudgeted);
  const unbudgeted = data.accounts.filter(a => a.unbudgeted);

  accts.forEach(a => {
    const depth = (a.name.match(/:/g) || []).length;
    const indent = depth > 0 ? 'padding-left:' + (depth * 16) + 'px' : '';
    const isParent = accts.some(o => o.name !== a.name && o.name.startsWith(a.name + ':'));
    const bold = isParent ? 'font-weight:600' : '';
    const shortName = a.name.split(':').pop();
    const linkName = a.name.replace(/'/g, "\\'");
    const nameHtml = isParent ? '<span style="' + indent + ';' + bold + '">' + shortName + '</span>'
      : '<a class="bgt-acct-link" style="' + indent + '" onclick="filterByCategory(\'' + linkName + '\');switchView(\'transactions\');pushView()">' + shortName + '</a>';
    html += '<tr><td style="' + bold + '">' + nameHtml + '</td>';
    months.forEach((m, mi) => {
      const act = a.actuals[m] || '0';
      const bud = a.budgets[m] || '0';
      const ms = mi > 0 ? ' month-start' : '';
      html += '<td class="num' + ms + '">' + fmt(act) + '</td>';
      html += '<td class="num" style="color:var(--fg-dim)">' + fmt(bud) + '</td>';
      const hasBudget = parseFloat(bud) !== 0;
      html += '<td class="num bgt-var-cell">' + (hasBudget ? variance(act, bud) + '<span class="bgt-pct">' + pct(act, bud) + '</span>' + barHtml(act, bud) : '\u2014') + '</td>';
      if (showForecast) {
        const savedFc = S._currentForecastName && S._forecasts[S._currentForecastName];
        const fv = (savedFc && savedFc[a.name] && savedFc[a.name][m]) || (a.forecasts && a.forecasts[m]) || '';
        if (showEdit) {
          html += '<td class="num"><input class="bgt-forecast-input" data-account="' + a.name + '" data-month="' + m + '" value="' + fv + '" oninput="updateForecastValue(this)"></td>';
        } else {
          html += '<td class="num" style="color:var(--fg-dim)">' + (fv ? fmt(fv) : '\u2014') + '</td>';
        }
      }
    });
    html += '</tr>';
  });

  if (data.totals && data.totals.actuals) {
    html += '<tr class="totals-row"><td><strong>Total Expenses</strong></td>';
    months.forEach((m, mi) => {
      const act = data.totals.actuals[m] || '0';
      const bud = data.totals.budgets[m] || '0';
      const ms = mi > 0 ? ' month-start' : '';
      html += '<td class="num' + ms + '">' + fmt(act) + '</td>';
      html += '<td class="num" style="color:var(--fg-dim)">' + fmt(bud) + '</td>';
      html += '<td class="num bgt-var-cell">' + variance(act, bud) + '<span class="bgt-pct">' + pct(act, bud) + '</span></td>';
      if (showForecast) html += '<td class="num">\u2014</td>';
    });
    html += '</tr>';
  }

  unbudgeted.forEach(a => {
    html += '<tr class="unbudgeted"><td>Unbudgeted</td>';
    months.forEach((m, mi) => {
      const act = a.actuals[m] || '0';
      const ms = mi > 0 ? ' month-start' : '';
      html += '<td class="num' + ms + '">' + fmt(act) + '</td><td class="num">\u2014</td><td class="num">\u2014</td>';
      if (showForecast) html += '<td class="num">\u2014</td>';
    });
    html += '</tr>';
  });

  html += '</tbody></table>';
  el.innerHTML = html;
}

function toggleBudgetForecast() {
  S.budgetForecast = !S.budgetForecast;
  document.getElementById('btn-budget-forecast').classList.toggle('active', S.budgetForecast);
  document.getElementById('btn-budget-edit').style.display = S.budgetForecast ? '' : 'none';
  document.getElementById('forecast-controls').style.display = S.budgetForecast ? '' : 'none';
  if (!S.budgetForecast) {
    S.budgetEditing = false;
    document.getElementById('btn-budget-edit').classList.remove('active');
  }
  if (S.budgetForecast) populateForecastSelect();
  loadBudget();
}

function toggleBudgetEditing() {
  if (!S._currentForecastName) {
    toast('Select or create a forecast first');
    return;
  }
  S.budgetEditing = !S.budgetEditing;
  document.getElementById('btn-budget-edit').classList.toggle('active', S.budgetEditing);
  loadBudget();
}

function populateForecastSelect() {
  const sel = document.getElementById('forecast-name-select');
  const names = Object.keys(S._forecasts);
  sel.innerHTML = '<option value="">\u2014 select forecast \u2014</option>' +
    names.map(n => '<option value="' + n + '"' + (n === S._currentForecastName ? ' selected' : '') + '>' + n + '</option>').join('');
}

function selectForecast(name) {
  S._currentForecastName = name;
  if (S.budgetEditing && !name) {
    S.budgetEditing = false;
    document.getElementById('btn-budget-edit').classList.remove('active');
  }
  loadBudget();
}

function newForecast() {
  const name = prompt('Forecast name:');
  if (!name || !name.trim()) return;
  const trimmed = name.trim();
  if (S._forecasts[trimmed]) { toast('Forecast "' + trimmed + '" already exists'); return; }
  S._forecasts[trimmed] = {};
  S._currentForecastName = trimmed;
  persistForecasts();
  populateForecastSelect();
  loadBudget();
  toast('Created forecast: ' + trimmed);
}

function saveForecast() {
  if (!S._currentForecastName) { toast('No forecast selected'); return; }
  persistForecasts();
  toast('Saved forecast: ' + S._currentForecastName);
}

function deleteForecast() {
  if (!S._currentForecastName) { toast('No forecast selected'); return; }
  if (!confirm('Delete forecast "' + S._currentForecastName + '"?')) return;
  delete S._forecasts[S._currentForecastName];
  S._currentForecastName = '';
  S.budgetEditing = false;
  document.getElementById('btn-budget-edit').classList.remove('active');
  persistForecasts();
  populateForecastSelect();
  loadBudget();
  toast('Forecast deleted');
}

function persistForecasts() {
  localStorage.setItem('hl-forecasts', JSON.stringify(S._forecasts));
}

function updateForecastValue(input) {
  const acct = input.dataset.account;
  const month = input.dataset.month;
  const val = input.value.trim();
  if (!S._currentForecastName) return;
  const fc = S._forecasts[S._currentForecastName];
  if (!fc[acct]) fc[acct] = {};
  if (val === '' || val === '0') {
    delete fc[acct][month];
    if (Object.keys(fc[acct]).length === 0) delete fc[acct];
  } else {
    fc[acct][month] = val;
  }
}

function exportData(format) {
  window.open('/api/export?format=' + encodeURIComponent(format), '_blank');
}

function renderMonthlyTable(monthly, el) {
  const months = (monthly.months || []).slice(-12);
  if (!months.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const expenses = monthly.expenses || {};
  const income = monthly.income || {};
  const counts = monthly.counts || {};
  let html = '<table style="width:100%;border-collapse:collapse;font-size:12px;font-family:var(--font-mono)">';
  html += '<thead><tr style="border-bottom:2px solid var(--border)">';
  html += '<th style="text-align:left;padding:6px 8px;color:var(--fg-dim)">Month</th>';
  html += '<th style="text-align:right;padding:6px 8px;color:var(--fg-dim)">Expenses</th>';
  html += '<th style="text-align:right;padding:6px 8px;color:var(--fg-dim)">Income</th>';
  html += '<th style="text-align:right;padding:6px 8px;color:var(--fg-dim)">Count</th>';
  html += '</tr></thead><tbody>';
  months.forEach(m => {
    const exp = Math.abs(parseFloat(expenses[m] || '0'));
    const inc = Math.abs(parseFloat(income[m] || '0'));
    const cnt = counts[m] || 0;
    html += `<tr style="border-bottom:1px solid var(--border);cursor:pointer" onclick="showChartTxns({date_begin:'${m}-01',date_end:'${m}-31'})">`;
    html += `<td style="padding:5px 8px;color:var(--fg)">${m}</td>`;
    html += `<td style="padding:5px 8px;text-align:right;color:var(--red)">${CURRENCY_SYMBOL}${exp.toLocaleString(undefined,{minimumFractionDigits:2})}</td>`;
    html += `<td style="padding:5px 8px;text-align:right;color:var(--green)">${CURRENCY_SYMBOL}${inc.toLocaleString(undefined,{minimumFractionDigits:2})}</td>`;
    html += `<td style="padding:5px 8px;text-align:right;color:var(--fg-dim)">${cnt}</td>`;
    html += '</tr>';
  });
  html += '</tbody></table>';
  el.innerHTML = html;
}

function renderMonthlyLine(monthly, el) {
  const months = (monthly.months || []).slice(-12);
  if (months.length < 2) { el.innerHTML = '<p style="color:var(--fg-dim)">Need at least 2 months</p>'; return; }
  const expenses = monthly.expenses || {};
  const vals = months.map(m => Math.abs(parseFloat(expenses[m] || '0')));
  const yMax = Math.max(...vals, 1);
  const yMin = 0;
  const W = 600, H = 220, PAD = { top: 20, right: 20, bottom: 40, left: 70 };
  const cW = W - PAD.left - PAD.right;
  const cH = H - PAD.top - PAD.bottom;
  const x = i => PAD.left + (i / (months.length - 1)) * cW;
  const y = v => PAD.top + cH - ((v - yMin) / ((yMax - yMin) || 1)) * cH;
  let grid = '';
  for (let g = 0; g <= 4; g++) {
    const gY = PAD.top + (g / 4) * cH;
    const gVal = yMax - (g / 4) * (yMax - yMin);
    grid += `<line x1="${PAD.left}" y1="${gY}" x2="${W - PAD.right}" y2="${gY}" stroke="var(--border)" stroke-dasharray="4"/>`;
    grid += `<text x="${PAD.left - 8}" y="${gY + 4}" text-anchor="end" fill="var(--fg-dim)" font-size="10" font-family="var(--font-mono)">${CURRENCY_SYMBOL}${Math.round(gVal).toLocaleString()}</text>`;
  }
  let path = `M${x(0)},${y(vals[0])}`;
  for (let i = 1; i < vals.length; i++) path += ` L${x(i)},${y(vals[i])}`;
  const area = path + ` L${x(vals.length - 1)},${PAD.top + cH} L${x(0)},${PAD.top + cH} Z`;
  let dots = '', labels = '';
  months.forEach((m, i) => {
    dots += `<circle cx="${x(i)}" cy="${y(vals[i])}" r="4" fill="var(--accent)" stroke="var(--bg-surface)" stroke-width="2" style="cursor:pointer" onclick="showChartTxns({date_begin:'${m}-01',date_end:'${m}-31'})"><title>${m}: ${CURRENCY_SYMBOL}${vals[i].toLocaleString(undefined,{minimumFractionDigits:2})}</title></circle>`;
    labels += `<text x="${x(i)}" y="${H - 5}" text-anchor="middle" fill="var(--fg-dim)" font-size="10">${m.slice(5)}</text>`;
  });
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-height:260px;height:auto">${grid}<path d="${area}" fill="var(--accent)" opacity="0.1"/><path d="${path}" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linejoin="round"/>${dots}${labels}</svg>`;
}

function renderCategoryTable(stats, el) {
  const cats = (stats.categories || {}).top || [];
  if (!cats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  let html = '<table style="width:100%;border-collapse:collapse;font-size:12px;font-family:var(--font-mono)">';
  html += '<thead><tr style="border-bottom:2px solid var(--border)">';
  html += '<th style="text-align:left;padding:6px 8px;color:var(--fg-dim)">#</th>';
  html += '<th style="text-align:left;padding:6px 8px;color:var(--fg-dim)">Category</th>';
  html += '<th style="text-align:right;padding:6px 8px;color:var(--fg-dim)">Amount</th>';
  html += '</tr></thead><tbody>';
  const total = cats.reduce((s, c) => s + Math.abs(parseFloat(c[1] || '0')), 0);
  cats.slice(0, 20).forEach(([name, amt], i) => {
    const v = Math.abs(parseFloat(amt || '0'));
    const pct = total > 0 ? ((v / total) * 100).toFixed(1) : '0.0';
    const label = name.replace(/^expenses:/, '');
    html += `<tr style="border-bottom:1px solid var(--border);cursor:pointer" onclick="showChartTxns({category:'${esc(name).replace(/'/g,"\\'")}'})">`;
    html += `<td style="padding:5px 8px;color:var(--fg-dim)">${i + 1}</td>`;
    html += `<td style="padding:5px 8px;color:var(--fg)">${esc(label)}</td>`;
    html += `<td style="padding:5px 8px;text-align:right;color:var(--fg)">${CURRENCY_SYMBOL}${v.toLocaleString(undefined,{minimumFractionDigits:2})} <span style="color:var(--fg-dim);font-size:10px">(${pct}%)</span></td>`;
    html += '</tr>';
  });
  html += '</tbody></table>';
  el.innerHTML = html;
}

function renderCategoryPie(stats, el) {
  const cats = (stats.categories || {}).top || [];
  if (!cats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const top10 = cats.slice(0, 10);
  const total = top10.reduce((s, c) => s + Math.abs(parseFloat(c[1] || '0')), 0);
  const cx = 150, cy = 150, R = 120, r = 65;
  let angle = -Math.PI / 2;
  let paths = '', legend = '';
  top10.forEach(([name, amt], i) => {
    const v = Math.abs(parseFloat(amt || '0'));
    const pct = v / total;
    const a1 = angle, a2 = angle + pct * 2 * Math.PI;
    const large = pct > 0.5 ? 1 : 0;
    const x1 = cx + R * Math.cos(a1), y1 = cy + R * Math.sin(a1);
    const x2 = cx + R * Math.cos(a2), y2 = cy + R * Math.sin(a2);
    const ix1 = cx + r * Math.cos(a1), iy1 = cy + r * Math.sin(a1);
    const ix2 = cx + r * Math.cos(a2), iy2 = cy + r * Math.sin(a2);
    const color = CHART_COLORS[i % CHART_COLORS.length];
    const label = name.replace(/^expenses:/, '');
    paths += `<path d="M${x1},${y1} A${R},${R} 0 ${large} 1 ${x2},${y2} L${ix2},${iy2} A${r},${r} 0 ${large} 0 ${ix1},${iy1} Z" fill="${color}" opacity="0.85" stroke="var(--bg-surface)" stroke-width="1.5" style="cursor:pointer" onclick="showChartTxns({category:'${esc(name).replace(/'/g,"\\'")}'})"><title>${esc(name)}: ${CURRENCY_SYMBOL}${v.toLocaleString(undefined,{minimumFractionDigits:2})} (${(pct*100).toFixed(1)}%)</title></path>`;
    legend += `<div style="display:flex;align-items:center;gap:6px;font-size:11px;font-family:var(--font-mono)"><span style="width:10px;height:10px;border-radius:2px;background:${color};flex-shrink:0"></span><span style="color:var(--fg-muted);min-width:120px">${esc(label.length > 20 ? label.substring(0,20) + '\u2026' : label)}</span><span style="color:var(--fg-dim)">${CURRENCY_SYMBOL}${v.toLocaleString(undefined,{minimumFractionDigits:2})}</span></div>`;
    angle = a2;
  });
  const centerText = `<text x="${cx}" y="${cy - 4}" text-anchor="middle" fill="var(--fg-dim)" font-size="11">Total</text>`;
  const centerAmt = `<text x="${cx}" y="${cy + 14}" text-anchor="middle" fill="var(--fg)" font-size="16" font-weight="700" font-family="var(--font-mono)">${CURRENCY_SYMBOL}${total.toLocaleString(undefined,{minimumFractionDigits:2})}</text>`;
  el.innerHTML = `<div style="display:flex;align-items:center;gap:24px;flex-wrap:wrap;justify-content:center"><svg viewBox="0 0 300 300" style="width:300px;height:300px;flex-shrink:0">${paths}${centerText}${centerAmt}</svg><div style="display:flex;flex-direction:column;gap:4px">${legend}</div></div>`;
}

function renderBalanceTable(balances, el) {
  if (!balances || !balances.dates || !balances.dates.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const dates = balances.dates;
  const total = balances.total || [];
  const step = Math.max(1, Math.floor(dates.length / 24));
  let html = '<table style="width:100%;border-collapse:collapse;font-size:12px;font-family:var(--font-mono)">';
  html += '<thead><tr style="border-bottom:2px solid var(--border)">';
  html += '<th style="text-align:left;padding:6px 8px;color:var(--fg-dim)">Date</th>';
  html += '<th style="text-align:right;padding:6px 8px;color:var(--fg-dim)">Balance</th>';
  html += '<th style="text-align:right;padding:6px 8px;color:var(--fg-dim)">Change</th>';
  html += '</tr></thead><tbody>';
  for (let i = 0; i < dates.length; i += step) {
    const v = Number(total[i] || 0);
    const prev = i >= step ? Number(total[i - step] || 0) : v;
    const chg = v - prev;
    const chgColor = chg >= 0 ? 'var(--green)' : 'var(--red)';
    const chgSign = chg >= 0 ? '+' : '';
    html += `<tr style="border-bottom:1px solid var(--border);cursor:pointer" onclick="showChartTxns({date_begin:'${dates[i]}',date_end:'${dates[i]}'})">`;
    html += `<td style="padding:5px 8px;color:var(--fg)">${dates[i]}</td>`;
    html += `<td style="padding:5px 8px;text-align:right;color:var(--fg)">${fmtAmt(v)}</td>`;
    html += `<td style="padding:5px 8px;text-align:right;color:${chgColor}">${chgSign}${fmtAmt(Math.abs(chg))}</td>`;
    html += '</tr>';
  }
  html += '</tbody></table>';
  el.innerHTML = html;
}

function renderBalanceBar(balances, el) {
  if (!balances || !balances.dates || !balances.dates.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const dates = balances.dates;
  const total = (balances.total || []).map(Number);
  const step = Math.max(1, Math.floor(dates.length / 24));
  const sampled = []; const sampledDates = [];
  for (let i = 0; i < dates.length; i += step) { sampled.push(total[i]); sampledDates.push(dates[i]); }
  if (!sampled.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const max = Math.max(...sampled.map(Math.abs), 1);
  const W = Math.max(400, sampled.length * 40);
  const H = 220;
  const PAD = 50;
  const bw = Math.min(30, Math.max(8, (W - PAD) / sampled.length - 6));
  let bars = '';
  sampled.forEach((v, i) => {
    const bh = (Math.abs(v) / max) * (H - PAD - 20);
    const x = PAD + i * ((W - PAD) / sampled.length) + 3;
    const y = H - 20 - bh;
    const color = v >= 0 ? 'var(--green)' : 'var(--red)';
    bars += `<rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="3" fill="${color}" opacity="0.85" style="cursor:pointer" onclick="showChartTxns({date_begin:'${sampledDates[i]}',date_end:'${sampledDates[i]}'})"><title>${sampledDates[i]}: ${fmtAmt(v)}</title></rect>`;
    if (sampled.length <= 18 || i % Math.ceil(sampled.length / 12) === 0) {
      const d = new Date(sampledDates[i] + 'T00:00');
      const lbl = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
      bars += `<text x="${x + bw/2}" y="${H - 4}" text-anchor="middle" fill="var(--fg-dim)" font-size="9">${lbl}</text>`;
    }
  });
  bars += `<text x="2" y="14" fill="var(--fg-dim)" font-size="11">${fmtAmt(max)}</text>`;
  bars += `<line x1="${PAD}" y1="${H - 20}" x2="${W}" y2="${H - 20}" stroke="var(--border)" />`;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-height:260px;height:auto">${bars}</svg>`;
}

function renderPayeeBars(desc, el) {
  const top = (desc.top_10 || []).slice(0, 10);
  if (!top.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const max = Math.max(...top.map(d => d[1]), 1);
  let html = '';
  top.forEach(([name, count], i) => {
    const pct = (count / max) * 100;
    html += `<div class="cat-bar-row">`;
    html += `<div class="cat-bar-label" title="${esc(name)}" style="cursor:pointer" onclick="showChartTxns({search:'${esc(name).replace(/'/g,"\\'")}'})"><span style="color:var(--fg-dim);margin-right:4px">${i+1}.</span>${esc(name.length > 25 ? name.substring(0,25) + '\u2026' : name)}</div>`;
    html += `<div class="cat-bar-track" style="cursor:pointer" onclick="showChartTxns({search:'${esc(name).replace(/'/g,"\\'")}'})"><div class="cat-bar-fill" style="width:${pct.toFixed(1)}%;background:${CHART_COLORS[i % CHART_COLORS.length]}"></div></div>`;
    html += `<div class="cat-bar-value">${count}</div>`;
    html += `</div>`;
  });
  el.innerHTML = html;
}

function renderMonthlyChart(monthly, el) {
  const months = (monthly.months || []).slice(-12);
  if (!months.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const expenses = monthly.expenses || {};
  const vals = months.map(m => Math.abs(parseFloat(expenses[m] || '0')));
  const max = Math.max(...vals, 1);
  const minW = 400;
  const w = Math.max(minW, months.length * 50);
  const h = 200;
  const pad = 40;
  const bw = Math.min(40, Math.max(12, (w - pad) / months.length - 8));
  let bars = '';
  months.forEach((m, i) => {
    const v = vals[i];
    const bh = (v / max) * (h - pad - 20);
    const x = pad + i * ((w - pad) / months.length) + 4;
    const y = h - 20 - bh;
    bars += `<rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="3" fill="var(--accent)" opacity="0.85" style="cursor:pointer" onclick="showChartTxns({date_begin:'${m}-01',date_end:'${m}-31'})"><title>${m}: ${CURRENCY_SYMBOL}${v.toLocaleString(undefined,{minimumFractionDigits:2})}</title></rect>`;
    bars += `<text x="${x + bw/2}" y="${h - 4}" text-anchor="middle" fill="var(--fg-dim)" font-size="10" style="cursor:pointer" onclick="showChartTxns({date_begin:'${m}-01',date_end:'${m}-31'})">${m.slice(5)}</text>`;
  });
  bars += `<text x="2" y="14" fill="var(--fg-dim)" font-size="11">${CURRENCY_SYMBOL}${max.toLocaleString(undefined,{maximumFractionDigits:0})}</text>`;
  bars += `<line x1="${pad}" y1="${h - 20}" x2="${w}" y2="${h - 20}" stroke="var(--border)" />`;
  el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-height:250px;height:auto">${bars}</svg>`;
}

function renderCategoryBars(stats, el) {
  const cats = (stats.categories || {}).top || [];
  if (!cats.length) { el.innerHTML = '<p style="color:var(--fg-dim)">No data</p>'; return; }
  const top10 = cats.slice(0, 10);
  const max = Math.max(...top10.map(c => Math.abs(parseFloat(c[1] || '0'))), 1);
  let html = '';
  top10.forEach(([name, amt]) => {
    const v = Math.abs(parseFloat(amt || '0'));
    const pct = (v / max) * 100;
    const label = name.replace(/^expenses:/, '');
    html += `<div class="cat-bar-row">`;
    html += `<div class="cat-bar-label cat-link" title="${esc(name)}" onclick="showChartTxns({category:'${esc(name).replace(/'/g,"\\'")}'})">${esc(label)}</div>`;
    html += `<div class="cat-bar-track" style="cursor:pointer" onclick="showChartTxns({category:'${esc(name).replace(/'/g,"\\'")}'})">`
         +  `<div class="cat-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>`;
    html += `<div class="cat-bar-value" style="cursor:pointer" onclick="showChartTxns({category:'${esc(name).replace(/'/g,"\\'")}'})">`
         +  `${CURRENCY_SYMBOL}${v.toLocaleString(undefined,{minimumFractionDigits:2})}</div>`;
    html += `</div>`;
  });
  el.innerHTML = html;
}

/* ── Keyboard Handling ─────────────────────────────────── */
document.addEventListener('keydown', function(e) {
  const tag = document.activeElement?.tagName;
  const inInput = tag === 'INPUT' || tag === 'TEXTAREA';
  const helpOpen = S.helpOpen;

  if (S._chordKey === 'c' && S._chordTimer) {
    clearTimeout(S._chordTimer);
    S._chordTimer = null;
    S._chordKey = null;
    const map = {b:'bar', p:'pie', l:'line', s:'scatter', h:'heatmap'};
    if (map[e.key]) { e.preventDefault(); quickChart(map[e.key]); return; }
  }

  if (e.key === 'Escape') {
    if (S.fullscreenWidgetIdx !== null) { exitWidgetFullscreen(); return; }
    if (S.expandedWidgetIdx !== null) { toggleWidgetExpand(S.expandedWidgetIdx); return; }
    if (S._tempChartType) { dismissTempChart(); return; }
    if (S.editingIdx >= 0) { cancelEdit(); return; }
    if (helpOpen) { toggleHelp(); return; }
    if (inInput) { document.activeElement.blur(); return; }
    if (S.search || S.category || S.dateBegin) {
      S.search = ''; S.category = ''; S.dateBegin = ''; S.dateEnd = '';
      S.timePeriod = 'all'; S.timePeriodOffset = 0;
      document.getElementById('search-box').value = '';
      updateFilterTags();
      updateTimePeriodDisplay();
      S.offset = 0;
      loadTransactions();
      loadAccounts();
      loadStats();
      pushView();
      return;
    }
    return;
  }

  if (e.key === '?' && !inInput) { e.preventDefault(); toggleHelp(); return; }
  if (helpOpen) return;

  if (e.shiftKey && !inInput) {
    const k = e.key;
    if (k === 'K' || k === 'ArrowUp')    { e.preventDefault(); zoomTimePeriod(1); return; }
    if (k === 'J' || k === 'ArrowDown')  { e.preventDefault(); zoomTimePeriod(-1); return; }
    if (k === 'H' || k === 'ArrowLeft')  { e.preventDefault(); shiftTimePeriod(-1); return; }
    if (k === 'L' || k === 'ArrowRight') { e.preventDefault(); shiftTimePeriod(1); return; }
  }

  if (e.key === '/' && !inInput) {
    e.preventDefault();
    document.getElementById('search-box').focus();
    return;
  }

  if (inInput) {
    if (e.key === 'Enter' && !e.shiftKey && document.activeElement.id === 'agent-input') {
      e.preventDefault(); sendAgentMessage(); return;
    }
    if (S.editingIdx >= 0) {
      if (e.key === 'Enter') { e.preventDefault(); saveEdit(); }
      if (e.key === 'Tab' && !document.getElementById('cat-ac')?.querySelector('.active')) {
        const inputs = document.querySelectorAll('tr.editing .edit-input');
        const curIdx = Array.from(inputs).indexOf(document.activeElement);
        if (curIdx >= 0 && curIdx < inputs.length - 1) { e.preventDefault(); inputs[curIdx + 1].focus(); }
      }
      return;
    }
    if (e.key === 'Enter' && document.activeElement.id === 'search-box') {
      S.search = document.activeElement.value;
      S.offset = 0;
      document.activeElement.blur();
      loadTransactions();
      loadStats();
      pushView();
    }
    return;
  }

  if (e.key === 'n' && S.editMode && !inInput) {
    e.preventDefault();
    openEntryPanel();
    return;
  }

  if (e.key === '1') { switchView('dashboards'); pushView(); return; }
  if (e.key === '2') { switchView('budget'); pushView(); return; }
  if (e.key === '3') { switchView('transactions'); pushView(); return; }
  if (e.key === '4') { switchView('calendar'); pushView(); return; }
  if (e.key === '5') { switchView('workflows'); pushView(); return; }

  if (S.view === 'transactions') {
    if (e.key === 'j' || e.key === 'ArrowDown') {
      e.preventDefault();
      if (S.selectedIdx < S.txns.length - 1) selectTxn(S.selectedIdx + 1);
      else if (S.offset + S.limit < S.txnTotal) { nextPage(); }
      return;
    }
    if (e.key === 'k' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (S.selectedIdx > 0) selectTxn(S.selectedIdx - 1);
      else if (S.offset > 0) { prevPage(); }
      return;
    }
    if (e.key === 'g') { e.preventDefault(); if (S.txns.length) selectTxn(0); return; }
    if (e.key === 'G') { e.preventDefault(); if (S.txns.length) selectTxn(S.txns.length - 1); return; }
    if (e.key === 'PageDown') { e.preventDefault(); selectTxn(Math.min(S.selectedIdx + 20, S.txns.length - 1)); return; }
    if (e.key === 'PageUp') { e.preventDefault(); selectTxn(Math.max(S.selectedIdx - 20, 0)); return; }
    if (e.key === 'e' && S.editMode && S.selectedIdx >= 0) {
      startEdit(S.selectedIdx);
      return;
    }
    if ((e.key === 'x' || e.key === ' ') && S.editMode && S.selectedIdx >= 0) {
      e.preventDefault();
      toggleSelectTxn(S.selectedIdx, e);
      return;
    }
    if (e.key === 'Enter' && S.selectedTxn) {
      filterByCategory(S.selectedTxn.category);
      return;
    }
    if (e.key === 'c') {
      e.preventDefault();
      S._chordKey = 'c';
      S._chordTimer = setTimeout(() => { toggleChartMenu(); S._chordTimer = null; S._chordKey = null; }, 400);
      return;
    }
  }

  if (S.view === 'calendar') {
    if (e.key === 'h' || e.key === 'ArrowLeft') { calNav(-1); return; }
    if (e.key === 'l' || e.key === 'ArrowRight') { calNav(1); return; }
    if (e.key === 't') { calNavToday(); return; }
  }
});

function toggleHelp() {
  S.helpOpen = !S.helpOpen;
  document.getElementById('help-overlay').classList.toggle('active', S.helpOpen);
}

document.getElementById('help-overlay').addEventListener('click', function(e) {
  if (e.target === this) toggleHelp();
});

/* ── Utilities ─────────────────────────────────────────── */
function esc(s) {
  if (s == null) return '';
  const str = String(s);
  const d = document.createElement('div');
  d.textContent = str;
  return d.innerHTML;
}

function fmtAmt(v) {
  if (v == null || v === '') return '$0.00';
  const n = typeof v === 'string' ? parseFloat(v) : v;
  if (isNaN(n)) return '$0.00';
  const sign = n < 0 ? '-' : '';
  return sign + CURRENCY_SYMBOL + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function showToast(msg, isError) {
  let el = document.querySelector('.toast');
  if (el) el.remove();
  el = document.createElement('div');
  el.className = 'toast' + (isError ? ' error' : '');
  el.textContent = msg;
  document.body.appendChild(el);
  requestAnimationFrame(() => el.classList.add('visible'));
  setTimeout(() => { el.classList.remove('visible'); setTimeout(() => el.remove(), 300); }, 2500);
}

/* ── Quick Entry Panel ─────────────────────────────────── */
function openEntryPanel() {
  const panel = document.getElementById('entry-panel');
  if (!panel) return;
  S.entryPanelOpen = true;
  panel.style.transform = 'translateX(0)';
  const today = new Date().toISOString().slice(0, 10);
  fetch('/api/entry/defaults?date=' + encodeURIComponent(today))
    .then(r => r.json())
    .then(d => {
      const dr = d.draft || {};
      document.getElementById('entry-date').value = dr.date || today;
      document.getElementById('entry-from').value = dr.asset_account || '';
      document.getElementById('entry-desc').value = '';
      document.getElementById('entry-amount').value = '';
      document.getElementById('entry-category').value = '';
      document.getElementById('entry-note').value = '';
      document.getElementById('entry-errors').textContent = '';
      document.getElementById('entry-preview').textContent = '';
      document.getElementById('entry-cat-confidence').textContent = '';
      document.getElementById('entry-receipt-path').value = '';
      const rstat = document.getElementById('entry-receipt-status');
      if (rstat) rstat.textContent = '';
      const rfile = document.getElementById('entry-receipt-file');
      if (rfile) rfile.value = '';
      const rdrop = document.getElementById('entry-receipt-drop');
      if (rdrop) rdrop.style.display = S.editMode ? 'block' : 'none';
      setTimeout(() => document.getElementById('entry-desc').focus(), 50);
    })
    .catch(err => showToast('Failed to load defaults: ' + err.message, true));
}

function entryReceiptUpload(file) {
  if (!file) return;
  const stat = document.getElementById('entry-receipt-status');
  if (stat) { stat.style.color = '#888'; stat.textContent = 'Uploading ' + file.name + '...'; }
  const fd = new FormData();
  fd.append('file', file, file.name);
  fetch('/api/receipt', {
    method: 'POST',
    headers: { 'X-HL-Edit-Mode': '1' },
    body: fd
  })
    .then(r => r.json().then(d => ({status: r.status, body: d})))
    .then(res => {
      const d = res.body || {};
      if (!d.ok) {
        if (stat) { stat.style.color = '#e66'; stat.textContent = 'Error: ' + (d.error || 'upload failed'); }
        return;
      }
      const c = d.candidate || {};
      if (c.date) document.getElementById('entry-date').value = c.date;
      if (c.merchant) document.getElementById('entry-desc').value = c.merchant;
      if (c.amount) document.getElementById('entry-amount').value = c.amount;
      document.getElementById('entry-receipt-path').value = d.receipt_path || '';
      if (stat) {
        stat.style.color = '#7c7';
        const pct = (c.confidence != null) ? ' (' + Math.round(c.confidence * 100) + '%)' : '';
        stat.textContent = 'Parsed' + pct + ' — ' + (d.receipt_path || '');
      }
      entryPreview();
    })
    .catch(err => {
      if (stat) { stat.style.color = '#e66'; stat.textContent = 'Error: ' + err.message; }
    });
}

function entryReceiptInit() {
  const drop = document.getElementById('entry-receipt-drop');
  const pick = document.getElementById('entry-receipt-pick');
  const file = document.getElementById('entry-receipt-file');
  if (!drop || !pick || !file || drop._wired) return;
  drop._wired = true;
  pick.addEventListener('click', function(e) { e.preventDefault(); file.click(); });
  drop.addEventListener('click', function(e) {
    if (e.target === pick) return;
    file.click();
  });
  file.addEventListener('change', function() {
    if (file.files && file.files[0]) entryReceiptUpload(file.files[0]);
  });
  drop.addEventListener('dragover', function(e) {
    e.preventDefault(); e.stopPropagation();
    drop.style.borderColor = '#6af';
  });
  drop.addEventListener('dragleave', function(e) {
    e.preventDefault(); e.stopPropagation();
    drop.style.borderColor = '#666';
  });
  drop.addEventListener('drop', function(e) {
    e.preventDefault(); e.stopPropagation();
    drop.style.borderColor = '#666';
    const dt = e.dataTransfer;
    if (dt && dt.files && dt.files[0]) entryReceiptUpload(dt.files[0]);
  });
}

function closeEntryPanel() {
  const panel = document.getElementById('entry-panel');
  if (!panel) return;
  S.entryPanelOpen = false;
  panel.style.transform = 'translateX(100%)';
  if (S.entryAutoTimer) { clearTimeout(S.entryAutoTimer); S.entryAutoTimer = null; }
}

function entryAutocomplete(field, query, listId) {
  if (S.entryAutoTimer) clearTimeout(S.entryAutoTimer);
  S.entryAutoTimer = setTimeout(() => {
    fetch('/api/autocomplete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ field: field, query: query })
    })
      .then(r => r.json())
      .then(d => {
        const dl = document.getElementById(listId);
        if (!dl) return;
        dl.innerHTML = '';
        (d.suggestions || []).forEach(s => {
          const opt = document.createElement('option');
          opt.value = typeof s === 'string' ? s : (s.value || s.text || '');
          dl.appendChild(opt);
        });
      })
      .catch(() => {});
  }, 150);
}

function entryCollectDraft() {
  return {
    date: document.getElementById('entry-date').value,
    description: document.getElementById('entry-desc').value,
    amount: document.getElementById('entry-amount').value,
    expense_account: document.getElementById('entry-category').value,
    asset_account: document.getElementById('entry-from').value,
    note: document.getElementById('entry-note').value,
    receipt_path: (document.getElementById('entry-receipt-path') || {}).value || '',
  };
}

function entryPreview() {
  const draft = entryCollectDraft();
  if (!draft.description || !draft.amount) return;
  fetch('/api/entry/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(draft)
  })
    .then(r => r.json())
    .then(d => {
      const errEl = document.getElementById('entry-errors');
      const pvEl = document.getElementById('entry-preview');
      const cfEl = document.getElementById('entry-cat-confidence');
      if (d.errors && d.errors.length) {
        errEl.textContent = d.errors.map(e => (e && e.message) ? e.message : String(e)).join('; ');
      } else {
        errEl.textContent = '';
      }
      pvEl.textContent = d.journal_text || '';
      if (d.suggested_account && d.confidence != null) {
        cfEl.textContent = 'Suggested: ' + d.suggested_account + ' (' + Math.round(d.confidence * 100) + '%)';
      } else {
        cfEl.textContent = '';
      }
    })
    .catch(err => { document.getElementById('entry-errors').textContent = err.message; });
}

function entrySave(continueOpen) {
  const draft = entryCollectDraft();
  fetch('/api/entry', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-HL-Edit-Mode': '1' },
    body: JSON.stringify(draft)
  })
    .then(r => r.json())
    .then(d => {
      if (d.error) {
        document.getElementById('entry-errors').textContent = d.error;
        return;
      }
      const token = d.undo_token || d.token;
      const desc = draft.description;
      const amt = fmtAmt(draft.amount);
      const cat = (d.transaction && d.transaction.category) || draft.expense_account;
      showEntryToast('Added: ' + desc + ' — ' + amt + ' — ' + cat, token);
      if (continueOpen) {
        document.getElementById('entry-desc').value = '';
        document.getElementById('entry-amount').value = '';
        document.getElementById('entry-category').value = '';
        document.getElementById('entry-note').value = '';
        document.getElementById('entry-preview').textContent = '';
        document.getElementById('entry-cat-confidence').textContent = '';
        const rp = document.getElementById('entry-receipt-path');
        if (rp) rp.value = '';
        const rs = document.getElementById('entry-receipt-status');
        if (rs) rs.textContent = '';
        const rf = document.getElementById('entry-receipt-file');
        if (rf) rf.value = '';
        document.getElementById('entry-desc').focus();
      } else {
        closeEntryPanel();
      }
      if (typeof loadTransactions === 'function') loadTransactions();
      if (typeof loadStats === 'function') loadStats();
    })
    .catch(err => { document.getElementById('entry-errors').textContent = err.message; });
}

function entryUndo(token) {
  fetch('/api/entry/undo', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-HL-Edit-Mode': '1' },
    body: JSON.stringify({ token: token })
  })
    .then(r => r.json())
    .then(d => {
      if (d.error) showToast('Undo failed: ' + d.error, true);
      else {
        showToast('Undone');
        if (typeof loadTransactions === 'function') loadTransactions();
        if (typeof loadStats === 'function') loadStats();
      }
    })
    .catch(err => showToast('Undo failed: ' + err.message, true));
}

function showEntryToast(text, undoToken) {
  let el = document.querySelector('.toast');
  if (el) el.remove();
  el = document.createElement('div');
  el.className = 'toast visible';
  el.style.display = 'flex';
  el.style.gap = '8px';
  el.style.alignItems = 'center';
  const span = document.createElement('span');
  span.textContent = text;
  el.appendChild(span);
  if (undoToken) {
    const btn = document.createElement('a');
    btn.href = '#';
    btn.textContent = '[Undo]';
    btn.style.color = '#9cf';
    btn.style.marginLeft = '8px';
    btn.onclick = function(ev) { ev.preventDefault(); entryUndo(undoToken); el.remove(); };
    el.appendChild(btn);
  }
  document.body.appendChild(el);
  setTimeout(() => { el.classList.remove('visible'); setTimeout(() => el.remove(), 300); }, 30000);
}

document.addEventListener('DOMContentLoaded', function() {
  const desc = document.getElementById('entry-desc');
  const cat = document.getElementById('entry-category');
  const from = document.getElementById('entry-from');
  const amt = document.getElementById('entry-amount');
  entryReceiptInit();
  if (desc) desc.addEventListener('input', function() { entryAutocomplete('description', this.value, 'entry-desc-list'); entryPreview(); });
  if (cat) cat.addEventListener('input', function() { entryAutocomplete('category', this.value, 'entry-cat-list'); entryPreview(); });
  if (from) from.addEventListener('input', function() { entryAutocomplete('from_account', this.value, 'entry-from-list'); });
  if (amt) amt.addEventListener('input', entryPreview);
  document.addEventListener('keydown', function(e) {
    if (!S.entryPanelOpen) return;
    if (e.key === 'Escape') { e.preventDefault(); closeEntryPanel(); return; }
    if (e.key === 'Enter' && e.ctrlKey) {
      e.preventDefault();
      entrySave(e.shiftKey);
    }
  });
});

/* ── Account search ────────────────────────────────────── */
document.getElementById('acct-search').addEventListener('input', function() {
  renderAccountTree();
});

/* ── Search debounce ───────────────────────────────────── */
let searchTimer = null;
document.getElementById('search-box').addEventListener('input', function() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    S.search = this.value;
    S.offset = 0;
    updateFilterTags();
    refreshCurrentView();
    pushView();
  }, 300);
});

/* ── Status ────────────────────────────────────────────── */
async function loadStatus() {
  try {
    const data = await api('/api/status');
    CURRENCY_SYMBOL = data.currency || '$';
    S.ocrEnabled = !!data.ocr_enabled;
    document.getElementById('status-info').textContent =
      `${data.transaction_count} txns · ${data.account_count} accts · ${data.journal_path.split('/').pop()}`;
  } catch (e) {
    document.getElementById('status-info').textContent = 'disconnected';
  }
}

/* ── Widget Expand / Fullscreen / Export ──────────────── */

function _dashWidgetEls() {
  return document.querySelectorAll('.dash-widget');
}

function _reRenderDashboard() {
  if (S._dashData) renderDashboardPage(S._dashData);
}

function toggleWidgetExpand(wi) {
  if (S.fullscreenWidgetIdx !== null) exitWidgetFullscreen();
  S.expandedWidgetIdx = S.expandedWidgetIdx === wi ? null : wi;
  _reRenderDashboard();
}

function toggleWidgetFullscreen(wi) {
  if (S.fullscreenWidgetIdx === wi) {
    exitWidgetFullscreen();
    return;
  }
  S.expandedWidgetIdx = wi;
  S.fullscreenWidgetIdx = wi;
  S.fullscreenPanelPinned = false;
  document.body.classList.add('widget-fullscreen');
  const detail = document.getElementById('detail');
  if (detail) {
    detail.classList.remove('panel-pinned');
    const peek = detail.querySelector('.detail-peek-edge');
    if (peek) peek.style.display = '';
  }
  _updateWidgetNavButtons();
  _reRenderDashboard();
}

function exitWidgetFullscreen() {
  S.fullscreenWidgetIdx = null;
  S.fullscreenPanelPinned = false;
  document.body.classList.remove('widget-fullscreen');
  const detail = document.getElementById('detail');
  if (detail) {
    detail.classList.remove('panel-pinned');
    const peek = detail.querySelector('.detail-peek-edge');
    if (peek) peek.style.display = 'none';
  }
  const nav = document.getElementById('widget-chart-nav');
  if (nav) nav.classList.remove('nav-visible');
  _reRenderDashboard();
}

function toggleFullscreenPanel() {
  S.fullscreenPanelPinned = !S.fullscreenPanelPinned;
  const detail = document.getElementById('detail');
  if (detail) detail.classList.toggle('panel-pinned', S.fullscreenPanelPinned);
}

function _updateWidgetNavButtons() {
  const page = S.dashboards[S.currentDashPage];
  const count = page ? page.widgets.length : 0;
  const prev = document.getElementById('widget-nav-prev');
  const next = document.getElementById('widget-nav-next');
  if (prev) prev.disabled = S.fullscreenWidgetIdx === null || S.fullscreenWidgetIdx <= 0;
  if (next) next.disabled = S.fullscreenWidgetIdx === null || S.fullscreenWidgetIdx >= count - 1;
}

function widgetNavPrev() {
  if (S.fullscreenWidgetIdx === null || S.fullscreenWidgetIdx <= 0) return;
  const wi = S.fullscreenWidgetIdx - 1;
  S.fullscreenWidgetIdx = wi;
  S.expandedWidgetIdx = wi;
  _updateWidgetNavButtons();
  _reRenderDashboard();
}

function widgetNavNext() {
  const page = S.dashboards[S.currentDashPage];
  if (!page || S.fullscreenWidgetIdx === null || S.fullscreenWidgetIdx >= page.widgets.length - 1) return;
  const wi = S.fullscreenWidgetIdx + 1;
  S.fullscreenWidgetIdx = wi;
  S.expandedWidgetIdx = wi;
  _updateWidgetNavButtons();
  _reRenderDashboard();
}

function toggleWidgetExportMenu(wi, event) {
  const menu = document.getElementById('widget-export-menu-' + wi);
  if (!menu) return;
  const wasOpen = menu.classList.contains('open');
  document.querySelectorAll('.widget-export-menu.open').forEach(m => m.classList.remove('open'));
  if (!wasOpen) menu.classList.add('open');
}

document.addEventListener('click', function(e) {
  if (!e.target.closest('.widget-export-menu') && !e.target.closest('.dash-widget-hover-actions button[title="Export"]')) {
    document.querySelectorAll('.widget-export-menu.open').forEach(m => m.classList.remove('open'));
  }
});

(function() {
  const detail = document.getElementById('detail');
  if (detail) detail.addEventListener('click', function(e) {
    if (S.fullscreenWidgetIdx === null) return;
    if (e.target.closest('button') || e.target.closest('a') || e.target.closest('select') || e.target.closest('input')) return;
    toggleFullscreenPanel();
  });
})();

function _downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function _downloadText(text, filename, mime) {
  _downloadBlob(new Blob([text], {type: mime || 'text/plain'}), filename);
}

function _widgetDataForExport(wi) {
  const page = S.dashboards[S.currentDashPage];
  if (!page || !page.widgets[wi]) return {widget: null, data: null};
  const widget = page.widgets[wi];
  const data = S._dashData || {};
  const type = widget.type;
  let rows = [];
  let headers = [];
  if (type === 'monthly-chart') {
    const monthly = data.monthly || {};
    const months = monthly.months || [];
    headers = ['Month', 'Expenses', 'Income', 'Transactions'];
    months.forEach(m => {
      rows.push([m, monthly.expenses?.[m] || 0, monthly.income?.[m] || 0, monthly.counts?.[m] || 0]);
    });
  } else if (type === 'category-bars') {
    const stats = data.stats || {};
    const cats = stats.categories || {};
    headers = ['Category', 'Amount'];
    Object.entries(cats).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).forEach(([k, v]) => {
      rows.push([k, Math.abs(v)]);
    });
  } else if (type === 'balance-chart') {
    const bal = data.balances || {};
    const dates = bal.dates || [];
    const amounts = bal.amounts || [];
    headers = ['Date', 'Balance'];
    dates.forEach((d, i) => rows.push([d, amounts[i] || 0]));
  } else if (type === 'top-payees') {
    const stats = data.stats || {};
    const desc = stats.descriptions || {};
    headers = ['Payee', 'Count'];
    (desc.top_10 || []).forEach(([d, n]) => rows.push([d, n]));
  } else if (type === 'stats-summary') {
    const stats = data.stats || {};
    const a = stats.amounts || {};
    headers = ['Metric', 'Value'];
    rows = [['Total Transactions', stats.count || 0], ['Total Amount', a.total || 0], ['Average', a.average || 0], ['Largest', a.largest || 0]];
  } else if (type === 'latest-month') {
    const monthly = data.monthly || {};
    const months = monthly.months || [];
    const m = months[months.length - 1] || '';
    headers = ['Metric', 'Value'];
    rows = [['Month', m], ['Expenses', monthly.expenses?.[m] || 0], ['Income', monthly.income?.[m] || 0], ['Transactions', monthly.counts?.[m] || 0]];
  }
  return {widget, headers, rows, type};
}

function _widgetTitle(wi) {
  const page = S.dashboards[S.currentDashPage];
  if (!page || !page.widgets[wi]) return 'widget';
  const w = page.widgets[wi];
  return (w.title || (WIDGET_TYPES[w.type] || {}).label || w.type).replace(/[^a-zA-Z0-9_-]/g, '_');
}

function exportWidget(wi, format) {
  document.querySelectorAll('.widget-export-menu.open').forEach(m => m.classList.remove('open'));
  const container = document.getElementById('dash-widget-' + wi);
  if (!container) return;
  const title = _widgetTitle(wi);

  if (format === 'png') {
    const svg = container.querySelector('svg');
    if (!svg) { alert('No chart to export as PNG'); return; }
    const svgData = new XMLSerializer().serializeToString(svg);
    const canvas = document.createElement('canvas');
    const rect = svg.getBoundingClientRect();
    const scale = 2;
    canvas.width = rect.width * scale;
    canvas.height = rect.height * scale;
    const ctx = canvas.getContext('2d');
    ctx.scale(scale, scale);
    const img = new Image();
    img.onload = function() {
      ctx.fillStyle = getComputedStyle(document.body).getPropertyValue('--bg-surface') || '#fff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, rect.width, rect.height);
      canvas.toBlob(blob => { if (blob) _downloadBlob(blob, title + '.png'); }, 'image/png');
    };
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgData);
    return;
  }

  if (format === 'svg') {
    const svg = container.querySelector('svg');
    if (!svg) { alert('No chart to export as SVG'); return; }
    const svgData = new XMLSerializer().serializeToString(svg);
    _downloadText(svgData, title + '.svg', 'image/svg+xml');
    return;
  }

  const {headers, rows, type} = _widgetDataForExport(wi);

  if (format === 'csv') {
    if (!rows.length) { alert('No data to export'); return; }
    let csv = headers.map(h => '"' + String(h).replace(/"/g, '""') + '"').join(',') + '\\n';
    rows.forEach(r => { csv += r.map(c => '"' + String(c).replace(/"/g, '""') + '"').join(',') + '\\n'; });
    _downloadText(csv, title + '.csv', 'text/csv');
    return;
  }

  if (format === 'mermaid') {
    if (!rows.length) { alert('No data to export'); return; }
    let md = '';
    if (type === 'category-bars' || type === 'top-payees') {
      md = '```mermaid\\npie title ' + title + '\\n';
      rows.slice(0, 12).forEach(r => { md += '    "' + String(r[0]).substring(0, 30) + '" : ' + r[1] + '\\n'; });
      md += '```\\n';
    } else {
      md = '```mermaid\\nxychart-beta\\n    title "' + title + '"\\n    x-axis [' + rows.map(r => '"' + r[0] + '"').join(', ') + ']\\n    y-axis "Value"\\n    bar [' + rows.map(r => r[1]).join(', ') + ']\\n```\\n';
    }
    _downloadText(md, title + '.md', 'text/markdown');
    return;
  }

  if (format === 'fods' || format === 'excel') {
    if (!rows.length) { alert('No data to export'); return; }
    let xml = '<?xml version="1.0" encoding="UTF-8"?>\\n';
    xml += '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" ';
    xml += 'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" ';
    xml += 'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" ';
    xml += 'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" ';
    xml += 'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" ';
    xml += 'office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.spreadsheet">\\n';
    xml += '<office:body><office:spreadsheet><table:table table:name="' + title + '">\\n';
    xml += '<table:table-row>';
    headers.forEach(h => { xml += '<table:table-cell><text:p>' + String(h).replace(/&/g,'&amp;').replace(/</g,'&lt;') + '</text:p></table:table-cell>'; });
    xml += '</table:table-row>\\n';
    rows.forEach(r => {
      xml += '<table:table-row>';
      r.forEach((c, ci) => {
        if (typeof c === 'number') {
          xml += '<table:table-cell table:value-type="float" table:value="' + c + '"><text:p>' + c + '</text:p></table:table-cell>';
        } else {
          xml += '<table:table-cell><text:p>' + String(c).replace(/&/g,'&amp;').replace(/</g,'&lt;') + '</text:p></table:table-cell>';
        }
      });
      xml += '</table:table-row>\\n';
    });
    xml += '</table:table></office:spreadsheet></office:body></office:document>';
    const ext = format === 'excel' ? '.fods' : '.fods';
    _downloadText(xml, title + ext, 'application/vnd.oasis.opendocument.spreadsheet');
    return;
  }
}

let _chartNavTimeout = null;
document.addEventListener('mousemove', function(e) {
  if (S.fullscreenWidgetIdx === null) return;
  const nav = document.getElementById('widget-chart-nav');
  if (!nav) return;
  const page = S.dashboards[S.currentDashPage];
  if (!page || page.widgets.length <= 1) return;
  if (e.clientY > window.innerHeight - 60) {
    nav.classList.add('nav-visible');
    if (_chartNavTimeout) { clearTimeout(_chartNavTimeout); _chartNavTimeout = null; }
  } else {
    if (!_chartNavTimeout) {
      _chartNavTimeout = setTimeout(() => { nav.classList.remove('nav-visible'); _chartNavTimeout = null; }, 800);
    }
  }
});

/* ── Workflows ─────────────────────────────────────────── */
let _wfSelected = null;
let _wfData = [];

async function loadWorkflows() {
  try {
    const r = await fetch('/api/workflows');
    const d = await r.json();
    _wfData = d.workflows || [];
    wfRenderList(_wfData);
    if (_wfData.length > 0) {
      const sel = _wfSelected || _wfData[0].id;
      wfSelectWorkflow(sel);
    } else {
      document.getElementById('wf-detail-area').innerHTML =
        '<p style="color:var(--fg-dim);margin-top:24px">No workflows yet. Click <b>+ New Workflow</b> to create one.</p>';
    }
  } catch (e) {
    console.error('loadWorkflows:', e);
  }
}

function wfRenderList(workflows) {
  const tbody = document.getElementById('wf-list-body');
  tbody.innerHTML = workflows.map(wf => {
    const stepCount = (wf.steps || []).length;
    const sched = wf.schedule || '—';
    const badge = wf.enabled !== false
      ? '<span class="wf-badge enabled">enabled</span>'
      : '<span class="wf-badge disabled">disabled</span>';
    const mod = wf.modified ? new Date(wf.modified).toLocaleDateString() : '—';
    const cls = wf.id === _wfSelected ? ' class="selected"' : '';
    return `<tr${cls} onclick="wfSelectWorkflow('${wf.id}')">
      <td>${wf.name}</td><td>${stepCount}</td><td><code>${sched}</code></td>
      <td>${badge}</td><td>${mod}</td></tr>`;
  }).join('');
}

async function wfSelectWorkflow(id) {
  _wfSelected = id;
  document.querySelectorAll('#wf-list-body tr').forEach(tr => {
    tr.classList.toggle('selected', tr.onclick && tr.onclick.toString().includes(id));
  });
  try {
    const r = await fetch('/api/workflows/' + id);
    const d = await r.json();
    if (d.ok !== false) wfRenderDetail(d);
  } catch (e) {
    console.error('wfSelectWorkflow:', e);
  }
}

function wfRenderDetail(wf) {
  const area = document.getElementById('wf-detail-area');
  const steps = (wf.steps || []).map(s => {
    const meta = [];
    if (s.timeout) meta.push('timeout: ' + s.timeout + 's');
    if (s.on_error && s.on_error !== 'stop') meta.push('on_error: ' + s.on_error);
    return `<li><span class="step-type">${s.type || 'shell'}</span>
      <span class="step-cmd">${s.command || ''} ${(s.args || []).join(' ')}</span>
      ${s.description ? '<span class="step-meta">' + s.description + '</span>' : ''}
      ${meta.length ? '<span class="step-meta">' + meta.join(' · ') + '</span>' : ''}
    </li>`;
  }).join('');
  const tags = (wf.tags || []).map(t => '<code>' + t + '</code>').join(' ');
  area.innerHTML = `<div class="wf-detail">
    <h3>${wf.name}</h3>
    <div class="wf-desc">${wf.description || ''}</div>
    <div class="wf-meta">
      <span>Schedule: <b>${wf.schedule || 'none'}</b></span>
      <span>ID: <code>${wf.id}</code></span>
      ${tags ? '<span>Tags: ' + tags + '</span>' : ''}
      <span>Created: ${wf.created ? new Date(wf.created).toLocaleString() : '—'}</span>
      <span>Modified: ${wf.modified ? new Date(wf.modified).toLocaleString() : '—'}</span>
    </div>
    <ol class="wf-steps-list">${steps || '<li style="color:var(--fg-dim)">No steps defined</li>'}</ol>
    <div class="wf-actions">
      <button class="wf-btn primary" onclick="wfRunWorkflow('${wf.id}')">▶ Run</button>
      <button class="wf-btn" onclick="wfShowEditModal('${wf.id}')">Edit</button>
      <button class="wf-btn" onclick="wfToggleWorkflow('${wf.id}')">${wf.enabled !== false ? 'Disable' : 'Enable'}</button>
      <button class="wf-btn" onclick="wfExportWorkflow('${wf.id}')">Export</button>
      <button class="wf-btn danger" onclick="wfDeleteWorkflow('${wf.id}')">Delete</button>
    </div>
  </div>`;
}

function wfShowCreateModal() {
  const ov = document.createElement('div');
  ov.className = 'wf-modal-overlay';
  ov.id = 'wf-modal';
  ov.innerHTML = `<div class="wf-modal">
    <h3>Create Workflow</h3>
    <label>Name</label>
    <input id="wf-f-name" placeholder="My workflow">
    <label>Description</label>
    <textarea id="wf-f-desc" placeholder="What this workflow does"></textarea>
    <label>Schedule (cron expression, optional)</label>
    <input id="wf-f-sched" placeholder="0 6 * * *">
    <label>Tags (comma-separated)</label>
    <input id="wf-f-tags" placeholder="finance, daily">
    <div id="wf-step-editor"><label>Steps</label>
      <div id="wf-step-rows"></div>
      <button class="wf-btn" type="button" onclick="wfAddStepRow()">+ Add Step</button>
    </div>
    <div class="wf-modal-actions">
      <button class="wf-btn" onclick="wfCloseModal()">Cancel</button>
      <button class="wf-btn primary" onclick="wfCreateWorkflow()">Create</button>
    </div>
  </div>`;
  document.body.appendChild(ov);
  ov.querySelector('#wf-f-name').focus();
}

function wfAddStepRow(type, command, args, onError, timeout, desc) {
  const rows = document.getElementById('wf-step-rows');
  const idx = rows.children.length;
  const div = document.createElement('div');
  div.style.cssText = 'display:flex;gap:6px;margin-bottom:6px;align-items:center;flex-wrap:wrap';
  div.innerHTML = `
    <select class="wf-s-type" style="width:110px">
      <option value="hledger"${type==='hledger'?' selected':''}>hledger</option>
      <option value="shell"${type==='shell'?' selected':''}>shell</option>
      <option value="ai_command"${type==='ai_command'?' selected':''}>ai_command</option>
      <option value="builtin"${type==='builtin'?' selected':''}>builtin</option>
    </select>
    <input class="wf-s-cmd" placeholder="command" value="${command||''}" style="flex:1;min-width:120px">
    <input class="wf-s-args" placeholder="args (space-separated)" value="${(args||[]).join(' ')}" style="flex:1;min-width:100px">
    <select class="wf-s-onerr" style="width:90px">
      <option value="stop"${onError==='stop'?' selected':''}>stop</option>
      <option value="continue"${onError==='continue'?' selected':''}>continue</option>
      <option value="retry"${onError==='retry'?' selected':''}>retry</option>
    </select>
    <input class="wf-s-timeout" type="number" placeholder="timeout" value="${timeout||''}" style="width:70px">
    <input class="wf-s-desc" placeholder="description" value="${desc||''}" style="flex:1;min-width:100px">
    <button class="wf-btn danger" onclick="this.parentElement.remove()" style="padding:2px 8px" title="Remove">✕</button>`;
  rows.appendChild(div);
}

function wfCollectSteps() {
  const rows = document.getElementById('wf-step-rows');
  if (!rows) return [];
  return Array.from(rows.children).map(div => {
    const step = {
      type: div.querySelector('.wf-s-type').value,
      command: div.querySelector('.wf-s-cmd').value.trim(),
    };
    const argsVal = div.querySelector('.wf-s-args').value.trim();
    if (argsVal) step.args = argsVal.split(/\s+/);
    const oe = div.querySelector('.wf-s-onerr').value;
    if (oe !== 'stop') step.on_error = oe;
    const to = div.querySelector('.wf-s-timeout').value;
    if (to) step.timeout = parseInt(to);
    const d = div.querySelector('.wf-s-desc').value.trim();
    if (d) step.description = d;
    return step;
  }).filter(s => s.command);
}

async function wfCreateWorkflow() {
  const name = document.getElementById('wf-f-name').value.trim();
  if (!name) { toast('Name is required'); return; }
  const body = { name };
  const desc = document.getElementById('wf-f-desc').value.trim();
  if (desc) body.description = desc;
  const sched = document.getElementById('wf-f-sched').value.trim();
  if (sched) body.schedule = sched;
  const tags = document.getElementById('wf-f-tags').value.trim();
  if (tags) body.tags = tags.split(',').map(t => t.trim()).filter(Boolean);
  const steps = wfCollectSteps();
  if (steps.length) body.steps = steps;
  try {
    const r = await fetch('/api/workflows', { method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
    const d = await r.json();
    if (d.ok === false) { toast(d.error || 'Create failed'); return; }
    wfCloseModal();
    _wfSelected = d.id;
    loadWorkflows();
    toast('Workflow created');
  } catch (e) { toast('Error: ' + e.message); }
}

async function wfShowEditModal(id) {
  try {
    const r = await fetch('/api/workflows/' + id);
    const wf = await r.json();
    if (wf.ok === false) { toast(wf.error); return; }
    const ov = document.createElement('div');
    ov.className = 'wf-modal-overlay';
    ov.id = 'wf-modal';
    ov.innerHTML = `<div class="wf-modal">
      <h3>Edit Workflow</h3>
      <label>Name</label>
      <input id="wf-f-name" value="${wf.name}">
      <label>Description</label>
      <textarea id="wf-f-desc">${wf.description || ''}</textarea>
      <label>Schedule (cron)</label>
      <input id="wf-f-sched" value="${wf.schedule || ''}">
      <label>Tags</label>
      <input id="wf-f-tags" value="${(wf.tags || []).join(', ')}">
      <label>Enabled</label>
      <select id="wf-f-enabled">
        <option value="true"${wf.enabled!==false?' selected':''}>Yes</option>
        <option value="false"${wf.enabled===false?' selected':''}>No</option>
      </select>
      <div id="wf-step-editor"><label>Steps</label>
        <div id="wf-step-rows"></div>
        <button class="wf-btn" type="button" onclick="wfAddStepRow()">+ Add Step</button>
      </div>
      <div class="wf-modal-actions">
        <button class="wf-btn" onclick="wfCloseModal()">Cancel</button>
        <button class="wf-btn primary" onclick="wfSaveWorkflow('${id}')">Save</button>
      </div>
    </div>`;
    document.body.appendChild(ov);
    (wf.steps || []).forEach(s =>
      wfAddStepRow(s.type, s.command, s.args, s.on_error, s.timeout, s.description));
  } catch (e) { toast('Error: ' + e.message); }
}

async function wfSaveWorkflow(id) {
  const body = {
    name: document.getElementById('wf-f-name').value.trim(),
    description: document.getElementById('wf-f-desc').value.trim(),
    schedule: document.getElementById('wf-f-sched').value.trim() || null,
    tags: document.getElementById('wf-f-tags').value.trim()
      ? document.getElementById('wf-f-tags').value.split(',').map(t => t.trim()).filter(Boolean) : [],
    enabled: document.getElementById('wf-f-enabled').value === 'true',
    steps: wfCollectSteps(),
  };
  try {
    const r = await fetch('/api/workflows/' + id, { method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
    const d = await r.json();
    if (d.ok === false) { toast(d.error || 'Save failed'); return; }
    wfCloseModal();
    loadWorkflows();
    toast('Workflow saved');
  } catch (e) { toast('Error: ' + e.message); }
}

async function wfDeleteWorkflow(id) {
  if (!confirm('Delete this workflow?')) return;
  try {
    const r = await fetch('/api/workflows/' + id, { method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({_action: 'delete'}) });
    const d = await r.json();
    if (d.ok === false) { toast(d.error || 'Delete failed'); return; }
    _wfSelected = null;
    loadWorkflows();
    toast('Workflow deleted');
  } catch (e) { toast('Error: ' + e.message); }
}

async function wfRunWorkflow(id) {
  const out = document.getElementById('wf-run-output');
  out.style.display = 'block';
  out.textContent = 'Running workflow...\n';
  try {
    const r = await fetch('/api/workflows/' + id + '/run', { method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: '{}' });
    const d = await r.json();
    if (d.ok === false) {
      out.textContent += 'ERROR: ' + (d.error || 'Run failed') + '\n';
      return;
    }
    out.textContent = '';
    if (d.summary) out.textContent += d.summary + '\n';
    if (d.output) out.textContent += d.output;
    if (d.steps) {
      d.steps.forEach((s, i) => {
        const icon = s.success ? '✓' : '✗';
        out.textContent += `${icon} Step ${i+1}: ${s.command || s.type} — ${s.success ? 'OK' : 'FAILED'}\n`;
        if (s.output) out.textContent += '  ' + s.output.trim().split('\n').join('\n  ') + '\n';
        if (s.error) out.textContent += '  ERROR: ' + s.error + '\n';
      });
    }
    toast('Workflow completed');
  } catch (e) {
    out.textContent += 'ERROR: ' + e.message + '\n';
  }
}

async function wfToggleWorkflow(id) {
  try {
    const r = await fetch('/api/workflows/' + id + '/toggle', { method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: '{}' });
    const d = await r.json();
    if (d.ok === false) { toast(d.error || 'Toggle failed'); return; }
    loadWorkflows();
    toast(d.enabled ? 'Workflow enabled' : 'Workflow disabled');
  } catch (e) { toast('Error: ' + e.message); }
}

function wfExportWorkflow(id) {
  const a = document.createElement('a');
  a.href = '/api/workflows/' + id + '/export';
  a.download = 'workflow-' + id + '.json';
  a.click();
}

function wfImportWorkflow() {
  const ov = document.createElement('div');
  ov.className = 'wf-modal-overlay';
  ov.id = 'wf-modal';
  ov.innerHTML = `<div class="wf-modal">
    <h3>Import Workflow</h3>
    <label>Paste workflow JSON</label>
    <textarea id="wf-import-json" rows="10" placeholder='{"name": "...", "steps": [...]}'></textarea>
    <p style="color:var(--fg-dim);font-size:12px;margin:8px 0 0">Or use <code>hl workflow import file.json</code> from the CLI.</p>
    <div class="wf-modal-actions">
      <button class="wf-btn" onclick="wfCloseModal()">Cancel</button>
      <button class="wf-btn primary" onclick="wfDoImport()">Import</button>
    </div>
  </div>`;
  document.body.appendChild(ov);
  ov.querySelector('#wf-import-json').focus();
}

async function wfDoImport() {
  const raw = document.getElementById('wf-import-json').value.trim();
  if (!raw) { toast('Paste workflow JSON first'); return; }
  let data;
  try { data = JSON.parse(raw); } catch { toast('Invalid JSON'); return; }
  if (!data.name) { toast('Workflow must have a name'); return; }
  try {
    const r = await fetch('/api/workflows', { method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data) });
    const d = await r.json();
    if (d.ok === false) { toast(d.error || 'Import failed'); return; }
    wfCloseModal();
    _wfSelected = d.id;
    loadWorkflows();
    toast('Workflow imported');
  } catch (e) { toast('Error: ' + e.message); }
}

function wfCloseModal() {
  const m = document.getElementById('wf-modal');
  if (m) m.remove();
}

/* ── Init ──────────────────────────────────────────────── */
async function init() {
  loadDashboardConfig();
  loadLocalSettings();
  initDateInputs();
  await Promise.all([loadStatus(), loadAccounts()]);
  applyTimePeriod();
  switchView(S.view);
  updateSortButtons();
  history.replaceState(_viewState(), '');
  if (typeof EventSource !== 'undefined') {
    var es = new EventSource('/api/events');
    es.onmessage = function(e) {
      try {
        var d = JSON.parse(e.data);
        if (d.type === 'reload') {
          loadStatus();
          switchView(S.view);
        }
      } catch(_) {}
    };
    es.onerror = function() {
      setTimeout(function() {
        if (es.readyState === 2) {
          es = new EventSource('/api/events');
        }
      }, 5000);
    };
  }
}

init();
</script>
</body>
</html>"""
