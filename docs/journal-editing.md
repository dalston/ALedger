# Journal editing — web + console IDE

No-prose reference. Copy-paste blocks only.

## Commands

```bash
aledger edit                  # nvim (fallback vim): tree + quickfix
aledger edit FILE             # FILE under $ALEDGER_DATA
aledger edit --organization H # narrow root to one organization
aledger lint                  # lint only (see --help)
aledger edit --lint-only      # quickfix lines; exit 1 on errors
aledger edit --print-vimscript  # generated session script; exit 0
aledger edit --ignore-errors  # degraded session (below)
aledger edit --no-ignore-errors # revoke flag, no editor
```

| Item | Value |
|---|---|
| Root | `$ALEDGER_DATA` (default `~/.aledger`); `--organization H` narrows |
| Editor | `nvim` > `vim`; `$EDITOR` honoured only if it names nvim/vim |
| Neither installed | coded `editor` error + install hint |
| Layout | file tree left (netrw), main file centre, quickfix bottom |
| Opens at | FILE arg, else first lint error, else `main.journal` |
| Auto-jump | first error (`cc N`), unless `--ignore-errors` |
| Syntax | `share/vim/` (in-repo, no plugin downloads) |
| Session files | cache dir (`~/.cache/aledger`): script, backup, swap, undo |
| Secrets | `.web-token`, `users.yaml`, `.env`, `*.pem`, `*.key`: hidden, refused |

## Web Journal view

```bash
aledger web
# Browser: http://127.0.0.1:8080/ -> Journal view
```

| Item | Value |
|---|---|
| Editor | vim.wasm (same `share/vim/` runtime as console) |
| Layout | file tree + editor + quickfix (same as console) |
| vim.wasm sourcing | TBD (slice B: vendored build + licence note here) |
| ACL | raw file access = organization owner/editor only; viewer read-only |
| Secrets | never listed, never served (see SECURITY.md) |

## Shortcuts (console + web vim)

| Keys | Action |
|---|---|
| `:make` / `:AledgerLint` | re-run lint, refresh quickfix |
| save (`:w`) | re-lint automatically (BufWritePost) |
| `:copen` / `:cclose` | quickfix open / close |
| `:cnext` / `:cprev` | next / previous lint item |
| `:cc N` | jump to quickfix item N |
| `:cfirst` / `:clast` | first / last lint item |
| `<Enter>` in quickfix | jump to item |
| `<C-w>h/l/j/k` | move between tree / editor / quickfix |
| `:Lexplore` | toggle file tree |
| `ma` / `` `a `` | set mark a / jump to mark a |
| `"ayy` / `"ap` | yank to register a / paste register a |
| `:tabnew FILE` / `gt` | new tab / next tab |
| `:vsplit FILE` / `:split FILE` | vertical / horizontal split |
| `:vertical diffsplit FILE` | vimdiff against FILE |
| `:diffoff` | end diff mode |

## Lint rules per file type

Codes: TBD — final code names land with `services/lint.py`
(slice A); categories below are the contract surface.
Format: `file:line:col: severity: message` (quickfix).

| File | Checks |
|---|---|
| `*.journal` | parse errors, unbalanced transactions, bad dates, unknown accounts (declared), amount/commodity format, directive syntax (`account`/`commodity`/`P`/`D`/`include`), include targets exist, posting indentation |
| budget `*.journal` | same as journal + periodic rule (`~ monthly`) syntax |
| `*.rules` | directive names/values (`skip`/`fields`/`date-format`/`account1`/`account2`…), `if`/`endif` balance, assignment indentation (1 space), account values, regex compiles |
| `*.yaml` | YAML parses (vim built-in syntax) |
| `*.csv` | header/field count, date format (vim built-in syntax) |
| `*.md` | none / minimal (vim built-in syntax) |

## `--ignore-errors` semantics

| Item | Behaviour |
|---|---|
| Scope | one editor session only |
| Flag file | `~/.cache/aledger/edit-ignore-errors.json` (root, start, pid) |
| Visible | statusline + title `[ALEDGER:IGNORING-ERRORS]`, startup message |
| Effect | no auto-jump; opens FILE/`main.journal`; quickfix still shown |
| Lint | never suppressed: `:make`, save re-lint, `--lint-only` exit 1 |
| Revoke | editor exit (auto), or `aledger edit --no-ignore-errors` |
| Web/CLI | flag file is the shared signal; web honours same file (TBD slice B) |

## Recovery: `422 bad-journal line 735: cannot parse line`

```bash
aledger edit --lint-only
# organizations/<id>/journal/main.journal:735:1: error: cannot parse line
aledger edit
# opens at line 735, quickfix bottom, tree left
```

| Step | Action |
|---|---|
| 1 | read line 735 + neighbours (`735G`, `zz`) |
| 2 | common causes: multi-line CSV description pasted raw, missing date, posting not indented, stray text |
| 3 | fix or comment out (`;` prefix), `:w` |
| 4 | quickfix refreshes on save; `:cnext` until empty |
| 5 | verify: `aledger check` (exit 0) |
| 6 | undo path: backup in `~/.cache/aledger/backup/`, `u` in editor |
| 7 | still stuck: `aledger edit --ignore-errors` to work elsewhere; errors stay listed |

## Syntax runtime (`share/vim/`)

```bash
# Console: automatic via `aledger edit` (runtimepath += share/vim)
# Standalone vim/nvim:
set runtimepath+=~/path/to/ALedger/share/vim
# Override discovery:
ALEDGER_VIM_RUNTIME=~/path/to/ALedger/share/vim aledger edit
```

| File | Covers |
|---|---|
| `syntax/hledger.vim` | dates, status, codes, accounts, amounts/commodities, `@`/`@@`, `=` assertions, comments, directives, `~` periodic, `=` auto rules |
| `syntax/aledger-rules.vim` | directives, `if`/`endif` + regex, assignments, `%field`, accounts |
| `ftdetect/aledger.vim` | `*.journal`/`*.hledger`/`*.ledger`, `*.rules` |
| `ftplugin/*.vim` | commentstring, indent (journal 4, rules 1), lint-on-save hook |
| yaml/csv/markdown | vim built-ins |
