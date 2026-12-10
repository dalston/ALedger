# Categorizing Transactions

How to assign expense categories — automatically with rules, interactively with the TUI, or in bulk with AI.

---

## Four Ways to Categorize

| Method | When to Use | Command |
|---|---|---|
| **Rules** (automatic) | Recurring merchants you've seen before | `hl recategorize` |
| **TUI** (interactive) | One-off transactions, browsing, exploring | `hl categories` |
| **AI** (assisted) | Bulk categorization of CSV data | `hl classify` |
| **Web** (visual) | Browser-based editing, batch updates | `hl web` |

---

## Finding Uncategorized Transactions

After importing, some transactions won't match any rule and land in `expenses:uncategorized`:

```bash
# List uncategorized transactions
hledger reg expenses:uncategorized

# Count them
hledger reg expenses:uncategorized | wc -l
```

---

## Method 1: Rules (Automatic)

Rules in `rules/prosperity.rules` match merchant names to categories. When you import, these run automatically.

### Adding a New Rule

If "COSTCO WHOLESALE" keeps showing up as uncategorized, add a rule:

```
if COSTCO
 account2 expenses:food:grocery
```

Then re-apply rules to existing transactions:

```bash
# Preview changes
hl recategorize -s data/2026.journal -r rules/prosperity.rules --dry-run

# Apply changes (creates backup automatically)
hl recategorize -s data/2026.journal -r rules/prosperity.rules
```

### Generating Rules from History

If you've manually categorized many transactions, generate rules automatically:

```bash
# Generate rules from your journal's transaction history
hl rules-generate -f main.journal -o rules/prosperity.rules --dry-run

# Compare generated rules against current rules
hl rules-diff rules/prosperity.rules rules/prosperity.rules.new
```

---

## Method 2: Interactive TUI (`hl categories`)

The categories TUI lets you browse, search, and categorize transactions visually.

### Launch It

```bash
# Show all transactions
hl categories

# Show only uncategorized
hl categories --uncategorized

# Show a specific month
hl categories -b 2026-01 -e 2026-02

# Show a specific category
hl categories --account expenses:food
```

### Keyboard Shortcuts

| Key | Action |
|---|---|
| `↑`/`↓` or `j`/`k` | Navigate transactions |
| `/` | Search (by description, amount, or `#category`) |
| `Space` | Select/deselect transaction |
| `c` | Set category for selected transactions |
| `.` | Apply the last-used category again |
| `n` | Jump to next uncategorized transaction |
| `N` | Jump to previous uncategorized transaction |
| `*` | Select all uncategorized transactions |
| `Tab` | Switch between list and tree views |
| `E` | Open transaction in your `$EDITOR` |
| `q` | Quit |

### Search Syntax

- `walmart` — find transactions with "walmart" in the description
- `#food` — find transactions categorized under `food`
- `#food walmart` — combine category and description filters

### Typical Workflow

1. Launch: `hl categories --uncategorized`
2. Press `n` to jump to the first uncategorized transaction
3. Read the description — decide which category fits
4. Press `c`, type the category (e.g., `expenses:food:dining`), press Enter
5. Press `n` for the next one, or `.` to apply the same category
6. Repeat until done
7. Press `q` to quit

---

## Method 3: AI-Assisted (`hl classify`)

For bulk categorization of CSV files before import, using a local LLM:

```bash
# Classify a CSV using AI (requires Ollama running locally)
hl classify import/export_20260301.csv -r rules/prosperity.rules --dry-run

# Show only uncategorized entries
hl classify import/export_20260301.csv -r rules/prosperity.rules --show-uncategorized
```

This matches merchants against existing rules first, then uses AI for the rest.

**Note**: Requires [Ollama](https://ollama.ai/) with the `qwen2.5:3b` model (or specify `--model`).

---

## Method 4: Web Dashboard (`hl web`)

The web dashboard provides a browser-based interface for viewing and recategorizing transactions.

### Launch It

```bash
# Start and open in browser
hl web open

# Or start in the background
hl web start --daemon
```

### Categorization Features

- **Single transaction**: Click a transaction's category to change it inline
- **Batch update**: Select multiple transactions and recategorize them at once
- **Rename category**: Rename an account across all transactions in the journal
- **Edit fields**: Update date, description, amount, or account on any transaction

All changes write directly to the journal file. The dashboard auto-reloads after edits.

See [reference/hl-web.md](reference/hl-web.md) for the full API endpoint reference.

---

## Account Hierarchy Quick Reference

When assigning categories, use the existing hierarchy:

```
expenses:food:grocery          Supermarkets, bulk stores
expenses:food:dining           Restaurants, fast food
expenses:food:coffee           Coffee shops
expenses:housing:mortgage      Monthly mortgage payment
expenses:housing:maintenance   Home repairs
expenses:utilities:electric    Electric bill
expenses:utilities:water       Water/sewer
expenses:utilities:phone       Cell phone
expenses:utilities:internet    Internet service
expenses:transportation:fuel   Gas stations
expenses:health:medical        Doctor visits, hospital
expenses:health:pharmacy       Prescriptions, drugstore
expenses:shopping:online       Amazon, online retailers
expenses:shopping:clothing     Clothing stores
expenses:children:activities   Kids' sports, lessons
expenses:giving:church         Tithing, church giving
expenses:subscriptions:streaming:*   Netflix, Hulu, etc.
```

For the full list: `hledger accounts expenses`

---

## Best Practices

1. **Categorize weekly** — don't let uncategorized transactions pile up
2. **Add rules for recurring merchants** — categorize once, apply forever
3. **Use specific categories** — `expenses:food:grocery` not just `expenses:food`
4. **When unsure, use the TUI** — you can see context and browse before deciding
5. **Re-run recategorize after adding rules** — catches historical transactions too

---

## See Also

- [reference/hl-categories.md](reference/hl-categories.md) — full TUI reference
- [reference/hl-recategorize.md](reference/hl-recategorize.md) — batch re-categorization
- [reference/hl-classify.md](reference/hl-classify.md) — AI classification
- [reference/hl-web.md](reference/hl-web.md) — web dashboard and API
- [reference/hl-rules-generate.md](reference/hl-rules-generate.md) — auto-generate rules
- [Rules Files](file-formats/rules-files.md) — rules file format deep dive
