"""tui.chat — `aledger chat`: curses AI chat screen.

Thin adapter over services.ai_chat (aggregate context only,
proposals returned as data, NEVER auto-applied — applying is a
separate explicit action in classify/web). Transcript scrolls
with PgUp/PgDn; Enter sends; /clear /context /help /quit;
Esc or Ctrl-C quits. Coded ChatErrors show in the transcript
with their hint and the screen continues (start Ollama, ask
again — transcript/history survive).
Headless logic (format_proposals, handle_command, wrap_lines)
is TTY-free and unit-tested. Non-TTY: one-line coded error
pointing at `aledger ai --ask`.
Depends on: core, journal, org, services.ai_chat, tui.common.
"""
from __future__ import annotations

import argparse
import sys
import textwrap

from ..cli_helpers import organization_arg
from ..core.errors import AledgerError, extract_verbose, guard, \
    set_verbose
from . import common

__all__ = ["main", "format_proposals", "handle_command",
           "wrap_lines", "HELP_TEXT", "COMMANDS"]
COMMANDS = ("/clear", "/context", "/help", "/quit", "/exit")
HELP_TEXT = ("aledger chat — local Ollama, aggregate context "
             "only.\nEnter send · PgUp/PgDn scroll · Esc/Ctrl-C "
             "quit\n/clear clear transcript+history · /context "
             "show aggregate context sent · /help · /quit\n"
             "Proposals are suggestions only — never applied "
             "here; confirm in classify/web.")
_HEADLESS = '`aledger ai --ask "..."`'


def format_proposals(proposals) -> list[str]:
    """Numbered proposal chips as transcript lines."""
    if not proposals:
        return []
    lines = ["Proposals (never auto-applied — confirm in "
             "classify/web):"]
    for i, p in enumerate(proposals, start=1):
        detail = p.get("description_contains") or p.get("pattern")
        line = f"  [{i}] {p.get('type', '?')} -> {p.get('account', '?')}"
        if detail:
            line += f"  (matches: {detail})"
        if p.get("rationale"):
            line += f" — {p['rationale']}"
        lines.append(line)
    return lines


def handle_command(line: str) -> str | None:
    """'clear'|'context'|'help'|'quit'|'unknown' for /commands,
    None for a plain question."""
    text = (line or "").strip()
    if not text.startswith("/"):
        return None
    cmd = text.split()[0].lower()
    if cmd in ("/quit", "/exit"):
        return "quit"
    if cmd in ("/clear", "/context", "/help"):
        return cmd[1:]
    return "unknown"


def wrap_lines(text: str, width: int) -> list[str]:
    """Wrap transcript text to terminal width (min 10)."""
    width = max(10, width)
    out: list[str] = []
    for raw in str(text or "").splitlines() or [""]:
        out += textwrap.wrap(raw, width=width,
                             replace_whitespace=False) or [""]
    return out


def _load_txns(organization: str):
    from ..core.paths import journal_file
    from ..journal import parse_file
    path = journal_file(organization)
    return parse_file(path) if path.is_file() else []


def _screen(stdscr, organization: str, client=None,
            config=None) -> int:
    import curses

    from ..services.ai_chat import ChatError, build_context, chat
    curses.curs_set(1)
    txns = _load_txns(organization)
    context_text = build_context(txns, organization)["text"]
    transcript = ["aledger chat — local model, aggregate context "
                  "only. /help for commands, /quit to leave."]
    history: list[tuple[str, str]] = []
    buf, scroll, status = "", 0, ""
    while True:
        h, w = stdscr.getmaxyx()
        body_h = max(1, h - 3)
        wrapped: list[str] = []
        for entry in transcript:
            wrapped += wrap_lines(entry, w - 1)
        max_scroll = max(0, len(wrapped) - body_h)
        scroll = max(0, min(scroll, max_scroll))
        end = len(wrapped) - scroll
        stdscr.erase()
        common.addstr(stdscr, 0, 0,
                      f"Chat — {organization} (proposals never "
                      "auto-apply)", curses.A_BOLD)
        for i, line in enumerate(wrapped[end - body_h:end]):
            common.addstr(stdscr, i + 1, 0, line)
        common.help_line(stdscr, status or
                         "Enter send · PgUp/PgDn scroll · /clear "
                         "/context /quit · Esc quit")
        prompt = "ai> " + buf
        common.addstr(stdscr, h - 1, 0,
                      common.truncate(prompt[-(w - 1):], w - 1))
        stdscr.move(h - 1, min(len(prompt), w - 2))
        stdscr.refresh()
        key = stdscr.getch()
        if key in (27, 3):  # Esc / Ctrl-C
            return 0
        if key == curses.KEY_PPAGE:
            scroll += body_h
            continue
        if key == curses.KEY_NPAGE:
            scroll = max(0, scroll - body_h)
            continue
        if key in (127, 263, 8, curses.KEY_BACKSPACE):
            buf = buf[:-1]
            continue
        if key == 21:  # Ctrl-U clears the input line
            buf = ""
            continue
        if key not in (10, 13, curses.KEY_ENTER):
            if 32 <= key < 127:
                buf += chr(key)
            continue
        line, buf, scroll, status = buf.strip(), "", 0, ""
        if not line:
            continue
        command = handle_command(line)
        if command == "quit":
            return 0
        if command == "clear":
            transcript, history = ["(cleared)"], []
            continue
        if command == "help":
            transcript.append(HELP_TEXT)
            continue
        if command == "context":
            transcript.append("Aggregate context sent with each "
                              "question:\n" + context_text)
            continue
        if command == "unknown":
            transcript.append(f"unknown command {line.split()[0]}"
                              " — /help lists commands")
            continue
        transcript.append(f"you> {line}")
        common.status(stdscr, "asking local AI…")
        stdscr.refresh()
        try:
            result = chat(line, history=history, txns=txns,
                          client=client, org=organization,
                          config=config)
        except ChatError as exc:
            # Shown with hint; screen continues (even unreachable:
            # start Ollama and ask again, transcript survives).
            transcript.append(f"error ({exc.code}): {exc.message}"
                              + (f"\nhint: {exc.hint}"
                                 if exc.hint else ""))
            status = f"{exc.code} — see transcript"
            continue
        except Exception:  # noqa: BLE001 — never crash the screen
            transcript.append("error (ollama-error): AI request "
                              "failed\nhint: check Ollama is "
                              "running and retry")
            continue
        for event in result.get("ai_events") or []:
            transcript.append(f"AI failover: {event['message']}")
        transcript.append(result["answer"] or "(empty answer)")
        transcript += format_proposals(result["proposals"])
        history.append((line, result["answer"]))


def _build_parser() -> argparse.ArgumentParser:
    from ..org import add_organization_argument
    p = argparse.ArgumentParser(
        prog="aledger chat",
        description="Curses AI chat over journal aggregates "
                    "(local Ollama; proposals never applied). "
                    "Headless one-shot: aledger ai --ask.")
    p.add_argument("--model", help="Ollama model (default config "
                                   "ollama.model)")
    p.add_argument("--endpoint", help="Ollama endpoint (default "
                                      "config, else 127.0.0.1)")
    p.add_argument("--verbose", action="store_true")
    add_organization_argument(p)
    return p


@guard
def main(argv: list[str] | None = None, *, client=None) -> int:
    """Entry point for `aledger chat`. client is a test seam."""
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    organization = organization_arg(args)
    if not sys.stdin.isatty():
        raise AledgerError("no-tty", "chat needs a terminal",
                           hint=f"one-shot instead: {_HEADLESS}")
    common.curses_or_error(_HEADLESS)
    config = None
    if args.model or args.endpoint:
        from ..core.config import load_config
        config = load_config()
        ollama = dict(config.get("ollama") or {})
        if args.model:
            ollama["model"] = args.model
        if args.endpoint:
            ollama["endpoint"] = args.endpoint
        # Explicit flags pin ONE endpoint (no failover).
        ollama["endpoints"] = [{
            "id": "cli-override", "name": "CLI override",
            "endpoint": ollama.get("endpoint")
            or "http://127.0.0.1:11434",
            "model": ollama.get("model") or "qwen4:latest",
            "enabled": True, "fallback": False,
            "timeout": int(ollama.get("timeout") or 120)}]
        config = {**config, "ollama": ollama}
    return common.run(
        lambda s: _screen(s, organization, client, config))


if __name__ == "__main__":
    sys.exit(main())
