"""services.import_apply — apply an import plan to journal files.

Shared by CSV preview/confirm, CLI import and OFX import.
Loads main journal + relative includes confined to the journal
directory (cycles/missing/outside skipped + counted, matching
the parser). Plan = appends to main + replacements in the file
owning each existing block. Writes validate by re-parsing
before writing, back up every touched file, atomic-write,
re-parse from disk, restore every backup on any failure
(all-or-nothing). Returned manifest is the one-undo record.
Cancel = never calling write: files byte-identical. No
financial data in errors/logs; Decimal via journal.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ..core.atomic import atomic_write, backup_file
from ..entry.journal_text import block_bounds
from ..journal import Transaction, parse_journal, \
    render_transaction
from .import_conflict_values import ConflictError
from .import_resolution import resolve_plan  # noqa: F401

__all__ = ["JournalTree", "load_journal_tree", "resolve_plan",
           "plan_texts", "write_plan", "undo_plan"]

_INCLUDE_RE = re.compile(r"^include\s+(.+?)\s*$")


def _fail(code, message):
    raise ConflictError(code, message)

@dataclass
class JournalTree:
    main: Path
    entries: list = field(default_factory=list)  # {txn,path,block}
    texts: dict = field(default_factory=dict)  # Path -> text
    skipped_includes: int = 0

    @property
    def transactions(self) -> list[Transaction]:
        return [e["txn"] for e in self.entries]

def load_journal_tree(journal_path) -> JournalTree:
    """Main journal + confined relative includes, in include
    order. Missing main = empty tree (first import)."""
    main = Path(journal_path)
    tree = JournalTree(main=main)
    root = main.parent.resolve()
    seen: set[Path] = set()

    def load(path: Path) -> list:
        resolved = path.resolve()
        if resolved in seen or not resolved.is_file():
            return []
        seen.add(resolved)
        text = resolved.read_text(encoding="utf-8")
        tree.texts[resolved] = text
        txns, bounds = parse_journal(text), block_bounds(text)
        aligned = len(bounds) == len(txns)
        events = [(bounds[i][0] if aligned else i, "txn", i)
                  for i in range(len(txns))]
        lines = text.splitlines()
        for lineno, line in enumerate(lines):
            if _INCLUDE_RE.match(line):
                events.append((lineno, "include", line))
        entries = []
        for _line, kind, ref in sorted(events,
                                       key=lambda e: e[0]):
            if kind == "txn":
                entries.append({"txn": txns[ref], "path": resolved,
                                "block": ref if aligned else None})
                continue
            target = _INCLUDE_RE.match(ref).group(1).strip() \
                .strip('"').strip("'")
            candidate = (resolved.parent / target).resolve() \
                if target and not Path(target).is_absolute() \
                else None
            if candidate is None or (root not in candidate.parents
                                     and candidate != root) \
                    or not candidate.is_file():
                tree.skipped_includes += 1
                continue
            entries.extend(load(candidate))
        return entries

    if main.is_file():
        tree.entries = load(main)
    else:
        tree.texts[main.resolve()] = ""
    return tree

def plan_texts(tree: JournalTree, appends, replacements) -> dict:
    """{path: new_text} + manifest; writes nothing. Raises
    ConflictError if a target block is unsafe/unparseable."""
    lines_by_path = {p: t.splitlines()
                     for p, t in tree.texts.items()}
    manifest: dict[Path, dict] = {}

    def entry_for(path: Path) -> dict:
        if path not in manifest:
            try:
                rel = path.relative_to(tree.main.parent.resolve())
            except ValueError:
                _fail("import-conflict-apply", "journal file outside "
                      "journal directory; nothing written")
            manifest[path] = {"path": str(rel), "appended": [],
                              "replacements": []}
        return manifest[path]

    # Replacements last-to-first per file so bounds stay valid.
    by_file: dict[Path, list] = {}
    for existing_index, repl in replacements.items():
        if not 0 <= existing_index < len(tree.entries):
            _fail("import-conflict-apply",
                  "replacement target unknown; nothing written")
        entry = tree.entries[existing_index]
        if entry["block"] is None:
            _fail("import-conflict-apply", "journal blocks do not "
                  "align; replacement refused, nothing written")
        by_file.setdefault(entry["path"], []).append(
            (entry["block"], repl))
    for path, items in by_file.items():
        lines = lines_by_path[path]
        bounds = block_bounds(tree.texts[path])
        for block, repl in sorted(items, reverse=True):
            start, end = bounds[block]
            old_block = "\n".join(lines[start:end])
            new_block = render_transaction(repl)
            lines[start:end] = new_block.splitlines()
            entry_for(path)["replacements"].append(
                {"old": old_block, "new": new_block})
    main = tree.main.resolve()
    if appends:
        lines = lines_by_path.setdefault(main, [])
        body = []
        for txn in appends:
            block = render_transaction(txn)
            body.append(block)
            entry_for(main)["appended"].append(block)
        text = "\n".join(lines)
        joined = "\n\n".join(body)
        text = (text.rstrip("\n") + "\n\n" + joined + "\n") \
            if text.strip() else joined + "\n"
        lines_by_path[main] = text.splitlines()
    texts = {}
    for path, lines in lines_by_path.items():
        original = tree.texts.get(path, "")
        text = "\n".join(lines)
        if original.endswith("\n") and text \
                and not text.endswith("\n"):
            text += "\n"
        if text != original:
            parse_journal(text)  # validate BEFORE any write
            texts[path] = text
    return {"texts": texts,
            "files": [manifest[p] for p in sorted(manifest,
                                                  key=str)]}

def _write_all(texts: dict, backup_style="stamp-bak") -> dict:
    """Backup -> atomic -> re-parse; restore all on failure."""
    backups = {}
    for path in texts:
        backups[path] = backup_file(path, style=backup_style) \
            if path.is_file() else None
    try:
        for path, text in texts.items():
            atomic_write(path, text)
            parse_journal(path.read_text(encoding="utf-8"))
    except BaseException:
        for path, backup in backups.items():
            try:
                if backup is not None:
                    shutil.copy2(backup, path)
                elif path.is_file():
                    path.unlink()
            except OSError:
                pass
        raise
    return backups

def write_plan(tree: JournalTree, appends, replacements) -> dict:
    """Apply plan (see module docstring): {backups,files,changed}."""
    plan = plan_texts(tree, appends, replacements)
    if not plan["texts"]:
        return {"backups": {}, "files": plan["files"],
                "changed": False}
    backups = _write_all(plan["texts"])
    return {"backups": {str(p): str(b) if b else None
                        for p, b in backups.items()},
            "files": plan["files"], "changed": True}

def undo_plan(journal_path, files: list) -> dict:
    """Reverse one manifest: remove appended, restore replaced.
    All-or-nothing, backup first."""
    main = Path(journal_path).resolve()
    root = main.parent
    texts = {}
    removed = restored = 0
    for item in files or []:
        rel = str(item.get("path") or "")
        path = (root / rel).resolve()
        if root not in path.parents and path != root:
            _fail("import-undo-conflict", "undo path escapes journal "
                  "directory; nothing removed")
        text = path.read_text(encoding="utf-8") \
            if path.is_file() else ""
        for block in item.get("appended") or []:
            pos = text.rfind(block)
            if pos < 0:
                _fail("import-undo-conflict",
                      "journal changed since import; undo "
                      "refused, nothing removed")
            text = text[:pos] + text[pos + len(block):]
            removed += 1
        for repl in item.get("replacements") or []:
            if repl["new"] == repl["old"]:
                continue
            pos = text.rfind(repl["new"])
            if pos < 0:
                _fail("import-undo-conflict",
                      "journal changed since import; undo "
                      "refused, nothing removed")
            text = text[:pos] + repl["old"] \
                + text[pos + len(repl["new"]):]
            restored += 1
        text = re.sub(r"\n{3,}", "\n\n", text).strip("\n")
        texts[path] = text + "\n" if text else ""
    for text in texts.values():
        parse_journal(text)
    backups = _write_all(texts) if texts else {}
    return {"removed": removed, "restored": restored,
            "backups": {str(p): str(b) if b else None
                        for p, b in backups.items()}}
