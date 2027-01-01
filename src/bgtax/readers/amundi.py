"""Amundi employee share plan: "Summary report" pages of subscriptions, and the yearly account statement."""
import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import reduce
from operator import or_

from ..model import Holding, Lot, Question, Records, Trade
from .ocr import MARK
from .pdf import UnreadableStatement

SYMBOL = "AMUNDI"
PAYOUT = ("date", "units", "amount", "currency", "plan", "payslip")
NAMELESS = f"{SYMBOL} {SYMBOL}"         # a payout of units whose purchase you typed in without the name of the plan
AMOUNT = r"\+ (\d[\d ,.\u00a0\u202f]*\d)"
OWNED_ON = re.compile(r"^Detailed account situation as ?of (\d\d)/(\d\d)/(\d{4})$", re.M)
TABLE = r"^{}\n((?:.+\n)*?)total (\d[\d ,.]*[.,]\d\d) ?€$"
PLAN = re.compile(r"(\S.*) (\d[\d ,.]*[.,]\d\d) ?€ (\d[\d ,.]*[.,]\d\d) ?€")
UNITS = re.compile(r"\d{1,3}(?:[ ,.]?\d{3})*[.,]\d{4}")


def ours(symbol):
    """AMUNDI alone, as you can type it in, or with the name of the plan after it. Each plan is a security of its own, with its own price per unit."""
    return f"{symbol} ".startswith(f"{SYMBOL} ")


def _name(symbol):
    return f"Amundi, employee share plan{symbol.removeprefix(SYMBOL)}"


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
    """One lot per line of each subscription, and the units that a yearly statement lists. A page read from a picture has to pass a stricter check."""
    r = Records()
    for n, part in enumerate(re.split(rf"^{re.escape(MARK)}\n", text, flags=re.M)):
        if OWNED_ON.search(part):
            r.plans.append(_statement(part, year, source))
            if "Reference number of this transaction" not in part:
                continue
        if n or part.strip():
            r.add(_subscriptions(_tidy(part) if n else part, year, source, picture=n > 0))
    return r


def _statement(text, year, source):
    """What the yearly account statement lists: the units of each plan on 31 December. It prints them twice, the second time with the day they become available."""
    for day in OWNED_ON.findall(text):
        if day != ("31", "12", str(year)):
            raise UnreadableStatement(f"{source} shows what you owned on {'/'.join(day)}, not on 31/12/{year}")
    found = []
    for head in ("Investment ?instrument Quantity Price total", "Investment ?instrument Availability ?date Quantity Price Amount"):
        units, tables = Counter(), re.findall(TABLE.format(head), text, re.M)
        if len(tables) != len(re.findall(f"^{head}$", text, re.M)):
            raise UnreadableStatement(f"{source}: a table of your plans has no total")
        for rows, total in tables:
            amounts = Decimal(0)
            for line in rows.splitlines():
                row = PLAN.fullmatch(line)
                words = row[1].split(" ") if row else []
                # A name can end in a number: in "PLAN 2021 250,5000" or "PLAN 21 1 250,5000" the amount tells where the units begin.
                found_in = [(" ".join(words[:n]), _number(" ".join(words[n:]))) for n in range(len(words) - 1, 0, -1) if UNITS.fullmatch(" ".join(words[n:]))]
                if not found_in:
                    raise UnreadableStatement(f"{source}: this line could not be read: {line}")
                price, amount = _number(row[2]), _number(row[3])
                plan, quantity = next(((plan, q) for plan, q in found_in if abs(q * price - amount) <= q / 200 + Decimal("0.01")), ("", 0))           # the price is rounded to cents
                if not plan:
                    raise UnreadableStatement(f"{source}: the units and the price don't give the amount in this line: {line}")
                plan = re.sub(r" \d\d/\d\d/\d{4}$", "", plan)
                units[f"{SYMBOL} {plan}"] += quantity
                amounts += amount
            if amounts != _number(total):
                raise UnreadableStatement(f"{source}: the plans do not add up to the printed total of {total}")
        found += [units] if tables else []
    if len(found) != 2 or found[0] != found[1]:
        raise UnreadableStatement(f"{source}: the two tables of your plans are not the same, or one is missing")
    return date(year, 12, 31), source, tuple(found[0].items())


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
        for plan, day, cost, quantity in rows:
            day = datetime.strptime(day, "%m/%d/%Y").date()
            if abs((launched - day).days) > 31:
                raise UnreadableStatement(f"{source}: the date {day} is far from {launched}, the day {head[3]} was started")
            if day.year > year:
                raise UnreadableStatement(f"{source}: {head[3]} is after {year}")
            plan = plan.partition(" - ")[2].strip() or plan.strip()              # the yearly statement prints only the second part
            r.lots.append(Lot(f"{SYMBOL} {plan}", day, _number(quantity), _number(cost), "EUR", f"{source}, {head[3]}"))
    return r


def payouts(rows, year, source):
    """Units that were paid out, as you entered them. The fund takes them back, so each payout is a sale, unless the employer paid it with the salary and taxed it there."""
    r = Records()
    for p in rows if isinstance(rows, list) else [rows]:
        if isinstance(p, dict) and (other := [k for k in p if k not in PAYOUT]):
            raise ValueError(f"{source}: the app doesn't know {', '.join(other)} in a payout. It knows {', '.join(PAYOUT)}")
        try:
            taxed = p.get("payslip")
            if taxed and "amount" not in p:              # then only the units matter
                p = {"amount": 0, "currency": "EUR"} | p
            day, units, amount, currency = date.fromisoformat(str(p["date"])), Decimal(str(p["units"])), Decimal(str(p["amount"])), p["currency"]
            plan = str(p.get("plan") or "").strip()
            symbol = f"{SYMBOL} {plan if plan == SYMBOL else plan.removeprefix(f'{SYMBOL} ')}".strip()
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
        (r.trades if day.year == year else r.earlier).append(Trade("", symbol, "stock", day, day, "", -units, amount, currency, source, bought_back=True, in_payslip=taxed))
    return r


def _plain(symbol):
    """The name of a plan without what a PDF or the recognition of a picture can change in it: spaces, O for 0, and l for 1."""
    return re.sub(r"[\W_]", "", symbol.removeprefix(SYMBOL)).casefold().translate(str.maketrans("oil", "011"))


def _find(symbol, known, whole=False):
    """The known plan that is meant. What you typed in can leave out the start of its name, or be the whole line of the report, as in "PLAN - FUND 2021"."""
    its, fund = _plain(symbol), _plain(symbol.partition(" - ")[2])
    found = [x for x in known if _plain(x) == its]
    if not found and not whole:
        found = [x for x in known if _plain(x) == fund] or [x for x in known if _plain(x).endswith(its)]
    if len(found) > 1:
        raise ValueError(f"{symbol} can be {' or '.join(found)}. Write the whole name")
    return found[0] if found else None


def together(parts, entered, listed):
    """Gives each plan one name in all documents, in the purchases that you typed in, the list that the app saved, and the payouts. Returns the typed ones and the list."""
    typed = lambda: [*(rows for _, *found in entered for rows in found), listed[2] if listed else []]
    documents, known, plans = [x for p in parts for x in p.lots if ours(x.symbol)], [], {}
    for symbols, whole in (([x.symbol for x in documents], True), ([symbol for p in parts for *_, rows in p.plans for symbol, _ in rows], True), ([x.symbol for rows in typed() for x in rows], False)):
        for symbol in symbols:
            if not ours(symbol) or symbol == SYMBOL:
                continue
            if not (its := _find(symbol, known, whole)):
                known.append(symbol)
            elif _plain(its) == _plain(symbol) and len(symbol) > len(its):             # the yearly statement loses the spaces
                known[known.index(its)] = symbol

    def named(x):
        if not ours(x.symbol):
            return x
        if x.symbol != SYMBOL:
            return replace(x, symbol=_find(x.symbol, known))
        there = [y for y in documents if y.symbol != SYMBOL and y.acquired == x.acquired]          # typed in without the plan, but a report shows that day
        if len({y.symbol for y in there}) > 1:
            there = [y for y in there if abs(x.cost / x.quantity - y.cost / y.quantity) <= y.cost / y.quantity / 100]
        names = sorted({_find(y.symbol, known) for y in there})
        if len(names) > 1:
            raise ValueError(f"{x.source}: the {x.quantity:f} units of {x.acquired} can be from {' or '.join(names)}. Write that name instead of {SYMBOL}")
        return replace(x, symbol=names[0]) if names else x

    entered = [(name, *([named(x) for x in rows] for rows in found)) for name, *found in entered]
    listed = listed and (*listed[:2], [named(x) for x in listed[2]])
    for p in parts:
        p.lots = [named(x) for x in p.lots]
    lots = [[x for x in rows if ours(x.symbol)] for rows in [*(p.lots for p in parts), *typed()]]
    bought = {x.symbol for rows in lots for x in rows}
    for p in parts:
        for day, file, rows in p.plans:
            units = Counter()
            for symbol, quantity in rows:           # a plan that no purchase names can be one of those that you typed in without a name
                symbol = _find(symbol, known)
                units[SYMBOL if symbol not in bought and SYMBOL in bought else symbol] += quantity
            if day in plans and plans[day][1] != units:
                raise UnreadableStatement(f"{plans[day][0]} and {file} both list your plans on {day}, but not the same units. Keep only one. If you have two accounts, leave both out and enter the payouts")
            plans.setdefault(day, (file, units))
        p.plans = []
    parts[0].plans = [(day, file, tuple(units.items())) for day, (file, units) in sorted(plans.items())]
    owned = {day: units for day, (_, units) in plans.items()}
    if listed and lots[-1]:
        in_list = Counter()
        for x in lots[-1]:
            in_list[x.symbol] += x.quantity
        owned.setdefault(date(listed[0] - 1, 12, 31), in_list)
    for p in parts:
        for rows in (p.earlier, p.trades):
            rows[:] = [replace(t, symbol=_paid_from(t, lots, known, owned, listed)) if t.bought_back else t for t in rows]
    in_list = {x.symbol for x in lots[-1]} if listed else set()
    if in_list and SYMBOL not in in_list and (days := {t.traded for p in parts for t in [*p.earlier, *p.trades] if t.bought_back and t.symbol == SYMBOL and t.traded.year < listed[0]}):
        parts[0].questions.append(Question("earlier years", f"{listed[1]} says what was left when {listed[0]} began, so the draft doesn't take off the units paid out on {', '.join(map(str, sorted(days)))} again. "
                                           "If the return it comes from was made without that payout, make that return again with it, or this one lists too many units. If it was made with it, you can delete that payout here.", listed[1]))
    return entered, listed


def before(parts, entered, listed, year):
    """The payouts of earlier years: those that the draft takes off because no saved list did, if a purchase of the plan is on file. And [(payout, what can go if all is right)] for those whose gain
    can be missing in the return of their own year. history.merge asks about a plan that the list has."""
    bought = {x.symbol for p in parts for x in p.lots} | {x.symbol for _, *found in entered for rows in found for x in rows}
    paid = [t for p in parts for t in [*p.earlier, *p.trades] if t.bought_back and t.traded.year < year]
    reported = {(t.symbol, t.traded, t.quantity) for p in parts for t in p.trades if t.bought_back}
    in_list, over = {x.symbol for x in listed[2] if ours(x.symbol)} if listed else set(), lambda t: bool(listed) and t.traded.year < listed[0]
    return ([t for t in paid if t.symbol in bought and not over(t)],
            [(t, "" if not over(t) else "If so, you can leave out that payout here, together with the older reports and purchases of these units." if t.symbol in bought else "If so, you can delete that payout here.")
             for t in paid if not t.in_payslip and (t.symbol, t.traded, t.quantity) not in reported and not (over(t) and in_list and t.symbol in {*in_list, SYMBOL})])


def _paid_from(t, lots, known, owned, listed):
    """The plan of a payout. You only have to name it if more than one is possible, because each has its own price. lots: the purchases of each source, the saved list last. owned: {day: {plan: units}} from the yearly statements and that list."""
    if t.symbol != SYMBOL:
        return SYMBOL if t.symbol == NAMELESS else _find(t.symbol, known) or t.symbol
    in_list = bool(listed) and t.traded.year < listed[0]              # the list says what was left after it, so only the documents need it
    lots = lots[:-1] if in_list else lots

    def bought(symbol, begin, end):
        every = reduce(or_, (Counter((x.acquired, x.quantity, x.cost) for x in rows if x.symbol == symbol and begin < x.acquired <= end) for rows in lots))      # two sources can show the same purchase
        return sum((row[1] * n for row, n in every.items()), Decimal(0))

    paid, begin, end = -t.quantity, max((day for day in owned if day < t.traded), default=date.min), min((day for day in owned if day >= t.traded), default=t.traded)
    before, after = owned.get(begin, {}), owned.get(end, {})
    had = {symbol: before.get(symbol, 0) + bought(symbol, begin, t.traded) for symbol in dict.fromkeys(x.symbol for rows in lots for x in rows)}
    then = {symbol: bought(symbol, t.traded, end) for symbol in had}
    enough = [symbol for symbol, units in had.items() if units >= paid]
    fits = [symbol for symbol in enough if had[symbol] + then[symbol] - after.get(symbol, 0) >= paid]
    if len(fits) == 1 or in_list and len(enough) == 1:              # history.merge asks if the list and the documents don't fit
        return (fits or enough)[0]
    if not enough and (in_list or len(had) < 2):                    # the engine asks about units without a purchase
        return next(iter(had)) if len(had) == 1 else SYMBOL
    says, name = f"{t.source}: the {paid:f} units of {t.traded} ", f"the name of the plan to that payout{f', or {SYMBOL} for the purchases without a name' * (SYMBOL in had)}"
    on_file = lambda units: ", ".join(f"{n.normalize():f} {symbol}" for symbol, n in units.items() if n) or "none"
    if fits:
        raise ValueError(f"{says}can be from {' or '.join(fits)}. Each plan has its own price. Add {name}")
    if enough:
        raise ValueError(f"{says}don't fit the yearly statement or the saved list after that day: no plan lost so many. Units before: {on_file(had)}. {f'Bought after it: {on_file(then)}. ' * any(then.values())}Listed on {end}: {on_file(after)}. Correct the payout, or add {name}")
    raise ValueError(f"{says}are more than one plan had. If they are from several plans, enter a payout for each, and add {name}. On file by then: {on_file(had)}")


def complete(parts):
    """A payout that was taxed with the salary can be entered without its amount. If another profile has the amount, it's the same payout."""
    known = {(t.symbol, t.traded, t.quantity): t for p in parts for t in [*p.earlier, *p.trades] if t.bought_back and t.amount}
    for rows in (rows for p in parts for rows in (p.earlier, p.trades)):
        rows[:] = [replace(t, amount=known[k].amount, currency=known[k].currency) if t.bought_back and not t.amount and (k := (t.symbol, t.traded, t.quantity)) in known else t for t in rows]


def differing(parts, start):
    """A payout that two profiles show the same way counts once. If no profile has all payouts of a year, the draft counts every different one, so it asks. A saved list that starts in the year `start` leaves out what came before."""
    paid = [[t for t in [*p.earlier, *p.trades] if t.bought_back and t.traded.year >= start] for p in parts]
    for year in sorted({t.traded.year for found in paid for t in found}):
        found = [(rows[0].source, Counter((t.traded, -t.quantity, t.amount, t.currency, t.symbol) for t in rows)) for p in paid if (rows := [t for t in p if t.traded.year == year])]
        every = reduce(or_, (rows for _, rows in found))
        if all(every - rows for _, rows in found):
            says = dict.fromkeys(f"{source}: " + ", ".join(f"{units:f} units{f' of {symbol}' * (symbol != SYMBOL)}{f' for {amount:f} {currency}' if amount else ''} on {day}" for day, units, amount, currency, symbol in sorted(rows.elements())) for source, rows in found)
            yield Question("entered twice", f"The payouts of {year} are not the same in all profiles. {'. '.join(says)}. The draft counts every one that differs. If two of them are the same payout, correct the wrong one.", "Amundi payouts")


def _listed(rows):
    """10 of 2021-06-15 and 12 of 2022-06-14"""
    days = {}
    for day, units in sorted(rows):
        days[day] = days.get(day, 0) + units
    parts = [f"{units.normalize():f} of {day}" for day, units in days.items()]
    return " and ".join(filter(None, [", ".join(parts[:-1]), parts[-1]]))


def _left(records, day):
    """{plan: units left on that day}, from every purchase and every payout on file."""
    events, left = [], {}
    events += [(x.acquired, 0, x.quantity, x.symbol) for x in records.lots if ours(x.symbol) and x.since <= day]
    events += [(t.traded, 1, t.quantity, t.symbol) for t in [*records.earlier, *records.trades] if t.bought_back and t.traded <= day]
    for *_, units, symbol in sorted(events):
        left[symbol] = max(left.get(symbol, Decimal(0)) + units, Decimal(0))            # the engine asks about units that were paid out without a subscription on file
    return left


def gone(merge, plans):
    """The units that a yearly statement no longer lists, and no payout explains. merge: puts all years together with these payouts, as far as that day needs them."""
    paid = []
    for day, file, rows in plans:
        shown = dict(rows)
        left = _left(merge(paid, day), day)
        if all(units <= left.get(symbol, 0) for symbol, units in rows):                 # or else a plan can have another name in the statement, see finish
            paid = paid + [Trade("", symbol, "stock", day, day, "", shown.get(symbol, 0) - units, Decimal(0), "EUR", file, bought_back=True, in_payslip=True, unseen=True)
                           for symbol, units in left.items() if units > shown.get(symbol, 0)]
    return paid


def finish(records, year, went=(), begun=False, older=((), ())):
    """The plan's units owned at the end of the year: those that the yearly statement lists, or else every subscription on file, typed ones included, less every payout.
    went: what gone() found. begun: if it's known what the year began with. older: what before() found."""
    end = date(year, 12, 31)
    lots = [x for x in records.lots if ours(x.symbol) and x.since <= end]          # the engine asks about a later one
    seen = {}
    for x in lots:
        file, _, ref = x.source.rpartition(", ")
        if ref.startswith("O-") and seen.setdefault(ref, file) != file:
            raise UnreadableStatement(f"Amundi transaction {ref} is in both {seen[ref]} and {file}. Keep one of them in the profile")
    paid, left = [t for t in [*records.earlier, *records.trades] if t.bought_back], _left(records, end)
    for unsure, then in sorted({(t.in_payslip is None, then) for t, then in older[1]}):
        missed = [t for t, x in older[1] if (t.in_payslip is None, x) == (unsure, then)]
        records.questions.append(Question("amundi", f"The gain from the units paid out on {', '.join(sorted({str(t.traded) for t in missed}))} isn't in this draft. It belongs in the return of the year in which they were paid out. "
                                          f"Check that it was there{', or that your employer taxed it with your salary' * unsure}. {then}".rstrip(), missed[0].source))
    records.names |= {symbol: _name(symbol) for symbol in [*left, *(t.symbol for t in paid)]}
    statements = {day.year: (file, dict(rows)) for day, file, rows in records.plans}
    file, shown = statements.get(year, ("Amundi subscriptions", left))
    more, less = ({symbol: a[symbol] - b.get(symbol, 0) for symbol in a if a[symbol] > b.get(symbol, 0)} for a, b in ((shown, left), (left, shown)))
    unclear = more and less
    for symbol, units in (left if unclear else shown).items():
        if units:
            records.holdings.append(Holding(symbol, "", _name(symbol) + ", French fund" * (year in statements), units, "EUR", file, True, "FR"))
    if unclear:
        says = lambda units: " and ".join(f"{n.normalize():f} {symbol}" for symbol, n in units.items())
        records.questions.append(Question("holding", f"{file} lists {says(more)} that no purchase on file explains. And it doesn't list {says(less)} that you have on file. If these are the same units, the names of the plans differ: "
                                          "type in the purchase with the name from the statement. If they aren't, a purchase is missing, and other units were paid out. Then add the purchase, and enter the payout. "
                                          + "Also check the plan and the units of the payouts that you entered. " * any(not t.unseen for t in paid) +
                                          "Until then the list of shares has every purchase on file.", file))
    several = any(t.symbol == SYMBOL for t in paid) and len({x.acquired for x in lots if x.symbol == SYMBOL}) > 1
    mixed = f"What you typed in as {SYMBOL} doesn't say from which plan it is, so the draft takes all of it as one plan and the oldest units as paid out first. Write the name of the plan after {SYMBOL}. " * several
    symbols, no_name = {x.symbol for x in lots}, any(t.symbol == SYMBOL for t in went)
    alone = (f"What you typed in as {SYMBOL} counts as a plan of its own{', and the yearly statement no longer lists its units' * no_name}. If it is from one of the others, write the name of that plan after {SYMBOL}. "
             * bool((SYMBOL in symbols or no_name) and symbols - {SYMBOL}))
    known = {day for day, *_ in records.plans} | {x.owned for x in lots if x.owned}

    def day_counts(t):
        """If it matters when these units went: units were bought in the same time, so the day changes the average price. For this year's always, because the list for next year takes that price over. For older ones if others were paid out this year."""
        days = {x.acquired for x in lots if x.symbol == t.symbol}
        taxed = end if t.traded == end else max((p.traded for p in paid if p.symbol == t.symbol and p.traded.year == year and not p.unseen and not p.in_payslip), default=date.min)
        return any(max([min(days), *(day for day in known if day < t.traded)]) < day <= min(t.traded, taxed) for day in days)

    for t in paid:
        if t.unseen and t.traded.year < year and day_counts(t):
            records.questions.append(Question("payout day", f"{-t.quantity.normalize():f} units of {t.symbol} were gone by {t.traded}. Were they paid out on that day? The draft assumes so, and another day changes what the units paid out in {year} cost.", t.source,
                                              "You also bought units of this plan in the same time, so the average price depends on the day.",
                                              (("Yes", ""), ("No", "Enter that payout under payouts in profile.toml, with its day, and say if it was taxed with your salary. Until then the draft takes the wrong day."))))
    if year in statements:
        less = {t.symbol: -t.quantity for t in paid if t.unseen and t.traded == end}
        if year - 1 in statements:                  # units that were gone by then have nothing to do with this year
            had = Counter(statements[year - 1][1])
            for x in lots:
                had[x.symbol] += x.quantity if x.acquired.year == year else 0
            less = {symbol: min(units, had[symbol] - shown.get(symbol, 0)) for symbol, units in less.items() if had[symbol] > shown.get(symbol, 0)}
        if less:
            records.questions.append(_asks(file, less, shown, year, begun or year - 1 in statements, [t.symbol for t in paid if t.symbol in less and t.unseen and t.traded == end and day_counts(t)]))
        if says := mixed + alone * no_name:
            records.questions.append(Question("amundi", says.strip(), file))
        return
    if not lots:
        return
    total, left = sum((x.quantity for x in lots), Decimal(0)), sum(left.values(), Decimal(0))
    owned = max((x.owned for x in lots if x.owned), default=None)
    says = (f"The list of what you owned on {owned} and the subscriptions after it" if owned else "The subscriptions") + f" add up to {total.normalize():f} Amundi units: {_listed((x.acquired, round(x.quantity, 4)) for x in lots)}. "
    if owned:
        says += "Payouts before that can be spread over all subscriptions, so compare only the total. "
    whole = {t.symbol for t in [*older[0], *went]} - symbols
    if named := sorted(whole - {SYMBOL}):
        says += f"All units of {' and '.join(named)} were gone before {year}, so they aren't in this sum. "
    if SYMBOL in whole:
        says += f"All units that you typed in as {SYMBOL} were gone before {year}, so they aren't in this sum. "
    if paid:
        says += f"Paid out: {_listed((str(t.traded) + ' or before' * t.unseen, -t.quantity) for t in paid)}. That leaves {f'{left.normalize():f}' if left else 'none'}. "
    records.questions.append(Question("amundi", says + mixed + alone + "Confirm on the Amundi site that this is what you owned on 31 December, or add the yearly account statement once it's there. If more units were paid out, enter each payout under payouts in profile.toml: "
                                      "the day, the units, the amount and if it was taxed with your salary." + " The draft takes them as units of a French fund." * bool(left), "Amundi subscriptions"))


def _asks(file, less, shown, year, begun, counts):
    """What to ask about the units that this year's statement no longer lists. less: {plan: units}. counts: the plans where the day they went changes the average price of the others."""
    more = f"{file} no longer lists them, so the draft takes them off the list of shares. Units go when they are paid out. Your payslips of that time show if the gain was taxed there, or ask the employer."
    if any(shown.get(symbol) for symbol in less):
        more += " If the fund only changed the number of units, nothing was paid out, and what you paid for the rest stays the same. Then correct the list of shares by hand."
    enter = "enter the payout under payouts in profile.toml: the day, the units"
    taxed = f"It isn't taxed again here. But you also bought units of {' and '.join(counts)} in the same time, so with the average price the day changes what the others cost, also in later years. So {enter}, and that it was taxed with your salary." * bool(counts)
    return Question("units gone", f"{' and '.join(f'{units.normalize():f} units of {symbol}' for symbol, units in less.items())} are gone. Did your employer tax the gain with your salary? If not, the tax on it is missing here.", file, more,
                    (("Yes", taxed), ("No", f"{'E' if begun else f'If it was in {year}, e'}{enter[1:]} and the amount. Until then the tax on it is missing.")))
