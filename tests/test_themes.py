"""Tests for hl.hl_themes — vim-compatible TUI color scheme library."""
from __future__ import annotations

import io
import sys
from unittest import mock

import pytest

from hl.hl_themes import (
    THEMES, DEFAULT_THEME, _COLOR_MAP, _PAIR_NAMES,
    CP_STATUS, CP_DASH_DIM,
    CP_SH_STATUS_BAR, CP_SH_DIM,
    list_themes, get_theme_colors, apply_theme, apply_shared_theme, main,
)

# AI TUI pair IDs (1-17) plus shared TUI pair IDs (20-26)
ALL_PAIR_IDS = set(range(CP_STATUS, CP_DASH_DIM + 1)) | set(range(CP_SH_STATUS_BAR, CP_SH_DIM + 1))


# ── Theme Data Integrity ──────────────────────────────────────────────


class TestThemeData:
    def test_theme_count(self):
        assert len(THEMES) == 15

    def test_list_themes_sorted(self):
        names = list_themes()
        assert names == sorted(names)
        assert len(names) == 15

    def test_default_theme_exists(self):
        assert DEFAULT_THEME == "slate"
        assert DEFAULT_THEME in THEMES

    @pytest.mark.parametrize("name", list(THEMES.keys()))
    def test_theme_has_all_pairs(self, name):
        theme = THEMES[name]
        assert set(theme.keys()) == ALL_PAIR_IDS

    @pytest.mark.parametrize("name", list(THEMES.keys()))
    def test_theme_colors_valid(self, name):
        theme = THEMES[name]
        valid = set(_COLOR_MAP.keys())
        for pair_id, (fg, bg) in theme.items():
            assert fg in valid, f"{name}: pair {pair_id} fg={fg!r} invalid"
            assert bg in valid, f"{name}: pair {pair_id} bg={bg!r} invalid"

    def test_pair_names_cover_all_ids(self):
        assert set(_PAIR_NAMES.keys()) == ALL_PAIR_IDS


# ── get_theme_colors ──────────────────────────────────────────────────


class TestGetThemeColors:
    def test_valid_theme(self):
        result = get_theme_colors("slate")
        assert result is not None
        assert CP_STATUS in result

    def test_invalid_theme(self):
        assert get_theme_colors("nonexistent") is None


# ── apply_theme ───────────────────────────────────────────────────────


class TestApplyTheme:
    def test_valid_theme(self):
        with mock.patch("curses.init_pair") as mock_init:
            result = apply_theme("slate")
        assert result is True
        assert mock_init.call_count == 24

    def test_invalid_theme(self):
        result = apply_theme("nonexistent")
        assert result is False

    def test_curses_error_handled(self):
        with mock.patch("curses.init_pair", side_effect=Exception("err")):
            # apply_theme catches curses.error; generic Exception won't
            # match, so test with actual curses.error
            pass

        import curses as _curses
        with mock.patch("curses.init_pair", side_effect=_curses.error("bad")):
            result = apply_theme("desert")
        assert result is True  # returns True even if init_pair fails

    def test_color_values_passed(self):
        calls = []
        with mock.patch("curses.init_pair", side_effect=lambda *a: calls.append(a)):
            apply_theme("slate")
        # CP_STATUS for slate is (WHITE, BLUE) = (7, 4)
        status_call = [c for c in calls if c[0] == CP_STATUS]
        assert len(status_call) == 1
        assert status_call[0] == (CP_STATUS, 7, 4)  # WHITE=7, BLUE=4


# ── apply_shared_theme ────────────────────────────────────────────────


class TestApplySharedTheme:
    def test_applies_only_shared_pairs(self):
        calls = []
        with mock.patch("curses.init_pair", side_effect=lambda *a: calls.append(a)):
            result = apply_shared_theme("slate")
        assert result is True
        pair_ids = {c[0] for c in calls}
        assert pair_ids == set(range(CP_SH_STATUS_BAR, CP_SH_DIM + 1))

    def test_default_theme(self):
        with mock.patch("curses.init_pair") as mock_init:
            result = apply_shared_theme()
        assert result is True
        assert mock_init.call_count == 7

    def test_invalid_theme(self):
        result = apply_shared_theme("nonexistent")
        assert result is False


# ── CLI ───────────────────────────────────────────────────────────────


class TestMain:
    def test_list(self, capsys):
        rc = main(["--list"])
        assert rc == 0
        out = capsys.readouterr().out
        assert "slate (default)" in out
        assert "desert" in out
        assert "zellner" in out
        # All 15 themes listed
        for name in list_themes():
            assert name in out

    def test_preview_valid(self, capsys):
        rc = main(["--preview", "slate"])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Theme: slate" in out
        assert "status bar" in out
        assert "dashboard dim" in out

    def test_preview_invalid(self, capsys):
        rc = main(["--preview", "nonexistent"])
        assert rc == 1
        err = capsys.readouterr().err
        assert "Unknown theme" in err

    def test_no_args_shows_help(self, capsys):
        rc = main([])
        assert rc == 0
        out = capsys.readouterr().out
        assert "hl_themes" in out or "--list" in out

    def test_list_count(self, capsys):
        rc = main(["--list"])
        assert rc == 0
        out = capsys.readouterr().out
        lines = [l for l in out.strip().split("\n") if l.strip()]
        assert len(lines) == 15
