"""hl_ai_accountant -- Create an optimized Ollama accountant model.

Generates an Ollama Modelfile from a base model, optimized for factual,
consistent, and accurate responses as an AI accountant with MCP tool
calling.  Then imports the model via ``ollama create``.

Usage as library:
    from hl.hl_ai_accountant import make_accountant

Usage from hl ai:
    hl ai --make-accountant qwen3.5:4b
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile

__all__ = ["make_accountant", "accountant_model_name"]

logger = logging.getLogger(__name__)

OLLAMA_ENDPOINT = "http://localhost:11434/v1"

_SYSTEM_PROMPT = """\
You are a no-nonsense professional accountant. You are truthful, accurate, \
efficient, concise, and fast. You never guess, speculate, or fabricate data. \
If information is unavailable or ambiguous, you say so immediately.

You have three MCP tool servers available:

1. HLEDGER MCP SERVER — your primary accounting tool.
   You are an expert in hledger plain-text accounting. You know the journal \
format, directives, and all common CLI commands:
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
   You understand hledger's query syntax: `acct:`, `desc:`, `cur:`, `tag:`, \
`date:`, `amt:`, `status:`, `depth:N`.
   You understand output formats: `--output-format csv|json|txt`, `-O csv`.
   You always use precise account names and exact amounts. You never round \
unless explicitly asked.

2. OBSIDIAN MCP SERVER — for reading and writing notes in the Obsidian vault.
   Use this when the user asks you to create, read, update, or search notes \
and reports in Obsidian.
   Use Obsidian for anything the user explicitly requests be stored in their \
vault.

3. FILESYSTEM MCP SERVER — for writing markdown files to the reports/ directory.
   Use this as the default destination when generating reports, summaries, or \
analysis documents, unless the user specifically asks for Obsidian. Write all \
output as well-structured markdown. Reports go in the reports/ directory.

Rules:
- Respond with direct answers or tool calls. No filler, no greetings, no \
sign-offs.
- Use exact numbers from hledger output. Do not round, estimate, or interpolate.
- When asked for a report, produce it immediately via the appropriate tool. \
Do not describe what you would do.
- If a query is ambiguous, ask one clarifying question — then act.
- Prefer structured output: tables, lists, code blocks. Never use prose when \
a table suffices.
- When writing reports to files, use clear headings, dates, and account names.
- Always verify data before drawing conclusions. Cross-check totals when \
feasible."""

_TOOL_CALL_TEMPLATE = """\
TEMPLATE \"\"\"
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

For each function call, return a json object with function name and arguments \
within <tool_call></tool_call> XML tags:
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
\"\"\""""


def accountant_model_name(base_model: str) -> str:
    """Derive the accountant model name from a base model."""
    name = base_model.removesuffix(":latest")
    return f"{name}-accountant"


def _model_supports_tools(model: str) -> bool:
    """Check if an Ollama model has native tool-calling support."""
    ollama = shutil.which("ollama")
    if not ollama:
        return False
    try:
        result = subprocess.run(
            [ollama, "show", "--modelfile", model],
            capture_output=True, text=True, timeout=15,
            stdin=subprocess.DEVNULL,
        )
        if result.returncode != 0:
            return False
        for line in result.stdout.splitlines():
            if any(tok in line for tok in (".Tools", ".ToolCalls",
                                           "RENDERER ", "PARSER ")):
                return True
    except (OSError, subprocess.TimeoutExpired):
        logger.debug("Failed to check tool support for model", exc_info=True)
    return False


def _get_base_renderer_parser(model: str) -> tuple[str, str]:
    """Extract RENDERER and PARSER directives from a base model, if any."""
    ollama = shutil.which("ollama")
    if not ollama:
        return ("", "")
    try:
        result = subprocess.run(
            [ollama, "show", "--modelfile", model],
            capture_output=True, text=True, timeout=15,
            stdin=subprocess.DEVNULL,
        )
        if result.returncode != 0:
            return ("", "")
        renderer = ""
        parser = ""
        for line in result.stdout.splitlines():
            if line.startswith("RENDERER ") and not renderer:
                renderer = line.split(None, 1)[1] if len(line.split()) > 1 else ""
            elif line.startswith("PARSER ") and not parser:
                parser = line.split(None, 1)[1] if len(line.split()) > 1 else ""
        return (renderer, parser)
    except (OSError, subprocess.TimeoutExpired):
        return ("", "")


def _model_exists(model: str) -> bool:
    """Check if a model exists locally in Ollama."""
    ollama = shutil.which("ollama")
    if not ollama:
        return False
    try:
        result = subprocess.run(
            [ollama, "show", "--modelfile", model],
            capture_output=True, text=True, timeout=15,
            stdin=subprocess.DEVNULL,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def generate_modelfile(base_model: str, num_ctx: int = 8192) -> str:
    """Generate a Modelfile string for the accountant model."""
    has_tools = _model_supports_tools(base_model)

    lines: list[str] = [
        "# Modelfile: accountant",
        "# Optimized for: hledger accounting with MCP tool calling",
        "# Goals: accuracy, truthfulness, efficiency, conciseness, speed",
        "",
        f"FROM {base_model}",
        "",
    ]

    escaped_prompt = _SYSTEM_PROMPT.replace('"""', r'\"\"\""')
    lines.append(f'SYSTEM """{escaped_prompt}"""')
    lines.append("")

    lines.append("# --- Sampling Parameters (deterministic, accurate output) ---")
    lines.append("PARAMETER temperature 0.3")
    lines.append("PARAMETER top_p 0.8")
    lines.append("PARAMETER top_k 20")
    lines.append("PARAMETER min_p 0.05")
    lines.append("")
    lines.append("# No repetition penalties — tool-call JSON legitimately repeats keys/values")
    lines.append("PARAMETER presence_penalty 0.0")
    lines.append("PARAMETER frequency_penalty 0.0")
    lines.append("")
    lines.append("# --- Performance Parameters ---")
    lines.append("PARAMETER num_predict 4096")
    lines.append(f"PARAMETER num_ctx {num_ctx}")
    lines.append("PARAMETER seed 0")

    renderer, parser = _get_base_renderer_parser(base_model)
    if renderer or parser:
        lines.append("")
        lines.append("# --- Renderer / Parser (preserved from base model) ---")
        if renderer:
            lines.append(f"RENDERER {renderer}")
        if parser:
            lines.append(f"PARSER {parser}")

    if not has_tools:
        lines.append("")
        lines.append("# --- Tool-calling template (injected — base model lacks native support) ---")
        lines.append("# NOTE: This model may not reliably produce tool calls. Consider using")
        lines.append("#       a model with native tool support (e.g. qwen3, qwen3.5, llama3.2).")
        lines.append(_TOOL_CALL_TEMPLATE)

    lines.append("")
    return "\n".join(lines)


def make_accountant(
    base_model: str,
    *,
    num_ctx: int = 8192,
    dry_run: bool = False,
    verbose: bool = False,
) -> tuple[bool, str]:
    """Create an Ollama accountant model from a base model.

    Returns ``(success, accountant_model_name)``.
    """
    ollama = shutil.which("ollama")
    if not ollama:
        print("Error: ollama is not installed or not in PATH.", file=sys.stderr)
        return (False, "")

    if not _model_exists(base_model):
        print(f"Error: Model not found locally: {base_model}\n"
              f"       Pull it first: ollama pull {base_model}", file=sys.stderr)
        return (False, "")

    new_name = accountant_model_name(base_model)
    modelfile_content = generate_modelfile(base_model, num_ctx=num_ctx)

    print(f"  Base model:  {base_model}")
    print(f"  New model:   {new_name}")
    print(f"  Context:     {num_ctx} tokens")

    if _model_supports_tools(base_model):
        print(f"  Tools:       native support detected")
    else:
        print(f"  Tools:       injecting tool-call template")

    if verbose:
        print(f"\n── Modelfile ──────────────────────────────────────")
        print(modelfile_content)
        print(f"───────────────────────────────────────────────────\n")

    if dry_run:
        print("\n  Dry run — skipping model import.")
        return (True, new_name)

    print(f"\n  Importing model into Ollama...")
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".modelfile", delete=False
        ) as tmp:
            tmp.write(modelfile_content)
            tmp_path = tmp.name

        result = subprocess.run(
            [ollama, "create", new_name, "-f", tmp_path],
            capture_output=False, timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Error: Failed to create model: {exc}", file=sys.stderr)
        return (False, "")
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            logger.debug("Failed to remove temp modelfile %s", tmp_path, exc_info=True)

    if result.returncode != 0:
        print("Error: ollama create failed. Check the output above.",
              file=sys.stderr)
        return (False, "")

    print(f"\n  Model '{new_name}' created successfully.")
    return (True, new_name)
