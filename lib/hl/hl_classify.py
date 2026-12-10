"""hl_classify - AI-assisted CSV transaction categorization.

Reads a CSV file, auto-detects payee/description columns, matches transactions
against an hledger .rules file, and uses a local LLM (default: Ollama with
qwen2.5:3b) to suggest categories for unmatched rows. Outputs the CSV with
appended "Category" and "New Category" columns, plus a summary of statistics.
"""
from __future__ import annotations

from hl.hl_ai_engine import load_insights
from hl.hl_pipeline import Confidence, ImportRun, TransactionRecord
from hl.hl_rules_parser import (
    ParsedRulesFile,
    RuleBlock,
    parse_rules_file as _parse_rules_file_canonical,
)
import argparse
import csv
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from hl.hl_csv import setup_logging

__all__ = [
    'RuleBlock',
    'CsvTransaction',
    'classify_transactions',
    'parse_rules_file',
    'extract_accounts_from_rules',
    'detect_column',
    'match_rules',
    'auto_detect_columns',
    'categorize_with_llm',
    'query_llm_batch_with_confidence',
    'read_csv',
    'write_output_csv',
    'print_summary',
    'main',
]

logger = logging.getLogger(__name__)

_DEFAULT_OLLAMA_URL = 'http://localhost:11434'
_API_TYPE_OLLAMA = 'ollama'
_API_TYPE_OPENAI = 'openai'

# ---------------------------------------------------------------------------
# Terminal output helpers
# ---------------------------------------------------------------------------

_IS_TTY = sys.stderr.isatty() and not os.environ.get("NO_COLOR")
_TERM_WIDTH = shutil.get_terminal_size((80, 24)).columns

_DIM = '\033[2m' if _IS_TTY else ''
_BOLD = '\033[1m' if _IS_TTY else ''
_GREEN = '\033[32m' if _IS_TTY else ''
_YELLOW = '\033[33m' if _IS_TTY else ''
_RED = '\033[31m' if _IS_TTY else ''
_CYAN = '\033[36m' if _IS_TTY else ''
_MAGENTA = '\033[35m' if _IS_TTY else ''
_RESET = '\033[0m' if _IS_TTY else ''
_CLEAR_LINE = '\033[2K\r' if _IS_TTY else ''

_SPINNER_FRAMES = ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'] if _IS_TTY else ['.']
_CHECK = '✓' if _IS_TTY else 'ok'
_CROSS = '✗' if _IS_TTY else 'FAIL'
_WARN = '!' if _IS_TTY else '!'
_ARROW = '→' if _IS_TTY else '->'
_BULLET = '·' if _IS_TTY else '-'
_BAR_CHAR = '━' if _IS_TTY else '-'


def _log(msg: str, end: str = '\n'):
    sys.stderr.write(msg + end)
    sys.stderr.flush()


def _step_done(label: str, detail: str, elapsed: float):
    time_str = f'{_DIM}{elapsed:.1f}s{_RESET}' if elapsed >= 0.1 else ''
    spacer = f'  {time_str}' if time_str else ''
    _log(f'  {_GREEN}{_CHECK}{_RESET} {label}  {_DIM}{detail}{_RESET}{spacer}')


def _step_fail(label: str, detail: str):
    _log(f'  {_RED}{_CROSS}{_RESET} {label}  {detail}')


def _step_warn(label: str, detail: str):
    _log(f'  {_YELLOW}{_WARN}{_RESET} {label}  {_DIM}{detail}{_RESET}')


def _heading(text: str):
    _log(f'\n{_BOLD}{text}{_RESET}')


def _separator():
    width = min(_TERM_WIDTH, 72)
    _log(f'{_DIM}{_BAR_CHAR * width}{_RESET}')


class Spinner:
    def __init__(self, message: str, expected_seconds: float = 30.0):
        self._message = message
        self._expected = expected_seconds
        self._timeout = expected_seconds * 2
        self._stop_event = threading.Event()
        self._thread = None
        self._start_time = 0.0
        self._warned = False
        self._timed_out = False

    def __enter__(self):
        self._start_time = time.time()
        if _IS_TTY:
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()
        else:
            _log(f'  {self._message}...', end='')
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=1)
        if _IS_TTY:
            _log(_CLEAR_LINE, end='')
        else:
            _log('')
        return False

    @property
    def elapsed(self) -> float:
        return time.time() - self._start_time

    @property
    def timed_out(self) -> bool:
        return self._timed_out

    def _spin(self):
        frame = 0
        while not self._stop_event.is_set():
            elapsed = self.elapsed
            pct = min(elapsed / self._expected, 1.0) if self._expected > 0 else 0

            elapsed_str = f'{elapsed:.0f}s'
            bar_width = 20
            filled = int(pct * bar_width)
            bar = f'{_CYAN}{_BAR_CHAR * filled}{_RESET}{_DIM}{_BAR_CHAR * (bar_width - filled)}{_RESET}'

            spinner_char = _SPINNER_FRAMES[frame % len(_SPINNER_FRAMES)]

            status = ''
            if elapsed > self._timeout:
                self._timed_out = True
                status = f'  {_RED}exceeded timeout ({self._timeout:.0f}s){_RESET}'
                self._stop_event.set()
            elif elapsed > self._expected and not self._warned:
                self._warned = True
                status = f'  {_YELLOW}taking longer than expected{_RESET}'
            elif self._warned:
                status = f'  {_YELLOW}still working...{_RESET}'

            line = f'  {_CYAN}{spinner_char}{_RESET} {self._message}  {bar}  {_DIM}{elapsed_str}{_RESET}{status}'
            sys.stderr.write(f'{_CLEAR_LINE}{line}')
            sys.stderr.flush()

            frame += 1
            self._stop_event.wait(0.1)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

# RuleBlock imported from hl.hl_rules_parser


@dataclass
class CsvTransaction:
    row_number: int
    raw: OrderedDict
    description: str
    payee: str
    notes: str
    rule_category: str = ''
    llm_category: str = ''
    csv_category: str = ''
    category_source: str = ''
    is_new: bool = False

    @property
    def category(self) -> str:
        return self.csv_category or self.rule_category or self.llm_category or ''

    @property
    def match_text(self) -> str:
        parts = [self.description, self.payee, self.notes]
        return ' '.join(p for p in parts if p)


# ---------------------------------------------------------------------------
# Rules file parser
# ---------------------------------------------------------------------------

def parse_rules_file(filepath: str) -> tuple:
    """Parse an hledger rules file, returning (rules, default_account, source_account)."""
    try:
        parsed = _parse_rules_file_canonical(filepath)
    except OSError as exc:
        logger.error('Failed to read rules file %s: %s', filepath, exc)
        _step_fail('Rules', f'Cannot read {filepath}: {exc}')
        raise SystemExit(1)
    return parsed.rules, parsed.default_account, parsed.source_account


def extract_accounts_from_rules(rules: list, default_account: str) -> list:
    accounts = set()
    if default_account:
        accounts.add(default_account)
    for rule in rules:
        accounts.add(rule.account)
    return sorted(accounts)


def match_rules(text: str, rules: list) -> str:
    for rule in rules:
        if rule.matches(text):
            return rule.account
    return ''


# ---------------------------------------------------------------------------
# CSV column auto-detection
# ---------------------------------------------------------------------------

DESCRIPTION_ALIASES = [
    'description', 'desc', 'memo', 'narrative', 'details', 'transaction',
    'transaction description', 'transaction_description', 'product name',
    'product_name', 'item', 'item description',
]

PAYEE_ALIASES = [
    'payee', 'merchant', 'vendor', 'name', 'merchant name', 'merchant_name',
    'company', 'store', 'retailer',
]

NOTES_ALIASES = [
    'notes', 'note', 'comment', 'comments', 'reference', 'ref',
    'additional info', 'additional_info',
]

CATEGORY_ALIASES = [
    'category', 'type', 'transaction type', 'transaction_type',
    'classification', 'expense type', 'expense_type',
]


def detect_column(headers: list, aliases: list) -> str:
    header_lower = {h.lower().strip(): h for h in headers}
    for alias in aliases:
        if alias in header_lower:
            return header_lower[alias]
    return ''


def auto_detect_columns(headers: list) -> dict:
    desc_col = detect_column(headers, DESCRIPTION_ALIASES)
    payee_col = detect_column(headers, PAYEE_ALIASES)
    notes_col = detect_column(headers, NOTES_ALIASES)
    category_col = detect_column(headers, CATEGORY_ALIASES)
    return {
        'description': desc_col,
        'payee': payee_col,
        'notes': notes_col,
        'category': category_col,
    }


# ---------------------------------------------------------------------------
# LLM integration
# ---------------------------------------------------------------------------

def _llm_request(
    prompt: str,
    model: str,
    api_url: str,
    api_type: str,
    timeout: int,
    num_predict: int = 512,
    api_key: str = '',
) -> str:
    """Send a prompt to an LLM and return the response text.

    Supports both Ollama-native and OpenAI-compatible API formats.
    """
    headers = {'Content-Type': 'application/json'}
    if api_type == _API_TYPE_OPENAI:
        url = f'{api_url.rstrip("/")}/v1/chat/completions'
        payload = json.dumps({
            'model': model,
            'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0.1,
            'max_tokens': num_predict,
        }).encode('utf-8')
        if api_key:
            headers['Authorization'] = f'Bearer {api_key}'
    else:
        url = f'{api_url}/api/generate'
        payload = json.dumps({
            'model': model,
            'prompt': prompt,
            'stream': False,
            'options': {
                'temperature': 0.1,
                'num_predict': num_predict,
            },
        }).encode('utf-8')

    req = urllib.request.Request(url, data=payload, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode('utf-8'))

    if api_type == _API_TYPE_OPENAI:
        choices = body.get('choices', [])
        if choices:
            return choices[0].get('message', {}).get('content', '')
        return ''
    return body.get('response', '')


def check_ollama_connectivity(
    api_url: str, model: str, timeout: int,
    api_type: str = _API_TYPE_OLLAMA, api_key: str = '',
) -> tuple:
    try:
        if api_type == _API_TYPE_OPENAI:
            url = f'{api_url.rstrip("/")}/v1/models'
            headers = {}
            if api_key:
                headers['Authorization'] = f'Bearer {api_key}'
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=min(timeout, 10)) as resp:
                body = json.loads(resp.read().decode('utf-8'))
                models = [m.get('id', '') for m in body.get('data', [])]
                model_found = any(
                    model in m or m.startswith(model) for m in models
                )
                return True, model_found, models
        else:
            req = urllib.request.Request(f'{api_url}/api/tags')
            with urllib.request.urlopen(req, timeout=min(timeout, 10)) as resp:
                body = json.loads(resp.read().decode('utf-8'))
                models = [
                    m.get('name', '') for m in body.get('models', [])
                ]
                model_found = any(
                    model in m or m.startswith(model) for m in models
                )
                return True, model_found, models
    except (OSError, urllib.error.URLError, ValueError) as e:
        logger.warning('LLM connectivity check failed: %s', e)
        return False, False, []


def query_llm_batch(descriptions: list, accounts: list, model: str,
                    api_url: str, timeout: int,
                    api_type: str = _API_TYPE_OLLAMA,
                    api_key: str = '') -> tuple:
    if not descriptions:
        return [], 0.0

    account_list = '\n'.join(f'  - {a}' for a in accounts)
    insights = load_insights()
    insights_block = ''
    if insights:
        insights_block = f'\nAdditional context:\n{insights}\n\n'
    prompt = (
        "You are a financial transaction categorizer for a household budget. "
        "Given a list of transaction descriptions, assign each one to the most "
        "appropriate account from the list below. If none fit well, suggest a "
        "new account following the same naming convention (colon-separated, "
        "lowercase, e.g. expenses:food:grocery).\n\n"
        f"{insights_block}"
        f"Available accounts:\n{account_list}\n\n"
        "Transactions to categorize:\n"
    )
    for i, desc in enumerate(descriptions, 1):
        prompt += f"  {i}. {desc}\n"

    prompt += (
        "\nRespond with ONLY a JSON array of strings, one category per "
        "transaction, in the same order. No explanations, no markdown, "
        "just the JSON array. Example: [\"expenses:food:grocery\", "
        "\"expenses:shopping:online\"]"
    )

    num_predict = max(len(descriptions) * 60, 512)

    start = time.time()
    try:
        response_text = _llm_request(
            prompt, model, api_url, api_type, timeout,
            num_predict=num_predict, api_key=api_key,
        )
    except urllib.error.URLError:
        return [''] * len(descriptions), time.time() - start
    except (json.JSONDecodeError, ValueError, OSError, TypeError):
        return [''] * len(descriptions), time.time() - start

    elapsed = time.time() - start
    categories = parse_llm_response(response_text, len(descriptions))
    return categories, elapsed


def parse_llm_response(text: str, expected_count: int) -> list:
    text = text.strip()

    json_match = re.search(r'\[.*\]', text, re.DOTALL)
    if json_match:
        try:
            result = json.loads(json_match.group())
            if isinstance(result, list):
                result = [str(r).strip() for r in result]
                while len(result) < expected_count:
                    result.append('')
                return result[:expected_count]
        except json.JSONDecodeError:
            pass

    lines = [l.strip() for l in text.splitlines() if l.strip()]
    categories = []
    for line in lines:
        cleaned = re.sub(r'^\d+[\.\)]\s*', '', line)
        cleaned = cleaned.strip().strip('"').strip("'").strip(',')
        if cleaned.startswith('expenses:') or cleaned.startswith('income:') or \
           cleaned.startswith('assets:') or cleaned.startswith('transfers:'):
            categories.append(cleaned)

    while len(categories) < expected_count:
        categories.append('')
    return categories[:expected_count]


def categorize_with_llm(transactions: list, accounts: list, model: str,
                        api_url: str, batch_size: int, timeout: int,
                        verbose: bool,
                        api_type: str = _API_TYPE_OLLAMA,
                        api_key: str = '') -> tuple:
    uncategorized = [t for t in transactions if not t.rule_category]
    if not uncategorized:
        return 0, False

    total_batches = (len(uncategorized) + batch_size - 1) // batch_size
    categorized_count = 0
    batch_times = []
    had_timeout = False

    for batch_idx in range(0, len(uncategorized), batch_size):
        batch = uncategorized[batch_idx:batch_idx + batch_size]
        batch_num = batch_idx // batch_size + 1
        descriptions = [t.match_text for t in batch]

        expected_secs = batch_times[-1] * 1.5 if batch_times else 30.0
        label = f'Batch {batch_num}/{total_batches}  ({len(batch)} transactions)'

        with Spinner(label, expected_seconds=expected_secs) as sp:
            categories, req_elapsed = query_llm_batch(
                descriptions, accounts, model, api_url, timeout,
                api_type=api_type, api_key=api_key,
            )
            if sp.timed_out:
                had_timeout = True

        batch_times.append(req_elapsed)

        batch_ok = sum(1 for c in categories if c)
        batch_empty = len(categories) - batch_ok
        detail = f'{batch_ok} categorized'
        if batch_empty:
            detail += f', {batch_empty} unresolved'

        if had_timeout:
            _step_fail(f'Batch {batch_num}/{total_batches}', f'{_RED}timed out after {req_elapsed:.1f}s{_RESET}')
            _log(f'\n{_RED}{_BOLD}  Aborting:{_RESET} LLM is not responding within the expected time.')
            _log(f'  {_DIM}The model "{model}" may be too large, or Ollama may be overloaded.{_RESET}')
            _log(f'  {_DIM}Try: --model qwen2.5:3b  or  --timeout {timeout * 2}  or  --no-llm{_RESET}')
            for txn, cat in zip(batch, categories):
                if cat:
                    txn.llm_category = cat
                    txn.is_new = cat not in set(accounts)
                    categorized_count += 1
            return categorized_count, True
        elif req_elapsed > expected_secs:
            _step_warn(f'Batch {batch_num}/{total_batches}',
                       f'{detail}  {_YELLOW}slow ({req_elapsed:.1f}s){_RESET}')
        else:
            _step_done(f'Batch {batch_num}/{total_batches}', detail, req_elapsed)

        if verbose and categories:
            for txn_item, cat in zip(batch, categories):
                if cat:
                    desc_preview = txn_item.match_text[:40]
                    _log(f'      {_DIM}{desc_preview} {_ARROW} {cat}{_RESET}')

        for txn, cat in zip(batch, categories):
            if cat:
                txn.llm_category = cat
                txn.is_new = cat not in set(accounts)
                categorized_count += 1

    return categorized_count, False


# ---------------------------------------------------------------------------
# Pipeline-aware classification (Stage 3)
# ---------------------------------------------------------------------------

def query_llm_batch_with_confidence(
    descriptions: list[str],
    accounts: list[str],
    model: str,
    api_url: str,
    timeout: int,
    api_type: str = _API_TYPE_OLLAMA,
    api_key: str = '',
) -> tuple[list[dict], float]:
    """Like query_llm_batch but requests confidence scores from the LLM.

    Returns a list of dicts ``{"account": str, "confidence": float}`` and the
    elapsed request time.
    """
    if not descriptions:
        return [], 0.0

    account_list = '\n'.join(f'  - {a}' for a in accounts)
    insights = load_insights()
    insights_block = ''
    if insights:
        insights_block = f'\nAdditional context:\n{insights}\n\n'

    prompt = (
        "You are a financial transaction categorizer for a household budget. "
        "Given a list of transaction descriptions, assign each one to the most "
        "appropriate account from the list below. If none fit well, suggest a "
        "new account following the same naming convention (colon-separated, "
        "lowercase, e.g. expenses:food:grocery).\n\n"
        f"{insights_block}"
        f"Available accounts:\n{account_list}\n\n"
        "Transactions to categorize:\n"
    )
    for i, desc in enumerate(descriptions, 1):
        prompt += f"  {i}. {desc}\n"

    prompt += (
        "\nRespond with ONLY a JSON array of objects, one per transaction, "
        "in the same order. Each object must have \"account\" (string) and "
        "\"confidence\" (number 0.0-1.0). No explanations, no markdown. "
        "Example: [{\"account\": \"expenses:food:grocery\", \"confidence\": 0.95}]"
    )

    num_predict = max(len(descriptions) * 80, 512)

    empty = [{'account': '', 'confidence': 0.0}] * len(descriptions)
    start = time.time()
    try:
        response_text = _llm_request(
            prompt, model, api_url, api_type, timeout,
            num_predict=num_predict, api_key=api_key,
        )
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError,
            TypeError):
        return empty, time.time() - start

    elapsed = time.time() - start
    results = _parse_llm_confidence_response(response_text, len(descriptions))
    return results, elapsed


def _parse_llm_confidence_response(
    text: str,
    expected_count: int,
) -> list[dict]:
    """Parse LLM response expecting ``[{"account": ..., "confidence": ...}]``."""
    text = text.strip()
    empty = {'account': '', 'confidence': 0.0}

    json_match = re.search(r'\[.*\]', text, re.DOTALL)
    if json_match:
        try:
            result = json.loads(json_match.group())
            if isinstance(result, list):
                parsed = []
                for item in result:
                    if isinstance(item, dict):
                        acct = str(item.get('account', '')).strip()
                        try:
                            conf = float(item.get('confidence', 0.0))
                        except (ValueError, TypeError):
                            conf = 0.0
                        conf = max(0.0, min(1.0, conf))
                        parsed.append({'account': acct, 'confidence': conf})
                    elif isinstance(item, str):
                        parsed.append({'account': item.strip(),
                                       'confidence': 0.5})
                    else:
                        parsed.append(dict(empty))
                while len(parsed) < expected_count:
                    parsed.append(dict(empty))
                return parsed[:expected_count]
        except json.JSONDecodeError:
            pass

    categories = parse_llm_response(text, expected_count)
    return [{'account': c, 'confidence': 0.5 if c else 0.0}
            for c in categories]


def _build_history_index(
    journal_path: str,
) -> dict[str, str]:
    """Build a mapping from minimal-match pattern to historical account.

    Uses ``hl_rules_gen.extract_mappings`` (runs hledger register) and
    ``hl_rules_gen.find_minimal_match`` to derive a lookup table.

    Returns ``{pattern_lower: account}`` preferring the most frequent mapping
    for each pattern.
    """
    try:
        from hl.hl_rules_gen import extract_mappings, find_minimal_match
    except ImportError:
        logger.debug('hl_rules_gen not available, skipping history matching')
        return {}

    try:
        mappings = extract_mappings(journal_path)
    except SystemExit:
        logger.warning('extract_mappings failed, skipping history matching')
        return {}

    pattern_counts: dict[str, Counter] = {}
    for desc, acct, count in mappings:
        pat = find_minimal_match(desc)
        if not pat:
            continue
        key = pat.lower()
        if key not in pattern_counts:
            pattern_counts[key] = Counter()
        pattern_counts[key][acct] += count

    index: dict[str, str] = {}
    for key, counter in pattern_counts.items():
        best_acct, _count = counter.most_common(1)[0]
        index[key] = best_acct

    return index


def classify_transactions(
    run: ImportRun,
    parsed_rules: ParsedRulesFile,
    *,
    llm_enabled: bool = False,
    llm_model: str = '',
    llm_api_url: str = _DEFAULT_OLLAMA_URL,
    llm_batch_size: int = 15,
    llm_timeout: int = 120,
    llm_api_type: str = _API_TYPE_OLLAMA,
    llm_api_key: str = '',
    journal_path: str = '',
) -> ImportRun:
    """Classify all transactions in the run.  Mutates run in place.

    Classification cascade:
    1. Rules file matching (using hl_rules_parser)
    2. Journal history matching (using hl_rules_gen patterns)
    3. LLM classification (if enabled, for still-unmatched transactions)
    """
    rules = parsed_rules.rules
    default_account = parsed_rules.default_account

    # -- Pass 0: CSV category column (pre-populated) --------------------------

    for txn in run.transactions:
        if txn.category_source == 'csv' and txn.account:
            if txn.confidence == Confidence.UNMATCHED:
                txn.confidence = Confidence.RULE_FUZZY
                txn.confidence_score = 0.60

    # -- Pass 1: Rules matching -----------------------------------------------

    for txn in run.transactions:
        if txn.category_source == 'csv' and txn.account:
            continue
        text = txn.raw_description or txn.description
        for rule in rules:
            if rule.matches(text):
                txn.account = rule.account
                txn.matched_rule = rule.patterns[0] if rule.patterns else ''
                txn.category_source = 'rule'
                tier = (rule.confidence_tier or '').upper()
                if tier == 'HIGH':
                    txn.confidence = Confidence.RULE_EXACT
                    txn.confidence_score = 0.95
                else:
                    txn.confidence = Confidence.RULE_FUZZY
                    txn.confidence_score = 0.80
                break

    # -- Pass 2: History matching (for unmatched only) ------------------------

    if journal_path:
        unmatched = [t for t in run.transactions
                     if t.confidence == Confidence.UNMATCHED]
        if unmatched:
            try:
                from hl.hl_rules_gen import find_minimal_match
            except ImportError:
                find_minimal_match = None

            if find_minimal_match is not None:
                history = _build_history_index(journal_path)
                if history:
                    for txn in unmatched:
                        text = txn.raw_description or txn.description
                        pat = find_minimal_match(text)
                        if pat:
                            key = pat.lower()
                            acct = history.get(key, '')
                            if acct:
                                txn.account = acct
                                txn.confidence = Confidence.HISTORY
                                txn.confidence_score = 0.70
                                txn.matched_rule = f'history:{pat}'
                                txn.category_source = 'history'

    # -- Pass 3: LLM classification (for still-unmatched) ---------------------

    if llm_enabled:
        still_unmatched = [t for t in run.transactions
                          if t.confidence == Confidence.UNMATCHED]
        if still_unmatched:
            known_accounts = extract_accounts_from_rules(rules, default_account)

            for batch_start in range(0, len(still_unmatched), llm_batch_size):
                batch = still_unmatched[batch_start:batch_start + llm_batch_size]
                descriptions = [
                    t.raw_description or t.description for t in batch
                ]
                results, _elapsed = query_llm_batch_with_confidence(
                    descriptions, known_accounts,
                    llm_model, llm_api_url, llm_timeout,
                    api_type=llm_api_type, api_key=llm_api_key,
                )
                for txn, result in zip(batch, results):
                    acct = result.get('account', '')
                    conf = result.get('confidence', 0.0)
                    if acct:
                        txn.account = acct
                        txn.confidence_score = conf
                        txn.category_source = 'llm'
                        if conf >= 0.85:
                            txn.confidence = Confidence.LLM_HIGH
                        else:
                            txn.confidence = Confidence.LLM_LOW
                        txn.matched_rule = f'llm:{llm_model}'

    # -- Fallback: mark remaining as unmatched --------------------------------

    for txn in run.transactions:
        if txn.confidence == Confidence.UNMATCHED and not txn.account:
            txn.account = default_account or 'expenses:uncategorized'
            txn.confidence_score = 0.0

    if 'classify' not in run.stages_completed:
        run.stages_completed.append('classify')

    return run


# ---------------------------------------------------------------------------
# CSV reading and output
# ---------------------------------------------------------------------------

def read_csv(filepath: str, desc_col: str, payee_col: str, notes_col: str,
             desc_override: str, payee_override: str, notes_override: str,
             category_col: str = '') -> tuple:
    rows = []
    try:
        with open(filepath, 'r', newline='', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames or []

            final_desc = desc_override or desc_col
            final_payee = payee_override or payee_col
            final_notes = notes_override or notes_col

            for i, row in enumerate(reader, 2):
                ordered = OrderedDict(row)
                desc = row.get(final_desc, '').strip() if final_desc else ''
                payee = row.get(final_payee, '').strip() if final_payee else ''
                notes = row.get(final_notes, '').strip() if final_notes else ''

                csv_cat = ''
                cat_source = ''
                if category_col:
                    csv_cat = row.get(category_col, '').strip()
                    if csv_cat:
                        cat_source = 'csv'

                rows.append(CsvTransaction(
                    row_number=i, raw=ordered,
                    description=desc, payee=payee, notes=notes,
                    csv_category=csv_cat,
                    category_source=cat_source,
                ))
    except OSError as exc:
        logger.error('Failed to read CSV %s: %s', filepath, exc)
        _step_fail('CSV', f'Cannot read {filepath}: {exc}')
        raise SystemExit(1)

    return rows, headers


def write_output_csv(transactions: list, headers: list, output):
    out_headers = list(headers) + ['Category', 'New Category']
    writer = csv.DictWriter(output, fieldnames=out_headers, quoting=csv.QUOTE_ALL)
    writer.writeheader()
    for txn in transactions:
        row = OrderedDict(txn.raw)
        row['Category'] = txn.category
        row['New Category'] = 'yes' if txn.is_new else ''
        writer.writerow(row)


# ---------------------------------------------------------------------------
# Rules file selection
# ---------------------------------------------------------------------------

def find_rules_files(search_dir: str) -> list:
    found = []
    if os.path.isdir(search_dir):
        for f in sorted(os.listdir(search_dir)):
            if f.endswith('.rules') and not f.endswith('.bak'):
                found.append(os.path.join(search_dir, f))
    return found


def prompt_rules_selection(rules_files: list) -> str:
    if not rules_files:
        _step_fail('Rules', 'No .rules files found in rules/ directory.')
        raise SystemExit(1)

    if len(rules_files) == 1:
        return rules_files[0]

    _log(f'\n  {_BOLD}Select a rules file:{_RESET}')
    for i, path in enumerate(rules_files, 1):
        name = os.path.basename(path)
        _log(f'    {_CYAN}{i}{_RESET}  {name}')
    _log('')

    while True:
        try:
            choice = input(f'  Choice [1-{len(rules_files)}]: ').strip()
            idx = int(choice) - 1
            if 0 <= idx < len(rules_files):
                return rules_files[idx]
        except (ValueError, EOFError, KeyboardInterrupt):
            _log('')
            print("Aborted.", file=sys.stderr)
            raise SystemExit(1)
        _log(f'  {_DIM}Enter a number between 1 and {len(rules_files)}.{_RESET}')


# ---------------------------------------------------------------------------
# Summary statistics
# ---------------------------------------------------------------------------

def print_summary(transactions: list, rules: list, default_account: str,
                  elapsed: float, llm_used: bool, model: str,
                  had_llm_timeout: bool, show_uncategorized: bool = False):
    total = len(transactions)
    rule_matched = [t for t in transactions if t.rule_category]
    llm_matched = [t for t in transactions if t.llm_category]
    unmatched = [t for t in transactions if not t.category]
    new_cats = [t for t in transactions if t.is_new]

    rule_counts = Counter(t.rule_category for t in rule_matched)
    llm_counts = Counter(t.llm_category for t in llm_matched)
    new_cat_counts = Counter(t.llm_category for t in new_cats)

    _heading('Summary')
    _separator()

    pct_rule = (len(rule_matched) / total * 100) if total else 0
    _log(f'  Total rows          {_BOLD}{total}{_RESET}')
    _log(f'  Rule-file matches   {_GREEN}{len(rule_matched)}{_RESET}  {_DIM}({pct_rule:.0f}%){_RESET}')

    if llm_used:
        pct_llm = (len(llm_matched) / total * 100) if total else 0
        color = _YELLOW if had_llm_timeout else _CYAN
        suffix = f'  {_YELLOW}(partial — timed out){_RESET}' if had_llm_timeout else ''
        _log(f'  LLM suggestions     {color}{len(llm_matched)}{_RESET}  {_DIM}({pct_llm:.0f}%){_RESET}{suffix}')

    if unmatched:
        pct_un = (len(unmatched) / total * 100) if total else 0
        _log(f'  Uncategorized       {_RED}{len(unmatched)}{_RESET}  {_DIM}({pct_un:.0f}%){_RESET}')

    if new_cats:
        _log(f'  New categories      {_MAGENTA}{len(set(new_cat_counts.keys()))}{_RESET}')

    coverage = total - len(unmatched)
    pct_cov = (coverage / total * 100) if total else 0
    bar_width = 30
    filled = int(pct_cov / 100 * bar_width)
    bar = f'{_GREEN}{"█" * filled}{_RESET}{_DIM}{"░" * (bar_width - filled)}{_RESET}' if _IS_TTY else \
          f'[{"#" * filled}{"." * (bar_width - filled)}]'
    _log(f'\n  Coverage  {bar}  {_BOLD}{pct_cov:.0f}%{_RESET}')

    if rule_counts:
        _log(f'\n  {_BOLD}Rule-matched categories{_RESET}')
        max_cat_len = max(len(c) for c in rule_counts)
        for cat, count in sorted(rule_counts.items(), key=lambda x: -x[1]):
            padding = ' ' * (max_cat_len - len(cat) + 2)
            _log(f'    {_DIM}{_BULLET}{_RESET} {cat}{padding}{_BOLD}{count}{_RESET}')

    if llm_counts:
        _log(f'\n  {_BOLD}LLM-suggested categories{_RESET}  {_DIM}({model}){_RESET}')
        llm_by_cat = {}
        for t in llm_matched:
            llm_by_cat.setdefault(t.llm_category, []).append(t)
        max_cat_len = max(len(c) for c in llm_counts)
        for cat, count in sorted(llm_counts.items(), key=lambda x: -x[1]):
            padding = ' ' * (max_cat_len - len(cat) + 2)
            marker = f'  {_MAGENTA}NEW{_RESET}' if cat in set(new_cat_counts.keys()) else ''
            _log(f'    {_DIM}{_BULLET}{_RESET} {cat}{padding}{_BOLD}{count}{_RESET}{marker}')
            for t in llm_by_cat.get(cat, []):
                desc_preview = t.match_text[:60]
                _log(f'        {_DIM}{desc_preview}{_RESET}')

    if new_cat_counts:
        _log(f'\n  {_BOLD}Suggested new categories{_RESET}')
        for cat, count in sorted(new_cat_counts.items(), key=lambda x: -x[1]):
            _log(f'    {_MAGENTA}{cat}{_RESET}  {_DIM}({count} {"transaction" if count == 1 else "transactions"}){_RESET}')

    if show_uncategorized and unmatched:
        _log(f'\n  {_BOLD}Uncategorized transactions ({len(unmatched)}){_RESET}')
        max_row_len = max(len(str(t.row_number)) for t in unmatched)
        for t in unmatched:
            row_num = str(t.row_number).rjust(max_row_len)
            desc_preview = t.match_text[:70]
            _log(f'    {_DIM}row {row_num}{_RESET}  {desc_preview}')

    _separator()
    _log(f'  {_DIM}Completed in {elapsed:.2f}s{_RESET}')
    _log('')


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def resolve_rules_dir() -> str:
    candidates = ['rules', 'rules/', './rules']
    for c in candidates:
        if os.path.isdir(c):
            return c
    return 'rules'


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl classify',
        description='AI-assisted CSV transaction categorization using hledger rules.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""examples:
  hl classify -c export.csv                            # auto-detect columns, prompt for rules
  hl classify -c export.csv -r rules/prosperity-checking-x0697.rules  # use specific rules file
  hl classify -c export.csv -o categorized.csv         # write to file instead of stdout
  hl classify -c export.csv --no-llm                   # rules matching only, skip AI
  hl classify -c export.csv --model qwen3:8b           # use a different LLM model
  hl classify -c export.csv --desc-col "Memo"          # override description column name
  hl classify -c export.csv --batch-size 5 -v          # smaller LLM batches, verbose
  hl classify -c export.csv --no-llm -u                # rules only, list uncategorized
  hl classify -c export.csv -f main.journal            # import into specific journal""",
    )
    parser.add_argument('-c', '--csv', required=True,
                        help='CSV file to categorize')
    parser.add_argument('-f', '--file',
                        help='Journal/ledger file for import destination')
    parser.add_argument('-r', '--rules', help='Path to hledger .rules file')
    parser.add_argument('-o', '--output', help='Output file (default: stdout)')
    parser.add_argument('--desc-col', help='Override: description column name')
    parser.add_argument('--payee-col', help='Override: payee column name')
    parser.add_argument('--notes-col', help='Override: notes column name')
    parser.add_argument('--model', default='qwen2.5:3b',
                        help='LLM model name (default: qwen2.5:3b)')
    parser.add_argument('--api-url', default=_DEFAULT_OLLAMA_URL,
                        help='LLM API URL (default: http://localhost:11434)')
    parser.add_argument('--api-type', choices=['ollama', 'openai'],
                        default='ollama',
                        help='API type: ollama (native) or openai '
                             '(OpenAI-compatible, e.g. vLLM, LiteLLM)')
    parser.add_argument('--api-key',
                        default=os.environ.get('OPENAI_API_KEY', ''),
                        help='API key for OpenAI-compatible endpoints '
                             '(default: $OPENAI_API_KEY)')
    parser.add_argument('--batch-size', type=int, default=20,
                        help='Transactions per LLM request (default: 20)')
    parser.add_argument('--timeout', type=int, default=120,
                        help='LLM request timeout in seconds (default: 120)')
    parser.add_argument('--no-llm', action='store_true',
                        help='Skip LLM categorization, rules matching only')
    parser.add_argument('--dry-run', action='store_true',
                        help='Preview column detection and rule counts without output')
    parser.add_argument('--show-uncategorized', '-u', action='store_true',
                        help='Print uncategorized transactions at the end of the summary')
    parser.add_argument('--verbose', '-v', action='store_true',
                        help='Show detailed progress to stderr')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    setup_logging(__name__, verbose=args.verbose)

    if not os.path.isfile(args.csv):
        _step_fail('Input', f'CSV file not found: {args.csv}')
        return 1

    overall_start = time.time()

    csv_basename = os.path.basename(args.csv)
    _heading(f'Categorizing {csv_basename}')

    # -- Rules file -----------------------------------------------------------

    _log(f'\n  {_BOLD}Loading rules{_RESET}')

    rules_path = args.rules
    if not rules_path:
        rules_dir = resolve_rules_dir()
        rules_files = find_rules_files(rules_dir)
        if not rules_files:
            _step_fail('Rules', 'No .rules files found. Use -r to specify one.')
            return 1
        rules_path = prompt_rules_selection(rules_files)

    if not os.path.isfile(rules_path):
        _step_fail('Rules', f'File not found: {rules_path}')
        return 1

    t0 = time.time()
    rules, default_account, source_account = parse_rules_file(rules_path)
    known_accounts = extract_accounts_from_rules(rules, default_account)
    rules_elapsed = time.time() - t0

    rules_name = os.path.basename(rules_path)
    _step_done('Rules file', f'{rules_name}  {_DIM}({len(rules)} rules, {len(known_accounts)} accounts){_RESET}', rules_elapsed)

    # -- CSV reading ----------------------------------------------------------

    _log(f'\n  {_BOLD}Reading CSV{_RESET}')

    t0 = time.time()
    try:
        with open(args.csv, 'r', newline='', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames or []
    except OSError as exc:
        logger.error('Failed to read CSV %s: %s', args.csv, exc)
        _step_fail('CSV', f'Cannot read {args.csv}: {exc}')
        return 1

    detected = auto_detect_columns(headers)
    csv_elapsed_headers = time.time() - t0

    desc_final = args.desc_col or detected['description']
    payee_final = args.payee_col or detected['payee']
    notes_final = args.notes_col or detected['notes']
    category_final = detected.get('category', '')

    col_summary_parts = []
    if desc_final:
        source = 'override' if args.desc_col else 'auto'
        col_summary_parts.append(f'description={_CYAN}{desc_final}{_RESET} {_DIM}({source}){_RESET}')
    if payee_final:
        source = 'override' if args.payee_col else 'auto'
        col_summary_parts.append(f'payee={_CYAN}{payee_final}{_RESET} {_DIM}({source}){_RESET}')
    if notes_final:
        source = 'override' if args.notes_col else 'auto'
        col_summary_parts.append(f'notes={_CYAN}{notes_final}{_RESET} {_DIM}({source}){_RESET}')
    if category_final:
        col_summary_parts.append(f'category={_CYAN}{category_final}{_RESET} {_DIM}(auto){_RESET}')

    if not desc_final and not payee_final:
        _step_warn('Columns', f'No description or payee column detected in: {", ".join(headers)}')
        _log(f'    {_DIM}Use --desc-col or --payee-col to specify manually.{_RESET}')
    else:
        _step_done('Columns', ', '.join(col_summary_parts), csv_elapsed_headers)

    t0 = time.time()
    transactions, csv_headers = read_csv(
        args.csv,
        detected['description'], detected['payee'], detected['notes'],
        args.desc_col or '', args.payee_col or '', args.notes_col or '',
        category_col=category_final,
    )
    csv_elapsed_rows = time.time() - t0

    if not transactions:
        _step_fail('CSV', 'No data rows found.')
        return 1

    _step_done('Rows loaded', str(len(transactions)), csv_elapsed_rows)

    # -- Rule matching --------------------------------------------------------

    _log(f'\n  {_BOLD}Matching rules{_RESET}')

    csv_cat_count = sum(1 for t in transactions if t.csv_category)
    if csv_cat_count:
        _step_done('CSV categories',
                   f'{csv_cat_count} of {len(transactions)} '
                   'transactions have bank-provided categories',
                   csv_elapsed_rows)

    t0 = time.time()
    for txn in transactions:
        matched = match_rules(txn.match_text, rules)
        if matched:
            txn.rule_category = matched
            if not txn.category_source:
                txn.category_source = 'rule'
    rule_elapsed = time.time() - t0

    rule_matched_count = sum(1 for t in transactions if t.rule_category)
    unmatched_count = len(transactions) - rule_matched_count

    if rule_matched_count == len(transactions):
        _step_done('Rules', f'All {rule_matched_count} transactions matched', rule_elapsed)
    elif rule_matched_count > 0:
        _step_done('Rules', f'{rule_matched_count} matched, {unmatched_count} remaining', rule_elapsed)
    else:
        _step_warn('Rules', f'No matches — all {len(transactions)} transactions unmatched')

    if args.verbose and rule_matched_count > 0:
        rule_counts_preview = Counter(t.rule_category for t in transactions if t.rule_category)
        for cat, count in sorted(rule_counts_preview.items(), key=lambda x: -x[1])[:5]:
            _log(f'      {_DIM}{_BULLET} {cat}: {count}{_RESET}')
        if len(rule_counts_preview) > 5:
            _log(f'      {_DIM}...and {len(rule_counts_preview) - 5} more categories{_RESET}')

    # -- LLM categorization ---------------------------------------------------

    llm_used = False
    had_llm_timeout = False

    if not args.no_llm and unmatched_count > 0:
        _log(f'\n  {_BOLD}LLM categorization{_RESET}  {_DIM}{args.model} via {args.api_url}{_RESET}')

        t0 = time.time()
        api_label = 'LLM server' if args.api_type == 'openai' else 'Ollama'
        with Spinner(f'Connecting to {api_label}', expected_seconds=5.0) as sp:
            reachable, model_found, available_models = check_ollama_connectivity(
                args.api_url, args.model, args.timeout,
                api_type=args.api_type, api_key=args.api_key,
            )
        connect_elapsed = time.time() - t0

        if not reachable:
            _step_fail('Connection', f'Cannot reach {api_label} at {args.api_url}')
            if args.api_type != 'openai':
                _log(f'    {_DIM}Is Ollama running?  Try: ollama serve{_RESET}')
            _log(f'    {_DIM}Falling back to rules-only mode.{_RESET}')
        elif not model_found:
            _step_fail('Model', f'"{args.model}" not found on server')
            if available_models:
                _log(f'    {_DIM}Available: {", ".join(available_models[:8])}{_RESET}')
            if args.api_type != 'openai':
                _log(f'    {_DIM}Try: ollama pull {args.model}{_RESET}')
            _log(f'    {_DIM}Falling back to rules-only mode.{_RESET}')
        else:
            _step_done('Connected', f'model {_CYAN}{args.model}{_RESET} ready', connect_elapsed)
            llm_used = True

            total_batches = (unmatched_count + args.batch_size - 1) // args.batch_size
            _log(f'    {_DIM}Processing {unmatched_count} transactions in {total_batches} '
                 f'{"batch" if total_batches == 1 else "batches"}{_RESET}')
            _log('')

            llm_count, had_llm_timeout = categorize_with_llm(
                transactions, known_accounts, args.model,
                args.api_url, args.batch_size, args.timeout, args.verbose,
                api_type=args.api_type, api_key=args.api_key,
            )

            for txn in transactions:
                if txn.llm_category and txn.llm_category not in set(known_accounts):
                    txn.is_new = True
    elif args.no_llm:
        _log(f'\n  {_DIM}LLM categorization skipped (--no-llm){_RESET}')
    elif unmatched_count == 0:
        _log(f'\n  {_DIM}LLM categorization skipped — all rows matched by rules{_RESET}')

    # -- Output ---------------------------------------------------------------

    _log(f'\n  {_BOLD}Writing output{_RESET}')

    if args.dry_run:
        _step_warn('Dry run', 'No output written')
    else:
        t0 = time.time()
        if args.output:
            target_dir = os.path.dirname(os.path.abspath(args.output))
            try:
                tmp = tempfile.NamedTemporaryFile(
                    mode='w', dir=target_dir, delete=False,
                    suffix='.tmp', newline='')
                try:
                    write_output_csv(transactions, csv_headers, tmp)
                    tmp.close()
                    os.rename(tmp.name, args.output)
                except BaseException:
                    tmp.close()
                    try:
                        os.unlink(tmp.name)
                    except OSError:
                        logger.debug("Failed to remove temp file %s", tmp.name, exc_info=True)
                    raise
            except OSError as exc:
                logger.error('Failed to write output %s: %s', args.output, exc)
                _step_fail('Output', f'Cannot write {args.output}: {exc}')
                return 1
            out_elapsed = time.time() - t0
            _step_done('Wrote', f'{args.output}  {_DIM}({len(transactions)} rows){_RESET}', out_elapsed)
        elif sys.stdin.isatty() and sys.stdout.isatty():
            import curses
            from hl.hl_classify_ui import ClassifyUI, _QuitException
            ui = ClassifyUI(
                transactions=transactions,
                csv_headers=csv_headers,
                known_accounts=known_accounts,
                rules=rules,
                rules_path=rules_path,
                default_account=default_account,
                source_account=source_account,
                args=args,
            )
            try:
                curses.wrapper(ui.run)
            except _QuitException:
                pass
            out_elapsed = time.time() - t0
            _step_done('TUI', f'session ended  {_DIM}({len(transactions)} rows){_RESET}', out_elapsed)
        else:
            write_output_csv(transactions, csv_headers, sys.stdout)
            out_elapsed = time.time() - t0
            _step_done('Output', f'stdout  {_DIM}({len(transactions)} rows){_RESET}', out_elapsed)

    # -- Summary --------------------------------------------------------------

    elapsed = time.time() - overall_start
    print_summary(transactions, rules, default_account, elapsed, llm_used,
                  args.model, had_llm_timeout, args.show_uncategorized)

    return 0


if __name__ == '__main__':
    sys.exit(main())
