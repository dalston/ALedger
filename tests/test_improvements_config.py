"""Tests for ``hl.hl_config.load_improvements_config``.

Covers precedence (CLI > env > project > user > defaults), unknown-key
warnings (top-level + sub-key with full source path), malformed YAML
exit-1 behaviour, type coercion (env strings → bool/int/float), and
typed dataclass return values.
"""
from __future__ import annotations

import os
import sys

import pytest

# Make the project's lib/ importable when pytest is run from the repo root
# without PYTHONPATH (mirrors how tests/conftest.py would do it).
_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
if _LIB not in sys.path:
    sys.path.insert(0, os.path.abspath(_LIB))

from hl.hl_config import (  # noqa: E402
    AutoReconcileCfg,
    ImprovementsConfig,
    PwaCfg,
    load_improvements_config,
)


def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every HL_IMPROVEMENTS_* var so tests start from a clean slate."""
    for key in list(os.environ):
        if key.startswith("HL_IMPROVEMENTS_"):
            monkeypatch.delenv(key, raising=False)


# ── Defaults ─────────────────────────────────────────────────────────────


def test_defaults_when_no_files(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    cfg = load_improvements_config(
        project_path=str(tmp_path / "missing.yaml"),
        user_path=str(tmp_path / "missing-user.yaml"),
    )
    assert isinstance(cfg, ImprovementsConfig)
    assert cfg.auto_reconcile.enabled is False
    assert cfg.auto_reconcile.window_days == 3
    assert cfg.templates.enabled is False
    assert cfg.burndown.enabled is False
    assert cfg.embeddings.enabled is False
    assert cfg.pwa.enabled is False
    assert cfg.ocr.enabled is False
    assert cfg.multi_account.enabled is False
    assert cfg.alerts.enabled is False
    assert cfg.tax_export.enabled is False
    assert cfg.tui_test_harness.enabled is False
    assert cfg.config_paths == ()


def test_typed_dataclass_returned(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    cfg = load_improvements_config(
        project_path=str(tmp_path / "missing.yaml"),
        user_path=str(tmp_path / "missing-user.yaml"),
    )
    assert isinstance(cfg.auto_reconcile, AutoReconcileCfg)
    assert isinstance(cfg.pwa, PwaCfg)


# ── File loading ─────────────────────────────────────────────────────────


def test_loads_project_yaml(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    proj = tmp_path / "improvements.yaml"
    proj.write_text(
        "auto_reconcile:\n"
        "  enabled: true\n"
        "  window_days: 7\n",
        encoding="utf-8",
    )
    cfg = load_improvements_config(
        project_path=str(proj),
        user_path=str(tmp_path / "missing.yaml"),
    )
    assert cfg.auto_reconcile.enabled is True
    assert cfg.auto_reconcile.window_days == 7
    # Untouched keys keep defaults.
    assert cfg.auto_reconcile.fuzzy_threshold == 80
    assert cfg.templates.enabled is False
    assert str(proj) in cfg.config_paths


def test_user_yaml_overridden_by_project(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    user = tmp_path / "user.yaml"
    proj = tmp_path / "project.yaml"
    user.write_text(
        "auto_reconcile:\n  enabled: true\n  window_days: 5\n",
        encoding="utf-8",
    )
    proj.write_text(
        "auto_reconcile:\n  window_days: 9\n",
        encoding="utf-8",
    )
    cfg = load_improvements_config(
        project_path=str(proj), user_path=str(user))
    # User says enabled=true; project doesn't redefine, so true wins.
    assert cfg.auto_reconcile.enabled is True
    # Project overrides window_days.
    assert cfg.auto_reconcile.window_days == 9


# ── Env precedence ───────────────────────────────────────────────────────


def test_env_overrides_project(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    proj = tmp_path / "improvements.yaml"
    proj.write_text(
        "auto_reconcile:\n  enabled: false\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HL_IMPROVEMENTS_AUTO_RECONCILE_ENABLED", "1")
    cfg = load_improvements_config(
        project_path=str(proj),
        user_path=str(tmp_path / "missing.yaml"),
    )
    assert cfg.auto_reconcile.enabled is True


def test_cli_overrides_env(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("HL_IMPROVEMENTS_AUTO_RECONCILE_ENABLED", "true")
    cfg = load_improvements_config(
        project_path=str(tmp_path / "missing.yaml"),
        user_path=str(tmp_path / "missing-user.yaml"),
        cli_overrides={"auto_reconcile": {"enabled": False}},
    )
    assert cfg.auto_reconcile.enabled is False


def test_numeric_coercion_from_env(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("HL_IMPROVEMENTS_AUTO_RECONCILE_WINDOW_DAYS", "7")
    monkeypatch.setenv(
        "HL_IMPROVEMENTS_AUTO_RECONCILE_AMOUNT_TOLERANCE", "0.5")
    cfg = load_improvements_config(
        project_path=str(tmp_path / "missing.yaml"),
        user_path=str(tmp_path / "missing-user.yaml"),
    )
    assert cfg.auto_reconcile.window_days == 7
    assert isinstance(cfg.auto_reconcile.window_days, int)
    assert cfg.auto_reconcile.amount_tolerance == 0.5
    assert isinstance(cfg.auto_reconcile.amount_tolerance, float)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1", True), ("true", True), ("TRUE", True), ("yes", True),
        ("on", True), ("Y", True),
        ("0", False), ("false", False), ("no", False), ("off", False),
        ("N", False), ("", False),
    ],
)
def test_bool_parsing_from_env(tmp_path, monkeypatch, raw, expected):
    _clean_env(monkeypatch)
    monkeypatch.setenv("HL_IMPROVEMENTS_BURNDOWN_ENABLED", raw)
    cfg = load_improvements_config(
        project_path=str(tmp_path / "missing.yaml"),
        user_path=str(tmp_path / "missing-user.yaml"),
    )
    assert cfg.burndown.enabled is expected


# ── Warnings ─────────────────────────────────────────────────────────────


def test_unknown_top_level_key_warns(tmp_path, monkeypatch, capsys):
    _clean_env(monkeypatch)
    proj = tmp_path / "improvements.yaml"
    proj.write_text("bogus:\n  foo: 1\n", encoding="utf-8")
    cfg = load_improvements_config(
        project_path=str(proj),
        user_path=str(tmp_path / "missing.yaml"),
    )
    assert isinstance(cfg, ImprovementsConfig)
    err = capsys.readouterr().err
    assert "unknown key 'bogus'" in err
    assert str(proj) in err


def test_unknown_subkey_warns(tmp_path, monkeypatch, capsys):
    _clean_env(monkeypatch)
    proj = tmp_path / "improvements.yaml"
    proj.write_text(
        "auto_reconcile:\n  enabled: true\n  bogus: 1\n",
        encoding="utf-8",
    )
    cfg = load_improvements_config(
        project_path=str(proj),
        user_path=str(tmp_path / "missing.yaml"),
    )
    err = capsys.readouterr().err
    assert "unknown key 'auto_reconcile.bogus'" in err
    assert str(proj) in err
    # Valid keys still applied.
    assert cfg.auto_reconcile.enabled is True


# ── Malformed YAML ───────────────────────────────────────────────────────


def test_malformed_yaml_exits_1(tmp_path, monkeypatch, capsys):
    _clean_env(monkeypatch)
    proj = tmp_path / "improvements.yaml"
    # Genuinely malformed YAML — unmatched bracket.
    proj.write_text("auto_reconcile: [unterminated\n", encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        load_improvements_config(
            project_path=str(proj),
            user_path=str(tmp_path / "missing.yaml"),
        )
    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert str(proj) in err
    assert "[ERROR] improvements config" in err


def test_non_mapping_top_level_exits_1(tmp_path, monkeypatch, capsys):
    _clean_env(monkeypatch)
    proj = tmp_path / "improvements.yaml"
    proj.write_text("- just\n- a\n- list\n", encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        load_improvements_config(
            project_path=str(proj),
            user_path=str(tmp_path / "missing.yaml"),
        )
    assert excinfo.value.code == 1
    err = capsys.readouterr().err
    assert "must be a mapping" in err
