"""ai.suggest — AI account *proposals* (Ollama, on request).

Proposal only — writes NOTHING. Prompt carries ONLY scrubbed
description(s) + candidate accounts (no amounts/dates/history).
Validated against candidates; off-list only with allow_new.
Failover across designated endpoints: services.ai_endpoints.
"""
from __future__ import annotations
import json
import re
import sys
from dataclasses import dataclass, replace
from typing import Iterable, Sequence
from urllib.parse import urlparse

from . import (DEFAULT_MODEL, OllamaCancelled, OllamaClient,
               OllamaError, OllamaModelMissing,
               OllamaUnreachable)

__all__ = ["Suggestion", "SuggestError", "SuggestionCache", "build_prompt",
           "parse_response", "suggest_account", "suggest_category",
           "suggest_each",
           "default_candidates", "client_from_config", "format_suggestion",
           "run_suggest_cli", "DEFAULT_TIMEOUT"]

DEFAULT_TIMEOUT = 30  # a suggestion must not hang a TUI/web request
MAX_DESCRIPTIONS = 50
MAX_CANDIDATES = 500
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
    ai_used: dict | None = None    # endpoint/model that answered
    ai_events: tuple = ()          # failover events (popup)

    def to_dict(self) -> dict:
        return {"suggestion": self.suggestion, "confidence": self.confidence,
                "source": self.source, "rationale": self.rationale,
                "is_new": self.is_new, "cached": self.cached,
                "ai_used": self.ai_used,
                "ai_events": list(self.ai_events)}
def _scrub(description: str) -> str:
    """One prompt-safe line: no amounts/digit runs/newlines."""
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
    lines = ["You assign hledger accounts to bank transactions.",
             "Reply with ONLY a JSON object, no other text:",
             '{"account": "<account>", "confidence": <0.0-1.0>, '
             '"rationale": "<one short sentence>"}']
    if cands:
        lines.append("Current accounts (PRIMARY options — choose "
            "one, exactly as written, whenever any fits; never a "
            "bank account):")
        lines += [f"- {c}" for c in cands]
        if allow_new:
            lines.append("ONLY if none of the current accounts "
                "fits, propose ONE new account following the same "
                "naming conventions: lowercase colon hierarchy "
                "under an existing top-level family "
                "(expenses:/income:), e.g. expenses:food:bakery.")
    else:
        lines.append("Propose one expenses:/income: account, e.g. expenses:food:grocery.")
    lines.append("Transaction description:" if len(descs) == 1 else
                 "Transaction descriptions (propose the ONE account that "
                 "best fits them all):")
    lines += [f"- {d}" for d in descs]
    return "\n".join(lines)
def parse_response(text: str, candidates: Sequence[str],
                   allow_new: bool = False) -> Suggestion:
    """Validate model output; anything unusable (incl. off-list
    without allow_new) is ai-invalid-output, never a guess."""
    by_lower = {c.lower(): c for c in _clean_candidates(candidates)}
    raw = (text or "").strip().strip("`").strip()
    account, confidence, rationale = "", 0.5, ""
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start:end + 1])
        except ValueError:
            data = None
        if isinstance(data, dict):
            account = str(data.get("account") or data.get("category")
                   or data.get("suggestion")
                           or data.get("account") or "").strip()
            rationale = re.sub(r"\s+", " ", str(data.get("rationale") or ""))[:200]
            try:
                confidence = float(data.get("confidence", 0.5))
            except (TypeError, ValueError):
                confidence = 0.5
    if not account and raw.lower() in by_lower:
        account = raw  # plain-text answer naming a candidate
    if not account:
        raise SuggestError("ai-invalid-output",
                           "the model did not return a usable account",
                           "try again, or pick an account by hand "
                           "(rules/keyword suggestions still work)")
    if confidence > 1.0:  # models sometimes answer in percent
        confidence = confidence / 100.0 if confidence <= 100 else 1.0
    confidence = max(0.0, min(1.0, confidence))
    canonical = by_lower.get(account.lower())
    if canonical is not None:
        return Suggestion(canonical, confidence, rationale=rationale)
    if allow_new and _ACCOUNT_RE.match(account) and \
            account.split(":", 1)[0].lower() in ("expenses", "income"):
        return Suggestion(account, confidence, rationale=rationale, is_new=True)
    raise SuggestError("ai-invalid-output",
                       "the model proposed an account outside the candidate list",
                       "try again, widen the candidates, or allow a new "
                       "account explicitly (--allow-new)")

class SuggestionCache:
    """In-session proposal cache. Memory only."""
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
def client_from_config(timeout: int | None = None,
                       cancelled=None, on_event=None):
    """FailoverClient over designated endpoints (Settings ->
    AI); warns when a candidate is not loopback."""
    from ..core.config import load_config
    from ..services.ai_endpoints import (
        candidate_endpoints, client_from_config as _make)
    config = load_config()
    ollama = config.get("ollama") or {}
    if ollama.get("enabled") is False:
        raise SuggestError("ollama-disabled",
                           "AI is disabled in config (ollama.enabled: false)",
                           "set ollama.enabled: true in "
                           "$ALEDGER_DATA/config/aledger.yaml")
    for entry in candidate_endpoints(config):
        if urlparse(entry["endpoint"]).hostname not in (
                "127.0.0.1", "localhost", "::1",
                "host.docker.internal",
                "host.containers.internal"):
            print(f"warning: AI endpoint {entry['name']} "
                  f"({entry['endpoint']}) is not loopback; "
                  "transaction descriptions may leave this "
                  "machine", file=sys.stderr)
    return _make(config, timeout=timeout or DEFAULT_TIMEOUT,
                 cancelled=cancelled, on_event=on_event)
def suggest_account(descriptions, candidates, *, client=None,
                     allow_new: bool = False, timeout: int | None = None,
                     cache: SuggestionCache | None = None,
                     cancelled=None, on_event=None) -> Suggestion:
    """One proposal; writes nothing. Raises SuggestError."""
    descs, cands = _clean_descriptions(descriptions), _clean_candidates(candidates)
    if not cands and not allow_new:
        raise SuggestError("bad-input", "no candidate accounts",
                           "pass candidates or allow a new account")
    if cache is not None and (hit := cache.get(descs, cands, allow_new)):
        return hit
    if client is None:
        client = client_from_config(timeout, cancelled=cancelled,
                                    on_event=on_event)
    old_timeout = getattr(client, "timeout", None)
    try:
        if timeout is not None and old_timeout is not None:
            client.timeout = timeout
        reply = client.chat(build_prompt(descs, cands, allow_new))
    except OllamaCancelled as exc:
        raise SuggestError("ai-cancelled",
                           "AI operation cancelled",
                           "nothing was written") from exc
    except OllamaModelMissing as exc:
        model = getattr(client, "model", DEFAULT_MODEL)
        raise SuggestError("ollama-model-missing",
                           f"model {model!r} is not pulled (Ollama IS running)",
                           f"ollama pull {model}") from exc
    except OllamaUnreachable as exc:
        from ..services.ollama_health import unreachable_hint
        endpoint = getattr(client, "endpoint", "http://127.0.0.1:11434")
        raise SuggestError(
            "ollama-unreachable",
            f"Ollama is not reachable at {endpoint}",
            unreachable_hint(endpoint) +
            "; rules/keyword suggestions still work") from exc
    except OllamaError as exc:
        raise SuggestError("ollama-error", "Ollama request failed",
                           "check `aledger status`; try again") from exc
    finally:
        if timeout is not None and old_timeout is not None:
            client.timeout = old_timeout
    suggestion = parse_response(reply, cands, allow_new)
    if getattr(client, "used", None) or getattr(client, "events", None):
        suggestion = replace(
            suggestion, ai_used=getattr(client, "used", None),
            ai_events=tuple(getattr(client, "events", []) or ()))
    if cache is not None:
        cache.put(descs, cands, allow_new, suggestion)
    return suggestion
def suggest_each(descriptions, candidates, *, client=None,
                 allow_new: bool = False,
                 cache: SuggestionCache | None = None,
                 cancelled=None, on_event=None) -> list[Suggestion]:
    """Per-item proposals. ONE client per operation: failover
    happens once and sticks; identical descriptions share a
    cached call."""
    cache = cache if cache is not None else SuggestionCache()
    if client is None:
        client = client_from_config(cancelled=cancelled,
                                    on_event=on_event)
    return [suggest_account(d, candidates, client=client,
                             allow_new=allow_new, cache=cache)
            for d in descriptions]
def default_candidates(organization: str | None = None) -> list[str]:
    """Full journal account list, else keyword accounts."""
    if organization:
        try:
            from ..core.paths import journal_file
            from ..journal import parse_file
            path = journal_file(organization)
            if path.is_file():
                accounts = sorted({p.account for t in
                    parse_file(path) for p in t.postings} -
                    {_UNCATEGORIZED})
                if accounts:
                    return accounts[:MAX_CANDIDATES]
        except Exception:  # noqa: BLE001 — fall back, never break
            pass
    from ..categorize import KEYWORD_TABLE
    return sorted({a for _kw, a in KEYWORD_TABLE})
def format_suggestion(s: Suggestion) -> str:
    """One line: account (ai, confidence) + new/cached flags + rationale."""
    flags = (" [new account]" if s.is_new else "") + (" [cached]" if s.cached else "")
    line = f"{s.suggestion} ({s.source}, confidence {s.confidence:.2f}){flags}"
    return line + (f" — {s.rationale}" if s.rationale else "")
def run_suggest_cli(descriptions, organization: str | None = None,
                    candidates=None, allow_new: bool = False,
                    json_out: bool = False, client=None,
                    rule_pattern: str | None = None) -> int:
    """CLI body for categorize --ai / rules suggest.
    Proposal only; writes nothing."""
    cands = _clean_candidates(candidates) or default_candidates(organization)
    s = suggest_account(descriptions, cands, client=client, allow_new=allow_new)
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

suggest_category = suggest_account  # legacy name
