"""ai_surface — chat/expert/anomaly/similar. Fake Ollama, no network.

Synthetic journal only. The fake client records prompts so tests can
pin the privacy invariant: aggregates go to the model, raw
descriptions/merchants never do.
"""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from aledger.ai import OllamaModelMissing, OllamaUnreachable
from aledger.ai_surface import anomaly, chat, cli, embeddings, expert
from aledger.ai_surface.anomaly import detect_anomalies
from aledger.ai_surface.chat import build_context
from aledger.ai_surface.expert import run_expert
from aledger.core.errors import AledgerError
from aledger.journal import parse_journal

# (date, description, expense account, amount)
SPEND = [
    ("2026-01-03", "WALMART SUPERCENTER #4521", "expenses:food:grocery", "98.00"),
    ("2026-01-09", "WALMART SUPERCENTER #4521", "expenses:food:grocery", "102.00"),
    ("2026-01-20", "KROGER #88", "expenses:food:grocery", "95.00"),
    ("2026-01-27", "WALMART SUPERCENTER #4521", "expenses:food:grocery", "110.00"),
    ("2026-02-10", "KROGER #88", "expenses:food:grocery", "105.00"),
    ("2026-02-15", "WALMART SUPERCENTER #4521", "expenses:food:grocery", "99.00"),
    ("2026-03-01", "KROGER #88", "expenses:food:grocery", "101.00"),
    ("2026-03-20", "WALMART SUPERCENTER #4521", "expenses:food:grocery", "900.00"),
    ("2026-01-05", "NETFLIX.COM", "expenses:subscriptions:streaming", "15.49"),
    ("2026-02-05", "NETFLIX.COM", "expenses:subscriptions:streaming", "15.49"),
    ("2026-03-05", "NETFLIX.COM", "expenses:subscriptions:streaming", "15.49"),
    ("2026-04-05", "NETFLIX.COM", "expenses:subscriptions:streaming", "15.49"),
    ("2026-01-12", "SPOTIFY USA", "expenses:subscriptions:music", "11.99"),
    ("2026-02-12", "SPOTIFY USA", "expenses:subscriptions:music", "11.99"),
    ("2026-03-12", "SPOTIFY USA", "expenses:subscriptions:music", "11.99"),
    ("2026-03-10", "COFFEE SHOP", "expenses:food:dining", "6.50"),
    ("2026-03-11", "COFFEE SHOP", "expenses:food:dining", "6.50"),
    ("2026-02-20", "BEST BUY #123", "expenses:shopping:electronics", "1299.00"),
    ("2026-01-01", "LANDLORD LLC", "expenses:housing:rent", "1450.00"),
    ("2026-02-01", "LANDLORD LLC", "expenses:housing:rent", "1450.00"),
    ("2026-03-01", "LANDLORD LLC", "expenses:housing:rent", "1450.00"),
]
INCOME = [("2026-01-15", "4000.00"), ("2026-02-15", "4000.00"),
          ("2026-03-15", "4000.00"), ("2026-04-15", "4000.00")]


def journal_text() -> str:
    blocks = []
    for date, desc, account, amount in SPEND:
        blocks.append(f"{date} {desc}\n"
                      f"    assets:bank:checking  $-{amount}\n"
                      f"    {account}  ${amount}")
    for date, amount in INCOME:
        blocks.append(f"{date} EMPLOYER PAYROLL\n"
                      f"    assets:bank:checking  ${amount}\n"
                      f"    income:salary  $-{amount}")
    return "\n\n".join(blocks) + "\n"


@pytest.fixture()
def journal_file(tmp_path):
    path = tmp_path / "main.journal"
    path.write_text(journal_text(), encoding="utf-8")
    return str(path)


@pytest.fixture()
def txns():
    return parse_journal(journal_text())


class FakeClient:
    """Records prompts; optionally raises a typed Ollama error."""
    model = "qwen4:latest"

    def __init__(self, answer="Groceries are your top category.",
                 error=None):
        self.answer, self.error, self.prompts = answer, error, []

    def chat(self, prompt, model=None):
        self.prompts.append(prompt)
        if self.error is not None:
            raise self.error
        return self.answer


# -- context / privacy -------------------------------------------------

def test_context_is_aggregates_only(txns):
    context = build_context(txns)
    assert "expenses:food: 1623.00 USD" in context  # grocery + dining
    assert "2026-01 USD: income 4000.00" in context
    for raw in ("WALMART", "NETFLIX", "KROGER", "COFFEE", "BEST BUY",
                "expenses:food:grocery"):
        assert raw not in context


def test_ask_sends_aggregates_not_descriptions(journal_file, capsys):
    fake = FakeClient()
    rc = chat.main(["--journal", journal_file, "--ask", "top category?"],
                   client=fake)
    assert rc == 0
    assert "Groceries" in capsys.readouterr().out
    assert "Aggregate journal data" in fake.prompts[0]
    assert "WALMART" not in fake.prompts[0]


def test_ask_no_context_and_json(journal_file, capsys):
    fake = FakeClient(answer="42")
    rc = chat.main(["--journal", journal_file, "--no-context",
                    "--ask", "meaning?", "--json"], client=fake)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"model": "qwen4:latest", "question": "meaning?",
                       "answer": "42", "context": False,
                       "ai_used": None, "ai_events": []}
    assert "Aggregate" not in fake.prompts[0]


def test_chat_without_journal_proceeds_context_free(tmp_path, capsys):
    fake = FakeClient(answer="hello")
    rc = chat.main(["--journal", str(tmp_path / "missing.journal"),
                    "--ask", "hi"], client=fake)
    assert rc == 0
    assert "no journal" in capsys.readouterr().err
    assert "Aggregate" not in fake.prompts[0]


# -- Ollama error paths --------------------------------------------------

def test_unreachable_is_coded_with_hint(journal_file, capsys):
    fake = FakeClient(error=OllamaUnreachable("refused"))
    rc = chat.main(["--journal", journal_file, "--ask", "hi"],
                   client=fake)
    assert rc == 1
    err = capsys.readouterr().err
    assert "aledger: ollama:" in err and "ollama serve" in err
    assert "Traceback" not in err


def test_unreachable_json_error_on_stderr(journal_file, capsys):
    fake = FakeClient(error=OllamaUnreachable("refused"))
    rc = chat.main(["--journal", journal_file, "--ask", "hi", "--json"],
                   client=fake)
    assert rc == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["error"] == "ollama"
    assert payload["model"] == "qwen4:latest"


def test_missing_model_hint_names_pull_and_fallback(journal_file, capsys):
    fake = FakeClient(error=OllamaModelMissing("404", status=404))
    rc = chat.main(["--journal", journal_file, "--ask", "hi"],
                   client=fake)
    assert rc == 1
    err = capsys.readouterr().err
    assert "aledger: ollama-model:" in err
    assert "ollama pull qwen4:latest" in err
    assert "ollama pull qwen2.5:3b" in err


def test_default_client_uses_config_defaults(journal_file, tmp_path,
                                             monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path / "data"))
    # Assert the built-in default endpoint, not conftest's
    # closed-port hermetic override.
    monkeypatch.delenv("ALEDGER_OLLAMA_HOST", raising=False)
    made = {}

    class RecordingClient(FakeClient):
        def __init__(self, endpoint, model, timeout):
            super().__init__(answer="ok")
            made.update(endpoint=endpoint, model=model, timeout=timeout)

    monkeypatch.setattr(
        "aledger.services.ai_failover.OllamaClient",
        RecordingClient)
    assert chat.main(["--journal", journal_file, "--ask", "hi"]) == 0
    assert made == {"endpoint": "http://127.0.0.1:11434",
                    "model": "qwen4:latest", "timeout": 120}


def test_make_client_disabled_and_non_loopback_warning(capsys):
    with pytest.raises(AledgerError) as exc:
        chat.make_client(config={"ollama": {"enabled": False}})
    assert exc.value.code == "ollama"
    chat.make_client(endpoint="http://example.com:11434",
                     config={"ollama": {}})
    assert "not loopback" in capsys.readouterr().err


# -- REPL ----------------------------------------------------------------

def _scripted(lines):
    it = iter(lines)
    return lambda prompt="": next(it)


def test_repl_help_context_quit(journal_file, capsys):
    fake = FakeClient(answer="answer!")
    rc = chat.main(["--journal", journal_file], client=fake,
                   input_fn=_scripted(
                       ["/help", "?", "top category?", "/context",
                        "/quit"]))
    assert rc == 0
    out = capsys.readouterr().out
    assert "/quit" in out and "answer!" in out
    assert "Expense totals by account group" in out  # /context echo
    assert len(fake.prompts) == 1


def test_repl_eof_and_unreachable(journal_file, capsys):
    def eof(prompt=""):
        raise EOFError
    assert chat.main(["--journal", journal_file], client=FakeClient(),
                     input_fn=eof) == 0
    fake = FakeClient(error=OllamaUnreachable("down"))
    rc = chat.main(["--journal", journal_file], client=fake,
                   input_fn=_scripted(["hi", "/quit"]))
    assert rc == 1
    assert "aledger: ollama:" in capsys.readouterr().err


# -- expert --------------------------------------------------------------

def test_expert_top_expenses(txns):
    result = run_expert("top-expenses", txns)
    top = result["rows"][0]
    assert top["account"] == "expenses:housing:rent"
    assert top["total"] == "4350.00" and top["count"] == 3
    grocery = next(r for r in result["rows"]
                   if r["account"] == "expenses:food:grocery")
    assert grocery["total"] == "1610.00"
    assert result["largest_transactions"][0]["amount"] == "1450.00"


def test_expert_subscriptions(txns):
    result = run_expert("subscriptions", txns)
    by_merchant = {r["merchant"]: r for r in result["rows"]}
    assert by_merchant["NETFLIX COM"]["cadence"] == "monthly"
    assert by_merchant["NETFLIX COM"]["typical_amount"] == "15.49"
    assert by_merchant["NETFLIX COM"]["estimated_monthly"] == "15.49"
    assert "SPOTIFY USA" in by_merchant
    assert "WALMART SUPERCENTER" not in by_merchant
    assert Decimal(result["estimated_monthly_by_commodity"]["USD"]) > 0


def test_expert_cashflow_and_unusual(txns):
    rows = run_expert("cashflow", txns)["rows"]
    jan = next(r for r in rows if r["month"] == "2026-01")
    assert jan["income"] == "4000.00"
    for r in rows:
        assert Decimal(r["net"]) == Decimal(r["income"]) \
            - Decimal(r["expenses"])
    kinds = {r["kind"] for r in run_expert("unusual", txns)["rows"]}
    assert {"outlier", "duplicate", "new-merchant-large"} <= kinds


def test_expert_cli_list_unknown_and_json(journal_file, capsys):
    assert expert.main(["list"]) == 0
    assert "cashflow" in capsys.readouterr().out
    assert expert.main(["bogus", "--journal", journal_file]) == 2
    assert "unknown expert" in capsys.readouterr().err
    assert cli.main(["expert", "cashflow", "--journal", journal_file,
                     "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["expert"] == "cashflow" and payload["rows"]


def test_expert_no_journal_is_coded(tmp_path, capsys):
    rc = expert.main(["cashflow", "--journal",
                      str(tmp_path / "missing.journal")])
    assert rc == 1
    assert "aledger: no-journal:" in capsys.readouterr().err


def test_organization_journal_resolution(tmp_path, monkeypatch, capsys):
    journal = (tmp_path / "organizations" / "organization-1"
               / "journal" / "main.journal")
    journal.parent.mkdir(parents=True)
    journal.write_text(journal_text(), encoding="utf-8")
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert expert.main(["top-expenses", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["organization"] \
        == "organization-1"


# -- anomaly -------------------------------------------------------------

def test_anomaly_detectors(txns):
    found = detect_anomalies(txns)
    by_kind = {}
    for a in found:
        by_kind.setdefault(a.kind, []).append(a)
    assert by_kind["outlier"][0].amount == Decimal("900.00")
    assert by_kind["duplicate"][0].date.isoformat() == "2026-03-11"
    merchants = {a.description for a in by_kind["new-merchant-large"]}
    assert "BEST BUY #123" in merchants
    assert "round-number" not in by_kind  # opt-in only


def test_anomaly_round_numbers_opt_in():
    txns = parse_journal(
        "2026-01-01 TAX PAYMENT\n"
        "    assets:bank:checking  $-1000.00\n"
        "    expenses:tax:federal  $1000.00\n")
    assert not [a for a in detect_anomalies(txns)
                if a.kind == "round-number"]
    assert [a for a in detect_anomalies(txns, include_round=True)
            if a.kind == "round-number"]


def test_anomaly_cli_json_strict_and_severity(journal_file, capsys):
    assert anomaly.main(["--journal", journal_file, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == len(payload["anomalies"]) > 0
    # duplicate is high severity: --strict flips the exit code
    assert anomaly.main(["--journal", journal_file, "--strict"]) == 1
    capsys.readouterr()
    assert anomaly.main(["--journal", journal_file, "--json",
                         "--min-severity", "high"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert all(a["severity"] == "high" for a in payload["anomalies"])


# -- embeddings (optional, off by default) --------------------------------

def test_embeddings_off_by_default(journal_file, capsys):
    rc = embeddings.main(["NETFLIX", "--journal", journal_file])
    assert rc == 2
    err = capsys.readouterr().err
    assert "embeddings are off by default" in err
    assert "--embeddings" in err
    assert embeddings.embeddings_enabled(False, {}) is False
    assert embeddings.embeddings_enabled(True, {}) is True
    assert embeddings.embeddings_enabled(
        False, {"ai": {"embeddings": True}}) is True


def test_similar_suggests_category(journal_file, capsys):
    rc = cli.main(["similar", "NETFLIX.COM", "--embeddings",
                   "--journal", journal_file, "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["suggestions"][0]["account"] \
        == "expenses:subscriptions:streaming"
    assert payload["suggestions"][0]["score"] > 0


def test_tfidf_index_ranking():
    index = embeddings.TfidfIndex()
    index.fit(["NETFLIX.COM", "WALMART SUPERCENTER", "NETFLIX STREAMING"])
    hits = index.query("netflix", k=2)
    assert {idx for idx, _score in hits} == {0, 2}
    assert index.query("zzzqqq") == []


# -- dispatch --------------------------------------------------------------

def test_cli_dispatch_help_unknown_and_ask(journal_file, capsys):
    assert cli.main(["--help"]) == 0
    assert "expert" in capsys.readouterr().out
    assert cli.main(["bogus"]) == 2
    assert "unknown ai subcommand" in capsys.readouterr().err
    fake = FakeClient(answer="bare words ok")
    rc = cli.main(["ask", "what", "is", "top?", "--journal",
                   journal_file], client=fake)
    assert rc == 0
    assert "bare words ok" in capsys.readouterr().out
    assert "what is top?" in fake.prompts[0]
