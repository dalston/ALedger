# Step 4 — Feature-Completeness Targets: Status Audit

**Date:** 2026-04-29
**Scope:** Verify presence/absence of each user-visible target listed in
`docs/architecture-review.md § 4` against the current codebase.

Method: grep for module names, command registrations, web routes, CI configs.
No new feature work is in scope for this audit step — that is the job of the
phased plan in `docs/architecture-plan.md`.

---

## Audit Matrix

| # | Target | Today | Evidence | Status | Plan Phase |
|---|---|---|---|---|---|
| 1 | First-run wizard (`hl init`) | None | No `hl_init.py`; no `init` entry in `hl_commands.py` (28 commands listed, none `init`/`setup`) | Open | Phase 4 |
| 2 | Health dashboard (`hl health`) | None | No `hl_health.py`; no `health` command; no web banner template | Open | Phase 2 |
| 3 | Persistent reconciliation state | One-shot diff | `lib/hl/hl_reconcile.py` exists; no `cleared:` tag writer, no state file under `.hl/` | Open | Phase 3 |
| 4 | Anomaly detection (μ+3σ) | None | No `hl_anomaly.py`; no merchant-novelty check in import pipeline | Open | Phase 2 |
| 5 | Unified Plan view (forecast + envelope) | Separate | `hl_forecast.py` and `hl_budget.py` standalone; no `/plan` web route | Open | Phase 5 |
| 6 | Savings goals | None | No `hl_goals.py`; no `goals:` block parser in budget reader | Open | Phase 5 |
| 7 | Rule lifecycle (`hl rules audit`) | Manual | No `rules-audit` command; `hl_rules_gen.py` and `hl_rules_diff.py` cover generate/diff only | Open | Phase 6 |
| 8 | Cloud-ready backup | Local only | `hl_backup.py` writes local tarballs; no `--remote`, no rclone/git/S3 hook | Open | Phase 7 |
| 9 | Quick-capture (`/quick-add`) | None | No route in `hl_web_api.py`; no mobile template | Open | Phase 8 |
| 10 | Net-worth view | `hledger bal` only | No `/networth` web route; no sparkline widget in `hl_web_templates.py` | Open | Phase 5 |
| 11 | Static-asset web frontend | 7k-line Python string | `hl_web_templates.py` ~2,700 lines of inline HTML/CSS/JS; no `web/static/` tree | Open | Phase 1 |
| 12 | Polished onboarding docs | Long guide assumes existing journal | `docs/buildme/` corpus exists but presumes manual setup; tied to (1) | Open | Phase 4 |
| 13 | CI (GH Actions) | Not configured | No `.github/workflows/`; no `pyproject.toml`/`ruff.toml` config | Open | Phase 0 |

**Result: 0 of 13 targets implemented.** All work remains tracked in
`docs/architecture-plan.md` Phases 0–8.

---

## Sequencing Recommendation

Phase ordering already in `architecture-plan.md` is sound. Suggested adjustment
for fastest user-visible value:

1. **Phase 0** (CI, lint, decimal hardening) — gate every later phase.
2. **Phase 2** (`hl health`) — highest trust dividend per LOC; surfaces gaps
   that motivate (3), (4), (7).
3. **Phase 4** (`hl init`) before (12) onboarding docs rewrite.
4. **Phase 1** (static web extraction) can run in parallel with (2)–(4) since
   it touches `hl_web_templates.py` exclusively.
5. **Phases 3, 5, 6, 7, 8** ordered by user demand.

---

## Risk Notes (re-stated from `AGENTS.md`)

- Any new module must avoid reading `data/*.journal`, `rules/*.rules`, or the
  six large UI files whole. Use `hledger register -O csv` + filters.
- Money: `decimal.Decimal` only.
- Atomic writes (tempfile → fsync → rename) for any journal mutation:
  applies to `hl init`, reconciliation `cleared:` tagging, goal updates,
  rule audit auto-fixes.
- Python ≥ 3.11.
- No external dependencies in stdlib-only modules; web frontend extraction
  may introduce a build step but JS deps stay vendored.

---

## Acceptance for this step

This document constitutes the deliverable for Step 4 of the architecture
review plan. No feature code is written here; implementation is dispatched
to Phases 0–8 in `docs/architecture-plan.md`.
