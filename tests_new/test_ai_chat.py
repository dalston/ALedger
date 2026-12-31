"""test_ai_chat — services.ai_chat + POST /api/agent + tui.chat.

Fake Ollama only, no network. Pins: aggregate-only context (no
descriptions/leaf accounts in the prompt), proposals parsed and
never applied (journal bytes unchanged), coded errors distinct,
history capped/validated, digit runs scrubbed.
"""
from __future__ import annotations

import io
import json

import pytest

from aledger.ai import (OllamaClient, OllamaError, OllamaModelMissing,
                        OllamaUnreachable)
from aledger.core.paths import ensure_organization, journal_file
from aledger.journal import parse_journal
from aledger.services.ai_chat import (ChatError, build_context, chat,
                                     parse_proposals, scrub_text,
                                     validate_history)
from aledger.tui import chat as tui_chat
from aledger.web import parity_routes

ORG = "organization-1"
JOURNAL = """\
2026-01-03 WALMART SUPERCENTER #4521
    assets:bank:checking  $-100.00
    expenses:food:grocery  $100.00

2026-01-04 MYSTERY SHOP
    assets:bank:checking  $-25.00
    expenses:uncategorized  $25.00

2026-01-15 EMPLOYER PAYROLL
    assets:bank:checking  $2,000.00
    income:salary  $-2,000.00
"""
PROPOSAL_ANSWER = (
    "Groceries dominate.\n\n```aledger-proposals\n"
    '[{"type": "assign", "account": "expenses:food:grocery",'
    ' "description_contains": "market 123456789",'
    ' "rationale": "food shop"},'
    ' {"type": "rule", "account": "expenses:food:grocery",'
    ' "pattern": "MARKET"},'
    ' {"type": "delete", "account": "expenses:food"},'
    ' {"type": "assign", "account": "not an account!!"},'
    ' {"type": "assign", "account": "expenses:uncategorized"}]'
    "\n```")


@pytest.fixture()
def txns():
    return parse_journal(JOURNAL)


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    return tmp_path


class FakeMessagesClient:
    model = "qwen4:latest"

    def __init__(self, answer="ok", error=None):
        self.answer, self.error, self.calls = answer, error, []

    def chat_messages(self, messages, model=None):
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        return self.answer


class FakePromptClient:
    """Single-prompt client (no chat_messages) still works."""
    model = "qwen4:latest"

    def __init__(self):
        self.prompts = []

    def chat(self, prompt, model=None):
        self.prompts.append(prompt)
        return "prompt answer"


# -- context / privacy --------------------------------------------------

def test_context_aggregate_only(txns):
    ctx = build_context(txns, ORG)
    assert ctx["txn_count"] == 3
    assert ctx["uncategorized_count"] == 1
    assert ctx["balances"] == [{"commodity": "USD",
                                "amount": "1875.00"}]
    period = ctx["period"]["per_commodity"][0]
    assert period == {"commodity": "USD", "income": "2000.00",
                      "expense": "125.00", "net": "1875.00"}
    assert ctx["top_expense_groups"][0]["group"] == "expenses:food"
    for raw in ("WALMART", "MYSTERY", "PAYROLL",
                "expenses:food:grocery", "assets:bank:checking",
                ORG):
        assert raw not in ctx["text"]


def test_chat_sends_aggregates_not_descriptions(txns):
    fake = FakeMessagesClient()
    result = chat("top category? card 4111 1111 1111 1111",
                  txns=txns, client=fake, org=ORG)
    assert result["answer"] == "ok" and result["applied"] is False
    sent = json.dumps(fake.calls[0])
    assert "Aggregate journal data" in sent
    assert "WALMART" not in sent and "4111" not in sent
    assert "[redacted]" in sent


def test_scrub_text():
    assert scrub_text("a 12345 b") == "a 12345 b"  # short runs kept
    assert "123456" not in scrub_text("acct 123456789")
    assert "4111" not in scrub_text("4111-1111-1111-1111")


def test_single_prompt_client_fallback(txns):
    fake = FakePromptClient()
    assert chat("hi", txns=txns, client=fake)["answer"] == \
        "prompt answer"
    assert "WALMART" not in fake.prompts[0]


# -- proposals ------------------------------------------------------------

def test_proposals_parsed_validated_never_applied(org, txns):
    before = journal_file(ORG).read_bytes()
    fake = FakeMessagesClient(answer=PROPOSAL_ANSWER)
    result = chat("suggest?", txns=txns, client=fake)
    assert result["answer"] == "Groceries dominate."
    assert "aledger-proposals" not in result["answer"]
    assert [p["type"] for p in result["proposals"]] == \
        ["assign", "rule"]  # invalid entries dropped
    assert "123456789" not in json.dumps(result["proposals"])
    assert result["applied"] is False
    assert journal_file(ORG).read_bytes() == before


def test_parse_proposals_bad_json_strips_fence():
    answer, proposals = parse_proposals(
        "hi\n```aledger-proposals\nnot json\n```\nbye")
    assert proposals == [] and "not json" not in answer
    assert "hi" in answer and "bye" in answer


# -- history ----------------------------------------------------------------

def test_history_capped_last_six_pairs(txns):
    history = [(f"q{i}", f"a{i}") for i in range(10)]
    fake = FakeMessagesClient()
    chat("now?", history=history, txns=txns, client=fake)
    messages = fake.calls[0]
    assert len(messages) == 1 + 12 + 1  # system + 6 pairs + user
    assert messages[1] == {"role": "user", "content": "q4"}


def test_history_roles_validated():
    with pytest.raises(ChatError) as exc:
        validate_history([{"role": "system", "content": "x"}])
    assert exc.value.code == "bad-input"
    with pytest.raises(ChatError):
        validate_history([{"role": "user", "content": 3}])
    with pytest.raises(ChatError):
        validate_history("nope")
    assert validate_history(None) == []


def test_bad_question():
    with pytest.raises(ChatError) as exc:
        chat("  ", client=FakeMessagesClient())
    assert exc.value.code == "bad-input"


# -- coded errors -------------------------------------------------------------

@pytest.mark.parametrize("error,code", [
    (OllamaUnreachable("down"), "ollama-unreachable"),
    (OllamaModelMissing("nope"), "ollama-model-missing"),
    (OllamaError("boom"), "ollama-error"),
    (RuntimeError("secret internals"), "ollama-error"),
])
def test_error_mapping(txns, error, code):
    fake = FakeMessagesClient(error=error)
    with pytest.raises(ChatError) as exc:
        chat("hi", txns=txns, client=fake)
    assert exc.value.code == code
    assert "secret internals" not in exc.value.message


def test_model_missing_hint_names_pull_and_fallback(txns):
    fake = FakeMessagesClient(error=OllamaModelMissing("nope"))
    with pytest.raises(ChatError) as exc:
        chat("hi", txns=txns, client=fake)
    assert "ollama pull qwen4:latest" in exc.value.hint
    assert "qwen2.5:3b" in exc.value.hint


def test_disabled_config(txns):
    with pytest.raises(ChatError) as exc:
        chat("hi", txns=txns,
             config={"ollama": {"enabled": False}})
    assert exc.value.code == "ollama-disabled"
    # Explicit disabled wins even over an injected client.
    with pytest.raises(ChatError):
        chat("hi", txns=txns, client=FakeMessagesClient(),
             config={"ollama": {"enabled": False}})


# -- OllamaClient.chat_messages ----------------------------------------------

class _Resp:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_client_chat_messages_and_malformed(monkeypatch):
    client = OllamaClient()
    monkeypatch.setattr(
        "aledger.ai.urllib.request.urlopen",
        lambda req, timeout=None: _Resp(
            b'{"message": {"content": "hello"}}'))
    assert client.chat_messages(
        [{"role": "user", "content": "hi"}]) == "hello"
    assert client.chat("hi") == "hello"  # compat path
    for body in (b"not json", b'{"message": {}}', b"[1,2]"):
        monkeypatch.setattr(
            "aledger.ai.urllib.request.urlopen",
            lambda req, timeout=None, b=body: _Resp(b))
        with pytest.raises(OllamaError):
            client.chat_messages([{"role": "user", "content": "hi"}])
    with pytest.raises(OllamaError):
        client.chat_messages([{"role": "root", "content": "hi"}])


# -- POST /api/agent ------------------------------------------------------------

class FakeHandler:
    def __init__(self, role="read"):
        self.role, self.sent = role, None

    def _require(self, user, organization, needed):
        if self.role != needed and self.role != "write":
            raise PermissionError("read access required")

    def _json(self, status, payload):
        self.sent = (status, payload)

    def _error_response(self, exc):  # pragma: no cover
        self.sent = (500, {"error": "internal"})


def test_agent_success_shape(org, monkeypatch):
    import aledger.services.ai_chat as ai_chat
    monkeypatch.setattr(
        ai_chat, "chat",
        lambda q, history=None, txns=None, org=None, cancelled=None: {
            "answer": "a", "proposals": [{"type": "assign",
             "account": "expenses:food:grocery"}],
            "context_summary": {}, "applied": False})
    handler = FakeHandler()
    parity_routes._agent(handler, "u", ORG,
                         {"question": "hi", "history": []})
    status, payload = handler.sent
    assert status == 200
    assert payload == {"organization": ORG, "answer": "a",
                       "proposals": [{"type": "assign",
                        "account": "expenses:food:grocery"}],
                       "ai_used": None, "ai_events": [],
                       "applied": False}


@pytest.mark.parametrize("code,status", [
    ("bad-input", 400), ("ollama-unreachable", 503),
    ("ollama-model-missing", 503), ("ollama-disabled", 503),
    ("ollama-error", 502)])
def test_agent_coded_errors(org, monkeypatch, code, status):
    import aledger.services.ai_chat as ai_chat

    def boom(*a, **k):
        raise ChatError(code, "msg", "hint")

    monkeypatch.setattr(ai_chat, "chat", boom)
    handler = FakeHandler()
    parity_routes._agent(handler, "u", ORG, {"question": "hi"})
    got, payload = handler.sent
    assert got == status
    assert payload["code"] == code and payload["applied"] is False
    assert payload["hint"] == "hint"


def test_agent_unknown_field_and_acl(org):
    handler = FakeHandler()
    parity_routes._agent(handler, "u", ORG,
                         {"question": "hi", "apply": True})
    assert handler.sent[0] == 400
    assert handler.sent[1]["code"] == "bad-input"
    viewer = FakeHandler(role="none")
    parity_routes._agent(viewer, "u", ORG, {"question": "hi"})
    assert viewer.sent[0] == 403


# -- tui.chat logic --------------------------------------------------------------

def test_tui_chat_logic():
    lines = tui_chat.format_proposals(
        [{"type": "assign", "account": "expenses:food:grocery",
          "description_contains": "market", "rationale": "food"}])
    assert lines[0].startswith("Proposals (never auto-applied")
    assert "[1] assign -> expenses:food:grocery" in lines[1]
    assert tui_chat.format_proposals([]) == []
    assert tui_chat.handle_command("/clear") == "clear"
    assert tui_chat.handle_command("/context") == "context"
    assert tui_chat.handle_command("/quit") == "quit"
    assert tui_chat.handle_command("/bogus") == "unknown"
    assert tui_chat.handle_command("hello?") is None
    assert tui_chat.wrap_lines("a " * 30, 20)[0].endswith("a")


def test_tui_chat_non_tty_hint(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO())
    assert tui_chat.main([]) == 1
    err = capsys.readouterr().err
    assert "no-tty" in err and "aledger ai --ask" in err


def test_chat_dispatch_registered():
    from aledger.cli_dispatch import PASSTHROUGH
    assert PASSTHROUGH["chat"] == ("aledger.tui.chat", ())
    assert PASSTHROUGH["ai"][0] == "aledger.ai_surface.cli"
