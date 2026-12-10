"""hl_ai_markdown -- Terminal markdown renderer and ANSI utilities.

Converts markdown text to ANSI-styled terminal output with syntax
highlighting, tables, and code blocks.  Also provides the ``Spinner``
status indicator and assorted terminal helpers.

    python3 -m hl.hl_ai_markdown --render FILE.md
    python3 -m hl.hl_ai_markdown --demo
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import threading
import time

try:
    import select

    import termios
except ImportError:          # pragma: no cover
    select = None   # type: ignore[assignment]
    termios = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

__all__ = [
    # ANSI constants
    "ANSI_BOLD",
    "ANSI_DIM",
    "ANSI_ITALIC",
    "ANSI_UNDERLINE",
    "ANSI_CYAN",
    "ANSI_GREEN",
    "ANSI_YELLOW",
    "ANSI_RED",
    "ANSI_MAGENTA",
    "ANSI_BLUE",
    "ANSI_RESET",
    "ANSI_BG_GRAY",
    "ANSI_BG_CODE",
    "ANSI_SYN_KEYWORD",
    "ANSI_SYN_STRING",
    "ANSI_SYN_NUMBER",
    "ANSI_SYN_COMMENT",
    "ANSI_SYN_BUILTIN",
    "ANSI_SYN_ACCOUNT",
    "ANSI_SYN_AMOUNT",
    "ANSI_SYN_DATE",
    "ANSI_SYN_OPERATOR",
    "ANSI_SYN_PLAIN",
    "ANSI_SAVE_CURSOR",
    "ANSI_RESTORE_CURSOR",
    "ANSI_CLEAR_LINE",
    # functions
    "detect_terminal_bg",
    "render_markdown",
    "terminal_width",
    "print_status",
    "format_elapsed",
    "print_wrapped",
    # classes
    "Spinner",
    "main",
]

# ---------------------------------------------------------------------------
# ANSI constants
# ---------------------------------------------------------------------------

ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_ITALIC = "\033[3m"
ANSI_UNDERLINE = "\033[4m"
ANSI_CYAN = "\033[36m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_RED = "\033[31m"
ANSI_MAGENTA = "\033[35m"
ANSI_BLUE = "\033[34m"
ANSI_RESET = "\033[0m"
ANSI_BG_GRAY = "\033[48;5;236m"
ANSI_BG_CODE = "\033[48;5;236m"

ANSI_SYN_KEYWORD = "\033[38;5;176m"
ANSI_SYN_STRING = "\033[38;5;180m"
ANSI_SYN_NUMBER = "\033[38;5;147m"
ANSI_SYN_COMMENT = "\033[38;5;245m"
ANSI_SYN_BUILTIN = "\033[38;5;117m"
ANSI_SYN_ACCOUNT = "\033[38;5;117m"
ANSI_SYN_AMOUNT = "\033[38;5;180m"
ANSI_SYN_DATE = "\033[38;5;147m"
ANSI_SYN_OPERATOR = "\033[38;5;251m"
ANSI_SYN_PLAIN = "\033[38;5;252m"
ANSI_SAVE_CURSOR = "\033[s"
ANSI_RESTORE_CURSOR = "\033[u"
ANSI_CLEAR_LINE = "\033[K"


# ---------------------------------------------------------------------------
# Terminal background detection
# ---------------------------------------------------------------------------


def detect_terminal_bg() -> None:
    """Detect terminal background color and adjust ``ANSI_BG_CODE`` / ``ANSI_BG_GRAY``."""
    global ANSI_BG_CODE, ANSI_BG_GRAY
    if termios is None or select is None:
        return
    try:
        if not os.isatty(sys.stdout.fileno()):
            return
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        try:
            old_attrs = termios.tcgetattr(fd)
            new_attrs = termios.tcgetattr(fd)
            new_attrs[3] = new_attrs[3] & ~termios.ECHO & ~termios.ICANON
            new_attrs[6][termios.VMIN] = 0
            new_attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, new_attrs)
            os.write(fd, b"\033]11;?\033\\")
            response = b""
            deadline = time.time() + 0.3
            while time.time() < deadline:
                r, _, _ = select.select([fd], [], [], 0.05)
                if r:
                    chunk = os.read(fd, 256)
                    if chunk:
                        response += chunk
                        if b"\\" in response or b"\007" in response:
                            break
            termios.tcsetattr(fd, termios.TCSANOW, old_attrs)
        finally:
            os.close(fd)
        decoded = response.decode("latin-1", errors="replace")
        m = re.search(
            r"rgb:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)", decoded
        )
        if m:
            rv = int(m.group(1)[:2], 16) / 255.0
            gv = int(m.group(2)[:2], 16) / 255.0
            bv = int(m.group(3)[:2], 16) / 255.0
            luminance = 0.299 * rv + 0.587 * gv + 0.114 * bv
            if luminance > 0.5:
                ANSI_BG_CODE = "\033[48;5;254m"
                ANSI_BG_GRAY = "\033[48;5;252m"
            else:
                ANSI_BG_CODE = "\033[48;5;236m"
                ANSI_BG_GRAY = "\033[48;5;238m"
    except (OSError, ValueError, AttributeError):
        logger.debug("Failed to detect terminal background color", exc_info=True)


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def render_markdown(text: str, width: int = 80) -> str:
    """Render markdown text to ANSI-styled terminal output."""
    lines = text.split("\n")
    output: list[str] = []
    in_code_block = False
    code_lang = ""
    code_lines: list[str] = []
    table_lines: list[str] = []

    def _flush_table():
        if table_lines:
            output.append(_render_table(table_lines))
            table_lines.clear()

    i = 0
    while i < len(lines):
        line = lines[i]

        if line.startswith("```"):
            _flush_table()
            if not in_code_block:
                in_code_block = True
                code_lang = line[3:].strip()
                code_lines = []
            else:
                if code_lang == "mermaid":
                    output.append(_render_mermaid_block(code_lines))
                else:
                    output.append(_render_code_block(code_lines, code_lang))
                in_code_block = False
                code_lang = ""
                code_lines = []
            i += 1
            continue

        if in_code_block:
            code_lines.append(line)
            i += 1
            continue

        if line.lstrip().startswith("|") and "|" in line[1:]:
            table_lines.append(line)
            i += 1
            continue

        _flush_table()
        output.append(_render_md_line(line, width))
        i += 1

    _flush_table()
    if in_code_block:
        output.append(_render_code_block(code_lines, code_lang))

    return "\n".join(output)


def _render_md_line(line: str, width: int) -> str:
    """Render a single non-code-block markdown line."""
    stripped = line.lstrip()

    if stripped.startswith("### "):
        text = _render_inline(stripped[4:])
        return f"\033[38;5;252m{ANSI_BOLD}{ANSI_UNDERLINE}{text}{ANSI_RESET}"
    if stripped.startswith("## "):
        text = _render_inline(stripped[3:])
        return f"\033[38;5;111m{ANSI_BOLD}{text}{ANSI_RESET}"
    if stripped.startswith("# "):
        text = _render_inline(stripped[2:])
        return f"\033[38;5;176m{ANSI_BOLD}{text}{ANSI_RESET}"
    if stripped.startswith("---") and not stripped.strip("-"):
        return ANSI_DIM + "\u2500" * min(width, 40) + ANSI_RESET

    bullet_match = re.match(r"^(\s*)([-*+]|\d+[.)]) (.*)$", line)
    if bullet_match:
        pre = bullet_match.group(1)
        marker = bullet_match.group(2)
        rest = _render_inline(bullet_match.group(3))
        return f"{pre}{ANSI_DIM}{marker}{ANSI_RESET} {rest}"

    return _render_inline(line)


def _render_inline(text: str) -> str:
    """Apply inline markdown formatting (bold, italic, code)."""
    text = re.sub(
        r"`([^`]+)`",
        lambda m: f"{ANSI_BG_GRAY}\033[38;5;215m{m.group(1)}{ANSI_RESET}",
        text,
    )
    text = re.sub(
        r"\*\*([^*]+)\*\*",
        lambda m: f"{ANSI_BOLD}{m.group(1)}{ANSI_RESET}",
        text,
    )
    text = re.sub(
        r"__([^_]+)__",
        lambda m: f"{ANSI_BOLD}{m.group(1)}{ANSI_RESET}",
        text,
    )
    text = re.sub(
        r"(?<!\*)\*([^*]+)\*(?!\*)",
        lambda m: f"{ANSI_ITALIC}{m.group(1)}{ANSI_RESET}",
        text,
    )
    text = re.sub(
        r"(?<!_)_([^_]+)_(?!_)",
        lambda m: f"{ANSI_ITALIC}{m.group(1)}{ANSI_RESET}",
        text,
    )
    return text


def _hl_numbers(text: str) -> str:
    """Highlight numbers in text, skipping ANSI escape sequences."""
    return re.sub(
        r"(\033\[[^m]*m)|\b(\d+\.?\d*)\b",
        lambda m: (
            m.group(1)
            if m.group(1)
            else f"{ANSI_SYN_NUMBER}{m.group(2)}{ANSI_RESET}"
        ),
        text,
    )


def _syntax_highlight(line: str, lang: str = "") -> str:
    """Apply regex-based syntax highlighting to a single code line."""
    lang_lower = lang.lower() if lang else ""

    if lang_lower in ("hledger", "journal", "ledger", ""):
        if re.match(r"^\d{4}[/-]\d{2}[/-]\d{2}\b", line):
            m = re.match(r"^(\d{4}[/-]\d{2}[/-]\d{2})(.*)", line)
            return (
                f"{ANSI_SYN_DATE}{m.group(1)}{ANSI_RESET}"
                f"{ANSI_SYN_PLAIN}{m.group(2)}{ANSI_RESET}"
            )
        if re.match(r"^\s+\S+:\S", line):
            m = re.match(r"^(\s+)([\w:]+[-\w]*)(.*)", line)
            if m:
                acct = m.group(2)
                rest = m.group(3)
                amt = re.sub(
                    r"(-?\$[\d,]+\.?\d*)",
                    lambda a: (
                        f"{ANSI_SYN_AMOUNT}{a.group(1)}{ANSI_RESET}"
                        f"{ANSI_SYN_PLAIN}"
                    ),
                    rest,
                )
                return (
                    f"{ANSI_SYN_PLAIN}{m.group(1)}{ANSI_RESET}"
                    f"{ANSI_SYN_ACCOUNT}{acct}{ANSI_RESET}"
                    f"{ANSI_SYN_PLAIN}{amt}{ANSI_RESET}"
                )
        amt_sub = re.sub(
            r"(-?\$[\d,]+\.?\d*)",
            lambda a: (
                f"{ANSI_SYN_AMOUNT}{a.group(1)}{ANSI_RESET}"
                f"{ANSI_SYN_PLAIN}"
            ),
            line,
        )
        acct_sub = re.sub(
            r"\b(\w+(?::\w[-\w]*){1,})\b",
            lambda a: (
                f"{ANSI_SYN_ACCOUNT}{a.group(1)}{ANSI_RESET}"
                f"{ANSI_SYN_PLAIN}"
            ),
            amt_sub,
        )
        if acct_sub != line:
            return f"{ANSI_SYN_PLAIN}{acct_sub}{ANSI_RESET}"

    if lang_lower in ("python", "py"):
        remainder = line
        comment_part = ""
        cm = re.search(r"(?<![\"'])#(.*)$", remainder)
        if cm:
            comment_part = f"{ANSI_SYN_COMMENT}{cm.group(0)}{ANSI_RESET}"
            remainder = remainder[: cm.start()]
        remainder = re.sub(
            r"""((?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'))""",
            lambda m: f"{ANSI_SYN_STRING}{m.group(1)}{ANSI_RESET}",
            remainder,
        )
        kw = (
            r"\b(def|class|import|from|return|if|elif|else|for|while|"
            r"with|as|try|except|finally|raise|yield|lambda|pass|break|"
            r"continue|and|or|not|in|is|None|True|False|self)\b"
        )
        remainder = re.sub(
            kw,
            lambda m: f"{ANSI_SYN_KEYWORD}{m.group(1)}{ANSI_RESET}",
            remainder,
        )
        remainder = _hl_numbers(remainder)
        return remainder + comment_part

    if lang_lower in ("bash", "sh", "shell", "zsh"):
        line = re.sub(
            r"#(.*)$",
            lambda m: f"{ANSI_SYN_COMMENT}#{m.group(1)}{ANSI_RESET}",
            line,
        )
        line = re.sub(
            r'("(?:[^"\\]|\\.)*")',
            lambda m: f"{ANSI_SYN_STRING}{m.group(1)}{ANSI_RESET}",
            line,
        )
        line = re.sub(
            r"('(?:[^'\\]|\\.)*')",
            lambda m: f"{ANSI_SYN_STRING}{m.group(1)}{ANSI_RESET}",
            line,
        )
        kw = (
            r"\b(if|then|else|elif|fi|for|do|done|while|until|case|esac|"
            r"function|return|local|export|source|echo|exit)\b"
        )
        line = re.sub(
            kw,
            lambda m: f"{ANSI_SYN_KEYWORD}{m.group(1)}{ANSI_RESET}",
            line,
        )
        line = re.sub(
            r"(\$\{?\w+\}?)",
            lambda m: f"{ANSI_SYN_BUILTIN}{m.group(1)}{ANSI_RESET}",
            line,
        )
        return line

    line = re.sub(
        r"""((?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'))""",
        lambda m: f"{ANSI_SYN_STRING}{m.group(1)}{ANSI_RESET}",
        line,
    )
    line = _hl_numbers(line)
    return line


def _render_code_block(lines: list, lang: str = "") -> str:
    """Render a code block with background fill and syntax highlighting."""
    highlighted = [_syntax_highlight(l, lang) for l in lines]
    ansi_esc = re.compile(r"\033\[[^m]*m")
    widths = [len(ansi_esc.sub("", l)) for l in highlighted]
    max_w = max(widths) if widths else 0
    pad_w = max(max_w + 4, 20)
    bg = ANSI_BG_CODE
    label = f"{bg}  {ANSI_DIM}{lang}{ANSI_RESET}" if lang else ""
    top = f"{bg}{' ' * pad_w}{ANSI_RESET}"
    header = f"{label}\n{top}" if label else top
    body_lines = []
    for hl, vis_w in zip(highlighted, widths):
        right_pad = pad_w - vis_w - 2
        body_lines.append(f"{bg}  {hl}{' ' * right_pad}{ANSI_RESET}")
    bottom = f"{bg}{' ' * pad_w}{ANSI_RESET}"
    body = "\n".join(body_lines)
    return f"{header}\n{body}\n{bottom}"


def _render_table(table_lines: list) -> str:
    """Render markdown table lines with box-drawing characters."""
    rows: list[tuple[int, list[str]]] = []
    separator_idx = -1
    for i, line in enumerate(table_lines):
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|"):
            stripped = stripped[:-1]
        cells = [c.strip() for c in stripped.split("|")]
        if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
            separator_idx = i
        else:
            rows.append((i, cells))
    if not rows:
        return "\n".join(table_lines)
    num_cols = max(len(r[1]) for r in rows)
    for i, (orig_i, cells) in enumerate(rows):
        while len(cells) < num_cols:
            cells.append("")
        rows[i] = (orig_i, cells)
    col_widths = [2] * num_cols
    for _, cells in rows:
        for j, cell in enumerate(cells):
            col_widths[j] = max(col_widths[j], len(cell))
    dim = ANSI_DIM
    rst = ANSI_RESET
    top_line = (
        f"{dim}┌"
        + "┬".join("─" * (w + 2) for w in col_widths)
        + f"┐{rst}"
    )
    mid_line = (
        f"{dim}├"
        + "┼".join("─" * (w + 2) for w in col_widths)
        + f"┤{rst}"
    )
    bot_line = (
        f"{dim}└"
        + "┴".join("─" * (w + 2) for w in col_widths)
        + f"┘{rst}"
    )
    out = [top_line]
    header_done = False
    for idx, (orig_i, cells) in enumerate(rows):
        padded = []
        for j, cell in enumerate(cells):
            rendered = _render_inline(cell)
            pad = col_widths[j] - len(cell)
            padded.append(f" {rendered}{' ' * pad} ")
        row_str = (
            f"{dim}│{rst}"
            + f"{dim}│{rst}".join(padded)
            + f"{dim}│{rst}"
        )
        out.append(row_str)
        if not header_done and (separator_idx > 0 or idx == 0):
            out.append(mid_line)
            header_done = True
    out.append(bot_line)
    return "\n".join(out)


def _render_mermaid_block(lines: list) -> str:
    """Show a placeholder for mermaid diagrams in terminal display."""
    line_count = len(lines)
    return (
        f"{ANSI_DIM}[Mermaid diagram ({line_count} lines) — "
        f"use /export to save as markdown]{ANSI_RESET}"
    )


# ---------------------------------------------------------------------------
# Spinner / Status indicator
# ---------------------------------------------------------------------------


class Spinner:
    """Transient bottom-right status indicator for terminal."""

    _FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

    def __init__(self, message: str = "Working"):
        self._message = message
        self._running = False
        self._thread: threading.Thread | None = None
        self._frame = 0

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=1)
            self._thread = None
        sys.stderr.write(f"\r{ANSI_CLEAR_LINE}")
        sys.stderr.flush()

    def update_message(self, message: str):
        self._message = message

    def _spin(self):
        while self._running:
            frame = self._FRAMES[self._frame % len(self._FRAMES)]
            cols = terminal_width()
            text = f"{ANSI_DIM}{frame} {self._message}{ANSI_RESET}"
            plain_len = len(frame) + 1 + len(self._message)
            pad = max(0, cols - plain_len)
            sys.stderr.write(f"\r{' ' * pad}{text}")
            sys.stderr.flush()
            self._frame += 1
            time.sleep(0.1)


# ---------------------------------------------------------------------------
# Terminal helpers
# ---------------------------------------------------------------------------


def terminal_width() -> int:
    try:
        return os.get_terminal_size().columns
    except OSError:
        return 80


def print_status(message: str) -> None:
    """Print a transient right-aligned status message."""
    cols = terminal_width()
    pad = max(0, cols - len(message))
    sys.stderr.write(f"\r{' ' * pad}{ANSI_DIM}{message}{ANSI_RESET}\n")
    sys.stderr.flush()


def format_elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    minutes = seconds / 60
    if minutes < 60:
        return f"{minutes:.0f}m"
    hours = minutes / 60
    return f"{hours:.1f}h"


def print_wrapped(text: str, prefix: str = "", width: int = 80) -> None:
    rendered = render_markdown(text, width=width)
    for line in rendered.split("\n"):
        print(f"{prefix}{line}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl ai-markdown",
        description="Render markdown to ANSI terminal output.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--render",
        metavar="FILE",
        help="render a markdown file to the terminal",
    )
    group.add_argument(
        "--demo",
        action="store_true",
        help="show a rendering demo",
    )
    return parser


_DEMO_MD = """\
# Heading 1

## Heading 2

### Heading 3

This is **bold**, *italic*, and `inline code`.

- bullet one
- bullet two
  - nested

1. first
2. second

---

| Name   | Amount |
|--------|--------|
| Food   | $500   |
| Rent   | $1,200 |

```python
def hello(name):
    print(f"Hello, {name}")
```

```journal
2026-03-01 Grocery Store
    expenses:food:grocery    $85.42
    assets:bank:checking    $-85.42
```
"""


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    detect_terminal_bg()

    if args.render:
        try:
            with open(args.render, "r", encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            print(f"file not found: {args.render}", file=sys.stderr)
            return 1
        print(render_markdown(text, width=terminal_width()))
        return 0

    if args.demo:
        print(render_markdown(_DEMO_MD, width=terminal_width()))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
