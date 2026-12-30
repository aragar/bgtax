"""Amundi employee share plan: "Summary report" pages of subscriptions."""
import re
from collections import Counter
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import reduce
from operator import or_

from ..model import Holding, Lot, Question, Records, Trade
from .ocr import MARK
from .pdf import UnreadableStatement

SYMBOL, NAME = "AMUNDI", "Amundi, employee share plan"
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
    text = re.sub(r"^Launched ?on ?the ?([A-Z][a-z]+) ?(\d{1,2}), ?(\d{4})", r"Launched on the \1 \2, \3", text, flags=re.M)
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
        raise UnreadableStatement(f"{source} shows something other than a subscription. The app can't read that. If units were paid out, enter the day, the units and the amount by hand")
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


def payouts(rows, year, source):
    """Units that were paid out, as you entered them. The fund takes them back, so each payout is a sale, unless the employer paid it with the salary and taxed it there."""
    r = Records(names={SYMBOL: NAME} if rows else {})
    for p in rows if isinstance(rows, list) else [rows]:
        try:
            taxed = p.get("payslip")
            if taxed and "amount" not in p:              # then only the units matter
                p = {"amount": 0, "currency": "EUR"} | p
            day, units, amount, currency = date.fromisoformat(str(p["date"])), Decimal(str(p["units"])), Decimal(str(p["amount"])), p["currency"]
        except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation):
            raise ValueError(f"{source}: each one needs a date, units, an amount and a currency") from None
        if not isinstance(taxed, bool | None):
            raise ValueError(f"{source}: payslip of {day} must be true or false")
        if not re.fullmatch("[A-Z]{3}", str(currency)):
            raise ValueError(f"{source}: the currency of {day} must be a code such as EUR")
        if not (units.is_finite() and amount.is_finite() and units > 0 and (amount > 0 or taxed and amount == 0)):
            raise ValueError(f"{source}: the units and the amount of {day} must be more than zero")
        if day.year > year:
            raise ValueError(f"{source}: {day} is after {year}")
        (r.trades if day.year == year else r.earlier).append(Trade("", SYMBOL, "stock", day, day, "", -units, amount, currency, source, bought_back=True, in_payslip=taxed))
    return r


def complete(parts):
    """A payout that was taxed with the salary can be entered without its amount. If another profile has the amount, it's the same payout."""
    known = {(t.traded, t.quantity): t for p in parts for t in [*p.earlier, *p.trades] if t.bought_back and t.amount}
    for rows in (rows for p in parts for rows in (p.earlier, p.trades)):
        rows[:] = [replace(t, amount=known[k].amount, currency=known[k].currency) if t.bought_back and not t.amount and (k := (t.traded, t.quantity)) in known else t for t in rows]


def differing(parts, start):
    """A payout that two profiles show the same way counts once. If no profile has all payouts of a year, the draft counts every different one, so it asks. A saved list that starts in the year `start` leaves out what came before."""
    paid = [[t for t in [*p.earlier, *p.trades] if t.bought_back and t.traded.year >= start] for p in parts]
    for year in sorted({t.traded.year for found in paid for t in found}):
        found = [(rows[0].source, Counter((t.traded, -t.quantity, t.amount, t.currency) for t in rows)) for p in paid if (rows := [t for t in p if t.traded.year == year])]
        every = reduce(or_, (rows for _, rows in found))
        if all(every - rows for _, rows in found):
            says = dict.fromkeys(f"{source}: " + ", ".join(f"{units:f} units{f' for {amount:f} {currency}' if amount else ''} on {day}" for day, units, amount, currency in sorted(rows.elements())) for source, rows in found)
            yield Question("entered twice", f"The payouts of {year} are not the same in all profiles. {'. '.join(says)}. The draft counts every one that differs. If two of them are the same payout, correct the wrong one.", "Amundi payouts")


def _listed(rows):
    """10 of 2021-06-15 and 12 of 2022-06-14"""
    days = {}
    for day, units in sorted(rows):
        days[day] = days.get(day, 0) + units
    parts = [f"{units.normalize():f} of {day}" for day, units in days.items()]
    return " and ".join(filter(None, [", ".join(parts[:-1]), parts[-1]]))


def finish(records, year):
    """The plan's units owned at the end of the year, from every subscription on file, typed ones included, and every payout."""
    lots = [x for x in records.lots if x.symbol == SYMBOL and x.since.year <= year]          # the engine asks about a later one
    if not lots:
        return
    seen = {}
    for x in lots:
        file, _, ref = x.source.rpartition(", ")
        if ref.startswith("O-") and seen.setdefault(ref, file) != file:
            raise UnreadableStatement(f"Amundi transaction {ref} is in both {seen[ref]} and {file}. Keep one of them in the profile")
    paid, total, left = [t for t in [*records.earlier, *records.trades] if t.bought_back], sum((x.quantity for x in lots), Decimal(0)), Decimal(0)
    for *_, units in sorted([(x.acquired, 0, x.quantity) for x in lots] + [(t.traded, 1, t.quantity) for t in paid]):
        left = max(left + units, Decimal(0))            # the engine asks about units that were paid out without a subscription on file
    if left:
        records.holdings.append(Holding(SYMBOL, "", NAME, left, "EUR", "Amundi subscriptions", True, "FR"))
    owned = max((x.owned for x in lots if x.owned), default=None)
    says = (f"The list of what you owned on {owned} and the subscriptions after it" if owned else "The subscriptions") + f" add up to {total.normalize():f} Amundi units: {_listed((x.acquired, x.quantity) for x in lots)}. "
    if owned:
        says += "Payouts before that can be spread over all subscriptions, so compare only the total. "
    if paid:
        says += f"Paid out: {_listed((t.traded, -t.quantity) for t in paid)}. That leaves {f'{left.normalize():f}' if left else 'none'}. "
    records.questions.append(Question("amundi", says + "Confirm on the Amundi site that this is what you owned on 31 December. If more units were paid out, enter each payout under payouts in profile.toml: "
                                      "the day, the units, the amount and if it was taxed with your salary." + " The units are listed as those of a French fund." * bool(left), "Amundi subscriptions"))
