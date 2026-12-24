"""pipeline.ops — merge, latest, preprocess, rules-diff, reconcile.
Operations behind pipeline.cli; JSON-ready dicts. Writes (gated on
--yes) back up + atomic-write + re-parse; Decimal amounts only."""
from __future__ import annotations

import csv
import io
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.atomic import backup_file as _core_backup_file


def backup_file(path: Path) -> Path | None:
    """Timestamped copy beside the original (None if absent)."""
    return _core_backup_file(path, style="stamp-bak")
from ..core.errors import AledgerError
from ..csv_import import (DEFAULT_BANK_ACCOUNT, PROSPERITY_FIELDS,
                          parse_csv, parse_prosperity)
from ..journal import (JournalError, Posting, Transaction, parse_file,
                       parse_journal, render_transaction)
from ..rules import Rules
from .compare import (Entry, dedupe_transactions, entry_dict,
                      entries_from_transactions, fingerprint, multiset_diff)
from .ofx import OfxError, is_ofx_text, parse_ofx, parse_ofx_file
from .ofx_import import ofx_import_plan  # noqa: F401  (re-exported)

__all__ = ["load_journal", "load_statement", "load_statement_entries",
           "reconcile_report", "merge_journals", "latest_report",
           "clean_description", "preprocess_csv", "rules_diff_report",
           "ofx_import_plan", "backup_file", "append_transactions",
           "rewrite_journal", "has_directives", "dedupe_transactions",
           "DEFAULT_BANK_ACCOUNT"]


def load_journal(path: str | Path, required: bool = True) -> list:
    """Parse a journal file; coded AledgerError on missing/bad file."""
    path = Path(path)
    if not path.is_file():
        if required:
            raise AledgerError("no-journal", f"no journal at {path}")
        return []
    try:
        return parse_file(path)
    except JournalError as exc:
        raise AledgerError("bad-journal", str(exc)) from exc


def load_statement(path: str | Path) -> list[Entry]:
    """Statement entries with coded AledgerError failures."""
    if not Path(path).is_file():
        raise AledgerError("not-found", f"no such file: {path}")
    try:
        return load_statement_entries(path)
    except OfxError as exc:
        raise AledgerError("bad-input", str(exc),
                           hint="check the OFX/QFX statement") from exc
    except ValueError as exc:
        raise AledgerError("bad-csv", str(exc)) from exc


def load_statement_entries(path: str | Path) -> list[Entry]:
    """Statement (OFX/QFX suffix/sniff, else Prosperity CSV) entries."""
    path = Path(path)
    if path.suffix.lower() in (".ofx", ".qfx"):
        txns = parse_ofx_file(path)
        return [Entry(t.date, t.description, t.amount) for t in txns]
    text = path.read_text(encoding="utf-8-sig")
    if is_ofx_text(text):
        return [Entry(t.date, t.description, t.amount)
                for t in parse_ofx(text)]
    return [Entry(r.date, r.description, r.amount.amount)
            for r in parse_prosperity(path)]


def reconcile_report(journal: list[Transaction], statement: list[Entry],
                     bank_account: str = DEFAULT_BANK_ACCOUNT) -> dict:
    """Journal vs statement: matched/missing/extra, counts + lists."""
    entries = entries_from_transactions(journal, bank_account)
    matched, extra, missing = multiset_diff(entries, statement)
    return {"bank_account": bank_account,
            "journal_count": len(entries),
            "statement_count": len(statement),
            "matched_count": len(matched),
            "missing_count": len(missing), "extra_count": len(extra),
            "matched": [entry_dict(e) for e in matched],
            "missing": [entry_dict(e) for e in missing],
            "extra": [entry_dict(e) for e in extra]}


def merge_journals(a: list[Transaction], b: list[Transaction]
                   ) -> tuple[list[Transaction], list[Transaction], int]:
    """Merge b into a: (merged deduped + date-sorted, added, skipped).
    Duplicates are fingerprint repeats within/across both journals;
    the first copy wins."""
    kept_a, dup_a = dedupe_transactions(list(a))
    seen = Counter(fingerprint(e)
                   for e in entries_from_transactions(kept_a))
    added: list[Transaction] = []
    skipped = len(dup_a)
    for txn in b:
        entries = entries_from_transactions([txn])
        key = fingerprint(entries[0]) if entries else None
        if key is not None and seen[key] > 0:
            skipped += 1
            continue
        if key is not None:
            seen[key] += 1
        added.append(txn)
    merged = sorted(kept_a + added, key=lambda t: t.date)
    return merged, added, skipped


def latest_report(transactions: list[Transaction]) -> dict:
    """Latest transaction date (None when the journal is empty)."""
    latest = max((t.date for t in transactions), default=None)
    return {"latest": latest.isoformat() if latest else None,
            "transactions": len(transactions)}


def clean_description(description: str) -> str:
    """Display-clean a bank description: strip noise prefixes and
    store/reference numbers, uppercase, collapse whitespace. Gentler
    than normalize_description (short numbers survive)."""
    text = " ".join((description or "").upper().split())
    text = re.sub(r"\s+#\S+$", "", text)          # trailing store #4521
    text = re.sub(r"\s+\*\S+$", "", text)          # trailing *REFCODE
    for prefix in ("DEBIT CARD PURCHASE", "RECURRING PAYMENT",
                   "ONLINE PAYMENT", "POS PURCHASE", "POS DEBIT",
                   "VISA PURCHASE", "VISA DEBIT", "ACH CREDIT",
                   "ACH DEBIT", "CHECKCARD", "BILL PAY"):
        if text.startswith(prefix + " "):
            text = text[len(prefix) + 1:]
            break
    text = re.sub(r"\s+\d{5,}$", "", text)         # trailing ref number
    return " ".join(text.split()) or (description or "").strip()


def preprocess_csv(text: str) -> tuple[str, dict]:
    """Normalise a CSV's descriptions -> (text, report). Columns/row
    order preserved; ValueError without a description column."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "description" not in reader.fieldnames:
        raise ValueError("CSV has no description column")
    rows = list(reader)
    changed = []
    for row in rows:
        before = row.get("description") or ""
        after = clean_description(before)
        if after != before:
            changed.append({"before": before, "after": after})
            row["description"] = after
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=reader.fieldnames,
                            extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    report = {"rows": len(rows), "changed_count": len(changed),
              "changed": changed}
    new_text = out.getvalue()
    if set(PROSPERITY_FIELDS) <= set(reader.fieldnames):
        parse_csv(new_text)  # re-parse: Prosperity profile must hold
    return new_text, report


def _rule_map(rules: Rules) -> dict[str, str]:
    """pattern -> account; first rule wins, as in matching."""
    out: dict[str, str] = {}
    for rule in rules.rules:
        out.setdefault(("re:" if rule.regex else "") + rule.pattern,
                       rule.account)
    return out


def rules_diff_report(a: Rules, b: Rules) -> dict:
    """Compare two rules files: added/removed/changed + header/default."""
    map_a, map_b = _rule_map(a), _rule_map(b)
    added = [{"pattern": p, "account": map_b[p]}
             for p in sorted(map_b.keys() - map_a.keys())]
    removed = [{"pattern": p, "account": map_a[p]}
               for p in sorted(map_a.keys() - map_b.keys())]
    changed = [{"pattern": p, "from": map_a[p], "to": map_b[p]}
               for p in sorted(map_a.keys() & map_b.keys())
               if map_a[p] != map_b[p]]
    header = {k: {"from": a.header.get(k), "to": b.header.get(k)}
              for k in sorted(set(a.header) | set(b.header))
              if a.header.get(k) != b.header.get(k)}
    default = None
    if a.default_account != b.default_account:
        default = {"from": a.default_account, "to": b.default_account}
    return {"a_count": len(a.rules), "b_count": len(b.rules),
            "added_count": len(added), "removed_count": len(removed),
            "changed_count": len(changed),
            "added": added, "removed": removed, "changed": changed,
            "header_changes": header, "default_change": default}


_DIRECTIVE_RE = re.compile(
    r"^(?:include|commodity|account|alias|apply|end|P|D|Y)\b|^~",
    re.M)


def has_directives(text: str) -> bool:
    """True if journal text has directives/includes a rewrite drops."""
    return bool(_DIRECTIVE_RE.search(text))


def _write_verified(path: Path, text: str, expected_txns: int) -> Path | None:
    """Re-parse, back up, atomic-write, re-parse the written file."""
    if len(parse_journal(text)) != expected_txns:
        raise ValueError("rendered journal does not re-parse cleanly")
    backup = backup_file(path)
    atomic_write(path, text)
    written = parse_journal(path.read_text(encoding="utf-8"))
    if len(written) != expected_txns:
        raise ValueError("written journal does not re-parse cleanly")
    return backup


def append_transactions(path: str | Path,
                        new_txns: list[Transaction]) -> Path | None:
    """Append transactions, preserving existing text exactly."""
    path = Path(path)
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    old_count = len(parse_journal(existing)) if existing.strip() else 0
    body = "\n\n".join(render_transaction(t) for t in new_txns)
    text = (existing.rstrip("\n") + "\n\n" + body + "\n"
            if existing.strip() else body + "\n")
    return _write_verified(path, text, old_count + len(new_txns))


def rewrite_journal(path: str | Path,
                    transactions: list[Transaction]) -> Path | None:
    """Replace a journal with exactly these transactions."""
    body = "\n\n".join(render_transaction(t) for t in transactions)
    return _write_verified(Path(path), body + "\n" if body else "",
                           len(transactions))
