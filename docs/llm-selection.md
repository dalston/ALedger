# LLM selection — ALedger (Ollama, local only)

> AI is optional. Rules/heuristics are the core. This doc is the model choice only.

## Workstation

| Item | Spec |
|---|---|
| OS | openSUSE Tumbleweed |
| CPU | 22 × Intel Core Ultra 7 165H |
| RAM | 64 GiB (62.4 usable) |
| GPU | Intel Arc |
| Machine | Surface Laptop 6 for Business |

## Choice

| Model | Role | Size | Why |
|---|---|---|---|
| `qwen3:8b` (Q4_K_M) | Default | ~5 GB | Best quality that fits comfortably in 64 GB RAM with headroom for the OS, Docker, and hledger; strong at short structured outputs (categorisation, extraction); Qwen3 is the successor to the prototype's Qwen2.5 line. |
| `qwen2.5:3b` | Fallback | ~2 GB | Fast, low memory; the prototype's default. Use when RAM is constrained or for quick categorisation passes. |

| Rejected | Why |
|---|---|
| `qwen2.5:7b` | Superseded by Qwen3:8B at similar size; no advantage on this hardware. |
| `llama3.1:8b` | Comparable size, weaker than Qwen3 on structured/short outputs in this use. |
| `llama3.2:3b` | Weaker than Qwen2.5:3B for this task; no advantage. |
| `gemma3:4b` | Good, but Qwen3:8B fits and is stronger; keep as an alternate to try. |
| 14B+ models | Fit in 64 GB, but slower on Arc/CPU-only inference; no need for categorisation-grade tasks. Revisit if the AI role grows (free-form accounting chat). |

## Setup

```bash
ollama pull qwen3:8b
ollama pull qwen2.5:3b
ollama list
curl -s http://127.0.0.1:11434/api/tags | python3 -m json.tool
```

## Config

```yaml
# $ALEDGER_DATA/config/aledger.yaml
ollama:
  endpoint: http://127.0.0.1:11434
  model: qwen3:8b
  fallback_model: qwen2.5:3b
  enabled: true
  timeout: 120
```

## Error handling (fixed in this PR)

| Case | Old behaviour | New behaviour |
|---|---|---|
| Ollama down | "not reachable" (correct) | `OllamaUnreachable` — start Ollama |
| Model not pulled | Also reported as "not reachable" (wrong) | `OllamaModelMissing` (HTTP 404) — `ollama pull <model>` |
| Other HTTP error | Conflated / swallowed | `OllamaError` with status attached |

```bash
bin/aledger doctor   # distinguishes the three cases
```

## Docker

```bash
# Host Ollama (default in docker-compose.yml)
ALEDGER_OLLAMA_HOST=http://host.docker.internal:11434
# Or run Ollama as a compose service (uncomment in docker-compose.yml)
# and set ALEDGER_OLLAMA_HOST=http://ollama:11434
```
