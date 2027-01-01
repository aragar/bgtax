"""The history of Trading 212 as a CSV: trades, dividends and interest of one account.

The layout is known only from public descriptions, so what they don't show is refused. The file doesn't say on which market a share was
sold, which days it covers or what you own, so these are questions.
"""
import csv
import re
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

from ..model import Dividend, Income, Question, Records, Split, Trade
from .ibkr import ISIN, place
from .pdf import UnreadableStatement
from .revolut import _ratio
from .table import PENCE, rows
from .zones import other_day

PLATFORM = "Trading 212"
ZERO, CENT = Decimal(0), Decimal("0.01")
FEES = ("Currency conversion fee", "Transaction fee", "Finra fee", "Stamp duty", "Stamp duty reserve tax", "French transaction tax", "Deposit fee")
AMOUNTS = ("Total", "Withholding tax", *FEES, "Result", "Gross Total", "Net Total", "Charge amount", "Currency conversion from amount", "Currency conversion to amount")         # those after the fees say nothing that the draft needs
# Some columns are only there if a row needs them. Older files have the currency in the heading: Total (EUR)
COLUMNS = ("Action", "Time", "Time (UTC)", "ISIN", "Ticker", "Name", "Notes", "ID", "No. of shares", "Price / share", "Exchange rate", "Merchant name", "Merchant category",
           "Currency (*)", *AMOUNTS, *(f"{name} (???)" for name in AMOUNTS))
BUY, SELL = "bought", "sold"
CLOSE, OPEN = "Stock split close", "Stock split open"
LENT = "You got {} for shares that you lent. The draft counts it as interest, code 603. The law doesn't name a payment for lent shares, so 606, other income, is possible too. The tax is the same."
INTEREST = {"Interest on cash": "Interest on cash", "Lending interest": "Interest for shares that you lent"}
PLAIN = ("Dividend", "Ordinary", "Dividends paid by us corporations", "Dividends paid by foreign corporations")
MOVED = ("Deposit", "Withdrawal", "Currency conversion", "Card debit", "Card credit", "Card refund", "New card cost")
SHARES = ("Stock Split", "Stock distribution", "Custom stock distribution", "Spin off", "Transfer in", "Transfer out")           # they change how many shares you have, but no public description says how the row looks
OTHER = ("Dividend adjustment", "Dividend (Dividend tax)", "Result adjustment", "Spending cashback", "ADR Fee")


def what(action):
    """Which kind of row it is, or nothing if the app doesn't know it."""
    if m := re.fullmatch(r"(?:Market|Limit|Stop|Stop limit) (buy|sell)", action):
        return BUY if m[1] == "buy" else SELL
    known = {"split": (CLOSE, OPEN), "interest": INTEREST, "moved": MOVED, "shares": SHARES, "other": OTHER}
    return next((k for k, names in known.items() if action in names), "dividend" if re.fullmatch(r"Dividend \([^()]+\)", action) else "shares" if action.startswith("Equity rights") else "")


def money(row, name):
    """(amount, currency). The currency has a column of its own, or it is in the heading."""
    old = next((c for c in row if isinstance(c, str) and re.fullmatch(rf"{re.escape(name)} \([A-Z]{{3}}\)", c)), "")
    return row.money(old, old[-4:-1]) if old else row.money(name, row[f"Currency ({name})"])


def filled(row, name):
    return any(row.get(c) for c in row if isinstance(c, str) and re.fullmatch(rf"{re.escape(name)}(?: \([A-Z]{{3}}\))?", c))


def when(row):
    column = "Time" if "Time" in row else "Time (UTC)"
    try:
        return datetime.fromisoformat(re.fullmatch(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:\.\d+)?(?:\+00:00)?", row[column])[1])
    except (TypeError, ValueError):
        raise row.wrong(f"{column}: {row[column]!r} is not a time as this file should write it. If another program saved it, such as Excel, download it again") from None


def table(text, source=""):
    """[(time, row)] in the order of time."""
    found = rows(csv.reader(text.lstrip("\ufeff").splitlines()), COLUMNS, source, ".")
    return sorted(((when(row), row) for row in found), key=lambda x: x[0])


def marks(text):
    """What tells each row apart. If two files have one in common, they are of one account. Its number doesn't help, because another file can give the same row another one."""
    return {(row["Action"], time, row.get("Ticker"), row.get("No. of shares") and row.amount("No. of shares"), filled(row, "Total") and money(row, "Total")) for time, row in table(text)}


def history(text, year, source):
    r, found = Records(), table(text, source)
    if not any(time.year == year for time, _ in found):
        raise UnreadableStatement(f"{source} has no rows for {year}. Download the history from 1 January to 31 December {year}")
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    ask("new file", "The app knows this file only from public descriptions, and nobody has compared a real one with it yet. By them, a dividend in it is what was left after foreign tax. Compare one purchase, one sale and one dividend in the draft with the Trading 212 app.")
    ask("period", f"The file doesn't say which days it covers. Its first row is of {found[0][0].date()} and its last of {found[-1][0].date()}, in UTC. Check that you downloaded it for 1 January to 31 December {year}, "
        "with all kinds of data, such as orders, transactions and dividends.")
    fees, interest, splits, receipts = defaultdict(Decimal), defaultdict(list), [], set()
    for time, row in found:
        kind, day = what(row["Action"]), time.date()
        if not kind:
            raise row.wrong(f"the app doesn't know the kind of row {row['Action']!r}")
        if day.year > year:
            continue
        for name in FEES if day.year == year else ():
            if filled(row, name):
                amount, currency = money(row, name)
                fees[currency] += abs(amount)
        if kind in (BUY, SELL):
            trade = _trade(row, time, kind == SELL, source)
            (r.trades if day.year == year else r.earlier).append(trade)
            r.names[trade.symbol] = row["Name"]
            if not trade.amount and day.year == year:
                ask("no price", f"Row {row.n}: {_says(row)}, for a price of zero. " + ("The draft takes the shares as removed without a payment. " if trade.delisted else "The draft counts the shares with a cost of zero. ")
                    + "Check in the Trading 212 app what happened. If shares were exchanged for those of another company, their purchase price can carry over.")
        elif kind == "split":
            splits.append((time, row))
        elif kind == "shares":              # also in an earlier year, because it decides what the year starts with
            ask("corporate action", f"Row {row.n}: {_says(row)}. The draft leaves it out, because it isn't clear how it changes your shares. If you got or lost shares, enter the purchases by hand.")
        elif day.year < year or kind == "moved":
            continue
        elif kind == "other" or money(row, "Total")[0] < 0:
            if row["Action"] == "ADR Fee":              # a bank takes it, so the share is an ADR
                receipts.add(row.get("ISIN"))
            ask("other income", f"Row {row.n}: {_says(row)}. The draft leaves it out. Check if it belongs in your return, or if it changes another amount.")
        elif kind == "interest":
            if filled(row, "Withholding tax") and money(row, "Withholding tax")[0]:
                raise row.wrong("the app doesn't know a tax on interest in this file")
            amount, currency = money(row, "Total")
            local = other_day(time)
            by_day = currency not in ("EUR", "BGN") or local and local.year != year             # the others need no exchange rate
            interest[row["Action"], currency, *((day, local) if by_day else (None, None))].append((time, amount))
        else:
            r.dividends.append(_dividend(row, time, source))
            r.names[row["Ticker"]] = row["Name"]
            if row["Action"][10:-1] not in PLAIN:
                ask("dividend kind", f"Row {row.n}: {_says(row)}. The draft counts it as a dividend. Check what it was, because the tax can be another, for example on interest, on your own money that you got back or on shares of another company.")
    r.income = [Income(PLATFORM, "603", sum(x for _, x in paid), currency, source, day, rows=tuple(sorted(paid)), local=local) for (_, currency, day, local), paid in interest.items()]
    if lent := [f"{sum(x for _, x in paid)} {currency}" for (name, currency, *_), paid in interest.items() if name == "Lending interest"]:
        ask("lent shares", LENT.format(" + ".join(lent)))
    r.dividends = [replace(d, named="?") if d.isin in receipts else d for d in r.dividends]
    r.splits, sooner = _splits(splits, found, ask, source)
    r.trades, r.earlier = ([replace(t, old_shares=t.row in sooner) for t in those] for those in (r.trades, r.earlier))
    if r.trades:
        ask("settlement date", "This file doesn't show when a trade was settled. The day of the trade is used.")
        ask("holding", "The file doesn't list the shares that you own, so the list for Appendix 8, part I leaves them out. Trading 212 shows them in its confirmation of holdings, under Documents. If it has another number of shares "
            "than the purchases on file, a purchase, a sale or a split is missing. Older files can have no row for a split.")
    if fees:
        ask("fees", f"Trading 212 charged {', '.join(f'{a} {c}' for c, a in sorted(fees.items()))} in fees and taxes on trades and payments. They are not deducted.")
    return r


def _says(row):
    """A row that the app can't use, in words."""
    amount, currency = money(row, "Total") if filled(row, "Total") else ("", "")
    return ", ".join(filter(None, (f"{row['Action']} on {when(row).date()}", row.get("Ticker"), row.get("No. of shares") and f"{row.amount('No. of shares').normalize():f} shares", f"{amount} {currency}".strip())))


def _share(row):
    """Its ISIN and its ticker."""
    if not re.fullmatch(ISIN, row["ISIN"]) or not row["Ticker"]:
        raise row.wrong(f"{row['ISIN']!r} is not an ISIN" if row["Ticker"] else "the ticker is missing")
    return row["ISIN"], row["Ticker"]


def _fund(name):
    return bool(re.search(r"\b(?:ETF|UCITS)\b", name))


def _trade(row, time, sold, source):
    """The price is in the currency of the share. The total is in that of the account, after a purchase with the fees on top and after a sale without them. Together they show if both were read right."""
    quantity, (price, currency), (total, paid_in) = row.amount("No. of shares"), money(row, "Price / share"), money(row, "Total")
    amount = next((x for n in (2, 4) if (x := round(quantity * price, n)) == quantity * price), round(quantity * price, 4))
    fees = [money(row, name) for name in FEES if filled(row, name)]
    if quantity <= 0 or price < 0:
        raise row.wrong(f"{quantity} shares for {price} {currency} each")
    if filled(row, "Withholding tax") and money(row, "Withholding tax")[0] or any(its not in (currency, paid_in) for _, its in fees):
        raise row.wrong("the app doesn't know a tax or a fee like this on a trade")
    if amount or total:
        rate = Decimal(1) if paid_in == currency else row.amount("Exchange rate")
        units = {1, 100} if paid_in != currency and row.get("Currency (Price / share)") in PENCE else {1}           # no example shows if the rate is for a pound or for a penny
        due = lambda unit: amount * unit / rate + sum(abs(fee) * (1 if its == paid_in else unit / rate) for fee, its in fees) * (-1 if sold else 1)
        if not rate or all(abs(abs(total) - due(unit)) > max(2 * CENT, abs(total) / 1000) for unit in units):
            raise row.wrong(f"{quantity} shares for {price} {currency} each don't fit the total of {total} {paid_in}")
    isin, ticker = _share(row)
    return Trade(PLATFORM, ticker, "stock", time.date(), time.date(), "", -quantity if sold else quantity, amount if sold else ZERO - amount, currency, source, isin,
                 place(f"{time:%H:%M:%S}", row.n, False), sec_type="ETF" if _fund(row["Name"]) else "", delisted=sold and not amount, row=row.n, ref=row.get("ID"), local=other_day(time))


def _dividend(row, time, source):
    """The price per share and the total are what was left after foreign tax, and the tax is in the currency of the share."""
    (each, currency), (total, paid_in) = money(row, "Price / share"), money(row, "Total")
    left, (tax, its) = row.amount("No. of shares") * each, money(row, "Withholding tax") if filled(row, "Withholding tax") else (ZERO, currency)
    if tax < 0 or tax and its != currency:
        raise row.wrong(f"a tax of {tax} {its} on a dividend in {currency}")
    if paid_in == currency:             # then the row shows if the price is before the tax or after it. What was paid out is after it in any case
        if all(abs(total - x) > max(CENT, total / 200) for x in (left, left - tax)):
            raise row.wrong(f"{row['No. of shares']} shares with {each} {currency} each and a tax of {tax} don't fit the total of {total} {paid_in}")
        left = total
    return Dividend(*_share(row)[::-1], row["Name"], time.date(), round(left + tax, 2), tax, currency, source, after_tax=not tax, says_none=not tax, named="?" * (row["ISIN"].startswith("US") and "foreign corporations" in row["Action"]), local=other_day(time))


def _splits(rows, found, ask, source):
    """A row that closes the old number of shares and one that opens the new one. Both can have the same time. Returns the splits, and the rows of the trades that were made earlier on the day of one."""
    out, sooner, opened = [], set(), [x for x in rows if x[1]["Action"] == OPEN]
    same = lambda one, other: bool(one["ISIN"]) and one["ISIN"] == other["ISIN"] or one["Ticker"] == other["Ticker"]
    for time, old in (x for x in rows if x[1]["Action"] == CLOSE):
        pair = next((x for x in opened if x[0].date() == time.date() and same(old, x[1])), None)
        if not pair:
            ask("corporate action", f"Row {old.n}: {_says(old)}. The row with the new number of shares is missing, so the draft leaves the split out, and the purchase price of later sales is wrong. Work it out by hand.")
            continue
        opened.remove(pair)
        new, before, after = pair[1], old.amount("No. of shares"), pair[1].amount("No. of shares")
        if before <= 0 or after <= 0:
            raise new.wrong(f"a split of {before} shares into {after}")
        trades = [(t, x.n) for t, x in found if t.date() == time.date() and what(x["Action"]) in (BUY, SELL) and (same(x, old) or same(x, new))]
        says = f"{new['Ticker']}: {before.normalize():f} shares became {after.normalize():f} in a split on {time.date()}. "
        early = {n for t, n in trades if t < min(time, pair[0])}
        at_once = [n for t, n in trades if min(time, pair[0]) <= t <= max(time, pair[0])]
        if early and any(t > max(time, pair[0]) for t, _ in trades):
            ask("corporate action", says + "You also bought or sold some on that day before and after it. The draft leaves the split out, so the purchase price of later sales is wrong. Work it out by hand.")
            continue
        sooner |= {*early, *at_once} if early else early
        day = time.date() - timedelta(not early)            # the last one with old shares
        ratio = _ratio(before, after - before, 1, 1000) or (after, before)
        out.append(Split(day, _share(old), _share(new), *ratio, before, after, source, (PLATFORM,)))
        ask("split", f"{says}The price you paid carries over. Check the number of shares."
            + (f" The trade in row {' and '.join(map(str, at_once))} has the same time as the split. The draft takes it as {'old' if early else 'new'} shares. Check that by its price." if at_once else ""))
    for _, new in opened:
        ask("corporate action", f"Row {new.n}: {_says(new)}. The row with the old number of shares is missing, so the draft leaves the split out, and the purchase price of later sales is wrong. Work it out by hand.")
    return out, sooner
