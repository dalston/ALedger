"""Tests for hl.hl_bank_record — guided browser config capture."""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

import yaml

from hl.hl_bank_record import (
    CapturedConfig,
    PlaywrightError,
    RecordError,
    extract_selector,
    generate_config_yaml,
)

from hl.hl_bank_record import (
    VERSION,
    __all__,
    _HAS_PLAYWRIGHT,
    _censor_url,
    _censor_value,
    _is_generated_id,
    _validate_name,
    _yaml_quote,
    _build_parser,
    _SAFE_NAME,
    _BARE_TAG_AMBIGUOUS,
    _refine_ambiguous,
)


# ── Module attributes ────────────────────────────────────────────────


class TestModuleAttributes:
    def test_version_format(self):
        parts = VERSION.split(".")
        assert len(parts) == 3
        for p in parts:
            assert p.isdigit()

    def test_all_contains_public_api(self):
        expected = {
            "record_mode", "CapturedConfig", "extract_selector",
            "generate_config_yaml", "PlaywrightError", "RecordError", "main",
        }
        assert expected == set(__all__)

    def test_has_playwright_is_bool(self):
        assert isinstance(_HAS_PLAYWRIGHT, bool)


# ── CapturedConfig ───────────────────────────────────────────────────


class TestCapturedConfig:
    def test_defaults(self):
        cfg = CapturedConfig()
        assert cfg.bank_url == ""
        assert cfg.bank_date_format == "%m/%d/%Y"
        assert cfg.selectors == {}
        assert cfg.nav_steps == []
        assert cfg.login_optional is False

    def test_field_assignment(self):
        cfg = CapturedConfig(
            bank_url="https://bank.example.com/login",
            bank_date_format="%Y-%m-%d",
            selectors={"username_field": "#user"},
            nav_steps=["#nav1", "#nav2"],
            login_optional=True,
        )
        assert cfg.bank_url == "https://bank.example.com/login"
        assert cfg.bank_date_format == "%Y-%m-%d"
        assert cfg.selectors == {"username_field": "#user"}
        assert cfg.nav_steps == ["#nav1", "#nav2"]
        assert cfg.login_optional is True

    def test_summary_rows_basic(self):
        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "username_field": "#user",
                "password_field": "#pass",
                "login_button": "#login",
                "begin_date": "#start",
                "end_date": "#end",
                "download_button": "#dl",
            },
            nav_steps=["#step1"],
        )
        rows = cfg.summary_rows()
        keys = [r[0] for r in rows]
        assert "bank_url" in keys
        assert "bank_date_format" in keys
        assert "username_field" in keys
        assert "nav_steps" in keys

    def test_summary_rows_no_nav(self):
        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={"username_field": "#user"},
        )
        rows = cfg.summary_rows()
        nav_rows = [(k, v) for k, v in rows if k == "nav_steps"]
        assert len(nav_rows) == 1
        assert "direct access" in nav_rows[0][1].lower() or "none" in nav_rows[0][1].lower()

    def test_summary_rows_login_optional(self):
        cfg = CapturedConfig(login_optional=True)
        rows = cfg.summary_rows()
        keys = [r[0] for r in rows]
        assert "login_optional" in keys

    def test_summary_rows_mfa_skipped(self):
        cfg = CapturedConfig(
            selectors={"username_field": "#user"},
        )
        rows = cfg.summary_rows()
        mfa_rows = [v for k, v in rows if k == "mfa_field"]
        assert len(mfa_rows) == 1
        assert "skipped" in mfa_rows[0].lower() or "none" in mfa_rows[0].lower()

    def test_summary_rows_search_submit_skipped(self):
        cfg = CapturedConfig(
            selectors={"username_field": "#user"},
        )
        rows = cfg.summary_rows()
        ss_rows = [v for k, v in rows if k == "search_submit"]
        assert len(ss_rows) == 1
        assert "skipped" in ss_rows[0].lower() or "none" in ss_rows[0].lower()

    def test_summary_rows_search_submit_present(self):
        cfg = CapturedConfig(
            selectors={
                "username_field": "#user",
                "search_submit": "#search-btn",
            },
        )
        rows = cfg.summary_rows()
        ss_rows = [v for k, v in rows if k == "search_submit"]
        assert len(ss_rows) == 1
        assert ss_rows[0] == "#search-btn"

    def test_summary_rows_download_format_skipped(self):
        cfg = CapturedConfig(
            selectors={"username_field": "#user"},
        )
        rows = cfg.summary_rows()
        df_rows = [v for k, v in rows if k == "download_format"]
        assert len(df_rows) == 1
        assert "skipped" in df_rows[0].lower() or "none" in df_rows[0].lower()

    def test_summary_rows_download_format_present(self):
        cfg = CapturedConfig(
            selectors={
                "username_field": "#user",
                "download_format": "#fmt-spreadsheet",
            },
        )
        rows = cfg.summary_rows()
        df_rows = [v for k, v in rows if k == "download_format"]
        assert len(df_rows) == 1
        assert df_rows[0] == "#fmt-spreadsheet"

    def test_summary_rows_post_login_element_skipped(self):
        cfg = CapturedConfig(
            selectors={"username_field": "#user"},
        )
        rows = cfg.summary_rows()
        pl_rows = [v for k, v in rows if k == "post_login_element"]
        assert len(pl_rows) == 1
        assert "skipped" in pl_rows[0].lower() or "none" in pl_rows[0].lower()

    def test_summary_rows_post_login_element_present(self):
        cfg = CapturedConfig(
            selectors={
                "username_field": "#user",
                "post_login_element": "#dashboard-heading",
            },
        )
        rows = cfg.summary_rows()
        pl_rows = [v for k, v in rows if k == "post_login_element"]
        assert len(pl_rows) == 1
        assert pl_rows[0] == "#dashboard-heading"


# ── _is_generated_id ─────────────────────────────────────────────────


class TestIsGeneratedId:
    @pytest.mark.parametrize("id_val", [
        "ember-123",
        "react-abc",
        "j_id_view:form",
        "j_id:panel",
        "ext-gen42",
        "_12345",
        "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
    ])
    def test_generated_ids_detected(self, id_val):
        assert _is_generated_id(id_val) is True

    @pytest.mark.parametrize("id_val", [
        "username",
        "login-form",
        "main-content",
        "btnSubmit",
        "date_picker",
    ])
    def test_stable_ids_not_flagged(self, id_val):
        assert _is_generated_id(id_val) is False

    def test_long_id_detected(self):
        assert _is_generated_id("a" * 41) is True

    def test_boundary_length_40(self):
        assert _is_generated_id("a" * 40) is False


# ── extract_selector ─────────────────────────────────────────────────


class TestExtractSelector:
    def test_id_priority(self):
        info = {"tag": "input", "id": "username", "name": "user",
                "type": "text", "classes": [], "text": ""}
        sel = extract_selector(info)
        assert sel == "input#username"

    def test_id_without_input_tag(self):
        info = {"tag": "div", "id": "main-content", "classes": []}
        sel = extract_selector(info)
        assert sel == "#main-content"

    def test_generated_id_skipped(self):
        info = {"tag": "input", "id": "ember-456", "name": "user",
                "type": "text", "classes": [], "text": ""}
        sel = extract_selector(info)
        assert "ember" not in sel
        assert "name='user'" in sel

    def test_data_testid_priority(self):
        info = {"tag": "button", "id": "", "name": "",
                "data_testid": "submit-btn", "classes": [],
                "text": "Submit"}
        sel = extract_selector(info)
        assert sel == '[data-testid="submit-btn"]'

    def test_name_attr_for_input(self):
        info = {"tag": "input", "id": "", "name": "email",
                "type": "email", "classes": [], "text": ""}
        sel = extract_selector(info)
        assert sel == "input[name='email']"

    def test_name_attr_for_select(self):
        info = {"tag": "select", "id": "", "name": "country",
                "classes": [], "text": ""}
        sel = extract_selector(info)
        assert sel == "select[name='country']"

    def test_name_not_used_for_div(self):
        info = {"tag": "div", "id": "", "name": "panel",
                "classes": ["content"], "text": ""}
        sel = extract_selector(info)
        assert "name=" not in sel

    def test_aria_label_for_button(self):
        info = {"tag": "button", "id": "", "name": "",
                "classes": [], "text": "Spreadsheet",
                "aria_label": "Spreadsheet"}
        sel = extract_selector(info)
        assert sel == 'button[aria-label="Spreadsheet"]'

    def test_aria_label_for_anchor(self):
        info = {"tag": "a", "id": "", "name": "",
                "classes": [], "text": "Download",
                "aria_label": "Download CSV"}
        sel = extract_selector(info)
        assert sel == 'a[aria-label="Download CSV"]'

    def test_aria_label_not_used_for_div(self):
        info = {"tag": "div", "id": "", "name": "",
                "classes": ["panel"], "text": "",
                "aria_label": "Main content"}
        sel = extract_selector(info)
        assert "aria-label" not in sel

    def test_aria_label_trumped_by_id(self):
        info = {"tag": "button", "id": "dl-btn", "name": "",
                "classes": [], "text": "Download",
                "aria_label": "Download"}
        sel = extract_selector(info)
        assert sel == "#dl-btn"

    def test_aria_label_trumped_by_data_testid(self):
        info = {"tag": "button", "id": "", "name": "",
                "data_testid": "dl-btn", "classes": [],
                "text": "Download", "aria_label": "Download"}
        sel = extract_selector(info)
        assert sel == '[data-testid="dl-btn"]'

    def test_text_for_button(self):
        info = {"tag": "button", "id": "", "name": "",
                "classes": [], "text": "Log In"}
        sel = extract_selector(info)
        assert ':has-text("Log In")' in sel
        assert sel.startswith("button")

    def test_text_for_anchor(self):
        info = {"tag": "a", "id": "", "name": "",
                "classes": [], "text": "Click Here"}
        sel = extract_selector(info)
        assert ':has-text("Click Here")' in sel

    def test_text_not_used_for_div(self):
        info = {"tag": "div", "id": "", "name": "",
                "classes": [], "text": "Some long text content"}
        sel = extract_selector(info)
        assert ":has-text" not in sel

    def test_text_truncated_at_40(self):
        info = {"tag": "button", "id": "", "name": "",
                "classes": [], "text": "A" * 80}
        sel = extract_selector(info)
        assert ':has-text("' + "A" * 40 + '")' in sel

    def test_value_for_input(self):
        info = {"tag": "input", "id": "", "name": "",
                "type": "submit", "classes": [], "text": "",
                "value": "Download"}
        sel = extract_selector(info)
        assert "value='Download'" in sel
        assert "type='submit'" in sel

    def test_value_for_input_no_type(self):
        info = {"tag": "input", "id": "", "name": "",
                "type": "", "classes": [], "text": "",
                "value": "Go"}
        sel = extract_selector(info)
        assert sel == "input[value='Go']"

    def test_stable_classes(self):
        info = {"tag": "div", "id": "", "name": "",
                "classes": ["header", "main-panel"], "text": ""}
        sel = extract_selector(info)
        assert sel == "div.header.main-panel"

    def test_framework_classes_filtered(self):
        info = {"tag": "div", "id": "", "name": "",
                "classes": ["ng-scope", "ember-view", "content"],
                "text": ""}
        sel = extract_selector(info)
        assert "ng-scope" not in sel
        assert "ember-view" not in sel
        assert "content" in sel

    def test_css_module_classes_filtered(self):
        info = {"tag": "span", "id": "", "name": "",
                "classes": ["css-1a2b3c", "sc-dkzDqf", "label"],
                "text": ""}
        sel = extract_selector(info)
        assert "css-" not in sel
        assert "sc-" not in sel
        assert "label" in sel

    def test_tag_fallback(self):
        info = {"tag": "input", "id": "", "name": "",
                "type": "text", "classes": [], "text": ""}
        sel = extract_selector(info)
        assert sel == "input[type='text']"

    def test_tag_fallback_no_type(self):
        info = {"tag": "div", "id": "", "name": "",
                "type": "", "classes": [], "text": ""}
        sel = extract_selector(info)
        assert sel == "div"

    def test_empty_info_returns_star(self):
        sel = extract_selector({})
        assert sel == "*"

    def test_none_values_handled(self):
        info = {"tag": None, "id": None, "name": None,
                "type": None, "classes": None, "text": None}
        sel = extract_selector(info)
        assert sel == "*"


# ── generate_config_yaml ─────────────────────────────────────────────


class TestGenerateConfigYaml:
    @pytest.fixture
    def sample_config(self):
        return CapturedConfig(
            bank_url="https://bank.example.com/login",
            bank_date_format="%m/%d/%Y",
            selectors={
                "username_field": "#username",
                "password_field": "#password",
                "login_button": "#sign-in-btn",
                "begin_date": "input[name='startDate']",
                "end_date": "input[name='endDate']",
                "download_button": "#downloadBtn",
                "login_error": ".error-message",
            },
            nav_steps=["#accounts-link", "#export-tab"],
            login_optional=False,
        )

    def test_output_is_string(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        assert isinstance(result, str)

    def test_contains_header(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        assert "testbank" in result
        assert "checking" in result
        assert "hl record" in result

    def test_contains_download_key(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        assert "\ndownload:" in result

    def test_contains_selectors(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        assert "username_field:" in result
        assert "password_field:" in result
        assert "download_button:" in result

    def test_contains_nav_steps(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        assert "#accounts-link" in result
        assert "#export-tab" in result

    def test_bank_username_always_empty(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        assert 'bank_username: ""' in result

    def test_empty_nav_steps(self):
        cfg = CapturedConfig(
            bank_url="https://example.com",
            selectors={"username_field": "#user"},
        )
        result = generate_config_yaml(cfg, "bank", "acct")
        assert "nav_steps:" in result
        assert "[]" in result

    def test_login_optional_included(self):
        cfg = CapturedConfig(
            bank_url="https://example.com",
            login_optional=True,
        )
        result = generate_config_yaml(cfg, "bank", "acct")
        assert "login_optional: true" in result

    def test_login_optional_not_included_when_false(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        assert "login_optional" not in result

    def test_selector_with_double_quotes(self, tmp_path):
        """Selectors containing double quotes (e.g. :has-text()) produce valid YAML."""
        from hl.hl_bank_download import _load_bank_config_yaml

        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "login_button": 'button:has-text("Sign In")',
                "download_button": '#dl-btn',
            },
        )
        yaml_content = generate_config_yaml(cfg, "bank", "acct")
        cfg_file = tmp_path / "quoted.yaml"
        cfg_file.write_text(yaml_content, encoding="utf-8")

        loaded = _load_bank_config_yaml(str(cfg_file))
        assert loaded["selectors"]["login_button"] == 'button:has-text("Sign In")'
        assert loaded["selectors"]["download_button"] == "#dl-btn"

    def test_nav_step_with_double_quotes(self, tmp_path):
        """Nav steps containing double quotes round-trip correctly."""
        from hl.hl_bank_download import _load_bank_config_yaml

        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            nav_steps=['a:has-text("Accounts")', '#export'],
        )
        yaml_content = generate_config_yaml(cfg, "bank", "acct")
        cfg_file = tmp_path / "nav.yaml"
        cfg_file.write_text(yaml_content, encoding="utf-8")

        loaded = _load_bank_config_yaml(str(cfg_file))
        assert loaded["nav_steps"][0] == 'a:has-text("Accounts")'
        assert loaded["nav_steps"][1] == "#export"

    def test_roundtrip_through_download_loader(self, sample_config, tmp_path):
        """Generated YAML is parseable by _load_bank_config_yaml()."""
        from hl.hl_bank_download import _load_bank_config_yaml

        yaml_content = generate_config_yaml(sample_config, "test", "acct")
        cfg_file = tmp_path / "test.yaml"
        cfg_file.write_text(yaml_content, encoding="utf-8")

        loaded = _load_bank_config_yaml(str(cfg_file))

        assert loaded["bank_url"] == sample_config.bank_url
        assert loaded["bank_date_format"] == sample_config.bank_date_format
        assert loaded["selectors"]["username_field"] == "#username"
        assert loaded["selectors"]["password_field"] == "#password"
        assert loaded["selectors"]["download_button"] == "#downloadBtn"
        assert loaded["nav_steps"] == sample_config.nav_steps

    def test_roundtrip_empty_nav_steps(self, tmp_path):
        """Empty nav_steps round-trips correctly."""
        from hl.hl_bank_download import _load_bank_config_yaml

        cfg = CapturedConfig(
            bank_url="https://example.com",
            selectors={"username_field": "#user"},
        )
        yaml_content = generate_config_yaml(cfg, "bank", "acct")
        cfg_file = tmp_path / "test.yaml"
        cfg_file.write_text(yaml_content, encoding="utf-8")

        loaded = _load_bank_config_yaml(str(cfg_file))
        assert loaded["nav_steps"] == []

    def test_yaml_is_parseable(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "checking")
        lines = [ln for ln in result.split("\n") if not ln.startswith("#")]
        parsed = yaml.safe_load("\n".join(lines))
        assert isinstance(parsed, dict)
        assert "download" in parsed

    def test_search_submit_in_yaml_when_present(self, tmp_path):
        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "begin_date": "#start",
                "end_date": "#end",
                "search_submit": "#search-btn",
                "download_button": "#dl",
            },
        )
        result = generate_config_yaml(cfg, "bank", "acct")
        assert "search_submit:" in result
        assert "#search-btn" in result

    def test_search_submit_omitted_when_empty(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "acct")
        assert "search_submit" not in result

    def test_roundtrip_with_search_submit(self, tmp_path):
        from hl.hl_bank_download import _load_bank_config_yaml

        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "username_field": "#user",
                "password_field": "#pass",
                "login_button": "#login",
                "begin_date": "#start",
                "end_date": "#end",
                "search_submit": "#search-btn",
                "download_button": "#dl",
            },
            nav_steps=["#step1"],
        )
        yaml_content = generate_config_yaml(cfg, "bank", "acct")
        cfg_file = tmp_path / "search.yaml"
        cfg_file.write_text(yaml_content, encoding="utf-8")

        loaded = _load_bank_config_yaml(str(cfg_file))
        assert loaded["selectors"]["search_submit"] == "#search-btn"
        assert loaded["selectors"]["download_button"] == "#dl"

    def test_download_format_in_yaml_when_present(self, tmp_path):
        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "begin_date": "#start",
                "end_date": "#end",
                "download_button": "#dl",
                "download_format": "#fmt-spreadsheet",
            },
        )
        result = generate_config_yaml(cfg, "bank", "acct")
        assert "download_format:" in result
        assert "#fmt-spreadsheet" in result

    def test_download_format_omitted_when_empty(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "acct")
        assert "download_format" not in result

    def test_roundtrip_with_download_format(self, tmp_path):
        from hl.hl_bank_download import _load_bank_config_yaml

        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "username_field": "#user",
                "password_field": "#pass",
                "login_button": "#login",
                "begin_date": "#start",
                "end_date": "#end",
                "download_button": "#dl",
                "download_format": "#fmt-spreadsheet",
            },
            nav_steps=["#step1"],
        )
        yaml_content = generate_config_yaml(cfg, "bank", "acct")
        cfg_file = tmp_path / "download_fmt.yaml"
        cfg_file.write_text(yaml_content, encoding="utf-8")

        loaded = _load_bank_config_yaml(str(cfg_file))
        assert loaded["selectors"]["download_format"] == "#fmt-spreadsheet"
        assert loaded["selectors"]["download_button"] == "#dl"

    def test_post_login_element_in_yaml_when_present(self, tmp_path):
        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "begin_date": "#start",
                "end_date": "#end",
                "download_button": "#dl",
                "post_login_element": "#dashboard-heading",
            },
        )
        result = generate_config_yaml(cfg, "bank", "acct")
        assert "post_login_element:" in result
        assert "#dashboard-heading" in result

    def test_post_login_element_omitted_when_empty(self, sample_config):
        result = generate_config_yaml(sample_config, "testbank", "acct")
        assert "post_login_element" not in result

    def test_roundtrip_with_post_login_element(self, tmp_path):
        from hl.hl_bank_download import _load_bank_config_yaml

        cfg = CapturedConfig(
            bank_url="https://bank.example.com",
            selectors={
                "username_field": "#user",
                "password_field": "#pass",
                "login_button": "#login",
                "post_login_element": "#dashboard-heading",
                "begin_date": "#start",
                "end_date": "#end",
                "download_button": "#dl",
            },
            nav_steps=["#step1"],
        )
        yaml_content = generate_config_yaml(cfg, "bank", "acct")
        cfg_file = tmp_path / "post_login.yaml"
        cfg_file.write_text(yaml_content, encoding="utf-8")

        loaded = _load_bank_config_yaml(str(cfg_file))
        assert loaded["selectors"]["post_login_element"] == \
            "#dashboard-heading"


# ── _yaml_quote ──────────────────────────────────────────────────────


class TestYamlQuote:
    def test_plain_string_uses_double_quotes(self):
        assert _yaml_quote("#login") == '"#login"'

    def test_string_with_double_quotes_uses_single_quotes(self):
        assert _yaml_quote('button:has-text("Sign In")') == "'button:has-text(\"Sign In\")'"

    def test_string_with_single_quotes_uses_double_quotes(self):
        assert _yaml_quote("it's") == '"it\'s"'

    def test_string_with_both_quotes_escapes_doubles(self):
        result = _yaml_quote("it's \"complex\"")
        assert result.startswith('"')
        assert result.endswith('"')
        parsed = yaml.safe_load(result)
        assert parsed == "it's \"complex\""

    def test_empty_string(self):
        assert _yaml_quote("") == '""'

    def test_round_trip_through_yaml(self):
        for val in ["#login", 'button:has-text("OK")', "plain"]:
            quoted = _yaml_quote(val)
            parsed = yaml.safe_load(f"key: {quoted}")
            assert parsed["key"] == val


# ── _validate_name ───────────────────────────────────────────────────


class TestValidateName:
    @pytest.mark.parametrize("name", [
        "prosperity",
        "checking-0697",
        "my.bank",
        "Bank_Name",
        "a",
        "abc123",
        "test.config-file_2",
    ])
    def test_valid_names(self, name):
        assert _validate_name(name, "test") == name

    def test_strips_whitespace(self):
        assert _validate_name("  prosperity  ", "test") == "prosperity"

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="cannot be empty"):
            _validate_name("", "Institution")

    def test_whitespace_only_raises(self):
        with pytest.raises(ValueError, match="cannot be empty"):
            _validate_name("   ", "Institution")

    @pytest.mark.parametrize("name", [
        "bad/path",
        "bad\\path",
        "../escape",
        "has spaces",
        "$pecial",
        "no@sign",
    ])
    def test_invalid_chars_raise(self, name):
        with pytest.raises(ValueError):
            _validate_name(name, "test")

    def test_path_separator_in_name(self):
        with pytest.raises(ValueError):
            _validate_name("a/../b", "test")

    def test_starts_with_dot(self):
        with pytest.raises(ValueError):
            _validate_name(".hidden", "test")


# ── _censor_url ──────────────────────────────────────────────────────


class TestCensorUrl:
    def test_no_query_params(self):
        assert _censor_url("https://bank.com/login") == "https://bank.com/login"

    def test_with_query_params(self):
        result = _censor_url("https://bank.com/login?session=abc123&token=xyz")
        assert result == "https://bank.com/login?<redacted>"
        assert "abc123" not in result
        assert "token" not in result

    def test_empty_string(self):
        assert _censor_url("") == ""

    def test_question_mark_only(self):
        assert _censor_url("https://bank.com/?") == "https://bank.com/?<redacted>"


# ── _censor_value ────────────────────────────────────────────────────


class TestCensorValue:
    def test_non_sensitive_unchanged(self):
        assert _censor_value("bank_url", "https://example.com") == "https://example.com"

    def test_username_censored(self):
        result = _censor_value("bank_username", "johndoe")
        assert result == "j*****e"

    def test_password_censored(self):
        result = _censor_value("password", "secret123")
        assert result == "s*******3"
        assert "secret" not in result

    def test_username_key_censored(self):
        result = _censor_value("username", "admin")
        assert result == "a***n"

    def test_short_value_fully_censored(self):
        assert _censor_value("password", "ab") == "***"

    def test_single_char_fully_censored(self):
        assert _censor_value("password", "x") == "***"

    def test_case_insensitive(self):
        result = _censor_value("Password", "test")
        assert result == "t**t"

    def test_non_sensitive_key(self):
        assert _censor_value("bank_url", "secret") == "secret"
        assert _censor_value("selectors", "value") == "value"


# ── _build_parser ────────────────────────────────────────────────────


class TestBuildParser:
    @pytest.fixture
    def parser(self):
        return _build_parser()

    def test_defaults(self, parser):
        args = parser.parse_args([])
        assert args.institution == ""
        assert args.account == ""
        assert args.output_config is None
        assert args.timeout == 60
        assert args.slow_mo == 100
        assert args.dry_run is False
        assert args.verbose is False

    def test_institution_parsed(self, parser):
        args = parser.parse_args(["--institution", "prosperity"])
        assert args.institution == "prosperity"

    def test_account_parsed(self, parser):
        args = parser.parse_args(["--account", "checking-0697"])
        assert args.account == "checking-0697"

    def test_output_config_parsed(self, parser):
        args = parser.parse_args(["--output-config", "/tmp/test.yaml"])
        assert args.output_config == "/tmp/test.yaml"

    def test_timeout_parsed(self, parser):
        args = parser.parse_args(["--timeout", "120"])
        assert args.timeout == 120

    def test_slow_mo_parsed(self, parser):
        args = parser.parse_args(["--slow-mo", "200"])
        assert args.slow_mo == 200

    def test_dry_run_flag(self, parser):
        args = parser.parse_args(["--dry-run"])
        assert args.dry_run is True

    def test_verbose_flag(self, parser):
        args = parser.parse_args(["-v"])
        assert args.verbose is True

    def test_version_exits(self, parser):
        with pytest.raises(SystemExit):
            parser.parse_args(["--version"])

    def test_all_args_combined(self, parser):
        args = parser.parse_args([
            "--institution", "mybank",
            "--account", "savings",
            "--output-config", "out.yaml",
            "--timeout", "45",
            "--slow-mo", "50",
            "--dry-run",
            "-v",
        ])
        assert args.institution == "mybank"
        assert args.account == "savings"
        assert args.output_config == "out.yaml"
        assert args.timeout == 45
        assert args.slow_mo == 50
        assert args.dry_run is True
        assert args.verbose is True


# ── RecordError ──────────────────────────────────────────────────────


class TestRecordError:
    def test_is_exception(self):
        assert issubclass(RecordError, Exception)

    def test_message(self):
        exc = RecordError("something failed")
        assert str(exc) == "something failed"


# ── Config delegation in hl_bank_download ────────────────────────────


class TestConfigDelegation:
    def test_config_ref_delegates(self, tmp_path):
        """A YAML with download.config delegates to another file."""
        from hl.hl_bank_download import _load_bank_config_yaml

        inner = tmp_path / "sub" / "inner.yaml"
        inner.parent.mkdir()
        inner.write_text(
            "download:\n"
            '  bank_url: "https://inner.bank.com"\n'
            '  bank_username: "inneruser"\n'
            '  bank_date_format: "%Y-%m-%d"\n'
            "  selectors:\n"
            '    username_field: "#inner-user"\n'
            "  nav_steps: []\n",
            encoding="utf-8",
        )

        outer = tmp_path / "outer.yaml"
        outer.write_text(
            "download:\n"
            f"  config: sub/inner.yaml\n",
            encoding="utf-8",
        )

        result = _load_bank_config_yaml(str(outer))
        assert result["bank_url"] == "https://inner.bank.com"
        assert result["selectors"]["username_field"] == "#inner-user"

    def test_config_ref_missing_file(self, tmp_path):
        """If config ref points to nonexistent file, returns default."""
        from hl.hl_bank_download import _load_bank_config_yaml

        outer = tmp_path / "outer.yaml"
        outer.write_text(
            "download:\n"
            "  config: nonexistent.yaml\n"
            '  bank_url: "https://fallback.com"\n',
            encoding="utf-8",
        )

        result = _load_bank_config_yaml(str(outer))
        assert result["bank_url"] == "https://fallback.com"

    def test_no_config_ref_loads_normally(self, tmp_path):
        """Without config key, loads the file's own values."""
        from hl.hl_bank_download import _load_bank_config_yaml

        f = tmp_path / "test.yaml"
        f.write_text(
            "download:\n"
            '  bank_url: "https://direct.bank.com"\n',
            encoding="utf-8",
        )

        result = _load_bank_config_yaml(str(f))
        assert result["bank_url"] == "https://direct.bank.com"


# ── Download module --record flag ────────────────────────────────────


class TestDownloadRecordFlag:
    def test_record_flag_parsed(self):
        from hl.hl_bank_download import _build_parser as dl_parser
        p = dl_parser()
        args = p.parse_args(["--record"])
        assert args.record is True

    def test_begin_not_required_with_record(self):
        from hl.hl_bank_download import _build_parser as dl_parser
        p = dl_parser()
        args = p.parse_args(["--record"])
        assert args.begin is None

    def test_institution_and_account_parsed(self):
        from hl.hl_bank_download import _build_parser as dl_parser
        p = dl_parser()
        args = p.parse_args([
            "--record",
            "--institution", "testbank",
            "--account", "checking",
        ])
        assert args.institution == "testbank"
        assert args.account == "checking"


# ── SAFE_NAME regex ──────────────────────────────────────────────────


class TestSafeNameRegex:
    @pytest.mark.parametrize("name", [
        "a", "abc", "a1", "test-config", "my.file", "under_score",
        "A1b2C3", "9test",
    ])
    def test_valid_names_match(self, name):
        assert _SAFE_NAME.match(name) is not None

    @pytest.mark.parametrize("name", [
        "", "-start", ".start", "_start", " space",
        "has space", "no/slash", "no\\back",
    ])
    def test_invalid_names_no_match(self, name):
        assert _SAFE_NAME.match(name) is None


# ── extract_selector: bare tag refinement ─────────────────────────────


class TestExtractSelectorBareTagRefinement:
    def test_anchor_with_href_uses_href(self):
        info = {"tag": "a", "id": "", "name": "",
                "type": "", "classes": [], "text": "",
                "href": "/download/spreadsheet"}
        sel = extract_selector(info)
        assert sel == 'a[href="/download/spreadsheet"]'

    def test_anchor_no_text_no_href_stays_bare(self):
        info = {"tag": "a", "id": "", "name": "",
                "type": "", "classes": [], "text": "",
                "href": ""}
        sel = extract_selector(info)
        assert sel == "a"

    def test_anchor_with_text_uses_has_text(self):
        info = {"tag": "a", "id": "", "name": "",
                "type": "", "classes": [], "text": "Spreadsheet"}
        sel = extract_selector(info)
        assert sel == 'a:has-text("Spreadsheet")'

    def test_bare_button_no_text_stays_bare(self):
        info = {"tag": "button", "id": "", "name": "",
                "type": "", "classes": [], "text": ""}
        sel = extract_selector(info)
        assert sel == "button"

    def test_input_with_type_not_bare(self):
        info = {"tag": "input", "id": "", "name": "",
                "type": "submit", "classes": [], "text": ""}
        sel = extract_selector(info)
        assert sel == "input[type='submit']"


# ── _BARE_TAG_AMBIGUOUS constant ──────────────────────────────────────


class TestBareTagAmbiguous:
    @pytest.mark.parametrize("tag", [
        "a", "button", "span", "div", "li", "label",
    ])
    def test_common_tags_are_ambiguous(self, tag):
        assert tag in _BARE_TAG_AMBIGUOUS

    def test_input_not_ambiguous(self):
        assert "input" not in _BARE_TAG_AMBIGUOUS

    def test_is_frozenset(self):
        assert isinstance(_BARE_TAG_AMBIGUOUS, frozenset)


# ── _refine_ambiguous ─────────────────────────────────────────────────


class TestRefineAmbiguous:
    def _mock_page(self, text="", href=""):
        from unittest.mock import MagicMock
        page = MagicMock()
        loc = MagicMock()
        page.locator.return_value.first = loc
        loc.text_content.return_value = text
        loc.get_attribute.return_value = href
        return page

    def test_refines_with_live_text(self):
        page = self._mock_page(text="Spreadsheet")
        info = {"tag": "a"}
        result = _refine_ambiguous(page, "a", info)
        assert result == 'a:has-text("Spreadsheet")'

    def test_refines_anchor_with_href(self):
        page = self._mock_page(text="", href="/export.csv")
        info = {"tag": "a"}
        result = _refine_ambiguous(page, "a", info)
        assert result == 'a[href="/export.csv"]'

    def test_text_preferred_over_href(self):
        page = self._mock_page(text="Download", href="/export")
        info = {"tag": "a"}
        result = _refine_ambiguous(page, "a", info)
        assert result == 'a:has-text("Download")'

    def test_returns_none_when_no_info(self):
        page = self._mock_page(text="", href="")
        info = {"tag": "div"}
        result = _refine_ambiguous(page, "div", info)
        assert result is None

    def test_returns_none_for_empty_tag(self):
        page = self._mock_page()
        result = _refine_ambiguous(page, "a", {})
        assert result is None

    def test_truncates_long_text(self):
        page = self._mock_page(text="A" * 80)
        info = {"tag": "button"}
        result = _refine_ambiguous(page, "button", info)
        assert ':has-text("' + "A" * 40 + '")' in result

    def test_handles_playwright_error(self):
        from unittest.mock import MagicMock
        page = MagicMock()
        page.locator.return_value.first.text_content.side_effect = \
            PlaywrightError("timeout")
        info = {"tag": "span"}
        result = _refine_ambiguous(page, "span", info)
        assert result is None
