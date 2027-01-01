"""What the readers produce and the engine consumes. Every record names its source document."""
import hashlib
from copy import copy
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

TIMED = 10**6
COIN = " (crypto)"           # after the symbol of a coin, because a share can have the same one. It also tells a purchase of coins that you typed in
CENT = Decimal("0.01")


def cents(x):
    return x.quantize(CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Trade:
    platform: str
    symbol: str
    kind: str            # "stock", "option", "bond" or "crypto"
    traded: date
    settled: date
    venue: str           # execution venue as printed, "" when none
    quantity: Decimal    # negative for a sale
    amount: Decimal      # positive cash for a sale, negative for a purchase, without commission
    currency: str
    source: str
    isin: str = ""
    seq: int = 0         # its place on the day. With the time that the statement prints it is TIMED or more, see `place` in readers/ibkr.py
    expired: bool = False   # an option that ended without being used or sold
    sec_type: str = ""   # as printed by the platform, for example COMMON or ETF
    delisted: bool = False  # shares the platform removed without paying for them
    bought_back: bool = False   # units that their own fund took back and paid out
    role: str = ""       # "open", "close" or "both", when the platform prints it. A sale that opens is a short sale or a written option
    in_payslip: bool | None = None      # if the employer taxed such a payout with your salary. None: you didn't say
    unseen: bool = False    # no document shows such a payout itself, only that the units are gone. `traded` is the day of that document
    old_shares: bool = False    # made on the day of a split, but before it, by the times in the same file
    row: int = 0         # where it is in the file, if that is a table
    ref: str = ""        # the platform's own number of this trade, if it has one
    sold: date | None = None    # of a purchase that a file shows only because all or a part of it was sold later: that day. `quantity` is what was sold, in the shares of that day
    used: str = ""       # of an option that was exercised or assigned: which shares changed hands at what price. The trade in these shares has the same text. "" for every other trade

    interest: Decimal = Decimal(0)      # of a bond: the interest that came with the price, above zero if you got it. `amount` doesn't include it
    repaid: bool = False    # a bond that was paid back at its end
    sold_on: str = ""       # the market that you entered, because the statement doesn't show it
    local: date | None = None   # the day in Bulgaria at the time that the statement prints, if it is another one than `traded`
    account: int = 0     # which account of its document, if that covers several. The codes in `role` are about what one account had
    reward: str = ""     # of coins that you got without buying them: "staking" or "free_coins". `amount` is their value on that day

    @property
    def market(self):
        return self.sold_on or self.venue

    @property
    def link(self):
        """The same for an option that was used and for the trade in its shares."""
        return self.platform, self.traded, self.used


@dataclass(frozen=True)
class Lot:
    """A purchase made before the first statement supplied for this year."""
    symbol: str
    acquired: date
    quantity: Decimal
    cost: Decimal
    currency: str
    source: str
    deductible: Decimal | None = None      # what later sales may still deduct, when earlier sales make it differ from the cost
    deductible_currency: str = ""
    isin: str = ""
    platform: str = ""       # where the ticker means this share, if that is known. It can be more than one
    owned: date | None = None       # a day on which it was already owned, if `acquired` is the later one when the purchase was settled
    broker: str = ""         # where it was bought, if that is known
    interest: Decimal = Decimal(0)      # of a bond: interest that was paid with the price of these. `cost` doesn't include it
    deductible_interest: Decimal = Decimal(0)         # what later sales can deduct of that, in `deductible_currency`. `deductible` doesn't include it
    now_at: tuple = ()       # ((broker, shares), ...) in the order of purchase: where all shares of this security were when the year began. `broker` can't say it, because with the average price a sale takes a part of every purchase


    @property
    def since(self):
        """The day that decides if it came before a sale or a split."""
        return min(self.acquired, self.owned or self.acquired)


APPENDIX_6 = "601", "603", "606"         # the codes of penalties, interest and other income in Appendix 6 that the app knows
OPEN_INCOME = "late_fee", "accrued", "paid_out", "fund", "notes", "bond", "staking", "free_coins"         # what one of your choices decides


@dataclass(frozen=True)
class Income:
    platform: str
    code: str            # one of these. Or bond_price: interest that came with the price of a bond, if it isn't known with which trade
    amount: Decimal
    currency: str
    source: str
    on: date | None = None
    isin: str = ""
    tax: Decimal = Decimal(0)       # withheld abroad
    taxed: Decimal = Decimal(0)     # the part of the amount from which it was withheld
    country: str = ""               # code of the country that withheld it
    symbol: str = ""                # the bond that paid it
    rows: tuple = ()                # (time, amount) of each row that it adds up, if the statement has them. Two files with the same sum and other rows don't show the same
    local: date | None = None       # the day in Bulgaria at that time, if it is another one than `on`


@dataclass(frozen=True)
class Gain:
    """Yearly gains and losses that a platform reports only as totals."""
    platform: str
    gains: Decimal
    losses: Decimal
    currency: str
    source: str


@dataclass(frozen=True)
class Dividend:
    symbol: str
    isin: str
    payer: str
    paid: date
    gross: Decimal
    tax: Decimal
    currency: str
    source: str
    liquidating: bool = False   # paid by a company that may be closing down
    after_tax: bool = False     # `gross` is what was left after foreign tax, and the statement doesn't show the tax
    says_none: bool = False     # `after_tax`, from a file that has a place for the tax but shows none there
    platform: str = ""
    unclear: str = ""           # why a file that has the tax doesn't say it for this one
    named: str = ""             # the country that the statement names, where it isn't the one of the ISIN. "?" for an ADR or a GDR: a bank issued it for shares of another company
    local: date | None = None   # the day in Bulgaria at that time, if it is another one than `paid`


@dataclass(frozen=True)
class Withheld:
    """A dividend in a file that is read only for the foreign tax. The dividend itself comes from the account statement."""
    symbol: str
    isin: str
    payer: str
    paid: date
    gross: Decimal              # before the tax
    tax: Decimal
    currency: str               # can be another one than that of the dividend
    source: str
    row: int = 0
    named: str = ""             # as in Dividend


@dataclass(frozen=True)
class Holding:
    symbol: str
    isin: str
    name: str
    quantity: Decimal
    currency: str
    source: str
    fund: bool = False
    country: str = ""    # country code, when there is no ISIN to take it from
    platform: str = ""
    named: str = ""      # as in Dividend


@dataclass(frozen=True)
class Split:
    """`old_for` old shares became `new_for` new ones after the close of that day. The total price paid stays the same."""
    day: date
    old: tuple              # ISIN and symbol
    new: tuple
    new_for: Decimal
    old_for: Decimal
    before: Decimal         # shares taken away
    after: Decimal          # new shares received. A missing fraction of one is paid in cash
    source: str
    platforms: tuple = ()   # whose shares `before` counts, if that is known. The split itself covers every share, wherever it is
    counted: bool = True    # False: the file starts later than the account, so it can lack some of the shares that were split
    printed: bool = False   # the file prints this ratio, and a real one has shown how. Otherwise it's worked out from the numbers of shares, and those can lack a purchase or a part that was paid in cash


@dataclass(frozen=True)
class Filed:
    """A line of the list of shares in a filed return. It doesn't say which share it is."""
    name: str               # as in the form, for example "Акции 1"
    country: str
    quantity: Decimal
    acquired: date          # people who add several purchases into one line can write any day
    paid: Decimal           # in a currency that the form doesn't name
    leva: Decimal
    source: str

    @property
    def id(self):
        """Stays the same while the line does, so that an answer about it can't end up at another one."""
        return f"{self.name}|{self.country}|{self.quantity}|{self.leva}"


@dataclass(frozen=True)
class Salary:
    """An employer's certificate of income."""
    employers: tuple        # ((number of the employer, income, contributions, tax withheld during the year), ...)
    withheld: Decimal       # with what was taken or given back in January
    reliefs: tuple          # ((row, amount), ...) of what the employer took off as reliefs
    main: bool              # from the main employer on 31 December, who can also list the others
    donations: Decimal      # that another employer took from the salary, without a relief for them
    source: str

    @property
    def base(self):
        return sum((income - paid for _, income, paid, _ in self.employers), Decimal(0))


@dataclass(frozen=True)
class Question:
    """Something the app will not decide by itself."""
    topic: str
    text: str
    source: str = ""
    more: str = ""              # what explains it, in a closed line
    answers: tuple = ()         # (answer, what is still to do after it). With nothing to do, the answer settles the question
    lacks: str = ""             # what the list of shares doesn't have because of it, for the guide to NAP's form

    @property
    def id(self):
        """Stays the same while the wording and the figures do, so a changed figure opens the question again."""
        return hashlib.sha256(f"{self.topic}|{self.text}|{self.source}".encode()).hexdigest()[:16]


@dataclass
class Records:
    trades: list = field(default_factory=list)
    earlier: list = field(default_factory=list)    # trades of earlier years: they only decide what the year starts with
    lots: list = field(default_factory=list)
    income: list = field(default_factory=list)
    gains: list = field(default_factory=list)
    dividends: list = field(default_factory=list)
    withheld: list = field(default_factory=list)   # the foreign tax of dividends that another statement shows after it
    holdings: list = field(default_factory=list)
    bonds: list = field(default_factory=list)      # the bonds that a statement lists on 31 December, each as a Holding. They aren't in the list of the form
    splits: list = field(default_factory=list)
    questions: list = field(default_factory=list)
    notes: list = field(default_factory=list)      # left out of the draft on purpose
    names: dict = field(default_factory=dict)      # symbol -> company name
    oversold: list = field(default_factory=list)   # earlier sales of more than the documents show as bought, with only the missing part as the quantity
    covered: list = field(default_factory=list)    # (platform, year) for each year whose trades are on file
    accounts: dict = field(default_factory=dict)   # file -> number of the account, if the statement prints it
    types: dict = field(default_factory=dict)      # file -> type of the document
    ends: dict = field(default_factory=dict)       # file -> its last day, if that is before the year ends
    lists_owned: list = field(default_factory=list)    # platforms whose statement lists the shares owned on 31 December, so that a share it leaves out was not owned

    handed: dict = field(default_factory=dict)     # an option that was used in an earlier year (Trade.link) -> the amount of the trades in its shares, also of those that are gone. A split doesn't change it
    lent: list = field(default_factory=list)       # (platform, file) for each statement of a lending platform
    plans: list = field(default_factory=list)      # (day, file, ((plan, units), ...)) from each yearly statement of an employee plan. A plan that it leaves out has no units left

    filed: list = field(default_factory=list)      # the lines of last year's filed return
    salaries: list = field(default_factory=list)

    key: object = None         # which symbols and ISINs are one security, once all years are together

    def copy(self):
        return Records(**{k: copy(v) for k, v in vars(self).items()})

    def add(self, other):
        for name in self.__dataclass_fields__.keys() - {"key"}:
            mine, theirs = getattr(self, name), getattr(other, name)
            mine.update(theirs) if isinstance(mine, dict) else mine.extend(theirs)
        return self
