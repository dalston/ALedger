" aledger-rules.vim — syntax for hledger CSV rules files (.rules).
" Self-contained, no plugins, no absolute paths: safe for nvim, vim,
" and the web Journal view (vim.wasm). Linting is separate
" (`aledger lint`); this file only highlights.
"
" Covers: # comments, header directives (skip/fields/date-format/
" decimal-mark/currency/account1/account2/amount/...), if/endif
" blocks with regex patterns, indented assignments, %field
" interpolation, account values.
if exists('b:current_syntax')
  finish
endif
let s:cpo_save = &cpo
set cpo&vim

syntax case match

" ---- comments -------------------------------------------------------
syntax match aledgerRulesComment '^\s*#.*$'
syntax match aledgerRulesComment '\s#\s.*$'

" ---- if / endif blocks ----------------------------------------------
syntax match aledgerRulesIf '^if\>'
      \ nextgroup=aledgerRulesPattern skipwhite
syntax match aledgerRulesPattern '.*$' contained
      \ contains=aledgerRulesRegexMeta,aledgerRulesComment
syntax match aledgerRulesRegexMeta '[|()\[\].*+?^$\\]' contained
syntax match aledgerRulesIf '^endif\>'

" ---- header directives ----------------------------------------------
syntax match aledgerRulesDirective
      \ '^\%(skip\|fields\|date-format\|decimal-mark\|currency\|account1\|account2\|amount\|amount-in\|amount-out\|balance\|date\|description\|comment\|code\|status\|tag\)\>'
      \ nextgroup=aledgerRulesValue skipwhite
syntax match aledgerRulesValue '.*$' contained
      \ contains=aledgerRulesAccount,aledgerRulesField,
      \ aledgerRulesComment

" ---- indented assignments (inside if blocks) -------------------------
syntax match aledgerRulesAssignKey
      \ '^\s\+\zs\%(account1\|account2\|amount\|amount-in\|amount-out\|balance\|date\|description\|comment\|code\|status\|tag\|currency\)\>'
      \ nextgroup=aledgerRulesValue skipwhite

" ---- values ---------------------------------------------------------
" Account value: colon path at value start or after whitespace.
syntax match aledgerRulesAccount
      \ '\<[a-z][a-z0-9_-]*\%(:[a-z0-9][a-z0-9 _-]*\)\+'
" %field interpolation: %date, %description, %1 ...
syntax match aledgerRulesField '%[A-Za-z0-9_]\+'
" Field list after `fields`.
syntax match aledgerRulesFieldName
      \ '\%(^fields\s\+\)\@<=[a-z_, ]\+'

highlight default link aledgerRulesComment Comment
highlight default link aledgerRulesIf Keyword
highlight default link aledgerRulesPattern String
highlight default link aledgerRulesRegexMeta Special
highlight default link aledgerRulesDirective Keyword
highlight default link aledgerRulesAssignKey Keyword
highlight default link aledgerRulesValue Normal
highlight default link aledgerRulesAccount Identifier
highlight default link aledgerRulesField Special
highlight default link aledgerRulesFieldName Identifier

let b:current_syntax = 'aledger-rules'
let &cpo = s:cpo_save
unlet s:cpo_save
