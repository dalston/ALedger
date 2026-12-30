"""Suite-wide hermetic isolation.

Tests must never call a real Ollama: on a workstation where Ollama
is running (David's), the default endpoint 127.0.0.1:11434 answers
and a real model call can exceed a test's client timeout
(test_assign_ask_ai_post_reaches_ai_route timed out at 5s while
qwen4 was still generating; product timeout is 120s).

Point every test at a closed loopback port (instant connection
refused -> coded ollama-unreachable) and clear any model override
inherited from the shell. Tests that assert config defaults or
stub refresh.sh detection explicitly delenv/pop these themselves.
"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_real_ollama(monkeypatch):
    monkeypatch.setenv("ALEDGER_OLLAMA_HOST",
                       "http://127.0.0.1:1")
    monkeypatch.delenv("ALEDGER_OLLAMA_MODEL", raising=False)
