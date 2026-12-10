"""Shared fixtures for the ledger test suite."""

import importlib.machinery
import importlib.util
import os
import sys
import textwrap

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def import_bin_script(name, filename=None):
    """Import a script from bin/ by module name, optionally specifying filename."""
    if filename is None:
        filename = name
    script_path = os.path.join(PROJECT_ROOT, 'bin', filename)
    loader = importlib.machinery.SourceFileLoader(name, script_path)
    spec = importlib.util.spec_from_loader(name, loader, origin=script_path)
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = script_path
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def project_root():
    return PROJECT_ROOT


@pytest.fixture
def sample_bank_csv(tmp_path):
    """Create a sample bank CSV with typical rows."""
    content = textwrap.dedent("""\
        Date,Description,Check_Number,Amount,Balance,Order
        01/15/2026,Debit Card - Sig Walmart BENTONVILLE AR,,"-$90.41","$1,234.56",0
        01/16/2026,ACH Deposit - ACME CORP Payroll,,$3500.00,"$4,734.56",1
        01/17/2026,Debit Card - SHELL   OIL  Station,,"-$42.00","$4,692.56",2
        01/17/2026,Debit Card - Amazon.com*MK  Seattle WA,,"-$25.99","$4,666.57",3
        01/18/2026,Debit Card - Sig  Kroger  Store 123,,"-$67.30","$4,599.27",4
        01/19/2026,Debit Card - CHICK-FIL-A #01234,,"-$12.50","$4,586.77",5
        01/20/2026,Transfer - Zelle  to  Jane Doe,,"-$100.00","$4,486.77",6
    """)
    csv_path = tmp_path / "bank_export.csv"
    csv_path.write_text(content)
    return str(csv_path)


@pytest.fixture
def sample_bank_csv_duplicate(tmp_path):
    """Create a CSV with duplicates for merge/dedup testing."""
    content = textwrap.dedent("""\
        Date,Description,Check_Number,Amount,Balance,Order
        01/15/2026,Debit Card - Sig Walmart BENTONVILLE AR,,"-$90.41","$1,234.56",0
        01/16/2026,ACH Deposit - ACME CORP Payroll,,$3500.00,"$4,734.56",1
        01/15/2026,Debit Card - Sig Walmart BENTONVILLE AR,,"-$90.41","$1,234.56",2
        01/17/2026,Debit Card - SHELL OIL Station,,"-$42.00","$4,692.56",3
    """)
    csv_path = tmp_path / "bank_dup.csv"
    csv_path.write_text(content)
    return str(csv_path)


@pytest.fixture
def sample_journal(tmp_path):
    """Create a minimal hledger journal with test transactions."""
    content = textwrap.dedent("""\
        2026-01-15 Debit Card - Sig Walmart BENTONVILLE AR
            assets:bank:prosperity:YMaximum-x0697         $-90.41
            expenses:food:grocery                          $90.41

        2026-01-16 ACH Deposit - ACME CORP Payroll
            assets:bank:prosperity:YMaximum-x0697         $3500.00
            income:salary                                 $-3500.00

        2026-01-17 Debit Card - SHELL OIL Station
            assets:bank:prosperity:YMaximum-x0697         $-42.00
            expenses:transportation:fuel                   $42.00

        2026-01-17 Debit Card - Amazon.com*MK Seattle WA
            assets:bank:prosperity:YMaximum-x0697         $-25.99
            expenses:shopping:online                       $25.99

        2026-01-18 Debit Card - Sig Kroger Store 123
            assets:bank:prosperity:YMaximum-x0697         $-67.30
            expenses:food:grocery                          $67.30

        2026-01-19 Debit Card - CHICK-FIL-A #01234
            assets:bank:prosperity:YMaximum-x0697         $-12.50
            expenses:food:dining                           $12.50

        2026-01-20 Transfer - Zelle to Jane Doe
            assets:bank:prosperity:YMaximum-x0697         $-100.00
            transfers:zelle                                $100.00
    """)
    journal_path = tmp_path / "test.journal"
    journal_path.write_text(content)
    return str(journal_path)


@pytest.fixture
def sample_rules_file(tmp_path):
    """Create a sample hledger rules file with both single and multi-line rules."""
    content = textwrap.dedent("""\
        # prosperity bank CSV rules
        skip 1
        fields Date, Description, Check_Number, Amount, Balance, Order
        date-format %m/%d/%Y
        currency $
        account1 assets:bank:prosperity:YMaximum-x0697
        account2 expenses:uncategorized

        if Walmart
          account2 expenses:food:grocery

        if Kroger
          account2 expenses:food:grocery

        if CHICK-FIL-A
          account2 expenses:food:dining

        if
        SHELL
        Exxon
        Chevron
          account2 expenses:transportation:fuel

        if Amazon
          account2 expenses:shopping:online

        if Zelle
          account2 transfers:zelle
    """)
    rules_path = tmp_path / "test.rules"
    rules_path.write_text(content)
    return str(rules_path)


@pytest.fixture
def sample_latest_file(tmp_path):
    """Create a .latest tracking file."""
    content = "2026-01-20\n2026-01-20\n2026-01-19\n"
    latest_path = tmp_path / ".latest.bank_export.csv"
    latest_path.write_text(content)
    return str(latest_path)
