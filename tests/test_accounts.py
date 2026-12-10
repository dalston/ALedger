"""Tests for hl_accounts — flat Account view over the institution registry."""
from __future__ import annotations

import textwrap

import pytest

from hl.hl_accounts import (
    Account,
    ImportConfigError,
    find_by_name,
    load_accounts,
    primary_account,
)


@pytest.fixture()
def two_institution_yaml(tmp_path):
    cfg = tmp_path / "etc" / "import.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(textwrap.dedent("""\
        downloads_dir: import
        ledger_file: main.journal
        archive_dir: imported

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
                csv_patterns: ["Prosperity_Bank-Checking-*.csv"]
          chase:
            name: "Chase Bank"
            export_method: manual
            rules_file: chase
            accounts:
              - id: "savings-1234"
                name: "Savings"
                type: savings
                ledger_account: "assets:bank:chase:savings-1234"
                csv_patterns: ["chase_*.csv"]
    """))
    return str(cfg)


@pytest.fixture()
def explicit_primary_yaml(tmp_path):
    cfg = tmp_path / "etc" / "import.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(textwrap.dedent("""\
        institutions:
          first:
            name: "First Bank"
            rules_file: first
            accounts:
              - id: "a1"
                name: "AccountOne"
                type: checking
                ledger_account: "assets:bank:first:a1"
                csv_patterns: ["a1-*.csv"]
          second:
            name: "Second Bank"
            rules_file: second
            accounts:
              - id: "b2"
                name: "AccountTwo"
                type: savings
                ledger_account: "assets:bank:second:b2"
                csv_patterns: ["b2-*.csv"]
                primary: true
    """))
    return str(cfg)


@pytest.fixture()
def legacy_yaml(tmp_path):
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
    """))
    return str(cfg)


@pytest.fixture()
def unknown_kind_yaml(tmp_path):
    cfg = tmp_path / "etc" / "import.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(textwrap.dedent("""\
        institutions:
          weird:
            name: "Weird"
            rules_file: weird
            accounts:
              - id: "x"
                name: "X"
                ledger_account: "assets:bank:weird:x"
                csv_patterns: ["x-*.csv"]
    """))
    return str(cfg)


# ── load_accounts ─────────────────────────────────────────────────────


class TestLoadAccounts:
    def test_new_format_two_institutions(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        assert len(accts) == 2
        keys = {a.institution_key for a in accts}
        assert keys == {"prosperity", "chase"}

    def test_first_account_marked_primary_when_no_explicit(
            self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        assert accts[0].primary is True
        assert accts[1].primary is False

    def test_explicit_primary_wins(self, explicit_primary_yaml):
        accts = load_accounts(explicit_primary_yaml)
        primaries = [a for a in accts if a.primary]
        assert len(primaries) == 1
        assert primaries[0].account_id == "b2"

    def test_legacy_format_synthesized(self, legacy_yaml):
        accts = load_accounts(legacy_yaml)
        assert len(accts) == 1
        assert accts[0].institution_key == "prosperity"
        assert accts[0].kind == "checking"
        assert accts[0].primary is True

    def test_kind_defaults_to_checking_when_missing(self, unknown_kind_yaml):
        accts = load_accounts(unknown_kind_yaml)
        assert accts[0].kind == "checking"

    def test_account_fields_populated(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        a = next(a for a in accts if a.institution_key == "prosperity")
        assert a.account_id == "YMaximum-x0697"
        assert a.name == "Checking"
        assert a.kind == "checking"
        assert a.journal_account == \
            "assets:bank:prosperity:YMaximum-x0697"
        assert a.rules_file == "prosperity"
        assert "Prosperity_Bank-Checking-*.csv" in a.csv_patterns


# ── primary_account ───────────────────────────────────────────────────


class TestPrimaryAccount:
    def test_returns_primary(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        assert primary_account(accts).institution_key == "prosperity"

    def test_returns_explicit_primary(self, explicit_primary_yaml):
        accts = load_accounts(explicit_primary_yaml)
        assert primary_account(accts).account_id == "b2"

    def test_empty_returns_none(self):
        assert primary_account([]) is None


# ── find_by_name ──────────────────────────────────────────────────────


class TestFindByName:
    def test_match_by_display_name(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        a = find_by_name(accts, "Checking")
        assert a is not None and a.institution_key == "prosperity"

    def test_match_by_account_id(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        a = find_by_name(accts, "savings-1234")
        assert a is not None and a.institution_key == "chase"

    def test_match_by_qualified_name(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        a = find_by_name(accts, "chase:savings-1234")
        assert a is not None and a.account_id == "savings-1234"

    def test_match_case_insensitive(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        a = find_by_name(accts, "CHECKING")
        assert a is not None

    def test_no_match_returns_none(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        assert find_by_name(accts, "nonexistent") is None

    def test_empty_string_returns_none(self, two_institution_yaml):
        accts = load_accounts(two_institution_yaml)
        assert find_by_name(accts, "") is None


# ── Aliases ───────────────────────────────────────────────────────────


class TestAliases:
    def test_journal_path_account_alias(self):
        a = Account(
            name="X", institution_key="i", institution_name="I",
            account_id="x", journal_account="assets:x", rules_file="r",
            csv_patterns=("x-*.csv",), kind="checking", primary=True,
        )
        assert a.journal_path_account == "assets:x"

    def test_csv_glob_alias(self):
        a = Account(
            name="X", institution_key="i", institution_name="I",
            account_id="x", journal_account="assets:x", rules_file="r",
            csv_patterns=("x-*.csv", "y-*.csv"), kind="checking",
            primary=True,
        )
        assert a.csv_glob == ("x-*.csv", "y-*.csv")


# ── Errors ────────────────────────────────────────────────────────────


class TestErrors:
    def test_missing_config_raises(self, tmp_path):
        missing = str(tmp_path / "nope.yaml")
        with pytest.raises(ImportConfigError):
            load_accounts(missing)
