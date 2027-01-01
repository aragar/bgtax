"""The account statement of eToro as an Excel file: shares, dividends and interest of one account.

The layout is known only from public descriptions, so what they don't show is refused. The app reads four of its sheets. Account Activity has
every purchase and sale. Closed Positions has each sale again with its purchase, so the two are compared. CFDs, crypto and all else that is not
a share stand in the same tables. They are never read as shares: they are left out, and the draft names them.
"""
import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time as clock, timedelta
from decimal import Decimal
from math import prod

from ..model import Dividend, Income, Question, Records, Split, Trade
from ..recognise import SHEET
from .ibkr import ISIN, place
from .pdf import UnreadableStatement, covers
from .table import rows
from .trading212 import LENT
from .zones import other_day

PLATFORM, CURRENCY = "eToro", "USD"
UNPROVEN = "old or new shares"          # what this asks matters in later years as well
ZERO, CENT, TINY = Decimal(0), Decimal("0.01"), Decimal("0.00001")
ABOUT, CLOSED, ACTIVITY, PAID = "Account Summary", "Closed Positions", "Account Activity", "Dividends"
UNUSED = "Financial Summary", "Glossary", "Holdings", "Open Positions"           # they say nothing that the draft needs
UNITS = "Units / Contracts", "Units"            # the new and the old name of the column
SHARES, CFD, CRYPTO = ("Stocks", "ETF"), "CFD", "Crypto"
ASSETS = *SHARES, CFD, CRYPTO, "Crypto Margin", "OPT", "FUT", "FOP"
COLUMNS = {
    CLOSED: ("Position ID", "Action", "Long / Short", "Amount", *UNITS, "Open Date", "Close Date", "Leverage", "Spread Fees (USD)", "Market Spread (USD)", "Profit (???)", "FX rate at open (USD)", "FX rate at close (USD)", "Open Rate", "Close Rate",
             "Take profit rate", "Stop los? rate", "Overnight Fees and Dividends", "Rollover Fees and Dividends", "Copied From", "Type", "ISIN", "Notes"),
    ACTIVITY: ("Date", "Type", "Details", "Amount", *UNITS, "Realized Equity Change", "Realized Equity", "Balance", "Position ID", "Asset type", "NWA"),
    PAID: ("Date of Payment", "Instrument Name", "Net Dividend Received (???)", "Withholding Tax Rate (%)", "Withholding Tax Amount (???)", "Position ID", "Type", "ISIN", "Net dividends", "Currency", "Franked*", "Unfranked*", "Franking Credits*"),
}
OPEN, CLOSE = "opened", "closed"
KINDS = {               # of a row in Account Activity, by its type
    OPEN: "open position", CLOSE: "position closed", "dividend": "dividend", "interest": "interest payment", "lent": "stocks lending", "split": "corp action: split",
    "moved": r"deposit|withdraw request(?: cancelled)?|transfer: \w{3} ?> ?\w{3}|(?:start|stop) copy|account balance to mirror|mirror balance to account|edit stop loss",
    "fee": r"withdraw fee(?: cancelled)?|(?:deposit|withdrawal|deposit/withdrawal) conversion fee|(?:overnight|weekend) (?:fee|refund)|sdrt|commission(?: \(?on (?:open|close)\)?)?|spread fee|(?:opening|closing|opening and closing) spread",
    "shares": "corp action: .+", "other": "(?:index price )?adjustment|refund|credit|staking|transfer to crypto wallet",
}


def sheets(text):
    """{name of a sheet: its rows}. A row with the name stands before each one."""
    out, its = {}, []
    for cells in csv.reader(text.lstrip("\ufeff").splitlines()):
        if len(cells) == 2 and cells[0] == SHEET:
            its = out.setdefault(cells[1], [])
        else:
            its.append([_cell(c) for c in cells])
    return out


def _cell(text):
    """The file writes nothing as "-", and an amount below zero also in brackets."""
    text = " ".join(text.split())
    return "" if text == "-" else re.sub(r"^\((\d[\d.,]*)\)$", r"-\1", text)


def table(parts, name, source=""):
    names, *rest = parts[name] or [[]]
    return rows([[re.sub(r" ?\(", " (", x) for x in names], *rest], COLUMNS[name], f"{source}, sheet {name}", ".")


def when(row, column="Date"):
    """The time in UTC, as text or as a date of Excel."""
    for form in ("%d/%m/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(row[column], form)
        except ValueError:
            pass
    raise row.wrong(f"{column}: {row[column]!r} is not a time as this file should write it. If another program saved it, such as Excel, download it again")


def what(row):
    """Which kind of row of Account Activity it is, or nothing if the app doesn't know it."""
    return next((kind for kind, sign in KINDS.items() if re.fullmatch(sign, row["Type"], re.I)), "")


def about(parts, source=""):
    """(first day, last day, the day on which the account was opened or None). They are in the sheet Account Summary, each next to its name."""
    says = {row[0].rstrip(":"): next(filter(None, row[1:]), "") for row in parts[ABOUT] if row and row[0]}
    found = {}
    for name in ("Start Date", "End Date", "Date Created"):
        if m := re.fullmatch(r"(?:(\d\d)/(\d\d)/(\d{4})|(\d{4})-(\d\d)-(\d\d))(?:[ T][\d:]+)?", says.get(name, "")):
            found[name] = date(int(m[3] or m[4]), int(m[2] or m[5]), int(m[1] or m[6]))
        elif name != "Date Created":
            raise UnreadableStatement(f"{source}: the sheet {ABOUT} doesn't show the {name}")
    if not re.match(rf"{CURRENCY}\b", says.get("Currency", "")):
        raise UnreadableStatement(f"{source} is about an account in {says.get('Currency', '')[:3] or 'a currency that it does not name'}. The app reads only those in US dollars")
    return found["Start Date"], found["End Date"], found.get("Date Created")


def marks(text):
    """The numbers of the positions. If two files have one in common, they are of one account."""
    return {row["Position ID"] for row in table(sheets(text), ACTIVITY)} - {""}


def _units(row):
    return row.amount(next((name for name in UNITS if name in row), UNITS[0]))


def money(row):
    """The amount of a row that can also have none."""
    return row.amount("Amount") if row["Amount"] else ZERO


def ticker(row):
    """TSTA from TSTA/USD, which can have the ratio of a split after it."""
    if not (m := re.fullmatch(r"(\S.*)/[A-Za-z]{3}(?: .*)?", row["Details"])):
        raise row.wrong(f"Details: {row['Details']!r} doesn't name a share as this file should write it")
    return m[1]


def type_of(row, column):
    """What a position is. A short or leveraged one is a CFD, whatever else it says."""
    if row[column] not in ASSETS:
        raise row.wrong(f"the app doesn't know the type {row[column]!r}, so it isn't clear if this is a share")
    return CFD if "Leverage" in row and (row["Long / Short"] != "Long" or row.amount("Leverage") != 1) else row[column]


def _isin(row):
    if row.get("ISIN") and not re.fullmatch(ISIN, row["ISIN"]):
        raise row.wrong(f"{row['ISIN']!r} is not an ISIN")
    return row.get("ISIN")


def _plain(number, digits=6):
    return f"{round(number, digits).normalize():f}"


def _few(those, most=5):
    return ", ".join(those[:most]) + f" and {len(those) - most} more" * (len(those) > most)


@dataclass
class Move:
    """A purchase, or a sale with units below zero."""
    time: datetime
    symbol: str
    units: Decimal
    amount: Decimal
    position: str
    row: object
    until: datetime | None = None       # of a purchase that only Closed Positions shows: when it was sold. Its units are those of that time


def _move(time, row, units, amount, symbol, **more):
    if units <= 0 or amount < 0:
        raise row.wrong(f"{units} shares for {amount} {CURRENCY}")
    return Move(time, symbol, units, amount, row["Position ID"], row, **more)


def statement(text, year, source, partial=False):
    parts = sheets(text)
    if lacks := [name for name in (ABOUT, CLOSED, ACTIVITY, PAID) if name not in parts]:
        raise UnreadableStatement(f"{source} has no sheet {' or '.join(lacks)}. Download the account statement of eToro as an Excel file, in English")
    if other := [name for name, its in parts.items() if name not in (ABOUT, CLOSED, ACTIVITY, PAID, *UNUSED) and any(map(any, its))]:
        raise UnreadableStatement(f"{source}: the app doesn't know the sheet {' or '.join(other)}")
    first, last, made = about(parts, source)
    whole = made is not None and first <= made
    if first > date(year, *((12, 31) if whole else (1, 1))) or last < first or last.year <= year and not covers(date(year, 1, 1), last, year, partial):
        raise UnreadableStatement(f"{source} is for {first} to {last}, not for the whole of {year}. Download one from the day you opened the account to 31 December {year}")
    r = Records(covered=[(PLATFORM, y) for y in range(made.year if whole else first.year + (first > date(first.year, 1, 1)), year + 1)])
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    ask("new file", "The app knows this file only from public descriptions, and nobody has compared a real one with it yet. Compare one purchase, one sale and one dividend in the draft with eToro.")
    if not whole:
        ask("period", f"The file starts on {first}, " + (f"but you opened the account on {made}" if made else "and doesn't say when you opened the account") + ". It shows what you paid for the shares that you sold since then, but not for others that you bought before. "
            "They can change the average price. Download it from the day you opened the account, or add your older files too.")

    activity = sorted(((when(row), row, what(row)) for row in table(parts, ACTIVITY, source)), key=lambda x: x[0])
    if unknown := next((row for _, row, kind in activity if not kind), None):
        raise unknown.wrong(f"the app doesn't know the kind of row {unknown['Type']!r}")
    mine = [(time, row, kind) for time, row, kind in activity if kind in (OPEN, CLOSE, "dividend", "split") and type_of(row, "Asset type") in SHARES]
    symbols, both, others = {row["Position ID"]: ticker(row) for _, row, _ in mine}, table(parts, CLOSED, source), defaultdict(list)
    for row in both:
        if (asset := type_of(row, "Type")) not in SHARES:
            if row["Position ID"] in symbols:
                raise row.wrong(f"position {row['Position ID']} has the type {asset} here, but it is a share in the sheet {ACTIVITY}")
            others[asset].append(row)
    if lost := next((row for _, row, kind in activity if kind == CLOSE and row["Position ID"] not in {x["Position ID"] for x in both}), None):
        raise lost.wrong(f"position {lost['Position ID']} was closed, but the sheet {CLOSED} doesn't have it")
    closed, paid = [row for row in both if type_of(row, "Type") in SHARES], table(parts, PAID, source)
    own = {row["Position ID"]: _isin(row) for row in (*closed, *paid) if _isin(row)}
    known = defaultdict(set)
    for position, isin in own.items():
        known[symbols.get(position)].add(isin)
    isin = lambda position, symbol: own.get(position) or (next(iter(known[symbol])) if len(known[symbol]) == 1 else "")

    bought = [_move(time, row, _units(row), row.amount("Amount"), ticker(row)) for time, row, kind in mine if kind == OPEN]
    sold = [_move(time, row, _units(row), row.amount("Amount"), ticker(row)) for time, row, kind in mine if kind == CLOSE]
    _compare(sold, closed, source)
    pairs = _pairs(bought, closed, symbols, first, ask)
    for x in sold:
        x.units = -x.units
    moves = sorted([*bought, *sold], key=lambda x: (x.time, x.units < 0))
    splits = defaultdict(dict)
    for time, row, kind in mine:
        if kind == "split":
            if not (m := re.search(r" (\d+(?:\.\d+)?) ?: ?(\d+(?:\.\d+)?)$", row["Details"])) or not Decimal(m[1]) * Decimal(m[2]):
                raise row.wrong(f"Details: {row['Details']!r} doesn't show the ratio of the split as this file should write it")
            splits[ticker(row)].setdefault((time.date(), Decimal(m[1]), Decimal(m[2])), time)         # there is a row for each position
    for symbol, its in splits.items():
        its = splits[symbol] = sorted((time, new, old) for (_, new, old), time in its.items())
        if _in_old_shares(its, [x for x in pairs if x[1].symbol == symbol], [x for x in bought if x.symbol == symbol and not x.until]):
            ask(UNPROVEN, f"{symbol}: the file has a split on {' and '.join(dict.fromkeys(str(time.date()) for time, *_ in its))}. Nothing in it shows if it writes the purchases from before that in old or in new shares, so the draft takes them as old ones. "
                "Compare the number of shares with eToro. If the draft has another one, leave this file out and enter its purchases and sales by hand.")
    _fits(pairs, bought, splits, source)
    for symbol, its in splits.items():
        for day, new, old, before in _held(its, [x for x in moves if x.symbol == symbol]):
            if day.year <= year:
                r.splits.append(Split(day, (isin("", symbol), symbol), (isin("", symbol), symbol), new, old, before, before * new / old, source, (PLATFORM,), whole))
                ask("split", f"{symbol}: a split, {new} for {old}, after the close of {day}. By this file you had {f'{_plain(before)} before it and {_plain(before * new / old)} after it' if before else 'none before it'}. The price you paid carries over. "
                    "Check the number of shares at eToro, because no real file has shown yet how it writes a split.")
    names = {symbols.get(row["Position ID"]): row["Instrument Name"] for row in paid} | {(symbol := symbols[row["Position ID"]]): row["Action"].removeprefix("Buy ").removesuffix(f" ({symbol})") for row in closed}
    for x in moves:
        day = x.time.date()
        if day.year > year:
            continue
        r.names[x.symbol] = names.get(x.symbol) or x.symbol
        (r.trades if day.year == year else r.earlier).append(Trade(
            PLATFORM, x.symbol, "stock", day, day, "", x.units, x.amount if x.units < 0 else -x.amount, CURRENCY, source, isin(x.position, x.symbol), place(f"{x.time:%H:%M:%S}", x.row.n, False),
            sec_type="ETF" if "ETF" in (x.row.get("Asset type"), x.row.get("Type")) else "", delisted=x.units < 0 and not x.amount, row=x.row.n, sold=x.until and x.until.date(), local=other_day(x.time)))
        if not x.amount and day.year == year:
            ask("no price", f"{'Sold' if x.units < 0 else 'Bought'} on {day}: {_plain(abs(x.units))} {x.symbol} for a price of zero. " + ("The draft takes them as removed without a payment. " if x.units < 0 else "The draft counts them with a cost of zero. ")
                + "Check at eToro what happened. If shares were exchanged for those of another company, their purchase price can carry over.")

    for asset, its in others.items():
        if its := [(row, row.amount("Profit (USD)")) for row in its if when(row, "Close Date").year == year]:
            ask("other income", f"{len(its)} position{'s' * (len(its) > 1)} closed in {year} with the type {asset}, not a share: " + _few(["{} ({}, {} USD)".format(row["Position ID"], row["Action"], n) for row, n in its]) + ". By eToro's figures the gains are "
                + f"{sum((n for _, n in its if n > 0), ZERO)} and the losses {-sum((n for _, n in its if n < 0), ZERO)} {CURRENCY}. The app can't work out the tax on them, so the draft leaves them out. "
                + {CRYPTO: "Declare the sales of crypto yourself, in Appendix 5 under code 5082.", CFD: "Declare them yourself. By a public summary of NAP's answer, income from CFDs goes in Appendix 5 under code 508."}.get(asset, "Check what you have to declare."))
    _money(r, [(time, row, kind) for time, row, kind in activity if time.year == year], [x for x in activity if x[0].year < year and x[2] == "shares"], ask, source)
    _dividends(r, paid, sum((row.amount("Amount") for _, row, kind in activity if kind == "dividend"), ZERO), {row["Position ID"]: asset for asset, its in others.items() for row in its}, symbols, isin, year, ask, source)
    if unknown := sorted({x.symbol for x in [*r.trades, *r.dividends] if not x.isin}):
        ask("isin", f"The file gives no ISIN for {', '.join(unknown)}. Add them under [isins] in profile.toml.")
    if r.trades or r.earlier:
        ask("holding", "The file doesn't list the shares that you own, so the list for Appendix 8, part I leaves them out. If your portfolio at eToro has another number of shares than the purchases on file, a purchase, a sale or a split is missing.")
    if r.trades:
        ask("settlement date", "This file doesn't show when a trade was settled. The day of the trade is used.")
    return r


def _compare(sold, closed, source):
    """Both sheets have to show the same sales. There can be more than one row for a position, because a part of it can be sold."""
    sums = defaultdict(lambda: [ZERO] * 5)
    for x in sold:
        its = sums[x.position]
        its[0], its[1], its[4] = its[0] + x.units, its[1] + x.amount, its[4] + 1
    for row in closed:
        its = sums[row["Position ID"]]
        its[2], its[3], its[4] = its[2] + _units(row), its[3] + row.amount("Amount") + row.amount("Profit (USD)"), its[4] + 1
    for position, (units, amount, its_units, its_amount, n) in sums.items():
        if abs(units - its_units) > n * TINY or abs(amount - its_amount) > n * CENT:
            raise UnreadableStatement(f"{source}: of position {position}, {units} shares were sold for {amount} {CURRENCY} by the sheet {ACTIVITY}, but {its_units} for {its_amount} by {CLOSED}")


def _pairs(bought, closed, symbols, first, ask):
    """[(a row of Closed Positions, its purchase)]. A purchase from before the file starts is only in that row, so it is added to `bought`.
    If a part of a position was sold, it can have a number of its own. Then it was opened in the same second as the whole."""
    by_number, by_time, out = {x.position: x for x in bought}, {(x.symbol, x.time): x for x in bought}, []
    for row in closed:
        opened, symbol = when(row, "Open Date"), symbols[row["Position ID"]]
        if whole := by_number.get(row["Position ID"]) or by_time.get((symbol, opened)):
            out.append((row, whole))
            continue
        bought.append(x := _move(opened, row, _units(row), row.amount("Amount"), symbol, until=when(row, "Close Date")))
        if opened.date() >= first:
            ask("purchase", f"The sheet {CLOSED} shows position {x.position}, {x.units.normalize():f} {symbol} bought on {opened.date()} for {x.amount} {CURRENCY}, but {ACTIVITY} has no purchase at that time. The draft counts it. "
                "If it is a part of another purchase, that one counts twice. Check at eToro how many you bought.")
    return out


def _ratio(its, start, end=datetime.max):
    """How many shares one became between two times."""
    return prod((new / old for time, new, old in its if start < time <= end), start=Decimal(1))


def _in_old_shares(its, pairs, bought):
    """Makes sure that purchases have the number of shares from before a split. Returns True if no sale shows how the file writes them.

    Public descriptions show a purchase in the shares of its day, also if they were split later. But no real file has confirmed that. If a part was sold after the split, the two
    sheets show it: what the part had cost, against the price of the whole purchase. Purchases that are in new shares already get the old number, because the split counts for every share."""
    new = proven = False
    for row, x in pairs:
        sold, all_of_them = _ratio(its, x.time, when(row, "Close Date")), _ratio(its, x.time)
        cost, part = row.amount("Amount"), _units(row) / sold * x.amount / x.units
        as_old, as_new = (abs(n - cost) <= CENT + cost / 100 for n in (part, part * all_of_them))
        new |= as_new and not as_old
        proven |= as_new != as_old and (as_new or sold != 1)            # a sale from before the split shows nothing: if its own number was changed too, it fits as well
    if new:
        for x in bought:
            x.units /= _ratio(its, x.time)
    return not proven and any(_ratio(its, x.time) != 1 for x in bought)


def _held(its, moves):
    """[(day, new, old, shares before it)] for the splits of a share. The app counts a split after the close of the day before, so what was traded on its day but before it gets the new number."""
    night = lambda time: datetime.combine(time, clock.max)
    for x in moves:
        seen = x.until or x.time
        x.units *= _ratio(its, seen, night(seen))
    held = lambda time: sum((x.units * _ratio(its, night(x.time), time - timedelta(microseconds=1)) / (_ratio(its, night(x.time), night(x.until)) if x.until else 1) for x in moves if x.time.date() < time.date()), ZERO)
    return [(time.date() - timedelta(1), new, old, Decimal(_plain(held(time), 10))) for time, new, old in its]


def _fits(pairs, bought, splits, source):
    """What was sold can't be more than was bought, or have another price."""
    left = defaultdict(Decimal)
    for x in bought:
        left[x.symbol, x.time] += x.units
    for row, x in pairs:
        units, cost = _units(row) / _ratio(splits.get(x.symbol, ()), x.time, when(row, "Close Date")), row.amount("Amount")
        left[x.symbol, x.time] -= units
        if abs(units / x.units * x.amount - cost) > CENT + cost / 100:
            raise row.wrong(f"position {row['Position ID']} had cost {cost} {CURRENCY}, but the purchase in the sheet {ACTIVITY} has another price: {x.amount} for {x.units.normalize():f} {x.symbol}")
        if left[x.symbol, x.time] < -len(pairs) * TINY:
            raise row.wrong(f"by this row, more {x.symbol} were sold than the sheet {ACTIVITY} shows as bought on {x.time.date()}")


def _money(r, activity, sooner, ask, source):
    """Interest, fees, and what the draft leaves out. sooner: rows of earlier years that can change how many shares you have."""
    interest, lent, fees, other = defaultdict(Decimal), ZERO, ZERO, defaultdict(list)
    for time, row, kind in (*sooner, *activity):
        if kind not in ("interest", "lent", "fee", "shares", "other"):
            continue
        amount = money(row)
        if kind == "fee":
            fees += -abs(amount) if re.search("refund|cancelled", row["Type"], re.I) else abs(amount)
        elif kind in ("shares", "other") or amount < 0:
            other[kind == "shares", row["Type"]].append((time, row, amount))
        else:
            interest[time.date(), other_day(time)] += amount
            lent += amount * (kind == "lent")
    r.income = [Income(PLATFORM, "603", amount, CURRENCY, source, day, local=local) for (day, local), amount in sorted(interest.items(), key=lambda x: (x[0][0], x[0][1] or x[0][0])) if amount]
    for (shares, name), its in other.items():
        says = f"{len(its)} row{'s' * (len(its) > 1)} of the type {name}: " + _few([" ".join(filter(None, (row["Details"], f"on {time.date()}", f"{amount} {CURRENCY}" * bool(amount)))) for time, row, amount in its])
        ask("corporate action" if shares else "other income", says + (". The draft leaves this out, because it isn't clear how it changes your shares. If you got or lost shares, enter the purchases by hand." if shares else
            ". The draft leaves this out. Check at eToro what it was and if it belongs in your return."))
    if lent:
        ask("lent shares", LENT.format(f"{lent} {CURRENCY}"))
    if fees > 0:
        ask("fees", f"eToro charged {fees} {CURRENCY} in fees, also for CFDs. They are not deducted.")


def _dividends(r, paid, total, others, symbols, isin, year, ask, source):
    """The sheet has a row for each position. The amounts are what was left after foreign tax, which stands next to them. others: what the positions are that were closed and weren't shares."""
    sums, listed, left = {}, ZERO, []
    for row in paid:
        day, net = when(row, "Date of Payment").date(), row.amount("Net Dividend Received (USD)")
        tax, name, position = row["Withholding Tax Amount (USD)"], row["Instrument Name"], row["Position ID"]
        listed += net
        if day.year != year:
            continue
        if (asset := others.get(position) or type_of(row, "Type")) not in SHARES or net <= 0:
            left.append(f"{name} ({asset}) on {day}, {net} {CURRENCY}")
            continue
        gross = net + (taken := row.amount("Withholding Tax Amount (USD)") if tax else ZERO)
        if rate := row["Withholding Tax Rate (%)"]:
            if not (m := re.fullmatch(r"(\d+(?:\.\d+)?) ?%", rate)) or abs(gross * Decimal(m[1]) / 100 - taken) > CENT + gross / 200:
                raise row.wrong(f"a tax of {tax or 'nothing'} on {gross} {CURRENCY} doesn't fit the rate of {rate}")
        if taken < 0:
            raise row.wrong(f"a tax of {taken} {CURRENCY}")
        symbol = symbols.get(position) or next((s for p, s in symbols.items() if _isin(row) and isin(p, s) == _isin(row)), name)
        its = sums.setdefault((day, symbol, _isin(row), name, not tax), [ZERO, ZERO])
        its[0], its[1] = its[0] + gross, its[1] + taken
    r.dividends = [Dividend(symbol, code or isin("", symbol), name, day, gross, tax, CURRENCY, source, after_tax=no_tax, says_none=no_tax) for (day, symbol, code, name, no_tax), (gross, tax) in sums.items()]
    if left:
        ask("other income", f"{len(left)} payment{'s' * (len(left) > 1)} in the sheet {PAID} that {'are' if len(left) > 1 else 'is'} not a dividend from a share: {_few(left)}. The draft leaves this out. Check at eToro what it was and if it belongs in your return.")
    if abs(total - listed) > CENT * (len(paid) + 1):
        ask("dividends differ", f"The sheet {PAID} has {listed} {CURRENCY} in all, but the dividends in {ACTIVITY} add up to {total}. The draft uses the first sheet. Compare the dividends of {year} with eToro.")
