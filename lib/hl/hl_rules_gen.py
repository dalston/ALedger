#!/usr/bin/env python3
"""hl_rules_gen -- generate hledger CSV rules from journal history.

Reads the existing journal via ``hledger register -O csv`` to learn which
transaction descriptions map to which accounts, then writes a new .rules
file combining a template header with auto-generated if/account2 blocks.

If the target CSV contains a "category" field, an override rule is
emitted so that an explicit category always wins over pattern matching.
Unmatched transactions fall through to expenses:uncategorized.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import io
import logging
import os
import re
import subprocess
import sys
import textwrap

from hl.hl_csv import resolve_journal, setup_logging, write_atomic

__all__ = [
    "strip_noise",
    "find_minimal_match",
    "extract_mappings",
    "build_rules",
    "dedup_rules",
    "widen_store_number_patterns",
    "format_rules_file",
    "detect_csv_format",
    "generate_rules_file",
    "main",
]

logger = logging.getLogger(__name__)

# ── Regex constants ───────────────────────────────────────────────────

TXN_PREFIX_RE = re.compile(
    r"^(?:"
    r"Debit Card - (?:Sig )"
    r"|POS Purchase (?:Rev )?"
    r"|Recurring Payment "
    r"|USER DEFINED "
    r"|TC \d+ "
    r"|Point Of Sale (?:Withdrawal|Deposit) "
    r"|External (?:Withdrawal|Deposit) "
    r"|Descriptive (?:Deposit|Withdrawal) "
    r"|Donation "
    r"|Deposited Item Return "
    r"|NOW (?:Withdrawal|Deposit) "
    r"|ACH (?:Payment|Deposit) "
    r"|\d{3,}[A-Z]\s+(?=[A-Z])"
    r")"
)

NOISE_RE = re.compile(
    r"(?:"
    r"\s+\(Pending\)"
    r"|^Processing\.\.\.\s*"
    r"|\s+\d+[A-Z]{2,4}(?=\s|$)"
    r"|\s+\d{10,}(?![A-Z])"
    r"|\s+[A-Z]{2}US$"
    r"|\s+WEB PMTS\s+[A-Z0-9]+"
    r"|\s+Added to Account"
    r")"
)

HASH_RE = re.compile(
    r"(?<!\bCheck )"
    r"#[A-Z0-9]+"
    r"(?:[.\-][A-Z0-9]+)*"
    r"(?:\s+#[A-Z0-9]+(?:[.\-][A-Z0-9]+)*)*"
)

LOCATION_RE = re.compile(
    r"\s+(?:"
    r"(?:SAN|MOUNTAIN|NEW|FORT|NORTH|SOUTH|EAST|WEST|ST|MT|EL|LA|LOS|PORT|CAPE)\s+[A-Z]{2,}"
    r"|[A-Z]{3,}"
    r")\s+[A-Z]{2}\s*$"
)

PHONE_RE = re.compile(
    r"(?<=\s)\+?1?[- ]?"
    r"(?:800|888|877|866|855|844|833|\d{3})"
    r"[- ]?\d{3}[- ]?\d{4}"
)

TXN_CODE_RE = re.compile(
    r"(?:"
    r"\s+\d+-[A-Z][A-Z0-9]{3,}"
    r"|\s+[A-Z]{1,3}-(?=[A-Z0-9]*\d)[A-Z0-9]{5,}"
    r"|(?<=\.COM)\*[A-Z0-9]{2,}"
    r"|(?<=Svcs)\*[A-Z0-9]{2,}"
    r"|(?<=PRIME)\*[A-Z0-9]{2,}"
    r"|(?<=MARK)\*\s*[A-Z0-9]{2,}"
    r"|(?<=Mktp\s[A-Z]{2})\*[A-Z0-9]{2,}"
    r"|(?<=AIRBNB)\s+\*\s+[A-Z0-9]+"
    r"|(?<=eBay)\s+O\*[\d-]+"
    r"|(?<=Video)\s+\*[A-Z0-9]+"
    r"|\s+AC\d{8,}"
    r"|\s+TX\s+\d{8,}"
    r")"
)

BARE_NUM_RE = re.compile(
    r"(?<![#x])"
    r"(?:^|\s)"
    r"(\d[\d-]{1,})"
    r"(?=\s|$)"
)

PRESERVED_SHORT_WORDS = frozenset({
    "to", "of", "by", "in", "or", "at", "on", "if", "no", "so", "as",
})

GENERIC_BANKING_TERMS = frozenset({
    "withdrawal", "deposit", "payment", "transfer", "purchase",
    "credit", "debit", "processing", "transaction",
    "recurring", "pos", "external", "donation", "descriptive", "sig",
    "point of sale",
})

LEADING_TRAILING_SPECIAL_RE = re.compile(r"^(?:[^\w]|_)+|(?:[^\w)]|_)+$")

_REGEX_PLACEHOLDER_RE = re.compile(r"(\[0-9\]\+)")
_REGEX_META = re.compile(r"([\\.^$*+?{}()|])")

_TRAILING_NUM_RE = re.compile(r"^(.*?)([- ]?)(\d{3,})$")


# ── Text-cleaning helpers ─────────────────────────────────────────────


def _strip_bare_numbers(text: str) -> str:
    """Remove standalone number tokens, preserving #NNN and xNNNN."""
    tokens = text.split()
    return " ".join(tok for tok in tokens if not re.fullmatch(r"\d[\d-]*", tok))


def _strip_short_words(text: str) -> str:
    """Remove 1-char alphabetic and 2-letter non-preposition words.

    Preserves short words that appear as the FIRST token and any 2-letter
    uppercase word immediately before a longer word.
    """
    tokens = text.split()
    kept: list[str] = []
    for i, tok in enumerate(tokens):
        if not tok.isalpha():
            kept.append(tok)
            continue
        if len(tok) == 1:
            if i == 0:
                kept.append(tok)
            continue
        if len(tok) == 2 and tok.lower() not in PRESERVED_SHORT_WORDS:
            if i == 0:
                kept.append(tok)
                continue
            if tok.isupper() and i + 1 < len(tokens) and len(tokens[i + 1]) >= 3:
                kept.append(tok)
                continue
            continue
        kept.append(tok)
    return " ".join(kept)


def _escape_for_hledger(pattern: str) -> str:
    """Escape regex metacharacters for hledger ``if`` rules.

    Preserves intentional regex constructs such as ``[0-9]+``.
    """
    chunks = _REGEX_PLACEHOLDER_RE.split(pattern)
    escaped: list[str] = []
    for chunk in chunks:
        if _REGEX_PLACEHOLDER_RE.fullmatch(chunk):
            escaped.append(chunk)
        else:
            escaped.append(_REGEX_META.sub(r"\\\1", chunk))
    return "".join(escaped)


# ── Noise stripping pipeline ──────────────────────────────────────────


def strip_noise(desc: str) -> str:
    """Remove bank-added noise from a description to get a matchable core."""
    cleaned = " ".join(desc.split())
    cleaned = TXN_PREFIX_RE.sub("", cleaned)
    cleaned = TXN_CODE_RE.sub("", cleaned)
    cleaned = PHONE_RE.sub("", cleaned)
    cleaned = HASH_RE.sub("", cleaned)
    cleaned = NOISE_RE.sub("", cleaned)
    cleaned = _strip_bare_numbers(cleaned)
    cleaned = LOCATION_RE.sub("", cleaned)
    cleaned = _strip_short_words(cleaned)
    cleaned = " ".join(cleaned.split())
    cleaned = LEADING_TRAILING_SPECIAL_RE.sub("", cleaned)
    return cleaned.strip()


# ── Match-string derivation ───────────────────────────────────────────


def _find_longest_contiguous_substr(original: str, tokens: list[str]) -> str:
    """Find a contiguous substring of *original* anchored on important *tokens*.

    Maps cleaned tokens back to the original to produce a literal substring
    that hledger's ``if`` directive can match against the raw CSV description.
    """
    if not tokens:
        return ""
    upper_orig = original.upper()
    positions: list[tuple[int, int]] = []
    search_start = 0
    for tok in tokens:
        idx = upper_orig.find(tok.upper(), search_start)
        if idx == -1:
            idx = upper_orig.find(tok.upper())
        if idx == -1:
            continue
        positions.append((idx, idx + len(tok)))
        search_start = idx + len(tok)
    if not positions:
        return ""

    MAX_GAP = 20
    best_start = 0
    best_end = 0
    best_count = 0
    run_start_idx = 0
    for i in range(1, len(positions)):
        gap = positions[i][0] - positions[i - 1][1]
        if gap > MAX_GAP:
            run_count = i - run_start_idx
            if run_count > best_count:
                best_count = run_count
                best_start = run_start_idx
                best_end = i - 1
            run_start_idx = i
    run_count = len(positions) - run_start_idx
    if run_count > best_count:
        best_count = run_count
        best_start = run_start_idx
        best_end = len(positions) - 1

    span_start = positions[best_start][0]
    span_end = positions[best_end][1]
    return original[span_start:span_end].strip()


def find_minimal_match(desc: str) -> str:
    """Derive a short, stable match string from a bank description.

    Strips noise to identify the merchant core, then maps it back to a
    contiguous substring of the original.
    """
    core = strip_noise(desc)
    if not core:
        return ""
    core_tokens = core.split()
    if not core_tokens:
        return ""
    substr = _find_longest_contiguous_substr(desc, core_tokens)
    return substr if substr else core


# ── Journal extraction ────────────────────────────────────────────────


def extract_mappings(journal_file: str) -> list[tuple[str, str, int]]:
    """Run hledger register and return (description, account, count) tuples.

    Only returns expense/income/transfer postings -- asset and equity lines
    are filtered out.

    Raises ``SystemExit`` if hledger is not found or fails.
    """
    cmd = ["hledger", "register", "-f", journal_file, "-O", "csv"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        logger.error("hledger not found on PATH")
        print("Error: hledger not found. Is it installed?", file=sys.stderr)
        raise SystemExit(1)
    except subprocess.TimeoutExpired:
        logger.error("hledger register timed out")
        print("Error: hledger register timed out", file=sys.stderr)
        raise SystemExit(1)

    if result.returncode != 0:
        logger.error("hledger register failed: %s", result.stderr)
        print(f"Error: hledger register failed:\n{result.stderr}", file=sys.stderr)
        raise SystemExit(1)

    reader = csv.DictReader(io.StringIO(result.stdout))
    pairs: collections.Counter[tuple[str, str]] = collections.Counter()
    for row in reader:
        acct = row.get("account", "")
        if acct.startswith("assets:") or acct.startswith("equity:"):
            continue
        pairs[(row.get("description", ""), acct)] += 1

    return [(desc, acct, count) for (desc, acct), count in pairs.items()]


# ── Rule building ─────────────────────────────────────────────────────


def build_rules(
    mappings: list[tuple[str, str, int]],
    min_count: int = 1,
) -> tuple[list[tuple[str, str, int]], list[str], dict[str, set[str]]]:
    """Group mappings into unambiguous match_string -> account rules.

    Returns (rules, warnings, match_to_descs).
    """
    match_to_accounts: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    match_to_descs: dict[str, set[str]] = collections.defaultdict(set)

    for desc, acct, count in mappings:
        match = find_minimal_match(desc)
        if not match:
            continue
        match_to_accounts[match][acct] += count
        match_to_descs[match].add(desc)

    rules: list[tuple[str, str, int]] = []
    warnings: list[str] = []

    for match, acct_counts in sorted(match_to_accounts.items()):
        total = sum(acct_counts.values())
        if total < min_count:
            continue

        if len(acct_counts) > 1:
            best_acct, best_count = acct_counts.most_common(1)[0]
            if best_count >= total * 0.8:
                rules.append((match, best_acct, total))
                warnings.append(
                    f"Ambiguous: '{match}' -> {dict(acct_counts)} "
                    f"(using {best_acct} at {best_count}/{total})"
                )
            else:
                warnings.append(
                    f"Skipped: '{match}' -> {dict(acct_counts)} "
                    f"(no dominant mapping)"
                )
        else:
            acct = list(acct_counts.keys())[0]
            rules.append((match, acct, total))

    rules.sort(key=lambda r: (r[1], -r[2], r[0]))
    return rules, warnings, match_to_descs


# ── Rule generalization / deduplication ───────────────────────────────


def widen_store_number_patterns(
    rules: list[tuple[str, str, int]],
    match_to_descs: dict[str, set[str]],
) -> list[tuple[str, str, int]]:
    """Replace short literal patterns with ``[0-9]+`` when a store number follows."""
    widened: list[tuple[str, str, int]] = []
    for match, acct, count in rules:
        if len(match) > 5 or not match.replace(" ", "").isalpha():
            widened.append((match, acct, count))
            continue
        descs = match_to_descs.get(match, set())
        if not descs:
            widened.append((match, acct, count))
            continue
        pattern = re.compile(re.escape(match) + r"\s+\d{2,}", re.IGNORECASE)
        if all(pattern.search(d) for d in descs):
            widened.append((match + " [0-9]+", acct, count))
        else:
            widened.append((match, acct, count))
    return widened


def _generalize_trailing_numbers(
    rules: list[tuple[str, str, int]],
    match_to_descs: dict[str, set[str]],
) -> list[tuple[str, str, int]]:
    """Collapse rules that differ only in a trailing number into one regex rule."""
    groups: dict[tuple[str, str], list[tuple[str, str, int]]] = collections.defaultdict(list)
    non_numeric: list[tuple[str, str, int]] = []

    for match, acct, count in rules:
        m = _TRAILING_NUM_RE.match(match)
        if m and len(m.group(3)) >= 3:
            prefix = m.group(1)
            sep = m.group(2)
            groups[(prefix, sep)].append((match, acct, count))
        else:
            non_numeric.append((match, acct, count))

    generalized = list(non_numeric)
    for (prefix, sep), entries in groups.items():
        accounts = {acct for _, acct, _ in entries}
        if len(accounts) == 1 and len(entries) >= 2:
            acct = entries[0][1]
            total = sum(c for _, _, c in entries)
            generalized.append((prefix + sep + "[0-9]+", acct, total))
        else:
            generalized.extend(entries)

    generalized.sort(key=lambda r: (r[1], -r[2], r[0]))
    return generalized


def _suppress_check_rules(rules: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """Remove rules matching ``Check #NNNN`` patterns."""
    return [
        (match, acct, count)
        for match, acct, count in rules
        if not match.startswith("Check #")
    ]


def _suppress_generic_rules(rules: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """Remove rules whose match string is a generic banking term.

    Words like "Withdrawal", "Deposit", "Payment" etc. are transaction-type
    prefixes that appear in almost every bank CSV description.  Allowing them
    as standalone ``if`` patterns causes them to shadow merchant-specific
    rules under hledger's first-match semantics.

    Only exact single-word matches are suppressed — multi-word patterns that
    *contain* a generic term (e.g. "ATM Withdrawal") are kept.
    """
    return [
        (match, acct, count)
        for match, acct, count in rules
        if match.strip().lower() not in GENERIC_BANKING_TERMS
        and not all(w.lower() in GENERIC_BANKING_TERMS for w in match.strip().split())
    ]


def _generalize_account_refs(rules: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """Collapse rules that differ only in an ``xNNNN`` account reference."""
    acct_ref_re = re.compile(r"^(.*\bx)\d{3,}(.*)$")
    groups: dict[tuple[str, str], list[tuple[str, str, int]]] = collections.defaultdict(list)
    non_ref: list[tuple[str, str, int]] = []

    for match, acct, count in rules:
        m = acct_ref_re.match(match)
        if m:
            key = (m.group(1), m.group(2))
            groups[key].append((match, acct, count))
        else:
            non_ref.append((match, acct, count))

    generalized = list(non_ref)
    for (prefix, suffix), entries in groups.items():
        accounts = {acct for _, acct, _ in entries}
        if len(accounts) == 1 and len(entries) >= 2:
            acct = entries[0][1]
            total = sum(c for _, _, c in entries)
            generalized.append((prefix + "[0-9]+" + suffix, acct, total))
        else:
            generalized.extend(entries)

    generalized.sort(key=lambda r: (r[1], -r[2], r[0]))
    return generalized


def dedup_rules(rules: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """Remove rules where a shorter match already maps to the same account.

    Keeps longer rules if removing them would let a rule from a DIFFERENT
    account shadow the match (hledger uses first-match semantics).
    """
    all_patterns: dict[str, str] = {}
    for match, acct, count in rules:
        all_patterns[match.upper()] = acct

    kept: list[tuple[str, str, int]] = []
    by_account: dict[str, list[tuple[str, int]]] = collections.defaultdict(list)
    for match, acct, count in rules:
        by_account[acct].append((match, count))

    for acct, entries in by_account.items():
        entries.sort(key=lambda e: (len(e[0]), e[0]))
        accepted: list[tuple[str, int]] = []
        for match, count in entries:
            match_upper = match.upper()
            already_covered = False
            for existing, _ in accepted:
                if existing.upper() in match_upper and existing != match:
                    already_covered = True
                    break
            if already_covered:
                would_be_shadowed = False
                for other_pat, other_acct in all_patterns.items():
                    if other_acct != acct and other_pat in match_upper:
                        would_be_shadowed = True
                        break
                if would_be_shadowed:
                    already_covered = False
            if not already_covered:
                accepted.append((match, count))
        for match, count in accepted:
            kept.append((match, acct, count))

    kept.sort(key=lambda r: (r[1], -r[2], r[0]))
    return kept


# ── Template parsing and output formatting ────────────────────────────


def parse_template_header(template_path: str) -> str:
    """Extract the CSV-parsing header from a rules template file.

    Returns everything up to (but not including) the first ``if`` line.
    """
    lines: list[str] = []
    try:
        with open(template_path, "r") as f:
            for line in f:
                if line.strip().startswith("if ") or line.strip() == "if":
                    break
                lines.append(line)
    except OSError as exc:
        logger.error("Cannot read template %s: %s", template_path, exc)
        print(f"Error: Cannot read template: {exc}", file=sys.stderr)
        raise SystemExit(1)

    while lines and lines[-1].strip() == "":
        lines.pop()
    while lines and lines[-1].strip().startswith("#"):
        check_remaining = lines[-1].strip()
        if "rule" in check_remaining.lower() or "=" in check_remaining:
            lines.pop()
        else:
            break

    return "".join(lines)


def template_has_category_field(header: str) -> bool:
    """Check if the template's fields line includes a 'category' column."""
    for line in header.splitlines():
        stripped = line.strip()
        if stripped.startswith("fields ") and not stripped.startswith("#"):
            fields = [f.strip() for f in stripped[7:].split(",")]
            return "category" in fields
    return False


def resolve_template(arg: str | None) -> str:
    """Resolve the rules template path.

    Falls back to ``rules/prosperity-checking-x0697.rules.template`` relative to the
    project root.
    """
    if arg:
        return arg
    default = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "rules",
        "prosperity-checking-x0697.rules.template",
    )
    if os.path.isfile(default):
        return default
    print(
        "Error: No template found. Use --template to specify one.",
        file=sys.stderr,
    )
    raise SystemExit(1)


def format_rules_file(
    header: str,
    rules: list[tuple[str, str, int]],
    has_category: bool,
) -> str:
    """Assemble the complete rules file content.

    Rules are sorted longest-pattern-first so that more specific patterns
    are tested before shorter catch-all patterns (hledger uses first-match
    semantics).  Within the same length, rules are grouped by top-level
    account category for readability.
    """
    rules = sorted(rules, key=lambda r: (-len(r[0]), r[1], r[0]))
    parts = [header.rstrip("\n"), ""]

    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    accounts = sorted({acct for _, acct, _ in rules})

    parts.append(
        "# ============================================================================"
    )
    parts.append("# AUTO-CATEGORIZATION RULES")
    parts.append(f"# Generated by hl rules-generate on {timestamp}")
    parts.append(f"# {len(rules)} rules covering {len(accounts)} accounts")
    parts.append("#")
    parts.append("# Accounts referenced in this file:")
    for acct in accounts:
        parts.append(f"#   {acct}")
    parts.append(
        "# ============================================================================"
    )
    parts.append("")

    if has_category:
        parts.append("# If the CSV has an explicit category, use it directly")
        parts.append("if %category .")
        parts.append("  account2 %category")
        parts.append("")

    current_category = None
    for match, acct, count in rules:
        top_category = ":".join(acct.split(":")[:2])
        if top_category != current_category:
            if current_category is not None:
                parts.append("")
            parts.append(f"# --- {top_category} ---")
            parts.append("")
            current_category = top_category

        escaped = _escape_for_hledger(match)
        parts.append(f"if {escaped}")
        parts.append(f"  account2 {acct}")
        parts.append("")

    return "\n".join(parts)


# ── CSV auto-detection and rules bootstrapping ────────────────────────

_DATE_FORMATS = [
    ("%m/%d/%Y", r"^\d{1,2}/\d{1,2}/\d{4}$"),
    ("%Y-%m-%d", r"^\d{4}-\d{2}-\d{2}$"),
    ("%m-%d-%Y", r"^\d{1,2}-\d{1,2}-\d{4}$"),
    ("%d/%m/%Y", r"^\d{1,2}/\d{1,2}/\d{4}$"),
    ("%Y/%m/%d", r"^\d{4}/\d{2}/\d{2}$"),
    ("%m/%d/%y", r"^\d{1,2}/\d{1,2}/\d{2}$"),
]

_AMOUNT_RE = re.compile(r"^[\$\u00a3\u20ac\u00a5\u20b9\u20a1-\u20cf]?-?[\d,]+\.?\d*$")

_DATE_ALIASES = [
    "date", "trans date", "trans_date", "transaction date",
    "transaction_date", "post date", "post_date", "posted",
    "posting date", "posting_date", "effective date",
]

_AMOUNT_ALIASES = [
    "amount", "amt", "debit", "credit", "withdrawal", "deposit",
    "withdrawals", "deposits", "amount-in", "amount-out",
    "transaction amount", "transaction_amount",
]


def _score_date_column(values: list[str]) -> tuple[float, str]:
    """Score how likely a column contains dates. Return (score, format)."""
    if not values:
        return 0.0, ""
    best_score = 0.0
    best_fmt = ""
    for fmt, pattern in _DATE_FORMATS:
        matches = 0
        for v in values:
            v = v.strip()
            if not v:
                continue
            if not re.match(pattern, v):
                continue
            try:
                datetime.datetime.strptime(v, fmt)
                matches += 1
            except ValueError:
                pass
        score = matches / max(len(values), 1)
        if score > best_score:
            best_score = score
            best_fmt = fmt
    return best_score, best_fmt


def _score_amount_column(values: list[str]) -> float:
    """Score how likely a column contains monetary amounts."""
    if not values:
        return 0.0
    matches = 0
    for v in values:
        v = v.strip().replace("(", "-").replace(")", "")
        if not v:
            continue
        if _AMOUNT_RE.match(v):
            matches += 1
    return matches / max(len(values), 1)


def _avg_string_length(values: list[str]) -> float:
    """Average length of non-empty stripped values."""
    lengths = [len(v.strip()) for v in values if v.strip()]
    return sum(lengths) / max(len(lengths), 1)


def _looks_like_header(row: list[str]) -> bool:
    """Heuristic: first row is a header if no cell looks numeric or date-like."""
    for cell in row:
        cell = cell.strip()
        if not cell:
            continue
        if _AMOUNT_RE.match(cell):
            return False
        for fmt, pattern in _DATE_FORMATS:
            if re.match(pattern, cell):
                try:
                    datetime.datetime.strptime(cell, fmt)
                    return False
                except ValueError:
                    pass
    return True


def _detect_column_by_name(
    headers: list[str], aliases: list[str],
) -> str:
    """Match a header name against known aliases (case-insensitive)."""
    lower_map = {h.lower().strip(): h for h in headers}
    for alias in aliases:
        if alias in lower_map:
            return lower_map[alias]
    return ""


def detect_csv_format(csv_path: str) -> dict:
    """Auto-detect column roles in a CSV file.

    Reads the first rows and uses header-name matching combined with
    content-based heuristics to identify date, amount, and description
    columns.

    Returns a dict with keys:
        ``date``          – column name/index for the date field
        ``amount``        – column name/index for the amount field
        ``description``   – column name/index for the description field
        ``skip``          – number of header rows to skip (0 or 1)
        ``date_format``   – strftime format string (e.g. ``%m/%d/%Y``)
        ``separator``     – field separator (always ``,`` for now)
        ``headers``       – list of all column names
    """
    rows: list[list[str]] = []
    with open(csv_path, newline="") as f:
        reader = csv.reader(f)
        for _ in range(6):
            try:
                rows.append(next(reader))
            except StopIteration:
                break

    if not rows:
        return {
            "date": "", "amount": "", "description": "",
            "skip": 0, "date_format": "", "separator": ",", "headers": [],
        }

    has_header = _looks_like_header(rows[0])
    if has_header:
        headers = [c.strip() for c in rows[0]]
        data_rows = rows[1:]
        skip = 1
    else:
        headers = [f"field{i + 1}" for i in range(len(rows[0]))]
        data_rows = rows
        skip = 0

    if not data_rows:
        return {
            "date": "", "amount": "", "description": "",
            "skip": skip, "date_format": "", "separator": ",",
            "headers": headers,
        }

    col_values: dict[str, list[str]] = {}
    for h in headers:
        col_values[h] = []
    for row in data_rows:
        for i, h in enumerate(headers):
            if i < len(row):
                col_values[h].append(row[i])

    # --- Name-based detection (high priority) ---
    date_col = _detect_column_by_name(headers, _DATE_ALIASES)
    amount_col = _detect_column_by_name(headers, _AMOUNT_ALIASES)

    from hl.hl_classify import DESCRIPTION_ALIASES, auto_detect_columns
    name_detected = auto_detect_columns(headers)
    desc_col = name_detected.get("description", "")

    # --- Content-based detection (fills gaps) ---
    best_date_score = 0.0
    best_date_fmt = "%m/%d/%Y"

    if date_col:
        _, best_date_fmt = _score_date_column(col_values.get(date_col, []))
        if not best_date_fmt:
            best_date_fmt = "%m/%d/%Y"
    else:
        for h in headers:
            score, fmt = _score_date_column(col_values[h])
            if score > best_date_score:
                best_date_score = score
                date_col = h
                best_date_fmt = fmt

    if not amount_col:
        best_amt_score = 0.0
        for h in headers:
            if h == date_col:
                continue
            score = _score_amount_column(col_values[h])
            if score > best_amt_score:
                best_amt_score = score
                amount_col = h

    if not desc_col:
        best_len = 0.0
        for h in headers:
            if h in (date_col, amount_col):
                continue
            avg = _avg_string_length(col_values[h])
            if avg > best_len:
                best_len = avg
                desc_col = h

    return {
        "date": date_col,
        "amount": amount_col,
        "description": desc_col,
        "skip": skip,
        "date_format": best_date_fmt,
        "separator": ",",
        "headers": headers,
    }


def generate_rules_file(
    csv_path: str,
    institution: str,
    output_path: str,
    ledger_account: str,
    currency: str = "$",
) -> str:
    """Auto-generate a minimal hledger ``.rules`` file for a CSV.

    Calls :func:`detect_csv_format` to discover column roles, then writes
    the rules file to *output_path* (using atomic write).

    Returns the path written.
    """
    fmt = detect_csv_format(csv_path)

    fields = []
    for h in fmt["headers"]:
        lower = h.lower().strip()
        if h == fmt["date"]:
            fields.append("date")
        elif h == fmt["amount"]:
            fields.append("amount")
        elif h == fmt["description"]:
            fields.append("description")
        else:
            name = re.sub(r"[^a-z0-9]+", "_", lower).strip("_")
            fields.append(name if name else f"_field{len(fields) + 1}")

    lines = [
        f"# {institution} — auto-generated rules",
        f"# Created from: {os.path.basename(csv_path)}",
        f"# {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    if fmt["skip"]:
        lines.append(f"skip {fmt['skip']}")
        lines.append("")
    lines.append(f"fields {', '.join(fields)}")
    if fmt["date_format"]:
        lines.append(f"date-format {fmt['date_format']}")
    lines.append(f"currency {currency}")
    lines.append(f"account1 {ledger_account}")
    lines.append("account2 expenses:uncategorized")
    lines.append("")

    content = "\n".join(lines)

    def _writer(f: io.TextIOBase) -> None:
        f.write(content)

    write_atomic(output_path, _writer)
    logger.info("Generated rules file: %s", output_path)
    return output_path


# ── CLI ───────────────────────────────────────────────────────────────


def _promote_embeddings(
    journal_file: str,
    existing_rules: list[tuple[str, str, int]],
    threshold: float,
) -> list[tuple[str, str, int]]:
    """Promote high-confidence embedding matches to LOW-tier rules.

    For each unique journal description not already matched by any
    existing rule, query the embeddings index for nearest neighbours.
    If the top neighbour's similarity meets ``threshold``, derive a
    minimal match substring and emit a new rule.

    Returns a list of new (match, account, count) tuples to append.
    Returns an empty list if hl_embed is unavailable or unusable.
    """
    try:
        from hl import hl_embed  # type: ignore
    except ImportError:
        logger.debug("hl_embed not available; skipping --promote")
        return []

    try:
        mappings = extract_mappings(journal_file)
    except SystemExit:
        return []

    descriptions = {desc for desc, _acct, _count in mappings if desc}
    existing_matches = [m for m, _a, _c in existing_rules]

    def _already_matched(desc: str) -> bool:
        for m in existing_matches:
            if m and m in desc:
                return True
        return False

    promoted: list[tuple[str, str, int]] = []
    seen_matches: set[tuple[str, str]] = set()
    for desc in descriptions:
        if _already_matched(desc):
            continue
        try:
            neighbours = hl_embed.nearest(desc, k=5)
        except (OSError, ValueError, RuntimeError) as exc:
            logger.debug("embed nearest failed for %r: %s", desc, exc)
            continue
        if not neighbours:
            continue
        filtered = [
            (d, a, s) for d, a, s in neighbours
            if a and s >= 0.65
        ]
        if not filtered:
            continue
        accts = collections.Counter(a for _d, a, _s in filtered)
        top_acct, _ = accts.most_common(1)[0]
        sims = [s for _d, a, s in filtered if a == top_acct]
        conf = sum(sims) / len(sims) if sims else 0.0
        if conf < threshold:
            continue
        match = find_minimal_match(desc)
        if not match:
            continue
        key = (match, top_acct)
        if key in seen_matches:
            continue
        seen_matches.add(key)
        promoted.append((match, top_acct, 1))

    return promoted


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_rules_gen",
        description="Generate hledger CSV rules from journal history.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Reads all transactions from the journal and produces if/account2
            rule blocks suitable for a hledger CSV rules file.  The generated
            rules can be piped to stdout or written to a file with -o.

            examples:
              hl rules-generate                              # generate to stdout
              hl rules-generate -o rules/generated.rules     # write to file
              hl rules-generate --min-count 3                # merchants seen 3+ times
              hl rules-generate --dry-run                    # preview without writing
              hl rules-generate -t rules/my.rules.template   # custom template
        """),
    )
    parser.add_argument(
        "-f", "--journal",
        help="path to hledger journal file",
    )
    parser.add_argument(
        "-t", "--template",
        help="rules template file (default: rules/prosperity-checking-x0697.rules.template)",
    )
    parser.add_argument(
        "-o", "--output",
        help="output file (default: stdout)",
    )
    parser.add_argument(
        "--csv",
        help="optional CSV file to check for a category column",
    )
    parser.add_argument(
        "--min-count",
        type=int,
        default=1,
        help="only generate rules for descriptions seen at least N times (default: 1)",
    )
    parser.add_argument(
        "--no-dedup",
        action="store_true",
        help="keep redundant rules (don't remove substrings covered by shorter matches)",
    )
    parser.add_argument(
        "--dry-run", "-n",
        action="store_true",
        help="show summary without writing output",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="enable debug logging",
    )
    parser.add_argument(
        "--promote",
        action="store_true",
        help=(
            "Promote high-confidence (>=0.85) embedding matches for "
            "unmatched descriptions to LOW-tier regex rules. Requires "
            "the optional hl_embed module."
        ),
    )
    parser.add_argument(
        "--promote-threshold",
        type=float,
        default=0.85,
        help="Minimum embedding confidence to promote (default: 0.85)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)

    try:
        journal = resolve_journal(args.journal)
        template = resolve_template(args.template)

        if args.verbose:
            print(f"Journal: {journal}", file=sys.stderr)
            print(f"Template: {template}", file=sys.stderr)

        header = parse_template_header(template)
        has_category = template_has_category_field(header)

        if args.csv and not has_category:
            try:
                with open(args.csv, "r") as f:
                    first_line = f.readline()
                    if "category" in first_line.lower():
                        has_category = True
                        if args.verbose:
                            print("Detected 'category' column in CSV", file=sys.stderr)
            except OSError:
                logger.debug("Failed to read CSV for category detection", exc_info=True)

        if args.verbose:
            print(f"Category field in template: {has_category}", file=sys.stderr)
            print(f"Min count: {args.min_count}", file=sys.stderr)
            print("Extracting mappings from journal...", file=sys.stderr)

        mappings = extract_mappings(journal)

        if args.verbose:
            print(
                f"Found {len(mappings)} unique (description, account) pairs",
                file=sys.stderr,
            )

        rules, warnings, match_to_descs = build_rules(mappings, min_count=args.min_count)

        if not args.no_dedup:
            before = len(rules)
            rules = dedup_rules(rules)
            if args.verbose:
                print(f"Dedup: {before} -> {len(rules)} rules", file=sys.stderr)

        rules = widen_store_number_patterns(rules, match_to_descs)

        before_gen = len(rules)
        rules = _generalize_trailing_numbers(rules, match_to_descs)
        rules = _generalize_account_refs(rules)
        rules = _suppress_check_rules(rules)
        rules = _suppress_generic_rules(rules)
        if args.verbose:
            print(
                f"Generalize/suppress: {before_gen} -> {len(rules)} rules",
                file=sys.stderr,
            )

        if args.verbose or args.dry_run:
            for w in warnings:
                print(f"  WARNING: {w}", file=sys.stderr)

        if args.promote:
            before_promote = len(rules)
            promoted = _promote_embeddings(
                journal, rules, float(args.promote_threshold),
            )
            if promoted:
                rules = list(rules) + promoted
                if args.verbose:
                    print(
                        f"Promoted {len(promoted)} embedding matches "
                        f"({before_promote} -> {len(rules)} rules)",
                        file=sys.stderr,
                    )
            elif args.verbose:
                print("No embedding matches met promotion threshold",
                      file=sys.stderr)

        output = format_rules_file(header, rules, has_category)

        if args.dry_run:
            accounts = collections.Counter(acct for _, acct, _ in rules)
            print("\n--- Dry Run Summary ---", file=sys.stderr)
            print(f"Total rules: {len(rules)}", file=sys.stderr)
            print(f"Unique accounts: {len(accounts)}", file=sys.stderr)
            print(f"Category override: {has_category}", file=sys.stderr)
            print(f"Warnings: {len(warnings)}", file=sys.stderr)
            print("\nRules per account:", file=sys.stderr)
            for acct, count in accounts.most_common():
                print(f"  {count:3d}  {acct}", file=sys.stderr)
            return 0

        if args.output:
            try:
                write_atomic(args.output, lambda f: f.write(output))
                print(f"Wrote {len(rules)} rules to {args.output}", file=sys.stderr)
            except OSError as exc:
                logger.error("Cannot write %s: %s", args.output, exc)
                print(f"Error: Cannot write {args.output}: {exc}", file=sys.stderr)
                return 1
        else:
            sys.stdout.write(output)

        logger.info(
            "Generated %d rules from %s -> %s",
            len(rules),
            journal,
            args.output or "stdout",
        )
        return 0
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
