"""Tests for hl_import_config — import pipeline configuration loader."""
from __future__ import annotations

import os
import textwrap

import pytest
import yaml

from hl.hl_import_config import (
    ImportConfigError,
    load_import_config,
    resolve_institution,
    list_institutions,
    format_institution_list,
    _synthesize_institutions,
)


# ── Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture()
def new_format_yaml(tmp_path):
    """Write a structured institution-registry config."""
    cfg = tmp_path / "etc" / "import.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(textwrap.dedent("""\
        downloads_dir: import
        ledger_file: main.journal
        archive_dir: imported
        state_dir: cache/import-state

        pipeline:
          auto_approve_threshold: 0.90
          llm_enabled: false
          batch_size: 10

        institutions:
          prosperity:
            name: "Prosperity Bank"
            export_method: playwright
            rules_file: prosperity
            accounts:
              - id: "YMaximum-x0697"
                name: "Checking"
                type: checking
                ledger_account: "assets:bank:prosperity:YMaximum-x0697"
                csv_patterns: ["export_*.csv"]
            download:
              bank_url: "https://example.com/login"
              bank_username: "testuser"
          chase:
            name: "Chase Bank"
            export_method: manual
            rules_file: chase
            accounts:
              - id: "savings-1234"
                name: "Savings"
                type: savings
                ledger_account: "assets:bank:chase:savings-1234"
                csv_patterns: ["chase_*.csv", "Chase-*.csv"]
    """))
    return str(cfg)


@pytest.fixture()
def legacy_format_yaml(tmp_path):
    """Write a legacy flat-format config."""
    cfg = tmp_path / "etc" / "import.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(textwrap.dedent("""\
        downloads_dir: import
        ledger_file: main.journal
        archive_dir: imported
        csv_patterns:
          - "export_*.csv"
        bank_mappings:
          export_: prosperity
        download:
          bank_url: "https://example.com/login"
          bank_username: "testuser"
    """))
    return str(cfg)


@pytest.fixture()
def rules_dir(tmp_path):
    """Create rules/ dir with sample rules files."""
    rd = tmp_path / "rules"
    rd.mkdir()
    (rd / "prosperity.rules").write_text(
        "if walmart\n  account2 expenses:food:grocery\n\n"
        "if target\n  account2 expenses:shopping:general\n"
    )
    return rd


# ── load_import_config tests ──────────────────────────────────────────


class TestLoadImportConfig:
    def test_loads_new_format(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        assert cfg["downloads_dir"] == "import"
        assert cfg["ledger_file"] == "main.journal"
        assert cfg["archive_dir"] == "imported"
        assert cfg["state_dir"] == "cache/import-state"
        assert "prosperity" in cfg["institutions"]
        assert "chase" in cfg["institutions"]

    def test_pipeline_settings(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        assert cfg["pipeline"]["auto_approve_threshold"] == 0.90
        assert cfg["pipeline"]["llm_enabled"] is False
        assert cfg["pipeline"]["batch_size"] == 10

    def test_pipeline_defaults(self, legacy_format_yaml):
        cfg = load_import_config(legacy_format_yaml)
        assert cfg["pipeline"]["auto_approve_threshold"] == 0.85
        assert cfg["pipeline"]["llm_enabled"] is True
        assert cfg["pipeline"]["batch_size"] == 15
        assert cfg["pipeline"]["backup_before_import"] is True
        assert cfg["pipeline"]["auto_learn"] is True
        assert cfg["pipeline"]["auto_archive"] is True

    def test_loads_legacy_format(self, legacy_format_yaml):
        cfg = load_import_config(legacy_format_yaml)
        assert "prosperity" in cfg["institutions"]
        inst = cfg["institutions"]["prosperity"]
        assert inst["export_method"] == "playwright"
        assert inst["rules_file"] == "prosperity"
        assert inst["download"]["bank_url"] == "https://example.com/login"

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(ImportConfigError, match="not found"):
            load_import_config(str(tmp_path / "nonexistent.yaml"))

    def test_invalid_yaml_raises(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text(":\n  :\n    - :\n  ]\n")
        with pytest.raises(ImportConfigError, match="Failed to parse"):
            load_import_config(str(bad))

    def test_non_dict_yaml_raises(self, tmp_path):
        bad = tmp_path / "list.yaml"
        bad.write_text("- item1\n- item2\n")
        with pytest.raises(ImportConfigError, match="Expected a YAML mapping"):
            load_import_config(str(bad))

    def test_empty_yaml_uses_defaults(self, tmp_path):
        empty = tmp_path / "empty.yaml"
        empty.write_text("{}\n")
        cfg = load_import_config(str(empty))
        assert cfg["downloads_dir"] == "import"
        assert cfg["institutions"] == {}

    def test_institution_accounts(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        accts = cfg["institutions"]["prosperity"]["accounts"]
        assert len(accts) == 1
        assert accts[0]["id"] == "YMaximum-x0697"
        assert accts[0]["ledger_account"] == "assets:bank:prosperity:YMaximum-x0697"

    def test_stores_config_path(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        assert cfg["_config_path"] == new_format_yaml


# ── _synthesize_institutions tests ────────────────────────────────────


class TestSynthesizeInstitutions:
    def test_basic_synthesis(self):
        raw = {
            "bank_mappings": {"export_": "prosperity"},
            "csv_patterns": ["export_*.csv"],
            "download": {"bank_url": "https://example.com"},
        }
        result = _synthesize_institutions(raw)
        assert "prosperity" in result
        assert result["prosperity"]["export_method"] == "playwright"

    def test_manual_when_no_url(self):
        raw = {
            "bank_mappings": {"chase_": "chase"},
            "csv_patterns": ["chase_*.csv"],
        }
        result = _synthesize_institutions(raw)
        assert result["chase"]["export_method"] == "manual"

    def test_empty_mappings(self):
        assert _synthesize_institutions({}) == {}
        assert _synthesize_institutions({"bank_mappings": "bad"}) == {}

    def test_pattern_fallback(self):
        raw = {"bank_mappings": {"foo_": "foobank"}}
        result = _synthesize_institutions(raw)
        pats = result["foobank"]["accounts"][0]["csv_patterns"]
        assert pats == ["foo_*.csv"]


# ── resolve_institution tests ─────────────────────────────────────────


class TestResolveInstitution:
    def test_by_bank_name(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        key, acct = resolve_institution(cfg, bank_name="prosperity")
        assert key == "prosperity"
        assert acct["id"] == "YMaximum-x0697"

    def test_by_csv_pattern(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        key, acct = resolve_institution(cfg, csv_path="import/export_2026.csv")
        assert key == "prosperity"

    def test_csv_pattern_chase(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        key, acct = resolve_institution(cfg, csv_path="import/chase_march.csv")
        assert key == "chase"
        assert acct["id"] == "savings-1234"

    def test_unknown_bank_raises(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        with pytest.raises(ImportConfigError, match="not found"):
            resolve_institution(cfg, bank_name="unknown")

    def test_no_match_raises(self, new_format_yaml):
        cfg = load_import_config(new_format_yaml)
        with pytest.raises(ImportConfigError, match="Cannot determine"):
            resolve_institution(cfg, csv_path="import/random_file.csv")

    def test_account_id_fallback(self, tmp_path):
        """When csv_patterns don't match, fall back to account-ID substring."""
        cfg_path = tmp_path / "etc" / "import.yaml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(textwrap.dedent("""\
            institutions:
              prosperity:
                name: "Prosperity Bank"
                export_method: playwright
                accounts:
                  - id: "YMaximum-x0697"
                    name: "Checking"
                    csv_patterns: ["export_*-YMax*.csv"]
                  - id: "Savings-x2994"
                    name: "Savings 2"
                    csv_patterns: ["export_*-Sav2994*.csv"]
                    rules_file: prosperity-savings-x2994
                    journal_file: "data/2026-Savings-x2994.journal"
        """))
        cfg = load_import_config(str(cfg_path))
        key, acct = resolve_institution(
            cfg, csv_path="import/Savings-x2994-export_20260316.csv")
        assert key == "prosperity"
        assert acct["id"] == "Savings-x2994"

    def test_account_id_longest_match(self, tmp_path):
        """When multiple account IDs match, prefer the longest."""
        cfg_path = tmp_path / "etc" / "import.yaml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(textwrap.dedent("""\
            institutions:
              bank:
                name: "Test Bank"
                export_method: manual
                accounts:
                  - id: "Savings"
                    name: "Generic Savings"
                  - id: "Savings-x2994"
                    name: "Specific Savings"
        """))
        cfg = load_import_config(str(cfg_path))
        key, acct = resolve_institution(
            cfg, csv_path="import/Savings-x2994-export.csv")
        assert acct["id"] == "Savings-x2994"

    def test_single_institution_auto(self, tmp_path):
        cfg_path = tmp_path / "etc" / "import.yaml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(textwrap.dedent("""\
            institutions:
              mybank:
                name: "My Bank"
                export_method: manual
                accounts:
                  - id: main
                    name: Main
        """))
        cfg = load_import_config(str(cfg_path))
        key, acct = resolve_institution(cfg)
        assert key == "mybank"

    def test_no_institutions_raises(self, tmp_path):
        cfg_path = tmp_path / "empty.yaml"
        cfg_path.write_text("{}\n")
        cfg = load_import_config(str(cfg_path))
        with pytest.raises(ImportConfigError, match="No institutions"):
            resolve_institution(cfg)


# ── list_institutions / format tests ──────────────────────────────────


class TestListInstitutions:
    def test_lists_all(self, new_format_yaml, rules_dir):
        cfg = load_import_config(new_format_yaml)
        cfg["_project_root"] = str(rules_dir.parent)
        items = list_institutions(cfg)
        assert len(items) == 2
        keys = {i["key"] for i in items}
        assert keys == {"prosperity", "chase"}

    def test_counts_rules(self, new_format_yaml, rules_dir):
        cfg = load_import_config(new_format_yaml)
        cfg["_project_root"] = str(rules_dir.parent)
        items = list_institutions(cfg)
        prosp = next(i for i in items if i["key"] == "prosperity")
        assert prosp["rules_exist"] is True
        assert prosp["rule_count"] == 2

    def test_format_output(self, new_format_yaml, rules_dir):
        cfg = load_import_config(new_format_yaml)
        cfg["_project_root"] = str(rules_dir.parent)
        text = format_institution_list(cfg)
        assert "prosperity" in text
        assert "Prosperity Bank" in text
        assert "playwright" in text

    def test_empty_config(self, tmp_path):
        cfg_path = tmp_path / "empty.yaml"
        cfg_path.write_text("{}\n")
        cfg = load_import_config(str(cfg_path))
        assert format_institution_list(cfg) == "No institutions configured."
