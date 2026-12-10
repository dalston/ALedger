# 18 — Record Mode: Guided Browser Config Capture

## Feature Description

A guided, interactive mode for `hl download` that walks the user through
their bank's website in a visible browser, captures selectors and
navigation steps as the user interacts, and writes a complete, replayable
config file — eliminating the manual CSS selector discovery that is
currently the hardest part of setting up automated bank downloads.

The user never writes a selector by hand. Instead, Record Mode opens a
headed Playwright browser, prompts the user through phases in the
terminal ("Navigate to the login page and press Enter"), listens to
page events as the user interacts, and translates those interactions into
the YAML config that `hl download` already consumes.

## Status

**Implemented.** Available as `hl record` (alias `bank-record`) via `lib/hl/hl_bank_record.py`.

## Why It Matters

Setting up `hl download` for a new bank currently requires:

1. Open Playwright Inspector or browser DevTools
2. Navigate the bank site manually
3. Right-click elements → Copy Selector for each field
4. Transcribe 8–10 selectors into `etc/import.yaml` as a JSON-flavored dict
5. Build the `nav_steps` list by trial and error
6. Debug mismatches with `--headed --slow-mo --dry-run` iterations

This is a 30–60 minute process that demands front-end debugging skill.
Record Mode reduces it to a single 5-minute guided walkthrough with zero
CSS knowledge required.

It also enables **per-institution config files** — each bank/account pair
gets its own YAML file under `etc/{institution}/`, supporting organizations
with accounts at multiple banks without selector collisions in a single
monolithic config block.

## What Already Exists

| Component | Status | Relevance |
|-----------|--------|-----------|
| `lib/hl/hl_bank_download.py` | Implemented | Consumes the config Record Mode generates |
| `etc/import.yaml` `download:` block | Active | Current single-bank config location |
| `DEFAULT_SELECTORS` (10 keys) | In module | Defines the selector schema to populate |
| `_load_bank_config_yaml()` | In module | Parses the YAML format we must output |
| Playwright `page.on()` event API | Available | Provides click/navigation event hooks |
| Playwright `page.locator()` | Available | Generates selectors from element handles |
| `load_bank_config()` path resolution | In module | Needs extension to find per-institution files |

## Dependencies

- **Python 3.10+**
- **Playwright** (`pip install playwright && playwright install chromium`)
- **PyYAML** (`pip install pyyaml`)
- Existing `hl_bank_download` module (consumes generated config)

## CLI Interface

Record Mode is a flag on the existing download command, not a separate
subcommand, because it produces config *for* the download command and
shares its infrastructure (Playwright launch, config loading, cleanup).

```
Usage: hl download --record [options]

Guided browser session that captures selectors and navigation steps
for a new bank, then writes a replayable config file.

Options:
  --record                Enable record mode (guided config capture)
  --institution NAME      Institution short name (e.g. "prosperity")
  --account NAME          Account short name (e.g. "checking-0697")
  --output-config PATH    Override default config output path
  --timeout SEC           Page navigation timeout in seconds (default: 60)
  --slow-mo MS            Add delay between actions in ms (default: 100)
  -v, --verbose           Enable debug-level logging
  --dry-run               Run capture but don't write config file
  -h, --help              Show this help and exit

Examples:
  hl download --record --institution prosperity --account checking-0697
  hl download --record --institution chase --account visa-4521 --dry-run
  hl download --record --output-config etc/mybank.yaml
```

### Flag Interactions

| Flag | Effect in Record Mode |
|------|----------------------|
| `--record` | Enables guided capture (mutually exclusive with `--begin`) |
| `--institution` + `--account` | Determines output path: `etc/{institution}/{account}.yaml` |
| `--output-config` | Overrides the institution/account path convention |
| `--headed` | Implied and forced (record mode is always visible) |
| `--begin` / `--end` | Ignored — record mode captures config, not transactions |
| `--dry-run` | Previews generated YAML to stdout without writing |

If `--institution` and `--account` are not provided and `--output-config`
is not set, the user is prompted interactively for both values.

## Guided Interaction Flow

Record Mode uses a **phase-based guided approach**. The terminal displays
instructions; the user acts in the browser; the tool captures what
happened. Each phase has a clear entry prompt, capture logic, and
completion condition.

### Phase Overview

```
Phase 1 — Bank URL         User pastes or navigates to the login page
Phase 2 — Login Fields     User clicks username, password, submit
Phase 3 — MFA (optional)   User identifies MFA field if present
Phase 4 — Post-Login Nav   User clicks through to the export page
Phase 5 — Export Fields     User identifies date fields and download button
Phase 6 — Review & Save    Tool displays captured config, user confirms
```

### Phase 1 — Bank URL

```
══════════════════════════════════════════════════════════
  Record Mode — Phase 1/6: Bank URL
══════════════════════════════════════════════════════════

  A browser window has opened.

  Navigate to your bank's login page, then press Enter here.
  Or paste the URL directly: █
```

**Capture logic:**

- Read `page.url` when user presses Enter
- Store as `bank_url`
- Validate it's HTTPS (warn if HTTP)

### Phase 2 — Login Fields

```
══════════════════════════════════════════════════════════
  Record Mode — Phase 2/6: Login Fields
══════════════════════════════════════════════════════════

  Click on each field IN ORDER. After each click, press Enter here
  to confirm.

  1. Click the USERNAME field...  [Enter to confirm]
```

After Enter:

```
     ✓ Captured: input#txtUsername
  2. Click the PASSWORD field...  [Enter to confirm]
```

After Enter:

```
     ✓ Captured: input#txtPassword
  3. Click the LOGIN/SUBMIT button...  [Enter to confirm]
```

After Enter:

```
     ✓ Captured: input#btnLogin[type="submit"]

  Now log in normally (type credentials and submit).
  Press Enter when you reach the next page.
```

**Capture logic:**

- Before each sub-step, attach a one-shot `page.on("click")` listener
  that records the target element
- Extract the best selector for the clicked element (see Selector
  Extraction Strategy below)
- Map captures to: `username_field`, `password_field`, `login_button`
- After the user logs in, check if the page URL changed — if login was
  skipped (auto-authenticated), mark login selectors as `optional: true`

### Phase 3 — MFA (if applicable)

```
══════════════════════════════════════════════════════════
  Record Mode — Phase 3/6: MFA Challenge
══════════════════════════════════════════════════════════

  Did the bank present an MFA/2FA challenge?

  [y] Yes — click the code input field, then press Enter
  [n] No  — press Enter to skip
  [?] █
```

If yes:

```
  Click the MFA CODE INPUT field...  [Enter to confirm]
     ✓ Captured: input#otp
  Click the MFA SUBMIT button...  [Enter to confirm]
     ✓ Captured: button#verify
```

**Capture logic:**

- Same click-listener approach as Phase 2
- Map to `mfa_field` and `mfa_submit`
- If skipped, these keys are omitted from the generated config (module
  defaults handle absent MFA gracefully)

### Phase 4 — Post-Login Navigation

```
══════════════════════════════════════════════════════════
  Record Mode — Phase 4/6: Navigate to Export Page
══════════════════════════════════════════════════════════

  You're now logged in. Navigate to the page where you can
  export/download transactions as CSV.

  Click each link or button to get there. After EACH click,
  press Enter here so the recorder captures it.

  Ready — click the first link...  [Enter to confirm]
```

After each Enter:

```
     ✓ Step 1: a.nav-link:has-text("Accounts")
  Click the next link (or press 'd' if you're done)...  [Enter to confirm]
```

```
     ✓ Step 2: a:has-text("Transaction History")
  Click the next link (or press 'd' if you're done)...  █
```

User types `d` + Enter:

```
     ✓ Navigation complete (2 steps captured)
```

**Capture logic:**

- Continuous click listener, appending each to the `nav_steps` list
- For each step, also record the URL before and after to detect
  page-load navigations vs. SPA client-side transitions
- User signals completion with `d` (done)
- If user presses `d` immediately (zero steps), `nav_steps` is `[]`

### Phase 5 — Export Page Fields

```
══════════════════════════════════════════════════════════
  Record Mode — Phase 5/6: Export Page Fields
══════════════════════════════════════════════════════════

  You should now be on the export/download page.

  1. Click the START DATE field...  [Enter to confirm]
     ✓ Captured: input#FromDate

  2. Click the END DATE field...  [Enter to confirm]
     ✓ Captured: input#ToDate

  3. What date format does this bank use?
     [1] MM/DD/YYYY (default)
     [2] DD/MM/YYYY
     [3] YYYY-MM-DD
     [4] Custom (you type the strftime pattern)
     [?] █
```

After date format:

```
  4. Click the DOWNLOAD/EXPORT button...  [Enter to confirm]
     ✓ Captured: input#DownloadCSV[value="Export"]
```

**Capture logic:**

- Same click-listener approach for `begin_date`, `end_date`,
  `download_button`
- Date format mapped to strftime string:
  `1` → `%m/%d/%Y`, `2` → `%d/%m/%Y`, `3` → `%Y-%m-%d`
- Custom option accepts raw strftime pattern with validation

### Phase 6 — Review & Save

```
══════════════════════════════════════════════════════════
  Record Mode — Phase 6/6: Review & Save
══════════════════════════════════════════════════════════

  Captured configuration:

  ┌─────────────────┬──────────────────────────────────────────┐
  │ bank_url        │ https://www.prosperitybankusa.com/SignIn  │
  │ bank_username   │ (prompted at runtime)                    │
  │ bank_date_format│ %m/%d/%Y                                 │
  ├─────────────────┼──────────────────────────────────────────┤
  │ username_field  │ input#txtUsername                         │
  │ password_field  │ input#txtPassword                        │
  │ login_button    │ input#btnLogin[type="submit"]             │
  │ mfa_field       │ (none — skipped)                         │
  │ begin_date      │ input#FromDate                            │
  │ end_date        │ input#ToDate                              │
  │ download_button │ input#DownloadCSV[value="Export"]         │
  ├─────────────────┼──────────────────────────────────────────┤
  │ nav_steps       │ 1. a.nav-link:has-text("Accounts")       │
  │                 │ 2. a:has-text("Transaction History")      │
  └─────────────────┴──────────────────────────────────────────┘

  Output file: etc/prosperity/checking-0697.yaml

  [w] Write config file
  [r] Redo a phase (enter phase number)
  [q] Quit without saving
  [?] █
```

On `w`:

```
  ✓ Config written to etc/prosperity/checking-0697.yaml

  To download transactions:
    hl download --begin 2026-03-01 --config etc/prosperity/checking-0697.yaml
```

On `r`:

```
  Which phase? (1-5): █
```

Jumps back to the selected phase, preserving captures from other phases.

## Config Output Format

### Per-Institution File

Record Mode generates a standalone YAML file at
`etc/{institution}/{account}.yaml`:

```yaml
# Bank download config for Prosperity Bank — YMaximum checking x0697
# Generated by: hl download --record
# Date: 2026-03-11
#
# Usage:
#   hl download --begin 2026-03-01 --config etc/prosperity/checking-0697.yaml
# ---

download:
  bank_url: "https://www.prosperitybankusa.com/SignIn.aspx"
  bank_username: ""
  bank_date_format: "%m/%d/%Y"

  selectors:
    username_field: "input#txtUsername"
    password_field: "input#txtPassword"
    login_button: "input#btnLogin[type='submit']"
    begin_date: "input#FromDate"
    end_date: "input#ToDate"
    download_button: "input#DownloadCSV[value='Export']"
    login_error: ".error-message"

  nav_steps:
    - "a.nav-link:has-text('Accounts')"
    - "a:has-text('Transaction History')"
```

### Schema Compatibility

The generated file uses the exact same `download:` key structure that
`_load_bank_config_yaml()` already parses. No changes to the existing
config loader are needed for single-file usage with `--config`.

Keys that the user skipped (e.g., MFA) are omitted — the module's
`DEFAULT_SELECTORS` fill in placeholders, and the runtime `is_visible`
checks handle their absence gracefully.

### Integration with `etc/import.yaml`

For users who want `hl download` to work without `--config`, the main
`import.yaml` can reference a per-institution file:

```yaml
# etc/import.yaml
download:
  config: etc/prosperity/checking-0697.yaml
```

This requires a small extension to `load_bank_config()`: if the
`download:` block contains a `config:` key, delegate to loading that
file instead. This is the only change to the existing config loader.

Alternatively, for single-bank organizations, Record Mode can write directly
to the `download:` block in `etc/import.yaml` (if `--output-config` is
not specified and `--institution`/`--account` are not provided). The user
is prompted to choose:

```
  Where should the config be saved?

  [1] etc/prosperity/checking-0697.yaml  (per-institution file)
  [2] etc/import.yaml download: block    (overwrite current config)
  [?] █
```

## Selector Extraction Strategy

Generating reliable, readable CSS selectors from clicked elements is
critical. The recorder uses a priority-ranked strategy:

### Selector Priority

| Priority | Strategy | Example | When |
|----------|----------|---------|------|
| 1 | `#id` | `#txtUsername` | Element has a unique, non-generated ID |
| 2 | `[data-testid]` | `[data-testid="login-btn"]` | Test attribute present |
| 3 | `[name]` on inputs | `input[name="username"]` | Form field with name attr |
| 4 | Playwright `getByRole()` text | `button:has-text("Sign In")` | Button/link with stable text |
| 5 | Type + class | `input.form-control.login-user` | Stable class names |
| 6 | Full CSS path | `form.login > div:nth-child(2) > input` | Last resort |

### ID Filtering

Auto-generated IDs (e.g., `#ember-1234`, `#react-select-3-input`,
`#j_id_5f`) are detected by pattern matching and demoted to priority 6.
Known patterns:

- Numeric suffixes on framework prefixes: `ember-`, `react-`, `j_id_`
- UUIDs: `[a-f0-9]{8}-` patterns
- Very long IDs (>40 chars) with random-looking segments

### Frame Detection

If the clicked element is inside an `<iframe>`:

1. Detect the frame via `element.owner_frame()`
2. Capture the frame selector (e.g., `iframe[name="login"]`)
3. Prefix the element selector: `iframe[name="login"] >> input#username`
4. Store frame context in the config:

```yaml
selectors:
  login_frame: "iframe[name='login']"
  username_field: "input#username"  # within login_frame
```

The download module's `_login()` function would need to check for a
`login_frame` selector and switch to `page.frame_locator()` before
filling fields. This is a targeted enhancement to one function.

### Selector Validation

After capturing each selector, the recorder immediately tests it:

```python
count = page.locator(selector).count()
if count == 0:
    warn("Selector matched 0 elements — may be stale")
elif count > 1:
    warn(f"Selector matched {count} elements — may be ambiguous")
```

If validation fails, the user is prompted to retry or accept the selector
as-is.

## How Record Mode Integrates with Existing Download

### No Changes Required to Core Download Flow

The existing `download_csv()` function and all its sub-functions
(`_login`, `_navigate_to_export`, `_set_dates_and_download`) consume
selectors and nav_steps as plain dicts/lists. Record Mode produces
exactly these data structures as YAML. The integration is purely at the
config layer.

### Changes to Existing Code

| File | Change | Scope |
|------|--------|-------|
| `lib/hl/hl_bank_download.py` | Add `--record`, `--institution`, `--account`, `--output-config` to `_build_parser()` | CLI args only |
| `lib/hl/hl_bank_download.py` | Add `record_mode()` orchestration function | New function, ~150 lines |
| `lib/hl/hl_bank_download.py` | Add `_capture_click()`, `_extract_selector()`, `_generate_config_yaml()` helpers | New private functions |
| `lib/hl/hl_bank_download.py` | Extend `main()` with `if args.record:` branch | ~10 lines in existing function |
| `lib/hl/hl_bank_download.py` | Extend `load_bank_config()` to handle `config:` delegation | ~8 lines in existing function |
| `tests/test_bank_download.py` | New `TestRecordMode` test class | ~15 new tests |

### Estimated Module Growth

Current `hl_bank_download.py`: ~670 lines. Record mode adds ~300–400
lines (new functions, not modifications to existing ones). Total: ~1,000
lines — well within project norms.

## Implementation Specification

### New Functions

#### `record_mode()` — Orchestrator

```python
def record_mode(
    institution: str,
    account: str,
    output_config: Path | None = None,
    timeout: int = 60,
    slow_mo: int = 100,
    dry_run: bool = False,
) -> Path | None:
    """Run guided browser config capture.

    Opens a headed browser, walks the user through phases via terminal
    prompts, captures selectors and navigation steps, and writes a
    YAML config file.

    Returns:
        Path to the written config file, or None if dry_run.

    Raises:
        BankDownloadError: If Playwright is unavailable or browser fails.
    """
```

Internally calls phase functions in sequence, accumulating a
`CapturedConfig` dataclass.

#### `CapturedConfig` — Data Container

```python
@dataclasses.dataclass
class CapturedConfig:
    """Holds all values captured during a record session."""
    bank_url: str = ""
    bank_date_format: str = "%m/%d/%Y"
    selectors: dict[str, str] = dataclasses.field(default_factory=dict)
    nav_steps: list[str] = dataclasses.field(default_factory=list)
    login_optional: bool = False
```

#### `_capture_click()` — Click Event Listener

```python
def _capture_click(page: Any, prompt: str, timeout: int = 0) -> str:
    """Wait for user to click an element, return its CSS selector.

    Attaches a one-shot click event listener via page.evaluate().
    Blocks in the terminal until the user presses Enter to confirm,
    then reads the last-clicked element and extracts a selector.

    Args:
        page: Playwright Page object.
        prompt: Text to display in the terminal.
        timeout: Max seconds to wait (0 = no limit).

    Returns:
        CSS selector string for the clicked element.
    """
```

Implementation approach: inject a small JS snippet via
`page.evaluate()` that adds a `document.addEventListener("click", ...)`
storing the last clicked element's attributes in a `window.__hl_record`
variable. After the user presses Enter in the terminal, read back
`window.__hl_record` via `page.evaluate()` and run it through
`_extract_selector()`.

#### `_extract_selector()` — Selector Generation

```python
def _extract_selector(element_info: dict[str, Any]) -> str:
    """Generate the best CSS selector for an element.

    Uses the priority-ranked strategy documented in the spec:
    #id > [data-testid] > input[name] > :has-text() > .class > full path.

    Args:
        element_info: Dict with keys: tag, id, name, classes, text,
                      data_testid, css_path, frame (optional).

    Returns:
        CSS selector string.
    """
```

#### `_generate_config_yaml()` — Config Writer

```python
def _generate_config_yaml(
    config: CapturedConfig,
    institution: str,
    account: str,
) -> str:
    """Render CapturedConfig as a YAML string.

    Produces the same schema consumed by _load_bank_config_yaml().
    Includes a descriptive header comment with institution name,
    generation date, and usage example.

    Returns:
        Complete YAML file content as a string.
    """
```

Uses string formatting (not `yaml.dump()`) to produce clean,
human-readable output with comments — matching the style of
`etc/import.yaml.example`.

#### Phase Functions

Each phase is a private function returning its captured data:

```python
def _phase_bank_url(page: Any) -> str: ...
def _phase_login_fields(page: Any) -> tuple[dict[str, str], bool]: ...
def _phase_mfa(page: Any) -> dict[str, str]: ...
def _phase_navigation(page: Any) -> list[str]: ...
def _phase_export_fields(page: Any) -> tuple[dict[str, str], str]: ...
def _phase_review(config: CapturedConfig, output_path: Path, dry_run: bool) -> Path | None: ...
```

### JavaScript Click Capture Snippet

Injected into the page at the start of each capture sub-step:

```javascript
(() => {
    window.__hl_record = null;
    document.addEventListener("click", (e) => {
        const el = e.target;
        window.__hl_record = {
            tag: el.tagName.toLowerCase(),
            id: el.id || null,
            name: el.getAttribute("name") || null,
            type: el.getAttribute("type") || null,
            classes: [...el.classList],
            text: (el.textContent || "").trim().slice(0, 80),
            data_testid: el.getAttribute("data-testid") || null,
            value: el.getAttribute("value") || null,
            frame: el.ownerDocument !== document ? true : null,
        };
    }, { capture: true, once: false });
})();
```

The `capture: true` flag ensures the listener fires even if the bank's
JavaScript calls `stopPropagation()`. The `once: false` allows the user
to click multiple times if they miss-click — only the last click before
Enter is used.

### Auto-Auth Detection

During Phase 2, after the user types credentials and presses Enter:

```python
# Check if we're still on the login page
current_url = page.url
login_url = config.bank_url

if _urls_differ_significantly(current_url, login_url):
    # User navigated away — login worked (or was skipped)
    pass

# Also check if username field is still visible
if not page.locator(config.selectors["username_field"]).is_visible(timeout=2000):
    logger.info("Login form not found — may be auto-authenticated")
    config.login_optional = True
```

This mirrors the fix already applied to `_login()` and ensures the
generated config accounts for banks that sometimes skip authentication
(cached sessions, SSO, etc.).

## Error Handling

| Scenario | Behavior |
|----------|----------|
| Playwright not installed | Helpful install message, exit 1 |
| User closes browser mid-session | Detect `BrowserContext` disconnect, clean exit with partial progress saved |
| Selector validation fails (0 matches) | Warn and prompt: retry or accept |
| Selector validation ambiguous (N>1) | Warn with count, suggest refinement, allow accept |
| Element is inside iframe | Detect frame, capture frame selector, note in config |
| Bank uses SPA (no URL changes) | Nav steps still captured via click listener; URL-based detection skipped |
| Ctrl-C during any phase | Catch `KeyboardInterrupt`, offer to save partial config, clean browser exit |
| Non-TTY stdin | Refuse to run (record mode is inherently interactive) |
| Output directory doesn't exist | Create `etc/{institution}/` with `os.makedirs(exist_ok=True)` |
| Output file already exists | Prompt: overwrite, backup (.bak), or cancel |
| `etc/import.yaml` missing | Skip the `config:` delegation prompt, write per-institution file only |
| Invalid institution/account name | Reject names with path separators or special characters |

## Testing Strategy

### Unit Tests (~15 new tests)

| Test Class | Count | What It Tests |
|------------|-------|---------------|
| `TestCapturedConfig` | 3 | Dataclass defaults, field types, login_optional flag |
| `TestExtractSelector` | 5 | Priority ranking, ID filtering, frame detection, ambiguity |
| `TestGenerateConfigYaml` | 3 | YAML output format, header comments, schema compatibility |
| `TestRecordModeArgs` | 4 | `--record` flag, mutual exclusivity with `--begin`, institution/account validation |

### Integration Tests (manual, requires headed browser)

1. `hl download --record --institution test --account demo --dry-run`
   — Verify all 6 phases complete, YAML printed to stdout, no file written
2. `hl download --record --institution prosperity --account checking-0697`
   — Full guided session against real bank, verify config file written
3. Feed generated config back:
   `hl download --begin 2026-03-01 --config etc/prosperity/checking-0697.yaml --dry-run`
   — Verify the generated config is consumed without errors
4. Test Ctrl-C at each phase boundary — verify clean exit and no orphan browser
5. Test with a bank that auto-authenticates — verify `login_optional` detection

### Mocking Strategy

Record Mode's testable surface is the selector extraction and config
generation logic. The interactive phase functions depend on a live
Playwright page and terminal input, so they are tested manually or via
integration tests.

```python
def test_extract_selector_prefers_id():
    info = {"tag": "input", "id": "username", "name": "user",
            "classes": ["form-control"], "text": "", "data_testid": None}
    assert _extract_selector(info) == "#username"

def test_extract_selector_skips_generated_id():
    info = {"tag": "input", "id": "ember-1234", "name": "user",
            "classes": [], "text": "", "data_testid": None}
    assert _extract_selector(info) == "input[name='user']"

def test_generate_config_roundtrips():
    """Generated YAML is parseable by _load_bank_config_yaml()."""
    config = CapturedConfig(
        bank_url="https://bank.example.com/login",
        selectors={"username_field": "#user", "password_field": "#pass"},
        nav_steps=["a:has-text('Export')"],
    )
    yaml_str = _generate_config_yaml(config, "example", "checking")
    parsed = yaml.safe_load(yaml_str)
    assert parsed["download"]["bank_url"] == config.bank_url
    assert parsed["download"]["selectors"]["username_field"] == "#user"
    assert parsed["download"]["nav_steps"] == ["a:has-text('Export')"]
```

## Open Questions

These should be resolved during implementation:

1. **SPA navigation detection** — When the bank is a single-page app
   and URL doesn't change between nav steps, should the recorder track
   DOM mutations as confirmation that a step succeeded? Or is the
   click-listener approach sufficient?

2. **Alternative selector presentation** — Should the recorder show the
   user 2–3 selector candidates and let them pick, or always use the
   highest-priority match? The latter is simpler and correct 90% of the
   time; the former adds complexity for edge cases.

3. **Config migration** — For users upgrading from a single `download:`
   block in `import.yaml` to per-institution files, should Record Mode
   offer to migrate the existing config? Or is that a separate task?

4. **Multiple accounts at same bank** — Per-institution directories
   naturally support this (`etc/prosperity/checking-0697.yaml`,
   `etc/prosperity/savings-1234.yaml`). But should `hl download` without
   `--config` auto-discover all configs in `etc/*/` and prompt which
   account to use?

## Files Created/Modified

| File | Action | Description |
|------|--------|-------------|
| `lib/hl/hl_bank_download.py` | Modified | Add `--record` flag, `record_mode()`, capture/extraction helpers |
| `tests/test_bank_download.py` | Modified | Add `TestCapturedConfig`, `TestExtractSelector`, `TestGenerateConfigYaml`, `TestRecordModeArgs` |
| `etc/{institution}/{account}.yaml` | Created (at runtime) | Per-institution config generated by record mode |
| `docs/bank-download.md` | Modified | Add Record Mode section to user-facing docs |
| `etc/import.yaml.example` | Modified | Add `config:` delegation key example in `download:` block |

## Priority

**Medium.** Record Mode is a usability enhancement — the current manual
selector discovery works but is painful. It does not block any other
feature. However, it significantly lowers the barrier for multi-bank
organizations and new users.

### Prerequisites

- Spec 28 (bank download) — **done**
- Stable `hl download` with YAML config — **done**

### Implementation Order

1. `CapturedConfig` dataclass and `_extract_selector()` (testable in isolation)
2. `_generate_config_yaml()` with round-trip test
3. JS click capture snippet and `_capture_click()`
4. Phase functions (1 through 6)
5. `record_mode()` orchestrator
6. CLI integration (`--record` flag in `_build_parser()` and `main()`)
7. `load_bank_config()` delegation via `config:` key
8. User-facing documentation update
