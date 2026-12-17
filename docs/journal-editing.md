# Files editing — web + console IDE

(Journal editing: view renamed Journal -> Files Dec 17, 2026.)

No-prose reference. Copy-paste blocks only.

## Commands

```bash
aledger edit                  # nvim (fallback vim): tree + quickfix
aledger edit FILE             # FILE under $ALEDGER_DATA
aledger edit --organization H # narrow root to one organization
aledger lint                  # lint only (see --help)
aledger lint --fix            # auto-fix date order, then lint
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

## Web Files view

```bash
aledger web
# Browser: http://127.0.0.1:8080/files (old /journal redirects there)
```

| Item | Value |
|---|---|
| Shortcut | `9` (nav: Files; narrow widths: Nerd Font glyphs, labels in tooltip/aria) |
| URL | `/files` canonical; `/journal` 303-redirects (query kept); `/journal/ignore\|revoke\|vimrc\|vim-wasm/*` aliases |
| Editor | vim.wasm (rhysd/vim.wasm, unmodified) or fallback editor |
| Layout | file tree left + editor + quickfix bottom (same as console) |
| vim.wasm sourcing | npm `vim-wasm@0.0.13` (Vim licence, ~2 MB), pinned jsDelivr CDN via same-origin proxy `/files/vim-wasm/*`; vendored copy in `web/static/vim-wasm/` takes precedence (offline); optional `ALEDGER_VIM_WASM_SHA256_<FILE>` pins enforced |
| Headers | COOP/COEP/CORP on `/files*` (+ `/journal*` alias) routes only (SharedArrayBuffer) |
| Fallback | no SharedArrayBuffer / CDN failure / phone: built-in editor, aligned line numbers (bold current line), square block cursor, highlighting, vim subset (normal/insert/visual `v`/`V`, hjkl, dd/yy/p, marks, registers, `:w`), banner states why |
| ACL | raw file access = organization owner/editor only; viewer: no nav entry, 403 |
| Secrets | shown locked in tree, never read/written (see SECURITY.md) |
| Save | date-order auto-fix (below) + atomic + timestamped `.bak` + re-lint; broken save allowed verbatim, errors banner + quickfix refresh |
| Ignore errors | error page button / session cookie; degraded banner + Revoke; cleared on logout, never persisted |

## Web editor keys, cursor, line numbers

| Item | Behaviour |
|---|---|
| Line numbers | gutter/highlight/text share one font-size + integer line-height (`--journal-*` in `journal.css`); each number is a block exactly one line tall, so numbers stay beside their lines at any depth/scroll. vim.wasm: `number` + `cursorline` |
| Cursor | square block in every mode. Fallback: overlay block (solid normal/visual, outlined insert), native caret hidden. vim.wasm: `guicursor=...:block` in the generated vimrc |
| Current line | its gutter number is bold (fallback `.cur-line`; vim.wasm `CursorLineNr` bold, no line wash) |
| Visual | `v` charwise, `V` linewise, `Ctrl+V` block (vim.wasm; fallback maps it to charwise). Fallback operators: `y` yank, `d`/`x` delete, `c` change, `o` swap ends, `Esc`/`v`/`V` exit; registers (`"ay`) work |
| Focus | vim.wasm reads keys on its hidden input: click the editor (or open a file) and it refocuses. If keys seem dead after clicking tree/toolbar, click the editor once |
| Global shortcuts | journal page loads no global-shortcut scripts (`keys.js`/`app.js`/`interact.js`); nothing steals keys while the editor is focused |

### Ctrl keys in the browser (vim.wasm + fallback)

vim.wasm **does** support Ctrl: it reads DOM `keydown` events
(`ctrlKey` included) on its hidden input and forwards them to
Vim. While the editor is focused, ALedger `preventDefault()`s
the Ctrl combos Vim uses — without stopping propagation, so
Vim still receives them and the browser does not act instead:

| Captured (browser action suppressed, Vim gets the key) | Browser action avoided |
|---|---|
| `Ctrl+R` redo, `Ctrl+V` visual-block, `Ctrl+D`/`Ctrl+U` half-page, `Ctrl+O`/`Ctrl+I` jump list, `Ctrl+[` Esc | reload, paste, bookmark, view-source, open-file |
| `Ctrl+A`/`Ctrl+X` increment/decrement, `Ctrl+E`/`Ctrl+Y` scroll, `Ctrl+F`/`Ctrl+B` page, `Ctrl+G`, `Ctrl+H`, `Ctrl+J`, `Ctrl+K`, `Ctrl+L`, `Ctrl+P` completion, `Ctrl+S` save | select-all, cut, find, address bar, print, save-page |

**Cannot be captured** — the browser/OS reserve these before
(or regardless of) `keydown`; `preventDefault()` has nothing
to act on. This is a browser limit, not a vim.wasm limit:

| Reserved | Taken by |
|---|---|
| `Ctrl+W` (Vim window prefix), `Ctrl+T`, `Ctrl+N`, `+Shift` variants | close tab / new tab / new window (Chrome/Edge/Firefox; exact set varies by browser/OS) |
| `Ctrl+Tab`, `Ctrl+PageUp/PageDown` | tab switching |
| `Ctrl+Shift+I/J/C`, `F11`, `F12` | devtools / fullscreen |
| OS combos (`Alt+Tab`, `Ctrl+Alt+Del`, …) | operating system |

Workarounds for `Ctrl+W` window commands in web Vim: use
`:wincmd h/l/j/k`, `:split`/`:vsplit`, or click the window.
(The Keyboard Lock API could trap reserved combos, Chromium
fullscreen only; deliberately not used — it would also trap
the way out of the tab.) In the fallback editor the same
policy applies, plus `Ctrl+R` redo and `Ctrl+D`/`Ctrl+U`
half-page are implemented there.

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

Format: `file:line:col: severity: message` (quickfix).
Messages never embed amounts, descriptions, or raw lines.

| File | Checks (codes) |
|---|---|
| `*.journal` | `journal-parse`, `journal-unbalanced`, `journal-bad-date`, `journal-bad-account`, `journal-bad-amount`, `journal-amount-spacing`, `journal-orphan-posting`, `journal-no-postings`, `journal-single-posting`, `journal-balancing-postings`, `journal-duplicate-include`, `journal-include-missing/outside`, `journal-uncategorized` (warning), `journal-undeclared-account/commodity` (warning), `journal-future-date` (info) |
| budget `*.journal` | same + `journal-period`, `journal-budget-amount` (`~` blocks, no balance requirement) |
| `*.rules` | `rules-parse`, `rules-bad-pattern`, `rules-bad-account`, `rules-duplicate`, `rules-shadowed`, `rules-duplicate-default`, `rules-unknown-header/field`, `rules-fields`, `rules-date-format`, `rules-no-default` (info) |
| `*.yaml` | `yaml-parse`, `yaml-duplicate-key`, `yaml-unknown-key` (known config files), `yaml-shape` |
| `*.csv` | `csv-ragged-row`, `csv-duplicate/empty-header`, `csv-bad-date/amount`, `csv-empty-date`, `csv-unmapped` (info) |
| `*.json`/`*.toml` | `json-parse`, `toml-parse` |
| `*.md` | none (no linting) |
| locked/binary | `locked-file`, `binary-content` |

Never lint findings: `$0.00` postings/transactions; out-of-order dates.

## Date-order auto-fix

David: "categories" ordered by date — interpreted as transactions/entries.

| Item | Behaviour |
|---|---|
| When | Files editor save · `aledger lint --fix` · console save (`:make`/BufWritePost runs `lint --fix`, buffer reloads) |
| Order | stable sort by date within runs between pinned segments (directives/includes/standalone comments); nothing crosses a pinned segment (`apply account`/`alias`/`D` scoping safe) |
| Undated | periodic `~` / automated `=` entries group at end of their run, stable |
| Comments | directly above a header: move with it; standalone/section: pinned |
| Report | info `journal-reordered`: "reordered N transactions" — never error/warning |
| Safety | backup first + atomic write; re-lint + line-multiset + re-parse/balance verify before write; any lint error (corrupt input) or verify failure: file untouched (save still allowed verbatim) |
| Already ordered | byte-identical, no write, no backup |

## `--ignore-errors` semantics

| Item | Behaviour |
|---|---|
| Scope | one editor session only |
| Flag file | `~/.cache/aledger/edit-ignore-errors.json` (root, start, pid) |
| Visible | statusline + title `[ALEDGER:IGNORING-ERRORS]`, startup message |
| Effect | no auto-jump; opens FILE/`main.journal`; quickfix still shown |
| Lint | never suppressed: `:make`, save re-lint, `--lint-only` exit 1 |
| Revoke | editor exit (auto), or `aledger edit --no-ignore-errors` |
| Web | separate session cookie (`aledger-ignore-errors`, no expiry); degraded banner + Revoke; cleared on logout; editor always reachable |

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
