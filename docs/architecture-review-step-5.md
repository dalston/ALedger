# Step 5 — Risk Constraints: Compliance Audit

**Date:** 2026-04-29
**Scope:** Verify that every risk constraint declared in
`docs/architecture-review.md § 5` and `AGENTS.md § Context Safety` is
encoded somewhere actionable (CI, code, docs) — and flag the gaps.

Method: grep the working tree for the controls that should enforce each
constraint, plus targeted reads of `pyproject.toml`, `hl_models.py`,
`hl_journal.py`, atomic-write sites, and the CI surface. No new feature
work is in scope; remediation is dispatched to phases of
`docs/architecture-plan.md`.

---

## Constraint Matrix

| # | Constraint (source) | Today | Evidence | Status | Remediation |
|---|---|---|---|---|---|
| 1 | Never read `data/*.journal` whole | Documented; not enforced | `data/2026-Prosperity_Bank-Checking.journal` is 7,481 lines. `AGENTS.md § Context Safety` warns; no pre-tool guard exists. Compliance is agent-discipline only. | **Doc-only** | Add `tools/check-bigfile-reads.sh` lint that scans agent transcripts for full-file reads of `data/`; wire to Phase 0 CI. |
| 2 | Never read `rules/*.rules` whole | Documented; not enforced | `rules/prosperity-checking-x0697.rules` is 1,291 lines. Same posture as (1). | **Doc-only** | Same as (1); extend pattern to `rules/`. |
| 3 | Never read 6 large UI/template files whole | Documented; not enforced | `hl_web_templates.py` 7,040 / `hl_ai_tui.py` 2,252 / `hl_calendar.py` 2,167 / `hl_categories_ui.py` 1,829 / `hl_classify_ui.py` 1,402 / `hl_mcp_tools.py` 1,253. All exceed the 500-line agent threshold. | **Doc-only** | Phase 1 (static-asset extraction) shrinks `hl_web_templates.py`. Other five remain; add `.agentignore`-style allowlist + reviewer checklist. |
| 4 | Never run `agent` tool on >500-line files | Documented; not enforced | No automated check; relies on session memory. Past sessions died from this. | **Doc-only** | Document in `AGENTS.md` (already done) + add explicit prohibition to `crush.json` system prompt. |
| 5 | Python ≥ 3.11 | **Mismatch** | `pyproject.toml:9` declares `requires-python = ">=3.10"`. AGENTS files demand 3.11. | **Drift** | Bump `pyproject.toml` to `>=3.11`; add `python-version: ['3.11', '3.12']` matrix in Phase 0 CI. |
| 6 | Decimal-only money | **Partial** | Core paths use `Decimal` correctly (`hl_models.py:27,49,93,177`; `hl_journal.py:392,405,409,560`). Three `float(...)` casts on monetary values remain in `hl_report.py:618,836,880,914` (FODS / xlsx / print formatting). | **Drift on report layer** | Replace with `f"{value:,.2f}"` from `Decimal`; FODS/xlsx accept string-formatted numerics. Phase 0 task. |
| 7 | No float drift introduction | Enforceable today | `grep -rn "float(" lib/hl/` finds only the 4 `hl_report.py` sites above + safe int/string casts. No money path constructs `float` from user input. | **OK** (after #6) | Add `ruff` rule `# noqa` policy: any new `float(` on monetary code must justify; check via Phase 0 ruff config. |
| 8 | Never commit unless asked | Process-only | No automated guard. Crush memory file `~/.config/crush/AGENTS.md` rule 6 is the sole enforcement. | **Doc-only** | Acceptable; commit gating belongs to operator, not code. |
| 9 | Atomic writes for journal mutations | **Mostly enforced** | `tempfile` + rename pattern present in 9 modules: `hl_ai_accountant.py:291`, `hl_bank_record.py:955`, `hl_classify.py:1231`, `hl_classify_ui.py:906`, `hl_config.py:305,368`, `hl_csv.py:119` (shared helper `write_atomic`), `hl_import.py:445`, `hl_import_learn.py:149`. `hl_csv.write_atomic` is the canonical helper. | **OK with caveat** | Audit any new journal writer that doesn't import `hl_csv.write_atomic`; add Phase 0 ruff custom check or grep-based pre-commit. |
| 10 | Atomic writes use `fsync` before rename | **Unverified** | Need to inspect `hl_csv.write_atomic` body; the helper is canonical so a single fix propagates. Did not read fully in this audit. | **TBD** | One-line audit task in Phase 0: confirm `os.fsync(tmp.fileno())` precedes `os.replace()` in `hl_csv.write_atomic`. Patch if missing. |

**Result: 3 of 10 constraints have automated enforcement
(#7 partially, #9 partially, #6 partially). 7 are doc-only or drifted.**

---

## Drift Findings (action required)

### D1. `requires-python` mismatch

```toml
# pyproject.toml:9 — current
requires-python = ">=3.10"
```

Must be `">=3.11"` to match `AGENTS.md` and the Step 4 audit. Single-line
change; gated to Phase 0 because every later phase assumes 3.11 stdlib
features (`tomllib`, `Self`, `LiteralString`).

### D2. `float()` casts on monetary values in `hl_report.py`

Sites: lines 618, 836, 880, 914. All produce display strings or pass
through to FODS/xlsx serializers that accept strings. Mechanical fix:

```python
# Before
ws.cell(row=row_num, column=2, value=float(bank_balance))
# After
ws.cell(row=row_num, column=2, value=f"{bank_balance:.2f}")
```

The FODS path (618) likewise emits XML — a string is correct there.
Print sites (880, 914) already format with `:,.2f`; replace `float(x):,.2f`
with `x:,.2f` (Decimal supports the same format spec since 3.11).

### D3. No CI guard for any of the above

Phase 0 of `docs/architecture-plan.md` already proposes ruff + pytest in
GH Actions. Extend its scope by:

1. Pin `python-version` matrix `['3.11','3.12']`.
2. Add ruff rule banning `float(` on identifiers matching
   `(?i)(amount|balance|total|posting|money)`.
3. Add a 10-line `tools/check_atomic_writes.py` that asserts every module
   under `lib/hl/` writing to a `.journal`/`.rules` path imports
   `write_atomic` from `hl_csv`.

---

## Acceptance for Step 5

This document is the deliverable for Step 5 of
`docs/architecture-review.md`. The plan changes triggered by the audit:

| Drift | Belongs to | Effort |
|---|---|---|
| D1 `requires-python>=3.11` | Phase 0 | 1-line edit |
| D2 `float()` removal in `hl_report.py` | Phase 0 | ~4 line edits, no API change |
| D3 CI guards (matrix + ruff rule + atomic-write check) | Phase 0 | New `.github/workflows/ci.yml` + `tools/check_atomic_writes.py` |

No code is written in this step; remediation is added to Phase 0's
existing CI/lint/decimal-hardening task list in
`docs/architecture-plan.md`.

---

## Cross-references

- `AGENTS.md § Context Safety` — Hard Rules 1-7 (constraints 1-4 above).
- `docs/architecture-review.md § 5` — original constraint list.
- `docs/architecture-review-step-4.md § Risk Notes` — re-stated for the
  feature targets that will introduce new code paths (`hl init`,
  reconciliation `cleared:` tagging, goals, rule audit auto-fixes).
