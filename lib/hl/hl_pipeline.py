"""Pipeline data model for the staged import system.

Defines TransactionRecord and ImportRun — the shared data structures that
flow through every pipeline stage.  Every module that participates in the
pipeline imports from here rather than defining its own representation.
"""
from __future__ import annotations

import csv
import dataclasses
import io
from collections import OrderedDict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path

__all__ = ['Confidence', 'ReviewStatus', 'TransactionRecord', 'ImportRun']


# ── Enums ──────────────────────────────────────────────────────────────

class Confidence(Enum):
    """How the transaction was categorized."""
    RULE_EXACT = 'rule_exact'
    RULE_FUZZY = 'rule_fuzzy'
    LLM_HIGH = 'llm_high'
    LLM_LOW = 'llm_low'
    MANUAL = 'manual'
    UNMATCHED = 'unmatched'
    HISTORY = 'history'
    EMBED_HIGH = 'embed_high'
    EMBED_LOW = 'embed_low'


class ReviewStatus(Enum):
    PENDING = 'pending'
    APPROVED = 'approved'
    CORRECTED = 'corrected'
    SKIPPED = 'skipped'


# ── Transaction Record ─────────────────────────────────────────────────

_STATE_COLUMNS = [
    'row_number', 'date', 'raw_description', 'description', 'amount',
    'account', 'source_account', 'confidence', 'confidence_score',
    'matched_rule', 'category_source', 'review_status', 'user_correction',
    'review_note',
]


@dataclasses.dataclass
class TransactionRecord:
    """Single transaction flowing through the pipeline."""
    row_number: int
    date: str
    raw_description: str
    description: str
    amount: Decimal
    raw: OrderedDict

    # Classification fields (populated by stage 3)
    account: str = ''
    source_account: str = ''
    confidence: Confidence = Confidence.UNMATCHED
    confidence_score: float = 0.0
    matched_rule: str = ''
    category_source: str = ''
    llm_alternatives: list = dataclasses.field(default_factory=list)

    # Review fields (populated by stage 4)
    review_status: ReviewStatus = ReviewStatus.PENDING
    user_correction: str = ''
    review_note: str = ''

    # Manual-overlap fields (populated when this CSV row matches an
    # existing manually-entered journal transaction with manual:true tag)
    is_manual_overlap: bool = False
    manual_note: str = ''

    @property
    def final_account(self) -> str:
        """The account that will be written to the journal."""
        return self.user_correction or self.account

    @property
    def needs_review(self) -> bool:
        """True if this transaction should be presented to the user."""
        return self.confidence in (
            Confidence.LLM_LOW, Confidence.UNMATCHED,
        ) or not self.account

    def _to_state_row(self) -> dict[str, str]:
        """Serialize to a dict suitable for csv.DictWriter."""
        return {
            'row_number': str(self.row_number),
            'date': self.date,
            'raw_description': self.raw_description,
            'description': self.description,
            'amount': str(self.amount),
            'account': self.account,
            'source_account': self.source_account,
            'confidence': self.confidence.value,
            'confidence_score': str(self.confidence_score),
            'matched_rule': self.matched_rule,
            'category_source': self.category_source,
            'review_status': self.review_status.value,
            'user_correction': self.user_correction,
            'review_note': self.review_note,
        }

    @classmethod
    def _from_state_row(cls, row: dict[str, str]) -> TransactionRecord:
        """Reconstruct from a csv.DictReader row."""
        return cls(
            row_number=int(row['row_number']),
            date=row['date'],
            raw_description=row['raw_description'],
            description=row['description'],
            amount=Decimal(row['amount']),
            raw=OrderedDict(),
            account=row.get('account', ''),
            source_account=row.get('source_account', ''),
            confidence=Confidence(row.get('confidence', 'unmatched')),
            confidence_score=float(row.get('confidence_score', '0.0')),
            matched_rule=row.get('matched_rule', ''),
            category_source=row.get('category_source', ''),
            review_status=ReviewStatus(row.get('review_status', 'pending')),
            user_correction=row.get('user_correction', ''),
            review_note=row.get('review_note', ''),
        )


# ── Import Run ─────────────────────────────────────────────────────────

@dataclasses.dataclass
class ImportRun:
    """State of an entire import run — passes through all stages."""
    run_id: str
    institution: str
    account_id: str
    csv_path: Path
    rules_path: Path | None
    journal_path: Path
    ledger_account: str

    transactions: list[TransactionRecord] = dataclasses.field(default_factory=list)
    warnings: list[str] = dataclasses.field(default_factory=list)
    errors: list[str] = dataclasses.field(default_factory=list)

    stages_completed: list[str] = dataclasses.field(default_factory=list)

    started_at: str = ''
    completed_at: str = ''
    manifest_path: Path | None = None

    @property
    def auto_approved(self) -> list[TransactionRecord]:
        return [
            t for t in self.transactions
            if t.review_status == ReviewStatus.APPROVED
            and t.confidence in (
                Confidence.RULE_EXACT, Confidence.RULE_FUZZY,
                Confidence.LLM_HIGH, Confidence.HISTORY,
            )
        ]

    @property
    def needs_review(self) -> list[TransactionRecord]:
        return [t for t in self.transactions if t.needs_review]

    def to_state_csv(self, path: Path) -> None:
        """Write current transaction state as CSV for save/resume."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=_STATE_COLUMNS)
            writer.writeheader()
            for txn in self.transactions:
                writer.writerow(txn._to_state_row())

    @classmethod
    def from_state_csv(
        cls,
        path: Path,
        *,
        run_id: str = '',
        institution: str = '',
        account_id: str = '',
        csv_path: Path | None = None,
        rules_path: Path | None = None,
        journal_path: Path | None = None,
        ledger_account: str = '',
    ) -> ImportRun:
        """Reconstruct an ImportRun from a previously saved state CSV."""
        path = Path(path)
        transactions: list[TransactionRecord] = []
        with open(path, newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                transactions.append(TransactionRecord._from_state_row(row))
        return cls(
            run_id=run_id,
            institution=institution,
            account_id=account_id,
            csv_path=csv_path or Path('.'),
            rules_path=rules_path,
            journal_path=journal_path or Path('.'),
            ledger_account=ledger_account,
            transactions=transactions,
        )

    def to_manifest(self, path: Path) -> None:
        """Write audit manifest (YAML) with run metadata + decisions."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        lines.append('# Import Run Manifest')
        lines.append(f'run_id: {self.run_id}')
        lines.append(f'institution: {self.institution}')
        lines.append(f'account_id: {self.account_id}')
        lines.append(f'csv_path: {self.csv_path}')
        lines.append(f'rules_path: {self.rules_path or ""}')
        lines.append(f'journal_path: {self.journal_path}')
        lines.append(f'ledger_account: {self.ledger_account}')
        lines.append(f'started_at: {self.started_at}')
        lines.append(f'completed_at: {self.completed_at}')
        lines.append(f'total_transactions: {len(self.transactions)}')
        auto = self.auto_approved
        review = self.needs_review
        lines.append(f'auto_approved: {len(auto)}')
        lines.append(f'needs_review: {len(review)}')
        lines.append(f'stages_completed:')
        for stage in self.stages_completed:
            lines.append(f'  - {stage}')
        if self.warnings:
            lines.append('warnings:')
            for w in self.warnings:
                lines.append(f'  - {_yaml_quote(w)}')
        if self.errors:
            lines.append('errors:')
            for e in self.errors:
                lines.append(f'  - {_yaml_quote(e)}')
        lines.append('transactions:')
        for txn in self.transactions:
            lines.append(f'  - row: {txn.row_number}')
            lines.append(f'    date: {txn.date}')
            lines.append(f'    description: {_yaml_quote(txn.raw_description)}')
            lines.append(f'    amount: {txn.amount}')
            lines.append(f'    account: {txn.final_account}')
            lines.append(f'    confidence: {txn.confidence.value}')
            lines.append(f'    review_status: {txn.review_status.value}')
            if txn.user_correction:
                lines.append(f'    user_correction: {txn.user_correction}')
            if txn.review_note:
                lines.append(f'    review_note: {_yaml_quote(txn.review_note)}')
        lines.append('')
        path.write_text('\n'.join(lines))


def _yaml_quote(s: str) -> str:
    """Quote a string for safe YAML embedding."""
    if not s:
        return '""'
    if any(c in s for c in ':#{}[]|>&*!%@`'):
        return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return s
