"""edit_session — session vimscript generation for `aledger edit`.

Pure text generation (testable headless, --print-vimscript): file
tree left (netrw Lexplore, secrets hidden), quickfix bottom from
services.lint format_quickfix lines (cgetexpr), auto-jump to first
error (cc N), :make/:AledgerLint re-lint, BufWritePost re-lint
  (lint --fix: date order auto-fixed on save, buffer reloaded
  via autoread/checktime when the reorder changed it),
backup/swap/undo in the cache dir. No editor launch here.
"""
from __future__ import annotations

from pathlib import Path

__all__ = ["build_vimscript"]


def _vim_str(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def build_vimscript(*, root: Path, main_file: Path, items: list,
                    qf_lines: list, runtime: Path | None,
                    cache: Path, ignore_errors: bool,
                    lint_available: bool = True) -> str:
    """Pure: session vimscript text (testable headless)."""
    first_err = next((n for n, i in enumerate(items, 1)
                      if i.get("severity") == "error"), None)
    hide = r"\.web-token$,users\.yaml$,\.env$,\.pem$,\.key$"
    out = [
        '" aledger edit session — generated; do not edit.',
        "let g:aledger_edit_session = 1",
        f"let g:aledger_root = {_vim_str(str(root))}",
        f"execute 'cd ' . fnameescape({_vim_str(str(root))})",
    ]
    if runtime is not None:
        out.append("let &runtimepath .= ',' . "
                   + _vim_str(str(runtime)))
    else:
        out.append("echom 'aledger: share/vim runtime not found; "
                   "syntax highlighting off'")
    out += [
        "filetype plugin on",
        "syntax enable",
        "set hidden number",
        # Backup-before-write + swap/undo in cache, not data dir.
        # backupcopy=yes: original inode/mode preserved on write.
        f"call mkdir({_vim_str(str(cache / 'backup'))}, 'p')",
        f"call mkdir({_vim_str(str(cache / 'swap'))}, 'p')",
        f"call mkdir({_vim_str(str(cache / 'undo'))}, 'p')",
        "set backup writebackup backupcopy=yes",
        f"let &backupdir = {_vim_str(str(cache / 'backup') + '//')}",
        f"let &directory = {_vim_str(str(cache / 'swap') + '//')}",
        "set undofile",
        f"let &undodir = {_vim_str(str(cache / 'undo') + '//')}",
        # :make / :AledgerLint re-run the shared lint service
        # with --fix, so saving in the console editor orders
        # transactions by date exactly like the Files editor.
        "let &makeprg = 'aledger lint --fix --quickfix'",
        "set autoread",
        r"let &errorformat = '%f:%l:%c: %t%*[^:]: %m'",
        "function! AledgerLint() abort",
        "  let l:lines = systemlist(&makeprg)",
        "  checktime",
        "  call setqflist([], 'r', {'title': 'aledger lint',"
        " 'lines': l:lines, 'efm': &errorformat})",
        "  if !empty(getqflist())",
        "    botright copen 10",
        "    wincmd p",
        "  else",
        "    cclose",
        "  endif",
        "endfunction",
        "command! AledgerLint call AledgerLint()",
        "augroup aledger_edit",
        "  autocmd!",
        "  autocmd BufWritePost * if stridx(expand('<afile>:p'),"
        " g:aledger_root) == 0 | call AledgerLint() | endif",
        "  autocmd BufReadPre .web-token,users.yaml,.env,*.pem,*.key"
        " setlocal readonly",
        "  autocmd BufReadPre .web-token,users.yaml,.env,*.pem,*.key"
        " echom 'aledger: secret file — read-only, do not edit here'",
        "augroup END",
        # File tree left (netrw, no plugins), secrets hidden.
        "let g:netrw_banner = 0",
        "let g:netrw_liststyle = 3",
        "let g:netrw_winsize = 30",
        f"let g:netrw_list_hide = {_vim_str(hide)}",
        f"execute 'edit ' . fnameescape({_vim_str(str(main_file))})",
        "execute 'Lexplore ' . fnameescape(g:aledger_root)",
        "wincmd l",
    ]
    if not lint_available:
        out.append("echom 'aledger: lint service unavailable "
                   "(services/lint.py not merged); quickfix empty'")
    if qf_lines:
        joined = ", ".join(_vim_str(line) for line in qf_lines)
        out += [f"cgetexpr [{joined}]",
                "call setqflist([], 'a', {'title': 'aledger lint'})",
                "botright copen 10", "wincmd p"]
    if ignore_errors:
        out += ["set laststatus=2",
                "let &statusline .= ' [ALEDGER:IGNORING-ERRORS]'",
                "let &titlestring .= ' [ALEDGER:IGNORING-ERRORS]'",
                "echom 'aledger: --ignore-errors session: no "
                "auto-jump; quickfix still shown; flag file in "
                "cache dir, removed on exit'"]
    elif first_err is not None:
        out.append(f"cc {first_err}")
    return "\n".join(out) + "\n"


