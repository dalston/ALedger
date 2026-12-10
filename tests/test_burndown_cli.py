"""CLI tests for ``hl report burndown``.

These tests stub :func:`hl.hl_burndown.fetch_budget_csv` so the real
``hledger`` binary is never invoked, keeping them deterministic and
offline.  ``date.today()`` is also pinned via monkeypatching so pace
math is reproducible.
"""

import csv
import io
import sys
from datetime import date

import pytest

PROJECT_LIB = __import__("os").path.join(
    __import__("os").path.dirname(__import__("os").path.dirname(__file__)),
    "lib",
)
if PROJECT_LIB not in sys.path:
    sys.path.insert(0, PROJECT_LIB)

from hl import hl_burndown, hl_report  # noqa: E402


# Synthetic hledger ``bal --budget -O csv`` output for 2026-04.
# Three categories with varying pace ratios so each colour band is
# exercised.
FAKE_CSV = (
    '"Account","2026-04 actual","2026-04 budget"\n'
    '"expenses:food:grocery","$300.00","$1000.00"\n'
    '"expenses:food:dining","$210.00","$300.00"\n'
    '"expenses:utilities:electric","$200.00","$100.00"\n'
    '"Total:","$710.00","$1400.00"\n'
)


@pytest.fixture
def stub_fetch(monkeypatch):
    """Replace fetch_budget_csv + date.today with deterministic stubs."""

    def _fake_fetch(journal, month, **_):
        return FAKE_CSV

    class _FixedDate(date):
        @classmethod
        def today(cls):
            # Day 15 of April 2026 → exactly half elapsed (30-day month).
            return date(2026, 4, 15)

    monkeypatch.setattr(hl_burndown, "fetch_budget_csv", _fake_fetch)
    monkeypatch.setattr(hl_burndown, "date", _FixedDate)
    # Avoid auto-detection complaints from _run_burndown.
    monkeypatch.setattr(hl_report, "_detect_journal", lambda: "fake.journal")


def _run(argv, *, isatty=False, capsys=None, monkeypatch=None):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: isatty)
    rc = hl_report.main(["burndown", *argv])
    out, err = capsys.readouterr()
    return rc, out, err


def test_csv_output_when_piped(stub_fetch, capsys, monkeypatch):
    rc, out, _ = _run(
        ["--month", "2026-04"], isatty=False,
        capsys=capsys, monkeypatch=monkeypatch,
    )
    assert rc == 0
    reader = csv.DictReader(io.StringIO(out))
    rows = {r["account"]: r for r in reader}
    assert set(rows) == {
        "expenses:food:grocery",
        "expenses:food:dining",
        "expenses:utilities:electric",
    }
    grocery = rows["expenses:food:grocery"]
    assert grocery["spent"] == "300.00"
    assert grocery["budget"] == "1000.00"
    assert grocery["days_elapsed"] == "15"
    assert grocery["days_in_month"] == "30"
    # 300 / (1000 * 15/30) = 0.6
    assert grocery["pace"].startswith("0.6")
    # projected = 300 * 30/15 = 600
    assert grocery["projected_eom"] == "600.00"
    assert grocery["overshoot"] == "0.00"


def test_table_output_on_tty(stub_fetch, capsys, monkeypatch):
    rc, out, _ = _run(
        ["--month", "2026-04"], isatty=True,
        capsys=capsys, monkeypatch=monkeypatch,
    )
    assert rc == 0
    assert "Burn-down for 2026-04" in out
    assert "(day 15 of 30)" in out
    assert "expenses:food:grocery" in out
    assert "Account" in out and "Pace" in out


def test_category_prefix_filter(stub_fetch, capsys, monkeypatch):
    rc, out, _ = _run(
        ["--month", "2026-04", "--category", "expenses:food"],
        isatty=False, capsys=capsys, monkeypatch=monkeypatch,
    )
    assert rc == 0
    accounts = [r["account"] for r in csv.DictReader(io.StringIO(out))]
    assert accounts == [
        "expenses:food:dining",
        "expenses:food:grocery",
    ]


def test_threshold_filter_excludes_below(stub_fetch, capsys, monkeypatch):
    # Threshold 200% → only electric (pace 4.0) survives;
    # dining (pace 1.4) and grocery (pace 0.6) drop off.
    rc, out, _ = _run(
        ["--month", "2026-04", "--threshold", "200"],
        isatty=False, capsys=capsys, monkeypatch=monkeypatch,
    )
    assert rc == 0
    accounts = [r["account"] for r in csv.DictReader(io.StringIO(out))]
    assert accounts == ["expenses:utilities:electric"]


def test_invalid_month_exits(stub_fetch, capsys, monkeypatch):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    with pytest.raises(SystemExit):
        hl_report.main(["burndown", "--month", "not-a-month"])
