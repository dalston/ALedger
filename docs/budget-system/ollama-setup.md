# Local AI with Ollama

Run AI-powered accounting tools entirely on your own hardware. No cloud APIs, no subscriptions, no data leaving your machine.

## Why Local AI?

- **Privacy** -- financial data never leaves your computer
- **Free** -- no API keys, no per-token billing
- **Offline** -- works without internet after initial model download
- **Fast for small tasks** -- categorizing transactions, answering budget questions

## What Uses Ollama in This Project

| Tool | What It Does | Default Model |
|---|---|---|
| `hl classify` | Auto-categorize bank CSV transactions | `qwen2.5:3b` |
| `hl ai` | Interactive AI accounting assistant | Configurable (see below) |

`hl classify` talks directly to Ollama's native API. `hl ai` uses the OpenAI-compatible endpoint (`/v1`) that Ollama provides, which means it works with both Ollama and cloud APIs using the same interface.

---

## Installation

### Linux

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

This installs Ollama and starts it as a systemd service. Verify:

```bash
ollama --version
systemctl status ollama
```

### Windows

**Option A** -- PowerShell (run as Administrator):

```powershell
irm https://ollama.com/install.ps1 | iex
```

**Option B** -- Download the installer directly:

1. Download `OllamaSetup.exe` from https://ollama.com/download
2. Run the installer
3. Ollama starts automatically in the system tray

Verify from a terminal:

```powershell
ollama --version
```

### Post-Install (Both Platforms)

Ollama runs a local server on `http://localhost:11434`. Confirm it's running:

```bash
ollama list          # shows downloaded models (empty at first)
ollama serve         # start manually if not running as a service
```

---

## Pulling a Model

Download a model before first use:

```bash
ollama pull qwen3:8b
```

This downloads once (~5 GB) and runs locally from then on. To see what you have:

```bash
ollama list
```

---

## Recommended Models

The tools in this project need models that can:

1. **Follow structured instructions** -- parse CSV fields, match merchant names to categories
2. **Use tools (function calling)** -- call hledger MCP tools to query balances and transactions
3. **Respond quickly** -- categorizing 50 transactions should take seconds, not minutes
4. **Run on consumer hardware** -- 8–16 GB RAM, no dedicated GPU required

Not every model does all of these well. The table below compares models specifically for this accounting use case.

### Model Comparison

| Model | Parameters | Download | RAM Needed | Tool Calling | Speed | Accuracy | Best For |
|---|---|---|---|---|---|---|---|
| **Qwen 3 8B** | 8B | 5.2 GB | ~10 GB | Yes (native) | Fast | Very good | **Best overall pick** -- strong tool use, fast, accurate categorization |
| **Qwen 3 4B** | 4B | 2.5 GB | ~6 GB | Yes (native) | Very fast | Good | Low-RAM machines; acceptable accuracy with faster responses |
| **Qwen 3 14B** | 14B | 9.3 GB | ~16 GB | Yes (native) | Moderate | Excellent | Better reasoning when you have 16+ GB RAM |
| **Phi-4 Mini** | 3.8B | 2.5 GB | ~6 GB | Yes (native) | Very fast | Good | Lightweight alternative; strong math/reasoning for its size |
| **Mistral Nemo** | 12B | 7.1 GB | ~12 GB | Yes (native) | Moderate | Very good | Broad knowledge; good for conversational `hl ai` sessions |
| **Llama 3.1 8B** | 8B | 4.9 GB | ~10 GB | Yes (native) | Fast | Good | Widely tested; solid fallback if Qwen doesn't suit you |
| **Gemma 3 4B** | 4B | 3.3 GB | ~7 GB | Prompt only | Very fast | Fair | Not recommended -- no native tool calling |
| **Gemma 3 12B** | 12B | 8.1 GB | ~14 GB | Prompt only | Moderate | Good | Not recommended -- no native tool calling |

#### How to Read This Table

- **RAM Needed** = approximate total system RAM consumed while the model is loaded. Your OS and other programs need RAM too -- add 2–4 GB on top.
- **Tool Calling** = whether the model natively supports function/tool calling through Ollama's API. "Prompt only" means tool use requires brittle prompt engineering and is unreliable.
- **Speed** = relative response time for a typical categorization or budget query on consumer hardware (no GPU).
- **Accuracy** = how well the model handles structured accounting tasks (categorization, balance queries, budget analysis).

### Limitations by Model

| Model | Key Limitations |
|---|---|
| **Qwen 3 8B** | Thinking mode (`/think`) adds latency; disable with `/no_think` for routine tasks. Occasional hallucination on obscure account names. |
| **Qwen 3 4B** | Smaller context window (40K vs 256K at default quant). May struggle with complex multi-step reasoning. More likely to miscategorize ambiguous merchants. |
| **Qwen 3 14B** | Requires 16 GB RAM minimum. Slower first-token time. Overkill for simple categorization tasks. |
| **Phi-4 Mini** | Limited world knowledge -- may not recognize niche merchants. Context window drops to 4K at q8 and fp16 quants. Newer model with less community testing. |
| **Mistral Nemo** | Larger download (7 GB) for moderate gains over 8B models. Older architecture; Qwen 3 generally outperforms it on structured tasks. |
| **Llama 3.1 8B** | Tool calling works but is less refined than Qwen 3. Tends toward verbose responses. Can over-explain when you want a direct answer. |
| **Gemma 3 (all)** | **No native tool calling.** Cannot reliably call hledger MCP tools. Not suitable for `hl ai` interactive sessions. Acceptable only for simple `hl classify` categorization where tool use isn't needed. |

### Recommendation

**Start with `qwen3:8b`.** It has the best balance of speed, accuracy, and tool-calling reliability for accounting tasks. If your machine has less than 10 GB of RAM, use `qwen3:4b` or `phi4-mini` instead.

```bash
ollama pull qwen3:8b
```

---

## Quantized Versions

Quantization shrinks a model by reducing numeric precision. Lower quantization = smaller download, less RAM, faster responses, but reduced accuracy. For accounting tasks where precision matters, don't go below Q4.

### Qwen 3 8B Quantizations

| Tag | Quantization | Download | RAM Needed | Quality | Recommended? |
|---|---|---|---|---|---|
| `qwen3:8b` | Q4_K_M | 5.2 GB | ~10 GB | Good | **Yes -- default, best balance** |
| `qwen3:8b-q8_0` | Q8_0 | 8.9 GB | ~14 GB | Very good | Yes, if you have the RAM |
| `qwen3:8b-fp16` | FP16 (none) | 16 GB | ~20 GB | Best | Only with 32+ GB RAM |

### Qwen 3 4B Quantizations

| Tag | Quantization | Download | RAM Needed | Quality | Recommended? |
|---|---|---|---|---|---|
| `qwen3:4b` | Q4_K_M | 2.5 GB | ~6 GB | Good | **Yes -- default** |
| `qwen3:4b-q8_0` | Q8_0 | 4.4 GB | ~8 GB | Very good | Yes, if you have the RAM |
| `qwen3:4b-fp16` | FP16 (none) | 8.1 GB | ~12 GB | Best | Better to use qwen3:8b Q4 instead |

### Phi-4 Mini Quantizations

| Tag | Quantization | Download | RAM Needed | Context | Recommended? |
|---|---|---|---|---|---|
| `phi4-mini` | Q4_K_M | 2.5 GB | ~6 GB | 128K | **Yes -- default** |
| `phi4-mini:3.8b-q8_0` | Q8_0 | 4.1 GB | ~8 GB | 4K | Caution: context drops to 4K |
| `phi4-mini:3.8b-fp16` | FP16 (none) | 7.7 GB | ~12 GB | 4K | Not recommended: 4K context too small |

### Llama 3.1 8B Quantizations

| Tag | Quantization | Download | RAM Needed | Quality | Recommended? |
|---|---|---|---|---|---|
| `llama3.1:8b` | Q4_K_M | 4.9 GB | ~10 GB | Good | **Yes -- default** |
| `llama3.1:8b-q8_0` | Q8_0 | 8.5 GB | ~14 GB | Very good | Yes, if you have the RAM |
| `llama3.1:8b-q6_K` | Q6_K | 6.6 GB | ~12 GB | Good+ | Good middle ground |
| `llama3.1:8b-fp16` | FP16 (none) | 16 GB | ~20 GB | Best | Only with 32+ GB RAM |

### Mistral Nemo 12B Quantizations

| Tag | Quantization | Download | RAM Needed | Quality | Recommended? |
|---|---|---|---|---|---|
| `mistral-nemo` | Q4_0 | 7.1 GB | ~12 GB | Good | **Yes -- default** |
| `mistral-nemo:12b-instruct-2407-q4_K_M` | Q4_K_M | 7.5 GB | ~12 GB | Good+ | Slightly better than Q4_0 |
| `mistral-nemo:12b-instruct-2407-q6_K` | Q6_K | 10 GB | ~16 GB | Very good | For 16+ GB RAM systems |
| `mistral-nemo:12b-instruct-2407-q8_0` | Q8_0 | 13 GB | ~18 GB | Excellent | For 24+ GB RAM systems |
| `mistral-nemo:12b-instruct-2407-q2_K` | Q2_K | 4.8 GB | ~8 GB | Poor | **Not recommended** -- too lossy for accounting |

### Understanding the Labels

| Quantization | Bits per Weight | Relative Quality | When to Use |
|---|---|---|---|
| **Q2_K** | ~2 bits | Poor | Never for accounting -- too many errors |
| **Q3_K_M** | ~3 bits | Fair | Tight RAM only; expect mistakes |
| **Q4_K_M** | ~4 bits | Good | **Default for most users** |
| **Q5_K_M** | ~5 bits | Good+ | When you want slightly better accuracy |
| **Q6_K** | ~6 bits | Very good | Good balance for 16 GB RAM systems |
| **Q8_0** | 8 bits | Excellent | Near full quality; needs more RAM |
| **FP16** | 16 bits | Best | Full precision; needs 2x the RAM |

**Rule of thumb for accounting:** Q4_K_M is the floor. Below Q4, models start making categorization errors and misreading amounts. If you have extra RAM, Q8_0 is noticeably better at understanding merchant names and account hierarchies.

---

## Configuration

### For `hl classify`

`hl classify` uses Ollama directly. Specify the model with `--model`:

```bash
# Default (qwen2.5:3b -- lightweight, fast)
hl classify import/export_20260301.csv

# Use a better model
hl classify import/export_20260301.csv --model qwen3:8b

# Use a specific API URL (if Ollama is on another machine)
hl classify import/export_20260301.csv --api-url http://192.168.1.100:11434
```

### For `hl ai`

`hl ai` defaults to Ollama at `http://localhost:11434/v1`. Configure the model in `~/.config/hledger/hledger-ai.yaml`:

```yaml
openai_api:
  model: qwen3:8b
  endpoint: http://localhost:11434/v1
  timeout: 120
```

Or override on the command line:

```bash
# Use a specific model
hl ai --model qwen3:8b

# Point to a remote Ollama instance
hl ai --endpoint http://192.168.1.100:11434/v1 --model qwen3:8b
```

No API key is needed for Ollama. If you see a "No API key" error, set a dummy value:

```bash
export OPENAI_API_KEY="ollama"
```

### Switching Between Ollama and Cloud APIs

The same `hl ai` tool works with both local Ollama and cloud providers:

```bash
# Local Ollama (default)
hl ai --model qwen3:8b

# OpenAI
hl ai --endpoint https://api.openai.com/v1 --model gpt-4o
export OPENAI_API_KEY="sk-..."

# Anthropic (via compatible proxy)
hl ai --endpoint https://your-proxy/v1 --model claude-sonnet-4-20250514
```

---

## System Requirements

### Minimum (4B models)

| Component | Requirement |
|---|---|
| RAM | 8 GB total (6 GB free) |
| Disk | 5 GB free for model storage |
| CPU | Any modern x86_64 or ARM64 |
| GPU | Not required |
| OS | Linux (kernel 4.x+), Windows 10+ |

### Recommended (8B models)

| Component | Requirement |
|---|---|
| RAM | 16 GB total (10 GB free) |
| Disk | 10 GB free for model storage |
| CPU | 4+ cores, AVX2 support |
| GPU | Optional; NVIDIA with 8+ GB VRAM speeds things up significantly |
| OS | Linux (kernel 5.x+), Windows 10+ |

### For 12–14B Models

| Component | Requirement |
|---|---|
| RAM | 24 GB total (16 GB free) |
| Disk | 15 GB free |
| GPU | Strongly recommended; NVIDIA with 12+ GB VRAM |

### GPU Acceleration

Ollama automatically uses your GPU if available:

- **NVIDIA** -- CUDA support. Requires drivers 525+ and CUDA 12+. Most cards with 6+ GB VRAM work.
- **AMD** -- ROCm support on Linux. Limited Windows support.
- **Apple Silicon** -- Metal acceleration. M1/M2/M3 Macs work very well with unified memory.
- **No GPU** -- CPU-only works fine for 4B and 8B models. Expect 2–5x slower than GPU.

Check GPU detection:

```bash
ollama ps        # shows loaded models and which device they're using
```

---

## Troubleshooting

### "Cannot reach Ollama"

```bash
# Is Ollama running?
ollama list

# Start it manually
ollama serve

# Check the port
curl http://localhost:11434/api/tags
```

### "Model not found"

```bash
# Pull the model first
ollama pull qwen3:8b

# Verify it downloaded
ollama list
```

### Slow responses

```bash
# Check if model is loaded and what device it's on
ollama ps

# Try a smaller model
ollama pull qwen3:4b

# Try a more aggressive quantization
ollama pull qwen3:8b   # Q4_K_M default -- usually fast enough
```

### Out of memory

```bash
# Use a smaller model
ollama pull phi4-mini   # 2.5 GB, runs in 6 GB RAM

# Or a smaller quantization of a larger model
ollama pull qwen3:4b    # 2.5 GB

# Unload unused models (Ollama keeps them in RAM for 5 min)
ollama stop qwen3:8b
```

### Wrong categorizations

If the model frequently miscategorizes transactions:

1. Try a larger model (`qwen3:8b` instead of `qwen3:4b`)
2. Try a higher quantization (`qwen3:8b-q8_0` instead of default Q4)
3. Add explicit rules to `rules/prosperity-checking-x0697.rules` for known merchants -- rules always override AI

---

## Quick Start

```bash
# 1. Install Ollama
curl -fsSL https://ollama.com/install.sh | sh     # Linux
# or download from https://ollama.com/download      # Windows

# 2. Pull the recommended model
ollama pull qwen3:8b

# 3. Test it
ollama run qwen3:8b "What expense category would 'WALMART SUPERCENTER' fall under?"

# 4. Use with hl tools
hl classify import/export_20260301.csv --model qwen3:8b
hl ai --model qwen3:8b
```

---

## See Also

[hl ai Guide](hl-ai.md), [hl classify Reference](reference/hl-classify.md), [hl ai Reference](reference/hl-ai.md), [Categorizing](categorizing.md)
