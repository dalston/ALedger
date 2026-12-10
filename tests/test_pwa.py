"""Tests for the PWA static assets (Step 5.1).

Covers manifest validity and icon presence/dimensions. Service worker and
server-wiring tests live in later steps.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest


STATIC_DIR = Path(__file__).resolve().parent.parent / "lib" / "hl" / "static"
MANIFEST = STATIC_DIR / "manifest.webmanifest"
ICON_DIR = STATIC_DIR / "icons"


# ── manifest ──────────────────────────────────────────────


class TestManifest:
    def test_manifest_exists(self):
        assert MANIFEST.is_file(), f"missing {MANIFEST}"

    def test_manifest_is_valid_json(self):
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert isinstance(data, dict)

    def test_manifest_required_fields(self):
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        for key in ("name", "short_name", "start_url", "scope",
                    "display", "theme_color", "background_color",
                    "icons"):
            assert key in data, f"manifest missing key: {key}"

    def test_manifest_app_identity(self):
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert data["name"] == "HL Ledger"
        assert data["display"] == "standalone"
        assert data["start_url"] == "/"
        assert data["scope"] == "/"

    def test_manifest_theme_color_hex(self):
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        tc = data["theme_color"]
        assert isinstance(tc, str) and tc.startswith("#")
        assert len(tc) in (4, 7)
        int(tc.lstrip("#"), 16)  # raises if not hex

    def test_manifest_icons_declared(self):
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        icons = data["icons"]
        assert isinstance(icons, list) and len(icons) >= 2
        sizes = {i["sizes"] for i in icons}
        assert "192x192" in sizes
        assert "512x512" in sizes
        purposes = {i.get("purpose", "any") for i in icons}
        assert any("maskable" in p for p in purposes)
        for i in icons:
            assert i.get("type") == "image/png"
            assert i["src"].startswith("/static/")

    def test_manifest_icons_files_exist(self):
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
        project_root = STATIC_DIR.parent.parent.parent
        for icon in data["icons"]:
            # icon src is server-relative ("/static/..."); map to
            # the static dir on disk.
            rel = icon["src"].lstrip("/")
            assert rel.startswith("static/"), rel
            disk_path = STATIC_DIR / rel[len("static/"):]
            assert disk_path.is_file(), f"missing icon: {disk_path}"


# ── icons ─────────────────────────────────────────────────


def _png_dimensions(path: Path) -> tuple[int, int]:
    """Return (width, height) of *path* by parsing the PNG IHDR chunk."""
    with path.open("rb") as fh:
        sig = fh.read(8)
        if sig != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"not a PNG: {path}")
        # Skip 4-byte length + 4-byte 'IHDR' tag, then read 8 bytes.
        fh.read(8)
        w, h = struct.unpack(">II", fh.read(8))
        return w, h


@pytest.mark.parametrize("name,expected", [
    ("icon-192.png", (192, 192)),
    ("icon-512.png", (512, 512)),
    ("icon-maskable.png", (512, 512)),
])
def test_manifest_icon_dimensions(name, expected):
    path = ICON_DIR / name
    assert path.is_file(), f"missing {path}"
    assert _png_dimensions(path) == expected


# ── client_uuid replay protection (Step 5.4) ──────────────


import os  # noqa: E402
from datetime import date  # noqa: E402
from unittest.mock import patch  # noqa: E402

from hl.hl_web_api import WebDataProvider, _entry_uuids_path  # noqa: E402


def _make_root(tmp_path) -> str:
    year = date.today().year
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    journal = data_dir / f"{year}.journal"
    journal.write_text("; year file\n", encoding="utf-8")
    return str(journal)


def _make_provider(journal_path: str) -> WebDataProvider:
    with patch(
        "hl.hl_web_api.resolve_journal", return_value=journal_path,
    ), patch(
        "hl.hl_web_api.collect_all_transactions", return_value=[],
    ), patch(
        "hl.hl_web_api.collect_accounts", return_value=[],
    ):
        return WebDataProvider(journal_path=journal_path)


def _good_body(**overrides) -> dict:
    body = {
        "date": date.today().isoformat(),
        "description": "Test Coffee Shop",
        "amount": "4.50",
        "asset_account": "assets:bank:prosperity:YMaximum-x0697",
        "expense_account": "expenses:food:coffee",
        "note": "",
    }
    body.update(overrides)
    return body


class TestClientUuid:
    def test_no_uuid_normal_commit(self, tmp_path):
        journal = _make_root(tmp_path)
        p = _make_provider(journal)
        out = p.entry_commit(_good_body())
        assert out["ok"] is True
        assert "replayed" not in out
        assert not os.path.exists(_entry_uuids_path(journal))

    def test_uuid_first_commit_writes_state(self, tmp_path):
        journal = _make_root(tmp_path)
        p = _make_provider(journal)
        out = p.entry_commit(_good_body(), client_uuid="abc-123")
        assert out["ok"] is True
        assert out.get("replayed") is not True
        assert os.path.exists(_entry_uuids_path(journal))

    def test_uuid_replay_is_idempotent(self, tmp_path):
        journal = _make_root(tmp_path)
        p = _make_provider(journal)
        first = p.entry_commit(_good_body(), client_uuid="dup-uuid")
        assert first["ok"] is True
        size_after_first = os.path.getsize(journal)
        second = p.entry_commit(
            _good_body(description="DIFFERENT"),
            client_uuid="dup-uuid",
        )
        assert second["ok"] is True
        assert second.get("replayed") is True
        assert second["transaction"] == first["transaction"]
        assert second["undo_token"] == first["undo_token"]
        assert os.path.getsize(journal) == size_after_first

    def test_different_uuid_commits_again(self, tmp_path):
        journal = _make_root(tmp_path)
        p = _make_provider(journal)
        a = p.entry_commit(_good_body(), client_uuid="uuid-a")
        b = p.entry_commit(_good_body(), client_uuid="uuid-b")
        assert a["ok"] and b["ok"]
        assert b.get("replayed") is not True
        assert os.path.getsize(journal) > len("; year file\n") * 2

    def test_replay_after_provider_restart(self, tmp_path):
        journal = _make_root(tmp_path)
        p1 = _make_provider(journal)
        first = p1.entry_commit(_good_body(), client_uuid="persist-uuid")
        assert first["ok"] is True
        p2 = _make_provider(journal)
        second = p2.entry_commit(_good_body(), client_uuid="persist-uuid")
        assert second.get("replayed") is True
        assert second["transaction"] == first["transaction"]

    def test_empty_uuid_treated_as_missing(self, tmp_path):
        journal = _make_root(tmp_path)
        p = _make_provider(journal)
        out = p.entry_commit(_good_body(), client_uuid="   ")
        assert out["ok"] is True
        assert "replayed" not in out
        assert not os.path.exists(_entry_uuids_path(journal))
