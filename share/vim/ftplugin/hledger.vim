" hledger ftplugin — journal editing settings + lint-on-save hook.
" Self-contained: no absolute paths, no plugins.
" Inside `aledger edit` the session script owns re-linting
" (g:aledger_edit_session); standalone (share/vim on runtimepath)
" this hooks BufWritePost to :AledgerLint when that command exists.
if exists('b:did_ftplugin')
  finish
endif
let b:did_ftplugin = 1

setlocal commentstring=;\ %s
setlocal comments=:;
setlocal tabstop=4 shiftwidth=4 softtabstop=4 expandtab
setlocal textwidth=0
setlocal foldmethod=manual

if !exists('g:aledger_edit_session') && exists(':AledgerLint') == 2
  augroup aledger_hledger_lint
    autocmd! * <buffer>
    autocmd BufWritePost <buffer> AledgerLint
  augroup END
endif

let b:undo_ftplugin = 'setlocal commentstring< comments< tabstop<'
      \ . ' shiftwidth< softtabstop< expandtab< textwidth<'
      \ . ' foldmethod<'
