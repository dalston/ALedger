"""ai_surface — the `aledger ai` surface: chat, expert, anomaly,
similar. Heuristics first; the LLM is optional and local-only.

  chat.py       one-shot --ask + REPL over local Ollama; context is
                aggregate counts/totals by account group/month ONLY.
  expert.py     deterministic expert commands (no LLM, no network).
  anomaly.py    heuristic anomaly detection (median/MAD outliers,
                duplicates, new large merchants; round numbers opt-in).
  embeddings.py OPTIONAL TF-IDF similarity suggestions, OFF by
                default (--embeddings flag or ai.embeddings config).
  cli.py        dispatch: chat/ask/expert/anomaly/similar. The
                coordinator wires top-level `ai` (and the `anomaly`
                alias) to cli.main.
  data.py       shared journal loading + spend/income entries.

Invariants: Decimal money; per-commodity grouping; coded errors
(core.errors); every module <= 300 lines.
"""
from .cli import main

__all__ = ["main"]
