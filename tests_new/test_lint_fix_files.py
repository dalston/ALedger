"""test_lint_fix_files — zero amounts, date-order auto-fix,
Journal->Files rename contract. Synthetic text only."""
from __future__ import annotations

import json
from pathlib import Path

from aledger.lint_cmd import main as lint_main
from aledger.services import files, lint
from aledger.web.degraded import banner_html, degraded_html
from aledger.web.errors import error_html
from aledger.web.journal_page import render_journal_page
from aledger.web.nav import NAV, NAV_GLYPHS, nav_html
from aledger.web.shell_panels import HELP_HTML

TXN = ("{d} {desc}\n"
       "    expenses:food  ${amt}\n"
       "    assets:cash  $-{amt}\n")


def txn(d, desc, amt="5.00"):
    return TXN.format(d=d, desc=desc, amt=amt)


# --- zero amounts / out-of-order: never findings ----------------

def test_zero_amounts_lint_clean():
    text = (txn("2026-01-02", "ZERO", "0.00")
            + "\n" + txn("2026-01-03", "ALSO ZERO", "0")
            + "\ncommodity 0.00000000 BTC\n"
              "\n2026-01-04 COSTED ZERO\n"
              "    assets:crypto  0 BTC @ $98,000.00\n"
              "    assets:cash  $0.00\n"
            + "\n~ monthly\n"
              "    (expenses:food)  $0.00\n"
              "    income:salary  $0.00\n")
    assert lint.lint_text("main.journal", text) == []


def test_out_of_order_dates_lint_clean():
    text = txn("2026-03-01", "C") + "\n" + txn("2026-01-01", "A")
    assert lint.lint_text("main.journal", text) == []


def test_automated_block_lints_like_periodic():
    text = (txn("2026-01-02", "A")
            + "\n= expenses:food\n"
              "    expenses:tax  $1.00\n"
              "    assets:cash\n")
    assert lint.lint_text("main.journal", text) == []


# --- reorder fix -------------------------------------------------

def test_reorder_stable_and_info_only():
    text = (txn("2026-01-02", "B1") + "\n" + txn("2026-01-01", "A")
            + "\n" + txn("2026-01-02", "B2"))
    fixed = lint.fix_text("main.journal", text)
    assert fixed["changed"] and fixed["moved"] == 2
    assert [ln.split()[1] for ln in fixed["text"].splitlines()
            if ln[:2] == "20"] == ["A", "B1", "B2"]  # stable
    (info,) = fixed["diagnostics"]
    assert info["severity"] == "info"
    assert info["code"] == "journal-reordered"
    assert "reordered 2 transactions" in info["message"]
    assert lint.lint_text("main.journal", fixed["text"]) == []


def test_reorder_already_ordered_byte_identical():
    text = txn("2026-01-01", "A") + "\n\n\n" + txn("2026-01-02", "B")
    fixed = lint.fix_text("main.journal", text)
    assert not fixed["changed"] and fixed["text"] == text
    assert fixed["diagnostics"] == []


def test_reorder_preserves_comments_directives_includes():
    text = ("; file header\n"
            "include other.journal\n"
            "commodity $1,000.00\n"
            "\n"
            "; note for B\n" + txn("2026-01-02", "B")
            + "\n; section header\n\n" + txn("2026-01-01", "A")
            + "\napply account assets\n"
            + txn("2026-01-05", "LATE") + "\n"
            + txn("2026-01-04", "EARLY") + "\nend apply account\n")
    fixed = lint.fix_text("main.journal", text)
    assert fixed["changed"]
    out = fixed["text"]
    # Pinned segments keep position relative to their runs:
    # header/include/commodity first, section header pins A
    # after it, apply/end block untouched (its run sorts inside).
    assert out.index("; file header") < out.index("include")
    assert out.index("; note for B") < out.index("2026-01-02 B")
    assert out.index("2026-01-02 B") < out.index("; section")
    assert out.index("; section") < out.index("2026-01-01 A")
    assert out.index("apply account") < \
        out.index("2026-01-04 EARLY") < \
        out.index("2026-01-05 LATE") < out.index("end apply")
    # Non-blank lines preserved exactly.
    assert sorted(ln for ln in text.splitlines() if ln.strip()) \
        == sorted(ln for ln in out.splitlines() if ln.strip())


def test_reorder_undated_grouped_at_end():
    text = ("~ monthly\n    (expenses:food)  $100.00\n"
            "    income:salary  $-100.00\n\n"
            + txn("2026-01-02", "B") + "\n"
            + "= expenses:food\n    expenses:tax  $1.00\n"
              "    assets:cash\n\n"
            + txn("2026-01-01", "A"))
    fixed = lint.fix_text("main.journal", text)
    assert fixed["changed"] and fixed["undated_moved"] == 2
    out = fixed["text"]
    assert out.index("2026-01-01 A") < out.index("2026-01-02 B") \
        < out.index("~ monthly") < out.index("= expenses:food")
    assert "undated" in fixed["diagnostics"][0]["message"]


def test_reorder_corrupt_input_aborts_unchanged():
    for bad in (
            txn("2026-01-02", "B") + "orphan line\n"
            + txn("2026-01-01", "A"),                    # parse
            txn("2026-01-02", "B", "5.00")
            + "\n2026-01-01 A\n    expenses:food  $5.00\n"
              "    assets:cash  $-4.00\n",              # unbalanced
            txn("2026-01-02", "B").replace("\n", "\r\n")
            + "\r\n" + txn("2026-01-01", "A").replace("\n", "\r\n")):
        fixed = lint.fix_text("main.journal", bad)
        assert fixed["aborted"] and not fixed["changed"]
        assert fixed["text"] == bad


def test_fix_file_backup_and_verify(tmp_path):
    rel = "organizations/org-1/journal/main.journal"
    path = tmp_path / rel
    path.parent.mkdir(parents=True)
    original = txn("2026-01-02", "B") + "\n" + txn("2026-01-01", "A")
    path.write_text(original)
    result = lint.fix_file(tmp_path, rel)
    assert result["changed"] and result["moved"] == 2
    assert result["backup"] and (tmp_path / result["backup"]) \
        .read_text() == original          # backup first, intact
    assert path.read_text().index(" A") < \
        path.read_text().index(" B")
    assert [d["code"] for d in result["lint"]] == \
        ["journal-reordered"]
    again = lint.fix_file(tmp_path, rel)   # idempotent, no write
    assert not again["changed"] and again["backup"] is None


def test_fix_file_corrupt_untouched_no_backup(tmp_path):
    rel = "main.journal"
    bad = txn("2026-01-02", "B") + "orphan\n" + txn("2026-01-01", "A")
    (tmp_path / rel).write_text(bad)
    result = lint.fix_file(tmp_path, rel)
    assert result["aborted"] and not result["changed"]
    assert (tmp_path / rel).read_text() == bad
    assert not list(tmp_path.glob("*.bak*"))


def test_write_file_save_reorders_and_returns_text(tmp_path):
    rel = "main.journal"
    (tmp_path / rel).write_text(txn("2026-01-01", "A"))
    out = files.write_file(
        tmp_path, rel,
        txn("2026-01-02", "B") + "\n" + txn("2026-01-01", "A"))
    assert out["reordered"] == 2
    assert out["text"].index(" A") < out["text"].index(" B")
    assert (tmp_path / rel).read_text() == out["text"]
    assert [d["severity"] for d in out["lint"]] == ["info"]
    # Broken save still allowed, verbatim, no reorder.
    broken = "2026-01-02 B\norphan\n"
    out = files.write_file(tmp_path, rel, broken)
    assert out["reordered"] == 0 and out["text"] == broken
    assert any(d["severity"] == "error" for d in out["lint"])


def test_cli_lint_fix_tree_and_outside(tmp_path, capsys):
    root = tmp_path / "root"
    rel = "organizations/org-1/journal/main.journal"
    path = root / rel
    path.parent.mkdir(parents=True)
    path.write_text(txn("2026-01-02", "B") + "\n"
                    + txn("2026-01-01", "A"))
    assert lint_main(["--root", str(root), "--fix"]) == 0
    out = capsys.readouterr()
    assert "reordered 2 transactions" in out.out
    assert path.read_text().index(" A") < \
        path.read_text().index(" B")
    assert list(path.parent.glob("main.journal.bak-*"))
    # Outside-root file named in the shell.
    outside = tmp_path / "elsewhere.journal"  # outside root
    outside.write_text(txn("2026-01-02", "B") + "\n"
                       + txn("2026-01-01", "A"))
    assert lint_main(["--root", str(root), "--fix",
                      str(outside)]) == 0
    capsys.readouterr()
    assert outside.read_text().index(" A") < \
        outside.read_text().index(" B")
    # --fix --json carries the info diagnostic, exit 0.
    outside.write_text(txn("2026-01-02", "B") + "\n"
                       + txn("2026-01-01", "A"))
    assert lint_main(["--root", str(root), "--fix", "--json",
                      str(outside)]) == 0
    items = json.loads(capsys.readouterr().out)
    assert [d["code"] for d in items] == ["journal-reordered"]


# --- Files rename / nav contract --------------------------------

def test_nav_files_entry_and_glyph_contract():
    assert NAV[-1] == ("files", "Files", "/files")
    assert len(NAV) == 9                       # shortcut 9 stays
    assert set(NAV_GLYPHS) == {k for k, _l, _p in NAV}
    assert all(0xE000 <= ord(g) <= 0xF8FF
               for g in NAV_GLYPHS.values())   # Nerd Font PUA
    html = nav_html("files", "?organization=org-1")
    assert 'data-view="files"' in html
    assert 'href="/files?organization=org-1"' in html
    assert 'aria-label="Files"' in html and 'title="Files"' in html
    assert 'aria-current="page"' in html
    assert NAV_GLYPHS["files"] in html
    assert '<span class="nav-label">Files</span>' in html
    assert "Journal" not in html
    viewer = nav_html("dashboards", "", can_write=False)
    assert 'data-view="files"' not in viewer
    # Narrow-width CSS: glyphs on, label visually hidden (not
    # display:none), dropdown restores glyph+text.
    static = Path(__file__).parent.parent / "lib/aledger/web/static"
    responsive = (static / "responsive.css").read_text()
    assert ".nav-label{position:static" in responsive
    layout = (static / "layout.css").read_text()
    assert "@media (max-width:1280px)" in layout
    assert ".nav-glyph{display:inline-block}" in layout
    assert ".nav-glyph{display:none" in layout
    # Shortcut 9 targets /files.
    interact = (static / "interact.js").read_text()
    assert '"/files"]' in interact
    assert '[data-view="files"]' in interact


def test_files_page_and_error_buttons_renamed():
    page = render_journal_page("org-1", True, False)
    assert "<title>hl — Files Editor" in page
    assert 'data-view="files"' in page
    assert "Files Editor" in page
    assert "Journal Editor" not in page
    assert '"/files/vim-wasm"' in page
    err = error_html(422, "bad-journal", "line 2", "fix").decode()
    assert '<a class="btn-primary" href="/files">' in err
    assert "Open Files Editor" in err
    assert 'action="/files/ignore"' in err
    assert "Open Files Editor" in degraded_html(
        "bad-journal", "m", "h").decode()
    assert "Fix now in Files Editor" in banner_html()
    assert "Import / Files (owner/editor only)" in HELP_HTML
