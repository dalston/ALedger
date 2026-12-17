"""web.journal_page — Journal Editing IDE page + generated vimrc.

vim.wasm sourcing decision (researched Dec 17, 2026):
rhysd/vim.wasm, npm package `vim-wasm`, latest release 0.0.13
(2019-12-30, Vim 8.2.0055), Vim licence. Normal feature set:
vim.wasm 709 KB + vim.data 1.3 MB (+ vim.js worker, vimwasm.js
ES module) — multi-MB, so NOT vendored in-repo. Pinned CDN
(jsDelivr, exact version) served through the same-origin proxy
route /journal/vim-wasm/<file> (journal_routes): a Web Worker
script must be same-origin, and COEP require-corp would block
a cross-origin worker/wasm anyway. A vendored copy dropped in
web/static/vim-wasm/ takes precedence over the CDN (offline).
Any load failure (no SharedArrayBuffer/Atomics, CDN down,
phone) activates the built-in fallback editor — never a dead
page. vim.wasm itself is unmodified; configuration is only
the generated vimrc + start() files/cmdArgs + jsevalfunc save
hook below.
"""
from __future__ import annotations

import json

from .degraded import banner_html
from .html import esc
from .shell import STATIC_VERSION

__all__ = ["VIM_WASM_VERSION", "VIM_WASM_CDN", "VIM_WASM_FILES",
           "build_vimrc", "render_journal_page"]

VIM_WASM_VERSION = "0.0.13"
VIM_WASM_CDN = ("https://cdn.jsdelivr.net/npm/"
                f"vim-wasm@{VIM_WASM_VERSION}")
# Whitelist for the proxy route: name -> content type.
VIM_WASM_FILES = {
    "vimwasm.js": "text/javascript; charset=utf-8",
    "vim.js": "text/javascript; charset=utf-8",
    "vim.wasm": "application/wasm",
    "vim.data": "application/octet-stream",
}

# Fallback inline syntax if share/vim runtime is not found.
_SYNTAX = r"""
augroup aledger_ft
  autocmd!
  autocmd BufRead,BufNewFile *.journal,*.hledger setfiletype journal
  autocmd BufRead,BufNewFile *.rules setfiletype aledger-rules
augroup END
autocmd FileType journal syntax match JournalDate /^\d\{4\}-\d\d-\d\d/
autocmd FileType journal syntax match JournalComment /;.*$/
autocmd FileType journal syntax match JournalAccount /^\s\+\S\+/
autocmd FileType journal syntax match JournalAmount /[$€£¥₪]-\?[\d,]\+\.\d\d/
highlight default link JournalDate Statement
highlight default link JournalComment Comment
highlight default link JournalAccount Identifier
highlight default link JournalAmount Number
"""


def _runtime_vimscript() -> str:
    """Embed share/vim runtime (same files as `aledger edit`) into
    the wasm FS under /.vim — hooks/arguments only, vim.wasm
    itself unmodified. Falls back to inline syntax if missing."""
    try:
        from ..services.vim_runtime import vim_runtime
        root = vim_runtime()
    except Exception:
        root = None
    if root is None:
        return _SYNTAX
    out = ['" --- ALedger share/vim runtime (embedded) ---']
    for sub in ("syntax", "ftdetect", "ftplugin"):
        for path in sorted((root / sub).glob("*.vim")):
            lines = path.read_text(encoding="utf-8").splitlines()
            out.append(f"call mkdir('/.vim/{sub}', 'p')")
            out.append(
                f"call writefile({json.dumps(lines)}, "
                f"'/.vim/{sub}/{path.name}')")
    out.append("set runtimepath^=/.vim")
    return "\n".join(out) + "\n"


def build_vimrc(readonly: bool = False) -> str:
    """Generated vimrc: tree window left, quickfix bottom,
    :w hooked back through the API via jsevalfunc."""
    ro = "set readonly nomodifiable\n" if readonly else ""
    return f"""set nocompatible number cursorline ruler laststatus=2
set tabstop=4 shiftwidth=4 expandtab hidden
set backspace=indent,eol,start wildmenu incsearch hlsearch
" Square block cursor in every mode (GUI frontend shape);
" bold number on the cursor line, no cursor-line wash.
set guicursor=n-v-c-i-ci-ve-r-cr-o:block
highlight CursorLine cterm=NONE gui=NONE
highlight CursorLineNr cterm=bold gui=bold
highlight LineNr cterm=NONE gui=NONE
" Visual selection is stock Vim (v / V / Ctrl-V); nothing here
" maps it away. selection=inclusive is the Vim default.
set selection=inclusive mouse=a
{_runtime_vimscript()}syntax on
filetype plugin indent on
{ro}
" --- ALedger: save hook (:w writes the wasm FS, then POSTs) ---
function! AledgerSave() abort
  let l:path = expand('%:p')
  if l:path !~# '^/work/'
    return
  endif
  let l:text = join(getline(1, '$'), "\\n") . (&eol ? "\\n" : '')
  call jsevalfunc('window.aledgerVimSave(arguments[0], arguments[1])',
        \\ [l:path[6:], l:text], v:true)
endfunction
augroup aledger_save
  autocmd!
  autocmd BufWritePost /work/* call AledgerSave()
augroup END
" --- ALedger: file tree (left) from /aledger/tree.txt ---
function! AledgerOpenTreeLine() abort
  let l:rel = substitute(getline('.'), '^\\s*', '', '')
  if l:rel ==# '' || l:rel =~# '/$'
    return
  endif
  let l:target = '/work/' . l:rel
  if filereadable(l:target)
    execute 'wincmd p | edit ' . fnameescape(l:target)
    return
  endif
  let l:res = jsevalfunc('return window.aledgerVimFetch(arguments[0])',
        \\ [l:rel])
  if type(l:res) == v:t_dict && has_key(l:res, 'text')
    call mkdir(fnamemodify(l:target, ':h'), 'p')
    call writefile(split(l:res.text, "\\n", 1), l:target, 'b')
    execute 'wincmd p | edit ' . fnameescape(l:target)
  endif
endfunction
function! AledgerEdit(rel, line) abort
  let l:target = '/work/' . a:rel
  if !filereadable(l:target)
    let l:res = jsevalfunc('return window.aledgerVimFetch(arguments[0])',
          \\ [a:rel])
    if type(l:res) != v:t_dict || !has_key(l:res, 'text')
      return
    endif
    call mkdir(fnamemodify(l:target, ':h'), 'p')
    call writefile(split(l:res.text, "\\n", 1), l:target, 'b')
  endif
  execute 'edit ' . fnameescape(l:target)
  if a:line > 0
    call cursor(a:line, 1)
  endif
endfunction
function! AledgerLayout() abort
  if filereadable('/aledger/quickfix.txt')
    let l:qf = readfile('/aledger/quickfix.txt')
    if !empty(filter(copy(l:qf), 'v:val !=# ""'))
      call setqflist([], 'r', {{'lines': l:qf,
            \\ 'efm': '%f:%l:%c: %t%*[^:]: %m,%f:%l: %m'}})
      botright copen 8
      wincmd p
    endif
  endif
  if filereadable('/aledger/tree.txt')
    vertical topleft 32split /aledger/tree.txt
    setlocal buftype=nofile bufhidden=hide noswapfile
          \\ nonumber readonly nomodifiable cursorline
    nnoremap <buffer> <CR> :call AledgerOpenTreeLine()<CR>
    wincmd p
  endif
endfunction
augroup aledger_layout
  autocmd!
  autocmd VimEnter * call AledgerLayout()
augroup END
"""


def render_journal_page(organization: str, can_write: bool,
                        ignore: bool, initial_path: str = "",
                        initial_line: int = 0) -> str:
    boot = json.dumps({
        "organization": organization, "canWrite": can_write,
        "ignoreErrors": ignore,
        "initialPath": initial_path,
        "initialLine": initial_line,
        "vimWasm": {"version": VIM_WASM_VERSION,
                    "cdn": VIM_WASM_CDN,
                    "proxyBase": "/journal/vim-wasm"},
    }).replace("</", "<\\/")
    v = STATIC_VERSION
    banner = banner_html() if ignore else ""
    nav = "".join(
        f'<a class="nav-btn" href="{p}?organization='
        f'{esc(organization)}">{label}</a>'
        for label, p in (
            ("Dashboards", "/"), ("Budget", "/budget"),
            ("Burn-down", "/burndown"),
            ("Transactions", "/transactions"),
            ("Calendar", "/calendar"),
            ("Workflows", "/workflows"), ("Rules", "/rules"),
            ("Import", "/import")))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>hl — Journal Editor · {esc(organization)}</title>
<link rel="stylesheet" href="/static/themes.css?v={v}">
<link rel="stylesheet" href="/static/layout.css?v={v}">
<link rel="stylesheet" href="/static/components.css?v={v}">
<link rel="stylesheet" href="/static/responsive.css?v={v}">
<link rel="stylesheet" href="/static/journal.css?v={v}"><link rel="stylesheet" href="/static/columns.css?v={v}">
<script src="/static/theme.js?v={v}"></script></head>
<body data-view="journal"
 data-organization="{esc(organization)}"
 data-can-write="{'1' if can_write else '0'}">
<div id="app" class="journal-app">
<header id="header">
<span class="logo">hl <small>ALedger</small></span>
<button id="nav-toggle" class="menu-toggle" type="button"
 aria-expanded="false" aria-controls="primary-nav"
 aria-label="Open navigation">☰ Menu</button>
<nav class="nav" id="primary-nav" aria-label="Primary">{nav}
<a class="nav-btn active" data-view="journal" href="/journal"
 aria-current="page">Journal</a></nav>
<span class="status-info">Journal Editor ·
{esc(organization)}</span>
<button class="nav-btn" id="theme-toggle" type="button"
 title="Cycle color theme">☾</button>
</header>
{banner}
<div id="journal-toolbar" role="toolbar"
 aria-label="Journal editor">
<button id="journal-tree-toggle" type="button"
 aria-expanded="false" aria-controls="journal-tree">Files</button>
<span id="journal-path" class="journal-path">no file open</span>
<span id="journal-mode" class="badge" role="status">—</span>
<label class="journal-ro"><input type="checkbox"
 id="journal-readonly"> Read-Only</label>
<button id="journal-relint" type="button">Re-lint</button>
<button id="journal-save" type="button">Save</button>
<button id="journal-engine" type="button"
 title="Switch between vim.wasm and the built-in editor">
Built-in editor</button>
<button id="journal-qf-toggle" type="button"
 aria-expanded="true" aria-controls="journal-quickfix">
Problems <span id="journal-qf-count" class="badge">0</span>
</button>
</div>
<div id="journal-banner" class="journal-banner" role="alert"
 hidden></div>
<div id="journal-main">
<aside id="journal-tree" aria-label="Data files">
<div class="journal-pane-head">Files
<button class="drawer-close" type="button"
 aria-label="Close file tree">×</button></div>
<div id="journal-tree-body" role="tree"></div>
</aside>
<section id="journal-editor" aria-label="Editor">
<div id="journal-vim" hidden>
<canvas id="vim-canvas"></canvas>
<input id="vim-input" autocomplete="off"
 aria-label="Vim input">
</div>
<div id="journal-fallback">
<div id="journal-gutter" aria-hidden="true"></div>
<div id="journal-code-wrap">
<div id="journal-cursor-line" aria-hidden="true"></div>
<pre id="journal-highlight" aria-hidden="true"></pre>
<div id="journal-block-cursor" aria-hidden="true"></div>
<textarea id="journal-text" spellcheck="false"
 aria-label="File contents" wrap="off"></textarea>
</div></div>
<div id="journal-status" role="status"></div>
</section>
</div>
<section id="journal-quickfix" aria-label="Lint problems"
 hidden>
<div class="journal-pane-head">Problems
<span id="journal-qf-summary"></span></div>
<div id="journal-qf-body" role="listbox"
 aria-label="Lint results"></div>
</section>
</div>
<div id="drawer-backdrop" class="drawer-backdrop" hidden></div>
<script type="application/json" id="journal-boot">{boot}</script>
<script src="/static/journal-core.js?v={v}" defer></script>
<script src="/static/journal-cursor.js?v={v}" defer></script>
<script src="/static/journal-editor.js?v={v}" defer></script>
<script src="/static/journal.js?v={v}" defer></script>
<script src="/static/journal-vim.js?v={v}" defer></script><script src="/static/columns.js?v={v}" defer></script>
</body></html>"""
