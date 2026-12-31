"""chat — `aledger ai`: one-shot --ask + interactive REPL over Ollama.

Purpose: ask questions about the journal via designated
  Ollama endpoints (Settings -> AI; default qwen4:latest).
Context / privacy:
  - The prompt context is AGGREGATES ONLY: transaction counts,
    totals by two-level account group, and income/expense/net by month.
    Raw descriptions, merchant names and leaf accounts are never
    sent. Aggregates are still financial data, so they go only to
    the configured endpoint — loopback by default; a non-loopback
    --endpoint prints a warning before anything is sent.
  - --no-context sends the question alone. /context in the REPL
    shows exactly what would be sent.
Errors (coded, from core.errors; never a traceback):
  - server down  -> `ollama`       (hint: ollama serve ...)
  - model absent -> `ollama-model` (hint: ollama pull qwen4:latest ...)
  - ai disabled  -> `ollama`       (ollama.enabled: false in config)
  --json one-shot prints the same coded error as JSON on stderr.
REPL: /help (or ?), /context, /quit (or /exit, EOF, Ctrl-C).
  A down server ends the REPL (exit 1); other errors are reported
  and the loop continues. Last 6 Q/A pairs ride along as history
  (OllamaClient.chat is single-prompt).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from decimal import Decimal
from urllib.parse import urlparse

from ..ai import (DEFAULT_ENDPOINT, DEFAULT_MODEL, FALLBACK_MODEL,
                  OllamaCancelled, OllamaClient, OllamaError,
                  OllamaModelMissing, OllamaUnreachable)
from ..core.errors import AledgerError, guard, set_verbose
from ..journal import Transaction
from .data import add_journal_arguments, category_of, income_entries, \
    load_transactions, spend_entries

__all__ = ["build_context", "build_prompt", "ask", "make_client",
           "main", "HELP_TEXT"]

HELP_TEXT = """\
aledger ai — local Ollama chat over journal aggregates.
  /help or ?   this help
  /context     show the aggregate context sent with each question
  /quit        leave (also /exit, Ctrl-D, Ctrl-C)
Anything else is a question. Deterministic answers without a model:
  aledger ai expert top-expenses|subscriptions|unusual|cashflow
  aledger anomaly"""

_HISTORY_PAIRS = 6
_MAX_MONTHS = 12
_MAX_CATEGORIES = 15

def build_context(txns: list[Transaction]) -> str:
    """Aggregate-only context text. No descriptions/merchants ever."""
    spend, income = spend_entries(txns), income_entries(txns)
    if not txns:
        return "Journal is empty: no transactions."
    dates = [t.date for t in txns]
    lines = [f"Transactions: {len(txns)} "
             f"({min(dates).isoformat()} to {max(dates).isoformat()}); "
             f"expense postings: {len(spend)}; "
             f"income postings: {len(income)}."]
    by_category: dict[tuple[str, str], list] = defaultdict(
        lambda: [Decimal(0), 0])
    for e in spend:
        cell = by_category[(category_of(e.account), e.commodity)]
        cell[0] += e.amount
        cell[1] += 1
    lines.append("Expense totals by account group (all time):")
    ranked = sorted(by_category.items(),
                    key=lambda kv: (-kv[1][0], kv[0]))
    for (group, commodity), (total, count) in ranked[:_MAX_CATEGORIES]:
        lines.append(f"  {group}: {total} {commodity} ({count} charges)")
    monthly: dict[tuple[str, str], list] = defaultdict(
        lambda: [Decimal(0), Decimal(0)])
    for e in income:
        monthly[(e.date.strftime("%Y-%m"), e.commodity)][0] += e.amount
    for e in spend:
        monthly[(e.date.strftime("%Y-%m"), e.commodity)][1] += e.amount
    lines.append("Monthly income / expenses / net (recent months):")
    for (month, commodity), (inc, exp) in sorted(monthly.items())[-_MAX_MONTHS:]:
        lines.append(f"  {month} {commodity}: income {inc}, "
                     f"expenses {exp}, net {inc - exp}")
    return "\n".join(lines)

def build_prompt(question: str, context: str | None,
                 history: list[tuple[str, str]] | None = None) -> str:
    parts = ["You are a local accounting assistant for a plaintext "
             "hledger journal. Answer concisely from the aggregate "
             "data below; if it cannot answer the question, say so "
             "instead of inventing transactions or merchants."]
    if context:
        parts.append("Aggregate journal data:\n" + context)
    for q, a in (history or [])[-_HISTORY_PAIRS:]:
        parts.append(f"User: {q}\nAssistant: {a}")
    parts.append(f"User: {question}\nAssistant:")
    return "\n\n".join(parts)

def ask(question: str, client, context: str | None = None,
        history: list[tuple[str, str]] | None = None) -> str:
    """One question -> answer text. Ollama errors propagate typed."""
    return client.chat(build_prompt(question, context, history)).strip()

def _is_loopback(endpoint: str) -> bool:
    host = (urlparse(endpoint).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")

def make_client(model: str | None = None,
                endpoint: str | None = None,
                timeout: int | None = None,
                config: dict | None = None):
    """Designated-endpoint FailoverClient; explicit
    --endpoint/--model pin a single endpoint (user's choice,
    no failover beyond it)."""
    if config is None:
        from ..core.config import load_config
        config = load_config()
    ollama = config.get("ollama") or {}
    if ollama.get("enabled") is False:
        raise AledgerError(
            "ollama", "AI is disabled in config (ollama.enabled: false)",
            hint="set ollama.enabled: true in "
                 "$ALEDGER_DATA/config/aledger.yaml, or use "
                 "`aledger ai expert ...` (no model needed)")
    if endpoint or model:
        resolved = endpoint or ollama.get("endpoint") \
            or DEFAULT_ENDPOINT
        if not _is_loopback(resolved):
            print(f"warning: Ollama endpoint {resolved} is not "
                  "loopback; aggregate financial data will "
                  "leave this machine", file=sys.stderr)
        return OllamaClient(
            endpoint=resolved,
            model=model or ollama.get("model") or DEFAULT_MODEL,
            timeout=int(timeout or ollama.get("timeout") or 120))
    from ..services.ai_endpoints import (
        candidate_endpoints, client_from_config)
    for entry in candidate_endpoints(config):
        if not _is_loopback(entry["endpoint"]):
            print(f"warning: AI endpoint {entry['name']} "
                  f"({entry['endpoint']}) is not loopback; "
                  "aggregate financial data may leave this "
                  "machine if it is reached", file=sys.stderr)
    return client_from_config(
        config, timeout=timeout,
        on_event=lambda e: print(
            f"AI failover: {e['message']}", file=sys.stderr))

def _coded(exc: OllamaError, model: str) -> AledgerError:
    """Map typed Ollama errors to coded CLI errors with fix hints."""
    if isinstance(exc, OllamaCancelled):
        return AledgerError("ollama", "AI operation cancelled",
                            hint="nothing was written")
    if isinstance(exc, OllamaModelMissing):
        return AledgerError(
            "ollama-model", f"model {model!r} is not pulled",
            hint=f"ollama pull {model}  (smaller fallback: "
                 f"ollama pull {FALLBACK_MODEL}, then "
                 f"--model {FALLBACK_MODEL})")
    if isinstance(exc, OllamaUnreachable):
        return AledgerError(
            "ollama", "Ollama is not reachable",
            hint="start it: `ollama serve` (or systemctl --user start "
                 "ollama); check the endpoint with `aledger status`; "
                 "heuristics work without it: `aledger ai expert "
                 "top-expenses`")
    return AledgerError("ollama", str(exc))

def _context_for(args) -> str | None:
    """Aggregate context, or None (--no-context / no journal yet)."""
    if args.no_context:
        return None
    try:
        txns, _org, _path = load_transactions(args)
    except AledgerError as exc:
        if exc.code != "no-journal":
            raise
        print("note: no journal found; chatting without context "
              "(--no-context silences this)", file=sys.stderr)
        return None
    return build_context(txns)

def _repl(client, context: str | None, input_fn) -> int:
    print("aledger ai — local model, aggregate context only. "
          "/help for commands, /quit to leave.")
    history: list[tuple[str, str]] = []
    while True:
        try:
            line = input_fn("ai> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in ("/quit", "/exit"):
            return 0
        if line in ("/help", "?", "help"):
            print(HELP_TEXT)
            continue
        if line == "/context":
            print(context or "(no context: --no-context or no journal)")
            continue
        try:
            answer = ask(line, client, context, history)
        except OllamaUnreachable as exc:
            err = _coded(exc, getattr(client, "model", DEFAULT_MODEL))
            print(f"aledger: {err.code}: {err.message} "
                  f"(hint: {err.hint})", file=sys.stderr)
            return err.exit_code
        except OllamaError as exc:
            err = _coded(exc, getattr(client, "model", DEFAULT_MODEL))
            print(f"aledger: {err.code}: {err.message} "
                  f"(hint: {err.hint})", file=sys.stderr)
            continue
        print(answer)
        history.append((line, answer))

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aledger ai",
        description="Chat with a local Ollama model about journal "
                    "aggregates (counts/totals only, never raw "
                    "descriptions). No --ask: interactive REPL.")
    p.add_argument("question", nargs="*",
                   help="one-shot question (same as --ask)")
    p.add_argument("--ask", metavar="QUESTION",
                   help="ask one question and exit")
    p.add_argument("--model", help=f"Ollama model (default config "
                   f"ollama.model, else {DEFAULT_MODEL}; fallback "
                   f"{FALLBACK_MODEL})")
    p.add_argument("--endpoint",
                   help=f"Ollama endpoint (default config, else "
                        f"{DEFAULT_ENDPOINT})")
    p.add_argument("--timeout", type=int,
                   help="seconds to wait for the model (default 120)")
    p.add_argument("--no-context", action="store_true",
                   help="send the question alone, no journal aggregates")
    p.add_argument("--json", action="store_true",
                   help="one-shot JSON output {model, question, answer}")
    p.add_argument("--verbose", action="store_true")
    add_journal_arguments(p)
    return p

@guard
def main(argv: list[str] | None = None, *, client=None,
         input_fn=None) -> int:
    """Entry point for `aledger ai`. client/input_fn are test seams."""
    from ..core.errors import extract_verbose
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    question = args.ask or " ".join(args.question) or None
    if args.json and not question:
        raise AledgerError("usage", "--json needs a one-shot question",
                           hint='aledger ai --ask "..." --json')
    if client is None:
        client = make_client(model=args.model, endpoint=args.endpoint,
                             timeout=args.timeout)
    model = getattr(client, "model", args.model or DEFAULT_MODEL)
    context = _context_for(args)
    if not question:
        return _repl(client, context, input_fn or input)
    try:
        answer = ask(question, client, context)
    except OllamaError as exc:
        err = _coded(exc, model)
        if args.json:
            print(json.dumps({"error": err.code, "message": err.message,
                              "hint": err.hint, "model": model}),
                  file=sys.stderr)
            return err.exit_code
        raise err from exc
    if args.json:
        print(json.dumps({
            "model": getattr(client, "model", model),
            "question": question, "answer": answer,
            "context": bool(context),
            "ai_used": getattr(client, "used", None),
            "ai_events": list(getattr(client, "events", [])
                              or [])}, indent=2))
    else:
        print(answer)
    return 0

if __name__ == "__main__":
    sys.exit(main())
