"""Which symbols and ISINs are one security, and what to ask if the documents don't say it."""
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import chain, combinations

from .model import Lot, Question

PLATFORMS = " and "
RECEIPT = re.compile(r"\b(?:[AG]D[RS]s?(?![-\w])|Deposit[ao]ry\b|DEPOSIT[AO]RY\b)")           # in the name: a bank issued it for shares of another company
ELSEWHERE = re.compile(r"US[A-Z]")          # the rest of an American ISIN is a CUSIP, and one that begins with a letter is of an issuer outside the USA and Canada
FORM = re.compile(r"\b(?:PLC|Plc|plc|N\.V\.|NV|A/S)(?![\w.])")           # a kind of company that other countries have


def name(symbol, isin="", platform=""):
    """What a share is called here: its ISIN, or its ticker on one platform. What you typed in has no platform."""
    return isin or (f"{symbol} at {platform}" if platform else symbol)


def registered(records, key, said=None):
    """A function from a record to the code of the country where its company is registered, "" if the documents don't say it. `said`: {security: the country that you entered}.
    The ISIN of a receipt starts with the country of the bank that issued it, so it doesn't count. Nor does one where the statement names another country,
    or an American one of a company that looks like one from elsewhere: by its number, by its name, or because no American tax was taken from its dividends.
    Also returns {security: that other country, "?" if none is named}."""
    other, paid = {}, defaultdict(list)
    for d in records.dividends:
        if not d.liquidating and not d.after_tax:
            paid[key(d)].append(d)
    untaxed = {its for its, found in paid.items() if not any(d.tax for d in found) and max(d.gross for d in found) >= Decimal("0.10")}           # the USA takes at least 10%, which is a cent of this
    for x in [*records.trades, *records.earlier, *records.dividends, *records.holdings]:
        about = getattr(x, "name", "") or getattr(x, "payer", "")
        says = getattr(x, "named", "") or "?" * (getattr(x, "sec_type", "") == "ADR" or about != x.symbol and bool(RECEIPT.search(about))
                                                       or x.isin.startswith("US") and (bool(ELSEWHERE.match(x.isin) or FORM.search(about)) or key(x) in untaxed))
        if says and other.get(key(x), "?") == "?":
            other[key(x)] = says
    for s in sorted(records.splits, key=lambda s: s.day):           # a split can give it another ticker and ISIN
        old, new = key.ends(s)
        if old in other:
            other.setdefault(new, other[old])
    return lambda x: (said or {}).get(key(x)) or ("" if key(x) in other else x.isin[:2] or getattr(x, "country", "")), other


class Securities:
    """An ISIN is one security, and so are two that a split turns into one another. On one platform a ticker is one security as well.

    Otherwise a ticker says nothing: two companies can have the same one, together or one after the other. So that is a question, and they stay apart until you answer it.
    answers: {(name, name): if they are the same share}
    """

    def __init__(self, records, answers=None):
        answers, self.company = answers or {}, records.names
        traded = [(x.symbol, x.isin, x.platform, x.traded, x) for x in [*records.oversold, *records.earlier, *records.trades]] + [(h.symbol, h.isin, h.platform, date.max, h) for h in [*records.holdings, *records.bonds]]
        rows = traded + [(d.symbol, d.isin, d.platform, d.paid, d) for d in records.dividends]
        rows += [(symbol, isin, p, s.day, None) for s in records.splits for isin, symbol in (s.old, s.new) for p in s.platforms or ("",)]
        shown = {name(*row[:3]) for row in rows}
        # An old purchase can be listed under today's ISIN, so its date says nothing if a statement shows that ISIN.
        listed = [(x.symbol, x.isin, x.platform, x.acquired, x) for x in sorted(records.lots, key=lambda x: x.acquired) if name(x.symbol, x.isin, x.platform) not in shown]
        self.isins = {isin for _, isin, *_ in [*rows, *listed] if isin}
        self.splits = sorted(records.splits, key=lambda s: s.day)
        self.root, self.last, self.rows, self.tickers = {}, {}, defaultdict(list), defaultdict(lambda: defaultdict(set))         # tickers: symbol -> name -> platforms
        for symbol, isin, platform, day, x in [*rows, *listed]:
            its = name(symbol, isin, platform)
            self.root[its] = its
            self.last[its] = max(self.last.get(its, day), day)
            self.rows[its].append((platform, day, x))
            self.tickers[symbol][its] |= set() if isinstance(x, Lot) else {platform}
        for x in records.lots:              # the list that the app saved says where the share was, and a broker that no longer prints its ISIN still means the same one
            self.tickers[x.symbol][name(x.symbol, x.isin, x.platform)] |= {*x.platform.split(PLATFORMS)}

        self.apart, self.against = [pair for pair, same in answers.items() if not same], []
        for s in records.splits:
            for p in s.platforms or ("",):
                ends = [name(symbol, isin, p) for isin, symbol in (s.old, s.new)]
                if any({*ends} <= {*found} for found in self.tickers.values()):
                    self._join(*ends)
        said = [pair for pair, same in answers.items() if same and {*pair} <= {*self.root}]
        direct = [{*map(self._find, pair)} for pair in said]
        self.apart += [pair for pair in _together(traded) if {*map(self._find, pair)} not in direct]
        self.against = [pair for pair in said if not self._join(*pair)]
        for symbol, found in self.tickers.items():
            for its in [x for x in found if x not in self.isins and x != symbol]:
                self._only(its, {self._find(x) for x in {*found} & self.isins if found[its] <= found[x]})
            if symbol in found:             # typed in without an ISIN, so it belongs to the only security with that ticker
                self._only(symbol, {self._find(x) for x in found if x != symbol})

        self.open, self.unclear = [], {}
        for symbol, found in self.tickers.items():
            its = {self._find(x) for x in found}
            if symbol in its and len(its) > 2:
                self.unclear[symbol] = sorted(its - {symbol})
            for one, two in combinations(sorted(its - {symbol}), 2):
                if {one, two} & {self._find(x) for x in {*found} & shown} and not self._differ(one, two):
                    self.open.append((symbol, one, two))
        self.symbol = {}                            # security -> its latest symbol
        for symbol, isin, platform, *_ in sorted([*rows, *listed], key=lambda r: r[3]):
            self.symbol[self.of(symbol, isin, platform)] = symbol

    def _find(self, its):
        while self.root[its] != its:
            its = self.root[its]
        return its

    def _differ(self, one, two):
        """If you said that these are two shares, or a statement shows both at the same time."""
        return any({self._find(x) for x in pair if x in self.root} == {one, two} for pair in self.apart)

    def _join(self, one, two):
        """The newest ISIN stands for both, or the ticker that says at which platform. False if they can't be the same."""
        a, b = sorted((self._find(one), self._find(two)), key=lambda x: (x in self.isins, x not in self.tickers, self.last[x], x))
        if self._differ(a, b):
            return False
        self.root[a] = b
        return True

    def _only(self, its, others):
        """Joins a name to the only security that it can be, unless an answer has already joined it to one."""
        if len(others) == 1 and [self._find(x) for x in self.root].count(self._find(its)) == 1:
            self._join(its, *others)

    def of(self, symbol, isin="", platform=""):
        its = name(symbol, isin, platform)
        return self._find(its) if its in self.root else its

    def now(self, its):
        """What a security is called today that an answer named earlier."""
        return self._find(its) if its in self.root else its

    def ends(self, split):
        """The security before and after a split."""
        return tuple(self.of(symbol, isin, *split.platforms[:1]) for isin, symbol in (split.old, split.new))

    def today(self, security, day):
        """What a security of that day is called after every change of its name or ISIN since."""
        for s in self.splits:
            old, new = self.ends(s)
            if day <= s.day and security == old:
                security = new
        return security

    def isin(self, security):
        return security if security in self.isins else ""

    def platforms(self, security):
        """Where it has its latest ticker, for the list that the next return starts with."""
        found = self.tickers[self.symbol[security]]
        return PLATFORMS.join(sorted({p for its in found if its == security or self.isin(security) and self._find(its) == security for p in found[its] if p}))

    def __call__(self, x):
        return self.of(x.symbol, x.isin, x.platform)

    def about(self, security):
        """What is on file about it, to tell it from another one: its company, currencies and platforms, and when it was there."""
        found = [row for its in self.root if self._find(its) == security for row in self.rows[its]]
        every = lambda values: list(dict.fromkeys(filter(None, values)))
        symbol = self.symbol[security]
        company = every(getattr(x, "name", "") or getattr(x, "payer", "") for *_, x in found) or every([self.company.get(symbol) if len({*self.tickers[symbol]} & self.isins) == 1 and security in self.isins else ""])
        days = sorted(day for _, day, x in found if day != date.max and not isinstance(x, Lot))
        about = [*[x for x in company if x != symbol][:1], *every(getattr(x, "currency", "") for *_, x in found), *every(p for p, *_ in found if p not in security)]
        when = [" to ".join(dict.fromkeys(str(day) for day in (days[0], days[-1])))] if days else []
        when += ["owned at the end of the year"] * any(day == date.max for _, day, _ in found) or ["in a list of purchases"] * (not days)
        return about, when

    def says(self, security):
        return f"{security} ({', '.join(chain(*self.about(security)))})"

    def questions(self):
        """{question: the ticker and the two names that it is about, or None if the answer isn't yes or no}"""
        out = {}
        for symbol, one, two in self.open:
            why = "A share can get a new ISIN, for example after a split, but its ticker can also go to another company" if {one, two} <= self.isins else "Two companies can have the same ticker"
            out[Question("same ticker", f"{symbol}: are {self.says(one)} and {self.says(two)} the same share?",
                         more=f"{why}. The draft keeps them apart until you answer, so what you paid for one is not deducted from a sale of the other.")] = symbol, one, two
        for symbol, found in self.unclear.items():
            out[Question("same ticker", f"A list of purchases has {symbol}, but {len(found)} shares have that ticker: {' and '.join(map(self.says, found))}. In the list, write {' or '.join(found)} instead of {symbol}. "
                                        "Until then the draft doesn't use these purchases.")] = None
        for one, two in self.against:
            out[Question("same ticker", f"You said that {one} and {two} are the same share, but by another answer or by a statement that shows both at the same time they are two. The draft keeps them apart. "
                                        "Undo the answer that is wrong.")] = None
        return out


def _together(rows):
    """The ISINs that one ticker has at the same time. The day of a dividend doesn't count, because it can still come under the old ISIN."""
    days = defaultdict(lambda: defaultdict(list))
    for symbol, isin, _, day, _ in rows:
        if isin:
            days[symbol][isin].append(day)
    return [(one, two) for found in days.values() for (one, a), (two, b) in combinations(found.items(), 2) if min(a) < max(b) and min(b) < max(a) or max(a) == max(b) == date.max]
