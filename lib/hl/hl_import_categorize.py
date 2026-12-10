"""hl_import_categorize — categorization cascade for bank imports.

Implements the smart categorization cascade:

1. CSV category column (bank-provided)
2. Rules file pattern matching
3. Journal history matching
4. LLM classification
5. Fallback to ``expenses:uncategorized``

Works with both ``CsvTransaction`` (standalone ``hl classify``) and
``TransactionRecord`` (``hl import`` pipeline) via a protocol-based
adapter approach.

Usage as library::

    from hl.hl_import_categorize import categorize_cascade, CascadeConfig

    config = CascadeConfig(rules=parsed_rules.rules)
    categorize_cascade(transactions, config)
"""
from __future__ import annotations

import dataclasses
import logging
import os
from typing import Any, Protocol, runtime_checkable

__all__ = [
    "CascadeConfig",
    "CascadeResult",
    "categorize_cascade",
    "categorize_single",
    "load_category_aliases",
    "SOURCE_LABELS",
]

logger = logging.getLogger(__name__)


# ── Tier priority for cascade ordering ───────────────────────

_TIER_PRIORITY: dict[str, int] = {'HIGH': 0, 'MEDIUM': 1, 'LOW': 2}


def _tier_sorted_rules(rules: list[Any]) -> list[Any]:
    """Return rules ordered by confidence tier (HIGH → MEDIUM → LOW).

    Rules without a recognised tier are placed last but otherwise keep
    their original relative order (stable sort).
    """
    def _key(rule: Any) -> int:
        tier = (getattr(rule, 'confidence_tier', '') or '').upper()
        return _TIER_PRIORITY.get(tier, 3)
    return sorted(rules, key=_key)


# ── Source labels for TUI display ────────────────────────────────────

SOURCE_LABELS: dict[str, str] = {
    'csv': 'csv',
    'rule': 'rule',
    'history': 'hist',
    'llm': 'llm',
    'embed': 'emb',
    'manual': 'man',
    '': '--',
}


# ── Protocol for transaction objects ─────────────────────────────────


@runtime_checkable
class Categorizable(Protocol):
    """Minimal interface for objects that can be categorized."""

    @property
    def description_text(self) -> str: ...

    @property
    def current_category(self) -> str: ...

    @property
    def current_source(self) -> str: ...

    def set_category(
        self, account: str, source: str, **kwargs: Any,
    ) -> None: ...


# ── Adapters ─────────────────────────────────────────────────────────


class CsvTransactionCategorizable:
    """Adapter wrapping ``CsvTransaction`` for the categorization cascade."""

    def __init__(self, txn: Any) -> None:
        self._txn = txn

    @property
    def description_text(self) -> str:
        parts = [self._txn.description, self._txn.payee, self._txn.notes]
        return ' '.join(p for p in parts if p)

    @property
    def current_category(self) -> str:
        cat = self._txn.category
        if not cat:
            cat = getattr(self._txn, 'csv_category', '')
        return cat

    @property
    def current_source(self) -> str:
        return self._txn.category_source

    def set_category(
        self, account: str, source: str, **kwargs: Any,
    ) -> None:
        if source == 'csv':
            self._txn.csv_category = account
        elif source == 'rule':
            self._txn.rule_category = account
        elif source == 'llm':
            self._txn.llm_category = account
        elif source in ('embed', 'history'):
            # No dedicated slot for these tiers; reuse rule_category so
            # the computed ``category`` property returns the account and
            # the fallback pass does not overwrite it.
            self._txn.rule_category = account
        self._txn.category_source = source


class TransactionRecordCategorizable:
    """Adapter wrapping ``TransactionRecord`` for the categorization cascade."""

    def __init__(self, txn: Any) -> None:
        self._txn = txn

    @property
    def description_text(self) -> str:
        return self._txn.raw_description or self._txn.description

    @property
    def current_category(self) -> str:
        return self._txn.account

    @property
    def current_source(self) -> str:
        return self._txn.category_source

    def set_category(
        self, account: str, source: str, **kwargs: Any,
    ) -> None:
        self._txn.account = account
        self._txn.category_source = source

        confidence = kwargs.get('confidence')
        confidence_score = kwargs.get('confidence_score', 0.0)
        matched_rule = kwargs.get('matched_rule', '')

        if confidence is not None:
            self._txn.confidence = confidence
        if confidence_score:
            self._txn.confidence_score = confidence_score
        if matched_rule:
            self._txn.matched_rule = matched_rule


# ── Configuration ────────────────────────────────────────────────────


@dataclasses.dataclass
class CascadeConfig:
    """Configuration for the categorization cascade."""

    rules: list[Any] = dataclasses.field(default_factory=list)
    default_account: str = 'expenses:uncategorized'
    category_aliases: dict[str, str] = dataclasses.field(
        default_factory=dict,
    )
    journal_path: str = ''
    llm_enabled: bool = False
    llm_model: str = ''
    llm_api_url: str = 'http://localhost:11434'
    llm_batch_size: int = 15
    llm_timeout: int = 120
    known_accounts: list[str] = dataclasses.field(default_factory=list)
    # Embedding-based categorization (off by default).
    embeddings_enabled: bool = False
    embeddings_threshold: float = 0.65
    embeddings_top_k: int = 5
    embed_promotion_threshold: float = 0.85
    embed_promotions: list[tuple[str, str, float]] = dataclasses.field(
        default_factory=list,
    )


@dataclasses.dataclass
class CascadeResult:
    """Summary of categorization cascade results."""

    total: int = 0
    by_source: dict[str, int] = dataclasses.field(default_factory=dict)

    @property
    def uncategorized(self) -> int:
        return self.by_source.get('', 0)

    def summary(self) -> str:
        parts: list[str] = []
        for source, count in sorted(self.by_source.items()):
            label = SOURCE_LABELS.get(source, source or 'unmatched')
            parts.append(f"{label}={count}")
        return f"{self.total} transactions: {', '.join(parts)}"


# ── Category alias loading ───────────────────────────────────────────


def load_category_aliases(path: str = '') -> dict[str, str]:
    """Load bank-category-to-hledger-account mappings from YAML.

    Parameters
    ----------
    path
        Path to ``category-aliases.yaml``. If empty, looks in
        ``etc/category-aliases.yaml`` relative to the project root.

    Returns
    -------
    dict[str, str]
        Mapping of lowercase bank category names to hledger accounts.
    """
    if not path:
        here = os.path.dirname(os.path.abspath(__file__))
        root = os.path.normpath(os.path.join(here, '..', '..'))
        path = os.path.join(root, 'etc', 'category-aliases.yaml')

    if not os.path.isfile(path):
        return {}

    try:
        import yaml
    except ImportError:
        logger.debug("PyYAML not available; skipping category aliases")
        return {}

    try:
        with open(path, 'r', encoding='utf-8') as f:
            raw = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError) as exc:
        logger.warning("Failed to load category aliases: %s", exc)
        return {}

    if not isinstance(raw, dict):
        return {}

    aliases: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(key, str) and isinstance(value, str):
            aliases[key.lower().strip()] = value.strip()
    return aliases


# ── Cascade implementation ───────────────────────────────────────────


def categorize_single(
    txn: Categorizable,
    config: CascadeConfig,
    *,
    history_index: dict[str, str] | None = None,
) -> str:
    """Apply the categorization cascade to a single transaction.

    Returns the source that matched (``'csv'``, ``'rule'``, ``'history'``,
    ``'llm'``, or ``''``).
    """
    if txn.current_source and txn.current_source != 'csv' and txn.current_category:
        return txn.current_source

    # Pass 1: CSV category (already set by read_csv)
    if txn.current_category or getattr(txn, 'csv_category', ''):
        cat = txn.current_category
        if config.category_aliases and cat:
            resolved = config.category_aliases.get(cat.lower(), '')
            if resolved:
                txn.set_category(resolved, 'csv')
                return 'csv'
        if cat:
            return 'csv'

    # Pass 2: Rules file matching (HIGH tier first, then MEDIUM, then LOW)
    text = txn.description_text
    for rule in _tier_sorted_rules(config.rules):
        if rule.matches(text):
            account = rule.account
            tier = (rule.confidence_tier or '').upper()
            if hasattr(rule, 'confidence_tier'):
                from hl.hl_pipeline import Confidence
                if tier == 'HIGH':
                    txn.set_category(
                        account, 'rule',
                        confidence=Confidence.RULE_EXACT,
                        confidence_score=0.95,
                        matched_rule=(
                            rule.patterns[0] if rule.patterns else ''
                        ),
                    )
                else:
                    txn.set_category(
                        account, 'rule',
                        confidence=Confidence.RULE_FUZZY,
                        confidence_score=0.80,
                        matched_rule=(
                            rule.patterns[0] if rule.patterns else ''
                        ),
                    )
            else:
                txn.set_category(account, 'rule')
            return 'rule'

    # Pass 3: Journal history
    if history_index:
        try:
            from hl.hl_rules_gen import find_minimal_match
        except ImportError:
            find_minimal_match = None

        if find_minimal_match is not None:
            pat = find_minimal_match(text)
            if pat:
                acct = history_index.get(pat.lower(), '')
                if acct:
                    from hl.hl_pipeline import Confidence
                    txn.set_category(
                        acct, 'history',
                        confidence=Confidence.HISTORY,
                        confidence_score=0.70,
                        matched_rule=f'history:{pat}',
                    )
                    return 'history'

    return ''


def categorize_cascade(
    transactions: list[Any],
    config: CascadeConfig,
    *,
    adapter_cls: type | None = None,
) -> CascadeResult:
    """Apply the full categorization cascade to a list of transactions.

    Parameters
    ----------
    transactions
        List of transaction objects (``CsvTransaction`` or
        ``TransactionRecord``).
    config
        Cascade configuration with rules, aliases, LLM settings, etc.
    adapter_cls
        Optional adapter class. If ``None``, auto-detects based on
        the first transaction's type.

    Returns
    -------
    CascadeResult
        Summary counts by categorization source.
    """
    if not transactions:
        return CascadeResult()

    # Auto-detect adapter
    if adapter_cls is None:
        sample = transactions[0]
        if hasattr(sample, 'raw_description'):
            adapter_cls = TransactionRecordCategorizable
        elif hasattr(sample, 'rule_category'):
            adapter_cls = CsvTransactionCategorizable
        else:
            adapter_cls = None

    # Build history index if journal_path is set
    history_index: dict[str, str] | None = None
    if config.journal_path and os.path.isfile(config.journal_path):
        try:
            from hl.hl_classify import _build_history_index
            history_index = _build_history_index(config.journal_path)
        except (ImportError, OSError) as exc:
            logger.debug("History index build failed: %s", exc)

    result = CascadeResult(total=len(transactions))

    # Passes 1-3: CSV category, rules, history
    still_unmatched: list[tuple[Any, Categorizable]] = []
    for txn in transactions:
        adapted: Categorizable
        if adapter_cls is not None:
            adapted = adapter_cls(txn)
        else:
            adapted = txn

        source = categorize_single(
            adapted, config, history_index=history_index,
        )
        if source:
            result.by_source[source] = (
                result.by_source.get(source, 0) + 1
            )
        else:
            still_unmatched.append((txn, adapted))

    # Pass 4: LLM classification
    if config.llm_enabled and still_unmatched:
        llm_count = _llm_pass(still_unmatched, config)
        if llm_count:
            result.by_source['llm'] = llm_count
            still_unmatched = [
                (txn, a) for txn, a in still_unmatched
                if not a.current_source
            ]

    # Pass 4b: Embedding-based nearest-neighbour categorization
    if config.embeddings_enabled and still_unmatched:
        embed_count = _embed_pass(still_unmatched, config)
        if embed_count:
            result.by_source['embed'] = embed_count
            still_unmatched = [
                (txn, a) for txn, a in still_unmatched
                if not a.current_source
            ]

    # Pass 5: Fallback to uncategorized
    for _txn, adapted in still_unmatched:
        if not adapted.current_category:
            adapted.set_category(config.default_account, '')
        result.by_source[''] = result.by_source.get('', 0) + 1

    return result


# ── LLM pass ─────────────────────────────────────────────────────────


def _llm_pass(
    unmatched: list[tuple[Any, Categorizable]],
    config: CascadeConfig,
) -> int:
    """Run LLM classification on unmatched transactions.

    Returns the number of transactions successfully categorized.
    """
    try:
        from hl.hl_classify import query_llm_batch_with_confidence
    except ImportError:
        logger.debug("LLM classification not available")
        return 0

    if not config.llm_model or not config.llm_api_url:
        return 0

    from hl.hl_pipeline import Confidence

    count = 0
    batch_size = config.llm_batch_size

    for i in range(0, len(unmatched), batch_size):
        batch = unmatched[i:i + batch_size]
        descriptions = [a.description_text for _t, a in batch]

        try:
            results, _elapsed = query_llm_batch_with_confidence(
                descriptions,
                config.known_accounts,
                config.llm_model,
                config.llm_api_url,
                config.llm_timeout,
            )
        except (OSError, ValueError) as exc:
            logger.warning("LLM batch failed: %s", exc)
            continue

        for (_txn, adapted), result in zip(batch, results):
            acct = result.get('account', '')
            conf = result.get('confidence', 0.0)
            if acct:
                if conf >= 0.85:
                    confidence = Confidence.LLM_HIGH
                else:
                    confidence = Confidence.LLM_LOW
                adapted.set_category(
                    acct, 'llm',
                    confidence=confidence,
                    confidence_score=conf,
                    matched_rule=f'llm:{config.llm_model}',
                )
                count += 1

    return count


# ── Embeddings pass ──────────────────────────────────────────────────


def _embed_pass(
    unmatched: list[tuple[Any, Categorizable]],
    config: CascadeConfig,
) -> int:
    """Categorize via nearest-neighbour embedding lookup.

    Off by default. Requires the optional ``hl.hl_embed`` module.
    Returns the number of transactions successfully categorized.
    """
    try:
        from hl import hl_embed  # type: ignore
    except ImportError:
        logger.debug("Embeddings module not available")
        return 0

    from collections import Counter

    from hl.hl_pipeline import Confidence

    k = max(1, int(config.embeddings_top_k))
    threshold = float(config.embeddings_threshold)
    promote_threshold = float(config.embed_promotion_threshold)

    count = 0
    for _txn, adapted in unmatched:
        text = adapted.description_text
        if not text:
            continue
        try:
            neighbours = hl_embed.nearest(text, k=k)
        except (OSError, ValueError, RuntimeError) as exc:
            logger.debug("embed nearest failed: %s", exc)
            continue
        if not neighbours:
            continue

        filtered = [
            (d, a, s) for d, a, s in neighbours
            if a and s >= threshold
        ]
        if not filtered:
            continue

        accts = Counter(a for _d, a, _s in filtered)
        top_acct, _ = accts.most_common(1)[0]
        sims = [s for _d, a, s in filtered if a == top_acct]
        conf = sum(sims) / len(sims) if sims else 0.0

        if conf >= promote_threshold:
            confidence_enum = Confidence.EMBED_HIGH
        else:
            confidence_enum = Confidence.EMBED_LOW

        adapted.set_category(
            top_acct, 'embed',
            confidence=confidence_enum,
            confidence_score=conf,
            matched_rule=f'embed:k={k}',
        )
        if conf >= promote_threshold:
            config.embed_promotions.append((text, top_acct, conf))
        count += 1

    return count
