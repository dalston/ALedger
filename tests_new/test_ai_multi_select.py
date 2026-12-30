"""test_ai_multi_select — Ask AI with multiple selected
entries: each entry determined INDIVIDUALLY (David Dec 29),
never one account forced on all. Per-entry thresholds,
proposals, splits, partial/fatal failure, cancel-before-
commit, session cache, one Undo, cancellable job progress,
and the Assign/tray/bulk/rules/import wiring contracts."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from aledger.ai import OllamaError, OllamaUnreachable
from aledger.ai.suggest import SuggestionCache
from aledger.core.paths import ensure_organization, journal_file
from aledger.entry import logic
from aledger.journal import parse_file
from aledger.services.ai_assign import ai_auto_assign
from aledger.web.ai_assign_jobs import (cancel_job, clear_jobs,
                                        job_status, start_job)

ORG = "organization-1"
ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
JOURNAL = """\
2026-01-03 MYSTERY SHOP
    assets:bank:checking  $-42.00
    expenses:uncategorized  $42.00

2026-01-04 NETFLIX.COM
    assets:bank:checking  $-15.00
    expenses:uncategorized  $15.00

2026-01-05 UNKNOWN MERCHANT
    assets:bank:checking  $-9.00
    expenses:uncategorized  $9.00

2026-01-06 SPLIT STORE
    assets:bank:checking  $-30.00
    expenses:food:grocery  $10.00
    expenses:household  $20.00

2026-01-07 CORNER BAKERY
    assets:bank:checking  $-12.00
    expenses:uncategorized  $12.00

2026-01-08 SEED SUBSCRIPTION
    assets:bank:checking  $-1.00
    expenses:subscriptions  $1.00
"""


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    clear_jobs()
    return tmp_path


class PerEntry:
    """Fake Ollama: answer depends on the ONE description in
    the prompt, so a conflated batch prompt cannot pass."""
    model = "qwen4:latest"
    timeout = 5
    endpoint = "http://127.0.0.1:11434"
    ANSWERS = {
        "MYSTERY SHOP": ("expenses:food:grocery", 0.9),
        "NETFLIX.COM": ("expenses:subscriptions", 0.85),
        "UNKNOWN MERCHANT": ("expenses:household", 0.4),
        "CORNER BAKERY": ("expenses:food:bakery", 0.85),
    }

    def __init__(self, fail=(), fatal=False):
        self.prompts = []
        self.fail = fail
        self.fatal = fatal

    def chat(self, prompt):
        self.prompts.append(prompt)
        if self.fatal:
            raise OllamaUnreachable("down")
        for desc, (account, conf) in self.ANSWERS.items():
            if desc in prompt:
                if desc in self.fail:
                    raise OllamaError("boom")
                return json.dumps({"account": account,
                                   "confidence": conf,
                                   "rationale": "fits"})
        raise OllamaError("unexpected prompt")


def _accounts(index):
    txn = parse_file(journal_file(ORG))[index - 1]
    return [p.account for p in txn.postings]


def test_each_selected_entry_determined_individually(org):
    fake = PerEntry()
    seen = []
    result = ai_auto_assign(
        ORG, [1, 2, 3, 4, 5], client=fake,
        progress=lambda d, t, i: seen.append((d, t)))
    # Differing accounts per entry — never one forced account.
    assert "expenses:food:grocery" in _accounts(1)
    assert "expenses:subscriptions" in _accounts(2)
    # Below threshold: proposal only, entry unchanged.
    assert "expenses:uncategorized" in _accounts(3)
    # Split skipped individually; new account at >=80% applied.
    assert "expenses:food:bakery" in _accounts(5)
    assert result["summary"] == {
        "requested": 5, "assigned": 3, "below_threshold": 1,
        "proposals": 1, "new_accounts": 1, "skipped": 1,
        "errors": 0}
    assert result["proposals"][0]["index"] == 3
    assert result["skipped"][0]["reason"] == "split transaction"
    # One prompt per non-split entry, each carrying ONLY its
    # own description (no conflated batch prompt).
    assert len(fake.prompts) == 4
    for prompt in fake.prompts:
        named = [d for d in PerEntry.ANSWERS if d in prompt]
        assert len(named) == 1
    assert seen[-1] == (5, 5)
    # One Undo restores the whole batch; redo reapplies it.
    logic.undo_last(ORG)
    assert "expenses:uncategorized" in _accounts(1)
    assert "expenses:uncategorized" in _accounts(2)
    assert "expenses:uncategorized" in _accounts(5)
    logic.redo_last(ORG)
    assert "expenses:food:grocery" in _accounts(1)


def test_partial_failure_keeps_other_entries(org):
    fake = PerEntry(fail=("NETFLIX.COM",))
    result = ai_auto_assign(ORG, [1, 2, 5], client=fake)
    assert "expenses:food:grocery" in _accounts(1)
    assert "expenses:uncategorized" in _accounts(2)
    assert "expenses:food:bakery" in _accounts(5)
    assert result["summary"]["errors"] == 1
    assert result["errors"][0]["index"] == 2


def test_fatal_ollama_stops_remaining_entries(org):
    fake = PerEntry(fatal=True)
    result = ai_auto_assign(ORG, [1, 2, 3], client=fake)
    assert result["changed_indexes"] == []
    assert result["summary"]["errors"] == 3
    assert len(fake.prompts) == 1  # no repeated dead calls
    assert "expenses:uncategorized" in _accounts(1)


def test_cancel_before_commit_writes_nothing(org):
    before = journal_file(ORG).read_bytes()
    state = {"cancel": False}

    def progress(done, total, index):
        if done >= 1:
            state["cancel"] = True

    result = ai_auto_assign(
        ORG, [1, 2, 5], client=PerEntry(), progress=progress,
        cancelled=lambda: state["cancel"])
    assert result["cancelled"] is True
    assert result["changed_indexes"] == []
    assert journal_file(ORG).read_bytes() == before


def test_session_cache_per_entry(org):
    fake = PerEntry()
    cache = SuggestionCache()
    ai_auto_assign(ORG, [1], client=fake, cache=cache)
    ai_auto_assign(ORG, [1], client=fake, cache=cache)
    assert len(fake.prompts) == 1


def test_job_progress_done_and_cancel(org):
    view = start_job(ORG, "local", [1, 2], client=PerEntry())
    deadline = time.time() + 5
    while time.time() < deadline:
        view = job_status(view["job_id"], ORG, "local")
        if view["status"] == "done":
            break
        time.sleep(0.02)
    assert view["status"] == "done"
    assert view["completed"] == view["total"] == 2
    assert view["result"]["summary"]["assigned"] == 2
    # Bound to org+user: another user cannot poll it.
    assert job_status(view["job_id"], ORG, "mallory") is None

    gate = threading.Event()

    class Blocking(PerEntry):
        def chat(self, prompt):
            gate.wait(5)
            return super().chat(prompt)

    before = journal_file(ORG).read_bytes()
    view = start_job(ORG, "local", [3, 5], client=Blocking())
    time.sleep(0.1)
    cancelled = cancel_job(view["job_id"], ORG, "local")
    assert cancelled["status"] == "cancelling"
    gate.set()
    deadline = time.time() + 5
    while time.time() < deadline:
        view = job_status(view["job_id"], ORG, "local")
        if view["status"] == "cancelled":
            break
        time.sleep(0.02)
    assert view["status"] == "cancelled"
    assert journal_file(ORG).read_bytes() == before


def _static(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_wiring_contracts():
    runner = _static("ai-assign.js")
    assert "/api/ai/auto-assign/jobs/" in runner
    assert "async: true" in runner
    assert '"Cancel"' in runner
    assert "individually" in runner
    assign = _static("assign.js")
    # Assign Ask AI/Shift+I acts on the selection, not only
    # the current queue entry.
    assert "var indexes = selectedIndexes();" in assign
    assert "hlAiAssign.run(indexes" in assign
    assert "Ask AI \" + nsel + \" selected" in assign
    bulk = _static("bulk-edit.js")
    assert "per_item: true" in bulk
    assert "hlAiAssign.run(indexes" in bulk
    tray = _static("txn-actions.js")
    assert "selected.indexOf(mine)" in tray
    assert "hlAiAssign.run(indexes)" in tray
    rules = _static("rules.js")
    assert "per_item: !!multi" in rules
    assert "Use all individually" in rules
    imp = _static("import.js") + _static("import-ai.js")
    assert "aiAllIncluded" in imp
    assert "Asking AI individually" in imp
    shell = (ROOT / "lib/aledger/web/shell.py").read_text()
    assert "/static/ai-assign.js" in shell
    routes = (ROOT / "lib/aledger/web/static_routes.py") \
        .read_text()
    assert '"/static/ai-assign.js"' in routes
    status = _static("status-bar.js")
    assert "data-status-key" in status  # live progress reuse
