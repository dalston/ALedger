"""test_lint — services.lint engine + `aledger lint` CLI.

Synthetic text only. Also pins the privacy invariant: diagnostic
messages/hints never embed amounts, descriptions, account names,
or rule patterns.
"""
from __future__ import annotations

import json

import pytest

from aledger.lint_cmd import main as lint_main
from aledger.services import lint

CLEAN_JOURNAL = """\
commodity $1,000.00
commodity 0.00000000 BTC

2026-01-02 STORE
    assets:bank:checking         $-10.00
    expenses:food:grocery         $10.00

2026-01-03 BUY BTC
    assets:crypto:btc             0.005 BTC @ $98,000.00
    assets:bank:checking          $-490.00
"""


def codes(items):
    return [(d["line"], d["severity"], d["code"]) for d in items]


def test_clean_journal_and_budget():
    assert lint.lint_text("main.journal", CLEAN_JOURNAL) == []
    budget = "~ monthly\n    (expenses:food)  $100.00\n" \
             "    income:salary  $-100.00\n"
    assert lint.lint_text("budget.journal", budget) == []


def test_orphan_line_735():
    """The incident: a wrapped CSV description orphans a line."""
    txn = ("2026-01-02 STORE\n"
           "    assets:bank:checking  $-1.00\n"
           "    expenses:food  $1.00\n")
    text = txn * 244                       # 732 lines
    text += "2026-01-03 STORE\n"           # 733
    text += "    assets:bank:checking  $-1.00\n"  # 734
    text += "orphaned description tail\n"  # 735
    text += "    expenses:food  $1.00\n"
    items = lint.lint_text("main.journal", text)
    assert codes(items) == [(735, "error", "journal-parse")]
    assert items[0]["file"] == "main.journal"
    assert items[0]["col"] == 1 and items[0]["hint"]


def test_unbalanced_and_no_financial_data_in_messages():
    text = ("2026-01-02 SECRETSTORE\n"
            "    assets:bank:checking  $-123.45\n"
            "    expenses:food  $100.00\n")
    items = lint.lint_text("main.journal", text)
    assert codes(items) == [(1, "error", "journal-unbalanced")]
    blob = json.dumps(items)
    assert "SECRETSTORE" not in blob
    assert "123.45" not in blob and "100" not in blob
    assert "expenses:food" not in blob


def test_balancing_posting_is_clean():
    text = ("2026-01-02 STORE\n"
            "    expenses:food  $10.00\n"
            "    assets:bank:checking\n")
    assert lint.lint_text("main.journal", text) == []


def test_journal_date_account_amount_checks():
    text = ("01/02/2026 STORE\n"
            "    expenses:food  $10.00\n"
            "    assets:cash  $-10.00\n"
            "2026-13-01 STORE\n"
            "    expenses:food  $10.00\n"
            "    assets:cash  $-10.00\n"
            "2999-01-01 FUTURE\n"
            "    expenses:uncategorized  $5.00\n"
            "    assets:cash  $-5.00\n"
            "2026-01-04 STORE\n"
            "    expenses::food  $5.00\n"
            "    assets:cash  $five\n"
            "2026-01-05 STORE\n"
            "    expenses:food $5.00\n"
            "    assets:cash  $-5.00\n")
    got = codes(lint.lint_text("main.journal", text))
    assert (1, "error", "journal-bad-date") in got
    assert (4, "error", "journal-bad-date") in got
    assert (7, "info", "journal-future-date") in got
    assert (8, "warning", "journal-uncategorized") in got
    assert (11, "error", "journal-bad-account") in got
    assert (12, "error", "journal-bad-amount") in got
    assert (14, "error", "journal-amount-spacing") in got
    # Bad account/amount suppress the balance cascade for that txn.
    assert not any(c == "journal-unbalanced" for _, _, c in got)


def test_journal_structure_warnings():
    text = ("include other.journal\n"
            "include other.journal\n"
            "    expenses:food  $5.00\n"
            "2026-01-02 LONELY\n"
            "2026-01-03 ONE\n"
            "    expenses:food  $5.00\n"
            "2026-01-04 TWO BALANCING\n"
            "    expenses:food  $5.00\n"
            "    assets:cash\n"
            "    assets:bank:checking\n")
    got = codes(lint.lint_text("main.journal", text))
    assert (2, "warning", "journal-duplicate-include") in got
    assert (3, "error", "journal-orphan-posting") in got
    assert (4, "warning", "journal-no-postings") in got
    assert (5, "warning", "journal-single-posting") in got
    assert (10, "error", "journal-balancing-postings") in got


def test_undeclared_account_and_commodity():
    text = ("account assets:cash\n"
            "account expenses:food\n"
            "2026-01-02 STORE\n"
            "    expenses:food:grocery  ₪10.00\n"
            "    assets:cash  ₪-10.00\n"
            "2026-01-03 STORE\n"
            "    expenses:travel  $5.00\n"
            "    assets:cash  $-5.00\n")
    got = codes(lint.lint_text("main.journal", text))
    # Parent declaration covers grocery; travel is undeclared.
    assert (7, "warning", "journal-undeclared-account") in got
    assert not any(c == "journal-undeclared-account" and line == 4
                   for line, _, c in got)
    assert (4, "warning", "journal-undeclared-commodity") in got


def test_rules_checks():
    text = ("fields date,description,amount\n"
            "date-format %m/%d/%Y\n"
            "bogus-header value\n"
            "if WALMART\n"
            " account2 expenses:food\n"
            "if walmart\n"
            " account2 expenses:food\n"
            "if WALMART\n"
            " account2 expenses:household\n"
            "if COSTCO|\n"
            " account2 expenses::bad\n"
            "if TARGET\n")
    items = lint.lint_text("bank.rules", text)
    got = codes(items)
    assert (3, "warning", "rules-unknown-header") in got
    assert (6, "warning", "rules-duplicate") in got
    assert (8, "warning", "rules-shadowed") in got
    assert (10, "error", "rules-bad-pattern") in got
    assert (11, "error", "rules-bad-account") in got
    assert (12, "error", "rules-missing-account2") in got
    assert (1, "info", "rules-no-default") in got
    assert "WALMART" not in json.dumps(items)


def test_yaml_checks():
    bad = "web:\n  port: [8080\n"
    items = lint.lint_text("config/aledger.yaml", bad)
    assert items[0]["severity"] == "error"
    assert items[0]["code"] == "yaml-parse"
    assert items[0]["line"] >= 1

    dup = "web:\n  port: 1\n  port: 2\n"
    got = codes(lint.lint_text("config/aledger.yaml", dup))
    assert (3, "error", "yaml-duplicate-key") in got

    unknown = "web:\n  prot: 8080\nbogus: true\n"
    items = lint.lint_text("config/aledger.yaml", unknown)
    got = codes(items)
    assert (2, "warning", "yaml-unknown-key") in got
    assert (3, "warning", "yaml-unknown-key") in got
    # Generic YAML: unknown keys are not our business.
    assert lint.lint_text("notes.yaml", unknown) == []
    meta = "id: org-1\nsurprise: x\n"
    got = codes(lint.lint_text(
        "organizations/o/config/metadata.yaml", meta))
    assert (2, "warning", "yaml-unknown-key") in got


def test_csv_checks():
    text = ("date,description,amount,balance\n"
            "01/02/2026,STORE,-10.00,100.00\n"
            "not-a-date,STORE,-10.00\n"
            "01/03/2026,STORE,ten,90.00\n"
            ",STORE,-1.00,89.00\n")
    got = codes(lint.lint_text("import/bank.csv", text))
    assert (3, "error", "csv-ragged-row") in got
    assert (4, "error", "csv-bad-amount") in got
    assert (5, "warning", "csv-empty-date") in got
    bad_date = "date,amount\n32/13/2026,5.00\n"
    got = codes(lint.lint_text("bank.csv", bad_date))
    assert (2, "error", "csv-bad-date") in got
    assert "STORE" not in json.dumps(
        lint.lint_text("import/bank.csv", text))


def test_md_locked_binary_and_other_types():
    assert lint.lint_text("README.md", "# hi\n\x00garbage [") == []
    assert lint.lint_text("notes.txt", "anything at all") == []
    items = lint.lint_text("config/users.yaml", "users: {}\n")
    assert codes(items) == [(1, "error", "locked-file")]
    items = lint.lint_text("main.journal", "a\x00b")
    assert codes(items) == [(1, "error", "binary-content")]
    assert lint.lint_text("x.json", "{bad")[0]["code"] == "json-parse"
    assert lint.lint_text("x.toml", "[bad")[0]["code"] == "toml-parse"
    assert lint.lint_text("x.json", '{"a": 1}') == []


def test_quickfix_format():
    items = lint.lint_text("a/b.journal", "orphan\n")
    assert lint.format_quickfix(items) == \
        "a/b.journal:1:1: error: cannot parse line\n"
    assert lint.format_quickfix([]) == ""
    assert lint.summarize(items) == {
        "error": 1, "warning": 0, "info": 0, "total": 1}


def _tree(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "users.yaml").write_text("users: {}\n")
    (tmp_path / "config" / ".web-token").write_text("sekrit\n")
    org = tmp_path / "organizations" / "org-1"
    (org / "journal").mkdir(parents=True)
    (org / "cache").mkdir()
    (org / "journal" / "main.journal").write_text(
        "include missing.journal\n" + CLEAN_JOURNAL)
    (org / "journal" / "main.journal.bak-20260101-000000") \
        .write_text("orphan\n")
    (org / "cache" / "x.journal").write_text("orphan\n")
    (org / "README.md").write_text("orphan\n")
    return org


def test_lint_file_include_missing(tmp_path):
    _tree(tmp_path)
    items = lint.lint_file(
        tmp_path, "organizations/org-1/journal/main.journal")
    assert codes(items) == [
        (1, "error", "journal-include-missing")]


def test_lint_tree_exclusions(tmp_path):
    _tree(tmp_path)
    items = lint.lint_tree(tmp_path)
    # Only main.journal is linted: locked, backup, cache, md out.
    assert {d["file"] for d in items} == {
        "organizations/org-1/journal/main.journal"}
    # Explicit locked path surfaces as an error, not silence.
    items = lint.lint_tree(tmp_path, ["config/users.yaml"])
    assert codes(items) == [(1, "error", "locked-file")]
    # Explicit directory expands to its lintable subtree.
    items = lint.lint_tree(tmp_path, ["organizations/org-1"])
    assert {d["file"] for d in items} == {
        "organizations/org-1/journal/main.journal"}


def test_cli_lint_exit_codes_and_formats(tmp_path, capsys):
    _tree(tmp_path)
    assert lint_main(["--root", str(tmp_path)]) == 1
    out, err = capsys.readouterr()
    assert "journal-include-missing" not in out  # message, not code
    assert "include target does not exist" in out
    assert "1 error(s)" in err

    assert lint_main(["--root", str(tmp_path), "--quickfix",
                      "organizations/org-1/journal/main.journal"]
                     ) == 1
    out, _ = capsys.readouterr()
    assert out.startswith(
        "organizations/org-1/journal/main.journal:1:1: error: ")

    assert lint_main(["--root", str(tmp_path), "--json"]) == 1
    out, _ = capsys.readouterr()
    assert json.loads(out)[0]["code"] == "journal-include-missing"

    clean = tmp_path / "clean.journal"
    clean.write_text(CLEAN_JOURNAL)
    assert lint_main(["--root", str(tmp_path),
                      "clean.journal"]) == 0


def test_cli_dispatch_wiring(tmp_path, monkeypatch, capsys):
    from aledger.cli import main as cli_main
    _tree(tmp_path)
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["lint", "--quickfix"]) == 1
    out, _ = capsys.readouterr()
    assert ": error: " in out
