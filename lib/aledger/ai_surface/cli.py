"""cli — `aledger ai` dispatch. Coordinator wires top-level `ai`
(and the `anomaly` alias) to main() here; this module owns only
the subcommand routing inside the ai surface.

Routing:
  ai                          -> chat REPL
  ai --ask Q [--json] ...     -> chat one-shot (any leading flag)
  ai chat|ask ...             -> chat (ask: bare words = question)
  ai expert <name> ...        -> expert.main (heuristics, no LLM)
  ai anomaly ...              -> anomaly.main (heuristics, no LLM)
  ai similar DESC --embeddings-> embeddings.main (opt-in, off default)
  ai help|--help|-h           -> usage text
Unknown subcommand -> coded usage error listing the real ones.
Invariants: dispatch only; each subcommand parses its own flags.
"""
from __future__ import annotations

import sys

from ..core.errors import AledgerError, guard, set_verbose
from . import anomaly, chat, embeddings, expert

__all__ = ["main", "USAGE"]

USAGE = """\
usage: aledger ai [chat|ask|expert|anomaly|similar] ...

  aledger ai                          interactive chat (local Ollama)
  aledger ai --ask "question"         one-shot question [--json]
  aledger ai ask question words       same, without quotes
  aledger ai expert <name>            deterministic expert command:
                                      top-expenses, subscriptions,
                                      unusual, cashflow (list = names)
  aledger ai anomaly                  heuristic anomaly detection
  aledger ai similar DESC --embeddings
                                      category suggestion from similar
                                      past charges (opt-in, off default)

Chat sends aggregate counts/totals only (never raw descriptions)
to the local Ollama endpoint; --no-context sends the question alone.
Expert/anomaly need no model and no network. See each subcommand's
--help for flags (--model, --journal, --organization, --json)."""

_SUBCOMMANDS = ("chat", "ask", "expert", "anomaly", "similar")


@guard
def main(argv: list[str] | None = None, *, client=None,
         input_fn=None) -> int:
    """Entry point for `aledger ai ...`. client/input_fn: test seams
    forwarded to chat.main."""
    from ..core.errors import extract_verbose
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    if not argv or argv[0].startswith("-"):
        if argv and argv[0] in ("-h", "--help"):
            print(USAGE)
            return 0
        return chat.main(argv, client=client, input_fn=input_fn)
    command, rest = argv[0], argv[1:]
    if command in ("help",):
        print(USAGE)
        return 0
    if command in ("chat", "ask"):
        return chat.main(rest, client=client, input_fn=input_fn)
    if command == "expert":
        return expert.main(rest)
    if command == "anomaly":
        return anomaly.main(rest)
    if command == "similar":
        return embeddings.main(rest)
    raise AledgerError(
        "usage", f"unknown ai subcommand {command!r}",
        hint="pick one of: " + ", ".join(_SUBCOMMANDS)
             + " (or `aledger ai --help`)")


if __name__ == "__main__":
    sys.exit(main())
