# hl download

Download bank CSV exports via browser automation.

## Synopsis

```
hl download [OPTIONS]
hl bank-download [OPTIONS]
```

## Description

Automates CSV export from online banking using Playwright browser automation. Logs in, navigates to the export page using configured CSS selectors, sets the date range, and downloads the CSV to the import directory.

The password is never stored — it is prompted interactively on every run.

## Options

| Flag | Description |
|---|---|
| `--begin DATE` | Start date, YYYY-MM-DD (required unless `--record`) |
| `--end DATE` | End date, YYYY-MM-DD (default: today) |
| `--output DIR` | Download directory (default: `import/`) |
| `--url URL` | Bank login URL (overrides config) |
| `--username USER` | Bank username (overrides config) |
| `--date-format FMT` | Date format for bank fields (overrides config, e.g. `%m/%d/%Y`) |
| `--selectors JSON` | JSON string of CSS selectors (overrides config) |
| `--nav-steps JSON` | JSON array of navigation selectors (overrides config) |
| `--headed` | Run browser visibly (useful for MFA or debugging) |
| `--slow-mo MS` | Delay between browser actions in milliseconds |
| `--timeout SEC` | Page navigation timeout in seconds (default: 30) |
| `--dry-run` | Log in and navigate but don't download |
| `--config PATH` | Path to import.yaml config file |
| `-v`, `--verbose` | Enable debug-level logging |
| `--record` | Launch guided record mode to capture bank selectors |
| `--institution NAME` | Institution name for record mode config file |
| `--account NAME` | Account name for record mode config file |

## Record Mode

Record mode (`--record`) launches an interactive session to capture CSS selectors for a new bank. A visible browser opens and you manually perform each step — the tool records the selectors for future automated downloads.

```bash
hl download --record --institution prosperity --account checking
```

The captured selectors are saved to the import config for subsequent automated runs. Use `--institution` and `--account` to name the resulting config section.

## Examples

```bash
# Download March transactions
hl download --begin 2026-03-01

# Download a specific date range
hl download --begin 2026-02-01 --end 2026-02-28

# Visible browser for MFA
hl download --begin 2026-03-01 --headed

# Preview without downloading
hl download --begin 2026-03-01 --dry-run -v

# Record selectors for a new bank
hl download --record
hl download --record --institution prosperity --account checking
```

## Configuration

Reads from `etc/import.yaml` under the `download:` key:

```yaml
download:
  bank_url: "https://online.example.com/login"
  bank_username: "jane.doe"
  bank_date_format: "%m/%d/%Y"
  selectors:
    username: "#username"
    password: "#password"
    login_button: "#login-btn"
    date_begin: "#start-date"
    date_end: "#end-date"
    export_button: "#export-csv"
  nav_steps:
    - "#accounts-menu"
    - "#checking-account"
    - "#export-link"
```

| Key | Description |
|---|---|
| `bank_url` | Login page URL |
| `bank_username` | Online banking username |
| `bank_date_format` | strftime format for date input fields (default: `%m/%d/%Y`) |
| `selectors` | Dict of CSS selectors for login, date, and export elements |
| `nav_steps` | Ordered list of CSS selectors to click after login to reach the export page |

CLI flags override config values when both are provided.

## Dependencies

Requires [Playwright](https://playwright.dev/python/) (`pip install playwright && playwright install chromium`).

## See Also

[Importing Transactions](../importing.md), [hl import](hl-import.md), [hl preprocess](hl-preprocess.md)
