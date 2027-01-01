"""Invented data only."""
import re
from datetime import date
from decimal import Decimal as D

import openpyxl
import pytest

import pdfs
import samples
from bgtax import cli, history, report, screen, words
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
    r.lots.append(Lot("AMUNDI PLAN A", date(2023, 6, 20), D(2), D(20), "EUR", "typed"))
    amundi.finish(r, 2026)
    assert [x.cost for x in r.lots[:2]] == [D("1100.50"), D("100.00")] and r.lots[0].acquired == date(2022, 6, 15)
    out = Engine(load_rules(2026), Rates()).run(r)
    assert [(h["country"], h["fund"], h["quantity"]) for h in out.holdings] == [("Франция", True, D("22.2468")), ("Франция", True, 2)]
    assert [q.topic for q in out.questions] == ["amundi"]


@pytest.mark.parametrize("text", [page(total="1 200,51"), page(day="01/15/2022"), page() + "REDEMPTION", page() + "Reference number of this transaction",
                                  "something else"])
def test_unclear_reports_are_refused(text):
    with pytest.raises(UnreadableStatement):
        amundi.transactions(text, 2026, "a.pdf")


def test_same_transaction_twice_is_refused():
    r = amundi.transactions(page(), 2026, "a.pdf").add(amundi.transactions(page(), 2026, "b.pdf"))
    with pytest.raises(UnreadableStatement):
        amundi.finish(r, 2026)


def test_later_year_is_refused():
    with pytest.raises(UnreadableStatement):
        amundi.transactions(page(), 2021, "a.pdf")


@pytest.mark.parametrize("text, value", [("1 234,56", "1234.56"), ("1,234.56", "1234.56"), ("765.43", "765.43"), ("300,00", "300.00"), ("12", "12")])
def test_numbers(text, value):
    assert amundi._number(text) == D(value)


PICTURE = samples.text("amundi/02-picture")


def test_page_read_from_a_picture():
    r = amundi.transactions(page() + PICTURE, 2026, "a.pdf")
    assert [(x.cost, x.quantity) for x in r.lots[2:]] == [(1200, 96), (100, 8)] and r.lots[3].source == "a.pdf, O-555"


@pytest.mark.parametrize("wrong", [("96.0000", "98.0000"), ("+ 1,200.00", "+ 1,200.80"), ("+ 8.0000", "+ 80000")])
def test_misread_picture_is_refused(wrong):
    with pytest.raises(UnreadableStatement):
        amundi.transactions(PICTURE.replace(*wrong), 2026, "a.pdf")


HEAD = "symbol,acquired,quantity,cost,currency,source\n"
UNITS = "AMUNDI,2021-06-15,10,500,EUR,one\nAMUNDI,2022-06-14,12,720,EUR,two\n"


def paid(day="2026-06-10", units="10", amount="650", currency="EUR", payslip="false"):
    return f'[[payouts]]\ndate = {day}\nunits = "{units}"\namount = "{amount}"\ncurrency = "{currency}"\n' + (f"payslip = {payslip}\n" if payslip else "")


def case(folder, payouts="", units=UNITS, year=2026, more=""):
    folder.mkdir(exist_ok=True)
    (folder / "p.csv").write_text(HEAD + units)
    (folder / "profile.toml").write_text(f'year = {year}\nemployment = {{}}\nreliefs = {{amount = 0}}\n' + ('opening_purchases = "p.csv"\n' if units else "") + more + "\n" + payouts)
    return cli.load(folder, folder / "profile.toml")


def choose(c, **choices):
    """As on the review screen: the files are put together again with the new choice."""
    c.review["choices"].update(choices)
    c.join()
    return c


def asked(result, *topics):
    return [q.text for q in result.questions if q.topic in topics]


def test_units_that_were_paid_out_leave_the_list(tmp_path):
    """22 units for 1220. 10 are paid out for 650. By the average price they cost 1220 / 22 x 10 = 554.55, or 500 if they are the ones of 2021. The 12 of 2022 are left."""
    c = case(tmp_path, paid())
    r = c.draft()
    (sale,), says = r.sales, asked(r, "amundi")
    assert (sale.status, sale.proceeds, round(sale.cost, 2), sale.quantity) == ("taxable", 650, D("554.55"), 10) and "fund_payout" in sale.decisions
    assert r.totals["gains"] == D("95.45") and [(h["acquired"], h["quantity"], h["cost"]) for h in r.holdings] == [(date(2022, 6, 14), 12, 720)]
    assert says == ["The subscriptions add up to 22 Amundi units: 10 of 2021-06-15 and 12 of 2022-06-14. Paid out: 10 of 2026-06-10. That leaves 12. "
                    "What you typed in as AMUNDI doesn't say from which plan it is, so the draft takes all of it as one plan and the oldest units as paid out first. Write the name of the plan after AMUNDI. "
                    "Confirm on the Amundi site that this is what you owned on 31 December, or add the yearly account statement once it's there. "
                    "If more units were paid out, enter each payout under payouts in profile.toml: the day, the units, the amount and if it was taxed with your salary. The draft takes them as units of a French fund."]
    assert {q.topic for q in r.questions} == {"amundi"} and not r.if_exempt
    choose(c, lots="fifo")
    r = c.draft()
    assert r.sales[0].cost == 500 and [(h["acquired"], h["quantity"], h["cost"]) for h in r.holdings] == [(date(2022, 6, 14), 12, 720)]


def test_units_subscribed_after_the_year(tmp_path):
    """12 of the 22 units were typed in with a day of 2027. The return of 2026 lists the other 10, and all of its figures and texts say so."""
    c = case(tmp_path, units="AMUNDI,2021-06-15,10,500,EUR,one\nAMUNDI,2027-01-08,12,720,EUR,two\n")
    r = c.draft()
    assert [(h["acquired"], h["quantity"], h["cost"]) for h in r.holdings] == [(date(2021, 6, 15), 10, 500)] and {q.topic for q in r.questions} == {"amundi", "typed day"}
    assert "add up to 10 Amundi units: 10 of 2021-06-15." in asked(r, "amundi")[0] and asked(r, "typed day")[0].startswith("12 AMUNDI of 2027-01-08 in two were bought after 2026")
    r = case(tmp_path, units="AMUNDI,2027-01-08,12,720,EUR,two\n").draft()
    assert not r.holdings and {q.topic for q in r.questions} == {"typed day"}


def test_a_payout_that_was_taxed_with_the_salary(tmp_path):
    """10 of the 22 units leave the list, as in the test above, but no sale is counted. The amount doesn't matter, so it can be left out."""
    sold = case(tmp_path / "a", paid()).draft()
    for payout in (paid(payslip="true"), "[[payouts]]\ndate = 2026-06-10\nunits = 10\npayslip = true\n"):
        c = case(tmp_path / "b", payout)
        r = c.draft()
        assert not r.sales and r.totals["gains"] == r.totals["tax"] == 0 and not r.if_exempt and {q.topic for q in r.questions} == {"amundi"}
        assert r.holdings == sold.holdings and r.purchases_left == sold.purchases_left and "Paid out: 10 of 2026-06-10. That leaves 12." in asked(r, "amundi")[0]
        assert [(n.topic, n.text) for n in r.notes] == [("payslip_payout", "10 AMUNDI paid out on 2026-06-10: taxed with your salary")]
    folder, _ = c.write(tmp_path / "out")
    page = (folder / "Чернова 2026.html").read_text("utf-8")
    assert "Left out of the draft" in page and "10 AMUNDI paid out on 2026-06-10" in page and "за сметка на работодателя" in page
    assert len(c.records.notes) == 0          # a second look at the draft doesn't say it twice


def test_the_app_asks_if_a_payout_was_taxed_with_the_salary(tmp_path):
    """As long as it isn't known, the sale counts: 650 less 554.55 is 95.45, less 10% is 85.91, and 10% of that is 8.59. If the employer taxed it, nothing is due."""
    r = case(tmp_path, paid(payslip="")).draft()
    (says,) = asked(r, "payslip")
    assert says.startswith("10 AMUNDI were paid out on 2026-06-10. Did your employer tax the gain with your salary?") and "payslip = true or false" in says
    assert [s.status for s in r.sales] == ["doubtful"] and "fund_payout" in r.sales[0].decisions and not asked(r, "market")
    assert r.totals["gains"] == D("95.45") and r.totals["tax"] == D("8.59") and r.if_exempt["gains"] == r.if_exempt["tax"] == 0
    r = case(tmp_path, paid("2025-06-10", payslip="")).draft()           # an earlier year's payout isn't taxed in this return
    assert not r.sales and not asked(r, "payslip") and sum(h["quantity"] for h in r.holdings) == 12


def test_two_payouts_and_only_one_was_taxed_with_the_salary(tmp_path):
    """22 units for 1220. Each payout takes its part of that: 5 units cost 277.27. The one that wasn't taxed brings 330 - 277.27 = 52.73."""
    for first, second in (("true", "false"), ("false", "true")):
        r = case(tmp_path, paid(units="5", amount="330", payslip=first) + paid(units="5", amount="330", payslip=second)).draft()
        assert [(s.quantity, s.proceeds, round(s.cost, 2)) for s in r.sales] == [(5, 330, D("277.27"))] and r.totals["gains"] == D("52.73")
        assert len(r.notes) == 1 and sum(h["quantity"] for h in r.holdings) == 12


def test_more_units_were_taxed_with_the_salary_than_are_on_file(tmp_path):
    """25 of 22 units: the tax is right all the same, but the list of what is left can't be."""
    r = case(tmp_path, paid(units="25", payslip="true")).draft()
    assert asked(r, "missing purchase") == ["3 of the 25 AMUNDI paid out on 2026-06-10 have no purchase on file. The tax stays the same, but the list of what you own can be wrong. Add the purchase, or correct the units."]
    assert not r.sales and not r.no_purchase and not r.holdings and r.totals["tax"] == 0
    r = case(tmp_path, paid(units="20", payslip="true") + paid("2026-06-14", "5")).draft()          # 2 are left for the second payout, and it was a sale
    (says,) = asked(r, "missing purchase")
    assert says.startswith("3 of the 5 AMUNDI sold have no purchase on file.")


GAIN = "The gain belongs in the return of the year in which they were paid out."


def test_the_next_year_starts_with_what_a_payout_left(tmp_path):
    """The payout of 2025 can still be in the profile. It is in the list that the app saved, so it doesn't count again: 12 units for 665.45 are left, and are paid out in 2026."""
    folder, _ = case(tmp_path / "a", paid("2025-06-10"), year=2025).write(tmp_path / "out")
    book = openpyxl.load_workbook(folder / "Капиталови Продажби 2025.xlsx").active
    assert "Amundi, employee share plan" in [x.value for x in book["B"]]
    for units in ("", UNITS):
        c = case(tmp_path / "b", paid("2025-06-10") + paid(units="12", amount="900"), units, more='earlier = ["../out/2026"]')
        r = c.draft()
        assert [(s.proceeds, round(s.cost, 2)) for s in r.sales] == [(900, D("665.45"))] and not r.holdings and not asked(r, "missing purchase", "holding")
        assert "That leaves none." in asked(r, "amundi")[0] and "French fund" not in asked(r, "amundi")[0]
        # With the subscriptions on file it's clear that the list counted the payout: 22 - 10 = 12, and they can deduct less than was paid for them. Without them only you can know.
        about = [q for q in asked(r, "earlier years") if "paid out on 2025-06-10 again" in q]
        assert [q.endswith(f"or this one lists too many units. {GAIN} If it was made with it, you can delete that payout here.") for q in about] == [True] * (not units)
    assert not asked(case(tmp_path / "b", paid(units="12", amount="900"), "", more='earlier = ["../out/2026"]').draft(), "earlier years")          # deleted


def after_a_list(folder, units, before, lots, payouts, now, left="oldest", n=0):
    """What the draft of 2026 asks about the payout of 10 units in 2025, or of 4, if the list was made with these `units` and the payouts `before`. All purchases are typed in now."""
    c = case(folder / f"a{n}", before, units, 2025)
    choose(c, lots=lots, shares_left=left)
    c.write(folder / f"out{n}")
    c = case(folder / f"b{n}", payouts, more=f'earlier = ["../out{n}/2026"]')
    choose(c, lots=now)
    return [q for q in asked(c.draft(), "earlier years") if "paid out on 2025-06-10 again" in q]


@pytest.mark.parametrize("now", ["average", "fifo"])
@pytest.mark.parametrize("units, lots, left", [("4", "average", "oldest"), ("4", "average", "spread"), ("4", "fifo", "oldest"), ("10", "average", "oldest"), ("10", "average", "spread")])
def test_a_payout_that_the_saved_list_shows_is_not_asked_about(tmp_path, units, lots, left, now):
    """4 of the 10 units of 2021: the list has 6 of them, or less of every purchase. All 10 of them: the list is what the same choice gives again. With another choice now it isn't, and it can have been made without those units and their payout."""
    payout = paid("2025-06-10", units, "650")
    assert len(after_a_list(tmp_path, UNITS, payout, lots, payout, now, left)) == ((units, left, now) == ("10", "oldest", "fifo"))


@pytest.mark.parametrize("now, asks", [("average", True), ("fifo", False)])
def test_a_list_that_can_have_been_made_without_the_payout(tmp_path, now, asks):
    """A list with the payout of all 10 units of 2021 and one without them and without the payout both have 12 units of 2022. So the draft asks.
    Not with the oldest first now: then the list is exactly what the purchases and the payout on file leave, as if an older statement showed it."""
    whole, only = paid("2025-06-10"), "AMUNDI,2022-06-14,12,720,EUR,two\n"
    for n, (units, before, lots) in enumerate(((UNITS, whole, "fifo"), (only, "", "fifo"), (only, "", "average"))):
        says = after_a_list(tmp_path, units, before, lots, whole, now, n=n)
        assert [q.endswith("If it was made with it, you can leave out that payout here, together with the older reports and purchases of these units.") for q in says] == [True] * asks


def test_a_list_that_shows_only_one_of_two_payouts(tmp_path):
    """The return of 2025 had the 4 units paid out in 2024, but not the 5 units of 2023 and their payout in 2025. 27 - 9 are the 18 units of its list, but only 4 of the 9 are missing in its lines."""
    first, second, three = paid("2024-06-10", "4", "260"), paid("2025-06-10", "5", "330"), "AMUNDI,2023-06-13,5,300,EUR,three\n"
    again = lambda r: [q.split("paid out on ")[1].split(" again")[0] for q in asked(r, "earlier years") if "paid out on" in q]
    for n, (before, units, asks) in enumerate(((first, UNITS, ["2024-06-10, 2025-06-10"]), (first + second, UNITS + three, []))):
        c = case(tmp_path / f"a{n}", before, units, 2025)
        choose(c, lots="average", shares_left="spread")
        c.write(tmp_path / f"out{n}")
        for now in ("average", "fifo"):
            c = case(tmp_path / f"b{n}", first + second, UNITS + three, more=f'earlier = ["../out{n}/2026"]')
            choose(c, lots=now)
            assert again(c.draft()) == asks


@pytest.mark.parametrize("on_one_day, left, asks", [((6, 4), 6, True), ((6, 4), 4, True), ((3, 3, 4), 7, True), ((3, 3, 4), 4, True), ((10,), 6, False), ((6, 4), 5, False)])
def test_what_the_lines_of_a_list_show(on_one_day, left, asks):
    """Units bought on one day, and those that the list has of them. If one of the purchases is all that is missing, the return can have left it out."""
    lots = lambda *units: [Lot("AMUNDI", date(2021, 6, 15), D(q), D(q) * 50, "EUR", "one") for q in units]
    assert history._gone(lots(left), lots(*on_one_day)) == (0 if asks else sum(on_one_day) - left)


def test_units_that_a_statement_no_longer_lists_next_to_a_saved_list(tmp_path):
    """Nobody entered that payout, so there is nothing to leave out. The return of 2025 didn't have the 10 units of 2021."""
    one_plan = "AMUNDI PLANA,2021-06-15,10,500,EUR,one\nAMUNDI PLANA,2022-06-14,12,720,EUR,two\n"
    case(tmp_path / "a", "", one_plan.splitlines()[1] + "\n", 2025).write(tmp_path / "out")
    r = with_statements(tmp_path / "b", {2025: {"PLANA": "12"}}, "", one_plan, more='earlier = ["../out/2026"]').draft()
    about, = [q for q in asked(r, "earlier years") if "paid out on" in q]
    assert "2025-12-31 or before again" in about and about.endswith("or this one lists too many units.")


def test_a_list_changed_by_hand_next_to_a_payout(tmp_path):
    """The list was made without the payout of 4, and somebody wrote 2 instead of 12 units. 10 units are missing in that line, but 22 - 4 aren't 12, so nothing shows that the 4 were counted."""
    case(tmp_path / "a", year=2025).write(tmp_path / "out")
    saved = tmp_path / "out/2026/Покупки за 2026.csv"
    text = saved.read_text("utf-8")
    assert text.count(",12,") == 1
    saved.write_text(text.replace(",12,", ",2,"), "utf-8")
    says, = asked(case(tmp_path / "b", paid("2025-06-10", "4", "260"), more='earlier = ["../out/2026"]').draft(), "earlier years")
    assert "units paid out on 2025-06-10 again" in says


def test_a_list_that_lacks_a_payout_and_its_purchase_of_the_same_size(tmp_path):
    """The list has 22 units. 5 more were subscribed and paid out, and the return of 2025 knew nothing of that. 22 + 5 - 5 are 22 again."""
    case(tmp_path / "a", year=2025).write(tmp_path / "out")
    r = case(tmp_path / "b", paid("2025-06-10", "5", "330"), "AMUNDI,2020-06-15,5,200,EUR,zero\n" + UNITS, more='earlier = ["../out/2026"]').draft()
    assert [q for q in asked(r, "earlier years") if "paid out on 2025-06-10 again" in q] and sum(h["quantity"] for h in r.holdings) == 22


def test_a_payout_that_only_a_later_purchase_goes_with(tmp_path):
    """The list of 2025 counted the payout: 10 - 4 = 6, and 5 were bought after it. Only those 5 are on file, so nothing shows if the 4 were counted."""
    case(tmp_path / "a", paid("2025-06-10", "4", "260"), "AMUNDI,2021-06-15,10,500,EUR,one\nAMUNDI,2025-09-15,5,300,EUR,two\n", 2025).write(tmp_path / "out")
    r = case(tmp_path / "b", paid("2025-06-10", "4", "260"), "AMUNDI,2025-09-15,5,300,EUR,two\n", more='earlier = ["../out/2026"]').draft()
    says, = asked(r, "earlier years")
    assert "units paid out on 2025-06-10 again" in says and says.endswith("you can delete that payout here.") and sum(h["quantity"] for h in r.holdings) == 11


def test_a_payout_of_an_earlier_year_lowers_what_is_left(tmp_path):
    """Entered this year, in the profile of its own year, or in both."""
    old, new = paid("2025-06-10"), paid("2026-06-10", "2", "130")
    case(tmp_path / "2025", old, year=2025)
    for folder, payouts, units, more in (("a", old + new, UNITS, ""), ("b", new, "", 'earlier = ["../2025"]\nopening_purchases = "../2025/p.csv"'), ("c", old + new, UNITS, 'earlier = ["../2025"]')):
        r = case(tmp_path / folder, payouts, units, more=more).draft()
        assert [(s.quantity, round(s.cost, 2)) for s in r.sales] == [(2, D("110.91"))] and sum(h["quantity"] for h in r.holdings) == 10     # 1220 / 22 x 2
        # Only in the first folder it is new: the profile of 2025 doesn't have it.
        assert {q.topic for q in r.questions} == {"amundi"} and [q.startswith("The gain from the units paid out on 2025-06-10 isn't in this draft. ") for q in asked(r, "amundi")] == ([True, False] if folder == "a" else [False])


@pytest.mark.parametrize("payslip, says", [("false", "Check that it was there."), ("", "Check that it was there, or that your employer taxed it with your salary."), ("true", None)])
def test_the_gain_of_a_payout_of_an_earlier_year(tmp_path, payslip, says):
    """Entered only now. Some units can be left, or none, or a yearly statement shows them."""
    old, text = paid("2025-06-10", payslip=payslip), "It belongs in the return of the year in which they were paid out. "
    plan = 'plan = "PLAN A 2021"\n'
    for c, left in ((case(tmp_path / "a", old), 12), (case(tmp_path / "b", old, "AMUNDI,2021-06-15,10,500,EUR,one\n"), 0), (with_statements(tmp_path / "c", {2026: {"PLANA2022": "12"}}, old + plan), 12)):
        r = c.draft()
        found = [q[q.index("It belongs"):] for q in asked(r, "amundi") if q.startswith("The gain from the units paid out on 2025-06-10 isn't in this draft. ")]
        assert found == ([text + says] if says else []) and not r.sales and sum(h["quantity"] for h in r.holdings) == left


def test_two_older_payouts_of_which_you_know_only_one(tmp_path):
    r = case(tmp_path, paid("2025-06-10", "1", "60") + paid("2025-06-11", "1", "60", payslip="") + paid("2024-06-11", "1", "60")).draft()
    assert [q for q in asked(r, "amundi") if "gain" in q] == [
        f"The gain from the units paid out on {days} isn't in this draft. It belongs in the return of the year in which they were paid out. Check that it was there{more}."
        for days, more in (("2024-06-11, 2025-06-10", ""), ("2025-06-11", ", or that your employer taxed it with your salary"))]


def test_an_older_payout_of_a_plan_that_the_saved_list_lacks(tmp_path):
    """The return of 2025 knew nothing of the plan of 2021 or its payout, or it had both. The list is the same: 12 units of 2022."""
    old, only = paid("2025-06-10") + 'plan = "PLAN A 2021"\n', PLANS.splitlines()[1] + "\n"
    for n, (units, before) in enumerate(((only, ""), (PLANS, old))):
        case(tmp_path / f"a{n}", before, units, 2025).write(tmp_path / f"out{n}")
        for now, then in (("", "delete that payout here."), (only, "delete that payout here."), (PLANS, "leave out that payout here, together with the older reports and purchases of these units.")):
            r = case(tmp_path / "b", old, now, more=f'earlier = ["../out{n}/2026"]').draft()
            says, = [q for q in asked(r, "amundi") if "gain" in q]
            assert says.endswith(f"Check that it was there. If so, you can {then}") and listed(r) == [("PLAN A 2022", 2022, 12, 720)]
            assert "gone before" not in "".join(asked(r, "amundi"))              # the sum starts from the list
        assert not [q for q in asked(case(tmp_path / "b", "", only, more=f'earlier = ["../out{n}/2026"]').draft(), "amundi") if "gain" in q]


def test_a_plan_that_was_paid_out_in_full_in_an_earlier_year(tmp_path):
    """Its 10 units are not in the sum of 12, and the question says why."""
    says = lambda r: [q for q in asked(r, "amundi") if q.startswith("The subscriptions")][0]
    r = case(tmp_path / "c", paid("2025-06-10") + 'plan = "AMUNDI"\n', PLANS.replace("AMUNDI PLAN A 2021", "AMUNDI")).draft()
    assert "All units that you typed in as AMUNDI were gone before 2026, so they aren't in this sum." in says(r)
    r = case(tmp_path / "d", paid("2025-06-10", "4") + 'plan = "PLAN A 2021"\n', PLANS).draft()              # 6 are left
    assert "gone before" not in says(r) and "add up to 22 Amundi units" in says(r)
    r = case(tmp_path / "e", paid("2025-06-10", "4") + 'plan = "PLAN B"\n', PLANS).draft()                   # no purchase of it is on file
    assert "gone before" not in says(r)
    r = case(tmp_path / "a", paid("2025-06-10", payslip="true") + 'plan = "PLAN A 2021"\n', PLANS).draft()
    says, = asked(r, "amundi")
    assert says.startswith("The subscriptions add up to 12 Amundi units: 12 of 2022-06-14. All units of AMUNDI PLAN A 2021 were gone before 2026, so they aren't in this sum. Confirm")
    r = with_statements(tmp_path / "b", {2025: {"PLANA2022": "12"}}).draft()          # nobody entered a payout, but the statement of 2025 no longer lists them
    assert "All units of AMUNDI PLAN A 2021 were gone before 2026" in asked(r, "amundi")[0] and listed(r) == [("PLAN A 2022", 2022, 12, 720)]


def test_a_payout_that_the_saved_list_does_not_know(tmp_path):
    """The return of 2025 was made without the payout, so its list still has all 22 units."""
    folder, _ = case(tmp_path / "a", year=2025).write(tmp_path / "out")
    for units in ("", UNITS):
        r = case(tmp_path / "b", paid("2025-06-10"), units, more='earlier = ["../out/2026"]').draft()
        assert sum(h["quantity"] for h in r.holdings) == 22 and [q.endswith(f"or this one lists too many units. {GAIN}") for q in asked(r, "earlier years")] == [bool(units)]          # by the purchases on file it's wrong
    r = case(tmp_path / "b", paid("2025-06-10") + paid(units="1"), "", more='earlier = ["../out/2026"]').draft()
    assert asked(r, "earlier years") == ["Покупки за 2026.csv says what was left when 2026 began, so the draft doesn't take off the units paid out on 2025-06-10 again. If the return it comes from was "
                                        "made without that payout, make that return again with it, or this one lists too many units. " + GAIN + " If it was made with it, you can delete that payout here."]


def test_a_payout_after_the_saved_list(tmp_path):
    """The list says what was owned when 2025 began. The payout of 2024 is not in it, and the one of 2025 comes off: 22 - 2."""
    case(tmp_path / "a", year=2024).write(tmp_path / "out")
    r = case(tmp_path / "b", paid("2024-06-10", "1", "60") + paid("2025-06-10", "2", "130"), "", more='earlier = ["../out/2025"]').draft()
    assert sum(h["quantity"] for h in r.holdings) == 20 and [q for q in asked(r, "earlier years") if "paid out on 2024-06-10 again" in q]


def test_a_payout_next_to_the_reports(tmp_path):
    """The report shows 11.1234 units for 1200.50. 4 were paid out in 2025. The list of that return can have been made with or without that."""
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(samples.text("amundi/01-text")))
    report = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n'
    for n, (old, left, says) in enumerate(((paid("2025-06-10", "4", "480"), D("7.1234"), []), ("", D("11.1234"), ["has 11.1234 AMUNDI PLAN A, but the older documents leave 7.1234"]))):
        case(tmp_path / "in", old + report, "", 2025).write(tmp_path / f"out{n}")
        r = case(tmp_path / "in", paid("2025-06-10", "4", "480") + report, "", more=f'earlier = ["../out{n}/2026"]').draft()
        assert sum(h["quantity"] for h in r.holdings) == left and [any(x in q for x in says) for q in asked(r, "earlier years")] == [True] * len(says)


@pytest.mark.parametrize("payslip, gain", [("false", f" {GAIN}"), ("", f" {GAIN[:-1]}, unless your employer taxed it with your salary."), ("true", "")])
def test_an_older_payout_can_be_why_the_list_has_more_than_the_reports(tmp_path, payslip, gain):
    """The list was made without the payout of 4 in 2025. Nothing else is missing, so the draft names the payout, and says it once."""
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(samples.text("amundi/01-text")))
    report = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n'
    case(tmp_path / "in", report, "", 2025).write(tmp_path / "out")
    r = case(tmp_path / "in", paid("2025-06-10", "4", "480", payslip=payslip) + report, "", more='earlier = ["../out/2026"]').draft()
    assert asked(r, "earlier years") == ["Покупки за 2026.csv has 11.1234 AMUNDI PLAN A, but the older documents leave 7.1234. The draft uses Покупки за 2026.csv. If the return it comes from was made without "
                                        f"the units paid out on 2025-06-10, make that return again with them, or this one lists too many units.{gain} If that isn't it, check if a purchase, a sale or an older statement is missing."]
    assert "gain" not in "".join(asked(r, "amundi")) and words.bulgarian(asked(r, "earlier years")[0])
    r = case(tmp_path / "in", report, "", more='earlier = ["../out/2026"]').draft()
    assert not asked(r, "earlier years")


@pytest.mark.parametrize("units", ["10", "11.1234"])
def test_a_payout_of_most_or_all_units_is_named_once(tmp_path, units):
    """10.1234 for 1100.50 and 1 for 100 on the same day. After the payout of 10 the rest was dearer or cheaper on average than in the list, which is no second question."""
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(samples.text("amundi/01-text")))
    report = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n'
    case(tmp_path / "in", report, "", 2025).write(tmp_path / "out")
    r = case(tmp_path / "in", paid("2025-06-10", units, "1480") + report, "", more='earlier = ["../out/2026"]').draft()
    about, = asked(r, "earlier years")
    assert f"has 11.1234 AMUNDI PLAN A, but the older documents leave {(D('11.1234') - D(units)).normalize():f}." in about and "paid out on 2025-06-10" in about and GAIN in about


@pytest.mark.parametrize("other", ["true", ""])
def test_two_older_payouts_of_which_the_employer_may_have_taxed_one(tmp_path, other):
    """Each is named. The gain of one belongs in a return, that of the other may not."""
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(samples.text("amundi/01-text")))
    report = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n'
    case(tmp_path / "in", report, "", 2025).write(tmp_path / "out")
    r = case(tmp_path / "in", paid("2025-06-10", "4", "480") + paid("2025-09-10", "1", "130", payslip=other) + report, "", more='earlier = ["../out/2026"]').draft()
    about, = asked(r, "earlier years")
    assert f"paid out on 2025-06-10, 2025-09-10, make that return again with them, or this one lists too many units. {GAIN[:-1]}, unless your employer taxed it with your salary. If that" in about
    assert words.bulgarian(about)


def test_an_older_payout_is_not_why_the_list_has_less_than_the_reports(tmp_path):
    """11.1234 - 4 = 7.1234 by the files. Somebody left only 5 in the list, and no payout makes a list shorter than that."""
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(samples.text("amundi/01-text")))
    report = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n'
    case(tmp_path / "in", report, "", 2025).write(tmp_path / "out")
    saved = tmp_path / "out/2026/Покупки за 2026.csv"
    text = saved.read_text("utf-8")
    assert text.count(",10.1234,") == 1
    saved.write_text(text.replace(",10.1234,", ",4,"), "utf-8")
    r = case(tmp_path / "in", paid("2025-06-10", "4", "480") + report, "", more='earlier = ["../out/2026"]').draft()
    about = [q for q in asked(r, "earlier years") if "leave 7.1234" in q]
    assert len(about) == 1 and "has 5 AMUNDI PLAN A" in about[0] and "Check if a purchase, a sale or an older statement is missing." in about[0] and "paid out" not in about[0]


def test_the_question_after_a_saved_list(tmp_path):
    """10 of 22 units were paid out in 2025. A list saved with a part of every purchase has 5.4545 of 2021, which isn't what the site shows."""
    for how, left in (("spread", "5.4545 of 2021-06-15 and 6.5455 of 2022-06-14"), ("oldest", "12 of 2022-06-14")):
        c = case(tmp_path / how, paid("2025-06-10"), year=2025)
        choose(c, shares_left=how)
        c.write(tmp_path / how / "out")
        says, = asked(case(tmp_path / f"after {how}", units="", more=f'earlier = ["../{how}/out/2026"]').draft(), "amundi")
        assert says.startswith(f"The list of what you owned on 2025-12-31 and the subscriptions after it add up to 12 Amundi units: {left}. "
                               "Payouts before that can be spread over all subscriptions, so compare only the total. Confirm on the Amundi site")


def test_a_payout_that_two_profiles_show_differently(tmp_path):
    """12 of the 22 units were paid out in 2025. If both amounts count, nothing is left, and the question is all that shows it."""
    twice = lambda r: asked(r, "entered twice")
    case(tmp_path / "2025", paid("2025-06-10") + paid("2025-06-10", "1", "65"), year=2025)
    r = case(tmp_path / "2026", paid("2025-06-10", "12", "780"), more='earlier = ["../2025"]').draft()
    assert not r.holdings and twice(r) == ["The payouts of 2025 are not the same in all profiles. Payouts that you entered: 12 units for 780 EUR on 2025-06-10. Payouts in ../2025/profile.toml: 1 units for 65 EUR on 2025-06-10, "
                                           "10 units for 650 EUR on 2025-06-10. The draft counts every one that differs. If two of them are the same payout, correct the wrong one."]
    for same in (paid("2025-06-10"), paid("2025-06-10", "1.0", "65.00"), paid("2025-06-10") + paid("2025-06-10", "1", "65") * 2, paid("2024-06-11", "1", "60")):         # one shows more than the other, or another year
        assert not twice(case(tmp_path / "2026", same, more='earlier = ["../2025"]').draft())
    assert twice(case(tmp_path / "2026", paid("2025-06-14"), more='earlier = ["../2025"]').draft())            # ordered on one day and paid on another
    case(tmp_path / "a", year=2025).write(tmp_path / "out")
    r = case(tmp_path / "2026", paid("2025-06-10", "12", "780"), more='earlier = ["../out/2026", "../2025"]').draft()       # before the list, so neither counts
    assert sum(h["quantity"] for h in r.holdings) == 22 and not twice(r) and sum("the units paid out on 2025-06-10 again" in q for q in asked(r, "earlier years")) == 1
    case(tmp_path / "b", year=2025, units="TST,2021-06-15,10,500,EUR,one\n").write(tmp_path / "other")
    assert twice(case(tmp_path / "2026", paid("2025-06-10", "12", "780"), more='earlier = ["../other/2026", "../2025"]').draft())        # the list has no units of the plan


def test_a_payout_whose_amount_only_one_profile_has(tmp_path):
    """Taxed with the salary, so the amount can be left out. 12 of the 22 units are left all the same, whichever profile has the amount."""
    without = "[[payouts]]\ndate = 2025-06-10\nunits = 10\npayslip = true\n"
    for older, own in ((without, paid("2025-06-10", payslip="true")), (paid("2025-06-10", payslip="true"), without), (without, without), (without, paid("2025-06-10", payslip=""))):
        case(tmp_path / "2025", older, year=2025)
        r = case(tmp_path / "2026", own, more='earlier = ["../2025"]').draft()
        assert sum(h["quantity"] for h in r.holdings) == 12 and not asked(r, "entered twice")
    r = case(tmp_path / "2026", paid("2025-06-10", "2", "130"), more='earlier = ["../2025"]').draft()          # another number of units is another payout
    assert "2 units for 130 EUR on 2025-06-10. Payouts in ../2025/profile.toml: 10 units on 2025-06-10." in asked(r, "entered twice")[0]


def test_payouts_in_three_profiles(tmp_path):
    """The same folder can be read twice, and two folders can have the same name. In each case 22 units, less what was paid out."""
    asks = lambda r: (sum(h["quantity"] for h in r.holdings), [q.count("units for") for q in asked(r, "entered twice")])
    (tmp_path / "old").mkdir()
    a, b = paid("2024-06-10", "5", "300"), paid("2024-06-10", "1", "60")
    for own, first, second, owned, found in ((a + b, a, "", 16, []), (a + b, a, b, 16, []), (b, a, "", 16, [2]), ("", a, b, 16, [2]), (paid("2024-06-10", "5", "302"), a, a, 12, [2]), ("", a, a, 17, [])):
        case(tmp_path / "2024", first, year=2024)
        case(tmp_path / "old/2024", second, year=2024)
        for folder, more in (("2025", '["../2024"]'), ("old/2025", '["../2024"]')):
            case(tmp_path / folder, year=2025, more=f"earlier = {more}")
        r = case(tmp_path / "2026", own, more='earlier = ["../2024", "../2025", "../old/2025"]').draft()
        assert asks(r) == (owned, found), (own, first, second)


def test_one_payout_written_as_a_table(tmp_path):
    assert case(tmp_path, paid().replace("[[payouts]]", "[payouts]")).draft().totals["gains"] == D("95.45")


def test_everything_paid_out(tmp_path):
    """Also what was subscribed on the same day. No document says if that came first, so the app asks."""
    c = case(tmp_path, paid(units="25", amount="1500"), UNITS + "AMUNDI,2026-06-10,3,180,EUR,three\n")
    folder, r = c.write(tmp_path / "out")
    assert r.sales[0].cost == 1400 and not c.records.holdings and not r.purchases_left and {q.topic for q in r.questions} == {"amundi", "same day"}
    assert "Amundi, employee share plan" in [x.value for x in openpyxl.load_workbook(folder / "Капиталови Продажби 2026.xlsx").active["B"]]


def test_a_payout_in_the_folder_of_an_earlier_year_belongs_to_that_year(tmp_path):
    case(tmp_path / "2025", paid("2025-06-10"), year=2025)
    (tmp_path / "2025/profile.toml").write_text("year = 2025\n" + paid())
    with pytest.raises(ValueError, match="Payouts in ../2025/profile.toml: 2026-06-10 is after 2025"):
        case(tmp_path / "2026", more='earlier = ["../2025"]')


def test_a_folder_of_the_same_year_is_refused(tmp_path):
    case(tmp_path / "a", paid())
    with pytest.raises(ValueError, match="../a is listed as an earlier year, but its year 2026 is not before 2026"):
        case(tmp_path / "b", more='earlier = ["../a"]')


def test_more_units_paid_out_than_subscribed(tmp_path):
    """10 are on file, and 14 are paid out. In an earlier year, 5 that were subscribed later are left."""
    r = case(tmp_path, paid(units="14", amount="910"), UNITS.splitlines()[0]).draft()
    assert r.sales[0].cost == 500 and not r.holdings and asked(r, "missing purchase") == ["4 of the 14 AMUNDI sold have no purchase on file. Their cost counts as zero until you add it. Add the reports of the older subscriptions."]
    r = case(tmp_path, paid("2024-06-10", "14"), UNITS.splitlines()[0] + "\nAMUNDI,2025-05-11,5,300,EUR,two").draft()
    assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(5, 300)]
    assert asked(r, "missing purchase") == ["4 AMUNDI, sold by 2024-06-10, have no purchase on file. If you still owned older AMUNDI after that, the units and their purchase price in the draft are wrong. Add the reports of the older subscriptions."]
    r = case(tmp_path, paid("2024-06-10", "14"), UNITS.splitlines()[0]).draft()          # nothing on file is left, but the missing ones can be
    assert not r.holdings and [q[:49] for q in asked(r, "missing purchase")] == ["4 AMUNDI, sold by 2024-06-10, have no purchase on"]
    r = case(tmp_path, paid(units="14") + paid("2026-02-10", "1", "60"), "AMUNDI,2026-06-12,5,300,EUR,two").draft()
    assert r.totals["gains"] == 710 and [(h["quantity"], h["cost"]) for h in r.holdings] == [(5, 300)] and asked(r, "missing purchase")[0].startswith("15 of the 15")       # subscribed after both payouts


@pytest.mark.parametrize("payout, says", [(paid("2027-01-04"), "2027-01-04 is after 2026"), (paid(units="0"), "more than zero"), (paid(amount="-5"), "more than zero"), (paid(units="NaN"), "more than zero"),
                                          (paid(amount="1 000"), "needs a date"), ('[[payouts]]\ndate = 2026-06-10\nunits = 1\namount = 5\n', "a currency"), (paid('"June"'), "needs a date"),
                                          ('payouts = "10 units"\n', "needs a date"), (paid(currency="eur"), "2026-06-10 must be a code such as EUR"), (paid(currency=""), "such as EUR"),
                                          (paid() + "tax = 10\n", "doesn't know tax in a payout. It knows date, units, amount, currency, plan, payslip")])
def test_a_payout_that_is_not_clear_is_refused(tmp_path, payout, says):
    with pytest.raises(ValueError, match=says):
        case(tmp_path, payout)


PLANS = "AMUNDI PLAN A 2021,2021-06-15,10,500,EUR,one\nAMUNDI PLAN A 2022,2022-06-14,12,720,EUR,two\n"
OWNED = {"PLANA2021": "10", "PLANA2022": "12"}


def yearly(units, year=2026, price="65,00", change=lambda text: text):
    """The yearly account statement with these units, each at the same price."""
    rows = [(plan, f"{D(n):.4f}".replace(".", ","), f"{D(n) * D(price.replace(',', '.')):.2f}€".replace(".", ",")) for plan, n in units.items()]
    total = f"total {sum(D(r[2][:-1].replace(',', '.')) for r in rows)}€".replace(".", ",")
    return change("\n".join([f"Detailed account situation as of 31/12/{year}", "Investmentinstrument Quantity Price total", *(f"{p} {n} {price}€ {a}" for p, n, a in rows), total, "Reminderoftotalat",
                             "Investmentinstrument Availabilitydate Quantity Price Amount", *(f"{p} 15/06/2030 {n} {price}€ {a}" for p, n, a in rows), total, ""]))


def with_statements(folder, statements, payouts="", units=PLANS, year=2026, more=""):
    """The case with the yearly statements {year: units}. One of an earlier year is an earlier document."""
    folder.mkdir(exist_ok=True)
    text = payouts
    for y, owned in statements.items():
        pdfs.pdf(folder / f"{y}.pdf", pdfs.lines(yearly(owned, y)))
        text += f'[[{"documents" if y == year else "earlier_documents"}]]\ntype = "amundi"\nfile = "{y}.pdf"\n' + f"year = {y}\n" * (y != year)
    return case(folder, text, units, year, more)


def listed(result):
    return [(h["symbol"][7:], h["acquired"].year, h["quantity"], h["cost"]) for h in result.holdings]


def test_the_yearly_statement_shows_which_units_are_gone(tmp_path):
    """The 10 units of 2021 are not in the statement of 2026, so 12 for 720 are left. Nobody typed in a payout."""
    c = with_statements(tmp_path / "a", {2026: {"PLANA2022": "12"}})
    r = c.draft()
    assert listed(r) == [("PLAN A 2022", 2022, 12, 720)] and not r.sales and not r.notes and r.totals["tax"] == 0
    (q,) = r.questions
    assert (q.topic, q.text, q.source) == ("units gone", "10 units of AMUNDI PLAN A 2021 are gone. Did your employer tax the gain with your salary? If not, the tax on it is missing here.", "2026.pdf")
    assert q.more.startswith("2026.pdf no longer lists them, so the draft takes them off") and "Your payslips of that time show" in q.more and "only changed the number of units" not in q.more
    assert q.answers == (("Yes", ""), ("No", "If it was in 2026, enter the payout under payouts in profile.toml: the day, the units and the amount. Until then the tax on it is missing."))
    page = lambda: screen.page(c, c.draft(), tmp_path / "out")
    asks = page().partition("Did your employer tax")[2].partition("<h2>")[0]
    assert len(asks) < 1500 and "<details><summary>No</summary><p>If it was in 2026, enter the payout" in asks and "<details class=more><summary>More</summary><p><small>2026.pdf no longer" in asks and "<summary>Yes" not in asks
    assert re.search(f"name='id' value='{q.id}'><input type=hidden name='note' value='Yes'>", asks)
    html = report.as_html(r, c.rules)               # the saved draft has no buttons, so it says what a No means
    assert "missing here. <small><span translate=no>2026.pdf</span></small><br><small><b>No:</b> If it was in 2026, enter the payout" in html and "is missing.</small><details class=more><summary>More</summary>" in html
    screen.apply(c, tmp_path / "out", {"action": ["settle"], "id": [q.id], "note": ["Yes"]})
    assert not c.draft().questions and c.draft().totals == r.totals and "<small>Yes</small>" in page()
    screen.apply(c, tmp_path / "out", {"action": ["reopen"], "id": [q.id]})
    c.write(tmp_path / "out")
    assert (tmp_path / "out/2027/Amundi_EN_8_2026.pdf").exists()


def test_nothing_is_asked_if_the_yearly_statement_lists_every_unit(tmp_path):
    r = with_statements(tmp_path, {2026: OWNED}).draft()
    assert listed(r) == [("PLAN A 2021", 2021, 10, 500), ("PLAN A 2022", 2022, 12, 720)] and not r.questions
    assert {h["name"] for h in r.holdings} == {"Amundi, employee share plan PLAN A 2021, French fund", "Amundi, employee share plan PLAN A 2022, French fund"}


def test_a_payout_costs_what_its_own_plan_did(tmp_path):
    """10 units of the plan of 2021 cost 500 and are paid out for 650, so 150 is the gain. By the average of both plans it would be 95.45. The statement shows which plan it was, or you say it."""
    for name, r in (("a", with_statements(tmp_path / "a", {2026: {"PLANA2022": "12"}}, paid())), ("b", case(tmp_path / "b", paid() + 'plan = "PLAN A 2021"\n', PLANS)), ("c", case(tmp_path / "c", paid() + 'plan = "2021"\n', PLANS))):
        r = r.draft()
        assert [(s.symbol, s.cost) for s in r.sales] == [("AMUNDI PLAN A 2021", 500)] and r.totals["gains"] == 150 and listed(r) == [("PLAN A 2022", 2022, 12, 720)]
        assert {q.topic for q in r.questions} == ({"amundi"} if name != "a" else set())
    r = case(tmp_path / "d", paid(units="11", amount="715"), PLANS).draft()           # only the plan of 2022 had so many: 720 / 12 x 11 = 660
    assert r.sales[0].cost == 660 and r.totals["gains"] == 55


@pytest.mark.parametrize("payout, says", [(paid(), "Payouts that you entered: the 10 units of 2026-06-10 can be from AMUNDI PLAN A 2021 or AMUNDI PLAN A 2022. Each plan has its own price. Add the name of the plan to that payout"),
                                          (paid(units="20"), "the 20 units of 2026-06-10 are more than one plan had. .* On file by then: 10 AMUNDI PLAN A 2021, 12 AMUNDI PLAN A 2022"),
                                          (paid() + 'plan = "PLAN A"\n', None), (paid() + 'plan = "A 202"\n', None)])
def test_a_payout_whose_plan_is_not_clear(tmp_path, payout, says):
    if says:
        with pytest.raises(ValueError, match=says):
            case(tmp_path, payout, PLANS)
    else:               # a plan that no document shows is a purchase that is missing, not another plan
        r = case(tmp_path, payout, PLANS).draft()
        assert r.sales[0].cost == 0 and sum(h["quantity"] for h in r.holdings) == 22 and len(asked(r, "missing purchase")) == 1


def test_statements_of_two_years_show_when_the_units_went(tmp_path):
    """If they were gone a year before, this return has nothing to do with it. If they were still there, it was this year."""
    r = with_statements(tmp_path / "a", {2025: {"PLANA2022": "12"}, 2026: {"PLANA2022": "12"}}).draft()
    assert listed(r) == [("PLAN A 2022", 2022, 12, 720)] and not r.questions
    r = with_statements(tmp_path / "b", {2025: OWNED, 2026: {"PLANA2022": "12"}}).draft()
    assert listed(r) == [("PLAN A 2022", 2022, 12, 720)] and dict(r.questions[0].answers)["No"].startswith("Enter the payout under") and len(r.questions) == 1
    r = with_statements(tmp_path / "c", {2025: {"PLANA2022": "12"}}).draft()             # none of this year yet
    assert listed(r) == [("PLAN A 2022", 2022, 12, 720)] and {q.topic for q in r.questions} == {"amundi"}


def test_the_list_that_the_app_saved_after_a_yearly_statement(tmp_path):
    """The return of 2025 had 12 units left. In 2026 all are still there, 2 are gone, or 2 were paid out for 130 and 720 / 12 x 2 = 120 is what they cost."""
    with_statements(tmp_path / "a", {2025: {"PLANA2022": "12"}}, year=2025).write(tmp_path / "out")
    saved = 'earlier = ["../out/2026"]'
    for units, statements in (("", {}), (PLANS, {2025: {"PLANA2022": "12"}})):               # without and with the older documents
        r = with_statements(tmp_path / "b", {**statements, 2026: {"PLANA2022": "12"}}, units=units, more=saved).draft()
        assert listed(r) == [("PLAN A 2022", 2022, 12, 720)] and not r.questions
        r = with_statements(tmp_path / "b", {**statements, 2026: {"PLANA2022": "10"}}, units=units, more=saved).draft()
        (q,) = r.questions
        assert listed(r) == [("PLAN A 2022", 2022, 10, 600)] and q.text.startswith("2 units of AMUNDI PLAN A 2022 are gone.") and q.answers[0] == ("Yes", "") and q.answers[1][1].startswith("Enter the payout") and "If the fund only changed the number of units" in q.more
        r = with_statements(tmp_path / "b", {**statements, 2026: {"PLANA2022": "10"}}, paid(units="2", amount="130"), units, more=saved).draft()
        assert r.totals["gains"] == 10 and listed(r) == [("PLAN A 2022", 2022, 10, 600)] and not r.questions


def test_a_yearly_statement_that_the_saved_list_does_not_know(tmp_path):
    """The return of 2025 was made without the statement of that year, so its list still has the 10 units of 2021."""
    case(tmp_path / "a", units=PLANS, year=2025).write(tmp_path / "out")
    r = with_statements(tmp_path / "b", {2025: {"PLANA2022": "12"}}, more='earlier = ["../out/2026"]').draft()
    assert asked(r, "earlier years") == ["Покупки за 2026.csv says what was left when 2026 began, so the draft doesn't take off the units paid out on 2025-12-31 or before again. If the return it comes from was "
                                        "made without that payout, make that return again with it, or this one lists too many units."]


def test_units_that_no_purchase_explains(tmp_path):
    """The statement lists 12 units of 2022 and 3 of 2023, but only 10 of 2022 are on file."""
    r = with_statements(tmp_path, {2026: {"PLANA2022": "12", "PLANA2023": "3"}}, units="AMUNDI PLAN A 2022,2022-06-14,10,600,EUR,two\n").draft()
    assert asked(r, "holding") == [f"{n} AMUNDI PLAN{x} owned on 31 December have no purchase on file, so the list of shares leaves them out. Add the reports of the older subscriptions. If you entered payouts, check their units."
                                   for n, x in (("2 of the 12", " A 2022"), ("3 of the 3", "A2023"))]
    assert listed(r) == [("PLAN A 2022", 2022, 10, 600)]


def test_purchases_typed_in_without_the_plan(tmp_path):
    """The statement has names that the typed purchases don't have. All units together have to fit. If some are gone, the oldest go first, and the app asks for the names."""
    r = with_statements(tmp_path / "a", {2026: OWNED}, units=UNITS).draft()
    assert listed(r) == [("", 2021, 10, 500), ("", 2022, 12, 720)] and not r.questions
    r = with_statements(tmp_path / "a", {2026: {"PLANA2022": "12"}}, units=UNITS).draft()
    assert listed(r) == [("", 2022, 12, 720)] and "Write the name of the plan after AMUNDI." in asked(r, "amundi")[0] and {q.topic for q in r.questions} == {"amundi", "units gone"}
    r = with_statements(tmp_path / "a", {2026: {"PLANA2022": "12"}}, paid(payslip="true"), UNITS).draft()                 # the same if the payout is typed in
    assert listed(r) == [("", 2022, 12, 720)] and [q.topic for q in r.questions] == ["amundi"]
    (tmp_path / "b").mkdir()
    pdfs.pdf(tmp_path / "b/a.pdf", pdfs.lines(page()))           # a report shows 11.1234 units of this day, so the typed line is the same purchase
    r = with_statements(tmp_path / "b", {2026: {"PLANA": "11.1234", "PLANA2021": "10"}}, '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n', "AMUNDI,2022-06-15,11.1234,1200.50,EUR,x\n" + PLANS.splitlines()[0]).draft()
    assert [x[2:] for x in listed(r)] == [(D("11.1234"), D("1200.50")), (10, 500)] and not r.questions


def test_a_list_from_before_the_plans_had_names(tmp_path):
    """An older version of the app saved AMUNDI only. Next to the report, the units are those of its plan. Alone, they stay as they are."""
    head = "symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency,source\n"
    (tmp_path / "out").mkdir()
    (tmp_path / "out/Покупки за 2026.csv").write_text(head + 'AMUNDI,,2022-06-15,11.1234,1200.50,EUR,1200.5000,EUR,"a.pdf, O-1"\n')
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(page()))
    for document, name in (('[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n', "PLAN A"), ("", "")):
        r = case(tmp_path / "in", document, "", more='earlier = ["../out"]').draft()
        assert listed(r) == [(name, 2022, D("11.1234"), D("1200.50"))] and {q.topic for q in r.questions} == {"amundi"}


def test_two_plans_that_started_on_one_day(tmp_path):
    """The typed line has no plan. The price tells which it is: 60 a unit. At 55 it could be neither."""
    (tmp_path / "in").mkdir()
    text = page("1 220,00", "500,00").replace("10,1234", "10,0000").replace("PLAN A\n06/15/2022\n+ 100.00 €\n+ 1.0000", "PLAN B\n06/15/2022\n+ 720.00 €\n+ 12.0000")
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(text))
    report = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n'
    r = case(tmp_path / "in", report, "AMUNDI,2022-06-15,12,720,EUR,x\n").draft()
    assert [x[2:] for x in listed(r)] == [(10, 500), (12, 720)] and {q.topic for q in r.questions} == {"amundi"}
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(text.replace("720.00", "600.00").replace("1 220,00", "1 100,00")))          # 50 a unit in both plans
    with pytest.raises(ValueError, match="the 12 units of 2022-06-15 can be from AMUNDI PLAN A or AMUNDI PLAN B. Write that name instead of AMUNDI"):
        case(tmp_path / "in", report, "AMUNDI,2022-06-15,12,600,EUR,x\n")


def test_the_name_of_a_plan():
    known = ["AMUNDI SHARE PLAN 2021", "AMUNDI EMPLOYEE SHARE PLAN 2021", "AMUNDI PLAN 2022"]
    for name, found in (("SHARE PLAN 2021", 0), ("SHAREPLAN2O2l", 0), ("employee share plan 2021", 1), ("TESTCO PLAN - PLAN 2022", 2), ("2022", 2), ("PLAN 2023", None)):
        assert amundi._find(f"AMUNDI {name}", known) == (None if found is None else known[found])
    with pytest.raises(ValueError, match="AMUNDI 2021 can be AMUNDI SHARE PLAN 2021 or AMUNDI EMPLOYEE SHARE PLAN 2021"):
        amundi._find("AMUNDI 2021", known)
    assert amundi._find("AMUNDI PLAN 2021", known, whole=True) is None           # a document prints the whole name
    r = amundi.transactions(page().replace("PLAN A", "TESTCO PLAN - TESTCO SHARE PLAN 2022"), 2026, "a.pdf")
    assert {x.symbol for x in r.lots} == {"AMUNDI TESTCO SHARE PLAN 2022"}


@pytest.mark.parametrize("change, says", [(lambda t: t.replace("780,00€", "790,00€"), "the units and the price don't give the amount in this line: PLANA2022 12,0000 65,00€ 790,00€"),
                                          (lambda t: t.replace("total 1430,00", "total 1430,01"), "do not add up to the printed total of 1430,01"),
                                          (lambda t: t.replace("15/06/2030 12,0000 65,00€ 780,00€", "15/06/2030 11,0000 65,00€ 715,00€").replace("total 1430,00€\n", "total 1430,00€\n", 1)[::-1].replace("00,0341", "00,5631", 1)[::-1], "are not the same"),
                                          (lambda t: t.replace("PLANA2022 12,0000 65", "PLANA2022 12,0000 USD 65"), "this line could not be read: PLANA2022 12,0000 USD"),
                                          (lambda t: t[::-1].replace("latot", "mus", 1)[::-1], "has no total"), (lambda t: t.split("Reminder")[0], "or one is missing"),
                                          (lambda t: t.replace("31/12/2026", "30/06/2026"), "shows what you owned on 30/06/2026, not on 31/12/2026")])
def test_a_yearly_statement_that_is_not_clear_is_refused(change, says):
    assert dict(amundi.transactions(yearly(OWNED), 2026, "a.pdf").plans[0][2]) == {"AMUNDI PLANA2021": 10, "AMUNDI PLANA2022": 12}
    with pytest.raises(UnreadableStatement, match=says):
        amundi.transactions(yearly(OWNED, change=change), 2026, "a.pdf")


def test_two_yearly_statements_of_one_year(tmp_path):
    """The same one twice counts once. Two that differ are refused."""
    for units, fits in ((OWNED, True), ({"PLANA2021": "10"}, False)):
        (tmp_path / "in").mkdir(exist_ok=True)
        pdfs.pdf(tmp_path / "in/b.pdf", pdfs.lines(yearly(units) + "Made on another day\n"))
        more = '[[documents]]\ntype = "amundi"\nfile = "b.pdf"\n'
        if fits:
            assert sum(x[2] for x in listed(with_statements(tmp_path / "in", {2026: OWNED}, more).draft())) == 22
        else:
            with pytest.raises(UnreadableStatement, match="both list your plans on 2026-12-31, but not the same units"):
                with_statements(tmp_path / "in", {2026: OWNED}, more)


def test_the_report_and_the_yearly_statement_of_one_plan(tmp_path):
    """The two samples: 11.1234 units in both, and 250.5 of a plan whose report isn't on file."""
    (tmp_path / "in").mkdir()
    for n, name in (("a", "01-text"), ("b", "03-yearly-statement")):
        pdfs.pdf(tmp_path / f"in/{n}.pdf", pdfs.lines(samples.text(f"amundi/{name}")))
    r = case(tmp_path / "in", "".join(f'[[documents]]\ntype = "amundi"\nfile = "{n}.pdf"\n' for n in "ab"), "").draft()
    assert listed(r) == [("PLAN A", 2022, D("11.1234"), D("1200.50"))] and [q.text[:33] for q in r.questions] == ["250.5 of the 250.5 AMUNDI SAVERSB"]


def test_plans_whose_names_do_not_match(tmp_path):
    """10 units have no plan or another name, and the statement has 10 more than the documents. They can be the same, so nothing is called paid out, and the list keeps every purchase."""
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(page()))
    report = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n'
    for symbol, shown in (("AMUNDI", {"PLANA": "21.1234"}), ("AMUNDI PLAN C", {"PLANA": "11.1234", "PLANB": "10"})):
        r = with_statements(tmp_path / "in", {2026: shown}, report, f"{symbol},2021-06-15,10,500,EUR,x\n").draft()
        assert sorted(x[2:] for x in listed(r)) == [(10, 500), (D("11.1234"), D("1200.50"))]
        (q,) = r.questions
        assert q.topic == "holding" and q.text.startswith(f"2026.pdf lists 10 AMUNDI PLAN{' A' if symbol == 'AMUNDI' else 'B'} that no purchase on file explains. And it doesn't list 10 {symbol} that you have on file.")
    r = with_statements(tmp_path / "in", {2026: {"PLANA": "21.1234"}}, report, "AMUNDI PLAN A,2021-06-15,10,500,EUR,x\n").draft()           # as the question says
    assert sum(x[2] for x in listed(r)) == D("21.1234") and not r.questions


def test_a_payout_of_units_without_the_name_of_the_plan(tmp_path):
    """10 units of 2021 are typed in as AMUNDI, and a report shows 11.1234 of PLAN A. Both could be paid out."""
    (tmp_path / "in").mkdir()
    pdfs.pdf(tmp_path / "in/a.pdf", pdfs.lines(page()))
    report, typed = '[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n', "AMUNDI,2021-06-15,10,500,EUR,x\n"
    with pytest.raises(ValueError, match="can be from AMUNDI PLAN A or AMUNDI. .* or AMUNDI for the purchases without a name"):
        case(tmp_path / "in", paid() + report, typed)
    r = case(tmp_path / "in", paid() + 'plan = "AMUNDI"\n' + report, typed).draft()
    assert [(s.symbol, s.cost) for s in r.sales] == [("AMUNDI", 500)] and "fund_plan" not in r.sales[0].decisions
    r = case(tmp_path / "in", paid() + 'plan = "AMUNDI PLAN A"\n' + report, typed).draft()
    assert r.sales[0].symbol == "AMUNDI PLAN A" and "fund_plan" in r.sales[0].decisions


@pytest.mark.parametrize("units, statements, payout, says", [
    ("AMUNDI PLAN A 2022,2022-06-14,12,720,EUR,two\n", {2026: {"PLANA2022": "12"}}, "10", "Units before: 12 AMUNDI PLAN A 2022. Listed on 2026-12-31: 12 AMUNDI PLAN A 2022"),
    (PLANS, {2026: {"PLANA2021": "7", "PLANA2022": "12"}}, "5", "Units before: 10 AMUNDI PLAN A 2021, 12 AMUNDI PLAN A 2022. Listed on 2026-12-31: 7 AMUNDI PLAN A 2021, 12 AMUNDI PLAN A 2022"),
    (PLANS, {2025: {"PLANA2022": "12"}, 2026: {"PLANA2022": "12"}}, "10", "Units before: 12 AMUNDI PLAN A 2022. Listed on 2026-12-31: 12 AMUNDI PLAN A 2022")])
def test_a_payout_that_the_yearly_statement_does_not_show(tmp_path, units, statements, payout, says):
    """No plan lost as many units as were paid out. With the name of the plan the payout counts, and the app asks about the units."""
    with pytest.raises(ValueError, match=f"don't fit the yearly statement .* no plan lost so many. {says}. Correct the payout"):
        with_statements(tmp_path, statements, paid(units=payout), units)
    r = with_statements(tmp_path, statements, paid(units=payout) + 'plan = "PLAN A 2022"\n', units).draft()
    assert r.sales[0].symbol == "AMUNDI PLAN A 2022" and ("If you entered payouts, check their units" in asked(r, "holding")[0] or "Also check the plan and the units of the payouts that you entered" in asked(r, "holding")[0])


def test_units_that_the_statement_of_last_year_no_longer_had(tmp_path):
    """The return of 2025 was made without its statement. That one shows that the 10 units had gone by then, so it isn't asked if they were paid out in 2026."""
    case(tmp_path / "a", units=PLANS, year=2025).write(tmp_path / "out")
    r = with_statements(tmp_path / "b", {2025: {"PLANA2022": "12"}, 2026: {"PLANA2022": "12"}}, more='earlier = ["../out/2026"]').draft()
    assert listed(r) == [("PLAN A 2022", 2022, 12, 720)] and [q.topic for q in r.questions] == ["earlier years"]


@pytest.mark.parametrize("name, units", [("PLANA 2021", "250.5"), ("PLANA 21", "250.5"), ("PLAN A 2021", "1250.5"), ("PLANA2021", "1250.5")])
def test_a_plan_whose_name_ends_in_a_number(name, units):
    """The units come after a space, and so does the year in the name. The amount shows where they begin, also with a space in the number."""
    for text in (yearly({name: units}), yearly({name: units}).replace("1250,5000", "1 250,5000").replace("81282,50", "81 282,50")):
        assert amundi.transactions(text, 2026, "a.pdf").plans[0][2] == ((f"AMUNDI {name}", D(units)),)


def test_a_payout_from_before_the_saved_list(tmp_path):
    """It is already in the list, so nothing has to be named. Only if older documents are on file and don't tell which plan it was, the app needs the name."""
    old = paid("2025-06-10") + 'plan = "PLAN A 2021"\n'
    case(tmp_path / "a", old, PLANS, 2025).write(tmp_path / "out")
    saved = 'earlier = ["../out/2026"]'
    for payout, units, asks in ((paid("2025-06-10"), "", 1), (paid("2025-06-10"), PLANS, 0), (old, "", 0), (old, PLANS, 0), (paid("2025-06-10", "50", "900"), "", 1)):
        r = case(tmp_path / "b", payout, units, more=saved).draft()
        assert listed(r) == [("PLAN A 2022", 2022, 12, 720)] and len(r.questions) == 1 + asks + (not asks), payout          # or else one about its gain
        about = [q for q in asked(r, "earlier years") if "doesn't take off the units paid out on 2025-06-10 again" in q]          # only the list is on file, so nothing tells if it knew the payout
        assert [q.endswith("If it was made with it, you can delete that payout here.") for q in about] == [True] * asks
    case(tmp_path / "a", "", PLANS, 2025).write(tmp_path / "out2")              # this return was made without the payout
    with pytest.raises(ValueError, match="can be from|no plan lost so many"):
        case(tmp_path / "b", paid("2025-06-10"), PLANS, more='earlier = ["../out2/2026"]')
    r = case(tmp_path / "b", old, PLANS, more='earlier = ["../out2/2026"]').draft()
    assert sum(x[2] for x in listed(r)) == 22 and len(asked(r, "earlier years")) == 1


def test_units_of_this_year_that_are_gone_at_its_end(tmp_path):
    """12 units at the end of 2025, 10 more in 2026, and 17 at its end: 5 went in 2026, and the oldest are the first. A plan that began in 2026 and is gone at its end is in neither statement."""
    units = "AMUNDI PLAN B,2022-06-14,12,720,EUR,one\nAMUNDI PLAN B,2026-06-05,10,650,EUR,two\nAMUNDI PLAN C,2026-06-05,10,650,EUR,two\n"
    r = with_statements(tmp_path, {2025: {"PLANB": "12"}, 2026: {"PLANB": "17"}}, units=units).draft()
    assert [x[1:] for x in listed(r)] == [(2022, 7, 420), (2026, 10, 650)] and "5 units of AMUNDI PLAN B and 10 units of AMUNDI PLAN C are gone." in asked(r, "units gone")[0] and len(r.questions) == 1
    r = with_statements(tmp_path, {2025: {"PLANB": "9"}, 2026: {"PLANB": "17"}}, units=units.replace("PLAN C", "PLAN B")).draft()            # 3 went before 2026: 32 were bought, and 12 of the 15 are this year's
    assert "12 units of AMUNDI PLAN B are gone." in asked(r, "units gone")[0] and sum(x[2] for x in listed(r)) == 17


def test_the_question_says_that_units_without_a_plan_stand_alone(tmp_path):
    r = case(tmp_path, "", UNITS.splitlines()[0] + "\n" + PLANS.splitlines()[1]).draft()
    assert "takes all of it as one plan" in asked(case(tmp_path, paid(), UNITS).draft(), "amundi")[0] and "takes all of it as one plan" not in asked(case(tmp_path, paid() + 'plan = "PLAN A 2021"\n', PLANS).draft(), "amundi")[0]
    assert "What you typed in as AMUNDI counts as a plan of its own." in asked(r, "amundi")[0] and "counts as a plan of its own" not in asked(case(tmp_path, "", UNITS).draft(), "amundi")[0]


BOUGHT_TWICE = "AMUNDI PLAN B,2022-06-14,12,720,EUR,one\nAMUNDI PLAN B,2026-06-05,10,650,EUR,two\n"


@pytest.mark.parametrize("day, cost", (("2026-03-10", "300"), ("2026-09-10", "311.36")))
def test_a_payout_before_a_purchase_of_the_same_year(tmp_path, day, cost):
    """12 units for 720, 10 more for 650 on 5 June, and 17 at the end. 5 paid out in March cost 720 / 12 x 5 = 300. In September the average is 1370 / 22, so 311.36."""
    for payout in (paid(day, "5", "400"), paid(day, "5", "400") + 'plan = "PLAN B"\n'):
        for statements in ({2026: {"PLANB": "17"}}, {2025: {"PLANB": "12"}, 2026: {"PLANB": "17"}}):
            r = with_statements(tmp_path, statements, payout, BOUGHT_TWICE).draft()
            assert round(r.sales[0].cost, 2) == D(cost) and not r.questions and [x[1:] for x in listed(r)] == [(2022, 7, 420), (2026, 10, 650)]


def test_a_payout_that_two_plans_can_have_lost(tmp_path):
    """The statement lists 5 units less of the other plan, and with the purchase of June 5 of this one are gone as well. So the app can't tell which plan paid out."""
    units = "AMUNDI PLAN A,2022-06-14,10,500,EUR,a\nAMUNDI PLAN A,2026-06-05,5,400,EUR,b\nAMUNDI PLAN B,2022-06-14,10,800,EUR,c\n"
    with pytest.raises(ValueError, match="can be from AMUNDI PLAN A or AMUNDI PLAN B"):
        with_statements(tmp_path, {2026: {"PLANA": "10", "PLANB": "5"}}, paid("2026-03-10", "5", "400"), units).draft()
    with pytest.raises(ValueError, match="no plan lost so many. Units before: 10 AMUNDI PLAN A, 10 AMUNDI PLAN B. Bought after it: 5 AMUNDI PLAN A. Listed on 2026-12-31: 15 AMUNDI PLAN A, 10 AMUNDI PLAN B"):
        with_statements(tmp_path, {2026: {"PLANA": "15", "PLANB": "10"}}, paid("2026-03-10", "5", "400"), units).draft()
    r = with_statements(tmp_path, {2026: {"PLANA": "10", "PLANB": "10"}}, paid("2026-03-10", "5", "400"), units).draft()
    assert r.sales[0].cost == 250 and not r.questions


def test_the_day_of_units_that_were_gone_counts(tmp_path):
    """10 units for 400, and 10 for 800 on 5 June 2025. 5 were gone at the end of 2025, and 5 are paid out in 2026.
    If the first 5 went on 31 December, the average is 1200 / 20 = 60 and the others cost 300. If they went in March, it's (200 + 800) / 15, so 333.33."""
    units = "AMUNDI PLAN P,2022-06-14,10,400,EUR,one\nAMUNDI PLAN P,2025-06-05,10,800,EUR,two\n"
    statements, now = {2024: {"PLANP": "10"}, 2025: {"PLANP": "15"}, 2026: {"PLANP": "10"}}, paid("2026-11-10", "5", "500")
    r = with_statements(tmp_path, statements, now, units).draft()
    assert r.sales[0].cost == 300 and len(r.questions) == 1 and asked(r, "payout day") == ["5 units of AMUNDI PLAN P were gone by 2025-12-31. Were they paid out on that day? The draft assumes so, and another day changes what the units paid out in 2026 cost."]
    assert r.questions[0].answers[0] == ("Yes", "") and "Enter that payout under payouts" in r.questions[0].answers[1][1] and "the average price depends on the day" in r.questions[0].more
    r = with_statements(tmp_path, statements, now + paid("2025-03-10", "5", "350", payslip="true"), units).draft()
    assert round(r.sales[0].cost, 2) == D("333.33") and not r.questions
    assert not with_statements(tmp_path, statements, paid("2026-11-10", "5", "500", payslip="true"), units).draft().questions                  # nothing is taxed, so the day doesn't matter
    statements[2024] = {"PLANP": "20"}
    assert not with_statements(tmp_path, statements, now, units.replace("2025-06-05", "2023-06-05")).draft().questions                     # nothing was bought in the year in which they went


def test_units_gone_in_the_year_of_a_purchase_and_a_payout(tmp_path):
    """22 units, 5 paid out in November, and 14 at the end: 3 more are gone. If they went before June, the 5 cost something else, so their day is needed even if the employer taxed them."""
    r = with_statements(tmp_path, {2026: {"PLANB": "14"}}, paid("2026-11-10", "5", "400"), BOUGHT_TWICE).draft()
    (q,) = r.questions
    assert q.topic == "units gone" and "So enter the payout under payouts in profile.toml: the day, the units, and that it was taxed with your salary." in dict(q.answers)["Yes"]
    r = with_statements(tmp_path, {2026: {"PLANB": "14"}}, paid("2026-11-10", "5", "400") + 'plan = "PLAN B"\n', BOUGHT_TWICE + "AMUNDI PLAN Z,2020-06-14,4,200,EUR,z\n").draft()
    (q,) = r.questions                              # all of PLAN Z is gone, so only for the other one the day counts
    assert "4 units of AMUNDI PLAN Z" in q.text and "you also bought units of AMUNDI PLAN B in the same time" in dict(q.answers)["Yes"]


def test_the_day_counts_for_the_next_year(tmp_path):
    """The example of test_the_day_of_units_that_were_gone_counts with the return of 2025 made by the app. Its list goes into 2026 with the price that its day of the payout gives, so the question comes in 2025."""
    units, now = "AMUNDI PLAN P,2022-06-14,10,400,EUR,one\nAMUNDI PLAN P,2025-06-05,10,800,EUR,two\n", paid("2026-11-10", "5", "500")
    for payout, cost in (("", 300), (paid("2025-03-10", "5", "350", payslip="true"), D("333.33"))):
        first = with_statements(tmp_path / "a", {2024: {"PLANP": "10"}, 2025: {"PLANP": "15"}}, payout, units, year=2025)
        says = [q for q in first.draft().questions if q.topic == "units gone"]
        assert len(says) == (not payout) and all("the day changes what the others cost" in dict(q.answers)["Yes"] for q in says)
        first.write(tmp_path / f"out {cost}")
        r = with_statements(tmp_path / "b", {2026: {"PLANP": "10"}}, now, "", more=f'earlier = ["../out {cost}/2026"]').draft()
        assert round(r.sales[0].cost, 2) == cost and not r.questions


def test_units_without_a_plan_that_a_statement_lacks(tmp_path):
    r = with_statements(tmp_path, {2025: {"PLANA2022": "12"}}, units="AMUNDI,2021-06-15,10,500,EUR,one\n" + PLANS.splitlines()[1] + "\n").draft()
    assert "counts as a plan of its own, and the yearly statement no longer lists its units." in asked(r, "amundi")[0]
    r = with_statements(tmp_path, {2025: {"PLANA2022": "12"}, 2026: {"PLANA2022": "12"}}, units="AMUNDI,2021-06-15,10,500,EUR,one\n" + PLANS.splitlines()[1] + "\n").draft()
    assert "counts as a plan of its own" in asked(r, "amundi")[0] and len(r.questions) == 1


def test_the_day_of_a_statement_is_not_the_day_of_the_payout(tmp_path):
    r = with_statements(tmp_path, {2025: {"PLANA2021": "7", "PLANA2022": "12"}}, units=PLANS).draft()
    assert "Paid out: 3 of 2025-12-31 or before." in asked(r, "amundi")[0]
