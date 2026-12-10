"""Tests for hl.hl_mcp_file — file read/write/append operations."""
from __future__ import annotations

import os
import pytest

from hl.hl_mcp_file import execute


# ── file_read ─────────────────────────────────────────────


class TestFileRead:

    def test_read_existing_file(self, tmp_path):
        f = tmp_path / 'hello.txt'
        f.write_text('hello world', encoding='utf-8')
        result = execute('file_read', {'path': str(f)})
        assert result == 'hello world'

    def test_read_file_not_found(self, tmp_path):
        result = execute('file_read', {'path': str(tmp_path / 'missing.txt')})
        assert 'not found' in result

    def test_read_directory(self, tmp_path):
        result = execute('file_read', {'path': str(tmp_path)})
        assert 'directory' in result

    def test_read_oversize_file(self, tmp_path):
        f = tmp_path / 'big.txt'
        f.write_text('x' * (100 * 1024 + 1), encoding='utf-8')
        result = execute('file_read', {'path': str(f)})
        assert 'exceeds' in result

    def test_read_binary_file(self, tmp_path):
        f = tmp_path / 'binary.bin'
        f.write_bytes(b'\x80\x81\x82\xff')
        result = execute('file_read', {'path': str(f)})
        assert 'UTF-8' in result

    def test_read_empty_file(self, tmp_path):
        f = tmp_path / 'empty.txt'
        f.write_text('', encoding='utf-8')
        result = execute('file_read', {'path': str(f)})
        assert result == ''


# ── file_write ────────────────────────────────────────────


class TestFileWrite:

    def test_write_preview(self, tmp_path):
        path = str(tmp_path / 'out.txt')
        result = execute('file_write', {'path': path, 'content': 'test'})
        assert 'PREVIEW' in result
        assert not os.path.exists(path)

    def test_write_confirmed(self, tmp_path):
        path = str(tmp_path / 'out.txt')
        result = execute('file_write', {
            'path': path, 'content': 'hello', 'confirmed': True})
        assert 'Written' in result
        assert open(path).read() == 'hello'

    def test_write_creates_parent_dirs(self, tmp_path):
        path = str(tmp_path / 'sub' / 'dir' / 'file.txt')
        result = execute('file_write', {
            'path': path, 'content': 'nested', 'confirmed': True})
        assert 'Written' in result
        assert open(path).read() == 'nested'

    def test_write_overwrites_existing(self, tmp_path):
        f = tmp_path / 'exist.txt'
        f.write_text('old', encoding='utf-8')
        execute('file_write', {
            'path': str(f), 'content': 'new', 'confirmed': True})
        assert f.read_text() == 'new'


# ── file_append ───────────────────────────────────────────


class TestFileAppend:

    def test_append_preview(self, tmp_path):
        f = tmp_path / 'log.txt'
        f.write_text('line1\n', encoding='utf-8')
        result = execute('file_append', {'path': str(f), 'content': 'line2\n'})
        assert 'PREVIEW' in result
        assert f.read_text() == 'line1\n'

    def test_append_confirmed(self, tmp_path):
        f = tmp_path / 'log.txt'
        f.write_text('line1\n', encoding='utf-8')
        result = execute('file_append', {
            'path': str(f), 'content': 'line2\n', 'confirmed': True})
        assert 'Appended' in result
        assert f.read_text() == 'line1\nline2\n'

    def test_append_creates_file(self, tmp_path):
        path = str(tmp_path / 'new.txt')
        result = execute('file_append', {
            'path': path, 'content': 'first\n', 'confirmed': True})
        assert 'Appended' in result
        assert open(path).read() == 'first\n'


# ── error cases ───────────────────────────────────────────


class TestFileErrors:

    def test_missing_path(self):
        result = execute('file_read', {})
        assert 'path is required' in result

    def test_unknown_tool(self):
        result = execute('file_unknown', {'path': '/tmp/x'})
        assert 'Unknown' in result
