"""Tests for hl.hl_mcp_server — standalone MCP server."""
from __future__ import annotations

import asyncio
import os
from unittest.mock import patch, MagicMock

import pytest

mcp_types = pytest.importorskip('mcp.types')

from hl.hl_mcp_server import (
    MODULES,
    WEB_MCP_TOOLS,
    convert_openai_to_mcp,
    build_tool_index,
    _handle_call,
    _find_journal,
    _find_project_root,
    create_server,
    main,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ── Schema Conversion ────────────────────────────────────────────


class TestConvertOpenaiToMcp:
    def test_basic_conversion(self):
        schema = {
            'type': 'function',
            'function': {
                'name': 'test_tool',
                'description': 'A test tool.',
                'parameters': {
                    'type': 'object',
                    'properties': {
                        'query': {
                            'type': 'string',
                            'description': 'Search query.',
                        },
                    },
                    'required': ['query'],
                },
            },
        }
        tool = convert_openai_to_mcp(schema)
        assert isinstance(tool, mcp_types.Tool)
        assert tool.name == 'test_tool'
        assert tool.description == 'A test tool.'
        assert tool.inputSchema['properties']['query']['type'] == 'string'
        assert tool.inputSchema['required'] == ['query']

    def test_missing_description(self):
        schema = {
            'type': 'function',
            'function': {
                'name': 'no_desc',
                'parameters': {'type': 'object', 'properties': {}},
            },
        }
        tool = convert_openai_to_mcp(schema)
        assert tool.name == 'no_desc'
        assert tool.description == ''

    def test_missing_parameters(self):
        schema = {
            'type': 'function',
            'function': {
                'name': 'no_params',
                'description': 'No params.',
            },
        }
        tool = convert_openai_to_mcp(schema)
        assert tool.inputSchema == {'type': 'object', 'properties': {}}


# ── Tool Index ───────────────────────────────────────────────────


class TestBuildToolIndex:
    def test_tool_count(self):
        tools, dispatch = build_tool_index()
        assert len(tools) == 38

    def test_no_duplicate_names(self):
        tools, dispatch = build_tool_index()
        names = [t.name for t in tools]
        assert len(names) == len(set(names)), (
            f"Duplicate tool names: "
            f"{[n for n in names if names.count(n) > 1]}"
        )

    def test_dispatch_matches_tools(self):
        tools, dispatch = build_tool_index()
        tool_names = {t.name for t in tools}
        assert tool_names == set(dispatch.keys())

    def test_web_filtering(self):
        tools, dispatch = build_tool_index()
        tool_names = {t.name for t in tools}
        assert 'web_get_state' in tool_names
        assert 'web_switch_view' not in tool_names
        assert 'web_set_filter' not in tool_names
        assert 'web_show_transactions' not in tool_names
        assert 'web_show_chart_transactions' not in tool_names
        assert 'web_add_dashboard_widget' not in tool_names
        assert 'web_toast' not in tool_names

    def test_all_modules_represented(self):
        tools, dispatch = build_tool_index()
        mod_names = {mod_name for _, (_, mod_name) in dispatch.items()}
        for name in MODULES:
            assert name in mod_names, f"Module {name!r} has no tools"

    def test_custom_modules_subset(self):
        from hl import hl_mcp_chart
        tools, dispatch = build_tool_index({'chart': hl_mcp_chart})
        assert len(tools) == 2
        names = {t.name for t in tools}
        assert names == {'chart_bar', 'chart_progress'}


# ── Dispatch Routing ─────────────────────────────────────────────


class TestHandleCall:
    def test_unknown_tool_raises(self):
        _, dispatch = build_tool_index()
        with pytest.raises(ValueError, match='Unknown tool'):
            asyncio.run(
                _handle_call(
                    'nonexistent_tool', {},
                    dispatch,
                    journal_file='test.journal',
                    project_root='/tmp',
                )
            )

    def test_hledger_gets_journal_file(self):
        mock_mod = MagicMock()
        mock_mod.execute.return_value = 'ok'
        dispatch = {'hledger_balance': (mock_mod, 'hledger')}

        result = asyncio.run(
            _handle_call(
                'hledger_balance', {'query': 'assets'},
                dispatch,
                journal_file='/tmp/test.journal',
                project_root='/tmp',
            )
        )
        mock_mod.execute.assert_called_once_with(
            'hledger_balance', {'query': 'assets'},
            journal_file='/tmp/test.journal',
        )
        assert result == 'ok'

    def test_hl_tools_gets_journal_file(self):
        mock_mod = MagicMock()
        mock_mod.execute.return_value = 'result'
        dispatch = {'hl_find_csv': (mock_mod, 'hl-tools')}

        asyncio.run(
            _handle_call(
                'hl_find_csv', {},
                dispatch,
                journal_file='/tmp/j.journal',
                project_root='/tmp',
            )
        )
        mock_mod.execute.assert_called_once_with(
            'hl_find_csv', {},
            journal_file='/tmp/j.journal',
        )

    def test_docs_gets_project_root(self):
        mock_mod = MagicMock()
        mock_mod.execute.return_value = 'docs result'
        dispatch = {'list_docs': (mock_mod, 'docs')}

        asyncio.run(
            _handle_call(
                'list_docs', {},
                dispatch,
                journal_file='/tmp/j.journal',
                project_root='/home/user/project',
            )
        )
        mock_mod.execute.assert_called_once_with(
            'list_docs', {},
            project_root='/home/user/project',
        )

    def test_file_gets_no_special_kwargs(self):
        mock_mod = MagicMock()
        mock_mod.execute.return_value = 'file result'
        dispatch = {'file_read': (mock_mod, 'file')}

        asyncio.run(
            _handle_call(
                'file_read', {'path': '/tmp/f'},
                dispatch,
                journal_file='/tmp/j.journal',
                project_root='/tmp',
            )
        )
        mock_mod.execute.assert_called_once_with(
            'file_read', {'path': '/tmp/f'},
        )


# ── Auto-Detection ───────────────────────────────────────────────


class TestFindJournal:
    def test_env_ledger_file(self, monkeypatch):
        monkeypatch.setenv('LEDGER_FILE', '/tmp/env.journal')
        monkeypatch.delenv('HLEDGER_FILE', raising=False)
        assert _find_journal() == '/tmp/env.journal'

    def test_env_hledger_file(self, monkeypatch):
        monkeypatch.delenv('LEDGER_FILE', raising=False)
        monkeypatch.setenv('HLEDGER_FILE', '/tmp/hl.journal')
        assert _find_journal() == '/tmp/hl.journal'

    def test_cwd_main_journal(self, tmp_path, monkeypatch):
        monkeypatch.delenv('LEDGER_FILE', raising=False)
        monkeypatch.delenv('HLEDGER_FILE', raising=False)
        (tmp_path / 'main.journal').write_text('')
        monkeypatch.chdir(tmp_path)
        assert _find_journal() == str(tmp_path / 'main.journal')

    def test_cwd_no_journal(self, tmp_path, monkeypatch):
        monkeypatch.delenv('LEDGER_FILE', raising=False)
        monkeypatch.delenv('HLEDGER_FILE', raising=False)
        monkeypatch.chdir(tmp_path)
        assert _find_journal() == ''


class TestFindProjectRoot:
    def test_finds_parent_with_main_journal(self, tmp_path, monkeypatch):
        project = tmp_path / 'project'
        project.mkdir()
        (project / 'main.journal').write_text('')
        subdir = project / 'sub' / 'dir'
        subdir.mkdir(parents=True)
        monkeypatch.chdir(subdir)
        assert _find_project_root() == str(project)

    def test_no_main_journal_returns_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert _find_project_root() == str(tmp_path)


# ── Engine Integration ───────────────────────────────────────────


class TestDocsRegisteredInEngine:
    def test_docs_in_mcp_servers(self):
        from hl.hl_ai_engine import MCP_SERVERS
        assert 'docs' in MCP_SERVERS
        assert MCP_SERVERS['docs']['enabled'] is True
        tool_names = {
            t['function']['name'] for t in MCP_SERVERS['docs']['tools']
        }
        assert tool_names == {
            'list_docs', 'read_doc', 'search_docs', 'doc_outline',
        }


# ── Write Tool Confirmed Schemas ─────────────────────────────────


WRITE_TOOL_NAMES = [
    'hl_import_csv',
    'hl_recategorize_apply',
    'hl_rules_gen_write',
    'hl_forecast_write',
    'hl_dedupe_remove',
    'file_write',
    'file_append',
    'obsidian_write_note',
    'obsidian_create_report',
]


class TestConfirmedInWriteSchemas:
    def test_all_write_tools_have_confirmed(self):
        tools, _ = build_tool_index()
        tool_map = {t.name: t for t in tools}
        for name in WRITE_TOOL_NAMES:
            assert name in tool_map, f"Write tool {name!r} not in index"
            props = tool_map[name].inputSchema.get('properties', {})
            assert 'confirmed' in props, (
                f"Write tool {name!r} missing 'confirmed' property"
            )
            assert props['confirmed']['type'] == 'boolean'

    def test_confirmed_has_description(self):
        tools, _ = build_tool_index()
        tool_map = {t.name: t for t in tools}
        for name in WRITE_TOOL_NAMES:
            desc = tool_map[name].inputSchema['properties'][
                'confirmed'
            ].get('description', '')
            assert desc, f"{name!r} confirmed has empty description"


# ── CLI ──────────────────────────────────────────────────────────


class TestCli:
    def test_main_parser(self):
        from hl.hl_mcp_server import _build_parser
        parser = _build_parser()
        args = parser.parse_args(['-f', 'test.journal', '-v'])
        assert args.file == 'test.journal'
        assert args.verbose is True
        assert args.project_root == ''
