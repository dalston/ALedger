"""Tests for hl.hl_mcp_docs — documentation MCP server."""
from __future__ import annotations

import json
import os
import textwrap

import pytest

from hl.hl_mcp_docs import (
    TOOLS,
    execute,
    list_docs,
    read_doc,
    search_docs,
    doc_outline,
    main,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ── Tool schema validation ────────────────────────────────────────────

class TestToolSchemas:
    def test_tools_is_list(self):
        assert isinstance(TOOLS, list)
        assert len(TOOLS) == 4

    def test_each_tool_has_function(self):
        for tool in TOOLS:
            assert tool['type'] == 'function'
            assert 'name' in tool['function']
            assert 'description' in tool['function']
            assert 'parameters' in tool['function']

    def test_tool_names(self):
        names = {t['function']['name'] for t in TOOLS}
        assert names == {'list_docs', 'read_doc', 'search_docs', 'doc_outline'}


# ── list_docs ─────────────────────────────────────────────────────────

class TestListDocs:
    def test_lists_real_docs(self):
        result = list_docs(PROJECT_ROOT)
        assert 'getting-started.md' in result or 'README.md' in result

    def test_directory_filter(self):
        result = list_docs(PROJECT_ROOT, 'reference')
        assert '.md' in result

    def test_empty_directory(self, tmp_path):
        result = list_docs(str(tmp_path))
        assert 'No documentation' in result

    def test_buildme_directory(self):
        result = list_docs(PROJECT_ROOT, 'buildme')
        assert '.md' in result


# ── read_doc ──────────────────────────────────────────────────────────

class TestReadDoc:
    def test_read_existing_doc(self):
        result = read_doc('docs/budget-system/README.md', PROJECT_ROOT)
        assert len(result) > 0
        assert 'Error' not in result or 'not found' not in result.lower()

    def test_read_with_short_path(self):
        result = read_doc('getting-started.md', PROJECT_ROOT)
        assert len(result) > 0

    def test_read_missing_doc(self):
        result = read_doc('nonexistent.md', PROJECT_ROOT)
        assert 'not found' in result.lower()

    def test_read_suggests_similar(self):
        result = read_doc('concepts.md', PROJECT_ROOT)
        assert len(result) > 0

    def test_read_reference_doc(self):
        result = read_doc('hl-import.md', PROJECT_ROOT)
        assert len(result) > 0


# ── search_docs ───────────────────────────────────────────────────────

class TestSearchDocs:
    def test_search_budget(self):
        result = search_docs('budget', PROJECT_ROOT)
        assert 'budget' in result.lower()
        assert ':' in result

    def test_search_no_match(self):
        result = search_docs('xyzzy_impossible_pattern_12345', PROJECT_ROOT)
        assert 'No matches' in result

    def test_search_case_insensitive(self):
        result = search_docs('BUDGET', PROJECT_ROOT, case_sensitive=False)
        assert len(result) > 0
        assert 'No matches' not in result

    def test_search_max_results(self):
        result = search_docs('the', PROJECT_ROOT, max_results=5)
        lines = [l for l in result.split('\n') if ':' in l and not l.startswith('(')]
        assert len(lines) <= 5

    def test_search_regex(self):
        result = search_docs(r'hledger\s+\w+', PROJECT_ROOT)
        assert len(result) > 0

    def test_search_empty_dir(self, tmp_path):
        result = search_docs('test', str(tmp_path))
        assert 'No documentation' in result


# ── doc_outline ───────────────────────────────────────────────────────

class TestDocOutline:
    def test_outline_real_doc(self):
        result = doc_outline('docs/budget-system/README.md', PROJECT_ROOT)
        assert len(result) > 0

    def test_outline_missing_doc(self):
        result = doc_outline('nonexistent.md', PROJECT_ROOT)
        assert 'not found' in result.lower()

    def test_outline_has_line_numbers(self):
        result = doc_outline('docs/budget-system/concepts.md', PROJECT_ROOT)
        lines = result.strip().split('\n')
        if lines and 'No headings' not in result:
            assert any(line.strip()[0].isdigit() for line in lines)


# ── execute dispatcher ────────────────────────────────────────────────

class TestExecute:
    def test_list_docs(self):
        result = execute('list_docs', {}, project_root=PROJECT_ROOT)
        assert '.md' in result

    def test_read_doc(self):
        result = execute('read_doc', {'path': 'docs/budget-system/README.md'},
                         project_root=PROJECT_ROOT)
        assert len(result) > 0

    def test_read_doc_missing_path(self):
        result = execute('read_doc', {}, project_root=PROJECT_ROOT)
        assert 'Error' in result

    def test_search_docs(self):
        result = execute('search_docs', {'query': 'hledger'},
                         project_root=PROJECT_ROOT)
        assert 'hledger' in result.lower()

    def test_search_docs_missing_query(self):
        result = execute('search_docs', {}, project_root=PROJECT_ROOT)
        assert 'Error' in result

    def test_doc_outline(self):
        result = execute('doc_outline', {'path': 'docs/budget-system/README.md'},
                         project_root=PROJECT_ROOT)
        assert len(result) > 0

    def test_unknown_tool(self):
        result = execute('nonexistent_tool', {}, project_root=PROJECT_ROOT)
        assert 'Unknown tool' in result


# ── CLI main ──────────────────────────────────────────────────────────

class TestMain:
    def test_list_tools(self, capsys):
        rc = main(['--list-tools'])
        assert rc == 0
        out = capsys.readouterr().out
        data = json.loads(out)
        assert len(data) == 4

    def test_execute_list(self, capsys):
        rc = main(['--execute', 'list_docs', '--project-root', PROJECT_ROOT])
        assert rc == 0
        out = capsys.readouterr().out
        assert '.md' in out

    def test_execute_search(self, capsys):
        rc = main([
            '--execute', 'search_docs',
            '--args', '{"query": "budget"}',
            '--project-root', PROJECT_ROOT,
        ])
        assert rc == 0

    def test_execute_bad_json(self, capsys):
        rc = main(['--execute', 'list_docs', '--args', '{bad json}'])
        assert rc == 1

    def test_no_args(self, capsys):
        rc = main([])
        assert rc == 0

    def test_verbose(self, capsys):
        rc = main(['-v', '--execute', 'list_docs',
                    '--project-root', PROJECT_ROOT])
        assert rc == 0
