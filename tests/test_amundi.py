"""Invented data only."""
from datetime import date
from decimal import Decimal as D

import openpyxl
import pytest

import pdfs
import samples
from bgtax import cli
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
    (folder / "profile.toml").write_text(f'year = {year}\nemployment = {{}}\n' + ('opening_purchases = "p.csv"\n' if units else "") + more + "\n" + payouts)
    return cli.load(folder, folder / "profile.toml")


def asked(result, *topics):
    return [q.text for q in result.questions if q.topic in topics]


def test_units_that_were_paid_out_leave_the_list(tmp_path):
    """22 units for 1220. 10 are paid out for 650. By the average price they cost 1220 / 22 x 10 = 554.55, or 500 if they are the ones of 2021. The 12 of 2022 are left."""
    c = case(tmp_path, paid())
    r = c.draft()
    (sale,), says = r.sales, asked(r, "amundi")
    assert (sale.status, sale.proceeds, round(sale.cost, 2), sale.quantity) == ("taxable", 650, D("554.55"), 10) and "fund_payout" in sale.decisions
    assert r.totals["gains"] == D("95.45") and [(h["acquired"], h["quantity"], h["cost"]) for h in r.holdings] == [(date(2022, 6, 14), 12, 720)]
    assert says == ["The subscriptions add up to 22 Amundi units: 10 of 2021-06-15 and 12 of 2022-06-14. Paid out: 10 of 2026-06-10. That leaves 12. Confirm on the Amundi site that this is what you owned on 31 December. "
                    "If more units were paid out, enter each payout under payouts in profile.toml: the day, the units, the amount and if it was taxed with your salary. The units are listed as those of a French fund."]
    assert {q.topic for q in r.questions} == {"amundi"} and not r.if_exempt
    c.review["choices"]["lots"] = "fifo"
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
    assert not asked(r, "earlier years")


def test_a_payout_of_an_earlier_year_lowers_what_is_left(tmp_path):
    """Entered this year, in the profile of its own year, or in both."""
    old, new = paid("2025-06-10"), paid("2026-06-10", "2", "130")
    case(tmp_path / "2025", old, year=2025)
    for folder, payouts, units, more in (("a", old + new, UNITS, ""), ("b", new, "", 'earlier = ["../2025"]\nopening_purchases = "../2025/p.csv"'), ("c", old + new, UNITS, 'earlier = ["../2025"]')):
        r = case(tmp_path / folder, payouts, units, more=more).draft()
        assert [(s.quantity, round(s.cost, 2)) for s in r.sales] == [(2, D("110.91"))] and sum(h["quantity"] for h in r.holdings) == 10     # 1220 / 22 x 2
        assert {q.topic for q in r.questions} == {"amundi"}


def test_a_payout_that_the_saved_list_does_not_know(tmp_path):
    """The return of 2025 was made without the payout, so its list still has all 22 units."""
    folder, _ = case(tmp_path / "a", year=2025).write(tmp_path / "out")
    for units in ("", UNITS):
        r = case(tmp_path / "b", paid("2025-06-10"), units, more='earlier = ["../out/2026"]').draft()
        assert sum(h["quantity"] for h in r.holdings) == 22 and len(asked(r, "earlier years")) == 1
    r = case(tmp_path / "b", paid("2025-06-10") + paid(units="1"), "", more='earlier = ["../out/2026"]').draft()
    assert asked(r, "earlier years") == ["Покупки за 2026.csv says what was left when 2026 began, so the draft doesn't take off the units paid out on 2025-06-10 again. If the return it comes from was "
                                        "made without that payout, make that return again with it, or this one lists too many units."]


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
    for n, (old, left, says) in enumerate(((paid("2025-06-10", "4", "480"), D("7.1234"), []), ("", D("11.1234"), ["has 11.1234 AMUNDI, but the older documents leave 7.1234"]))):
        case(tmp_path / "in", old + report, "", 2025).write(tmp_path / f"out{n}")
        r = case(tmp_path / "in", paid("2025-06-10", "4", "480") + report, "", more=f'earlier = ["../out{n}/2026"]').draft()
        assert sum(h["quantity"] for h in r.holdings) == left and [any(x in q for x in says) for q in asked(r, "earlier years")] == [True] * len(says)


def test_the_question_after_a_saved_list(tmp_path):
    """10 of 22 units were paid out in 2025. A list saved with a part of every purchase has 5.4545 of 2021, which isn't what the site shows."""
    for how, left in (("spread", "5.4545 of 2021-06-15 and 6.5455 of 2022-06-14"), ("oldest", "12 of 2022-06-14")):
        c = case(tmp_path / how, paid("2025-06-10"), year=2025)
        c.review["choices"]["shares_left"] = how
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
    """Also what was subscribed on the same day."""
    c = case(tmp_path, paid(units="25", amount="1500"), UNITS + "AMUNDI,2026-06-10,3,180,EUR,three\n")
    folder, r = c.write(tmp_path / "out")
    assert r.sales[0].cost == 1400 and not c.records.holdings and not r.purchases_left and {q.topic for q in r.questions} == {"amundi"}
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
                                          ('payouts = "10 units"\n', "needs a date"), (paid(currency="eur"), "2026-06-10 must be a code such as EUR"), (paid(currency=""), "such as EUR")])
def test_a_payout_that_is_not_clear_is_refused(tmp_path, payout, says):
    with pytest.raises(ValueError, match=says):
        case(tmp_path, payout)
