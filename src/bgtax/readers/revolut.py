"""Account Statement of Revolut Securities (own trades and the robo-advisor), for any period that covers the year."""
import re
from datetime import datetime
from decimal import Decimal

from ..model import Dividend, Holding, Lot, Question, Records, Trade
from .pdf import UnreadableStatement

PLATFORM = "Revolut"
CURRENCY = {"€": "EUR", "US$": "USD", "$": "USD", "£": "GBP"}
MONEY = r"-?(?:US\$|\$|€|£)-?[\d,]+(?:\.\d+)?"
DAY = r"(\d{2} [A-Z][a-z]{2} \d{4})"
ROW = re.compile(rf"^{DAY} \d{{2}}:\d{{2}}:\d{{2}} \S+ (.+)$")
TRADE = re.compile(rf"^(\S+) Trade - \w+ ([\d.,]+) {MONEY} (Buy|Sell) ({MONEY}) {MONEY} {MONEY}$")
DIVIDEND = re.compile(rf"^(\S+) Dividend ({MONEY}) {MONEY} {MONEY}$")
CASH = re.compile(rf"^Cash (?:top-up|withdrawal) {MONEY} {MONEY} {MONEY}$")
FEE = re.compile(rf"^(?:Robo management|Custody) fee ({MONEY}) {MONEY} {MONEY}$")
POSITION = re.compile(rf"^(\S+) (.+?) ([A-Z]{{2}}[A-Z0-9]{{9}}\d) ([\d.,]+) ({MONEY}) {MONEY} [\d.]+%$")


def _money(text):
    sign = -1 if "-" in text else 1
    unit, digits = re.fullmatch(r"-?(US\$|\$|€|£)-?([\d,.]+)", text).groups()
    return sign * Decimal(digits.replace(",", "")), CURRENCY[unit]


def _day(text):
    return datetime.strptime(text, "%d %b %Y").date()


def _positions_before(earlier, source):
    """The purchases still held when the year starts. A sale before the year lowers every earlier purchase evenly (average price)."""
    held, questions = {}, []
    for t in sorted(earlier, key=lambda t: (t.traded, t.seq)):
        lots = held.setdefault(t.symbol, [])
        if t.quantity > 0:
            lots.append([t.traded, t.quantity, -t.amount, t.currency])
            continue
        total = sum(x[1] for x in lots)
        left = (total + t.quantity) / total if total else Decimal(0)
        if left < 0 or not total:
            questions.append(Question("missing purchase", f"More {t.symbol} was sold before this year than the statement shows as bought.", source))
            left = Decimal(0)
        for x in lots:
            x[1], x[2] = x[1] * left, x[2] * left
        if left:
            questions.append(Question("holding", f"Part of {t.symbol} was sold before this year. The rest is carried over at the average price.", source))
    return [Lot(symbol, d, q, cost, cur, source) for symbol, lots in held.items() for d, q, cost, cur in lots if q], questions


def statement(text, year, source):
    period = re.search(rf"Period {DAY} - {DAY}", text)
    if "Revolut Securities" not in text or not period:
        raise UnreadableStatement(f"{source} is not a Revolut account statement in English")
    first, last = map(_day, period.groups())
    if first > datetime(year, 1, 1).date() or last < datetime(year, 12, 31).date():
        raise UnreadableStatement(f"{source} covers {first} to {last}. Download one that covers the whole of {year}")
    r, isins, trades, fees = Records(), {}, [], {}
    for line in text.splitlines():
        if m := POSITION.match(line.strip()):
            isins[m[1]] = m[3], m[2]
            if last == datetime(year, 12, 31).date():
                r.holdings.append(Holding(m[1], m[3], m[2], Decimal(m[4].replace(",", "")), _money(m[5])[1], source, "ETF" in m[2] or "UCITS" in m[2]))
    for n, line in enumerate(text.splitlines()):
        row = ROW.match(line.strip())
        if not row:
            if re.match(DAY + r" \d{2}:", line.strip()):
                raise UnreadableStatement(f"{source}: this row could not be read: {line.strip()}")
            continue
        day, rest = _day(row[1]), row[2]
        if day.year > year:
            continue
        if m := TRADE.match(rest):
            amount, currency = _money(m[4])
            sold, isin = m[3] == "Sell", isins.get(m[1], ("", ""))
            quantity = Decimal(m[2].replace(",", ""))
            trades.append(Trade(PLATFORM, m[1], "stock", day, day, "", -quantity if sold else quantity, amount if sold else -amount, currency, source,
                                isin[0], n, False, "ETF" if "ETF" in isin[1] or "UCITS" in isin[1] else ""))
        elif m := DIVIDEND.match(rest):
            if day.year == year:
                amount, currency = _money(m[2])
                isin = isins.get(m[1], ("", m[1]))
                r.dividends.append(Dividend(m[1], isin[0], isin[1], day, amount, Decimal(0), currency, source))
        elif m := FEE.match(rest):
            if day.year == year:
                amount, currency = _money(m[1])
                fees[currency] = fees.get(currency, 0) - amount
        elif not CASH.match(rest):
            raise UnreadableStatement(f"{source}: this row could not be read: {line.strip()}")
    r.trades = [t for t in trades if t.traded.year == year]
    lots, questions = _positions_before([t for t in trades if t.traded.year < year], source)
    r.lots += lots
    r.questions += questions
    r.names = {s: name for s, (_, name) in isins.items()}
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    if last > datetime(year, 12, 31).date():
        ask("holding", f"The statement ends on {last}, so it doesn't show what you owned on 31 December. Download one that ends on 31 December for Appendix 8, part I.")
    if r.dividends:
        ask("foreign tax", "Revolut doesn't show if tax was withheld from these dividends. They are entered as paid, without a credit.")
    unknown = sorted({x.symbol for x in [*r.trades, *r.dividends] if not x.isin})
    if unknown:
        ask("isin", f"The statement gives no ISIN for {', '.join(unknown)}, because you no longer owned them at its end. Add them by hand ([isins] in profile.toml).")
    if fees:
        ask("fees", f"Revolut charged {', '.join(f'{a} {c}' for c, a in fees.items())} in fees. They are not deducted.")
    return r
