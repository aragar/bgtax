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
            for symbol in m.group(1).split(", "):
                found[symbol] = (m.group(3), m.group(2).strip(), types[-1] if types else "")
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


def activity(text, year, source):
    """Dividends, interest and holdings. Any other cash line becomes a question."""
    _whole_year(text, year, "Activity Statement")
    names, cash, r = _instruments(text), _cash_report(text), Records()
    r.names = {symbol: i[1] for symbol, i in names.items() if i[1]}

    # A dividend accrual is reversed ("Re") on the day it is paid, which gives gross and tax in one row.
    part = text.split("\nChange in Dividend Accruals\n", 1)
    currency = None
    for line in (part[1].split("Financial Instrument Information", 1)[0].splitlines() if len(part) == 2 else []):
        if CURRENCY.match(line.strip()):
            currency = line.strip()
        m = re.match(rf"^(\S+) (\S+) \S+ (\S+) {NUM} ({NUM}) {NUM} {NUM} ({NUM}) {NUM} Re$", line.strip())
        if m:
            isin, name, _ = names.get(m.group(1), ("", m.group(1), ""))
            r.dividends.append(Dividend(m.group(1), isin, name, date.fromisoformat(m.group(3)),
                                        -number(m.group(5)), -number(m.group(4)), currency, source))
    for cur, lines in cash.items():
        gross = sum(d.gross for d in r.dividends if d.currency == cur)
        tax = sum(d.tax for d in r.dividends if d.currency == cur)
        if gross != lines.get("Dividends", 0):
            r.questions.append(Question("dividend total", f"Dividends in {cur} add up to {gross}, but the cash report "
                                        f"shows {lines.get('Dividends', 0)}. Check them by hand.", source))
        extra = -lines.get("Withholding Tax", 0) - tax
        if extra:
            r.questions.append(Question("foreign tax", f"{extra} {cur} of tax was withheld on something other than a "
                                        "dividend, such as interest. It is not credited.", source))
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
        for m in re.finditer(r"^\d{4}-\d\d-\d\d (\d{4}-\d\d-\d\d), [\d:]+ (.+)$", part[1].split("\nWithholding Tax", 1)[0], re.M):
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
