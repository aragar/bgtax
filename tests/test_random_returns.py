"""Rules that must hold for every return. hypothesis makes up the returns, all of them invented.

A quick set runs with the other tests. A larger one: python -m pytest tests/test_random_returns.py --hypothesis-profile=long
The quick set is always the same for one version of hypothesis. The larger one makes up new returns each time, and --hypothesis-seed=1 (or another
number) repeats a run: the same number gives the same returns.
hypothesis cuts a failing return down to the smallest one that still fails and prints it. Turn that into a normal test
with a figure worked out by hand, and file an issue if a figure is wrong.

What the returns leave out, because the rule doesn't hold there or the app only asks:
- Sales without a purchase on file. The app counts them with a price of zero and asks.
- Splits that leave a fraction. It is paid in cash and takes its part of the price with it.
- Two purchases of one share on one day from before the year. Their order in the file decides which one is the oldest.
- What needs its own tests with a figure: which purchases the shares that are left come from (the choice shares_left), a purchase that closes a short sale from last year, a written option that expires, trades
  without the broker's code for opening and closing, several brokers, a new ticker or ISIN after a split, trades around New Year,
  a salary, income without a date, foreign tax on interest, and purchases from statements of earlier years.
The rules compare a return with itself or with sums of what went in. They can't tell if a rate from the law is right.
"""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import assume, given
from hypothesis import strategies as st

from bgtax.engine import Engine, load_rules
from bgtax.history import merge
from bgtax.model import TIMED, Dividend, Gain, Holding, Income, Lot, Records, Split, Trade
from bgtax.rates import Rates
from test_history import saved

RULES, FIRST = load_rules(2026), date(2026, 1, 5)
RATES = Rates([dict(date=str(date(2025, 12, 28) + timedelta(days=n)), base="EUR", quote=currency, units="1", rate=str(D(low + n % 37) / 100))
               for currency, low in (("USD", 100), ("PLN", 400)) for n in range(370)] +
              [dict(date=f"{year}-01-02", base="EUR", quote=currency, units="1", rate=rate) for year in (2020, 2021) for currency, rate in (("USD", "1.20"), ("PLN", "4.40"))])
CURRENCIES = st.sampled_from(["EUR", "USD", "PLN", "BGN"])
CHOICES = st.fixed_dictionaries({name: st.sampled_from(sorted(c["options"])) for name, c in RULES["choices"].items()})
PRICE = st.integers(1, 5000).map(lambda n: D(n) / 100)
COUNT = st.integers(1, 20).map(lambda n: D(2 * n))      # even, so that a trade can be cut in half
MARKETS = {"XETA": "exempt", "XETB": "taxable", None: "doubtful"}


def role(held, quantity):
    """What the broker prints: whether a trade opens a position, closes one, or both."""
    if held * quantity >= 0:
        return "open"
    return "close" if abs(quantity) <= abs(held) else "both"


@st.composite
def security(draw, n):
    """The purchases, trades, splits and dividends of one security, and how many are held at the end (below zero: sold short)."""
    symbol, isin, currency = f"T{n}", f"US0000TEST0{n}", draw(CURRENCIES)
    kind, venue = draw(st.sampled_from([("stock", "NYSE"), ("stock", "IBIS"), ("option", "CBOE")]))
    lots = [Lot(symbol, date(2020 + i, 1, 2), q, q * draw(PRICE), draw(CURRENCIES), "old", isin=isin) for i, q in enumerate(draw(st.lists(COUNT, max_size=2)))]
    timed = draw(st.sampled_from([1, TIMED]))           # if the statement prints the times
    held, day, trades, splits, dividends = sum((x.quantity for x in lots), D(0)), FIRST, [], [], []
    for seq in range(draw(st.integers(2, 7))):
        # Several things can happen on one day, but a split comes after the close.
        day += timedelta(days=draw(st.sampled_from([1, 7, 30] if splits and splits[-1].day == day else [0, 0, 1, 7, 30])))
        what = draw(st.sampled_from(["buy", "buy", "sell", "sell", "end", "split", "dividend", "dividend"]))
        if what in ("buy", "sell") or what == "end" and held:
            q = -held if what == "end" else draw(COUNT) * (1 if what == "buy" else -1)        # "end": back to none, owned or short
            trades.append(Trade("Interactive Brokers", symbol, kind, day, day + timedelta(days=2), venue, q, -q * draw(PRICE), currency, "t", isin, seq * timed + timed, False, "COMMON", role=role(held, q)))
            held += q
        elif kind == "stock" and what == "split":
            new, old = draw(st.sampled_from([(2, 1), (3, 1), (1, 2), (1, 2), (1, 10)]))
            if held * new % old == 0:
                before = max(held, D(0))
                splits.append(Split(day, (isin, symbol), (isin, symbol), D(new), D(old), before, before * new / old, "s"))
                held = held * new / old
        elif kind == "stock" and what == "dividend":
            gross = draw(PRICE)
            dividends.append(Dividend(symbol, isin, symbol, day, gross, gross * draw(st.sampled_from([0, 2, 15, 30])) / 100, currency, "d", draw(st.booleans())))
    if held > 0 and draw(st.booleans()):        # an option that expires or a share that is delisted: gone without a payment
        day += timedelta(days=1)
        trades.append(Trade("Interactive Brokers", symbol, kind, day, day, "", -held, D(0), currency, "t", isin, 99, kind == "option", "COMMON", kind == "stock", "close"))
        held = D(0)
    holdings = [Holding(symbol, isin, symbol, held, currency, "h")] if held else []          # the statement on 31 December
    return dict(trades=trades, lots=lots, splits=splits, dividends=dividends, holdings=holdings), held


@st.composite
def returns(draw):
    parts = [draw(security(n)) for n in range(draw(st.integers(1, 3)))]
    records = {name: [x for p, _ in parts for x in p[name]] for name in ("trades", "lots", "splits", "dividends", "holdings")}
    days = st.integers(0, 340).map(lambda n: FIRST + timedelta(days=n))
    records["income"] = draw(st.lists(st.builds(Income, st.sampled_from(["P1", "P2"]), st.sampled_from(["603", "606", "late_fee", "accrued", "paid_out", "fund", "notes"]), PRICE, CURRENCIES,
                                                st.just("p"), days, st.just("IE000TEST001")), max_size=4))
    records["gains"] = draw(st.lists(st.builds(Gain, st.just("P1"), PRICE, PRICE, CURRENCIES, st.just("p")), max_size=2))
    segment = draw(st.sampled_from(sorted(MARKETS, key=str)))
    answers = {(t.isin, "IBIS"): segment for t in records["trades"] if segment}
    return records, answers, draw(CHOICES), [held for _, held in parts]


def draft(records, answers, choices):
    return Engine(RULES, RATES, answers, None, "cautious", choices)._run(Records(**{k: list(v) for k, v in records.items()}))


def money(choices):
    return Engine(RULES, RATES, None, None, "cautious", choices).money


def paid_on(trade, choices):
    return trade.settled if choices["rate_date"] == "settled" and trade.settled.year == trade.traded.year else trade.traded


def carried(r, day):
    """The purchases that are left, as next year's documents. All were owned on `day`. The list can have a later one, when they were settled."""
    return [Lot(x["symbol"], x["acquired"], x["quantity"], x["cost"], x["currency"], "old", x["deductible"], x["deductible_currency"], x["isin"], owned=day) for x in r.purchases_left]


def taxes(r):
    return [r.totals["tax"], r.totals["dividend_tax_due"], *([r.if_exempt["tax"]] if r.if_exempt else [])]


def close(a, b, limit):
    assert len(a) == len(b) and all(abs(x - y) <= D(limit) for x, y in zip(a, b)), f"{a} is not {b}"


@given(returns(), st.randoms(use_true_random=False))
def test_the_order_of_the_records_does_not_matter(made, chance):
    records, answers, choices, _ = made
    mixed = {k: chance.sample(v, len(v)) for k, v in records.items()}
    close(taxes(draft(mixed, answers, choices)), taxes(draft(records, answers, choices)), 0)


@given(returns())
def test_a_trade_or_a_dividend_in_two_halves_is_taxed_the_same(made):
    records, answers, choices, _ = made
    halves = records | dict(trades=[replace(t, quantity=t.quantity / 2, amount=t.amount / 2, seq=2 * t.seq + i) for t in records["trades"] for i in (0, 1)],
                            dividends=[replace(d, gross=d.gross / 2, tax=d.tax / 2) for d in records["dividends"] for _ in (0, 1)])
    # A sum that ends in exactly half a cent can be rounded the other way.
    close(taxes(draft(halves, answers, choices)), taxes(draft(records, answers, choices)), "0.02")


@given(returns())
def test_ten_times_the_money_is_ten_times_the_tax(made):
    records, answers, choices, _ = made
    many = lambda x, *names: replace(x, **{n: getattr(x, n) * 10 for n in names})
    fields = dict(trades=["amount"], lots=["cost"], dividends=["gross", "tax"], income=["amount"], gains=["gains", "losses"], splits=[], holdings=[])
    ten = {k: [many(x, *fields[k]) for x in v] for k, v in records.items()}
    # Each sum is rounded to cents before the tax is taken, so the smaller return can be a few cents off, times ten: up to 10 cents
    # for the income tax and 11 for each company that paid a dividend.
    # The amount to pay is left out on purpose: the discount for paying early has a highest amount.
    small, large = draft(records, answers, choices), draft(ten, answers, choices)
    assert abs(large.totals["tax"] - 10 * small.totals["tax"]) <= D("0.10")
    assert abs(large.totals["dividend_tax_due"] - 10 * small.totals["dividend_tax_due"]) <= D("0.11") * len(small.dividends)


@given(returns())
def test_shares_bought_less_shares_sold_are_the_shares_left(made):
    records, answers, choices, held = made
    r = draft(records, answers, choices)
    owned = sum(h for h in held if h > 0)
    assert sum(x["quantity"] for x in r.purchases_left) == sum(h["quantity"] for h in r.holdings) == owned
    # Each short sale that is still open has its question. No question says that the documents don't fit together.
    asked = [q.text for q in r.questions if q.topic in ("short sale", "missing purchase", "holding") and "and opened a short position. The purchases on file cover" not in q.text]
    assert bool(asked) == any(h < 0 for h in held) and all("was still open on 31 December" in x for x in asked)


@given(returns())
def test_every_price_paid_is_deducted_once(made):
    """In a sale, against a liquidation share, or later: what the shares that are left may still deduct."""
    records, answers, choices, _ = made
    r, euro = draft(records, answers, choices), money(choices)
    spent = sum(euro(x.cost, x.currency, x.acquired) for x in records["lots"]) + sum(euro(-t.amount, t.currency, paid_on(t, choices)) for t in records["trades"] if t.quantity > 0)
    deducted = sum(s.cost for s in r.sales) + sum(r.liquidation_cost.values()) + sum(x["deductible"] for x in r.purchases_left)
    assert abs(spent - deducted) <= D("0.01")


@given(returns())
def test_everything_received_is_counted_once(made):
    records, answers, choices, _ = made
    r, euro = draft(records, answers, choices), money(choices)
    sold = sum(euro(t.amount, t.currency, paid_on(t, choices)) for t in records["trades"] if t.quantity < 0)
    assert abs(sum(s.proceeds for s in r.sales) - sold) <= D("0.01")
    # Where each kind of income goes. "" is left out, as chosen.
    place = {"603": "603", "606": "606", "late_fee": choices["late_fees"], "accrued": "603" if choices["accrued_interest"] == "include" else "", "paid_out": "" if choices["accrued_interest"] == "include" else "603", "fund": choices["fund_income"], "notes": choices["note_interest"].replace("exempt", "")}
    want = {"601": D(0), "603": D(0), "606": D(0), "8143": D(0), "": D(0)}
    for i in records["income"]:
        want[place[i.code]] += euro(i.amount, i.currency, i.on)
    year_end = lambda name: sum(euro(getattr(g, name), g.currency, date(2026, 12, 31)) for g in records["gains"])
    if choices["p2p_gains"] == "606":
        want["606"] += year_end("gains")
    else:
        assert abs(sum(g["gains"] for g in r.platform_gains) - year_end("gains")) + abs(sum(g["losses"] for g in r.platform_gains) - year_end("losses")) <= D("0.01")
    assert all(abs(r.totals[code] - want[code]) <= D("0.005") for code in ("601", "603", "606"))
    for name, other in (("gross", want["8143"]), ("tax", D(0))):
        total = other + sum(euro(getattr(d, name), d.currency, d.paid) for d in records["dividends"])
        assert abs(sum(d["gross" if name == "gross" else "foreign_tax"] for d in r.dividends) - total) <= D("0.005") * len(r.dividends)


@given(returns())
def test_gains_and_losses_are_those_of_the_taxed_sales(made):
    """10% is taken off what is left after the losses, and 10% tax off all income together."""
    records, answers, choices, held = made
    r = draft(records, answers, choices)
    kinds = {t.symbol: (t.kind, t.currency) for t in records["trades"]}
    waits = {f"T{n}" for n, h in enumerate(held) if h < 0 and choices["short_sale_year"] == "closed"}         # still sold short, so a part doesn't count this year
    for s in r.sales:
        kind, currency = kinds[s.symbol]
        if s.status == "not counted" and s.symbol in waits:
            assert "still open on 31 December" in s.reason and not s.cost
            continue
        if s.venue == "IBIS":
            assert s.status == MARKETS[answers.get((s.isin, s.venue))]
        elif s.venue:       # an expired option and a delisted share have none. New York in euro is a market the app doesn't know.
            assert s.status == ("taxable" if kind == "option" or currency == "USD" else "doubtful")
    gone = {t.symbol for t in records["trades"] if t.expired and choices["expired_option"] == "no_loss" or t.delisted and choices["delisted"] == "no_loss"}
    assert {s.symbol for s in r.sales if s.status == "not counted"} == gone | waits
    assert bool(r.if_exempt) == any(s.status == "doubtful" for s in r.sales)
    for totals, counted in ((r.totals, ("taxable", "doubtful")), (r.if_exempt, ("taxable",))):
        if totals:
            net = sum(s.result for s in r.sales if s.status in counted) + sum(g["gains"] - g["losses"] for g in r.platform_gains)
            assert abs(totals["taxable_sales"] - max(net, 0) * D("0.9")) <= D("0.02")
            assert abs(totals["tax"] - (max(net, 0) * D("0.9") + totals["601"] + totals["603"] + totals["606"]) / 10) <= D("0.01")


@given(returns())
def test_each_sale_shows_the_prices_it_deducts(made):
    """Oldest first names the purchases. The average price has no day. Only a short sale names the day it was closed."""
    records, answers, choices, _ = made
    r = draft(records, answers, choices)
    assert all(abs(sum(m["base"] for m in s.matches) - s.cost) <= D("0.01") for s in r.sales)
    sold = {closing: {(t.symbol, paid_on(t, choices)) for t in records["trades"] if t.quantity < 0 and (t.role == "close") == closing} for closing in (True, False)}
    assert all((m["day"] is None) == (choices["lots"] == "average") for s in r.sales if (s.symbol, s.day) in sold[True] - sold[False] for m in s.matches)


@given(returns())
def test_a_choice_changes_the_tax_in_the_right_direction(made):
    records, answers, choices, _ = made
    total = lambda **other: sum(taxes(draft(records, answers, choices | other))[:2])
    assert total(shares_left="spread") == total(shares_left="oldest")          # only the list of shares differs
    for code in ("601", "606"):
        assert abs(total(late_fees="603") - total(late_fees=code)) <= D("0.01")          # only the line of the form differs
    for name, less, more in (("expired_option", "loss", "no_loss"), ("delisted", "loss", "no_loss"), ("fund_income", "8143", "603"), ("note_interest", "exempt", "603")):
        assert total(**{name: less}) <= total(**{name: more}) + D("0.01"), name


@given(returns(), st.data())
def test_a_year_cut_in_two_gives_the_same_gains(made, data):
    """What is left after the first part starts the second, as with last year's file. Left out: a short sale that is open at the cut."""
    records, answers, choices, _ = made
    assume(records["trades"])
    cut = data.draw(st.sampled_from(sorted({t.traded for t in records["trades"]})))
    named = [Holding(f"T{n}", f"US0000TEST0{n}", "", D(1), "EUR", "h") for n in range(3)]           # links each ticker to its ISIN
    part = lambda lots, inside: dict(lots=lots, holdings=named, trades=[t for t in records["trades"] if inside(t.traded)], splits=[s for s in records["splits"] if inside(s.day)],
                                      dividends=[d for d in records["dividends"] if inside(d.paid)])
    first = draft(part(records["lots"], lambda day: day <= cut), answers, choices)
    assume(not [q for q in first.questions if "was still open on 31 December" in q.text])
    second = draft(part(carried(first, cut), lambda day: day > cut), answers, choices)
    whole = draft(part(records["lots"], lambda day: True), answers, choices)
    gains = lambda r: sum(s.result for s in r.sales)
    assert abs(gains(first) + gains(second) - gains(whole)) <= D("0.02")
    set_off = lambda r: sum(r.liquidation_cost.values())
    assert abs(set_off(first) + set_off(second) - set_off(whole)) <= D("0.02")
    left = lambda r, name: sum(x[name] for x in r.purchases_left)
    assert left(second, "quantity") == left(whole, "quantity") and abs(left(second, "deductible") - left(whole, "deductible")) <= D("0.02")


@given(returns())
def test_the_tax_on_dividends(made):
    """5% of what each company paid, less the tax already paid abroad. A liquidation share first deducts the price of the shares."""
    records, answers, choices, _ = made
    r, euro = draft(records, answers, choices), money(choices)
    assert all(t >= 0 for t in taxes(r))
    code = lambda d: "8142" if d.liquidating and choices["liquidating_payment"] == "liquidation" else "8143"
    funds = 1 if choices["fund_income"] == "8143" and any(i.code == "fund" for i in records["income"]) else 0
    assert sorted((d["payer"], d["code"]) for d in r.dividends if d["payer"][0] == "T") == sorted({(d.payer, code(d)) for d in records["dividends"]})
    assert len([d for d in r.dividends if d["payer"][0] == "P"]) == funds
    for d in r.dividends:
        tax = (max(d["gross"] - d["cost"], 0) * D("0.05")).quantize(D("0.01"), "ROUND_HALF_UP")
        assert (d["credit"], d["due"]) == (min(tax, d["foreign_tax"]), tax - min(tax, d["foreign_tax"]))
        assert d["code"] == "8142" or d["cost"] == 0
        last = max((x.paid for x in records["dividends"] if x.payer == d["payer"] and x.liquidating), default=None)
        if d["code"] == "8142" and all(t.traded > last for t in records["trades"] if t.symbol == d["payer"]):
            old = [(x.quantity, euro(x.cost, x.currency, x.acquired)) for x in records["lots"] if x.symbol == d["payer"]]
            if choices["payment_divided"] == "share":          # the same amount for each share, so each purchase deducts at most its own price
                shares = sum(n for n, _ in old)
                deducts = sum(min(price, d["gross"] * n / shares) for n, price in old)
            else:
                deducts = min(sum(price for _, price in old), d["gross"])
            assert abs(d["cost"] - deducts) <= D("0.01")


@st.composite
def with_options(draw):
    """Two years of trades in one share and in options on it, as (trades, splits). Each option is closed, expires or is used, or stays open. Everything is in euro, 10 shares for each option.
    A second broker can have some of the same share, and one share can become two."""
    days = sorted(draw(st.lists(st.integers(0, 700), min_size=4, max_size=9)))
    trades, open_options, held, splits, there = [], [], 0, [], draw(st.sampled_from([0, 10]))
    split_on = draw(st.sampled_from([None, *days[1:-1]]))
    if there:
        trades.append(Trade("Other", "TST", "stock", FIRST, FIRST, "NYSE", D(there), -there * draw(PRICE), "EUR", "o", "US0000TEST01", 0, False, "COMMON"))
    share = lambda day, seq, q, price, used="": Trade("Interactive Brokers", "TST", "stock", day, day, "NYSE", D(q), -q * price, "EUR", "t", "US0000TEST01", TIMED * seq, False, "COMMON", role=role(held, q), used=used)
    for n, day in enumerate(FIRST + timedelta(days=x) for x in days):
        if split_on is not None and days[n - 1] == split_on < days[n] and (held or there):          # after the close of its day, and a statement shows it only if there are shares
            splits.append(Split(FIRST + timedelta(days=split_on), ("US0000TEST01", "TST"), ("US0000TEST01", "TST"), D(2), D(1), D(abs(held) + there), D(2 * (abs(held) + there)), "t"))
            held *= 2
        option = lambda name, q, amount, how, **more: Trade("Interactive Brokers", name, "option", day, day, "CBOE", D(q), amount, "EUR", "t", "", TIMED * n, role=how, **more)
        what = draw(st.sampled_from(["share", "share", "option", "option", "end", "end", "end"]))
        if what == "end" and open_options:
            name, q, call = open_options.pop(draw(st.integers(0, len(open_options) - 1)))
            how = draw(st.sampled_from(["used", "used", "used", "used", "expired", "closed"]))
            if how == "used":
                price, moved = draw(PRICE), 10 * q * (1 if call else -1)            # a call that was bought or a put that was written brings shares
                text = f"TST at {price}, {'bought' if moved > 0 else 'sold'} {n}"
                trades += [share(day, n, moved, price, text), option(name, -q, D(0), "close", used=text)]
                held += moved
            else:
                trades.append(option(name, -q, q * draw(PRICE) if how == "closed" else D(0), "close", expired=how == "expired"))
        elif what == "option":
            q = draw(st.sampled_from([-2, -1, 1, 2]))
            open_options.append((f"O{n}", q, draw(st.booleans())))
            trades.append(option(f"O{n}", q, -q * draw(PRICE), "open"))
        else:
            q = draw(st.sampled_from([-20, -10, 10, 20]))
            trades.append(share(day, n, q, draw(PRICE)))
            held += q
    return draw(st.permutations(trades)), splits


@given(with_options(), CHOICES, st.sampled_from(["loss", "price"]))
def test_what_an_option_cost_or_brought_counts_once_over_two_years(made, choices, used):
    """As a gain or a loss of its own or in the price of the shares, and also if it was open at the end of the first year."""
    choices = choices | {"used_option": used, "short_sale_year": "closed", "expired_option": "loss"}
    trades, splits = made
    first, second = ([t for t in trades if (t.traded.year == 2026) == early] for early in (True, False))
    engine = lambda year: Engine(RULES | dict(year=year), RATES, None, None, "cautious", choices)
    one, two = engine(2026)._run(Records(trades=first, splits=[s for s in splits if s.day.year == 2026])), engine(2027)._run(Records(earlier=first, trades=second, splits=splits))
    was = lambda t, q: q / 2 if any(t.traded <= s.day for s in splits) and t.kind == "stock" else q
    counted = sum(s.result for r in (one, two) for s in r.sales if s.status != "not counted")
    waits = sum(s.proceeds for s in two.sales if "still open" in s.reason) + sum(t.amount * was(t, q) / -t.quantity for t, q, _ in two.short_left if t.traded.year == 2026)
    paid = sum(x["deductible"] for x in two.purchases_left)
    if used == "price":             # the premium of an option that was used for shares that are still sold short waits with them
        assume(not waits)
    assert abs(counted + waits - paid - sum(t.amount for t in trades)) <= D("0.01")


@given(with_options(), CHOICES)
def test_next_year_is_the_same_from_the_statements_and_with_the_saved_list(made, choices):
    """From statements of an earlier year only what still matters is kept, and what the first return saved comes next to them."""
    trades, splits = made
    first, second = ([t for t in trades if (t.traded.year == 2026) == early] for early in (True, False))
    before, now = ([s for s in splits if (s.day.year == 2026) == early] for early in (True, False))
    engine = lambda year: Engine(RULES | dict(year=year), RATES, None, None, "cautious", choices)
    one, two = engine(2026)._run(Records(trades=first, splits=before)), engine(2027)._run(Records(earlier=first, trades=second, splits=splits))
    with TemporaryDirectory() as folder:
        listed = saved(one, 2027, Path(folder)) if one.purchases_left else None
    for found in (None, listed):
        merged = engine(2027)._run(merge(Records(trades=list(second), splits=list(now)), [Records(trades=list(first), splits=list(before))], [], found, 2027, engine(2027)))
        for sums in (lambda r: r.totals["gains"], lambda r: r.totals["losses"], lambda r: sum(x["deductible"] for x in r.purchases_left), lambda r: sum(q for _, q, _ in r.short_left)):
            assert abs(sums(merged) - sums(two)) <= D("0.02"), bool(found)
