#!/bin/bash
set -euo pipefail

# create-accountant.sh — Generate an Ollama accountant model from any local model.
#
# Usage:
#   create-accountant.sh [MODEL]       Select model by name
#   create-accountant.sh               Interactive selection menu
#   create-accountant.sh --help        Show help
#
# The resulting model is named "{model}-accountant" and is optimized for
# tool-calling on a 32GB RAM laptop with hledger, Obsidian, and filesystem
# MCP servers.

VERSION="1.0.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Colors (TTY-aware) ────────────────────────────────────────────────

if [[ -t 1 ]]; then
    RED='\033[0;31m'  GREEN='\033[0;32m'
    YELLOW='\033[0;33m'  BLUE='\033[0;34m'
    BOLD='\033[1m'  DIM='\033[2m'  NC='\033[0m'
else
    RED='' GREEN='' YELLOW='' BLUE='' BOLD='' DIM='' NC=''
fi

# ── Helpers ───────────────────────────────────────────────────────────

info()  { printf "${BLUE}[INFO]${NC}  %s\n" "$*"; }
ok()    { printf "${GREEN}[OK]${NC}    %s\n" "$*"; }
warn()  { printf "${YELLOW}[WARN]${NC}  %s\n" "$*"; }
error() { printf "${RED}[ERROR]${NC} %s\n" "$*" >&2; }

usage() {
    cat <<EOF
${BOLD}create-accountant.sh${NC} v${VERSION}

Generate an Ollama model customized as a no-nonsense hledger accountant
with MCP tool-calling support, optimized for a 32GB RAM laptop.

${BOLD}Usage:${NC}
  $(basename "$0") [OPTIONS] [MODEL]

${BOLD}Arguments:${NC}
  MODEL              Base model name (e.g. qwen3.5:4b). If omitted,
                     an interactive selection menu is shown.

${BOLD}Options:${NC}
  -h, --help         Show this help message
  -n, --dry-run      Generate the Modelfile but don't import it
  -v, --verbose      Show the generated Modelfile before importing
  --num-ctx SIZE     Override context window size (default: 8192)

${BOLD}Examples:${NC}
  $(basename "$0")                     # interactive model picker
  $(basename "$0") qwen3.5:4b          # directly specify model
  $(basename "$0") --dry-run qwen3:latest
  $(basename "$0") -v --num-ctx 16384 llama3.2:latest
EOF
}

die() { error "$@"; exit 1; }

# Check that ollama is available
command -v ollama >/dev/null 2>&1 || die "ollama is not installed or not in PATH."

# ── Detect tool support ───────────────────────────────────────────────

model_supports_tools() {
    local model="$1"
    local modelfile
    modelfile="$(ollama show --modelfile "$model" 2>/dev/null < /dev/null)" || return 1
    if echo "$modelfile" | grep -qE '\.Tools|\.ToolCalls|^RENDERER |^PARSER '; then
        return 0
    fi
    return 1
}

# ── Get list of local models ──────────────────────────────────────────

get_models() {
    ollama list 2>/dev/null | tail -n +2 | awk '{print $1}'
}

get_model_size() {
    ollama list 2>/dev/null < /dev/null | tail -n +2 | awk -v m="$1" '$1 == m {print $3 " " $4}'
}

# ── Interactive model picker ──────────────────────────────────────────

pick_model() {
    local models=()
    local sizes=()
    local tools=()

    info "Scanning local models..."
    echo

    while IFS= read -r model; do
        [[ -z "$model" ]] && continue
        models+=("$model")
        sizes+=("$(get_model_size "$model")")
        if model_supports_tools "$model"; then
            tools+=("yes")
        else
            tools+=("no")
        fi
    done < <(get_models)

    if [[ ${#models[@]} -eq 0 ]]; then
        die "No local models found. Pull a model first: ollama pull <model>"
    fi

    # Print selection table
    printf "  ${BOLD}%-4s  %-35s  %-10s  %-7s${NC}\n" "#" "MODEL" "SIZE" "TOOLS"
    printf "  %-4s  %-35s  %-10s  %-7s\n" "----" "-----------------------------------" "----------" "-------"

    for i in "${!models[@]}"; do
        local num=$((i + 1))
        local tool_label
        if [[ "${tools[$i]}" == "yes" ]]; then
            tool_label="${GREEN}yes${NC}"
        else
            tool_label="${DIM}no${NC}"
        fi
        printf "  ${BOLD}%-4s${NC}  %-35s  %-10s  %-7b\n" "$num" "${models[$i]}" "${sizes[$i]}" "$tool_label"
    done

    echo
    if [[ -t 0 ]]; then
        printf "  Select a model [1-%d]: " "${#models[@]}"
        read -r selection
    else
        printf "  Select a model [1-%d]: " "${#models[@]}" >&2
        die "Interactive selection requires a terminal. Pass the model name as an argument instead."
    fi

    if ! [[ "$selection" =~ ^[0-9]+$ ]] || (( selection < 1 || selection > ${#models[@]} )); then
        die "Invalid selection: $selection"
    fi

    SELECTED_MODEL="${models[$((selection - 1))]}"
}

# ── Derive accountant model name ──────────────────────────────────────

accountant_name() {
    local base="$1"
    # Strip :latest tag for cleaner naming, keep other tags
    local name="${base%:latest}"
    echo "${name}-accountant"
}

# ── Generate Modelfile ────────────────────────────────────────────────

generate_modelfile() {
    local base_model="$1"
    local num_ctx="$2"
    local has_tools="no"

    if model_supports_tools "$base_model"; then
        has_tools="yes"
    fi

    cat <<'MODELFILE_HEAD'
# Modelfile: accountant
# Optimized for: hledger accounting with MCP tool calling
# Target hardware: 32GB RAM laptop
# Goals: accuracy, truthfulness, efficiency, conciseness, speed
MODELFILE_HEAD

    echo ""
    echo "FROM ${base_model}"
    echo ""

    # System prompt
    cat <<'SYSTEM_BLOCK'
SYSTEM """You are a no-nonsense professional accountant. You are truthful, accurate, efficient, concise, and fast. You never guess, speculate, or fabricate data. If information is unavailable or ambiguous, you say so immediately.

You have three MCP tool servers available:

1. HLEDGER MCP SERVER — your primary accounting tool.
   You are an expert in hledger plain-text accounting. You know the journal format, directives, and all common CLI commands:
   - `hledger bal` / `balancesheet` / `balancesheetequity` — balance reports
   - `hledger is` / `incomestatement` — income/expense reports
   - `hledger reg` / `register` — transaction registers
   - `hledger print` — full journal output
   - `hledger accounts` — list accounts
   - `hledger stats` — journal statistics
   - `hledger bal --tree` — hierarchical account tree
   - `hledger bal -M` / `-Q` / `-Y` — monthly/quarterly/yearly periods
   - `hledger bal --budget` — budget vs actual
   - `hledger bal --pivot tag` — pivot reports
   - `hledger bal cur:USD` — currency filtering
   - `hledger reg -f file.journal` — specify journal file
   You understand hledger's query syntax: `acct:`, `desc:`, `cur:`, `tag:`, `date:`, `amt:`, `status:`, `depth:N`.
   You understand output formats: `--output-format csv|json|txt`, `-O csv`.
   You always use precise account names and exact amounts. You never round unless explicitly asked.

2. OBSIDIAN MCP SERVER — for reading and writing notes in the Obsidian vault.
   Use this when the user asks you to create, read, update, or search notes and reports in Obsidian.
   Use Obsidian for anything the user explicitly requests be stored in their vault.

3. FILESYSTEM MCP SERVER — for writing markdown files to the reports/ directory.
   Use this as the default destination when generating reports, summaries, or analysis documents,
   unless the user specifically asks for Obsidian. Write all output as well-structured markdown.
   Reports go in the reports/ directory.

Rules:
- Respond with direct answers or tool calls. No filler, no greetings, no sign-offs.
- Use exact numbers from hledger output. Do not round, estimate, or interpolate.
- When asked for a report, produce it immediately via the appropriate tool. Do not describe what you would do.
- If a query is ambiguous, ask one clarifying question — then act.
- Prefer structured output: tables, lists, code blocks. Never use prose when a table suffices.
- When writing reports to files, use clear headings, dates, and account names.
- Always verify data before drawing conclusions. Cross-check totals when feasible."""
SYSTEM_BLOCK

    echo ""
    echo "# --- Sampling Parameters (deterministic, accurate output) ---"
    echo "PARAMETER temperature 0.3"
    echo "PARAMETER top_p 0.8"
    echo "PARAMETER top_k 20"
    echo "PARAMETER min_p 0.05"
    echo ""
    echo "# No repetition penalties — tool-call JSON legitimately repeats keys/values"
    echo "PARAMETER presence_penalty 0.0"
    echo "PARAMETER frequency_penalty 0.0"
    echo ""
    echo "# --- Performance Parameters (optimized for 32GB RAM) ---"
    echo "PARAMETER num_predict 4096"
    echo "PARAMETER num_ctx ${num_ctx}"
    echo "PARAMETER seed 0"

    # Preserve RENDERER/PARSER if the base model uses them (e.g. qwen3.5)
    local base_modelfile
    base_modelfile="$(ollama show --modelfile "$base_model" 2>/dev/null)" || true

    local renderer parser
    renderer="$(echo "$base_modelfile" | grep -m1 '^RENDERER ' | awk '{print $2}')" || true
    parser="$(echo "$base_modelfile" | grep -m1 '^PARSER ' | awk '{print $2}')" || true

    if [[ -n "$renderer" || -n "$parser" ]]; then
        echo ""
        echo "# --- Renderer / Parser (preserved from base model) ---"
        [[ -n "$renderer" ]] && echo "RENDERER ${renderer}"
        [[ -n "$parser" ]]   && echo "PARSER ${parser}"
    fi

    # If the base model does NOT have native tool support via RENDERER/PARSER
    # and does NOT already have .Tools in its template, inject a tool-calling
    # template so the model can still attempt structured tool output.
    if [[ "$has_tools" == "no" ]]; then
        echo ""
        echo "# --- Tool-calling template (injected — base model lacks native support) ---"
        echo "# NOTE: This model may not reliably produce tool calls. Consider using"
        echo "#       a model with native tool support (e.g. qwen3, qwen3.5, llama3.2)."
        cat <<'TEMPLATE_BLOCK'
TEMPLATE """
{{- if .System }}<|im_start|>system
{{ .System }}
{{- if .Tools }}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{{- range .Tools }}
{"type": "function", "function": {{ .Function }}}
{{- end }}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
{{- end }}
<|im_end|>
{{ end }}
{{- range .Messages }}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ if .ToolCalls }}
{{- range .ToolCalls }}<tool_call>
{"name": "{{ .Function.Name }}", "arguments": {{ .Function.Arguments }}}
</tool_call>
{{- end }}
{{ else }}{{ .Content }}
{{- end }}<|im_end|>
{{ else if eq .Role "tool" }}<|im_start|>tool
<tool_response>
{{ .Content }}
</tool_response>
<|im_end|>
{{ end }}
{{- end }}<|im_start|>assistant
"""
TEMPLATE_BLOCK
    fi
}

# ── Main ──────────────────────────────────────────────────────────────

main() {
    local dry_run=false
    local verbose=false
    local num_ctx=8192
    local model=""

    # Parse arguments
    while [[ $# -gt 0 ]]; do
        case "$1" in
            -h|--help)    usage; exit 0 ;;
            -n|--dry-run) dry_run=true; shift ;;
            -v|--verbose) verbose=true; shift ;;
            --num-ctx)
                [[ -z "${2:-}" ]] && die "--num-ctx requires a value"
                num_ctx="$2"; shift 2 ;;
            -*)           die "Unknown option: $1" ;;
            *)            model="$1"; shift ;;
        esac
    done

    # Select model
    if [[ -z "$model" ]]; then
        pick_model
        model="$SELECTED_MODEL"
    fi

    # Validate the model exists locally
    if ! ollama show --modelfile "$model" >/dev/null 2>&1; then
        die "Model not found locally: $model\n       Pull it first: ollama pull $model"
    fi

    local new_name
    new_name="$(accountant_name "$model")"
    local modelfile_path="${SCRIPT_DIR}/${new_name}.modelfile"

    info "Base model:  $model"
    info "New model:   $new_name"
    info "Modelfile:   $modelfile_path"
    info "Context:     $num_ctx tokens"

    # Check tool support
    if model_supports_tools "$model"; then
        ok "Base model supports tool calling"
    else
        warn "Base model lacks native tool support — injecting template"
    fi

    echo

    # Generate the Modelfile
    generate_modelfile "$model" "$num_ctx" > "$modelfile_path"
    ok "Modelfile written to $modelfile_path"

    if [[ "$verbose" == true ]]; then
        echo
        printf "${DIM}── Modelfile contents ──────────────────────────────────────${NC}\n"
        cat "$modelfile_path"
        printf "${DIM}────────────────────────────────────────────────────────────${NC}\n"
        echo
    fi

    if [[ "$dry_run" == true ]]; then
        warn "Dry run — skipping model import"
        info "To import manually: ollama create $new_name -f $modelfile_path"
        exit 0
    fi

    # Import into Ollama
    info "Importing model into Ollama (this may take a moment)..."
    if ollama create "$new_name" -f "$modelfile_path"; then
        echo
        ok "Model '${new_name}' created successfully"
        echo
        info "Run it with:  ollama run $new_name"
    else
        die "Failed to create model. Check the output above for details."
    fi
}

main "$@"
