"""tui.classify — uncategorized queue. Headless: --list/
--dry-run/--apply. Keys: j/k Space A a/e/l/i/s / search
t quick-tag T bulk-assign-tag Delete (prompted) u undo q ?
legend. Backup+atomic writes; header shows n of m remaining."""
from __future__ import annotations

from ..cli_helpers import organization_arg

import argparse
import sys

from ..core.errors import (AledgerError, extract_verbose, guard,
                           is_verbose, set_verbose)
from ..org import require_writable, resolve_organization
from ..rules import DEFAULT_ACCOUNT
from . import classify_actions, classify_search, common, queue

__all__ = ["main"]

HELP = ("j/k move · Space select · A accept selected · a accept · "
        "e edit · l learn · i AI proposal · t tag · T assign-tag · "
        "s skip · / search · Del delete · u undo · q quit · ? help")
AI_HELP = ("AI proposal · a/Enter accept · e edit · "
           "l accept + learn · Esc reject")

def ai_proposal_line(suggestion) -> str:
    from ..ai.suggest import format_suggestion
    return f"AI proposal: {format_suggestion(suggestion)}"

def request_ai_suggestion(description: str, organization: str,
                          cache, client=None, candidates=None):
    """Ollama proposal (TTY-free, fake-client testable); writes
    nothing — accepting is the screen's explicit confirm."""
    from ..ai.suggest import default_candidates, suggest_category
    return suggest_category(
        description, candidates or default_candidates(organization),
        client=client, cache=cache)

def _apply(args) -> int:
    organization = organization_arg(args)
    if not args.yes:
        raise AledgerError("usage", "--apply needs --yes (hint: "
            "`aledger classify --apply N --account ACCT --yes`)")
    try:
        require_writable(organization)
    except ValueError as exc:
        raise AledgerError("archived", str(exc)) from exc
    result = queue.apply_classification(
        organization, args.apply, args.account, learn=args.learn)
    print(f"classified transaction {args.apply} -> {args.account}")
    if result["backup"]:
        print(f"backup: {result['backup']}")
    if args.learn:
        print("learned rule saved to rules/learned.rules"
              if result["rule_saved"] else
              "no learned rule saved (existing rule matches)")
    return 0

def _screen(stdscr, organization: str) -> int:
    import curses
    from ..ai.suggest import SuggestError, SuggestionCache
    curses.curs_set(0)
    selected, message, proposal, total = 0, "", None, 0
    search = ""
    marked: set[int] = set()  # Space multi-selection (journal idx)
    ai_cache = SuggestionCache()  # session-only; no repeat calls
    while True:
        _, items = queue.classify_queue(organization)
        remaining = len(items); total = max(total, remaining)
        if search:
            items = classify_search.filter_items(items, search)
        if not items:
            stdscr.erase()
            common.addstr(stdscr, 0, 0, "Classify — queue empty", curses.A_BOLD)
            common.help_line(stdscr, "/ search · T assign-tag · "
                             "Esc clear · q quit")
            common.status(stdscr, message or
                          (f"no match for {search!r}" if search
                           else "nothing uncategorized"))
            stdscr.refresh()
            key0 = stdscr.getch()
            if key0 == ord("T"):
                message = classify_actions.bulk_assign_tag(
                    stdscr, organization)
            elif key0 == ord("/"):
                search = classify_search.prompt_search(stdscr, search, common) or search
                message = ""
            elif key0 == 27 and search:
                search, message = "", "search cleared"
            elif key0 in (ord("q"), 27):
                return 0
            continue
        selected = max(0, min(selected, len(items) - 1))
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        marked &= {it.index for it in items}
        common.addstr(stdscr, 0, 0, f"Classify — {organization} "
                      f"({remaining} of {total} remaining"
                      + (f", {len(marked)} selected" if marked else "")
                      + ")", curses.A_BOLD)
        top = max(0, selected - (h - 5))
        for i, item in enumerate(items[top:top + h - 4]):
            s = item.suggestion
            mark = "[x] " if item.index in marked else "[ ] "
            line = (f"{mark}[{item.index}] {item.txn.date} "
                    f"{item.txn.description} "
                    f"-> {s.account} ({s.source}, {s.confidence})")
            attr = common.selection_attr(
                curses, top + i == selected, item.index in marked)
            common.addstr(stdscr, i + 1, 0, common.truncate(line, w - 1), attr)
        common.help_line(stdscr, AI_HELP if proposal else HELP)
        common.status(stdscr, ai_proposal_line(proposal) if proposal else
                      message or "uncategorized transactions with "
                                 "account suggestions (i = AI proposal)")
        stdscr.refresh()
        key = stdscr.getch()
        item = items[selected]
        if proposal is not None:  # proposal mode: Esc rejects, never quits
            if key == 27:
                proposal, message = None, "AI proposal rejected — nothing written"
                continue
            if key not in (ord("a"), 10, 13, ord("e"), ord("l")):
                continue
            account, learn = proposal.suggestion, key == ord("l")
            if key == ord("e"):
                account = common.prompt(
                    stdscr, f"Account for {item.txn.description[:30]}: ",
                    proposal.suggestion)
                if not account:
                    message = "cancelled"
                    continue
            from_ai, proposal = account == proposal.suggestion, None
        elif key == 27 and classify_actions.peek_bypass(stdscr):
            message = classify_actions.delete_item(
                stdscr, organization, item, bypass=True)
            continue
        elif key in (ord("q"), 27):
            return 0
        elif classify_actions.is_delete_key(key):
            message = classify_actions.delete_item(
                stdscr, organization, item)
            continue
        elif key == ord("u"):
            message = classify_actions.undo_delete(organization)
            continue
        elif key in (ord("j"), curses.KEY_DOWN, ord("s")):
            selected += 1
            continue
        elif key in (ord("k"), curses.KEY_UP):
            selected -= 1
            continue
        elif key == ord("/"):
            new = classify_search.prompt_search(stdscr, search, common)
            if new is not None:
                search, selected = new, 0
                message = (f"search: {search}" if search
                           else "search cleared")
            continue
        elif key == ord("?"):
            common.status(stdscr, classify_actions.ACTION_LEGEND)
            stdscr.getch()
            continue
        elif key == ord("i"):  # explicit request only; proposal, not apply
            common.status(stdscr, "asking local AI… (proposal only)")
            stdscr.refresh()
            try:
                proposal = request_ai_suggestion(
                    item.txn.description, organization, ai_cache)
                message = ""
            except SuggestError as exc:  # graceful: queue keeps working
                message = f"AI unavailable ({exc.code}): {exc.hint}"
            except Exception:  # noqa: BLE001 — never crash the queue on AI
                message = "AI unavailable (ollama-error): try again, or use a/e/l"
            continue
        elif key == ord("t"):
            message, clear = classify_actions.quick_tag(
                stdscr, organization, item, marked, items)
            if clear:
                marked.clear()
            continue
        elif key == ord("T"):
            message = classify_actions.bulk_assign_tag(
                stdscr, organization)
            continue
        elif key == ord(" "):
            on = common.toggle_in_set(marked, item.index)
            message = (f"{len(marked)} selected" if marked
                       else "selection cleared")
            continue
        elif key == ord("A"):
            targets = [it for it in items if it.index in marked
                       and it.suggestion.account != DEFAULT_ACCOUNT]
            if not targets:
                message = ("Space-select transactions with a "
                           "suggestion first")
                continue
            if not common.confirm(
                    stdscr, f"Accept suggestions for "
                            f"{len(targets)} selected?"):
                message = "cancelled — nothing written"
                continue
            try:
                require_writable(organization)
                for it in targets:
                    queue.apply_classification(
                        organization, it.index,
                        it.suggestion.account)
                    marked.discard(it.index)
            except (AledgerError, ValueError) as exc:
                message = str(exc)
                continue
            message = f"classified {len(targets)} selected"
            continue
        elif key in (ord("a"), ord("e"), ord("l")):
            account = item.suggestion.account
            learn, from_ai = key == ord("l"), False
            if key == ord("e"):
                account = common.prompt(
                    stdscr, f"Account for {item.txn.description[:30]}: ",
                    item.suggestion.account)
                if not account:
                    message = "cancelled"
                    continue
        else:
            continue
        # Shared explicit-apply path (categoriser or AI proposal):
        # confirm first, write second. Nothing above this line writes.
        if account == DEFAULT_ACCOUNT:
            message = "still uncategorized — pick an account"
            continue
        confirm_text = (f"Classify as {account}"
                        + (" + save a learned rule" if learn else "") + "?")
        if not common.confirm(stdscr, confirm_text):
            message = "cancelled — nothing written"
            continue
        try:
            require_writable(organization)
            result = queue.apply_classification(
                organization, item.index, account, learn=learn)
        except (AledgerError, ValueError) as exc:
            message = str(exc)
            continue
        message = (f"classified -> {account}"
                   + (" (rule saved)" if result["rule_saved"] else ""))
        if from_ai and not learn and not result["rule_saved"]:
            # Delight, with consent: remember an accepted AI proposal
            # as a learned rule ONLY if the user says yes here.
            if common.confirm(stdscr, "Remember this? Save a learned "
                                      "rule for similar descriptions?"):
                saved = queue.save_learned_rule(
                    organization, item.txn.description, account)
                message += (" (learned rule saved)" if saved else
                            " (existing rule already covers it)")

def _build_parser() -> argparse.ArgumentParser:
    from ..org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger classify")
    p.add_argument("--list", action="store_true",
                   help="headless: print the uncategorized queue")
    p.add_argument("--dry-run", action="store_true",
                   help="headless: print the queue, write nothing")
    p.add_argument("--apply", type=int, metavar="N",
                   help="classify txn N (needs --account --yes)")
    p.add_argument("--account", metavar="ACCT", help="for --apply")
    p.add_argument("--learn", action="store_true",
                   help="with --apply: save a learned rule")
    p.add_argument("--yes", action="store_true",
                   help="confirm a headless --apply write")
    p.add_argument("--search", metavar="QUERY", default="",
                   help='filter: fuzzy, "phrase", /regex/, -exclude,'
                        " $amount (spaces = AND)")
    p.add_argument("--verbose", action="store_true")
    add_organization_argument(p)
    return p

@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger classify ...`. Exit code."""
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    organization = organization_arg(args)
    if args.list or args.dry_run:
        return classify_search.print_queue(organization, args.search, queue)
    if args.apply is not None:
        if not args.account:
            raise AledgerError("usage", "--apply needs --account "
                "(hint: `aledger classify --apply N --account ACCT --yes`)")
        return _apply(args)
    common.require_tty("`aledger classify --list`")
    common.curses_or_error("`aledger classify --list`")
    return common.run(lambda s: _screen(s, organization))

if __name__ == "__main__":
    sys.exit(main())
