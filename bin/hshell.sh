# If "$(dirname $LEDGER_FILE)/bin" exists and isn't already in $PATH, add it to the PATH
[ -d "$(dirname LEDGER_FILE)/bin" ] && [[ ":$PATH:" != *":$(dirname $LEDGER_FILE)/bin:"* ]] && export PATH="$(dirname LEDGER_FILE)/bin:$PATH"

# hl + hledger BASH completions
eval "$(hl completions)"

