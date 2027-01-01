"""The account statement of Revolut for crypto, as an Excel file or a CSV: one table with every purchase, sale, reward and transfer.

The layout is known only from public descriptions, so what they don't show is refused. It doesn't say which days it covers, in which time zone
its times are, or what coins had cost that came from somewhere else. So these are questions.
"""
import csv
import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from ..model import COIN, Income, Question, Records, Trade
from .ibkr import place
from .pdf import UnreadableStatement
from .table import rows

PLATFORM = "Revolut crypto"
FIRST_YEAR = 2025            # the form and the law of this year and the next one were compared with what the app does for coins
COLUMNS = "Symbol", "Type", "Quantity", "Price", "Value", "Fees", "Date"
KINDS = {"bought": ("Buy", "Buy - Revolut X"), "sold": ("Sell", "Sell - Revolut X"), "staking": ("Staking reward",), "free_coins": ("Learn reward",),
         "sent": ("Send",), "received": ("Receive",), "moved": ("Stake", "Unstake")}
TIME = re.compile(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4}), (\d{1,2}:\d\d:\d\d ?[AP]M)")
ZERO, CENT = Decimal(0), Decimal("0.01")


def what(row):
    """Which kind of row it is, or nothing if the app doesn't know it."""
    return next((kind for kind, names in KINDS.items() if row["Type"] in names), "")


def when(row):
    try:
        month, day, year, time = TIME.fullmatch(" ".join(row["Date"].split())).groups()
        return datetime.strptime(f"{day} {month} {year} {time.replace(' ', '')}", "%d %b %Y %I:%M:%S%p")
    except (AttributeError, ValueError):
        raise row.wrong(f"Date: {row['Date']!r} is not a time as this file should write it. Download it again, with the Revolut app in English, and don't open it in another program first") from None


def table(text, source=""):
    """[(time, row)] in the order of time. The file can have the newest row first."""
    return sorted(((when(row), row) for row in rows(csv.reader(text.lstrip("\ufeff").splitlines()), COLUMNS, source, ".")), key=lambda x: x[0])


def marks(text):
    """What tells each row apart. If two files have one in common, they are of one account."""
    return {(time, row["Type"], row["Symbol"], row.amount("Quantity")) for time, row in table(text)}


def _worth(row, quantity):
    """(the value of the coins, its currency, if it is quantity x price). Without a value but with a price, the two make it, also for a reward of less than a cent. Nothing if the row has neither."""
    price = row.money("Price") if row["Price"] else None
    if not row["Value"]:
        return (quantity * price[0], price[1], True) if price else None
    value, currency = row.money("Value")
    if value < 0 or price and price[1] != currency:
        raise row.wrong(f"the value {row['Value']} and the price {row['Price']} can't both be right")
    rounded = quantity * min(CENT, Decimal(1).scaleb(price[0].as_tuple().exponent)) / 2 + CENT if price else ZERO
    if price and not value and quantity * price[0] < CENT:
        return quantity * price[0], currency, True
    return value, currency, not price or abs(quantity * price[0] - value) <= rounded


def _amounts(found):
    return ", ".join(f"{x.normalize():f} {coin}" for coin, x in sorted(found.items()) if x)


def statement(text, year, source):
    if year < FIRST_YEAR:
        raise UnreadableStatement(f"{source}: the app works out crypto only from {FIRST_YEAR} on, because the rules of {year} weren't checked for it")
    r, every = Records(), table(text, source)
    found = [x for x in every if x[0].year <= year]
    if not found or found[-1][0].year < year:
        raise UnreadableStatement(f"{source} has no rows for {year}. Download the account statement for crypto again, for all time")
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    ask("new file", "The app knows this file only from public descriptions, and nobody has compared a real one with it yet. Compare one purchase, one sale and one reward in the draft with the Revolut app.")
    ask("period", f"The file doesn't say which days it covers. Its first row is of {found[0][0].date()} and its last one up to the end of {year} is of {found[-1][0].date()}. "
        "Check that you downloaded it for all time, because the tax on a sale depends on every purchase before it. Download it for all time next year too: the list of purchases that the app saves has no coins.")
    fees, income, no_value, unlike, sent, received = (defaultdict(Decimal) for _ in range(6))
    for n, (time, row) in enumerate(found):
        kind, coin, day, quantity = what(row), row["Symbol"], time.date(), row.amount("Quantity")
        if not kind:
            raise row.wrong(f"the app doesn't know the kind of row {row['Type']!r}")
        if not coin or quantity <= 0:
            raise row.wrong("the symbol or the quantity is missing")
        if row["Fees"] and time.year == year:
            fee, currency = row.money("Fees")
            fees[currency] += fee
        if kind in ("sent", "received"):
            (sent if kind == "sent" else received)[coin] += quantity if kind == "received" or time.year == year else ZERO
        if kind in ("moved", "sent", "received"):
            continue
        worth = _worth(row, quantity)
        if worth is None and kind in ("bought", "sold"):
            raise row.wrong("the value is missing")
        value, currency, fits = worth or (ZERO, "EUR", True)
        if not fits:
            unlike[coin] += 1
        reward = kind if kind in ("staking", "free_coins") else ""
        if reward and time.year == year:
            if worth:
                income[reward, currency, None if currency in ("EUR", "BGN") else day] += value
            else:
                no_value[coin] += quantity
        (r.trades if time.year == year else r.earlier).append(Trade(PLATFORM, f"{coin}{COIN}", "crypto", day, day, "", -quantity if kind == "sold" else quantity, value if kind == "sold" else -value, currency, source,
                                                                    seq=place(f"{time:%H:%M:%S}", n, False), row=row.n, reward=reward))
    r.income += [Income(PLATFORM, code, amount, currency, source, day) for (code, currency, day), amount in income.items()]
    if unlike:
        many = int(sum(unlike.values()))
        ask("crypto", f"{many} row{'s' * (many != 1)} of {', '.join(sorted(unlike))} with a value that isn't quantity x price. The draft uses the value. Compare one of them with the Revolut app, because the value should be without the fee.")
    if no_value:
        ask("crypto", f"The file doesn't show what these rewards were worth: {_amounts(no_value)}. They are income at the market price of the day when you got them, and the draft leaves that out. "
            "Look up the prices and add the sum under manual_income in profile.toml, with the code 606. In a later sale their purchase price counts as zero.")
    if sent := {coin: x for coin, x in sent.items() if x}:
        ask("crypto", f"You sent {_amounts(sent)} in {year}. The draft doesn't count that as a sale. That is right if it went to a wallet or an account of your own. If you paid for something with it, that is a sale at its market price, so add it yourself to Appendix 5, table 2, code 5082.")
    if received:
        ask("crypto", f"You received {_amounts(received)}, and the file doesn't say what that had cost. If you bought it elsewhere, enter that purchase each year with the symbol {next(iter(sorted(received)))}{COIN}. Otherwise a sale of it counts with a purchase price of zero. "
            "If someone paid you with it, it can be income.")
    edge = [(time, row) for time, row in every if what(row) in ("sold", "staking", "free_coins") and min(abs(time - datetime(y, 1, 1)) for y in (year, year + 1)) <= timedelta(hours=3)]
    if edge:
        near = ", ".join(f"{row['Type']} {row['Quantity']} {row['Symbol']} ({time:%Y-%m-%d, %H:%M})" for time, row in edge)
        ask("crypto", f"The file doesn't say in which time zone its times are. Around New Year that can change the year: {near}. The draft counts each in the year that the file shows.")
    if charged := ", ".join(f"{amount} {currency}" for currency, amount in sorted(fees.items()) if amount):
        ask("fees", f"Revolut charged {charged} in fees. They are not deducted.")
    return r
