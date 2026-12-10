"""Import --write + auto-rules slice.

Preview writes nothing; --write appends, dedupes on a second run,
archives the CSV and backs up the journal; learn_rules round-trips
through parse_rules; rules generate prints without --write.
Synthetic data only.
"""
from pathlib import Path

from aledger import rules_cmd
from aledger.core.paths import ensure_organization, journal_file
from aledger.csv_import import import_csv
from aledger.journal import parse_file
from aledger.rules import (generate_rules_text, learn_rules, parse_rules,
                           rules_from_history)

CSV_TEXT = """date,description,check_number,amount,balance,order,category
01/02/2026,WALMART SUPERCENTER #4521,,-90.41,5000.00,1,groceries
01/03/2026,SHELL #77412,,-45.00,4955.00,2,fuel
01/15/2026,EXAMPLE CORP PAYROLL,,14583.33,19538.33,3,payroll
01/20/2026,WALMART SUPERCENTER #1187,,-120.00,19418.33,4,groceries
01/21/2026,UNKNOWN MERCHANT XYZ,,-10.00,19408.33,5,other
"""

# Payroll rule only: WALMART/SHELL fall through to keywords, UNKNOWN
# stays uncategorised. WALMART + SHELL already sit in this journal.
RULES_TEXT = """if EXAMPLE CORP PAYROLL
account2 income:salary
"""

JOURNAL_TEXT = """2026-01-02 WALMART SUPERCENTER #4521
    assets:bank:checking  $-90.41
    expenses:food:grocery  $90.41

2026-01-03 SHELL #77412
    assets:bank:checking  $-45.00
    expenses:auto:fuel  $45.00

2026-01-09 SHELL #20981
    assets:bank:checking  $-54.05
    expenses:auto:fuel  $54.05

2026-01-20 WALMART SUPERCENTER #1187
    assets:bank:checking  $-120.00
    expenses:food:grocery  $120.00

2026-01-05 TARGET STORE #22
    assets:bank:checking  $-25.00
    expenses:household  $25.00
"""


def _setup(tmp_path: Path, journal_text: str = JOURNAL_TEXT):
    csv_path = tmp_path / "prosperity-2026-01.csv"
    csv_path.write_text(CSV_TEXT, encoding="utf-8")
    journal_path = tmp_path / "main.journal"
    journal_path.write_text(journal_text, encoding="utf-8")
    return csv_path, journal_path


def test_preview_writes_nothing(tmp_path):
    csv_path, journal_path = _setup(tmp_path)
    before = journal_path.read_text(encoding="utf-8")
    result = import_csv(csv_path, journal_path, parse_rules(RULES_TEXT))
    assert result["rows"] == 5
    # 3 rows already in the journal (same date, description, amount).
    assert result["imported"] == 2
    assert result["skipped_duplicates"] == 3
    assert result["uncategorised"] == 1  # UNKNOWN MERCHANT XYZ
    assert result["backup"] is None and result["archived_to"] is None
    assert journal_path.read_text(encoding="utf-8") == before
    assert csv_path.is_file()  # CSV not moved in preview mode
    accounts = {p["description"]: p["account"] for p in result["preview"]}
    assert accounts["EXAMPLE CORP PAYROLL"] == "income:salary"
    assert accounts["UNKNOWN MERCHANT XYZ"] == "expenses:uncategorized"


def test_write_appends_dedupes_archives_backups(tmp_path):
    csv_path, journal_path = _setup(tmp_path)
    original = journal_path.read_text(encoding="utf-8")
    rules = parse_rules(RULES_TEXT)
    result = import_csv(csv_path, journal_path, rules, write=True)
    assert result["imported"] == 2
    assert result["skipped_duplicates"] == 3
    assert result["uncategorised"] == 1
    # Backup holds the pre-import journal.
    backup = Path(result["backup"])
    assert backup.is_file()
    assert backup.read_text(encoding="utf-8") == original
    # Journal gained exactly the 2 new transactions, still balanced.
    txns = parse_file(journal_path)
    assert len(txns) == 7
    assert any(t.description == "EXAMPLE CORP PAYROLL" for t in txns)
    # CSV moved (not copied) to imported/.
    archived = Path(result["archived_to"])
    assert archived.is_file()
    assert archived.read_text(encoding="utf-8") == CSV_TEXT
    assert not csv_path.exists()
    assert archived.parent.name == "imported"
    # Second run with a fresh copy of the same CSV: 0 new, all dupes.
    csv_path.write_text(CSV_TEXT, encoding="utf-8")
    again = import_csv(csv_path, journal_path, rules, write=True)
    assert again["imported"] == 0
    assert again["skipped_duplicates"] == 5
    assert again["backup"] is None  # journal unchanged, no backup needed
    assert len(parse_file(journal_path)) == 7


def test_write_creates_missing_journal(tmp_path):
    csv_path = tmp_path / "prosperity-2026-01.csv"
    csv_path.write_text(CSV_TEXT, encoding="utf-8")
    journal_path = tmp_path / "journal" / "main.journal"
    result = import_csv(csv_path, journal_path, parse_rules(RULES_TEXT),
                        write=True)
    assert result["imported"] == 5
    assert result["backup"] is None  # nothing to back up
    assert len(parse_file(journal_path)) == 5


def test_import_learn_rules_returns_text_without_writing(tmp_path):
    csv_path, journal_path = _setup(tmp_path, journal_text="")
    result = import_csv(csv_path, journal_path, parse_rules(RULES_TEXT),
                        learn_rules=True)
    text = result["learned_rules"]
    # WALMART seen twice -> learned; SHELL once, PAYROLL already in
    # rules, UNKNOWN uncategorised -> none of those learned.
    assert "WALMART SUPERCENTER" in text
    assert "expenses:food:grocery" in text
    assert "SHELL" not in text
    assert "EXAMPLE CORP PAYROLL" not in text
    assert "Edit this file by hand" in text
    # Nothing was written: journal still empty, CSV still in place.
    assert journal_path.read_text(encoding="utf-8") == ""
    assert csv_path.is_file()


def test_learn_rules_round_trip(tmp_path):
    _, journal_path = _setup(tmp_path)
    txns = parse_file(journal_path)
    learned = learn_rules(txns)
    assert learned.match("WALMART SUPERCENTER #9999") == \
        "expenses:food:grocery"
    assert learned.match("SHELL #00000") == "expenses:auto:fuel"
    # TARGET seen once (< 2) is not learned — unless confirmed.
    assert learned.match("TARGET STORE #22") == "expenses:uncategorized"
    confirmed = learn_rules(txns, confirmed={"TARGET STORE"})
    assert confirmed.match("TARGET STORE #22") == "expenses:household"
    # Rendered text re-parses with the ONE parser and categorises
    # the same merchants.
    text = rules_from_history(txns)
    assert "seen 2 times" in text
    assert "TARGET STORE" not in text
    assert "Edit this file by hand — rules are plain text." in text
    reparsed = parse_rules(text)
    assert reparsed.match("WALMART SUPERCENTER #4521") == \
        "expenses:food:grocery"
    assert reparsed.match("SHELL #77412") == "expenses:auto:fuel"
    assert reparsed.match("SOME RANDOM SHOP") == "expenses:uncategorized"


def test_generate_rules_text_header_and_counts():
    text = generate_rules_text(
        {"WALMART SUPERCENTER": ("expenses:food:grocery", 3)},
        source="test journal")
    assert "# Source: test journal" in text
    assert "# WALMART SUPERCENTER — seen 3 times" in text
    assert parse_rules(text).match("WALMART SUPERCENTER") == \
        "expenses:food:grocery"


def _organization(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization("organization-1")
    journal = journal_file("organization-1")
    journal.write_text(JOURNAL_TEXT, encoding="utf-8")
    return journal


def test_rules_generate_prints_without_write(tmp_path, monkeypatch, capsys):
    _organization(tmp_path, monkeypatch)
    rc = rules_cmd.main(["generate", "--from-journal",
                         "--organization", "organization-1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "if WALMART SUPERCENTER" in out
    assert "account2 expenses:food:grocery" in out
    learned = tmp_path / "organizations" / "organization-1" / "rules" \
        / "learned.rules"
    assert not learned.exists()  # no --write, no file
    # With --write, the file is written and re-parses.
    rc = rules_cmd.main(["generate", "--from-journal",
                         "--organization", "organization-1", "--write"])
    assert rc == 0
    assert learned.is_file()
    assert parse_rules(learned.read_text()).match("SHELL #77412") == \
        "expenses:auto:fuel"


def test_rules_list_and_show(tmp_path, monkeypatch, capsys):
    _organization(tmp_path, monkeypatch)
    rules_cmd.main(["generate", "--from-journal",
                    "--organization", "organization-1", "--write"])
    assert rules_cmd.main(["list"]) == 0
    assert "organization-1/learned.rules" in capsys.readouterr().out
    assert rules_cmd.main(["show", "learned.rules",
                           "--organization", "organization-1"]) == 0
    assert "if WALMART SUPERCENTER" in capsys.readouterr().out


def test_rules_edit_without_editor_non_tty(tmp_path, monkeypatch, capsys):
    _organization(tmp_path, monkeypatch)
    rules_cmd.main(["generate", "--from-journal",
                    "--organization", "organization-1", "--write"])
    monkeypatch.delenv("EDITOR", raising=False)
    # pytest stdin is not a TTY: edit must print the path, not hang.
    rc = rules_cmd.main(["edit", "learned.rules",
                         "--organization", "organization-1"])
    assert rc == 0
    assert "learned.rules" in capsys.readouterr().out
