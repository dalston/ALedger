"""Tests for hl_commands -- canonical command registry."""
from __future__ import annotations

import importlib

import pytest

from hl.hl_commands import COMMANDS


class TestRegistryStructure:
    def test_commands_is_list(self):
        assert isinstance(COMMANDS, list)

    def test_commands_not_empty(self):
        assert len(COMMANDS) > 0

    def test_all_have_required_keys(self):
        required = {"name", "aliases", "module", "type", "summary", "detail"}
        for cmd in COMMANDS:
            missing = required - cmd.keys()
            assert not missing, f"Command {cmd.get('name', '?')} missing keys: {missing}"

    def test_type_values(self):
        valid_types = {"tui", "processing"}
        for cmd in COMMANDS:
            assert cmd["type"] in valid_types, (
                f"Command {cmd['name']} has invalid type: {cmd['type']}"
            )

    def test_aliases_are_lists(self):
        for cmd in COMMANDS:
            assert isinstance(cmd["aliases"], list), (
                f"Command {cmd['name']} aliases is not a list"
            )


class TestNameUniqueness:
    def test_names_unique(self):
        names = [c["name"] for c in COMMANDS]
        assert len(names) == len(set(names)), f"Duplicate names: {names}"

    def test_aliases_dont_conflict_with_names(self):
        names = {c["name"] for c in COMMANDS}
        for cmd in COMMANDS:
            for alias in cmd["aliases"]:
                assert alias not in names, (
                    f"Alias '{alias}' of {cmd['name']} conflicts with a command name"
                )

    def test_aliases_unique_across_commands(self):
        all_aliases: list[str] = []
        for cmd in COMMANDS:
            all_aliases.extend(cmd["aliases"])
        assert len(all_aliases) == len(set(all_aliases)), "Duplicate aliases found"


class TestTuiFiltering:
    def test_tui_visible_subset(self):
        tui_cmds = [c for c in COMMANDS if c.get("tui", True)]
        hidden = [c for c in COMMANDS if not c.get("tui", True)]
        assert len(tui_cmds) > 0
        assert len(hidden) > 0
        assert len(tui_cmds) + len(hidden) == len(COMMANDS)

    def test_all_tui_commands_have_type(self):
        tui_cmds = [c for c in COMMANDS if c.get("tui", True)]
        for cmd in tui_cmds:
            assert cmd["type"] in ("tui", "processing")


class TestModuleImportability:
    @pytest.mark.parametrize(
        "cmd",
        COMMANDS,
        ids=[c["name"] for c in COMMANDS],
    )
    def test_module_importable(self, cmd):
        mod_name = cmd["module"]
        try:
            importlib.import_module(mod_name)
        except ImportError as exc:
            if any(dep in str(exc) for dep in (
                "openai", "playwright", "matplotlib", "mcp",
                "fastmcp", "anthropic", "openpyxl",
            )):
                pytest.skip(f"Optional dependency missing: {exc}")
            raise


class TestKnownCommands:
    def test_categories_exists(self):
        names = {c["name"] for c in COMMANDS}
        assert "categories" in names

    def test_import_exists(self):
        names = {c["name"] for c in COMMANDS}
        assert "import" in names

    def test_web_hidden_from_tui(self):
        for cmd in COMMANDS:
            if cmd["name"] == "web":
                assert cmd.get("tui") is False

    def test_mcp_server_hidden_from_tui(self):
        for cmd in COMMANDS:
            if cmd["name"] == "mcp-server":
                assert cmd.get("tui") is False
