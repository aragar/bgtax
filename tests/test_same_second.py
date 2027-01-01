"""Trades of one share in the same second. Interactive Brokers marks each one: O opens a position, C closes one, and C;O does both. Often only one order fits. All trades are invented."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from itertools import permutations

import pytest
from hypothesis import given
from hypothesis import strategies as st

import samples
from bgtax import copies
from bgtax.engine import Engine, load_rules
from bgtax.history import by_codes, merge
from bgtax.model import TIMED, Lot, Records, Split, Trade
from bgtax.rates import Rates
from bgtax.readers import ibkr
from test_random_returns import role
from test_readers import on_one_day

OLD, DAY = date(2025, 3, 3), date(2026, 3, 2)
CODES = {"O": "open", "C": "close", "C;O": "both", "": ""}


def trades(*rows, **more):
    """rows: (second, quantity, amount, code), in the order of the report. Without a time the second is 0. What closes a short sale counts last in its second, as the reader has it."""
    return [Trade("Interactive Brokers", "TST", "stock", DAY, DAY, "NYSE", D(q), D(amount), "EUR", "t", "DE000TEST001", second * TIMED + n + 500_000 * (q > 0 and "C" in code), role=CODES[code], **more) for n, (second, q, amount, code) in enumerate(rows, 1)]


def owned(*rows, **more):
    return [Lot("TST", OLD + timedelta(n), D(q), D(cost), "EUR", "old", isin="DE000TEST001", **more) for n, (q, cost) in enumerate(rows)]


def run(choices=None, **records):
    return Engine(load_rules(2026), Rates([]), choices=choices or {})._run(Records(**records))


def left(r):
    return [(x["quantity"], x["cost"]) for x in r.purchases_left]


def asked(r, topic="same day"):
    return [q.text for q in r.questions if q.topic == topic]


ORDER = "TST was bought and sold on 2026-03-02, and the report doesn't show which came first. The app assumes it was the sale. Check the order."


@pytest.mark.parametrize("time", ["10:00:00", ""])
def test_a_sale_that_needs_the_shares_of_a_purchase_comes_after_it(time):
    """5 are sold short for 50. 8 bought for 72 close that and leave 3, and these are sold for 33. 50 - 45 + 33 - 27."""
    r = on_one_day(("09:00:00" if time else "", -5, 50, "O"), (time, 8, -72, "C;O"), (time, -3, 33, "C"))
    out = Engine(load_rules(2026), Rates([]))._run(r)
    assert out.totals["gains"] == 11 and not out.totals["losses"] and not left(out) and not asked(out) and not asked(out, "missing purchase")


@pytest.mark.parametrize("second", [0, 9])
@pytest.mark.parametrize("choices, gain", [({}, "5"), ({"lots": "fifo"}, "5"), ({"shares_left": "spread"}, "5"), ({"same_day": "date"}, "7.31")])
def test_what_was_owned_settles_an_order_that_the_codes_leave_open(second, choices, gain):
    """10 cost 100. 15 are sold for 150, 5 are bought back for 45, and 3 are new for 27. 150 - 100 - 45. With 0 to 7 owned, the 3 could also have come first.
    With the average of the whole day, the 10 cost 10/13 of 127, which is 97.69."""
    day = trades((second, 5, -45, "C"), (second, 3, -27, "O"), (second, -15, 150, "C;O"))
    r = run(choices, trades=day, lots=owned((10, 100)))
    assert r.totals["gains"] == D(gain) and left(r) == [(3, 27)] and not asked(r)
    assert not asked(run(choices, trades=day, lots=owned((10, 100), broker="Interactive Brokers")))
    r = run(choices, trades=day, lots=owned((4, 40)))           # the 3 first. 15 for 150: 7 cost 67, and 5 of the 8 sold short cost 45
    assert r.totals["gains"] == 38 and not left(r) and not asked(r)


def test_two_sales_of_one_second():
    """10 cost 100. First 4 of them are sold for 60, then 9 for 99: the other 6 and 3 more, which are bought back for 21. 60 - 40 + 99 - 60 - 21."""
    r = run(trades=[*trades((9, -9, 99, "C;O"), (9, -4, 60, "C")), *trades((10, 3, -21, "C"))], lots=owned((10, 100)))
    assert r.totals["gains"] == 38 and not left(r) and not asked(r) and not asked(r, "missing purchase")


def test_two_purchases_before_a_sale_that_goes_short():
    """2 for 20 and 3 for 33 are bought. 6 are sold for 90, 1 of them short, and that is bought back for 12. 90 - 53 - 12. The two purchases don't make two orders."""
    r = run(trades=trades((9, 2, -20, "O"), (9, 3, -33, "O"), (10, 1, -12, "C"), (9, -6, 90, "C;O")))
    assert r.totals["gains"] == 25 and not left(r) and not asked(r)


ELSEWHERE = replace(trades((9, 1, -50, ""))[0], platform="Revolut", source="r")


def test_the_codes_count_on_a_day_with_trades_at_another_broker():
    """The 15 for 150 are 10 for 100 and 5 that are bought back for 45. The 3 for 27 came later, and 1 for 50 is at Revolut. Only the order of the two brokers isn't known."""
    r = run({"lots": "fifo"}, trades=[*trades((9, 5, -45, "C"), (9, 3, -27, "O"), (9, -15, 150, "C;O")), ELSEWHERE], lots=owned((10, 100), broker="Interactive Brokers"))
    assert r.totals["gains"] == 5 and sorted(left(r)) == [(1, 50), (3, 27)]
    assert asked(r) == ["TST was bought and sold on 2026-03-02, and your documents don't show which came first. The app assumes it was the purchase. Check the order."]


def test_a_day_that_turns_twice_with_a_trade_at_another_broker():
    """5 are sold short for 60 in February. 8 for 72 close that, and 3 of them, for 27, are left. 5 are sold for 55: these 3, and 2 that are bought back for 14. The last 3, for 24, are new. 60 - 45 + 55 - 27 - 14."""
    short = replace(trades((9, -5, 60, "O"))[0], traded=date(2026, 2, 2))
    r = run({"lots": "fifo"}, trades=[short, *trades((9, 3, -24, "O"), (9, 8, -72, "C;O"), (9, 2, -14, "C"), (9, -5, 55, "C;O")), ELSEWHERE])
    assert r.totals["gains"] == 29 and sorted(left(r)) == [(1, 50), (3, 24)]


def test_what_does_not_make_an_order():
    """Codes say nothing about the time of a trade that has none, or about those of another file. A sale of another share in that second doesn't matter."""
    isin, apart = lambda x: x.isin, owned((1, 10), broker="Revolut")
    first, *rest = trades((9, 3, -27, "O"), (9, 5, -45, "C"), (9, -15, 150, "C;O"))
    assert not by_codes([replace(first, seq=1), *rest], apart, [], isin)
    bought, sold = trades((9, 8, -72, "C;O"), (9, -3, 33, "C"))
    assert by_codes([bought, sold], apart, [], isin) and not by_codes([bought, replace(sold, source="u")], apart, [], isin)
    before = replace(trades((9, -5, 50, "O"))[0], traded=date(2026, 2, 2))
    assert not asked(run(trades=[before, bought, replace(sold, symbol="OTH", isin="DE000TEST002")]))


def test_trades_that_the_codes_put_in_order_keep_their_time():
    """At 9, 5 are sold short for 50. At 10, 2 that cost 20 are sold at Revolut for 30. At 11, 8 for 72 close the short sale, and the 3 that are left are sold for 33. 50 - 45 + 30 - 20 + 33 - 27."""
    day = [*trades((9, -5, 50, "O"), (11, 8, -72, "C;O"), (11, -3, 33, "C")), replace(ELSEWHERE, quantity=D(-2), amount=D(30), seq=10 * TIMED)]
    r = run(trades=day, lots=owned((2, 20), broker="Revolut"))
    assert r.totals["gains"] == 21 and [x.cost for x in r.sales if x.quantity == 2] == [20]


SHORT = (9, 8, -72, "C;O"), (9, -15, 150, "C;O")            # the purchase first if 1 to 7 were sold short before, and the sale first if 1 to 14 were owned


@pytest.mark.parametrize("what", ["nothing wrong", "another broker", "after the sale", "a split", "another account", "another file", "another file that day", "no time", "no code", "other codes before", "the list says where"])
def test_the_app_asks_if_it_cannot_know_how_many_were_owned(what):
    """10 cost 100, 15 are sold for 150, and 8 are bought for 72. 5 of them, for 45, close the short sale. 150 - 100 - 45."""
    day, lots, splits, before = trades(*SHORT), owned((10, 100)), [], replace(trades((9, -1, 10, "C"))[0], traded=date(2026, 2, 2))
    if what in ("another broker", "the list says where"):
        lots = owned((10, 100), **(dict(broker="Revolut") if what == "another broker" else dict(now_at=(("Revolut", D(10)),))))
    elif what == "after the sale":
        lots.append(replace(lots[0], acquired=date(2026, 5, 4), quantity=D(1), cost=D(10)))
    elif what == "a split":
        splits = [Split(date(2026, 6, 1), ("DE000TEST001", "TST"), ("DE000TEST001", "TST"), D(2), D(1), D(-5), D(-10), "s", ("Interactive Brokers",))]
    elif what == "another file that day":
        day[0] = replace(day[0], source="u")
    elif what == "no time":
        day[0] = replace(day[0], seq=1)
    elif what != "nothing wrong":
        lots = owned((11, 110))
        day.append(replace(before, **{"another account": dict(account=1), "another file": dict(source="u"), "no code": dict(role=""), "other codes before": dict(role="open")}[what]))
    r = run(trades=day, lots=lots, splits=splits)
    assert asked(r) == ([] if what == "nothing wrong" else [ORDER.replace("it was the sale", "it was the purchase") if what == "no time" else ORDER])


def test_codes_that_contradict_each_other_change_nothing():
    """A purchase that closes can't come before or after one that goes past zero as well. So the sale counts first, and the app asks."""
    r = run(trades=trades((9, 8, -72, "C;O"), (9, 2, -18, "C;O"), (9, -15, 150, "C;O")), lots=owned((10, 100)))
    assert asked(r) == [ORDER]


@pytest.mark.parametrize("parts", [30, 300])
def test_an_order_in_many_parts(parts):
    """5 are sold short for 50. 8 bought for 72 close that and leave 3, and then 0.01 are sold 30 times for 0.10. 50 - 45 + 3 - 2.70. The app doesn't search the order of more than 100 trades."""
    day = trades((9, 8, -72, "C;O"), *[(9, D("-0.01"), "0.1", "C")] * parts)
    r = run(trades=[replace(trades((9, -5, 50, "O"))[0], traded=date(2026, 2, 2)), *day])
    assert asked(r) == [ORDER] * (parts == 300) and (parts == 300 or r.totals["gains"] == D("5.30") and left(r) == [(D("2.7"), D("24.30"))])


def test_a_search_that_takes_too_long_ends():
    day = trades(*[(9, n % 3 + 1, -10, "C") for n in range(40)], *[(9, -(n % 3) - 1, 10, "O") for n in range(40)], (9, 1, -10, "C;O"), (9, 1, -10, "C;O"))
    assert by_codes(day, [], [], lambda x: x.isin) == {}


def test_the_order_counts_for_what_is_left_when_the_next_year_begins():
    """The same day a year ago. The 3 for 27 are left, and 2 of them are sold for 30. 30 - 18."""
    ago = [replace(t, traded=date(2025, 6, 2), settled=date(2025, 6, 2), source="2025.pdf") for t in trades((9, 5, -45, "C"), (9, 3, -27, "O"), (9, -15, 150, "C;O"))]
    engine = Engine(load_rules(2026), Rates([]))
    records = merge(Records(trades=trades((9, -2, 30, "C"))), [Records(trades=ago, lots=[replace(x, acquired=date(2024, 3, 3)) for x in owned((10, 100))])], [], None, 2026, engine)
    r = engine._run(records)
    assert r.totals["gains"] == 12 and left(r) == [(1, 9)] and not asked(r) and not asked(r, "missing purchase")


def test_a_saved_list_agrees_with_the_documents_it_came_from():
    """The app saved the 3 for 27, because the codes gave the order. The older documents next to that list say the same, so there is nothing to ask."""
    ago = [replace(t, traded=date(2025, 6, 2), settled=date(2025, 6, 2), source="2025.pdf") for t in trades((9, 5, -45, "C"), (9, 3, -27, "O"), (9, -15, 150, "C;O"))]
    saved = [Lot("TST", date(2025, 6, 2), D(3), D(27), "EUR", "list.csv", D(27), "EUR", isin="DE000TEST001", broker="Interactive Brokers", now_at=(("Interactive Brokers", D(3)),))]
    records = merge(Records(), [Records(trades=ago, lots=[replace(x, acquired=date(2024, 3, 3)) for x in owned((10, 100))])], [], (2026, "list.csv", saved), 2026, Engine(load_rules(2026), Rates([])))
    assert [x.quantity for x in records.lots] == [3] and not [q for q in records.questions if "list.csv" in q.text]


def test_the_report_tells_its_accounts_apart():
    """Each account has its own trades, so the codes of two accounts don't make one order."""
    r = on_one_day(("10:00:00", 8, -72, "C;O"), ("10:00:00", -15, 150, "C;O"))
    assert [t.account for t in r.trades] == [0, 0] and not by_codes(r.trades, [], [], lambda x: x.isin)
    text = (samples.text("ibkr-trades/01-order-and-executions")).replace("X000 TST 2026-03-02, 10:00:01", "X001 TST 2026-03-02, 10:00:01")
    assert [t.account for t in ibkr.trades(text, 2026, "t").trades] == [0, 1, 0]
    assert copies._row(r.trades[0]) == copies._row(replace(r.trades[0], account=1))         # another file can begin with the other account


@st.composite
def second(draw):
    """(shares owned before, a few trades as the broker marks them in their true order)"""
    start, held, rows = (now := draw(st.integers(-4, 4))), now, []
    for _ in range(draw(st.integers(2, 5))):
        q = draw(st.integers(-5, 5).filter(bool))
        rows.append((draw(st.integers(1, 2)), q, role(held, q)))
        held += q
    return start, [(min(x[0] for x in rows[n:]), *rows[n][1:]) for n in range(len(rows))]


def fits(rows, start):
    """If the codes are right for this order, with this many owned before."""
    for _, q, its in rows:
        if role(start, q) != its and not (start + q == 0 and its == "close"):
            return False
        start += q
    return True


first = lambda order: {(b, s) for n, b in enumerate(order) for s in order[n + 1:]}


@given(second(), st.randoms(use_true_random=False), st.booleans())
def test_the_app_finds_every_order_that_the_codes_settle(found, mix, known):
    """Compared with all orders there are. Two purchases in a row, or two sales, don't change places for the tax, so only what comes before what on the other side counts."""
    start, rows = found
    listed = [*range(len(rows))]
    mix.shuffle(listed)
    day = [Trade("Interactive Brokers", "TST", "stock", DAY, DAY, "NYSE", D(rows[n][1]), D(-rows[n][1]), "EUR", "t", "DE000TEST001", rows[n][0] * TIMED + place, role=rows[n][2]) for place, n in enumerate(listed)]
    lots = owned((start, 1)) if start > 0 else []
    before = [replace(day[0], traded=date(2026, 2, 2), quantity=D(start), role="open", seq=TIMED)] if start < 0 else []
    if not known:                       # a purchase at a broker that the app doesn't know
        lots, before = [], [replace(day[0], traded=date(2026, 2, 2), quantity=D(1), role="", seq=TIMED)]
    got = {k: v for k, v in by_codes([*before, *day], lots, [], lambda x: x.isin).items() if k in map(id, day)}
    sides = lambda order: frozenset((a, b) for a, b in first(order) if rows[a][1] * rows[b][1] < 0)
    timed = [p for p in permutations(range(len(rows))) if [rows[n][0] for n in p] == sorted(rows[n][0] for n in p)]
    starts = [start] if known else [n / 2 for n in range(-60, 61)]
    possible = {sides(p) for p in timed if any(fits([rows[n] for n in p], s) for s in starts)}
    assert sides(range(len(rows))) in possible
    several = any(len({(rows[n][1] > 0, rows[n][2]) for n in range(len(rows)) if rows[n][0] == second}) > 1 for second in (1, 2))
    if several and len(possible) == 1:
        order = sorted(range(len(rows)), key=lambda n: got[id(day[listed.index(n)])])
        assert sides(order) in possible and fits([rows[n] for n in order], start) or not known
    else:
        assert not got
