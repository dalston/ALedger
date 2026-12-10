"""test_tui_cli — headless runs of the three TUI commands via the
`aledger` CLI. No TTY, no curses: --list / --print / --day /
--apply exercise the same code paths the screens call."""
from __future__ import annotations

from aledger.cli import main as cli_main

ORG_ARGS = ["--organization", "organization-1"]


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["init", "--example"]) == 0


def test_categories_list_headless(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    assert cli_main(["categories", "--list"] + ORG_ARGS) == 0
    out = capsys.readouterr().out
    assert "assets:bank:checking  $16,831.50" in out
    assert "expenses:food:grocery" in out
    assert "164 transactions" in out


def test_categories_rename_needs_yes(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    # No --yes: usage error, nothing written.
    assert cli_main(["categories", "--rename",
                     "expenses:food:grocery",
                     "expenses:food:groceries"] + ORG_ARGS) != 0
    assert cli_main(["categories", "--list"] + ORG_ARGS) == 0
    assert "expenses:food:grocery" in capsys.readouterr().out


def test_categories_rename_headless(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    assert cli_main(["categories", "--rename",
                     "expenses:food:grocery",
                     "expenses:food:groceries", "--yes"] + ORG_ARGS) == 0
    out = capsys.readouterr().out
    assert "renamed 18 postings" in out
    assert "backup:" in out
    assert cli_main(["check"] + ORG_ARGS) == 0


def test_calendar_print_and_day(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    assert cli_main(["calendar", "--print", "2026-03"] + ORG_ARGS) == 0
    out = capsys.readouterr().out
    assert "March 2026" in out
    assert "2026-03-01: 1 txn  $3,735.63" in out
    assert "29 transactions, 23 days with expenses" in out
    assert cli_main(["calendar", "--day", "2026-01-01"] + ORG_ARGS) == 0
    out = capsys.readouterr().out
    assert "Opening balances" in out
    assert "2 transactions on 2026-01-01" in out


def test_calendar_bad_month(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    assert cli_main(["calendar", "--print", "2026-13"] + ORG_ARGS) != 0
    assert cli_main(["calendar", "--day", "not-a-date"] + ORG_ARGS) != 0


def test_classify_list_and_apply(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    path = tmp_path / "organizations" / "organization-1" / "journal" \
        / "main.journal"
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n2026-06-15 WALMART SUPERCENTER #4521\n"
                 "    assets:bank:checking  $-120.00\n"
                 "    expenses:uncategorized  $120.00\n")
    assert cli_main(["classify", "--list"] + ORG_ARGS) == 0
    out = capsys.readouterr().out
    assert "WALMART SUPERCENTER #4521 -> expenses:food:grocery" in out
    assert "1 uncategorized" in out
    assert cli_main(["classify", "--apply", "164",
                     "--account", "expenses:food:grocery",
                     "--yes"] + ORG_ARGS) == 0
    assert cli_main(["classify", "--list"] + ORG_ARGS) == 0
    assert "(queue empty" in capsys.readouterr().out
    assert cli_main(["check"] + ORG_ARGS) == 0


def test_classify_apply_needs_account_and_yes(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    assert cli_main(["classify", "--apply", "0",
                     "--yes"] + ORG_ARGS) != 0
    assert cli_main(["classify", "--apply", "0",
                     "--account", "expenses:food:grocery"]
                    + ORG_ARGS) != 0


def test_tui_without_tty_is_a_one_line_error(tmp_path, monkeypatch, capsys):
    """Interactive screens with no TTY fail cleanly (stdin is not a
    TTY under pytest) and name the headless flag."""
    _seed(tmp_path, monkeypatch)
    for cmd in ("categories", "calendar", "classify"):
        assert cli_main([cmd] + ORG_ARGS) != 0
        err = capsys.readouterr().err
        assert "no-tty" in err
        assert "--list" in err or "--print" in err or "--dry-run" in err


def test_curses_available_and_common_helpers():
    import curses  # noqa: F401 — smoke: stdlib curses imports here
    from aledger.tui.common import truncate

    assert truncate("abcdef", 4) == "abc…"
    assert truncate("ab", 4) == "ab"
