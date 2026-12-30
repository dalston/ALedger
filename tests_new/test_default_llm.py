"""Default LLM is qwen4:latest; explicit overrides still win.

An existing install whose aledger.yaml names another model keeps
that model: changing the built-in default never rewrites config,
and docker-compose's empty ALEDGER_OLLAMA_MODEL must not erase it.
"""
from pathlib import Path

from aledger.ai import DEFAULT_MODEL, FALLBACK_MODEL
from aledger.core.config import DEFAULTS, load_config

REPO = Path(__file__).resolve().parents[1]


def _write_config(root, model):
    cfg = root / "config" / "aledger.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(f"ollama:\n  model: {model}\n", encoding="utf-8")
    return cfg


def test_default_model_everywhere_it_is_defined():
    assert DEFAULT_MODEL == "qwen4:latest"
    assert DEFAULTS["ollama"]["model"] == "qwen4:latest"
    assert FALLBACK_MODEL == "qwen2.5:3b"
    assert DEFAULTS["ollama"]["fallback_model"] == "qwen2.5:3b"
    refresh = (REPO / "bin" / "refresh.sh").read_text()
    assert 'OLLAMA_MODEL="qwen4:latest"' in refresh
    assert "ALEDGER_OLLAMA_MODEL=\"$OLLAMA_MODEL\"" in refresh
    env_example = (REPO / ".env.example").read_text()
    assert "ALEDGER_OLLAMA_MODEL=qwen4:latest" in env_example
    # Compose must not inject a model env override over user config.
    compose = (REPO / "docker-compose.yml").read_text()
    assert "ALEDGER_OLLAMA_MODEL: ${ALEDGER_OLLAMA_MODEL:-}" in compose


def test_no_config_uses_qwen4_default(tmp_path, monkeypatch):
    monkeypatch.delenv("ALEDGER_OLLAMA_MODEL", raising=False)
    cfg = load_config(tmp_path)
    assert cfg["ollama"]["model"] == "qwen4:latest"
    assert cfg["ollama"]["fallback_model"] == "qwen2.5:3b"


def test_existing_config_model_is_preserved(tmp_path, monkeypatch):
    monkeypatch.delenv("ALEDGER_OLLAMA_MODEL", raising=False)
    path = _write_config(tmp_path, "qwen3:8b")
    before = path.read_text(encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg["ollama"]["model"] == "qwen3:8b"
    assert path.read_text(encoding="utf-8") == before


def test_empty_env_does_not_erase_configured_model(tmp_path, monkeypatch):
    _write_config(tmp_path, "qwen3:8b")
    monkeypatch.setenv("ALEDGER_OLLAMA_MODEL", "")
    cfg = load_config(tmp_path)
    assert cfg["ollama"]["model"] == "qwen3:8b"


def test_explicit_env_model_wins_over_config(tmp_path, monkeypatch):
    _write_config(tmp_path, "qwen3:8b")
    monkeypatch.setenv("ALEDGER_OLLAMA_MODEL", "qwen4:latest")
    cfg = load_config(tmp_path)
    assert cfg["ollama"]["model"] == "qwen4:latest"
