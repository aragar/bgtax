"""Account Statement of Revolut Securities (own trades and the robo-advisor), for any period that covers the year, and the foreign tax from its profit and loss statement."""
import csv
import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import accumulate

from ..model import Dividend, Holding, Question, Records, Split, Trade, Withheld
from .ibkr import ISIN, place
from .pdf import UnreadableStatement, covers
from .table import PENCE, Row

PLATFORM = "Revolut"
CURRENCY = {"€": "EUR", "US$": "USD", "$": "USD", "£": "GBP"}
MONEY = r"-?(?:US\$|\$|€|£)-?[\d,]+(?:\.\d+)?"
DAY = r"(\d{2} [A-Z][a-z]{2} \d{4})"
ROW = re.compile(rf"^{DAY} (\d{{2}}:\d{{2}}:\d{{2}}) \S+ (.+)$")
TRADE = re.compile(rf"^(\S+) Trade - \w+ ([\d.,]+) {MONEY} (Buy|Sell) ({MONEY}) {MONEY} {MONEY}$")
DIVIDEND = re.compile(rf"^(\S+) Dividend ({MONEY}) {MONEY} {MONEY}$")
SPLIT = re.compile(rf"^(\S+) Stock split ([\d.,]+) {MONEY} {MONEY} {MONEY}$")
CASH = re.compile(rf"^Cash (?:top-up|withdrawal) {MONEY} {MONEY} {MONEY}$")
FEE = re.compile(rf"^(?:Robo management|Custody) fee ({MONEY}) {MONEY} {MONEY}$")
SOLD, PAID = "Income from Sells", "Other income & fees"         # the tables of the profit and loss statement
COLUMNS = "Date", "Symbol", "Security name", "ISIN", "Country", "Gross amount", "Withholding tax", "Net Amount", "Currency"
NOTHING = re.compile(r"[$€£]?0(?:\.0+)?")          # a tax of zero can be $0 in any currency
POSITION = re.compile(rf"^(\S+) (.+?) ([A-Z]{{2}}[A-Z0-9]{{9}}\d) ([\d.,]+) ({MONEY}) {MONEY} [\d.]+%$")


def _money(text):
    sign = -1 if "-" in text else 1
    unit, digits = re.fullmatch(r"-?(US\$|\$|€|£)-?([\d,.]+)", text).groups()
    return sign * Decimal(digits.replace(",", "")), CURRENCY[unit]


def _day(text):
    return datetime.strptime(text, "%d %b %Y").date()


def _ratio(before, added, rows, most=20):
    """(2, 1) if 10 shares get 10 more. Each of the rows can round a part of a share, so with those the ratio is only close."""
    if before <= 0:
        return None
    digits = max(0, *(-x.normalize().as_tuple().exponent for x in (before, added)))
    error = rows * Decimal(1).scaleb(-digits) if digits else 0
    for allowed in (0, error if error * 400 < before else 0):           # with too few shares, one ratio is as close as another
        for old in range(1, most + 1):
            new = round((before + added) * old / before)
            if new > 0 and abs(before * new - (before + added) * old) <= allowed * old:
                return Decimal(new), Decimal(old)


def _splits(moves, left):
    """The statement prints only how many shares a split added. How many there were before follows from those at its end.

    moves: (time, change in the number of shares, if it is a split) of one share, in their order. left: shares at the end of the statement, or None if it doesn't say.
    Returns (day, shares before or None, shares added, ratio or None) of each split. The day is the last one with old shares.
    """
    found = []
    if left is not None and min(accumulate((-change for _, change, _ in reversed(moves)), initial=left)) < Decimal("-0.001"):
        left = None                     # you can't have had less than none, so they are listed under another ticker
    for n, (time, change, is_split) in reversed([*enumerate(moves)]):
        left = left if left is None else left - change
        if is_split:
            day = time.date()
            clear = left is not None and not any(t.date() == day for t, *_ in moves[:n])        # Revolut books it in the morning, before the first trade in new shares
            found.append((day - timedelta(1), left, change, _ratio(left, change, len(moves)) if clear else None))
    return found[::-1]


def statement(text, year, source, partial=False):
    period = re.search(rf"Period {DAY} - {DAY}", text)
    if "Revolut Securities" not in text or not period:
        raise UnreadableStatement(f"{source} is not a Revolut account statement in English")
    first, last = map(_day, period.groups())
    if first > datetime(year, 1, 1).date() or last.year <= year and not covers(datetime(year, 1, 1).date(), last, year, partial):
        raise UnreadableStatement(f"{source} covers {first} to {last}. Download one that covers the whole of {year}")
    r, isins, trades, fees = Records(), {}, [], {}
    end, moves, unsure = {}, defaultdict(list), set()               # for the splits
    for line in text.splitlines():
        if m := POSITION.match(line.strip()):
            isins[m[1]], end[m[1]] = (m[3], m[2]), Decimal(m[4].replace(",", ""))
            if last.year == year:               # what was owned on the last day of the statement
                r.holdings.append(Holding(m[1], m[3], m[2], end[m[1]], _money(m[5])[1], source, "ETF" in m[2] or "UCITS" in m[2]))
    for n, line in enumerate(text.splitlines()):
        row = ROW.match(line.strip())
        if not row:
            if re.match(DAY + r" \d{2}:", line.strip()):
                raise UnreadableStatement(f"{source}: this row could not be read: {line.strip()}")
            continue
        day, rest = _day(row[1]), row[3]
        time = datetime.combine(day, datetime.strptime(row[2], "%H:%M:%S").time())
        if m := SPLIT.match(rest):
            moves[m[1]].append((time, Decimal(m[2].replace(",", "")), True))
        elif m := TRADE.match(rest):
            amount, currency = _money(m[4])
            sold, isin = m[3] == "Sell", isins.get(m[1], ("", ""))
            quantity = Decimal(m[2].replace(",", ""))
            moves[m[1]].append((time, -quantity if sold else quantity, False))
            if day.year > year:
                continue
            trades.append(Trade(PLATFORM, m[1], "stock", day, day, "", -quantity if sold else quantity, amount if sold else -amount, currency, source,
                                isin[0], place(row[2], n, False), False, "ETF" if "ETF" in isin[1] or "UCITS" in isin[1] else ""))
        elif m := DIVIDEND.match(rest):
            if day.year == year:
                amount, currency = _money(m[2])
                isin = isins.get(m[1], ("", m[1]))
                r.dividends.append(Dividend(m[1], isin[0], isin[1], day, amount, Decimal(0), currency, source, after_tax=True))
        elif m := FEE.match(rest):
            if day.year == year:
                amount, currency = _money(m[1])
                fees[currency] = fees.get(currency, 0) - amount
        elif not CASH.match(rest):
            if day.year <= year:
                raise UnreadableStatement(f"{source}: this row could not be read: {line.strip()}")
            unsure.add(rest.split(" ")[0])
    r.trades, r.earlier = ([t for t in trades if (t.traded.year == year) == this] for this in (True, False))
    r.covered = [(PLATFORM, y) for y in range(first.year + (first > datetime(first.year, 1, 1).date()), year + 1)]
    r.names = {s: name for s, (_, name) in isins.items()}
    listed = {line.split(" ")[0] for line in text.splitlines()} if "Portfolio breakdown" in text else {*moves}
    unsure |= listed & ({*moves} - {*isins})            # it isn't clear how many of these you had at the end
    if last == datetime(year, 12, 31).date() and "Portfolio breakdown" in text and not unsure:
        r.lists_owned.append(PLATFORM)
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    if last > datetime(year, 12, 31).date():
        ask("holding", f"The statement ends on {last}, so it doesn't show what you owned on 31 December. Download one that ends on 31 December for Appendix 8, part I.")
    for symbol, rows in sorted(moves.items()):
        security = isins.get(symbol, ("", ""))[0], symbol
        for day, had, added, ratio in _splits(rows, None if symbol in unsure else end.get(symbol, Decimal(0))):
            if day.year > year:
                continue
            morning = day + timedelta(1)
            if not ratio:
                ask("corporate action", f"{symbol}: a split on the morning of {morning} added {added} shares, but it isn't clear how many there were before it. The draft leaves the split out, so the "
                    "purchase price of later sales is wrong. If the statement doesn't end with the portfolio breakdown, download one that does. Otherwise work out the price by hand.")
                continue
            r.splits.append(Split(day, security, security, *ratio, had, had + added, source, (PLATFORM,)))
            says = f"{symbol}: {had} shares became {had + added} in a split on the morning of {morning}. The price you paid carries over."
            if ratio[1] > 1:
                ask("corporate action", f"{says} Revolut doesn't print the ratio. The draft takes it as {ratio[0]} for {ratio[1]}. Check it.")
            elif day.year == year:
                ask("split", f"{says} Check the number of shares.")
    unknown = sorted({x.symbol for x in [*r.trades, *r.dividends] if not x.isin})
    if unknown:
        ask("isin", f"The statement gives no ISIN for {', '.join(unknown)}, because you no longer owned them at its end. Add them under [isins] in profile.toml.")
    if fees:
        ask("fees", f"Revolut charged {', '.join(f'{a} {c}' for c, a in fees.items())} in fees. They are not deducted.")
    return r


def _amounts(row):
    """({column: amount}, currency) of the columns that aren't empty."""
    code = row["Currency"]
    if not re.fullmatch("[A-Z]{3}", code):
        raise row.wrong(f"Currency: {code!r} is not the code of a currency")
    return {c: Decimal(0) if NOTHING.fullmatch(row[c]) else row.money(c, code)[0] for c in COLUMNS[5:8] if row[c] not in ("", "-")}, PENCE.get(code, code)


def profit_and_loss(text, year, source):
    """The foreign tax of each dividend, from the profit and loss statement as a CSV. Nothing else in it is used.

    The layout is known only from public examples, so what they don't show is refused.
    """
    r, part, names, years, countries = Records(), "", None, set(), {}
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    for n, cells in enumerate(csv.reader(text.lstrip("\ufeff").splitlines()), 1):
        if not any(map(str.strip, cells)):
            continue
        if not any(map(str.strip, cells[1:])):
            part, names = cells[0].strip(), None
            if part not in (SOLD, PAID):
                raise UnreadableStatement(f"{source}, row {n}: the app doesn't know the part {part!r} of Revolut's profit and loss statement")
        elif not part:
            raise UnreadableStatement(f"{source}, row {n}: the first line should be the name of a table, such as {PAID!r}")
        elif names is None:
            names = cells
        elif part == PAID:
            row = Row(names, cells, COLUMNS, source, n)
            paid, symbol, isin = row.day("Date", "%Y-%m-%d"), row["Symbol"], row["ISIN"]
            years.add(paid.year)
            if paid.year != year:
                continue
            amounts, currency = _amounts(row)
            if not symbol and not isin:
                if any(a > 0 for a in amounts.values()):
                    ask("other income", f"Row {n} has {max(amounts.values())} {currency} on {paid} without a share, so the draft leaves it out. Check in the account statement what it is.")
                continue
            if isin and not re.fullmatch(ISIN, isin):
                raise row.wrong(f"ISIN: {isin!r} is not an ISIN")
            gross, tax, net = (row.amount(c) if c not in amounts else amounts[c] for c in COLUMNS[5:8])         # an empty one stops the reading
            if gross - tax != net or not 0 <= tax * gross <= gross * gross:
                raise row.wrong(f"a gross amount of {gross}, a tax of {tax} and a net amount of {net} don't fit together")
            r.withheld.append(Withheld(symbol or isin, isin, row["Security name"], paid, gross, tax, currency, source, n))
            if isin and row["Country"] not in ("", "-", isin[:2]):
                countries[symbol or isin, row["Country"], isin] = None
    if not r.withheld:
        raise UnreadableStatement(f"{source} shows no dividends for {year}{f', only rows for {min(years)}' if years and year not in years else ''}. Download one for the whole of {year}, or leave it out if you had none")
    for symbol, country, isin in countries:
        ask("country", f"The file gives {country} as the country of {symbol}, but the ISIN {isin} starts with {isin[:2]}. The draft goes by the ISIN. Check where the company is registered.")
    return r
