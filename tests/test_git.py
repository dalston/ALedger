"""Tests for hl_git — git integration for hledger journal files."""
from __future__ import annotations

import os
import subprocess
import textwrap

import pytest

from hl.hl_git import (
    GitError,
    CommitResult,
    LogEntry,
    commit_journal,
    journal_log,
    journal_diff,
    journal_restore,
    journal_status,
    _find_repo_root,
    _existing_journal_paths,
    _has_commits,
    _format_log_entry,
    main,
    JOURNAL_PATHS,
)


# ── Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture()
def git_repo(tmp_path):
    """Create a temporary git repository with journal files."""
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=tmp_path, capture_output=True, check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=tmp_path, capture_output=True, check=True,
    )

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

    subprocess.run(
        ["git", "add", "."], cwd=tmp_path, capture_output=True, check=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "Initial commit"],
        cwd=tmp_path, capture_output=True, check=True,
    )
    return tmp_path


@pytest.fixture()
def empty_git_repo(tmp_path):
    """Create a git repo with no commits."""
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=tmp_path, capture_output=True, check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=tmp_path, capture_output=True, check=True,
    )
    return tmp_path


# ── _find_repo_root ───────────────────────────────────────────────────


class TestFindRepoRoot:
    def test_finds_root(self, git_repo):
        root = _find_repo_root(str(git_repo))
        assert os.path.samefile(root, str(git_repo))

    def test_not_a_repo(self, tmp_path):
        with pytest.raises(GitError, match="Not inside a git repository"):
            _find_repo_root(str(tmp_path))


# ── _existing_journal_paths ───────────────────────────────────────────


class TestExistingJournalPaths:
    def test_returns_existing(self, git_repo):
        paths = _existing_journal_paths(str(git_repo))
        assert "data/" in paths
        assert "budget/" in paths
        assert "rules/" in paths
        assert "main.journal" in paths

    def test_missing_paths(self, tmp_path):
        paths = _existing_journal_paths(str(tmp_path))
        assert paths == []


# ── _has_commits ──────────────────────────────────────────────────────


class TestHasCommits:
    def test_with_commits(self, git_repo):
        assert _has_commits(cwd=str(git_repo)) is True

    def test_without_commits(self, empty_git_repo):
        assert _has_commits(cwd=str(empty_git_repo)) is False


# ── journal_status ────────────────────────────────────────────────────


class TestJournalStatus:
    def test_clean(self, git_repo):
        status = journal_status(str(git_repo))
        assert "Clean" in status or status == ""

    def test_modified(self, git_repo):
        (git_repo / "data" / "2026.journal").write_text("modified\n")
        status = journal_status(str(git_repo))
        assert "2026.journal" in status

    def test_no_journal_files(self, empty_git_repo):
        status = journal_status(str(empty_git_repo))
        assert "No journal files" in status


# ── commit_journal ────────────────────────────────────────────────────


class TestCommitJournal:
    def test_commit_changes(self, git_repo):
        (git_repo / "data" / "2026.journal").write_text(textwrap.dedent("""\
            2026-01-02 Grocery Store
                assets:bank:checking         $-50.00
                expenses:food:grocery         $50.00

            2026-01-03 Gas Station
                assets:bank:checking         $-30.00
                expenses:transportation:fuel  $30.00
        """))
        result = commit_journal("Add gas station", repo_root=str(git_repo))
        assert result is not None
        assert isinstance(result, CommitResult)
        assert result.message == "Add gas station"
        assert result.files_changed >= 1
        assert result.hash != "(dry-run)"

    def test_nothing_to_commit(self, git_repo):
        result = commit_journal("No changes", repo_root=str(git_repo))
        assert result is None

    def test_dry_run(self, git_repo):
        (git_repo / "data" / "2026.journal").write_text("changed\n")
        result = commit_journal("Dry run test", repo_root=str(git_repo), dry_run=True)
        assert result is not None
        assert result.hash == "(dry-run)"
        check = subprocess.run(
            ["git", "log", "--oneline", "-1"],
            cwd=git_repo, capture_output=True, text=True,
        )
        assert "Dry run test" not in check.stdout

    def test_no_journal_files(self, empty_git_repo):
        with pytest.raises(GitError, match="No journal files"):
            commit_journal("test", repo_root=str(empty_git_repo))


# ── journal_log ───────────────────────────────────────────────────────


class TestJournalLog:
    def test_returns_entries(self, git_repo):
        entries = journal_log(repo_root=str(git_repo))
        assert len(entries) >= 1
        assert isinstance(entries[0], LogEntry)
        assert entries[0].message == "Initial commit"
        assert entries[0].short_hash

    def test_count_limit(self, git_repo):
        (git_repo / "data" / "2026.journal").write_text("change 1\n")
        subprocess.run(
            ["git", "add", "."], cwd=git_repo, capture_output=True,
        )
        subprocess.run(
            ["git", "commit", "-m", "Second commit"],
            cwd=git_repo, capture_output=True,
        )
        entries = journal_log(n=1, repo_root=str(git_repo))
        assert len(entries) == 1
        assert entries[0].message == "Second commit"

    def test_empty_repo(self, empty_git_repo):
        entries = journal_log(repo_root=str(empty_git_repo))
        assert entries == []


# ── journal_diff ──────────────────────────────────────────────────────


class TestJournalDiff:
    def test_no_changes(self, git_repo):
        output = journal_diff(repo_root=str(git_repo))
        assert "No differences" in output

    def test_with_changes(self, git_repo):
        (git_repo / "data" / "2026.journal").write_text("modified content\n")
        output = journal_diff(repo_root=str(git_repo))
        assert "modified content" in output or "diff" in output

    def test_no_journal_files(self, empty_git_repo):
        output = journal_diff(repo_root=str(empty_git_repo))
        assert "No journal files" in output


# ── journal_restore ───────────────────────────────────────────────────


class TestJournalRestore:
    def test_restore_file(self, git_repo):
        original = (git_repo / "data" / "2026.journal").read_text()
        (git_repo / "data" / "2026.journal").write_text("overwritten\n")
        msg = journal_restore("HEAD", "data/2026.journal", repo_root=str(git_repo))
        assert "Restored" in msg
        restored = (git_repo / "data" / "2026.journal").read_text()
        assert restored == original

    def test_dry_run(self, git_repo):
        (git_repo / "data" / "2026.journal").write_text("overwritten\n")
        msg = journal_restore(
            "HEAD", "data/2026.journal", repo_root=str(git_repo), dry_run=True,
        )
        assert "Would restore" in msg
        assert (git_repo / "data" / "2026.journal").read_text() == "overwritten\n"

    def test_bad_ref(self, git_repo):
        with pytest.raises(GitError, match="Cannot find"):
            journal_restore("HEAD", "nonexistent.journal", repo_root=str(git_repo))


# ── _format_log_entry ─────────────────────────────────────────────────


class TestFormatLogEntry:
    def test_basic_format(self):
        entry = LogEntry(
            hash="abc123def456",
            short_hash="abc123d",
            author="Test User",
            date="2026-01-15 10:30:00 -0500",
            message="Import January transactions",
            files=["data/2026.journal"],
        )
        output = _format_log_entry(entry)
        assert "abc123d" in output
        assert "Import January transactions" in output
        assert "Test User" in output
        assert "data/2026.journal" in output

    def test_no_files(self):
        entry = LogEntry(
            hash="abc123", short_hash="abc1",
            author="User", date="2026-01-01", message="test",
        )
        output = _format_log_entry(entry)
        assert "test" in output


# ── CLI (main) ────────────────────────────────────────────────────────


class TestCLI:
    def test_no_action_shows_help(self, capsys):
        rc = main([])
        assert rc == 0

    def test_status(self, git_repo, monkeypatch):
        monkeypatch.chdir(git_repo)
        rc = main(["status"])
        assert rc == 0

    def test_commit_cli(self, git_repo, capsys, monkeypatch):
        monkeypatch.chdir(git_repo)
        (git_repo / "data" / "2026.journal").write_text("new content\n")
        rc = main(["commit", "-m", "CLI commit test"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "[OK]" in captured.out

    def test_commit_nothing(self, git_repo, capsys, monkeypatch):
        monkeypatch.chdir(git_repo)
        rc = main(["commit", "-m", "Nothing"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "Nothing to commit" in captured.out

    def test_log_cli(self, git_repo, capsys, monkeypatch):
        monkeypatch.chdir(git_repo)
        rc = main(["log"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "Initial commit" in captured.out

    def test_diff_cli(self, git_repo, capsys, monkeypatch):
        monkeypatch.chdir(git_repo)
        rc = main(["diff"])
        assert rc == 0

    def test_restore_dry_run(self, git_repo, capsys, monkeypatch):
        monkeypatch.chdir(git_repo)
        (git_repo / "data" / "2026.journal").write_text("changed\n")
        rc = main(["restore", "HEAD", "data/2026.journal", "--dry-run", "--yes"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "Would restore" in captured.out

    def test_restore_requires_yes_in_pipe(self, git_repo, monkeypatch, capsys):
        monkeypatch.chdir(git_repo)
        monkeypatch.setattr("sys.stdin", open(os.devnull))
        rc = main(["restore", "HEAD", "data/2026.journal"])
        assert rc == 1
        captured = capsys.readouterr()
        assert "--yes required" in captured.err

    def test_git_error_handled(self, tmp_path, capsys, monkeypatch):
        monkeypatch.chdir(tmp_path)
        rc = main(["status"])
        assert rc == 1
        captured = capsys.readouterr()
        assert "Error:" in captured.err
