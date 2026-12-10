"""Tests for hl.hl_mcp_obsidian — Obsidian note/report generation."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from hl.hl_mcp_obsidian import build_frontmatter, execute


# ── build_frontmatter ─────────────────────────────────────


class TestBuildFrontmatter:

    def test_title_only(self):
        result = build_frontmatter('My Note', date='2026-03-19')
        assert '---' in result
        assert 'title: "My Note"' in result
        assert 'date: 2026-03-19' in result

    def test_with_tags(self):
        result = build_frontmatter('N', tags='finance, budget', date='2026-01-01')
        assert '  - finance' in result
        assert '  - budget' in result

    def test_tags_strip_hashes(self):
        result = build_frontmatter('N', tags='#tag1, #tag2', date='2026-01-01')
        assert '  - tag1' in result
        assert '  - tag2' in result
        assert '#' not in result.split('tags:')[1]

    def test_with_extra(self):
        result = build_frontmatter('N', extra='category: report', date='2026-01-01')
        assert 'category: report' in result

    def test_no_date_uses_today(self):
        with patch('hl.hl_mcp_obsidian.time') as mock_time:
            mock_time.strftime.return_value = '2026-03-19'
            result = build_frontmatter('N')
        assert 'date: 2026-03-19' in result

    def test_structure(self):
        result = build_frontmatter('T', date='2026-01-01')
        lines = result.split('\n')
        assert lines[0] == '---'
        assert lines[-1] == '---'

    def test_empty_tags_skipped(self):
        result = build_frontmatter('N', tags='', date='2026-01-01')
        assert 'tags:' not in result


# ── execute — obsidian_write_note ─────────────────────────


class TestExecuteWriteNote:

    def test_preview_mode(self, tmp_path):
        path = str(tmp_path / 'note.md')
        result = execute('obsidian_write_note', {
            'path': path, 'title': 'Test', 'content': 'body'})
        assert 'PREVIEW' in result
        assert not os.path.exists(path)

    def test_write_confirmed(self, tmp_path):
        path = str(tmp_path / 'note.md')
        result = execute('obsidian_write_note', {
            'path': path, 'title': 'Test', 'content': 'body',
            'confirmed': True})
        assert 'written' in result.lower()
        content = open(path).read()
        assert '# Test' in content
        assert 'body' in content

    def test_missing_path(self):
        result = execute('obsidian_write_note', {'title': 'T'})
        assert 'path is required' in result

    def test_creates_parent_dirs(self, tmp_path):
        path = str(tmp_path / 'vault' / 'notes' / 'test.md')
        execute('obsidian_write_note', {
            'path': path, 'title': 'T', 'content': 'c', 'confirmed': True})
        assert os.path.exists(path)

    def test_frontmatter_included(self, tmp_path):
        path = str(tmp_path / 'note.md')
        execute('obsidian_write_note', {
            'path': path, 'title': 'Tagged',
            'tags': 'finance,monthly', 'content': 'x',
            'confirmed': True})
        content = open(path).read()
        assert '---' in content
        assert 'title: "Tagged"' in content
        assert '  - finance' in content


# ── execute — obsidian_create_report ──────────────────────


class TestExecuteCreateReport:

    def test_preview_mode(self, tmp_path):
        path = str(tmp_path / 'report.md')
        result = execute('obsidian_create_report', {
            'path': path, 'title': 'Monthly', 'content': 'data'})
        assert 'PREVIEW' in result

    def test_write_confirmed(self, tmp_path):
        path = str(tmp_path / 'report.md')
        result = execute('obsidian_create_report', {
            'path': path, 'title': 'Monthly Report',
            'date': '2026-03-01', 'content': 'summary',
            'confirmed': True})
        assert 'written' in result.lower()
        content = open(path).read()
        assert '# Monthly Report' in content
        assert '2026-03-01' in content
        assert 'summary' in content

    def test_missing_path(self):
        result = execute('obsidian_create_report', {'title': 'R'})
        assert 'path is required' in result


# ── unknown tool ──────────────────────────────────────────


class TestUnknownTool:

    def test_unknown_returns_error(self):
        result = execute('obsidian_nonexistent', {'path': '/tmp/x'})
        assert 'Unknown' in result
