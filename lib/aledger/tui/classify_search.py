"""tui.classify_search — '/' search for the classify queue.

Same query language as Web (services.search): fuzzy,
"exact phrase", /regex/, -exclude, $amount; spaces = AND.
Invalid regex/amount keeps previous filter, never match-all.
"""
from __future__ import annotations

import sys

__all__ = ["filter_items", "prompt_search", "print_queue"]


def filter_items(items, raw: str):
    """Same query language as Web search (services.search).
    Invalid regex raises SearchError; caller keeps last list."""
    from ..services.search import compile_query, query_matches
    query = compile_query(raw or "")
    return [it for it in items if query_matches(query, it.txn)]


def prompt_search(stdscr, current: str, common):
    """'/' prompt; validates regex, returns None to keep old."""
    from ..services.search import SearchError, compile_query
    raw = common.prompt(
        stdscr, "Search (fuzzy -exclude $amt): ", current)
    if raw is None:
        return None
    try:
        compile_query(raw)
    except SearchError as exc:
        common.status(stdscr, f"bad search: {exc} (kept previous)")
        stdscr.getch()
        return None
    return raw


def print_queue(organization: str, search: str, queue) -> int:
    _, items = queue.classify_queue(organization)
    if search:
        from ..services.search import SearchError
        try:
            items = filter_items(items, search)
        except SearchError as exc:
            print(f"aledger: bad-search: {exc}", file=sys.stderr)
            return 2
    if not items:
        print("(queue empty — nothing uncategorized)")
        return 0
    for item in items:
        sug = item.suggestion
        print(f"[{item.index}] {item.txn.date} "
              f"{item.txn.description} -> {sug.account} "
              f"({sug.source}, {sug.confidence})")
    print(f"{len(items)} uncategorized")
    return 0
