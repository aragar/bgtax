"""The account statement of Mintos as a CSV: every payment, with its kind in a column of its own.

The yearly tax report comes only in spring. Until then this file has the same income, payment by payment. The layout is known only from
public descriptions, so what they don't show is refused.
"""
import csv
import re
from collections import defaultdict
from decimal import Decimal

from ..model import Gain, Income, Question, Records
from .pdf import UnreadableStatement, none_negative
from .table import rows

PLATFORM = "Mintos"
ZERO, CENT = Decimal(0), Decimal("0.01")
KIND = "Payment Type"
COLUMNS = ("Date", "Transaction ID*", "Details", "Turnover", "Balance", "Currency", KIND)
INTEREST = {**dict.fromkeys(("Interest received", "Interest received from loan repurchase", "Interest received from pending payments", "Interest earned on overdue payments", "Delayed interest income on transit rebuy"), ""),
            **dict.fromkeys(("Bond interest income", "Interest received - Bonds"), "bonds"), "Real estate interest income": "real estate"}          # and what paid it, if it isn't a loan
KINDS = {"late_fee": ("Late fees received",), "606": ("Bonus",), "other": ("Cash out share income to seller",),
         "tax": ("Tax withholding", "Withholding tax", "Bond tax withholding", "Tax withholding - Bonds", "Real estate tax withholding"),
         "fee": ("Mintos Core fee", "Mintos Custom Loans fee", "Loan Portfolios fee"), "traded": ("Secondary market transaction",), "price": ("Secondary market transaction - discount or premium",),
         "moved": ("Deposits", "Withdrawal"),
         "lent": ("Investment", "Principal received", "Principal received from loan repurchase", "Principal received from repurchase of small loan parts", "Bond investment principal increase",
                  "Real estate investment principal increase", "Notes cashout from Mintos strategies")}


def what(row):
    """Which kind of row it is, or nothing if the app doesn't know it."""
    return "interest" if row[KIND] in INTEREST else next((kind for kind, names in KINDS.items() if row[KIND] in names), "")


def about(row):
    """(the ISIN of the Notes, the number of the loan) that a payment is for. Claims have no ISIN."""
    return tuple(m[1] if (m := re.search(sign, row["Details"])) else "" for sign in (r"\bISIN:? (\w+)", r"\bLoan (\d[\d-]*)"))


def table(text, source=""):
    """[(day, row)] in the order of the file."""
    return [(row.day("Date", "%Y-%m-%d %H:%M:%S"), row) for row in rows(csv.reader(text.lstrip("\ufeff").splitlines()), COLUMNS, source, ".")]


def marks(text):
    """What tells each row apart. If two files have one in common, they are of one account."""
    return {row[name] for _, row in table(text) for name in row if str(name).startswith("Transaction ID")}


def _adds_up(found, source):
    """If rows are missing, the balance doesn't follow from the payments. Payments of the same second can be in any order."""
    for unit in dict.fromkeys(row["Currency"] for _, row in found):
        mine = [(row["Date"], row.amount("Turnover"), row.amount("Balance")) for _, row in found if row["Currency"] == unit]
        first, last, total = min(mine)[0], max(mine)[0], sum(x for _, x, _ in mine)
        if not any(abs(start - x + total - end) < CENT for time, x, start in mine if time == first for other, _, end in mine if other == last):
            raise UnreadableStatement(f"{source}: its payments in {unit} don't add up to the balance, so some are missing. Download the file again, with all kinds of payments")


def _income(mine):
    """{(code, what paid it, currency, day): [amount before tax, tax, the part that was taxed]} and {currency: tax that belongs to no payment}.
    Tax has a row of its own, for the same loan on the same day. It can be for interest and a late fee together. In euro, one sum for the year is enough."""
    paid, tax, out, left = defaultdict(lambda: defaultdict(Decimal)), defaultdict(Decimal), defaultdict(lambda: [ZERO, ZERO, ZERO]), defaultdict(list)
    for day, row in mine:
        kind, key, amount = what(row), (day, about(row), row["Currency"]), row.amount("Turnover")
        if kind == "tax":
            tax[key] -= amount
        elif kind in ("interest", "late_fee", "606"):
            by = INTEREST.get(row[KIND], "")
            paid[key]["603" if by or kind == "interest" and not key[1][0] else "notes" if kind == "interest" else kind, by] += amount
    for (day, loan, unit), parts in paid.items():
        whole = sum(parts.values())
        taken = tax.pop((day, loan, unit)) if whole > 0 and tax.get((day, loan, unit), ZERO) > 0 else ZERO
        for (code, by), amount in parts.items():
            row = out[code, by, unit, None if unit in ("EUR", "BGN") else day]
            for n, x in enumerate((amount, taken * amount / whole if taken else ZERO, amount if taken else ZERO)):
                row[n] += x
    for (_, _, unit), amount in tax.items():
        left[unit].append(amount)
    return {k: [x.quantize(CENT if k[3] is None else CENT / 10000) for x in row] for k, row in out.items()}, left


def statement(text, year, source):
    r, found = Records(lent=[(PLATFORM, source)]), table(text, source)
    mine = [(day, row) for day, row in found if day.year == year]
    if not mine:
        raise UnreadableStatement(f"{source} has no rows for {year}. Download the account statement from 1 January to 31 December {year}")
    if strange := next((row for _, row in mine if not what(row)), None):
        raise strange.wrong(f"the app doesn't know the kind of row {strange[KIND]!r}")
    _adds_up(found, source)
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    ask("new file", "The app knows this file only from public descriptions, and nobody has compared a real one with it yet. When Mintos has made your yearly tax report, usually in March, add it too. The draft then uses the report and compares the two.")
    days = sorted(day for day, _ in found)
    ask("period", f"The file doesn't say which days it covers. Its first row is of {days[0]} and its last of {days[-1]}. Check that you downloaded it for 1 January to 31 December {year}.")
    income, left = _income(mine)
    for unit, amounts in left.items():
        if back := -sum((x for x in amounts if x < 0), ZERO).quantize(CENT):           # tax that Mintos gave back lowers what you paid abroad
            rest = back
            for row in sorted((row for key, row in income.items() if key[2] == unit), key=lambda row: -row[1]):
                row[1], rest = max(row[1] - rest, ZERO), max(rest - row[1], ZERO)
            ask("foreign tax", f"Mintos gave back {back} {unit} of withheld tax. The draft credits that much less. Check if it was for interest of {year}.")
        if more := sum((x for x in amounts if x > 0), ZERO).quantize(CENT):
            ask("foreign tax", f"Mintos withheld {more} {unit} of tax on a day without interest for the same loan. It is not credited, so the tax in the draft may be too high.")
    none_negative([row[0] for row in income.values()], source)
    for (code, _, unit, day), (amount, tax, taxed) in income.items():
        r.income.append(Income(PLATFORM, code, amount, unit, source, day, tax=tax, taxed=taxed, country="LV" if code in ("603", "notes") else ""))           # Mintos withholds under Latvian law
    for by in ("bonds", "real estate"):
        if some := _sums((unit, row[0]) for (_, its, unit, _), row in income.items() if its == by):
            ask("mintos", f"Mintos shows {some} of interest from {by}. The draft taxes it as interest (603). If it's from Notes or bonds, it can be tax-free. Check what it is.")
    _market(mine, r, source, ask)
    amounts = lambda kind: [(row["Currency"], row.amount("Turnover")) for _, row in mine if what(row) == kind]
    for unit in dict.fromkeys(unit for unit, _ in amounts("other")):
        if (amount := sum(x for its, x in amounts("other") if its == unit).quantize(CENT)) > 0:
            r.income.append(Income(PLATFORM, "606", amount, unit, source))
            ask("mintos", f"Mintos shows {amount} {unit} of other income (Cash out share income to seller). It is entered under code 606. Confirm what it is.")
    if fees := _sums((unit, -x) for unit, x in amounts("fee")):
        ask("fees", f"Mintos charged {fees} in fees. They are not deducted.")
    return r


def _sums(rows):
    out = defaultdict(Decimal)
    for unit, amount in rows:
        out[unit] += amount
    return ", ".join(f"{x.quantize(CENT)} {unit}" for unit, x in out.items() if x.quantize(CENT))


def _market(mine, r, source, ask):
    """Loans that you sold or bought before their end. Their value is one row, and what was paid above or below it is another one of the same second."""
    value, sold, bought, unclear = defaultdict(Decimal), defaultdict(lambda: [ZERO, ZERO]), defaultdict(Decimal), []
    key = lambda row: (row["Date"], about(row), row["Currency"])
    for _, row in mine:
        if what(row) == "traded":
            value[key(row)] += row.amount("Turnover")
    for _, row in mine:
        if what(row) != "price":
            continue
        amount, came = row.amount("Turnover"), value.get(key(row), ZERO)
        if came > 0:
            sold[row["Currency"]][amount < 0] += abs(amount)
        elif came < 0:
            bought[row["Currency"]] += max(amount, ZERO)
        else:
            unclear.append((row["Currency"], amount))
    for unit, (gains, losses) in sold.items():
        r.gains.append(Gain(PLATFORM, gains.quantize(CENT), losses.quantize(CENT), unit, source))
        ask("mintos", "Mintos shows gains or losses from sales. Compare them with the statement: this part was built without a real example.")
    if some := _sums(bought.items()):
        ask("mintos", f"You bought loans from other people for {some} less than their value. The draft leaves that out. Once such a loan is paid back in full, it is income too, maybe with code 606.")
    if some := _sums(unclear):
        ask("mintos", f"Mintos shows {some} of discounts or premiums, but not if you bought or sold these loans. The draft leaves that out. If you sold them, it is a gain or a loss with code 508.")
