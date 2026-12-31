"""The list of shares in the return that you filed last year (Appendix 8, part I).

Its lines give the country, the number, a day and the price, but not which share it is. People also add several purchases or several shares
into one line, and give it any day. So the app suggests a share by the country and the number, and uses a line only after you confirm it.
"""
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import cache
from itertools import combinations

from . import history
from .engine import COUNTRY
from .model import Filed, Lot, Question, Records, Split, Trade
from .rates import MissingRate
from .readers import amundi
from .readers.pdf import UnreadableStatement

TYPE, TOPIC, NONE = "return", "filed return", "none"
FIRST = r"Част [IІ] ?[-–] ?Информация за притежаваните към 31 декември"
ROW = re.compile(r"(Акции|Дялове) (\d+) (\D+?) (\d+(?:\.\d+)?) (\d\d)\.(\d\d)\.(\d{4}) (\d+(?:\.\d+)?) (\d+(?:\.\d+)?)")
MANY = 14            # with more lines or shares from one country, the app doesn't try which of them add up to another number
WAYS = 500           # nor if so many sums fit that they say nothing
STEPS = 20000        # and it doesn't look longer than this for the ways that explain all lines
ZERO = Decimal(0)


def read(text, year, source):
    """Its lines, as `Records.filed`. The layout is the one of the PDF from NAP's site."""
    if not (printed := re.search(r"Данъчна година >> (\d) (\d) (\d) (\d)\b", text)):
        raise UnreadableStatement(f"{source} doesn't say which year the return is for")
    if (its := int("".join(printed.groups()))) != year:
        raise UnreadableStatement(f"{source} is the return for {its}, not for {year}")
    if not (found := re.search(rf"{FIRST}(.*?)Част [IІ]{{2}} ?[-–]", text, re.S)):
        raise UnreadableStatement(f"{source} has no list of shares (Приложение № 8, част I)")
    if "В лева" not in found[1]:
        raise UnreadableStatement(f"{source}: the list of shares doesn't give the prices in leva")
    lines, numbers = [], defaultdict(list)
    for row in map(str.strip, found[1].splitlines()):
        if not re.match(r"Акции|Дялове", row) and not re.search(r"\d\d\.\d\d\.\d{4}", row) or re.fullmatch(r"(?:Акции|Дялове)(?: \d+)?[ -]*", row):
            continue
        if not (m := ROW.fullmatch(row)):
            raise UnreadableStatement(f"{source}: the app can't read this line of the list of shares: {row}")
        kind, number, country, quantity, day, month, its, paid, leva = m.groups()
        try:
            acquired = date(int(its), int(month), int(day))
        except ValueError:
            acquired = date.max
        if acquired > date(year, 12, 31) or not Decimal(quantity):
            raise UnreadableStatement(f"{source}: the number or the day of purchase can't be right in this line of the list of shares: {row}")
        numbers[kind].append(int(number))
        lines.append(Filed(f"{kind} {number}", country, Decimal(quantity), acquired, Decimal(paid), Decimal(leva), source))
    if not lines:
        raise UnreadableStatement(f"{source} lists no shares")
    if gap := next((kind for kind, its in numbers.items() if its != [*range(1, len(its) + 1)]), None):
        raise UnreadableStatement(f"{source}: a line is missing in the list of shares, because the numbers after {gap} have a gap")
    return Records(filed=lines)


@dataclass
class Match:
    """What a line can be. fits: the securities that it can stand for. sure: if it can only be the first of them. mates: the other lines that it needs for that.
    together: securities that have its number only in sum. ways: all that fits, if it isn't sure. rivals: the lines that can be the same share instead. tried: if the app tried all sums."""
    fits: list = field(default_factory=list)
    sure: bool = False
    mates: tuple = ()
    together: tuple = ()
    ways: list = field(default_factory=list)
    rivals: tuple = ()
    tried: bool = True


def owned(records, year):
    """{security: how many you had when the year began}, worked back from what the statements list at its end. None if no statement says it."""
    key, begin, now, where = records.key, date(year, 1, 1), defaultdict(lambda: ZERO), defaultdict(set)
    for h in records.holdings:
        now[key(h)] += h.quantity
    listed, day = {*now}, lambda x: x.day if isinstance(x, Split) else x.traded if isinstance(x, Trade) else x.since
    events = [*(t for t in records.trades if t.kind == "stock"), *(x for x in records.lots if x.since >= begin), *(s for s in records.splits if s.day >= begin)]
    for x in sorted(events, key=lambda x: (day(x), isinstance(x, Split)), reverse=True):           # a split comes after the trades of its day
        if isinstance(x, Split):
            old, new = key.ends(x)
            now[old] = (now.pop(new) if new in now else ZERO) * x.old_for / x.new_for + (now[old] if old != new else ZERO)
            listed |= {old} if new in listed else set()
        else:
            now[key(x)] -= x.quantity
            where[key(x)].add(getattr(x, "platform", ""))
    complete = {*records.lists_owned} | ({""} if any(d == date(year, 12, 31) for d, *_ in records.plans) else set())
    out = {k: q if k in listed or where[k] <= complete else None for k, q in now.items()}
    return out | {key.of(plan, ""): units for d, _, rows in records.plans if d == date(year - 1, 12, 31) for plan, units in rows}          # a yearly statement of the plans says it


def on_file(records, year):
    """{security: how many the documents leave when the year began}"""
    begin = date(year, 1, 1)
    left = history.open_at(records.earlier, [x for x in records.lots if x.since < begin], [s for s in records.splits if s.day < begin], records.key, begin)
    return {k: held for k, (held, *_) in left.items()}


def countries(records, lines):
    """{security: the country of its registration, as the form writes it}. How it writes most countries isn't known, so another name than these counts only if a line has it."""
    key, out, known = records.key, {}, {"AT", "BG", "CA", "CH", "DE", "ES", "FR", "GB", "ID", "IE", "IT", "JP", "LU", "MT", "NL", "PL", "QA", "SE", "US"}
    for x in [*records.trades, *records.dividends, *records.holdings]:
        code = x.isin[:2] or getattr(x, "country", "")
        if (name := COUNTRY.get(code)) and (code in known or any(line.country == name for line in lines)):
            out[key(x)] = name
    return out


def matches(lines, had, country):
    """{line: Match}. A way is (some lines, some shares) with the same number: one line for one share, several lines for one share, or one line for several shares.
    A line is sure only if there is one way for it, no other way uses the same share, and the country of the share is known and the same."""
    shares, near = {k: q for k, q in had.items() if q and q > history.CLOSE}, lambda a, b: abs(a - b) < history.CLOSE
    ways, crowded = [], []
    for place in dict.fromkeys(x.country for x in lines):
        here, there = [x for x in lines if x.country == place], [k for k in shares if country.get(k, place) == place]
        ways += [((x,), (k,)) for x in here for k in there if near(x.quantity, shares[k])]
        added = [(some, (k,)) for some, total in _sums(here, lambda x: x.quantity) for k in there if near(total, shares[k])] + [((x,), some) for some, total in _sums(there, shares.get) for x in here if near(total, x.quantity)]
        if max(len(here), len(there)) > MANY or len(added) > WAYS:
            crowded.append({*here, *there})
        else:
            ways += added
    crowded = {x for own in crowded if not _explain([w for w in ways if _uses(w) <= own], own) for x in own}               # something that wasn't tried can fit there as well
    ways = [w for some, own in _apart(ways) for w in not own & crowded and _explain(some, own) or some]
    taken, out = {k for _, those in ways for k in those}, {}
    for x in lines:
        its = [w for w in ways if x in w[0]]
        if not its:                     # some people write another country, such as the one of the shares in a fund
            its = [((x,), (k,)) for k, q in shares.items() if k not in taken and near(q, x.quantity)]
            out[x] = Match([k for _, (k,) in its], ways=its, tried=x not in crowded)
            continue
        own = {y for w in its for y in _uses(w)}
        others, tried = [w for w in ways if x not in w[0] and not own.isdisjoint([*w[0], *w[1]])], own.isdisjoint(crowded)
        fits, mates = [*dict.fromkeys(those[0] for _, those in its if len(those) == 1)], tuple(y for y in its[0][0] if y is not x and all(y in some for some, _ in its))
        if len(its) > 1 or others or not tried or any(k not in country for k in its[0][1]):
            rivals = {y for some, _ in [*its, *others] for y in some} - {x, *mates}
            out[x] = Match(fits, False, mates, ways=its, rivals=tuple(y for y in lines if y in rivals), tried=tried)
        else:
            out[x] = Match(fits, True, mates) if fits else Match(together=its[0][1])
    return out


def _uses(way):
    return {*way[0], *way[1]}


def _sums(items, size):
    """[(two or more of them, their sum)]"""
    return [(some, sum(map(size, some))) for n in range(2, len(items) + 1) for some in combinations(items, n)] if len(items) <= MANY else []


def _apart(ways):
    """Groups of ways that have no line and no share in common: [(ways, what they use)]"""
    groups = []
    for way in ways:
        same = [g for g in groups if g[1] & _uses(way)]
        groups = [g for g in groups if g not in same] + [([w for some, _ in same for w in some] + [way], _uses(way).union(*(own for _, own in same)))]
    return groups


def _explain(ways, own):
    """The ways that can be part of an explanation of all these lines and shares, with each used once. [] if there is none.
    If one line for each share explains all, nothing else counts."""
    bit = {x: 1 << n for n, x in enumerate(own)}
    for allowed in ([w for w in ways if len(w[0]) == len(w[1]) == 1], ways):
        masks = {sum(bit[x] for x in _uses(w)): w for w in allowed}
        by = {b: [m for m in masks if m & b] for b in bit.values()}

        @cache
        def explained(rest):
            if explained.cache_info().misses > STEPS:
                raise OverflowError
            return not rest or any(explained(rest ^ m) for m in by[rest & -rest] if m & rest == m)

        try:
            if found := [w for m, w in masks.items() if explained((1 << len(own)) - 1 ^ m)]:
                return found
        except OverflowError:
            return []
    return []


def said(lines, typed, review, key, names):
    """{line: the security that you said, or "" if the draft shouldn't use it}. typed: from the profile, by the name of the line. review: from the screen. names: {security: its ticker}"""
    if unknown := sorted({*typed} - {x.name for x in lines}):
        raise ValueError(f"filed_lines: the filed return has no line {unknown[0]}. Its lines are {', '.join(x.name for x in lines)}")
    out, of = {}, lambda says: key.of("", says)
    for x in lines:
        if x.name in typed:
            says = str(typed[x.name])
            its = {of(says)} & {*names} or {k for k, symbol in names.items() if symbol == says}
            if says.casefold() != NONE and len(its) != 1:
                raise ValueError(f"filed_lines: {says}, for {x.name}, is not {'one share only. Use its ISIN' if its else 'a share in the statements on file'}")
            out[x] = "" if says.casefold() == NONE else its.pop()
        if (says := review.get(x.id)) == NONE:
            out[x] = ""
        elif says and of(says) in names:
            out[x] = of(says)
    return out


class Return:
    """The lines of the filed return next to this year's statements. parts: what each document shows. rows: the purchases that the lines stand for. questions: what is still to ask."""

    def __init__(self, records, parts, lines, typed, review, engine, year):
        self.lines, self.year, self.key, self.rows, self.questions, self.asks = lines, year, records.key, [], [], None
        self.had, self.there, self.country = owned(records, year), on_file(records, year), countries(records, lines)
        self.names = {self.key(h): h.symbol for h in records.holdings} | self.key.symbol
        plans = [k for k, symbol in self.names.items() if amundi.ours(symbol)]
        nameless = {k for k in plans if self.names[k] == amundi.SYMBOL and len(plans) > 1}             # a payout without the name of its plan is no share of its own
        self.matches, self.said = matches(lines, {k: q for k, q in self.had.items() if k not in nameless}, self.country), said(lines, typed, review, self.key, self.names)
        source, chosen = lines[0].source, defaultdict(list)
        for x, k in self.said.items():
            if k:
                chosen[k].append(x)
        covered, instead, used, spare = {**self.there}, [], [], []
        known = {self.key.of(plan, "") for day, _, rows in records.plans if day.year == year - 1 for plan, _ in rows}
        moved, sold, gaps = self._older(parts, records.covered)
        for k, its in chosen.items():
            held, had, total = self.there.get(k, ZERO), self.had.get(k), sum((x.quantity for x in its), ZERO)
            shown = had is not None and abs(had - held) < history.CLOSE and k not in gaps
            if shown and total - had < history.CLOSE:
                spare += its                    # the documents show all of them
                continue
            older = held >= history.CLOSE or k in moved
            low = not shown and amundi.ours(self.names[k]) and k not in known and had is not None and total > had               # units of a plan can be gone without a trace, so you can have had more
            if low or had is not None and abs(had - total) < history.CLOSE or not older and (had is None or total < had):
                covered[k] = total
                used += its
                instead += [k] * older          # never both: a line can have a purchase in it that is on file too, and an older sale can be from either
                continue
            if had is None:
                why = f"There is something older about it on file too, and this year's statements don't say how many you had when {year} began"
            else:
                why = f"That makes {_plain(total)}. But by the statements you had {_plain(had)} when {year} began" + ". What is on file from before isn't complete, so all of its lines are needed" * (total < had)
            self.questions.append(Question(TOPIC, f"{self._names(its)} in {source}: you said that this is {self.name(k)}. {why}. So the draft doesn't use {'it' if len(its) == 1 else 'them'}. Check the answer, or type in the purchases.", source))
        self.rows = [self._lot(records, engine, x, self.said[x]) for x in used]
        self.instead = {*instead}               # with what they were called before
        for s in sorted((s for p in parts for s in p.splits if s.day.year < year), key=lambda s: s.day, reverse=True):
            self.instead |= {*self.key.ends(s)} if self.key.ends(s)[1] in self.instead else set()
        lacking = [k for k, q in self.had.items() if (q if q is not None else -_net(records, k)) - covered.get(k, ZERO) >= history.CLOSE]
        if lacking and (left := [x for x in lines if x not in self.said]):
            self.asks = Question(TOPIC, f"{source} lists what you owned when {year} began, but without the names of the shares. {' '.join(f'{x.name} ({_plain(x.quantity)}, {x.country}) {self.says(x)}.' for x in left)} "
                                 "Say which share each line is, on the review screen or under filed_lines in profile.toml. Until then the draft doesn't use these lines.", source)
            self.questions.append(self.asks)
        for x in spare:
            m = self.matches[x]
            if also := [k for k in lacking if k in m.fits or k in m.together or any(k in its for _, its in m.ways)]:
                self.questions.append(Question(TOPIC, f"{x.name} in {source}: you said that this is {self.name(self.said[x])}. What is on file from before {year} shows all of them, so the draft doesn't need the line. But it can also be {' or '.join(map(self.name, also))}, and purchases of that are missing. Check the answer.", source))
        if used:
            fifo, names = engine.choices["lots"] == "fifo", lambda its: " and ".join(self.names[k] for k in its)
            before = [k for k in dict.fromkeys(self.said[x] for x in used) if k in sold]
            self.questions.append(Question(TOPIC, f"The draft takes the price in leva of {self._names(used)} in {source} as what sales may still deduct. That is right if you had sold none of these shares before {year}. "
                                                  "If you had, the line can have the full price of the shares that were left, and part of it was already deducted. Then add the older statements, or type in the purchases."
                                                  + f" A sale of {names(before)} from before {year} is on file, so check that price." * bool(before)
                                                  + f" For {names(instead)} the draft counts only the lines, because what is on file from before {year} doesn't show all purchases and sales." * bool(instead)
                                                  + " With the oldest purchase first, each purchase also needs its own price. If a line adds several together, type those in instead." * fifo, source))

    def _older(self, parts, covered):
        """The securities with a sale, a split or units gone before the year, those with a sale, and those with a year that no statement covers"""
        moved, sold, gaps = set(), set(), set()
        holes = {name for name, _ in covered if any(history.gaps([x for x in covered if x[0] == name], None, self.year))}
        for p in parts:
            moved |= {k for s in p.splits if s.day.year < self.year for k in self.key.ends(s)}
            for t in (t for t in [*p.earlier, *p.trades] if t.traded.year < self.year):
                k = self.key(t)
                moved |= {k} if t.quantity < 0 else set()
                sold |= {k} if t.quantity < 0 and not t.unseen else set()
                gaps |= {k} if t.platform in holes else set()
        return moved, sold, gaps

    def cut(self, records):
        """The same documents without the time before the year, for the securities whose lines count instead of them."""
        out = records.copy()
        for name, day in (("trades", lambda x: x.traded), ("earlier", lambda x: x.traded), ("lots", lambda x: x.since), ("splits", lambda x: x.day)):
            setattr(out, name, [x for x in getattr(out, name) if day(x).year >= self.year or (self.key.ends(x)[1] if name == "splits" else self.key(x)) not in self.instead])
        return out

    def name(self, k):
        return f"{self.names[k]} ({k})" if self.key.isin(k) else k

    def _names(self, lines):
        return ", ".join(x.name for x in lines)

    def says(self, x):
        """What the app can say about a line."""
        m, name = self.matches[x], lambda k: self.name(k) if [*self.names.values()].count(self.names[k]) > 1 else self.names[k]
        many = ", but there are too many lines to see if some belong together" * (not self.matches[x].tried)
        mates = f" together with {self._names(m.mates)}" * bool(m.mates)
        if m.together:
            return f"has the number of {' and '.join(map(name, m.together))} together, but only one price. Type in what you paid for each"
        if m.sure:
            return f"fits {name(m.fits[0])}{mates}"
        if not m.ways:
            return f"fits no share on file{many}"
        if m.fits and all(self.country.get(k, x.country) != x.country for k in m.fits):
            return f"has the number of {' or '.join(map(name, m.fits))}, but by the ISIN the country is {' or '.join(dict.fromkeys(self.country[k] for k in m.fits))}"
        can = [*dict.fromkeys(" and ".join(map(name, those)) + " together" * (len(those) > 1) for _, those in m.ways)]
        if len(can) > 1:
            return f"can be {' or '.join(can[:4])}{' or others' * (len(can) > 4)}"
        return f"can be {can[0]}{mates}" + (f", but so can {self._names(m.rivals)}" if m.rivals else many or ", but no statement says its country")

    def _lot(self, records, engine, x, k):
        """The purchase that a line stands for. Its price in the currency counts only if that currency is certain: with the rate of its day it has to give the price in leva."""
        cost, currency = x.leva, "BGN"
        for cur in sorted({r.currency for r in [*records.trades, *records.holdings] if self.key(r) == k} - {"BGN"}):
            try:
                if abs(engine.rates.convert(x.paid, cur, x.acquired, "BGN") - x.leva) <= max(x.leva / 200, Decimal("0.02")):
                    cost, currency = x.paid, cur
            except MissingRate:
                pass
        isin, brokers = self.key.isin(k), {r.platform for r in [*records.trades, *records.holdings] if self.key(r) == k}
        broker = brokers.pop() if len(brokers) == 1 and self.had.get(k) is not None else ""             # by its statement, all of them were there when the year began
        return Lot(self.names[k], x.acquired, x.quantity, cost, currency, f"{x.source}, {x.name}", x.leva, "BGN", isin, "" if isin or k not in self.key.symbol else self.key.platforms(k), broker=broker)


def _net(records, k):
    """What this year's trades add to a security."""
    return sum((t.quantity for t in records.trades if records.key(t) == k), ZERO)


def _plain(q):
    return f"{q.normalize():f}"
