"""Invented data only."""
from datetime import date
from dataclasses import replace
from decimal import Decimal as D

import pytest

from bgtax.engine import Engine, load_rules
from bgtax.model import Lot
from bgtax.rates import Rates
from bgtax.readers import amundi
from bgtax.readers.pdf import UnreadableStatement


def page(total="1 200,50", first="1 100,50", ref="O-1", day="06/15/2022"):
    return f"""SUBSCRIPTION FOR CAPITAL INCREASE
+ {total} €
Launched on the June 16, 2022
Reference number of this transaction : : {ref}
SUMMARY REPORT
CREDIT / SUBSCRIPTION
PLAN A
{day}
+ {first} €
+ 10,1234
PLAN A
{day}
+ 100.00 €
+ 1.0000
Amundi Group
"""


def test_subscriptions_become_one_holding_with_dated_lots():
    r = amundi.transactions(page() + page(ref="O-2"), 2026, "a.pdf")
    r.lots.append(Lot("AMUNDI", date(2023, 6, 20), D(2), D(20), "EUR", "typed"))
    amundi.finish(r)
    assert [x.cost for x in r.lots[:2]] == [D("1100.50"), D("100.00")] and r.lots[0].acquired == date(2022, 6, 15)
    out = Engine(load_rules(2026), Rates()).run(r)
    assert [(h["country"], h["fund"], h["quantity"]) for h in out.holdings] == [("Франция", True, D("22.2468")), ("Франция", True, 2)]
    assert [q.topic for q in out.questions] == ["amundi"]


@pytest.mark.parametrize("text", [page(total="1 200,51"), page(day="01/15/2022"), page() + "REDEMPTION", page() + "Reference number of this transaction",
                                  "something else"])
def test_unclear_reports_are_refused(text):
    with pytest.raises(UnreadableStatement):
        amundi.transactions(text, 2026, "a.pdf")


def test_same_transaction_in_two_files_counts_once():
    r = amundi.transactions(page(), 2026, "a.pdf").add(amundi.transactions(page(), 2026, "b.pdf"))
    amundi.finish(r)
    once = amundi.transactions(page(), 2026, "a.pdf")
    amundi.finish(once)
    assert r.holdings == once.holdings and r.lots == once.lots
    r = amundi.transactions(page(), 2026, "a.pdf").add(amundi.transactions(page(), 2026, "b.pdf"))
    r.lots[-1] = replace(r.lots[-1], cost=r.lots[-1].cost + 1)
    with pytest.raises(UnreadableStatement):
        amundi.finish(r)


def test_later_year_is_refused():
    with pytest.raises(UnreadableStatement):
        amundi.transactions(page(), 2021, "a.pdf")


@pytest.mark.parametrize("text, value", [("1 234,56", "1234.56"), ("1,234.56", "1234.56"), ("765.43", "765.43"), ("300,00", "300.00"), ("12", "12")])
def test_numbers(text, value):
    assert amundi._number(text) == D(value)


PICTURE = """[read from a picture]
01/02/2023,10:00 Employee shareholding account
SUBSCRIPTIONFOR CAPITALINCREASE
1,300.00 毛
Launched on the June 15, 2022
Reference number of this transaction : : 0-555
D0NE on June 15, 2022
SUMMARYREPORT
PLAN A
06/15/2022
+ 1,200.00 E
+ 96.0000
PLAN A
06/15/2022
+ 100.00 
+ 8.0000
1/2"""


def test_page_read_from_a_picture():
    r = amundi.transactions(page() + PICTURE, 2026, "a.pdf")
    assert [(x.cost, x.quantity) for x in r.lots[2:]] == [(1200, 96), (100, 8)] and r.lots[3].source == "a.pdf, O-555"


@pytest.mark.parametrize("wrong", [("96.0000", "98.0000"), ("+ 1,200.00", "+ 1,200.80"), ("+ 8.0000", "+ 80000")])
def test_misread_picture_is_refused(wrong):
    with pytest.raises(UnreadableStatement):
        amundi.transactions(PICTURE.replace(*wrong), 2026, "a.pdf")
