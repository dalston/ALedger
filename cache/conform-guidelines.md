# Task: Bring Project Into Full Guidelines Conformance

Two categories of violations remain against the AGENTS.md guidelines. Fix both without breaking any functionality.

**Test command:** `cd /home/dalston/t/ledger && PYTHONPATH=lib python3 -m pytest tests/ -q`
**Expected baseline:** 3,405 passed, 9 skipped, 0 failures.

---

## 1. Replace `sys.exit()` Inside Function Bodies With `return` (20 modules)

The guideline states: `main()` **returns exit code, never calls `sys.exit()` internally**.

`sys.exit(main())` in the `if __name__ == "__main__"` guard is correct — leave those alone.

There are two patterns to fix:

### Pattern A: `sys.exit(N)` inside `main()` itself

These are simple — change `sys.exit(1)` to `return 1`, `sys.exit(0)` to `return 0`.

**Files (line numbers for reference — verify before editing):**

None of the 9 modules below have `sys.exit` directly in `main()`. All violations are in utility functions called by `main()` (Pattern B).

### Pattern B: `sys.exit(N)` inside utility/helper functions called from `main()`

These cannot just `return 1` because the caller doesn't expect an exit code. The correct fix is `raise SystemExit(N)` — this is functionally identical to `sys.exit(N)` but makes the control flow explicit and allows callers to catch it if needed. This is a minimal, safe change.

**Files and locations:**

| Module | Function | Lines | Notes |
|---|---|---|---|
| `hl_classify.py` | `parse_rules_file()` | 223 | `sys.exit(1)` → `raise SystemExit(1)` |
| `hl_classify.py` | `read_csv()` | 831 | same |
| `hl_classify.py` | `find_rules_files()` | 863 | same |
| `hl_classify.py` | `prompt_rules_selection()` | 883 | same |
| `hl_csv.py` | `resolve_journal()` | 229 | same |
| `hl_dedupe.py` | `parse_journal()` | 92 | same |
| `hl_latest.py` | `cmd_set()` | 173 | same |
| `hl_latest.py` | `cmd_catchup()` | 206 | same |
| `hl_latest.py` | `cmd_catchup()` | 217 | `sys.exit(result.returncode)` → `raise SystemExit(result.returncode)` |
| `hl_merge.py` | `parse_csv()` | 94 | `sys.exit(1)` → `raise SystemExit(1)` |
| `hl_overlap.py` | `parse_csv()` | 117 | same |
| `hl_overlap.py` | `parse_journal()` | 130 | same |
| `hl_preprocess.py` | `parse_csv()` | 247 | same |
| `hl_reconcile.py` | `parse_csv()` | 126 | same |
| `hl_reconcile.py` | `parse_journal_postings()` | 172 | same |
| `hl_rules_gen.py` | `extract_mappings()` | 292, 296, 301 | three catches in one function |
| `hl_rules_gen.py` | `parse_template_header()` | 536 | same |
| `hl_rules_gen.py` | `resolve_template()` | 579 | same |

**Special cases — these are NOT inside `main()` but are legitimate process-level exits:**

| Module | Function | Lines | Action |
|---|---|---|---|
| `hl_web.py` | `_start_daemon()` | 1052 | `raise SystemExit(1)` — this is in daemon startup, not `main()` |
| `hl_web.py` | `_start_daemon()` | 1076 | `raise SystemExit(0)` — daemon process exit after serve_forever |
| `hl_workflow_scheduler.py` | `_daemonize()` | 173, 176 | **LEAVE AS-IS** — these are `os.fork()` exits in a Unix daemonization routine. `sys.exit(0)` is the correct POSIX pattern after `fork()`. Do not change these. |
| `hl_ai_readline.py` | KeyboardInterrupt handler | 807 | `sys.exit(130)` → `raise SystemExit(130)` |

### Execution plan

For each file: read the relevant lines, replace `sys.exit(N)` with `raise SystemExit(N)` (preserving indentation), and move to the next. This is a mechanical text substitution. Do not change any surrounding code.

After all replacements, run the test suite once.

---

## 2. Narrow Remaining `except Exception:` Catches (4 modules, 10 occurrences)

The guideline states: **Specific exceptions only — bare `except:` is forbidden. Catch `OSError`, `FileNotFoundError`, etc.**

`except Exception:` is too broad. Narrow each to the specific exceptions that can actually be raised.

### `hl_ai.py:216` — curses cleanup in `__name__` guard

```python
except Exception:
    try:
        import curses
        curses.endwin()
    except (ImportError, curses.error):
        pass
    raise
```

This is a crash handler that restores the terminal before re-raising. The intent is to catch ANY exception to clean up curses. **Change to `except BaseException:`** — this is the correct pattern for cleanup-before-reraise (it already re-raises, so it's not swallowing anything). `BaseException` is more explicit about the intent than `Exception`.

### `hl_bank_download.py:903, 907, 911` — Playwright cleanup in `_cleanup()`

```python
def _cleanup(pw, browser, context):
    try:
        context.close()
    except Exception:
        ...
    try:
        browser.close()
    except Exception:
        ...
    try:
        pw.stop()
    except Exception:
        ...
```

Playwright objects can raise `Error` (playwright's base), `TimeoutError`, or generic `OSError`/`RuntimeError` during cleanup. Since these are best-effort cleanup calls that must not fail, **change to `except (OSError, RuntimeError, ValueError)`**. This covers Playwright's actual failure modes without catching programming errors like `TypeError` or `AttributeError`.

### `hl_bank_record.py:1158, 1163, 1168` — identical Playwright cleanup pattern

Same fix as `hl_bank_download.py`: **`except (OSError, RuntimeError, ValueError)`**.

### `hl_workflow_tui.py` — three locations

**Line 1359** (`_do_rename`):
```python
except Exception as exc:
    self._set_status(f'Error: {exc}')
```
The `store.rename()` call can raise `OSError`, `ValueError`, `KeyError`. **Change to `except (OSError, ValueError, KeyError) as exc:`**.

**Line 1482** (run thread):
```python
except Exception as exc:
    self.run_output.append(f'Error: {exc}')
```
This wraps `subprocess.run` and workflow execution. **Change to `except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:`**. Verify `subprocess` is already imported in this module.

**Line 1497** (log listing):
```python
except Exception:
    self.log_entries = []
```
This wraps `list_run_logs()` which does filesystem I/O. **Change to `except (OSError, ValueError):`**.

### Execution plan

For each file: read the relevant lines (narrow view, ~10 lines around each occurrence), make the substitution, move on. After all changes, run the test suite once.

---

## Verification

After both categories are complete, run the full test suite. All 3,405 tests must still pass. If any test fails, investigate and fix — the changes above should be purely behavioral-equivalent.

---

## Do NOT change

- `sys.exit(main())` in `if __name__ == "__main__"` guards (correct pattern)
- `sys.exit(0)` in `hl_workflow_scheduler.py:173,176` (Unix fork pattern)
- Any code not listed above
- Any test files
- Any documentation
