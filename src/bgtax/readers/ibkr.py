"""Interactive Brokers PDF reports: Trade Confirmation Report and Activity Statement."""
import re
from datetime import date

from ..model import Dividend, Holding, Income, Question, Records, Trade
from .pdf import UnreadableStatement, number

NUM = r"-?[\d,]+(?:\.\d+)?"
KINDS = {"Stocks": "stock", "Equity and Index Options": "option", "Forex": "forex",
         "Bonds": None, "Futures": None, "CFDs": None, "Funds": None, "Warrants": None, "Structured Products": None,
         "Crypto": None, "Mutual Funds": None, "Treasury Bills": None}
TRADE = re.compile(rf"^\S+ (?P<sym>.+?) (?P<day>\d{{4}}-\d\d-\d\d)(?:, [\d:]+)? (?:(?P<settle>\d{{4}}-\d\d-\d\d) )?"
                   rf"(?P<venue>\S+) (?P<side>BUY|SELL) (?P<qty>{NUM}) {NUM} (?P<amount>{NUM}) ")
CURRENCY = re.compile(r"^[A-Z]{3}$")
ISIN = r"[A-Z]{2}[A-Z0-9]{9}\d"


def _whole_year(text, year, title):
    if title not in text or f"January 1, {year} - December 31, {year}" not in text:
        raise UnreadableStatement(f"Expected a {title} for the whole of {year}")


def _instruments(text):
    """symbol -> (isin, name, type)"""
    part = text.split("Financial Instrument Information", 1)
    found = {}
    if len(part) == 2:
        for m in re.finditer(rf"^((?:\S+, )*\S+) (.*?) ?\d+ ({ISIN}) (.*)$", part[1], re.M):
            types = re.findall(r"\b(COMMON|ETF|ADR|PREFERRED|REIT|ETC|ETN|ETP|RIGHT|FUND)\b", m.group(4))
            name = m.group(2).strip()
            if not name:                    # a long name is printed on the lines above and below
                before, after = part[1][:m.start()].splitlines()[-1:], part[1][m.end():].splitlines()[1:2]
                name = " ".join(x.strip() for x in before + after if not re.search(rf"{ISIN}|\d{{5}}", x))
            for symbol in m.group(1).split(", "):
                found[symbol] = (m.group(3), name, types[-1] if types else "")
    return found


def trades(text, year, source):
    """One record per execution, because the venue can differ within an order."""
    _whole_year(text, year, "Trade Confirmation Report")
    isins, r = _instruments(text), Records()
    r.names = {symbol: i[1] for symbol, i in isins.items() if i[1]}
    kind = currency = None
    orders, fills, conversions = {}, {}, {}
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
            qty, amount, day = number(m["qty"]), number(m["amount"]), date.fromisoformat(m["day"])
            book = orders if m["venue"] == "-" else fills
            key = (kind, currency, m["sym"], m["side"])
            total = book.setdefault(key, [0, 0])
            total[0] += qty
            total[1] += amount
            if m["venue"] == "-":
                continue
            if m["settle"] is None:
                r.questions.append(Question("settlement date", f"{m['sym']} on {day} has no settlement date. "
                                            "The trade date is used.", source))
            r.trades.append(Trade("Interactive Brokers", m["sym"], KINDS[kind], day,
                                  date.fromisoformat(m["settle"] or m["day"]), "" if m["venue"] == "--" else m["venue"],
                                  qty, amount, currency, source, isins.get(m["sym"], ("",))[0], n, bool(re.search(r"\bEp\b", line)),
                                  isins.get(m["sym"], ("",) * 3)[2]))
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
TITLES = ("Dividends", "Withholding Tax")


def cash_rows(pages):
    """The Dividends and Withholding Tax tables as plain rows. They can stand side by side, and a description can take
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
                amount = [w for w in rows[id(d)] if abs(w["top"] - d["top"]) < 2 and abs(w["x1"] - edge) < 4 and re.fullmatch(NUM, w["text"])]
                currency[title] = max((m for m in marks if m["top"] < d["top"]), key=lambda m: m["top"], default={"text": currency.get(title)})["text"]
                if len(amount) == 1 and currency[title]:
                    text = " ".join(w["text"] for w in sorted(rows[id(d)], key=lambda w: (round(w["top"]), w["x0"])) if w["x0"] < amount[0]["x0"] - 1)
                    out.append("\t".join((title, currency[title], d["text"], text, amount[0]["text"])))
    return out


def _paid(text, cur, names, source, lines):
    """The dividends that reached the account, or nothing when the rows don't add up to the cash report."""
    rows = [x.split("\t") for x in text.split(CASH, 1)[1].splitlines()] if CASH in text else []
    rows = [(t, date.fromisoformat(d), what, number(a)) for t, c, d, what, a in rows if c == cur]
    lieu = [x for x in rows if x[0] == "Dividends" and re.search("in lieu", x[2], re.I)]
    gross = [x for x in rows if x[0] == "Dividends" and x not in lieu]
    taxes = [x for x in rows if x[0] == "Withholding Tax"]
    if not gross or sum(x[3] for x in gross) != lines.get("Dividends", 0) or sum(x[3] for x in taxes) != lines.get("Withholding Tax", 0):
        return []
    known = {i[0]: (symbol, i[1]) for symbol, i in names.items()}

    def security(what):
        """isin and the text that a payment and its tax share, or None for something that is not a dividend"""
        m = re.match(rf"^(\S+?) ?\(({ISIN})\) (.*)$", what)
        return m and (m[2], re.sub(r" - [A-Z]{2} Tax\b.*$| ?\([^()]*\)", "", m[3]).strip(), m[1])

    paid = {}                               # (isin, text, day) -> [symbol, gross, tax, liquidating]
    for _, day, what, amount in sorted(gross, key=lambda x: (x[1], x[3] < 0)):
        found = security(what)
        if not found:
            return []
        isin, same, symbol = found
        if amount < 0:                      # a correction takes back an earlier payment
            day = day if (isin, same, day) in paid else max((k[2] for k in paid if k[:2] == (isin, same)), default=None)
            if day is None:
                return []
        entry = paid.setdefault((isin, same, day), [symbol, 0, 0, False])
        entry[1] += amount
        entry[3] |= bool(re.search(r"bonus|liquidat", what, re.I))
    for _, day, what, amount in taxes:
        found = security(what)
        if not found:
            continue
        if found[:2] + (day,) not in paid:  # tax corrected later belongs to the payment it was taken from
            day = max((k[2] for k in paid if k[:2] == found[:2] and k[2] <= day), default=None)
        if day:
            paid[found[:2] + (day,)][2] -= amount
    return [Dividend(known.get(isin, (symbol,))[0], isin, known.get(isin, (0, ""))[1] or symbol, day, g, t, cur, source, closing)
            for (isin, _, day), (symbol, g, t, closing) in paid.items() if g or t]


def _accrued(text, cur, names, source):
    """The same from the accruals: one is reversed ("Re") when it is paid. A reversal on a day when the same dividend is
    posted again ("Po") is a correction and not a payment."""
    part = text.split("\nChange in Dividend Accruals\n", 1)
    currency, rows = None, []
    for line in (part[1].split("Financial Instrument Information", 1)[0].splitlines() if len(part) == 2 else []):
        if CURRENCY.match(line.strip()):
            currency = line.strip()
        m = re.match(rf"^(\S+) (\S+) (\S+) (\S+) {NUM} ({NUM}) {NUM} {NUM} ({NUM}) {NUM} (Po|Re)$", line.strip())
        if m and currency == cur:
            rows.append(m)
    posted = {m.group(1, 2, 3, 4) for m in rows if m[7] == "Po"}
    return [Dividend(m[1], names.get(m[1], ("",))[0], names.get(m[1], ("", m[1]))[1] or m[1], date.fromisoformat(m[4]),
                     -number(m[6]), -number(m[5]), cur, source) for m in rows if m[7] == "Re" and m.group(1, 2, 3, 4) not in posted]


def activity(text, year, source):
    """Dividends, interest and holdings. Any other cash line becomes a question."""
    _whole_year(text, year, "Activity Statement")
    names, cash, r = _instruments(text), _cash_report(text), Records()
    r.names = {symbol: i[1] for symbol, i in names.items() if i[1]}

    for cur, lines in cash.items():
        read = _paid(text, cur, names, source, lines) or _accrued(text, cur, names, source)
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
        extra = -lines.get("Withholding Tax", 0) - tax
        if extra:
            r.questions.append(Question("foreign tax", f"{extra} {cur} of tax was withheld on something other than a "
                                        "dividend of this year, such as interest. It is not credited.", source))
        for label, amount in lines.items():
            if label in NOT_INCOME or label in ("Dividends", "Withholding Tax") or not amount:
                continue
            if label == "Broker Interest Paid and Received" and amount > 0:
                r.income.append(Income("Interactive Brokers", "603", amount, cur, source))
            elif amount > 0:
                r.questions.append(Question("other income", f"The cash report shows {label}: {amount} {cur}. "
                                            "A bonus or referral payment is usually income under code 606.", source))
    part = text.split("\nCorporate Actions", 1)
    if len(part) == 2:
        currency = None
        for n, line in enumerate(part[1].split("\nWithholding Tax", 1)[0].splitlines()):
            line = line.strip()
            if CURRENCY.match(line):
                currency = line
            m = re.match(r"^\d{4}-\d\d-\d\d (\d{4}-\d\d-\d\d), [\d:]+ (.+)$", line)
            if not m:
                continue
            gone = re.match(rf"^(\S*?) ?\(({ISIN})\) .*?Delisted ?\((\S+?),.*\) (-{NUM[2:]}) ({NUM}) {NUM} {NUM}", m.group(2), re.I)
            if gone and not number(gone.group(5)):
                symbol, isin, day = gone.group(1) or gone.group(3), gone.group(2), date.fromisoformat(m.group(1))
                r.trades.append(Trade("Interactive Brokers", symbol, "stock", day, day, "", number(gone.group(4)), number("0"),
                                      currency, source, isin, 10**6 + n, sec_type="COMMON", delisted=True))
                r.questions.append(Question("delisted", f"{symbol}: {-number(gone.group(4))} shares were removed on {day} without a payment. "
                                            "Are you still in the company's share register on 31 December? If yes, add them to "
                                            "Appendix 8, part I.", source))
                continue
            r.questions.append(Question("corporate action", f"{m.group(1)}: {m.group(2)}. Splits and spin-offs change the "
                                        "purchase price, so enter the new purchases by hand.", source))
    part = text.split("\nOpen Positions\n", 1)
    if len(part) == 2:
        kind = currency = None
        for line in part[1].split("\nForex Balances", 1)[0].splitlines():
            line = line.strip()
            if line in KINDS:
                kind = line
            elif CURRENCY.match(line):
                currency = line
            elif kind == "Stocks" and (m := re.match(rf"^(\S+) ({NUM}) {NUM} {NUM} {NUM} {NUM} {NUM} {NUM}$", line)):
                isin, name, sec_type = names.get(m.group(1), ("", m.group(1), ""))
                r.holdings.append(Holding(m.group(1), isin, name, number(m.group(2)), currency, source, sec_type in ("ETF", "FUND")))
    return r
