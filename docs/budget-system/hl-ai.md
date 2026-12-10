# hl ai — Your AI Accounting Assistant

Talk to your finances in plain English. Ask questions, get charts, and explore your spending — no hledger syntax required.

---

## Getting Started

```bash
hl ai
```

That's it. You're now in a chat session with an AI that has full access to your financial data. Type a question and get an answer.

### Things You Can Ask

```
How much did I spend on groceries this month?

What are my top 5 expense categories?

Compare my food spending in January vs February.

Am I over budget on dining out?

Show me all transactions from Amazon this year.

What's my net savings rate?

How much do I spend on subscriptions?

Plot my monthly expenses as a bar chart.
```

The AI translates your questions into hledger queries, runs them, and explains the results in plain language.

---

## Quick Examples

### One-Off Questions (No Chat Needed)

```bash
# Ask a single question without entering the chat
hl ai run "How much did I spend on food in January?"

# Get a quick answer and return to your shell
hl ai run "What's my bank balance?"
```

### Interactive Chat Session

```bash
$ hl ai

> What were my biggest expenses last month?

[AI runs hledger queries and responds with a breakdown]

> Can you show that as a pie chart?

[AI generates a chart]

> How does that compare to my budget?

[AI runs budget comparison]

> /quit
```

The AI remembers context within a session — you can ask follow-up questions naturally.

---

## Slash Commands

Type these during a chat session for control beyond questions:

### Session Management

| Command | What It Does |
|---|---|
| `/session list` | List all saved sessions |
| `/session new` | Start a fresh session |
| `/session save` | Save the current session |
| `/session open` | Open a previous session |
| `/session title My Budget Review` | Name the current session |
| `/session delete` | Delete a session |

Sessions are saved locally — your conversations persist between uses.

### Tool Control

| Command | What It Does |
|---|---|
| `/mcp list` | Show available AI tool servers |
| `/mcp on hledger` | Enable the hledger tools |
| `/mcp off chart` | Disable chart generation |
| `/mcp set hledger chart` | Enable only specific servers |

**MCP servers** are the tools the AI can use:

| Server | Capability |
|---|---|
| `hledger` | Query your journal (balances, registers, reports) |
| `chart` | Generate charts and visualizations |
| `obsidian` | Access Obsidian notes (if configured) |
| `file` | Read and write files |

### Display & Behavior

| Command | What It Does |
|---|---|
| `/think` | Toggle showing the AI's reasoning process |
| `/verbose` | Toggle detailed output |
| `/model gpt-4o` | Switch AI model |
| `/set emacs` | Use Emacs-style line editing |
| `/set vi` | Use Vi-style line editing |
| `/clear` | Clear conversation history |
| `/export report.md` | Export conversation to a file |

### Help & Exit

| Command | What It Does |
|---|---|
| `/help` | Show all available commands |
| `/shortcut` | Show keyboard shortcuts |
| `/quit` | Exit (also: `/exit`, `/q`, `Ctrl-D`) |

---

## Practical Workflows

### Monthly Budget Review

```
> How am I doing on my budget this month?
> Which categories am I over budget on?
> Show me the daily spending trend for food this month as a line chart.
> What should I adjust for next month?
```

### Expense Investigation

```
> Show me all transactions over $100 this month.
> How much have I spent at Amazon this year?
> What's the trend of my utility bills over the last 6 months?
```

### Income Analysis

```
> What's my average monthly income?
> How does this month's income compare to the average?
> Plot my income vs expenses for the last 6 months.
```

### Planning

```
> Based on my spending history, what should my grocery budget be?
> What are my recurring monthly expenses?
> If I cut dining out in half, how much would I save per year?
```

---

## Configuration

### Config File

Settings are stored in `~/.config/hledger/hledger-ai.yaml`:

```yaml
openai_api:
  model: gpt-4o
  endpoint: https://api.openai.com/v1
  timeout: 120

settings:
  input_mode: emacs
  thinking: false
  verbose: false
```

### Command-Line Overrides

```bash
# Use a specific model
hl ai --model gpt-4o-mini

# Use a different API endpoint (e.g., local Ollama)
hl ai --endpoint http://localhost:11434/v1

# Enable thinking mode (shows AI reasoning)
hl ai --think

# Set a longer timeout for complex queries
hl ai -t 180
```

### API Key

Set your API key as an environment variable:

```bash
export OPENAI_API_KEY="sk-..."
```

Add this to your shell profile (`~/.bashrc` or `~/.zshrc`) to make it permanent.

---

## Tips

1. **Be specific**: "How much did I spend on groceries in February?" works better than "What about groceries?"

2. **Ask for charts**: The AI can generate bar charts, line charts, pie charts, and more. Just ask: "Show me a bar chart of monthly expenses."

3. **Use sessions for recurring reviews**: Save a monthly review session and revisit it next month. The AI remembers your previous conversation.

4. **Non-interactive mode for scripts**: Use `hl ai run "question"` in shell scripts or cron jobs to generate automated reports.

5. **Start simple**: You don't need to know hledger syntax. Ask questions the way you'd ask a financial advisor.

---

## Troubleshooting

### "No API key"
Set `OPENAI_API_KEY` in your environment. See Configuration above.

### Slow responses
Try a faster model: `hl ai --model gpt-4o-mini`

### Wrong data
The AI reads from `main.journal`. Make sure your latest transactions are imported: `hl import`

### Charts not working
Check that the `chart` MCP server is enabled: type `/mcp list` in a session.

---

## See Also

- [reference/hl-ai.md](reference/hl-ai.md) — full command reference (all flags and options)
- [Getting Started](getting-started.md) — first-time setup
