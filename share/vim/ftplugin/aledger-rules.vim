" aledger-rules ftplugin — .rules editing settings + lint hook.
" Self-contained: no absolute paths, no plugins.
" Inside `aledger edit` the session script owns re-linting
" (g:aledger_edit_session); standalone this hooks BufWritePost to
" :AledgerLint when that command exists.
if exists('b:did_ftplugin')
  finish
endif
let b:did_ftplugin = 1

setlocal commentstring=#\ %s
setlocal comments=:#
" hledger rules: assignments indented by ONE space under `if`.
setlocal tabstop=1 shiftwidth=1 softtabstop=1 expandtab
setlocal textwidth=0

if !exists('g:aledger_edit_session') && exists(':AledgerLint') == 2
  augroup aledger_rules_lint
    autocmd! * <buffer>
    autocmd BufWritePost <buffer> AledgerLint
  augroup END
endif

let b:undo_ftplugin = 'setlocal commentstring< comments< tabstop<'
      \ . ' shiftwidth< softtabstop< expandtab< textwidth<'
