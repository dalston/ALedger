"""Tests for hl_backup — backup and rotation of journal files."""
from __future__ import annotations

import os
import textwrap
import time

import pytest

from hl.hl_backup import (
    BackupError,
    BackupInfo,
    backup_file,
    backup_journal,
    list_backups,
    rotate_backups,
    _format_backup_list,
    main,
    BACKUP_SUFFIX,
    DEFAULT_BACKUP_DIR,
)


# ── Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture()
def journal_tree(tmp_path):
    """Create a realistic journal file tree."""
    (tmp_path / "main.journal").write_text(textwrap.dedent("""\
        include data/2026.journal
        include budget/budget-2026-03.journal
    """))
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026.journal").write_text(textwrap.dedent("""\
        2026-01-02 Grocery Store
            assets:bank:checking         $-50.00
            expenses:food:grocery         $50.00
    """))
    (tmp_path / "budget").mkdir()
    (tmp_path / "budget" / "budget-2026-03.journal").write_text(textwrap.dedent("""\
        ~ monthly
            (expenses:food:grocery)        $400.00
    """))
    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "bank.rules").write_text("skip 1\n")
    return tmp_path


@pytest.fixture()
def backup_dir(tmp_path):
    """Return a dedicated backup directory."""
    d = tmp_path / "backups"
    d.mkdir()
    return str(d)


# ── BackupInfo ────────────────────────────────────────────────────────


class TestBackupInfo:
    def test_size_bytes(self):
        info = BackupInfo(path="/tmp/x.bak", original_name="x", timestamp="20260101-120000", size_bytes=512)
        assert info.size_human == "512 B"

    def test_size_kb(self):
        info = BackupInfo(path="/tmp/x.bak", original_name="x", timestamp="", size_bytes=2048)
        assert "KB" in info.size_human

    def test_size_mb(self):
        info = BackupInfo(path="/tmp/x.bak", original_name="x", timestamp="", size_bytes=3_145_728)
        assert "MB" in info.size_human


# ── backup_file ───────────────────────────────────────────────────────


class TestBackupFile:
    def test_creates_backup(self, journal_tree, backup_dir):
        src = str(journal_tree / "data" / "2026.journal")
        dest = backup_file(src, backup_dir)
        assert os.path.isfile(dest)
        assert dest.endswith(BACKUP_SUFFIX)
        assert "2026" in os.path.basename(dest)

    def test_preserves_content(self, journal_tree, backup_dir):
        src = str(journal_tree / "data" / "2026.journal")
        original = open(src).read()
        dest = backup_file(src, backup_dir)
        assert open(dest).read() == original

    def test_dry_run(self, journal_tree, backup_dir):
        src = str(journal_tree / "data" / "2026.journal")
        dest = backup_file(src, backup_dir, dry_run=True)
        assert not os.path.isfile(dest)

    def test_missing_source(self, backup_dir):
        with pytest.raises(BackupError, match="not found"):
            backup_file("/nonexistent/file.journal", backup_dir)

    def test_source_is_directory(self, journal_tree, backup_dir):
        with pytest.raises(BackupError, match="not a file"):
            backup_file(str(journal_tree / "data"), backup_dir)

    def test_creates_backup_dir(self, journal_tree, tmp_path):
        src = str(journal_tree / "data" / "2026.journal")
        new_dir = str(tmp_path / "nested" / "backups")
        dest = backup_file(src, new_dir)
        assert os.path.isfile(dest)


# ── backup_journal ────────────────────────────────────────────────────


class TestBackupJournal:
    def test_default_backs_up_data(self, journal_tree, backup_dir, monkeypatch):
        monkeypatch.chdir(journal_tree)
        results = backup_journal(
            str(journal_tree / "main.journal"), backup_dir,
        )
        assert len(results) >= 1
        names = [os.path.basename(r) for r in results]
        assert any("2026" in n for n in names)

    def test_all_flag(self, journal_tree, backup_dir, monkeypatch):
        monkeypatch.chdir(journal_tree)
        results = backup_journal(
            str(journal_tree / "main.journal"), backup_dir, include_all=True,
        )
        assert len(results) >= 3
        names = " ".join(os.path.basename(r) for r in results)
        assert "2026" in names
        assert "bank" in names or "budget" in names

    def test_dry_run(self, journal_tree, backup_dir, monkeypatch):
        monkeypatch.chdir(journal_tree)
        results = backup_journal(
            str(journal_tree / "main.journal"), backup_dir, dry_run=True,
        )
        assert len(results) >= 1
        for r in results:
            assert not os.path.isfile(r)

    def test_no_files_raises(self, tmp_path, backup_dir):
        empty = tmp_path / "empty.journal"
        with pytest.raises(BackupError, match="No files"):
            backup_journal(str(empty), backup_dir)


# ── list_backups ──────────────────────────────────────────────────────


class TestListBackups:
    def test_empty_dir(self, backup_dir):
        assert list_backups(backup_dir) == []

    def test_nonexistent_dir(self):
        assert list_backups("/nonexistent/dir") == []

    def test_lists_backups(self, journal_tree, backup_dir):
        src = str(journal_tree / "data" / "2026.journal")
        backup_file(src, backup_dir)
        backups = list_backups(backup_dir)
        assert len(backups) == 1
        assert isinstance(backups[0], BackupInfo)
        assert backups[0].original_name == "2026"
        assert backups[0].size_bytes > 0

    def test_newest_first(self, journal_tree, backup_dir):
        src = str(journal_tree / "data" / "2026.journal")
        backup_file(src, backup_dir)
        time.sleep(0.05)
        backup_file(src, backup_dir)
        backups = list_backups(backup_dir)
        assert len(backups) == 2
        assert backups[0].timestamp >= backups[1].timestamp


# ── rotate_backups ────────────────────────────────────────────────────


class TestRotateBackups:
    def test_no_rotation_needed(self, backup_dir):
        removed = rotate_backups(backup_dir, max_count=10)
        assert removed == []

    def test_rotates_oldest(self, journal_tree, backup_dir):
        src = str(journal_tree / "data" / "2026.journal")
        for _ in range(5):
            backup_file(src, backup_dir)
            time.sleep(0.02)
        removed = rotate_backups(backup_dir, max_count=3)
        assert len(removed) == 2
        remaining = list_backups(backup_dir)
        assert len(remaining) == 3

    def test_dry_run(self, journal_tree, backup_dir):
        src = str(journal_tree / "data" / "2026.journal")
        for _ in range(4):
            backup_file(src, backup_dir)
            time.sleep(0.02)
        removed = rotate_backups(backup_dir, max_count=2, dry_run=True)
        assert len(removed) == 2
        remaining = list_backups(backup_dir)
        assert len(remaining) == 4

    def test_nonexistent_dir(self):
        assert rotate_backups("/nonexistent/dir") == []


# ── _format_backup_list ───────────────────────────────────────────────


class TestFormatBackupList:
    def test_empty(self):
        output = _format_backup_list([])
        assert "No backups" in output

    def test_with_backups(self):
        backups = [
            BackupInfo(
                path="/tmp/2026.20260115-120000.bak",
                original_name="2026",
                timestamp="20260115-120000",
                size_bytes=4096,
            ),
        ]
        output = _format_backup_list(backups)
        assert "2026" in output
        assert "20260115" in output
        assert "1 backup" in output


# ── CLI (main) ────────────────────────────────────────────────────────


class TestCLI:
    def test_list_empty(self, backup_dir, capsys):
        rc = main(["--list", "--dir", backup_dir])
        assert rc == 0
        assert "No backups" in capsys.readouterr().out

    def test_backup_and_list(self, journal_tree, backup_dir, capsys, monkeypatch):
        monkeypatch.chdir(journal_tree)
        rc = main(["-f", str(journal_tree / "main.journal"), "--dir", backup_dir])
        assert rc == 0
        captured = capsys.readouterr()
        assert "[OK]" in captured.out

        rc2 = main(["--list", "--dir", backup_dir])
        assert rc2 == 0
        captured2 = capsys.readouterr()
        assert "2026" in captured2.out

    def test_rotate_nothing(self, backup_dir, capsys):
        rc = main(["--rotate", "--dir", backup_dir])
        assert rc == 0
        assert "Nothing to rotate" in capsys.readouterr().out

    def test_dry_run_backup(self, journal_tree, backup_dir, capsys, monkeypatch):
        monkeypatch.chdir(journal_tree)
        rc = main([
            "-f", str(journal_tree / "main.journal"),
            "--dir", backup_dir,
            "--dry-run",
        ])
        assert rc == 0
        captured = capsys.readouterr()
        assert "[DRY RUN]" in captured.out

    def test_error_no_files(self, tmp_path, backup_dir, capsys):
        rc = main(["-f", str(tmp_path / "missing.journal"), "--dir", backup_dir])
        assert rc == 1
        assert "Error:" in capsys.readouterr().err
