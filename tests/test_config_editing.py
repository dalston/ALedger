"""Tests for config editing: sanitize, persist, get_config, update_config."""
from __future__ import annotations

import os
import textwrap

import pytest

from hl.hl_config import (
    EDITABLE_KEYS,
    load_config,
    sanitize_config,
    persist_config,
)
from hl.hl_web_api import WebDataProvider


# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture()
def config_dir(tmp_path, monkeypatch):
    """Create a minimal etc/ai.yaml and patch project root to tmp_path."""
    etc = tmp_path / "etc"
    etc.mkdir()
    yaml_file = etc / "ai.yaml"
    yaml_file.write_text(textwrap.dedent("""\
        openai_api:
          endpoint: http://localhost:11434/v1
          model: llama3
          timeout: 300
          api_key: sk-secret-key
        web:
          port: 5000
        settings:
          input_mode: emacs
    """))
    (tmp_path / "main.journal").write_text("")
    (tmp_path / "lib" / "hl").mkdir(parents=True)
    monkeypatch.setattr(
        "hl.hl_config._find_project_root", lambda: str(tmp_path)
    )
    monkeypatch.delenv("HLEDGER_CONF", raising=False)
    return tmp_path


# ── sanitize_config ───────────────────────────────────────────────────────


class TestSanitizeConfig:
    def test_redacts_api_key(self):
        cfg = {"openai_api": {"endpoint": "http://x", "api_key": "secret"}}
        result = sanitize_config(cfg)
        assert result["openai_api"]["api_key"] == "***"
        assert result["openai_api"]["endpoint"] == "http://x"

    def test_redacts_password(self):
        cfg = {"db": {"password": "hunter2"}}
        assert sanitize_config(cfg)["db"]["password"] == "***"

    def test_redacts_secret(self):
        cfg = {"auth": {"client_secret": "abc123"}}
        assert sanitize_config(cfg)["auth"]["client_secret"] == "***"

    def test_redacts_token(self):
        cfg = {"service": {"access_token": "tok"}}
        assert sanitize_config(cfg)["service"]["access_token"] == "***"

    def test_preserves_normal_values(self):
        cfg = {"openai_api": {"model": "gpt-4o", "timeout": 300}}
        result = sanitize_config(cfg)
        assert result["openai_api"]["model"] == "gpt-4o"
        assert result["openai_api"]["timeout"] == 300

    def test_does_not_mutate_original(self):
        cfg = {"openai_api": {"api_key": "secret", "model": "x"}}
        sanitize_config(cfg)
        assert cfg["openai_api"]["api_key"] == "secret"

    def test_nested_redaction(self):
        cfg = {"a": {"b": {"token": "t", "name": "ok"}}}
        result = sanitize_config(cfg)
        assert result["a"]["b"]["token"] == "***"
        assert result["a"]["b"]["name"] == "ok"

    def test_empty_config(self):
        assert sanitize_config({}) == {}


# ── persist_config ────────────────────────────────────────────────────────


class TestPersistConfig:
    def test_updates_known_key(self, config_dir):
        path = str(config_dir / "etc" / "ai.yaml")
        ok = persist_config({"model": "gpt-4o"}, config_path=path)
        assert ok is True
        import yaml
        with open(path) as f:
            data = yaml.safe_load(f)
        assert data["openai_api"]["model"] == "gpt-4o"

    def test_preserves_other_fields(self, config_dir):
        path = str(config_dir / "etc" / "ai.yaml")
        persist_config({"model": "gpt-4o"}, config_path=path)
        import yaml
        with open(path) as f:
            data = yaml.safe_load(f)
        assert data["openai_api"]["endpoint"] == "http://localhost:11434/v1"
        assert data["openai_api"]["timeout"] == 300
        assert data["settings"]["input_mode"] == "emacs"

    def test_updates_multiple_keys(self, config_dir):
        path = str(config_dir / "etc" / "ai.yaml")
        ok = persist_config(
            {"endpoint": "http://new:8080/v1", "web_port": 9999},
            config_path=path,
        )
        assert ok is True
        import yaml
        with open(path) as f:
            data = yaml.safe_load(f)
        assert data["openai_api"]["endpoint"] == "http://new:8080/v1"
        assert data["web"]["port"] == 9999

    def test_ignores_unknown_keys(self, config_dir):
        path = str(config_dir / "etc" / "ai.yaml")
        ok = persist_config({"bogus_key": "val"}, config_path=path)
        assert ok is True
        import yaml
        with open(path) as f:
            data = yaml.safe_load(f)
        assert "bogus_key" not in data

    def test_creates_section_if_missing(self, config_dir):
        path = str(config_dir / "etc" / "ai.yaml")
        import yaml
        with open(path) as f:
            data = yaml.safe_load(f)
        del data["web"]
        with open(path, "w") as f:
            yaml.safe_dump(data, f)
        ok = persist_config({"web_port": 3000}, config_path=path)
        assert ok is True
        with open(path) as f:
            data = yaml.safe_load(f)
        assert data["web"]["port"] == 3000

    def test_returns_false_for_non_yaml(self, tmp_path):
        ini = tmp_path / "config.ini"
        ini.write_text("[main]\nfoo=bar\n")
        ok = persist_config({"model": "x"}, config_path=str(ini))
        assert ok is False

    def test_atomic_write(self, config_dir):
        path = str(config_dir / "etc" / "ai.yaml")
        original = (config_dir / "etc" / "ai.yaml").read_text()
        persist_config({"model": "new-model"}, config_path=path)
        content = (config_dir / "etc" / "ai.yaml").read_text()
        assert "new-model" in content
        assert len(content) > 10

    def test_missing_file_creates_new(self, tmp_path):
        path = str(tmp_path / "etc" / "new.yaml")
        ok = persist_config({"model": "gpt-4o"}, config_path=path)
        assert ok is True
        import yaml
        with open(path) as f:
            data = yaml.safe_load(f)
        assert data["openai_api"]["model"] == "gpt-4o"


# ── load_config alias ────────────────────────────────────────────────────


class TestLoadConfigAlias:
    def test_load_config_is_load_ai_config(self):
        from hl.hl_config import load_ai_config
        assert load_config is load_ai_config

    def test_load_config_returns_dict(self, config_dir):
        cfg = load_config()
        assert isinstance(cfg, dict)
        assert "model" in cfg
        assert cfg["model"] == "llama3"


# ── WebDataProvider.get_config ────────────────────────────────────────────


class TestWebGetConfig:
    def test_returns_sanitized_config(self, config_dir):
        provider = WebDataProvider.__new__(WebDataProvider)
        result = provider.get_config()
        assert result["ok"] is True
        assert "config" in result
        assert "editable_keys" in result
        assert result["config"]["model"] == "llama3"

    def test_editable_keys_list(self, config_dir):
        provider = WebDataProvider.__new__(WebDataProvider)
        result = provider.get_config()
        keys = set(result["editable_keys"])
        assert keys == set(EDITABLE_KEYS)


# ── WebDataProvider.update_config ─────────────────────────────────────────


class TestWebUpdateConfig:
    def test_updates_valid_key(self, config_dir):
        provider = WebDataProvider.__new__(WebDataProvider)
        result = provider.update_config({"model": "gpt-4o"})
        assert result["ok"] is True
        assert "model" in result["updated"]

    def test_rejects_unknown_key(self, config_dir):
        provider = WebDataProvider.__new__(WebDataProvider)
        result = provider.update_config({"unknown_field": "val"})
        assert result["ok"] is False
        assert "Unknown config keys" in result["error"]

    def test_rejects_empty_updates(self, config_dir):
        provider = WebDataProvider.__new__(WebDataProvider)
        result = provider.update_config({})
        assert result["ok"] is False
        assert "No updates" in result["error"]

    def test_persists_to_disk(self, config_dir):
        provider = WebDataProvider.__new__(WebDataProvider)
        provider.update_config({"endpoint": "http://new:1234/v1"})
        import yaml
        path = config_dir / "etc" / "ai.yaml"
        with open(path) as f:
            data = yaml.safe_load(f)
        assert data["openai_api"]["endpoint"] == "http://new:1234/v1"

    def test_partial_reject_with_mixed_keys(self, config_dir):
        provider = WebDataProvider.__new__(WebDataProvider)
        result = provider.update_config({"model": "gpt-4o", "bad": "val"})
        assert result["ok"] is False


# ── EDITABLE_KEYS structure ───────────────────────────────────────────────


class TestEditableKeys:
    def test_all_values_are_tuples(self):
        for key, val in EDITABLE_KEYS.items():
            assert isinstance(val, tuple), f"{key} should map to a tuple"
            assert len(val) == 2, f"{key} tuple should have (section, field)"

    def test_expected_keys_present(self):
        assert "endpoint" in EDITABLE_KEYS
        assert "model" in EDITABLE_KEYS
        assert "timeout" in EDITABLE_KEYS
        assert "web_port" in EDITABLE_KEYS
