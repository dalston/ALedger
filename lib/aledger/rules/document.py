"""rules.document — round-trip model for ONE .rules file.

Lets the web Rules editor change pattern/account pairs without
reformatting the file. aledger.rules.parse_rules stays the
semantic authority; this module only remembers where each rule
lives in the text. Model: ordered items — _Raw lines (header
directives, comments, blanks, bare-account2 default) and
RuleItem blocks (`if` + lines between + `account2`, verbatim).
Unchanged rules render byte-identical; a changed rule
regenerates only its two lines, keeping original indentation.
Comments above a rule are its display/search comment but stay
_Raw, so deleting a rule never deletes a section header. New
rules (id=None) render at their submitted slot; trailing new
rules land before the bare-account2 default.
Invariant: render(parse(text), same rules) == text, and a
rendered document re-parses to the submitted pairs.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from . import Rule, parse_rules
from .checks import (diff_rules, find_conflicts,
                     validate_category, validate_pattern)

__all__ = ["RuleItem", "RulesDocument", "parse_document",
           "validate_pattern", "validate_category",
           "find_conflicts", "diff_rules", "text_hash"]

@dataclass
class RuleItem:
    """One editable rule. id = index in the parsed file (stable
    across a load/save round trip); None = not yet saved.
    pattern keeps any `re:` prefix, as written after `if`."""
    id: int | None
    pattern: str
    account: str
    comment: str = ""
    _if_line: str = field(default="", repr=False)
    _account_line: str = field(default="", repr=False)
    _between: list = field(default_factory=list, repr=False)

    def as_dict(self) -> dict:
        return {"id": self.id, "pattern": self.pattern,
                "account": self.account, "comment": self.comment}

    def to_rule(self) -> Rule:
        regex = self.pattern.startswith("re:")
        return Rule(self.pattern[3:] if regex else self.pattern,
                    self.account, regex)


@dataclass
class _Raw:
    lines: list
    is_default: bool = False  # bare `account2` (unmatched default)


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip())]


@dataclass
class RulesDocument:
    items: list = field(default_factory=list)  # _Raw | RuleItem
    default_account: str = ""
    header: dict = field(default_factory=dict)

    @property
    def rules(self) -> list[RuleItem]:
        return [i for i in self.items if isinstance(i, RuleItem)]

    def render(self, submitted: list[RuleItem]) -> str:
        """Text with `submitted` (display order) spliced into the
        original layout. Deleted ids vanish (comments stay);
        new ids appear at their slot. Existing rules must keep
        their relative order (the GUI has no reorder)."""
        ids = [r.id for r in submitted if r.id is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate rule id")
        if set(ids) - {r.id for r in self.rules}:
            raise ValueError("unknown rule id")
        # Trailing new rules go before the bare-account2 default,
        # not after it (after reads as dead text).
        last = max((i for i, r in enumerate(submitted)
                    if r.id is not None), default=-1)
        tail = submitted[last + 1:]
        if tail and any(isinstance(i, _Raw) and i.is_default
                        for i in self.items):
            return self._splice_before_default(
                submitted[:last + 1], tail)
        return self._render(submitted)

    def _splice_before_default(self, head, tail) -> str:
        lines = self._render(head).split("\n")
        block: list[str] = []
        for rule in tail:
            if block:
                block.append("")
            block += [f"if {rule.pattern}",
                      f" account2 {rule.account}"]
        for i, line in enumerate(lines):
            if not line.strip().startswith("account2 "):
                continue
            j = i - 1  # scan back over blanks/comments for `if`
            while j >= 0 and (not lines[j].strip()
                              or lines[j].strip().startswith("#")):
                j -= 1
            if j >= 0 and lines[j].strip().startswith("if "):
                continue  # a rule's account2, not the default
            prefix = lines[:i]
            while prefix and not prefix[-1].strip():
                prefix.pop()
            # A comment block above the default (e.g. a
            # "# --- fallback ---" header) stays with it.
            comments = []
            while prefix and prefix[-1].strip().startswith("#"):
                comments.insert(0, prefix.pop())
            while prefix and not prefix[-1].strip():
                prefix.pop()
            return "\n".join(prefix + [""] + block + [""]
                             + comments + lines[i:])
        return self._render(head + tail)

    def _render(self, submitted: list[RuleItem]) -> str:
        out: list[str] = []
        pending_blank = False

        def emit(line: str) -> None:
            nonlocal pending_blank
            if pending_blank and line.strip() and out \
                    and out[-1].strip():
                out.append("")
            pending_blank = False
            out.append(line)

        def emit_rule(rule, orig) -> None:
            if orig is not None and rule.pattern == orig.pattern \
                    and rule.account == orig.account:
                emit(orig._if_line)
                for line in orig._between:
                    emit(line)
                emit(orig._account_line)
                return
            emit(f"{_indent(orig._if_line) if orig else ''}"
                 f"if {rule.pattern}")
            for line in (orig._between if orig else []):
                emit(line)
            emit(f"{_indent(orig._account_line) if orig else ' '}"
                 f"account2 {rule.account}")

        pos = 0  # next original item not yet flushed

        def flush_until(rule_id: int):
            nonlocal pos
            while pos < len(self.items):
                item = self.items[pos]
                pos += 1
                if isinstance(item, RuleItem):
                    if item.id == rule_id:
                        return item
                    continue  # deleted: skip its lines
                for line in item.lines:
                    emit(line)
            return None

        for rule in submitted:
            if rule.id is None:
                if out and out[-1].strip():
                    out.append("")
                emit_rule(rule, None)
                pending_blank = True
            else:
                orig = flush_until(rule.id)
                if orig is None:
                    raise ValueError("rule order changed")
                emit_rule(rule, orig)
        for item in self.items[pos:]:
            if isinstance(item, _Raw):
                for line in item.lines:
                    emit(line)
        text = "\n".join(out)
        return text + "\n" if text and not text.endswith("\n") \
            else text


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def parse_document(text: str) -> RulesDocument:
    """Parse for editing. Raises ValueError like parse_rules."""
    parsed = parse_rules(text)  # semantic authority / validation
    doc = RulesDocument(default_account=parsed.default_account,
                        header=dict(parsed.header))
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # trailing newline is render's job
    raw: list[str] = []
    pending: tuple[str, str] | None = None  # (if-line, pattern)
    between: list[str] = []
    next_id = 0

    def flush_raw() -> None:
        if raw:
            doc.items.append(_Raw(list(raw)))
            raw.clear()

    def comment_above() -> str:
        found = []
        for line in reversed(raw):
            if line.strip().startswith("#"):
                found.append(line.strip().lstrip("#").strip())
            else:
                break
        return " ".join(reversed(found)).strip()

    for line in lines:
        stripped = line.strip()
        if pending is not None and not stripped.startswith(
                "account2 "):
            if stripped.startswith("if "):
                # Extra `if`: parser keeps the last; earlier one
                # stays verbatim inside the block.
                between.append(pending[0])
                pending = (line, stripped[3:].strip())
            else:
                between.append(line)
            continue
        if stripped.startswith("if "):
            pending, between = (line, stripped[3:].strip()), []
        elif stripped.startswith("account2 "):
            account = stripped[9:].strip()
            if pending is None:
                flush_raw()
                doc.items.append(_Raw([line], is_default=True))
                continue
            comment = comment_above()
            flush_raw()
            doc.items.append(RuleItem(
                next_id, pending[1], account, comment,
                pending[0], line, list(between)))
            next_id += 1
            pending, between = None, []
        else:
            raw.append(line)
    flush_raw()
    if len(doc.rules) != len(parsed.rules):
        raise ValueError("document/parser rule count mismatch")
    return doc
