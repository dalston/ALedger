"""services.lint_fix — auto-fix: transactions in date order.

Purpose: the ONE reorder implementation behind the Files editor
  save (services.files.write_file), `aledger lint --fix`, and
  the console editor (makeprg runs `lint --fix`). David said
  "categories" are ordered by date; interpreted as transactions
  /entries (stated in docs/journal-editing.md). Out-of-order
  dates are never a lint error/warning — this fix reports one
  info diagnostic ("reordered N transactions") instead.
Rules (only reorder where safe, never corrupt):
  - Stable sort of dated transaction blocks by date within each
    run between pinned segments. Pinned = directives (include,
    commodity, account, D, Y, alias, apply/end, P), standalone
    comments not directly above a block, file header/footer
    trivia. Nothing ever moves across a pinned segment, so
    `apply account`/`alias`/`D` scoping cannot change meaning.
  - Undated entries (periodic `~`, automated `=`) group at the
    end of their run, stable among themselves.
  - Comments directly above a header (no blank between) are
    that transaction's annotation and move with it; blank lines
    between segments normalise to one, only in a rewritten file.
  - Already ordered: text returned byte-identical, no write.
  - Abort (text unchanged) when: CRLF/binary content, any
    error-severity lint finding (corrupt input is repaired by
    hand first), an unrecognised column-0 line, or post-reorder
    verification fails. Verification: re-lint (no errors, same
    severity/code counts), non-blank line multiset identical,
    and when the original parses with journal.parse_journal the
    reorder must parse too with the same transaction multiset
    (parse includes the per-commodity balance check; periodic/
    automated files rely on lint's balance check instead).
  - Callers write backup-first + atomic (services.files /
    core.atomic); this module is pure text, no I/O.
Messages carry counts only — never amounts/descriptions.
Depends on: lint_journal, lint_diag, journal (parser).
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date

from ..journal import parse_journal
from .lint_diag import diag
from .lint_journal import lint_journal

__all__ = ["reorder_journal_text"]

_HEADER_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+\S")
_DIRECTIVE_PREFIXES = ("include ", "commodity ", "account ",
                       "D ", "Y ", "alias ", "apply ", "end ",
                       "P ", "payee ", "tag ", "decimal-mark ",
                       "default ", "comment")
_DIRECTIVE_EXACT = {"include", "end", "comment"}


def _result(text, changed=False, moved=0, undated=0,
            aborted=False, reason="", diagnostics=None):
    return {"text": text, "changed": changed, "moved": moved,
            "undated_moved": undated, "aborted": aborted,
            "reason": reason, "diagnostics": diagnostics or []}


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith(";")


def _block_end(lines: list[str], start: int) -> int:
    """Index past a block: header + indented lines, allowing
    blank lines that are followed by more indented lines."""
    i = start + 1
    while i < len(lines):
        if lines[i][:1] in (" ", "\t") and lines[i].strip():
            i += 1
        elif not lines[i].strip():
            j = i
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and lines[j][:1] in (" ", "\t") \
                    and lines[j].strip():
                i = j  # blank(s) inside the block
            else:
                break
        else:
            break
    return i


def _segment(lines: list[str]):
    """[(kind, day|None, [lines])]; kind pinned|dated|undated.
    None when a column-0 line is unrecognised (unsafe)."""
    segments, trivia, i = [], [], 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or _is_comment(line):
            trivia.append(line)
            i += 1
            continue
        if line[:1] in (" ", "\t"):
            return None  # orphan posting; lint gate aborts first
        m = _HEADER_RE.match(line)
        day = None
        if m:
            try:
                day = date(int(m.group(1)), int(m.group(2)),
                           int(m.group(3)))
            except ValueError:
                return None
            kind = "dated"
        elif line.startswith("~") or line.startswith("= ") \
                or line == "=":
            kind = "undated"
        elif line.startswith(_DIRECTIVE_PREFIXES) \
                or line in _DIRECTIVE_EXACT:
            kind = "pinned"
        else:
            return None
        if kind == "pinned":
            body = [t for t in trivia] + [line]
            segments.append((kind, None, body))
            trivia = []
            i += 1
            continue
        # Block: comments directly above the header move with it,
        # unless this is the file header (nothing before trivia).
        attached = []
        if segments:
            while trivia and _is_comment(trivia[-1]) \
                    and trivia[-1][:1] not in (" ", "\t"):
                attached.insert(0, trivia.pop())
        if any(t.strip() for t in trivia):
            segments.append(("pinned", None, trivia))
        trivia = []
        end = _block_end(lines, i)
        segments.append((kind, day, attached + lines[i:end]))
        i = end
    if any(t.strip() for t in trivia):
        segments.append(("pinned", None, trivia))
    return segments


def _sort_runs(segments):
    """(new_segments, moved_dated, moved_undated)."""
    out, moved, undated_moved, run = [], 0, 0, []

    def flush():
        nonlocal moved, undated_moved, run
        if not run:
            return
        dated = [s for s in run if s[0] == "dated"]
        ordered = sorted(
            run, key=lambda s: (0, s[1]) if s[0] == "dated"
            else (1, date.min))  # stable: ties keep file order
        new_dated = [s for s in ordered if s[0] == "dated"]
        moved += sum(1 for a, b in zip(dated, new_dated)
                     if a is not b)
        seen_dated_after = False
        for s in reversed(run):
            if s[0] == "dated":
                seen_dated_after = True
            elif seen_dated_after:
                undated_moved += 1
        out.extend(ordered)
        run = []

    for seg in segments:
        if seg[0] == "pinned":
            flush()
            out.append(seg)
        else:
            run.append(seg)
    flush()
    return out, moved, undated_moved


def _render(segments, trailing_newline: bool) -> str:
    parts = []
    for _kind, _day, lines in segments:
        body = list(lines)
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        if body:
            parts.append("\n".join(body))
    text = "\n\n".join(parts)
    return text + "\n" if trailing_newline and text else text


def _txn_key(txn):
    return (txn.date, txn.description, tuple(
        (p.account,
         str(p.effective().amount) if p.effective() else "",
         p.effective().commodity if p.effective() else "")
        for p in txn.postings))


def _verify(relpath: str, before: str, after: str,
            before_items: list[dict]) -> bool:
    after_items = lint_journal(relpath, after)
    if any(d["severity"] == "error" for d in after_items):
        return False
    counts = lambda items: Counter(  # noqa: E731
        (d["severity"], d["code"]) for d in items)
    if counts(before_items) != counts(after_items):
        return False
    lines = lambda t: Counter(  # noqa: E731
        ln for ln in t.split("\n") if ln.strip())
    if lines(before) != lines(after):
        return False
    try:
        old_txns = parse_journal(before)
    except Exception:
        return True  # periodic/automated: lint balance check ran
    try:
        new_txns = parse_journal(after)  # incl. balance check
    except Exception:
        return False
    return Counter(map(_txn_key, old_txns)) == \
        Counter(map(_txn_key, new_txns))


def reorder_journal_text(relpath: str, text: str) -> dict:
    """Pure reorder. See module docstring for the contract:
    {text, changed, moved, undated_moved, aborted, reason,
    diagnostics}; aborted/unchanged return the original text."""
    text = str(text)
    if "\x00" in text:
        return _result(text, aborted=True, reason="binary")
    if "\r" in text:
        return _result(text, aborted=True, reason="crlf")
    items = lint_journal(relpath, text)
    if any(d["severity"] == "error" for d in items):
        return _result(text, aborted=True, reason="lint-errors")
    lines = text.split("\n")
    trailing = bool(lines and lines[-1] == "")
    if trailing:
        lines.pop()
    segments = _segment(lines)
    if segments is None:
        return _result(text, aborted=True, reason="unknown-line")
    ordered, moved, undated = _sort_runs(segments)
    if ordered == segments:
        return _result(text)
    new_text = _render(ordered, trailing)
    if new_text == text:
        return _result(text)
    if not _verify(relpath, text, new_text, items):
        return _result(text, aborted=True, reason="verify-failed")
    notes = []
    if moved:
        notes.append(f"reordered {moved} transactions")
    if undated:
        notes.append(f"moved {undated} undated entries "
                     "to the end")
    info = diag(relpath, 1, 1, "info", "journal-reordered",
                "; ".join(notes) + " (date order)",
                "transactions are kept in date order on save "
                "and by `aledger lint --fix`; no action needed")
    return _result(new_text, changed=True, moved=moved,
                   undated=undated, diagnostics=[info])
