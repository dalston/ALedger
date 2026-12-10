"""Tests for hl.hl_config — configuration loading and management."""

import configparser
import os
import textwrap

import pytest

from hl.hl_config import (
    AI_DEFAULT_ENDPOINT,
    AI_DEFAULT_MODEL,
    AI_DEFAULT_STATUS_DURATION,
    _format_config,
    _load_ai_config_ini,
    _load_ai_config_yaml,
    find_config_path,
    load_ai_config,
    write_default_config,
)


# ── find_config_path ─────────────────────────────────────────────────────


class TestFindConfigPath:
    def test_finds_etc_ai_yaml(self, tmp_path, monkeypatch):
        etc = tmp_path / "etc"
        etc.mkdir()
        yaml_file = etc / "ai.yaml"
        yaml_file.write_text("openai_api:\n  model: test\n")
        (tmp_path / "main.journal").write_text("")
        lib_hl = tmp_path / "lib" / "hl"
        lib_hl.mkdir(parents=True)
        monkeypatch.setattr(
            "hl.hl_config._find_project_root", lambda: str(tmp_path)
        )
        monkeypatch.delenv("HLEDGER_CONF", raising=False)
        result = find_config_path()
        assert result == str(yaml_file)

    def test_falls_back_to_hledger_conf_env(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "hl.hl_config._find_project_root", lambda: str(tmp_path)
        )
        conf_dir = tmp_path / "conf"
        conf_dir.mkdir()
        ini_file = conf_dir / "categories-ui.conf"
        ini_file.write_text("[ai]\nmodel = test\n")
        monkeypatch.setenv("HLEDGER_CONF", str(conf_dir))
        result = find_config_path()
        assert result == str(ini_file)

    def test_hledger_conf_file_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "hl.hl_config._find_project_root", lambda: str(tmp_path)
        )
        conf_dir = tmp_path / "conf"
        conf_dir.mkdir()
        ini_file = conf_dir / "categories-ui.conf"
        ini_file.write_text("[ai]\nmodel = test\n")
        monkeypatch.setenv("HLEDGER_CONF", str(conf_dir / "hledger.conf"))
        result = find_config_path()
        assert result == str(ini_file)

    def test_xdg_fallback(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "hl.hl_config._find_project_root", lambda: str(tmp_path)
        )
        monkeypatch.delenv("HLEDGER_CONF", raising=False)
        xdg_dir = tmp_path / "xdg" / "hledger"
        xdg_dir.mkdir(parents=True)
        conf = xdg_dir / "categories-ui.conf"
        conf.write_text("[ai]\nmodel = test\n")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
        result = find_config_path()
        assert result == str(conf)

    def test_returns_default_yaml_when_nothing_exists(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "hl.hl_config._find_project_root", lambda: str(tmp_path)
        )
        monkeypatch.delenv("HLEDGER_CONF", raising=False)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "nonexistent_xdg"))
        monkeypatch.setattr("os.path.expanduser", lambda p: str(tmp_path / "nohome"))
        result = find_config_path()
        assert result.endswith("ai.yaml")


# ── _load_ai_config_yaml ────────────────────────────────────────────────


class TestLoadAiConfigYaml:
    def test_full_config(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            openai_api:
              endpoint: http://myhost:1234/v1
              model: gpt-4
              timeout: 60
            settings:
              status_duration: 5
            web:
              port: 9090
              whitelist_ips:
                - 192.168.1.1
                - 10.0.0.1
            mcp:
              hledger:
                command: npx
                args: -y @iiatlas/hledger-mcp main.journal
                env:
                  LEDGER_FILE: main.journal
                enabled: true
        """)
        cfg_path = tmp_path / "ai.yaml"
        cfg_path.write_text(yaml_content)
        result = _load_ai_config_yaml(str(cfg_path))
        assert result["endpoint"] == "http://myhost:1234/v1"
        assert result["model"] == "gpt-4"
        assert result["timeout"] == 60
        assert result["status_duration"] == 5.0
        assert result["web_port"] == 9090
        assert result["web_whitelist_ips"] == ["192.168.1.1", "10.0.0.1"]
        assert "hledger" in result["mcp_servers"]
        assert result["mcp_servers"]["hledger"]["command"] == "npx"

    def test_missing_file_returns_defaults(self, tmp_path):
        result = _load_ai_config_yaml(str(tmp_path / "nonexistent.yaml"))
        assert result["endpoint"] == AI_DEFAULT_ENDPOINT
        assert result["model"] == AI_DEFAULT_MODEL
        assert result["timeout"] == 30
        assert result["status_duration"] == AI_DEFAULT_STATUS_DURATION
        assert result["mcp_servers"] == {}

    def test_empty_file_returns_defaults(self, tmp_path):
        cfg_path = tmp_path / "empty.yaml"
        cfg_path.write_text("")
        result = _load_ai_config_yaml(str(cfg_path))
        assert result["endpoint"] == AI_DEFAULT_ENDPOINT
        assert result["model"] == AI_DEFAULT_MODEL

    def test_partial_config_fills_defaults(self, tmp_path):
        yaml_content = "openai_api:\n  model: custom-model\n"
        cfg_path = tmp_path / "partial.yaml"
        cfg_path.write_text(yaml_content)
        result = _load_ai_config_yaml(str(cfg_path))
        assert result["model"] == "custom-model"
        assert result["endpoint"] == AI_DEFAULT_ENDPOINT

    def test_whitelist_ips_as_string(self, tmp_path):
        yaml_content = "web:\n  whitelist_ips: \"192.168.1.1, 10.0.0.1\"\n"
        cfg_path = tmp_path / "ips.yaml"
        cfg_path.write_text(yaml_content)
        result = _load_ai_config_yaml(str(cfg_path))
        assert result["web_whitelist_ips"] == ["192.168.1.1", "10.0.0.1"]

    def test_config_path_is_set(self, tmp_path):
        cfg_path = tmp_path / "ai.yaml"
        cfg_path.write_text("")
        result = _load_ai_config_yaml(str(cfg_path))
        assert result["config_path"] == str(cfg_path)


# ── _load_ai_config_ini ─────────────────────────────────────────────────


class TestLoadAiConfigIni:
    def test_full_ini(self, tmp_path):
        ini_content = textwrap.dedent("""\
            [ai]
            endpoint = http://myhost:5678/v1
            model = llama3
            timeout = 45

            [ui]
            status_duration = 7

            [web]
            port = 8888
            whitelist_ips = 10.0.0.1, 10.0.0.2

            [mcp.hledger]
            command = npx
            args = -y @iiatlas/hledger-mcp main.journal
            env.LEDGER_FILE = main.journal
        """)
        cfg_path = tmp_path / "categories-ui.conf"
        cfg_path.write_text(ini_content)
        result = _load_ai_config_ini(str(cfg_path))
        assert result["endpoint"] == "http://myhost:5678/v1"
        assert result["model"] == "llama3"
        assert result["timeout"] == 45
        assert result["status_duration"] == 7.0
        assert result["web_port"] == 8888
        assert result["web_whitelist_ips"] == ["10.0.0.1", "10.0.0.2"]
        assert "hledger" in result["mcp_servers"]
        assert result["mcp_servers"]["hledger"]["env"]["ledger_file"] == "main.journal"

    def test_missing_file_returns_defaults(self, tmp_path):
        result = _load_ai_config_ini(str(tmp_path / "nonexistent.conf"))
        assert result["endpoint"] == AI_DEFAULT_ENDPOINT
        assert result["model"] == AI_DEFAULT_MODEL

    def test_empty_sections_use_defaults(self, tmp_path):
        cfg_path = tmp_path / "empty.conf"
        cfg_path.write_text("[general]\nfoo = bar\n")
        result = _load_ai_config_ini(str(cfg_path))
        assert result["endpoint"] == AI_DEFAULT_ENDPOINT


# ── load_ai_config ──────────────────────────────────────────────────────


class TestLoadAiConfig:
    def test_dispatches_to_yaml(self, tmp_path, monkeypatch):
        cfg = tmp_path / "ai.yaml"
        cfg.write_text("openai_api:\n  model: yaml-model\n")
        monkeypatch.setattr("hl.hl_config.find_config_path", lambda: str(cfg))
        result = load_ai_config()
        assert result["model"] == "yaml-model"

    def test_dispatches_to_ini(self, tmp_path, monkeypatch):
        cfg = tmp_path / "categories-ui.conf"
        cfg.write_text("[ai]\nmodel = ini-model\n")
        monkeypatch.setattr("hl.hl_config.find_config_path", lambda: str(cfg))
        result = load_ai_config()
        assert result["model"] == "ini-model"

    def test_yml_extension(self, tmp_path, monkeypatch):
        cfg = tmp_path / "ai.yml"
        cfg.write_text("openai_api:\n  model: yml-model\n")
        monkeypatch.setattr("hl.hl_config.find_config_path", lambda: str(cfg))
        result = load_ai_config()
        assert result["model"] == "yml-model"


# ── write_default_config ────────────────────────────────────────────────


class TestWriteDefaultConfig:
    def test_creates_config_file(self, tmp_path):
        cfg_path = tmp_path / "etc" / "categories-ui.conf"
        result = write_default_config(str(cfg_path), journal_file="main.journal")
        assert result is True
        assert cfg_path.exists()
        content = cfg_path.read_text()
        assert "endpoint" in content
        assert AI_DEFAULT_ENDPOINT in content

    def test_content_is_valid_ini(self, tmp_path):
        cfg_path = tmp_path / "test.conf"
        write_default_config(str(cfg_path))
        cfg = configparser.ConfigParser()
        cfg.read(str(cfg_path))
        assert cfg.has_section("ai")
        assert cfg.get("ai", "endpoint") == AI_DEFAULT_ENDPOINT

    def test_creates_parent_directories(self, tmp_path):
        cfg_path = tmp_path / "deep" / "nested" / "dir" / "config.conf"
        result = write_default_config(str(cfg_path))
        assert result is True
        assert cfg_path.exists()

    def test_failure_returns_false(self, tmp_path):
        bad_path = str(tmp_path / "nonexistent" / "deep" / "config.conf")
        os.chmod(str(tmp_path), 0o444)
        try:
            result = write_default_config(bad_path)
            assert result is False
        finally:
            os.chmod(str(tmp_path), 0o755)


# ── _format_config ──────────────────────────────────────────────────────


class TestFormatConfig:
    def test_basic_formatting(self, tmp_path):
        cfg_path = tmp_path / "ai.yaml"
        cfg_path.write_text("")
        config = {
            "config_path": str(cfg_path),
            "endpoint": AI_DEFAULT_ENDPOINT,
            "model": AI_DEFAULT_MODEL,
            "timeout": 30,
            "status_duration": AI_DEFAULT_STATUS_DURATION,
            "mcp_servers": {},
        }
        output = _format_config(config)
        assert "endpoint" in output
        assert AI_DEFAULT_ENDPOINT in output
        assert AI_DEFAULT_MODEL in output
        assert "No MCP servers" in output

    def test_with_mcp_servers(self):
        config = {
            "config_path": "/tmp/test.yaml",
            "endpoint": AI_DEFAULT_ENDPOINT,
            "model": AI_DEFAULT_MODEL,
            "timeout": 30,
            "status_duration": AI_DEFAULT_STATUS_DURATION,
            "mcp_servers": {
                "hledger": {
                    "command": "npx",
                    "args": "-y @iiatlas/hledger-mcp",
                    "env": {"LEDGER_FILE": "main.journal"},
                }
            },
        }
        output = _format_config(config)
        assert "mcp.hledger" in output
        assert "npx" in output
        assert "LEDGER_FILE" in output


# ── CLI main ────────────────────────────────────────────────────────────


class TestCLI:
    def test_no_args_returns_zero(self):
        from hl.hl_config import main
        assert main([]) == 0

    def test_show_returns_zero(self, monkeypatch, tmp_path):
        from hl.hl_config import main
        cfg = tmp_path / "ai.yaml"
        cfg.write_text("")
        monkeypatch.setattr("hl.hl_config.find_config_path", lambda: str(cfg))
        assert main(["--show"]) == 0

    def test_init_dry_run(self, monkeypatch, tmp_path):
        from hl.hl_config import main
        cfg = tmp_path / "ai.yaml"
        monkeypatch.setattr("hl.hl_config.find_config_path", lambda: str(cfg))
        assert main(["--init", "--dry-run"]) == 0
