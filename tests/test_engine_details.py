"""Small mistakes in the calculation that no other test noticed. tools/break_calculation.py finds them.

All names, securities and amounts here are invented. The expected figures are worked out by hand."""
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from itertools import product
from random import Random

import pytest

from bgtax.engine import Engine, load_rules
from bgtax.model import Dividend, Gain, Holding, Income, Lot, Question, Records, Split, Trade
from bgtax.report import as_html
from bgtax.rates import Rates
from bgtax.readers.ibkr import place

JAN, MARCH, APRIL, MAY = date(2026, 1, 5), date(2026, 3, 2), date(2026, 4, 1), date(2026, 5, 4)
RATES = Rates([dict(date=str(day), base="EUR", quote="USD", units="1", rate=rate) for day, rate in ((MARCH, "1.25"), (MAY, "1.60"), (date(2026, 12, 31), "2"))])
ISIN = "DE000TEST001"
OLD, NEW = date(2020, 1, 2), date(2021, 1, 4)


def trade(quantity, amount, day=MARCH, role="", seq=0, **other):
    return replace(Trade("Interactive Brokers", "TST", "stock", day, day, "NYSE", D(quantity), D(amount), "EUR", "trades.pdf", ISIN, seq, False, "COMMON", role=role), **other)


def lot(quantity, cost, day=date(2020, 1, 2), **other):
    return replace(Lot("TST", day, D(quantity), D(cost), "EUR", "old.pdf"), **other)


def paid(gross, day=MARCH, tax=0, **other):
    return replace(Dividend("TST", ISIN, "Test", day, D(gross), D(tax), "EUR", "dividends.pdf"), **other)


def run(choices=None, policy="cautious", **records):
    return Engine(load_rules(2026), RATES, None, None, policy, choices).run(Records(**records))


def texts(r, topic):
    return [q.text for q in r.questions if q.topic == topic]


def point(r, name):
    return next(p for p in r.open_points if p["name"] == name)


# What another choice would cost

def test_the_difference_in_tax_that_another_choice_makes():
    # Average: 5 of 10 shares cost 50, so 100 - 50 = 50, less 10% = 45, tax 4.50. Oldest first: they cost 20, so 80, 72 and 7.20.
    r = run(trades=[trade(-5, 100)], lots=[lot(5, 20), lot(5, 80, date(2021, 1, 4))])
    assert r.totals["tax"] == D("4.50") and point(r, "lots")["tax_change"] == D("2.70")


def test_the_difference_counts_the_tax_on_dividends_too():
    # As interest 1000 is taxed with 10%, as a dividend with 5%. 100 less in one tax and 50 more in the other.
    r = run(income=[Income("Fund", "fund", D(1000), "EUR", "f.pdf", isin="IE000TEST001")])
    assert r.totals["tax"] == 100 and point(r, "fund_income")["tax_change"] == -50


def test_trying_the_other_choices_leaves_yours_as_they_are():
    engine = Engine(load_rules(2026), RATES)
    before = dict(engine.choices)
    engine.run(Records(trades=[trade(-5, 100)], lots=[lot(5, 20), lot(5, 80, date(2021, 1, 4))]))
    assert engine.choices == before


# Several sales of one security on one day are one line

def test_two_sales_on_one_day_are_added_up():
    r = run(lots=[lot(10, 100)], trades=[trade(-2, 50, source="one.pdf"), trade(-3, 90, seq=1, source="two.pdf")])
    s, = r.sales
    assert (s.quantity, s.proceeds, s.cost, s.amount, r.totals["gains"]) == (5, 140, 50, 140, 90)
    assert s.sources == ["old.pdf", "one.pdf", "two.pdf"] and [m["quantity"] for m in s.matches] == [2, 3]


def test_shares_without_a_purchase_are_added_up_over_several_sales():
    r = run(trades=[trade(-2, 50), trade(-3, 90, MAY)])
    assert texts(r, "missing purchase")[0].startswith("5 of the 5 TST sold have no purchase on file.")


# The order on one day

@pytest.mark.parametrize("bought", ["10", "0.5"])
def test_a_purchase_counts_before_a_sale_on_the_same_day(bought):
    r = run(trades=[trade("-" + bought, 100, seq=1), trade(bought, -80, seq=2)])
    assert r.totals["gains"] == 20 and not texts(r, "missing purchase")
    assert texts(r, "same day") == ["TST was bought and sold on 2026-03-02, and your documents don't show which came first. The app assumes it was the purchase. Check the order."]


def test_the_order_is_only_asked_when_the_day_has_both():
    assert not texts(run(trades=[trade(10, -80), trade(-10, 100, MAY)]), "same day")
    assert not texts(run(trades=[trade("0.5", -8), trade("0.5", -8, seq=1)]), "same day")
    assert not texts(run(trades=[trade(-10, 100, role="open"), trade(10, -80, role="close", seq=1)]), "same day")      # a short sale is bought back
    assert not texts(run(trades=[trade(-10, 100, role="open"), trade(10, -80, seq=1)]), "same day")
    assert not texts(run(lots=[lot(10, 90)], trades=[trade(10, -80, role="close"), trade(-10, 100, seq=1)]), "same day")


SHORT = dict(both=[trade(-15, 150, role="both", seq=1)], two=[trade(-10, 100, role="close", seq=0), trade(-5, 50, role="open", seq=1)])


@pytest.mark.parametrize("choices", [{}, {"shares_left": "spread"}, {"lots": "fifo"}])
@pytest.mark.parametrize("sale", SHORT)
def test_new_shares_after_a_short_sale_that_was_closed_on_the_same_day(choices, sale):
    """10 shares cost 100. 15 are sold for 150: these 10, and 5 more that are bought back for 45. The 5 bought last, for 40, are still there. 150 - 100 - 45."""
    r = run(choices, lots=[lot(10, 100)], trades=[*SHORT[sale], trade(5, -45, role="close", seq=2), trade(5, -40, role="open", seq=3)])
    assert r.totals["gains"] == 5 and [(x["quantity"], x["cost"], x["deductible"]) for x in r.purchases_left] == [(5, 40, 40)]
    assert [t[:12] for t in texts(r, "short sale")] == ["One sale of "] * (sale == "both")
    assert texts(r, "same day") == ["TST was bought and sold on 2026-03-02, and your documents don't show which came first. The app assumes it was the sale. Check the order."] * (sale == "two")


def test_a_purchase_before_a_sale_that_goes_short_on_the_same_day():
    """10 for 100 and 5 for 40 are sold, and 5 more that are bought back for 45. The last 2, for 14, are new. 200 - 140 - 45."""
    day = [trade(5, -40, role="open", seq=1), trade(-20, 200, role="both", seq=2), trade(5, -45, role="close", seq=3), trade(2, -14, role="open", seq=4)]
    r = run(lots=[lot(10, 100)], trades=day)
    assert r.totals["gains"] == 15 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(2, 14)] and len(texts(r, "same day")) == 1


def test_two_sales_that_go_short_on_one_day():
    """10 for 100, 5 for 45 and 5 for 40 are sold first: 15 for 150 and then 8 for 88, 3 more than owned. They are bought back for 27. 238 - 185 - 27. Then 2 are bought for 14."""
    day = [trade(-15, 150, role="both", seq=1), trade(5, -45, role="close", seq=2), trade(5, -40, role="open", seq=3), trade(-8, 88, role="both", seq=4), trade(3, -27, role="close", seq=5)]
    for trades in ([*day, trade(2, -14, role="open", seq=6)], [trade(2, -14, role="open", seq=6), *day[::-1]]):
        r = run(lots=[lot(10, 100)], trades=trades)
        assert r.totals["gains"] == 26 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(2, 14)] and not texts(r, "same day")


@pytest.mark.parametrize("other", [dict(symbol="OTH", isin="DE000TEST002"), dict(platform="Other"), dict(day=APRIL)])
def test_a_short_sale_elsewhere_says_nothing_about_the_order(other):
    """The sale that goes short is of another share, at another broker or on another day. So the purchase counts first: 5 of 10 that cost 160."""
    short = trade(-3, 30, **dict(day=MAY) | other, role="open", seq=2, venue="IBIS")
    r = run(lots=[lot(5, 100)], trades=[short, trade(-5, 200, MAY, "close", 1), trade(5, -60, MAY, "open", 3)])
    assert [s.cost for s in r.sales if s.venue == "NYSE"] == [80]
    assert texts(r, "same day") == ["TST was bought and sold on 2026-05-04, and your documents don't show which came first. The app assumes it was the purchase. Check the order."]


def test_an_ordinary_sale_after_a_short_position_was_closed():
    """5 are sold short for 50 and bought back for 45. Then, as on any other day, both purchases count before the sale of 5 for 60: 10 cost 110. 50 - 45 + 60 - 55. The last 5 are left."""
    day = [trade(-5, 50, role="open", seq=1), trade(5, -45, role="close", seq=2), trade(5, -40, role="open", seq=3), trade(-5, 60, role="close", seq=4), trade(5, -70, role="open", seq=5)]
    for trades, gain in ((day, 10), (day[2:], 5)):
        r = run(trades=trades)
        assert r.totals["gains"] == gain and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(5, 70)]
        assert texts(r, "same day") == ["TST was bought and sold on 2026-03-02, and your documents don't show which came first. The app assumes it was the purchase. Check the order."]


@pytest.mark.parametrize("seq, cost, first", [(1, 80, "purchase"), (3, 100, "sale")])
def test_a_short_sale_in_another_account_of_the_same_broker(seq, cost, first):
    """3 are sold short in one account. The other has 5 for 100, sells 5 for 200 and buys 5 for 60. If the short sale was between these, the app can't tell the accounts apart, and asks. The last 5 are left."""
    r = run(lots=[lot(5, 100)], trades=[trade(-3, 30, role="open", seq=seq), trade(-5, 200, role="close", seq=2), trade(5, -60, role="open", seq=4)])
    assert [s.cost for s in r.sales] == [cost] and sum(x["cost"] for x in r.purchases_left) == 60
    assert texts(r, "same day") == [f"TST was bought and sold on 2026-03-02, and your documents don't show which came first. The app assumes it was the {first}. Check the order."]


def test_the_oldest_purchase_of_a_day_that_closed_a_short_position():
    """2 are sold short for 16. Then come 5 for 35, which close that, 5 for 65 and 5 for 25. The oldest of these, 3 for 21 and 5 for 65, are sold for 48. 16 - 14 + 48 - 86."""
    day = [trade(-2, 16, role="open", seq=1), trade(5, -35, role="both", seq=2), trade(5, -65, role="open", seq=3), trade(5, -25, role="open", seq=4), trade(-8, 48, role="close", seq=5)]
    r = run({"lots": "fifo"}, trades=day)
    assert r.totals["gains"] - r.totals["losses"] == -36 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(5, 25)]


def test_a_purchase_without_a_code_after_a_sale_that_goes_short():
    """It isn't known if it closed the short position or opened a new one. Counted first, its price is deducted either way: 150 - 100 - 45."""
    r = run(lots=[lot(10, 100)], trades=[trade(-15, 150, role="both", seq=1), trade(5, -45, seq=2)])
    assert r.totals["gains"] == 5 and not r.purchases_left and len(texts(r, "same day")) == 1


def test_which_came_first_is_asked_when_two_brokers_have_the_day():
    """10 are sold short in March. 15 bought for 1200 close that and leave 5 that cost 400."""
    before, bought = trade(-10, 1000, role="open"), trade(15, -1200, MAY, "both", 5)
    r = run(trades=[before, bought, trade(-5, 450, MAY, "close", 6)])
    assert r.totals["gains"] == 250 and not texts(r, "same day")
    for seq, first in ((4, "sale"), (6, "purchase")):
        r = run(lots=[lot(5, 300)], trades=[before, bought, trade(-5, 450, MAY, seq=seq, platform="Revolut")])
        assert texts(r, "same day") == [f"TST was bought and sold on 2026-05-04, and your documents don't show which came first. The app assumes it was the {first}. Check the order."]


# The same day, when the statement prints the times

def at(time, quantity, amount, **other):
    return trade(quantity, amount, seq=place(time, 1 + (quantity > 0), False), **other)


SOLD_THEN_BOUGHT = [at("15:00:00", 10, -200), at("10:00:00", -10, 150)]


def left(r):
    return [(x["quantity"], x["cost"], x["deductible"]) for x in r.purchases_left]


def test_shares_bought_later_on_the_day_of_a_sale():
    """10 that cost 100 are sold for 150, and later that day 10 are bought for 200. Without these: 150 - 100 = 50, less 10% = 45, tax 4.50.
    With them, 20 cost 300, so the 10 sold cost 150, and there is no gain. What isn't deducted now is deducted later."""
    r = run(lots=[lot(10, 100)], trades=SOLD_THEN_BOUGHT)
    assert (r.totals["gains"], r.totals["tax"], left(r), point(r, "same_day")["tax_change"]) == (50, D("4.50"), [(10, 200, 200)], D("-4.50"))
    assert "same_day" in r.sales[0].decisions and not texts(r, "same day")
    r = run({"same_day": "date"}, lots=[lot(10, 100)], trades=SOLD_THEN_BOUGHT)
    assert (r.totals["gains"], r.totals["tax"], left(r), point(r, "same_day")["tax_change"]) == (0, 0, [(10, 200, 150)], D("4.50"))
    assert r.sales[0].cost == 150 and not texts(r, "same day")


def test_a_purchase_for_less_on_the_day_of_a_sale_makes_the_loss_smaller():
    """10 that cost 100 are sold for 80, and later that day 10 are bought for 60. A loss of 20. With all 20 for 160, the 10 sold cost 80, and there is none. Another sale gains 100: 80 or 100, less 10%, and 10% of that."""
    other = trade(-1, 100, day=MAY, symbol="OTH", isin="DE000TEST002")
    r = run(lots=[lot(10, 100), lot(1, 0, symbol="OTH", isin="DE000TEST002")], trades=[at("15:00:00", 10, -60), at("10:00:00", -10, 80), other])
    assert (r.totals["losses"], r.totals["tax"], point(r, "same_day")["tax_change"]) == (20, D("7.20"), D("1.80"))


def test_a_purchase_that_only_closes_a_short_sale_leaves_nothing_open():
    r = run(lots=[lot(10, 100)], trades=[at("10:00:00", -15, 150, role="both"), at("11:00:00", 5, -45, role="close")])
    assert r.totals["gains"] == 5 and "same_day" not in r.sales[0].decisions and "same_day" not in {p["name"] for p in r.open_points}


def test_a_purchase_before_the_sale_leaves_nothing_open():
    """By the times and by the date, 10 of 20 that cost 300 are sold."""
    r = run(lots=[lot(10, 100)], trades=[at("15:00:00", -10, 150), at("10:00:00", 10, -200)])
    assert r.sales[0].cost == 150 and "same_day" not in r.sales[0].decisions and "same_day" not in {p["name"] for p in r.open_points} and not texts(r, "same day")


@pytest.mark.parametrize("choice, gains, later", [("time", (60, 0), 190), ("date", (D("46.67"), D("13.33")), D("163.3333"))])
def test_several_sales_and_purchases_on_one_day(choice, gains, later):
    """10 for 100 are sold for 150, 10 for 200 are sold for 210, and 10 for 190 are left. By the times each sale has its own price.
    By the date all 30 cost 490, so each 10 cost 163.33: 150 - 163.33 and 210 - 163.33."""
    day = [at("10:00:00", -10, 150), at("11:00:00", 10, -200), at("12:00:00", -10, 210), at("13:00:00", 10, -190)]
    r = run({"same_day": choice}, lots=[lot(10, 100)], trades=day)
    assert (r.totals["gains"], r.totals["losses"]) == gains and left(r) == [(10, 190, later)] and not texts(r, "same day")


@pytest.mark.parametrize("choice, cost", [("time", 150), ("date", 140)])
def test_a_purchase_before_and_one_after_a_sale(choice, cost):
    """By the times, 10 of 20 for 300 are sold. By the date, 10 of 30 for 420: the last 10 cost 150 USD, 120 EUR."""
    day = [at("16:00:00", 10, -150, currency="USD"), at("15:00:00", -10, 150), at("10:00:00", 10, -200)]
    r = run({"same_day": choice}, lots=[lot(10, 100)], trades=day)
    assert r.sales[0].cost == cost and "same_day" in r.sales[0].decisions and sum(x["deductible"] for x in r.purchases_left) == 420 - cost


@pytest.mark.parametrize("choice", [{"same_day": "time"}, {"same_day": "date"}, {"lots": "fifo"}])
def test_a_later_purchase_does_not_stand_for_a_missing_one(choice):
    """Nothing was owned by the documents when 10 were sold. The 10 bought later that day are still there."""
    r = run(choice, trades=SOLD_THEN_BOUGHT)
    assert texts(r, "missing purchase")[0].startswith("10 of the 10 TST sold have no purchase on file. Their cost counts as zero until you add it. What you bought later on the day of a sale doesn't count for it. Look in") and r.totals["gains"] == 150 and left(r) == [(10, 200, 200)]


def test_only_a_later_purchase_on_the_day_of_a_missing_one_is_mentioned():
    other = dict(symbol="OTH", isin="DE000TEST002")
    r = run(trades=[*SOLD_THEN_BOUGHT, trade(-15, 300, MAY), trade(-1, 10, **other), trade(1, -10, MAY, **other)])
    assert [(x[:20], "later on the day of a sale" in x) for x in texts(r, "missing purchase")] == [("1 of the 1 OTH sold ", False), ("15 of the 25 TST sol", True)]


def test_the_oldest_first_does_not_need_the_date():
    r = run({"lots": "fifo"}, lots=[lot(10, 100)], trades=SOLD_THEN_BOUGHT)
    assert r.totals["gains"] == 50 and left(r) == [(10, 200, 200)] and "same_day" not in {p["name"] for p in r.open_points} and "same_day" not in r.sales[0].decisions
    assert left(run({"lots": "fifo", "same_day": "date"}, lots=[lot(10, 100)], trades=SOLD_THEN_BOUGHT)) == [(10, 200, 200)]


@pytest.mark.parametrize("bought", [at("15:00:00", 10, -200, platform="Revolut", source="other.pdf"), at("15:00:00", 10, -200, source="other.pdf"), at("10:00:00", 10, -200), at("", 10, -200)])
def test_the_order_is_asked_when_the_times_do_not_show_it(bought):
    """At another broker, in another document, in the same second, or without a time. The purchase counts first: 10 of 20 that cost 300."""
    r = run(lots=[lot(10, 100)], trades=[bought, at("10:00:00", -10, 150)])
    assert r.sales[0].cost == 150 and len(texts(r, "same day")) == 1 and "same_day" not in {p["name"] for p in r.open_points}


def test_the_order_of_a_typed_purchase_is_asked():
    r = run(lots=[lot(10, 100), lot(10, 200, MARCH)], trades=[at("10:00:00", -10, 150)])
    assert r.sales[0].cost == 150
    assert texts(r, "same day") == ["TST was bought and sold on 2026-03-02, and old.pdf doesn't say when that day it was bought. The app assumes it was before the sale. Check the order."]
    assert not texts(run(lots=[lot(10, 200, MARCH)], trades=[at("10:00:00", 10, -150)]), "same day")


@pytest.mark.parametrize("choice, cost", [("time", 200), ("date", 150)])
def test_a_sale_and_a_later_purchase_on_a_day_of_an_earlier_year(choice, cost):
    """That year's sale took 100 or 150 of the 300, so 200 or 150 are left to deduct."""
    r = run({"same_day": choice}, lots=[lot(10, 100)], earlier=[replace(t, traded=NEW, settled=NEW) for t in SOLD_THEN_BOUGHT], trades=[trade(-10, 300)])
    assert r.sales[0].cost == cost and not texts(r, "same day")


@pytest.mark.parametrize("choice, gains, deductible", [("time", 5, 40), ("date", D("11.67"), D("46.6667"))])
def test_a_short_sale_and_a_later_purchase_on_one_day(choice, gains, deductible):
    """10 for 100 are owned, and 15 are sold for 150. 5 of these are bought back for 45, and then 5 are bought for 40. By the date the 10 sold cost 10/15 of 140: 93.33."""
    day = [at("10:00:00", -15, 150, role="both"), at("11:00:00", 5, -45, role="close"), at("12:00:00", 5, -40, role="open")]
    r = run({"same_day": choice}, lots=[lot(10, 100)], trades=day)
    assert r.totals["gains"] == gains and left(r) == [(5, 40, deductible)] and not texts(r, "same day")


@pytest.mark.parametrize("choice, gains, deductible", [("time", 11, 40), ("date", D("17.39"), D("46.3889"))])
def test_a_purchase_that_closes_a_short_sale_and_leaves_some(choice, gains, deductible):
    """As before, but 8 are bought for 72: 5 of these close the short sale for 45, and the 3 for 27 are sold for 33. By the date all 18 cost 167, so 10 cost 92.78 and 3 cost 27.83."""
    day = [at("10:00:00", -15, 150, role="both"), at("11:00:00", 8, -72, role="both"), at("11:30:00", -3, 33, role="close"), at("12:00:00", 5, -40, role="open")]
    r = run({"same_day": choice}, lots=[lot(10, 100)], trades=day)
    assert r.totals["gains"] == gains and sum(x["deductible"] for x in r.purchases_left) == pytest.approx(deductible, abs=D("0.0002")) and not texts(r, "same day")


# Splits

def split(day=APRIL, new_for=2, old_for=1, before=10, after=20, old=(ISIN, "TST"), new=(ISIN, "TST")):
    return Split(day, old, new, D(new_for), D(old_for), D(before), D(after), "split.pdf")


def test_a_sale_on_the_day_of_a_split_is_in_old_shares():
    # The split comes after the close. 5 of 10 old shares cost 50.
    r = run(lots=[lot(10, 100)], trades=[trade(-5, 80, APRIL)], splits=[split(before=5, after=10)])
    assert r.totals["gains"] == 30 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(10, 50)]


def test_two_splits_apply_in_the_order_of_their_days():
    # 10 shares become 20 in April. 5 of them are sold, which cost 25. In May the other 15 become 3.
    second = split(MAY, 1, 5, 15, 3)
    r = run(lots=[lot(10, 100)], trades=[trade(-5, 80, date(2026, 4, 15))], splits=[second, split()])
    assert r.totals["gains"] == 55 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(3, 75)]


def test_purchases_already_in_new_shares_are_not_split_again():
    r = run(lots=[lot(20, 100)], trades=[trade(-5, 80, MAY)], splits=[split()])
    assert r.totals["gains"] == 55 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(15, 75)]


def test_two_purchases_of_one_day_keep_their_order_in_a_split():
    # The first 6 for 600 become 12 at 50 each, and 8 of them are sold. The 4 for 40 come later.
    r = run({"lots": "fifo"}, trades=[trade(6, -600, seq=1), trade(4, -40, seq=2), trade(-8, 800, MAY, seq=3)], splits=[split()])
    assert r.sales[0].cost == 400 and r.totals["gains"] == 400


def test_a_fraction_paid_in_cash_leaves_with_its_part_of_the_price():
    # 3 new for 2 old: 5 shares would be 7.5, but 7 arrive. They keep 7 / 7.5 of the 150 paid.
    r = run(lots=[lot(5, 150)], splits=[split(new_for=3, old_for=2, before=5, after=7)])
    assert [(x["quantity"], x["cost"], x["deductible"]) for x in r.purchases_left] == [(7, 140, 140)]


@pytest.mark.parametrize("lots", ["average", "fifo"])
def test_what_may_still_be_deducted_follows_a_split(lots):
    # 10 shares may still deduct 60 of the 100 paid, so 5 of the 20 new ones deduct 15.
    r = run({"lots": lots}, lots=[lot(10, 100, deductible=D(60), deductible_currency="EUR", isin=ISIN)], trades=[trade(-5, 80, MAY)], splits=[split()])
    assert r.totals["gains"] == 65 and r.purchases_left[0]["deductible"] == 45


def test_the_oldest_purchase_stays_first_after_a_split():
    r = run({"lots": "fifo"}, lots=[lot(8, 160), lot(2, 10, date(2021, 1, 4))], trades=[trade(-4, 80, MAY)], splits=[split()])
    assert r.sales[0].cost == 40        # 4 of the 16 new shares that cost 160


def test_a_short_sale_before_a_reverse_split():
    # 10 shares sold short become 5, and 5 are bought back.
    r = run(trades=[trade(-10, 1000, role="open"), trade(5, -800, MAY, "close")], splits=[split(new_for=1, old_for=2, before=0, after=0)])
    assert r.totals["gains"] == 200 and not texts(r, "short sale") and not r.purchases_left


def test_two_short_sales_before_a_split_are_bought_back_in_their_order():
    # 10 and 4 become 5 and 2. The 5 bought back close the first sale.
    r = run(trades=[trade(-10, 1000, role="open"), trade(-4, 400, APRIL, "open"), trade(5, -500, MAY, "close")], splits=[split(date(2026, 4, 15), 1, 2, 0, 0)])
    assert [s.cost for s in r.sales] == [500, 0] and texts(r, "short sale")[0].startswith("2 TST, sold short on 2026-04-01")


def test_a_short_sale_before_a_split_with_a_new_name():
    new = dict(symbol="NEW", isin="DE000TEST009")
    r = run(trades=[trade(-10, 1000, role="open"), trade(20, -800, MAY, "close", **new)], splits=[split(before=0, after=0, new=("DE000TEST009", "NEW"))])
    assert r.totals["gains"] == 200 and not texts(r, "short sale")


def test_the_purchases_still_add_up_after_a_fraction_was_paid_in_cash():
    # 3 new for 2 old: 7 shares would be 10.5, but 10 arrive.
    lots = [lot(1, 10), lot(1, 10, date(2021, 1, 4)), lot(5, 50, date(2022, 1, 4))]
    r = run(lots=lots, splits=[split(new_for=3, old_for=2, before=7, after=10)], holdings=[Holding("TST", ISIN, "Test", D(10), "EUR", "s.pdf")])
    assert sum(x["quantity"] for x in r.purchases_left) == 10 and not texts(r, "holding")


# Short sales

def test_a_purchase_around_new_year_that_closes_and_opens():
    r = run(trades=[trade(-10, 1000, role="open"), trade(15, -1200, date(2026, 12, 30), "both", settled=date(2027, 1, 4))])
    assert texts(r, "year end")[0].startswith("TST was bought back on 2026-12-30")


def test_an_ordinary_purchase_does_not_close_a_short_sale():
    r = run(trades=[trade(-10, 1000, role="open"), trade(10, -800, MAY)])
    assert r.totals["gains"] == 1000 and len(texts(r, "short sale")) == 1 and [x["quantity"] for x in r.purchases_left] == [10]


def test_a_short_sale_does_not_name_the_documents_of_shares_you_own():
    assert run(lots=[lot(10, 90)], trades=[trade(-10, 1000, role="open")]).sales[0].sources == ["trades.pdf"]


def test_short_positions_in_the_statement():
    held = lambda quantity, symbol="TST", isin=ISIN: Holding(symbol, isin, symbol, D(quantity), "EUR", "s.pdf")
    # Another short position, or a part of a share owned on another platform, doesn't change this one. What comes after it is still read.
    shorts = [trade(-10, 1000, role="open"), trade(-4, 400, role="open", symbol="OTH", isin="DE000TEST002")]
    r = run(trades=shorts, lots=[lot("0.5", 5)], holdings=[held(-10), held(-4, "OTH", "DE000TEST002"), held("0.5")])
    assert not [t for t in texts(r, "short sale") if "The statement shows" in t]
    assert [(h["symbol"], h["quantity"]) for h in r.holdings] == [("TST", D("0.5"))]


# Repayments of what was paid for the shares

LIQUIDATION = {"liquidating_payment": "liquidation"}


def test_a_repayment_lowers_what_later_sales_may_deduct():
    # 100 paid, 60 of it already set against the repayment.
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(60, liquidating=True)], holdings=[Holding("TST", ISIN, "Test", D(10), "EUR", "s.pdf")])
    assert [(x["cost"], x["deductible"]) for x in r.purchases_left] == [(100, 40)] and r.dividends[0]["due"] == 0


def test_a_repayment_is_taken_off_only_once():
    # 100 paid less 30 repaid leave 7 for each share.
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(30, liquidating=True)], trades=[trade(-5, 80, APRIL), trade(-4, 80, MAY)])
    assert [s.cost for s in r.sales] == [35, 28] and r.purchases_left[0]["deductible"] == 7


@pytest.mark.parametrize("choice, cost", [("average", 480), ("fifo", 240)])
def test_a_sale_after_a_repayment_costs_the_same_this_year_and_next(choice, cost):
    """10 for 1,000, of which 400 are repaid: 60 for each share are left. Then 10 more for 1,800. 4 sold cost 4 x 60 with the oldest first, and 4 x 120 with the average of 2,400 for 20.
    With the repayment in last year's return, its list starts this year."""
    choices, repaid, now = LIQUIDATION | {"lots": choice}, [paid(400, date(2026, 1, 5), liquidating=True)], [trade(10, -1800, MARCH), trade(-4, 500, MAY)]
    before = run(choices, lots=[lot(10, 1000)], dividends=repaid)
    left, = before.purchases_left
    listed = [lot(left["quantity"], left["cost"], left["acquired"], deductible=left["deductible"], deductible_currency="EUR")]
    for r in (run(choices, lots=[lot(10, 1000)], dividends=repaid, trades=now), run(choices, lots=listed, trades=now)):
        assert [(s.cost, sum(m["base"] for m in s.matches)) for s in r.sales] == [(cost, cost)] and sum(x["deductible"] for x in r.purchases_left) == 2400 - cost


def test_a_repayment_lowers_each_purchase_by_the_same_part():
    """1 for 10 and, on a day when a euro is 1.25 dollars, 1 for 112.50 dollars, which are 90 euro. 50 repaid leave half of each price. The list keeps the price in dollars."""
    r = run(LIQUIDATION | {"lots": "fifo"}, lots=[lot(1, 10)], dividends=[paid(50, APRIL, liquidating=True)], trades=[trade(1, "-112.50", currency="USD"), trade(-1, 50, MAY)])
    assert r.sales[0].cost == 5 and [(x["cost"], x["currency"], x["deductible"]) for x in r.purchases_left] == [(D("112.50"), "USD", 45)]


@pytest.mark.parametrize("choice", ["average", "fifo"])
def test_repayments_above_the_price_and_one_that_was_taken_back(choice):
    """Of 100 paid, 80 are set against the first payment and 20 against the second. The third finds nothing, so 60 of all 160 are taxed. The company takes 40 back, in May or on the day of
    the third payment: 120 were paid out, so 20 are taxed, and the shares have no price left either way."""
    out = [paid(80, liquidating=True), paid(50, APRIL, liquidating=True), paid(30, date(2026, 4, 2), liquidating=True)]
    for back, due in (([], 3), ([paid(-40, MAY, liquidating=True)], 1), ([paid(-40, date(2026, 4, 2), liquidating=True)], 1)):
        r = run(LIQUIDATION | {"lots": choice}, lots=[lot(6, 60), lot(4, 40, NEW)], dividends=[*back, *out], trades=[trade(-5, 90, date(2026, 6, 1))])
        assert (r.dividends[0]["cost"], r.dividends[0]["due"], r.sales[0].cost) == (100, due, 0) and sum(x["deductible"] for x in r.purchases_left) == 0
        assert not texts(r, "liquidating payment")


def test_what_was_taken_back_lowers_the_last_payment_of_that_company():
    """5 are sold between two payments of 40 for 100. The 30 that were taken back belong to the second, so the sale costs (100 - 40) / 2 = 30, and 30 - 10 are left."""
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(40, liquidating=True), paid(40, date(2026, 5, 20), liquidating=True), paid(-30, date(2026, 6, 1), liquidating=True)], trades=[trade(-5, 90, MAY)])
    assert (r.sales[0].cost, r.dividends[0]["cost"], r.purchases_left[0]["deductible"]) == (30, 50, 20)
    # Taken off the first payment, the sale would cost (100 - 10) / 2 = 45. The document doesn't say which, so the draft asks. Without a sale in between it's the same.
    asked, = texts(r, "liquidating payment")
    assert asked.startswith("30 EUR for TST were taken back on 2026-06-01.") and "on 2026-03-02, 2026-05-20. The draft takes them off the last one first" in asked
    bought = run(LIQUIDATION, lots=[lot(10, 100), lot(10, 300, MAY)], dividends=[paid(40, liquidating=True), paid(40, date(2026, 5, 20), liquidating=True), paid(-30, date(2026, 6, 1), liquidating=True)])
    assert len(texts(bought, "liquidating payment")) == 1
    for sold in (date(2026, 3, 1), date(2026, 5, 20)):
        assert not texts(run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(40, liquidating=True), paid(40, date(2026, 5, 20), liquidating=True), paid(-30, date(2026, 6, 1), liquidating=True)],
                             trades=[trade(-5, 90, sold)]), "liquidating payment")
    # The dollar has another rate each time: 40, -31.25 and 25 euro, so 33.75 are left. Without the last one or the first one nothing is missing either.
    dollars = [paid(gross, day, liquidating=True, currency="USD") for gross, day in ((50, MARCH), (-50, MAY), (50, date(2026, 12, 31)))]
    for its, gross in ((dollars, D("33.75")), (dollars[:2], D("8.75")), (dollars[1:], D("-6.25"))):
        r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=its)
        assert (r.dividends[0]["gross"], r.dividends[0]["cost"]) == (gross, max(gross, 0)) and not texts(r, "liquidating payment")


def test_what_was_taken_back_in_another_currency():
    # 50 dollars are 40 euro. Of the 45 euro, 5 have no payment.
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(50, liquidating=True, currency="USD"), paid(-45, MAY, liquidating=True)])
    asked, = texts(r, "liquidating payment")
    assert asked.startswith("5 EUR of a payment for TST")


@pytest.mark.parametrize("before", [[], [paid(30, liquidating=True)], [paid(60, liquidating=True, symbol="OTH", isin="DE000TEST002")]])
def test_a_repayment_that_was_taken_back_without_the_payment_is_a_question(before):
    """The 40 belong to a payment that isn't in the documents, or has another name. How much of it lowered the price isn't known, so the price stays, and the draft asks."""
    r = run(LIQUIDATION, lots=[lot(10, 100, deductible=D(60), deductible_currency="EUR")], dividends=[*before, paid(-40, MAY, liquidating=True)])
    asked, = texts(r, "liquidating payment")
    assert f"{40 - 30 * (before != [] and before[0].symbol == 'TST')} EUR of a payment for TST were taken back on {MAY}" in asked
    assert r.purchases_left[0]["deductible"] == 60 and sum(x["due"] for x in r.dividends) == 3 * (before != [] and before[0].symbol == "OTH")
    assert not texts(run({}, lots=[lot(10, 100)], dividends=[*before, paid(-40, MAY, liquidating=True)]), "liquidating payment")


def test_a_repayment_when_only_shares_that_cost_nothing_are_listed():
    """With the average price, 10 for 100 and 10 for nothing cost 5 each. The oldest 10 are sold, so the list has the others, with 50 to deduct. 20 repaid leave 30."""
    r = run(LIQUIDATION, lots=[lot(10, 100), lot(10, 0, NEW)], dividends=[paid(20, APRIL, liquidating=True)], trades=[trade(-10, 90)])
    assert (r.sales[0].cost, r.dividends[0]["cost"]) == (50, 20) and [x["deductible"] for x in r.purchases_left] == [30]


TWO_PRICES = dict(lots=[lot(5, 20), lot(5, 80, NEW)])


@pytest.mark.parametrize("gross, taxed, left", [
    (10, 0, (18, 72, 15, 75)),                  # a tenth of each price, or 1 for each share
    (60, 10, (8, 32, 0, 50)),                   # 30 for the cheap ones, which cost 20
    (100, 30, (0, 0, 0, 30)),
    (170, 70, (0, 0, 0, 0))])                   # more than all of them cost, either way
@pytest.mark.parametrize("lots", ["average", "fifo"])
def test_a_repayment_over_shares_with_different_prices_can_be_divided_in_two_ways(lots, gross, taxed, left):
    """5 for 20 and 5 for 80. By the price of all, only what is above 100 is taxed. If each share gets the same amount, the cheap ones can be taxed while the others still have a price."""
    whole, each = (run(LIQUIDATION | {"lots": lots, "payment_divided": way}, dividends=[paid(gross, liquidating=True)], **TWO_PRICES) for way in ("price", "share"))
    assert [r.dividends[0]["due"] for r in (whole, each)] == [D(max(gross - 100, 0)) / 20, D(taxed) / 20]
    by_purchase = [x["deductible"] for r in (whole, each) for x in r.purchases_left]
    assert by_purchase == list(left) if lots == "fifo" else [sum(by_purchase[:2]), sum(by_purchase[2:])] == [sum(left[:2]), sum(left[2:])]
    shown = [(p["chosen"], p["other"], p["tax_change"]) for p in whole.open_points if p["name"] == "payment_divided"]
    differs = taxed != max(gross - 100, 0) or lots == "fifo" and gross == 10
    assert shown == differs * [("price", "share", (D(taxed) - max(gross - 100, 0)) / 20)] and not texts(whole, "liquidating payment")


@pytest.mark.parametrize("lots, costs, change", [("average", (20, 25), 0), ("fifo", (8, 0), "0.72")])
def test_a_sale_after_a_repayment_that_was_divided_in_two_ways(lots, costs, change):
    """60 repaid, then 5 sold for 90. With the average half of the 40 or 50 that are left, else the oldest: 8 of the 20, or nothing. The 10 above the cheap ones cost 0.50.
    A sale that costs 5 more has 0.45 less tax, and one that costs 8 less has 0.72 more."""
    records = dict(dividends=[paid(60, liquidating=True)], trades=[trade(-5, 90, MAY)], **TWO_PRICES)
    whole, each = (run(LIQUIDATION | {"lots": lots, "payment_divided": way}, **records) for way in ("price", "share"))
    assert (whole.sales[0].cost, each.sales[0].cost) == costs
    assert point(whole, "payment_divided")["tax_change"] == (D("0.50") - D("0.45") if lots == "average" else D("0.50") + D(change))


@pytest.mark.parametrize("lots", ["average", "fifo"])
@pytest.mark.parametrize("first", [0, 10])
def test_a_repayment_is_divided_the_same_way_when_the_purchases_come_from_last_years_list(lots, first):
    """5 for 20 and 5 for 80. 10 repaid last year leave 15 and 75, if they were divided over the shares. Now 60 or 50, so 30 or 25 for the cheap ones: 10 are taxed, and 50 are left of the others."""
    choices = LIQUIDATION | {"lots": lots}
    before = run(choices | {"payment_divided": "share"} if first else {"lots": lots}, dividends=[paid(first, JAN, liquidating=True)] * bool(first), **TWO_PRICES)
    listed = [replace(x, deductible=saved["deductible"], deductible_currency="EUR") for x, saved in zip(TWO_PRICES["lots"], before.purchases_left)]
    now = dict(lots=listed, dividends=[paid(60 - first, liquidating=True)])
    r = run(choices | {"payment_divided": "share"}, **now)
    assert r.dividends[0]["due"] == D("0.50") and [x["deductible"] for x in r.purchases_left] == [0, 50] and not texts(r, "earlier years")
    assert first or point(run(choices, **now), "payment_divided")["tax_change"] == D("0.50")


@pytest.mark.parametrize("last_year", [False, True])
def test_a_repayment_after_a_sale_and_a_new_purchase(last_year):
    """5 for 20 and 5 for 80. 5 are sold and cost 50 on average, so 50 are left on the 5 dear ones. Then 5 more for 20, and 60 repaid: 30 for each purchase. The new ones cost 20, so 10 are taxed, and 20 are left of the 50."""
    choices, sale, now = LIQUIDATION | {"payment_divided": "share"}, dict(trades=[trade(-5, 90, JAN)], **TWO_PRICES), dict(dividends=[paid(60, APRIL, liquidating=True)], trades=[trade(5, -20)])
    if last_year:
        left, = run(choices, **sale).purchases_left
        r = run(choices, **now, lots=[lot(left["quantity"], left["cost"], left["acquired"], deductible=left["deductible"], deductible_currency="EUR")])
    else:
        r = run(choices, dividends=now["dividends"], trades=sale["trades"] + now["trades"], lots=sale["lots"])
    assert r.dividends[0]["due"] == D("0.50") and [x["deductible"] for x in r.purchases_left] == [20, 0]


@pytest.mark.parametrize("choice, day, repaid, due, left", [
    ("date", [("10", -10, 150), ("15", 10, -100), ("16", 10, -200)], 200, "0.56", ["0", "77.78"]),
    ("time", [("10", -10, 150), ("15", 10, -100), ("16", 10, -200)], 220, "0.50", ["0", "90"]),
    ("date", [("10", -9, 90), ("15", 10, -1000)], 110, "0.20", ["0", "499.01"]),
    ("date", [("10", -10, 90), ("11", 1, -1), ("15", 10, -1000)], 110, "0.47", ["0", "476.14"])])
def test_a_repayment_after_a_sale_and_a_later_purchase_on_one_day(choice, day, repaid, due, left):
    """10 for 100 are sold, or 9 of them, and more are bought that day. If the whole day counts, all that is left carries the average, in proportion to its price, and nothing carries less than zero.
    1. 400 for 30 leave 266.67 for 20: 88.89 and 177.78. Each gets 100 back, so 11.11 are taxed. 2. By the time they have their own 100 and 200. Each gets 110 back.
    3. 1100 for 20 leave 605 for 11: 5.99 for the old share and 599.01. Each share gets 10 back, so 4.01 are taxed. 4. 1101 for 21 leave 576.71 for 11: 0.58 and 576.14, and 9.42 are taxed."""
    r = run(LIQUIDATION | {"payment_divided": "share", "same_day": choice}, lots=[lot(10, 100)], dividends=[paid(repaid, APRIL, liquidating=True)],
            trades=[trade(quantity, amount, JAN, seq=place(f"{hour}:00:00", n, False)) for n, (hour, quantity, amount) in enumerate(day)])
    assert r.dividends[0]["due"] == D(due) and [round(x["deductible"], 2) for x in r.purchases_left] == [*map(D, left)]


def test_the_shares_that_are_left_can_decide_the_tax_on_a_repayment():
    """5 for 20 and 5 for 80. 5 are sold and cost 50, and 30 are repaid. The oldest first leaves the dear ones, with 50 to deduct. With a part of each, 10 are left of the cheap ones, so 5 of their 15 are taxed."""
    rules, same = load_rules(2026), "tax stays the same. Only the list"
    records = dict(trades=[trade(-5, 90)], dividends=[paid(30, APRIL, liquidating=True)], holdings=[Holding("TST", ISIN, "Test", D(5), "EUR", "s.pdf")], **TWO_PRICES)
    for way, change in (("share", D("0.25")), ("price", 0)):
        r = run(LIQUIDATION | {"payment_divided": way}, **records)
        said = as_html(r, rules)
        assert point(r, "shares_left")["tax_change"] == change and (same in said, "and here also the tax" in said) == (not change, bool(change))


def test_two_sales_of_everything_can_have_other_prices_with_the_same_tax():
    """50 repaid, then all sold in two sales. The oldest cost 10 of their 20, or nothing with 5 off each share. The others cost 40, or 55 for the 5 that are taxed now. So the tax differs.
    20 repaid: 16 and 64, or 10 and 70. Together that is 80 both ways, so the tax is the same, but the rows of the form aren't."""
    for gross, costs, change in ((50, ([10, 40], [0, 55]), D("0.25") - D("0.45")), (20, ([16, 64], [10, 70]), 0)):
        whole, each = (run(LIQUIDATION | {"lots": "fifo", "payment_divided": way}, dividends=[paid(gross, liquidating=True)], trades=[trade(-5, 90, APRIL), trade(-5, 90, MAY)], **TWO_PRICES)
                       for way in ("price", "share"))
        assert ([s.cost for s in whole.sales], [s.cost for s in each.sales]) == costs and point(whole, "payment_divided")["tax_change"] == change


def test_how_a_repayment_was_divided_is_shown_only_if_it_matters():
    paid_back = dict(dividends=[paid(60, liquidating=True)])
    for choices, records in (({}, TWO_PRICES), (LIQUIDATION, dict(lots=[lot(5, 50), lot(5, 50, NEW)])), (LIQUIDATION, dict(lots=[lot(10, 100)])), (LIQUIDATION, dict(dividends=[paid(0, liquidating=True)], **TWO_PRICES))):
        assert not [p for p in run(choices, **paid_back | records).open_points if p["name"] == "payment_divided"]


def test_a_repayment_after_a_split_counts_after_it():
    """10 for 100 become 20. 5 more for 100 come in May, before 150 are repaid: 200 were paid until then, so nothing is taxed."""
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(150, date(2026, 6, 1), liquidating=True)], splits=[split()], trades=[trade(5, -100, MAY)])
    assert (r.dividends[0]["cost"], r.dividends[0]["due"]) == (150, 0) and sum(x["deductible"] for x in r.purchases_left) == 50


@pytest.mark.parametrize("new", [("DE000TEST001", "TST"), ("DE000TEST009", "NEW"), ("DE000TEST009", "TST")])
@pytest.mark.parametrize("named", ["old", "new"])
@pytest.mark.parametrize("day, sold", [(APRIL, []), (date(2026, 3, 9), [trade(-2, 30, MAY)]), (date(2026, 4, 2), [trade(-2, 30, MAY)])])
def test_a_repayment_near_a_split_finds_the_price_by_either_name(new, named, day, sold):
    """10 for 100, 60 repaid before a split of 2 for 1, on its day or after it. Of the 40 that are left, 2 of the 20 new shares take 4."""
    trades = [replace(t, isin=new[0], symbol=new[1]) for t in sold]
    payment = replace(paid(60, day, liquidating=True), **dict(isin=new[0], symbol=new[1]) if named == "new" else {})
    r = run(LIQUIDATION, lots=[lot(10, 100, isin=ISIN)], dividends=[payment], splits=[split(APRIL, 2, before=10, after=20, new=new)], trades=trades)
    assert r.dividends[0]["cost"] == 60 and r.dividends[0]["due"] == 0
    assert [s.cost for s in r.sales] == [4] * len(sold) and [(x["quantity"], x["deductible"]) for x in r.purchases_left] == [(20 - 2 * len(sold), 40 - 4 * len(sold))]


@pytest.mark.parametrize("day, named", [(MARCH, "DE000TEST009"), (MAY, ISIN), (MAY, "DE000TEST005")])
def test_a_repayment_finds_the_price_through_two_splits(day, named):
    """10 for 100 get a new ISIN twice in April. 60 repaid under any of the three names leave 40."""
    names = [(ISIN, "TST"), ("DE000TEST005", "MID"), ("DE000TEST009", "NEW")]
    splits = [split(date(2026, 4, n), 1, before=10, after=10, old=names[n - 1], new=names[n]) for n in (1, 2)]
    r = run(LIQUIDATION, lots=[lot(10, 100, isin=ISIN)], dividends=[replace(paid(60, day, liquidating=True), isin=named, symbol=dict(names)[named])], splits=splits)
    assert (r.dividends[0]["cost"], r.dividends[0]["due"]) == (60, 0) and [(x["symbol"], x["deductible"]) for x in r.purchases_left] == [("NEW", 40)]


def test_a_repayment_before_a_split_counts_for_the_half_share_that_was_paid_in_cash():
    """5 for 100, 60 repaid, then 1 for 2: 2 shares and money for a half. 40 are left for 2.5, so 32 for 2. The half share takes 8 with it."""
    r = run(LIQUIDATION, lots=[lot(5, 100, isin=ISIN)], dividends=[paid(60, liquidating=True)], splits=[split(APRIL, 1, 2, before=5, after=2)])
    assert [(x["quantity"], x["deductible"]) for x in r.purchases_left] == [(2, 32)]


def test_a_repayment_on_the_day_of_a_sale_comes_first():
    # The last payment and the end of the shares on one day. 40 of the 100 paid are left to deduct: 120, less 10% = 108.
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(60, liquidating=True)], trades=[trade(-10, 160)])
    assert r.sales[0].cost == 40 and (r.totals["tax"], r.totals["dividend_tax_due"]) == (D("10.80"), 0)


def test_repayments_count_in_the_order_of_their_days():
    # Only the 20 of March come before the sale of all shares in April. By May nothing is left to set against the 30.
    late = paid(30, MAY, liquidating=True)
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[late, paid(20, liquidating=True)], trades=[trade(-10, 160, APRIL)])
    assert r.sales[0].cost == 80 and r.totals["dividend_tax_due"] == D("1.50")


def test_a_repayment_after_a_sale_leaves_that_sale_alone():
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(30, MAY, liquidating=True)], trades=[trade(-5, 80, MARCH)])
    assert r.sales[0].cost == 50 and r.purchases_left[0]["deductible"] == 20


def test_a_repayment_is_matched_by_isin_when_the_ticker_differs():
    r = run(LIQUIDATION, lots=[lot(10, 100, isin=ISIN)], dividends=[paid(120, symbol="OLD", liquidating=True)], holdings=[Holding("TST", ISIN, "Test", D(10), "EUR", "s.pdf")])
    assert r.dividends[0]["cost"] == 100 and r.dividends[0]["due"] == 1       # 5% of 120 - 100


# Gains and losses are those of each sale

def test_a_gain_and_a_loss_of_one_day_stay_apart():
    # Bought for 10 and for 90, sold one by one for 50 each. Oldest first: gain 40 and loss 40, not 0 and 0.
    lots, sold = [lot(1, 10, OLD), lot(1, 90, NEW)], [trade(-1, 50, seq=1), trade(-1, 50, seq=2)]
    r = run({"lots": "fifo"}, lots=lots, trades=sold)
    assert (r.totals["gains"], r.totals["losses"], r.totals["tax"]) == (40, 40, 0) and [(s.quantity, s.proceeds, s.cost) for s in r.sales] == [(1, 50, 10), (1, 50, 90)]
    # At the average price each cost 50. Sold for 70, 60, 45 and 40: gains 20 and 10 on one line, losses 5 and 10 on another.
    r = run(lots=[lot(4, 200)], trades=[trade(-1, amount, seq=n) for n, amount in enumerate((70, 45, 60, 40))])
    assert (r.totals["gains"], r.totals["losses"]) == (30, 15) and [(s.quantity, s.amount, s.result, len(s.matches)) for s in r.sales] == [(2, 130, 30, 2), (2, 85, -15, 2)]


def test_two_short_sales_of_one_day_stay_apart():
    # Both sold for 100. Bought back for 60 and for 130: gain 40 and loss 30, not a gain of 10.
    r = run(trades=[trade(-5, 100, role="open", seq=1), trade(-5, 100, role="open", seq=2), trade(5, -60, APRIL, role="close"), trade(5, -130, MAY, role="close")])
    assert (r.totals["gains"], r.totals["losses"]) == (40, 30) and not texts(r, "short sale")


# What a line of the draft shows

def test_a_sale_names_its_purchases():
    r = run(lots=[lot(10, 100)], trades=[trade(-5, 80)])
    assert r.sales[0].quantity == 5 and r.sales[0].sources == ["old.pdf", "trades.pdf"] and "delisted" not in r.sales[0].decisions
    gone = trade(-5, 0, delisted=True)
    assert "delisted" in run(lots=[lot(5, 50)], trades=[gone]).sales[0].decisions


def test_oldest_first_shows_each_purchase_in_its_own_currency():
    # 3 of 4 shares cost 75 of 100 USD, and 75 / 1.25 = 60. The other purchase may only deduct 30 for its 5 shares, so 12 for 2.
    lots = [Lot("TST", MARCH, D(4), D(100), "USD", "old.pdf")]
    r = run({"lots": "fifo"}, lots=lots, trades=[trade(-3, 90)])
    assert r.sales[0].matches == [dict(day=MARCH, quantity=3, amount=75, currency="USD", base=60)]
    r = run({"lots": "fifo"}, lots=[lot(5, 50, deductible=D(30), deductible_currency="EUR")], trades=[trade(-2, 90)])
    assert r.sales[0].matches == [dict(day=date(2020, 1, 2), quantity=2, amount=12, currency="EUR", base=12)]


def test_the_question_about_a_market():
    sold = [trade(-1, 50, venue="IBIS"), trade(-1, 50, venue="IBIS", symbol="OTH", isin=""), trade(-1, 50, venue="", currency="USD", symbol="THIRD", isin="")]
    known, unknown = texts(run(trades=sold), "market")[::-1]
    assert known.startswith("OTH, TST (DE000TEST001): sold on IBIS. ")
    assert unknown.startswith("THIRD: sold on an unknown venue. The statement doesn't show the market. ")


def test_the_reason_for_a_market():
    reason = lambda **k: run(trades=[trade(-1, 50, **k)]).sales[0].reason
    assert reason(venue="ODD") == "Venue ODD is not known to the app"
    assert reason(venue="ODD", currency="USD").startswith("ODD: US dollar trade")
    assert reason(venue="", currency="USD", isin="US0000TEST01").startswith("No venue: US dollar trade")
    assert reason(venue="", currency="USD") == "The statement doesn't show the market"
    assert reason(venue="IBIS", sec_type="ETC") == "The app has not confirmed that type ETC can be exempt"
    assert reason(venue="IBIS", sec_type="") == "The app has not confirmed that type not printed can be exempt"
    assert reason(venue="IBIS").startswith("Xetra")


# The oldest purchase at the broker who sold the shares

A, B = dict(platform="A"), dict(platform="B")


def test_a_sale_takes_the_shares_of_its_own_broker():
    # 10 bought at A for 100 and later 10 at B for 500. The 10 sold at B for 600 are those for 500: gain 100. At A they would be those for 100.
    lots = [lot(10, 100, OLD, broker="A"), lot(10, 500, NEW, broker="B")]
    for where, gain, left in (("B", 100, [(OLD, 100, "A")]), ("A", 500, [(NEW, 500, "B")])):
        for bought in (dict(lots=lots, trades=[]), dict(lots=lots[:1], trades=[trade(10, -500, **B)]), dict(lots=lots[1:], trades=[trade(10, -100, **A)])):
            r = run({"lots": "fifo"}, lots=bought["lots"], trades=[*bought["trades"], trade(-10, 600, MAY, platform=where)])
            assert r.totals["gains"] == gain and not texts(r, "broker"), (where, bought)
            assert [(x["cost"], x["broker"]) for x in r.purchases_left] == [x[1:] for x in left]
    # With the average price each share cost 30, at both.
    assert run({"lots": "average"}, lots=lots, trades=[trade(-10, 600, MAY, **B)]).totals["gains"] == 300


def test_within_one_broker_the_oldest_still_goes_first():
    # B has 4 for 40 and 6 for 120. 5 are sold there: 40 + 20 = 60. The older 10 at A stay.
    lots = [lot(10, 1000, OLD, broker="A"), lot(4, 40, NEW, broker="B")]
    r = run({"lots": "fifo"}, lots=lots, trades=[trade(6, -120, **B), trade(-5, 100, MAY, **B)])
    assert r.totals["cost"] == 60 and [(x["quantity"], x["cost"], x["broker"]) for x in r.purchases_left] == [(10, 1000, "A"), (5, 100, "B")]


def test_shares_that_were_bought_at_another_broker_are_asked_about():
    # 15 sold at B, but only 5 were bought there, for 100. The other 10 come from A and cost 100. A purchase at B can also be missing.
    lots = [lot(12, 120, OLD, broker="A"), lot(5, 100, NEW, broker="B")]
    r = run({"lots": "fifo"}, lots=lots, trades=[trade(-15, 600, MAY, **B)])
    [asked] = texts(r, "broker")
    assert r.totals["cost"] == 200 and asked.startswith("10 of the TST that you sold at B on 2026-05-04 were bought at A") and "a purchase at B is missing" in asked
    assert not texts(run({"lots": "average"}, lots=lots, trades=[trade(-15, 600, MAY, **B)]), "broker")


def test_a_sale_that_goes_short_takes_nothing_from_another_broker():
    # B says that 5 of the 8 closed what was there and 3 opened a short position. So the 10 at A are still owned, and the 3 have no price yet.
    lots = [lot(10, 100, OLD, broker="A"), lot(5, 100, NEW, broker="B")]
    r = run({"lots": "fifo"}, lots=lots, trades=[trade(-8, 240, MAY, role="both", **B)])
    assert r.totals["cost"] == 100 and [(x["quantity"], x["broker"]) for x in r.purchases_left] == [(10, "A")] and [x[1] for x in r.short_left] == [3]


def test_a_purchase_without_its_broker_is_asked_about_only_if_that_matters():
    unknown, there = lot(10, 100, OLD), lot(10, 500, NEW, broker="B")
    asked = lambda *trades, lots=(unknown, there), **choice: texts(run({"lots": "fifo"} | choice, lots=list(lots), trades=list(trades)), "broker")
    [question] = asked(trade(-10, 600, MAY, **B))
    assert question.startswith("The app doesn't know at which broker you bought these TST: 2020-01-02 in old.pdf. ") and "as bought where they were sold" in question
    assert run({"lots": "fifo"}, lots=[unknown, there], trades=[trade(-10, 600, MAY, **B)]).totals["gains"] == 500
    assert not asked(trade(-20, 600, MAY, **B))                                         # all were sold
    assert not asked(trade(-5, 600, MAY, **B), lots=[unknown])                          # one purchase
    assert not asked(trade(-10, 600, MAY, **B), lots=[lot(10, 100, NEW), lot(10, 500, OLD, broker="B")])        # it's newer than what was sold
    assert not asked(trade(-10, 600, MAY, **B), lots=[unknown, lot(10, 500, NEW, broker="A")])                  # it goes first either way
    assert asked(trade(-10, 600, MAY, **B), lots=[lot(10, 100, NEW), lot(10, 500, OLD, broker="A")])            # the older one is at A, so it would go first
    assert not texts(run({"lots": "average"}, lots=[unknown, there], trades=[trade(-10, 600, MAY, **B)]), "broker")


def test_all_purchases_without_a_broker_are_in_one_question():
    # 12 of 30 sold. If the first purchase was elsewhere, the second goes first, and so on. The third is only sold if both others were elsewhere.
    lots = [lot(10, 100, OLD), lot(10, 300, date(2021, 1, 4)), lot(10, 500, date(2022, 1, 4))]
    r = run({"lots": "fifo"}, lots=lots, trades=[trade(-12, 900, MAY, **B), trade(-5, 900, MAY, **B)])
    [asked] = texts(r, "broker")
    assert r.totals["cost"] == 310 and "2020-01-02 in old.pdf, 2021-01-04 in old.pdf, 2022-01-04 in old.pdf." in asked


def test_a_purchase_without_its_broker_is_asked_about_also_if_only_a_later_sale_costs_something_else():
    # 10 for 20 at an unknown broker, 5 for 15 and 5 for 5 at B. 10 sold at B cost 20 either way. Then 5 more cost 15 or, if the first 10 were elsewhere, 10.
    lots = [lot(10, 20, OLD), lot(5, 15, date(2021, 1, 4), broker="B"), lot(5, 5, date(2022, 1, 4), broker="B")]
    sold = [trade(-10, 600, MAY, **B), trade(-5, 300, date(2026, 6, 10), **B)]
    r, known = run({"lots": "fifo"}, lots=lots, trades=sold), run({"lots": "fifo"}, lots=[replace(lots[0], broker="A"), *lots[1:]], trades=sold)
    assert r.totals["cost"] == 35 and known.totals["cost"] == 30 and len(texts(r, "broker")) == 1


def test_where_a_purchase_was_bought_is_asked_exactly_when_it_changes_what_is_sold():
    # Every way to place up to three unknown purchases, against the question. Each has its own price, so other shares mean another cost.
    dice = Random(63)
    for _ in range(60):
        lots = [lot(dice.randint(1, 4), 7 ** n, date(2020 + n, 1, 3), broker=dice.choice(["", "", "A", "B"])) for n in range(dice.randint(1, 5))]
        unknown = [n for n, x in enumerate(lots) if not x.broker][:3]
        lots = [x for n, x in enumerate(lots) if x.broker or n in unknown]
        unknown = [n for n, x in enumerate(lots) if not x.broker]
        sold = trade(-dice.randint(1, 9), 900, MAY, role=dice.choice(["", "", "both"]), **B)
        cost = {}
        for places in product("AB", repeat=len(unknown)):
            put = [replace(x, broker=places[unknown.index(n)]) if n in unknown else x for n, x in enumerate(lots)]
            cost[places] = run({"lots": "fifo"}, lots=put, trades=[sold]).totals["cost"]
        matters = {str(lots[n].acquired) for i, n in enumerate(unknown) if any(c != cost[*p[:i], "A" if p[i] == "B" else "B", *p[i + 1:]] for p, c in cost.items())}
        asked = texts(run({"lots": "fifo"}, lots=lots, trades=[sold]), "broker")
        assert matters == {day for q in asked for day in re.findall(r"20\d\d-01-03", q)}, (lots, sold)


def test_a_payout_of_an_employee_plan_has_no_broker():
    # 15 of 30 units: 100 + 5 x 20 = 200. Nobody sold them at a broker, so there is nothing to ask.
    plan = [Lot("AMUNDI", date(2022 + n, 1, 3), D(10), D(100 + 100 * n), "EUR", "plan.pdf") for n in range(3)]
    payout = Trade("", "AMUNDI", "stock", MAY, MAY, "", D(-15), D(600), "EUR", "payout", bought_back=True, in_payslip=False)
    others = [trade(5, -50, symbol="OTH", isin="DE000TEST009", **at) for at in (A, B)]
    r = run({"lots": "fifo"}, lots=plan, trades=[payout, *others])
    assert r.totals["cost"] == 200 and not texts(r, "broker")


def test_a_split_leaves_the_shares_at_their_broker():
    # 2 for 1: 20 at A for 100 and 20 at B for 500. 10 sold at B cost 250.
    lots = [lot(10, 100, OLD, broker="A", isin=ISIN), lot(10, 500, NEW, broker="B", isin=ISIN)]
    r = run({"lots": "fifo"}, lots=lots, trades=[trade(-10, 600, MAY, **B)], splits=[split(before=20, after=40)])
    assert r.totals["cost"] == 250 and [(x["quantity"], x["broker"]) for x in r.purchases_left] == [(20, "A"), (10, "B")]


# From the average price to the oldest first

def saved(result):
    """The file for the next year, as it's read again."""
    return [Lot(x["symbol"], x["acquired"], x["quantity"], x["cost"], x["currency"], x["source"], x["deductible"], x["deductible_currency"], x["isin"], x["platform"], broker=x["broker"]) for x in result.purchases_left]


def test_each_purchase_has_its_own_price_again():
    # 10 for 100 and 10 for 300. The file of the average price says 200 for each. 10 sold for 500 with the oldest first: gain 400, not 300.
    lots = [lot(10, 100, OLD), lot(10, 300, NEW)]
    file = saved(run({"lots": "average"}, lots=lots))
    assert [x.deductible for x in file] == [200, 200]
    r = run({"lots": "fifo"}, lots=file, trades=[trade(-10, 500)])
    [asked] = texts(r, "earlier years")
    assert r.totals["gains"] == 400 and "has the average price for TST" in asked and [x["deductible"] for x in r.purchases_left] == [300]
    assert run({"lots": "average"}, lots=file, trades=[trade(-10, 500)]).totals["gains"] == 300
    own = saved(run({"lots": "fifo"}, lots=lots))                       # a file of the oldest first already has the own prices
    assert not texts(run({"lots": "fifo"}, lots=own, trades=[trade(-10, 500)]), "earlier years") and [x.deductible for x in own] == [100, 300]


def test_what_was_deducted_with_the_average_price_is_not_deducted_again():
    # 5 of 20 shares sold at the average price of 20, so 100 of 400 is used. 5 for 50 and 10 for 300 are left, but only 300 of these 350 can still be deducted:
    # 300 / 350 of each, so the next 5 cost 42.86.
    before = run({"lots": "average", "shares_left": "oldest"}, lots=[lot(10, 100, OLD), lot(10, 300, NEW)], trades=[trade(-5, 500)])
    r = run({"lots": "fifo"}, lots=saved(before), trades=[trade(-5, 500)])
    assert before.totals["cost"] == 100 and r.totals["cost"] == D("42.86") and [round(x["deductible"], 2) for x in r.purchases_left] == [D("257.14")]


def test_without_the_rate_of_the_day_the_average_price_stays():
    # Both purchases were in dollars, on days without a rate.
    lots = [lot(10, 100, OLD, currency="USD", deductible=D(200), deductible_currency="EUR"), lot(10, 300, NEW, currency="USD", deductible=D(200), deductible_currency="EUR")]
    r = run({"lots": "fifo"}, lots=lots, trades=[trade(-10, 500)])
    [asked] = texts(r, "earlier years")
    assert r.totals["gains"] == 300 and "the exchange rate for the day of a purchase is missing" in asked


# The shares that are left

def test_each_purchase_keeps_what_it_may_still_deduct():
    # Oldest first: each has its own price. Average price: 90 in total, a third for 5 of 15 shares.
    lots = [lot(5, 60), lot(10, 30, date(2021, 1, 4))]
    left = lambda choice: [x["deductible"] for x in run({"lots": choice}, lots=lots).purchases_left]
    assert left("fifo") == [60, 30] and left("average") == [30, 60]
    assert run({"lots": "fifo"}, lots=[lot(5, 0)]).purchases_left[0]["deductible"] == 0         # shares received for free


def test_what_may_still_be_deducted_can_be_in_dollars():
    # 125 USD on the day of the purchase are 100 EUR, so 50 for half of the shares.
    r = run(lots=[lot(10, 200, MARCH, deductible=D(125), deductible_currency="USD")], trades=[trade(-5, 80, MAY)])
    assert r.sales[0].cost == 50 and r.purchases_left[0]["deductible"] == 50


def test_very_small_parts_of_a_share_stay_in_their_purchases():
    r = run({"shares_left": "spread"}, lots=[lot("0.00004", 4), lot("0.00004", 8, date(2021, 1, 4))], trades=[trade("-0.00004", 9)])
    assert [x["quantity"] for x in r.purchases_left] == [D("0.00002"), D("0.00002")]


def test_two_purchases_on_one_day_are_one_line_of_the_holdings():
    r = run(lots=[lot(5, 60), lot(10, 30)], holdings=[Holding("TST", ISIN, "Test", D(15), "EUR", "s.pdf")])
    assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(15, 90)]


def test_a_statement_with_none_left_is_compared_with_the_purchases():
    assert texts(run(lots=[lot(5, 60)], holdings=[Holding("TST", ISIN, "Test", D(0), "EUR", "s.pdf")]), "holding")


# Dividends, funds and platforms

def test_the_purchase_price_of_a_liquidated_share_counts_without_an_isin():
    """Bought for 60, and no document links the ticker to the ISIN of the payment. 5% of 100 - 60 is 2."""
    r = run(LIQUIDATION, lots=[lot(1, 60)], dividends=[paid(100, liquidating=True)])
    assert (r.dividends[0]["cost"], r.dividends[0]["due"]) == (60, 2)


def test_two_dividends_of_one_company():
    # 60 + 40 gross and 2 + 1 withheld. 5% of 100 is 5, less 3.
    row, = run(dividends=[paid(60, tax=2, isin="US0000TEST01"), paid(40, MAY, 1, isin="US0000TEST01")]).dividends
    assert (row["country"], row["gross"], row["foreign_tax"], row["credit"], row["due"]) == ("САЩ", 100, 3, 3, 2)
    assert "liquidating_payment" not in row["decision"]


@pytest.mark.parametrize("isin, country", [("US0000TEST01", "САЩ"), ("DE000TEST001", "Германия"), ("XX0000TEST01", "?")])
def test_the_country_comes_from_the_start_of_the_isin(isin, country):
    r = run(dividends=[paid(60, isin=isin)], lots=[lot(5, 50, isin=isin)], holdings=[Holding("TST", isin, "Test", D(5), "EUR", "s")])
    assert [x["country"] for x in (*r.dividends, *r.holdings)] == [country] * 2 and [q.topic for q in r.questions] == ["country"] * (country == "?")


def test_a_dividend_without_foreign_tax_has_no_credit_to_show():
    row, = run(dividends=[paid(60), paid(40, liquidating=True)]).dividends
    assert row["allowed_credit"] == 0 and row["decision"].count("liquidating_payment") == 1
    assert run(dividends=[paid(60, isin="XX0000TEST01")]).dividends[0]["country"] == "?"


def test_fund_income_as_a_dividend_uses_the_rate_of_its_day():
    # 100 USD on 4 May are 62.50 EUR. The interest after it is still counted.
    r = run({"fund_income": "8143"}, income=[Income("Fund", "fund", D(100), "USD", "f.pdf", MAY, "IE000TEST001"), Income("P2P", "603", D(20), "EUR", "p.pdf")])
    assert r.dividends[0]["gross"] == D("62.50") and r.totals["603"] == 20


def test_half_a_cent_is_rounded_up():
    r = run(income=[Income("P2P", "603", D("40.025"), "EUR", "p.pdf"), Income("P2P", "606", D("40.035"), "EUR", "p.pdf")])
    assert (r.totals["603"], r.totals["606"]) == (D("40.03"), D("40.04"))


def test_two_funds_without_an_isin_stay_apart():
    r = run({"fund_income": "8143"}, income=[Income(name, "fund", D(100), "EUR", "f.pdf") for name in ("Fund A", "Fund B")])
    assert [(d["payer"], d["due"]) for d in r.dividends] == [("Fund A", 5), ("Fund B", 5)]


def test_gains_of_platforms_in_dollars_use_the_rate_of_31_december():
    gains = [Gain("P2P", D(100), D(40), "USD", "p.pdf")]
    assert run(gains=gains).totals["606"] == 50                       # 100 / 2, and losses are not deducted
    r = run({"p2p_gains": "508"}, gains=gains)
    assert (r.totals["gains"], r.totals["losses"]) == (50, 20)


def test_gains_of_platforms_and_small_gains_reach_the_totals():
    # A sale for 10.50 that cost 10, and a platform with 100 gains and 40 losses.
    r = run({"p2p_gains": "508"}, lots=[lot(1, 10)], trades=[trade(-1, "10.50")], gains=[Gain("P2P", D(100), D(40), "EUR", "p.pdf")])
    assert [r.totals[k] for k in ("gains", "losses", "sale_price", "cost")] == [D("100.50"), 40, D("110.50"), 50]
    assert r.platform_gains[0]["net"] == 60 and r.totals["taxable_sales"] == D("54.45")      # 60.50 less 10%


def test_a_payment_in_dollars_uses_the_rate_of_its_day():
    # 100 USD on 2 March are 80 EUR, set against the 100 paid. The document names only the ticker.
    r = run(LIQUIDATION, lots=[lot(10, 100)], dividends=[paid(100, liquidating=True, isin="", currency="USD")], holdings=[Holding("TST", ISIN, "Test", D(10), "EUR", "s.pdf")])
    assert r.purchases_left[0]["deductible"] == 20 and list(r.liquidation_cost.values()) == [80]


def test_gains_of_two_loan_platforms_and_where_they_come_from():
    # 100 USD on 31 December are 50 EUR.
    gains = [Gain("Loans", D(100), D(10), "USD", "a.pdf"), Gain("More", D(20), D(0), "EUR", "b.pdf")]
    r = run({"p2p_gains": "606"}, gains=gains)
    assert [(i["original"], i["currency"], i["amount"], i["source"]) for i in r.income] == [(100, "USD", 50, "a.pdf"), (20, "EUR", 20, "b.pdf")]
    r = run({"p2p_gains": "508"}, gains=gains)
    assert [(q.topic, q.source) for q in r.questions] == [("rate", "a.pdf"), ("loan prices", "a.pdf"), ("loan prices", "b.pdf")]


# Where a line comes from and why it is there

NEW_YEAR = dict(settled=date(2027, 1, 4))


@pytest.mark.parametrize("topic, records", [
    ("missing purchase", dict(trades=[trade(-5, 80)])),
    ("year end", dict(trades=[trade(-5, 80, date(2026, 12, 30), **NEW_YEAR)], lots=[lot(5, 50)])),
    ("year end", dict(trades=[trade(-5, 80, role="open"), trade(5, -50, date(2026, 12, 30), "close", **NEW_YEAR)])),
    ("short sale", dict(trades=[trade(-5, 80, role="open")])),                                       # still open
    ("short sale", dict(trades=[trade(5, -80, role="close")])),                                      # sold last year
    ("short sale", dict(trades=[trade(5, -80, role="both")])),
    ("short sale", dict(trades=[trade(-5, 80, role="both"), trade(5, -80, MAY, "close")])),
    ("short sale", dict(holdings=[Holding("TST", ISIN, "Test", D(-5), "EUR", "trades.pdf")])),
    ("holding", dict(holdings=[Holding("TST", ISIN, "Test", D(5), "EUR", "trades.pdf")])),
    ("country", dict(holdings=[Holding("TST", "XX0000TEST01", "Test", D(5), "EUR", "trades.pdf")], lots=[lot(5, 50)])),
    ("rate", dict(income=[Income("P2P", "603", D(5), "USD", "trades.pdf")]))])
def test_every_question_names_its_document_and_what_it_is_about(topic, records):
    found = [q for q in run(**records).questions if q.topic == topic]
    assert found and all(q.source == "trades.pdf" and ("TST" in q.text or "P2P" in q.text) for q in found)


def test_every_line_names_its_document_and_its_reason():
    fund = Income("Fund", "fund", D(100), "EUR", "fund.pdf", isin="IE000TEST001")
    held = Holding("TST", ISIN, "Test", D(5), "EUR", "held.pdf")
    r = run({"p2p_gains": "508", "fund_income": "8143"}, notes=["left out"], lots=[lot(5, 50)], holdings=[held], dividends=[paid(60)], income=[fund], gains=[Gain("P2P", D(5), D(1), "EUR", "p.pdf")])
    assert [(d["payer"], d["source"]) for d in r.dividends] == [("Test", "dividends.pdf"), ("Fund", "fund.pdf")]
    assert (r.holdings[0]["source"], r.holdings[0]["decision"]) == ("held.pdf", "holdings")
    assert (r.platform_gains[0]["source"], r.platform_gains[0]["decision"], r.notes) == ("p.pdf", "p2p_gains", ["left out"])
    reasons = lambda venue: run(lots=[lot(5, 50)], trades=[trade(-5, 80, venue=venue)]).sales[0].decisions
    assert "exempt_market" in reasons("IBIS") and "taxable_market" in run(lots=[lot(5, 50)], trades=[trade(-5, 80, venue="GETTEX", kind="option")]).sales[0].decisions


def test_what_a_sale_was_matched_with():
    r = run(lots=[lot(10, 100)], trades=[trade(-5, 80)])
    assert r.sales[0].matches == [dict(day=None, quantity=5, amount=50, currency="EUR", base=50)]
    r = run(trades=[trade(-10, 1000, role="open", currency="USD"), trade(10, -800, MAY, "close", currency="USD")])      # 800 / 1.60
    assert r.sales[0].matches == [dict(day=MAY, quantity=10, amount=800, currency="USD", base=500)]


def test_a_short_position_without_an_isin():
    r = run(trades=[trade(-10, 1000, role="open", isin="")], holdings=[Holding("TST", "", "Test", D(-10), "EUR", "s.pdf")])
    assert not [t for t in texts(r, "short sale") if "The statement shows" in t]


def test_the_lists_of_shares_left_show_the_day_of_each_purchase():
    r = run(lots=[lot(5, 60), lot(10, 30, date(2021, 1, 4))], trades=[trade(-3, 80)], holdings=[Holding("TST", ISIN, "Test", D(12), "EUR", "s.pdf")])
    assert [p["acquired"] for p in point(r, "shares_left")["lists"][0]["purchases"]] == [date(2020, 1, 2), date(2021, 1, 4)]


def test_unknown_settings_are_refused_by_name():
    for wrong, says in ((lambda: load_rules(1999), "1999"), (lambda: run(policy="bold"), "bold"), (lambda: run({"lots": "lifo"}), "lots = lifo"), (lambda: run({"odd": "x"}), "odd = x")):
        with pytest.raises(ValueError, match=says):
            wrong()


# Purchases of earlier years

def asked(r, topic):
    return [(q.text, q.source) for q in r.questions if q.topic == topic]


@pytest.mark.parametrize("covered, where", [
    ([], "Interactive Brokers statements of 2025"),
    ([("Interactive Brokers", 2025), ("Interactive Brokers", 2024)], "Interactive Brokers statements of 2023"),
    ([("Interactive Brokers", 2024)], "Interactive Brokers statements of 2025"),        # a gap, so 2025 comes first
    ([("Other", 2025), ("Interactive Brokers", 2025)], "Interactive Brokers statements of 2024")])
def test_where_to_look_for_a_missing_purchase(covered, where):
    r = run(trades=[trade(-5, 80)], covered=covered)
    assert f"Look in the {where} and earlier" in texts(r, "missing purchase")[0]


@pytest.mark.parametrize("covered, where", [([("Bank", 2025)], "Bank statements of 2024"), ([("Bank", 2025), ("Other", 2025)], "statements of 2025")])
def test_where_to_look_when_the_platform_is_not_known(covered, where):
    r = run(holdings=[Holding("TST", ISIN, "Test", D(5), "EUR", "held.pdf")], covered=covered)
    assert f"Look in the {where} and earlier" in texts(r, "holding")[0]


def test_only_sales_of_the_same_share_are_counted_as_sold():
    # 5 TST are sold and 4 more are sold short. The other share has its own question.
    other = dict(symbol="OTH", isin="DE000TEST002")
    r = run(trades=[trade(-2, 50, seq=1), trade(-3, 90, MAY, seq=2), trade(-4, 90, date(2026, 6, 1), "open"), trade(-7, 70, **other), trade(D("0.5"), -9, date(2026, 7, 1), "close")])
    assert [t.split(" have")[0] for t in sorted(texts(r, "missing purchase"))] == ["5 of the 5 TST sold", "7 of the 7 OTH sold"]
    assert r.no_purchase == {"TST": 5, "OTH": 7}


def test_a_purchase_on_file_comes_before_a_trade_of_the_same_day():
    # 5 for 50 were already there, 5 for 100 are bought. Oldest first, the 5 that are sold cost 50.
    r = run({"lots": "fifo"}, lots=[lot(5, 50, MARCH)], trades=[trade(5, -100), trade(-5, 200, MAY)])
    assert r.sales[0].cost == 50


def test_closing_a_short_sale_of_an_earlier_year():
    # The purchase of 3 closes a sale that no document shows. It doesn't stop the sale of the year. The other one names its document.
    r = run(earlier=[trade(3, -30, date(2025, 3, 3), "close")], lots=[lot(5, 50)], trades=[trade(-5, 80)])
    assert r.totals["gains"] == 30
    r = run(earlier=[trade(-3, 30, date(2025, 3, 3), "open")], trades=[trade(3, -20, role="close", source="this year.pdf")])
    (text, source), = asked(r, "short sale")
    assert "never deducted" in text and source == "this year.pdf" and not r.sales


def test_a_sale_around_new_year_stays_in_the_year_of_its_return():
    late = trade(-5, 80, date(2026, 12, 30), settled=date(2027, 1, 4))
    assert "leaves it to the earlier year" not in texts(run(lots=[lot(5, 50)], trades=[late]), "year end")[0]
    early = trade(-5, 80, date(2025, 12, 30), settled=date(2026, 1, 2))
    r = run(lots=[lot(5, 50)], earlier=[early])
    assert "leaves it to the earlier year" in texts(r, "year end")[0] and not r.sales


def test_all_short_positions_are_passed_on():
    r = run(trades=[trade(-3, 30, role="open"), trade(-4, 40, role="open", symbol="OTH", isin="DE000TEST002")])
    assert [(t.symbol, quantity) for t, quantity, _ in r.short_left] == [("TST", 3), ("OTH", 4)]


def test_every_share_owned_is_looked_at():
    # A short position, one share on two platforms, and another share after them.
    held = lambda symbol, isin, quantity, file: Holding(symbol, isin, symbol, D(quantity), "EUR", file)
    r = run(lots=[lot(5, 50), lot(9, 90, symbol="OTH")], trades=[trade(-3, 30, role="open", symbol="SHR", isin="DE000TEST003")],
            holdings=[held("SHR", "DE000TEST003", -3, "a.pdf"), held("TST", ISIN, 2, "a.pdf"), held("TST", ISIN, 3, "b.pdf"), held("OTH", "DE000TEST002", 4, "b.pdf")])
    assert [(h["symbol"], h["quantity"]) for h in r.holdings] == [("TST", 5), ("OTH", 9)]
    (text, source), = asked(r, "holding")
    assert text.startswith("The purchases on file leave 9 OTH, but you owned 4") and source == "b.pdf"


def test_older_sales_of_one_of_two_shares_with_the_same_ticker():
    two = "DE000TEST002"
    r = run(oversold=[trade(-2, 10, date(2025, 5, 6), isin=two)], trades=[trade(5, -50, isin=two), trade(-1, 9, APRIL, isin=two), trade(5, -70, MAY)],
            holdings=[Holding("TST", isin, "Test", D(5), "EUR", "held.pdf") for isin in (ISIN, two)])
    assert r.unsure_price == ["TST"]


def test_older_sales_without_a_purchase():
    old = lambda q, day, **other: trade(-q, 10, day, source=f"{day.year}.pdf", **other)
    covered = [("Interactive Brokers", 2025), ("Other", 2025)]
    found = [old(2, date(2024, 5, 6)), old(3, date(2025, 5, 6))]
    # Nothing of the first share is left, sold or bought now, so only the second one matters.
    r = run(oversold=[old(1, date(2025, 2, 3), symbol="GONE", isin="DE000TEST002"), *found], lots=[lot(4, 40, isin=ISIN)], covered=covered)
    (text, source), = asked(r, "missing purchase")
    assert text.startswith("5 TST, sold by 2025-05-06, have") and "Interactive Brokers statements of 2024" in text and source == "2024.pdf, 2025.pdf"
    assert r.unsure_price == []                     # not sold this year
    other = trade(-1, 9, symbol="OTH", isin="DE000TEST002")
    assert run(oversold=found, lots=[lot(4, 40, isin=ISIN)], trades=[other]).unsure_price == []
    assert run(oversold=found, lots=[lot(4, 40, isin=ISIN)], trades=[trade(-1, 9)]).unsure_price == ["TST"]
    assert run(oversold=found, lots=[lot(4, 40, isin=ISIN)], trades=[trade(-1, 9, isin="")]).unsure_price == ["TST"]


def test_shares_that_no_statement_lists():
    r = run(earlier=[trade(1, -10, date(2025, 3, 3), kind="option", symbol="OPT 1", isin="")], trades=[trade(1, -10, kind="option", symbol="OPT 2", isin=""), trade(3, -30)],
            lots=[lot(2, 0, symbol="FREE", isin="DE000TEST002")])
    assert "you still own 2 FREE, 3 TST, but" in texts(r, "holding")[0]


def test_a_split_of_one_of_two_shares_with_the_same_ticker():
    # Only the first one has twice as many shares after the split. 10 of its 20 cost 50.
    two = "DE000TEST002"
    held = [Holding("TST", isin, "Test", D(quantity), "EUR", "held.pdf") for isin, quantity in ((ISIN, 10), (two, 10))]
    r = run(lots=[lot(10, 100, isin=ISIN), lot(9, 600, isin=two)], trades=[trade(1, -100, isin=two), trade(-10, 90, MAY)], splits=[split()], holdings=held)
    assert r.sales[0].cost == 50 and [(x["isin"], x["quantity"]) for x in r.purchases_left] == [(two, 9), (two, 1), (ISIN, 10)]


def test_a_split_of_the_share_that_had_the_ticker_first():
    # The other share with this ticker has the later trade. 10 of the 20 cost 50.
    two = "DE000TEST002"
    r = run(trades=[trade(10, -100, isin=two), trade(10, -700, APRIL), trade(-10, 90, date(2026, 6, 1), isin=two)], splits=[split(day=MAY, old=(two, "TST"), new=(two, "TST"))],
            holdings=[Holding("TST", isin, "Test", D(10), "EUR", "held.pdf") for isin in (ISIN, two)])
    assert r.sales[0].cost == 50 and [(x["isin"], x["quantity"]) for x in r.purchases_left] == [(ISIN, 10), (two, 10)]


def test_a_split_that_shows_no_isin():
    r = run(lots=[lot(10, 100)], trades=[trade(-5, 80, MAY, symbol="NEW", isin="")], splits=[split(old=("", "TST"), new=("", "NEW"))])
    assert r.sales[0].cost == 25 and not texts(r, "missing purchase")


# Foreign tax on interest

def interest(amount, tax, country, source="a.pdf", **other):
    return replace(Income("Broker", "603", D(amount), "EUR", source, MARCH, tax=D(tax), taxed=D(amount), country=country), **other)


def test_foreign_tax_on_interest_is_added_up_per_country():
    # Germany and Ireland may take 5%, so 50 + 10 = 60 of the 1200 there, and all of the 20 in Ireland. Those without a credit come first.
    r = run({"interest_credit": "treaty"}, income=[interest(100, 0, "AT"), interest(100, 1, ""), interest(100, 1, "DK", "dk.pdf"), interest(100, 2, "XX", "xx.pdf"), interest(100, 3, "BG", "bg.pdf"),
                                                  interest(1000, 200, "DE"), interest(200, 40, "DE", "b.pdf"), interest(400, 20, "IE", "b.pdf")])
    assert [(c["country"], c["within_treaty"], c["credit"], c["sources"]) for c in r.credits] == [("DE", 60, 60, ["a.pdf", "b.pdf"]), ("IE", 20, 20, ["b.pdf"])]
    (first, a), (denmark, dk), (unknown, xx), (named, bg) = asked(r, "foreign tax")
    assert "with a known country" in first and "lets only Bulgaria tax it" in denmark and "withheld in XX." in unknown and "withheld in България." in named
    assert (a, dk, xx, bg) == ("a.pdf", "dk.pdf", "xx.pdf", "bg.pdf")


# Points about lending platforms

def test_interest_on_notes_is_taxed_until_you_choose_otherwise():
    paid = lambda code, amount, tax: Income("Loans", code, D(amount), "EUR", "l.pdf", tax=D(tax), taxed=D(amount) if tax else D(0), country="LV")
    income = [paid("603", 100, 0), paid("notes", 200, 10)]
    r = run(income=income)                          # 300, tax 30, less the 10 that were withheld: 20, and 5% off is 19
    assert (r.totals["603"], r.totals["foreign_credit"], r.totals["due"]) == (300, 10, 19) and not r.notes
    assert [i["decision"] for i in r.income] == ["interest", "note_interest"]
    free = run({"note_interest": "exempt"}, income=income)          # 100, tax 10. What was withheld from the tax-free part can't lower it
    assert (free.totals["603"], free.totals["foreign_credit"], free.totals["left_to_pay"]) == (100, 0, 10)
    assert [(n.topic, n.source) for n in free.notes] == [("note_interest", "l.pdf")] and "200 EUR of interest on Notes from Loans" in free.notes[0].text and "The 10 EUR withheld" in free.notes[0].text
    assert point(r, "note_interest")["tax_change"] == free.totals["due"] - r.totals["due"] == 9 - 19
    assert not any(p["name"] == "note_interest" for p in run(income=income[:1]).open_points)


@pytest.mark.parametrize("added, paid, now, later", [(5, 5, 5, 5), (7, 5, 7, 5), (3, 40, 3, 40)])
def test_interest_that_was_paid_out_is_not_taxed_twice(added, paid, now, later):
    """100 put in, 5 of interest, 105 withdrawn: the report shows 5 as added and 5 as paid out, but it's the same 5."""
    income = [Income("Loans", code, D(x), "EUR", "l.pdf") for code, x in (("accrued", added), ("paid_out", paid))] + [Income("Loans", "accrued", D(100), "EUR", "other.pdf")]
    r, late = run(income=income), run({"accrued_interest": "exclude"}, income=income)
    assert (r.totals["603"], late.totals["603"]) == (now + 100, later)
    (asked,), asked_late = texts(r, "accrued_interest"), texts(late, "accrued_interest")
    assert f"paid out {paid} EUR" in asked and f"counts only the {added} EUR added in 2026" in asked and ("choose “counted when withdrawn”" in asked) == (added != paid)
    assert [f"counts all of it, but not the {added} EUR added in 2026" in q and "choose “counted now”" in q for q in asked_late] == [True] * (added != paid)        # else both ways give the same
    assert [n.text.split(". Interest")[0] for n in late.notes] == [f"{x} EUR of interest that Loans added in 2026. Only what was paid out counts, {y} EUR by this document" for x, y in ((added, paid), (100, 0))] and not r.notes
    assert not texts(run(income=income[::2]), "accrued_interest") + texts(run({"accrued_interest": "exclude"}, income=income[::2]), "accrued_interest")            # nothing was paid out


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
def test_interest_that_was_only_added_is_left_out_and_named(year):
    """7 were added and nothing was paid out. If they counted, the tax would be 0.70 more."""
    rules = load_rules(year)
    r = Engine(rules, RATES).run(records := Records(income=[Income("Loans", "accrued", D(7), rules["currency"], "l.pdf")], questions=[Question("accrued_interest", "lacks a column", "old.pdf")]))
    html = as_html(r, rules)
    top, rest = html.split("Questions to settle")
    assert r.totals["603"] == 0 and not texts(r, "accrued_interest") and "It&#x27;s taxed in the year when it&#x27;s paid out" in top and f"you pay 0.70 {rules['currency']} more" in top and "accrued_interest = &quot;include&quot;" in top
    left_out = rest[rest.index("Left out of the draft"):]
    assert f"7 {rules['currency']} of interest that Loans added in {year}" in left_out and f"Interest that was added in {year}: this report doesn&#x27;t show it" in left_out and "old.pdf" in left_out
    r = Engine(rules, RATES, policy="cautious").run(records)
    assert r.totals["603"] == 7 and not r.notes and texts(r, "accrued_interest") == ["lacks a column"] and "taxed in the year when" not in as_html(r, rules)


def test_paid_out_interest_is_compared_with_what_the_same_platform_added():
    """Both are typed from the same notes. Without the names, 10 added at Alfa would look like the 10 that Beta paid out, and nobody would be asked."""
    r = run({"accrued_interest": "exclude"}, income=[Income("Alfa", "accrued", D(10), "EUR", "my notes"), Income("Alfa", "paid_out", D(3), "USD", "my notes"), Income("Beta", "paid_out", D(10), "EUR", "my notes")])
    assert [q.split(" of interest")[0] for q in texts(r, "accrued_interest")] == ["Alfa paid out 3 USD", "Beta paid out 10 EUR"] and "counts, 0 EUR by this document" in r.notes[0].text


@pytest.mark.parametrize("year, in_year, in_all", [(2026, "5,112.92 EUR in 2026", "20,451.68 EUR of what you lent since 2021"), (2025, "10,000 BGN in 2025", "40,000 BGN of what you lent since 2020")])
def test_loans_that_can_belong_in_the_return(year, in_year, in_all):
    rules = load_rules(year)
    r = Engine(rules, RATES).run(Records(lent=[("P1", "a.pdf"), ("P2", "b.pdf"), ("P1", "a.pdf")]))
    q, = r.questions
    assert q.topic == "loans_given" and q.source == "a.pdf, b.pdf" and "into P1, P2." in q.text and in_year in q.text and in_all in q.text
    assert rules["decisions"]["loans_given"]["quote"] in as_html(r, rules)
    assert not Engine(rules, RATES).run(Records()).questions


def test_what_you_pay_without_the_discount():
    r = run(income=[Income("P2P", "603", D(1000), "EUR", "p.pdf")])                # tax 100, 5% off
    assert (r.totals["due"], r.totals["due_late"]) == (95, 100) and "To pay without the discount" in as_html(r, load_rules(2026))
    r = run(income=[Income("P2P", "603", D(100000), "EUR", "p.pdf")])              # the most that comes off is 255.65
    assert (r.totals["due"], r.totals["due_late"]) == (9744, 10000)
    r = run(income=[Income("P2P", "603", D(109), "EUR", "p.pdf")])                 # 10.90 or 10.36, so 10 either way
    assert (r.totals["due"], r.totals["due_late"]) == (10, 10) and "without the discount" not in as_html(r, load_rules(2026))
