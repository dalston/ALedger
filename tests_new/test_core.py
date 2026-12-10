import os
from decimal import Decimal
from pathlib import Path

import pytest

from aledger.core.money import Money, parse_money
from aledger.core.paths import (data_root, organization_root,
                                is_valid_organization_id)


def test_money_is_decimal_not_float():
    m = Money(Decimal("90.41"))
    assert isinstance(m.amount, Decimal)
    assert str(m) == "$90.41"


def test_money_add_same_commodity():
    assert Money(Decimal("1.00")) + Money(Decimal("2.00")) == Money(Decimal("3.00"))


def test_money_add_different_commodity_raises():
    with pytest.raises(ValueError):
        Money(Decimal("1"), "USD") + Money(Decimal("1"), "ILS")


def test_parse_money_variants():
    assert parse_money("$-90.41").amount == Decimal("-90.41")
    assert parse_money("1,234.56").amount == Decimal("1234.56")
    assert parse_money("0.01", "BTC").amount == Decimal("0.01000000")
    with pytest.raises(ValueError):
        parse_money("not-money")


def test_organization_id_validation():
    assert is_valid_organization_id("organization-1")
    assert not is_valid_organization_id("../etc")
    assert not is_valid_organization_id("/etc/passwd")
    assert not is_valid_organization_id("a b")
    assert not is_valid_organization_id("")


def test_organization_root_blocks_traversal():
    with pytest.raises(ValueError):
        organization_root("../escape")


def test_data_root_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path / "data"))
    assert data_root() == (tmp_path / "data").resolve()


def test_data_root_default(monkeypatch):
    monkeypatch.delenv("ALEDGER_DATA", raising=False)
    assert data_root() == Path.home() / ".aledger"


def test_web_token_unwritable_root_is_ephemeral_not_crash(
        monkeypatch, tmp_path, capsys):
    """Regression: /data/config PermissionError must not crash boot.
    $ALEDGER_DATA/config cannot be created when `config` is a file
    (mkdir raises) — web_token() must return a stable ephemeral
    token for this process and warn, not raise."""
    import aledger.core.config as cfg_mod
    from aledger.core.config import web_token
    monkeypatch.delenv("ALEDGER_WEB_TOKEN", raising=False)
    monkeypatch.setattr(cfg_mod, "_EPHEMERAL_TOKEN", None)
    blocked = tmp_path / "data"
    blocked.write_text("not a directory")
    t1 = web_token(root=blocked)
    t2 = web_token(root=blocked)
    assert t1 == t2 and len(t1) > 20
    assert "ephemeral" in capsys.readouterr().err.lower()
