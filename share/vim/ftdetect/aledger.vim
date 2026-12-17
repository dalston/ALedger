" aledger ftdetect — hledger journals + ALedger CSV rules.
" Self-contained: no absolute paths, no plugins. Consumed by
" `aledger edit` (nvim/vim) and by the web Journal view (vim.wasm).
" yaml/csv/markdown use vim built-ins; not re-detected here.
augroup aledger_ftdetect
  autocmd!
  autocmd BufNewFile,BufRead *.journal,*.hledger,*.ledger
        \ setfiletype hledger
  autocmd BufNewFile,BufRead *.rules setfiletype aledger-rules
augroup END
