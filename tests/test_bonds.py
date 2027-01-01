"""Bonds at Interactive Brokers: their sales, their interest, and what comes back at the end. Every figure is invented."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

import samples
from bgtax import bonds, cli, report
from bgtax.engine import EEA, Engine, load_rules, sale_id
from bgtax.model import Holding, Income, Lot, Records, Trade
from bgtax.rates import Rates
from bgtax.readers import ibkr, ibkr_csv
from bgtax.readers.pdf import UnreadableStatement
from bgtax.workbooks import write_year
from test_copies import draft  # noqa: F401

CSV, REPORT, ACTIVITY = (samples.text(x) for x in ("ibkr-csv/04-bonds", "ibkr-trades/07-bonds", "ibkr-activity/10-bonds"))
OF = {"b.csv": ("ibkr-csv", CSV)}
RULES, RATES = load_rules(2026), Rates({})
MARCH, MAY = date(2026, 3, 3), date(2026, 5, 5)
PROOF = "Terms of the bond, confirmation of the sale"


def bond(quantity, amount, day=MARCH, **more):
    return Trade(**dict(platform="Interactive Brokers", symbol="DEMCO 4 06/30/29", kind="bond", traded=day, settled=day, venue="", quantity=D(quantity), amount=D(amount), currency="EUR", source="t.pdf", isin="DE000TESTB01") | more)


def paid(amount, code="bond", isin="DE000TESTB01", day=MAY, symbol="DEMCO 4 06/30/29"):
    return Income("Interactive Brokers", code, D(amount), "EUR", "a.pdf", day, isin, symbol=symbol)


def run(choices=None, free=None, **records):
    return Engine(RULES, RATES, employment={}, choices=choices, free=free).run(Records(**records))


def tax(r):
    return r.totals["taxable_sales"], r.totals["603"]


def texts(rows, topic):
    return [q.text for q in rows if q.topic == topic]


def change(r, name):
    return next((p["tax_change"] for p in r.open_points if p["name"] == name), None)


@pytest.mark.parametrize("choices, sales, interest", [
    # 5,000 of 20,000 sold: 5,055 - 19,640 / 4 = 145, less 10% = 130.50.
    # At 2 dollars for a euro: 3 of the broker, 675 and 33.75 / 2 = 16.875 of coupons, 85.30 that came with the sale, and (3,000 - 2,925) / 2 = 37.50 at the end.
    ({}, "130.50", "817.68"),
    # Without 675 and 85.30 of the bond from Germany.
    ({"bond_interest": "exempt"}, "130.50", "57.38"),
    # 5,055 + 85.30 - (19,640 + 118.35) / 4 = 200.7125, less 10%. At the end (3,000 - 2,925 - 4.50) / 2 = 35.25.
    ({"bond_accrued": "price"}, "180.64", "730.13"),
    # 145 + 37.50, less 10%.
    ({"bond_repaid": "sale"}, "164.25", "780.18")])
def test_the_invented_statement(draft, choices, sales, interest):  # noqa: F811
    for files in (OF, OF | {"a.pdf": ("ibkr-trades", REPORT.replace("U00\n", "U0004\n").replace("Financial", "USD\nX000 USTST 2 1/4 09/15/26 2026-03-11, 16:40:00 2026-03-12 - BUY 3,000 97.5000 -2,925.00 -3.00 0.00 LMT O\n"
                                                                    "X000 USTST 2 1/4 09/15/26 2026-03-11, 16:40:00 2026-03-12 X BUY 3,000 97.5000 -2,925.00 -3.00 0.00 LMT O\nFinancial", 1))}):
        r = draft(files, choices=choices)
        assert tax(r) == (D(sales), D(interest))
        assert not r.holdings and not texts(r.questions, "holding") and not texts(r.questions, "missing purchase") and not texts(r.questions, "copy")
        assert {x["symbol"] for x in r.purchases_left} == {"DEMCO 4.5 06/30/29"} and sum(x["quantity"] for x in r.purchases_left) == 15000


def test_the_same_from_two_pdf_files(draft):  # noqa: F811
    """The interest is in one file and the trades are in the other. 7,856 + 11,784 = 19,640 for 20,000, and the purchase of USTST is missing, so all of its 1,500 counts."""
    files = {"a.pdf": ("ibkr-activity", ACTIVITY), "t.pdf": ("ibkr-trades", REPORT)}
    r = draft(files)
    assert tax(r) == (D("130.50"), D("2280.18")) and "3000 of the 3000 USTST 2.25 09/15/26 sold have no purchase on file" in texts(r.questions, "missing purchase")[0]
    assert r.no_purchase == {"USTST 2.25 09/15/26": 3000} and "too high" in report.warning(r)
    assert tax(draft(files, choices={"bond_accrued": "price"}))[0] == D("180.64")


def test_a_bond_bought_in_an_earlier_year(draft):  # noqa: F811
    """All of it bought in 2025, half sold in 2026: 500 - 480 = 20, or 500 + 6 - (480 + 4) = 22 with the interest in both prices."""
    old = samples.text("ibkr-csv/04-bonds").split("Cash Report", 1)[0].replace("2026", "2025") + """Cash Report,Header,Currency Summary,Currency,Total,Securities,Futures,
Cash Report,Data,Bond Interest Paid and Received,EUR,{interest},{interest},0,
Cash Report,Data,Net Trades ({side}),EUR,{amount},{amount},0,
Trades,Header,DataDiscriminator,Asset Category,Currency,Symbol,Date/Time,Quantity,T. Price,C. Price,Proceeds,Comm/Fee,Basis,Realized P/L,MTM P/L,Code
Trades,Data,Order,Bonds,EUR,DEMCO 4 06/30/29,"{day}, 10:12:00",{quantity},{price},97,{amount},0,0,0,0,{code}
Interest,Header,Currency,Date,Description,Amount
Interest,Data,EUR,{day},{what} Accrued Interest DEMCO 4 06/30/29,{interest}
"""
    before = old.format(interest=-8, side="Purchase", amount=-960, day="2025-05-06", quantity=1000, price=96, code="O", what="Purchase")
    now = old.replace("2025", "2026").format(interest=6, side="Sales", amount=500, day="2026-05-06", quantity=-500, price=100, code="C", what="Sold")
    for choice, sales, interest in (("interest", 20, 6), ("price", 22, 0)):
        r = draft({"b.csv": ("ibkr-csv", now)}, earlier={"a.csv": ("ibkr-csv", before)}, choices={"bond_accrued": choice})
        assert (r.totals["net_sales"], r.totals["603"]) == (sales, interest)


def later(tmp_path, before, now, first, then, rates=RATES):
    """The return for 2026, with the file that the app saved with the one for 2025. first, then: the choices of each."""
    engine = lambda year, choices: Engine(load_rules(year), rates, employment={}, choices=choices)
    old = Records(trades=before)
    folder = write_year(tmp_path / str(len([*tmp_path.iterdir()])), [], engine(2025, first).run(old), old, rates)
    *_, (year, _, lots) = cli.purchases(folder / "Покупки за 2026.csv", 2026)
    assert year == 2026
    return engine(2026, then).run(Records(trades=now, lots=lots))


@pytest.mark.parametrize("saved", ["interest", "price"])
@pytest.mark.parametrize("then, sales, interest", [("interest", 20, 6), ("price", 22, 0)])
def test_the_list_for_next_year_leaves_the_choice_open(tmp_path, saved, then, sales, interest):
    """The sum of the test before this one, from the saved list. 500 - 480 = 20, or 506 - 484 = 22."""
    r = later(tmp_path, [bond(1000, -960, date(2025, 5, 6), interest=D(-8))], [bond(-500, 500, interest=D(6))], {"bond_accrued": saved}, {"bond_accrued": then})
    assert (r.totals["net_sales"], r.totals["603"]) == (sales, interest)
    # 480 for the other 500, and 4 of interest.
    assert [(x["cost"], x["deductible"], x["interest"], x["deductible_interest"]) for x in r.purchases_left] == [(480, 480, 4, 4)]


@pytest.mark.parametrize("saved", ["interest", "price"])
@pytest.mark.parametrize("lots, then, sales", [
    # 1,000 for 900 + 10 and 1,000 for 1,000 + 4. Half was sold in 2025, so 950 and 7 are left with the average price. 1,010 - 950, or 1,010 - 957.
    ("average", "interest", 60), ("average", "price", 53),
    # With the oldest first the second one is left: 1,010 - 1,000, or 1,010 - 1,004.
    ("fifo", "interest", 10), ("fifo", "price", 6)])
def test_the_list_after_a_part_was_sold(tmp_path, saved, lots, then, sales):
    before = [bond(1000, -900, date(2025, 3, 3), interest=D(-10)), bond(1000, -1000, date(2025, 4, 3), interest=D(-4)), bond(-1000, 970, date(2025, 5, 6))]
    r = later(tmp_path, before, [bond(-1000, 1010)], {"bond_accrued": saved, "lots": lots}, {"bond_accrued": then, "lots": lots})
    assert r.totals["net_sales"] == sales


@pytest.mark.parametrize("saved", ["interest", "price"])
@pytest.mark.parametrize("then, interest", [("interest", "62.50"), ("price", "45.00")])
def test_the_list_of_a_bond_in_dollars_that_was_bought_at_two_rates(tmp_path, saved, then, interest):
    """1,000 for 900 dollars and 10 of interest at 2 for a euro, and 1,000 for 980 and 20 at 2.5. So one costs 0.94, or 0.955 with the interest.
    In 2026, at 1.6 for a euro, 400 are sold for 396 and 4 of interest, and 1,600 come back: 1,600 - 1,504 = 96 dollars, 60 euro, and 2.50 for the 4. Or 1,600 - 1,528 = 72 dollars, 45 euro."""
    days = date(2025, 3, 4), date(2025, 9, 2), date(2026, 4, 7), date(2026, 6, 30)
    # One dollar was 1.95583 / 2 and 1.95583 / 2.5 leva.
    rates = Rates([dict(date=str(day), base="USD", quote="BGN", units="1", rate=rate) for day, rate in zip(days, ("0.977915", "0.782332"))]
                  + [dict(date=str(day), base="EUR", quote="USD", units="1", rate="1.6") for day in days[2:]])
    dollars = lambda *a, **more: replace(bond(*a, **more), currency="USD")
    before = [dollars(1000, -900, days[0], interest=D(-10)), dollars(1000, -980, days[1], interest=D(-20))]
    now = [dollars(-400, 396, days[2], interest=D(4)), dollars(-1600, 1600, days[3], repaid=True)]
    r = later(tmp_path, before, now, {"bond_accrued": saved}, {"bond_accrued": then}, rates)
    assert r.totals["603"] == D(interest) and not [q for q in texts(r.questions, "bond") if "You had sold" in q]
    (file,) = tmp_path.rglob("Покупки за 2026.csv")
    assert [(D(x["cost"]), D(x["interest"])) for x in cli.rows(file)] == [(900, 10), (980, 20)]


def test_a_list_without_bonds_has_no_column_for_interest(tmp_path):
    for n, (interest, has) in enumerate(((0, False), (-8, True))):
        old = Records(trades=[bond(1000, -960, interest=D(interest))])
        folder = write_year(tmp_path / str(n), [], run(trades=old.trades), old, RATES)
        assert ("interest" in (folder / "Покупки за 2027.csv").read_text("utf-8-sig").splitlines()[0]) == has


# One euro was 2 dollars when the bonds were bought, and 2.5 dollars when they were paid back.
DOLLARS = Rates([dict(date=str(day), base="EUR", quote="USD", units="1", rate=rate) for day, rate in ((MARCH, "2"), (date(2026, 4, 3), "2"), (MAY, "2.5"))]
                + [dict(date=f"2025-0{month}-03", base="USD", quote="BGN", units="1", rate="0.977915") for month in (3, 4, 5)])


@pytest.mark.parametrize("trades, interest, sale", [
    # 40 dollars above the price, 16 euro. In euro it cost 480 and 400 came back, but that is only the exchange rate.
    ([bond(1000, -960), bond(-1000, 1000, MAY, repaid=True)], 16, -80),
    # The average price is 950, and 1,000 of 2,000 were sold: 50 dollars, 20 euro. The prices of the purchases in the list would give 0.
    ([bond(1000, -900), bond(1000, -1000, date(2026, 4, 3)), bond(-1000, 950, date(2026, 4, 3)), bond(-1000, 1000, MAY, repaid=True)], 20, -75)])
def test_what_comes_back_in_dollars(trades, interest, sale):
    records = dict(trades=[replace(t, currency="USD") for t in trades])
    made = lambda choice: Engine(RULES, DOLLARS, employment={}, choices={"bond_repaid": choice}).run(Records(**records))
    assert made("interest").totals["603"] == interest and not texts(made("interest").questions, "bond")[len(trades) // 4:]
    assert (made("sale").sales[-1].result, made("sale").totals["603"]) == (sale, 0)


def test_what_comes_back_in_dollars_after_a_part_was_sold_in_an_earlier_year(tmp_path):
    """The saved list has the average price only in leva, so the draft asks. Without that sale it has nothing to ask."""
    before = [replace(bond(1000, -900, date(2025, 3, 3)), currency="USD"), replace(bond(1000, -1000, date(2025, 4, 3)), currency="USD"), replace(bond(-1000, 950, date(2025, 5, 3)), currency="USD")]
    asked = lambda trades, back: [q for q in texts(later(tmp_path, trades, [replace(bond(-back, back, MAY, repaid=True), currency="USD")], {}, {}, DOLLARS).questions, "bond") if "You had sold a part" in q]
    assert len(asked(before, 1000)) == 1 and not asked(before[:2], 2000)


def test_a_loss_at_the_end_is_not_deducted():
    """Bought for 1,030, 1,000 came back. As a sale the loss of 30 lowers the gain of 100 from another bond: 70 less 10%."""
    records = dict(trades=[bond(1000, -1030), bond(-1000, 1000, MAY, repaid=True), bond(10, -900, symbol="OTHER 5 01/01/30", isin="FR000TESTB04"), bond(-10, 1000, MAY, symbol="OTHER 5 01/01/30", isin="FR000TESTB04")])
    r = run(**records)
    assert tax(r) == (90, 0) and [s.status for s in r.sales] == ["not counted", "taxable"] and change(r, "bond_repaid") == D("-2.70")
    assert tax(run({"bond_repaid": "sale"}, **records)) == (63, 0)


def test_only_an_isin_from_the_eu_or_the_eea_can_be_tax_free():
    income = [paid(100), paid(40, isin="US0000TESTB2", symbol="USTST"), paid(20, isin="XS0000TESTB3", symbol="EURO"), paid(10, isin="", symbol="NAMELESS")]
    r = run(income=income)
    assert tax(r) == (0, 170) and change(r, "bond_interest") == -10
    for its in (r, run({"bond_interest": "exempt"}, income=income)):          # what the ISIN doesn't say is asked
        assert [x.split(" is in the draft")[0] for x in texts(its.questions, "bond")] == ["20 EUR of interest on the bond EURO", "10 EUR of interest on the bond NAMELESS"]
    assert tax(its) == (0, 70) and ["100 EUR of interest on the bond DEMCO" in x for x in texts(its.notes, "bond_interest")] == [True]
    assert "The ISIN doesn&#x27;t prove" in report.as_html(its, RULES) or "The ISIN doesn't prove" in report.as_html(its, RULES)
    assert change(run(income=income[1:]), "bond_interest") is None and len(EEA) == 30


def test_what_was_paid_with_the_price_is_never_income():
    r = run(trades=[bond(1000, -900, interest=D(-12)), bond(-1000, 950, MAY, interest=D(15))])
    assert tax(r) == (45, 15) and texts(r.notes, "bond_accrued") == ["12 EUR of interest that you paid with the price of the bond DEMCO 4 06/30/29. The draft doesn't deduct it"]
    # 950 + 15 - 900 - 12 = 53, less 10% = 47.70. The tax: 6.00 or 4.77.
    assert tax(run({"bond_accrued": "price"}, trades=[bond(1000, -900, interest=D(-12)), bond(-1000, 950, MAY, interest=D(15))])) == (D("47.70"), 0) and change(r, "bond_accrued") == D("-1.23")


def test_interest_that_fits_no_trade_is_asked_about():
    income = [paid(15, "bond_price"), paid(-12, "bond_price", day=MARCH)]
    r = run(income=income)
    assert tax(r) == (0, 15) and not texts(r.questions, "bond")
    r = run({"bond_accrued": "price"}, income=income)
    assert tax(r) == (0, 15) and ["counts it as interest" in x for x in texts(r.questions, "bond")] == [True, False] and "does not deduct it" in texts(r.questions, "bond")[1]


def test_the_interest_finds_its_trade():
    two = [bond(-1000, 950, MAY), bond(-3000, 2850, MAY), bond(-10, 9, MAY, symbol="OTHER", isin="FR000TESTB04"), bond(1000, -900, MAY)]
    found = [Records(trades=two), Records(income=[paid(16, "bond_price"), paid(-5, "bond_price", symbol="ANOTHER NAME", isin=""), paid(7, "bond_price", symbol="ANOTHER NAME", isin=""), paid(3)])]
    bonds.with_prices(found)
    # 16 for 4,000: 4 and 12. Another name can be another bond, also if it's the only purchase of that day.
    assert [t.interest for t in found[0].trades] == [4, 12, 0, 0] and [i.amount for i in found[1].income] == [-5, 7, 3]


def test_a_government_bond_that_you_mark():
    records = dict(trades=[bond(1000, -900), sold := bond(-1000, 950, MAY, venue="IBIS2")])
    asked = run(**records)
    assert tax(asked) == (45, 0) and "The law makes only government bonds tax-free" in texts(asked.questions, "bond")[0]
    r = run(free={sale_id(sold): ("government_bond", PROOF)}, **records)
    assert tax(r) == (0, 0) and r.sales[0].status == "exempt" and PROOF in r.sales[0].reason and not texts(r.questions, "bond")
    assert "doesn't say if the bonds of other governments than the Bulgarian one are tax-free too" in texts(r.questions, "tax-free")[0]
    r = run(free={sale_id(sold): ("government_bond", "")}, **records)          # without a proof it says both
    assert ["other governments" in x for x in texts(r.questions, "tax-free")] == [True, False] and "What proves it?" in texts(r.questions, "tax-free")[1]
    of = [replace(t, isin="BG0000TESTB5") for t in records["trades"]]
    r = run(free={sale_id(of[1]): ("government_bond", PROOF)}, trades=of)
    assert tax(r) == (0, 0) and not texts(r.questions, "tax-free")
    for other, says in ((replace(sold, venue="EUIBSILP"), "A systematic internaliser is not a regulated market"), (replace(sold, kind="stock", sec_type="COMMON"), "The statement doesn't call it a bond"),
                        (replace(sold, repaid=True), "It was paid back at its end")):
        for repaid in ("sale", "interest") if other.repaid else ("interest",):
            r = run({"bond_repaid": repaid}, {sale_id(other): ("government_bond", PROOF)}, trades=[replace(records["trades"][0], kind=other.kind), other])
            assert r.sales[0].status != "exempt" and ("But the mark changes nothing" in texts(r.questions, "tax-free")[0]) and (repaid == "interest" and other.repaid or says in texts(r.questions, "tax-free")[0])
    r = run(free={sale_id(sold): ("tender_offer", PROOF)}, **records)
    assert tax(r) == (45, 0)


def test_a_bond_from_the_saved_list_is_not_missing_from_the_list_of_shares():
    lots = [Lot("DEMCO 4 06/30/29", date(2025, 3, 3), D(1000), D(900), "EUR", "list.csv", isin="DE000TESTB01", platform="Interactive Brokers")]
    own = Holding("DEMCO 4 06/30/29", "DE000TESTB01", "DEMCO 4 06/30/29", D(1000), "EUR", "a.pdf", platform="Interactive Brokers")
    assert texts(run(lots=lots).questions, "holding") and not texts(run(lots=lots, bonds=[own]).questions, "holding") and not run(lots=lots, bonds=[own]).holdings


def test_two_bonds_with_one_name_have_no_isin():
    info = CSV.replace("Financial Instrument Information,Data,Bonds,USTST 2 1/4 09/15/26,USTST 2 1/4 09/15/26,22346", "Financial Instrument Information,Data,Bonds,DEMCO 4 1/2 06/30/29,DEMCO,22346")
    assert {t.isin for t in ibkr_csv.statement(info, 2026, "b.csv").trades if "DEMCO" in t.symbol} == {""}


@pytest.mark.parametrize("old, new, says", [
    ('98.2,98.4,"-19,640"', '98.3,98.4,"-19,640"', "isn't its price of 98.3 for 100"),
    ("FOR USD 1.00000000", "FOR USD 0.90000000", "isn't 0.90000000 USD for each of 3000"),
    ("FOR USD 1.00000000", "FOR EUR 1.00000000", "3000 USD isn't 1.00000000 EUR for each"),
    ('Cash Report,Data,Net Trades (Sales),USD,"3,000","3,000",0,\n', "", r"Trades \(Sales\) in USD add up to 3000")])
def test_a_bond_that_does_not_add_up_is_refused(old, new, says):
    assert CSV.count(old) == 1
    with pytest.raises(UnreadableStatement, match=says):
        ibkr_csv.statement(CSV.replace(old, new), 2026, "b.csv")
    if "98.2" in old:
        with pytest.raises(UnreadableStatement, match="isn't its price of 98.3 for 100"):
            ibkr.trades(REPORT.replace("IBIS2 BUY 12,000 98.2000", "IBIS2 BUY 12,000 98.3"), 2026, "t.pdf")


def test_an_early_end_that_the_app_does_not_know():
    """The money isn't in the draft, so the CSV is refused, and the PDF, whose other rows still count, asks."""
    early = lambda text: text.replace("Bond Maturity FOR", "Full Call / Early Redemption FOR")
    assert early(CSV) != CSV and early(ACTIVITY) != ACTIVITY
    with pytest.raises(UnreadableStatement, match="doesn't know what happened to this bond, so what you got for it would be missing"):
        ibkr_csv.statement(early(CSV), 2026, "b.csv")
    r = ibkr.activity(early(ACTIVITY), 2026, "a.pdf")
    (asked,) = [q for q in r.questions if q.topic == "corporate action"]
    assert "nothing of it is in the draft. If you got money for it, the tax is too low" in asked.text and not any(t.repaid for t in r.trades)


def test_each_line_of_interest_names_its_bond():
    r = run(income=[paid(100), paid(40, isin="US0000TESTB2", symbol="USTST")])
    assert [i["platform"] for i in r.income] == ["Interactive Brokers, DEMCO 4 06/30/29", "Interactive Brokers, USTST"]


def test_interest_that_the_app_does_not_know_is_asked_about():
    for text in (CSV.replace("Bond Coupon Payment (DEMCO", "Bond Something (DEMCO"), CSV.replace("Interest,EUR,641.95", "Interest,EUR,700", 1).replace("Received,EUR,641.95,641.95", "Received,EUR,700,700")):
        r = ibkr_csv.statement(text, 2026, "b.csv")
        assert [q.topic for q in r.questions].count("interest") >= 1 and "None of it is in the draft" in next(q.text for q in r.questions if "interest on bonds" in q.text)
        assert {i.currency for i in r.income if i.code.startswith("bond")} == {"USD"}


def test_a_coupon_that_was_taken_back_is_asked_about():
    r = ibkr_csv.statement(CSV.replace("(DEMCO 4 1/2 06/30/29),675", "(DEMCO 4 1/2 06/30/29),-675").replace("641.95", "-708.05"), 2026, "b.csv")
    assert "675 EUR was taken from you on 2026-06-30 as a coupon" in next(q.text for q in r.questions if q.topic == "interest correction") and 675 not in {abs(i.amount) for i in r.income}


BILLS = samples.text("ibkr-csv/05-treasury-bills")


@pytest.mark.parametrize("choices, sales, interest, credit", [
    # At 2 dollars for a euro. Sales: 101 - 4 x 20.50 = 19 of the share, 1,982 - 6,846 x 2/7 = 26 of the bill, 1,928 - 5,730 / 3 = 18 of the bond. 63 / 2 = 31.50, less 10%.
    # Interest: 5,000 - 6,846 x 5/7 = 110 of the bill at its end, 105 + 70 of coupons, 12.80 that came with the sale. 297.80 / 2.
    # The USA took 31.50 + 21 = 52.50, in euro 26.25, of coupons worth 87.50. The Bulgarian tax on them is 8.75, so no more than that counts.
    ({}, "28.35", "148.90", "8.75"),
    # Within the treaty: 5% of 87.50 = 4.375.
    ({"interest_credit": "treaty"}, "28.35", "148.90", "4.38"),
    # (63 + 110) / 2 less 10%, and 187.80 / 2.
    ({"bond_repaid": "sale"}, "77.85", "93.90", "8.75")])
def test_treasury_bills_and_the_tax_on_a_coupon(draft, choices, sales, interest, credit):  # noqa: F811
    r = draft({"b.csv": ("ibkr-csv", BILLS)}, choices=choices)
    assert tax(r) == (D(sales), D(interest)) and r.totals["foreign_credit"] == D(credit)
    assert [(c["country"], c["income"], c["foreign_tax"]) for c in r.credits] == [("US", D("87.50"), D("26.25"))]
    assert not texts(r.questions, "foreign tax") and not texts(r.questions, "missing purchase") and [h["symbol"] for h in r.holdings] == ["TSTH"]
    assert {x["symbol"]: x["quantity"] for x in r.purchases_left} == {"TSTH": 6, "000TESTTC": 3000, "USTST 3.5 11/15/34": 4000}


def test_tax_on_a_coupon_that_is_tax_free():
    """There is no Bulgarian tax on it that the foreign one could lower."""
    coupon = replace(paid(100), tax=D(10), taxed=D(100), country="DE")
    r = run(income=[coupon])
    assert r.totals["603"] == 100 and r.totals["foreign_credit"] == 10
    r = run(income=[coupon, paid(200, isin="US0000TESTB2", symbol="USTST")], choices={"bond_interest": "exempt"})
    assert r.totals["603"] == 200 and r.totals["foreign_credit"] == 0 and "The 10 EUR withheld abroad can't be subtracted then" in texts(r.notes, "bond_interest")[0]
    (sold,) = texts(run(trades=[bond(1000, -900), replace(bond(-1000, 1000, MAY), repaid=True)], choices={"bond_interest": "exempt"}).notes, "bond_interest")
    assert sold.startswith("100 EUR of interest") and "withheld" not in sold


COUPON = "Bond Coupon Payment (USTST 3 1/2 11/15/34 - US TEST NOTE N/B USTST 3 1/2 11/15/34)"
TAXES = f"Withholding Tax,Data,USD,2026-11-16,{COUPON} - US Tax,-21,\n"


@pytest.mark.parametrize("more, total, taxes, left", [
    # a part is given back later, and counts for the coupon before it
    (f"Withholding Tax,Data,USD,2026-06-30,{COUPON} - US Tax,4.5,\n", "-48", {"105": "27", "70": "21"}, ""),
    (f"Withholding Tax,Data,USD,2026-12-04,{COUPON} - US Tax,21,\n", "-31.5", {"105": "31.5", "70": "0"}, ""),
    # before the first coupon, from two countries, more than the coupon, and of another bond: not clear, so it's a question and not credited
    (f"Withholding Tax,Data,USD,2026-02-20,{COUPON} - US Tax,-7,\n", "-59.5", {"105": "31.5", "70": "21"}, "7.00 USD of tax was withheld on something"),
    (f"Withholding Tax,Data,USD,2026-11-16,{COUPON} - GB Tax,-7,\n", "-59.5", {"105": "31.5", "70": "0"}, "28.00 USD of tax was withheld on something"),
    (f"Withholding Tax,Data,USD,2026-11-16,{COUPON} - US Tax,-49,\n", "-101.5", {"105": "31.5", "70": "0"}, "70.00 USD of tax was withheld on something"),
    (f"Withholding Tax,Data,USD,2026-11-16,{COUPON.replace('/34', '/35')} - US Tax,-7,\n", "-59.5", {"105": "31.5", "70": "21"}, "7.00 USD of tax was withheld on something")])
def test_which_tax_belongs_to_a_coupon(more, total, taxes, left):
    assert TAXES in BILLS
    text = BILLS.replace(TAXES, TAXES + more).replace("Withholding Tax,USD,-52.5,-52.5", f"Withholding Tax,USD,{total},{total}").replace("Withholding Tax,Data,Total,,,-52.5", f"Withholding Tax,Data,Total,,,{total}")
    r = ibkr_csv.statement(text, 2026, "b.csv")
    assert {str(x.amount): x.tax for x in r.income if x.code == "bond"} == {k: D(v) for k, v in taxes.items()}
    asked = [q for q in r.questions if q.topic == "foreign tax"]
    if left:
        assert len(asked) == 1 and left in asked[0].text and f"{more.split(',')[3]}, {more.split(',')[4]}, {more.split(',')[5]}" in asked[0].more
    else:
        assert not asked


def test_more_tax_given_back_than_taken():
    text = BILLS.replace(TAXES, TAXES.replace("-21", "4")).replace("Withholding Tax,USD,-52.5,-52.5", "Withholding Tax,USD,-27.5,-27.5")
    r = ibkr_csv.statement(text, 2026, "b.csv")
    assert [x.tax for x in r.income if x.code == "bond"] == [D("31.5"), 0] and "4.00 USD of tax withheld earlier was given back" in texts(r.questions, "foreign tax")[0]


def test_a_coupon_of_two_accounts_counts_with_all_of_its_tax():
    row = f"Interest,Data,USD,2026-11-16,{COUPON},70\n"
    text = BILLS.replace(row, row + row.replace(",70", ",35")).replace("USD,136.2,136.2", "USD,171.2,171.2").replace(TAXES, TAXES + TAXES.replace("-21", "-10.5")).replace("USD,-52.5,-52.5", "USD,-63,-63")
    r = ibkr_csv.statement(text, 2026, "b.csv")
    assert [(x.amount, x.tax, x.taxed) for x in r.income if x.code == "bond"] == [(105, D("31.5"), 105), (105, D("31.5"), 105)] and not texts(r.questions, "foreign tax")


@pytest.mark.parametrize("old, new, says", [
    ('"-5,000","5,000",0,106.43', '"-5,000","4,990",0,96.43', "4990 USD isn't 1 USD for each of 5000"),
    ("TBILL MATURITY", "TBILL SOMETHING", "doesn't know what happened to this bond")])
def test_a_treasury_bill_that_does_not_add_up_is_refused(old, new, says):
    assert BILLS.count(old) == 1
    with pytest.raises(UnreadableStatement, match=says):
        ibkr_csv.statement(BILLS.replace(old, new), 2026, "b.csv")


def test_an_end_of_a_treasury_bill_that_the_app_does_not_know():
    text = samples.text("ibkr-activity/12-treasury-bills")
    r = ibkr.activity(text.replace("TBILL MATURITY", "TBILL SOMETHING"), 2026, "a.pdf")
    assert "TBILL MATURITY" in text and not r.trades and "what happened to this bond, so nothing of it is in the draft" in texts(r.questions, "corporate action")[0]


def test_the_name_of_who_keeps_the_securities_is_no_part_of_their_type():
    held = "{} - Held with Interactive Brokers (U.K.) Limited carried by{}Interactive Brokers LLC\n"
    assert ibkr.plain(held.format("Bonds", " ") + held.format("Treasury Bills", "\n") + held.format("Stocks", " ") + "TEST LLC\nFutures - Held\n") == "Bonds\nTreasury Bills\nStocks\nTEST LLC\nFutures - Held\n"
    assert ibkr.plain("Stocks - Held with Interactive Brokers (U.K.) Limited\nUSD\nTEST LLC\n") == "Stocks\nUSD\nTEST LLC\n"


def test_the_same_bills_from_two_pdf_files(draft):  # noqa: F811
    """The purchase and the sale are in one file, the end of the bill is in the other: 1,982 - 1,956 = 26 and 5,000 - 4,890 = 110, at 2 dollars for a euro. And a coupon of 105."""
    r = draft({"a.pdf": ("ibkr-activity", samples.text("ibkr-activity/12-treasury-bills")), "t.pdf": ("ibkr-trades", samples.text("ibkr-trades/08-treasury-bills"))})
    assert tax(r) == (D("11.70"), D("107.50")) and not texts(r.questions, "missing purchase")
