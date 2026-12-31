"""Multi-endpoint AI: Settings -> AI priority/fallback list,
failover semantics, cancel, presets, config migration, ACL."""
import json
import threading
import time
from pathlib import Path

import pytest

from aledger.ai import (OllamaCancelled, OllamaError,
                        OllamaModelMissing, OllamaUnreachable)
from aledger.services.ai_endpoints import (
    EndpointError, candidate_endpoints, client_from_config,
    endpoint_configs, probe_endpoint, public_endpoints,
    save_endpoints, validate_endpoints)
from aledger.services.ai_failover import FailoverClient

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "lib/aledger/web/static"


def entry(eid, name, fallback=False, model="m:1", enabled=True):
    return {"id": eid, "name": name,
            "endpoint": f"http://127.0.0.1:{11434 + len(eid)}",
            "model": model, "enabled": enabled,
            "fallback": fallback, "timeout": 5}


class FakeClient:
    def __init__(self, entry, behaviour):
        self.entry, self.behaviour = entry, behaviour
        self.endpoint, self.model = entry["endpoint"], entry["model"]
        self.timeout = entry["timeout"]
        self.calls = 0

    def chat(self, prompt):
        self.calls += 1
        return self._go()

    def chat_messages(self, messages):
        self.calls += 1
        return self._go()

    def list_models(self):
        return self._go()

    def _go(self):
        kind = self.behaviour
        if kind == "down":
            raise OllamaUnreachable("refused")
        if kind == "missing":
            raise OllamaModelMissing("no model")
        if kind == "error":
            raise OllamaError("boom", status=500)
        return f"answer from {self.entry['name']}"


def failover(behaviours, fallbacks=(True, True)):
    entries = [entry("a", "Alpha"),
               entry("b", "Beta", fallback=fallbacks[0]),
               entry("c", "Gamma", fallback=fallbacks[1])]
    config = {"ollama": {"enabled": True, "endpoints": entries}}
    made = {}

    def factory(e):
        made[e["id"]] = FakeClient(e, behaviours[e["id"]])
        return made[e["id"]]

    client = FailoverClient(candidate_endpoints(config),
                            client_factory=factory)
    return client, made


def test_presets_local_default_and_steve_standby():
    payload = public_endpoints({"ollama": {}})
    local, steve = payload["endpoints"]
    assert local["name"] == "Local Ollama (default)"
    assert local["model"] == "qwen4:latest"
    assert local["role"] == "primary"
    assert steve["endpoint"] == "http://100.79.108.89:11435"
    # Never pre-designated: data leaving the machine is opt-in.
    assert steve["fallback"] is False
    assert steve["role"] == "standby"
    assert payload["fallback_model"] == "qwen2.5:3b"


def test_legacy_config_migrates_in_memory(monkeypatch):
    monkeypatch.delenv("ALEDGER_OLLAMA_HOST", raising=False)
    monkeypatch.delenv("ALEDGER_OLLAMA_MODEL", raising=False)
    config = {"ollama": {"endpoint": "http://127.0.0.1:9999",
                         "model": "custom:7b", "timeout": 30}}
    entries = endpoint_configs(config)
    assert entries[0]["endpoint"] == "http://127.0.0.1:9999"
    assert entries[0]["model"] == "custom:7b"
    assert entries[0]["timeout"] == 30
    assert entries[1]["id"] == "steve-z2-tailscale"


def test_env_override_applies_to_local_wherever_it_sits(
        monkeypatch):
    monkeypatch.setenv("ALEDGER_OLLAMA_HOST",
                       "http://host.docker.internal:11435")
    monkeypatch.setenv("ALEDGER_OLLAMA_MODEL", "qwen4:latest")
    entries = [entry("steve-z2-tailscale", "Steve", model="g:20b"),
               entry("local-default", "Local", fallback=True)]
    got = endpoint_configs({"data_root": "/tmp",
                            "ollama": {"endpoints": entries}})
    assert got[0]["endpoint"] == "http://100.79.108.89:11435" \
        or got[0]["name"] == "Steve"
    local = [e for e in got if e["id"] == "local-default"][0]
    assert local["endpoint"] == "http://host.docker.internal:11435"
    assert local["env_endpoint"] is True


def test_validation_rejects_credentials_and_bad_values():
    bad = entry("a", "Alpha")
    bad["endpoint"] = "http://user:secret@127.0.0.1:11434"
    with pytest.raises(EndpointError):
        validate_endpoints([bad])
    bad = entry("a", "Alpha")
    bad["endpoint"] = "ftp://127.0.0.1"
    with pytest.raises(EndpointError):
        validate_endpoints([bad])
    with pytest.raises(EndpointError):  # designated, no model
        validate_endpoints([entry("a", "Alpha"),
                            entry("b", "Beta", fallback=True,
                                  model="")])
    with pytest.raises(EndpointError):  # duplicate id
        validate_endpoints([entry("a", "Alpha"),
                            entry("a", "Again")])


def test_failover_order_and_event_message():
    client, made = failover({"a": "down", "b": "down", "c": "ok"})
    assert client.chat("hi") == "answer from Gamma"
    assert client.used["name"] == "Gamma"
    assert [e["to"] for e in client.events] == ["Beta", "Gamma"]
    assert "did not respond" in client.events[0]["message"]
    assert "trying Beta" in client.events[0]["message"]
    # Sticky: next call starts at Gamma, no re-thrash.
    assert client.chat("again") == "answer from Gamma"
    assert made["a"].calls == 1 and made["c"].calls == 2


def test_unchecked_fallback_never_tried():
    client, made = failover({"a": "down", "b": "ok", "c": "ok"},
                            fallbacks=(False, False))
    with pytest.raises(OllamaUnreachable):
        client.chat("hi")
    assert "b" not in made and "c" not in made


def test_model_missing_fails_over_other_error_does_not():
    client, _ = failover({"a": "missing", "b": "ok", "c": "ok"})
    assert client.chat("hi") == "answer from Beta"
    assert "model missing" in client.events[0]["message"]
    client, made = failover({"a": "error", "b": "ok", "c": "ok"})
    with pytest.raises(OllamaError):
        client.chat("hi")
    assert "b" not in made


def test_all_fail_summary_names_designated():
    client, _ = failover({"a": "down", "b": "missing", "c": "down"})
    with pytest.raises(OllamaUnreachable) as exc:
        client.chat("hi")
    assert all(n in str(exc.value) for n in
               ("Alpha", "Beta", "Gamma"))


def test_cancel_abandons_inflight_attempt():
    slow = entry("a", "Alpha")

    class Slow(FakeClient):
        def _go(self):
            time.sleep(5)
            return "late"

    flag = threading.Event()
    client = FailoverClient([slow], cancelled=flag.is_set,
                            client_factory=lambda e: Slow(e, "ok"))
    threading.Timer(0.1, flag.set).start()
    started = time.time()
    with pytest.raises(OllamaCancelled):
        client.chat("hi")
    assert time.time() - started < 2


def test_probe_cache_and_gptoss_suggestion_only_when_listed():
    class Tags:
        def __init__(self, models):
            self.models, self.calls = models, 0

        def list_models(self):
            self.calls += 1
            return list(self.models)

    tags = Tags(["gpt-oss:120b", "gpt-oss:20b"])
    got = probe_endpoint(
        {"endpoint": "http://100.79.108.89:11435", "model": ""},
        client=tags)
    assert got["reachable"] and got["suggested_model"] == \
        "gpt-oss:20b"
    again = probe_endpoint(
        {"endpoint": "http://100.79.108.89:11435", "model": ""},
        client=tags)
    assert again["cached"] is True and tags.calls == 1
    probe_endpoint(
        {"endpoint": "http://100.79.108.89:11435", "model": ""},
        refresh=True, client=tags)
    assert tags.calls == 2
    none = probe_endpoint(
        {"endpoint": "http://127.0.0.1:11434", "model": ""},
        client=Tags(["qwen4:latest"]))
    assert not none["suggested_model"]


def test_save_endpoints_persists_and_mirrors_primary(
        tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    monkeypatch.delenv("ALEDGER_OLLAMA_HOST", raising=False)
    monkeypatch.delenv("ALEDGER_OLLAMA_MODEL", raising=False)
    from aledger.core.config import load_config, save_config
    save_config({"currency": {"default": "USD"},
                 "ollama": {"fallback_model": "qwen2.5:3b"}})
    entries = [entry("steve-z2-tailscale", "Steve Z2 (Tailscale)",
                     model="gpt-oss:20b"),
               entry("local-default", "Local Ollama (default)",
                     fallback=True, model="qwen4:latest")]
    entries[0]["endpoint"] = "http://100.79.108.89:11435"
    save_endpoints(entries, enabled=True)
    config = load_config()
    assert config["currency"]["default"] == "USD"  # preserved
    assert config["ollama"]["endpoint"] == \
        "http://100.79.108.89:11435"  # legacy mirror = primary
    assert config["ollama"]["model"] == "gpt-oss:20b"
    assert [e["id"] for e in
            endpoint_configs(config)] == [
                "steve-z2-tailscale", "local-default"]
    text = (tmp_path / "config/aledger.yaml").read_text()
    assert "secret" not in text


def test_client_from_config_disabled():
    with pytest.raises(OllamaError):
        client_from_config({"ollama": {"enabled": False}})


def test_settings_routes_acl_and_crud(tmp_path, monkeypatch):
    """Viewer view-only; editor saves; test probe write-gated."""
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    monkeypatch.setenv("ALEDGER_OLLAMA_HOST",
                       "http://127.0.0.1:1")
    from aledger.org import create_organization
    from aledger.web import ai_settings_routes
    create_organization(None, "organization-1", name="Org")
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config/users.yaml").write_text(
        "users:\n  ed:\n    organizations:\n"
        "      organization-1: editor\n"
        "  view:\n    organizations:\n"
        "      organization-1: viewer\n")

    class Handler:
        command = "GET"
        headers = {"X-User": "view"}
        verbose = False

        def _check_token(self):
            return True

        def _read_json(self):
            return self.body, None

        def _require(self, user, org, level):
            from aledger.auth import ACL
            ACL.from_mapping({"users": {
                "ed": {"organizations":
                       {"organization-1": "editor"}},
                "view": {"organizations":
                         {"organization-1": "viewer"}}}}
            ).require(user, org, level)

        def _json(self, status, payload):
            self.status, self.payload = status, payload

        def _error_response(self, exc):
            self.status, self.payload = 500, {"error": str(exc)}

    from urllib.parse import urlparse
    org_from = lambda qs, headers, data: "organization-1"
    h = Handler()
    assert ai_settings_routes.handle_ai_settings(
        h, urlparse("/api/ai/settings"), org_from)
    assert h.status == 200 and h.payload["can_write"] is False
    assert h.payload["endpoints"][1]["endpoint"] == \
        "http://100.79.108.89:11435"
    # Viewer save -> 403, nothing persisted.
    h.command = "POST"
    h.body = {"organization": "organization-1",
              "endpoints": [entry("a", "Alpha")]}
    ai_settings_routes.handle_ai_settings(
        h, urlparse("/api/ai/settings"), org_from)
    assert h.status == 403
    assert not (tmp_path / "config/aledger.yaml").exists() or \
        "Alpha" not in (tmp_path / "config/aledger.yaml").read_text()
    # Viewer test probe -> 403 (no server dial for viewers).
    h.body = {"endpoint": "http://127.0.0.1:11434", "model": ""}
    ai_settings_routes.handle_ai_settings(
        h, urlparse("/api/ai/endpoints/test"), org_from)
    assert h.status == 403
    # Editor saves.
    h.headers = {"X-User": "ed"}
    h.body = {"organization": "organization-1", "enabled": True,
              "endpoints": [entry("a", "Alpha"),
                            entry("b", "Beta", fallback=True)]}
    ai_settings_routes.handle_ai_settings(
        h, urlparse("/api/ai/settings"), org_from)
    assert h.status == 200 and h.payload["saved"] is True
    assert [e["role"] for e in h.payload["endpoints"]] == \
        ["primary", "fallback"]


def test_ui_contracts():
    settings = (STATIC / "ai-settings.js").read_text()
    activity = (STATIC / "ai-activity.js").read_text()
    css = (STATIC / "settings.css").read_text()
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    panel = (ROOT / "lib/aledger/web/shell_settings.py").read_text()
    assert 'data-settings-tab="ai"' in panel
    assert 'id="ai-settings"' in panel
    assert "dragstart" in settings and "Alt+↑/↓" in settings
    assert "if (i > 0)" in settings  # fallback checkbox after first
    assert "Use now" in settings
    assert "Test / browse models" in settings
    assert 'id="ai-activity"' in shell
    assert "ai-running" in activity and "cancelAll" in activity
    assert "ai_operation_id" in activity
    assert "trying" not in activity  # message comes from server
    assert "hlStatus.show(ev.message" in activity  # popup
    assert "#39d353" in css  # glows green
    assert "prefers-reduced-motion" in css
    assert "animation:none" in css
