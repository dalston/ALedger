import pytest

from aledger.auth import ACL, AccessDenied
from aledger.currency import StaticRates, convert
from aledger.core.money import Money
from decimal import Decimal
from aledger.plugins import register, get, list_plugins


def test_acl_deny_by_default():
    acl = ACL()
    assert not acl.can("alice", "organization-1", "read")
    with pytest.raises(AccessDenied):
        acl.require("alice", "organization-1", "read")


def test_acl_roles():
    acl = ACL()
    acl.grant("alice", "organization-1", "viewer")
    acl.grant("bob", "organization-1", "editor")
    acl.grant("carol", "organization-1", "owner")
    assert acl.can("alice", "organization-1", "read")
    assert not acl.can("alice", "organization-1", "write")
    assert acl.can("bob", "organization-1", "write")
    assert not acl.can("bob", "organization-1", "manage")
    assert acl.can("carol", "organization-1", "manage")


def test_acl_cross_organization_denial():
    acl = ACL()
    acl.grant("alice", "organization-1", "owner")
    # Owner of organization-1 has NO access to organization-2.
    assert not acl.can("alice", "organization-2", "read")
    with pytest.raises(AccessDenied):
        acl.require("alice", "organization-2", "read")


def test_acl_bad_role():
    acl = ACL()
    with pytest.raises(ValueError):
        acl.grant("alice", "organization-1", "superuser")


def test_currency_convert_display_only():
    m = Money(Decimal("100"), "USD")
    out = convert(m, "ILS")
    assert out.commodity == "ILS"
    assert out.amount == Decimal("365.00")
    # Input untouched.
    assert m.amount == Decimal("100") and m.commodity == "USD"


def test_currency_same_commodity():
    m = Money(Decimal("5"), "BTC")
    assert convert(m, "BTC") == m


def test_currency_unknown_rate_raises():
    with pytest.raises(ValueError, match="no rate"):
        convert(Money(Decimal("1"), "USD"), "XXX")


def test_plugins_registry():
    register("reporter", "test-reporter", lambda txns: "ok")
    assert get("reporter", "test-reporter")([]) == "ok"
    assert "test-reporter" in list_plugins("reporter")["reporter"]
    with pytest.raises(KeyError):
        get("reporter", "no-such-plugin")
    with pytest.raises(ValueError):
        register("nope", "x", lambda: None)
