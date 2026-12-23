#!/usr/bin/env python3
"""Generate synthetic ALedger example data (pure stdlib, Decimal only).

Regenerates, deterministically (seeded):
  - 2026.journal            (hledger journal, Jan-Jun 2026)
  - prosperity-2026-0X.csv  (Prosperity Bank CSV exports, Jan-Jun)
  - prosperity.rules        (hledger CSV rules)
  - budget-2026.journal     (monthly periodic budget)

All people, merchants, accounts and amounts are synthetic.
No float is used for money: amounts are Decimal, built from integer cents
via random.randint on cent ranges.

Usage:
    python3 generate_data_example.py --out /tmp/aledger-data/data-example

The script verifies, before writing anything is reported as OK:
  * every journal transaction balances to zero (per commodity, with
    @-cost postings counted at their USD cost), and
  * every CSV row matches a journal checking posting, and each CSV
    file's running balance column is internally consistent.
"""

import argparse
import csv
import random
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

# ---------------------------------------------------------------- constants
SEED = 20260101
GROSS = Decimal("14583.33")          # $175,000 / 12
FEDERAL_TAX = Decimal("2200.00")
SOCIAL_SECURITY = Decimal("904.17")  # 6.2% of gross
MEDICARE = Decimal("211.46")         # 1.45% of gross
K401 = Decimal("1458.33")            # 10% of gross
HEALTH_PREMIUM = Decimal("420.00")
NET_PAY = GROSS - FEDERAL_TAX - SOCIAL_SECURITY - MEDICARE - K401 - HEALTH_PREMIUM
assert NET_PAY == Decimal("9389.37")

MORTGAGE = Decimal("2000.00")
SAVINGS_TRANSFER = Decimal("2000.00")
GIVING = Decimal("500.00")
SUBSCRIPTIONS = Decimal("84.44")     # 15.49+11.99+14.99+13.99+2.99+24.99
INSURANCE_AUTO = Decimal("185.00")
INSURANCE_HOME = Decimal("145.00")
INSURANCE_LIFE = Decimal("55.00")
INTERNET = Decimal("79.99")
PHONE = Decimal("120.00")

OPENING_CHECKING = Decimal("8500.00")
OPENING_SAVINGS = Decimal("12000.00")
OPENING_CASH = Decimal("200.00")
OPENING_ILS = Decimal("1000")        # in ILS (shekels)
OPENING_BTC = Decimal("0.02")
OPENING_401K = Decimal("45000.00")

# Budget (monthly) -- totals near actuals; see budget-2026.journal.
BUDGET = [
    ("expenses:housing:mortgage", Decimal("2000.00")),
    ("expenses:food:grocery", Decimal("1150.00")),
    ("expenses:utilities:electric", Decimal("180.00")),
    ("expenses:utilities:water", Decimal("70.00")),
    ("expenses:utilities:internet", Decimal("79.99")),
    ("expenses:utilities:phone", Decimal("120.00")),
    ("expenses:auto:fuel:van", Decimal("200.00")),
    ("expenses:auto:fuel:car", Decimal("140.00")),
    ("expenses:auto:maintenance", Decimal("100.00")),
    ("expenses:insurance:auto", Decimal("185.00")),
    ("expenses:insurance:home", Decimal("145.00")),
    ("expenses:insurance:life", Decimal("55.00")),
    ("expenses:kids:activities", Decimal("300.00")),
    ("expenses:kids:education", Decimal("150.00")),
    ("expenses:health:pharmacy", Decimal("80.00")),
    ("expenses:health:medical", Decimal("120.00")),
    ("expenses:food:dining", Decimal("350.00")),
    ("expenses:subscriptions", Decimal("84.44")),
    ("expenses:giving", Decimal("500.00")),
    ("expenses:household", Decimal("220.00")),
]

RULES_TEXT = """# hledger CSV rules for Prosperity Bank export (prosperity-2026-*.csv)
# Usage: hledger -f 2026.journal --rules-file prosperity.rules -f prosperity-2026-01.csv print
# The `category` column in the CSV is informational (the bank's export);
# the journal account is derived from the merchant/description below.
skip 1
fields date, description, check_number, amount, balance, order, category
date-format %m/%d/%Y
decimal-mark .
currency $
account1 assets:bank:checking

# --- income / transfers ---
if EXAMPLE CORP PAYROLL
 account2 income:salary
if TRANSFER TO SAVINGS
 account2 assets:bank:savings

# --- housing ---
if EXAMPLE BANK MORTGAGE
 account2 expenses:housing:mortgage

# --- groceries ---
if WALMART|COSTCO|KROGER|H-E-B
 account2 expenses:food:grocery

# --- dining out ---
if CHIPOTLE|CHICK-FIL-A|OLIVE GARDEN|PANERA|STARBUCKS|TORCHY
 account2 expenses:food:dining

# --- fuel (rules cannot tell van from car by merchant alone) ---
if SHELL|CHEVRON|EXXON|QUIKTRIP|7-ELEVEN
 account2 expenses:auto:fuel

# --- utilities ---
if TXU ENERGY|RELIANT
 account2 expenses:utilities:electric
if CITY OF EXAMPLEVILLE WATER
 account2 expenses:utilities:water
if SPECTRUM INTERNET
 account2 expenses:utilities:internet
if VERIZON WIRELESS
 account2 expenses:utilities:phone

# --- insurance ---
if STATE FARM INSURANCE
 account2 expenses:insurance

# --- auto maintenance ---
if FIRESTONE|JIMMY'S AUTO|DISCOUNT TIRE
 account2 expenses:auto:maintenance

# --- kids ---
if SOCCER CLUB|PIANO STUDIO|KUMON|EXAMPLEVILLE ISD
 account2 expenses:kids

# --- health ---
if CVS PHARMACY|WALGREENS
 account2 expenses:health:pharmacy
if EXAMPLEVILLE DENTAL|EXAMPLE FAMILY CLINIC
 account2 expenses:health:medical

# --- subscriptions ---
if NETFLIX|SPOTIFY|AMAZON PRIME|DISNEY|ICLOUD|EXAMPLE GYM
 account2 expenses:subscriptions

# --- giving / organization / travel ---
if WOODCREEK CHURCH|EXAMPLE CHARITY
 account2 expenses:giving
if HOME DEPOT|TARGET|AMAZON.COM
 account2 expenses:household
if SOUTHWEST AIRLINES|EXAMPLE HOTEL|ENTERPRISE RENT
 account2 expenses:travel

# --- fallback: catch-all is Uncategorized ---
account2 expenses:uncategorized
"""

HEADER = """; ALedger example data -- SYNTHETIC, no real people or accounts.
; Organization of 5, suburb of Exampleville, TX. Full-time income $175,000/yr.
; Period: 2026-01-01 to 2026-06-30. Van + car. Checking: Prosperity Bank x0000.
; Regenerate with: python3 generate_data_example.py --out <dir>
commodity $1,000.00
commodity \u20aa1,000.00
commodity 0.00000000 BTC

D $1,000.00

; Exchange rates (price directives; underlying amounts are never rewritten)
P 2026-01-01 ILS $0.27
P 2026-01-01 BTC $95,000.00
P 2026-03-10 BTC $98,000.00
P 2026-06-20 BTC $105,000.00
"""

# ---------------------------------------------------------------- helpers
def cents(rng, low_cents, high_cents):
    """Deterministic Decimal money amount from integer cents (no float)."""
    return (Decimal(rng.randint(low_cents, high_cents)) / Decimal(100)).quantize(CENT)


def usd(amount):
    """Format a Decimal USD amount hledger-style: $1,234.56 / $-1,234.56."""
    if amount < 0:
        return "$-{0:,.2f}".format(-amount)
    return "${0:,.2f}".format(amount)


def fmt_posting(posting):
    """posting = (account, Decimal amount, commodity, cost_price or None)."""
    account, amount, commodity, cost = posting
    if cost is not None:  # e.g. 0.00500000 BTC @ $98,000.00
        return "{0:.8f} BTC @ {1}".format(amount, usd(cost))
    if commodity == "BTC":
        return "{0:.8f} BTC".format(amount)
    if commodity == "ILS":
        sign = "-" if amount < 0 else ""
        return "\u20aa{0}{1:,.2f}".format(sign, abs(amount))
    return usd(amount)


class Txn:
    """One journal transaction. csv_amount is the checking posting, if any."""

    def __init__(self, date, desc, postings, csv_desc=None):
        self.date = date          # "YYYY-MM-DD"
        self.desc = desc
        self.postings = postings  # list of (account, Decimal, commodity, cost|None)
        self.csv_desc = csv_desc if csv_desc is not None else desc
        self.seq = 0

    def checking_amount(self):
        for account, amount, commodity, cost in self.postings:
            if account == "assets:bank:checking" and commodity == "$":
                return amount
        return None

    def render(self):
        lines = ["{0} {1}".format(self.date, self.desc)]
        for posting in self.postings:
            lines.append("    {0:<38} {1}".format(posting[0], fmt_posting(posting)))
        return lines


def usd_posting(account, amount):
    return (account, Decimal(amount), "$", None)


def check_balances(txns):
    """Every transaction must balance to zero per commodity.

    A posting with an @ cost counts toward USD at qty * cost price,
    not toward its own commodity (that is how hledger balances it).
    """
    bad = []
    for txn in txns:
        groups = defaultdict(lambda: Decimal("0"))
        for _account, amount, commodity, cost in txn.postings:
            if cost is not None:
                groups["$"] += (amount * cost).quantize(CENT)
            else:
                groups[commodity] += amount
        for commodity, total in groups.items():
            if total != 0:
                bad.append("{0} {1}: {2} imbalance {3}".format(
                    txn.date, txn.desc, commodity, total))
    return bad


# ---------------------------------------------------------------- generation
def generate():
    rng = random.Random(SEED)
    txns = []
    seq = [0]

    def add(date, desc, postings, csv_desc=None):
        txn = Txn(date, desc, postings, csv_desc)
        seq[0] += 1
        txn.seq = seq[0]
        txns.append(txn)
        return txn

    # --- opening balances (2026-01-01) ---
    add("2026-01-01", "Opening balances", [
        usd_posting("assets:bank:checking", OPENING_CHECKING),
        usd_posting("assets:bank:savings", OPENING_SAVINGS),
        usd_posting("assets:cash", OPENING_CASH),
        ("assets:cash:ils", OPENING_ILS, "ILS", None),
        ("assets:crypto:btc", OPENING_BTC, "BTC", None),
        usd_posting("assets:retirement:401k", OPENING_401K),
        usd_posting("equity:opening-balances",
                    -(OPENING_CHECKING + OPENING_SAVINGS + OPENING_CASH + OPENING_401K)),
        ("equity:opening-balances", -OPENING_ILS, "ILS", None),
        ("equity:opening-balances", -OPENING_BTC, "BTC", None),
    ])

    grocery = [("WALMART SUPERCENTER #4521", 36000, 46000),
               ("COSTCO WHOLESALE #1187", 27000, 36000),
               ("KROGER #0314", 17000, 26000)]
    dining = [("CHIPOTLE MEXICAN GRILL", 4500, 7000),
              ("CHICK-FIL-A #02311", 3500, 5500),
              ("OLIVE GARDEN #1842", 9000, 14000)]
    electric_base = [16500, 15500, 14500, 15000, 17500, 20500]  # cents, seasonal
    maintenance = {2: ("FIRESTONE COMPLETE AUTO CARE", Decimal("284.50"), "van"),
                   4: ("JIMMY'S AUTO REPAIR", Decimal("176.25"), "car"),
                   5: ("DISCOUNT TIRE", Decimal("118.00"), "van"),
                   6: ("JIMMY'S AUTO REPAIR", Decimal("92.40"), "car")}

    for m in range(1, 7):
        mm = "{0:02d}".format(m)
        d = lambda day: "2026-{0}-{1:02d}".format(mm, day)  # noqa: E731

        # Salary (payday, 1st): gross, deductions as separate postings.
        add(d(1), "EXAMPLE CORP PAYROLL - SALARY", [
            usd_posting("assets:bank:checking", NET_PAY),
            usd_posting("assets:retirement:401k", K401),
            usd_posting("expenses:tax:federal", FEDERAL_TAX),
            usd_posting("expenses:tax:social-security", SOCIAL_SECURITY),
            usd_posting("expenses:tax:medicare", MEDICARE),
            usd_posting("expenses:health:insurance-premium", HEALTH_PREMIUM),
            usd_posting("income:salary", -GROSS),
        ], csv_desc="EXAMPLE CORP PAYROLL")

        # Mortgage (3rd)
        add(d(3), "EXAMPLE BANK MORTGAGE", [
            usd_posting("assets:bank:checking", -MORTGAGE),
            usd_posting("expenses:housing:mortgage", MORTGAGE),
        ])

        # Groceries (4th, 12th, 21st)
        for i, (merchant, lo, hi) in enumerate(grocery):
            amt = cents(rng, lo, hi)
            add(d([4, 12, 21][i]), merchant, [
                usd_posting("assets:bank:checking", -amt),
                usd_posting("expenses:food:grocery", amt),
            ])

        # Fuel: van 7th & 20th, car 9th & 23rd
        for day, acct in [(7, "van"), (20, "van"), (9, "car"), (23, "car")]:
            amt = cents(rng, 8800, 11200) if acct == "van" else cents(rng, 5200, 7400)
            merchant = "SHELL #77412" if acct == "van" else "CHEVRON #20981"
            add(d(day), merchant, [
                usd_posting("assets:bank:checking", -amt),
                usd_posting("expenses:auto:fuel:" + acct, amt),
            ])

        # Dining (6th, 15th, 26th)
        for i, (merchant, lo, hi) in enumerate(dining):
            amt = cents(rng, lo, hi)
            add(d([6, 15, 26][i]), merchant, [
                usd_posting("assets:bank:checking", -amt),
                usd_posting("expenses:food:dining", amt),
            ])

        # Giving (8th)
        add(d(8), "WOODCREEK CHURCH - GIVING", [
            usd_posting("assets:bank:checking", -GIVING),
            usd_posting("expenses:giving", GIVING),
        ])

        # Utilities: electric 8th, water 10th, internet 12th, phone 14th
        electric = (Decimal(electric_base[m - 1]) / Decimal(100)
                    + cents(rng, -1000, 1500)).quantize(CENT)
        add(d(8), "TXU ENERGY - ELECTRIC", [
            usd_posting("assets:bank:checking", -electric),
            usd_posting("expenses:utilities:electric", electric),
        ], csv_desc="TXU ENERGY")
        water = cents(rng, 6200, 8400)
        add(d(10), "CITY OF EXAMPLEVILLE WATER", [
            usd_posting("assets:bank:checking", -water),
            usd_posting("expenses:utilities:water", water),
        ])
        add(d(12), "SPECTRUM INTERNET", [
            usd_posting("assets:bank:checking", -INTERNET),
            usd_posting("expenses:utilities:internet", INTERNET),
        ])
        add(d(14), "VERIZON WIRELESS", [
            usd_posting("assets:bank:checking", -PHONE),
            usd_posting("expenses:utilities:phone", PHONE),
        ])

        # Insurance (5th, one txn, three postings)
        ins_total = INSURANCE_AUTO + INSURANCE_HOME + INSURANCE_LIFE
        add(d(5), "STATE FARM INSURANCE", [
            usd_posting("assets:bank:checking", -ins_total),
            usd_posting("expenses:insurance:auto", INSURANCE_AUTO),
            usd_posting("expenses:insurance:home", INSURANCE_HOME),
            usd_posting("expenses:insurance:life", INSURANCE_LIFE),
        ])

        # Kids: activities 11th, education 18th
        act = cents(rng, 26000, 34000)
        add(d(11), "EXAMPLEVILLE SOCCER CLUB" if m % 2 else "EXAMPLE PIANO STUDIO", [
            usd_posting("assets:bank:checking", -act),
            usd_posting("expenses:kids:activities", act),
        ])
        edu = cents(rng, 12000, 18500)
        add(d(18), "KUMON MATH & READING" if m % 2 else "EXAMPLEVILLE ISD - FEES", [
            usd_posting("assets:bank:checking", -edu),
            usd_posting("expenses:kids:education", edu),
        ])

        # Health: pharmacy 16th; medical in Feb (dentist) & May (clinic)
        pharm = cents(rng, 5500, 9500)
        add(d(16), "CVS PHARMACY #8821", [
            usd_posting("assets:bank:checking", -pharm),
            usd_posting("expenses:health:pharmacy", pharm),
        ])
        if m == 2:
            add(d(22), "EXAMPLEVILLE DENTAL", [
                usd_posting("assets:bank:checking", Decimal("-145.00")),
                usd_posting("expenses:health:medical", Decimal("145.00")),
            ])
        if m == 5:
            add(d(22), "EXAMPLE FAMILY CLINIC", [
                usd_posting("assets:bank:checking", Decimal("-120.00")),
                usd_posting("expenses:health:medical", Decimal("120.00")),
            ])

        # Organization (13th, 24th)
        for day, merchant in [(13, "HOME DEPOT #6812"), (24, "TARGET #2290")]:
            amt = cents(rng, 7000, 15500)
            add(d(day), merchant, [
                usd_posting("assets:bank:checking", -amt),
                usd_posting("expenses:household", amt),
            ])

        # Subscriptions (17th, one txn)
        add(d(17), "SUBSCRIPTIONS - NETFLIX/SPOTIFY/PRIME/DISNEY+/ICLOUD/GYM", [
            usd_posting("assets:bank:checking", -SUBSCRIPTIONS),
            usd_posting("expenses:subscriptions", SUBSCRIPTIONS),
        ], csv_desc="NETFLIX/SPOTIFY/PRIME/DISNEY+/ICLOUD/GYM")

        # Savings transfer (20th)
        add(d(20), "TRANSFER TO SAVINGS x0001", [
            usd_posting("assets:bank:checking", -SAVINGS_TRANSFER),
            usd_posting("assets:bank:savings", SAVINGS_TRANSFER),
        ])

        # Auto maintenance (scheduled months, 14th)
        if m in maintenance:
            merchant, amt, vehicle = maintenance[m]
            add(d(14), merchant, [
                usd_posting("assets:bank:checking", -amt),
                usd_posting("expenses:auto:maintenance:" + vehicle, amt),
            ])

        # Travel -- once, in March
        if m == 3:
            add(d(18), "SOUTHWEST AIRLINES", [
                usd_posting("assets:bank:checking", Decimal("-486.00")),
                usd_posting("expenses:travel:flights", Decimal("486.00")),
            ])
            add(d(20), "EXAMPLE HOTEL - FAMILY TRIP", [
                usd_posting("assets:bank:checking", Decimal("-624.00")),
                usd_posting("expenses:travel:lodging", Decimal("624.00")),
            ])
            add(d(22), "ENTERPRISE RENT-A-CAR", [
                usd_posting("assets:bank:checking", Decimal("-148.50")),
                usd_posting("expenses:travel:other", Decimal("148.50")),
            ])

        # Multi-currency: ILS gift (Feb, cash shekels) and ILS dining (May)
        if m == 2:
            add(d(20), "GIFT TO FAMILY - ILS CASH", [
                ("assets:cash:ils", Decimal("-180"), "ILS", None),
                ("expenses:gifts", Decimal("180"), "ILS", None),
            ])
        if m == 5:
            add(d(15), "RESTAURANT - TEL AVIV - ILS CASH", [
                ("assets:cash:ils", Decimal("-250"), "ILS", None),
                ("expenses:food:dining", Decimal("250"), "ILS", None),
            ])

        # Multi-currency: BTC buys from savings (Mar & Jun)
        if m == 3:
            add(d(10), "BUY BTC - EXAMPLE EXCHANGE", [
                ("assets:crypto:btc", Decimal("0.005"), "BTC", Decimal("98000")),
                usd_posting("assets:bank:savings", Decimal("-490.00")),
            ])
        if m == 6:
            add(d(20), "BUY BTC - EXAMPLE EXCHANGE", [
                ("assets:crypto:btc", Decimal("0.002"), "BTC", Decimal("105000")),
                usd_posting("assets:bank:savings", Decimal("-210.00")),
            ])

    txns.sort(key=lambda t: (t.date, t.seq))
    return txns


# ---------------------------------------------------------------- writers
def journal_text(txns):
    lines = HEADER.rstrip("\n").split("\n") + [""]
    months = ["January", "February", "March", "April", "May", "June"]
    seen = set()
    for txn in txns:
        month = int(txn.date[5:7])
        if month not in seen:
            seen.add(month)
            lines.append("; ---- {0} 2026 ----".format(months[month - 1]))
            lines.append("")
        lines.extend(txn.render())
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def budget_text():
    expense_total = sum(a for _acct, a in BUDGET)
    deductions = FEDERAL_TAX + SOCIAL_SECURITY + MEDICARE + HEALTH_PREMIUM
    checking_plug = (GROSS - expense_total - K401 - deductions - SAVINGS_TRANSFER).quantize(CENT)
    lines = [
        "; ALedger example budget -- SYNTHETIC, no real people or accounts.",
        "; Monthly periodic budget for Jan-Jun 2026. Totals near actuals.",
        "; Usage: hledger -f 2026.journal -f budget-2026.journal bal --budget",
        ";        hledger -f budget-2026.journal bal --budget -p 2026-01 -p 2026-06",
        "",
        "~ monthly",
    ]
    for account, amount in BUDGET:
        lines.append("    {0:<38} {1}".format(account, usd(amount)))
    lines.append("    {0:<38} {1}".format("assets:retirement:401k", usd(K401)))
    lines.append("    {0:<38} {1}".format("expenses:tax:federal", usd(FEDERAL_TAX)))
    lines.append("    {0:<38} {1}".format("expenses:tax:social-security", usd(SOCIAL_SECURITY)))
    lines.append("    {0:<38} {1}".format("expenses:tax:medicare", usd(MEDICARE)))
    lines.append("    {0:<38} {1}".format("expenses:health:insurance-premium", usd(HEALTH_PREMIUM)))
    lines.append("    {0:<38} {1}".format("assets:bank:savings", usd(SAVINGS_TRANSFER)))
    lines.append("    {0:<38} {1}".format("assets:bank:checking", usd(checking_plug)))
    lines.append("    {0:<38} {1}".format("income:salary", usd(-GROSS)))
    lines.append("")
    lines.append("; Budget check: expenses {0} + 401k {1} + deductions {2} + savings {3}".format(
        usd(expense_total), usd(K401), usd(deductions), usd(SAVINGS_TRANSFER)))
    lines.append("; + checking plug {0} = gross income {1}.".format(
        usd(checking_plug), usd(GROSS)))
    return "\n".join(lines)


def csv_rows(txns, month):
    """Checking postings for one month, in journal order, with running balance.

    Opening balances are excluded: the CSV running balance starts from the
    opening checking balance, it is not itself a CSV row.
    """
    return [t for t in txns if int(t.date[5:7]) == month
            and t.desc != "Opening balances" and t.checking_amount() is not None]


def monthly_totals(txns):
    """Per-month: gross, net pay, checking expenses, savings transfers.

    Opening balances are excluded. 'expenses' here is USD expense postings
    in checking-paid transactions only (salary deductions are already
    reflected in net pay, so they are not double-counted here); the
    salary txn's tax/401k/premium postings are reported separately via
    gross-vs-net.
    """
    totals = {}
    for m in range(1, 7):
        gross = Decimal("0")
        net = Decimal("0")
        expenses = Decimal("0")   # USD expense postings, checking-paid txns only
        savings = Decimal("0")
        for txn in txns:
            if int(txn.date[5:7]) != m or txn.desc == "Opening balances":
                continue
            is_salary = txn.desc.startswith("EXAMPLE CORP PAYROLL")
            for account, amount, commodity, cost in txn.postings:
                if commodity != "$":
                    continue
                if account == "income:salary":
                    gross += -amount
                if account == "assets:bank:checking" and amount > 0:
                    net += amount
                if account.startswith("expenses:") and not is_salary:
                    expenses += amount
                if account == "assets:bank:savings" and amount > 0:
                    savings += amount
        totals[m] = {"gross": gross, "net": net, "expenses": expenses, "savings": savings}
    return totals


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic ALedger example data.")
    parser.add_argument("--out", default="/tmp/aledger-data/data-example",
                        help="output directory")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    txns = generate()

    # --- verification 1: every transaction balances ---
    bad = check_balances(txns)
    if bad:
        raise SystemExit("BALANCE CHECK FAILED:\n" + "\n".join(bad))

    # --- verification 2: budget periodic transaction balances ---
    budget = budget_text()
    budget_amounts = []
    for line in budget.split("\n"):
        if line.startswith("    "):
            amt = line.rsplit(None, 1)[1]
            budget_amounts.append(Decimal(amt.replace("$", "").replace(",", "")))
    if sum(budget_amounts) != 0:
        raise SystemExit("BUDGET CHECK FAILED: sum={0}".format(sum(budget_amounts)))

    # --- write journal ---
    journal = journal_text(txns)
    (out / "2026.journal").write_text(journal, encoding="utf-8")

    # --- write CSVs (running balance carries across months) ---
    balance = OPENING_CHECKING
    csv_counts = {}
    for m in range(1, 7):
        rows = csv_rows(txns, m)
        path = out / "prosperity-2026-{0:02d}.csv".format(m)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["date", "description", "check_number", "amount",
                             "balance", "order", "category"])
            for i, txn in enumerate(rows, start=1):
                amt = txn.checking_amount()
                balance = (balance + amt).quantize(CENT)
                y, mo, dd = txn.date.split("-")
                # Category = the meaningful non-checking account: prefer
                # income for pay, then the expense account, then any other.
                cats = [a for a, _amt, _c, _co in txn.postings
                        if a != "assets:bank:checking"]
                income = [a for a in cats if a.startswith("income:")]
                expense = [a for a in cats if a.startswith("expenses:")]
                category = (income or expense or cats)[0] if cats else ""
                writer.writerow(["{0}/{1}/{2}".format(mo, dd, y), txn.csv_desc, "",
                                 "{0:.2f}".format(amt), "{0:.2f}".format(balance),
                                 i, category])
        csv_counts[m] = len(rows)

    # --- verification 3: CSV balances recompute & amounts match journal ---
    balance = OPENING_CHECKING
    csv_total_rows = 0
    for m in range(1, 7):
        path = out / "prosperity-2026-{0:02d}.csv".format(m)
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        journal_rows = csv_rows(txns, m)
        assert len(rows) == len(journal_rows), "CSV row count mismatch, month {0}".format(m)
        for row, txn in zip(rows, journal_rows):
            amt = Decimal(row["amount"])
            assert amt == txn.checking_amount(), "CSV amount mismatch {0}".format(row)
            balance = (balance + amt).quantize(CENT)
            assert Decimal(row["balance"]) == balance, "CSV balance mismatch {0}".format(row)
            csv_total_rows += 1
    final_checking = balance

    # --- write rules + budget ---
    (out / "prosperity.rules").write_text(RULES_TEXT, encoding="utf-8")
    (out / "budget-2026.journal").write_text(budget, encoding="utf-8")

    # --- summary ---
    totals = monthly_totals(txns)
    journal_lines = journal.count("\n")
    print("ALedger synthetic data -- verification summary")
    print("transactions: {0}".format(len(txns)))
    print("journal lines: {0} (limit 800)".format(journal_lines))
    print("csv rows total: {0}".format(csv_total_rows))
    print("balance check: all {0} transactions balance to zero".format(len(txns)))
    print("budget check: periodic transaction balances to zero")
    print("csv check: all amounts match journal checking postings; running balances recompute")
    print("final checking balance: {0}".format(usd(final_checking)))
    print("final savings balance: {0}".format(
        usd(OPENING_SAVINGS + sum(t["savings"] for t in totals.values())
            - Decimal("490.00") - Decimal("210.00"))))
    print("final BTC balance: 0.02700000 BTC; final ILS cash: 570 ILS")
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun"]
    for m in range(1, 7):
        t = totals[m]
        print("{0} 2026: gross {1}  net {2}  expenses {3}  savings {4}".format(
            months[m - 1], usd(t["gross"]), usd(t["net"]),
            usd(t["expenses"]), usd(t["savings"])))
    tot_exp = sum(t["expenses"] for t in totals.values())
    print("6-month totals: gross {0}  net pay {1}  checking expenses {2}  savings transfers {3}".format(
        usd(GROSS * 6), usd(NET_PAY * 6), usd(tot_exp), usd(SAVINGS_TRANSFER * 6)))
    print("salary deductions (tax + 401k + health premium): {0}/mo; "
          "net = checking expenses + savings + checking growth".format(
              usd(GROSS - NET_PAY)))
    print("files written to: {0}".format(out))


if __name__ == "__main__":
    main()
