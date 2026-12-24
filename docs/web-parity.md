# Web parity — original POC (`main` / `lib/hl/`) vs new `aledger web`

Goal (David, 2026-12-11): adopt all usability + appearance of the
original proof of concept. Parity first; net-new features and
usability enhancements come later. Legacy code was read in
≤50-line slices only — never run, never copied wholesale.

Sources inventoried:

| File | Lines | Role |
|---|---:|---|
| `lib/hl/hl_web_templates.py` | 7,355 | SPA HTML/CSS/JS |
| `lib/hl/hl_web.py` | 1,601 | server + routes |
| `lib/hl/hl_web_api.py` | 1,292 | API data builders |
| `lib/hl/hl_themes.py` (web part) | ~110 | `WEB_THEMES` palettes |

## Look and feel (matched)

| Original | New |
|---|---|
| Monospace UI, 13px/1.5, JetBrains Mono → Fira Code → Cascadia → SF Mono → Consolas | Same stack (`static/themes.css`) |
| Dark theme default: bg `#1e1e2e`, surface `#252536`, raised `#2d2d44`, fg `#cdd6f4`, muted `#9399b2`, dim `#6c7086`, border `#45475a` | Exact |
| Light theme: bg `#f5f5f5`, surface `#fff`, fg `#1e1e2e`, blue `#1e66f5`, green `#40a02b`, red `#d20f39` | Exact |
| Slate theme (original) | Replaced by **forest**: deep-green bg `#12241a`, moss surface `#1a3022`, raised `#243d2b`, fg `#e6f0e2`, canopy-sky blue `#8fc7e8`, leaf green `#9fd67a`, bark-amber cursor `#e8b45a`. A stored `slate` preference migrates to `forest` (theme.js, written back). Cycle dark → light → forest |
| Accents green/red/cyan/blue/yellow/magenta/orange/teal per theme | Exact |
| Radius 6px / 10px, transition 150ms | Exact |
| Inverted status header (status-bg/fg), `hl` logo, 6px 16px | Exact, logo `hl ALedger` |
| Nav order: Dashboards, Budget, Burn-down, Transactions, Calendar, Workflows | Exact, same labels/order, real URLs |
| Print 🖶 + theme-cycle ☾/☽/🌲 buttons in header | Yes; forest icon replaces slate ◑ |
| Time-period bar: ◀ period-label range date-inputs ▶, zoom | Yes; period day/week/month/quarter/year/all, offset, explicit begin/end |
| 3-column shell: Accounts sidebar `clamp(180px,18vw,260px)`, content, detail `clamp(220px,20vw,300px)`, 100vh grid | Exact |
| Accounts sidebar: header + 🔒/➕/➖, `Filter accounts…`, tree with balances | Yes; click filters by account, expand/collapse, lock toggle |
| Right detail pane tabs: Details / Statistics / Transactions / Agent | Settings moved out of the tab strip (Dec 17): gear right of font −/+ toggles panel into Settings mode (Appearance/General sub-tabs); Alt+, toggles; gear again restores previous tab |
| Footer shortcut bar: j/k, /, Enter, g/G, Esc, ?, ⇧arrows, 1–5 views | Yes, 1–6 views (Burn-down added to numbering) |
| Help overlay `?` with grouped shortcuts | Yes |
| Toast notifications | Yes (`#toast`, errors red) |
| Quick Entry slide-over, 420px, receipt drop zone, preview, Save (Ctrl+Enter), Save & Continue | Yes; receipt upload is shell-only (below) |
| Edit-mode toggle: Read-Only ↔ Editing | Yes; viewer role forced read-only server-side |
| Global search `Search… (/)` + reset ↺ + filter pills | Yes, on every view; live filtering (150ms debounce, no reload, URL updated). Query language (every search field: global, Rules, Accounts filter, autocomplete, TUI): `walmrt` fuzzy · `amzn mktp` spaces=AND · `"exact phrase"` · `/wal.*t\|target/` extended regex (flags i,m,s,c; i default) · `PAY -PAYPAL` negative terms (-"phrase", -/regex/, --term) · `$5.99` amount absolute, `-$5.99` signed, `--$5.99` exclude amount. Invalid regex/amount: message + last valid results kept, never match-all |
| Responsive: detail hides ≤1100px, sidebar hides ≤720px, mobile-open overlays | Yes |
| Print stylesheet: chrome hidden, tables paginate | Yes |
| Scrollbar styling, tabular numbers, pos green / neg red | Yes |

## Views and features

Status: ✅ parity · 🟡 partial · ⬜ shell-only (page/section exists,
clearly marked “Not yet migrated”, never silently omitted).

| Original feature | Status | New location / notes |
|---|---|---|
| Dashboards: Overview page, widget grid | ✅ | `/` |
| Widgets: Bank Account Balances, Summary, Period Totals, Top Accounts, Top Payees + Years/Quarters/Months/Weeks/Days comparisons | ✅ | Summary = selected-range summary (below); comparisons Chart-default |
| Multiple dashboard pages, add/delete/rename page | ⬜ | Disabled `+ Dashboard` tab, marked |
| Widget add/remove/move/configure, chart-type switch, group mode | ⬜ | Marked in Dashboards tab bar |
| Widget expand/fullscreen, prev/next, export CSV/PNG | 🟡 | Expand (wide) ✅; fullscreen/export ⬜ |
| Budget vs Actual table + progress | ✅ | `/budget` |
| Budget forecast toggle, forecast scenarios new/save/delete | ⬜ | Disabled buttons, marked; CLI `aledger forecast` |
| Budget in-web editing | ⬜ | Disabled, marked; CLI `aledger budget` |
| Export CSV / Journal | 🟡 | CSV ✅ `GET /api/report`; journal export ⬜ |
| Burn-down view | ✅ | `/burndown`, per-commodity, pace + remaining. Note: in the original this nav item was dead (no view, blank centre); new page implements it via `reports.burndown` |
| Transactions table, pagination Prev/Next, page info | ✅ | `/transactions`, 100/page (original page size) |
| Sort by column | 🟡 | `?sort=date\|description`; header click-sort ⬜ |
| Search + account filter + filter pills + reset | ✅ | Server-side, in URL (deep-linkable) |
| Row select, multi-select, bulk edit panel | ✅ | Checkboxes + Bulk Edit in detail pane (`B` focuses): date (fuzzy), From, To (+AI), status, tags add/remove/replace, comment append/replace/clear; amount/description rejected server-side; splits skip From/To with note; one undo; rows refresh in place + flash, selection/Editing kept, filter departures counted in toast |
| Transaction detail panel (read-only + editable) | ✅ | Details tab; Edit is inline in the row (all fields, Enter/Esc, no dialog) |
| Inline edit in table, account autocomplete | ✅ | Destination-only Account column (From in hover/focus tip; Editing shows From+To fields); inline row edit; datalist autocomplete |
| Recategorize / batch update | ✅ | Preview (dry-run) + explicit confirm |
| Account rename from sidebar | 🟡 | Rename Account panel in detail pane (journal + rules rewritten) |
| Tags | ✅ | Shown as pills; add/remove via Tag button |
| Transaction Chart (C) | ✅ | Current filtered set (selected subset when selected); categorize Account/Date/Description/Tag/Status/Amount; auto pie (2–7, wide) else bar, icon toggles; slice/bar drill-down; per-commodity |
| Chart click → Transactions drill-down | ✅ | Account/chart links + Shift/Ctrl accumulate-then-release (below); selection-detail pane ⬜ |
| Calendar grid, per-day totals, Prev/Today/Next, day select | ✅ | `/calendar`; Sat/Sun columns only when weekend transactions exist; cells list day transactions by absolute amount with `… +N more`; min 4 rows, fills panel to 67.5rem cap; day/week/<8-day range = side-by-side day columns; day select → right-panel Transactions tab |
| Calendar forecast overlay | ⬜ | Disabled button, marked |
| Statistics detail tab | ✅ | Per-commodity income/expenses/net for period |
| Settings mode (gear / Alt+,): Appearance sub-tab theme select + background-image checkbox beside it; General sub-tab config note + Log out | ✅ | dark/light/forest, persisted `hl-theme`; checkbox persisted `aledger-background-image`, **default ON**, immediate toggle, pre-paint class (no flash) |
| Settings: AI endpoint/model/timeout, web port, date format, default period, Save/Reset | ⬜ | Marked; edit `$ALEDGER_DATA/config/aledger.yaml` |
| Agent chat tab: ask, cancel, messages | 🟡 | Ask ✅ `POST /api/agent` (aggregate context, local Ollama); cancel/streaming ⬜ |
| Workflows list, run, run output | 🟡 | List + Run ✅ (allowlisted, editor/owner, by name only) |
| Workflow create/edit/delete/toggle/import/export/schedule in web | ⬜ | Disabled buttons, marked; CLI `aledger workflow` |
| Quick Entry: date/desc/amount/account/from/note, autocomplete, confidence, preview | 🟡 | All fields + datalists + live preview ✅; account confidence ⬜ |
| Quick Entry receipt drop/browse + OCR | ⬜ | Drop zone shell, marked; CLI `aledger receipt` |
| Entry undo toast | 🟡 | Undo last entry button ✅; toast-embedded undo ⬜ |
| Status info in header | ✅ | Org · txn count · journal ok/error |
| Org switcher | ✅ | Header Organization drop-down menu (new-code feature): switch orgs; owners in Editing mode get pencil (rename name/ID, directory renamed) + trash (confirm, move to trash, last org refused) per row and "+ Add a new Organization"; non-owners see no CRUD controls; CRUD disabled in Read-Only mode |
| Keyboard: j/k/↑/↓, g/G, Enter, PgUp/PgDn | 🟡 | j/k/arrows/g/G ✅; PgUp/PgDn ⬜ |
| Keyboard: `/` search, Esc clear/close, `?` help | ✅ | |
| Keyboard: 1–5 views | ✅ | 1–6 (Burn-down inserted, original order kept) |
| Keyboard: h/l month, t today | ✅ | Calendar |
| Keyboard: ⇧←/→ period, ⇧↑/↓ zoom, K/J zoom | 🟡 | Shift-arrows ✅; K/J ⬜ |
| Keyboard: chart chords `cb/cp/cl/cs/ch` | ⬜ | Listed in Chart menu only |
| Browser history / view state restore | 🟡 | Real URLs + query state ✅ (better); SPA history stack n/a |
| Loading / empty / error states | 🟡 | Empty states ✅; loading spinner ⬜ (server-rendered) |
| Confirm dialogs (delete, bulk, rename, workflow run) | ✅ | |
| Tooltips (`title=`) on icon buttons | ✅ | |

## Deliberately NOT resurrected (legacy security flaws)

| Legacy flaw | New behaviour |
|---|---|
| Optional web auth, default bind `0.0.0.0:8787` | Token/cookie required, bind `127.0.0.1` (container: host mapping restricts) |
| Ungated mutating endpoints; edit mode = spoofable header | Token + ACL on every mutation; edit mode is UX only |
| Web-creatable workflows with `shell=True` | Allowlisted steps only, created via CLI, run by name, editor/owner |
| Arbitrary filesystem paths in import/config APIs | No path parameters; org-scoped data only |
| Guessable undo token `basename:line` | Server-side undo stack, write ACL |
| Sessions never expire, unbounded | Stateless token cookie, HttpOnly + SameSite=Strict |
| Float money in JS chart totals | Decimal server-side; JS never sums money |
| Cross-currency balance sums | Per-commodity everywhere, never summed |

## Architecture (new)

```text
lib/aledger/web/
  shell.py          page shell (header/period/sidebar/detail/footer)
  shell_panels.py   help overlay + Quick Entry panel
  views.py          Dashboards/Budget/Burn-down/Transactions
  views_extra.py    Calendar/Workflows
  parity_data.py    data from dashboard_data/tui.logic/reports
  parity_routes.py  page dispatch + /api/agent|workflows/run|report
  static_routes.py  whitelist asset serving, ETag + cache headers
  handler_base.py   auth/ACL/send/json mixin (handlers.py < 300)
  static/           themes.css layout.css components.css
                    responsive.css accounts.css theme.js app.js
                    interact.js entry.js accounts.js login.js
```

- No CDN/framework; works offline. Assets are public (login page
  needs them) and contain no data; everything else needs
  token/cookie + ACL. Viewer = read-only, enforced server-side.
- `--single-user` testing bypass unchanged.
- Corrupt journal → 500 JSON, never a connection reset.
- No financial data in logs; all output escaped; JS builds DOM
  with `textContent`, never markup injection.


## Accounts picker + multi-select filter (2026-12-15)

Selection model — one rule, server-side (`web/account_filter.py`,
data in `web/parity_data.py`, picker in `static/accounts.js` +
`static/accounts.css`):

| Aspect | Behaviour |
|---|---|
| URL state | Repeatable `?account=A&account=B`; reload, share, and new tab preserve it. Each entry is an account prefix (descendants included). No `account=` = All Transactions = no filter. Unknown accounts match nothing and show a clear empty state, never silently "all". Capped at 50 entries. |
| Transaction set | A transaction is in when any posting matches any selected prefix (union, counted once), intersected with period and search. Summary/top/recent/statistics, calendar totals, burn-down spend, and transaction lists all derive from that set, so totals agree with the rows. Recent/detail lists are account+search filtered but not period-bound ("recent" = latest matching). |
| Budget | Lines overlapping the selection are shown; actuals sum postings matching both line and selection (search narrows by transaction). |
| Burn-down | Spend from the filtered set; pace is the budgeted total of the same lines the Budget view shows. |
| Balances | State, not flow: selection narrows which asset/liability balances show, each its true all-time balance. Checking/savings cards blank when outside the selection. |
| Workflows | Workflows are not transactions and stay listed; the centre panel shows the filter scope and matching transaction count (clear empty state when zero). |
| Export | Budget CSV export carries `account=`/`search=` and is filtered server-side. |

Picker interaction (all views; drawer opens on phone/tablet):

| Input | Action |
|---|---|
| `a` | Focus/open Accounts panel (drawer ≤900px), only when not already in Accounts and not typing in input/textarea/select/contentEditable; inside Accounts `a` types into Filter accounts. Plain `c` no longer focuses; Ctrl/Cmd/Alt+`a` never focuses |
| `↑` / `↓` in picker | Move the highlight over visible rows, wrapping |
| `Space` / `Enter` | Toggle highlighted account in/out of the selection (focus + highlight restored after reload) |
| `⇧Enter` / middle-click | New tab with the current selection, or the highlighted/clicked account when none is selected |
| Plain click | Select only that account; All Transactions clears the selection (search + date range kept) |
| `⇧`-click | Toggle that account in the selection |
| `Alt+Shift+A` | Clear all filters (accounts, search, sort, page, uncategorized) except the date range. Distinguishable from `Shift+A` via `KeyboardEvent.altKey`; plain `Alt+A` no longer clears |
| `Alt+[` / `Alt+]` / `Alt+\|` | Focus Accounts / right-hand panel (active tab, or Settings sub-tab in Settings mode) / middle-main panel; drawers open on small widths |
| `Alt+,` / gear | Toggle Settings mode in the right panel (gear right of font −/+; drawer opens on small widths, closes on toggle-off if the gear opened it) |
| `Alt+T` | Edit the period-bar date range as fuzzy text (or click / Tab to the range; Enter applies, Esc cancels, unreadable keeps previous + error). Plain `T` stays tag, `Alt+Shift+T` stays send-Transactions-to-main, Ctrl/Cmd+T untouched |
| `Shift+E` | Toggle Editing mode on/off (same as Read-Only/Editing button, hovertext + aria-pressed synced; viewer no-op; never while typing or in Files editor). Plain `E` edits the highlighted transaction and never toggles mode. Transaction selections (Space/visual/checkbox), bulk count, chart selected-subset scope, and highlighted row persist across mode switches, dynamic-search swaps, and session reloads (sessionStorage journal indices) |
| `Space` (transaction highlighted) | Toggle that transaction's multi-selection (also Rules rows, Import Include; TUI classify Space + `A` bulk-accept). Ctrl-click toggles, Shift-click range-selects. Checkboxes invisible at rest (space reserved, opacity only), visible on hover, when checked/selected, on cursor/focus row, and while selection mode is active. Transaction/Rules/Import rows use the Accounts selected/highlighted colours via shared `--selected-*`/`--highlighted-*` theme vars. Checkbox column only as wide as the box (Transactions/Rules 28px, Import 30px, Accounts list 24px; data-no-resize, saved widths ignored) with a tri-state select-all checkbox in its header toggling visible rows only (Transactions/Dashboard recent, Accounts list, Rules, Import; right-panel/Calendar mini-rows have no checkbox column) |
| Row action icons | Transaction rows (Transactions, Dashboard recent, right-panel Transactions): Edit ✎ `E`, Tag `T`, Delete 🗑 `Delete`; Import/Rules AI Suggestion ✦ `I` (`Alt+I` inside an editor); transaction rows: tray Ask AI only, no AI button beside Account fields (inline-edit/uncategorized included); Rules ↑/↓ `Alt+↑/↓`, duplicate `D`, delete `Delete`. Icons only, no text, no "Actions" column label: transaction icons are a vertical stack in an unlabelled far-right gutter tray, hidden at rest, fading in (150ms, reduced-motion honoured) on the cursor/hovered/focused/touch-selected row; tray background matches the row's selected/highlighted state seamlessly (row background extends into the tray), absolutely positioned over the reserved gutter so reveal shifts nothing and obscures no text/numbers; right-panel mini-rows identical with reserved right gutter. Tray height = row height and the three icons share it equally, scaling with the row: button height 28–64px (44px wide always; ≥44px tall once the row is ≥144px, full fill to a 204px row, centred at max beyond), glyph 14–30px; on rows under 96px the tray holds its 96px minimum (3×28px + gaps/padding) centred over the row, anchored inward on first/last rows, over the reserved gutter only. Hovertext on hover AND keyboard focus shows action + shortcut, aria-label identical; no borders. Viewer: no mutating icons; Read-Only: disabled |
| Delete prompt | Icon click or `Delete` always prompts (dialog names date · description · amount, Cancel default-focused, Esc cancels). `Alt+Shift+Delete` deletes immediately, no prompt, still undoable (Undo last entry / TUI `u`). Plain Shift+Delete/Alt+Delete never delete. Rules delete same prompt/bypass (unsaved until Save). No bulk transaction delete exists. TUI classify: Delete prompts; Alt+Shift+Delete bypass best-effort via ESC+KEY_DC/KEY_SDC peek — terminals not reporting it fall back to the prompt |
| Filter pills | One per selected account (+ search); name links to its Transactions, × removes only that one |

- Selected = theme blue, highlighted = theme cursor
  yellow/orange, complementary pairs with contrasting
  foregrounds in dark/light/forest (forest: canopy-sky selected vs bark-amber highlighted); both at once keeps the
  cursor fill with an inset blue ring. Button-like radius,
  subtle shadow, hover deepens shadow only, no rule lines,
  no layout shift. `listbox`/`option`/`aria-selected`,
  combobox filter input with `aria-activedescendant`,
  focus-visible ring.
- Shortcuts never fire while typing in
  input/textarea/select/contentEditable, except the picker
  keys inside Accounts; no clash with `n ? / j/k 1–6 h/l/t
  Esc` (`⇧↑/↓` still zoom the period). Help (`?`) and the
  footer list the picker keys.
- Period navigation (prev/next, shift/zoom, period select)
  drops the explicit begin/end + pinned month so the range
  actually moves, and preserves account/search state; nav,
  sidebar, search form, pagination, and the date form all
  carry the filter state.

## Account + chart-element links (2026-12-15)

One URL rule (`web/links.py`, mirrored for Rules rows by
`hlAccountLink` in `static/chart-links.js`): an account link
goes to Transactions with that account as a repeatable
`account=` prefix **and the current time range**
(organization + period/offset + explicit begin/end/month).
Search, sort, page, and any previous account selection are
dropped — the link focuses account + range, so a stale search
cannot silently narrow or empty the drill-down. Budget and
burn-down links use their budget month as explicit begin/end;
comparison bucket/bar/value links use their bucket's exact
begin/end (period=month carrier when the page range is All,
so the right-panel scope keeps the bucket range). Real `<a href>` everywhere: middle-click opens a new
tab natively, Enter activates, no underline except
hover/focus, background/shadow affordance only (no layout
shift). Covered: dashboard Top Accounts, Bank Account
Balances, filter pills, budget lines, burn-down budget
accounts, transaction-row postings, Rules rows (↗ beside the
edit button; the name itself for viewers) and the Rules
default account. Top Payees are not accounts: their bars
drill down by `search=<payee>` + range instead, with native
modifier-click behaviour.

Chart elements (Top Accounts/Payees bars, comparison
bucket bars/values, budget progress bars,
Transactions chart bars/slices/legend) route to the
**right panel**, never navigating the centre
(`static/right-panel.js` shared `window.openRightPanel(tab,
scope)` + `static/chart-links.js`; scope = the element's
href query, resolved by `GET /api/panel/transactions`
through the same `build_page_data` filtering +
`mini_txn_rows` component):

| Input | Action |
|---|---|
| Plain click / Enter / Space | Right-panel Transactions tab scoped to the element (category/search + range; Transactions-chart elements also keep centre search/uncategorized + checkbox subset) |
| Middle-click | Native link: scoped Transactions page in a new tab |
| Shift+click or Ctrl+click (⌘ macOS) | Toggle the element in a multi-selection; selected = background + inset ring (SVG: stroke ring), live-region count |
| Release last held modifier | Right-panel Transactions with all accumulated accounts/searches; explicit element ranges widen to their union (one scope, one range) |
| Esc while accumulating | Cancel, no open |
| Release with empty selection | No-op |
| Keyup outside window / tab hidden | Blur/visibility clears the selection without opening |

Dashboard widget background click/tap (or Enter/Space on
the focused widget; `web/widget_scope.py` mapping,
`static/widget-select.js`) selects the widget and shows
its whole-widget transactions in whichever of Chart /
Transactions is open — Chart when neither is (Transactions
fallback until the Chart tab exists). Inner links/buttons
keep their behaviour; another widget switches; Esc or
empty centre background deselects. Scope line names the
widget/element + transaction count.

Accounts picker behaviour is unchanged (plain click
select-only, Shift+click toggle, middle-click new tab) — its
rows are not chart links.

## Dashboard Summary + comparisons (2026-12-24)

| Item | Behaviour |
|---|---|
| Summary widget | Selected range (all/year/quarter/month/week/day/custom): range label, income/expenses/net per commodity (never summed across), transaction + uncategorized counts. Delta vs previous comparable: previous calendar day/ISO week/month/quarter/year for presets, equal-length immediately-preceding range for a custom finite range, none for All or an open-ended custom range. Widget background click scopes to every transaction counted in the range |
| Sections | Years / Quarters / Months / Weeks / Days (never "... compared"). Chart is the default view; Table is secondary, remembered per section in localStorage (`aledger-compare-view:<section-id>`) |
| Labels | Months = month name, Weeks/Days = weekday name (Weeks = Monday week-start), year subtle in parentheses centred below (`November` / `(2026)`, `Monday` / `(2026)`); hover carries the numerical identity + exact range (`2026-11`, `2026-W47 · 2026-11-16 – 2026-11-22`); table shows numerical + name (`2026-11 · November (2026)`) |
| Presets | Week = 7 days + week total; Month = trailing 12 months + ISO weeks overlapping the month; Quarter = trailing 8 quarters + months of the year with quarter subtotals; Year = trailing 5 years + quarters + months; Day = Summary only |
| All / custom | Every calendar unit spanned at least twice is shown (Years, Quarters, Months, Weeks; full-unit totals, custom units overlap the selected range). Months chart always grouped by month-of-year: adjacent net bar per successive year, no spacing within a group, gap between groups, colour = year with year legend, hover = name + numerical + income/expenses/net, click = that month-year's transactions. Quarters grouped by quarter-of-year when >4 buckets, Weeks by ISO week-of-year when >52 (axis `Monday` / `(W47)`); grouped table stays chronological |
| Clicks | Bucket label, bar, value and axis label are real chart links to the right-panel Transactions tab for the exact bucket range, carrying account/search/uncategorized filters; income/expenses bars narrow to that flow root only when every current filter is already an income/expenses filter. Middle-click opens the scoped Transactions page |

## Future work (after parity — do not build in this pass)

1. Dashboard pages + widget editing/config/export/fullscreen.
2. Quick charts pie/line/scatter/heatmap + chart-click drill-down.
3. Budget forecast scenarios + in-web budget editing.
4. Settings save (AI endpoint/model/date format) with owner ACL.
5. Receipt upload + OCR in Quick Entry; account confidence.
6. Workflow create/edit/import/export in web (allowlisted steps).
7. Inline table editing, header click-sort, PgUp/PgDn, K/J zoom.
8. Agent cancel/streaming; toast-embedded undo.

## Original defects fixed consciously (not reproduced)

- Burn-down nav was dead (blank centre) — now a working page.
- `--accent` / `--bg-hover` were used but never defined — now
  defined as aliases of `--blue` / `--bg-raised`.
- Mobile sidebar/detail overlays had CSS but no toggle code —
  detail opens on tab tap at narrow widths.
- Calendar day total summed only the first 3 transactions —
  new totals cover the whole day/month.
- Keyboard period-zoom direction contradicted help — new
  Shift+↑ zooms out, Shift+↓ zooms in, as documented.
- Workflow names/steps were interpolated unescaped — new
  rendering escapes everything.
- Live reload via SSE (`/api/events`) and drag-resizable
  detail pane: not yet migrated (future work).

## Responsive + aesthetic refinement (2026-12-11, after parity)

David: scale large monitor → phone (target Moto G5, 360×640,
also 320px), portrait and landscape; content/numbers first.

| Size / orientation | Layout |
|---|---|
| >1600px | Larger type, wider sidebar/detail, roomier grids |
| Desktop/laptop | Original 3-column shell, shortcut footer |
| ≤1100px (tablet landscape) | Detail pane = floating drawer (`Details` toggle) |
| ≤900px | Accounts also a drawer (`Accounts` toggle) |
| ≤900px portrait / ≤720px | Nav = `☰ Menu` dropdown; shortcut footer hidden (`?` help button stays) |
| ≤720px phone | 1-column grids, tables scroll in their wrap, floating Accounts/Details thumb buttons, print button hidden |
| ≤480 / ≤380 / ≤340px | Compact header/period/calendar down to 320px, no page x-scroll |
| Landscape, height ≤520px | Compact header/period, footer hidden, drawers use width |

- **Time range always visible:** period bar is sticky and its
  own row above the only scrolling region; on phones it wraps
  in priority order (◀ label range ▶ first line, explicit
  dates + Entry/Edit below) — never in a menu, never scrolled
  away. Panel toggles float at the thumb edge on phones so
  they never compete with the range.
- **Drawers:** backdrop tap / Esc / × closes, focus returns to
  the toggle, `aria-expanded`/`aria-controls` throughout,
  skip-to-content link, ≥44px touch targets on coarse
  pointers, `prefers-reduced-motion` honoured.
- **Aesthetic:** no border lines anywhere (background steps +
  spacing + zebra tint separate panes/cards/tables/rows);
  underlines only on link hover/focus; subtle panel shadows,
  focused pane (`:focus-within`) gets a subtly stronger
  shadow — box-shadow only, so emphasis never shifts layout;
  tabular right-aligned money, muted labels, larger key
  figures. Dark/light palettes unchanged; slate replaced by forest (above).
- **Theme backgrounds:** per-theme in-repo SVG art
  (whitelist-served, offline, no animation) under the opaque
  panes, Settings checkbox default ON. Dark is a colourful
  nebula space scene (`static/bg-dark.svg`, layered
  violet/magenta/teal/amber/indigo clouds, star field,
  distant galaxy, planet limb) as a scaling full-page image
  (`cover`, no repeat), with a portrait composition for
  phones (`static/bg-dark-phone.svg`, ≤720px). Light/forest
  keep subtle tiles (`bg-light.svg` / `bg-forest.svg`,
  motifs ≤6% opacity; phone tile 260px offset, large-monitor
  720px raised). Text over the art stays WCAG AA: the
  contrast test blends every tile motif and every nebula
  gradient stop (plus two-cloud peak overlap and the dark
  veil) and re-checks all text colours. Print excludes
  backgrounds; `prefers-reduced-motion` needs nothing
  (static art). Chart labels use the theme default text
  colour (`svg.chart text{fill:var(--fg)}`).
- Verified by CSS-contract tests (`tests_new/
  test_web_responsive.py`), not on real hardware.

## Rules tab + Import + AI suggestion (2026-12-15)

| Item | Behaviour |
|---|---|
| Nav | …Workflows, **Rules (7)**, **Import (8)**; footer/help 1–8 |
| Clear filters | **Alt+Shift+A**; plain `a` focuses Accounts outside the panel, types inside it; date range kept |
| Rules toolbar | Search → rules-file dropdown → Save (visible only when dirty AND Editing; Ctrl+S); diff preview before save; undo after save; last file remembered per org. Read-Only toggle = view-only (search/selection only), same client gate as Transactions; server ACL still gates writes |
| Rules editing | Editing mode only: pattern, account, comment, and priority (↑/↓ row order, first match wins) editable; Matches derived from journal. Account is plain button-text at rest with a ↗ Transactions link beside it (viewers/Read-Only: the name itself is the link); click/Enter edits with fuzzy autocomplete; new account badged `new account`; Enter/blur-valid commits, blur-invalid reverts, Esc reverts |
| Rules multi-select | Ctrl/⌘-click, Shift-click range, Shift+↑/↓ extend, touch checkbox/long-press; bulk bar >1 with autocomplete + AI Suggestion |
| Import | **Upload** tab (default: upload/paste/drag-drop CSV) + **Imports** tab (pick a file already in org `import/`; same flow, archived to `imported/` on confirm, restored on undo; viewer/archived denied like upload). Preview source+confidence, low-confidence flagged, dedupe, confirm, learn-rules opt-in, undo; mapping remembered per bank |
| AI suggestion | Web button right of account (single, bulk, import rows), CLI `categorize --ai` / `rules suggest` / `import --ai-suggest`, TUI classify `i`; proposal only, never auto-applies, only on request; description+candidates only sent |

## Import polish + Uncategorized toggle (2026-12-16)

| Item | Behaviour |
|---|---|
| Import discoverability | **⇪ Import CSV** button in Transactions toolbar + empty states; Import page heading/panel explains auto + manual account assignment; **Try a sample CSV** runs the full flow on synthetic data |
| Import auto-assign | All org `*.rules` files apply (prosperity → others A–Z → learned last, first match wins); manual/AI-applied rows clear “check me” (`manual/ai (applied) · 100%`); Esc reverts an account edit; invalid account blocks Confirm; mapping change after preview locks Confirm until re-preview (edits preserved); double-submit/double-script guarded |
| Uncategorized toggle | Transactions only: **button** (not checkbox) immediately right of Read-Only, font −/+ after it; default OFF, `aria-pressed`, live count badge; shortcut **`u`** (not while typing) |
| Filter | `?uncategorized=1`; any posting whose account is/ends `:uncategorized`; composes with period, Accounts, search, pagination; pill × removes it; **Alt+Shift+A** clears it, date kept |
| Inline account assignment | Uncategorized row account is button-text at rest; click/Enter (edit mode) → fuzzy autocomplete, new account allowed, Esc/blur reverts, Enter commits (backup + atomic + re-parse); no AI button beside field (tray Ask AI `I` is the row AI entry); learn-rule checkbox unchecked by default; row leaves queue, next row focused |
| API | `POST /api/transactions/categorize` (editor/owner; viewer 403; stale 409; split 400) |

| Draggable column widths | Yes: every table + Rules grid; drag header edge (mouse/touch), arrows/Home/End on focused handle, double-click resets column, persisted per view+table+column in localStorage, Settings Appearance resets all |
| Account colours | Yes: 64-entry golden-angle palette generated per theme (services/account_colors.py + JS mirror, parity + WCAG AA contrast tested); top-level family colour inherited by descendants; defaults expenses bold yellow / assets bold green / liabilities grey; Settings -> Appearance -> Transaction Colors overrides by index (swatch grid, bold, add any account, export/reset), personal localStorage |
