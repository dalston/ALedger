# ASSETS — agent scratch space. Not product code. Not shipped.

| Path | Contents | Lifetime |
|---|---|---|
| `ASSETS/bin/` | Throwaway scripts, one-off helpers | Delete when task done |
| `ASSETS/lib/` | Scratch modules, experiments, spikes | Delete, or promote via PR |
| `ASSETS/doc/` | Agent notes, plans, working drafts | Delete, or promote to `docs/` via PR |
| `ASSETS/tmp/` | Raw dumps, scrapes, intermediate output | Ephemeral; purge anytime |

Rules:
- Product code never imports from `ASSETS/`. `ASSETS/` is not on `PYTHONPATH`.
- No real financial data, no secrets, no credentials in `ASSETS/`.
- Promote, don't copy: move scratch to its product location in a PR, with tests + module header.
- `ASSETS/tmp/` is git-ignored. The other dirs hold only `.gitkeep`/READMEs unless a task is in flight.
