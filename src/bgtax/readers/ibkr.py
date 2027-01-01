"""Interactive Brokers PDF reports: Trade Confirmation Report and Activity Statement."""
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import ROUND_UP, Decimal

from ..model import TIMED, Dividend, Holding, Income, Question, Records, Split, Trade
from .pdf import UnreadableStatement, covers, number
from .zones import NEW_YORK, other_day

NUM = r"-?[\d,]+(?:\.\d+)?"
PLATFORM = "Interactive Brokers"
OFFSET = ", expired or assigned"          # in Trade.used, instead of the shares that changed hands
KINDS = {"Stocks": "stock", "Equity and Index Options": "option", "Forex": "forex",
         "Bonds": "bond", "Futures": None, "CFDs": None, "Funds": None, "Warrants": None, "Structured Products": None,
         "Crypto": None, "Mutual Funds": None, "Treasury Bills": "bond"}
# Some accounts name the company that keeps the securities: `Stocks - Held with … carried by Interactive Brokers LLC`. In a PDF that can take two lines.
HELD = re.compile(rf"^({'|'.join(KINDS)}) - Held with .+(?:(?<!LLC)\n[^\d\n]*LLC$)?", re.M)
TRADE = re.compile(rf"^(?P<account>\S+) (?P<sym>.+?) (?P<day>\d{{4}}-\d\d-\d\d)(?:, (?P<time>[\d:]+))? (?:(?P<settle>\d{{4}}-\d\d-\d\d) )?"
                   rf"(?P<venue>\S+) (?P<side>BUY|SELL) (?P<qty>{NUM}) (?P<price>{NUM}) (?P<amount>{NUM}) ")
CURRENCY = re.compile(r"^[A-Z]{3}$")
ISIN = r"[A-Z]{2}[A-Z0-9]{9}\d"
TICKER = r"\S+?(?: [A-Z]{1,3}(?:\.OLD)?)?"          # "ABC B" is a class B share
MONTHS = "January February March April May June July August September October November December".split()


def _periods(text, year):
    """The first and last day of each period that a report prints, if both are in this year."""
    day = rf"({'|'.join(MONTHS)}) (0?[1-9]\d?), {year}"
    try:
        return [(date(year, MONTHS.index(a) + 1, int(b)), date(year, MONTHS.index(c) + 1, int(d))) for a, b, c, d in re.findall(rf"{day} - {day}", text)]
    except ValueError:              # a day that doesn't exist
        return []


def _whole_year(text, year, title, partial=False):
    """The last day of the statement."""
    days = _periods(text, year)
    whole = any(covers(*pair, year) for pair in days)
    if title not in text or not whole and not (days and covers(*days[0], year, partial)):
        raise UnreadableStatement(f"Expected a {title} for the whole of {year}")
    return date(year, 12, 31) if whole else days[0][1]


def _trading_year(text, year, title, partial=False):
    """A trade report prints its first and last business day. Only weekends and the New Year holiday may be missing."""
    if title in text and (days := _periods(text, year)):
        first, last = days[0]
        # When 1 January is a Sunday, the exchanges close on Monday the 2nd instead.
        closed = lambda d: d.weekday() > 4 or (d.month, d.day) == (1, 1) or ((d.month, d.day) == (1, 2) and d.weekday() == 0)
        start, end = date(year, 1, 1), date(year, 12, 31)
        if all(closed(start + timedelta(n)) for n in range((first - start).days)):
            first = start
        if all(closed(last + timedelta(n)) for n in range(1, (end - last).days + 1)):
            last = end
        if covers(first, last, year, partial):
            return
    raise UnreadableStatement(f"Expected a {title} for the whole of {year}")


def plain(text):
    return HELD.sub(r"\1", text)


def _instruments(text):
    """symbol -> (isin, name, type)"""
    part = text.split("Financial Instrument Information", 1)
    found = {}
    # In the rows of trades, dividends and positions, a date or figures follow the ticker, so there it's clear where it ends.
    spaced = sorted(set(re.findall(rf"^(?:\S+ )?(\S+ [A-Z]{{1,3}}) (?:\d{{4}}-\d\d-\d\d\b|{NUM}(?: {NUM}){{6}}$)", part[0], re.M)), key=len, reverse=True)
    if len(part) == 2:
        for m in re.finditer(rf"^((?:\S+, )*\S+) (.*?) ?\d+ ({ISIN}) (.*)$", part[1], re.M):
            section = [x.strip() for x in part[1][:m.start()].splitlines() if x.strip() in KINDS][-1:]
            if section == ["Treasury Bills"]:
                name_bond(found, m[1], m[3])
                continue
            if section == ["Bonds"]:
                if bond := re.match(r".+? \d\d/\d\d/\d\d\b", m[0]):          # the name ends with the last day of the bond
                    name_bond(found, bond[0], m[3])
                continue
            types = re.findall(r"\b(COMMON|ETF|ADR|PREFERRED|REIT|ETC|ETN|ETP|RIGHT|FUND)\b", m.group(4))
            symbols, name = m.group(1).split(", "), m.group(2).strip()
            # Mostly the ticker is printed again after the ISIN, before the exchange and the multiplier. If it isn't, or without the part after the
            # space, a row that starts with a ticker from above is the row of that share, unless another row starts the same.
            again, row = re.match(rf"({TICKER}) \S+ [\d,.]+(?: |$)", m.group(4)), f"{symbols[-1]} {name} "
            ticker = again[1] if again and row.startswith(f"{again[1]} ") else ""
            known = next((x for x in spaced if row.startswith(f"{x} ")), "")
            if known and " " not in ticker and (not ticker or len(re.findall(rf"^{re.escape(known)} .*{ISIN}", part[1], re.M)) == 1):
                ticker = known
            if ticker:
                symbols[-1], name = ticker, row[len(ticker):].strip()
            if not name:                    # a long name is printed on the lines above and below
                before, after = part[1][:m.start()].splitlines()[-1:], part[1][m.end():].splitlines()[1:2]
                name = " ".join(x.strip() for x in before + after if not re.search(rf"{ISIN}|\d{{5}}", x))
            for symbol in symbols:
                found[symbol] = (m.group(3), name, types[-1] if types else "")
    return found


def one_name(bond):
    """The name of a bond, written in one way: `TST 4 1/2 06/30/29` and `TST 4.5 06/30/29` are one bond. In a trade the yield can stand after it, and at a coupon the name of who issued it."""
    bond = re.sub(r" -?\d+(?:\.\d+)?%$|(?<= \d\d/\d\d/\d\d) - .+$", "", bond)
    return re.sub(r"(\d+) (\d+)/(\d+)(?= \d\d/\d\d/\d\d)", lambda m: str(int(m[1]) + number(m[2]) / int(m[3])), bond)


def name_bond(names, bond, isin):
    """Two bonds can have the same name. Then the statement doesn't say which ISIN is meant."""
    bond = one_name(bond)
    names[bond] = (isin if names.get(bond, (isin,))[0] == isin else "", bond, "")


def _role(line):
    """The codes at the end of a trade: O opens a position, C closes one, and so does Ep, an option that expired."""
    codes = line.split()[-1].split(";")
    return {(True, False): "open", (False, True): "close", (True, True): "both"}.get(("O" in codes, "C" in codes or "Ep" in codes), "")


def used(line, kind, symbol, quantity, amount):
    """Of an option that was exercised (code Ex) or assigned (A): which shares changed hands, and at what price. The trade in these shares has the same codes, the same time
    and the price of the option, so it gets the same text. "" for every other trade."""
    codes = {*line.split()[-1].split(";")}
    if "GEA" in codes:
        return f"{symbol}{OFFSET}" * (kind == "option")
    if not {"A", "Ex"} & codes:
        return ""
    if kind != "option":
        return f"{symbol} at {abs(amount / quantity).normalize():f}, {'bought' if quantity > 0 else 'sold'}"
    if not (its := re.fullmatch(r"(.+) \d\d[A-Z]{3}\d\d ([\d.]+) ([CP])", symbol)):
        return symbol
    # What you bought goes down when it's used, what you wrote goes up. You get shares with a call that you bought and with a put that you wrote.
    return f"{its[1]} at {number(its[2]).normalize():f}, {'bought' if (its[3] == 'C') == (quantity < 0) else 'sold'}"


def per_hundred(symbol, quantity, price, amount, source):
    """The price of a bond is for 100 of its face value. If the amount is another one, the app doesn't know what it includes."""
    if abs(abs(quantity) * price / 100 - abs(amount)) > max(number("0.01"), abs(quantity) / 1_000_000):          # the price has four decimals
        raise UnreadableStatement(f"{source}: {amount} for {quantity} of the bond {symbol} isn't its price of {price} for 100, so the app doesn't know what that amount includes")


def place(time, n, closes):
    """Sorts the trades of one day. In the same second, a purchase that closes a position counts last, because its sale was before it, unless history.by_codes finds the order. Without a time the result is below TIMED."""
    return int((time or "0").replace(":", "").ljust(6, "0")) * TIMED + n + 500_000 * closes


def in_bulgaria(day, time):
    """The notes of a Trade Confirmation say that its times are those of New York."""
    return other_day(datetime.fromisoformat(f"{day} {time}"), NEW_YORK) if time else None


def offset(r, source):
    """Asks about an option with the code GEA. No statement with it was seen yet."""
    for t in r.trades:
        if t.used.endswith(OFFSET):
            r.questions.append(Question("short sale", f"{t.symbol} ended on {t.traded} with the code GEA. Interactive Brokers explains it as “Expiration or Assignment resulting from offsetting positions”, "
                                        "so the statement doesn't say if it expired or was used. The draft counts it as used. Check it, because the tax can be different if you count what you paid for an option that expired as a loss.", source))


def trades(text, year, source, partial=False):
    """One record per execution, because the venue can differ within an order."""
    text = plain(text)
    _trading_year(text, year, "Trade Confirmation Report", partial)
    isins, r = _instruments(text), Records()
    r.names = {symbol: i[1] for symbol, i in isins.items() if i[1]}
    kind = currency = None
    orders, fills, conversions, accounts = {}, {}, {}, {}
    for n, line in enumerate(text.split("Financial Instrument Information", 1)[0].splitlines()):
        line = line.strip()
        if line in KINDS:
            kind, currency = line, None
        elif CURRENCY.match(line):
            currency = line
        elif m := TRADE.match(line):
            if KINDS.get(kind) is None:
                raise UnreadableStatement(f"{source}: trades of type {kind} are not supported yet")
            if kind == "Forex":
                if m["venue"] != "-":
                    conversions.setdefault(currency, []).append(abs(number(m["amount"])))
                continue
            qty, amount, day, symbol = number(m["qty"]), number(m["amount"]), date.fromisoformat(m["day"]), m["sym"]
            if KINDS[kind] == "bond":
                symbol = one_name(symbol)
                per_hundred(symbol, qty, number(m["price"]), amount, source)
            book = orders if m["venue"] == "-" else fills
            key = (kind, currency, symbol, m["side"])
            total = book.setdefault(key, [0, 0])
            total[0] += qty
            total[1] += amount
            if m["venue"] == "-":
                continue
            if m["settle"] is None:
                r.questions.append(Question("settlement date", f"{symbol} on {day} has no settlement date. "
                                            "The trade date is used.", source))
            ended = used(line, KINDS[kind], symbol, qty, amount)
            role = _role(line) or "close" * (kind != "Stocks" and bool(ended))            # the report lists all purchases of a share before its sales, so the lines are not in the order of the trades
            r.trades.append(Trade(PLATFORM, symbol, KINDS[kind], day,
                                  date.fromisoformat(m["settle"] or m["day"]), "" if m["venue"] == "--" else m["venue"],
                                  qty, amount, currency, source, isins.get(symbol, ("",))[0], place(m["time"], n, qty > 0 and role in ("close", "both")), bool(re.search(r"\bEp\b", line)),
                                  isins.get(symbol, ("",) * 3)[2], role=role, used=ended, local=in_bulgaria(day, m["time"]),
                                  account=accounts.setdefault(m["account"], len(accounts))))
    offset(r, source)
    for cur, amounts in conversions.items():
        r.notes.append(Question("currency_conversion", f"{len(amounts)} conversions between euro and {cur}, {sum(amounts)} {cur} in total.", source))
    for key in orders.keys() | fills.keys():
        a, b = orders.get(key, [0, 0]), fills.get(key, [0, 0])
        if a[0] != b[0] or abs(a[1] - b[1]) > number("0.05"):
            raise UnreadableStatement(f"{source}: executions of {key[2]} do not add up to the orders")
    return r


def _cash_report(text):
    """currency -> {line: amount}, the control totals for everything that moved cash."""
    part = text.split("\nCash Report\n", 1)
    if len(part) != 2 or "\nOpen Positions\n" not in part[1]:
        raise UnreadableStatement("Cash Report not found")
    currency, out = "", {}
    for line in part[1].split("\nOpen Positions\n", 1)[0].splitlines():
        if CURRENCY.match(line.strip()):
            currency = line.strip()
        elif currency and (m := re.match(rf"^([A-Z][A-Za-z &()/]+?) ({NUM}) {NUM} {NUM}$", line.strip())):
            out.setdefault(currency, {})[m.group(1)] = number(m.group(2))
    return out


NOT_INCOME = {"Starting Cash", "Ending Cash", "Ending Settled Cash", "Commissions", "Deposits", "Withdrawals",
              "Trades (Sales)", "Trades (Purchase)", "Net Trades (Sales)", "Net Trades (Purchase)", "Transaction Fees",
              "Sales Tax", "Cash FX Translation Gain/Loss", "Internal Transfers"}


CASH = "\nCash rows\n"
INTEREST, ON_BONDS = "Broker Interest Paid and Received", "Bond Interest Paid and Received"
TITLES = ("Dividends", "Withholding Tax", "Interest")


def cash_rows(pages):
    """The Dividends, Withholding Tax and Interest tables as plain rows. They can stand side by side, and a description can take
    several lines around its date, so the position of each word on the page is needed. A page is a list of words."""
    out, currency = [], {}
    for words in pages:
        lines = {}
        for w in words:
            lines.setdefault(round(w["top"]), []).append(w)
        tables = []                         # title, left, right, top, amount's right edge
        for top, line in lines.items():
            line = sorted(line, key=lambda w: w["x0"])
            texts = [w["text"] for w in line]
            starts = [i for i in range(len(line) - 2) if texts[i:i + 3] == ["Date", "Description", "Amount"]]
            for i in starts:
                right = next((line[j]["x0"] for j in starts if j > i), 10**6) - 3
                left = line[i]["x0"] - 3
                above = [w for w in words if top - 20 < w["top"] < top - 5 and left <= w["x0"] < right]
                title = " ".join(w["text"] for w in sorted(above, key=lambda w: w["x0"]))
                tables.append((title, left, right, top, line[i + 1]["x0"] - 3, line[i + 2]["x1"]))
        for title, left, right, top, text_left, edge in tables:
            if title not in TITLES:
                continue
            end = min((t[3] for t in tables if t[3] > top and t[1] < right and t[2] > left), default=10**6)
            mine = [w for w in words if top + 5 < w["top"] < end and left <= w["x0"] < right]
            days = [w for w in mine if re.fullmatch(r"\d{4}-\d\d-\d\d", w["text"]) and abs(w["x0"] - left - 3) < 4]
            marks = [w for w in mine if CURRENCY.match(w["text"]) and abs(w["x0"] - left - 3) < 4]
            rows = {id(d): [] for d in days}
            for w in mine:
                near = min(days, key=lambda d: abs(d["top"] - w["top"]), default=None)
                if near and w["x0"] >= text_left and abs(near["top"] - w["top"]) < 12:
                    rows[id(near)].append(w)
            for d in sorted(days, key=lambda d: d["top"]):
                amounts = [w for w in rows[id(d)] if abs(w["x1"] - edge) < 4 and re.fullmatch(NUM, w["text"])]         # the total can stand close below the last row
                amount = [w for w in amounts if abs(w["top"] - d["top"]) < 2]
                currency[title] = max((m for m in marks if m["top"] < d["top"]), key=lambda m: m["top"], default={"text": currency.get(title)})["text"]
                if len(amount) == 1 and currency[title]:
                    text = " ".join(w["text"] for w in sorted(rows[id(d)], key=lambda w: (round(w["top"]), w["x0"])) if w["x0"] < amount[0]["x0"] - 1 and w not in amounts)
                    out.append("\t".join((title, currency[title], d["text"], text, amount[0]["text"])))
    return out


def _rows(text, cur):
    rows = [x.split("\t") for x in text.split(CASH, 1)[1].splitlines()] if CASH in text else []
    return [(t, date.fromisoformat(d), what, number(a)) for t, c, d, what, a in rows if c == cur]


def _interest(text, cur, net):
    """Interest received, interest paid, and the corrections taken off the interest received. The cash report prints only the difference, but interest paid can't be deducted.
    None when the rows can't be read or don't add up to the cash report."""
    rows = [x for x in _rows(text, cur) if x[0] == "Interest" and not BOND_ROW.match(x[2])]
    if sum(x[3] for x in rows) != net or not rows and (net or re.search(rf"\d{{4}}-\d\d-\d\d {cur} .*(?:Interest|Borrow)", text)):
        return None
    same = {}                               # a correction has the same description as the interest it takes back
    for _, _, what, amount in rows:
        same.setdefault(what, []).append(amount)
    credits = {what: a for what, a in same.items() if not re.search(r"\bDebit\b|\bBorrow", what, re.I)}
    received = sum(max(sum(a), 0) for a in credits.values())
    return received, received - net, {what: min(sum(x for x in a if x > 0), -sum(x for x in a if x < 0)) for what, a in credits.items() if max(a) > 0 > min(a)}


BOND_ROW = re.compile(r"Bond Coupon Payment \((?P<coupon>.+)\)$|(?P<what>Sold|Sales?|Bought|Purchased?) Accrued Interest (?P<price>.+)$", re.I)
COUPON_TAX = re.compile(r"Bond Coupon Payment \((?P<coupon>.+)\) - (?P<country>[A-Z]{2}) Tax$", re.I)


def _on_bonds(text, cur, names, total, source):
    """Coupons, and the interest that came with the price of a bond, as income with the codes bond and bond_price. And what to ask."""
    rows = [(day, m, amount) for title, day, what, amount in _rows(text, cur) if title == "Interest" and (m := BOND_ROW.match(what))]
    if sum(x[2] for x in rows) != total:
        return [], [Question("interest", f"The cash report shows {total} {cur} of interest on bonds, but the app can't read each payment: the rows that it knows add up to {sum(x[2] for x in rows)}. None of it is in the draft. Look at the section "
                                         "Interest of the statement, and add what you received under manual_income in profile.toml, with the code 603. Interest on a bond that was issued under the law of a country in the EU or the EEA is tax-free.", source)]
    found = [Income(PLATFORM, "bond" if m["coupon"] else "bond_price", amount, cur, source, day, names.get(name := one_name(m["coupon"] or m["price"]), ("",))[0], symbol=name) for day, m, amount in rows]
    back = [x for x in found if x.code == "bond" and x.amount < 0]
    asks = [Question("interest correction", f"{-x.amount} {cur} was taken from you on {x.on} as a coupon of {x.symbol}. The draft doesn't take it off. If it corrects a coupon that you got this year, take it off in Appendix 6 yourself.", source) for x in back]
    return [x for x in found if x not in back], asks


def _coupon_tax(coupons, loose):
    """The coupons with the tax that was withheld from them, and the rows of tax that are left. Tax corrected later belongs to the coupon before it.
    Tax that isn't a part of a coupon stays for a question."""
    of, left = {}, []
    for row in loose or ():
        m = COUPON_TAX.match(row[1])
        name = m and one_name(m["coupon"])
        if day := max((x.on for x in coupons if m and (x.code, x.symbol) == ("bond", name) and x.on <= row[3]), default=None):
            of.setdefault((name, day), []).append((m["country"].upper(), row))
        else:
            left.append(row)
    for (name, day), its in of.items():
        mine = [x for x in coupons if (x.code, x.symbol, x.on) == ("bond", name, day)]           # several, if the statement is for several accounts
        tax, amount = -sum(row[2] for _, row in its), sum(x.amount for x in mine)
        if 0 < tax < amount and len({country for country, _ in its}) == 1:
            whole = replace(mine[0], amount=amount, tax=tax, taxed=amount, country=its[0][0])
            coupons = [whole if x is mine[0] else x for x in coupons if x is mine[0] or x not in mine]
        else:
            left += [row for _, row in its]
    return coupons, left


COMPANY = re.compile(r"Interactive Brokers (Ireland|LLC|\(?U\.? ?K|Luxembourg|Central Europe|Canada|Australia|Hong Kong|Singapore|India|Japan)", re.I)


CREDIT = re.compile(r"(?:^Withholding @ (\d+(?:\.\d+)?)% on |\b)Credit Interest for (\S+)", re.I)


def _interest_tax(text, cur, total):
    """{month: (tax withheld from interest, the interest it was taken from)}. The rest stays for a question: rows that don't add up to the cash report,
    a rate above the Irish 20%, tax on interest that was taken back or belongs to another year, and a month with tax given back at a rate that it wasn't taken at."""
    rows, months, out = _rows(text, cur), {}, {}
    if sum(x[3] for x in rows if x[0] == "Withholding Tax") != total:
        return {}
    for title, _, what, amount in rows:
        m = CREDIT.search(what)
        if not m or (title == "Withholding Tax") != bool(m[1]) or title == "Dividends":
            continue
        month = months.setdefault(m[2].lower(), [Decimal(0), {}])      # interest, {rate: tax}
        if title == "Interest":
            month[0] += amount
        elif 0 < (rate := Decimal(m[1])) <= 20:
            month[1][rate] = month[1].get(rate, 0) - amount
    for month, (got, rates) in months.items():
        tax, taxed = sum(rates.values()), sum(x * 100 / rate for rate, x in rates.items())
        if got > 0 and tax > 0 and taxed > 0 and min(rates.values()) >= Decimal("-0.01"):          # a cent is rounding
            # When part of the interest was taken back, only the tax on what is left counts, rounded up to a cent as the broker may have done.
            out[month] = min(tax, (got * tax / taxed).quantize(Decimal("0.01"), ROUND_UP)), min(taxed, got)
    return out


def _not_placed(loose, months, total):
    """(tax withheld, tax given back) that belongs to no dividend and no interest here, and the rows of the first. One can hide the other, because the cash report has only the difference.
    loose: the rows of tax that no dividend took, or None if that isn't known. months: the tax that counts for interest."""
    sums, whose = {month: -tax for month, (tax, _) in months.items()}, lambda of, what: m[2].lower() if (m := CREDIT.search(what)) else of
    for of, what, amount, _ in loose or ():
        sums[whose(of, what)] = sums.get(whose(of, what), 0) - amount
    if loose is None or sum(sums.values()) != total:
        sums = {None: total}
    return sum(x for x in sums.values() if x > 0), -sum(x for x in sums.values() if x < 0), [f"{day}, {what}, {amount}" for of, what, amount, day in loose or () if sums.get(whose(of, what), 0) > 0]


def _paid(text, cur, names, source, lines):
    """The dividends that reached the account, the rows that can't be read, and the rows of tax that no dividend took: (what they are for, the text, the amount).
    Nothing when the rows don't add up to the cash report."""
    rows = _rows(text, cur)
    lieu = [x for x in rows if x[0] == "Dividends" and re.search("in lieu", x[2], re.I)]
    gross = [x for x in rows if x[0] == "Dividends" and x not in lieu]
    taxes = [x for x in rows if x[0] == "Withholding Tax"]
    if sum(x[3] for x in gross) != lines.get("Dividends", 0) or sum(x[3] for x in taxes) != lines.get("Withholding Tax", 0):
        return [], [], None
    known, other = {i[0]: (symbol, i[1]) for symbol, i in names.items()}, {i[0]: "?" for i in names.values() if i[2] == "ADR"}

    # A row can show the 9 characters inside the ISIN (the CUSIP) instead of all 12.
    full = {isin[2:11]: isin for isin in [*known, *re.findall(rf"\(({ISIN})\)", "\n".join(x[2] for x in rows))]}

    def security(what):
        """isin and the text that a payment and its tax share, or None for something that is not a dividend"""
        m = re.match(rf"^(?:Cancel )?({TICKER}) ?\(({ISIN}|[A-Z0-9]{{9}})\) (.*)$", what)
        return m and (full.get(m[2], m[2]), re.sub(r" - [A-Z]{2} Tax\b.*$| ?\([^()]*\)", "", m[3]).strip(), m[1])

    paid, unread, loose = {}, [], []         # (isin, text, day) -> [symbol, gross, tax, liquidating]
    for _, day, what, amount in sorted(gross, key=lambda x: (x[1], x[3] < 0)):
        found = security(what)
        if not found:
            unread.append((day, what, amount))
            continue
        isin, same, symbol = found
        if amount < 0:                      # a correction takes back an earlier payment
            of = day if (isin, same, day) in paid else max((k[2] for k in paid if k[:2] == (isin, same)), default=None)
            if of is None:
                unread.append((day, what, amount))
                continue
            day = of
        entry = paid.setdefault((isin, same, day), [symbol, Decimal(0), Decimal(0), False])
        entry[1] += amount
        entry[3] |= bool(re.search(r"bonus|liquidat", what, re.I))
    for _, booked, what, amount in taxes:
        found, day = security(what), booked
        if not found:
            loose.append((what, what, amount, booked))
            continue
        if found[0].startswith("US") and (m := re.search(r" - (?!US)([A-Z]{2}) Tax\b", what)):         # an American company is taxed in the USA
            other[found[0]] = m[1]
        if found[:2] + (day,) not in paid:  # tax corrected later belongs to the payment it was taken from
            day = max((k[2] for k in paid if k[:2] == found[:2] and k[2] <= day), default=None)
        if day:
            paid[found[:2] + (day,)][2] -= amount
        else:
            loose.append((found[:2], what, amount, booked))
    return [Dividend(known.get(isin, (symbol,))[0], isin if re.fullmatch(ISIN, isin) else "", known.get(isin, (0, ""))[1] or symbol, day, g, t, cur, source, closing, named=other.get(isin, ""))
            for (isin, _, day), (symbol, g, t, closing) in paid.items() if g or t], unread, loose


PAGE = re.compile(r"\bPage: \d+$|^Report Date Date/Time Description\b")        # printed again where a new page starts


def _unwrapped(lines):
    """A long corporate action is printed on several lines, with its dates and figures in the middle one. This puts each on one line.
    If the parts don't fit, the row gets the part above it that names the share, and a mark that keeps it from being read."""
    lines, used = [x.strip() for x in lines if x.strip() and not PAGE.search(x.strip())], set()
    whole = lambda text: re.match(rf"^(?:{TICKER})? ?\({ISIN}\) ", text) and text.count("(") == text.count(")") \
        and len(re.findall(rf"\({ISIN}\)", text)) == 1       # a second one belongs to the next row
    apart = lambda text: re.match(r"\d{4}-\d\d-\d\d |Total\b|Page\b", text) or CURRENCY.match(text) or text in KINDS        # never a part of a description
    out = dict(enumerate(lines))
    for n, line in enumerate(lines):
        m = re.match(rf"^(\d{{4}}-\d\d-\d\d \d{{4}}-\d\d-\d\d, [\d:]+) ?(.*?) ?((?:{NUM} ){{3}}{NUM}(?: [A-Za-z;]+)?)$", line)
        if not m or whole(m[2]):
            continue
        for size in (1, 2):
            around = [*range(n - size, n), *range(n + 1, n + size + 1)]
            if around[0] < 0 or around[-1] >= len(lines) or used & set(around) or any(apart(lines[i]) for i in around):
                break
            text = " ".join(filter(None, (*(lines[i] for i in around[:size]), m[2], *(lines[i] for i in around[size:]))))
            if whole(text):
                out[n] = f"{m[1]} {text} {m[3]}"
                used |= {n, *around}
                for i in around:
                    del out[i]
                break
        if n not in used and not re.search(rf"\({ISIN}\)", m[2]):
            for i in (n - 1, n - 2):
                if i < 0 or i in used or apart(lines[i]):
                    break
                if re.match(rf"^(?:{TICKER})? ?\({ISIN}\) ", lines[i]):
                    out[n] = f"{m[1]} {lines[i]} {m[2]} … {m[3]}".replace("  ", " ")
                    break
                if lines[i].endswith(")"):        # the end of the row before
                    break
    return list(out.values())


REPAID = re.compile(rf"^\((?P<isin>{ISIN})\) (?:Bond Maturity FOR (?P<cur>[A-Z]{{3}}) (?P<rate>[\d.]+) PER BOND|TBILL Maturity) \((?P<sym>[^,]+),.*\) (?P<qty>-{NUM[2:]}) (?P<amount>{NUM}) {NUM} {NUM}", re.I)


def _splits(rows, source):
    """rows: (day, text). Returns the splits and the rows that belong to none. One split takes several rows: the old shares go
    out, the new ones come in, and a row can be cancelled and booked again."""
    groups, rest = {}, []
    for day, text in rows:
        m = re.match(rf"^((?:{TICKER})?) ?\(({ISIN})\) Split (\d+) for (\d+) ?\(({TICKER}), (.*), ({ISIN})\) ({NUM}) ", text)
        if not m:
            rest.append((day, text))
            continue
        g = groups.setdefault((m[2], m[3], m[4]), dict(day=day, net={}, rows=[]))
        g["day"] = min(day, g["day"])
        symbol, n = g["net"].get(m[7], (m[5], 0))
        g["net"][m[7]] = m[5], n + number(m[8])
        g["rows"].append((day, text))
    found = []
    # A row that could not be read may be a part of the same split, and then the number of shares is not known.
    unread = [(day, set(re.findall(rf"\b{ISIN}\b", text))) for day, text in rest if "Split" in text or not re.search(rf"\b{ISIN}\b", text)]
    for (isin, new_for, old_for), g in groups.items():
        if any({isin, *g["net"]} & isins or not isins and day == g["day"] for day, isins in unread):
            rest += g["rows"]
            continue
        new_for, old_for = Decimal(new_for), Decimal(old_for)
        out = [(i, s, -n) for i, (s, n) in g["net"].items() if n < 0]
        into = [(i, s, n) for i, (s, n) in g["net"].items() if n > 0]
        if len(out) == len(into) == 1:
            (old, old_symbol, before), (new, symbol, after) = out[0], into[0]
        elif len(into) == 1 and not out and new_for > old_for and into[0][0] == isin:       # the same ISIN: only the extra shares are booked
            (new, symbol, extra), (old, old_symbol) = into[0], (isin, into[0][1])
            before = extra * old_for / (new_for - old_for)
            after = before + extra
        else:
            rest += g["rows"]
            continue
        # Less than one new share can be missing, because a fraction is paid in cash.
        if not 0 <= before * new_for / old_for - after < 1:
            rest += g["rows"]
            continue
        found.append((Split(g["day"], (old, old_symbol), (new, symbol), new_for, old_for, before, after, source, (PLATFORM,), printed=True), after))
    return found, rest


def _accrued(text, cur, names, source):
    """The same from the accruals: one is reversed ("Re") when it is paid. A reversal on a day when the same dividend is
    posted again ("Po") is a correction and not a payment."""
    part = text.split("\nChange in Dividend Accruals\n", 1)
    currency, rows = None, []
    for line in (part[1].split("Financial Instrument Information", 1)[0].splitlines() if len(part) == 2 else []):
        if CURRENCY.match(line.strip()):
            currency = line.strip()
        m = re.match(rf"^({TICKER}) (\S+) (\S+) (\S+) {NUM} ({NUM}) {NUM} {NUM} ({NUM}) {NUM} (Po|Re)$", line.strip())
        if m and currency == cur:
            rows.append(m)
    posted = {m.group(1, 2, 3, 4) for m in rows if m[7] == "Po"}
    return [Dividend(m[1], names.get(m[1], ("",))[0], names.get(m[1], ("", m[1]))[1] or m[1], date.fromisoformat(m[4]),
                     -number(m[6]), -number(m[5]), cur, source, named="?" * (names.get(m[1], ("",) * 3)[2] == "ADR")) for m in rows if m[7] == "Re" and m.group(1, 2, 3, 4) not in posted]


NEXT = r"\n(?:Corporate Actions.*|(?=[A-Z])[A-Za-z &/-]*(?:Balances|Trades|Transfers|Summary|Accruals|Information|Interest|Fees|Dividends|Report|Tax|Activity|Withdrawals|Notes|Codes))(?=\n|$)"


def open_positions(text):
    """Each line of the section that isn't a title, as (type, currency, line). The type stands above its first currency, also one that the app has no name for."""
    kind = currency = None
    lines = [x for line in re.split(NEXT, text.split("\nOpen Positions\n", 1)[1], maxsplit=1)[0].splitlines() if (x := line.strip())]
    for line, after in zip(lines, [*lines[1:], ""], strict=True):
        if line in KINDS or CURRENCY.match(after) and re.fullmatch(r"(?!Symbol |Total)[A-Z][A-Za-z &/-]{3,}", line):
            kind = line
        elif CURRENCY.match(line):
            currency = line
        else:
            yield kind, currency, line


def _positions(text, names):
    """The shares owned at the end as (symbol, quantity, currency), and the rows that can't be read."""
    found, unread = [], []
    for kind, currency, line in open_positions(text):
        if kind == "Stocks" and (m := re.match(rf"^({TICKER}) ({NUM}) {NUM} {NUM} {NUM} {NUM} {NUM} {NUM}$", line)):
            found.append((m.group(1), number(m.group(2)), currency))
        elif kind == "Stocks" and not line.startswith("Total") and (re.search(rf"(?: {NUM}){{5}}(?: [A-Za-z;]+)?$", line) or any(f"{line} ".startswith(f"{symbol} ") for symbol in names)):
            unread.append(line)
    return found, unread


def _bonds(text, names, source):
    """The bonds owned at the end. Their rows have a column more than those of shares."""
    for kind, currency, line in open_positions(text):
        if KINDS.get(kind) == "bond" and not line.startswith("Total") and (m := re.match(rf"^(.+?) ({NUM})(?: {NUM}){{6}}(?: [A-Za-z;]+)?$", line)):
            yield bond_owned(m[1], number(m[2]), currency, names, source)


def _others(text):
    """What was owned at the end of a type that the app doesn't know, such as a fund. A row that can't be read still says its type."""
    found = {}
    for kind, _, line in open_positions(text):
        if kind and KINDS.get(kind) is None:
            names = found.setdefault(kind, set())
            if m := re.match(rf"^(.+?)(?: {NUM}){{5,}}(?: [A-Za-z;]+)?$", line):
                names.add(f"{m[1]} ({kind})")
    return {x for kind, names in found.items() for x in names or {kind}}


def unknown(others, source):
    return [Question("holding", f"You owned {', '.join(sorted(others))}. The app doesn't know this type. Check if it belongs in Appendix 8, part I.", source)] if others else []


def bond_owned(symbol, quantity, currency, names, source):
    return Holding(symbol := one_name(symbol), names.get(symbol, ("",))[0], symbol, quantity, currency, source, platform=PLATFORM)


def activity(text, year, source, partial=False):
    """Dividends, interest and holdings. Any other cash line becomes a question."""
    text = plain(text)
    last = _whole_year(text, year, "Activity Statement", partial)
    names = _instruments(text)
    cash, (found, unread) = _cash_report(text), _positions(text, names)
    r = payments(text, names, cash, (found, not unread and last == date(year, 12, 31)), source)
    r.bonds = [*_bonds(text, names, source)]
    r.questions += [Question("holding", f"This row of Open Positions could not be read, so the list of shares may leave a share out: {line}.", source) for line in unread] + unknown(_others(text), source)
    return r


def payments(text, names, cash, positions, source):
    """What an Activity Statement shows, except its trades. The text has the corporate actions and the rows of `CASH`, the rest is already read.
    positions: the shares owned at the end, and if that is all of them on 31 December."""
    r = Records()
    r.names = {symbol: i[1] for symbol, i in names.items() if i[1]}

    for cur in sorted({x.split("\t")[1] for x in text.partition(CASH)[2].splitlines()} - {*cash}):
        r.questions.append(Question("other income", f"The statement shows dividends, tax or interest in {cur}, but its cash report has no section for {cur}. They are not in the draft, so the tax can be too low. Check them, and add them by hand.", source,
                                    more=f"In the statement: {'; '.join(f'{day}, {what}, {amount} {cur}' for _, day, what, amount in _rows(text, cur))}."))
    for cur, lines in cash.items():
        read, unread, loose = _paid(text, cur, names, source, lines)
        if not read and not unread and (read := _accrued(text, cur, names, source)):
            loose = None
        for day, what, amount in unread:
            r.questions.append(Question("dividend row", f"This dividend row could not be read, so it is not in the draft: {day}, {what}, {amount} {cur}.", source))
        for d in read:
            if not d.isin and re.search(rf"{CASH}(?:.*\n)*?(?:Dividends|Withholding Tax)\t", text):
                r.questions.append(Question("isin", f"The ISIN of {d.symbol} is not in the statement. Add it by hand ([isins] in profile.toml), because "
                                            "the country of the dividend depends on it.", source))
        r.dividends += read
        gross, tax = sum(d.gross for d in read), sum(d.tax for d in read)
        if gross != lines.get("Dividends", 0):
            r.questions.append(Question("dividend total", f"Dividends in {cur} add up to {gross}, but the cash report "
                                        f"shows {lines.get('Dividends', 0)}. Check them by hand.", source))
        for d in read:
            if d.liquidating:
                r.questions.append(Question("liquidating payment", f"{d.payer} paid {d.gross} {cur} on {d.paid} as a bonus or liquidating "
                                            "payment. Was the company closing down? If yes, only the part above your purchase price may be "
                                            "taxable. The app counts all of it until you choose.", source))
        coupons, asks = _on_bonds(text, cur, names, lines.get(ON_BONDS, 0), source)
        coupons, loose = _coupon_tax(coupons, loose)
        extra = -lines.get("Withholding Tax", 0) - tax - sum(x.tax for x in coupons)
        net = lines.get(INTEREST, 0)
        received, paid, corrected = _interest(text, cur, net) or (max(net, 0), None, {})
        company = COMPANY.search(text)              # the first one named is the one that keeps the account
        irish = bool(company) and company[1].lower() == "ireland"
        months = _interest_tax(text, cur, lines.get("Withholding Tax", 0)) if irish and paid is not None else {}
        on_interest, taxed = (sum((x[n] for x in months.values()), Decimal(0)) for n in (0, 1))
        withheld, back, rows = _not_placed(loose, months, extra - on_interest)
        if back:
            r.questions.append(Question("foreign tax", f"{back:.2f} {cur} of tax withheld earlier was given back. If you subtracted that tax in an earlier return, check if that return is still right.", source))
        if withheld:
            r.questions.append(Question("foreign tax", f"{withheld:.2f} {cur} of tax was withheld on something that the app can't match to a dividend or to interest of this "
                                        "year. It is not credited, so the tax in the draft may be too high.", source,
                                        more=f"In the statement: {'; '.join(rows)}. If it is the tax on a dividend of last year, look for that dividend in the statement of last year." * bool(rows)))
        if received:
            r.income.append(Income(PLATFORM, "603", received, cur, source, tax=on_interest, taxed=taxed, country="IE" if irish else ""))
        if paid is None:
            r.questions.append(Question("interest", f"The cash report shows interest of {net} {cur}, after taking off any interest you paid for borrowed money. "
                                        "The app could not read the single payments. Interest paid can't be deducted, so if you paid any, the interest "
                                        f"in the draft ({received} {cur}) and the tax are too low. The Interest section of the statement shows what you received. Add the missing part under manual_income in profile.toml.", source))
        elif paid > 0:
            r.questions.append(Question("interest paid", f"The statement also shows {paid} {cur} of interest you paid, borrowing fees or corrections of interest from "
                                        f"earlier years. The law doesn't allow interest paid to be deducted, so the draft declares {received} {cur}.", source))
        elif paid < 0:
            r.questions.append(Question("interest paid", f"{-paid} {cur} is a refund of interest or fees that you had paid. The app doesn't count it as income.", source))
        if corrected:
            r.questions.append(Question("interest correction", "Negative amounts with the same description were taken off the interest received: "
                                        f"{'; '.join(f'{what}, {x} {cur}' for what, x in corrected.items())}. Check that they correct it. If you paid one of them for borrowed "
                                        "money, it can't be deducted: then add that one, as a positive amount, under manual_income in profile.toml.", source))
        r.income += coupons
        r.questions += asks
        for label, amount in lines.items():
            if label in NOT_INCOME or label in ("Dividends", "Withholding Tax", INTEREST, ON_BONDS) or not amount:
                continue
            if amount > 0:
                r.questions.append(Question("other income", f"The cash report shows {label}: {amount} {cur}. "
                                            "A bonus or referral payment is usually income under code 606.", source))
    part = text.split("\nCorporate Actions", 1)
    if len(part) == 2:
        kind, currency, changes = None, None, []
        for n, line in enumerate(_unwrapped(part[1].split("\nWithholding Tax", 1)[0].splitlines())):
            line = line.strip()
            if line in KINDS:
                kind = line
            if CURRENCY.match(line):
                currency = line
            m = re.match(r"^\d{4}-\d\d-\d\d (\d{4}-\d\d-\d\d), [\d:]+ (.+)$", line)
            if not m:
                continue
            if repaid := REPAID.match(m.group(2)):
                quantity, amount, day = number(repaid["qty"]), number(repaid["amount"]), date.fromisoformat(m.group(1))
                rate, cur = repaid["rate"] or "1", repaid["cur"] or currency           # of a Treasury Bill the row says neither, but it is paid back at its face value
                if cur != currency or abs(-quantity * number(rate) - amount) > number("0.01"):
                    raise UnreadableStatement(f"{source}: the bond {repaid['sym']} was paid back on {day}, but {amount} {currency} isn't {rate} {cur} for each of {-quantity}")
                r.trades.append(Trade(PLATFORM, one_name(repaid["sym"]), "bond", day, day, "", quantity, amount, currency, source, repaid["isin"], 10**12 + n, role="close", repaid=True))
                continue
            gone = re.match(rf"^((?:{TICKER})?) ?\(({ISIN})\) .*?Delisted ?\(({TICKER}),.*\) (-{NUM[2:]}) ({NUM}) {NUM} {NUM}", m.group(2), re.I)
            if gone and not number(gone.group(5)):
                symbol, isin, day = gone.group(1) or gone.group(3), gone.group(2), date.fromisoformat(m.group(1))
                r.trades.append(Trade(PLATFORM, symbol, "stock", day, day, "", number(gone.group(4)), number("0"),
                                      currency, source, isin, 10**12 + n, sec_type="COMMON", delisted=True))
                r.questions.append(Question("delisted", f"{symbol}: {-number(gone.group(4))} shares were removed on {day} without a payment. "
                                            "Are you still in the company's share register on 31 December? If yes, add them to "
                                            "Appendix 8, part I.", source))
                continue
            if KINDS.get(kind) == "bond":
                r.questions.append(Question("corporate action", f"{m.group(1)}: {m.group(2)}. The app doesn't know what happened to this bond, so nothing of it is in the draft. If you got money for it, the tax is too low. Work it out by hand.", source))
                continue
            changes.append((date.fromisoformat(m.group(1)), m.group(2)))
        splits, changes = _splits(changes, source)
        for s, after in splits:
            r.splits.append(s)
            r.questions.append(Question("split", f"{s.new[1]}: {s.new_for} for {s.old_for} split on {s.day}. {s.before.normalize():f} shares became "
                                        f"{after.normalize():f}. The price you paid carries over. Check the number of shares."
                                        + (" A fraction of a share was left over. Cash paid for it is a sale that is not in the draft yet, and its part of the price is left out."
                                           if after != s.before * s.new_for / s.old_for else ""), source))
        for day, what in changes:
            r.questions.append(Question("corporate action", f"{day}: {what}. Splits and spin-offs change the "
                                        "purchase price, so enter the new purchases by hand.", source))
    for line in sorted(set(re.findall(r"^.*\bTax Withheld\b.*Trade Proceeds.*$", text, re.M | re.I))):
        r.questions.append(Question("foreign tax", f"Tax was withheld from a sale: {line.strip()}. It is not credited in the draft. Check if "
                                    "Appendix 9 or the tax treaty allows a credit.", source))
    for symbol, quantity, currency in positions[0]:
        isin, name, sec_type = names.get(symbol, ("", symbol, ""))
        r.holdings.append(Holding(symbol, isin, name, quantity, currency, source, sec_type in ("ETF", "FUND"), named="?" * (sec_type == "ADR")))
    if positions[1]:
        r.lists_owned.append(PLATFORM)
    return r
