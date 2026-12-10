"""Tests for manual:true tag detection and reconcile_manual policy."""
from __future__ import annotations

import pytest

from hl import hl_overlap, hl_preprocess
from hl.hl_overlap import CsvRecord, find_overlaps
from hl.hl_preprocess import CsvRow, detect_journal_overlaps


# ── Helpers ─────────────────────────────────────────────────────────────

def _write_journal(tmp_path, content):
    p = tmp_path / "j.journal"
    p.write_text(content)
    return str(p)


def _csv_record(date_iso="2024-01-15", desc="Coffee Shop",
                amount="$-4.50", line=1):
    # date column is m/d/Y format normally; provide ISO for direct lookup.
    return CsvRecord(
        line_number=line, date="01/15/2024", date_iso=date_iso,
        description=desc, amount=amount, raw_line={},
    )


def _csv_row(date="01/15/2024", desc="Coffee Shop", amount="-4.50", line=1):
    return CsvRow(
        line_number=line, date=date, description=desc, check_number="",
        amount=amount, balance="", order="", raw={},
    )


# ── parse_journal: manual:true detection ────────────────────────────────

class TestOverlapParseManualTag:
    def test_manual_in_description_comment(self, tmp_path):
        j = _write_journal(tmp_path, (
            "2024-01-15 Coffee Shop  ; manual:true, note:cafe-cash\n"
            "    expenses:food:coffee   $4.50\n"
            "    assets:cash           $-4.50\n"
        ))
        txns = hl_overlap.parse_journal(j)
        assert len(txns) == 1
        assert txns[0].is_manual is True
        assert txns[0].manual_note == "cafe-cash"

    def test_manual_in_posting_comment(self, tmp_path):
        j = _write_journal(tmp_path, (
            "2024-01-15 Coffee Shop\n"
            "    expenses:food:coffee   $4.50  ; manual:true, note:envelope\n"
            "    assets:cash           $-4.50\n"
        ))
        txns = hl_overlap.parse_journal(j)
        assert len(txns) == 1
        assert txns[0].is_manual is True
        assert txns[0].manual_note == "envelope"

    def test_no_manual_tag(self, tmp_path):
        j = _write_journal(tmp_path, (
            "2024-01-15 Coffee Shop\n"
            "    expenses:food:coffee   $4.50\n"
            "    assets:cash           $-4.50\n"
        ))
        txns = hl_overlap.parse_journal(j)
        assert txns[0].is_manual is False
        assert txns[0].manual_note == ""

    def test_note_stops_at_separator(self, tmp_path):
        j = _write_journal(tmp_path, (
            "2024-01-15 Coffee  ; manual:true, note:short, other:tag\n"
            "    expenses:food:coffee   $4.50\n"
            "    assets:cash           $-4.50\n"
        ))
        txns = hl_overlap.parse_journal(j)
        assert txns[0].manual_note == "short"


class TestPreprocessParseManualTag:
    def test_manual_in_description(self, tmp_path):
        j = _write_journal(tmp_path, (
            "2024-01-15 Coffee  ; manual:true, note:cafe\n"
            "    expenses:food:coffee   $4.50\n"
            "    assets:cash           $-4.50\n"
        ))
        txns = hl_preprocess.parse_journal(j)
        assert len(txns) == 1
        assert txns[0].is_manual is True
        assert txns[0].manual_note == "cafe"

    def test_manual_in_posting(self, tmp_path):
        j = _write_journal(tmp_path, (
            "2024-01-15 Coffee\n"
            "    expenses:food:coffee   $4.50  ; manual:true\n"
            "    assets:cash           $-4.50\n"
        ))
        txns = hl_preprocess.parse_journal(j)
        assert txns[0].is_manual is True


# ── find_overlaps: action field per reconcile_manual ────────────────────

class TestFindOverlapsManualAction:
    def _setup(self, tmp_path, manual=True):
        comment = "  ; manual:true, note:cash" if manual else ""
        j = _write_journal(tmp_path, (
            f"2024-01-15 Coffee Shop{comment}\n"
            "    expenses:food:coffee   $4.50\n"
            "    assets:cash           $-4.50\n"
        ))
        return hl_overlap.parse_journal(j)

    def test_manual_replace(self, tmp_path):
        txns = self._setup(tmp_path, manual=True)
        recs = [_csv_record()]
        matches = find_overlaps(recs, txns, threshold=0.50,
                                reconcile_manual="replace")
        assert len(matches) == 1
        assert matches[0].action == "replace"

    def test_manual_keep(self, tmp_path):
        txns = self._setup(tmp_path, manual=True)
        matches = find_overlaps([_csv_record()], txns, threshold=0.50,
                                reconcile_manual="keep")
        assert matches[0].action == "skip"

    def test_manual_prompt(self, tmp_path):
        txns = self._setup(tmp_path, manual=True)
        matches = find_overlaps([_csv_record()], txns, threshold=0.50,
                                reconcile_manual="prompt")
        assert matches[0].action == "prompt"

    def test_non_manual_always_skip(self, tmp_path):
        txns = self._setup(tmp_path, manual=False)
        for policy in ("replace", "keep", "prompt"):
            matches = find_overlaps([_csv_record()], txns, threshold=0.50,
                                    reconcile_manual=policy)
            assert matches[0].action == "skip", f"policy={policy}"


# ── detect_journal_overlaps: flagged value per reconcile_manual ─────────

class TestDetectJournalOverlapsManual:
    def _journal(self, tmp_path, manual=True):
        comment = "  ; manual:true, note:cash" if manual else ""
        return _write_journal(tmp_path, (
            f"2024-01-15 Coffee Shop{comment}\n"
            "    expenses:food:coffee   $4.50\n"
            "    assets:cash           $-4.50\n"
        ))

    def test_replace(self, tmp_path):
        j = self._journal(tmp_path, manual=True)
        rows = [_csv_row()]
        detect_journal_overlaps(rows, j, threshold=0.50,
                                reconcile_manual="replace")
        assert rows[0].flagged == "manual-replace"

    def test_prompt(self, tmp_path):
        j = self._journal(tmp_path, manual=True)
        rows = [_csv_row()]
        detect_journal_overlaps(rows, j, threshold=0.50,
                                reconcile_manual="prompt")
        assert rows[0].flagged == "manual-overlap"

    def test_keep(self, tmp_path):
        j = self._journal(tmp_path, manual=True)
        rows = [_csv_row()]
        detect_journal_overlaps(rows, j, threshold=0.50,
                                reconcile_manual="keep")
        assert rows[0].flagged == "journal-overlap"

    def test_non_manual_journal_overlap(self, tmp_path):
        j = self._journal(tmp_path, manual=False)
        for policy in ("replace", "keep", "prompt"):
            rows = [_csv_row()]
            detect_journal_overlaps(rows, j, threshold=0.50,
                                    reconcile_manual=policy)
            assert rows[0].flagged == "journal-overlap", f"policy={policy}"
