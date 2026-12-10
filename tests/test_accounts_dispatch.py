"""Tests for per-account import dispatch (Step 7.3 / 7.4).

Covers:

* :func:`hl.hl_accounts.dispatch_csv` — filename-pattern matching,
  explicit ``--account`` override, ambiguous matches, single-account
  fallback, legacy single-account configs, and error hint quality.
* :func:`hl.hl_latest.cmd_per_account` — most-recent CSV per
  registered account.
"""
from __future__ import annotations

import os
import textwrap
import time

import pytest

from hl.hl_accounts import (
    Account,
    ImportConfigError,
    dispatch_csv,
    load_accounts,
)
from hl import hl_latest


# ── Fixtures ──────────────────────────────────────────────────────────


def _write_yaml(tmp_path, body: str) -> str:
    cfg = tmp_path / "etc" / "import.yaml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(textwrap.dedent(body))
    return str(cfg)


@pytest.fixture()
def two_account_yaml(tmp_path):
    return _write_yaml(tmp_path, """\
        downloads_dir: import
        ledger_file: main.journal
        archive_dir: imported

        institutions:
          prosperity:
            name: "Prosperity Bank"
            rules_file: prosperity
            accounts:
              - id: "YMaximum-x0697"
                name: "Checking"
                type: checking
                ledger_account: "assets:bank:prosperity:YMaximum-x0697"
                csv_patterns: ["Prosperity_Bank-Checking-*.csv"]
          chase:
            name: "Chase Bank"
            rules_file: chase
            accounts:
              - id: "savings-1234"
                name: "Savings"
                type: savings
                ledger_account: "assets:bank:chase:savings-1234"
                csv_patterns: ["chase_*.csv"]
    """)


@pytest.fixture()
def overlapping_yaml(tmp_path):
    """Two accounts whose csv_patterns both match a generic file."""
    return _write_yaml(tmp_path, """\
        institutions:
          alpha:
            name: "Alpha"
            rules_file: alpha
            accounts:
              - id: "a"
                name: "Aa"
                type: checking
                ledger_account: "assets:bank:alpha:a"
                csv_patterns: ["export-*.csv"]
          beta:
            name: "Beta"
            rules_file: beta
            accounts:
              - id: "b"
                name: "Bb"
                type: checking
                ledger_account: "assets:bank:beta:b"
                csv_patterns: ["export-*.csv"]
    """)


@pytest.fixture()
def legacy_single_yaml(tmp_path):
    """Legacy single-account format (no institutions: block)."""
    return _write_yaml(tmp_path, """\
        downloads_dir: import
        ledger_file: main.journal
        archive_dir: imported
        csv_patterns:
          - "export_*.csv"
        bank_mappings:
          export_: prosperity
    """)


# ── dispatch_csv: filename matching ───────────────────────────────────


class TestDispatchByFilename:
    def test_unique_match_returns_account(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        a = dispatch_csv(accts, "import/Prosperity_Bank-Checking-2026.csv")
        assert a.institution_key == "prosperity"

    def test_unique_match_for_other_account(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        a = dispatch_csv(accts, "import/chase_2026-01.csv")
        assert a.institution_key == "chase"

    def test_match_uses_basename_only(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        a = dispatch_csv(
            accts, "/abs/path/with/dirs/Prosperity_Bank-Checking-x.csv"
        )
        assert a.institution_key == "prosperity"

    def test_no_match_with_multiple_accounts_errors(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        with pytest.raises(ImportConfigError) as exc:
            dispatch_csv(accts, "import/random.csv")
        msg = str(exc.value)
        assert "random.csv" in msg
        assert "--account" in msg
        # Hint must list every available account so the user can pick.
        assert "prosperity:YMaximum-x0697" in msg
        assert "chase:savings-1234" in msg

    def test_single_account_fallback(self, legacy_single_yaml):
        """Legacy / single-account configs accept any CSV."""
        accts = load_accounts(legacy_single_yaml)
        assert len(accts) == 1
        a = dispatch_csv(accts, "import/whatever.csv")
        assert a.institution_key == "prosperity"


# ── dispatch_csv: ambiguous matches ───────────────────────────────────


class TestDispatchAmbiguous:
    def test_ambiguous_csv_raises_with_hint(self, overlapping_yaml):
        accts = load_accounts(overlapping_yaml)
        with pytest.raises(ImportConfigError) as exc:
            dispatch_csv(accts, "import/export-2026-01.csv")
        msg = str(exc.value)
        assert "export-2026-01.csv" in msg
        assert "multiple accounts" in msg
        assert "--account" in msg
        assert "alpha:a" in msg
        assert "beta:b" in msg

    def test_ambiguous_resolved_by_account_arg(self, overlapping_yaml):
        accts = load_accounts(overlapping_yaml)
        a = dispatch_csv(
            accts, "import/export-2026-01.csv", account_name="beta:b",
        )
        assert a.institution_key == "beta"


# ── dispatch_csv: --account override ──────────────────────────────────


class TestDispatchByAccountArg:
    def test_explicit_overrides_filename(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        # Filename pattern matches prosperity but caller asks for chase.
        a = dispatch_csv(
            accts,
            "import/Prosperity_Bank-Checking-x.csv",
            account_name="Savings",
        )
        assert a.institution_key == "chase"

    def test_account_name_by_id(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        a = dispatch_csv(
            accts, "import/random.csv", account_name="savings-1234",
        )
        assert a.institution_key == "chase"

    def test_account_name_qualified(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        a = dispatch_csv(
            accts, "import/random.csv", account_name="prosperity:YMaximum-x0697",
        )
        assert a.institution_key == "prosperity"

    def test_unknown_account_errors_with_hint(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        with pytest.raises(ImportConfigError) as exc:
            dispatch_csv(
                accts, "import/random.csv", account_name="nonexistent",
            )
        msg = str(exc.value)
        assert "nonexistent" in msg
        assert "Available" in msg
        assert "prosperity:YMaximum-x0697" in msg
        assert "chase:savings-1234" in msg

    def test_empty_string_falls_through_to_filename(self, two_account_yaml):
        accts = load_accounts(two_account_yaml)
        a = dispatch_csv(
            accts, "import/chase_2026.csv", account_name="",
        )
        assert a.institution_key == "chase"


# ── dispatch_csv: empty registry ──────────────────────────────────────


class TestDispatchEmptyRegistry:
    def test_no_accounts_raises(self):
        with pytest.raises(ImportConfigError) as exc:
            dispatch_csv([], "import/x.csv")
        assert "No accounts configured" in str(exc.value)


# ── hl latest per-account ─────────────────────────────────────────────


class TestPerAccountLatest:
    @staticmethod
    def _touch(path: str, mtime: float) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("")
        os.utime(path, (mtime, mtime))

    def test_picks_newest_per_account(
            self, two_account_yaml, tmp_path, capsys):
        dl = tmp_path / "import"
        dl.mkdir()
        # Two prosperity files; newer one should win.
        now = time.time()
        self._touch(
            str(dl / "Prosperity_Bank-Checking-old.csv"), now - 3600,
        )
        self._touch(
            str(dl / "Prosperity_Bank-Checking-new.csv"), now - 60,
        )
        # One chase file.
        self._touch(str(dl / "chase_2026.csv"), now - 1800)
        # An unrelated CSV that shouldn't match anything.
        self._touch(str(dl / "irrelevant.csv"), now)

        hl_latest.cmd_per_account(
            downloads_dir=str(dl),
            config_path=two_account_yaml,
            verbose=False,
        )
        out = capsys.readouterr().out
        assert "Prosperity_Bank-Checking-new.csv" in out
        assert "Prosperity_Bank-Checking-old.csv" not in out
        assert "chase_2026.csv" in out
        # Both qualified labels appear.
        assert "prosperity:YMaximum-x0697" in out
        assert "chase:savings-1234" in out

    def test_reports_missing_csv_for_account(
            self, two_account_yaml, tmp_path, capsys):
        dl = tmp_path / "import"
        dl.mkdir()
        self._touch(
            str(dl / "Prosperity_Bank-Checking-only.csv"), time.time(),
        )
        hl_latest.cmd_per_account(
            downloads_dir=str(dl),
            config_path=two_account_yaml,
            verbose=False,
        )
        out = capsys.readouterr().out
        assert "Prosperity_Bank-Checking-only.csv" in out
        assert "(no CSV found)" in out

    def test_missing_downloads_dir_emits_error(
            self, two_account_yaml, tmp_path, capsys):
        hl_latest.cmd_per_account(
            downloads_dir=str(tmp_path / "does-not-exist"),
            config_path=two_account_yaml,
            verbose=False,
        )
        err = capsys.readouterr().err
        assert "downloads dir not found" in err
