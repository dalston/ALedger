"""test_account_terminology — hledger "Account", not "Category",
in every user-facing interface (Web/TUI/CLI/API/docs).

Documented exceptions (legacy compatibility, never labels):
- API JSON legacy aliases: category/categories beside
  account/accounts (rules, import preview/confirm, MCP).
- Legacy route/command/tool names: POST /api/categories/rename,
  `aledger categories`, MCP categories, categorize/recategorize.
- Prosperity CSV header literally named `category`; the generic
  mapping field key stays `category` (label: Account; --map
  account=... accepted).
- tax-export `category` field = second account segment.
- Internal identifiers (validate_category, suggest_category,
  hlCategoryLink, tui.categories module) kept as aliases.
- expenses:uncategorized / "Uncategorized" account name/state.
- Historical docs (docs/buildme, docs/budget-system, audits)
  are not rewritten; current docs are README/AGENTS/web-parity.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
LIB = ROOT / "lib" / "aledger"
DOCS = [ROOT / "README.md", ROOT / "AGENTS.md",
        ROOT / "docs" / "web-parity.md",
        ROOT / "docs" / "architecture.md",
        ROOT / "docs" / "vibe-coding.md",
        ROOT / "docs" / "codebase-structure.md",
        ROOT / "docs" / "keybindings.md"]
# Capitalised Category/Categories is a label; only the legacy
# JS global alias may carry it.
_ALLOWED_CAPITAL = ("hlCategoryLink",)


def _sources():
    for path in sorted(LIB.rglob("*")):
        if path.suffix in (".py", ".js", ".css") \
                and "__pycache__" not in path.parts:
            yield path
    yield from DOCS


def test_no_capitalised_category_labels():
    bad = []
    for path in _sources():
        for lineno, line in enumerate(
                path.read_text().splitlines(), 1):
            if re.search(r"\bCategor(y|ies)\b", line) \
                    and not any(a in line
                                for a in _ALLOWED_CAPITAL):
                bad.append(f"{path.relative_to(ROOT)}:{lineno}: "
                           f"{line.strip()}")
    assert bad == []


def test_no_category_phrases_in_ui_strings():
    # Lowercase category/categories inside a quoted string is
    # only ever a legacy field/route/command name (see header).
    allowed = re.compile(
        r"legacy|Prosperity|fields date, description|`category`|obj\.category|order,category|csv-bad-category|"
        r"api/categories|\"categor(y|ies)\"|'categor(y|ies)'|"
        r"category\|account|check_number category|"
        r"field = \"category\"|\"categories\",|"
        r"tui\.categories|_categories|category_of|"
        r"suggest_categories|validate_category|"
        r"suggest_category|category_candidates|"
        r"hlCategoryLink|category_href|category_link|"
        r"category_links|row\.category|r\.category|"
        r"found\.category|obj\?\.category|d\.categor|"
        r"data\.categories|result\.get|cell\(|"
        r"kind, category|category field|second account|"
        r"categories\)|categories,|categories\]|"
        r"category\)|category,|category\]|category:|"
        r"category =|category\.|by_category|"
        r"_MAX_CATEGORIES|\"households\"")
    bad = []
    for path in _sources():
        for lineno, line in enumerate(
                path.read_text().splitlines(), 1):
            if re.search(r"\bcategor(y|ies)\b", line) \
                    and "uncategor" not in line.lower() \
                    and not allowed.search(line):
                bad.append(f"{path.relative_to(ROOT)}:{lineno}: "
                           f"{line.strip()}")
    assert bad == []


def test_account_labels_rendered():
    from aledger.web.import_page import render_import_content
    from aledger.web.rules_page import render_rules_content
    rules = render_rules_content(can_write=True)
    assert "<span>Account</span>" in rules
    assert "Account for selected" in rules
    imp = render_import_content(
        {"organization": "organization-1", "accounts": []},
        can_write=True)
    assert "Account (type to change)" in imp
    assert "Top Accounts" in (ROOT / "README.md").read_text()


def test_cli_accounts_alias_and_legacy_categories(
        tmp_path, monkeypatch, capsys):
    from aledger.cli import main as cli_main
    from aledger.core.paths import journal_file
    from aledger.org import create_organization
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, "organization-1", name="Household")
    journal_file("organization-1").write_text(
        "2026-01-02 WALMART\n"
        "    assets:bank:checking  $-10.00\n"
        "    expenses:food:grocery  $10.00\n")
    for cmd in ("accounts", "categories"):  # new + legacy
        assert cli_main([cmd, "--list", "--organization",
                         "organization-1"]) == 0
        assert "expenses:food:grocery" in capsys.readouterr().out


def test_api_legacy_aliases_documented_in_code():
    # account/accounts are primary; category/categories aliases.
    pipeline = (LIB / "csv_import" / "pipeline.py").read_text()
    assert '"account": account, "category": account' in pipeline
    assert '"accounts": candidates, "categories": candidates' in pipeline
    store = (LIB / "rules" / "store.py").read_text()
    assert '"accounts": sorted(account_set)' in store
    assert '"categories": sorted(account_set)' in store
