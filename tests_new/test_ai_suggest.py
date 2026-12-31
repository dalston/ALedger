"""test_ai_suggest — AI category proposals (Slice C). Fake Ollama
only, no network, no curses. Invariants under test: proposal never
auto-applies (journal/rules byte-identical), prompt carries only
description(s)+candidates (amounts scrubbed), coded errors split
unreachable vs missing-model, bulk common + per-item dedupe/cache,
web viewer-allowed-but-ACL-gated, TUI proposal helpers."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import pytest

from aledger.ai import OllamaModelMissing, OllamaUnreachable
from aledger.ai.suggest import (SuggestionCache, SuggestError,
                                build_prompt, default_candidates,
                                format_suggestion, parse_response,
                                run_suggest_cli, suggest_category,
                                suggest_each)
from aledger.cli import main as cli_main
from aledger.rules_cmd import main as rules_main
from aledger.tui import classify
from aledger.web import ai_routes
from aledger.web.ai_routes import handle_ai

ORG = "organization-1"
CANDS = ["expenses:food:grocery", "expenses:transportation:fuel",
         "expenses:subscriptions:streaming"]
OK = json.dumps({"category": "expenses:food:grocery",
                 "confidence": 0.82, "rationale": "grocery market"})

class FakeClient:
    """chat(prompt)->str stand-in; records every prompt it sees."""
    model = "qwen4:latest"
    timeout = 5

    def __init__(self, reply=OK, exc=None):
        self.reply, self.exc, self.prompts = reply, exc, []

    def chat(self, prompt):
        self.prompts.append(prompt)
        if self.exc:
            raise self.exc
        return self.reply

@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["init", "--example"]) == 0
    ai_routes.clear_caches()
    return tmp_path

def _journal(tmp_path) -> Path:
    return tmp_path / "organizations" / ORG / "journal" / "main.journal"

# --- suggest core ----------------------------------------------------

def test_success_canonical_confidence_source():
    fake = FakeClient(json.dumps(
        {"category": "Expenses:Food:Grocery", "confidence": 82,
         "rationale": "market"}))
    s = suggest_category("WALMART SUPERCENTER #4521", CANDS, client=fake)
    assert (s.suggestion, s.confidence, s.source, s.is_new) == \
        ("expenses:food:grocery", 0.82, "ai", False)
    assert "confidence 0.82" in format_suggestion(s)

def test_plain_text_candidate_accepted():
    s = suggest_category("NETFLIX.COM", CANDS, client=FakeClient(
        "expenses:subscriptions:streaming"))
    assert s.suggestion == "expenses:subscriptions:streaming"

def test_prompt_has_no_amounts_balances_or_history():
    fake = FakeClient()
    suggest_category("WALMART $1,234.56 card 4111111111111111 "
                     "balance $9,999.99", CANDS, client=fake)
    prompt = fake.prompts[0]
    assert "WALMART" in prompt and "expenses:food:grocery" in prompt
    for leak in ("1,234", "1234.56", "9,999", "4111111111111111", "$"):
        assert leak not in prompt
    assert build_prompt(["A"], CANDS).count("expenses:") == len(CANDS)

def test_unreachable_vs_missing_model_codes_and_hints():
    with pytest.raises(SuggestError) as e1:
        suggest_category("X", CANDS,
                         client=FakeClient(exc=OllamaUnreachable("down")))
    assert e1.value.code == "ollama-unreachable"
    assert "ollama serve" in e1.value.hint
    with pytest.raises(SuggestError) as e2:
        suggest_category("X", CANDS,
                         client=FakeClient(exc=OllamaModelMissing("404")))
    assert e2.value.code == "ollama-model-missing"
    assert e2.value.hint == "ollama pull qwen4:latest"

def test_invalid_output_and_off_list_rejected():
    for reply in ("I think it might be groceries, probably",
                  json.dumps({"category": "expenses:invented:thing"}),
                  json.dumps({"category": "assets:bank:checking"}),
                  ""):
        with pytest.raises(SuggestError) as exc:
            suggest_category("X", CANDS, client=FakeClient(reply))
        assert exc.value.code == "ai-invalid-output"

def test_new_category_only_when_allowed_and_flagged():
    reply = json.dumps({"category": "expenses:pets:vet",
                        "confidence": 0.6})
    with pytest.raises(SuggestError):
        suggest_category("VET CLINIC", CANDS, client=FakeClient(reply))
    s = suggest_category("VET CLINIC", CANDS, client=FakeClient(reply),
                         allow_new=True)
    assert s.is_new and "[new account]" in format_suggestion(s)
    # Even allow_new may not invent asset/equity accounts.
    with pytest.raises(SuggestError):
        parse_response(json.dumps({"category": "assets:cash"}), CANDS,
                       allow_new=True)

def test_bulk_common_one_call_and_each_dedupes_with_cache():
    fake = FakeClient()
    s = suggest_category(["WALMART #1", "KROGER #2", "COSTCO"],
                         CANDS, client=fake)
    assert s.suggestion == "expenses:food:grocery"
    assert len(fake.prompts) == 1  # one common-category call
    assert "best fits them all" in fake.prompts[0]
    cache = SuggestionCache()
    out = suggest_each(["WALMART", "walmart", "KROGER"], CANDS,
                       client=fake, cache=cache)
    assert [o.suggestion for o in out] == ["expenses:food:grocery"] * 3
    assert len(fake.prompts) == 3  # +2 distinct, duplicate was cached
    assert out[1].cached
    again = suggest_category("WALMART", CANDS, client=fake, cache=cache)
    assert again.cached and len(fake.prompts) == 3  # no repeat call

def test_bad_input_and_timeout_restored():
    with pytest.raises(SuggestError) as exc:
        suggest_category("  ", CANDS, client=FakeClient())
    assert exc.value.code == "bad-input"
    fake = FakeClient()
    suggest_category("WALMART", CANDS, client=fake, timeout=1)
    assert fake.timeout == 5  # caller's client left as found

def test_default_candidates_from_org(org):
    cands = default_candidates(ORG)
    assert "expenses:food:grocery" in cands
    assert "expenses:uncategorized" not in cands
    assert "assets:bank:checking" in cands  # full current list
    assert default_candidates(None)  # keyword-table fallback

# --- CLI: rules suggest (disjoint module) + shared categorize body ---

def test_rules_suggest_prints_proposal_writes_nothing(
        org, tmp_path, monkeypatch, capsys):
    import aledger.ai.suggest as suggest_mod
    monkeypatch.setattr(suggest_mod, "client_from_config",
                        lambda timeout=None, **kw: FakeClient())
    before = _journal(tmp_path).read_bytes()
    rules_dir = tmp_path / "organizations" / ORG / "rules"
    rules_before = {p.name: p.read_bytes() for p in rules_dir.glob("*")}
    assert rules_main(["suggest", "ZEBRA", "MART",
                       "--organization", ORG]) == 0
    out = capsys.readouterr().out
    assert "AI proposal: expenses:food:grocery (ai, confidence 0.82)" in out
    assert "if ZEBRA MART\n account2 expenses:food:grocery" in out
    assert "nothing written" in out and "not saved" in out
    assert _journal(tmp_path).read_bytes() == before
    assert {p.name: p.read_bytes() for p in rules_dir.glob("*")} \
        == rules_before  # never auto-applies, no learned rule saved

def test_rules_suggest_missing_model_is_coded(org, monkeypatch, capsys):
    import aledger.ai.suggest as suggest_mod
    monkeypatch.setattr(
        suggest_mod, "client_from_config",
        lambda timeout=None, **kw: FakeClient(exc=OllamaModelMissing("404")))
    assert rules_main(["suggest", "ZEBRA MART"]) == 1
    err = capsys.readouterr().err
    assert "ollama-model" in err and "ollama pull qwen4:latest" in err

def test_run_suggest_cli_json_applied_false(capsys):
    assert run_suggest_cli("WALMART", organization=ORG, candidates=CANDS,
                           json_out=True, client=FakeClient()) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["applied"] is False
    assert payload["suggestion"]["source"] == "ai"

# --- web route ---------------------------------------------------------

class FakeHandler:
    """The handler_base surface handle_ai duck-types."""
    command = "POST"
    verbose = True

    def __init__(self, data, role="viewer", token_ok=True):
        self._data, self.role, self._token_ok = data, role, token_ok
        self.headers = {"X-User": "sam"}
        self.sent = None

    def _check_token(self):
        if not self._token_ok:
            self._json(401, {"error": "unauthorized"})
            return False
        return True

    def _read_json(self):
        return self._data, None

    def _require(self, user, organization, action):
        assert action == "read"  # viewer-allowed, never write
        if self.role is None:
            raise PermissionError("no access")

    def _json(self, code, obj):
        self.sent = (code, obj)

def _org_from(qs, headers, fields=None):
    return (fields or {}).get("organization") or ORG


def _post(data, fake=None, **kw):
    handler = FakeHandler(data, **kw)
    parsed = urlparse("/api/ai/suggest")
    assert handle_ai(handler, parsed, _org_from,
                     client_factory=lambda: fake or FakeClient())
    return handler.sent


def test_web_viewer_allowed_never_applies(org, tmp_path):
    before = _journal(tmp_path).read_bytes()
    code, payload = _post({"description": "WALMART #4521",
                           "candidates": CANDS})
    assert code == 200 and payload["applied"] is False
    assert payload["suggestion"]["suggestion"] == "expenses:food:grocery"
    assert _journal(tmp_path).read_bytes() == before


def test_web_bulk_common_and_per_item(org):
    fake = FakeClient()
    code, payload = _post({"descriptions": ["WALMART", "KROGER"],
                           "candidates": CANDS}, fake)
    assert code == 200 and "suggestion" in payload
    assert len(fake.prompts) == 1
    code, payload = _post({"descriptions": ["WALMART", "WALMART"],
                           "candidates": CANDS, "per_item": True}, fake)
    assert code == 200 and len(payload["suggestions"]) == 2
    assert payload["suggestions"][1]["cached"]  # session cache


def test_web_auth_acl_validation_and_method(org):
    assert _post({"description": "X"}, token_ok=False)[0] == 401
    assert _post({"description": "X"}, role=None)[0] == 403
    assert _post({"description": "X", "amount": "12.00"})[0] == 400
    assert _post({"description": "X", "descriptions": ["Y"]})[0] == 400
    assert _post({})[0] == 400
    handler = FakeHandler({"description": "X"})
    handler.command = "GET"
    assert handle_ai(handler, urlparse("/api/ai/suggest"), _org_from)
    assert handler.sent[0] == 405
    assert not handle_ai(handler, urlparse("/api/other"), _org_from)


def test_web_ollama_errors_coded_and_counts_only_log(org, capsys):
    code, payload = _post(
        {"description": "SECRET MERCHANT", "candidates": CANDS},
        FakeClient(exc=OllamaUnreachable("down")))
    assert code == 503 and payload["code"] == "ollama-unreachable"
    code, payload = _post(
        {"description": "SECRET MERCHANT", "candidates": CANDS},
        FakeClient(exc=OllamaModelMissing("404")))
    assert code == 503 and payload["code"] == "ollama-model-missing"
    assert "ollama pull" in payload["hint"]
    err = capsys.readouterr().err
    assert "descriptions=1" in err and "SECRET MERCHANT" not in err

# --- TUI classify helpers (curses screen stays a thin wrapper) -------

def test_tui_help_and_proposal_line():
    assert "i AI proposal" in classify.HELP
    assert "Esc reject" in classify.AI_HELP
    s = suggest_category("WALMART", CANDS, client=FakeClient())
    line = classify.ai_proposal_line(s)
    assert line.startswith("AI proposal: expenses:food:grocery (ai,")


def test_tui_request_uses_cache_and_surfaces_code(org):
    cache, fake = SuggestionCache(), FakeClient()
    s = classify.request_ai_suggestion("WALMART", ORG, cache,
                                       client=fake, candidates=CANDS)
    assert s.suggestion == "expenses:food:grocery"
    classify.request_ai_suggestion("WALMART", ORG, cache,
                                   client=fake, candidates=CANDS)
    assert len(fake.prompts) == 1  # cached, no repeat call
    with pytest.raises(SuggestError) as exc:
        classify.request_ai_suggestion(
            "OTHER", ORG, SuggestionCache(),
            client=FakeClient(exc=OllamaUnreachable("down")),
            candidates=CANDS)
    assert exc.value.code == "ollama-unreachable"
