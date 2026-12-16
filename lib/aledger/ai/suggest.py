"""ai.suggest — AI category *proposals* (local Ollama, on request).

Given description(s) + candidate accounts, ask the local model for ONE
proposal. Used by classify TUI (key `i`), POST /api/ai/suggest
(web.ai_routes), `aledger rules suggest` (rules_cmd); coordinator wires
`categorize --ai` / import --ai-suggest (notes at bottom).
Invariants: proposal only — this module writes NOTHING (applying is
always a separate explicit user action); prompt carries ONLY the
description(s) + candidate list (amounts/long digit runs scrubbed; no
balances/dates/history/org id; the API has no amount parameter); runs
only when explicitly requested; suggestion validated against candidates
(canonical spelling), off-list only with allow_new=True and flagged
is_new; errors coded via SuggestError.code ('ollama-unreachable',
'ollama-model-missing' with pull hint, 'ollama-disabled',
'ollama-error', 'ai-invalid-output', 'bad-input'); cache is in-session
memory only, never on disk.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, replace
from typing import Iterable, Sequence
from urllib.parse import urlparse

from . import (DEFAULT_MODEL, OllamaClient, OllamaError,
               OllamaModelMissing, OllamaUnreachable)

__all__ = ["Suggestion", "SuggestError", "SuggestionCache", "build_prompt",
           "parse_response", "suggest_category", "suggest_each",
           "default_candidates", "client_from_config", "format_suggestion",
           "run_suggest_cli", "DEFAULT_TIMEOUT"]

DEFAULT_TIMEOUT = 30  # a suggestion must not hang a TUI/web request
MAX_DESCRIPTIONS = 50
MAX_CANDIDATES = 100
_UNCATEGORIZED = "expenses:uncategorized"
_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-]*(:[A-Za-z0-9][A-Za-z0-9 _\-]*)+$")
_AMOUNT_RE = re.compile(r"[$€£₪]\s?-?[\d,]+(?:\.\d+)?"
                        r"|-?[\d,]+\.\d{2}\s?(?:USD|EUR|GBP|ILS)?\b|\b\d{6,}\b")

class SuggestError(Exception):
    """Coded suggestion failure. `code` is stable; `hint` is the fix."""
    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

@dataclass(frozen=True)
class Suggestion:
    suggestion: str           # account proposed (never applied here)
    confidence: float         # 0.0..1.0, as reported by the model
    source: str = "ai"
    rationale: str = ""
    is_new: bool = False      # True: not in candidates (allow_new only)
    cached: bool = False      # True: served from the session cache

    def to_dict(self) -> dict:
        return {"suggestion": self.suggestion, "confidence": self.confidence,
                "source": self.source, "rationale": self.rationale,
                "is_new": self.is_new, "cached": self.cached}

def _scrub(description: str) -> str:
    """One prompt-safe line: no amounts, no long digit runs (card/account
    numbers), no newlines (a hostile description stays inert bullet text)."""
    text = _AMOUNT_RE.sub("#", str(description or ""))
    return re.sub(r"\s+", " ", text).strip()[:200]

def _clean_descriptions(descriptions) -> list[str]:
    if isinstance(descriptions, str):
        descriptions = [descriptions]
    out = [d for d in (_scrub(d) for d in descriptions) if d]
    if not out:
        raise SuggestError("bad-input", "no description to suggest for",
                           "pass a non-empty description")
    if len(out) > MAX_DESCRIPTIONS:
        raise SuggestError("bad-input", f"too many descriptions ({len(out)})",
                           f"send at most {MAX_DESCRIPTIONS} per request")
    return out

def _clean_candidates(candidates: Iterable[str] | None) -> list[str]:
    seen: dict[str, str] = {}
    for cand in candidates or []:
        cand = str(cand).strip()
        if cand and cand.lower() != _UNCATEGORIZED:
            seen.setdefault(cand.lower(), cand)
    return list(seen.values())[:MAX_CANDIDATES]

def build_prompt(descriptions: Sequence[str], candidates: Sequence[str],
                 allow_new: bool = False) -> str:
    """The whole prompt: descriptions + candidates ONLY (module docstring)."""
    descs, cands = _clean_descriptions(list(descriptions)), _clean_candidates(candidates)
    lines = ["You categorize bank transactions for a household ledger.",
             "Reply with ONLY a JSON object, no other text:",
             '{"category": "<account>", "confidence": <0.0-1.0>, '
             '"rationale": "<one short sentence>"}']
    if cands:
        lines.append("Choose the category from this list" + (
            " if one fits; only if none fits, propose a new "
            "expenses:/income: account." if allow_new else " — exactly as written:"))
        lines += [f"- {c}" for c in cands]
    else:
        lines.append("Propose one expenses:/income: account, e.g. expenses:food:grocery.")
    lines.append("Transaction description:" if len(descs) == 1 else
                 "Transaction descriptions (propose the ONE category that "
                 "best fits them all):")
    lines += [f"- {d}" for d in descs]
    return "\n".join(lines)

def parse_response(text: str, candidates: Sequence[str],
                   allow_new: bool = False) -> Suggestion:
    """Validate model output. JSON preferred; a bare line naming a candidate
    is accepted (small models). Anything else — including an off-list
    category without allow_new — is ai-invalid-output, never a guess."""
    by_lower = {c.lower(): c for c in _clean_candidates(candidates)}
    raw = (text or "").strip().strip("`").strip()
    category, confidence, rationale = "", 0.5, ""
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start:end + 1])
        except ValueError:
            data = None
        if isinstance(data, dict):
            category = str(data.get("category") or data.get("suggestion")
                           or data.get("account") or "").strip()
            rationale = re.sub(r"\s+", " ", str(data.get("rationale") or ""))[:200]
            try:
                confidence = float(data.get("confidence", 0.5))
            except (TypeError, ValueError):
                confidence = 0.5
    if not category and raw.lower() in by_lower:
        category = raw  # plain-text answer naming a candidate
    if not category:
        raise SuggestError("ai-invalid-output",
                           "the model did not return a usable category",
                           "try again, or pick a category by hand "
                           "(rules/keyword suggestions still work)")
    if confidence > 1.0:  # models sometimes answer in percent
        confidence = confidence / 100.0 if confidence <= 100 else 1.0
    confidence = max(0.0, min(1.0, confidence))
    canonical = by_lower.get(category.lower())
    if canonical is not None:
        return Suggestion(canonical, confidence, rationale=rationale)
    if allow_new and _ACCOUNT_RE.match(category) and \
            category.split(":", 1)[0].lower() in ("expenses", "income"):
        return Suggestion(category, confidence, rationale=rationale, is_new=True)
    raise SuggestError("ai-invalid-output",
                       "the model proposed a category outside the candidate list",
                       "try again, widen the candidates, or allow a new "
                       "category explicitly (--allow-new)")

class SuggestionCache:
    """In-session cache: same descriptions+candidates -> same proposal, no
    repeat model call. Memory only, never on disk."""
    def __init__(self):
        self._store: dict[tuple, Suggestion] = {}

    @staticmethod
    def _key(descs, cands, allow_new) -> tuple:
        return (tuple(d.lower() for d in descs),
                tuple(c.lower() for c in cands), bool(allow_new))

    def get(self, descs, cands, allow_new) -> Suggestion | None:
        hit = self._store.get(self._key(descs, cands, allow_new))
        return replace(hit, cached=True) if hit else None

    def put(self, descs, cands, allow_new, suggestion) -> None:
        self._store[self._key(descs, cands, allow_new)] = suggestion

    def __len__(self) -> int:
        return len(self._store)

def client_from_config(timeout: int | None = None) -> OllamaClient:
    """OllamaClient from config `ollama:`. Warns on stderr when the endpoint
    is not loopback: descriptions would leave this machine."""
    from ..core.config import load_config
    ollama = load_config().get("ollama") or {}
    if ollama.get("enabled") is False:
        raise SuggestError("ollama-disabled",
                           "AI is disabled in config (ollama.enabled: false)",
                           "set ollama.enabled: true in "
                           "$ALEDGER_DATA/config/aledger.yaml")
    endpoint = ollama.get("endpoint") or "http://127.0.0.1:11434"
    if urlparse(endpoint).hostname not in ("127.0.0.1", "localhost", "::1"):
        print(f"warning: Ollama endpoint {endpoint} is not loopback; "
              "transaction descriptions will leave this machine", file=sys.stderr)
    return OllamaClient(endpoint=endpoint, model=ollama.get("model") or DEFAULT_MODEL,
                        timeout=int(timeout or DEFAULT_TIMEOUT))

def suggest_category(descriptions, candidates, *, client=None,
                     allow_new: bool = False, timeout: int | None = None,
                     cache: SuggestionCache | None = None) -> Suggestion:
    """One proposal for one description, or the common category for several.
    `client` is any object with chat(prompt) -> str (OllamaClient in
    production, a fake in tests). Raises SuggestError; writes nothing."""
    descs, cands = _clean_descriptions(descriptions), _clean_candidates(candidates)
    if not cands and not allow_new:
        raise SuggestError("bad-input", "no candidate categories",
                           "pass candidates or allow a new category")
    if cache is not None and (hit := cache.get(descs, cands, allow_new)):
        return hit
    if client is None:
        client = client_from_config(timeout)
    old_timeout = getattr(client, "timeout", None)
    try:
        if timeout is not None and old_timeout is not None:
            client.timeout = timeout
        reply = client.chat(build_prompt(descs, cands, allow_new))
    except OllamaModelMissing as exc:
        model = getattr(client, "model", DEFAULT_MODEL)
        raise SuggestError("ollama-model-missing",
                           f"model {model!r} is not pulled (Ollama IS running)",
                           f"ollama pull {model}") from exc
    except OllamaUnreachable as exc:
        raise SuggestError("ollama-unreachable", "Ollama is not reachable",
                           "start it: `ollama serve` (or systemctl --user "
                           "start ollama); rules/keyword suggestions still "
                           "work") from exc
    except OllamaError as exc:
        raise SuggestError("ollama-error", "Ollama request failed",
                           "check `aledger status`; try again") from exc
    finally:
        if timeout is not None and old_timeout is not None:
            client.timeout = old_timeout
    suggestion = parse_response(reply, cands, allow_new)
    if cache is not None:
        cache.put(descs, cands, allow_new, suggestion)
    return suggestion

def suggest_each(descriptions, candidates, *, client=None,
                 allow_new: bool = False,
                 cache: SuggestionCache | None = None) -> list[Suggestion]:
    """Per-item proposals, aligned with input. Identical descriptions share
    one model call (session cache): bulk annotation costs one call per
    distinct merchant."""
    cache = cache if cache is not None else SuggestionCache()
    return [suggest_category(d, candidates, client=client,
                             allow_new=allow_new, cache=cache)
            for d in descriptions]

def default_candidates(organization: str | None = None) -> list[str]:
    """The organization's own expenses:/income: leaf accounts from its
    journal (uncategorized excluded), else the keyword table's accounts."""
    if organization:
        try:
            from ..core.paths import journal_file
            from ..journal import parse_file
            path = journal_file(organization)
            if path.is_file():
                accounts = {p.account for t in parse_file(path) for p in t.postings
                            if p.account.split(":", 1)[0] in ("expenses", "income")}
                accounts.discard(_UNCATEGORIZED)
                leaves = [a for a in accounts
                          if not any(b.startswith(a + ":") for b in accounts)]
                if leaves:
                    return sorted(leaves)[:80]
        except Exception:  # noqa: BLE001 — fall back, never break the proposal
            pass
    from ..categorize import KEYWORD_TABLE
    return sorted({a for _kw, a in KEYWORD_TABLE} | {"expenses:household"})

def format_suggestion(s: Suggestion) -> str:
    """One line: account (ai, confidence) + new/cached flags + rationale."""
    flags = (" [new category]" if s.is_new else "") + (" [cached]" if s.cached else "")
    line = f"{s.suggestion} ({s.source}, confidence {s.confidence:.2f}){flags}"
    return line + (f" — {s.rationale}" if s.rationale else "")

def run_suggest_cli(descriptions, organization: str | None = None,
                    candidates=None, allow_new: bool = False,
                    json_out: bool = False, client=None,
                    rule_pattern: str | None = None) -> int:
    """Shared CLI body for `categorize --ai` / `rules suggest`: print the
    proposal (+ optional paste-ready rule snippet) and stop. Writes
    nothing; raises SuggestError for the caller to map to a coded error."""
    cands = _clean_candidates(candidates) or default_candidates(organization)
    s = suggest_category(descriptions, cands, client=client, allow_new=allow_new)
    snippet = f"if {rule_pattern}\n account2 {s.suggestion}" if rule_pattern else None
    if json_out:
        print(json.dumps({"organization": organization, "applied": False,
                          "suggestion": s.to_dict(), "rule_snippet": snippet},
                         indent=2))
        return 0
    print(f"AI proposal: {format_suggestion(s)}")
    print("(proposal only — nothing written; apply it explicitly if it looks right)")
    if snippet:
        print("paste-ready rule (not saved — add it with `aledger rules edit`, "
              "or accept+learn in `aledger classify`):")
        print(snippet)
    return 0

# Coordinator wiring (cli.py/cli_dispatch.py not owned here):
# `categorize --ai [--allow-new] [--candidate A]... [--json]
# [--organization H] DESC...` -> run_suggest_cli(...), mapping
# SuggestError ollama-model-missing->"ollama-model", bad-input->
# "bad-input", else "ollama" (hint=exc.hint); exact patch in slice
# report. import --ai-suggest: preview annotation only via
# suggest_each(); --write still writes uncategorized unless
# separately confirmed; Ollama failure = one coded line, import
# proceeds. Never auto-apply, in any surface.
