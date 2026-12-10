"""Template store for quick data entry.

Persists named transaction templates at ``etc/templates.yaml`` (or the
path indicated by ``$HL_TEMPLATES_PATH``).  Templates capture the
re-usable parts of a transaction (description, amount, accounts, note,
tags, optional default day-of-month) — but not a date, since templates
are date-less and the date is supplied at apply time.

YAML schema (one mapping per template name)::

    monthly-rent:
      description: "ACME Property Mgmt - Rent"
      amount: "1850.00"
      expense_account: "expenses:housing:mortgage"
      asset_account: "assets:bank:checking"
      note: ""
      tags:
        manual: "true"
        source: "manual"
      default_day_of_month: 1

``Decimal`` amounts are stored as strings to round-trip cleanly through
PyYAML.

Stdlib + PyYAML (already required by :mod:`hl.hl_atomic`).  No new
dependencies.
"""
from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import date as _date
from decimal import Decimal, InvalidOperation
from typing import Optional

from hl.hl_atomic import atomic_write_yaml
from hl.hl_entry import (
    DEFAULT_ASSET_ACCOUNT,
    DEFAULT_EXPENSE_ACCOUNT,
    EntryDraft,
)

logger = logging.getLogger(__name__)

__all__ = [
    "Template",
    "default_path",
    "load",
    "save",
    "add_from_draft",
    "delete",
    "list_names",
    "apply",
    "TemplateError",
]


class TemplateError(Exception):
    """Raised on malformed template data or missing template names."""


@dataclass
class Template:
    name: str
    description: str = ""
    amount: Optional[Decimal] = None
    expense_account: str = DEFAULT_EXPENSE_ACCOUNT
    asset_account: str = DEFAULT_ASSET_ACCOUNT
    note: str = ""
    tags: dict = field(
        default_factory=lambda: {"manual": "true", "source": "manual"}
    )
    default_day_of_month: Optional[int] = None


# ── Path resolution ─────────────────────────────────────────────────────


def _project_root() -> str:
    env = os.environ.get("HL_PROJECT_ROOT")
    if env and os.path.isdir(env):
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    if os.path.isfile(os.path.join(candidate, "main.journal")):
        return candidate
    return os.getcwd()


def default_path() -> str:
    """Return the templates YAML path (env override → project etc/)."""
    env = os.environ.get("HL_TEMPLATES_PATH")
    if env:
        return env
    return os.path.join(_project_root(), "etc", "templates.yaml")


# ── Serialization helpers ───────────────────────────────────────────────


def _template_to_dict(t: Template) -> dict:
    d = asdict(t)
    d.pop("name", None)
    if t.amount is None:
        d["amount"] = None
    else:
        d["amount"] = format(t.amount, "f")
    return d


def _dict_to_template(name: str, raw: dict) -> Template:
    if not isinstance(raw, dict):
        raise TemplateError(
            f"template {name!r}: expected mapping, got {type(raw).__name__}"
        )
    amount_raw = raw.get("amount")
    amount: Optional[Decimal]
    if amount_raw is None or amount_raw == "":
        amount = None
    else:
        try:
            amount = Decimal(str(amount_raw))
        except InvalidOperation as exc:
            raise TemplateError(
                f"template {name!r}: invalid amount {amount_raw!r}"
            ) from exc

    dom_raw = raw.get("default_day_of_month")
    if dom_raw in (None, ""):
        dom = None
    else:
        try:
            dom = int(dom_raw)
        except (TypeError, ValueError) as exc:
            raise TemplateError(
                f"template {name!r}: invalid default_day_of_month "
                f"{dom_raw!r}"
            ) from exc
        if not 1 <= dom <= 31:
            raise TemplateError(
                f"template {name!r}: default_day_of_month {dom} "
                "out of range 1..31"
            )

    tags_raw = raw.get("tags") or {}
    if not isinstance(tags_raw, dict):
        raise TemplateError(
            f"template {name!r}: tags must be a mapping"
        )
    tags = {str(k): str(v) for k, v in tags_raw.items()}

    return Template(
        name=name,
        description=str(raw.get("description") or ""),
        amount=amount,
        expense_account=str(
            raw.get("expense_account") or DEFAULT_EXPENSE_ACCOUNT
        ),
        asset_account=str(
            raw.get("asset_account") or DEFAULT_ASSET_ACCOUNT
        ),
        note=str(raw.get("note") or ""),
        tags=tags,
        default_day_of_month=dom,
    )


# ── CRUD ────────────────────────────────────────────────────────────────


def load(path: Optional[str] = None) -> dict:
    """Load templates from *path*.  Missing file → empty dict.

    Raises :class:`TemplateError` on malformed YAML or schema errors.
    """
    p = path or default_path()
    if not os.path.isfile(p):
        return {}
    try:
        import yaml  # PyYAML is a project dependency.
    except ImportError as exc:  # pragma: no cover
        raise TemplateError("PyYAML is required for templates") from exc
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as exc:
        raise TemplateError(f"Failed to read {p}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise TemplateError(
            f"{p}: top-level YAML must be a mapping of name → template"
        )
    out: dict = {}
    for name, raw in data.items():
        out[str(name)] = _dict_to_template(str(name), raw)
    return out


def save(templates: dict, path: Optional[str] = None) -> None:
    """Atomically write *templates* (dict[name → Template]) to *path*."""
    p = path or default_path()
    payload: dict = {}
    for name, tpl in sorted(templates.items()):
        if not isinstance(tpl, Template):
            raise TemplateError(
                f"save(): expected Template for {name!r}, "
                f"got {type(tpl).__name__}"
            )
        payload[name] = _template_to_dict(tpl)
    os.makedirs(os.path.dirname(os.path.abspath(p)) or ".", exist_ok=True)
    atomic_write_yaml(p, payload)


def list_names(path: Optional[str] = None) -> list:
    return sorted(load(path).keys())


def delete(name: str, path: Optional[str] = None) -> bool:
    """Remove template *name*.  Returns True if deleted, False if absent."""
    templates = load(path)
    if name not in templates:
        return False
    del templates[name]
    save(templates, path)
    return True


def add_from_draft(
    draft: EntryDraft,
    name: str,
    *,
    default_day_of_month: Optional[int] = None,
    path: Optional[str] = None,
) -> Template:
    """Build a Template from an EntryDraft and persist it.  Overwrites
    any existing template with the same name."""
    if not name or not name.strip():
        raise TemplateError("Template name must be non-empty")
    tpl = Template(
        name=name.strip(),
        description=draft.description.strip(),
        amount=draft.amount,
        expense_account=draft.expense_account.strip()
        or DEFAULT_EXPENSE_ACCOUNT,
        asset_account=draft.asset_account.strip()
        or DEFAULT_ASSET_ACCOUNT,
        note=draft.note or "",
        tags=dict(draft.tags or {}),
        default_day_of_month=default_day_of_month,
    )
    templates = load(path)
    templates[tpl.name] = tpl
    save(templates, path)
    return tpl


# ── Apply ───────────────────────────────────────────────────────────────


def _resolve_date(
    tpl: Template,
    *,
    today: Optional[_date] = None,
    target_date: Optional[_date] = None,
    day_of_month: Optional[int] = None,
) -> _date:
    if target_date is not None:
        return target_date
    today = today or _date.today()
    dom = day_of_month if day_of_month is not None else tpl.default_day_of_month
    if dom is None:
        return today
    import calendar
    year, month = today.year, today.month
    last_day = calendar.monthrange(year, month)[1]
    dom = max(1, min(int(dom), last_day))
    return _date(year, month, dom)


def apply(
    name: str,
    *,
    today: Optional[_date] = None,
    target_date: Optional[_date] = None,
    day_of_month: Optional[int] = None,
    path: Optional[str] = None,
) -> EntryDraft:
    """Materialize template *name* into an :class:`EntryDraft`.

    Date resolution: explicit *target_date* wins, else
    *day_of_month* (or the template's ``default_day_of_month``) of the
    current month, else today.

    Raises :class:`TemplateError` if the template is unknown.
    """
    templates = load(path)
    tpl = templates.get(name)
    if tpl is None:
        raise TemplateError(f"No template named {name!r}")
    d = _resolve_date(
        tpl,
        today=today,
        target_date=target_date,
        day_of_month=day_of_month,
    )
    draft = EntryDraft(
        date=d,
        description=tpl.description,
        amount=tpl.amount,
        asset_account=tpl.asset_account or DEFAULT_ASSET_ACCOUNT,
        expense_account=tpl.expense_account or DEFAULT_EXPENSE_ACCOUNT,
        note=tpl.note,
        tags=dict(tpl.tags or {"manual": "true", "source": "manual"}),
    )
    return draft
