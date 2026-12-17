" hledger.vim — syntax for hledger journals (incl. budget journals).
" Self-contained, no plugins, no absolute paths: safe for nvim, vim,
" and the web Journal view (vim.wasm). Linting is separate
" (`aledger lint`); this file only highlights.
"
" Covers: dates (+secondary =date), status * !, codes (123),
" descriptions, posting accounts (incl. virtual [..] (..)),
" amounts/commodities ($, ILS sign, BTC, USD...), @ / @@ prices,
" = balance assertions, comments (; #), directives
" (account/commodity/payee/tag/alias/include/P/D/Y/year/apply/end),
" periodic ~ and auto = rules (budget journals), comment blocks.
if exists('b:current_syntax')
  finish
endif
let s:cpo_save = &cpo
set cpo&vim

syntax case match

" ---- comments -------------------------------------------------------
syntax match hledgerComment '^\s*[;#].*$' contains=hledgerTag
syntax match hledgerComment '\s[;#]\s.*$' contains=hledgerTag
syntax region hledgerCommentBlock start='^comment\s*$'
      \ end='^end comment\s*$'

" ---- directives -----------------------------------------------------
syntax match hledgerDirective
      \ '^\%(account\|commodity\|payee\|tag\|alias\|include\|apply\|end\|year\|Y\|D\)\>'
syntax match hledgerDirective '^P\s'
syntax match hledgerIncludePath '\%(^include\s\+\)\@<=\S\+.*$'
syntax match hledgerDeclaredAccount
      \ '\%(^account\s\+\)\@<=[^;#[:space:]][^;#]*'
syntax match hledgerApplyAccount
      \ '\%(^apply account\s\+\)\@<=\S\+.*$'

" ---- periodic / auto rules (budget journals) ------------------------
syntax match hledgerPeriodic '^~\s.*$' contains=hledgerPeriodWord
syntax keyword hledgerPeriodWord contained
      \ daily weekly biweekly monthly bimonthly quarterly
      \ yearly annually every
syntax match hledgerAutoRule '^=\s.*$'

" ---- transaction header ---------------------------------------------
syntax match hledgerDate '^\d\{4}[-/.]\d\{1,2}[-/.]\d\{1,2}'
      \ nextgroup=hledgerSecondaryDate,hledgerStatus,hledgerCode,
      \ hledgerDescription skipwhite
syntax match hledgerSecondaryDate '=\d\{4}[-/.]\d\{1,2}[-/.]\d\{1,2}'
      \ contained nextgroup=hledgerStatus,hledgerCode,
      \ hledgerDescription skipwhite
syntax match hledgerStatus '[*!]' contained
      \ nextgroup=hledgerCode,hledgerDescription skipwhite
syntax match hledgerCode '([^)]*)' contained
      \ nextgroup=hledgerDescription skipwhite
syntax match hledgerDescription '[^;#].*$' contained
      \ contains=hledgerComment,hledgerTag

" Price directive date (P 2026-01-01 BTC $95,000.00)
syntax match hledgerDate '\%(^P\s\+\)\@<=\d\{4}[-/.]\d\{1,2}[-/.]\d\{1,2}'

" ---- postings -------------------------------------------------------
" Indented account: colon path, spaces allowed inside names,
" virtual accounts in [brackets] or (parens).
syntax match hledgerAccount '^\s\+\zs[^[:space:]][^;#]*\ze\s\{2,}\S'
syntax match hledgerAccount '^\s\+\zs[^[:space:]][^;#]*\ze\s*$'
syntax match hledgerVirtualAccount '^\s\+\zs\[[^]]\+\]'
syntax match hledgerVirtualAccount '^\s\+\zs([^)]\+)'

" Posting status markers before account.
syntax match hledgerStatus '^\s\+\zs[*!]\ze\s'

" ---- amounts / commodities ------------------------------------------
" Bare numbers (amount with default commodity, assertion targets).
syntax match hledgerNumber '-\?[0-9][0-9,]*\%(\.[0-9]\+\)\?'
" Symbol amounts: $1,000.00  $-65,700.00  ₪-1,000.00  €12.50
syntax match hledgerAmount '[$₪€£¥]\s\?-\?[0-9][0-9,]*\%(\.[0-9]\+\)\?'
" Code amounts: 0.02000000 BTC   -14,583.33 USD   100 ILS
syntax match hledgerAmount
      \ '-\?[0-9][0-9,]*\%(\.[0-9]\+\)\?\s\+[A-Z][A-Z0-9]\{1,9}\>'
" Commodity code on its own (commodity/P directives).
syntax match hledgerCommodity '\%(^commodity\s\+\)\@<=\S\+'
syntax match hledgerCommodity
      \ '\%(^P\s\+\d\{4}[-/.]\d\{1,2}[-/.]\d\{1,2}\s\+\)\@<=\S\+'

" Unit/total price and balance assertion operators.
syntax match hledgerPriceOp '\s@@\?\s'
syntax match hledgerAssertionOp '\s==\?\s'

" Tags in comments/descriptions: tag:value
syntax match hledgerTag '\<[A-Za-z][A-Za-z0-9_-]*:[^[:space:];#]*' contained

highlight default link hledgerComment Comment
highlight default link hledgerCommentBlock Comment
highlight default link hledgerDirective Keyword
highlight default link hledgerIncludePath String
highlight default link hledgerDeclaredAccount Identifier
highlight default link hledgerApplyAccount Identifier
highlight default link hledgerPeriodic Keyword
highlight default link hledgerPeriodWord Keyword
highlight default link hledgerAutoRule Keyword
highlight default link hledgerDate Constant
highlight default link hledgerSecondaryDate Constant
highlight default link hledgerStatus Special
highlight default link hledgerCode Special
highlight default link hledgerDescription Title
highlight default link hledgerAccount Identifier
highlight default link hledgerVirtualAccount Identifier
highlight default link hledgerAmount Number
highlight default link hledgerNumber Number
highlight default link hledgerCommodity Type
highlight default link hledgerPriceOp Operator
highlight default link hledgerAssertionOp Operator
highlight default link hledgerTag Tag

let b:current_syntax = 'hledger'
let &cpo = s:cpo_save
unlet s:cpo_save
