
# hl download — Automated Bank CSV Export

> **Module**: `lib/hl/hl_bank_download.py` (667 lines)
> **Aliases**: `hl download`, `hl bank-download`
> **Type**: Processing (CLI + library)
> **Requires**: [Playwright](https://playwright.dev/python/) with Chromium

Uses Playwright to log into your bank's online portal, navigate to the transaction export page, set a date range, and download a CSV file — all from the command line. The password is prompted interactively on every run and never stored.

---

## Quick Start

```bash
# Install Playwright (one-time)
pip install playwright
playwright install chromium

# Configure your bank (see Configuration below)
vim etc/import.yaml

# Download March 2026 transactions
hl download --begin 2026-03-01

# Download a specific date range
hl download --begin 2026-02-01 --end 2026-02-28

# Preview without downloading (test your selectors)
hl download --begin 2026-03-01 --headed --dry-run --slow-mo 500
```

After a successful download the tool prints the next step:

```
[OK] CSV ready for import: import/export_20260301.csv

  Next steps:
    hl import -f import/export_20260301.csv
```

---

## How It Works

```
┌──────────────────────┐
│  hl download         │  You run this
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Read etc/import.yaml│  Load URL, username, selectors, nav steps
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Prompt for password │  Interactive only — never stored on disk
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Launch Chromium     │  Headless by default, --headed for debug
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Log in              │  Fill username/password, click submit
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Handle MFA          │  If bank shows OTP field, prompt for code
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Navigate to export  │  Click through nav_steps selectors
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Set dates & export  │  Fill begin/end dates, click download
└──────────┬───────────┘
           │
┌──────────▼───────────┐
│  Save CSV            │  Written to import/ (or --output dir)
└──────────────────────┘
```

---

## CLI Reference

```
hl download --begin YYYY-MM-DD [OPTIONS]
```

### Required

| Flag | Description |
|------|-------------|
| `--begin DATE` | Start date for the export (YYYY-MM-DD) |

### Optional

| Flag | Default | Description |
|------|---------|-------------|
| `--end DATE` | today | End date for the export (YYYY-MM-DD) |
| `--output DIR` | `import/` | Directory to save the downloaded CSV |
| `--url URL` | import.yaml | Bank login URL (overrides config) |
| `--username USER` | import.yaml | Bank username (overrides config) |
| `--date-format FMT` | import.yaml | strftime format for date fields (e.g. `%m/%d/%Y`) |
| `--selectors JSON` | import.yaml | JSON string of CSS selectors (overrides config) |
| `--nav-steps JSON` | import.yaml | JSON array of navigation selectors (overrides config) |
| `--headed` | off | Run browser visibly (for MFA, debugging, selector discovery) |
| `--slow-mo MS` | 0 | Delay between browser actions in milliseconds |
| `--timeout SEC` | 30 | Page navigation timeout in seconds |
| `--dry-run` | off | Log in and navigate but skip the actual download |
| `--config PATH` | `etc/import.yaml` | Path to import.yaml config file |
| `-v, --verbose` | off | Enable debug-level logging |
| `--version` | — | Print version and exit |

### Value Resolution Order

Each setting is resolved in priority order — the first non-empty value wins:

1. CLI argument (`--url`, `--username`, etc.)
2. Environment variable (`BANK_URL`, `BANK_USERNAME`)
3. Config file (`etc/import.yaml` under the `download:` key)
4. Interactive prompt (URL and username only; password is always prompted)

---

## Configuration

Bank download settings live in `etc/import.yaml` under the `download:` key. See `etc/import.yaml.example` for a fully commented template.

```bash
# First-time setup
cp etc/import.yaml.example etc/import.yaml
vim etc/import.yaml
```

### Config Structure

All download settings are nested under the top-level `download:` key:

```yaml
# etc/import.yaml (relevant sections)

downloads_dir: ~/Downloads          # also used as default --output

download:
  bank_url: "https://www.yourbank.com/login"
  bank_username: "jsmith"
  bank_date_format: "%m/%d/%Y"

  selectors:
    username_field: "#user"
    password_field: "#pass"
    login_button: "button[type=submit]"

  nav_steps:
    - 'a:has-text("Accounts")'
    - 'a:has-text("Transaction History")'
    - "#export-link"
```

### Config Keys

| YAML Path | Example | Description |
|-----------|---------|-------------|
| `download.bank_url` | `https://www.yourbank.com/login` | Login page URL |
| `download.bank_username` | `jsmith` | Online banking username |
| `download.bank_date_format` | `%m/%d/%Y` | strftime format for date input fields |
| `download.selectors` | `{username_field: "#user"}` | Mapping of CSS selectors (see below) |
| `download.nav_steps` | `['a:has-text("Accounts")']` | List of click targets after login |
| `downloads_dir` | `~/Downloads` | Default output directory for downloaded CSV |

### CSS Selectors

`download.selectors` is a YAML mapping. Any key you omit falls back to the built-in default:

| Key | Default | Purpose |
|-----|---------|---------|
| `username_field` | `#username` | Username input field |
| `password_field` | `#password` | Password input field |
| `login_button` | `#login-submit` | Login submit button |
| `mfa_field` | `#otp-input` | MFA/OTP code input (blank = no MFA) |
| `mfa_submit` | `#otp-submit` | MFA submit button |
| `begin_date` | `#start-date` | Start date input on the export page |
| `end_date` | `#end-date` | End date input on the export page |
| `download_button` | `#export-csv` | CSV download/export button |
| `login_error` | `.error-message` | Error message element (checked after login) |

### Navigation Steps

`download.nav_steps` defines the clicks needed to get from the post-login dashboard to the CSV export page. Each entry is a CSS selector. The tool clicks each one in order, waiting for the page to finish loading between steps.

```yaml
download:
  nav_steps:
    - 'a:has-text("Accounts")'
    - 'a:has-text("Transaction History")'
    - "#export-link"
```

If your bank's export page is the landing page after login, leave this as an empty list or omit it entirely.

---

## Discovering Selectors for Your Bank

The fastest way to find the right CSS selectors is to run in headed + dry-run mode with a slow-motion delay:

```bash
hl download --begin 2026-01-01 --headed --dry-run --slow-mo 500 -v
```

This opens a visible Chromium window so you can:

1. Watch the tool navigate to the login page
2. Open **DevTools** (F12) while the browser is running
3. Right-click any element → **Inspect** → note its `id`, `class`, or build a CSS selector
4. Copy selectors into `download.selectors` in `etc/import.yaml`
5. Identify the clicks needed after login and add them to `download.nav_steps`

Iterate until `--dry-run` reaches the export page without errors, then remove `--dry-run` to perform the actual download.

---

## MFA / Two-Factor Authentication

If the bank presents an MFA challenge after login, the tool detects the `mfa_field` selector and prompts you in the terminal:

```
[WARN] Bank is requesting a verification code.
  Check your phone or email for the one-time code.
  Enter verification code: ______
```

This requires `--headed` or at minimum a visible browser if the MFA page includes a CAPTCHA. For code-only MFA (SMS/email), headless mode works fine — just enter the code when prompted.

If your bank does not use MFA, leave `mfa_field` at its default or omit it from the selectors. The tool will skip MFA detection automatically.

---

## Security Notes

- The password is **never stored** on disk, in config, or in environment variables — it is prompted via `getpass` on every run.
- The browser runs in an **ephemeral context** (no cookies, history, or cache persist between runs).
- The session is fully cleaned up (browser closed, Playwright stopped) even if an error occurs.
- The password variable is explicitly cleared in memory after use.
- Stdin must be a TTY — the tool refuses to run in a piped/automated context.

---

## Library API

The module can be imported directly:

```python
from hl.hl_bank_download import download_csv, load_bank_config

cfg = load_bank_config()  # reads etc/import.yaml
path = download_csv(
    username="jsmith",
    password=password,
    begin=date(2026, 3, 1),
    end=date(2026, 3, 31),
    bank_url=cfg["bank_url"],
    output_dir=Path("import"),
    selectors=cfg["selectors"],
    nav_steps=cfg["nav_steps"],
)
```

### Public Exports

| Name | Type | Description |
|------|------|-------------|
| `download_csv(...)` | function | Main entry point — log in, navigate, download CSV, return file path |
| `load_bank_config(config_path)` | function | Load and merge config from `etc/import.yaml` |
| `BankDownloadError` | exception | Base exception for all download errors |
| `LoginError` | exception | Authentication failed (bad credentials or locked account) |
| `ExportError` | exception | CSV download could not be completed |
| `main(argv)` | function | CLI entry point — returns exit code |

---

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `Playwright is required but not installed` | `pip install playwright && playwright install chromium` |
| `Login failed` | Check `bank_url`, `username_field`, `password_field`, `login_button` selectors. Run with `--headed --slow-mo 1000` to watch. |
| MFA prompt but no code received | Some banks throttle codes — wait and retry. Ensure `mfa_field` selector is correct. |
| Navigation steps fail (timeout) | Run `--headed --dry-run -v` to see which step stalls. Adjust `download.nav_steps`. Increase `--timeout`. |
| Date fields not filling correctly | Check `bank_date_format` matches what the bank expects. Inspect the date inputs with DevTools. |
| Download times out | Increase `--timeout`. Some banks generate the CSV server-side and it can take a while. |
| `Password must be entered interactively` | Don't pipe stdin — the tool requires a TTY for security. |
| `--begin is after --end` | Ensure begin date is before end date. `--end` defaults to today. |

---

## Fits in the Pipeline

`hl download` is the optional first step in the import pipeline:

```
hl download  →  hl preprocess  →  hl overlap  →  hl import  →  hl categories
```

The CSV lands in `import/` and is ready for `hl import -f import/<file>.csv`, which matches it to a rules file, converts it to journal entries, and archives the CSV.
