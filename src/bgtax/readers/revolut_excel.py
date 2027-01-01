"""The account statement of Revolut Securities as an Excel file or a CSV: one table with the trades, dividends and fees of an account.

The layout is known only from public descriptions, so what they don't show is refused. It says less than the PDF. The market of a sale, the
ISINs, the foreign tax, what you own at the end and the days that it covers are not in it, so these are questions.
"""
import csv
import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from ..model import Dividend, Income, Question, Records, Split, Trade
from .ibkr import ISIN, place
from .pdf import UnreadableStatement
from .revolut import PLATFORM, _splits
from .table import rows
from .zones import other_day

CENT, CLOSE = Decimal("0.01"), Decimal("0.001")
COLUMNS = "Date", "Ticker", "Type", "Quantity", "Price per share", "Total Amount", "Currency", "FX Rate"
BUY, SELL = "bought", "sold"
KINDS = {
    BUY: r"BUY(?: - [A-Z ]+)?", SELL: r"SELL(?: - [A-Z ]+)?", "split": "STOCK SPLIT", "dividend": "DIVIDEND", "tax": r"DIVIDEND TAX \(CORRECTION\)",
    "moved": r"CASH (?:TOP-UP|WITHDRAWAL)", "transfer": r"TRANSFER FROM REVOLUT .+ TO REVOLUT .+", "fee": r"(?:CUSTODY|ROBO MANAGEMENT) FEE(?: REVERSAL)?|COMMISSION",
    "coupon": "BOND COUPON", "repaid": "BOND REDEMPTION", "shares": r"MERGER - (?:STOCK|CASH)|SPINOFF|POSITION CLOSURE", "other": "RETURN OF CAPITAL|REWARD",         # no public description says what these mean for the tax
}


def what(row):
    """Which kind of row it is, or nothing if the app doesn't know it. By public descriptions the ticker of a bond is its ISIN."""
    kind = next((k for k, sign in KINDS.items() if re.fullmatch(sign, row["Type"])), "")
    if row["Type"] == "REWARD" and row["Quantity"]:
        return "shares"
    return "bond" if kind in (BUY, SELL) and re.fullmatch(ISIN, row["Ticker"]) else kind


def when(row):
    try:
        return datetime.fromisoformat(re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{3}|\.\d{6})?)Z?", row["Date"])[1])
    except (TypeError, ValueError):
        raise row.wrong(f"Date: {row['Date']!r} is not a time as this file should write it. If the file is old or another program saved it, download it again") from None


def table(text, source=""):
    """[(time, row)] in the order of time."""
    return sorted(((when(row), row) for row in rows(csv.reader(text.lstrip("\ufeff").splitlines()), COLUMNS, source, ".")), key=lambda x: x[0])


def marks(text):
    """What tells each row apart. The rows have no number, but their time is so exact that two files with the same row are of one account.
    A split or a dividend can be booked for all accounts at once, so there the number of shares or the amount has to be the same too."""
    found = table(text)
    decimal = _decimal(row for _, row in found)

    def size(row):              # as numbers, because one file can write 4 and another one 4.0
        try:
            return row["Quantity"] and row.amount("Quantity", decimal), row["Total Amount"] and _money(row, "Total Amount")
        except UnreadableStatement:             # in a row that the reader didn't need
            return row["Quantity"], row["Total Amount"]
    return {(time, row["Type"], row["Ticker"], *(() if what(row) in (BUY, SELL, "moved") else size(row))) for time, row in found}


def _money(row, name):
    return row.money(name, row["Currency"])


def _says(row):
    """A row that the app can't use, in words."""
    return f"Row {row.n}: " + ", ".join(filter(None, (f"{row['Type']} on {when(row).date()}", row["Ticker"], row["Quantity"] and f"{row['Quantity']} share{'s' * (row['Quantity'] != '1')}", row["Total Amount"] and "{} {}".format(*_money(row, "Total Amount")))))


def _decimal(those):
    """The sign before the decimals of a quantity. By public descriptions it is a point, as in the amounts, but one shows a comma. So the rows have to say it: those that can be read
    in one way only, and trades by their price and total. Without an answer, a quantity such as 1.375 is refused, because it can also be 1375."""
    signs = set(".,")
    for row in (row for row in those if row["Quantity"]):
        can = {}
        for sign in ".,":
            try:
                can[sign] = row.amount("Quantity", sign)
            except UnreadableStatement:
                pass
        if len(can) == 2 and can["."] == can[","]:
            continue                # a whole number
        if len(can) == 2 and what(row) in (BUY, SELL):
            price, total = _money(row, "Price per share")[0], _money(row, "Total Amount")[0]
            can = {sign: n for sign, n in can.items() if 2 * abs(n * price - total) < total}              # with the wrong sign it is a thousand times off
        if len(can) < 2:
            signs &= {*can}
    return signs.pop() if len(signs) == 1 else ""


def _trade(row, time, n, sold, source, decimal):
    """(the trade, what Revolut took for it). The price is rounded, mostly to cents. By public descriptions the total has Revolut's costs in it, but no column shows them."""
    quantity, (price, currency), (total, _) = row.amount("Quantity", decimal), _money(row, "Price per share"), _money(row, "Total Amount")
    worth, rounded = quantity * price, quantity * min(CENT, Decimal(1).scaleb(price.as_tuple().exponent)) / 2 + CENT
    costs = worth - total if sold else total - worth
    if min(quantity, price, total) <= 0 or costs < -rounded:
        raise row.wrong(f"{quantity} shares for {price} {currency} each don't fit the total of {total} {currency}")
    amount = total if costs <= rounded else round(worth, 2)
    return Trade(PLATFORM, row["Ticker"], "stock", time.date(), time.date(), "", -quantity if sold else quantity, amount if sold else -amount, currency, source, seq=place(f"{time:%H:%M:%S}", n, False), row=row.n, local=other_day(time)), abs(amount - total)


def statement(text, year, source):
    r, found = Records(), [x for x in table(text, source) if x[0].year <= year]
    if not found or found[-1][0].year < year:
        raise UnreadableStatement(f"{source} has no rows for {year}. Download the account statement again, for all time")
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    ask("new file", "The app knows this file only from public descriptions, and nobody has compared a real one with it yet. Compare one purchase, one sale and one dividend in the draft with the Revolut app. "
        "Revolut gives the same statement as a PDF, which shows more. If you add that too, the app compares the two.")
    ask("period", f"The file doesn't say which days it covers. Its first row is of {found[0][0].date()} and its last one up to the end of {year} is of {found[-1][0].date()}, in UTC. " + ("" if found[0][1]["Type"] == "CASH TOP-UP" else
        "The first one isn't money that you paid in, so older rows are probably missing. ") + "Check that you downloaded it for all time, because the tax on a sale depends on every purchase before it.")
    fees, costs, corrected, moves, held, unsure = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal), defaultdict(list), defaultdict(Decimal), set()
    decimal = _decimal(row for _, row in found)
    for n, (time, row) in enumerate(found):
        kind, day, symbol = what(row), time.date(), row["Ticker"]
        if not kind:
            raise row.wrong(f"the app doesn't know the kind of row {row['Type']!r}")
        if kind in (BUY, SELL, "split", "dividend", "tax") and not symbol:
            raise row.wrong("the ticker is missing")
        if kind in (BUY, SELL):
            trade, cost = _trade(row, time, n, kind == SELL, source, decimal)
            (r.trades if day.year == year else r.earlier).append(trade)
            moves[symbol].append((time, trade.quantity, False))
            held[symbol] += trade.quantity
            costs[trade.currency] += cost if day.year == year else 0
        elif kind == "split":
            if not (added := row.amount("Quantity", decimal)):
                raise row.wrong("the split doesn't change the number of shares")
            if day.year == year and row["Total Amount"] and _money(row, "Total Amount")[0]:
                ask("corporate action", f"{_says(row)}. The money is not in the draft. Check in the Revolut app what it was. If you were paid for a part of a share, that is a sale to declare.")
            moves[symbol].append((time, added, True))
            held[symbol] += added
        elif kind == "transfer":
            if row["Quantity"] and (more := row.amount("Quantity", decimal) - held[symbol]) > CLOSE:
                unsure.add(symbol)
                ask("corporate action", f"Row {row.n}: Revolut moved {row['Quantity']} {symbol} to another of its companies on {day}, but the rows before it show {more.normalize():f} fewer. So a purchase or a split is missing, and what you paid "
                    "for later sales can be wrong. Download the file for all time, or enter the purchases by hand.")
        elif kind == "shares":              # also in an earlier year, because it decides what the year starts with
            unsure.add(symbol)
            ask("corporate action", f"{_says(row)}. The draft leaves it out, because it isn't clear how it changes your shares. If you were paid for shares, that is a sale to declare. If you got or lost shares, enter the purchases by hand.")
        elif day.year < year or kind == "moved":
            continue
        elif kind == "fee":
            amount, currency = _money(row, "Total Amount")
            fees[currency] -= amount
        elif kind == "tax":
            amount, currency = _money(row, "Total Amount")
            corrected[day, symbol, currency] += amount
        elif kind == "bond":
            ask("bond", f"{_says(row)}. This looks like a bond, because its ticker is an ISIN. " + ("The draft leaves the purchase out. Keep what the Revolut app shows about it, because its price counts when you sell the bond or when it's paid back."
                if re.fullmatch(KINDS[BUY], row["Type"]) else "The draft leaves the sale out, because the file doesn't say how much of the amount is interest that came with the price. Unless it was a government bond, sold on a regulated market or a growth "
                "market in the EU or the EEA, add what you got and what you had paid to Appendix 5, table 2, code 508."))
        elif kind == "repaid":
            ask("bond", f"{_says(row)}. The bond was paid back, and the draft leaves that out. If you got more than you had paid for it, the difference is interest. Add it under manual_income in profile.toml, with the code 603.")
        elif kind == "coupon" and _money(row, "Total Amount")[0] > 0:
            amount, currency = _money(row, "Total Amount")
            r.income.append(Income(PLATFORM, "bond", amount, currency, source, day, symbol if re.fullmatch(ISIN, symbol) else "", symbol=symbol or "without a ticker", local=other_day(time)))
        elif kind in ("coupon", "other") or _money(row, "Total Amount")[0] <= 0:
            ask("other income", f"{_says(row)}. The draft leaves it out. Check in the Revolut app what it was and if it belongs in your return.")
        else:
            amount, currency = _money(row, "Total Amount")
            r.dividends.append(Dividend(symbol, "", symbol, day, amount, Decimal(0), currency, source, after_tax=True, local=other_day(time)))
    for symbol, its in sorted(moves.items()):
        for day, had, added, ratio in _splits(its, None if symbol in unsure else held[symbol]):
            says = f"{symbol}: a split on the morning of {day + timedelta(1)} {'added' if added > 0 else 'took away'} {abs(added).normalize():f} shares"
            if had is not None and had + added <= CLOSE:
                ask("corporate action", f"{says}, and by the rows before it that is all you had. The draft leaves the split out, so they stay on your list. Check in the Revolut app what you got for them. If it was money, that is a sale to declare.")
                continue
            if not ratio:
                ask("corporate action", f"{says}, but it isn't clear how many there were before it. The draft leaves the split out, so the purchase price of later sales is wrong. If the file isn't for all time, download one that is. Otherwise work out the price by hand.")
                continue
            r.splits.append(Split(day, *[("", symbol)] * 2, *ratio, had, had + added, source, (PLATFORM,)))
            ask("corporate action", f"{says}. By the rows before it you had {had.normalize():f}, so it looks like {ratio[0]} for {ratio[1]}, and the draft uses that unless another file shows another ratio. Check it in the Revolut app, because another one means that a purchase is missing. The price you paid carries over.")
    if unknown := sorted({x.symbol for x in [*r.trades, *r.dividends]}):
        ask("isin", f"The file gives no ISIN for {', '.join(unknown)}. Add them under [isins] in profile.toml.")
    if r.trades or r.earlier:
        ask("holding", "The file doesn't list the shares that you own, so the list for Appendix 8, part I leaves them out. The PDF of the same statement has them, so add that too.")
    if coupons := [f"{x.amount} {x.currency} on {x.on}" for x in r.income]:
        ask("foreign tax", f"The draft counts the interest on bonds as the file shows it: {', '.join(coupons)}. The file doesn't say if foreign tax was taken off. Look for it in the Revolut app, because you have to declare the amount before that tax.")
    if r.trades:
        ask("settlement date", "This file doesn't show when a trade was settled. The day of the trade is used.")
    if changed := [f"{symbol} by {amount} {currency} on {day}" for (day, symbol, currency), amount in corrected.items() if amount]:              # most come in pairs that cancel each other at once
        ask("tax correction", f"Revolut corrected the foreign tax on dividends: {', '.join(changed)}. The draft doesn't use that. When you enter the tax of these dividends, take what was withheld in the end.")
    listed = lambda sums: ", ".join(f"{a} {c}" for c, a in sorted(sums.items()) if a)
    if listed(costs):
        ask("fees", f"The totals of your trades differ from shares x price by {listed(costs)}. That looks like Revolut's costs, but the file has no column for them. They are not deducted.")
    if listed(fees):
        ask("fees", f"Revolut charged {listed(fees)} in fees. They are not deducted.")
    return r
