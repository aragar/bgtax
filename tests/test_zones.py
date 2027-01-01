"""Statements print their times in UTC or in the time of New York. Late in the evening it is already the next day in Bulgaria. Invented data only."""
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

import samples
from bgtax import cli, copies, screen
from bgtax.engine import Engine, load_rules
from bgtax.model import Dividend, Income, Lot, Records, Trade
from bgtax.rates import Rates
from bgtax.readers.zones import NEW_YORK, UTC, other_day
from test_history import asked, bought, run as with_list, trade
from test_trading212 import HEAD

EVENING, NEXT = date(2026, 3, 2), date(2026, 3, 3)
# A dollar is worth half a euro on the 2nd of March, and a whole one on the 3rd. On the last day of the year and the first of the next one it's the same.
RATES = Rates([dict(date=day, base="EUR", quote="USD", units="1", rate=rate) for day, rate in (("2026-02-02", "1"), ("2026-03-02", "2"), ("2026-03-03", "1"), ("2026-12-31", "2"), ("2027-01-04", "1"))])


@pytest.mark.parametrize("zone, time, other", [
    (UTC, "2026-01-15 21:59", None), (UTC, "2026-01-15 22:00", "2026-01-16"),           # two hours ahead in winter
    (UTC, "2026-07-15 20:59", None), (UTC, "2026-07-15 21:00", "2026-07-16"),           # three in summer
    (UTC, "2026-03-28 21:30", None), (UTC, "2026-03-29 21:30", "2026-03-30"),           # from the last Sunday of March
    (UTC, "2026-10-24 21:30", "2026-10-25"), (UTC, "2026-10-25 21:30", None),           # to the last one of October
    (UTC, "2026-12-31 21:59", None), (UTC, "2026-12-31 22:00", "2027-01-01"), (UTC, "2027-01-01 00:00", None),
    (NEW_YORK, "2026-01-15 16:59", None), (NEW_YORK, "2026-01-15 17:00", "2026-01-16"), (NEW_YORK, "2026-07-15 17:00", "2026-07-16"),           # seven hours
    (NEW_YORK, "2026-03-09 17:30", None), (NEW_YORK, "2026-03-09 18:00", "2026-03-10"), (NEW_YORK, "2026-10-26 17:30", None),          # six, while only one of the two has summer time
    (NEW_YORK, "2026-12-31 16:59", None), (NEW_YORK, "2026-12-31 17:00", "2027-01-01")])
def test_the_day_in_bulgaria(zone, time, other):
    assert other_day(datetime.fromisoformat(time), zone) == (other and date.fromisoformat(other))


@pytest.mark.parametrize("zone, name", [(UTC, "UTC"), (NEW_YORK, "America/New_York")])
def test_it_is_the_same_as_in_the_official_list_of_time_zones(zone, name):
    """Every half hour from 2023 to 2027. A time that the clocks skip or show twice is left out."""
    try:
        there, here = ZoneInfo(name), ZoneInfo("Europe/Sofia")
    except ZoneInfoNotFoundError:
        pytest.skip("this computer has no list of time zones")
    time = datetime(2023, 1, 1)
    while time.year < 2028:
        known = time.replace(tzinfo=there)
        if known.utcoffset() == known.replace(fold=1).utcoffset():
            assert (other_day(time, zone) or time.date()) == known.astimezone(here).date(), time
        time += timedelta(minutes=30)


LATE = [("ibkr-trades/01-order-and-executions", "2026-03-02, 10:00:01", "2026-03-02, 17:00:00", "2026-03-03"),
        ("ibkr-csv/02-one-account", "2026-06-19, 16:20:00", "2026-06-19, 17:00:00", "2026-06-20"),
        ("revolut-securities/01-several-years", "05 Mar 2026 10:00:00", "05 Mar 2026 22:00:00", "2026-03-06"),
        ("revolut-excel/01-one-year", "2026-05-05T14:30:00", "2026-05-05T21:00:00", "2026-05-06"),
        ("revolut-excel/01-one-year", "2026-06-15T10:00:00", "2026-06-15T21:00:00", "2026-06-16"),          # a dividend, like those of the next two files
        ("revolut-securities/01-several-years", "07 Mar 2026 10:00:00", "07 Mar 2026 22:00:00", "2026-03-08"),
        ("trading212/01-trades-dividends-and-interest", "2026-05-05 14:45:10", "2026-05-05 21:00:00", "2026-05-06"),
        ("trading212/01-trades-dividends-and-interest", "2026-06-15 10:00:00", "2026-06-15 21:00:00", "2026-06-16"),
        ("etoro/01-shares-dividends-and-a-cfd", "08/07/2026 09:20:10", "08/07/2026 21:00:00", "2026-07-09"),
        ("etoro/01-shares-dividends-and-a-cfd", "30/06/2026 05:00:00", "30/06/2026 21:00:00", "2026-07-01")]          # interest


@pytest.mark.parametrize("name, old, new, other", LATE)
def test_each_reader_knows_the_zone_of_its_file(name, old, new, other):
    text, read = samples.text(name), cli.READERS[name.split("/")[0]]
    late = lambda text: {x.local for r in [read(text, 2026, "s")] for x in [*r.trades, *r.dividends, *r.income] if x.local}
    assert old in text and not late(text) and late(text.replace(old, new)) == {date.fromisoformat(other)}


def draft(choice="trade", others=(), **records):
    return Engine(load_rules(2026), RATES, choices={"rate_date": choice, **dict(others)}).run(Records(**records))


def sold(quantity, amount, day=EVENING, local=NEXT, **more):
    return Trade("Interactive Brokers", "TST", "option", day, more.pop("settled", day), "", D(quantity), D(amount), "USD", "s", local=local, **more)


def test_the_choice_decides_the_rate_of_trades_and_payments():
    """On the 2nd a dollar is worth 0.50, on the 3rd 1.00. Bought for 40 and sold for 100 dollars: 20 and 50, or 40 and 100. A dividend of 10 dollars and interest of 6 are 5 and 3, or 10 and 6."""
    records = dict(trades=[sold(1, -40), sold(-1, 100, seq=1)], dividends=[Dividend("TST", "US0000TEST01", "Test", EVENING, D(10), D(0), "USD", "s", local=NEXT)],
                   income=[Income("Trading 212", "603", D(6), "USD", "s", EVENING, local=NEXT)])
    for choice, cost, price, paid, interest in (("trade", 20, 50, 5, 3), ("settled", 20, 50, 5, 3), ("bulgaria", 40, 100, 10, 6)):
        r = draft(choice, **records)
        assert [(s.day, s.cost, s.proceeds) for s in r.sales] == [(NEXT if choice == "bulgaria" else EVENING, cost, price)] and [d["gross"] for d in r.dividends] == [paid] and [i["amount"] for i in r.income] == [interest]
        assert not asked(r, "year end")


def test_the_choice_decides_the_rate_of_a_liquidating_payment_and_of_foreign_tax_too():
    """10 dollars for a share that cost 60 euro take 5 or 10 off its price. Of 6 dollars of interest from Ireland 1.20 were withheld."""
    share = Lot("TST", date(2026, 2, 2), D(1), D(60), "EUR", "s", isin="US0000TEST01")
    paid = Dividend("TST", "US0000TEST01", "Test", EVENING, D(10), D(0), "USD", "s", liquidating=True, local=NEXT)
    interest = Income("Broker", "603", D(6), "USD", "s", EVENING, tax=D("1.20"), taxed=D(6), country="IE", local=NEXT)
    for choice, cost, tax in (("trade", 5, D("0.60")), ("bulgaria", 10, D("1.20"))):
        r = draft(choice, {"liquidating_payment": "liquidation"}, lots=[share], dividends=[paid], income=[interest])
        assert [d["cost"] for d in r.dividends] == [cost] and [c["foreign_tax"] for c in r.credits] == [tax]


def test_a_copy_without_times_is_the_same_trade():
    assert copies._row(sold(-1, 40)) == copies._row(sold(-1, 40, local=None, seq=7))


def test_the_choice_is_shown_only_if_it_changes_something():
    """A gain of 30 euro before the 10% for costs, or 60: the tax is 2.70 more."""
    name = "The day in Bulgaria at the time in the statement"
    card = lambda r: screen._choices(type("Case", (), dict(rules=load_rules(2026))), r)
    r = draft(trades=[sold(1, -40), sold(-1, 100, seq=1)])
    assert [(p["other"], p["tax_change"]) for p in r.open_points if p["name"] == "rate_date"] == [("bulgaria", D("2.70"))]
    assert name in card(r) and "The settlement date" not in card(r)
    r = draft(trades=[sold(1, -40, local=None, settled=NEXT), sold(-1, 100, local=None, settled=NEXT, seq=1)])
    assert [p["other"] for p in r.open_points if p["name"] == "rate_date"] == ["settled"]
    assert "The settlement date" in card(r) and name not in card(r)


LAST, FIRST = date(2026, 12, 31), date(2027, 1, 1)
PAID = [("dividends", Dividend("TST", "US0000TEST01", "Test", LAST, D(10), D(0), "USD", "s", local=FIRST), "Paid on 2026-12-31 by the time in the statement: 10 USD, a dividend from TST."),
        ("income", Income("Trading 212", "603", D(6), "EUR", "s", LAST, local=FIRST), "Paid on 2026-12-31 by the time in the statement: 6 EUR of interest from Trading 212."),
        ("trades", sold(1, -40, LAST, FIRST), "Bought on 2026-12-31 by the time in the statement: 1 TST."),
        ("trades", sold(-1, 40, LAST, FIRST, role="open"), "Sold on 2026-12-31 by the time in the statement: 1 TST.")]


@pytest.mark.parametrize("kind, row, says", PAID)
@pytest.mark.parametrize("choice", ["trade", "settled", "bulgaria"])
def test_the_last_evening_of_the_year_is_a_question(kind, row, says, choice):
    """It counts in the printed year, and so with the rate of that day too."""
    r = draft(choice, **{kind: [row]})
    assert [x for x in asked(r, "year end") if "Bulgaria" in x] == [
        f"{says} In Bulgaria it was already 2027-01-01. Decide in which year it belongs. The law doesn't say which of the two days counts. The draft counts it in 2026."]
    assert [(s.day, s.proceeds) for s in r.sales] in ([], [(LAST, 20)]) and [d["gross"] for d in r.dividends] in ([], [5])
    assert not [x for x in asked(draft(choice, **{kind: [replace(row, local=None)]}), "year end") if "Bulgaria" in x]


def test_a_sale_has_one_question_about_its_year():
    """What is settled in January has such a question already."""
    january = date(2027, 1, 4)
    assert ["was sold on" in x for x in asked(draft(trades=[sold(-1, 40, LAST, FIRST, settled=january)]), "year end")] == [True]
    assert ["was bought back" in x for x in asked(draft(trades=[sold(-1, 40, role="open"), sold(1, -30, LAST, FIRST, settled=january, role="close")]), "year end")] == [True]
    assert ["Bought on" in x for x in asked(draft(trades=[sold(1, -40, LAST, FIRST, settled=january)]), "year end")] == [True]


def test_a_sale_of_last_year_that_was_already_this_year_in_bulgaria():
    """The return for 2026 reminds you of it. A purchase changes nothing here, and a sale of an older year neither."""
    early = replace(sold(-1, 40, date(2025, 12, 31), date(2026, 1, 1)), kind="stock", currency="EUR")
    bought = replace(early, quantity=D(5), amount=D(-100), traded=date(2024, 5, 7), settled=date(2024, 5, 7), local=None)
    older = replace(early, traded=date(2024, 12, 31), settled=date(2024, 12, 31), local=date(2025, 1, 1))
    r = draft(earlier=[bought, older, early, replace(early, quantity=D(1), amount=D(-9), seq=1)])
    text, = asked(r, "year end")
    assert text.startswith("Sold on 2025-12-31 by the time in the statement: 1 TST. In Bulgaria it was already 2026-01-01.") and text.endswith("The draft leaves it to the return for 2025.")


def test_interest_in_euro_is_apart_only_on_the_last_evening():
    """It needs no exchange rate, so the year is all that the day decides."""
    row = "Interest on cash,{},,,,,,,,,,{},EUR,,,,\n"
    r = cli.READERS["trading212"](HEAD + "".join(row.format(*x) for x in (("2026-06-30 22:10:00", "0.40"), ("2026-12-31 21:10:00", "0.20"), ("2026-12-31 22:10:00", "0.10"))), 2026, "s")
    assert [(i.amount, i.on, i.local) for i in r.income] == [(D("0.60"), None, None), (D("0.10"), LAST, FIRST)]


def test_last_years_list_can_have_the_day_in_bulgaria():
    """Your list has the purchase on the 3rd, the statement on the evening of the 2nd. It is one purchase."""
    day = date(2025, 3, 3)
    old = Records(trades=[trade(10, -100, date(2025, 3, 2), local=day)], covered=[("Broker", 2025)])
    r = with_list(Records(trades=[trade(-4, 90, date(2026, 5, 6))]), [old], [bought(10, 100, day)])
    assert r.totals["cost"] == 40 and [x["quantity"] for x in r.purchases_left] == [6]
