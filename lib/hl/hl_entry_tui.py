"""hl_entry_tui — shared curses overlay for quick transaction entry.

A reusable modal panel mounted on top of any host TUI (calendar,
categories, classify, dedicated entry view).  It is the single curses
widget used by step 3 of the data-entry feature (see
``docs/buildme/19-data-entry.md``).

Architecture
------------
This module owns **only the UI**.  Domain logic (autocomplete sources,
validation rules, journal write, undo) lives in :mod:`hl.hl_entry` and is
injected via callbacks so this overlay can be unit-tested without
journal I/O and so the foundations module can evolve independently.

Callers construct an :class:`EntryFormUI`, hand it a draft object that
satisfies :class:`EntryProtocol`, and call :meth:`EntryFormUI.run`.
The form returns an :class:`EntryResult` describing the outcome.

Usage as library::

    from hl.hl_entry_tui import EntryFormUI, EntryResult, EntryStatus

    def on_describe(text):           # → list[str]
        ...
    def on_account(text, prefix):    # → list[str]
        ...
    def on_amount(desc):             # → Decimal | None
        ...
    def on_validate(draft):          # → list[(field, message)]
        ...
    def on_commit(draft):            # → Transaction
        ...

    form = EntryFormUI(
        stdscr, draft,
        autocomplete_description=on_describe,
        autocomplete_account=on_account,
        autocomplete_amount=on_amount,
        validate_draft=on_validate,
        commit_draft=on_commit,
    )
    result = form.run()
    if result.status == EntryStatus.COMMITTED:
        host_tui.refresh()

Usage from CLI::

    python -m hl.hl_entry_tui --check
    python -m hl.hl_entry_tui --demo
"""
from __future__ import annotations

import argparse
import curses
import logging
import sys
import textwrap
from dataclasses import dataclass, field
from datetime import date as _date
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Callable, Optional, Protocol, runtime_checkable

from hl.hl_curses_ui import (
    AccountCompleter,
    COLOR_GREEN,
    COLOR_POPUP,
    COLOR_POPUP_BORDER,
    COLOR_POPUP_SEL,
    COLOR_RED,
    COLOR_YELLOW,
    LineEditor,
    init_colors,
    safe_addstr,
)

__all__ = [
    "EntryProtocol",
    "EntryStatus",
    "EntryResult",
    "EntryFormUI",
    "FIELD_DATE",
    "FIELD_DESCRIPTION",
    "FIELD_AMOUNT",
    "FIELD_CATEGORY",
    "FIELD_ASSET",
    "FIELD_NOTE",
    "open_entry_modal",
]

logger = logging.getLogger(__name__)

# ── Field identifiers (stable strings — referenced by validate callbacks) ─

FIELD_DATE = "date"
FIELD_DESCRIPTION = "description"
FIELD_AMOUNT = "amount"
FIELD_CATEGORY = "expense_account"
FIELD_ASSET = "asset_account"
FIELD_NOTE = "note"

_FIELD_ORDER = [
    FIELD_DATE,
    FIELD_DESCRIPTION,
    FIELD_AMOUNT,
    FIELD_CATEGORY,
    FIELD_ASSET,
    FIELD_NOTE,
]

_FIELD_LABELS = {
    FIELD_DATE: "Date",
    FIELD_DESCRIPTION: "Description",
    FIELD_AMOUNT: "Amount",
    FIELD_CATEGORY: "Category",
    FIELD_ASSET: "From account",
    FIELD_NOTE: "Note",
}

# Box geometry — fixed per spec (60×14, centered).
_BOX_W = 60
_BOX_H = 14

# Autocomplete-capable fields.
_AUTOCOMPLETE_FIELDS = {
    FIELD_DESCRIPTION,
    FIELD_CATEGORY,
    FIELD_ASSET,
}


# ── Protocols & result types ─────────────────────────────────────────────

@runtime_checkable
class EntryProtocol(Protocol):
    """Read/write contract for the draft consumed by the form.

    Any dataclass exposing these attributes works.  In production this
    is satisfied by ``hl.hl_entry.EntryDraft``; tests use plain
    ``types.SimpleNamespace`` instances.
    """
    date: _date
    description: str
    amount: Optional[Decimal]
    asset_account: str
    expense_account: str
    note: str
    confidence: float
    suggested_account: str


class EntryStatus(str, Enum):
    """Outcome of one form run."""
    CANCELLED = "cancelled"
    COMMITTED = "committed"
    COMMITTED_CONTINUE = "committed_continue"   # Ctrl-A / batch mode


@dataclass
class EntryResult:
    """Returned by :meth:`EntryFormUI.run`."""
    status: EntryStatus
    draft: Optional[EntryProtocol] = None
    transaction: Any = None
    errors: list[tuple[str, str]] = field(default_factory=list)


# ── Internal field state ────────────────────────────────────────────────

@dataclass
class _FieldState:
    name: str
    editor: LineEditor
    completer: Optional[AccountCompleter] = None
    error: str = ""
    dirty: bool = False


# ── Form ────────────────────────────────────────────────────────────────

class EntryFormUI:
    """A 60×14 centered modal for entering a single transaction.

    Parameters
    ----------
    stdscr:
        The host curses window.  Drawn over without erasing — caller is
        expected to redraw its own UI after :meth:`run` returns.
    draft:
        Object satisfying :class:`EntryProtocol`.  Pre-populated values
        appear as defaults in each field.  The same instance is mutated
        in place on commit.
    autocomplete_description:
        ``(text) -> list[str]``.  Returns a ranked list of candidate
        descriptions for the typed prefix (case-insensitive substring
        OK).  Called on every keystroke in the description field.
    autocomplete_account:
        ``(text, prefix) -> list[str]``.  Returns candidate accounts.
        ``prefix`` is ``"expenses"`` for the category field and
        ``"assets"`` for the asset field.
    autocomplete_amount:
        ``(description) -> Decimal | None``.  Suggests an amount based
        on history of the chosen description.  Called when description
        is committed (Tab off the field).
    validate_draft:
        ``(draft) -> list[(field, message)]``.  Returns inline error
        messages keyed by ``FIELD_*`` constants.  Empty list = valid.
    commit_draft:
        ``(draft) -> Transaction``.  Writes to journal and returns the
        committed transaction.  May raise; the form catches the
        exception and surfaces it as a non-field validation error.
    batch_mode:
        If ``True`` the form opens already in continue-on-commit mode
        (equivalent to capital ``A``).  Default ``False``.
    """

    def __init__(
        self,
        stdscr,
        draft: EntryProtocol,
        *,
        autocomplete_description: Callable[[str], list[str]],
        autocomplete_account: Callable[[str, str], list[str]],
        autocomplete_amount: Callable[[str], Optional[Decimal]],
        validate_draft: Callable[[EntryProtocol], list[tuple[str, str]]],
        commit_draft: Callable[[EntryProtocol], Any],
        batch_mode: bool = False,
    ) -> None:
        self.stdscr = stdscr
        self.draft = draft
        self._autocomplete_description = autocomplete_description
        self._autocomplete_account = autocomplete_account
        self._autocomplete_amount = autocomplete_amount
        self._validate_draft = validate_draft
        self._commit_draft = commit_draft
        self.batch_mode = batch_mode

        self._fields: dict[str, _FieldState] = {}
        self._build_fields()
        self._active_idx = 0
        self._global_error: str = ""
        self._discard_prompt = False
        self._low_conf_ack = False

    # ── construction ────────────────────────────────────────────────

    def _build_fields(self) -> None:
        d = self.draft
        amt_str = ""
        if getattr(d, "amount", None) is not None:
            amt_str = f"{d.amount:.2f}"
        initial = {
            FIELD_DATE: getattr(d, "date", _date.today()).isoformat(),
            FIELD_DESCRIPTION: getattr(d, "description", "") or "",
            FIELD_AMOUNT: amt_str,
            FIELD_CATEGORY: (
                getattr(d, "expense_account", "")
                or getattr(d, "suggested_account", "")
                or ""
            ),
            FIELD_ASSET: getattr(d, "asset_account", "") or "",
            FIELD_NOTE: getattr(d, "note", "") or "",
        }
        for name in _FIELD_ORDER:
            editor = LineEditor(initial[name])
            completer: Optional[AccountCompleter] = None
            if name == FIELD_DESCRIPTION:
                completer = AccountCompleter([], prefix="")
            elif name == FIELD_CATEGORY:
                completer = AccountCompleter([], prefix="expenses")
            elif name == FIELD_ASSET:
                completer = AccountCompleter([], prefix="assets")
            self._fields[name] = _FieldState(
                name=name, editor=editor, completer=completer,
            )

    # ── public API ──────────────────────────────────────────────────

    def run(self) -> EntryResult:
        """Run the modal until commit or cancel.  Returns :class:`EntryResult`."""
        self._refresh_completer(self._active_field().name)
        while True:
            self._draw()
            try:
                key = self.stdscr.getch()
            except KeyboardInterrupt:
                return EntryResult(status=EntryStatus.CANCELLED, draft=self.draft)
            outcome = self._handle_key(key)
            if outcome is not None:
                return outcome

    # ── key dispatch ────────────────────────────────────────────────

    def _handle_key(self, key: int) -> Optional[EntryResult]:
        # Discard-confirmation prompt swallows all input.
        if self._discard_prompt:
            if key in (ord("y"), ord("Y")):
                return EntryResult(status=EntryStatus.CANCELLED, draft=self.draft)
            self._discard_prompt = False
            return None

        # Ctrl-C — always cancel.
        if key == 3:
            return EntryResult(status=EntryStatus.CANCELLED, draft=self.draft)

        # Ctrl-A — save and continue (batch).  Curses sends 1 for Ctrl-A,
        # but LineEditor also uses 1 for "beginning of line".  We
        # interpret it as save-and-continue only when the active editor
        # is empty or already at column 0 — otherwise pass through.
        # To keep behavior unambiguous, we use F2 as an alternative
        # accelerator (Ctrl-A inside an editor still acts as
        # beginning-of-line).
        if key == curses.KEY_F2:
            return self._try_commit(continue_after=True)

        # Esc — cancel (with discard prompt if dirty).
        if key == 27:
            if self._is_dirty():
                self._discard_prompt = True
                return None
            return EntryResult(status=EntryStatus.CANCELLED, draft=self.draft)

        # Tab / BTab — field navigation.
        if key in (ord("\t"), 9):
            self._cycle_field(+1)
            return None
        if key == curses.KEY_BTAB:
            self._cycle_field(-1)
            return None

        # Up / Down — completer navigation if dropdown is showing.
        active = self._active_field()
        if active.completer and active.completer.visible and active.completer.matches:
            if key == curses.KEY_DOWN:
                active.completer.move_down()
                return None
            if key == curses.KEY_UP:
                active.completer.move_up()
                return None

        # Enter — accept completer selection if showing, else save.
        if key in (ord("\n"), curses.KEY_ENTER, 10, 13):
            if (active.completer and active.completer.visible
                    and active.completer.matches):
                self._accept_completion(active)
                return None
            return self._try_commit(continue_after=self.batch_mode)

        # Default: delegate to the active LineEditor.
        before = active.editor.text
        result = active.editor.handle_key(key)
        if active.editor.text != before:
            active.dirty = True
            active.error = ""
            self._refresh_completer(active.name)
        return None

    def _cycle_field(self, delta: int) -> None:
        prev_name = self._active_field().name
        n = len(_FIELD_ORDER)
        self._active_idx = (self._active_idx + delta) % n
        # Hide previous completer; refresh new one.
        prev = self._fields[prev_name]
        if prev.completer:
            prev.completer.visible = False
        # Tabbing off the category field acknowledges low confidence.
        if prev_name == FIELD_CATEGORY:
            self._low_conf_ack = True
        # On leaving description, recompute amount suggestion.
        if prev_name == FIELD_DESCRIPTION and prev.dirty:
            self._suggest_amount(prev.editor.text)
        new_name = self._active_field().name
        self._refresh_completer(new_name)

    def _accept_completion(self, fld: _FieldState) -> None:
        if not fld.completer:
            return
        sel = fld.completer.get_selection()
        if sel:
            fld.editor.text = sel
            fld.editor.cursor = len(sel)
            fld.dirty = True
        fld.completer.visible = False

    # ── completion / suggestion ────────────────────────────────────

    def _refresh_completer(self, name: str) -> None:
        fld = self._fields.get(name)
        if not fld or not fld.completer:
            return
        text = fld.editor.text
        if name == FIELD_DESCRIPTION:
            try:
                pool = list(self._autocomplete_description(text))
            except Exception as exc:                  # noqa: BLE001
                logger.warning("description autocomplete failed: %s", exc)
                pool = []
        else:
            prefix = "expenses" if name == FIELD_CATEGORY else "assets"
            try:
                pool = list(self._autocomplete_account(text, prefix))
            except Exception as exc:                  # noqa: BLE001
                logger.warning("account autocomplete failed: %s", exc)
                pool = []
        fld.completer.all_accounts = pool
        fld.completer.update(text)
        fld.completer.visible = bool(pool)

    def _suggest_amount(self, description: str) -> None:
        amt_field = self._fields[FIELD_AMOUNT]
        if amt_field.dirty and amt_field.editor.text.strip():
            return  # user typed something — don't clobber
        try:
            suggested = self._autocomplete_amount(description)
        except Exception as exc:                       # noqa: BLE001
            logger.warning("amount autocomplete failed: %s", exc)
            return
        if suggested is not None:
            amt_field.editor.text = f"{Decimal(suggested):.2f}"
            amt_field.editor.cursor = len(amt_field.editor.text)

    # ── validation / commit ────────────────────────────────────────

    def _try_commit(self, *, continue_after: bool) -> Optional[EntryResult]:
        if not self._sync_to_draft():
            return None
        try:
            errors = list(self._validate_draft(self.draft))
        except Exception as exc:                       # noqa: BLE001
            logger.exception("validate_draft raised")
            self._global_error = f"validation failed: {exc}"
            return None
        # Hard block on red confidence unless explicitly Tab-acknowledged
        # or the user has dirtied the category field.
        cat = self._fields[FIELD_CATEGORY]
        if (getattr(self.draft, "confidence", 1.0) < 0.5
                and not cat.dirty and not self._low_conf_ack):
            errors = list(errors) + [
                (FIELD_CATEGORY,
                 "Low confidence — Tab to acknowledge before saving."),
            ]
        # Distribute errors onto fields.
        for fld in self._fields.values():
            fld.error = ""
        self._global_error = ""
        for field_name, msg in errors:
            tgt = self._fields.get(field_name)
            if tgt:
                tgt.error = msg
            else:
                self._global_error = (
                    msg if not self._global_error
                    else self._global_error + "; " + msg
                )
        if errors:
            # Jump to first errored field for usability.
            for i, name in enumerate(_FIELD_ORDER):
                if self._fields[name].error:
                    self._active_idx = i
                    break
            return None
        try:
            txn = self._commit_draft(self.draft)
        except Exception as exc:                       # noqa: BLE001
            logger.exception("commit_draft raised")
            self._global_error = f"commit failed: {exc}"
            return None
        if continue_after:
            return EntryResult(
                status=EntryStatus.COMMITTED_CONTINUE,
                draft=self.draft,
                transaction=txn,
            )
        return EntryResult(
            status=EntryStatus.COMMITTED, draft=self.draft, transaction=txn,
        )

    def _sync_to_draft(self) -> bool:
        """Copy field text into the draft.  Returns False on parse error."""
        d = self.draft
        # Date
        date_text = self._fields[FIELD_DATE].editor.text.strip()
        try:
            d.date = _date.fromisoformat(date_text)
        except ValueError:
            self._fields[FIELD_DATE].error = "Date must be YYYY-MM-DD."
            self._active_idx = _FIELD_ORDER.index(FIELD_DATE)
            return False
        # Amount
        amt_text = self._fields[FIELD_AMOUNT].editor.text.strip().lstrip("$")
        if not amt_text:
            d.amount = None
        else:
            try:
                d.amount = Decimal(amt_text)
            except (InvalidOperation, ValueError):
                self._fields[FIELD_AMOUNT].error = (
                    "Amount must be a decimal number."
                )
                self._active_idx = _FIELD_ORDER.index(FIELD_AMOUNT)
                return False
        d.description = self._fields[FIELD_DESCRIPTION].editor.text.strip()
        d.expense_account = self._fields[FIELD_CATEGORY].editor.text.strip()
        d.asset_account = self._fields[FIELD_ASSET].editor.text.strip()
        d.note = self._fields[FIELD_NOTE].editor.text.strip()
        return True

    # ── state queries ──────────────────────────────────────────────

    def _active_field(self) -> _FieldState:
        return self._fields[_FIELD_ORDER[self._active_idx]]

    def _is_dirty(self) -> bool:
        return any(f.dirty for f in self._fields.values())

    # ── drawing ────────────────────────────────────────────────────

    def _draw(self) -> None:
        try:
            h, w = self.stdscr.getmaxyx()
        except curses.error:
            return
        if h < _BOX_H + 2 or w < _BOX_W + 2:
            # Terminal too small — show inline notice and bail.
            safe_addstr(
                self.stdscr, 0, 0,
                "Entry form requires at least 62×16."[: max(0, w)],
                curses.color_pair(COLOR_RED) | curses.A_BOLD,
            )
            self.stdscr.refresh()
            return
        top = max(0, (h - _BOX_H) // 2)
        left = max(0, (w - _BOX_W) // 2)
        bg = curses.color_pair(COLOR_POPUP)
        border = curses.color_pair(COLOR_POPUP_BORDER)
        # Box fill.
        for row in range(top, top + _BOX_H):
            safe_addstr(self.stdscr, row, left, " " * _BOX_W, bg)
        # Top border with title.
        title = " New Transaction "
        if self.batch_mode:
            title = " New Transaction (batch) "
        top_line = "\u250c" + "\u2500" * (_BOX_W - 2) + "\u2510"
        safe_addstr(self.stdscr, top, left, top_line, border)
        safe_addstr(
            self.stdscr, top, left + 2, title, border | curses.A_BOLD,
        )
        bot_line = "\u2514" + "\u2500" * (_BOX_W - 2) + "\u2518"
        safe_addstr(self.stdscr, top + _BOX_H - 1, left, bot_line, border)
        for row in range(top + 1, top + _BOX_H - 1):
            safe_addstr(self.stdscr, row, left, "\u2502", border)
            safe_addstr(
                self.stdscr, row, left + _BOX_W - 1, "\u2502", border,
            )

        # Fields.
        label_col = left + 2
        input_col = left + 16
        input_w = _BOX_W - 18
        active_name = self._active_field().name
        for i, name in enumerate(_FIELD_ORDER):
            row = top + 1 + i
            if row >= top + _BOX_H - 3:
                break
            fld = self._fields[name]
            label = _FIELD_LABELS[name]
            label_attr = bg | (
                curses.A_BOLD if name == active_name else curses.A_DIM
            )
            safe_addstr(self.stdscr, row, label_col, label.ljust(13), label_attr)
            self._draw_input(fld, row, input_col, input_w, name == active_name)
            # Confidence badge for category.
            if name == FIELD_CATEGORY:
                self._draw_confidence(row, left + _BOX_W - 8)

        # Footer (instructions).
        foot_row = top + _BOX_H - 3
        msg = "Tab next  S-Tab prev  Enter save  Esc cancel  F2 batch"
        safe_addstr(
            self.stdscr, foot_row, label_col,
            msg[:_BOX_W - 4], bg | curses.A_DIM,
        )

        # Inline error for active field, just above footer.
        active = self._active_field()
        err_row = top + _BOX_H - 2
        if active.error:
            safe_addstr(
                self.stdscr, err_row, label_col,
                ("! " + active.error)[: _BOX_W - 4],
                curses.color_pair(COLOR_RED) | curses.A_BOLD,
            )
        elif self._global_error:
            safe_addstr(
                self.stdscr, err_row, label_col,
                ("! " + self._global_error)[: _BOX_W - 4],
                curses.color_pair(COLOR_RED) | curses.A_BOLD,
            )

        # Discard prompt (overlay).
        if self._discard_prompt:
            prompt = " Discard changes?  (y/N) "
            prow = top + _BOX_H // 2
            pcol = left + (_BOX_W - len(prompt)) // 2
            safe_addstr(
                self.stdscr, prow, pcol, prompt,
                curses.color_pair(COLOR_YELLOW) | curses.A_BOLD,
            )

        # Dropdown is drawn last so it overlays subsequent rows.
        if active.completer and active.completer.visible:
            dropdown_y = top + 1 + self._active_idx + 1
            dropdown_x = input_col
            dropdown_w = input_w
            max_h = _BOX_H - (dropdown_y - top) - 1
            try:
                active.completer.draw(
                    self.stdscr, dropdown_y, dropdown_x, dropdown_w, max_h,
                )
            except curses.error:
                pass

        self.stdscr.refresh()

    def _draw_input(
        self, fld: _FieldState, row: int, col: int,
        width: int, is_active: bool,
    ) -> None:
        text = fld.editor.text
        display = text[:width].ljust(width)
        attr = curses.color_pair(COLOR_POPUP_SEL) if is_active \
            else curses.color_pair(COLOR_POPUP)
        if fld.error:
            attr = curses.color_pair(COLOR_RED) | curses.A_BOLD
        safe_addstr(self.stdscr, row, col, display, attr)
        if is_active:
            cursor_col = col + min(fld.editor.cursor, width - 1)
            try:
                self.stdscr.move(row, cursor_col)
            except curses.error:
                pass

    def _draw_confidence(self, row: int, col: int) -> None:
        c = float(getattr(self.draft, "confidence", 0.0) or 0.0)
        pct = int(round(c * 100))
        label = f"({pct:>3}%)"
        if c >= 0.8:
            attr = curses.color_pair(COLOR_GREEN) | curses.A_BOLD
        elif c >= 0.5:
            attr = curses.color_pair(COLOR_YELLOW) | curses.A_BOLD
        else:
            attr = curses.color_pair(COLOR_RED) | curses.A_BOLD
        safe_addstr(self.stdscr, row, col, label, attr)


# ── CLI entry point (smoke / demo) ───────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="hl_entry_tui",
        description="Curses overlay for quick transaction entry.",
        epilog=textwrap.dedent("""\
            examples:
              hl_entry_tui --check    Verify required curses features
              hl_entry_tui --demo     Launch a stand-alone demo overlay
        """),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true",
                   help="check curses support and exit")
    g.add_argument("--demo", action="store_true",
                   help="launch interactive demo")


def _run_check() -> int:
    needed = ["KEY_BTAB", "KEY_F2", "KEY_UP", "KEY_DOWN"]
    missing = [n for n in needed if not hasattr(curses, n)]
    if missing:
        print("missing curses attributes: " + ", ".join(missing),
              file=sys.stderr)
        return 1
    print("ok")
    return 0


def _run_demo(stdscr) -> None:
    init_colors()
    curses.curs_set(1)
    from types import SimpleNamespace
    draft = SimpleNamespace(
        date=_date.today(), description="", amount=None,
        asset_account="assets:bank:checking", expense_account="",
        note="", confidence=0.0, suggested_account="",
        tags={"manual": "true"}, source_hint="manual",
    )
    pool = ["expenses:food:grocery", "expenses:food:dining",
            "expenses:utilities:electric", "expenses:transportation:fuel"]
    descs = ["Trader Joes", "Walmart", "Shell", "Target"]
    form = EntryFormUI(
        stdscr, draft,
        autocomplete_description=lambda t: [d for d in descs if t.lower() in d.lower()],
        autocomplete_account=lambda t, p: [a for a in pool if a.startswith(p) and t in a],
        autocomplete_amount=lambda d: Decimal("19.99") if d else None,
        validate_draft=lambda d: [] if d.description and d.amount else
            [("description", "Description required.")] if not d.description
            else [("amount", "Amount required.")],
        commit_draft=lambda d: ("demo", d.description, d.amount),
    )
    result = form.run()
    stdscr.clear()
    safe_addstr(stdscr, 0, 0, f"result = {result.status.value}",
                curses.A_BOLD)
    stdscr.getch()


def open_entry_modal(stdscr, journal_root, all_txns, *,
                     date_default=None, expense_default="",
                     batch=False):
    """Open the entry form modal over an existing curses screen.

    Wires draft + autocomplete + commit callbacks for hosting TUIs.
    Returns an EntryResult; the host should refresh its state on
    COMMITTED / COMMITTED_CONTINUE.
    """
    from datetime import date as _date
    from hl.hl_entry import (
        EntryDraft,
        autocomplete_account as _ac_acct,
        autocomplete_amount as _ac_amt,
        autocomplete_description as _ac_desc,
        commit_draft as _commit,
        get_index,
        validate_draft as _validate,
    )
    draft = EntryDraft(
        date=date_default or _date.today(),
        expense_account=expense_default or "",
    )
    try:
        idx = get_index(journal_root, all_txns)
    except (OSError, IOError):
        return EntryResult(status=EntryStatus.CANCELLED, draft=draft)
    form = EntryFormUI(
        stdscr, draft,
        autocomplete_description=lambda q: _ac_desc(q, idx),
        autocomplete_account=lambda q, p: _ac_acct(q, p, idx),
        autocomplete_amount=lambda d: _ac_amt(d, idx),
        validate_draft=_validate,
        commit_draft=lambda d: _commit(d, journal_root),
        batch_mode=batch,
    )
    return form.run()


def main(argv: Optional[list] = None) -> int:
    parser = _build_parser()
    _add_arguments(parser)
    args = parser.parse_args(argv)
    if args.check or not args.demo:
        return _run_check()
    try:
        curses.wrapper(_run_demo)
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
