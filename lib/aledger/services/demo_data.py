"""services.demo_data — synthetic Demo dataset generator.

Family of 5 (2 adults, 3 young kids), van + car, mortgage,
Dallas, TX area flavour. Rolling 6 months ending the current
month so dashboards always look alive; deterministic for a
given end month (fixed seed, amounts vary by month index
only), so reset within a month is byte-identical/idempotent.
All people/merchants/amounts synthetic. Decimal only.
"""
from __future__ import annotations

import csv
import io
import random
from datetime import date
from decimal import Decimal

__all__ = ["demo_files", "month_range"]

CENT = Decimal("0.01")
GROSS = Decimal("14583.33")       # $175,000 / 12
NET_PAY = Decimal("9389.37")
MORTGAGE = Decimal("2000.00")

BUDGET = [
    ("expenses:housing:mortgage", "2000.00"),
    ("expenses:food:grocery", "1150.00"),
    ("expenses:food:dining", "350.00"),
    ("expenses:utilities:electric", "180.00"),
    ("expenses:utilities:water", "75.00"),
    ("expenses:utilities:internet", "79.99"),
    ("expenses:utilities:phone", "120.00"),
    ("expenses:auto:fuel:van", "200.00"),
    ("expenses:auto:fuel:car", "140.00"),
    ("expenses:auto:maintenance", "100.00"),
    ("expenses:insurance:auto", "185.00"),
    ("expenses:insurance:home", "145.00"),
    ("expenses:kids:childcare", "650.00"),
    ("expenses:kids:activities", "300.00"),
    ("expenses:kids:education", "150.00"),
    ("expenses:health:medical", "120.00"),
    ("expenses:giving", "500.00"),
]

RULES = """# Demo rules -- hledger CSV rules for Prosperity Bank export.
# Synthetic demo data only (family of 5, Dallas, TX area).
fields date, description, check_number, amount, balance, order, category
date-format %m/%d/%Y
decimal-mark .
currency $
account1 assets:bank:checking
account2 expenses:uncategorized

if EXAMPLE CORP PAYROLL
 account2 income:salary

if EXAMPLE BANK MORTGAGE
 account2 expenses:housing:mortgage

if WALMART|COSTCO|KROGER|TOM THUMB
 account2 expenses:food:grocery

if CHIPOTLE|CHICK-FIL-A|WHATABURGER
 account2 expenses:food:dining

if SHELL
 account2 expenses:auto:fuel:van

if CHEVRON|QUIKTRIP
 account2 expenses:auto:fuel:car

if TXU ENERGY
 account2 expenses:utilities:electric

if CITY OF DALLAS WATER
 account2 expenses:utilities:water

if SPECTRUM
 account2 expenses:utilities:internet

if VERIZON
 account2 expenses:utilities:phone

if STATE FARM
 account2 expenses:insurance:auto

if DALLAS ZOO|PEROT MUSEUM
 account2 expenses:kids:activities

if LITTLE LEARNERS
 account2 expenses:kids:childcare
"""


def month_range(end: date, count: int = 6) -> list[tuple[int, int]]:
    """[(year, month)...] oldest..end month inclusive."""
    out, year, month = [], end.year, end.month
    for _ in range(count):
        out.append((year, month))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return list(reversed(out))


def _usd(amount: Decimal) -> str:
    sign = "-" if amount < 0 else ""
    return f"${sign}{abs(amount):,.2f}"


def _txn(day: date, desc: str, postings, note: str = "",
         tags: str = "") -> tuple[date, str, list, str]:
    return day, desc, postings, note


def _generate(end: date):
    rng = random.Random(20260101)
    months = month_range(end)
    txns = []

    def add(year, month, day, desc, postings, csv_desc=None,
            note=""):
        txns.append((date(year, month, day), desc, postings,
                     csv_desc or desc, note))

    def spend(year, month, day, desc, account, amount,
              csv_desc=None, note=""):
        add(year, month, day, desc,
            [("assets:bank:checking", -amount),
             (account, amount)], csv_desc, note)

    def cents(lo, hi):
        return (Decimal(rng.randint(lo, hi)) / 100).quantize(CENT)

    y0, m0 = months[0]
    add(y0, m0, 1, "Opening balances", [
        ("assets:bank:checking", Decimal("8500.00")),
        ("assets:bank:savings", Decimal("12000.00")),
        ("assets:cash", Decimal("200.00")),
        ("assets:retirement:401k", Decimal("45000.00")),
        ("equity:opening-balances", Decimal("-65700.00"))],
        csv_desc=None)
    grocery = [("WALMART SUPERCENTER #4521", 36000, 46000),
               ("COSTCO WHOLESALE #1187", 27000, 36000),
               ("KROGER #0314", 17000, 26000),
               ("TOM THUMB #2570", 15000, 24000)]
    dining = [("CHIPOTLE MEXICAN GRILL", 4500, 7000),
              ("CHICK-FIL-A #02311", 3500, 5500),
              ("WHATABURGER #1042", 3000, 5200)]
    electric_base = [165, 155, 145, 150, 175, 205]
    maintenance = {1: ("DISCOUNT TIRE", "284.50", "van"),
                   3: ("FIRESTONE COMPLETE AUTO CARE", "176.25",
                       "car"),
                   4: ("DISCOUNT TIRE", "118.00", "van"),
                   5: ("DALLAS AUTO REPAIR", "92.40", "car")}
    for idx, (year, month) in enumerate(months):
        add(year, month, 1, "EXAMPLE CORP PAYROLL - SALARY", [
            ("assets:bank:checking", NET_PAY),
            ("assets:retirement:401k", Decimal("1458.33")),
            ("expenses:tax:federal", Decimal("2200.00")),
            ("expenses:tax:social-security", Decimal("904.17")),
            ("expenses:tax:medicare", Decimal("211.46")),
            ("expenses:health:insurance-premium",
             Decimal("420.00")),
            ("income:salary", -GROSS)],
            csv_desc="EXAMPLE CORP PAYROLL")
        spend(year, month, 3, "EXAMPLE BANK MORTGAGE",
              "expenses:housing:mortgage", MORTGAGE,
              note="Demo mortgage, Dallas, TX area home")
        for i, (merchant, lo, hi) in enumerate(grocery):
            spend(year, month, [4, 12, 21, 25][i], merchant,
                  "expenses:food:grocery", cents(lo, hi))
        for day, vehicle, merchant in [
                (7, "van", "SHELL #77412"),
                (20, "van", "SHELL #77412"),
                (9, "car", "CHEVRON #20981"),
                (23, "car", "QUIKTRIP #0891")]:
            spend(year, month, day, merchant,
                  f"expenses:auto:fuel:{vehicle}",
                  cents(8800, 11200) if vehicle == "van"
                  else cents(5200, 7400))
        for i, (merchant, lo, hi) in enumerate(dining):
            spend(year, month, [6, 15, 26][i], merchant,
                  "expenses:food:dining", cents(lo, hi))
        spend(year, month, 8, "COMMUNITY CHURCH - GIVING",
              "expenses:giving", Decimal("500.00"))
        electric = (Decimal(electric_base[idx])
                    + cents(-1000, 1500)).quantize(CENT)
        spend(year, month, 8, "TXU ENERGY - ELECTRIC",
              "expenses:utilities:electric", electric,
              csv_desc="TXU ENERGY")
        spend(year, month, 10, "CITY OF DALLAS WATER",
              "expenses:utilities:water", cents(6200, 8400))
        spend(year, month, 12, "SPECTRUM INTERNET",
              "expenses:utilities:internet", Decimal("79.99"))
        spend(year, month, 14, "VERIZON WIRELESS",
              "expenses:utilities:phone", Decimal("120.00"))
        add(year, month, 5, "STATE FARM INSURANCE", [
            ("assets:bank:checking", Decimal("-385.00")),
            ("expenses:insurance:auto", Decimal("185.00")),
            ("expenses:insurance:home", Decimal("145.00")),
            ("expenses:insurance:life", Decimal("55.00"))])
        # Three young kids: childcare, activities, education.
        spend(year, month, 2, "LITTLE LEARNERS CHILDCARE",
              "expenses:kids:childcare", Decimal("650.00"),
              note="Demo: three young kids")
        spend(year, month, 18,
              "DALLAS ZOO" if idx % 2 == 0 else "PEROT MUSEUM",
              "expenses:kids:activities", cents(4500, 9000))
        spend(year, month, 19, "DALLAS ISD - SCHOOL SUPPLIES",
              "expenses:kids:education", cents(4000, 11000))
        spend(year, month, 16, "CVS PHARMACY #07731",
              "expenses:health:pharmacy", cents(2500, 8000))
        spend(year, month, 22, "AMAZON MKTPLACE",
              "expenses:household", cents(3500, 12000))
        if idx in maintenance:
            merchant, amount, vehicle = maintenance[idx]
            spend(year, month, 17, merchant,
                  "expenses:auto:maintenance", Decimal(amount),
                  note=f"Demo {vehicle} maintenance")
        add(year, month, 28, "Transfer to savings", [
            ("assets:bank:checking", Decimal("-1000.00")),
            ("assets:bank:savings", Decimal("1000.00"))],
            csv_desc="ONLINE TRANSFER TO SAVINGS")
        # One uncategorized row per month: Assign demo queue.
        spend(year, month, 24, "UNKNOWN MERCHANT XYZ",
              "expenses:uncategorized", cents(1500, 4500))
    txns.sort(key=lambda t: t[0])
    return months, txns


def _journal_text(months, txns) -> str:
    start = date(months[0][0], months[0][1], 1)
    end_y, end_m = months[-1]
    lines = [
        "; Demo organization -- synthetic data only.",
        "; Family of 5 (3 young kids), van + car, mortgage,",
        "; Dallas, TX area. Reset: aledger demo reset --yes",
        f"; Period: {start.isoformat()} to "
        f"{end_y}-{end_m:02d} (rolling 6 months).",
        "account assets:bank:checking",
        "account assets:bank:savings",
        "account expenses:housing:mortgage",
        "account expenses:auto:fuel:van",
        "account expenses:auto:fuel:car",
        "account expenses:kids:childcare",
        ""]
    for day, desc, postings, _csv, note in txns:
        lines.append(f"{day.isoformat()} * {desc}")
        if note:
            lines.append(f"    # NOTE: {note}")
        for account, amount in postings:
            lines.append(f"    {account:<42} {_usd(amount)}")
        lines.append("")
    return "\n".join(lines)


def _csv_text(month_txns, balance) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["date", "description", "check_number",
                     "amount", "balance", "order", "category"])
    for order, (day, _desc, postings, csv_desc, _note) in \
            enumerate(month_txns, 1):
        checking = sum(a for acct, a in postings
                       if acct == "assets:bank:checking")
        if checking == 0 or csv_desc is None:
            continue
        balance += checking
        writer.writerow([
            day.strftime("%m/%d/%Y"), csv_desc, "",
            f"{checking:.2f}", f"{balance:.2f}", order, ""])
    return out.getvalue()


def demo_files(end: date | None = None) -> dict[str, str]:
    """{relative path under org root: text} for the Demo org."""
    end = end or date.today()
    months, txns = _generate(end)
    files = {
        "journal/main.journal": _journal_text(months, txns),
        "journal/budget.journal": (
            "; Demo monthly budget (synthetic).\n~ monthly\n"
            + "".join(f"    {acct:<42} {_usd(Decimal(amt))}\n"
                      for acct, amt in BUDGET)),
        "rules/prosperity.rules": RULES,
    }
    balance = Decimal("8500.00")
    for year, month in months:
        month_txns = [t for t in txns
                      if t[0].year == year and t[0].month == month]
        files[f"import/prosperity-{year}-{month:02d}.csv"] = \
            _csv_text(month_txns, balance)
        balance += sum(a for _d, _x, postings, csv_desc, _n
                       in month_txns if csv_desc
                       for acct, a in postings
                       if acct == "assets:bank:checking")
    return files
