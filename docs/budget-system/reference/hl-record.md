# hl record

Guided browser session to capture bank navigation steps for automated CSV download.

## Synopsis

```
hl record [OPTIONS]
```

## Description

Opens a Playwright-controlled browser and walks through a guided session to capture CSS selectors and navigation steps for a bank website. The captured steps are written to a YAML config file that `hl download` can replay to automate CSV export.

The password is never stored — it is prompted interactively on each `hl download` run.

## Options

| Flag | Description |
|---|---|
| `--institution NAME` | Institution short name (e.g. `prosperity`) |
| `--account NAME` | Account short name (e.g. `checking-0697`) |
| `--output-config PATH` | Override default config output path |
| `--timeout SEC` | Page navigation timeout in seconds (default: 60) |
| `--slow-mo MS` | Delay between browser actions in ms (default: 100) |
| `--dry-run` | Run capture but print YAML instead of writing file |
| `-v`, `--verbose` | Enable debug-level logging |
| `--version` | Show version and exit |

## Prerequisites

- Python `playwright` package installed
- Chromium browser: `playwright install chromium`

## Output

Writes a YAML config file (default: `etc/<institution>/<account>.yaml`) containing:

- Login page URL and credential field selectors
- Navigation steps to reach the CSV export page
- Date range input selectors
- Download button selectors

## Examples

```bash
# Record steps for a bank account
hl record --institution prosperity --account checking-0697

# Preview config without writing
hl record --dry-run

# Custom output path
hl record --output-config etc/mybank.yaml

# Use the generated config with hl download
hl download --begin 2026-03-01 --config etc/prosperity/checking-0697.yaml
```

## See Also

[hl-download](hl-download.md), [hl](hl.md)
