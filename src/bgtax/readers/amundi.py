"""Amundi employee share plan: "Summary report" pages of subscriptions."""
import re
from datetime import datetime
from decimal import Decimal

from ..model import Holding, Lot, Question, Records
from .ocr import MARK
from .pdf import UnreadableStatement

SYMBOL = "AMUNDI"
AMOUNT = r"\+ (\d[\d ,.\u00a0\u202f]*\d)"


def _number(text):
    """1 234,56 and 1,234.56 are the same. The last separator is the decimal one."""
    text = re.sub(r"\s", "", text)
    whole, sep, decimals = re.match(r"(.*?)([.,]?)(\d*)$", text).groups() if not re.search(r"[.,]", text) else \
        re.match(r"(.*)([.,])(\d+)$", text).groups()
    return Decimal(re.sub(r"[.,]", "", whole) + (f".{decimals}" if sep else decimals))


def _tidy(text):
    """Undo the usual slips of text recognition: lost spaces, the euro sign, and 0 for O."""
    text = re.sub(r"^.*SUBSCRIPTION ?FOR ?CAPITAL ?INCREASE.*$", "SUBSCRIPTION FOR CAPITAL INCREASE", text, flags=re.M)
    text = re.sub(r"^(SUBSCRIPTION.*\n)\+? ?(\d[\d ,.]*[.,]\d\d)(?!\d)\D*$", r"\1+ \2 €", text, flags=re.M)
    text = re.sub(r"^\+ ?(\d[\d ,.]*[.,]\d\d)(?!\d)\D*$", r"+ \1 €", text, flags=re.M)
    text = re.sub(r"^\+ ?(\d[\d ,.]*[.,]\d{4})$", r"+ \1", text, flags=re.M)
    return re.sub(r"^.*Reference number of this transaction ?: ?: ?[0O]-", "Reference number of this transaction : : O-", text, flags=re.M)


def _same_price(rows):
    """Every quantity on the page is its amount divided by one price in cents. A misread digit breaks that."""
    cost, quantity = _number(rows[0][2]), _number(rows[0][3])
    price = (cost / quantity).quantize(Decimal("0.01"))
    return all((_number(r[2]) / price).quantize(Decimal("0.0001")) == _number(r[3]) for r in rows)


def transactions(text, year, source):
    """One lot per line of each subscription. A page read from a picture has to pass a stricter check."""
    r = Records()
    for n, part in enumerate(re.split(rf"^{re.escape(MARK)}\n", text, flags=re.M)):
        if n or part.strip():
            r.add(_subscriptions(_tidy(part) if n else part, year, source, picture=n > 0))
    return r


def _subscriptions(text, year, source, picture):
    if re.search(r"redemption|withdrawal|debit|arbitrage|transfer", text, re.I):
        raise UnreadableStatement(f"{source} shows something other than a subscription. The app can't read that yet")
    heads = list(re.finditer(rf"^SUBSCRIPTION(?: FOR CAPITAL INCREASE)?\s*\n{AMOUNT} €\s*\nLaunched on the (\w+ \d+, \d{{4}})\s*\n"
                             r"Reference number of this transaction : : (\S+)", text, re.M))
    if not heads or len(heads) != len(re.findall(r"Reference number of this transaction", text)):
        raise UnreadableStatement(f"{source} is not an Amundi subscription report in English")
    r = Records()
    for i, head in enumerate(heads):
        part = text[head.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        launched = datetime.strptime(head[2], "%B %d, %Y").date()
        rows = re.findall(rf"^(.+)\n(\d\d/\d\d/\d{{4}})\n{AMOUNT} €\s*\n{AMOUNT}\s*$", part, re.M)
        if sum((_number(x[2]) for x in rows), Decimal(0)) != _number(head[1]):
            raise UnreadableStatement(f"{source}: the parts of {head[3]} do not add up to the printed total")
        if picture and not (rows and _same_price(rows)):
            raise UnreadableStatement(f"{source}: the picture of {head[3]} could not be read reliably. Enter its purchases by hand")
        for _, day, cost, quantity in rows:
            day = datetime.strptime(day, "%m/%d/%Y").date()
            if abs((launched - day).days) > 31:
                raise UnreadableStatement(f"{source}: the date {day} is far from {launched}, the day {head[3]} was started")
            if day.year > year:
                raise UnreadableStatement(f"{source}: {head[3]} is after {year}")
            r.lots.append(Lot(SYMBOL, day, _number(quantity), _number(cost), "EUR", f"{source}, {head[3]}"))
    return r


def finish(records):
    """The plan's units owned at the end of the year, from every subscription on file, typed ones included."""
    lots = [x for x in records.lots if x.symbol == SYMBOL]
    if not lots:
        return
    seen = {}                                        # transaction -> file -> its lots. One report can repeat another
    for x in lots:
        file, _, ref = x.source.rpartition(", ")
        if ref.startswith("O-"):
            seen.setdefault(ref, {}).setdefault(file, []).append(x)
    for ref, copies in seen.items():
        (first, kept), *others = copies.items()
        for file, again in others:
            if [(x.acquired, x.quantity, x.cost) for x in again] != [(x.acquired, x.quantity, x.cost) for x in kept]:
                raise UnreadableStatement(f"Amundi transaction {ref} is different in {first} and {file}. Keep the right one")
            lots = [x for x in lots if x not in again]
    records.lots[:] = [x for x in records.lots if x.symbol != SYMBOL] + lots
    total = sum((x.quantity for x in lots), Decimal(0))
    records.holdings.append(Holding(SYMBOL, "", "Amundi, employee share plan", total, "EUR", "Amundi subscriptions", True, "FR"))
    records.questions.append(Question("amundi", f"The subscriptions add up to {total} Amundi units. Confirm on the Amundi site "
                                      "that this is what you owned on 31 December and that nothing was paid out. "
                                      "They are listed as units of a French fund.", "Amundi subscriptions"))
