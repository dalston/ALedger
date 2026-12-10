# 16 — Testing Infrastructure

76 test files in `tests/` using pytest. Current status: 3,405 tests passing, 9 skipped.

---

## Running Tests

```bash
cd /home/dalston/t/ledger && PYTHONPATH=lib python3 -m pytest tests/ -q
```

The `PYTHONPATH=lib` is required so that `from hl import ...` resolves correctly.

---

## Fixtures (`tests/conftest.py`)

```python
# ~147 lines

def import_bin_script(name: str):
    """Import a bin/ script as a module for testing."""

@pytest.fixture
def project_root() -> Path:
    """Return the project root directory."""

@pytest.fixture
def sample_bank_csv(tmp_path: Path) -> Path:
    """Create a sample Prosperity Bank CSV file for testing."""

@pytest.fixture
def sample_bank_csv_duplicate(tmp_path: Path) -> Path:
    """Create a CSV with duplicate transactions."""

@pytest.fixture
def sample_journal(tmp_path: Path) -> Path:
    """Create a sample hledger journal file."""

@pytest.fixture
def sample_rules_file(tmp_path: Path) -> Path:
    """Create a sample CSV import rules file."""

@pytest.fixture
def sample_latest_file(tmp_path: Path) -> Path:
    """Create a sample latest-downloads tracking file."""
```

All fixtures use `tmp_path` — never write to the real project directory.

---

## Test File Organisation

Each test file corresponds to one or more source modules. Files are named `test_*.py`.

### Core Module Tests

| Test File | Module(s) | Tests |
|-----------|-----------|-------|
| `test_models.py` | `hl_models` | Transaction, Posting data classes |
| `test_filter.py` | `hl_filter` | Query parsing, transaction filtering |
| `test_rules_parser.py` | `hl_rules_parser` | Rules file parsing, account1 fallback |
| `test_pipeline.py` | `hl_pipeline` | Pipeline orchestration |
| `test_config.py` | `hl_config` | Config loading |

### Import Pipeline Tests

| Test File | Module(s) |
|-----------|-----------|
| `test_import.py` | `hl_import` |
| `test_import_account.py` | `hl_import_account` |
| `test_import_archive.py` | `hl_import_archive` |
| `test_import_categorize.py` | `hl_import_categorize` |
| `test_import_config.py` | `hl_import_config` |
| `test_import_config_filenames.py` | `hl_import_config` (filename patterns) |
| `test_import_detect.py` | `hl_import_detect` |
| `test_import_learn.py` | `hl_import_learn` |
| `test_import_overlap_check.py` | `hl_overlap` |
| `test_import_pipeline.py` | `hl_import_pipeline` |
| `test_import_review.py` | `hl_import_review` |
| `test_import_rules.py` | `hl_import_rules` |
| `test_import_tui.py` | `hl_import_tui` |
| `test_import_writer.py` | `hl_import_writer` |

### TUI Tests

| Test File | Module(s) |
|-----------|-----------|
| `test_hledger_categories_ui.py` | `hl_categories_ui` (134 tests) |
| `test_workflow_tui.py` | Multi-module TUI workflows (242 tests) |
| `test_tui.py` | Launcher TUI (`hl_tui`) |
| `test_calendar.py` | `hl_calendar` |
| `test_navigation.py` | Cross-module navigation (38 tests) |
| `test_themes.py` | `hl_themes` |

### AI Tests

| Test File | Module(s) |
|-----------|-----------|
| `test_ai.py` | `hl_ai`, `hl_ai_engine` |
| `test_ai_markdown.py` | `hl_ai_markdown` (50 tests) |
| `test_sysmon.py` | `hl_ai_sysmon` |
| `test_ping.py` | AI endpoint ping |

### Processing Tests

| Test File | Module(s) |
|-----------|-----------|
| `test_dedupe_journal.py` | `hl_dedupe` |
| `test_merge_csvs.py` | `hl_merge` |
| `test_csv_preprocess.py` | `hl_preprocess` |
| `test_overlap.py` | `hl_overlap` |
| `test_reconcile.py` | `hl_reconcile` |
| `test_recategorize.py` | `hl_recategorize` |
| `test_journal_diff.py` | `hl_journal_diff` |
| `test_csv_rules_diff.py` | `hl_rules_diff` (75 tests) |
| `test_rules_gen.py` | `hl_rules_gen` |
| `test_forecast.py` | `hl_forecast` |
| `test_budget.py` | `hl_budget` |
| `test_expert.py` | `hl_expert` |
| `test_completions.py` | `hl_completions` |
| `test_classify.py` | `hl_classify` |

### MCP Tests

| Test File | Module(s) |
|-----------|-----------|
| `test_mcp_server.py` | `hl_mcp_server` |
| `test_mcp_tools.py` | `hl_mcp_tools` |
| `test_mcp_chart.py` | `hl_mcp_chart` |
| `test_mcp_hledger.py` | `hl_mcp_hledger` |
| `test_mcp_file.py` | `hl_mcp_file` |
| `test_mcp_docs.py` | `hl_mcp_docs` |
| `test_mcp_obsidian.py` | `hl_mcp_obsidian` |
| `test_mcp_web.py` | `hl_mcp_web` |

### Web Tests

| Test File | Module(s) |
|-----------|-----------|
| `test_web.py` | `hl_web` |
| `test_web_api.py` | `hl_web_api` |
| `test_web_dashboard.py` | Web integration |

---

## Testing Patterns

### What to Test

- Parser round-trips (parse → serialise → parse)
- CLI argument handling and exit codes
- Edge cases (empty input, missing files, malformed data)
- Error paths (file not found, permission denied)
- Decimal precision (never use `float` for money)
- Tool dispatch (correct tool selected for input)

### What to Skip

- Third-party tool internals (hledger itself)
- TUI rendering details (curses drawing)
- Trivial getters with no logic

### Common Patterns

```python
# Fixture for temporary files
def test_something(tmp_path):
    journal = tmp_path / "test.journal"
    journal.write_text("2026-01-01 Test\n  expenses:food  $10\n  assets:bank\n")
    result = parse_journal(str(journal))
    assert len(result) == 1

# Mocking curses for TUI tests
@patch("hl.hl_curses_ui.init_colors")
@patch("hl.hl_curses_ui.enable_mouse")
def test_tui_init(mock_mouse, mock_colors):
    ...

# CLI exit code testing
def test_cli_help():
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
```
