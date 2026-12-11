"""ops.templates — `aledger template list|add|apply|delete`.

A template is a named, reusable transaction shape stored per
organization in <org>/config/templates.json (0600):
{name: {description, account, amount, from_account, tags}}.
`apply NAME --date D --yes` writes it through
entry.logic.add_transaction, so journal backup/undo/balance rules
are exactly the manual-entry rules. Amounts are Decimal strings,
validated by entry.journal_text at add time and again at apply.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.paths import organization_root
from ..entry import logic as entry_logic
from ..entry.journal_text import (parse_amount, parse_entry_date,
                                  validate_account,
                                  validate_description, validate_tag)

__all__ = ["templates_path", "add_template", "list_templates",
           "delete_template", "apply_template"]

_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def templates_path(organization: str,
                   root: Path | None = None) -> Path:
    try:
        base = organization_root(organization, root)
    except ValueError as exc:
        raise AledgerError("bad-organization", str(exc)) from exc
    return base / "config" / "templates.json"


def _load(organization: str, root: Path | None) -> dict:
    path = templates_path(organization, root)
    if not path.is_file():
        return {"templates": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data.get("templates"), dict):
            raise ValueError("missing 'templates' object")
    except (ValueError, AttributeError) as exc:
        raise AledgerError("bad-config",
                           f"corrupt {path}: {exc}",
                           hint="fix or remove the file; it is "
                                "never overwritten automatically")
    return data


def _save(organization: str, root: Path | None, data: dict) -> None:
    atomic_write(templates_path(organization, root),
                 json.dumps(data, indent=2, sort_keys=True) + "\n")


def _check_name(name: str) -> str:
    if not _NAME.match(name or ""):
        raise AledgerError(
            "usage", f"invalid template name {name!r} "
            "(slug: letters, digits, '-', '_')")
    return name


def _validate_shape(shape: dict) -> dict:
    """Validate/normalize one template shape (add + apply)."""
    description = validate_description(shape.get("description"))
    account = shape.get("account")
    validate_account(account)
    from_account = shape.get("from_account") \
        or entry_logic.DEFAULT_FROM_ACCOUNT
    validate_account(from_account)
    if account == from_account:
        raise AledgerError("bad-input",
                           "account and from-account must differ")
    amount = parse_amount(shape.get("amount"))
    tags = [validate_tag(t) for t in shape.get("tags") or ()]
    return {"description": description, "account": account,
            "amount": str(amount), "from_account": from_account,
            "tags": tags}


def add_template(organization: str, name: str, *,
                 description, account, amount,
                 from_account=None, tags=(), force: bool = False,
                 root: Path | None = None) -> dict:
    _check_name(name)
    shape = _validate_shape({
        "description": description, "account": account,
        "amount": amount, "from_account": from_account,
        "tags": list(tags)})
    data = _load(organization, root)
    if name in data["templates"] and not force:
        raise AledgerError(
            "bad-input", f"template {name!r} already exists",
            hint="delete it first or re-run with --force")
    data["templates"][name] = shape
    _save(organization, root, data)
    return {"name": name, **shape}


def list_templates(organization: str,
                   root: Path | None = None) -> list[dict]:
    data = _load(organization, root)
    return [{"name": name, **shape}
            for name, shape in sorted(data["templates"].items())]


def delete_template(organization: str, name: str,
                    root: Path | None = None) -> dict:
    _check_name(name)
    data = _load(organization, root)
    if name not in data["templates"]:
        raise AledgerError("not-found", f"no template {name!r}",
                           hint="see `aledger template list`")
    del data["templates"][name]
    _save(organization, root, data)
    return {"name": name, "deleted": True}


def apply_template(organization: str, name: str, date=None,
                   root: Path | None = None) -> dict:
    """Write the template as a transaction. CLI owns --yes.
    `root` is accepted for symmetry; entry.logic resolves the
    organization from $ALEDGER_DATA, so a non-default root must
    match the environment (tests set ALEDGER_DATA)."""
    _check_name(name)
    if date is not None:
        parse_entry_date(date)  # validate before touching journal
    data = _load(organization, root)
    shape = data["templates"].get(name)
    if shape is None:
        raise AledgerError("not-found", f"no template {name!r}",
                           hint="see `aledger template list`")
    shape = _validate_shape(shape)  # store is never trusted
    result = entry_logic.add_transaction(
        organization, description=shape["description"],
        account=shape["account"], amount=shape["amount"],
        date=date, from_account=shape["from_account"],
        tags=shape["tags"])
    return {"name": name, **result}
