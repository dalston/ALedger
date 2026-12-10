# Quick Data Entry

Add transactions manually from any TUI or the web dashboard. Manual entries are tagged `manual:true` so they survive future bank-CSV imports without becoming duplicates.

## Why use it

- Cash spending the bank never sees
- Splitting receipts before the import arrives
- Recording reimbursements, gifts, or transfers the same day
- Ad-hoc corrections without editing journal files by hand

## TUI keybindings

| Context | Key | Action |
|---|---|---|
| categories TUI | `a` | Open quick-entry modal (prefilled with today's date) |
| categories TUI | `A` | Same, prefilled from highlighted row's date/description |
| calendar TUI  | `a` | Open quick-entry modal with selected date prefilled |
| calendar TUI  | `A` | Open with date and account selection prefilled |
| classify TUI  | `a` / `A` | As above |
| any of above  | `u` | Undo last manual entry (50-deep ring) |

The modal captures: date, description, amount, expense account, asset/from account, optional note. Account fields autocomplete from journal history. The expense account is suggested from description matching against existing rules; press Tab to accept or type to override.

## Web dashboard

| Key | Action |
|---|---|
| `n` | Open Quick Entry side panel (edit-mode required) |
| `Ctrl+Enter` | Save and close |
| `Ctrl+Shift+Enter` | Save and continue (clear fields, keep panel open) |
| `Esc` | Close panel |

A toast appears for 30 seconds with an `[Undo]` link after each save. Use the panel's autocomplete `<datalist>` for description, category, and from-account fields. The live preview shows the journal text that will be written.

## What gets written

Every manual entry adds these tags to the description-line comment:

```
2026-04-30 Coffee with Sam  ; manual:true, source:manual
    expenses:food:coffee                      $5.50
    assets:bank:prosperity:YMaximum-x0697    $-5.50
```

If you supply a note, it becomes `note:VALUE`:

```
2026-04-30 Cash tip  ; manual:true, source:manual, note:valet at hotel
```

## Reconciliation policy

When a CSV import would later overlap a `manual:true` transaction, the reconcile policy in `etc/entry.yaml` decides what happens:

```yaml
entry:
  reconcile_manual: prompt    # prompt | replace | keep
```

| Value | Behaviour during `hl import` |
|---|---|
| `prompt` (default) | Review TUI flags the row `(MANUAL)` and shows `orig-note:` from the manual record; you confirm replace or skip per row |
| `replace` | Bank CSV row silently overwrites the manual placeholder (preserves any `note:` field as `orig-note:` in the new row's comment) |
| `keep` | Manual entry wins; the bank row is treated as a duplicate and skipped |

Non-manual overlaps (description match against an existing imported row) always skip — `reconcile_manual` only governs `manual:true` matches.

## Undo ring

The undo ring stores up to 50 manual commits per process. It survives within a single `hl` session — once you exit the TUI or restart the web server, prior entries can no longer be undone via the ring (they remain in the journal as ordinary transactions; remove with normal text-edit if needed).

## Limits and validation

| Field | Constraint |
|---|---|
| `date` | Valid ISO `YYYY-MM-DD` |
| `description` | Non-empty, no leading/trailing whitespace |
| `amount` | Positive `Decimal`, ≤ $1,000,000 |
| `expense_account` | Must look like an account path (`a:b:c…`) |
| `asset_account` | Defaults to primary bank account from config |

Errors render inline under the affected field; the Save button is disabled until the preview validates clean.

## See also

- `docs/keybindings.md` — full key index
- `docs/buildme/19-data-entry.md` — implementation spec
- `docs/budget-system/reconciling.md` — reconcile workflow
