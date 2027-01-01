"""Applies the rules of one tax year. Every line carries its decision and its source document."""
import csv
import tomllib
from collections import Counter, defaultdict
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_DOWN, Decimal
from importlib.resources import files
from itertools import groupby

from . import listed, salary, withheld
from .history import CLOSE, TOPIC, by_codes, in_cash, in_order, in_own_shares, last_purchases, no_trace, on_one_day, open_at, owned_sooner, rounded, same
from .model import APPENDIX_6, COIN, TIMED, Dividend, Income, Lot, Question, cents
from .rates import MissingRate
from .securities import Securities, registered

ZERO = Decimal(0)
EXEMPT_TYPES = {"COMMON", "ETF"}
EXEMPT_KINDS = {"ES", "EP", "CI", "CE"}         # the same in ESMA's register, by the first two letters of its code (ISO 10962): common and preferred shares, standard funds and ETFs
# Sales that are tax-free for a reason that no statement shows, so you mark them. Each has a rule in the file of the year: (its name, what you say, what can prove it, where it has to be sold: on an exempt market, on none, or anywhere)
FREE = {"fund_buyback": ("Bought back by the fund", "A fund that is offered to the public in the EU or the EEA took its units back", "the confirmation of the fund, and its prospectus", "none"),
        "tender_offer": ("Tender offer", "Sold in a tender offer in the EU or the EEA", "the offer, and the confirmation of your broker", "none"),
        "rights": ("Rights to new shares", "Rights to buy new shares, sold on a regulated or growth market in the EU or the EEA", "the confirmation of the sale, with its market", "exempt"),
        "government_bond": ("Government bond", "A government bond, sold on a regulated or growth market in the EU or the EEA", "the terms of the bond, and the confirmation of the sale, with its market", "exempt"),
        "inherited": ("Inherited", "You inherited all of what was sold", "the certificate of heirs or the will", "any")}
NO_PROOF = "You haven't said what proves it"
LOOK_UP = " From 7 days after the sale, open ESMA's register on the review screen and paste what it shows, or look it up yourself and enter the segment under market_segments."
IN_SHARES = "The option was used, and its premium counts in the price of the shares"
EXEMPT_MARKETS = {"regulated": "exempt_market", "growth": "growth_market"}      # the kinds in mics.csv, and the rule for each


def _table(name):
    return list(csv.DictReader((files("bgtax") / "data" / name).read_text("utf-8").splitlines()))


EEA = {*"AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK".split()}        # by the first two letters of an ISIN
COUNTRY = {t["code"]: t["name"] for t in _table("countries.csv")}         # in Bulgarian, by the code that an ISIN starts with
HOME = "BG"


def look_in(covered, platform, year):
    """Where to look for a purchase that no document on file shows: before the years that are on file without a gap. platform: None for units that a fund paid out."""
    if platform is None:
        return "Add the reports of the older subscriptions."
    platforms = {platform} if platform else {p for p, _ in covered}
    name, year = platforms.pop() if len(platforms) == 1 else "", year - 1
    while (name, year) in covered:
        year -= 1
    return f"Look in the {f'{name} ' if name else ''}statements of {year} and earlier, and add them as earlier documents."


def came_from_elsewhere(symbol):
    """The same for a coin. Its file has every purchase since the first one, so none of an older file is missing."""
    return f"If you got them from somewhere else, enter that purchase with the symbol {symbol}."


def plain(x):
    """Without zeros at the end: 5, not 5.0000 or 5E+0."""
    return Decimal(f"{x.normalize():f}")


def load_rules(year):
    path = files("bgtax") / "rules" / f"{year}.toml"
    if not path.is_file():
        raise ValueError(f"There are no rules for {year} yet")
    return tomllib.loads(path.read_text("utf-8"))


@dataclass
class Sale:
    symbol: str
    day: object
    venue: str
    quantity: Decimal
    proceeds: Decimal
    cost: Decimal
    status: str          # taxable, exempt, doubtful or "not counted"
    decisions: list
    sources: list
    reason: str = ""
    amount: Decimal = ZERO      # in the original currency
    currency: str = ""
    kind: str = "stock"
    matches: list = field(default_factory=list)
    isin: str = ""
    security: str = ""          # see securities.py
    listed: object = None       # the segments on which ESMA's register listed it that day. None: not looked up yet
    type_fits: bool = True      # if a market can make this type of security tax-free, as far as it's known
    unproven: bool = False      # tax-free only because you marked it, without saying what proves it
    platform: str = ""

    @property
    def result(self):
        return self.proceeds - self.cost


@dataclass
class Return:
    year: int
    currency: str
    sales: list = field(default_factory=list)
    platform_gains: list = field(default_factory=list)
    income: list = field(default_factory=list)
    dividends: list = field(default_factory=list)
    credits: list = field(default_factory=list)      # foreign tax on interest, per country (Appendix 9)
    shared_credit: list = field(default_factory=list)      # foreign tax on dividends that covers other companies from the same country
    liquidation_cost: dict = field(default_factory=dict)   # security -> purchase price set against liquidation shares
    fund_dividends: list = field(default_factory=list)
    holdings: list = field(default_factory=list)
    no_country: dict = field(default_factory=dict)         # security -> (name, symbol, ISIN, its sources), where the documents don't say the country
    place: object = None     # this and the next one: see securities.registered
    other_country: dict = field(default_factory=dict)
    questions: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    settled: list = field(default_factory=list)      # (question, your note)
    totals: dict = field(default_factory=dict)
    if_exempt: dict = field(default_factory=dict)
    open_points: list = field(default_factory=list)
    purchases_left: list = field(default_factory=list)      # what next year starts with
    short_left: list = field(default_factory=list)          # (sale, shares still to buy back, security)
    no_purchase: dict = field(default_factory=dict)         # symbol -> shares whose sale is taxed in full, because no purchase is on file
    unknown_tax: dict = field(default_factory=dict)         # id of the question -> withheld.Asked
    unknown_market: dict = field(default_factory=dict)      # id of the question -> {place_id: (symbol, days)} of the sales whose market you can enter
    unproven: dict = field(default_factory=dict)            # id of the question -> (sale, reason, what was sold) that you marked as tax-free without saying what proves it
    unproven_tax: Decimal = ZERO                            # how much higher the tax is without these marks
    certificates: list = field(default_factory=list)        # the rows of the certificates that the salary comes from
    own_health: dict = field(default_factory=dict)          # see salary.own_health
    unsure_price: list = field(default_factory=list)        # symbols sold this year whose older purchases are missing, so that the price is not certain


def _venue(venue, platform=None):
    """A market by the code that the platform prints, or by the name that you picked for it. The rows without a platform are only for what you pick."""
    rows = _table("venues.csv")
    return next((v for v in rows if v["code"] == venue and (platform is None or v["platform"] in (platform, ""))), None) or next((v for v in rows if v["name"] == venue), None)


def segments(venue):
    """The segments that a sale on this market can be on, tax-free or not, as venues.csv lists them."""
    return (_venue(venue) or {"segments": ""})["segments"].split()


def named_markets():
    """Where you can say that a sale was made, if the statement doesn't show it."""
    rows = _table("venues.csv")
    return [*sorted({v["name"] for v in rows if v["segments"]}, key=str.lower), *(v["code"] for v in rows if not v["platform"] and not v["segments"])]


def markets():
    """What ESMA's register of trading venues says about each segment: regulated, a growth market for small companies, or neither. `since` is the day it was authorised."""
    return {m["mic"]: m for m in _table("mics.csv")}


def deciding(trade, answers, register):
    """The segments that decide about a sale: the one you picked, or all on which ESMA's register listed the share that day."""
    picked = answers.get((trade.isin, trade.market))
    return [picked] if picked else [*(listed.on(register, trade.isin, segments(trade.market), trade.traded) or {})]


def fits(trade, register):
    """If a market can make this type of security tax-free. None: the statement doesn't say the type, and ESMA's register doesn't or wasn't asked."""
    if trade.sec_type:
        return trade.sec_type in EXEMPT_TYPES
    kinds = {*register.get(trade.isin, {}).get("kinds", [])}
    return kinds <= EXEMPT_KINDS if kinds else None


def venue_status(trade, answers, register=None):
    """Exempt only when the venue is proven. `answers` maps (isin, venue) to a segment you confirmed. `register` is what ESMA's register shows, see listed.py."""
    register = register or {}
    if trade.bought_back and trade.in_payslip is None:
        return "doubtful", "It isn't known yet if this payout was taxed with your salary"
    if trade.bought_back:
        return "taxable", "The employee fund paid out these units. Only a fund that is offered to the public is exempt"
    if trade.kind == "bond":
        return "taxable", "Of all bonds, only government bonds are on the list of exempt instruments"
    if trade.kind == "crypto":
        return "taxable", "Crypto is not on the list of exempt instruments"
    if trade.kind != "stock":
        return "taxable", "Options are not on the list of exempt instruments"
    venue = _venue(trade.market, trade.platform)
    if venue is None:
        if not trade.isin or trade.currency != "USD" or not trade.market and not trade.isin.startswith("US"):           # funds and shares from elsewhere are traded in dollars in the EU too
            return "doubtful", f"Venue {trade.market} is not known to the app" if trade.market else "The statement doesn't show the market"
        return "taxable", f"{trade.market or 'No venue'}: US dollar trade outside the EU venues the app knows"
    if venue["status"] == "not_regulated":
        return "taxable", venue["note"]
    mic, own = answers.get((trade.isin, trade.market)), segments(trade.market)
    if mic and mic not in own:
        return "doubtful", f"{mic} is not a segment of {venue['name']}. " + (f"The app knows {', '.join(own)}" if own else "The app knows no segment of it")
    seen = listed.on(register, trade.isin, own, trade.traded)
    if mic and seen is not None and mic not in seen:
        return "doubtful", f"You picked {mic}, but on the day of the sale ESMA's register listed it on {', '.join(seen) or 'no segment of this market'}"
    if not mic and seen and not any(seen.values()):
        return "doubtful", f"{venue['name']}: ESMA's register gives more than one first day for {', '.join(seen)}, and this sale was between them"
    counts, is_free, its_type = deciding(trade, answers, register), lambda m: markets()[m]["status"] in EXEMPT_MARKETS, fits(trade, register)
    if counts and its_type:
        for m in counts:
            if markets()[m]["since"] > str(trade.traded):
                return "doubtful", f"{m} is in ESMA's register only since {markets()[m]['since']}, and this sale was before that"
        if len({is_free(m) for m in counts}) == 1:
            return ("exempt" if is_free(counts[0]) else "taxable"), f"{', '.join(counts)}: {' and '.join([*{markets()[m]['status']: markets()[m]['name'] for m in reversed(counts)}.values()][::-1])}" + ("" if mic else f". By ESMA's register, read on {register[trade.isin]['read']}") + f". You entered {trade.sold_on} as the market" * bool(trade.sold_on)
    if its_type is False:
        return "doubtful", f"The app has not confirmed that type {trade.sec_type or ' and '.join(register[trade.isin]['kinds'])} can be exempt"
    if seen == {}:
        return "doubtful", f"{venue['name']}: on the day of the sale, ESMA's register listed it on none of the segments that the app knows"
    if its_type is None and counts:
        return "doubtful", "Neither the statement nor ESMA's register says if it is a share or a fund" if seen else "The statement doesn't say if it is a share or a fund. ESMA's register shows it"
    kinds = [f"{what} on {', '.join(some)}" for what, some in (("tax-free", [m for m in seen or own if is_free(m)]), ("taxed", [m for m in seen or own if not is_free(m)])) if some]
    both = "on the day of the sale, ESMA's register listed it on both kinds, " if seen else ""
    return "doubtful", f"{venue['name']}: {'. '.join(x for x in (both + ' and '.join(kinds), venue['note']) if x)}"


def place_id(sale):
    """The sales of one share at one platform, for the market that you enter."""
    return f"{sale.isin}|{sale.platform}"


def asks_market(trade):
    """If only you can say where this sale was made: the statement shows no market, or a code that doesn't name one."""
    return trade.kind == "stock" and trade.quantity < 0 and bool(trade.isin) and not trade.bought_back and trade.sec_type in ("", *EXEMPT_TYPES) and not segments(trade.market) and venue_status(trade, {})[0] == "doubtful"


def renamed(rules, name, value):
    """An answer that was saved before its option got another name, such as the code of dividends in the form for 2026."""
    return rules["choices"].get(name, {}).get("renamed", {}).get(value, value)


def sale_id(trade):
    """The sale of one share on one day, on one market and at one broker, for a mark on the review screen."""
    return "|".join((trade.isin or trade.symbol, str(trade.traded), trade.venue, trade.platform))


class Engine:
    def __init__(self, rules, rates, venue_answers=None, employment=None, policy=None, choices=None, free=None, reliefs=None, register=None, own_health=None, not_companies=(), countries=None):
        """`not_companies`: the funds that you left out of the list of shares, by the name that Securities gives them. `countries`: see securities.registered. `free`: the sales that you marked as tax-free. It maps their sale_id, or a symbol or ISIN with a day, to a reason of FREE and what proves it. No reason: the mark was taken back."""
        self.rules, self.rates = rules, rates
        if policy not in (None, "cautious", "alternative"):
            raise ValueError(f"Unknown policy {policy}. Use cautious or alternative")
        self.choices = {k: c[policy] if policy else c.get("start", c["cautious"]) for k, c in rules["choices"].items()}
        for k, v in (choices or {}).items():
            options = rules["choices"].get(k, {}).get("options", {})
            v = renamed(rules, k, v)
            if v not in options:
                raise ValueError(f"Unknown choice {k} = {v}" + (f". For {rules['year']} it can be {' or '.join(options)}" if options else ""))
            self.choices[k] = v
        self.answers, self.free, self.register, self.not_companies, self.countries = venue_answers or {}, free or {}, register or {}, not_companies, countries or {}
        self.employment, self.reliefs, self.own_health = employment or {}, reliefs or {}, salary.own_health(own_health or {})

    def money(self, amount, currency, day):
        return self.rates.convert(amount, currency, day, self.rules["currency"])

    def _day(self, x, printed):
        """The day that decides the exchange rate, for what a statement prints with a time."""
        return x.local if self.choices["rate_date"] == "bulgaria" and x.local and x.local.year == printed.year else printed

    def run(self, records):
        """The draft, and for each point the law leaves open, what the other choice would cost."""
        for x, day in (*((t, t.traded) for t in records.trades), *((d, d.paid) for d in records.dividends), *((i, i.on) for i in records.income)):
            if day and day.year != self.rules["year"]:
                raise ValueError(f"{x.source}: {x.symbol or x.platform} on {day} belongs in the return for {day.year}, not {self.rules['year']}")
        out = self._run(records)
        out.questions += self._around_midnight(records)
        used, tax = dict(self.choices), lambda r: r.totals["tax"] - r.totals["without_cash"] - r.totals["foreign_credit"] + r.totals["dividend_tax_due"]
        if out.unproven:
            proven = copy(self)
            proven.free = {k: (why, proof) if proof else ("", "") for k, (why, proof) in self.free.items()}
            out.unproven_tax = tax(proven._run(records)) - tax(out)
        for name, point in self.rules["choices"].items():
            for other in point["options"]:
                if other != used[name]:
                    self.choices = used | {name: other}
                    try:
                        other_run = self._run(records)
                    except MissingRate as err:              # the draft itself doesn't need that rate
                        out.questions.append(Question("rate", f"{point['title']}: the draft can't show the tax with “{point['options'][other]}”. {err}.", ""))
                        out.open_points.append(dict(name=name, chosen=used[name], other=other, tax_change=None))
                        continue
                    # How a sale is matched also changes the list of shares left, but that has a question of its own.
                    if other_run.totals != out.totals or name != "lots" and other_run.holdings != out.holdings or name in ("payment_divided", "used_option") and self._deduct_otherwise(out, other_run) \
                            or name == "own_health_credit" and other_run.credits != out.credits:             # Appendix 9 shows the limit, also if the tax stays the same
                        found = dict(name=name, chosen=used[name], other=other, tax_change=tax(other_run) - tax(out))         # None if it isn't known
                        if name == "shares_left":
                            found["lists"] = self._lists({used[name]: out.holdings, other: other_run.holdings})
                        out.open_points.append(found)
        self.choices = used
        return out

    def _around_midnight(self, records):
        """What to ask about the last evening of a year, if it was already the next year in Bulgaria."""
        found = [(t, t.traded, f"{'Bought' if t.quantity > 0 else 'Sold'} on {t.traded} by the time in the statement: {plain(abs(t.quantity))} {t.symbol}.")
                 for t in [*(t for t in records.earlier if t.quantity < 0), *records.trades]
                 if t.settled.year == t.traded.year or t.quantity > 0 and t.role not in ("close", "both")]          # the others have a question of their own
        found += [(d, d.paid, f"Paid on {d.paid} by the time in the statement: {plain(d.gross)} {d.currency}, a dividend from {d.symbol}.") for d in records.dividends]
        found += [(i, i.on, f"Paid on {i.on} by the time in the statement: {plain(i.amount)} {i.currency} of interest from {i.platform}.") for i in records.income]
        for x, day, what in found:
            if x.local and x.local.year > day.year >= self.rules["year"] - 1:
                yield Question("year end", f"{what} In Bulgaria it was already {x.local}. Decide in which year it belongs. The law doesn't say which of the two days counts. "
                                           + (f"The draft counts it in {day.year}." if day.year == self.rules["year"] else f"The draft leaves it to the return for {day.year}."), x.source)

    def _deduct_otherwise(self, one, other):
        """If the tax is the same, but not what each sale deducts, or a later one. With the average price only the sum of what is left counts for that."""
        left = lambda r: [x["deductible"] for x in r.purchases_left] if self.choices["lots"] == "fifo" else [sum((x["deductible"] for x in r.purchases_left), ZERO)]
        return any(abs(a - b) > Decimal("0.01") for a, b in zip(left(one) + [s.cost for s in one.sales], left(other) + [s.cost for s in other.sales], strict=True))

    @staticmethod
    def _lists(options):
        """For each security that the options list differently: its purchases, with shares left and price paid under each option."""
        found = {}
        for option, holdings in options.items():
            for h in holdings:
                rows = found.setdefault((h["name"], h["symbol"]), {o: {} for o in options})
                rows[option][h["acquired"], h["currency"]] = (h["quantity"], h["cost"], h["cost_base"])
        return [dict(name=name, purchases=[dict(acquired=day, currency=currency, **{"in": {o: rows[o].get((day, currency)) for o in options}})
                                           for day, currency in sorted({k for r in rows.values() for k in r})],
                     total={o: sum((x[2] for x in rows[o].values()), ZERO) for o in options})
                for (name, _), rows in found.items() if any(r != rows[next(iter(options))] for r in rows.values())]

    @property
    def oldest_first(self):
        """If a sale takes the oldest purchases off the list first, and not a part of each."""
        return self.choices["lots"] == "fifo" or self.choices["shares_left"] == "oldest"

    @property
    def hides_purchases(self):
        """If a purchase that is no longer on the list can still count for the average price."""
        return self.oldest_first and self.choices["lots"] == "average"

    def still_there(self, records):
        """{security: ([(day, shares left, price of one, currency)] of what sales and splits leave of each purchase, what later sales may still deduct)}"""
        out = Return(self.rules["year"], self.rules["currency"])
        book = self._sales(records, out)[0]
        rows = iter(out.purchases_left)             # in the same order
        return {k: ([tuple(x[:4]) for x in lots], sum((next(rows)["deductible"] for _ in lots), ZERO)) for k, lots in book.items()}

    def left(self, records):
        """What earlier sales and splits leave of each purchase, the way it's saved for the next year, and what is still sold short.
        Without an exchange rate it doesn't say what can still be deducted."""
        out = Return(self.rules["year"], self.rules["currency"])
        try:
            self._sales(records, out)
        except MissingRate:
            out, unpriced = Return(self.rules["year"], self.rules["currency"]), copy(self)
            unpriced.money = lambda amount, currency, day: amount
            unpriced._sales(records, out)
            for x in out.purchases_left:
                x["deductible"] = None
        return out.purchases_left, out.short_left

    def marked(self, trade):
        """(reason, proof) if you marked this sale as tax-free."""
        return next((self.free[k] for k in self._names(trade) if k in self.free), ("", ""))

    def _status(self, t, in_shares=False):
        """What a sale counts as without a mark: (status, reason, rule). `in_shares`: the option was used, and its premium counts in the price of the shares."""
        status, reason = venue_status(t, self.answers, self.register)
        used = t.kind == "option" and t.used and not t.amount and (in_shares or self.choices["used_option"] != "loss")
        if used:
            status, reason = "not counted", IN_SHARES if in_shares else "The option was used. That is neither a sale nor an exchange"
        if t.repaid and self.choices["bond_repaid"] == "interest":
            status, reason = "not counted", "The bond was paid back at its end. That is neither a sale nor an exchange, so only what you got above its price counts, as interest"
        if t.expired and self.choices["expired_option"] == "no_loss":
            status, reason = "not counted", "The option expired. That is neither a sale nor an exchange"
        if t.delisted:
            status, reason = ("not counted", "The shares were removed without a payment. That is neither a sale nor an exchange") \
                if self.choices["delisted"] == "no_loss" else ("taxable", "Counted as a sale for nothing")
        return status, reason, ("delisted" if t.delisted else "fund_payout" if t.bought_back else "used_option" if used else "bond_repaid" if t.repaid else "crypto" if t.kind == "crypto" else
                                {"taxable": "taxable_market", "not counted": "expired_option"}.get(status) or
                                EXEMPT_MARKETS[markets()[deciding(t, self.answers, self.register)[0]]["status"] if status == "exempt" else "regulated"])

    def _freed(self, t, opened, before, mixed, marks, in_shares=False):
        """The same with your mark, if the sale has one. `before`: it belongs to an earlier year. `mixed`: another sale already counted purchases that can be the inherited ones."""
        unmarked, (free, proof) = self._status(t, in_shares), self.marked(t)
        if not free:
            return unmarked
        status, reason, _ = unmarked
        _, says, _, where = FREE[free]
        heir, bond, on_sale = free == "inherited", free == "government_bond", bool(_venue(t.market))
        market = venue_status(replace(t, sec_type="COMMON", kind="stock" if bond else t.kind), self.answers, self.register)
        against = next((why for wrong, why in (
            (opened, "You sold them short, so they weren't yours"),
            (t.unseen, "No document shows this payout itself"),
            (t.in_payslip, "Your employer taxed it with your salary"),
            (before and free != "inherited", "The sale belongs to the return of an earlier year"),
            (status == "not counted", reason),
            (status == "exempt" and not heir, "The sale is tax-free already, because of its market"),
            (heir and mixed, f"The purchase price of an earlier sale already counts some of the {t.symbol} that you entered, and the app can't tell which of them you inherited"),
            (where == "none" and (segments(t.market) or t.venue and not t.sold_on and status == "taxable"), f"{'You entered' if t.sold_on else 'The statement shows'} that you sold them on the market {t.market}"),
            (bond and t.kind != "bond", "The statement doesn't call it a bond"),
            (bond and t.repaid, "It was paid back at its end, not sold on a market"),
            (not bond and where != "any" and status == "taxable" and (where == "exempt" or t.kind != "stock"), reason),
            (not bond and where == "exempt" and t.sec_type not in ("", "RIGHT"), f"The statement shows another type of security: {t.sec_type}"),
            (where == "exempt" and (market[0] != "exempt" if (t.isin, t.market) in self.answers else market[0] == "taxable" and (bond and on_sale or deciding(t, self.answers, self.register))), market[1])) if wrong), "")
        marks.setdefault((sale_id(t), against), [ZERO, t, free, proof, before])[0] -= t.quantity
        return unmarked if against else ("exempt", f"You marked it: {says}. {f'Proof: {proof}' if proof else NO_PROOF}", free)

    def _marks(self, records, marks, heirs, out):
        """What to check about the sales that you marked as tax-free."""
        called = lambda quantity, t: f"{plain(quantity)} {t.symbol} sold on {t.traded}"
        alike = Counter(called(*m[:2]) for m in marks.values())
        for (name, against), (quantity, t, free, proof, before) in marks.items():
            _, says, shows, _ = FREE[free]
            sold = called(quantity, t) + f" ({', '.join(filter(None, (t.venue, t.platform)))})" * (alike[called(quantity, t)] > 1)
            about, ask = f"You marked the {sold}: {says[0].lower()}{says[1:]}.", ""
            bought, typed = heirs.get(name, ((), ()))
            if against:
                ask = f"But the mark changes nothing. {against}. Take it back, correct it, or work out the sale by hand."
            elif t.bought_back and free == "fund_buyback":
                ask = "But this is a payout of an employee plan. A fund that only employees can join isn't offered to the public. Check its prospectus. If it is such a fund, take the mark back."
            elif free == "government_bond" and not t.isin.startswith("BG"):
                ask = "But the law doesn't say if the bonds of other governments than the Bulgarian one are tax-free too, and no answer from NAP was found. If it is one of those and you want to be on the safe side, take the mark back."
            elif bought or typed or before:
                ask = (f"But you also bought {t.symbol}, as {' and '.join(sorted(bought))} shows. Check that you sold none of those. " * bool(bought)
                       + f"The draft takes them from the purchases in {' and '.join(sorted(typed))}. Check that these are the inherited ones. " * bool(typed)
                       + "This only decides which purchases are left for this year. " * before + "If that's wrong, take the mark back.")
            if ask:
                out.questions.append(Question("tax-free", f"{about} {ask}", t.source))
            if not proof and not against:
                out.questions.append(asked := Question("tax-free", f"{about} What proves it? It can be {shows}, for example. The mark counts without a proof too, but the draft keeps saying that one is missing.", t.source))
                out.unproven[asked.id] = name, free, sold
        sold = {name for t in [*records.earlier, *records.trades] if t.quantity < 0 for name in self._names(t)}
        for name, (free, _) in self.free.items():
            if free and name not in sold:
                what, day = name.split("|")[:2] if isinstance(name, str) else name
                out.questions.append(Question("tax-free", f"You marked a sale of {what} on {day} as tax-free, but no document shows one on that day. The mark changes nothing."))

    @staticmethod
    def _names(trade):
        return sale_id(trade), (trade.isin, str(trade.traded)), (trade.symbol, str(trade.traded))

    def _with_interest(self, x):
        """A purchase from the app's list, with the interest that was paid with its price."""
        return replace(x, cost=x.cost + x.interest, deductible=None if x.deductible is None else x.deductible + x.deductible_interest)

    def _own_prices(self, lots, key, out):
        """id of a purchase -> what it can still deduct. A file saved with the average price gives each share of a security the same. With the oldest first,
        or with the same amount of a liquidating payment for each share, each purchase has its own price again, so what is left to deduct is divided by that."""
        saved, found, again, unpriced = defaultdict(list), {}, [], []
        for x in lots:
            if x.deductible is not None:
                saved[key(x)].append(x)
        for security, its in saved.items():
            deducts, each = [self.money(x.deductible, x.deductible_currency, x.acquired) for x in its], sum((x.quantity for x in its), ZERO)
            if any(abs(d - sum(deducts) * x.quantity / each) > CLOSE for x, d in zip(its, deducts, strict=True)):
                continue                        # each has its own price already
            try:
                paid = [self.money(x.cost, x.currency, x.acquired) for x in its]
            except MissingRate:
                unpriced += [key.symbol[security]] * (len(its) > 1)
                continue
            if any(abs(sum(deducts) * p - d * sum(paid)) > sum(paid) / 100 for p, d in zip(paid, deducts, strict=True)):
                found |= {id(x): sum(deducts) * p / sum(paid) for x, p in zip(its, paid, strict=True)}
                again.append(key.symbol[security])
        fifo = self.choices["lots"] == "fifo"
        if again and fifo:
            out.questions.append(Question(TOPIC, f"The file that the app saved with an earlier return has the average price for {', '.join(sorted(again))}. You chose the oldest purchase first, so the draft gives each purchase its own "
                                          "price again. If you had already sold some of these shares, that file can list other purchases than the ones that are left. Then make that return again with the oldest first, and use its new file."))
        if unpriced:
            out.questions.append(Question(TOPIC, f"The file that the app saved with an earlier return has the average price for {', '.join(sorted(unpriced))}. You chose {'the oldest purchase first' if fifo else 'the same amount of a liquidating payment for each share'}, but the exchange rate for the day of a purchase "
                                          "is missing, so the draft still uses the average price. Add the rate."))
        return found

    def asks_about_average(self, lots, key):
        """If the draft says by itself that a saved list has the average price, although the oldest purchase counts first."""
        self._own_prices(lots, key, out := Return(self.rules["year"], self.rules["currency"]))
        return bool(out.questions)

    def _run(self, records):
        out = Return(self.rules["year"], self.rules["currency"], questions=list(records.questions), notes=list(records.notes), certificates=self.employment.get("certificates", []))
        key = records.key or Securities(records)
        out.place, out.other_country = registered(records, key, self.countries)
        self._holdings(records, *self._sales(records, out), out)
        self._other(records, out)
        self._interest_credit(records, out)
        self._dividends(records, key, out)
        self._lent(records, out)
        if out.no_country:
            names = [name if name == symbol else f"{name} ({symbol})" for name, symbol, *_ in out.no_country.values()]
            out.questions.append(Question("country", f"The documents don't say in which country these are registered: {', '.join(names)}. Appendix 8 asks for it, and for a dividend it can change the tax. Enter each one under [countries] in profile.toml.",
                                          ", ".join(dict.fromkeys(source for *_, sources in out.no_country.values() for source in sources)), more="The ISIN of an ADR or a GDR shows only the country of the bank that issued it, not of the company. The app also asks about an American ISIN if the company looks like one from elsewhere, "
                                          "such as when no American tax was taken from its dividends. The public register of companies (LEI) shows the country if you search for the ISIN. So does the company's annual report, on the first page of a Form 20-F."))
        out.totals, out.own_health = self._totals(out, {"taxable", "doubtful"}), self.own_health
        for part, what, income in (("sales", "sales", out.totals["taxable_sales"]), ("income", "interest and other income", out.totals["other_income"])):
            if (given := sum(self.own_health[part])) > income:
                text = (f"You entered {given:,.2f} {out.currency} of your own health contributions on {what}, but the draft has only {cents(income):,} of such income to tax. It takes off no more than that. "
                        "Check what you entered, and if a statement is missing.")
                out.questions.append(Question("own health, sales", text) if part == "sales" else Question("own health, income", text))
        if out.totals["employment"] and any(map(sum, self.own_health.values())):
            out.questions.append(Question("own health", "You entered a salary and your own health contributions. An employer insures you, so you owe contributions of your own only for a time without a job. Check that you owed them."))
        if (paid := sum((c["credit"] for c in out.credits), ZERO)) > (used := out.totals["foreign_credit"]) and (out.totals["reliefs"] or out.totals["without_cash"]):
            out.questions.append(Question("reliefs", f"Your reliefs leave only {used} {out.currency} of tax. That is less than the {paid} of tax on interest that you paid abroad, and the draft doesn't ask for the rest back. "
                                                     "The law doesn't say clearly if you can get it, so ask NAP if it matters to you."))
        if any(s.status == "doubtful" for s in out.sales):
            out.if_exempt = self._totals(out, {"taxable"})
        return out

    def _sales(self, records, out):
        key = records.key or Securities(records)
        if self.choices["bond_accrued"] == "price":
            records = replace(records, **{years: [replace(t, amount=t.amount + t.interest) if t.interest else t for t in getattr(records, years)] for years in ("earlier", "trades")},
                              lots=[self._with_interest(x) for x in records.lots])
        if free := [kind for kind in ("staking", "free_coins") if self.choices.get("reward_price") == "zero" or self.choices.get(kind) == "sale"]:         # coins that weren't taxed when you got them have no price either
            records = replace(records, **{years: [replace(t, amount=ZERO) if t.reward in free else t for t in getattr(records, years)] for years in ("earlier", "trades")})
        # security -> [day, quantity left, cost per unit, currency, source, what a unit may still deduct if that differs, the day since when it was owned, broker]
        book = defaultdict(list)
        earlier = {id(t) for t in records.earlier}      # they change what is owned, but belong to the returns of their own years
        trades = [*records.earlier, *records.trades]
        placed = by_codes(trades, records.lots, records.splits, key)
        order, known = on_one_day(trades, key, placed), in_order(trades, key, placed)
        days, typed = defaultdict(lambda: ([], [])), {(key(x), x.since): x.source for x in records.lots}
        for t in trades:
            if t.role != ("close" if t.quantity > 0 else "open"):
                days[key(t), t.traded][t.quantity < 0].append(t)
        unclear = {}                    # a purchase that closed a short position and opened another one, in the second of a sale or without a time
        for t in trades:
            if t.quantity > 0 and t.role == "both" and id(t) not in placed:
                second = t.seq // TIMED
                if sold := [x for x in trades if x.quantity < 0 and (x.platform, key(x), x.traded) == (t.platform, key(t), t.traded) and (not second or x.seq // TIMED in (0, second))]:
                    unclear[t.traded, t.symbol, t.source] = "purchase" if any(order(t) < order(x) for x in sold) else "sale"
        for (day, symbol, source), first in sorted(unclear.items()):
            out.questions.append(Question("same day", f"{symbol} was bought and sold on {day}, and the report doesn't show which came first. The app assumes it was the {first}. Check the order.", source))
        for (security, day), (bought, sold) in sorted(days.items()):
            # The order of what one broker printed is known, but an ordinary purchase is counted before an ordinary sale where it can be.
            at = {id(t): order(t) for t in [*bought, *sold]}
            guessed = {at[id(b)] < at[id(s)] for b in bought for s in sold if b.platform != s.platform or not at[id(b)][0] or "both" not in (b.role, s.role)}
            if guessed and (security, day) not in known:
                out.questions.append(Question("same day", f"{(sold or bought)[0].symbol} was bought and sold on {day}, and your documents don't show which came first. "
                                              f"The app assumes it was the {'purchase' if True in guessed else 'sale'}. Check the order."))
            if sold and (source := typed.get((security, day))):
                out.questions.append(Question("same day", f"{sold[0].symbol} was bought and sold on {day}, and {source} doesn't say when that day it was bought. "
                                              "The app assumes it was before the sale. Check the order.", source))
        made, missing = [], defaultdict(lambda: [ZERO, set(), "", "", False])
        marks, heirs = {}, defaultdict(lambda: (set(), set()))          # sale -> what you marked, and for an inherited share where it says that you bought some, and where you entered some
        bonds = {}                      # the bonds sold, without a mark -> their documents
        came_with = {}                  # (bond, day, price of one, document) -> interest paid with that price, for one: in the currency of the price, and in that of the return
        beside, coming_beside = (defaultdict(lambda: defaultdict(lambda: ZERO)) for _ in range(2))         # what `pool` and `coming` don't say of a bond: {currency: its price in that currency, "interest": what was paid for it with the price}
        counted = set()                 # the securities of which a sale of this year already counted purchases that you entered
        short = defaultdict(list)                    # (platform, security) -> [quantity still to buy back, its sale or None if an earlier year's, trade, that quantity in the shares of its day, premium of an option in its price]
        turned_on = {}                  # (platform, security) -> day of the last sale there that closed what you owned and opened a short position
        labels, by_closing = self.rules["choices"]["short_sale_year"]["options"], self.choices["short_sale_year"] == "closed"
        # An option that was used and the trade in its shares have the same text on the same day.
        handed, premium, written = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), defaultdict(list)         # Trade.link -> the amount of the trades in the shares, what you paid for the options less what you got, and [your sale of the option, its line, its quantity]
        for t in trades:
            if t.used and t.kind != "option" and self.choices["used_option"] == "price":
                handed[t.link] += abs(t.amount)
        handed |= {k: v for k, v in records.handed.items() if k in handed}
        optioned = {t.link for t in trades if t.kind == "option"}
        in_shares = lambda t: t.kind == "option" and bool(t.used) and not t.amount and t.link in handed
        with_shares = lambda t: premium[t.link] * abs(t.amount) / handed[t.link] if t.kind != "option" and t.link in premium else ZERO
        pool = defaultdict(lambda: [ZERO, ZERO])     # security -> quantity and cost, for the average price

        def paid_for(lot, quantity):
            day, _, unit, currency, _, deductible, *_ = lot
            return self.money(quantity * unit, currency, day) if deductible is None else quantity * deductible

        # A trade that was settled in the next year, or by the time in Bulgaria was made in it, counts on its own day, because the year and the exchange rate have to come from one date.
        settling = self.choices["rate_date"] == "settled"
        day_of = lambda t: t.settled if settling and t.settled.year == t.traded.year else self._day(t, t.traded)
        on_its_day = lambda t: f" The draft counts it on {t.traded}, for the year and for the exchange rate." * settling

        def names_of(k):
            """The names of a share before and after its splits. A statement can use either."""
            names = [k]
            for x in names:
                names += [y for s in records.splits for y in key.ends(s) if x in key.ends(s) and y not in names]
            return names

        # A liquidation share is taxed only above the purchase price, so that part of the price can't be used again later.
        named = lambda d: d.isin or d.symbol        # as in the lines of the dividends
        pending, liquidation = [], self.choices["liquidating_payment"] == "liquidation"         # [payment, amount]
        for_each = liquidation and self.choices["payment_divided"] == "share"           # each share gets the same amount, so the own price of each purchase counts, also with the average price for sales
        moved = [(key(x), x.since) for x in records.lots] + [(key(t), t.traded) for t in records.trades]
        for d in sorted((d for d in records.dividends if d.liquidating and liquidation), key=lambda d: d.paid):
            amount, days = self.money(d.gross, d.currency, self._day(d, d.paid)), [x.paid for x, left in pending if left > 0 and named(x) == named(d)]
            if amount < 0 and any(days[0] <= day < days[-1] and k in names_of(key(d)) for k, day in moved if days):
                out.questions.append(Question("liquidating payment", f"{plain(cents(-amount))} {out.currency} for {d.symbol} were taken back on {d.paid}. The document doesn't say from which payment, and there was more than one: "
                                              f"on {', '.join(map(str, days))}. The draft takes them off the last one first. If they belong to an earlier one, a sale before the last payment can deduct more, and a later sale less.", d.source))
            for x in reversed(pending):             # what was taken back lowers the last payment before it
                if amount * x[1] < 0 and named(x[0]) == named(d):
                    amount, x[1] = (amount + x[1], ZERO) if abs(amount) > abs(x[1]) else (ZERO, amount + x[1])
            pending.append([d, amount])
        for d, amount in pending:
            if amount < 0 and sum(x.gross for x, _ in pending if (named(x), x.currency) == (named(d), d.currency)) < 0:         # not just another exchange rate
                out.questions.append(Question("liquidating payment", f"{plain(cents(-amount))} {out.currency} of a payment for {d.symbol} were taken back on {d.paid}, but no document shows that payment in {self.rules['year']} "
                                              "under the same name. The draft doesn't count them, so the tax can be too high. Look for the payment, also in your earlier return and before a split. "
                                              "If it was taken off the purchase price, that part can be deducted again.", d.source))
        out.liquidation_cost = {}

        def liquidate(until):
            while pending and (until is None or pending[0][0].paid <= until):
                d, amount = pending.pop(0)
                k = next((x for x in names_of(key(d)) if book.get(x)), key(d))         # as it is in the book at that moment
                lots, had = book[k], pool[k][1]
                used = min(had, max(amount, ZERO))
                if used:
                    parts = [paid_for(x, x[1]) for x in lots]
                    left = [part * (had - used) / had for part in parts]            # each purchase loses the same part of its price
                    if for_each:                    # what a cheaper share can't set against its amount is taxed
                        shares = sum(x[1] for x in lots)
                        left = [max(part - amount * x[1] / shares, ZERO) for x, part in zip(lots, parts, strict=True)]
                        used = min(had, sum(parts) - sum(left))
                    for x, rest in zip(lots, left, strict=True):
                        x[5] = rest / x[1]
                    pool[k][1] -= used
                out.liquidation_cost[named(d)] = out.liquidation_cost.get(named(d), ZERO) + used

        splits = sorted(records.splits, key=lambda s: s.day)
        purchases, sooner = records.lots, []
        if settling:
            purchases, sooner, over, (size, unsure) = owned_sooner(trades, records.lots, splits, key)
        else:
            size, unsure = in_own_shares(trades, records.lots, splits, key)
        out.questions += unsure
        for x, sale in sooner:
            out.questions.append(Question("typed day", f"{plain(x.quantity)} {x.symbol} of {x.acquired} in {x.source} count as owned when you sold on {sale.traded}. That sale was settled on "
                                          f"{sale.settled}, and no other purchase covers all of it. If you bought them after the sale, an older purchase is missing. Add it.", x.source))
        lacking = {key(x): [t for t in over[key(x)] if t.traded.year < self.rules["year"]] for x, _ in sooner}
        later = defaultdict(lambda: ZERO)
        for x in purchases:
            if x.since.year > self.rules["year"]:
                later[x.symbol, x.acquired, x.source] += x.quantity
        purchases = [x for x in purchases if x.since.year <= self.rules["year"]]
        for (symbol, day, source), quantity in later.items():
            out.questions.append(Question("typed day", f"{plain(quantity)} {symbol} of {day} in {source} were bought after {self.rules['year']}, so the draft leaves them out. "
                                          "Check the day. If it's right, keep them for the next return.", source))

        now_at = open_at(trades, purchases, splits, key, date.max, size=size, turned=(turned := {}))

        # What is bought later on the day of a sale: (security, day) -> [quantity, cost]. The law averages what you own "on the date of the sale", which can mean the whole day.
        coming, with_option, uncarried, last_bought = defaultdict(lambda: [ZERO, ZERO]), defaultdict(list), set(), last_purchases(trades, key, order)
        for t in trades if self.choices["same_day"] == "date" else ():
            if t.quantity > 0 and t.role != "close":
                bought = turned[id(t)][0] if t.role == "both" else t.quantity
                coming[key(t), t.traded][0] += bought
                coming[key(t), t.traded][1] += self.money(-t.amount * bought / t.quantity, t.currency, day_of(t))
                if t.kind == "bond":
                    coming_beside[key(t), t.traded][t.currency] -= t.amount
                    coming_beside[key(t), t.traded]["interest"] -= self.money(t.interest, t.currency, day_of(t))
                with_option[key(t), t.traded].append((t, bought / t.quantity))

        unplaced = {key(x) for x in purchases if x.deductible is not None and not x.now_at}         # from a list of an older version, which doesn't say how many shares were at each broker
        unnamed = {key(x): x.symbol for x in purchases if any(not name for name, _ in x.now_at)}         # the list has a ? for the broker -> the ticker there

        def split(until):
            """The shares held at a split change in number. What was paid for them doesn't, and neither do the purchase dates."""
            while splits and (until is None or splits[0].day < until):
                liquidate(splits[0].day)            # while the share still has its old name
                s = splits.pop(0)
                _, new = key.ends(s)
                olds = list(dict.fromkeys(key.ends(s)))
                unplaced.update([new] * bool(unplaced & {*olds}))
                unnamed.update((new, unnamed[k]) for k in olds if k in unnamed)
                held = [x for k in olds for x in book.pop(k, [])]
                quantity, ratio = sum((x[1] for x in held), ZERO), s.new_for / s.old_for
                whole = quantity * s.new_for / s.old_for
                now = round(whole - in_cash(s, quantity), 8)
                kept = now / whole if held else 1               # a fraction paid in cash leaves with its part of the price
                book[new] = sorted(([d, round(q * ratio * kept, 8), unit / ratio, cur, source, left and left / ratio, *rest] for d, q, unit, cur, source, left, *rest in held), key=lambda x: x[6])
                if held:
                    max(book[new], key=lambda x: x[1])[1] += now - sum((x[1] for x in book[new]), ZERO)
                    book[new] = [x for x in book[new] if x[1]]          # all of a small purchase can be paid in cash
                cost = sum((pool.pop(k, (ZERO, ZERO))[1] for k in olds), ZERO) * kept
                pool[new] = [sum((x[1] for x in book[new]), ZERO), cost]
                for platform in {p for p, k in short if k in olds}:
                    sold = [x for k in olds for x in short.pop((platform, k), [])]
                    short[platform, new] = sorted(([q * s.new_for / s.old_for, *rest] for q, *rest in sold), key=lambda x: x[2].traded)          # those of one day are in their order already
                turned_on.update({(platform, new): on for (platform, k), on in turned_on.items() if k in olds})

        own_price = self._own_prices(purchases, key, out) if self.choices["lots"] == "fifo" or for_each and pending else {}
        elsewhere = defaultdict(lambda: ZERO)       # (what was sold, where, where it was bought) -> shares
        unsure = defaultdict(dict)                  # security -> the purchases whose broker isn't known, where that changes what a sale takes

        def place_matters(t, lots, left):
            """The purchases without a known broker for which it matters where they were bought, because this sale would then take other shares."""
            known, unknown = (sum((x[1] for x in lots if x[7] == broker), ZERO) for broker in (t.platform, ""))
            found, here, there = [], ZERO, ZERO                 # here, there: shares known to be bought here or elsewhere, and before this purchase
            for x in lots:
                if x[7] == t.platform:
                    here += x[1]
                elif x[7]:
                    there += x[1]
                elif here < left:
                    # Bought here, it's sold right after `here`, if the older unknown ones were bought elsewhere. Bought elsewhere, it's sold after `between` too.
                    between = known - here + unknown - x[1] + there
                    if t.role == "both" or between and left < here + x[1] + between:
                        found.append(x)
            return found

        def at_broker(t, lots, left):
            """The purchases in the order in which this sale takes them. With the oldest first, that is the order at the broker who sold them.
            Shares bought elsewhere come last: they can have been moved."""
            if not self.oldest_first or not t.platform:
                return list(lots)
            if self.choices["lots"] == "fifo" and any(not x[7] for x in lots):          # with the average price it doesn't change the tax
                unsure[key(t)] |= {(x[0], x[4]): None for x in place_matters(t, lots, left)}
            here, there = [x for x in lots if x[7] in ("", t.platform)], [x for x in lots if x[7] not in ("", t.platform)]
            return here + there

        def spread(lots, kept):
            """Each purchase loses the same part of its shares, so what is left cost the average price as well."""
            held = sum((x[1] for x in lots), ZERO)
            if held:
                places = min(12, max(8, *(-x[1].as_tuple().exponent for x in lots)))            # a third of a share has no last place, and a later split makes more of what was rounded
                for lot in lots:
                    lot[1] = (lot[1] * kept / held).quantize(Decimal(1).scaleb(-places), ROUND_DOWN)      # up could leave a row below zero
                largest = max(lots, key=lambda x: x[1])
                largest[1] += kept - sum((x[1] for x in lots), ZERO)
            lots[:] = [[x[0], plain(x[1]), *x[2:]] for x in lots if x[1]]

        def carry(k):
            """The average took more or less than the shares that were sold had cost. Those that are left carry the difference, in proportion to their price."""
            parts = [paid_for(x, x[1]) for x in book[k]]
            for x, part in zip(book[k], parts, strict=True):
                x[5] = pool[k][1] * (part / sum(parts) if sum(parts) else x[1] / pool[k][0]) / x[1]

        def line(t, quantity, proceeds, status, reason, rule, decisions, sources, cost=ZERO, matches=(), amount=None):
            """A sale of the draft. `amount`: the proceeds with their currency, if they aren't what the statement prints."""
            amount, currency = amount or (t.amount if quantity == -t.quantity else t.amount * quantity / -t.quantity, t.currency)
            sale = Sale(t.symbol, day_of(t), t.market, quantity, proceeds, cost, status, [*decisions, rule], sorted(sources), reason, amount, currency, t.kind, list(matches), t.isin, key(t), listed.on(self.register, t.isin, segments(t.market), t.traded), fits(t, self.register) is not False,
                        rule in FREE and not self.marked(t)[1], t.platform)
            made.append(((key(t), t.symbol, t.traded, t.market, t.platform * (bool(t.sold_on) or status == "doubtful" and not segments(t.market)), status, reason if rule in FREE or status == "not counted" else ""), sale))         # what you marked says its own proof
            return sale

        def apart(sale, t, quantity, status, reason, rule, decisions=("sale_date", "currency")):
            """This part of a short sale counts in another way than the rest. It leaves its line and gets one of its own, so that the draft still shows it."""
            proceeds, amount = (x * quantity / sale.quantity for x in (sale.proceeds, sale.amount))
            sale.quantity, sale.proceeds, sale.amount = sale.quantity - quantity, sale.proceeds - proceeds, sale.amount - amount
            return line(t, quantity, proceeds, status, reason, rule, decisions, sale.sources, amount=(amount, sale.currency))

        def by_itself(t, quantity):
            """These bought shares aren't in the draft, so the premium of the option that was used for them can't be in their price. What you got counts by itself. Returns what to say."""
            for sold, its, contracts in written[t.link]:
                apart(its, sold, contracts * abs(t.amount) / handed[t.link] * quantity / t.quantity, *self._status(sold), ["sale_date", "currency", "cost_rate", "commissions", "used_option"])
            return " What you got for the option counts by itself." if written[t.link] else " What you paid for the option isn't deducted either." * (with_shares(t) > 0)

        def buy_back(t, day, more):
            """A purchase that closes a short position is the purchase price of that sale. `more`: the premium of an option in its price. Returns what is left of it."""
            left, sold = t.quantity, short[t.platform, key(t)]
            while left and sold:
                still, sale, first, then, premium_then = sold[0]
                used = min(left, still)
                its = then if used == still else rounded(then * used / still)          # in the shares of the day of the sale
                amount = -t.amount * used / t.quantity
                got = lambda: (self.money(first.amount, first.currency, day_of(first)) - premium_then) * its / -first.quantity
                if not sale and id(t) not in earlier:
                    what = f"{plain(used)} {t.symbol}, bought on {t.traded} for {plain(amount)} {t.currency}, closed a position whose sale was on {first.traded}. " if amount else \
                           f"{plain(used)} {t.symbol}, sold on {first.traded}, ended on {t.traded} without a payment. "
                    if by_closing:
                        status, reason, rule = self._status(first)
                        sale = line(first, its, got(), status, reason, rule, ["sale_date", "currency", "cost_rate", "commissions", "short_sale_year"], {first.source}, amount=(got(), self.rules["currency"]) if premium_then else None)
                        what += (f"The draft counts {'its premium in the price of the shares' if in_shares(t) else 'that sale'} now, because you chose “{labels['closed']}”. If your earlier return counted it already, it would be taxed twice. Then choose “{labels['sold']}”.")
                    else:
                        what += (f"The {'purchase' if amount else 'sale'} is not in the draft, because the sale belongs to an earlier return. If that return left the sale out, choose “{labels['closed']}”."
                                 + " If it counted the sale with a purchase price of zero, this purchase was never deducted." * bool(amount) + by_itself(t, used))
                    out.questions.append(Question("short sale", what, t.source))
                if in_shares(t) and (by_closing or first.traded.year == t.traded.year):           # if not, the premium was counted in the year in which you sold the option
                    premium[t.link] -= got()
                    if sale:
                        written[t.link].append((first, apart(sale, first, its, "not counted", IN_SHARES, "used_option"), its))
                elif sale:
                    paid = self.money(amount, t.currency, day) + more * used / t.quantity
                    sale.cost += paid
                    sale.matches.append(dict(day=day, quantity=used, amount=paid if more else amount, currency=self.rules["currency"] if more else t.currency, base=paid))
                    sale.sources = sorted({*sale.sources, t.source})
                left -= used
                sold[0][0] -= used
                sold[0][3] -= its
                if not sold[0][0]:
                    sold.pop(0)
            return left

        for t in sorted([*sorted(purchases, key=lambda x: x.acquired), *trades], key=lambda t: (t.since, 0, -1) if isinstance(t, Lot) else (t.traded, t.kind != "option", *order(t))):          # what an option cost is known before its shares
            since = t.since if isinstance(t, Lot) else t.traded
            split(since)
            liquidate(since)
            lots, stock, later = book[key(t)], pool[key(t)], coming[key(t), since]
            if isinstance(t, Lot):
                quantity = size[id(t)]
                lots.append([t.acquired, quantity, t.cost / quantity, t.currency, t.source,
                             None if t.deductible is None else own_price.get(id(t), self.money(t.deductible, t.deductible_currency, t.acquired)) / quantity, since, t.broker])
                interest = ZERO
                if t.interest or t.deductible_interest:         # a line that you added to the list by hand has no `deductible`
                    interest = self.money(t.interest, t.currency, t.acquired) if t.deductible is None else self.money(t.deductible_interest, t.deductible_currency, t.acquired)
                came_with[key(t), t.acquired, lots[-1][2], t.source] = t.interest / quantity, interest / quantity
                beside[key(t)][t.currency] += t.cost
                beside[key(t)]["interest"] += interest
                stock[0] += quantity
                stock[1] += paid_for(lots[-1], quantity)
                continue
            day, before, more = day_of(t), id(t) in earlier, with_shares(t)
            for x, part in with_option.pop((key(t), since), ()):            # by now the options of the day are done
                later[1] += with_shares(x) * part
            if t.used and t.kind == "option" and not t.amount and not before and not in_shares(t) and self.choices["used_option"] == "price":
                out.questions.append(Question("short sale", f"{plain(abs(t.quantity))} {t.symbol} {'was' if abs(t.quantity) == 1 else 'were'} used on {t.traded}, but no document shows the shares that you bought or sold with them. So the draft can't add the premium to "
                                              "their price. What you paid isn't deducted, and what you got counts as a gain.", t.source))
            if t.used and t.kind != "option" and t.link not in optioned and self.choices["used_option"] == "price":
                out.questions.append(Question("short sale", f"{plain(abs(t.quantity))} {t.symbol} were {'bought' if t.quantity > 0 else 'sold'} on {t.traded} with an option that was used, but no document shows that option. "
                                              "So its premium is not in their price. Add the statement that shows it.", t.source))
            if t.quantity > 0:
                bought = buy_back(t, day, more) if t.role in ("close", "both") else t.quantity
                if t.role in ("close", "both") and t.settled.year != t.traded.year and not before:
                    out.questions.append(Question("year end", f"{t.symbol} was bought back on {t.traded} and settled on {t.settled}. Decide in which year the "
                                                  f"short position was closed. The law doesn't say.{on_its_day(t)}", t.source))
                if bought and t.role == "close" and before:
                    continue
                if bought and t.role == "close":
                    what = f"{plain(bought)} {t.symbol}, bought on {t.traded} for {plain(-t.amount * bought / t.quantity)} {t.currency}, closed "
                    if sold_on := turned_on.get((t.platform, key(t))):
                        what += f"more than the app took as sold short on {sold_on}. The purchase is not in the draft. First settle the question about that sale."
                    else:
                        what += ("a position whose sale is not in these documents, for example from last year. The purchase is not in the draft. Check in which year the sale "
                                 "was declared, and add its gain or loss by hand if it is missing. If you declared the sale with a purchase price of zero, this purchase was never deducted.")
                    out.questions.append(Question("short sale", what + by_itself(t, bought), t.source))
                elif bought:
                    sold_on = turned_on.pop((t.platform, key(t)), None)
                    if t.role == "both" and bought == t.quantity:
                        out.questions.append(Question("short sale", f"The purchase of {plain(bought)} {t.symbol} on {t.traded} closed a short position and bought more. "
                                                      + (f"By the purchases on file, nothing that was sold short on {sold_on} was still open, so the app counts all of them as shares you own. That is too many. First settle the question about that sale." if sold_on else
                                                         "The sale that it closed is not in these documents, so the app counts all of them as shares you own. That is too many. Enter by hand how many you kept."), t.source))
                    lots.append([day, bought, -t.amount / t.quantity, t.currency, t.source, (self.money(-t.amount, t.currency, day) + more) / t.quantity if more else None, since, t.platform, t])
                    if t.kind == "bond":
                        interest = -self.money(t.interest, t.currency, day)
                        came_with[key(t), day, lots[-1][2], t.source] = -t.interest / t.quantity, interest / t.quantity
                        for of, sign in ((beside[key(t)], 1), (coming_beside[key(t), since], -1 if later[0] else 0)):
                            of[t.currency] -= sign * t.amount
                            of["interest"] += sign * interest
                    stock[0] += bought
                    paid = self.money(-t.amount * bought / t.quantity, t.currency, day) + more * bought / t.quantity
                    stock[1] += paid
                    if later[0]:
                        later[0] -= bought
                        later[1] -= paid
                        if key(t) in uncarried and not later[0]:
                            uncarried.remove(key(t))
                            carry(key(t))
                continue
            left, cost, sources, matches, taken = -t.quantity, ZERO, {t.source}, [], defaultdict(lambda: ZERO)         # taken: from `beside`
            opened, unknown, others = (left, ZERO, ZERO) if t.role == "open" else turned.get(id(t), (ZERO, ZERO, ZERO))         # sold without owning it, so the purchases on file stay as they are
            left -= opened
            status, reason, rule = self._freed(t, opened, before, key(t) in counted, marks, in_shares(t))
            inherited = rule == "inherited" and status == "exempt"
            here = [x for x in lots if x[7] in ("", t.platform)]
            typed, bought = [x for x in here if not x[8:]], [x for x in here if x[8:]]
            if inherited:           # not what a statement shows as bought, and not what was bought elsewhere
                owned, lots = lots, typed
                heirs[sale_id(t)][0].update(x[4] for x in bought)
                heirs[sale_id(t)][1].update(x[4] for x in typed)
            entered = [(x, x[1]) for x in lots if not x[8:]]
            bought_later = order(t) < last_bought.get((key(t), since), ())
            with_rewards = any(x[8:] and x[8].reward for x in lots)
            decisions = ["sale_date", "currency", "cost_rate", "commissions", "lots"] + ["same_day"] * (bought_later and self.choices["lots"] == "average" and not inherited)
            average = (stock[1] + later[1]) / (stock[0] + later[0]) if stock[0] else ZERO
            if self.choices["lots"] == "average":
                sources |= {x[4] for x in lots} if left else set()
                if self.choices["shares_left"] == "spread" and lots and left and not inherited:
                    held = sum((x[1] for x in lots), ZERO)
                    left, kept = plain(max(left - held, ZERO)), max(held - left, ZERO)
                    spread(lots, kept)
            for lot in at_broker(t, lots, left):
                if not left:
                    break
                used = min(left, lot[1])
                if self.choices["lots"] == "fifo" and t.platform and lot[7] not in ("", t.platform):
                    elsewhere[t.symbol, t.traded, t.platform, lot[7], t.source] += used
                paid = paid_for(lot, used)
                taken[lot[3]] += used * lot[2]
                taken["interest"] += used * came_with.get((key(t), lot[0], lot[2], lot[4]), (ZERO, ZERO))[1]
                amount, currency = (used * lot[2], lot[3]) if lot[5] is None else (paid, self.rules["currency"])
                matches.append(dict(day=lot[0], quantity=used, amount=amount, currency=currency, base=paid))
                cost += paid
                sources.add(lot[4])
                lot[1] -= used
                left -= used
            lots[:] = [x for x in lots if x[1]]
            covered = -t.quantity - opened - left
            if covered and not (inherited or before) and any(self.choices["lots"] == "average" or x[1] < had for x, had in entered):
                counted.add(key(t))
            if inherited:
                owned[:], left = [x for x in owned if x[1]], ZERO           # what isn't on file has no price to look for
            if t.role == "both":
                opened, left = opened + left, ZERO
                turned_on[t.platform, key(t)] = t.traded
                say = "The list that the app saved with an earlier return doesn't say clearly how many were at each broker. Make that return again, and use its new list." * (key(t) in unplaced)
                if unknown and not say:
                    say = f"If you know where the {plain(unknown)} without a known broker were, "
                    if key(t) in unnamed:
                        say += f"write that broker instead of ? in the column now_at of the list that the app saved, in each line of {unnamed[key(t)]}."
                    else:                   # with the oldest first a question of its own asks for it
                        say = f"{say}say it in the field or column broker of each purchase." * (self.choices["lots"] == "average")
                if others:
                    say += f"{' ' * bool(say)}You also had {plain(others)} at other brokers. If you had moved some of them to {t.platform} before that sale, fewer were sold short. The app can't know that, so work it out by hand then."
                out.questions.append(Question("short sale", (f"One sale of {t.symbol} on {t.traded} closed what you owned at {t.platform} and opened a short position. The purchases on file cover "
                                              f"{plain(covered)}{f' ({plain(unknown)} without a known broker)' * bool(unknown)}, so the app takes {f'the other {plain(opened)}' if opened else 'none'} as sold short. "
                                              + "That can't be right, because the sale opened a short position too. " * (not opened)
                                              + "Check that number: a purchase or a sale can be missing, or some shares were at another broker. " + say).rstrip(), t.source))
            if self.choices["lots"] == "average" and covered and not inherited:         # inherited shares keep their own price, so they don't change the average of the others
                cost = average * covered
                matches = [dict(day=None, quantity=covered, amount=cost, currency=self.rules["currency"], base=cost)]
                mine, soon = beside[key(t)], coming_beside[key(t), since]
                taken = {what: (mine[what] + soon[what]) * covered / (stock[0] + later[0]) for what in {*mine, *soon}}
            for what, amount in taken.items():
                beside[key(t)][what] -= amount
            stock[0] -= covered
            stock[1] = stock[1] - cost if stock[0] or later[0] else ZERO
            if for_each and covered and self.choices["lots"] == "average":
                if later[0]:                    # the purchases that come later that day are in the average too, so they carry a part of it
                    uncarried.add(key(t))
                else:
                    carry(key(t))
            if t.settled.year != t.traded.year and (not before or t.settled.year == self.rules["year"]):
                out.questions.append(Question("year end", f"{t.symbol} was sold on {t.traded} and settled on {t.settled}. Decide which "
                                              f"year it belongs to. The law only says the date of transfer.{' The draft leaves it to the earlier year.' if before else on_its_day(t)}", t.source))
            if in_shares(t):
                premium[t.link] += cost
            if before:
                if opened:
                    short[t.platform, key(t)].append([opened, None, t, opened, more])
                continue
            if t.unseen:            # amundi.finish asks about it
                continue
            if t.in_payslip:
                out.notes.append(Question("payslip_payout", f"{plain(-t.quantity)} {t.symbol} paid out on {t.traded}: taxed with your salary", t.source))
                if left:
                    out.questions.append(Question("missing purchase", f"{plain(left)} of the {plain(-t.quantity)} {t.symbol} paid out on {t.traded} have no purchase on file. "
                                                  "The tax stays the same, but the list of what you own can be wrong. Add the purchase, or correct the units.", t.source))
                continue
            if t.bought_back and t.in_payslip is None:
                out.questions.append(Question("payslip", f"{plain(-t.quantity)} {t.symbol} were paid out on {t.traded}. Did your employer tax the gain with your salary? Look for it in your payslips "
                                              "of that time, or ask the employer. If it was taxed there, it isn't taxed again here. Answer yes or no at this payout (payslip = true or false under payouts in profile.toml). "
                                              "Until then the draft counts it as a sale and shows the tax both ways.", t.source))
            if left:
                decisions.append("no_cost")
                lacks = missing[key(t)]
                lacks[0] += left
                lacks[1].add(t.source)
                lacks[2:] = None if t.bought_back else t.platform, t.symbol, lacks[4] or bought_later
            if t.kind == "bond" and not t.repaid and not self.marked(t)[0]:
                bonds.setdefault(t.symbol, set()).add(t.source)
            if t.repaid and status == "not counted":
                above, currency = self.money(t.amount, t.currency, day) - cost, self.rules["currency"]
                if t.currency != currency and {what for what, amount in taken.items() if round(amount, 6)} <= {t.currency, "interest"}:         # in the money of the bond, because a change of the exchange rate isn't interest
                    above, currency = cents(t.amount - taken.get(t.currency, ZERO)), t.currency
                    saved = [x for x in records.lots if key(x) == key(t) and x.deductible is not None]
                    if abs(sum(self.money(x.cost, x.currency, x.acquired) - self.money(x.deductible, x.deductible_currency, x.acquired) for x in saved)) > CLOSE * len(saved):
                        out.questions.append(Question("bond", f"You had sold a part of {t.symbol} in an earlier year. The file that the app saved then has the average price only in {self.rules['currency']}, so the draft works out "
                                                      f"the interest at its end from the prices of the purchases in that file. That can be too little. Work it out by hand: what you got at the end, less the average price in {t.currency}.", t.source))
                if above > 0:
                    self._on_bond(t, above, currency, self.money(above, currency, day), "bond_repaid", out)
            decisions += ["used_option"] * bool(more) + ["reward_price"] * with_rewards
            sale = line(t, -t.quantity, self.money(t.amount, t.currency, day) - more, status, reason, rule, decisions, sources, cost, matches, amount=(self.money(t.amount, t.currency, day) - more, self.rules["currency"]) if more else None)
            if t.bought_back and " " in t.symbol:           # the name of the plan is known
                sale.decisions.append("fund_plan")
            if left and (status in ("taxable", "doubtful") or t.repaid):
                out.no_purchase[t.symbol] = plain(out.no_purchase.get(t.symbol, ZERO) + left)
            if opened:
                short[t.platform, key(t)].append([opened, sale, t, opened, more])
        split(None)
        liquidate(None)
        for symbol, sources in bonds.items():
            out.questions.append(Question("bond", f"{symbol} is a bond, so the draft counts its sale as taxed. The law makes only government bonds tax-free, if they are sold on a regulated market or a growth market in the EU or the EEA. It doesn't say if that covers the bonds of other governments than the Bulgarian one. "
                                          "If you sold a government bond on such a market, you can mark the sale.", ", ".join(sorted(sources))))
        still = {id(x[8]) for held in book.values() for x in held if x[8:]}
        for t in records.trades if settling else ():
            if t.settled.year > t.traded.year and id(t) in still:
                out.questions.append(Question("year end", f"{t.symbol} was bought on {t.traded} and settled on {t.settled}, so by the day of settlement you didn't own it yet on 31 December. The law only says the date of transfer."
                                              f"{on_its_day(t)} So it is in the list of what you own.", t.source))
        for quantity, sale, t, then, _ in (x for found in short.values() for x in found if x[1]):
            what = f"{plain(quantity)} {t.symbol}, {'written' if t.kind == 'option' else 'sold short'} on {t.traded}, was still open on 31 December. "
            if by_closing:
                apart(sale, t, then, "not counted", "It was still open on 31 December, so it counts in the year in which you close it", "short_sale_year")
                what += (f"The draft leaves the sale out, because you chose “{labels['closed']}”. Keep the statements of {self.rules['year']} for your next return and add them as earlier documents, "
                         "or the sale will be missing there.")
            else:
                sale.decisions = list(dict.fromkeys([*sale.decisions, "no_cost", "short_sale_year"]))
                what += (f"The draft counts the sale this year with a purchase price of zero, so the gain is probably too high. The law doesn't say if you can declare it in the year you close it. "
                         f"If you want that, choose “{labels['closed']}”.")
            out.questions.append(Question("short sale", what, t.source))
        lines = {}
        for k, sale in made:            # sales of one day on one market are one line, but a gain and a loss never are: the form asks for the sum of each
            if not sale.quantity:           # nothing is left of a short sale whose shares all got a line of their own
                continue
            if (g := lines.setdefault((*k, sale.currency, sale.result > 0), sale)) is not sale:
                g.quantity += sale.quantity
                g.proceeds += sale.proceeds
                g.cost += sale.cost
                g.amount += sale.amount
                g.matches += sale.matches
                g.sources = sorted({*g.sources, *sale.sources})
                g.decisions = list(dict.fromkeys(g.decisions + sale.decisions))
        out.sales = list(lines.values())
        for security, lots in book.items():
            # What is still to deduct can differ from the prices in the list, so next year needs both.
            parts = [paid_for(x, x[1]) for x in lots] if self.choices["lots"] == "fifo" or for_each else []
            parts = parts if any(parts) else [x[1] for x in lots]
            whole, to_deduct = sum(parts, ZERO), pool[security][1]
            places = [(name or "?", rounded(sum(x[1] for x in its))) for name, its in groupby(now_at[security][2] if security in now_at else (), lambda x: x[0])]
            places = "; ".join(f"{name} {plain(q)}" for name, q in places if q)
            for (day, quantity, unit, currency, source, _, _, broker, *_), part in zip(lots, parts, strict=True):
                own, interest = came_with.get((security, day, unit, source), (ZERO, ZERO))
                interest = quantity * interest if self.choices["lots"] == "fifo" else beside[security]["interest"] * part / whole if whole else ZERO
                in_price = self.choices["bond_accrued"] == "price"           # the next return can choose otherwise, so the list has the interest apart
                if same(quantity, ZERO):            # splits with thirds leave a trace, which is no share
                    continue
                out.purchases_left.append(dict(symbol=key.symbol[security], isin=key.isin(security), acquired=day, quantity=plain(no_trace(quantity)), cost=cents(quantity * (unit - own * in_price)), interest=plain(round(quantity * own, 4)),
                                               currency=currency, deductible=round(to_deduct * part / whole - interest * in_price, 4) if whole else ZERO, deductible_interest=plain(round(interest, 4)),
                                               deductible_currency=self.rules["currency"], source=source, platform=key.platforms(security), broker=broker, now_at=places))
        for security, its in unsure.items():
            if its:
                out.questions.append(Question("broker", f"The app doesn't know at which broker you bought these {key.symbol[security]}: {', '.join(f'{day} in {source}' for day, source in [*its][:5])}{f' and {len(its) - 5} more' * (len(its) > 5)}. With the oldest purchase first, that decides which "
                                              "sale takes them. The draft takes them as bought where they were sold. Say at which broker it was, in the field or column broker of each purchase, also if you had only one.", next(iter(its))[1]))
        for (symbol, day, sold_at, bought_at, source), quantity in elsewhere.items():
            out.questions.append(Question("broker", f"{plain(quantity)} of the {symbol} that you sold at {sold_at} on {day} were bought at {bought_at}, by the documents on file. The draft counts them as moved to {sold_at}. "
                                          f"If you didn't move them, a purchase at {sold_at} is missing. Add it.", source))
        for security, (left, sources, platform, symbol, bought_later) in missing.items():
            sold = sum((-t.quantity for t in records.trades if key(t) == security and t.quantity < 0 and t.role != "open" and not t.in_payslip), ZERO)
            out.questions.append(Question("missing purchase", f"{plain(left)} of the {plain(sold)} {symbol} sold have no purchase on file. Their cost counts as zero until you add it. "
                                          + "What you bought later on the day of a sale doesn't count for it. " * bought_later + (came_from_elsewhere(symbol) if symbol.endswith(COIN) else look_in(records.covered, platform, self.rules["year"])), ", ".join(sorted(sources))))
        for venue in sorted({(s.venue, s.reason, s.type_fits) for s in out.sales if s.status == "doubtful" and "fund_payout" not in s.decisions}):
            its = [s for s in out.sales if (s.venue, s.reason, s.type_fits) == venue]
            shares = ", ".join(sorted({f"{s.symbol} ({s.isin})" if s.isin else s.symbol for s in its}))
            how, known, named = "", segments(venue[0]), {}
            if venue[2]:
                how = (" Enter its ISIN first, under isins in profile.toml." if not all(s.isin for s in its) else
                       " If you know where it was, for example from your broker's confirmation of the sale, enter that market under [[sold_on]] in profile.toml." if not known else
                       LOOK_UP if any(s.listed is None for s in its) else
                       " If you know where it was sold, for example from your broker's confirmation, enter that segment under market_segments." if any(s.listed for s in its) else
                       " Check the ISIN and the market in the statement.")
                if not known:
                    for its_id in {place_id(s) for s in its if s.isin}:          # one answer counts for all of these days, also for those of another question
                        found = [s for s in out.sales if place_id(s) == its_id and s.status == "doubtful" and not segments(s.venue)]
                        named[its_id] = found[-1].symbol, sorted({s.day for s in found})
            out.questions.append(Question("market", f"{shares}: sold on {venue[0] or 'an unknown venue'}. {venue[1]}. "
                                          f"Counted as taxable{'' if not venue[2] else ' until the market segment is confirmed' if known else ' until you say where that was'}.{how}",
                                          more="Look at your broker's confirmation of the sale. Brokers in the EU have to name the place there (Regulation 2017/565, article 59, paragraph 4). If it isn't there, ask your broker. "
                                          "It can also be the broker itself, or a trading facility that is no regulated or growth market. Then the sale is taxed, so pick “Outside a market”." if named else ""))
            if named:
                out.unknown_market[out.questions[-1].id] = dict(sorted(named.items()))
        self._marks(records, marks, heirs, out)
        still_short = defaultdict(lambda: ZERO)
        for (_, security), found in short.items():
            still_short[security] += sum((x[0] for x in found), ZERO)
            out.short_left += [(x[2], x[0], security) for x in found]
        return book, still_short, lacking, key

    def _holdings(self, records, book, still_short, lacking, key, out):
        listed, plans = set(), {file for _, file, _ in records.plans}
        left_out = {key(h) for h in records.holdings if h.fund} & {key.now(x) for x in self.not_companies}
        for h in records.holdings:
            if h.quantity < 0:          # sold short, so not owned
                left, all_short = still_short.get(key(h), ZERO), [x for x in records.holdings if x.quantity < 0 and key(x) == key(h)]       # on all platforms
                shown = -sum(x.quantity for x in all_short)
                if left != shown and h is all_short[0]:
                    out.questions.append(Question("short sale", f"The statement shows {plain(shown)} {h.symbol} sold short on 31 December, but the trades on file leave {plain(left)} "
                                                  "open. Check if a trade is missing, or if you sold them in an earlier year.", ", ".join(dict.fromkeys(x.source for x in all_short))))
                continue
            if key(h) in listed:        # on another platform as well
                continue
            listed.add(key(h))
            lots = book.get(key(h), [])
            on_file, owned = sum((x[1] for x in lots), ZERO), sum((x.quantity for x in records.holdings if x.quantity > 0 and key(x) == key(h)), ZERO)
            if same(on_file, owned):
                pass
            elif on_file < owned:
                out.questions.append(Question("holding", f"{plain(owned - on_file)} of the {plain(owned)} {h.symbol} owned on 31 December have no purchase on file, so the list of shares leaves them out. "
                                              + (look_in(records.covered, "", self.rules["year"]) if h.source not in plans else f"{look_in(records.covered, None, 0)} If you entered payouts, check their units."), h.source))
            else:
                out.questions.append(Question("holding", f"The purchases on file leave {plain(on_file)} {h.symbol}, but you owned {plain(owned)} on 31 December. "
                                              "A sale may be missing, or a purchase may be on file twice.", h.source))
            if key(h) in left_out:
                out.notes.append(Question("fund_units", f"{plain(owned)} units of {h.symbol}. You said that this fund isn't a company", h.source))
                continue
            if out.place(h) == HOME:
                out.notes.append(Question("bulgarian_shares", f"{plain(owned)} {h.symbol} that you own. The company is registered in Bulgaria, and Appendix 8 is for companies abroad", h.source))
                continue
            country = COUNTRY.get(out.place(h))
            if not country:
                out.no_country.setdefault(key(h), (h.name, h.symbol, h.isin, {}))[3][h.source] = None
            merged = {}
            for day, quantity, unit, currency, *_ in lots:
                m = merged.setdefault((day, currency), [ZERO, ZERO])
                m[0] += quantity
                m[1] += quantity * unit
            for (day, currency), (quantity, cost) in merged.items():
                if same(quantity, ZERO):            # as in `purchases_left`
                    continue
                out.holdings.append(dict(symbol=h.symbol, name=h.name, country=country or "?", quantity=no_trace(quantity), acquired=day,
                                         cost=cents(cost), currency=currency,
                                         cost_base=cents(self.money(cost, currency, day)),
                                         decision="holdings", fund=h.fund, source=h.source, entered=key(h) in self.countries))
        oversold = defaultdict(list)
        for t in [*(t for found in lacking.values() for t in found), *(t for t in records.oversold if key(t) not in lacking)]:
            oversold[key.today(key(t), t.traded)].append(t)
        traded = defaultdict(list)                  # also under an older name, if it changed this year
        for t in records.trades if oversold else ():
            traded[key.today(key(t), t.traded)].append(t)
        for security, found in oversold.items():
            used = traded[security]
            on_file, owned = sum((x[1] for x in book.get(security, [])), ZERO), sum((x.quantity for x in records.holdings if key(x) == security), ZERO)
            # If the statements confirm the shares left, or that none is left, no older one was still there, and the later purchases have the right price.
            confirmed = not found[0].bought_back and (security in listed or {t.platform for t in [*found, *used]} <= {*records.lists_owned})
            if confirmed and same(on_file, owned) or not (used or security in listed or on_file and not found[0].symbol.endswith(COIN) or found[0].bought_back):           # coins are in no list, so only the price of a sale can be wrong
                continue
            sold, both = defaultdict(lambda: ZERO), " and ".join
            for t in found:
                sold[t.symbol] -= t.quantity
            unsure = [*dict.fromkeys(s.symbol for s in out.sales if s.status in ("taxable", "doubtful") and s.security in {key(t) for t in used})]
            priced = unsure or [key.symbol[security]]
            wrong = "the units and their purchase price in the draft are wrong" if found[0].bought_back else f"the purchase price {f'of {both(priced)} ' * (priced != [*sold])}in the draft is wrong"
            out.questions.append(Question("missing purchase", f"{both(f'{plain(q)} {x}' for x, q in sold.items())}, sold by {max(t.traded for t in found)}, have no purchase on file. If you still owned older {both(sold)} after that, {wrong}. "
                                          + (came_from_elsewhere(found[0].symbol) if found[0].symbol.endswith(COIN) else look_in(records.covered, None if found[0].bought_back else found[0].platform, self.rules["year"])), ", ".join(sorted({t.source for t in found}))))
            out.unsure_price += unsure
        unlisted = {key(t) for t in [*records.trades, *records.earlier] if t.kind != "stock"} | {key(b) for b in records.bonds}           # the list of the form is for shares
        rest = [f"{plain(sum((x[1] for x in lots), ZERO))} {key.symbol.get(security, security)}" for security, lots in book.items() if not same(sum((x[1] for x in lots), ZERO), ZERO) and security not in listed | unlisted and not key.symbol.get(security, "").endswith(COIN)]
        if rest:
            out.questions.append(Question("holding", f"By the purchases on file you still own {', '.join(sorted(rest))}, but no statement lists them on 31 December, so the list of shares leaves them out. "
                                          "Add a statement that shows what you owned, or the missing sale."))

    def _on_bond(self, i, original, currency, amount, decision, out):
        """Interest on a bond, or what you got above its price when it was paid back. i: the Income or the Trade that shows it."""
        if self.choices["bond_interest"] == "exempt" and i.isin[:2] in EEA:
            tax = i.tax if isinstance(i, Income) else ZERO
            kept = f". The {plain(tax)} {currency} withheld abroad can't be subtracted then" * bool(tax)
            out.notes.append(Question("bond_interest", f"{plain(cents(original))} {currency} of interest on the bond {i.symbol}: tax-free, as you chose. Its ISIN starts with {i.isin[:2]}. Check in its terms that it was issued under the law of a country in the EU or the EEA{kept}", i.source))
        else:
            out.income.append(dict(platform=f"{i.platform}, {i.symbol}", code="603", original=original, currency=currency, amount=amount, decision=decision, source=i.source, bond=(i.symbol, i.isin)))

    def _bonds(self, records, out):
        """Coupons, and the interest that came with the price of a bond."""
        apart, unclear, paid = self.choices["bond_accrued"] == "interest", defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)          # paid, unclear: by bond, currency and document
        for i, decision, known in [*((x, "bond_interest" if x.code == "bond" else "bond_accrued", x.code == "bond") for x in records.income if x.code in ("bond", "bond_price")),
                                   *((Income(t.platform, "bond_price", t.interest, t.currency, t.source, t.traded, t.isin, symbol=t.symbol), "bond_accrued", True) for t in records.trades if t.interest and apart)]:
            if not (known or apart):
                out.questions.append(Question("bond", f"{plain(abs(i.amount))} {i.currency} of interest {'came' if i.amount > 0 else 'was paid'} with the price of the bond {i.symbol} on {i.on}, but the app can't tell with which trade. "
                                              f"So the draft {'counts it as interest' if i.amount > 0 else 'does not deduct it'}, although you chose to count it in the price.", i.source))
            if i.amount < 0:
                paid[i.symbol, i.currency, i.source] -= i.amount
                continue
            self._on_bond(i, i.amount, i.currency, self.money(i.amount, i.currency, i.on), decision, out)
        for x in out.income:
            if x.get("bond") and x["bond"][1][:2] not in COUNTRY:           # XS, or no ISIN
                unclear[x["bond"][0], x["currency"], x["source"]] += x["original"]
        for (symbol, currency, source), amount in paid.items():
            out.notes.append(Question("bond_accrued", f"{plain(cents(amount))} {currency} of interest that you paid with the price of the bond {symbol}. The draft doesn't deduct it", source))
        for (symbol, currency, source), amount in unclear.items():
            out.questions.append(Question("bond", f"{plain(cents(amount))} {currency} of interest on the bond {symbol} is in the draft with code 603, as taxed. If its terms say that it was issued under the law of a country in the EU or the EEA, "
                                          "this interest is tax-free. Then leave it out of Appendix 6.", source))

    def _other(self, records, out):
        end, when_added = date(self.rules["year"], 12, 31), self.choices["accrued_interest"] == "include"
        if not when_added:              # a report that doesn't show the interest added lacks nothing that counts
            out.notes += [Question(q.topic, f"Interest that was added in {end.year}: this report doesn't show it. Only what was paid out counts. Interest that is still there is taxed in the year when it's paid out", q.source)
                          for q in out.questions if q.topic == "accrued_interest"]
            out.questions = [q for q in out.questions if q.topic != "accrued_interest"]
        self._bonds(records, out)
        for i in records.income:
            if not i.amount or i.code in ("bond", "bond_price"):
                continue
            code, decision = i.code, {"601": "penalties", "603": "interest", "606": "other_income"}.get(i.code)
            if code == "late_fee":
                code, decision = self.choices["late_fees"], "late_fees"
            elif code in ("accrued", "paid_out"):       # what was paid out was added before, in this year or an earlier one, so only one of the two counts
                added, paid = (sum((x.amount for x in records.income if (x.code, x.source, x.platform, x.currency) == (kind, i.source, i.platform, i.currency)), ZERO) for kind in ("accrued", "paid_out"))
                if code == "accrued" and not when_added:
                    out.notes.append(Question("accrued_interest", f"{plain(i.amount)} {i.currency} of interest that {i.platform} added in {end.year}. Only what was paid out counts, {plain(paid)} {i.currency} by this document. "
                                              "Interest that is still there is taxed in the year when it's paid out", i.source))
                elif code == "paid_out" and (when_added or added != paid):          # else both ways give the same and nothing is left out
                    unit = f"{i.currency} added in {end.year}"
                    text = f"{i.platform} paid out {plain(i.amount)} {i.currency} of interest in {end.year}. It was added in {end.year} or before"
                    if when_added:
                        text += f", so the draft counts only the {plain(added)} {unit}." + " If your earlier returns counted interest only when it was withdrawn, choose “counted when withdrawn”." * (added != paid)
                        text += f" Compare the {plain(added)} {i.currency} with the platform's list of daily interest, because the tax report doesn't say if it still includes interest that was also paid out in {end.year}. If the list shows more, enter the difference yourself, with code 603."
                    else:
                        text += f", and the draft counts all of it, but not the {plain(added)} {unit}." + " If your earlier returns counted interest when it was added, a part is taxed twice. Then choose “counted now”."
                    out.questions.append(Question("accrued_interest", text, i.source))
                if when_added == (code == "paid_out"):
                    continue
                code, decision = "603", "accrued_interest"
            elif code == "fund":
                if self.choices["fund_income"] == self.rules["dividend_code"]:
                    if i.on is None and i.currency not in ("EUR", "BGN"):
                        out.questions.append(Question("dividend rate", f"{i.platform}: income in {i.currency} has no date, so the rate of 31 December is used.", i.source))
                    out.fund_dividends.append(Dividend(i.platform, i.isin, i.platform, i.on or end, i.amount, ZERO, i.currency, i.source))
                    continue
                code, decision = "603", "fund_income"
            elif code == "notes":
                if self.choices["note_interest"] == "exempt":
                    kept = f". The {plain(i.tax)} {i.currency} withheld abroad can't be subtracted then" * bool(i.tax)
                    out.notes.append(Question("note_interest", f"{plain(i.amount)} {i.currency} of interest on Notes from {i.platform}: tax-free, as you chose{kept}", i.source))
                    continue
                code, decision = "603", "note_interest"
            elif code == "staking":
                code, decision = self.choices["staking"], "staking"
            elif code == "free_coins":
                if self.choices["free_coins"] == "sale":
                    out.notes.append(Question("free_coins", f"{plain(i.amount)} {i.currency} of coins that you got for nothing from {i.platform}. Only their sale is taxed, as you chose, with a purchase price of zero", i.source))
                    continue
                code, decision = "606", "free_coins"
            if i.on is None and i.currency not in ("EUR", "BGN"):
                out.questions.append(Question("rate", f"{i.platform}: income in {i.currency} has no date, so the "
                                              "rate of 31 December is used.", i.source))
            out.income.append(dict(platform=i.platform, code=code, original=i.amount, currency=i.currency,
                                   amount=self.money(i.amount, i.currency, self._day(i, i.on) if i.on else end),
                                   decision=decision, source=i.source))
        for g in records.gains:
            if g.currency not in ("EUR", "BGN") and (g.gains or g.losses and self.choices["p2p_gains"] == "508"):
                out.questions.append(Question("rate", f"{g.platform}: gains and losses from sold loans in {g.currency} have no date, so the rate of 31 December is used. With the rate of each day the tax can differ.", g.source))
            if self.choices["p2p_gains"] == "606":
                if g.gains:
                    out.income.append(dict(platform=f"{g.platform}, sales of loans", code="606", original=g.gains, currency=g.currency,
                                           amount=self.money(g.gains, g.currency, end), decision="p2p_gains", source=g.source))
                continue
            out.platform_gains.append(dict(platform=g.platform, currency=g.currency, net=g.gains - g.losses, gains=self.money(g.gains, g.currency, end),
                                           losses=self.money(g.losses, g.currency, end),
                                           decision="p2p_gains", source=g.source))
            if g.gains or g.losses:
                out.questions.append(Question("loan prices", f"{g.platform} shows only the gains ({g.gains} {g.currency}) and losses ({g.losses} {g.currency}) from sold loans, not their prices. The draft puts the gains in the place "
                                              "of the sale price and the losses in the place of the purchase price, so the difference stays the same. The form asks for the real totals. Take them from the platform's "
                                              "list of transactions, and write them in Appendix 5, table 2, code 508, in place of these. Check there that the loans were sold. "
                                              "A loan that you bought below its value and that was then repaid wasn't sold, so its gain may belong under code 606.", g.source))

    def _interest_credit(self, records, out):
        """Foreign tax on interest, set against the Bulgarian tax on interest from the same country."""
        end, rate, rows = date(self.rules["year"], 12, 31), Decimal(self.rules["income_tax_rate"]), {}
        treaties = {t["country"]: t for t in _table("interest_treaties.csv")}
        for i in records.income:
            if i.code == "notes" and self.choices["note_interest"] == "exempt" or i.code == "bond" and self.choices["bond_interest"] == "exempt" and i.isin[:2] in EEA:
                continue                            # no Bulgarian tax that it could lower
            if not i.country or i.code not in ("603", "notes", "bond"):
                if i.tax:
                    out.questions.append(Question("foreign tax", f"{i.platform}: {i.tax} {i.currency} of foreign tax is not credited. The app credits only tax on interest "
                                                  "(603) with a known country.", i.source))
                continue
            row = rows.setdefault(i.country, dict(country=i.country, income=ZERO, foreign_tax=ZERO, within_treaty=ZERO, sources=[]))
            euro = lambda x: self.money(x, i.currency, self._day(i, i.on) if i.on else end)
            row["income"] += euro(i.amount)
            row["foreign_tax"] += euro(i.tax)
            if i.tax and i.country in treaties:
                row["within_treaty"] += min(euro(i.tax), euro(i.taxed) * Decimal(treaties[i.country]["rate"]) / 100)
            if i.source not in row["sources"]:
                row["sources"].append(i.source)
        paid, abroad = sum(self.own_health["income"]), [r for country, r in rows.items() if r["foreign_tax"] and Decimal(treaties.get(country, {}).get("rate", 0))]
        taxed = sum((max(r["income"], ZERO) for r in abroad), ZERO) if self.choices["own_health_credit"] == "abroad" else sum((i["amount"] for i in out.income), ZERO)
        left = max(1 - paid / taxed, ZERO) if taxed else ZERO          # the part of this interest that is taxed after your own health contributions
        for country, row in rows.items():
            if not row["foreign_tax"]:
                continue
            if country not in treaties:
                out.questions.append(Question("foreign tax", f"{cents(row['foreign_tax'])} {out.currency} of tax on interest was withheld in {COUNTRY.get(country, country)}. The app "
                                              "has no treaty rate for that country, so the tax is not credited and the tax in the draft may be too high. If there is no treaty with it, "
                                              "чл. 76 lets you subtract it, up to the Bulgarian tax on that interest.", ", ".join(row["sources"])))
                continue
            treaty = treaties[country]
            row |= {k: cents(row[k]) for k in ("income", "foreign_tax", "within_treaty")}
            row |= dict(name=treaty["name"], treaty_rate=treaty["rate"], treaty=treaty, bulgarian_tax=cents(max(row["income"], ZERO) * left * rate))          # an amount that you typed in can make this interest less than zero
            if not Decimal(treaty["rate"]):         # no choice here: the other country had no right to any of it
                out.questions.append(Question("foreign tax", f"{row['foreign_tax']} {out.currency} of tax on interest was withheld in {treaty['name']}, but the treaty lets only Bulgaria tax it. "
                                              "It is not credited. You can ask that country for it back.", ", ".join(row["sources"])))
                continue
            row["counted"] = row["within_treaty"] if self.choices["interest_credit"] == "treaty" else row["foreign_tax"]
            row["credit"] = min(row["counted"], row["bulgarian_tax"])
            out.credits.append(row)

    def _lent(self, records, out):
        """Loans that you gave have a list of their own in the return, above these limits."""
        if records.lent:
            year, unit = self.rules["year"], out.currency
            in_year, in_all = (Decimal(self.rules[x]) for x in ("lent_in_year", "lent_in_all"))
            out.questions.append(Question("loans_given", f"You put money into {', '.join(dict.fromkeys(x[0] for x in records.lent))}. The return has a list of loans you gave, Appendix 11. Fill it in yourself in two cases. You lent more than {in_year:,} {unit} "
                                          f"in {year}, and a part of it wasn't paid back by 31 December. Or more than {in_all:,} {unit} of what you lent since {year - 5} wasn't paid back by then. Count all loans together, also to people you know. "
                                          "If the platform sold you a claim of a lender, NAP calls that a purchase, not a loan. The platform's terms say what you have.", ", ".join(dict.fromkeys(x[1] for x in records.lent))))

    def _dividends(self, records, key, out):
        rate, rows, treaties = Decimal(self.rules["dividend_tax_rate"]), {}, {t["country"]: t for t in _table("dividend_treaties.csv")}
        limits, shares = {t["country"]: t["rate"] for t in _table("dividend_limits.csv")}, {}         # what other companies from the country can use, by row
        everything = [*records.dividends, *out.fund_dividends]
        abroad = [d for d in everything if out.place(d) != HOME]
        for x in withheld.asked(abroad):
            d = x.first
            how = f". The file shows no foreign tax. Compare this with the {d.platform} app. If some was withheld, enter it, and if there was none, enter 0" if d.says_none else \
                ", after foreign tax. The Revolut app shows the tax in the details of each dividend. Enter it" if d.isin.startswith("US") else \
                ". Compare this with the details of each dividend in the Revolut app. If it is what was left after foreign tax, enter that tax, and if there was none, enter 0"
            q = Question("dividend tax", f"{x.symbol}: {x.paid}{how} under [foreign_tax] in profile.toml. "
                         + (x.unclear or "Or add Revolut's profit and loss statement as a CSV, which has the tax." * (not d.says_none)), d.source)
            out.questions.append(q)
            out.unknown_tax[q.id] = x
        for d in everything:
            if out.place(d) == HOME:
                out.notes.append(Question("bulgarian_dividends", f"{plain(d.gross)} {d.currency} that {d.symbol} paid on {d.paid}. The company is registered in Bulgaria, so it withholds the tax itself", d.source))
        for d in abroad:
            place = out.place(d)
            share, treaty = d.liquidating and self.choices["liquidating_payment"] == "liquidation", treaties.get(place)
            if place not in COUNTRY:
                out.no_country.setdefault(key(d), (d.payer, d.symbol, d.isin, {}))[3][d.source] = None
            its = d.isin or d.symbol, share or bool(treaty and d.liquidating)
            row = rows.setdefault(its, dict(payer=d.payer, country=COUNTRY.get(place, "?"),
                                  code="8142" if share else self.rules["dividend_code"], cost=ZERO, gross=ZERO, foreign_tax=ZERO, decision=["dividend", "dividend_credit", "dividend_method"], source=d.source, tax_known=True,
                                  treaty=treaty, entered=key(d) in self.countries))
            gross, tax = (self.money(x, d.currency, self._day(d, d.paid)) for x in (d.gross, d.tax))
            row["gross"], row["foreign_tax"] = row["gross"] + gross, row["foreign_tax"] + tax
            limit = limits.get(place)                                   # none without a treaty, and "" where the table says that others can't use the tax
            if place in COUNTRY and limit != "" and not treaty:
                x = shares.setdefault(its, dict(country=place, counts=ZERO, most=ZERO, corrected=False))
                most = tax if limit is None else gross * Decimal(limit) / 100
                x["counts"], x["most"], x["corrected"] = x["counts"] + min(tax, most), x["most"] + most, x["corrected"] or limit is not None and (gross <= 0 or tax < 0)
            row["tax_known"] &= not d.after_tax
            for name, applies in (("liquidating_payment", d.liquidating), ("fund_income", any(d is x for x in out.fund_dividends))):
                if applies and name not in row["decision"]:
                    row["decision"].append(name)
        for (security, _), row in rows.items():
            if row["code"] == "8142":
                row["cost"] = cents(out.liquidation_cost.get(security, ZERO))
            row["gross"], row["foreign_tax"] = cents(row["gross"]), cents(row["foreign_tax"])
            due = cents(max(row["gross"] - row["cost"], ZERO) * rate)
            row["method"], row["allowed_credit"], due = self._by_treaty(row, due, out) if row["treaty"] else ("1", due, due) if row["foreign_tax"] else ("3", ZERO, due)
            row["credit"] = cents(max(min(row["allowed_credit"], row["foreign_tax"]), ZERO))
            row["due"] = due - row["credit"]
            out.dividends.append(row)
        if self.choices["dividend_limit"] == "country":
            self._limit_by_country({k: x for k, x in shares.items() if rows[k]["tax_known"] and "liquidating_payment" not in rows[k]["decision"]}, rows, out)

    @staticmethod
    def _limit_by_country(shares, rows, out):
        """What one company's country took above the Bulgarian tax also covers the tax on the other companies from there."""
        for country in dict.fromkeys(x["country"] for x in shares.values()):
            here = [(rows[k], x) for k, x in shares.items() if x["country"] == country]
            own, counts, unsure = sum(row["credit"] for row, _ in here), ZERO, []
            for row, x in here:
                if x["corrected"]:                  # which payment was corrected isn't known, so it gives nothing to others
                    counts += min(row["foreign_tax"], row["credit"])
                    if min(row["foreign_tax"], cents(x["most"])) > row["credit"]:
                        unsure.append(row)
                else:
                    counts += cents(x["counts"])
            left = counts - own
            for row, _ in here:
                if (used := min(left, row["due"])) > 0:
                    left -= used
                    row["method"], row["allowed_credit"], row["decision"][1] = "1", row["credit"] + row["due"], "dividend_limit"
                    row["credit"], row["due"] = row["credit"] + used, row["due"] - used
            if (moved := sum(row["credit"] for row, _ in here) - own) > 0:
                out.shared_credit.append(dict(country=here[0][0]["country"], paid=sum(row["foreign_tax"] for row, _ in here), counts=counts, own=own, moved=moved))
            if any(row["due"] for row, _ in here):
                out.questions += [Question("foreign tax", f"{row['payer']}: a dividend or the foreign tax on it was corrected later, so the app can't tell how much of the tax on each payment "
                                           "the tax treaty allows. Here the tax covers only the dividends of the same company, so the tax in the draft may be too high.", row["source"]) for row in unsure]

    def _by_treaty(self, row, due, out):
        """(method, allowed credit, Bulgarian tax) of dividends from a country whose treaty doesn't let you simply subtract its tax."""
        treaty = row["treaty"]
        row["decision"][1] = "dividend_treaty"
        if "liquidating_payment" in row["decision"]:
            out.questions.append(Question("foreign tax", f"{row['payer']}: the treaty with {row['country']} has its own rule for dividends. The app doesn't know if a liquidating payment is one for the treaty, "
                                          f"so the draft doesn't use that rule for it and subtracts no foreign tax. Check {treaty['article']} of the treaty.", row["source"]))
        elif treaty["credit"] == "exempt":
            return "2", ZERO, ZERO
        elif treaty["credit"] == "unclear":
            row["decision"].append("malta_dividends")
            if row["foreign_tax"] and self.choices["malta_dividends"] == "credit":
                return "1", due, due
        elif row["foreign_tax"] > 0:
            out.questions.append(Question("foreign tax", f"{row['foreign_tax']} {out.currency} of tax on dividends was withheld in {row['country']}, but the treaty lets only Bulgaria tax them. "
                                          "It is not subtracted. You can ask that country for it back.", row["source"]))
        return "3", ZERO, due

    def _totals(self, out, statuses):
        r = self.rules
        sales = [s for s in out.sales if s.status in statuses]
        t = {}
        # Each code has a row of its own in the form. Platforms that report only yearly gains and losses enter them as sale price and purchase price.
        for names, its, loans in ((("sale_price", "cost", "gains", "losses"), [s for s in sales if s.kind != "crypto"], out.platform_gains), (("crypto_price", "crypto_cost", "crypto_gains", "crypto_losses"), [s for s in sales if s.kind == "crypto"], [])):
            more, less = (sum((g[k] for g in loans), ZERO) for k in ("gains", "losses"))
            row = sum((s.proceeds for s in its), more), sum((s.cost for s in its), less), sum((s.result for s in its if s.result > 0), more), sum((-s.result for s in its if s.result < 0), less)
            t |= zip(names, map(cents, row), strict=True)
        t["all_gains"], t["all_losses"] = t["gains"] + t["crypto_gains"], t["losses"] + t["crypto_losses"]
        net = max(t["all_gains"] - t["all_losses"], ZERO)
        costs = cents(net * Decimal(r["sale_cost_rate"]))
        t |= dict(net_sales=cents(net), sale_costs=costs, taxable_sales=net - costs)
        for code in APPENDIX_6:
            t[code] = cents(sum((i["amount"] for i in out.income if i["code"] == code), ZERO))
        t["other_income"] = sum(t[code] for code in APPENDIX_6)
        t["employment"] = Decimal(str(self.employment.get("taxable", 0)))
        t["sales_health"], t["income_health"] = (cents(sum(self.own_health[part])) for part in ("sales", "income"))
        t["sales_base"], t["income_base"] = max(t["taxable_sales"] - t["sales_health"], ZERO), max(t["other_income"] - t["income_health"], ZERO)
        t["base"] = t["employment"] + t["sales_base"] + t["income_base"]
        t["reliefs"] = cents(Decimal(str(self.reliefs.get("amount", 0))))
        t["after_reliefs"] = max(t["base"] - t["reliefs"], ZERO)        # as the form says
        t["tax"] = cents(t["after_reliefs"] * Decimal(r["income_tax_rate"]))
        t["without_cash"] = min(cents(t["tax"] * Decimal(r["without_cash_rate"])), Decimal(r["without_cash_cap"])) if self.reliefs.get("paid_without_cash") else ZERO
        t["withheld"] = Decimal(str(self.employment.get("tax_withheld", 0)))
        t["foreign_credit"] = min(sum((c["credit"] for c in out.credits), ZERO), t["tax"] - t["without_cash"])
        t["left_to_pay"] = t["tax"] - t["without_cash"] - t["foreign_credit"] - t["withheld"]
        t["discount"] = min(cents(max(t["left_to_pay"], ZERO) * Decimal(r["discount_rate"])), Decimal(r["discount_cap"]))
        # To a full euro, downwards, as in the example of the form: 1000.95 becomes 1000
        t["due"], t["due_late"] = ((t["left_to_pay"] - x).quantize(Decimal(1), ROUND_DOWN) for x in (t["discount"], ZERO))
        t["dividend_tax_due"] = sum((d["due"] for d in out.dividends), ZERO)
        return t
