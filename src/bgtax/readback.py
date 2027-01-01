"""What was read from one statement, to compare with the statement itself before any tax is worked out.

The readers give the records. This module goes through the text again on its own: every row with an amount is either in the
records, left out for a reason that is shown, or shown as not read. It never changes a figure.
"""
import csv
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from . import copies
from .model import Records, cents
from .readers import certificate, etoro, ibkr, ibkr_csv, loans, mintos_csv, p2p, revolut, revolut_crypto, revolut_excel, trading212
from .readers.pdf import number

ZERO = Decimal(0)
READ, UNKNOWN = "read", "unknown"
BALANCE, MOVED, SUM, FEE = "a balance", "money you moved in or out", "a total", "a fee or a loss that can't be deducted"
PART, NOTHING, ASKED, WORDS, DAYS = "a part of a figure above it", "zero", "a loss that the app asks about", "a sentence that explains a figure", "the days behind the yearly figures"
DETAILS = "the details of the figures above"
SPLIT = "a split that the app asks about"
POSITION, CHANGED = "an open position that is not a share or a fund", "money changed from one currency to another"
UNIT = r"(?:€|EUR|USD|GBP|BGN|PLN|CHF|SEK|CZK|DKK|NOK|RON|\$|£)"
AMOUNT = rf"[+-]?{UNIT}?\s?-?\d[\d ,]*(?:\.\d+)?\s?(?:{UNIT}(?![A-Za-z]))?"
REVOLUT_SUMS = r"(?:Positions Value|Cash value\*?|Total|Portfolio value)(?: -?(?:US\$|\$|€|£)-?[\d,.]+)+(?: [\d.]+%)?"
AMOUNTS = rf"(?:\s*[-–:/]?\s*{AMOUNT})+\s*\.?"
MONEY = re.compile(rf"\d[.,]\d\d(?![.,]?\d)|{UNIT}\s?-?\d|\d\s?{UNIT}(?![A-Za-z])")
MONTHS = ibkr.MONTHS

FUND_DAY = r"\d{1,2} [A-Z][a-z]{2,3} \d{4}"
FUND_WORDS = r"(?:Class|BUY|SELL|Interest PAID|Interest Reinvested|Service Fee Charged|Date|Description|Value|Units|Quantity|Price)"
# Lines at the top or the bottom of a page, by their whole name: "Bonus for the year: 12" is money.
FOOTER = r"(?i:^(?:page|phone|tel\.?|fax|year|(?:(?:generated|issued|printed)(?: on)?|date)|(?:customer|client|company|registration|account) (?:id|code|no\.?|number)):? \+?\d[\d., ]*$)|\d{1,2}\.\d\d\.\d{4}$|\d [A-Z][a-z]{2,8} \d{4}$"

# A whole number alone on a line is money only below a name with one of these words. Otherwise it is from an address, or the number of a page.
EARNED = r"(?i)^(?!(?:\w+ )?(?:id|code|no|number|rate)\W*$)\D*\b(?:income|interest|bonus|bonuses|rewards?|prizes?|cashback|gains?|profits?|dividends?|refunds?|paid|received|earned|fees?|tax|taxes|loss|losses)\b\D*$"

# The whole name of a row and what it is, by document type. A row with any other name is one that was not read.
RULES = {
    "iuvo": [(r"Interest income(?: iuvoSAVE)?|Late fees|Campaign rewards|Secondary market (?:gains|losses)", READ), (r"Originators from [A-Z][A-Za-z -]+", PART), (r"Total", SUM), (r"(?:Secondary market|Early withdraw) fees(?: iuvoSAVE)?", FEE)],
    "bondora": [(r"Go & Grow|Bonus income received on Bondora account\*?", READ), (r"Total|Grand Total", SUM)],
    "robocash": [(r"Earned interest|Earned income from bonuses|Earned bonuses|The interest, received from currently closed loans|Taxes withheld", READ), (r"Total account value|Invested(?: funds)?|Uninvested(?: funds)?", BALANCE),
                 (r"Total(?: earned income \S+)?|Net income", SUM), (r"Deposits|Withdrawals", MOVED), (r"Principal write-offs|Fees paid", FEE)],
    "lendermarket": [(r"- (?:Interest|Late Payment Fees|Campaign rewards and bonuses)|Interest income|Campaign rewards", READ), (r"(?:Account value|Available funds) as of [\d.]{10}|Invested funds", BALANCE),
                     (r"Deposits|Withdrawals", MOVED), (r"- Principal Amount", "your own money back"), (r"Payments Received", SUM)],
    "peerberry": [(r"(?:Interest i|I)ncome", READ), (r"Total balance on [\d-]{10}", BALANCE)],
    "debitum": [(r"Paid (?:interest|penalty)\*{0,2}|Income tax withheld|Other balance increases during reporting period:", READ), (r"Calculated \(accrued\) (?:interest|penalty)\*{0,2}", "not received yet"), (r"Other balance decreases during reporting period:", FEE),
                (r"(?:DEPOSITS|WITHDRAWALS) during reporting period:|New investments", MOVED), (r"Repaid principal", "your own money back"), (r"(?:Balance on|(?:Opening|Closing) Investments as at) [\d-]{10}", BALANCE)],
    "crowdestor": [(r"(?:[\d.]+\. )?(?:Interest received|(?:Profit|Loss)(?: from secondary market)?|Capital gains?|Cashback/referrals?)", READ), (r"(?:[\d.]+\. )?Capital loss", ASKED), (r"(?:[\d.]+\. )?Unreceived capital gains?", "not received yet"),
                   (r"(?:[\d.]+\. )?Business capital loss", FEE), (r"(?:[\d.]+\. )?(?:(?:Deposits|Withdrawals)(?: (?:to|from) the investor account)?|Wallet)", MOVED), (r"(?:[\d.]+\. )?Total income", SUM),
                   (r"Invested funds|Available funds|Total", BALANCE)],
    # The address of the person stands next to these, on the same lines.
    "revolut-flexible-cash": [(r"(?:.* )?Total Earned Interest", READ), (r"(?:.* )?(?:Opening|Closing) Balance", BALANCE), (r"(?:.* )?(?:Total Value (?:purchased|sold)|Total (?:Withdrawn|Reinvested) Interest)", MOVED), (r"(?:.* )?Total Fees", FEE)],
}


def _day(text):
    text = text.replace("Sept ", "Sep ")
    for form in ("%Y-%m-%d", "%d.%m.%Y", "%d %b %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, form).date()
        except ValueError:
            pass


def period(kind, text):
    """The first and last day that the statement says it covers, or None."""
    if kind in ("return", "trading212", "mintos-csv", "revolut-crypto", "certificate"):
        return None             # one is about the year before, three don't say it, and the last is always for a whole year
    if kind == "etoro":
        return etoro.about(etoro.sheets(text))[:2]
    if kind == "bondora":
        return found.pop() if len(found := p2p.bondora_periods(text)) == 1 else None
    if kind in ("lendermarket", "peerberry", "crowdestor", "debitum"):
        return loans.period(kind, text)
    day = rf"(\d{{4}}-\d\d-\d\d|\d{{1,2}}\.\d\d\.\d{{4}}|\d{{1,2}} [A-Z][a-z]{{2,3}} \d{{4}}|(?:{'|'.join(MONTHS)}) \d+, \d{{4}})"
    if found := re.search(rf"{day}\s+(?:-|–|to|ending)\s+{day}", text):
        first, last = map(_day, found.groups())
        return (first, last) if first and last else None
    if found := re.search(r"(?:Tax report for the year ended 31\.12\.|Reporting year: )(\d{4})", text):
        return date(int(found[1]), 1, 1), date(int(found[1]), 12, 31)


def last_year(kind, text):
    """The year in which a statement ends: of its last day, or of its last row if it doesn't say which days it covers. None if it shows no day."""
    if days := period(kind, text):
        return days[1].year
    if kind == "amundi":        # it also prints the days when the units become available
        return int(day[1]) if (day := re.search(r"Detailed account situation as ?of \d\d/\d\d/(\d{4})", text)) else None
    return max(map(int, re.findall(r"\b(20\d\d)-\d\d-\d\d", text)), default=None)


def account(kind, text):
    """The last characters of the account number, enough to tell two accounts apart."""
    return copies.account(kind, text)[-3:] if kind.startswith("ibkr") else ""


def _amounts(line):
    """If a line has something that looks like an amount of money. Dates don't."""
    return bool(MONEY.search(re.sub(r"\b\d{1,2}[./]\d\d[./]\d{4}|\b\d{4}-\d\d-\d\d|\b\d\d:\d\d(?::\d\d)?", "", line)))


def _lenders(text):
    """The rows per lender of a Robocash statement, if they explain the interest above them or are in the total. Otherwise one of them is something else."""
    part = re.search(r"^Gross income for period(.*?)^Deductions for period", text, re.S | re.M)
    rows = [line.strip() for line in part[1].splitlines() if re.fullmatch(r".+ €-?[\d, .]+", line.strip())] if part else []
    known = {name: ZERO for name in ("The interest, received", "Earned bonuses", "Total")}
    other = []
    for row in rows:
        name = next((k for k in known if row.startswith(k)), None)
        other += [] if name else [row]
        if name:
            known[name] = number(row.rpartition("€")[2])
    added, (closed, bonus, total) = sum((number(row.rpartition("€")[2]) for row in other), ZERO), known.values()
    return other if abs(added - closed) <= Decimal("0.05") or total == closed + bonus + added else []


def _rows(kind, text):
    """(row, what it is) for a statement with one line per kind of income. A whole number without a currency counts only below the first known row: above it stands the address."""
    above, table, explains, lenders = "", False, False, _lenders(text) if kind == "robocash" else []
    for line in map(str.strip, (p2p.once(text) if kind == "bondora" else loans.whole_lines(text) if kind == "debitum" else text).splitlines()):
        alone = bool(re.fullmatch(AMOUNTS, line))            # the name of the figure is on the line above it
        name = f"{above} {line}" if alone else line
        what = next((w for sign, w in RULES[kind] if re.fullmatch(rf"(?:{sign}){AMOUNTS}", name)), None)
        if kind == "crowdestor":            # it explains some items with sums as examples, over a few lines up to a full stop
            explains = bool(re.match("Applies to the Secondary Market transactions. For example,", line, re.I) or explains and not above.endswith("."))
            what = WORDS if explains else what
        if kind == "revolut-flexible-cash" and re.fullmatch(rf"(?:{FUND_DAY},? \d\d:\d\d(?::\d\d)?:? ?)?(?:(?:BUY|SELL|Interest PAID|Interest Reinvested|Service Fee Charged) {UNIT} Class.*|{AMOUNTS})", line):
            below = re.search(rf"^{FUND_DAY}|\b(?:BUY|SELL|Interest PAID|Interest Reinvested|Service Fee Charged) {UNIT} Class|^{ibkr.ISIN}$|^{FUND_WORDS}(?:\W+(?:{UNIT} )?{FUND_WORDS})*$", above)       # a row of a day, or the headings of the columns
            what = what or (UNKNOWN if alone and not below and (_amounts(line) or table and re.search(EARNED, above)) else DAYS)
        if kind == "revolut-flexible-cash" and re.fullmatch(rf"{ibkr.ISIN} {UNIT}{AMOUNTS}", line):
            what = BALANCE
        if not what and len(line.split()) > 14:
            what = WORDS
        what = PART if line in lenders else what
        table = table or what not in (None, DAYS)
        if what or _amounts(line) or table and (alone and re.search(EARNED, above) or re.search(r"(?:[A-Za-z]\)?|:) -?(?!0\d)\d[\d.,]*(?: \d[\d.,]*)*$", line) and not re.search(FOOTER, line)):
            yield name, NOTHING if what == ASKED and not re.search(r"[1-9]", name.rsplit("loss", 1)[1]) else what or (UNKNOWN if re.search(r"[1-9]", line) else NOTHING)
        if not alone:
            above = line


def _mintos(text):
    """The same for Mintos. Its sections are the ones that the reader took."""
    parts = [(m.start(1), m.end(1), FEE if topic == "write-offs" else READ) for topic, (start, end) in p2p.MINTOS.items() if (m := re.search(rf"{start}(.*?){end}", text, re.S | re.M))]
    others = [(r".*had the following account balance:$", BALANCE), (r"^(?:Expenses|EExxppeennsseess)$|.*has the below expenses:$", FEE), (r"^(?:Deposits & Withdrawals$|.*deposited/withdrawn)", MOVED), (r"^(?:Annex No\.? ?\d$|Interest earned from investments in Claims.*:$)", DETAILS)]
    at, now, strange, annex = 0, None, None, False
    for line in text.splitlines(True):
        heading = bool(re.search(r"(?i)^(?=.*\binvestor\b).*\b(?:received|earned)\b.*:$", line.strip()))
        annex = annex or bool(re.match(r"Annex No\.? ?\d$", line.strip()))          # from here on there are only details
        now = next((what for sign, what in others if re.match(sign, line.strip())), None if heading or (now == FEE or now == DETAILS and not annex) and line.strip().endswith(":") else now)
        inside = next((p for p in parts if p[0] <= at < p[1]), None)
        strange = inside if heading and inside else strange            # a new kind of section in the middle of one that the app knows
        what = now if not inside else inside[2] if inside is not strange else None
        at += len(line)
        if what == READ and re.search(r"\d", line):
            yield line.strip(), READ if re.fullmatch(r"(?:.*? ?\b)?[A-Z]{3}(?: (?:-|-?[\d,.]+ ?%?))+ -?[\d,]+(?:\.\d+)?", line.strip()) else UNKNOWN
        elif _amounts(line):
            yield line.strip(), what or (UNKNOWN if re.search(r"[1-9]", line) else NOTHING)


def _trades(text):
    """(row, what it is) in a Trade Confirmation Report."""
    kind = ""
    for line in map(str.strip, text.split("Financial Instrument Information", 1)[0].splitlines()):
        if line in ibkr.KINDS:
            kind = line
        elif m := ibkr.TRADE.match(line):
            yield line, "an order, shown again below it with its parts" if m["venue"] == "-" else CHANGED if kind == "Forex" else READ
        elif re.search(r"\b\d{4}-\d\d-\d\d\b", line) and not re.search(r"\bPage: \d+$|^Generated", line):
            yield line, UNKNOWN


def _cash(name, amount):
    """What a line of the cash report of Interactive Brokers is."""
    fee = re.search(r"Fee|Commission|Tax", name) and amount < 0
    return READ if name in ("Dividends", "Withholding Tax", ibkr.INTEREST, ibkr.ON_BONDS) else FEE if fee else BALANCE if re.fullmatch("(?:Starting|Ending|Ending Settled) Cash", name) else "TRADES" if "Trades" in name \
        else MOVED if name in ibkr.NOT_INCOME else "asked about in your draft" if amount > 0 else UNKNOWN


def _paid(rows, found):
    """The dividends, withheld tax and interest of Interactive Brokers. rows: (title, currency, day, text, amount)"""
    unread = [q.text for q in found.questions if q.topic == "dividend row"]
    for title, cur, day, what, amount in rows:
        yield f"{day} {title}: {what} {amount} {cur}", UNKNOWN if any(f"{day}, {what}, " in q for q in unread) else READ


def _position(kind):
    return "asked about in your draft" if ibkr.KINDS.get(kind) is None else POSITION


def _csv(text, found):
    """(row, what it is) in the CSV of Interactive Brokers."""
    parts, held = ibkr_csv.sections(text), {h.symbol for h in found.holdings}
    yield from _paid(((title, r["Currency"], r["Date"], " ".join(r["Description"].split()), r["Amount"]) for title in ibkr.TITLES for r in parts.get(title, []) if ibkr.CURRENCY.match(r["Currency"])), found)
    for currency, lines in ibkr_csv.cash_report(parts).items():
        for name, amount in lines.items():
            if amount:
                yield f"{name} {amount} {currency}", _cash(name, amount).replace("TRADES", SUM)
    for r in parts.get("Open Positions", []):
        if r["DataDiscriminator"] == "Summary":
            yield f"{r['Symbol']} {r['Quantity']}", _position(r["Asset Category"]) if r["Asset Category"] != "Stocks" else READ if r["Symbol"] in held else UNKNOWN
    for r in parts.get("Trades", []):
        if r["DataDiscriminator"] == "Order":
            yield f"{r['Symbol']} {r['Date/Time']} {r['Quantity']} {r['Proceeds']} {r['Currency']}", CHANGED if r["Asset Category"] == "Forex" else READ


def _activity(text, found):
    """(row, what it is) in an Activity Statement."""
    currency = ""
    yield from _paid((line.split("\t") for line in (text.split(ibkr.CASH, 1)[1].splitlines() if ibkr.CASH in text else [])), found)
    for line in map(str.strip, text.split("\nCash Report\n", 1)[-1].split("\nOpen Positions\n", 1)[0].splitlines()):
        if ibkr.CURRENCY.match(line):
            currency = line
        elif currency and (m := re.match(rf"^([A-Z][A-Za-z &()/]+?) ({ibkr.NUM}) {ibkr.NUM} {ibkr.NUM}$", line)) and number(m[2]):
            yield f"{line} {currency}", _cash(m[1], number(m[2])).replace("TRADES", "purchases and sales, which come from the Trade Confirmation Report")
        elif currency and re.search(rf"{ibkr.NUM} {ibkr.NUM} {ibkr.NUM}$", line) and re.search(r"[1-9]", line):
            yield f"{line} {currency}", UNKNOWN
    held = {h.symbol for h in found.holdings}
    for kind, _, line in ibkr.open_positions(text):
        if kind and re.search(rf"(?: {ibkr.NUM}){{5}}(?: [A-Za-z;]+)?$", line) and not line.startswith("Total"):
            yield line, READ if kind == "Stocks" and (m := re.match(rf"({ibkr.TICKER}) -?\d", line)) and m[1] in held else UNKNOWN if kind == "Stocks" else _position(kind)


def _dated(text, year, found):
    """(row, what it is) in the statement of Revolut Securities."""
    splits = {(s.new[1], s.day + timedelta(1)) for s in found.splits}
    for line in map(str.strip, text.splitlines()):
        row = revolut.ROW.match(line)
        if row:
            this = revolut._day(row[1]).year
            split = revolut.SPLIT.match(row[3])
            yield line, f"after {year}" if this > year else SPLIT if split and (split[1], revolut._day(row[1])) not in splits else READ if split or revolut.TRADE.match(row[3]) else f"before {year}" if this < year else READ if revolut.DIVIDEND.match(row[3]) \
                else FEE if revolut.FEE.match(row[3]) else MOVED if revolut.CASH.match(row[3]) else UNKNOWN
        elif re.match(r"\d{1,2} [A-Z][a-z]{2,8} \d{4}\b", line) or _amounts(line) and not revolut.POSITION.match(line):
            yield line, BALANCE if re.fullmatch(REVOLUT_SUMS, line) else UNKNOWN


def _taxes(text, year, found):
    """(row, what it is) in the profit and loss statement of Revolut."""
    part, taken = "", {(x.paid.isoformat(), x.symbol) for x in found.withheld}
    for cells in csv.reader(text.splitlines()):
        line = ",".join(cells)
        if not any(cells[1:]):
            part = cells[0] if cells and cells[0] else part
        elif re.match(r"\d{4}-\d\d-\d\d", cells[0]):
            this = int(cells[0][:4])
            yield line, "sales, which come from the account statement" if part == revolut.SOLD else f"{'after' if this > year else 'before'} {year}" if this != year \
                else READ if (cells[0], cells[1] or cells[3]) in taken else FEE if any(re.match(r"\W?-\W?\d", c) for c in cells) else "asked about in your draft" if any(re.search("[1-9]", c) for c in cells[5:8]) else "a row without an amount"
        elif _amounts(line):
            yield line, UNKNOWN


def _history(text, year, found):
    """(row, what it is) in the history of Trading 212."""
    asked, splits = "asked about in your draft", {(symbol, s.day + timedelta(n)) for s in found.splits for symbol in (s.old[1], s.new[1]) for n in (0, 1)}
    kinds = {"moved": MOVED, "shares": asked, "other": asked, "": UNKNOWN}
    for time, row in trading212.table(text):
        kind, this = trading212.what(row["Action"]), time.year
        paid = kind in ("dividend", "interest", "other")
        yield ",".join(v for v in row.values() if v), f"after {year}" if this > year else f"before {year}" if this < year and paid else \
            asked if kind == "split" and (row["Ticker"], time.date()) not in splits or kind in ("dividend", "interest") and trading212.money(row, "Total")[0] < 0 else kinds.get(kind, READ)


def _payments(text, year):
    """(row, what it is) in the account statement of Mintos as a CSV."""
    kinds = {"moved": MOVED, "lent": "money that you lent or got back", **dict.fromkeys(("traded", "price"), "loans that you bought or sold before their end"), "other": "asked about in your draft", "fee": FEE, "": UNKNOWN}
    for day, row in mintos_csv.table(text):
        yield ",".join(v for v in row.values() if v), f"{'after' if day.year > year else 'before'} {year}" if day.year != year else kinds.get(mintos_csv.what(row), READ)


def _sheets(text, year, found):
    """(row, what it is) in the sheets Account Activity and Dividends of eToro. A third one, Closed Positions, has the same sales again."""
    asked, parts = "asked about in your draft", etoro.sheets(text)
    kinds = {"moved": MOVED, "fee": FEE, "dividend": "dividends, which come from their own sheet", "shares": asked, "other": asked, "": UNKNOWN}
    line = lambda row: ",".join(v for v in row.values() if v)
    for row in etoro.table(parts, etoro.ACTIVITY):
        this, kind = etoro.when(row).year, etoro.what(row)
        if kind in (etoro.OPEN, etoro.CLOSE, "split"):
            says = READ if etoro.type_of(row, "Asset type") in etoro.SHARES else asked
        else:
            says = f"before {year}" if this < year else asked if kind in ("interest", "lent") and etoro.money(row) < 0 else kinds.get(kind, READ)
        yield line(row), f"after {year}" if this > year else says
    for row in etoro.table(parts, etoro.PAID):
        this = etoro.when(row, "Date of Payment").year
        yield line(row), f"{'after' if this > year else 'before'} {year}" if this != year else READ if etoro.type_of(row, "Type") in etoro.SHARES and row.amount("Net Dividend Received (USD)") > 0 else asked


def _operations(text, year, found):
    """(row, what it is) in Revolut's account statement as an Excel file or a CSV."""
    asked, splits = "asked about in your draft", {(s.new[1], s.day + timedelta(1)) for s in found.splits}
    kinds = {"moved": MOVED, "transfer": "shares or money that Revolut moved between its companies", "fee": FEE, "tax": "a correction of the foreign tax", "bond": asked, "repaid": asked, "shares": asked, "other": asked, "": UNKNOWN}
    for time, row in revolut_excel.table(text):
        kind, this = revolut_excel.what(row), time.year
        yield ",".join(v for v in row.values() if v), f"after {year}" if this > year else f"before {year}" if this < year and kind not in ("bought", "sold", "split", "shares", "") else \
            SPLIT if kind == "split" and (row["Ticker"], time.date()) not in splits else asked if kind in ("dividend", "coupon") and row.money("Total Amount", row["Currency"])[0] <= 0 else kinds.get(kind, READ)


def _coins(text, year):
    """(row, what it is) in Revolut's account statement for crypto."""
    kinds = {"moved": "coins that you staked or took back", "sent": "asked about in your draft", "received": "asked about in your draft", "": UNKNOWN}
    for time, row in revolut_crypto.table(text):
        kind = revolut_crypto.what(row)
        yield ",".join(v for v in row.values() if v), f"after {year}" if time.year > year else f"before {year}" if time.year < year and kind != "received" else kinds.get(kind, READ)


def _sum(rows):
    out = {}
    for amount, currency in rows:
        out[currency] = out.get(currency, ZERO) + amount
    return [f"{cents(a):,} {c}" for c, a in sorted(out.items()) if a]


def _read(kind, found, year):
    """[(what, amounts)] of the records, in the statement's own currency."""
    out = []
    many = lambda n, one, more=None: f"{n} {one if n == 1 else more or one + 's'}"
    for name, rows in (("purchase", [t for t in found.trades if t.kind == "stock" and t.quantity > 0]), ("sale", [t for t in found.trades if t.kind == "stock" and t.quantity < 0 and not t.delisted]),
                       ("option trade", [t for t in found.trades if t.kind == "option"]), ("bond trade", [t for t in found.trades if t.kind == "bond"]),
                       ("purchase of crypto", [t for t in found.trades if t.kind == "crypto" and t.quantity > 0 and not t.reward]), ("sale of crypto", [t for t in found.trades if t.kind == "crypto" and t.quantity < 0])):
        if rows:
            out.append((many(len(rows), name, {"purchase of crypto": "purchases of crypto", "sale of crypto": "sales of crypto"}.get(name)), _sum((abs(t.amount), t.currency) for t in rows) or ["0.00"]))
    if found.lots:
        out.append((many(len(found.lots), "purchase"), _sum((x.cost, x.currency) for x in found.lots)))
    if found.filed:
        out.append((f"{many(len(found.filed), 'line')} of shares you owned", _sum((x.leva, "BGN") for x in found.filed)))
    if gone := [t for t in found.trades if t.delisted]:
        out.append((many(len(gone), "security removed without a payment", "securities removed without a payment"), []))
    if found.earlier:
        out.append((f"{many(len(found.earlier), 'purchase or sale', 'purchases and sales')} before {year}", []))
    if found.dividends:
        out.append((many(len(found.dividends), "dividend"), _sum((d.gross, d.currency) for d in found.dividends)))
        if taxed := _sum((d.tax, d.currency) for d in found.dividends):
            out.append(("Tax taken from dividends", taxed))
    if found.withheld:
        out.append((f"Foreign tax on {many(len(found.withheld), 'dividend')}", _sum((x.tax, x.currency) for x in found.withheld) or ["0.00"]))
    names = {"603": "Interest", "notes": "Interest on Notes", "late_fee": "Late payment fees", "accrued": "Interest added", "paid_out": "Interest paid out", "bond": "Interest on bonds", "bond_price": "Interest in the price of bonds, less what you paid", "fund": "Interest", "606": "Bonuses and other income", "staking": "Rewards for staking", "free_coins": "Coins that you got for nothing"}
    for code, name in names.items():
        if rows := [(i.amount, i.currency) for i in found.income if i.code == code]:
            out.append((name, _sum(rows) or [f"0.00 {rows[0][1]}"]))
    for name, pick in (("Gains from loans you sold", lambda g: g.gains), ("Losses from loans you sold", lambda g: g.losses)):
        if rows := _sum((pick(g), g.currency) for g in found.gains):
            out.append((name, rows))
    if held := found.holdings or [x for *_, rows in found.plans for x in rows if x[1]]:
        out.append((f"{many(len(held), 'plan' if found.plans else 'security', 'plans' if found.plans else 'securities')} owned at the end", []))
    if found.splits:
        out.append((many(len(found.splits), "split"), []))
    for x in found.salaries:
        out += [(what, [f"{cents(a):,}"]) for what, a in (("Salary after contributions", x.base), ("Tax withheld", x.withheld), ("Tax reliefs, already counted", sum(a for _, a in x.reliefs))) if a or not what.endswith("counted")]
    return out


def _printed(kind, text, found, year):
    """[(what, read, printed, currency)]: the totals that the statement prints, found here without the reader."""
    out, NUM = [], ibkr.NUM
    if kind == "certificate":           # the reader takes it only if all of them are right
        return [(what, mine, its, "") for what, mine, its in certificate.read(text, year, "")[1]]
    if kind == "ibkr-trades":
        currency, section, options, part = "", "", {}, text.split("Financial Instrument Information", 1)[0]
        for line in map(str.strip, part.splitlines()):
            if line in ibkr.KINDS:
                section = line
            elif ibkr.CURRENCY.match(line):
                currency = line
            elif (m := re.match(rf"^Total (.+?) \((Bought|Sold)\) ({NUM}) {NUM} ({NUM}) ", line)) and section != "Forex":
                if ibkr.KINDS.get(section) == "option":         # the total can write the name of the option in another way
                    options[currency, m[2]] = options.get((currency, m[2]), ZERO) + number(m[4])
                    continue
                mine = [t for t in found.trades if t.symbol == (ibkr.one_name(m[1]) if ibkr.KINDS.get(section) == "bond" else m[1]) and t.currency == currency and (t.quantity > 0) == (m[2] == "Bought")]
                out.append((f"{m[1]}, {m[2].lower()}", sum((t.amount for t in mine), ZERO), number(m[4]), currency))
                if (shares := sum((t.quantity for t in mine), ZERO)) != number(m[3]):
                    out.append((f"{m[1]}, number {m[2].lower()}", shares, number(m[3]), ""))
        for (currency, side), amount in options.items():
            out.append((f"Options, {side.lower()}", sum((t.amount for t in found.trades if t.kind == "option" and t.currency == currency and (t.quantity > 0) == (side == "Bought")), ZERO), amount, currency))
    elif kind in ("ibkr-activity", "ibkr-csv"):
        for currency, lines in (ibkr._cash_report(text) if kind == "ibkr-activity" else ibkr_csv.cash_report(ibkr_csv.sections(text))).items():
            mine = [d for d in found.dividends if d.currency == currency]
            if mine or lines.get("Dividends"):
                out.append(("Dividends", sum((d.gross for d in mine), ZERO), lines.get("Dividends", ZERO), currency))
            if on_bonds := lines.get(ibkr.ON_BONDS, ZERO):
                out.append(("Interest on bonds", sum((i.amount for i in found.income if i.currency == currency and i.code in ("bond", "bond_price")), ZERO) + sum((t.interest for t in found.trades if t.currency == currency), ZERO), on_bonds, currency))
            if tax := -lines.get("Withholding Tax", ZERO):
                out.append(("Tax withheld", sum((d.tax for d in mine), ZERO) + sum((i.tax for i in found.income if i.currency == currency), ZERO), tax, currency))
    else:
        total = {"iuvo": r"^Total ({n}) [A-Z]{{3}}", "robocash": r"^Total(?: earned income \S+)? €({n})$", "crowdestor": r"^(?:\d\. )?Total income\s+({n})",
                 "lendermarket": r"^Payments Received ({n}) €"}.get(kind)
        m = total and re.search(total.format(n=r"-?\d[\d ,]*(?:\.\d+)?"), text, re.M)
        if m:
            read = sum((i.amount for i in found.income), ZERO) + sum((g.gains for g in found.gains), ZERO)
            if kind == "crowdestor":
                read -= sum((g.losses for g in found.gains), ZERO)
                lost = re.search(r"^(?:[\d.]+\. )?Capital loss\s+(-?\d[\d ,]*(?:\.\d+)?)", text[:m.start()], re.M)
                read -= abs(number(lost[1])) if lost else ZERO          # in the printed total, but the app only asks about it
            if kind == "lendermarket":
                read += number(re.search(r"^- Principal Amount (.+) €$", text, re.M)[1])
            currency = found.income[0].currency if found.income else "EUR"
            out.append(("Total", read, number(m[1]), currency))
    return out


def between(files):
    """What to know about files of the same type and account: {name: [sentence]}. `files` is {name: (kind, card)}."""
    out, groups = {}, {}
    for name, (kind, c) in files.items():
        if c["first"]:
            groups.setdefault((kind, c["account"]), []).append((date.fromisoformat(c["first"]), date.fromisoformat(c["last"]), name))
    for (_, own), group in groups.items():
        until, before = None, ""
        for first, last, name in sorted(group):
            if until and first <= until:
                out.setdefault(name, []).append(f"It covers some of the same days as {before}" + (", for the same account. Keep only one." if own else ". Keep both only if they are two accounts."))
            elif until and first > until + timedelta(days=1):
                out.setdefault(name, []).append(f"No file covers {long(until + timedelta(days=1))} to {long(first - timedelta(days=1))}.")
            if not until or last > until:
                until, before = last, name
    return out


def long(day):
    return f"{day.day} {day:%b %Y}"


def missing(kind, text, year):
    """The days at the end of the year that a statement doesn't cover, in words. A weekend at the end is no gap: nothing is traded then."""
    days, end = period(kind, text), date(year, 12, 31)
    if not days or not date(year, 1, 1) <= days[1] < end or kind == "ibkr-trades" and all((days[1] + timedelta(n)).weekday() > 4 for n in range(1, (end - days[1]).days + 1)):
        return ""
    first = days[1] + timedelta(days=1)
    return f"It ends on {long(days[1])}, so {f'{long(first)} to {long(end)} are' if first < end else f'{long(end)} is'} missing."


def card(kind, text, found, year, pictures=(), before=False):
    """Everything that the page shows about one file. before: it is of an earlier year, so only what it says about shares counts."""
    text = ibkr.plain(text) if kind.startswith("ibkr-") else text
    rows = list(_trades(text) if kind == "ibkr-trades" else _activity(text, found) if kind == "ibkr-activity" else _csv(text, found) if kind == "ibkr-csv" else _dated(text, year, found) if kind == "revolut-securities"
                else _taxes(text, year, found) if kind == "revolut-profit-loss" else _history(text, year, found) if kind == "trading212" else _sheets(text, year, found) if kind == "etoro" else _operations(text, year, found) if kind == "revolut-excel" else _coins(text, year) if kind == "revolut-crypto" else _mintos(text) if kind == "mintos" else _payments(text, year) if kind == "mintos-csv" else _rows(kind, text) if kind in RULES else [])
    left = {}
    for row, what in rows:
        if what not in (READ, UNKNOWN):
            left.setdefault(what, []).append(row)
    days, printed = period(kind, text), _printed(kind, text, found, year)
    unread = [row for row, what in rows if what == UNKNOWN]
    if kind == "ibkr-trades" and (missing := sum(what == READ for _, what in rows) - len(found.trades)):
        unread.append(f"{abs(missing)} more trades in the {'statement than in what was read' if missing > 0 else 'app than in the statement'}")
    unread += [f"Page {n} is a picture" for n in pictures]
    return {"rows": len(rows), "first": days and days[0].isoformat(), "last": days and days[1].isoformat(), "account": account(kind, text),
            "read": _read(kind, Records(trades=found.trades, earlier=found.earlier, lots=found.lots, splits=found.splits, plans=found.plans) if before else found, year), "matches": sum(abs(a - b) <= Decimal("0.05") for _, a, b, _ in printed),
            "differs": [[what, f"{cents(a):,} {cur}".strip(), f"{cents(b):,} {cur}".strip()] for what, a, b, cur in printed if abs(a - b) > Decimal("0.05")],
            "left": [[why, found] for why, found in left.items()], "unread": unread}


__all__ = ["between", "card", "last_year", "long", "missing", "period"]
