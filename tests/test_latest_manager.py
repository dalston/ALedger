"""Tests for lib/hl/hl_latest.py"""

import os

import pytest

from hl import hl_latest as mgr


# ---------------------------------------------------------------------------
# LatestFile dataclass
# ---------------------------------------------------------------------------

class TestLatestFile:
    def _lf(self, **overrides):
        defaults = dict(
            filepath='/tmp/.latest.bank_export.csv',
            source_name='bank_export.csv',
            dates=['2026-01-20', '2026-01-20', '2026-01-19'],
        )
        defaults.update(overrides)
        return mgr.LatestFile(**defaults)

    def test_filename(self):
        lf = self._lf()
        assert lf.filename == '.latest.bank_export.csv'

    def test_latest_date(self):
        lf = self._lf()
        assert lf.latest_date == '2026-01-20'

    def test_latest_date_empty(self):
        lf = self._lf(dates=[])
        assert lf.latest_date == '(empty)'

    def test_count(self):
        lf = self._lf()
        assert lf.count == 3

    def test_unique_dates(self):
        lf = self._lf()
        assert lf.unique_dates == ['2026-01-20', '2026-01-19']

    def test_unique_dates_preserves_order(self):
        lf = self._lf(dates=['2026-01-19', '2026-01-20', '2026-01-19'])
        assert lf.unique_dates == ['2026-01-19', '2026-01-20']


# ---------------------------------------------------------------------------
# find_latest_files
# ---------------------------------------------------------------------------

class TestFindLatestFiles:
    def test_finds_files(self, tmp_path):
        f1 = tmp_path / '.latest.bank.csv'
        f1.write_text('2026-01-20\n')
        results = mgr.find_latest_files(str(tmp_path))
        assert len(results) == 1
        assert results[0].source_name == 'bank.csv'
        assert results[0].dates == ['2026-01-20']

    def test_empty_directory(self, tmp_path):
        results = mgr.find_latest_files(str(tmp_path))
        assert len(results) == 0

    def test_multiple_files(self, tmp_path):
        (tmp_path / '.latest.a.csv').write_text('2026-01-15\n')
        (tmp_path / '.latest.b.csv').write_text('2026-01-16\n')
        results = mgr.find_latest_files(str(tmp_path))
        assert len(results) == 2


# ---------------------------------------------------------------------------
# cmd_set
# ---------------------------------------------------------------------------

class TestCmdSet:
    def test_dry_run(self, tmp_path, capsys):
        mgr.cmd_set(str(tmp_path), 'test', '2026-01-20', 3,
                     dry_run=True, verbose=False)
        captured = capsys.readouterr()
        assert 'Would write' in captured.out

    def test_creates_file(self, tmp_path):
        mgr.cmd_set(str(tmp_path), 'mybank', '2026-01-20', 2,
                     dry_run=False, verbose=False)
        filepath = tmp_path / '.latest.mybank'
        assert filepath.exists()
        content = filepath.read_text()
        assert content.count('2026-01-20') == 2


# ---------------------------------------------------------------------------
# cmd_reset
# ---------------------------------------------------------------------------

class TestCmdReset:
    def test_dry_run(self, tmp_path, capsys):
        (tmp_path / '.latest.bank.csv').write_text('2026-01-20\n')
        mgr.cmd_reset(str(tmp_path), 'bank', dry_run=True, verbose=False)
        captured = capsys.readouterr()
        assert 'Would' in captured.out
        assert (tmp_path / '.latest.bank.csv').exists()

    def test_removes_file(self, tmp_path):
        f = tmp_path / '.latest.bank.csv'
        f.write_text('2026-01-20\n')
        mgr.cmd_reset(str(tmp_path), 'bank', dry_run=False, verbose=False)
        assert not f.exists()
        assert (tmp_path / '.latest.bank.csv.bak').exists()
