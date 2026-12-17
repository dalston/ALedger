"""test_errors_redaction — central errors, verbose mode, log redaction.

Covers the error-handling slice: coded one-line errors + exit codes,
verbose flag/env, and the redactor (no passwords, no financial data
in logs). No network, no TTY. The ephemeral-token gating test runs
under pytest (stderr is not a TTY), which is exactly the case where
the token VALUE must be withheld.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from aledger.cli import main as cli_main
from aledger.core import errors as err_mod
from aledger.core.errors import (AledgerError, extract_verbose,
                                 format_error, from_exception, guard,
                                 is_verbose, report_error,
                                 report_unexpected, set_verbose)
from aledger.core.logging import import_summary, log, redact
from aledger.journal import JournalError, parse_journal
from aledger.remote import RemoteError

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _verbose_off():
    """Verbose is process-global: every test starts terse."""
    set_verbose(False)
    yield
    set_verbose(False)


# --- error format -------------------------------------------------------

def test_format_error_is_one_coded_line():
    err = AledgerError("no-journal", "no journal at /tmp/x/main.journal")
    line = format_error(err)
    assert line.startswith("aledger: no-journal: no journal at /tmp/x/")
    assert "(hint: run `aledger init --example`" in line
    assert "\n" not in line
    assert err.exit_code == 1


def test_usage_code_exits_2():
    assert AledgerError("usage", "bad flag").exit_code == 2
    assert AledgerError("bad-date", "bad date").exit_code == 2


def test_unknown_code_rejected():
    with pytest.raises(ValueError):
        AledgerError("no-such-code", "x")


def test_report_error_returns_exit_code(capsys):
    assert report_error(AledgerError("no-csv", "CSV not found: /tmp/x.csv")) == 1
    assert "aledger: no-csv: CSV not found" in capsys.readouterr().err


def test_guard_maps_journal_file_and_remote_errors(capsys):
    @guard
    def _boom(kind):
        if kind == "journal":
            raise JournalError("line 3: cannot parse line")
        if kind == "remote":
            raise RemoteError("connection refused to http://127.0.0.1:8080",
                              code="remote-unreachable")
        if kind == "missing":
            raise FileNotFoundError("no such file: /tmp/nope.csv")
        raise RuntimeError("kaboom")
    assert _boom("journal") == 1
    assert "aledger: bad-journal:" in capsys.readouterr().err
    assert _boom("remote") == 1
    assert "aledger: remote-unreachable:" in capsys.readouterr().err
    assert _boom("missing") == 1
    assert "aledger: not-found:" in capsys.readouterr().err
    assert _boom("other") == 1
    assert "aledger: internal: unexpected RuntimeError: kaboom" \
        in capsys.readouterr().err


def test_unexpected_shows_traceback_only_when_verbose(capsys):
    try:
        raise RuntimeError("kaboom")
    except RuntimeError as exc:
        assert report_unexpected(exc) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert "aledger: internal: unexpected RuntimeError: kaboom" in err
    set_verbose(True)
    try:
        raise RuntimeError("kaboom")
    except RuntimeError as exc:
        assert report_unexpected(exc) == 1
    err = capsys.readouterr().err
    assert "Traceback" in err
    assert "RuntimeError: kaboom" in err


def test_from_exception_passthrough():
    err = AledgerError("bad-date", "bad")
    assert from_exception(err) is err


# --- verbose ------------------------------------------------------------

def test_extract_verbose_before_and_after_subcommand():
    assert extract_verbose(["--verbose", "check"]) == (True, ["check"])
    assert extract_verbose(["check", "-v"]) == (True, ["check"])
    assert extract_verbose(["check"]) == (False, ["check"])
    assert extract_verbose(["--verbose", "budget", "init", "--verbose"]) == \
        (True, ["budget", "init"])


def test_verbose_env_var_is_read_at_import():
    env = {"PYTHONPATH": "lib", "ALEDGER_VERBOSE": "1", "PATH": "/usr/bin:/bin"}
    proc = subprocess.run(
        [sys.executable, "-c",
         "from aledger.core.errors import is_verbose; print(is_verbose())"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    assert proc.stdout.strip() == "True"


def test_cli_terse_vs_verbose(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["check"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("aledger: no-journal:")
    assert "aledger: verbose:" not in err
    assert cli_main(["--verbose", "check"]) == 1
    err = capsys.readouterr().err
    assert "aledger: no-journal:" in err
    assert "aledger: verbose: command: check" in err
    assert "data_root:" in err  # combined context line
    assert "token source:" in err


def test_cli_verbose_after_subcommand(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["check", "--verbose"]) == 1
    assert "aledger: verbose:" in capsys.readouterr().err


def test_budget_bad_date_is_usage_exit_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["budget", "init", "--from", "bogus",
                     "--to", "today"]) == 2
    assert "aledger: bad-date:" in capsys.readouterr().err


def test_remote_unreachable_is_coded(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    monkeypatch.delenv("ALEDGER_URL", raising=False)
    assert cli_main(["remote", "--url", "http://127.0.0.1:1",
                     "status"]) == 1
    assert "aledger: remote-unreachable:" in capsys.readouterr().err


def test_argparse_usage_still_exits_2():
    with pytest.raises(SystemExit) as exc:
        cli_main(["--no-such-flag"])
    assert exc.value.code == 2


# --- redaction: secrets -------------------------------------------------

def test_redact_url_with_credentials():
    out = redact("https://alice:s3cretPass@db.example.com:5432/x?y=1")
    assert "s3cretPass" not in out
    assert "alice:***@db.example.com" in out
    assert redact("https://:onlypass@host/x") == "https://***@host/x"


def test_redact_bearer_and_basic_headers():
    assert redact("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.x.y") == \
        "Authorization: Bearer ***"
    assert redact("authorization: bearer abcdef123456") == \
        "authorization: bearer ***"
    assert redact("Authorization: Basic dXNlcjpwYXNz") == \
        "Authorization: Basic ***"
    assert redact("failed, Bearer abcdef123456 sent") == \
        "failed, Bearer *** sent"


def test_redact_secret_query_string_and_kv():
    out = redact("GET /api/x?password=hunter2&token=abc123&ok=1")
    assert "hunter2" not in out and "abc123" not in out
    assert "password=***" in out and "token=***" in out
    assert "ok=1" in out
    assert redact("password=hunter2&user=bob") == "password=***&user=bob"
    out = redact('body {"password": "hunter2", "user": "bob"}')
    assert "hunter2" not in out
    assert '"password": "***"' in out


def test_redact_live_secret_env_value(monkeypatch):
    monkeypatch.setenv("ALEDGER_WEB_TOKEN", "tok-abc123XYZsecret")
    assert redact("token in use: tok-abc123XYZsecret") == "token in use: ***"
    assert redact("export ALEDGER_WEB_TOKEN=tok-abc123XYZsecret") == \
        "export ALEDGER_WEB_TOKEN=***"


def test_redact_is_idempotent():
    once = redact("Authorization: Bearer abcdef123456")
    assert redact(once) == once


# --- redaction: financial data ------------------------------------------

def test_redact_money_and_accounts():
    out = redact("2026-01-05 WALMART $90.41 expenses:food:grocery")
    assert "$90.41" not in out
    assert "expenses:food:grocery" not in out
    assert "<account>" in out
    assert redact("balance 100.00 USD in assets:bank:checking") == \
        "balance *** in <account>"
    # Counts survive: redaction must not eat the numbers we DO log.
    assert redact("imported 25 rows, 3 duplicates") == \
        "imported 25 rows, 3 duplicates"


def test_import_summary_counts_only():
    assert import_summary(28, 25, 3, 1) == \
        "imported 25 rows, 3 duplicates skipped, 1 uncategorised " \
        "(28 rows read)"


def test_log_redacts(capsys):
    log("Authorization: Bearer abcdef123456 for $90.41")
    err = capsys.readouterr().err
    assert "abcdef123456" not in err
    assert "$90.41" not in err
    assert "Bearer ***" in err


def test_journal_errors_carry_no_financial_data():
    with pytest.raises(JournalError) as exc:
        parse_journal("2026-01-01 WALMART SUPERCENTER\n"
                      "    assets:bank:checking  $-90.41\n"
                      "    expenses:food:grocery  $90.41\n"
                      "garbage line\n")
    assert "WALMART" not in str(exc.value)
    assert "90.41" not in str(exc.value)
    assert "line 4: cannot parse line" in str(exc.value)
    with pytest.raises(JournalError) as exc:
        parse_journal("2026-01-01 SECRET MERCHANT\n"
                      "    assets:bank:checking  $-10.00\n"
                      "    expenses:food:grocery  $9.00\n")
    assert "SECRET MERCHANT" not in str(exc.value)
    assert "10.00" not in str(exc.value) and "9.00" not in str(exc.value)
    assert "unbalanced" in str(exc.value)


def test_journal_error_never_embeds_raw_line_even_verbose():
    # Verbose tracebacks reach docker logs; raw journal content
    # (descriptions/amounts) must never ride along.
    set_verbose(True)
    with pytest.raises(JournalError) as exc:
        parse_journal("garbage line\n")
    assert "garbage line" not in str(exc.value)
    assert "line 1: cannot parse line" in str(exc.value)


# --- ephemeral token gating ---------------------------------------------

def test_web_token_source(monkeypatch, tmp_path):
    from aledger.core.config import web_token_source
    monkeypatch.setenv("ALEDGER_WEB_TOKEN", "tok-abc123XYZsecret")
    assert web_token_source() == "env"
    monkeypatch.delenv("ALEDGER_WEB_TOKEN")
    root = tmp_path / "data"
    (root / "config").mkdir(parents=True)
    (root / "config" / ".web-token").write_text("tok-abc123XYZsecret")
    assert web_token_source(root=root) == "file"
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory")
    assert web_token_source(root=blocked) == "none"
    from aledger.core.config import web_token
    import aledger.core.config as cfg_mod
    monkeypatch.setattr(cfg_mod, "_EPHEMERAL_TOKEN", None)
    web_token(root=blocked)  # mints the in-process fallback
    assert web_token_source(root=blocked) == "ephemeral"


def test_ephemeral_token_value_withheld_when_non_interactive(
        monkeypatch, tmp_path, capsys):
    """Non-TTY run: warning + fix print, but never the token value."""
    import aledger.core.config as cfg_mod
    from aledger.core.config import web_token
    monkeypatch.delenv("ALEDGER_WEB_TOKEN", raising=False)
    monkeypatch.setattr(cfg_mod, "_EPHEMERAL_TOKEN", None)
    blocked = tmp_path / "data"
    blocked.write_text("not a directory")
    token = web_token(root=blocked)
    err = capsys.readouterr().err
    assert "ephemeral" in err.lower()
    assert token not in err
    assert "withheld" in err


def test_ephemeral_token_value_shown_when_verbose(
        monkeypatch, tmp_path, capsys):
    """Verbose run: the operator asked for detail, so the just-generated
    ephemeral value may print to stderr (never to a log file)."""
    import aledger.core.config as cfg_mod
    from aledger.core.config import web_token
    monkeypatch.delenv("ALEDGER_WEB_TOKEN", raising=False)
    monkeypatch.setattr(cfg_mod, "_EPHEMERAL_TOKEN", None)
    set_verbose(True)
    blocked = tmp_path / "data"
    blocked.write_text("not a directory")
    token = web_token(root=blocked)
    err = capsys.readouterr().err
    assert token in err
