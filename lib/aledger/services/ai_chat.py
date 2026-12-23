"""services.ai_chat — shared AI chat over journal aggregates.

For web POST /api/agent and `aledger chat` TUI (`aledger ai`
REPL keeps its single-prompt path). Sent to the model, exactly:
system prompt, question (card/long digit runs scrubbed), last 6
history pairs (user/assistant only, scrubbed), aggregate summary
(txn count, date range, uncategorized count, per-commodity
balance totals = assets+liabilities summed per commodity — an
aggregate, never per-account balances — last-12-months
income/expense/net per commodity, top two-level expense groups).
Never sent: descriptions, merchants, leaf accounts, per-account
balances, single-txn amounts, org id. Never summed across
commodities; aggregates go only to the configured Ollama
endpoint (loopback default). Proposals: optional fenced
```aledger-proposals JSON [{type: assign|rule, account,
description_contains?, pattern?, rationale?}] — parsed/validated
(invalid dropped, text scrubbed), returned as data ONLY; this
module writes nothing, applied is always False. Errors:
ChatError(code, message, hint): bad-input, ollama-unreachable,
ollama-model-missing, ollama-disabled (ollama.enabled: false),
ollama-error. Depends on: ai, core.accounts/config, rules.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from ..ai import (DEFAULT_ENDPOINT, DEFAULT_MODEL, FALLBACK_MODEL,
                  OllamaClient, OllamaError, OllamaModelMissing,
                  OllamaUnreachable)
from ..core.accounts import is_valid_account
from ..rules import DEFAULT_ACCOUNT

__all__ = ["ChatError", "build_context", "chat", "parse_proposals",
           "validate_history", "scrub_text", "SYSTEM_PROMPT", "MAX_HISTORY_PAIRS"]
MAX_HISTORY_PAIRS = 6
_MAX_QUESTION = _MAX_HISTORY_CHARS = 2000
_MAX_PROPOSALS, _TOP_GROUPS = 10, 10
# Card numbers (12+ digits, grouped) and 6+ digit runs never sent.
_CARD_RE = re.compile(r"\b(?:\d[ -]?){11,}\d\b")
_LONG_DIGITS_RE = re.compile(r"\b\d{6,}\b")
_FENCE_RE = re.compile(r"```aledger-proposals[ \t]*\n(.*?)```", re.DOTALL)
SYSTEM_PROMPT = """\
You are a local accounting assistant for a plaintext hledger \
journal. You see ONLY aggregates (counts, per-commodity totals, \
two-level expense groups) — no descriptions, merchants, or \
individual transactions. Answer concisely from the aggregates; \
if they cannot answer, say so instead of inventing transactions \
or merchants. You cannot change the journal; never claim you \
applied anything. To suggest a categorization or rule, append \
ONE fenced block (suggestions only, user confirms elsewhere):

```aledger-proposals
[{"type": "assign", "account": "expenses:food:grocery", \
"description_contains": "market", "rationale": "short reason"}, {"type": "rule", "account": "expenses:food:grocery", "pattern": "MARKET", "rationale": "short reason"}]
```"""

class ChatError(Exception):
    """Coded chat failure. `code` is stable; `hint` is the fix."""
    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

def scrub_text(text: str) -> str:
    """Replace card numbers and 6+ digit runs with [redacted]."""
    return _LONG_DIGITS_RE.sub(
        "[redacted]", _CARD_RE.sub("[redacted]", str(text or "")))

def _is_uncategorized(account: str) -> bool:
    name = (account or "").strip().lower()
    return name == "uncategorized" or name.endswith(":uncategorized")

def build_context(txns, org: str | None = None) -> dict:
    """Aggregate summary + rendered `text` (module doc). `org`
    accepted for symmetry, deliberately NOT sent. Amounts are
    Decimal as strings, per commodity."""
    txns = list(txns or [])
    summary: dict = {"txn_count": len(txns), "date_from": None,
                     "date_to": None, "uncategorized_count": 0,
                     "balances": [], "top_expense_groups": [],
                     "period": {"months": 12, "from": None,
                                "to": None, "per_commodity": []},
                     "text": "Journal is empty: no transactions."}
    if not txns:
        return summary
    first = min(t.date for t in txns)
    last = max(t.date for t in txns)
    cutoff = last - timedelta(days=364)  # last 12 months
    balances: dict[str, Decimal] = defaultdict(Decimal)
    period: dict[str, list] = defaultdict(lambda: [Decimal(0)] * 2)
    groups: dict[tuple[str, str], list] = defaultdict(lambda: [Decimal(0), 0])
    uncategorized = 0
    for txn in txns:
        if any(_is_uncategorized(p.account) for p in txn.postings):
            uncategorized += 1
        for p in txn.postings:
            eff = p.effective()
            if eff is None:
                continue
            root = p.account.split(":", 1)[0]
            if root in ("assets", "liabilities"):
                balances[eff.commodity] += eff.amount
            if txn.date < cutoff:
                continue
            if root == "income" and eff.amount < 0:
                period[eff.commodity][0] += -eff.amount
            elif root == "expenses" and eff.amount > 0:
                period[eff.commodity][1] += eff.amount
                group = ":".join(p.account.split(":")[:2])
                cell = groups[(group, eff.commodity)]
                cell[0] += eff.amount
                cell[1] += 1
    summary.update({
        "date_from": first.isoformat(), "date_to": last.isoformat(),
        "uncategorized_count": uncategorized,
        "balances": [{"commodity": c, "amount": str(balances[c])}
                     for c in sorted(balances)],
        "period": {"months": 12, "from": cutoff.isoformat(),
                   "to": last.isoformat(), "per_commodity": [
                       {"commodity": c, "income": str(v[0]),
                        "expense": str(v[1]),
                        "net": str(v[0] - v[1])}
                       for c, v in sorted(period.items())]},
        "top_expense_groups": [
            {"group": g, "commodity": c, "total": str(v[0]),
             "count": v[1]} for (g, c), v in sorted(
                groups.items(),
                key=lambda kv: (-kv[1][0], kv[0]))[:_TOP_GROUPS]]})
    lines = [f"Transactions: {len(txns)} ({first} to {last}); "
             f"uncategorized: {uncategorized}."]
    lines += [f"Balance total (all asset/liability accounts): "
              f"{r['amount']} {r['commodity']}"
              for r in summary["balances"]]
    lines += [f"Last 12 months {r['commodity']}: income "
              f"{r['income']}, expenses {r['expense']}, "
              f"net {r['net']}"
              for r in summary["period"]["per_commodity"]]
    if summary["top_expense_groups"]:
        lines.append("Top expense groups (last 12 months):")
        lines += [f"  {r['group']}: {r['total']} {r['commodity']} "
                  f"({r['count']} charges)"
                  for r in summary["top_expense_groups"]]
    summary["text"] = "\n".join(lines)
    return summary

def validate_history(history) -> list[dict]:
    """Normalise to [{role, content}], last 6 pairs. Dict entries
    {role: user|assistant, content} or (question, answer) pairs;
    anything else (incl. caller system role) is bad-input."""
    if history is None:
        return []
    if not isinstance(history, (list, tuple)):
        raise ChatError("bad-input", "history must be a list",
                        "send [{role, content}, ...] pairs")
    out: list[dict] = []
    for entry in history:
        if isinstance(entry, dict):
            role, content = entry.get("role"), entry.get("content")
            if role not in ("user", "assistant") or not isinstance(
                    content, str) or not content.strip():
                raise ChatError("bad-input", "history entries need "
                                "role user/assistant and non-empty "
                                "string content")
            pairs = [(role, content)]
        elif isinstance(entry, (list, tuple)) and len(entry) == 2 \
                and all(isinstance(x, str) and x.strip()
                        for x in entry):
            pairs = list(zip(("user", "assistant"), entry))
        else:
            raise ChatError("bad-input", "history entries must be "
                            "{role, content} or [question, answer]")
        out += [{"role": r, "content": scrub_text(
            c.strip()[:_MAX_HISTORY_CHARS])} for r, c in pairs]
    out = out[-2 * MAX_HISTORY_PAIRS:]
    while out and out[0]["role"] == "assistant":
        out.pop(0)  # a pair starts with the user
    return out

def parse_proposals(answer: str) -> tuple[str, list[dict]]:
    """(answer without fence, validated proposals). Invalid
    JSON/entries dropped; fence stripped either way."""
    proposals: list[dict] = []

    def _collect(match: re.Match) -> str:
        try:
            raw = json.loads(match.group(1))
        except ValueError:
            return ""
        if isinstance(raw, dict):
            raw = [raw]
        if isinstance(raw, list):
            for entry in raw:
                clean = _validate_proposal(entry)
                if clean and len(proposals) < _MAX_PROPOSALS:
                    proposals.append(clean)
        return ""

    return _FENCE_RE.sub(_collect, answer or "").strip(), proposals

def _validate_proposal(entry) -> dict | None:
    if not isinstance(entry, dict):
        return None
    kind, account = entry.get("type"), entry.get("account")
    if kind not in ("assign", "rule") or not isinstance(
            account, str) or ":" not in account.strip() \
            or not is_valid_account(account.strip()) \
            or account.strip() == DEFAULT_ACCOUNT:
        return None
    out = {"type": kind, "account": account.strip()}
    for key in ("description_contains", "pattern", "rationale"):
        value = entry.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            return None
        out[key] = scrub_text(value.strip())[:200]
    return out

def _disabled() -> ChatError:
    return ChatError(
        "ollama-disabled",
        "AI is disabled in config (ollama.enabled: false)",
        "set ollama.enabled: true in "
        "$ALEDGER_DATA/config/aledger.yaml, or use "
        "`aledger ai expert ...` (no model needed)")

def _resolve_client(client, config) -> tuple[object, str]:
    """(client, model) honouring ollama.enabled; explicit
    enabled: false wins even over an injected client (test seam
    used as-is when no config given)."""
    ollama = (config or {}).get("ollama") or {}
    if ollama.get("enabled") is False:
        raise _disabled()
    if client is not None:
        return client, getattr(client, "model", DEFAULT_MODEL)
    if config is None:
        from ..core.config import load_config
        ollama = load_config().get("ollama") or {}
        if ollama.get("enabled") is False:
            raise _disabled()
    model = ollama.get("model") or DEFAULT_MODEL
    return OllamaClient(
        endpoint=ollama.get("endpoint") or DEFAULT_ENDPOINT,
        model=model,
        timeout=int(ollama.get("timeout") or 120)), model

def chat(question, history=None, txns=None, client=None,
         org: str | None = None, config: dict | None = None) -> dict:
    """One question -> {answer, proposals, context_summary,
    applied: False}. ChatError on failure; writes nothing."""
    if not isinstance(question, str) or not question.strip() \
            or len(question) > _MAX_QUESTION:
        raise ChatError("bad-input", "question is required "
                        f"(max {_MAX_QUESTION} characters)")
    history_msgs = validate_history(history)
    resolved, model = _resolve_client(client, config)
    context = build_context(txns or [], org)
    messages = [{"role": "system", "content": SYSTEM_PROMPT
                 + "\n\nAggregate journal data:\n" + context["text"]}]
    messages += history_msgs
    messages.append({"role": "user",
                     "content": scrub_text(question.strip())})
    try:
        if callable(getattr(resolved, "chat_messages", None)):
            raw = resolved.chat_messages(messages)
        else:  # single-prompt fake/legacy client
            prompt = "\n\n".join(f"{m['role'].title()}: {m['content']}"
                                 for m in messages) + "\n\nAssistant:"
            raw = resolved.chat(prompt)
    except OllamaModelMissing as exc:
        raise ChatError(
            "ollama-model-missing", f"model {model!r} is not pulled",
            f"ollama pull {model}  (smaller fallback: ollama pull "
            f"{FALLBACK_MODEL}, then set ollama.model: "
            f"{FALLBACK_MODEL})") from exc
    except OllamaUnreachable as exc:
        from .ollama_health import unreachable_hint
        endpoint = getattr(resolved, "endpoint", DEFAULT_ENDPOINT)
        raise ChatError("ollama-unreachable",
            f"Ollama is not reachable at {endpoint}",
            unreachable_hint(endpoint) + "; heuristics work "
            "without it: `aledger ai expert top-expenses`") from exc
    except OllamaError as exc:
        raise ChatError("ollama-error", "Ollama returned an error",
                        "check `ollama serve` output and retry"
                        ) from exc
    except ChatError:
        raise
    except Exception as exc:  # never leak client internals
        raise ChatError("ollama-error", "AI request failed",
                        "check Ollama is running and retry") from exc
    if not isinstance(raw, str):
        raise ChatError("ollama-error",
                        "Ollama returned a malformed response")
    answer, proposals = parse_proposals(raw)
    return {"answer": answer, "proposals": proposals,
            "context_summary": context, "applied": False}
