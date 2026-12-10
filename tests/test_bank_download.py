"""Tests for hl.hl_bank_download — automated bank CSV download."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import textwrap
from datetime import date
from unittest.mock import MagicMock, call, patch

import pytest

# Ensure lib/ is on the path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

import yaml

from hl.hl_bank_download import (
    BankDownloadError,
    DEFAULT_SELECTORS,
    ExportError,
    LoginError,
    PlaywrightError,
    _await_push_mfa,
    _display_available,
    _last_transaction_date,
    _load_bank_config_yaml,
    _load_institutions,
    _notify_desktop,
    _parse_date,
    _prompt_date,
    _prompt_if_missing,
    _prompt_select,
    load_bank_config,
)


# ── Display detection ─────────────────────────────────────────────


class TestDisplayAvailable:
    def test_darwin_always_true(self):
        with patch("hl.hl_bank_download.sys") as mock_sys:
            mock_sys.platform = "darwin"
            assert _display_available() is True

    def test_win32_always_true(self):
        with patch("hl.hl_bank_download.sys") as mock_sys:
            mock_sys.platform = "win32"
            assert _display_available() is True

    def test_linux_with_display(self):
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False):
            mock_sys.platform = "linux"
            assert _display_available() is True

    def test_linux_with_wayland(self):
        env = {"WAYLAND_DISPLAY": "wayland-0"}
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch.dict(os.environ, env, clear=False):
            mock_sys.platform = "linux"
            os.environ.pop("DISPLAY", None)
            assert _display_available() is True

    def test_linux_no_display(self):
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch.dict(os.environ, {}, clear=True):
            mock_sys.platform = "linux"
            assert _display_available() is False


# ── Exception hierarchy ──────────────────────────────────────────────


class TestExceptionHierarchy:
    def test_login_error_is_bank_download_error(self):
        assert issubclass(LoginError, BankDownloadError)

    def test_export_error_is_bank_download_error(self):
        assert issubclass(ExportError, BankDownloadError)

    def test_login_error_catchable_as_base(self):
        with pytest.raises(BankDownloadError):
            raise LoginError("bad credentials")

    def test_export_error_catchable_as_base(self):
        with pytest.raises(BankDownloadError):
            raise ExportError("download failed")

    def test_login_error_message(self):
        exc = LoginError("Login failed")
        assert str(exc) == "Login failed"


# ── Date parsing ─────────────────────────────────────────────────────


class TestParseDate:
    def test_valid_date(self):
        result = _parse_date("2026-03-01")
        assert result == date(2026, 3, 1)

    def test_valid_date_end_of_year(self):
        result = _parse_date("2025-12-31")
        assert result == date(2025, 12, 31)

    def test_invalid_format(self):
        with pytest.raises(argparse.ArgumentTypeError, match="Invalid date"):
            _parse_date("03/01/2026")

    def test_invalid_date_value(self):
        with pytest.raises(argparse.ArgumentTypeError, match="Invalid date"):
            _parse_date("2026-13-01")

    def test_empty_string(self):
        with pytest.raises(argparse.ArgumentTypeError, match="Invalid date"):
            _parse_date("")

    def test_partial_date(self):
        with pytest.raises(argparse.ArgumentTypeError, match="Invalid date"):
            _parse_date("2026-03")




# ── YAML config loading ─────────────────────────────────────────────


class TestLoadBankConfigYaml:
    def _write_yaml(self, tmp_path, data: dict) -> str:
        cfg_file = tmp_path / "import.yaml"
        cfg_file.write_text(yaml.dump(data, default_flow_style=False))
        return str(cfg_file)

    def test_defaults_when_no_download_section(self, tmp_path):
        path = self._write_yaml(tmp_path, {"downloads_dir": "import"})
        cfg = _load_bank_config_yaml(path)
        assert cfg["bank_url"] == ""
        assert cfg["bank_username"] == ""
        assert cfg["bank_date_format"] == "%m/%d/%Y"
        assert cfg["selectors"] == DEFAULT_SELECTORS
        assert cfg["nav_steps"] == []
        assert cfg["output_dir"] == "import"

    def test_reads_download_settings(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "download": {
                "bank_url": "https://mybank.com",
                "bank_username": "jdoe",
                "bank_date_format": "%Y-%m-%d",
            }
        })
        cfg = _load_bank_config_yaml(path)
        assert cfg["bank_url"] == "https://mybank.com"
        assert cfg["bank_username"] == "jdoe"
        assert cfg["bank_date_format"] == "%Y-%m-%d"

    def test_selectors_merge_with_defaults(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "download": {
                "selectors": {"username_field": "#myuser", "custom": ".new"}
            }
        })
        cfg = _load_bank_config_yaml(path)
        assert cfg["selectors"]["username_field"] == "#myuser"
        assert cfg["selectors"]["custom"] == ".new"
        assert cfg["selectors"]["password_field"] == DEFAULT_SELECTORS["password_field"]

    def test_nav_steps_list(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "download": {
                "nav_steps": ["#accounts-link", "#export-btn"]
            }
        })
        cfg = _load_bank_config_yaml(path)
        assert cfg["nav_steps"] == ["#accounts-link", "#export-btn"]

    def test_load_bank_config_dispatches_yaml(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "downloads_dir": "staging",
            "download": {"bank_url": "https://example.com"},
        })
        cfg = load_bank_config(path)
        assert cfg["bank_url"] == "https://example.com"
        assert cfg["output_dir"] == "staging"

    def test_default_selectors_has_search_submit(self):
        assert "search_submit" in DEFAULT_SELECTORS
        assert DEFAULT_SELECTORS["search_submit"] == ""

    def test_default_selectors_has_download_format(self):
        assert "download_format" in DEFAULT_SELECTORS
        assert DEFAULT_SELECTORS["download_format"] == ""

    def test_default_selectors_has_post_login_element(self):
        assert "post_login_element" in DEFAULT_SELECTORS
        assert DEFAULT_SELECTORS["post_login_element"] == ""

    def test_search_submit_loaded_from_yaml(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "download": {
                "selectors": {"search_submit": "#search-btn"}
            }
        })
        cfg = _load_bank_config_yaml(path)
        assert cfg["selectors"]["search_submit"] == "#search-btn"


# ── Interactive prompts ──────────────────────────────────────────────


class TestPromptIfMissing:
    def test_returns_value_when_present(self):
        assert _prompt_if_missing("hello", "Test") == "hello"

    def test_prompts_when_empty(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda prompt: "user_input")
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: True))
        assert _prompt_if_missing("", "Username") == "user_input"

    def test_exits_when_not_tty(self, monkeypatch):
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: False))
        with pytest.raises(SystemExit):
            _prompt_if_missing("", "Username")

    def test_secret_uses_getpass(self, monkeypatch):
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: True))
        monkeypatch.setattr("hl.hl_bank_download.getpass.getpass", lambda prompt: "s3cret")
        assert _prompt_if_missing("", "Password", secret=True) == "s3cret"


# ── Argument parser ──────────────────────────────────────────────────


class TestBuildParser:
    @pytest.fixture
    def parser(self):
        from hl.hl_bank_download import _build_parser
        return _build_parser()

    def test_begin_defaults_none(self, parser):
        args = parser.parse_args([])
        assert args.begin is None

    def test_begin_parsed(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01"])
        assert args.begin == date(2026, 3, 1)

    def test_end_defaults_none(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01"])
        assert args.end is None

    def test_end_parsed(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "--end", "2026-03-15"])
        assert args.end == date(2026, 3, 15)

    def test_headless_flag(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "--headless"])
        assert args.headless is True

    def test_default_no_headless(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01"])
        assert args.headless is False

    def test_dry_run_flag(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "--dry-run"])
        assert args.dry_run is True

    def test_verbose_flag(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "-v"])
        assert args.verbose is True

    def test_timeout_default(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01"])
        assert args.timeout == 30

    def test_slow_mo_default(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01"])
        assert args.slow_mo == 0

    def test_url_override(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "--url", "https://other.bank"])
        assert args.url == "https://other.bank"

    def test_username_override(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "--username", "jdoe"])
        assert args.username == "jdoe"

    def test_selectors_override(self, parser):
        sel = '{"username_field": "#u"}'
        args = parser.parse_args(["--begin", "2026-03-01", "--selectors", sel])
        assert args.selectors == sel

    def test_nav_steps_override(self, parser):
        steps = '["#link1", "#link2"]'
        args = parser.parse_args(["--begin", "2026-03-01", "--nav-steps", steps])
        assert args.nav_steps == steps

    def test_output_dir(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "--output", "/tmp/dl"])
        assert args.output == "/tmp/dl"

    def test_config_path(self, parser):
        args = parser.parse_args(["--begin", "2026-03-01", "--config", "/etc/my.ini"])
        assert args.config == "/etc/my.ini"


# ── Browser helper unit tests (mocked Playwright) ───────────────────


class TestLoginErrorDetection:
    def test_login_raises_on_error_visible(self):
        from hl.hl_bank_download import _login

        mock_page = MagicMock()
        # wait_for_selector succeeds (login form found)
        mock_page.wait_for_selector.return_value = MagicMock()
        # is_visible returns True for the login_error selector
        mock_page.is_visible.return_value = True

        with pytest.raises(LoginError, match="Login failed"):
            _login(
                mock_page,
                "user",
                "wrong_pass",
                DEFAULT_SELECTORS,
                timeout=10,
            )

        mock_page.fill.assert_any_call(DEFAULT_SELECTORS["username_field"], "user")
        mock_page.fill.assert_any_call(DEFAULT_SELECTORS["password_field"], "wrong_pass")
        mock_page.click.assert_called_once_with(DEFAULT_SELECTORS["login_button"])

    def test_login_skips_when_already_authenticated(self):
        from hl.hl_bank_download import _login

        mock_page = MagicMock()
        # wait_for_selector raises (login form never appeared)
        mock_page.wait_for_selector.side_effect = PlaywrightError("Timeout")

        _login(mock_page, "user", "pass", DEFAULT_SELECTORS, timeout=10)

        mock_page.fill.assert_not_called()
        mock_page.click.assert_not_called()

    def test_login_succeeds_when_no_error(self):
        from hl.hl_bank_download import _login

        mock_page = MagicMock()
        # wait_for_selector succeeds (login form found)
        mock_page.wait_for_selector.return_value = MagicMock()
        # is_visible returns False for the login_error selector
        mock_page.is_visible.return_value = False

        _login(mock_page, "user", "pass", DEFAULT_SELECTORS, timeout=10)

        mock_page.fill.assert_any_call(DEFAULT_SELECTORS["username_field"], "user")
        mock_page.click.assert_called_once_with(DEFAULT_SELECTORS["login_button"])


class TestHandleMfa:
    def test_no_mfa_when_field_not_visible(self):
        from hl.hl_bank_download import _handle_mfa

        mock_page = MagicMock()
        mock_page.is_visible.return_value = False

        _handle_mfa(mock_page, DEFAULT_SELECTORS, timeout=10)
        mock_page.fill.assert_not_called()

    def test_no_mfa_when_selector_empty(self):
        from hl.hl_bank_download import _handle_mfa

        mock_page = MagicMock()
        sels = dict(DEFAULT_SELECTORS)
        sels["mfa_field"] = ""

        _handle_mfa(mock_page, sels, timeout=10)
        mock_page.is_visible.assert_not_called()


class TestAwaitHumanChallenge:
    def test_skipped_when_no_selector(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        sels = dict(DEFAULT_SELECTORS)
        sels["post_login_element"] = ""

        _await_human_challenge(mock_page, sels, headed=True, timeout=10)
        mock_page.wait_for_selector.assert_not_called()

    def test_skipped_when_selector_missing(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        sels = {k: v for k, v in DEFAULT_SELECTORS.items()
                if k != "post_login_element"}

        _await_human_challenge(mock_page, sels, headed=True, timeout=10)
        mock_page.wait_for_selector.assert_not_called()

    def test_no_pause_when_element_visible_immediately(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.return_value = MagicMock()
        sels = dict(DEFAULT_SELECTORS)
        sels["post_login_element"] = "#dashboard-heading"

        _await_human_challenge(mock_page, sels, headed=True, timeout=10)
        mock_page.wait_for_selector.assert_called_once_with(
            "#dashboard-heading", state="visible", timeout=8000)

    def test_pauses_headed_and_succeeds(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = [
            PlaywrightError("Timeout"),
            MagicMock(),
        ]
        mock_page.is_visible.return_value = False
        mock_page.url = "https://bank.com/signin"
        sels = dict(DEFAULT_SELECTORS)
        sels["post_login_element"] = "#dashboard-heading"

        _await_human_challenge(mock_page, sels, headed=True, timeout=10)
        assert mock_page.wait_for_selector.call_count == 2
        calls = mock_page.wait_for_selector.call_args_list
        assert calls[0] == call(
            "#dashboard-heading", state="visible", timeout=8000)
        assert calls[1] == call(
            "#dashboard-heading", state="visible", timeout=300000)

    def test_raises_when_headless_and_challenge(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = PlaywrightError("Timeout")
        mock_page.is_visible.return_value = False
        mock_page.url = "https://bank.com/signin"
        sels = dict(DEFAULT_SELECTORS)
        sels["post_login_element"] = "#dashboard-heading"

        with pytest.raises(LoginError, match="headless"):
            _await_human_challenge(
                mock_page, sels, headed=False, timeout=10)
        mock_page.wait_for_selector.assert_called_once()

    def test_raises_on_timeout(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = [
            PlaywrightError("Timeout"),
            PlaywrightError("Timeout"),
        ]
        mock_page.is_visible.return_value = False
        mock_page.url = "https://bank.com/signin"
        sels = dict(DEFAULT_SELECTORS)
        sels["post_login_element"] = "#dashboard-heading"

        with pytest.raises(LoginError, match="Timed out"):
            _await_human_challenge(
                mock_page, sels, headed=True, timeout=10)
        assert mock_page.wait_for_selector.call_count == 2

    def test_no_challenge_when_login_form_still_visible(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = PlaywrightError("Timeout")
        mock_page.is_visible.return_value = True
        sels = dict(DEFAULT_SELECTORS)
        sels["post_login_element"] = "#dashboard-heading"

        _await_human_challenge(mock_page, sels, headed=False, timeout=10)
        mock_page.wait_for_selector.assert_called_once()

    def test_no_challenge_when_url_looks_like_dashboard(self):
        from hl.hl_bank_download import _await_human_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = PlaywrightError("Timeout")
        mock_page.is_visible.return_value = False
        mock_page.url = "https://bank.com/accounts/dashboard"
        sels = dict(DEFAULT_SELECTORS)
        sels["post_login_element"] = "#dashboard-heading"

        _await_human_challenge(mock_page, sels, headed=False, timeout=10)
        mock_page.wait_for_selector.assert_called_once()


class TestAwaitPreLoginChallenge:
    def test_skipped_when_no_username_selector(self):
        from hl.hl_bank_download import _await_pre_login_challenge

        mock_page = MagicMock()
        sels = dict(DEFAULT_SELECTORS)
        sels["username_field"] = ""

        _await_pre_login_challenge(
            mock_page, sels, headed=True, timeout=10)
        mock_page.wait_for_selector.assert_not_called()

    def test_noop_when_login_form_visible(self):
        from hl.hl_bank_download import _await_pre_login_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.return_value = MagicMock()
        sels = dict(DEFAULT_SELECTORS)

        _await_pre_login_challenge(
            mock_page, sels, headed=True, timeout=10)
        mock_page.wait_for_selector.assert_called_once_with(
            "#username", state="visible", timeout=8000)

    def test_raises_when_headless_and_blocked(self):
        from hl.hl_bank_download import _await_pre_login_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = PlaywrightError("Timeout")
        sels = dict(DEFAULT_SELECTORS)

        with pytest.raises(LoginError, match="headless"):
            _await_pre_login_challenge(
                mock_page, sels, headed=False, timeout=10)

    def test_waits_for_human_in_headed_mode(self):
        from hl.hl_bank_download import _await_pre_login_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = [
            PlaywrightError("Timeout"),
            MagicMock(),
        ]
        sels = dict(DEFAULT_SELECTORS)

        _await_pre_login_challenge(
            mock_page, sels, headed=True, timeout=10)
        assert mock_page.wait_for_selector.call_count == 2

    def test_raises_on_timeout(self):
        from hl.hl_bank_download import _await_pre_login_challenge

        mock_page = MagicMock()
        mock_page.wait_for_selector.side_effect = [
            PlaywrightError("Timeout"),
            PlaywrightError("Timeout"),
        ]
        sels = dict(DEFAULT_SELECTORS)

        with pytest.raises(LoginError, match="Timed out"):
            _await_pre_login_challenge(
                mock_page, sels, headed=True, timeout=10)


class TestNavigateToExport:
    def test_no_steps_is_noop(self):
        from hl.hl_bank_download import _navigate_to_export

        mock_page = MagicMock()
        _navigate_to_export(mock_page, [], timeout=10)
        mock_page.click.assert_not_called()

    def test_clicks_each_step(self):
        from hl.hl_bank_download import _navigate_to_export

        mock_page = MagicMock()
        steps = ["#link-a", "#link-b", "#link-c"]
        _navigate_to_export(mock_page, steps, timeout=10)

        assert mock_page.click.call_count == 3
        mock_page.click.assert_any_call("#link-a")
        mock_page.click.assert_any_call("#link-b")
        mock_page.click.assert_any_call("#link-c")

    def test_waits_for_visible_before_click(self):
        from hl.hl_bank_download import _navigate_to_export

        mock_page = MagicMock()
        steps = ["#step-1", "#step-2"]
        _navigate_to_export(mock_page, steps, timeout=15)

        assert mock_page.wait_for_selector.call_count == 2
        mock_page.wait_for_selector.assert_any_call(
            "#step-1", state="visible", timeout=15000,
        )
        mock_page.wait_for_selector.assert_any_call(
            "#step-2", state="visible", timeout=15000,
        )

    def test_continues_when_networkidle_times_out(self):
        from hl.hl_bank_download import _navigate_to_export

        mock_page = MagicMock()
        mock_page.wait_for_load_state.side_effect = PlaywrightError(
            "Timeout 5000ms exceeded"
        )
        steps = ["#dropdown", "#option"]
        _navigate_to_export(mock_page, steps, timeout=10)

        assert mock_page.click.call_count == 2
        mock_page.click.assert_any_call("#dropdown")
        mock_page.click.assert_any_call("#option")


class TestSetDatesAndDownload:
    def test_dry_run_returns_none(self, tmp_path):
        from hl.hl_bank_download import _set_dates_and_download

        mock_page = MagicMock()
        result = _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=DEFAULT_SELECTORS,
            output_dir=tmp_path,
            timeout=30,
            dry_run=True,
        )
        assert result is None
        mock_page.click.assert_not_called()

    def test_fills_date_fields(self, tmp_path):
        from hl.hl_bank_download import _set_dates_and_download

        mock_page = MagicMock()
        _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=DEFAULT_SELECTORS,
            output_dir=tmp_path,
            timeout=30,
            dry_run=True,
        )
        mock_page.fill.assert_any_call(DEFAULT_SELECTORS["begin_date"], "03/01/2026")
        mock_page.fill.assert_any_call(DEFAULT_SELECTORS["end_date"], "03/09/2026")

    def test_search_submit_clicked_when_present(self, tmp_path):
        from hl.hl_bank_download import _set_dates_and_download

        mock_page = MagicMock()
        sels = {**DEFAULT_SELECTORS, "search_submit": "#search-btn"}
        _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=sels,
            output_dir=tmp_path,
            timeout=30,
            dry_run=True,
        )
        mock_page.click.assert_any_call("#search-btn")
        mock_page.wait_for_load_state.assert_any_call(
            "networkidle", timeout=30000,
        )

    def test_search_submit_skipped_when_empty(self, tmp_path):
        from hl.hl_bank_download import _set_dates_and_download

        mock_page = MagicMock()
        sels = {**DEFAULT_SELECTORS, "search_submit": ""}
        _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=sels,
            output_dir=tmp_path,
            timeout=30,
            dry_run=True,
        )
        mock_page.click.assert_not_called()
        mock_page.wait_for_load_state.assert_not_called()

    def test_download_format_two_step_click(self, tmp_path):
        """When download_format is set, download_button opens dropdown
        and download_format click triggers the actual download."""
        from hl.hl_bank_download import _set_dates_and_download

        mock_download = MagicMock()
        mock_download.suggested_filename = "export.csv"
        mock_download.save_as.side_effect = (
            lambda p: open(p, "w").write("data")
        )

        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
        mock_ctx.__exit__ = MagicMock(return_value=False)
        mock_ctx.value = mock_download

        mock_fmt_loc = MagicMock()
        mock_fmt_loc.count.return_value = 1
        mock_fmt_first = MagicMock()
        mock_fmt_loc.first = mock_fmt_first

        mock_page = MagicMock()
        mock_page.expect_download.return_value = mock_ctx
        mock_page.locator.return_value = mock_fmt_loc

        sels = {
            **DEFAULT_SELECTORS,
            "download_button": "#dl-btn",
            "download_format": "#fmt-spreadsheet",
        }
        result = _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=sels,
            output_dir=tmp_path,
            timeout=30,
            dry_run=False,
        )

        # download_button click still uses page.click()
        dl_btn_calls = [
            c for c in mock_page.click.call_args_list
            if c.args[0] == "#dl-btn"
        ]
        assert len(dl_btn_calls) == 1
        # download_format click uses locator().first.click()
        mock_page.locator.assert_called_with("#fmt-spreadsheet")
        mock_fmt_first.click.assert_called_once_with(
            no_wait_after=True,
        )
        mock_page.expect_download.assert_called_once()
        # wait_for_selector called for both selectors
        ws_calls = mock_page.wait_for_selector.call_args_list
        ws_sels = [c.args[0] for c in ws_calls]
        assert "#dl-btn" in ws_sels
        assert "#fmt-spreadsheet" in ws_sels
        assert result == tmp_path / "export.csv"

    def test_download_format_skipped_when_empty(self, tmp_path):
        """When download_format is empty, download_button click
        triggers the download directly inside expect_download."""
        from hl.hl_bank_download import _set_dates_and_download

        mock_download = MagicMock()
        mock_download.suggested_filename = "export.csv"
        mock_download.save_as.side_effect = (
            lambda p: open(p, "w").write("data")
        )

        mock_ctx = MagicMock()
        mock_ctx.__enter__ = MagicMock(return_value=mock_ctx)
        mock_ctx.__exit__ = MagicMock(return_value=False)
        mock_ctx.value = mock_download

        mock_page = MagicMock()
        mock_page.expect_download.return_value = mock_ctx

        sels = {
            **DEFAULT_SELECTORS,
            "download_button": "#dl-btn",
            "download_format": "",
        }
        result = _set_dates_and_download(
            mock_page,
            begin=date(2026, 3, 1),
            end=date(2026, 3, 9),
            date_format="%m/%d/%Y",
            selectors=sels,
            output_dir=tmp_path,
            timeout=30,
            dry_run=False,
        )

        mock_page.click.assert_called_once_with(
            "#dl-btn", no_wait_after=True,
        )
        mock_page.expect_download.assert_called_once()
        assert result == tmp_path / "export.csv"


# ── Institution config resolution ────────────────────────────────────


class TestInstitutionConfigResolution:
    """Bug fix: --institution + --account should resolve to YAML config."""

    def test_institution_config_found(self, tmp_path):
        """Config at etc/{inst}/{acct}.yaml is used when present."""
        inst_dir = tmp_path / "etc" / "mybank"
        inst_dir.mkdir(parents=True)
        cfg_file = inst_dir / "checking.yaml"
        cfg_file.write_text(yaml.dump({
            "download": {
                "bank_url": "https://mybank.example.com/login",
                "bank_username": "testuser",
            }
        }))

        from hl.hl_bank_download import _find_project_root, load_bank_config

        with patch("hl.hl_bank_download._find_project_root",
                   return_value=str(tmp_path)):
            args = argparse.Namespace(
                config=None,
                institution="mybank",
                account="checking",
            )
            config_path = args.config
            if config_path is None and args.institution and args.account:
                root = str(tmp_path)
                candidate = os.path.join(
                    root, "etc", args.institution,
                    f"{args.account}.yaml")
                if os.path.isfile(candidate):
                    config_path = candidate

            cfg = load_bank_config(config_path)
            assert cfg["bank_url"] == "https://mybank.example.com/login"
            assert cfg["bank_username"] == "testuser"

    def test_institution_config_missing_falls_back(self, tmp_path):
        """Falls back to default import.yaml when inst config missing."""
        fallback = tmp_path / "etc" / "import.yaml"
        fallback.parent.mkdir(parents=True, exist_ok=True)
        fallback.write_text(yaml.dump({
            "download": {"bank_url": "https://fallback.example.com"}
        }))

        with patch("hl.hl_bank_download._find_project_root",
                   return_value=str(tmp_path)):
            args = argparse.Namespace(
                config=None,
                institution="nobank",
                account="noacct",
            )
            config_path = args.config
            if config_path is None and args.institution and args.account:
                root = str(tmp_path)
                candidate = os.path.join(
                    root, "etc", args.institution,
                    f"{args.account}.yaml")
                if os.path.isfile(candidate):
                    config_path = candidate

            assert config_path is None
            cfg = load_bank_config(config_path)
            assert cfg["bank_url"] == "https://fallback.example.com"

    def test_explicit_config_overrides_institution(self, tmp_path):
        """--config takes precedence over --institution/--account."""
        explicit = tmp_path / "explicit.yaml"
        explicit.write_text(yaml.dump({
            "download": {"bank_url": "https://explicit.example.com"}
        }))
        inst_dir = tmp_path / "etc" / "other"
        inst_dir.mkdir(parents=True)
        (inst_dir / "acct.yaml").write_text(yaml.dump({
            "download": {"bank_url": "https://other.example.com"}
        }))

        args = argparse.Namespace(
            config=str(explicit),
            institution="other",
            account="acct",
        )
        config_path = args.config
        if config_path is None and args.institution and args.account:
            root = str(tmp_path)
            candidate = os.path.join(
                root, "etc", args.institution,
                f"{args.account}.yaml")
            if os.path.isfile(candidate):
                config_path = candidate

        cfg = load_bank_config(config_path)
        assert cfg["bank_url"] == "https://explicit.example.com"


# ── Login timeout uses caller-provided value ─────────────────────────


class TestLoginTimeout:
    """Bug fix: login wait uses timeout param, not hardcoded 10s."""

    def test_login_uses_caller_timeout(self):
        from hl.hl_bank_download import _login

        mock_page = MagicMock()
        mock_page.wait_for_selector.return_value = MagicMock()
        mock_page.is_visible.return_value = False

        _login(mock_page, "user", "pass", DEFAULT_SELECTORS, timeout=500)

        mock_page.wait_for_selector.assert_called_once()
        call_kwargs = mock_page.wait_for_selector.call_args
        assert call_kwargs[1]["timeout"] == 500_000

    def test_login_timeout_minimum_10s(self):
        from hl.hl_bank_download import _login

        mock_page = MagicMock()
        mock_page.wait_for_selector.return_value = MagicMock()
        mock_page.is_visible.return_value = False

        _login(mock_page, "user", "pass", DEFAULT_SELECTORS, timeout=5)

        call_kwargs = mock_page.wait_for_selector.call_args
        assert call_kwargs[1]["timeout"] == 10_000

    def test_login_timeout_default_30s(self):
        from hl.hl_bank_download import _login

        mock_page = MagicMock()
        mock_page.wait_for_selector.return_value = MagicMock()
        mock_page.is_visible.return_value = False

        _login(mock_page, "user", "pass", DEFAULT_SELECTORS, timeout=30)

        call_kwargs = mock_page.wait_for_selector.call_args
        assert call_kwargs[1]["timeout"] == 30_000


# ── Module-level checks ─────────────────────────────────────────────


class TestModuleAttributes:
    def test_version_defined(self):
        from hl.hl_bank_download import VERSION
        assert isinstance(VERSION, str)
        assert "." in VERSION

    def test_all_exports(self):
        import hl.hl_bank_download as mod
        for name in mod.__all__:
            assert hasattr(mod, name), f"__all__ lists '{name}' but it is not defined"

    def test_has_playwright_flag_exists(self):
        from hl.hl_bank_download import _HAS_PLAYWRIGHT
        assert isinstance(_HAS_PLAYWRIGHT, bool)


# ── _prompt_select ────────────────────────────────────────────────────


class TestPromptSelect:
    """Tests for the numbered-menu selection helper."""

    MULTI = [
        {"id": "alpha", "name": "Alpha Bank"},
        {"id": "beta", "name": "Beta Credit Union"},
        {"id": "gamma", "name": "Gamma Savings"},
    ]
    SINGLE = [{"id": "only", "name": "Only Option"}]

    def test_empty_options_returns_none(self):
        assert _prompt_select("Pick", []) is None

    def test_auto_select_single_option(self, capsys):
        result = _prompt_select("Institution", self.SINGLE, key="id", display="name")
        assert result == "only"
        out = capsys.readouterr().out
        assert "Auto-selected" in out
        assert "only" in out
        assert "Only Option" in out

    def test_auto_select_single_no_display(self, capsys):
        result = _prompt_select("Institution", [{"id": "solo"}])
        assert result == "solo"
        out = capsys.readouterr().out
        assert "Auto-selected" in out
        assert "solo" in out

    @patch("builtins.input", return_value="2")
    @patch("sys.stdin")
    def test_numeric_selection(self, mock_stdin, mock_input, capsys):
        mock_stdin.isatty.return_value = True
        result = _prompt_select("Pick", self.MULTI, key="id", display="name")
        assert result == "beta"

    @patch("builtins.input", return_value="gamma")
    @patch("sys.stdin")
    def test_freetext_exact_match(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        result = _prompt_select("Pick", self.MULTI, key="id")
        assert result == "gamma"

    @patch("builtins.input", return_value="q")
    @patch("sys.stdin")
    def test_cancel_with_q(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_select("Pick", self.MULTI) is None

    @patch("builtins.input", return_value="")
    @patch("sys.stdin")
    def test_cancel_with_empty(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_select("Pick", self.MULTI) is None

    @patch("builtins.input", return_value="99")
    @patch("sys.stdin")
    def test_out_of_range_returns_none(self, mock_stdin, mock_input, capsys):
        mock_stdin.isatty.return_value = True
        assert _prompt_select("Pick", self.MULTI) is None
        assert "out of range" in capsys.readouterr().err.lower()

    @patch("builtins.input", return_value="nonexistent")
    @patch("sys.stdin")
    def test_unknown_freetext_returns_none(self, mock_stdin, mock_input, capsys):
        mock_stdin.isatty.return_value = True
        assert _prompt_select("Pick", self.MULTI) is None
        assert "unknown" in capsys.readouterr().err.lower()

    @patch("sys.stdin")
    def test_not_tty_raises_system_exit(self, mock_stdin):
        mock_stdin.isatty.return_value = False
        with pytest.raises(SystemExit) as exc_info:
            _prompt_select("Pick", self.MULTI)
        assert exc_info.value.code == 1

    @patch("builtins.input", side_effect=EOFError)
    @patch("sys.stdin")
    def test_eof_returns_none(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_select("Pick", self.MULTI) is None

    @patch("builtins.input", side_effect=KeyboardInterrupt)
    @patch("sys.stdin")
    def test_keyboard_interrupt_returns_none(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_select("Pick", self.MULTI) is None

    @patch("builtins.input", return_value="1")
    @patch("sys.stdin")
    def test_display_field_shown(self, mock_stdin, mock_input, capsys):
        mock_stdin.isatty.return_value = True
        _prompt_select("Pick", self.MULTI, key="id", display="name")
        err = capsys.readouterr().err
        assert "Alpha Bank" in err
        assert "Beta Credit Union" in err

    @patch("builtins.input", return_value="1")
    @patch("sys.stdin")
    def test_no_display_field(self, mock_stdin, mock_input, capsys):
        mock_stdin.isatty.return_value = True
        opts = [{"id": "a"}, {"id": "b"}]
        result = _prompt_select("Pick", opts, key="id")
        assert result == "a"
        err = capsys.readouterr().err
        assert "a" in err


# ── _prompt_date ──────────────────────────────────────────────────────


class TestPromptDate:
    """Tests for the interactive date prompt helper."""

    @patch("builtins.input", return_value="2026-03-15")
    @patch("sys.stdin")
    def test_valid_date(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        result = _prompt_date("Begin date")
        assert result == date(2026, 3, 15)

    @patch("builtins.input", return_value="not-a-date")
    @patch("sys.stdin")
    def test_invalid_date_returns_none(self, mock_stdin, mock_input, capsys):
        mock_stdin.isatty.return_value = True
        assert _prompt_date("Begin date") is None
        assert "invalid" in capsys.readouterr().err.lower()

    @patch("builtins.input", return_value="")
    @patch("sys.stdin")
    def test_empty_input_returns_none(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_date("Begin date") is None

    @patch("builtins.input", return_value="q")
    @patch("sys.stdin")
    def test_quit_returns_none(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_date("Begin date") is None

    @patch("sys.stdin")
    def test_not_tty_raises_system_exit(self, mock_stdin):
        mock_stdin.isatty.return_value = False
        with pytest.raises(SystemExit) as exc_info:
            _prompt_date("Begin date")
        assert exc_info.value.code == 1

    @patch("builtins.input", side_effect=EOFError)
    @patch("sys.stdin")
    def test_eof_returns_none(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_date("Begin date") is None

    @patch("builtins.input", side_effect=KeyboardInterrupt)
    @patch("sys.stdin")
    def test_keyboard_interrupt_returns_none(self, mock_stdin, mock_input):
        mock_stdin.isatty.return_value = True
        assert _prompt_date("Begin date") is None


# ── _load_institutions ────────────────────────────────────────────────


class TestLoadInstitutions:
    """Tests for the YAML institutions loader."""

    SAMPLE_YAML = {
        "institutions": {
            "prosperity": {
                "name": "Prosperity Bank",
                "accounts": [
                    {"id": "YChecking-x0697", "name": "Checking"},
                ],
                "download": {"bank_url": "https://example.com"},
            },
        },
    }

    def test_valid_yaml(self, tmp_path):
        cfg = tmp_path / "import.yaml"
        cfg.write_text(yaml.dump(self.SAMPLE_YAML))
        result = _load_institutions(str(cfg))
        assert "prosperity" in result
        assert result["prosperity"]["name"] == "Prosperity Bank"

    def test_no_institutions_key(self, tmp_path):
        cfg = tmp_path / "import.yaml"
        cfg.write_text(yaml.dump({"other_key": 123}))
        assert _load_institutions(str(cfg)) == {}

    def test_missing_file(self, tmp_path):
        assert _load_institutions(str(tmp_path / "nope.yaml")) == {}

    def test_malformed_yaml(self, tmp_path):
        cfg = tmp_path / "import.yaml"
        cfg.write_text(":\n  :\n    - [bad")
        assert _load_institutions(str(cfg)) == {}

    def test_institutions_not_dict(self, tmp_path):
        cfg = tmp_path / "import.yaml"
        cfg.write_text(yaml.dump({"institutions": "not a dict"}))
        assert _load_institutions(str(cfg)) == {}

    @patch("hl.hl_bank_download._find_project_root")
    def test_fallback_to_project_root(self, mock_root, tmp_path):
        etc = tmp_path / "etc"
        etc.mkdir()
        cfg = etc / "import.yaml"
        cfg.write_text(yaml.dump(self.SAMPLE_YAML))
        mock_root.return_value = str(tmp_path)
        result = _load_institutions(None)
        assert "prosperity" in result


# ── main() interactive prompting ──────────────────────────────────────


class TestMainInteractivePrompting:
    """Tests for the interactive prompting flow added to main()."""

    INSTITUTIONS = {
        "testbank": {
            "name": "Test Bank",
            "accounts": [
                {"id": "checking-x1234", "name": "Checking"},
                {"id": "savings-x5678", "name": "Savings"},
            ],
            "download": {
                "bank_url": "https://bank.example.com",
                "bank_username": "testuser",
            },
        },
    }

    @patch("hl.hl_bank_download._require_playwright")
    @patch("hl.hl_bank_download._prompt_date", return_value=None)
    @patch("hl.hl_bank_download._prompt_select", side_effect=["testbank", "checking-x1234"])
    @patch("hl.hl_bank_download._load_institutions")
    def test_cancelled_begin_returns_1(
        self, mock_load, mock_select, mock_date, mock_pw,
    ):
        mock_load.return_value = self.INSTITUTIONS
        from hl.hl_bank_download import main
        rc = main([])
        assert rc == 1

    @patch("hl.hl_bank_download._load_institutions")
    @patch("hl.hl_bank_download._prompt_select", return_value=None)
    def test_cancelled_institution_returns_1(self, mock_select, mock_load):
        mock_load.return_value = self.INSTITUTIONS
        from hl.hl_bank_download import main
        rc = main([])
        assert rc == 1

    @patch("hl.hl_bank_download._load_institutions")
    @patch("hl.hl_bank_download._prompt_select", side_effect=["testbank", None])
    def test_cancelled_account_returns_1(self, mock_select, mock_load):
        mock_load.return_value = self.INSTITUTIONS
        from hl.hl_bank_download import main
        rc = main([])
        assert rc == 1

    @patch("hl.hl_bank_download._require_playwright")
    @patch("hl.hl_bank_download.load_bank_config")
    @patch("hl.hl_bank_download._load_institutions")
    def test_all_args_provided_no_prompting(
        self, mock_load, mock_cfg, mock_pw,
    ):
        mock_load.return_value = self.INSTITUTIONS
        mock_cfg.return_value = {
            "bank_url": "https://bank.example.com",
            "bank_username": "user",
            "bank_date_format": "%m/%d/%Y",
            "selectors": {},
            "nav_steps": [],
            "output_dir": "/tmp",
        }
        mock_pw.side_effect = SystemExit(1)
        from hl.hl_bank_download import main
        with pytest.raises(SystemExit):
            main([
                "--institution", "testbank",
                "--account", "checking-x1234",
                "--begin", "2026-01-01",
            ])

    @patch("hl.hl_bank_download._require_playwright")
    @patch("hl.hl_bank_download._prompt_date", return_value=date(2026, 3, 1))
    @patch("hl.hl_bank_download._prompt_select", return_value="checking-x1234")
    @patch("hl.hl_bank_download._load_institutions")
    @patch("hl.hl_bank_download.load_bank_config")
    def test_institution_given_prompts_account_and_date(
        self, mock_cfg, mock_load, mock_select, mock_date, mock_pw,
    ):
        mock_load.return_value = self.INSTITUTIONS
        mock_cfg.return_value = {
            "bank_url": "", "bank_username": "",
            "bank_date_format": "%m/%d/%Y",
            "selectors": {}, "nav_steps": [], "output_dir": "/tmp",
        }
        mock_pw.side_effect = SystemExit(1)
        from hl.hl_bank_download import main
        with pytest.raises(SystemExit):
            main(["--institution", "testbank"])
        mock_select.assert_called_once()
        assert mock_select.call_args[0][0] == "Account"
        mock_date.assert_called_once()


# ── _last_transaction_date ────────────────────────────────────────────


class TestLastTransactionDate:

    CSV_HEADER = '"txnidx","date","description","account","amount","total"\n'

    @patch("hl.hl_bank_download.subprocess.run")
    def test_returns_date_of_last_posting(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                self.CSV_HEADER
                + '"1","2026-01-15","Deposit","assets:bank:test","$500","$500"\n'
                + '"2","2026-03-10","Purchase","assets:bank:test","$-50","$450"\n'
            ),
        )
        result = _last_transaction_date(
            "assets:bank:test", journal_file="/tmp/test.journal",
        )
        assert result == date(2026, 3, 10)

    @patch("hl.hl_bank_download.subprocess.run")
    def test_returns_none_on_empty_output(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        result = _last_transaction_date(
            "assets:bank:test", journal_file="/tmp/test.journal",
        )
        assert result is None

    @patch("hl.hl_bank_download.subprocess.run")
    def test_returns_none_on_nonzero_exit(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="")
        result = _last_transaction_date(
            "assets:bank:test", journal_file="/tmp/test.journal",
        )
        assert result is None

    @patch("hl.hl_bank_download.subprocess.run")
    def test_returns_none_when_hledger_missing(self, mock_run):
        mock_run.side_effect = FileNotFoundError
        result = _last_transaction_date(
            "assets:bank:test", journal_file="/tmp/test.journal",
        )
        assert result is None

    @patch("hl.hl_bank_download.subprocess.run")
    def test_returns_none_on_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired("hledger", 10)
        result = _last_transaction_date(
            "assets:bank:test", journal_file="/tmp/test.journal",
        )
        assert result is None

    @patch("hl.hl_bank_download.subprocess.run")
    def test_returns_none_on_malformed_csv(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0, stdout="garbage-no-commas\n",
        )
        result = _last_transaction_date(
            "assets:bank:test", journal_file="/tmp/test.journal",
        )
        assert result is None

    @patch("hl.hl_bank_download.subprocess.run")
    def test_passes_correct_hledger_args(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        _last_transaction_date(
            "assets:bank:prosperity:YMaximum-x0697",
            journal_file="/home/user/main.journal",
        )
        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "hledger"
        assert cmd[1] == "register"
        assert "-f" in cmd
        assert "/home/user/main.journal" in cmd
        assert "acct:assets:bank:prosperity:YMaximum-x0697" in cmd
        assert "-O" in cmd
        assert "csv" in cmd


# ── _prompt_date with default ─────────────────────────────────────────


class TestPromptDateDefault:

    def test_returns_default_on_empty_input(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda _: "")
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: True))
        result = _prompt_date("Begin date", default=date(2026, 3, 10))
        assert result == date(2026, 3, 10)

    def test_shows_default_in_prompt(self, monkeypatch):
        prompts = []
        monkeypatch.setattr(
            "builtins.input",
            lambda p: (prompts.append(p), "")[1],
        )
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: True))
        _prompt_date("Begin date", default=date(2026, 3, 10))
        assert "2026-03-10" in prompts[0]
        assert "[" in prompts[0]

    def test_typed_date_overrides_default(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda _: "2026-02-01")
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: True))
        result = _prompt_date("Begin date", default=date(2026, 3, 10))
        assert result == date(2026, 2, 1)

    def test_no_default_empty_returns_none(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda _: "")
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: True))
        result = _prompt_date("Begin date")
        assert result is None

    def test_quit_ignores_default(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda _: "q")
        monkeypatch.setattr("sys.stdin", MagicMock(isatty=lambda: True))
        result = _prompt_date("Begin date", default=date(2026, 3, 10))
        assert result is None


# ── main() passes last-txn date as default ────────────────────────────


class TestMainBeginDateDefault:

    INSTITUTIONS = {
        "testbank": {
            "name": "Test Bank",
            "accounts": [
                {
                    "id": "checking-x1234",
                    "name": "Checking",
                    "ledger_account": "assets:bank:test:checking-x1234",
                    "journal_file": "data/2026-test.journal",
                },
            ],
            "download": {
                "bank_url": "https://bank.example.com",
                "bank_username": "testuser",
            },
        },
    }

    @patch("hl.hl_bank_download._find_project_root",
           return_value="/fake/root")
    @patch("hl.hl_bank_download._require_playwright")
    @patch("hl.hl_bank_download._last_transaction_date",
           return_value=date(2026, 3, 8))
    @patch("hl.hl_bank_download._prompt_date",
           return_value=date(2026, 3, 8))
    @patch("hl.hl_bank_download._load_institutions")
    @patch("hl.hl_bank_download.load_bank_config")
    def test_default_passed_to_prompt(
        self, mock_cfg, mock_load, mock_date, mock_last, mock_pw,
        mock_root,
    ):
        mock_load.return_value = self.INSTITUTIONS
        mock_cfg.return_value = {
            "bank_url": "", "bank_username": "",
            "bank_date_format": "%m/%d/%Y",
            "selectors": {}, "nav_steps": [], "output_dir": "/tmp",
        }
        mock_pw.side_effect = SystemExit(1)
        from hl.hl_bank_download import main
        with pytest.raises(SystemExit):
            main([
                "--institution", "testbank",
                "--account", "checking-x1234",
            ])
        mock_last.assert_called_once_with(
            "assets:bank:test:checking-x1234",
            journal_file="/fake/root/data/2026-test.journal",
        )
        mock_date.assert_called_once_with(
            "Begin date", default=date(2026, 3, 8),
        )

    @patch("hl.hl_bank_download._find_project_root",
           return_value="/fake/root")
    @patch("hl.hl_bank_download._require_playwright")
    @patch("hl.hl_bank_download._last_transaction_date",
           return_value=None)
    @patch("hl.hl_bank_download._prompt_date",
           return_value=date(2026, 3, 1))
    @patch("hl.hl_bank_download._load_institutions")
    @patch("hl.hl_bank_download.load_bank_config")
    def test_none_default_when_no_history(
        self, mock_cfg, mock_load, mock_date, mock_last, mock_pw,
        mock_root,
    ):
        mock_load.return_value = self.INSTITUTIONS
        mock_cfg.return_value = {
            "bank_url": "", "bank_username": "",
            "bank_date_format": "%m/%d/%Y",
            "selectors": {}, "nav_steps": [], "output_dir": "/tmp",
        }
        mock_pw.side_effect = SystemExit(1)
        from hl.hl_bank_download import main
        with pytest.raises(SystemExit):
            main([
                "--institution", "testbank",
                "--account", "checking-x1234",
            ])
        mock_date.assert_called_once_with(
            "Begin date", default=None,
        )


# ── Config file field resolution ─────────────────────────────────────


class TestConfigFileField:
    """Bug fix: account config_file maps account ID to actual YAML filename."""

    def test_config_file_field_resolves(self, tmp_path):
        """config_file in account def overrides default {account}.yaml."""
        inst_dir = tmp_path / "etc" / "mybank"
        inst_dir.mkdir(parents=True)
        cfg_file = inst_dir / "RealName-x1234.yaml"
        cfg_file.write_text(yaml.dump({
            "download": {
                "bank_url": "https://mybank.example.com",
            }
        }))

        acct_info = {"id": "DisplayID-x1234", "config_file": "RealName-x1234.yaml"}
        root = str(tmp_path)
        config_filename = acct_info.get("config_file") or f"{acct_info['id']}.yaml"
        candidate = os.path.join(root, "etc", "mybank", config_filename)
        assert os.path.isfile(candidate)
        cfg = load_bank_config(candidate)
        assert cfg["bank_url"] == "https://mybank.example.com"

    def test_config_file_field_absent_uses_account_id(self, tmp_path):
        """Without config_file, falls back to {account_id}.yaml."""
        inst_dir = tmp_path / "etc" / "mybank"
        inst_dir.mkdir(parents=True)
        cfg_file = inst_dir / "checking-x5678.yaml"
        cfg_file.write_text(yaml.dump({
            "download": {"bank_url": "https://fallback.example.com"}
        }))

        acct_info = {"id": "checking-x5678"}
        root = str(tmp_path)
        config_filename = acct_info.get("config_file") or f"{acct_info['id']}.yaml"
        candidate = os.path.join(root, "etc", "mybank", config_filename)
        assert os.path.isfile(candidate)
        cfg = load_bank_config(candidate)
        assert cfg["bank_url"] == "https://fallback.example.com"

    def test_config_file_mismatch_without_field_fails(self, tmp_path):
        """Without config_file, mismatched ID does not find the file."""
        inst_dir = tmp_path / "etc" / "mybank"
        inst_dir.mkdir(parents=True)
        (inst_dir / "RealName-x1234.yaml").write_text(yaml.dump({
            "download": {"bank_url": "https://mybank.example.com"}
        }))

        acct_info = {"id": "DisplayID-x1234"}
        root = str(tmp_path)
        config_filename = acct_info.get("config_file") or f"{acct_info['id']}.yaml"
        candidate = os.path.join(root, "etc", "mybank", config_filename)
        assert not os.path.isfile(candidate)


# ── Empty dl_block must not override per-account config ──────────────


class TestDlBlockOverride:
    """Bug fix: empty nav_steps/selectors in dl_block should not clobber
    per-account config values."""

    def test_empty_nav_steps_preserves_config(self):
        """Empty list in dl_block.nav_steps must not override per-account."""
        cfg_nav = ["#ctl37", 'span:has-text("Search")', "#ctl83"]
        nav_steps = list(cfg_nav)
        raw_dl_nav = []
        if isinstance(raw_dl_nav, list) and raw_dl_nav:
            nav_steps = list(raw_dl_nav)
        assert nav_steps == cfg_nav

    def test_nonempty_nav_steps_overrides_config(self):
        """Non-empty list in dl_block.nav_steps should override."""
        cfg_nav = ["#ctl37", 'span:has-text("Search")']
        nav_steps = list(cfg_nav)
        raw_dl_nav = ["#override1", "#override2"]
        if isinstance(raw_dl_nav, list) and raw_dl_nav:
            nav_steps = list(raw_dl_nav)
        assert nav_steps == ["#override1", "#override2"]

    def test_none_nav_steps_preserves_config(self):
        """None (absent key) in dl_block must not override per-account."""
        cfg_nav = ["#ctl37"]
        nav_steps = list(cfg_nav)
        raw_dl_nav = None
        if isinstance(raw_dl_nav, list) and raw_dl_nav:
            nav_steps = list(raw_dl_nav)
        assert nav_steps == cfg_nav

    def test_empty_selectors_preserves_config(self):
        """Empty dict in dl_block.selectors must not override per-account."""
        cfg_sel = {"username_field": "input[name='user']", "password_field": "input[name='pw']"}
        selectors = dict(cfg_sel)
        raw_dl_sel = {}
        if isinstance(raw_dl_sel, dict) and raw_dl_sel:
            selectors.update(raw_dl_sel)
        assert selectors == cfg_sel

    def test_nonempty_selectors_updates_config(self):
        """Non-empty dict in dl_block.selectors should merge."""
        cfg_sel = {"username_field": "#user", "password_field": "#pw"}
        selectors = dict(cfg_sel)
        raw_dl_sel = {"username_field": "#new_user"}
        if isinstance(raw_dl_sel, dict) and raw_dl_sel:
            selectors.update(raw_dl_sel)
        assert selectors["username_field"] == "#new_user"
        assert selectors["password_field"] == "#pw"


# ── Desktop notifications ────────────────────────────────────────


class TestNotifyDesktop:
    @staticmethod
    def _make_platform(name):
        """Create a mock platform string with __eq__ and startswith."""
        plat = MagicMock()
        plat.__eq__ = lambda self, other: other == name
        plat.__ne__ = lambda self, other: other != name
        plat.startswith = lambda prefix: name.startswith(prefix)
        return plat

    def test_linux_sends_notify_send(self):
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch("hl.hl_bank_download.subprocess") as mock_sub:
            mock_sys.platform = self._make_platform("linux")
            _notify_desktop("Title", "Body text")
            mock_sub.Popen.assert_called_once()
            args = mock_sub.Popen.call_args[0][0]
            assert args[0] == "notify-send"
            assert "Title" in args
            assert "Body text" in args

    def test_darwin_sends_osascript(self):
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch("hl.hl_bank_download.subprocess") as mock_sub:
            mock_sys.platform = self._make_platform("darwin")
            _notify_desktop("Title", "Body text")
            mock_sub.Popen.assert_called_once()
            args = mock_sub.Popen.call_args[0][0]
            assert args[0] == "osascript"

    def test_missing_tool_no_exception(self):
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch("hl.hl_bank_download.subprocess") as mock_sub:
            mock_sys.platform = self._make_platform("linux")
            mock_sub.Popen.side_effect = FileNotFoundError("not found")
            mock_sub.DEVNULL = subprocess.DEVNULL
            _notify_desktop("Title", "Body")

    def test_oserror_no_exception(self):
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch("hl.hl_bank_download.subprocess") as mock_sub:
            mock_sys.platform = self._make_platform("linux")
            mock_sub.Popen.side_effect = OSError("fail")
            mock_sub.DEVNULL = subprocess.DEVNULL
            _notify_desktop("Title", "Body")

    def test_unsupported_platform_no_call(self):
        with patch("hl.hl_bank_download.sys") as mock_sys, \
             patch("hl.hl_bank_download.subprocess") as mock_sub:
            mock_sys.platform = self._make_platform("win32")
            _notify_desktop("Title", "Body")
            mock_sub.Popen.assert_not_called()


# ── Push-MFA handling ────────────────────────────────────────────


class TestAwaitPushMfa:
    def test_no_selector_noop(self):
        page = MagicMock()
        sels = dict(DEFAULT_SELECTORS)
        sels["push_mfa_element"] = ""
        _await_push_mfa(page, sels, headed=True, timeout=10)
        page.is_visible.assert_not_called()

    def test_not_visible_noop(self):
        page = MagicMock()
        page.is_visible.return_value = False
        sels = dict(DEFAULT_SELECTORS)
        sels["push_mfa_element"] = "#push-mfa"
        _await_push_mfa(page, sels, headed=True, timeout=10)
        page.wait_for_selector.assert_not_called()

    def test_headless_raises_login_error(self):
        page = MagicMock()
        page.is_visible.return_value = True
        sels = dict(DEFAULT_SELECTORS)
        sels["push_mfa_element"] = "#push-mfa"
        with pytest.raises(LoginError, match="headless"):
            _await_push_mfa(page, sels, headed=False, timeout=10)

    @patch("hl.hl_bank_download._notify_desktop")
    def test_headed_waits_for_landing(self, mock_notify):
        page = MagicMock()
        page.is_visible.return_value = True
        page.wait_for_selector.return_value = MagicMock()
        sels = dict(DEFAULT_SELECTORS)
        sels["push_mfa_element"] = "#push-mfa"
        sels["post_login_element"] = "#dashboard"
        _await_push_mfa(page, sels, headed=True, timeout=10)
        mock_notify.assert_called_once()
        page.wait_for_selector.assert_called_once_with(
            "#dashboard", state="visible",
            timeout=300000)

    @patch("hl.hl_bank_download._notify_desktop")
    def test_headed_waits_push_hidden_when_no_landing(self, mock_notify):
        page = MagicMock()
        page.is_visible.return_value = True
        page.wait_for_selector.return_value = MagicMock()
        sels = dict(DEFAULT_SELECTORS)
        sels["push_mfa_element"] = "#push-mfa"
        sels["post_login_element"] = ""
        _await_push_mfa(page, sels, headed=True, timeout=10)
        page.wait_for_selector.assert_called_once_with(
            "#push-mfa", state="hidden",
            timeout=300000)

    @patch("hl.hl_bank_download._notify_desktop")
    def test_timeout_raises_login_error(self, mock_notify):
        page = MagicMock()
        page.is_visible.return_value = True
        page.wait_for_selector.side_effect = PlaywrightError("Timeout")
        sels = dict(DEFAULT_SELECTORS)
        sels["push_mfa_element"] = "#push-mfa"
        sels["post_login_element"] = "#dashboard"
        with pytest.raises(LoginError, match="Timed out"):
            _await_push_mfa(page, sels, headed=True, timeout=10)

    def test_is_visible_playwright_error_returns(self):
        page = MagicMock()
        page.is_visible.side_effect = PlaywrightError("detached")
        sels = dict(DEFAULT_SELECTORS)
        sels["push_mfa_element"] = "#push-mfa"
        _await_push_mfa(page, sels, headed=True, timeout=10)
        page.wait_for_selector.assert_not_called()
