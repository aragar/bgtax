"""What was already owned when the year began, from statements and folders of earlier years.

Only purchases, sales and splits of shares come from an earlier year. Its income and its sales never enter this year's return.
"""
import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from . import copies
from .model import Lot, Question, Records, Split, Trade
from .rates import MissingRate

ZERO = Decimal(0)
TOPIC = "earlier years"
LIST = re.compile(r"Покупки за (\d{4})\.csv")       # the file that the app saves with every return: what the next year starts with


class Securities:
    """Which symbols and ISINs are one security. The ticker can change while the ISIN stays, and the other way round."""

    def __init__(self, records):
        seen = defaultdict(dict)                    # symbol -> ISIN -> first and last day
        rows = [(x.symbol, x.isin, x.traded) for x in [*records.earlier, *records.trades]]
        rows += [(d.symbol, d.isin, d.paid) for d in records.dividends] + [(symbol, isin, s.day) for s in records.splits for isin, symbol in (s.old, s.new)]
        rows += [(h.symbol, h.isin, date.max) for h in records.holdings]
        shown = {(symbol, isin) for symbol, isin, _ in rows}
        # An old purchase can be listed under today's ISIN, so its date says nothing if a statement shows that ISIN.
        rows += [(*k, day) for k, day in {(x.symbol, x.isin): x.acquired for x in sorted(records.lots, key=lambda x: x.acquired)}.items() if k not in shown]
        last = {}
        for symbol, isin, day in rows:
            if isin:
                first, end = seen[symbol].get(isin, (day, day))
                seen[symbol][isin] = min(first, day), max(end, day)
                last[isin] = max(last.get(isin, day), day)
        self.root = {isin: isin for isin in last}
        for found in seen.values():
            # A ticker that goes on under a new ISIN is the same security. Two ISINs at the same time are two securities.
            order = sorted(found, key=lambda isin: found[isin])
            for one, two in zip(order, order[1:]):
                if found[one][1] <= found[two][0]:
                    a, b = sorted((self._find(one), self._find(two)), key=lambda isin: (last[isin], isin))
                    self.root[a] = b
        self.isin = {symbol: max(found, key=lambda isin: (found[isin][1], found[isin][0], isin)) for symbol, found in seen.items()}
        self.symbol = {}                            # security -> its latest symbol
        for symbol, isin, day in sorted(rows, key=lambda r: r[2]):
            self.symbol[self.of(symbol, isin)] = symbol

    def _find(self, isin):
        while self.root[isin] != isin:
            isin = self.root[isin]
        return isin

    def of(self, symbol, isin=""):
        isin = isin or self.isin.get(symbol)
        return self._find(isin) if isin in self.root else isin or symbol

    def __call__(self, x):
        return self.of(x.symbol, x.isin)


def same(a, b):
    """The same number of shares. A split can leave a trace of rounding."""
    return abs(a - b) < Decimal("0.000001")


def _file(source):
    """The document of a purchase. Amundi adds its transaction number."""
    return re.sub(r", O-\S+$", "", source)


def _once(parts, row, day, questions, accounts=None):
    """Purchases and sales that two documents show count once. `parts` are the rows of one document each, `accounts` the number of its account, if it's known."""
    accounts = accounts or [""] * len(parts)
    order = sorted(range(len(parts)), key=lambda n: not accounts[n])            # one without a number can be a copy of any other
    parts, accounts, out = [parts[n] for n in order], [accounts[n] for n in order], []
    for n, rows in enumerate(parts):
        new, before = Counter(map(row, rows)), Counter()
        for m, other in enumerate(parts[:n]):
            if copies.apart(accounts[m], accounts[n]):
                continue
            before |= Counter(map(row, other))
            if not Counter(map(row, other)) & new:
                continue
            first, last = max(min(map(day, x)) for x in (rows, other)), min(max(map(day, x)) for x in (rows, other))
            inside = lambda x: Counter(row(r) for r in x if first <= day(r) <= last)
            if inside(rows) != inside(other):
                questions.append(Question(TOPIC, f"{_file(other[0].source)} and {_file(rows[0].source)} show some of the same purchases and sales, but not all of them. "
                                          "The same ones count once. Check that both documents are complete."))
        for r in rows:
            if before[row(r)] > 0:
                before[row(r)] -= 1
            else:
                out.append(r)
    return out


def _open(trades, lots, splits, key, end, over=None):
    """For each security: how many shares these documents leave at `end`, and the trades, lots and splits since it was last sold out.

    `over` gets each sale of more than was bought: security -> [the sale, with only the missing part as its quantity]. An older purchase is missing there.
    """
    first = lambda t: t.quantity > 0 and t.role in ("", "open")
    events = [((x.acquired, 0, 0), key(x), x) for x in lots if x.acquired < end]
    events += [((t.traded, 1, not first(t), t.seq), key(t), t) for t in trades if t.traded < end]
    events += [((s.day, 2), key.of(s.new[1], s.new[0]), s) for s in splits if s.day < end]
    state = defaultdict(lambda: dict(held=ZERO, short=defaultdict(lambda: ZERO), rows=[]))
    for _, security, x in sorted(events, key=lambda e: e[0]):
        s = state[security]
        if isinstance(x, Split):
            old = key.of(x.old[1], x.old[0])
            if old != security and (was := state.pop(old, None)):
                s["held"], s["rows"] = s["held"] + was["held"], was["rows"] + s["rows"]
                for platform, q in was["short"].items():
                    s["short"][platform] += q
            ratio, whole = x.new_for / x.old_for, x.before * x.new_for / x.old_for
            if not same(s["held"], whole):      # purchases entered by hand can already be in new shares
                s["held"] *= ratio
            if same(s["held"], whole):
                s["held"] = x.after
            for platform in s["short"]:
                s["short"][platform] *= ratio
        elif isinstance(x, Lot):
            s["held"] += x.quantity
        elif x.quantity > 0:
            closed = min(x.quantity, s["short"][x.platform]) if x.role in ("close", "both") else ZERO
            s["short"][x.platform] -= closed
            s["held"] += x.quantity - closed if x.role != "close" else ZERO
        elif x.role == "open":
            s["short"][x.platform] -= x.quantity
        else:
            left = -x.quantity - s["held"]
            s["held"] = max(-left, ZERO)
            if left > 0 and x.role == "both":
                s["short"][x.platform] += left
            elif left > 0 and over is not None:
                over[security].append(replace(x, quantity=-left))
        s["rows"].append(x)
        if same(s["held"], ZERO) and all(same(q, ZERO) for q in s["short"].values()):
            state[security] = dict(held=ZERO, short=defaultdict(lambda: ZERO), rows=[])         # sold out: what came before no longer matters
    return {security: (s["held"], s["rows"]) for security, s in state.items()}


def _days(x):
    """The days that a purchase can be listed under. The person decides if a trade counts on its own day or when it is settled."""
    return {x.acquired} if isinstance(x, Lot) else {x.traded, x.settled}


def _bought(rows):
    return [x for x in rows if isinstance(x, Lot) or isinstance(x, Trade) and x.quantity > 0 and x.role != "close"]


def _paid(x):
    return x.cost if isinstance(x, Lot) else -x.amount


def _left(engine, key, lots, trades, splits, dividends):
    """What the app would have saved after these documents: security -> [purchase, its day in the list, shares left, their price, what they can still deduct or None without an
    exchange rate]. And the short positions that are still open: security -> sales, each with the shares still to buy back."""
    of, found, short = [*lots, *trades], defaultdict(list), defaultdict(list)
    ids = lambda security: dict(symbol=security, isin=security if security in key.root else "")
    tagged = [replace(x, source=str(n), **ids(key(x))) for n, x in enumerate(of)]
    pairs = lambda s: ((ids(k := key.of(symbol, isin))["isin"], k) for isin, symbol in (s.old, s.new))
    rows, sold = engine.left(Records(lots=tagged[:len(lots)], earlier=tagged[len(lots):], splits=[replace(s, **dict(zip(("old", "new"), pairs(s)))) for s in splits],
                                     dividends=[replace(d, **ids(key(d))) for d in dividends]))
    for r in rows:
        found[r["isin"] or r["symbol"]].append((of[int(r["source"])], r["acquired"], r["quantity"], r["cost"], r["deductible"]))
    for t, quantity, security in sold:
        t = _after(of[int(t.source)], splits, key)      # under the ticker and ISIN that it had when these documents end. A newer one would look like another security.
        short[security].append(replace(t, quantity=-quantity, amount=t.amount * quantity / -t.quantity, role="open"))
    return found, short


# The file can come from a return with another choice of the day: the day in the engine's own list, the trade day, or the day when it was settled.
LISTED_ON = lambda x, day: day, lambda x, _: min(_days(x)), lambda x, _: max(_days(x))


def _same_list(left, own):
    """If the documents lead to exactly the purchases that the saved file lists of one security."""
    def by_day(rows):
        found = defaultdict(lambda: [ZERO, ZERO])
        for day, quantity, cost in rows:
            found[day] = [found[day][0] + quantity, found[day][1] + cost]
        return found
    listed = by_day(((x.acquired, x.currency), x.quantity, x.cost) for x in own)
    for day in LISTED_ON:
        found = by_day(((day(x, listed_on), x.currency), quantity, cost) for x, listed_on, quantity, cost, _ in left)
        if found.keys() == listed.keys() and all(abs(q - listed[d][0]) <= Decimal("0.001") and abs(cost - listed[d][1]) <= Decimal("0.05") for d, (q, cost) in found.items()):
            return True
    return False


def _explains(left, own, engine):
    """If the documents also lead to what the file says that these purchases can still deduct. That can only differ if the list hides purchases."""
    if not _same_list(left, own) or not engine.hides_purchases:
        return _same_list(left, own)
    try:
        saved = sum((engine.money(x.cost if x.deductible is None else x.deductible, x.deductible_currency or x.currency, x.acquired) for x in own), ZERO)
    except MissingRate:
        return False
    return None not in (deducts := [x[4] for x in left]) and abs(sum(deducts, ZERO) - saved) <= max(saved / 1000, Decimal("0.05"))


def _after(x, splits, key):
    """A purchase in the shares that it became in these splits."""
    for s in sorted(splits, key=lambda s: s.day):
        if (x.acquired if isinstance(x, Lot) else x.traded) <= s.day and key(x) == key.of(s.old[1], s.old[0]):
            x = replace(x, symbol=s.new[1], isin=s.new[0], quantity=x.quantity * s.new_for / s.old_for)
    return x


def _not_saved(typed, saved, key):
    """The purchases that you typed in which the saved file doesn't show. It can have less of a purchase, because sales took a part."""
    groups, there, out = defaultdict(list), defaultdict(list), []
    for rows, found in ((typed, groups), (saved, there)):
        for x in rows:
            found[key(x), x.acquired].append(x)
    amounts = lambda rows: (sum((x.quantity for x in rows), ZERO), sum((x.cost for x in rows), ZERO), {x.currency for x in rows})
    whole = lambda x, y: amounts([x]) == amounts([y])
    part = lambda x, y: (x.source == y.source and x.currency == y.currency and y.quantity <= x.quantity
                         and abs(x.cost / x.quantity * y.quantity - y.cost) <= max(y.cost / 100, Decimal("0.01")))
    split = lambda x, y: x.source == y.source and (x.cost, x.currency) == (y.cost, y.currency)
    for k, own in groups.items():
        if amounts(own) == amounts(there[k]):
            continue
        for fits in (whole, part, split):
            for x in list(own):
                if (y := next((y for y in there[k] if fits(x, y)), None)) is not None:
                    own.remove(x)
                    there[k].remove(y)
        out += own
    return out


def _gaps(covered, listed, year):
    """Years without statements between the first one on file and this year."""
    for name in sorted({p for p, _ in covered}):
        years = {y for p, y in covered if p == name}
        if gap := [str(y) for y in range(min(years), year) if y not in years]:
            yield f"No {name} statement of {', '.join(gap)} is on file, but there are older ones. Add {'it' if len(gap) == 1 else 'them'}, or purchases and sales of {'that year' if len(gap) == 1 else 'those years'} are missing."
    if listed and (gap := [str(y) for y in range(listed[0], year) if y not in {y for _, y in covered}]):
        yield f"{listed[1]} says what you owned when {listed[0]} began. Add the statements of {', '.join(gap)}, or purchases and sales since then are missing."


def merge(records, parts, entered, listed, year, engine):
    """Adds to `records` what the year starts with, each purchase once.

    parts: what each document of an earlier year shows. entered: (name, rows, rows to count in any case) of each file with purchases that you typed in, the oldest first.
    listed: (year, file name, purchases) of the file that the app saved with an earlier return, or None. It holds what was left when
    `year` began, so documents from before that year add nothing to its securities.
    engine: works out what the app would have saved from the documents, with your choices.
    """
    questions, new_year = [], date(year, 1, 1)
    typed = [x for _, rows, separate in entered for x in [*rows, *separate]]
    saved = [replace(x, acquired=date(listed[0], 1, 1) - timedelta(1)) for x in listed[2]] if listed else []        # its ISINs are those of that day
    key = Securities(Records(earlier=[*records.earlier, *(t for p in parts for t in [*p.earlier, *p.trades])], trades=records.trades,
                             holdings=[*records.holdings], dividends=[d for p in [records, *parts] for d in p.dividends],
                             lots=[*records.lots, *(x for p in parts for x in p.lots), *typed, *saved],
                             splits=[s for p in [records, *parts] for s in p.splits]))

    trades, lots = defaultdict(lambda: defaultdict(list)), defaultdict(list)       # platform -> document -> trades, and document -> purchases
    for n, p in enumerate([records, *parts]):
        for t in [*p.earlier, *(p.trades if n else [])]:
            if t.traded < new_year:
                trades[t.platform][n, t.source].append(t)
        for x in p.lots:
            lots[n, _file(x.source)].append(x)
    row = lambda t: (key(t), t.kind, t.traded, t.quantity, t.amount, t.currency)
    account = lambda n, source: [records, *parts][n].accounts.get(source, "")
    old = [t for found in trades.values() for t in _once(list(found.values()), row, lambda t: t.traded, questions, [account(*k) for k in found])]
    row = lambda x: (key(x), x.acquired, x.quantity, x.cost, x.currency, x.source[len(_file(x.source)):])
    lots = _once(list(lots.values()), row, lambda x: x.acquired, questions)
    splits = copies.split([(account(n, s.source), s) for n, p in enumerate([records, *parts]) for s in p.splits if not n or s.day < new_year])

    on_file, shows, explained = [*lots, *old, *records.trades], defaultdict(list), set()
    for x in _bought(on_file):
        shows[key(x)].append(x)
    on = lambda rows, day: [x for x in rows if day == (x.acquired if isinstance(x, Lot) else x.traded)] or [x for x in rows if day in _days(x)]
    if listed:
        start, name, rows = listed
        begin, listed_lots = date(start, 1, 1), defaultdict(list)
        for x in rows:
            listed_lots[key(x)].append(x)
        over = defaultdict(list)
        shown = _open(old, lots, splits, key, begin, over)
        # Purchases that you typed in, or that only the file shows, help to see how many shares there were at each sale.
        extra = _once([separate + [x for x in found if not on(shows[key(x)], x.acquired)] for _, found, separate in entered], lambda x: (key(x), x.acquired, x.quantity, x.cost, x.currency), lambda x: x.acquired, [])
        past, became = [s for s in splits if s.day < begin], defaultdict(list)      # security when the year of the file began -> its purchases in the documents
        for x in _bought([*lots, *old]):
            became[key(_after(x, past, key))].append(x)
        typed_days = {(key(_after(x, past, key)), x.acquired) for x in extra}
        only_there = [replace(x, deductible=None) for x in rows if (key(x), x.acquired) not in typed_days and not on(became[key(x)], x.acquired)]
        everything = _open(old, [*lots, *extra, *only_there], splits, key, begin)
        over = {key(_after(t, past, key)) for found in over.values() for t in found}
        (alone, _), (together, short) = (_left(engine, key, [x for x in [*lots, *more] if x.acquired < begin], [t for t in old if t.traded < begin], past,
                                 [d for p in parts for d in p.dividends if d.paid < begin]) for more in ([], [*extra, *only_there]))
        explained = {security for security in {*listed_lots, *shown, *together, *(key(_after(x, past, key)) for x in extra)} if _explains(together[security], listed_lots.get(security, []), engine)}
        for security, own in listed_lots.items():
            if security in explained or _explains(alone[security], own, engine):
                continue
            days, symbol, total = {x.acquired for x in own}, own[-1].symbol, sum((x.quantity for x in own), ZERO)
            in_documents = lambda rows: [x for x in rows if not any(x is y for y in [*extra, *only_there])]
            unknown = [x for x in in_documents([x for x, *_ in together[security]]) if not _days(x) & days]
            used_up = [x for x in in_documents(_bought(everything.get(security, (ZERO, []))[1])) if not _days(x) & days] if engine.hides_purchases else []
            asked = len(questions)
            if unknown:
                x = min(unknown, key=lambda x: min(_days(x)))
                questions.append(Question(TOPIC, f"{_file(x.source)} shows a purchase of {symbol} on {min(_days(x))} that is not in {name}. The draft uses {name} and leaves that purchase out. "
                                          f"If you still had some of these shares when {start} began, add them to {name}.", name))
            elif security not in over and not _same_list(together[security], own) and days <= {d for x in became[security] for d in _days(x)}:
                held, dearer = sum((x[2] for x in alone[security]), ZERO), False
                listed_on = next((f for f in LISTED_ON if days <= {f(*x[:2]) for x in alone[security]}), lambda x, day: day if day in days else min(_days(x) & days, default=None))
                for day in sorted(days):
                    here, there = [x for x in own if x.acquired == day], [x for x in alone[security] if day == listed_on(*x[:2])]
                    (q, paid), (left, cost) = ((sum(x[0] for x in found), sum(x[1] for x in found)) for found in ([(x.quantity, x.cost) for x in here], [x[2:4] for x in there]))
                    near = left and any(abs(x - paid) <= max(paid / 100, Decimal("0.05")) for x in (cost / left * q, cost))     # a split that no document shows leaves the whole price as it was
                    if left and not (near and {x.currency for x in here} == {x[0].currency for x in there}):
                        dearer = True
                        questions.append(Question(TOPIC, f"{name} says that you paid {paid.normalize():f} {here[0].currency} for {q.normalize():f} {symbol} bought on {day}, but by the older documents it was "
                                                  f"{round(cost / left * q, 2).normalize():f} {there[0][0].currency}. The draft uses {name}. Check which one is right.", name))
                if abs(held - total) > Decimal("0.0001"):
                    sold = -sum((t.quantity for t in old if t.quantity < 0 and t.traded < begin and key(t) == security), ZERO)
                    questions.append(Question(TOPIC, f"{name} has {total.normalize():f} {symbol}, but the older documents leave {held.normalize():f}. The draft uses {name}. "
                                              "Check if a purchase, a sale or an older statement is missing."
                                              + (" If you deleted lines with older purchases from your own file, that can explain it." if engine.oldest_first and 0 < total - held <= sold and not dearer else ""), name))
            if used_up and asked == len(questions):
                x = min(used_up, key=lambda x: min(_days(x)))
                questions.append(Question(TOPIC, f"{_file(x.source)} shows a purchase of {symbol} on {min(_days(x))} that {name} doesn't list, because later sales used it up. It still counts for the "
                                          f"average price. {name} already has that if the return it comes from was made with this document. If not, make that return again with it, or the tax can be wrong.", name))
        for security, (held, events) in shown.items():
            if security not in listed_lots and security not in explained and held > 0 and not same(held, ZERO):
                questions.append(Question(TOPIC, f"{name} doesn't have {key.symbol[security]}, but the older documents leave {round(held, 6).normalize():f} of them. "
                                          + (f"They also show more sold than bought, so the draft uses {name} and leaves them out. If you still owned them when {start} began, add them to {name}."
                                             if security in over else f"The draft counts them. If you had sold them all before {start}, a sale or an older statement is missing."), name))
        others = {id(x) for security, (_, events) in shown.items() if not (security in listed_lots or security in over or security in explained) for x in events}      # what became a listed security in a split is not among them
        # The file says nothing about shares that you sold short and still have to buy back.
        old = [*(t for security, sales in short.items() if security in listed_lots or security in over or security in explained for t in sales), *(t for t in old if t.traded >= begin or id(t) in others)]
        lots = [x for x in lots if x.acquired >= begin or id(x) in others]
        splits = [s for s in splits if s.day >= begin or id(s) in others]
        lots += rows

    # A purchase that you entered and a document shows as well counts once. The document decides.
    known = defaultdict(list)
    for x in _bought([*lots, *old, *records.trades]):
        known[key(x)].append(x)
    apart, row = Counter(), lambda x: (key(x), x.acquired, x.quantity, x.cost, x.currency)
    for file, rows, separate in entered:
        if listed:                          # the saved file is complete for the time before
            lines = [(_after(x, past, key), x) for x in [*rows, *separate] if x.acquired < begin]
            lacks = _not_saved([now for now, _ in lines if key(now) not in explained], listed[2], key)
            if lacks := [x for now, x in lines if any(now is y for y in lacks)]:
                questions.append(Question(TOPIC, f"{listed[1]} says what was left of all your purchases when {listed[0]} began, so the draft doesn't count these lines of {file}: "
                                          f"{', '.join(f'{x.symbol} of {x.acquired}' for x in lacks)}. If they are in an earlier return, delete them from your file. "
                                          f"If one is new, add what was left of it to {listed[1]}.", file))
            rows, separate = ([x for x in found if x.acquired >= begin] for found in (rows, separate))
        groups, new, seen = defaultdict(list), [], apart.copy()
        for x in separate:                  # a copy of the file can be in another folder as well
            if seen[row(x)] > 0:
                seen[row(x)] -= 1
            else:
                new.append(x)
        apart |= Counter(map(row, separate))
        for x in rows:
            groups[key(x), x.acquired].append(x)
        for (security, day), own in groups.items():
            there = on(known[security], day) or on(shows[security], day)
            if not there:
                new += own
                continue
            quantity, cost, shown, paid = (sum(map(f, x), ZERO) for x in (own, there) for f in (lambda x: x.quantity, _paid))
            fits = {x.currency for x in own} == {x.currency for x in there} and abs(cost / quantity - paid / shown) <= paid / shown / 100
            if not fits or quantity != shown:
                say = lambda q, c, x: f"{q.normalize():f} for {c.normalize():f} {x[0].currency}"
                questions.append(Question(TOPIC, f"{own[0].symbol} bought on {day}: you entered {say(quantity, cost, own)}, but {_file(there[0].source)} shows {say(shown, paid, there)}. "
                                          "The draft uses the document and leaves out your line. If yours is another purchase, add a column named separate with yes in that line.", own[0].source))
        for x in new:
            if not any(x is y for y in separate):       # those count next to everything else
                known[key(x)].append(x)
        lots += new

    over = defaultdict(list)
    needed = _open(old, lots, splits, key, new_year, over)
    records.oversold += [t for found in over.values() for t in found if not listed or t.traded >= begin]
    keep = {id(x) for _, rows in needed.values() for x in rows}
    records.earlier = [t for t in old if id(t) in keep]
    records.lots = [x for x in lots if x.acquired >= new_year or id(x) in keep]
    records.splits = [s for s in splits if s.day >= new_year or id(s) in keep]
    owned = {isin for isin in key.root if needed.get(key.of("", isin), (0, []))[1]}
    for p in parts:
        for q in p.questions:
            isins = set(re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", q.text))
            if q.topic == "picture" or q.topic == "corporate action" and (not isins or isins & owned):
                questions.append(q)
        for d in p.dividends:
            if d.liquidating and needed.get(key(d), (0, []))[1]:
                questions.append(Question(TOPIC, f"{d.payer} paid {d.gross} {d.currency} on {d.paid}, and that can be a liquidation share. If you set the purchase price against it in that "
                                          "year's return, sales can't deduct that part again. The draft doesn't know about it.", d.source))
        records.covered += p.covered
    records.questions += questions + [Question(TOPIC, text) for text in _gaps(records.covered, listed, year)]
    return records
