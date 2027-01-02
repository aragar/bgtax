"""All names, securities and amounts here are invented."""
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
import samples

from bgtax import guide, report, salary
from bgtax.history import merge
from bgtax.securities import Securities
from bgtax.engine import COUNTRY, Engine, _table, load_rules, segments
from bgtax.model import TIMED, Dividend, Gain, Holding, Income, Lot, Records, Trade, Split
from bgtax.report import as_html
from bgtax.rates import MissingRate, Rates
from bgtax.readers import ibkr_csv

RATES = Rates([dict(date="2026-03-02", base="EUR", quote="USD", units="1", rate="1.25"),
               dict(date="2025-08-09", base="USD", quote="BGN", units="1", rate="1.80")])
DAY = date(2026, 3, 2)


def sale(qty, amount, venue="IBIS", kind="stock", cur="EUR", isin="DE000TEST001", sec_type="COMMON", day=DAY):
    return Trade("Interactive Brokers", "TST", kind, day, day, venue, D(qty), D(amount), cur, "test.pdf", isin, 0, False, sec_type)


def lot(qty, cost, day=date(2020, 1, 2), cur="EUR"):
    return Lot("TST", day, D(qty), D(cost), cur, "old.pdf")


def run(answers=None, employment=None, year=2026, choices=None, reliefs=None, own_health=None, **records):
    """With the alternative of each open point, except that a short sale counts in the year in which you sold, as at the start."""
    return Engine(load_rules(year), RATES, answers, employment, "alternative", {"short_sale_year": "sold", **(choices or {})}, reliefs=reliefs, own_health=own_health).run(Records(**records))


def test_gains_minus_losses_then_ten_percent_costs():
    r = run(trades=[sale(-10, 500, "NYSE", cur="USD")], lots=[lot(10, 100)], gains=[Gain("P2P", D(0), D(100), "EUR", "p")])
    assert r.totals["gains"] == D("300.00")          # 500 USD / 1.25 - 100
    assert (r.totals["net_sales"], r.totals["sale_costs"]) == (200, 20)      # 300 - 100, and 10% of that: two rows of their own in the form
    assert r.totals["taxable_sales"] == D("180.00")  # 200 - 20
    assert r.totals["tax"] == D("18.00")


def test_net_loss_does_not_reduce_other_income():
    r = run(trades=[sale(-1, 10)], lots=[lot(1, 90)], income=[Income("P2P", "603", D(50), "EUR", "p")])
    assert r.totals["net_sales"] == r.totals["sale_costs"] == r.totals["taxable_sales"] == 0 and r.totals["base"] == D(50)


def test_oldest_purchase_is_sold_first():
    r = run(trades=[sale(-5, 100)], lots=[lot(5, 80, date(2021, 1, 4)), lot(5, 20)])
    assert r.sales[0].cost == 20


def test_missing_purchase_is_zero_cost_and_a_question():
    r = run(trades=[sale(-5, 100)], lots=[lot(2, 20)])
    assert r.sales[0].cost == 20 and "no_cost" in r.sales[0].decisions
    assert any(q.topic == "missing purchase" for q in r.questions)


def test_unconfirmed_market_is_taxable_and_shown_both_ways():
    r = run(trades=[sale(-1, 100)], lots=[lot(1, 40)])
    assert r.sales[0].status == "doubtful"
    assert r.totals["taxable_sales"] == D("54.00") and r.if_exempt["taxable_sales"] == 0


@pytest.mark.parametrize("segment,status", [("XETA", "exempt"), ("XETB", "taxable"), ("NOPE", "doubtful")])
def test_confirmed_segment_decides(segment, status):
    r = run({("DE000TEST001", "IBIS"): segment}, trades=[sale(-1, 100)], lots=[lot(1, 40)])
    assert r.sales[0].status == status


@pytest.mark.parametrize("venue,segment,status,reason", [
    ("AEB", "XAMS", "exempt", "XAMS"), ("AEB", "XETA", "doubtful", "XETA is not a segment of Euronext Amsterdam. The app knows XAMS, XAMC"),
    ("GETTEX", "MUNC", "exempt", "MUNC"), ("GETTEX", "MUNA", "doubtful", "The app knows MUNC, MUND"), ("GETTEX", "XETA", "doubtful", "MUNC, MUND"),
    ("IBIS2", "XETU", "exempt", "XETU"), ("IBIS", "MUNC", "doubtful", "The app knows XETA, XETU"), ("SBF", "XETA", "doubtful", "The app knows XPAR, XPMC, ALXP, XMLI"), ("SBF", "XPAR", "exempt", "XPAR"),
    ("EUDARK", "XETA", "doubtful", "The app knows no segment of it"), ("EUIBSILP", "XETA", "taxable", "systematic internaliser")])
def test_a_segment_counts_only_for_its_own_market(venue, segment, status, reason):
    r = run({("DE000TEST001", venue): segment}, trades=[sale(-1, 50, venue)], lots=[lot(1, 10)])
    assert r.sales[0].status == status and reason in r.sales[0].reason
    assert r.totals["taxable_sales"] == (0 if status == "exempt" else 36)
    if status == "doubtful":
        assert ("open ESMA's register" in next(q.text for q in r.questions if q.topic == "market")) == bool(segments(venue))


@pytest.mark.parametrize("venue,segment,status", [("IBIS", "XETS", "exempt"), ("IBIS2", "XETW", "exempt"), ("SBF", "ALXP", "exempt"), ("SBF", "XMLI", "taxable"), ("IBIS", "XETV", "taxable")])
def test_a_sale_on_a_growth_market_is_tax_free_but_not_on_another_trading_facility(venue, segment, status):
    r = run({("DE000TEST001", venue): segment}, trades=[sale(-1, 100, venue)], lots=[lot(1, 40)])
    assert r.sales[0].status == status and r.sales[0].decisions[-1] == {"exempt": "growth_market", "taxable": "taxable_market"}[status]
    assert r.totals["taxable_sales"] == (0 if status == "exempt" else D("54.00"))       # 100 - 40 = 60, less 10% for costs


@pytest.mark.parametrize("change", [dict(kind="option"), dict(sec_type="ETC")])
def test_a_growth_market_frees_only_shares_and_funds(change):
    r = run({("DE000TEST001", "IBIS"): "XETS"}, trades=[sale(-1, 100, **change)], lots=[lot(1, 40)])
    assert r.sales[0].status != "exempt" and r.totals["taxable_sales"] == 54


@pytest.mark.parametrize("day,status", [(date(2024, 11, 22), "doubtful"), (date(2024, 11, 25), "exempt")])
def test_a_segment_doesnt_count_before_the_day_it_was_authorised(day, status):
    r = run({("DE000TEST001", "IBIS"): "XEMI"}, year=2024, trades=[sale(-1, 100, day=day)], lots=[lot(1, 40)])
    assert r.sales[0].status == status and ("only since 2024-11-25" in r.sales[0].reason) == (status == "doubtful")
    assert r.totals["taxable_sales"] == (0 if status == "exempt" else D("105.61"))      # 60 * 1.95583 = 117.35 leva, less 10% for costs


def test_the_question_says_which_segments_are_tax_free():
    text, = about(run(trades=[sale(-1, 100, "SBF")], lots=[lot(1, 40)]), "market")
    assert "Euronext Paris: tax-free on XPAR, XPMC, ALXP and taxed on XMLI." in text and text.endswith("enter the segment under market_segments.")
    text, = about(run(trades=[sale(-1, 100, "AEB")], lots=[lot(1, 40)]), "market")
    assert "Euronext Amsterdam: tax-free on XAMS, XAMC." in text
    text, = about(run(trades=[sale(-1, 100, "EUDARK")], lots=[lot(1, 40)]), "market")
    assert "The actual venue is not disclosed" in text and "ESMA" not in text
    text, = about(run(trades=[sale(-1, 100, "BVME")], lots=[lot(1, 40)]), "market")
    assert "taxed on MTAH, BGEM, ETLX. MTAH opens at 18:00 in Milan" in text and "only if you made all your sales of the share on this market before that hour. If one was later, they all stay taxed, because one answer counts for all of them. Counted as taxable" in text


@pytest.mark.parametrize("venue,free,taxed", [
    ("AEB", "XAMC", None), ("SBF", "XPMC", "XMLI"), ("FWB", "FRAU FRAS", "FRAB"), ("SWB", "STUA STUE", "STUB"), ("BVME", "MTAA EXGM", "MTAH"), ("BVME.ETF", "ETFP MIVX", "ETLX"), ("BM", "XMAD GROW", "XLAT"),
    ("BVL", "XLIS ALXL", "ENXL"), ("ENEXT.BE", "XBRU ALXB", "TNLB"), ("ISED", "XMSM XESM", "XEYE"), ("OSE", "XOSL MERK", None), ("SFB", "XSTO SSME", "FNSE"), ("HEX", "XHEL FSME", "FNFI"),
    ("CPH", "XCSE DSME", "FNDK"), ("N.TALLINN", "XTAL", "FNEE"), ("N.RIGA", "XRIS", "FNLV"), ("N.VILNIUS", "XLIT", "FNLT"), ("WSE", "XWAR XNCO", "XGLO"), ("VSE", "WBAH WBDP", "WBDM"), ("PRA", "XPRA", "XPRM"),
    ("BUX", "XBUD", "XTND")])
def test_each_market_has_its_tax_free_and_its_taxed_segments(venue, free, taxed):
    def taxable(segment, currency="EUR"):
        r = run({("DE000TEST001", venue): segment} if segment else None, trades=[sale(-1, 100, venue, day=DAY if currency == "USD" else date(2026, 12, 1), cur=currency)], lots=[lot(1, 40)])
        assert bool(about(r, "market")) == (not segment)
        return r.totals["taxable_sales"]
    assert taxable(None) == 54 and [taxable(s) for s in free.split()] == [0] * len(free.split())        # 100 - 40 = 60, less 10% for costs
    assert not taxed or taxable(taxed) == 54
    assert taxable(None, "USD") == 36 and taxable(free.split()[0], "USD") == 0                          # 100 / 1.25 - 40 = 40. A share traded in dollars there can be tax-free too


@pytest.mark.parametrize("year,words", [(2023, "на пазар за растеж в страната или в държава – членка на ЕС"), (2024, "на пазар за растеж в страната или в държава – членка на ЕС"),
                                        (2025, "на пазар за растеж в страната или в държава – членка на ЕС"), (2026, "извършени на регулиран пазар и/или на пазар за растеж")])
def test_each_year_quotes_its_own_rule_for_growth_markets(year, words):
    rules = load_rules(year)
    r = run({("DE000TEST001", "IBIS"): "XETS"}, year=year, trades=[sale(-1, 100, day=date(year, 3, 2))], lots=[lot(1, 40)])
    assert r.sales[0].status == "exempt" and words in rules["decisions"]["growth_market"]["quote"] and words in as_html(r, rules)
    assert rules["decisions"]["growth_market"]["basis"] == ("law" if year == 2026 else "ruling")


def test_the_register_table_has_a_kind_and_a_day_for_every_segment():
    rows = _table("mics.csv")
    assert len({m["mic"] for m in rows}) == len(rows) and {m["status"] for m in rows} == {"regulated", "growth", "not_regulated"}
    assert sorted(m["mic"] for m in rows if m["status"] == "growth") == ("ALXB ALXL ALXP DNIS DSME ENAX EXGM FNIS FRAS FRAW FSME GBUL GROW LISE MERK MNIS NSME SPDK SPEU SPFI SPNO SPSD SSME "
                                                                         "WBDP WMTF XEMI XESM XETS XETW XNCO XSAT XZAP").split()
    assert sorted(m["mic"] for m in rows if m["status"] == "regulated") == (
        "DCSE DHEL DMAD DSTO ESTO ETFP FRAA FRAU MCSE MHEL MIVX MSTO MTAA MUNA MUNC PHEL STUA STUC STUE WBAH WBMA WETP XAMC XAMS XBAR XBIL XBRU XBUD XCSE XEMA XETA XETU XGRM XHEL XLIS XLIT XMAD XMSM XOAS XOSL XPAR XPMC "
        "XPRA XRIS XSTO XTAL XWAR").split()
    assert all(date.fromisoformat(m["since"]) <= date.fromisoformat(m["checked"]) for m in rows)


def test_every_segment_is_in_the_register_table_and_every_market_is_there_once():
    known, venues = {m["mic"] for m in _table("mics.csv")}, _table("venues.csv")
    assert {s for v in venues for s in segments(v["code"])} <= known
    assert len({v["code"] for v in venues}) == len(venues) and not any(segments(v["code"]) for v in venues if v["status"] != "mixed")


@pytest.mark.parametrize("change,status", [(dict(kind="option"), "taxable"), (dict(sec_type="ETC"), "doubtful"),
                                           (dict(venue="EUDARK"), "doubtful"), (dict(venue="EUIBSILP"), "taxable")])
def test_never_exempt_without_proof(change, status):
    r = run({("DE000TEST001", "IBIS"): "XETA"}, trades=[sale(-1, 100, **change)], lots=[lot(1, 40)])
    assert r.sales[0].status == status


def test_dividend_credit_is_capped_at_bulgarian_tax():
    d = lambda tax: Dividend("TST", "US0000TEST01", "Test Inc", DAY, D(100), D(tax), "EUR", "d")
    row = run(dividends=[d(10)]).dividends[0]
    assert (row["allowed_credit"], row["credit"], row["due"], row["method"]) == (5, 5, 0, "1")
    row = run(dividends=[d(2)]).dividends[0]
    assert (row["allowed_credit"], row["credit"], row["due"]) == (5, 2, 3)
    row = run(dividends=[d(0)]).dividends[0]
    assert (row["credit"], row["due"], row["method"]) == (0, 5, "3")


def test_holding_needs_matching_purchases():
    h = Holding("TST", "IE000TEST001", "Test Fund", D(10), "EUR", "s")
    ok = run(holdings=[h], lots=[Lot("TST", DAY, D(10), D(50), "EUR", "o")])
    assert ok.holdings[0]["country"] == "Ирландия" and not ok.questions
    assert run(holdings=[h]).questions[0].topic == "holding"


def test_discount_and_rounding():
    r = run(employment=dict(taxable="1000", tax_withheld="50.00"), income=[Income("P2P", "603", D("99.99"), "EUR", "p")])
    assert r.totals["left_to_pay"] == D("60.00") and r.totals["discount"] == D("3.00") and r.totals["due"] == 57
    assert run(employment=dict(taxable="1000000")).totals["discount"] == D("255.65")
    assert run(employment=dict(taxable="100", tax_withheld="90")).totals["discount"] == 0


def test_reliefs_come_off_before_the_tax():
    """30,000 of salary less 5,000 for a child: 25,000 taxed, so 2,500, and the employer withheld all of it."""
    salary = dict(taxable="30000", tax_withheld="2500")
    with_it, without = run(employment=salary, reliefs={"amount": "5e3"}), run(employment=salary)
    t = with_it.totals
    assert (t["base"], t["reliefs"], t["after_reliefs"], t["tax"], t["left_to_pay"], t["due"]) == (30000, 5000, 25000, 2500, 0, 0)
    assert (without.totals["tax"], without.totals["left_to_pay"]) == (3000, 500)
    html = report.as_html(with_it, load_rules(2026))
    assert "Tax reliefs, from Appendix 10" in html and "5000.00" in html and "Relief for paying without cash" not in html and "Tax reliefs" not in report.as_html(without, load_rules(2026))
    more = run(employment=dict(taxable="4000", tax_withheld="150"), reliefs={"amount": "5000"}).totals          # the form asks for zero, not for less
    assert (more["after_reliefs"], more["tax"], more["left_to_pay"], more["due"]) == (0, 0, -150, -150)


@pytest.mark.parametrize("year, salary, off", [(2026, 30000, "30.00"), (2026, 600000, "255.65"), (2025, 600000, "500")])
def test_the_relief_for_paying_without_cash(year, salary, off):
    """1% of the tax on the salary: 30 of 3,000. Of 60,000 it would be 600, but 500 leva is the most."""
    t = run(year=year, employment=dict(taxable=str(salary)), reliefs={"paid_without_cash": True}).totals
    assert t["without_cash"] == D(off) and t["tax"] == salary / 10 and t["left_to_pay"] == t["tax"] - D(off)


def test_reliefs_and_other_tax():
    """Interest of 100 with 10 withheld abroad, and a salary of 1,000. A relief of 1,060 leaves 40 taxed, so 4 of tax, and only 4 of the 10 can be subtracted."""
    income = [Income("P2P", "603", D(100), "EUR", "p", tax=D(10), taxed=D(100), country="LV")]
    r = run(choices={"interest_credit": "full"}, employment=dict(taxable="1000"), income=income, reliefs={"amount": "1060"})
    assert (r.totals["tax"], r.totals["foreign_credit"], r.totals["left_to_pay"]) == (4, 4, 0)
    assert [q.text[:39] for q in r.questions if q.topic == "reliefs"] == ["Your reliefs leave only 4.00 EUR of tax"]
    two = [Income("P2P", "603", D("0.15"), "EUR", "p", tax=D("0.02"), taxed=D("0.15"), country=c) for c in ("LV", "EE")]          # 0.02 each of 0.03 in all: rounding, no relief
    assert not [q for q in run(choices={"interest_credit": "full"}, income=two).questions if q.topic == "reliefs"]
    enough = run(choices={"interest_credit": "full"}, employment=dict(taxable="1000"), income=income, reliefs={"amount": "1000"})
    assert enough.totals["left_to_pay"] == 0 and not enough.questions         # 100 taxed, so 10 of tax


def test_your_own_health_contributions():
    """Interest of 1,000 less 30 paid in advance and 50 at the end: 920 taxed, so 92. A gain of 500, less 10% for costs and 36 of contributions: 414, so 41.40."""
    income = [Income("P2P", "603", D(1000), "EUR", "p")]
    gains = [Gain("P2P", D(500), D(0), "EUR", "p")]
    own = dict(sales_final="36", income_advance="30", income_final="50")
    t = run(income=income, own_health=dict(income_advance="30", income_final="50")).totals
    assert (t["603"], t["income_health"], t["income_base"], t["base"], t["tax"]) == (1000, 80, 920, 920, 92)
    r = run(income=income, gains=gains, own_health=own)
    assert (r.totals["taxable_sales"], r.totals["sales_base"], r.totals["base"], r.totals["tax"]) == (450, 414, 1334, D("133.40"))
    html, none = report.as_html(r, load_rules(2026)), report.as_html(run(income=income, gains=gains), load_rules(2026))
    assert "Appendix 5, part II: your own health contributions" in html and "Appendix 6, part II: your own health contributions" in html and "your own health contributions" not in none
    assert not [q for q in r.questions if q.topic.startswith("own health")]


def test_own_health_contributions_above_the_income():
    """The contributions on interest don't lower the salary: 1,000 of salary and nothing left of the interest is 100 of tax."""
    r = run(employment=dict(taxable="1000"), income=[Income("P2P", "603", D(50), "EUR", "p")], own_health=dict(income_final="80", sales_final="5"))
    assert (r.totals["income_base"], r.totals["sales_base"], r.totals["base"], r.totals["tax"]) == (0, 0, 1000, 100)
    assert [(q.topic, q.text.split(" of your own")[0]) for q in r.questions if q.topic.startswith("own health, ")] == [("own health, sales", "You entered 5.00 EUR"), ("own health, income", "You entered 80.00 EUR")]


def test_own_health_contributions_lower_the_credit_too():
    """Interest of 100 with 10 withheld abroad, and 300 of other interest. 36 of tax after 40 of contributions. All 40 on the interest from abroad: 60 of it is taxed, so 6 of the 10 can be subtracted.
    Or 10% of each: 90 of it is taxed, so 9 of the 10."""
    income = [Income("P2P", "603", D(100), "EUR", "p", tax=D(10), taxed=D(100), country="LV"), Income("Other", "603", D(300), "EUR", "o")]
    for chosen, credit, left in (("abroad", 6, 30), ("share", 9, 27)):
        r = run(choices={"interest_credit": "full", "own_health_credit": chosen}, income=income, own_health=dict(income_final="40"))
        assert (r.credits[0]["bulgarian_tax"], r.credits[0]["credit"], r.totals["tax"], r.totals["left_to_pay"]) == (credit, credit, 36, left)
        assert [(p["other"], p["tax_change"]) for p in r.open_points if p["name"] == "own_health_credit"] == [("share", -3) if chosen == "abroad" else ("abroad", 3)]
    assert Engine(load_rules(2026), RATES).choices["own_health_credit"] == "abroad"
    without = run(choices={"interest_credit": "full"}, income=income, own_health=dict(sales_final="0"))
    assert (without.credits[0]["credit"], without.totals["left_to_pay"]) == (10, 30) and "own_health_credit" not in [p["name"] for p in without.open_points]


def test_the_split_of_own_health_contributions_shows_without_a_change_in_tax():
    """5 withheld of the interest of 100 are below both limits, 6 and 9. The tax is 36 less 5 either way, but Appendix 9 has the limit in column 9."""
    income = [Income("P2P", "603", D(100), "EUR", "p", tax=D(5), taxed=D(100), country="LV"), Income("Other", "603", D(300), "EUR", "o")]
    r = run(choices={"own_health_credit": "abroad"}, income=income, own_health=dict(income_final="40"))
    assert (r.totals["left_to_pay"], r.credits[0]["bulgarian_tax"], [(p["other"], p["tax_change"]) for p in r.open_points if p["name"] == "own_health_credit"]) == (31, 6, [("share", 0)])


def test_own_health_contributions_and_two_countries():
    """Latvia: 100 with 10 withheld. Estonia: 300 with 30. Lithuania withheld nothing, so its 50 takes no part. 80 of contributions are 20% of the 400: 80 and 240 are taxed, so 8 and 24 can be subtracted."""
    income = [Income("P2P", "603", D(x), "EUR", "p", tax=D(tax), taxed=D(x), country=c) for x, tax, c in ((100, 10, "LV"), (300, 30, "EE"), (50, 0, "LT"))]
    r = run(choices={"interest_credit": "full", "own_health_credit": "abroad"}, income=income, own_health=dict(income_final="80"))
    assert {c["country"]: c["credit"] for c in r.credits} == {"LV": 8, "EE": 24}
    assert [c["credit"] for c in run(choices={"interest_credit": "full", "own_health_credit": "abroad"}, income=income, own_health=dict(income_final="500")).credits] == [0, 0]


def test_interest_that_was_corrected_below_zero_has_no_credit():
    """100 with 20 withheld in Ireland, and 150 taken off by hand: -50 has no Bulgarian tax, so nothing is subtracted. The other 300 owe 25 of tax for the 250 that are left.
    Latvia's 100 still has its own 10: of 1,000 less 80 of contributions, 80 come off its interest alone, so 2 of it."""
    irish = [Income("P2P", "603", D(100), "EUR", "p", tax=D(20), taxed=D(100), country="IE"), Income("P2P", "603", D(-150), "EUR", "typed", country="IE")]
    r = run(choices={"interest_credit": "full"}, income=[*irish, Income("Other", "603", D(300), "EUR", "o")])
    assert (r.credits[0]["bulgarian_tax"], r.credits[0]["credit"], r.totals["foreign_credit"], r.totals["tax"], r.totals["left_to_pay"]) == (0, 0, 0, 25, 25)
    latvian = Income("P2P", "603", D(100), "EUR", "p", tax=D(10), taxed=D(100), country="LV")
    r = run(choices={"interest_credit": "full", "own_health_credit": "abroad"}, income=[*irish, latvian, Income("Other", "603", D(900), "EUR", "o")], own_health=dict(income_final="80"))
    assert {c["country"]: c["credit"] for c in r.credits} == {"IE": 0, "LV": 2}


def test_the_draft_says_when_the_rows_for_tax_abroad_add_up_to_more_than_counts():
    """100 with 10 withheld abroad, and 60 of other interest taken off by hand: 40 are taxed, so 4 of the 10 are subtracted."""
    income = [Income("P2P", "603", D(100), "EUR", "p", tax=D(10), taxed=D(100), country="LV")]
    says = "These rows add up to 10.00, but all your income has only 4.00 of tax left. So the draft subtracts 4.00."
    r = run(choices={"interest_credit": "full"}, income=[*income, Income("Other", "603", D(-60), "EUR", "typed")])
    assert (r.totals["foreign_credit"], r.totals["left_to_pay"]) == (4, 0) and says in as_html(r, load_rules(2026))
    assert "These rows add up to" not in as_html(run(choices={"interest_credit": "full"}, income=income), load_rules(2026))


def test_own_health_contributions_next_to_a_salary():
    asks = lambda **more: [q.topic for q in run(income=[Income("P2P", "603", D(1000), "EUR", "p")], **more).questions if q.topic.startswith("own health")]
    assert asks(employment=dict(taxable="1000"), own_health=dict(income_final="80")) == ["own health"] and not asks(employment=dict(taxable="1000")) and not asks(own_health=dict(income_final="80"))


def test_own_health_contributions_are_whole_cents():
    """10.005 is 10.01, each on its own, so that the rows of the form add up."""
    assert salary.own_health(dict(sales_advance="10.005", sales_final="10.005", income_final="0.004")) == {"sales": (D("10.01"), D("10.01")), "income": (0, 0)}


@pytest.mark.parametrize("wrong", [dict(sales="5"), dict(sales_final="-5"), dict(sales_final="5,000"), dict(income_final="nan"), dict(income_advance="inf"), [], "5"])
def test_own_health_contributions_that_are_not_clear(wrong):
    with pytest.raises(ValueError, match="Under .own_health., write sales_advance"):
        salary.own_health(wrong)


def test_what_a_choice_costs_counts_the_reliefs():
    """1,000 from a fund as interest: 100 of tax less 1 for paying without cash. As a dividend it's 50, and no relief comes off that."""
    fund = [Income("Fund", "fund", D(1000), "EUR", "f")]
    change = lambda **reliefs: next(p["tax_change"] for p in run(choices={"fund_income": "603"}, income=fund, reliefs=reliefs).open_points if p["name"] == "fund_income")
    assert (change(), change(paid_without_cash=True), change(amount="1000")) == (-50, -49, 50)


def test_rates_use_last_published_day_and_never_guess():
    assert RATES.convert(D(125), "USD", date(2026, 3, 4), "EUR") == 100
    assert RATES.convert(D(10), "USD", date(2025, 8, 9), "BGN") == pytest.approx(D(18))
    assert RATES.convert(D(1), "EUR", DAY, "BGN") == D("1.95583")
    with pytest.raises(MissingRate):
        RATES.convert(D(1), "USD", date(2026, 6, 1), "EUR")


@pytest.mark.parametrize("rows", [dict(trades=[sale(3, -30, day=date(2025, 12, 31))]), dict(income=[Income("P2P", "603", D(1), "EUR", "test.pdf", date(2025, 12, 31))]),
                                  dict(dividends=[Dividend("TST", "US0000TEST01", "Test Inc", date(2025, 12, 31), D(1), D(0), "EUR", "test.pdf")])], ids=lambda x: [*x][0])
def test_a_row_of_another_year_never_counts(rows):
    with pytest.raises(ValueError, match="test.pdf: (TST|P2P) on 2025-12-31 belongs in the return for 2025, not 2026"):
        run(**rows)


def test_half_a_cent_is_rounded_up_everywhere():
    """3 of 6 shares that cost 2.01, so 1.005, are sold for 1.145. Rounding to the even cent would show 1.14 and 1.00."""
    r = run(trades=[sale(-3, "1.145")], lots=[lot(6, "2.01")])
    assert (r.totals["sale_price"], r.totals["cost"], r.totals["net_sales"]) == (D("1.15"), D("1.01"), D("0.14"))
    assert "<td class=n>1.15</td><td class=n>1.01</td><td class=n>0.14</td>" in as_html(r, load_rules(2026))


def test_every_decision_used_has_an_explanation_and_the_page_is_escaped():
    for year in (2023, 2024, 2025, 2026):
        rules = load_rules(year)
        r = run(year=year, trades=[sale(-1, 100, day=date(year, 8, 9))], lots=[lot(1, 40)],
                income=[Income("<b>x", "606", D(1), "EUR", "p")], dividends=[Dividend("T", "US0000TEST01", "T", date(year, 8, 9), D(1), D(0), "EUR", "d")])
        page = report.as_html(r, rules)
        assert "&lt;b&gt;x" in page and "<b>x" not in page
        assert all(d["explain"] and d["article"] and (d["quote"] or d["note"]) for d in rules["decisions"].values())
        report.as_json(r, rules)


def test_average_price():
    lots = [lot(5, 20), lot(5, 80, date(2021, 1, 4))]
    r = run(choices={"lots": "average"}, trades=[sale(-5, 100, "NYSE", cur="EUR")], lots=lots)
    assert r.sales[0].cost == 50 and [p["name"] for p in r.open_points] == ["lots"]


def test_what_was_paid_counts_once_over_several_sales():
    """At the average price, the costs of all sales and of the shares that are left add up to what was paid."""
    lots = [lot(1000, 10000), lot(3000, 37500, date(2021, 1, 4))]
    trades = [sale(-700, 9000, day=date(2026, 3, 2)), sale(1000, -20000, day=date(2026, 4, 6)), sale(-333, 5000, day=date(2026, 5, 4)), sale(-1, 20, day=date(2026, 6, 1))]
    held = Holding("TST", "DE000TEST001", "Test", D(3966), "EUR", "s.pdf")
    r = run(choices={"lots": "average", "shares_left": "spread"}, trades=trades, lots=lots, holdings=[held])
    assert abs(sum(s.cost for s in r.sales) + sum(h["cost_base"] for h in r.holdings) - 67500) <= D("0.02")
    assert sum(h["quantity"] for h in r.holdings) == 3966 and not [q for q in r.questions if q.topic == "holding"]
    assert run(choices={"lots": "average", "shares_left": "spread"}, trades=[sale(-4000, 9000)], lots=lots, holdings=[]).sales[0].cost == 47500


@pytest.mark.parametrize("bought, sold, left", [(("0.404", "2.5221", "1.8685", "0.0001"), "4.5533", "0.2414"), (("1",) * 5, "4.9997", "0.0003")])
def test_fractions_never_leave_a_row_below_zero(bought, sold, left):
    lots = [lot(q, 100, date(2020 + n, 1, 2)) for n, q in enumerate(bought)]
    r = run(choices={"lots": "average", "shares_left": "spread"}, trades=[sale("-" + sold, 900)], lots=lots, holdings=[Holding("TST", "DE000TEST001", "Test", D(left), "EUR", "s.pdf")])
    assert all(h["quantity"] > 0 for h in r.holdings) and sum(h["quantity"] for h in r.holdings) == D(left)
    assert not [q for q in r.questions if q.topic == "holding"]


def test_a_part_of_a_share_is_not_rounded_before_a_split():
    """One of 3 shares is sold, so 2/3 of each purchase is left, and 15 new ones for 1 make 10 of that. From 0.6668 and 0.6666 they would be 10.002 and 9.999."""
    its = [lot(1, 10 * n, date(2020, 1, n)) for n in (1, 2, 3)]
    split = Split(date(2026, 6, 1), ("DE000TEST001", "TST"), ("DE000TEST001", "TST"), D(15), D(1), D(2), D(30), "s.pdf")
    r = run(choices={"lots": "average", "shares_left": "spread"}, trades=[sale(-1, 30)], lots=its, splits=[split], holdings=owned(30))
    assert [h["quantity"] for h in r.holdings] == [10, 10, 10]
    r = run(choices={"lots": "average", "shares_left": "spread"}, trades=[sale(-1, 30)], lots=its, holdings=owned(2))         # the split can come next year
    left = [x["quantity"] for x in r.purchases_left]
    assert sum(left) == 2 and all(abs(x * 15 - 10) < D("0.000001") for x in left)


FIRST, LATER = lot(1000, 10000), lot(3000, 37500, date(2021, 1, 4))


def owned(n):
    return [Holding("TST", "DE000TEST001", "Test", D(n), "EUR", "s.pdf")]


def test_the_list_of_shares_left_is_a_choice():
    """A return starts with the oldest sold first. The helper `run` takes the other way."""
    assert all(Engine(load_rules(year), RATES).choices["shares_left"] == "oldest" for year in (2023, 2024, 2025, 2026))
    r = run(choices={"lots": "average"}, trades=[sale(-800, 9000)], lots=[FIRST, LATER], holdings=owned(3200))
    assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(800, 8000), (2400, 30000)]
    point = next(p for p in r.open_points if p["name"] == "shares_left")
    assert (point["chosen"], point["other"], point["tax_change"]) == ("spread", "oldest", 0)
    [x] = point["lists"]
    assert [[p["in"][o][:2] for o in ("spread", "oldest")] for p in x["purchases"]] == [[(800, 8000), (200, 2000)], [(2400, 30000), (3000, 37500)]]
    assert x["total"] == {"spread": 38000, "oldest": 39500}
    asked = lambda **k: "shares_left" in {p["name"] for p in run(choices=k.pop("choices", {"lots": "average"}), **k).open_points}
    assert not asked(trades=[sale(-800, 9000)], lots=[FIRST], holdings=owned(200))                        # one purchase
    assert not asked(trades=[sale(-4000, 9000)], lots=[FIRST, LATER])                                     # nothing left
    assert not asked(lots=[FIRST, LATER], holdings=owned(4000))                                           # nothing sold
    assert not asked(choices={"lots": "fifo"}, trades=[sale(-800, 9000)], lots=[FIRST, LATER], holdings=owned(3200))


@pytest.mark.parametrize("next_lots", ["average", "fifo"])
@pytest.mark.parametrize("left", ["spread", "oldest"])
@pytest.mark.parametrize("lots", ["average", "fifo"])
def test_nothing_is_deducted_twice_over_two_years(lots, left, next_lots):
    one = run(year=2025, choices={"lots": lots, "shares_left": left}, trades=[sale(-800, 9000, day=date(2025, 3, 3))], lots=[FIRST, LATER], holdings=owned(3200))
    file = [Lot(p["symbol"], p["acquired"], p["quantity"], p["cost"], p["currency"], p["source"], p["deductible"], p["deductible_currency"], p["isin"]) for p in one.purchases_left]
    two = run(choices={"lots": next_lots, "shares_left": left}, trades=[sale(-1200, 9000), sale(-2000, 9000, day=date(2026, 6, 1))], lots=file)
    assert abs(one.sales[0].cost / D("1.95583") + sum(s.cost for s in two.sales) - 47500) < D("0.01")     # the first year is in leva
    assert [(h["quantity"], h["cost"]) for h in run(lots=file, holdings=owned(3200)).holdings] == [(h["quantity"], h["cost"]) for h in one.holdings]


def test_last_years_file_works_under_a_new_isin_or_a_new_ticker():
    for symbol, isin in (("TST", "DE000TEST002"), ("NEW", "DE000TEST001")):
        found = Records(lots=[Lot("TST", date(2020, 1, 2), D(5), D(50), "EUR", "s", D(40), "EUR", "DE000TEST001")], holdings=[Holding(symbol, isin, "Test", D(5), "EUR", "s")])
        r = run(**vars(found) | {"key": Securities(found, {("DE000TEST001", "DE000TEST002"): True})})
        assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(5, 50)] and not r.questions
        assert [(p["symbol"], p["isin"], p["deductible"]) for p in r.purchases_left] == [(symbol, isin, 40)]


def test_only_securities_that_differ_are_compared():
    other, gone = Lot("OTH", date(2020, 1, 2), D("10.5"), D(50), "EUR", "s"), replace(sale("-0.5", 9), symbol="OTH", isin="")      # 10 and 10.0 shares left
    r = run(choices={"lots": "average"}, trades=[sale(-800, 9000), gone], lots=[FIRST, LATER, other], holdings=[*owned(3200), Holding("OTH", "", "Other", D(10), "EUR", "s", country="DE")])
    assert [x["name"] for p in r.open_points if p["name"] == "shares_left" for x in p["lists"]] == ["Test"]


def test_a_sale_after_the_shares_became_nothing_is_a_missing_purchase():
    split = Split(date(2026, 2, 2), ("DE000TEST001", "TST"), ("DE000TEST001", "TST"), D(1), D(10), D(5), D(0), "s.pdf")
    r = run(choices={"lots": "average"}, trades=[sale(-1, 10)], lots=[lot(2, 20), lot(3, 30)], splits=[split])
    assert [q for q in r.questions if q.topic == "missing purchase"]


def test_rate_date_choice():
    t = Trade("Interactive Brokers", "TST", "option", date(2026, 3, 2), date(2026, 3, 3), "NYSE", D(-1), D(100), "USD", "t")
    rates = Rates([dict(date="2026-03-02", base="EUR", quote="USD", units="1", rate="1.25"),
                   dict(date="2026-03-03", base="EUR", quote="USD", units="1", rate="1.00")])
    for choice, proceeds in (("trade", 80), ("settled", 100)):
        r = Engine(load_rules(2026), rates, choices={"rate_date": choice}).run(Records(trades=[t]))
        assert r.sales[0].proceeds == proceeds


@pytest.mark.parametrize("choice", ["trade", "settled"])
def test_a_trade_that_is_settled_in_the_next_year_counts_on_its_own_day(choice):
    """Bought at 1.25 on 29 December, 100 USD are 80 EUR. Sold at 1.60 on the 30th, half of them for 80 USD bring 50. Both were settled in January, at 1.00."""
    rates = Rates([dict(date=day, base="EUR", quote="USD", units="1", rate=rate) for day, rate in (("2026-12-29", "1.25"), ("2026-12-30", "1.60"), ("2027-01-04", "1.00"))])
    trades = [replace(sale(q, amount, cur="USD", day=date(2026, 12, day)), settled=date(2027, 1, 4)) for q, amount, day in ((2, -100, 29), (-1, 80, 30))]
    r = Engine(load_rules(2026), rates, choices={"rate_date": choice}).run(Records(trades=trades, holdings=[Holding("TST", "DE000TEST001", "Test", D(1), "USD", "s")]))
    assert [(s.day, s.proceeds, s.cost) for s in r.sales] == [(date(2026, 12, 30), 50, 40)]
    assert [(h["acquired"], h["cost_base"]) for h in r.holdings] == [(date(2026, 12, 29), 40)] and [x["acquired"] for x in r.purchases_left] == [date(2026, 12, 29)]
    said = about(r, "year end")
    assert ["counts it on 2026-12-30, for the year and for the exchange rate" in x for x in said if "was sold on" in x] == [choice == "settled"]
    assert ["you didn't own it yet on 31 December" in x for x in said if "was bought on" in x] == [True] * (choice == "settled")


def test_a_purchase_settled_in_the_next_year_that_was_sold_again_is_no_question():
    trades = [replace(sale(q, amount, day=date(2026, 12, day)), settled=date(2027, 1, 4)) for q, amount, day in ((1, -50, 29), (-1, 80, 30))]
    assert ["was sold on" in x for x in about(run(choices={"rate_date": "settled"}, trades=trades), "year end")] == [True]


def test_the_question_about_a_late_purchase_follows_the_shares():
    """After a split with a new ISIN the shares are still those of 29 December. Oldest first, the first purchase of the 30th is sold and only the second one is left."""
    late = lambda q, amount, day, settled=date(2027, 1, 4): replace(sale(q, amount, day=date(2026, 12, day)), settled=settled)
    ask = lambda choices={}, **records: [x for x in about(run(choices={"rate_date": "settled", **choices}, **records), "year end") if "was bought on" in x]
    renamed = Split(date(2026, 12, 31), ("DE000TEST001", "TST"), ("DE000TEST002", "TSN"), D(2), D(1), D(4), D(8), "s")
    assert len(ask(trades=[late(4, -40, 29)], splits=[renamed])) == 1
    assert ask({"lots": "fifo"}, trades=[late(4, -40, 30), late(4, -80, 30, date(2026, 12, 30)), late(-4, 50, 31, date(2026, 12, 31))]) == []


@pytest.mark.parametrize("choice", ["trade", "settled"])
def test_a_buy_back_that_is_settled_in_the_next_year_says_which_day_counts(choice):
    trades = [replace(sale(-1, 80, day=date(2026, 12, 29)), role="open"), replace(sale(1, -50, day=date(2026, 12, 30)), role="close", settled=date(2027, 1, 4))]
    text, = about(run(choices={"rate_date": choice}, trades=trades), "year end")
    assert "was bought back on 2026-12-30" in text and ("counts it on 2026-12-30, for the year and for the exchange rate" in text) == (choice == "settled")


def test_expired_option_and_other_open_points():
    t = Trade("Interactive Brokers", "OPT", "option", DAY, DAY, "", D(-1), D(0), "EUR", "t", expired=True)
    records = dict(trades=[t], lots=[Lot("OPT", DAY, D(1), D(200), "EUR", "o")], gains=[Gain("P2P", D(100), D(40), "EUR", "p")],
                   income=[Income("P2P", "accrued", D(30), "EUR", "p"), Income("F", "fund", D(1000), "EUR", "f", isin="IE000TEST001")])
    r = Engine(load_rules(2026), RATES).run(Records(**records))
    # 508 is the start for sold loans, a dividend for the fund, 5% of 1000, and interest that was only added doesn't count
    assert (r.totals["gains"], r.totals["losses"], r.totals["606"], r.totals["603"], r.totals["dividend_tax_due"]) == (100, 40, 0, 0, 50)
    said = report.risks(r, load_rules(2026))["fund_income"]             # as interest it would be 10%, so 50 more
    assert "confirmed that this is a dividend" in said and "you pay 50.00 EUR more" in said and ">The summary of the ruling.</a>" in said
    r = Engine(load_rules(2026), RATES, policy="cautious").run(Records(**records))
    assert (r.totals["gains"], r.totals["losses"], r.totals["606"]) == (0, 0, 100)
    r = Engine(load_rules(2026), RATES, policy="alternative", choices={"fund_income": "8143"}).run(Records(**records))
    assert (r.totals["losses"], r.totals["606"], r.totals["603"], r.totals["dividend_tax_due"]) == (240, 0, 0, 50)
    assert [d["decision"][-1] for d in r.dividends] == ["fund_income"]       # the draft says why it can be a dividend


@pytest.mark.parametrize("year, code", [(2023, "8141"), (2024, "8141"), (2025, "8141"), (2026, "8143")])
def test_the_code_of_dividends_is_the_one_in_the_form_of_that_year(year, code):
    """Appendix 8, part III. The form for 2026 gave dividends a new code, and kept 8142 for liquidation shares. Cash of a fund counts as a dividend unless you choose interest."""
    rules = load_rules(year)
    day, currency = date(year, 5, 4), rules["currency"]
    pay = [Dividend("TST", "DE000TEST001", "T", day, D(100), D(0), currency, "d"), Dividend("OLD", "DE000TEST002", "O", day, D(60), D(0), currency, "d", True)]
    records = Records(dividends=pay, income=[Income("F", "fund", D(40), currency, "f.pdf", day)], lots=[Lot("OLD", day, D(10), D(20), currency, "o", isin="DE000TEST002")])
    r = Engine(rules, RATES, choices={"liquidating_payment": "liquidation", "fund_income": code}).run(records)
    assert {d["payer"]: d["code"] for d in r.dividends} == {"T": code, "O": "8142", "F": code} and r.totals["603"] == 0
    assert set(rules["choices"]["fund_income"]["options"]) == {"603", code}
    with pytest.raises(ValueError, match=f"Unknown choice fund_income = 508. For {year} it can be 603 or {code}"):
        Engine(rules, RATES, choices={"fund_income": "508"})
    # An answer from before the form for 2026 was out has the code for 2025. It still counts. The other way round there is no such answer.
    if year == 2026:
        assert Engine(rules, RATES, choices={"fund_income": "8141"}).choices["fund_income"] == "8143"
    else:
        with pytest.raises(ValueError, match="Unknown choice fund_income = 8143"):
            Engine(rules, RATES, choices={"fund_income": "8143"})


@pytest.mark.parametrize("year, sales, tax", [(2023, 60, 6), (2024, 54, D("5.40")), (2025, 54, D("5.40")), (2026, 54, D("5.40"))])
def test_sold_loans_are_sales_of_a_financial_asset(year, sales, tax):
    """Gains of 100 less losses of 40, and since 2024 less 10% costs. Under 606 all 100 are taxed. The platform prints no prices, so the app asks for them."""
    rules = load_rules(year)
    gains = [Gain("P2P", D(100), D(40), rules["currency"], "p.pdf")]
    r = Engine(rules, RATES).run(Records(gains=gains))
    assert (r.totals["sale_price"], r.totals["cost"], r.totals["taxable_sales"], r.totals["606"], r.totals["tax"]) == (100, 40, sales, 0, tax)
    assert [(p["other"], p["tax_change"]) for p in r.open_points if p["name"] == "p2p_gains"] == [("606", 10 - tax)]
    asked, = [q for q in r.questions if q.topic == "loan prices"]
    assert "The form asks for the real totals" in asked.text and "Check there that the loans were sold" in asked.text and f"gains (100 {rules['currency']}) and losses (40 {rules['currency']})" in asked.text
    r = Engine(rules, RATES, choices={"p2p_gains": "606"}).run(Records(gains=gains))
    assert (r.totals["taxable_sales"], r.totals["606"], r.totals["tax"]) == (0, 100, 10) and not [q for q in r.questions if q.topic == "loan prices"]
    none = Engine(rules, RATES).run(Records(gains=[Gain("P2P", D(0), D(0), "EUR", "p.pdf")]))
    assert not none.questions and "sold loans" not in as_html(none, rules).split("<h2>Totals</h2>")[1]


def test_the_draft_lists_sold_loans_under_sales():
    """A loss on its own is listed too, with the reason for the code."""
    rules = load_rules(2026)
    gains = [Gain("P2P", D(100), D(40), "EUR", "p.pdf"), Gain("Other", D(0), D(7), "EUR", "o.pdf")]
    r = Engine(rules, RATES).run(Records(gains=gains))
    sales = as_html(r, rules).split("<h2>Sales</h2>")[1].split("<h2>")[0]
    assert "<span translate=no>P2P</span>, sold loans</td><td>whole year</td><td></td><td class=n>100.00</td><td class=n>40.00</td><td class=n>60.00</td>" in sales
    assert "<span translate=no>Other</span>, sold loans" in sales and "<td class=n>-7.00</td>" in sales and "o.pdf" in sales
    assert "In that table, 508 is the code for other financial assets" in sales and "gains and losses, not prices" in sales
    assert len([q for q in r.questions if q.topic == "loan prices"]) == 2
    other = as_html(Engine(rules, RATES, choices={"p2p_gains": "606"}).run(Records(gains=gains)), rules)
    assert "sold loans</td>" not in other and "P2P, sales of loans" in other


def test_losses_from_sold_loans_count_against_other_sales():
    """150 for shares that cost 50, less 40 lost on loans: 60, less 10%. A loss that is left over doesn't lower the interest."""
    r = run(trades=[sale(-1, 150)], lots=[lot(1, 50)], gains=[Gain("P2P", D(0), D(40), "EUR", "p")], choices={"p2p_gains": "508"})
    assert r.totals["taxable_sales"] == 54
    r = run(income=[Income("P2P", "603", D(50), "EUR", "p")], gains=[Gain("P2P", D(5), D(40), "EUR", "p")], choices={"p2p_gains": "508"})
    assert r.totals["taxable_sales"] == 0 and r.totals["base"] == 50


@pytest.mark.parametrize("code", ["508", "606"])
def test_gains_in_another_currency_have_no_day(code):
    rates = Rates([dict(date="2026-12-31", base="EUR", quote="USD", units="1", rate="1.25")])
    r = Engine(load_rules(2026), rates, choices={"p2p_gains": code}).run(Records(gains=[Gain("P2P", D(125), D(0), "USD", "p")]))
    assert r.totals["base"] == (90 if code == "508" else 100) and any(q.topic == "rate" and "31 December" in q.text for q in r.questions)
    r = Engine(load_rules(2026), rates, choices={"p2p_gains": code}).run(Records(gains=[Gain("P2P", D(0), D(125), "USD", "p")]))
    assert any(q.topic == "rate" for q in r.questions) == (code == "508")       # losses aren't converted under 606


@pytest.mark.parametrize("code, tax", [("8143", 5), ("603", 10)])
def test_what_a_fund_paid_in_another_currency_has_no_day(code, tax):
    # 125 USD at 1.25 are 100 EUR: 5% as a dividend, 10% as interest.
    rates = Rates([dict(date=day, base="EUR", quote="USD", units="1", rate=rate) for day, rate in ((str(DAY), "2"), ("2026-12-31", "1.25"))])
    for on, currency, asked in ((None, "USD", 1), (None, "EUR", 0), (DAY, "USD", 0)):
        r = Engine(load_rules(2026), rates, choices={"fund_income": code}).run(Records(income=[Income("F", "fund", D(125), currency, "f", on, isin="IE000TEST001")]))
        assert sum("so the rate of 31 December is used" in q.text for q in r.questions) == asked
        assert on or currency == "EUR" or r.totals["dividend_tax_due"] + r.totals["tax"] == tax


def test_unknown_choice_is_refused():
    with pytest.raises(ValueError):
        run(choices={"lots": "lifo"})


def test_sale_over_new_year_is_a_question():
    t = Trade("Interactive Brokers", "TST", "option", date(2026, 12, 31), date(2027, 1, 4), "NYSE", D(-1), D(100), "EUR", "t")
    assert "year end" in [q.topic for q in run(trades=[t]).questions]


def test_market_question_names_the_isin_and_the_register():
    text = next(q.text for q in run(trades=[sale(-1, 10, "IBIS")]).questions if q.topic == "market")
    assert "ESMA" in text and "(" in text


def test_liquidating_payment_and_the_delisting_that_follows():
    gone = Trade("Interactive Brokers", "TST", "stock", date(2026, 9, 1), date(2026, 9, 1), "", D(-10), D(0), "EUR", "t", "DE000TEST001", delisted=True)
    pay = [Dividend("TST", "DE000TEST001", "T", DAY, D(60), D(0), "EUR", "d", True), Dividend("TST", "DE000TEST001", "T", DAY, D(60), D(0), "EUR", "d", True)]
    records = dict(trades=[gone], lots=[lot(10, 100)], dividends=pay)
    r = Engine(load_rules(2026), RATES).run(Records(**records))
    assert (r.totals["losses"], r.totals["dividend_tax_due"], r.dividends[0]["code"]) == (0, 6, "8143")        # 5% of 120
    assert {(p["name"], p["other"]) for p in r.open_points} >= {("liquidating_payment", "liquidation"), ("delisted", "loss")}
    r = Engine(load_rules(2026), RATES, choices={"liquidating_payment": "liquidation", "delisted": "loss"}).run(Records(**records))
    assert (r.dividends[0]["code"], r.dividends[0]["cost"], r.totals["dividend_tax_due"]) == ("8142", 100, 1)   # 5% of 120 - 100
    assert r.totals["losses"] == 0                  # the purchase price was already used
    r = Engine(load_rules(2026), RATES, choices={"delisted": "loss"}).run(Records(**records))
    assert r.totals["losses"] == 100


def test_costs_on_sales_start_in_2024():
    for year, taxable in ((2023, 50), (2024, 45)):
        r = run(year=year, trades=[sale(-1, 100, "NYSE", kind="option", cur="BGN", day=date(year, 8, 9))], lots=[lot(1, 50, cur="BGN")])
        assert r.totals["taxable_sales"] == taxable and r.currency == "BGN"
        assert ("Appendix 5, table 2: costs, 10% of gains minus losses" in report.figures(r, load_rules(year))) == ("table 2: costs" in report.figures(r, load_rules(year))) == (year == 2024)      # the form for 2023 has no such row


def test_a_split_keeps_the_price_paid():
    split = Split(date(2026, 5, 1), ("US0000TEST01", "OLD.OLD"), ("US0000TEST19", "OLD"), D(1), D(10), D(100), D(10), "a")
    for symbol, quantity in (("OLD", 100), ("OLD.OLD", 100), ("OLD", 10)):           # entered under either name, or already in new shares
        lots = [Lot(symbol, date(2024, 1, 5), D(quantity), D(500), "EUR", "s")]
        held = Holding("OLD", "US0000TEST19", "OLD CORP", D(6), "EUR", "a")
        gone = Trade("Interactive Brokers", "OLD", "stock", date(2026, 8, 3), date(2026, 8, 4), "NYSE", D(-4), D(300), "EUR", "t", "US0000TEST19", 1)
        for choice in ("average", "fifo"):
            r = Engine(load_rules(2026), RATES, choices={"lots": choice}).run(Records(trades=[gone], lots=lots, holdings=[held], splits=[split]))
            assert (r.sales[0].cost, r.holdings[0]["quantity"], r.holdings[0]["cost"]) == (200, 6, 300)
            assert r.holdings[0]["acquired"] == date(2024, 1, 5) and "holding" not in [q.topic for q in r.questions]
    before = Trade("Interactive Brokers", "OLD.OLD", "stock", date(2026, 4, 1), date(2026, 4, 2), "NYSE", D(-50), D(300), "EUR", "t", "US0000TEST01", 1)
    r = Engine(load_rules(2026), RATES).run(Records(trades=[before], lots=[Lot("OLD.OLD", date(2024, 1, 5), D(100), D(500), "EUR", "s")],
                                                    holdings=[Holding("OLD", "US0000TEST19", "OLD CORP", D(5), "EUR", "a")], splits=[replace(split, before=D(50), after=D(5))]))
    assert (r.sales[0].cost, r.holdings[0]["quantity"], r.holdings[0]["cost"]) == (250, 5, 250)
    r = Engine(load_rules(2026), RATES).run(Records(lots=[Lot("OLD", date(2024, 1, 5), D(105), D(500), "EUR", "s")], splits=[replace(split, before=D(105))],
                                                    holdings=[Holding("OLD", "US0000TEST19", "OLD CORP", D(10), "EUR", "a")]))
    assert (round(r.holdings[0]["quantity"], 8), r.holdings[0]["cost"]) == (10, D("476.19"))       # 500 x 10 / 10.5


def opens(q, amount, day, role="open", **k):
    return replace(sale(q, amount, "NYSE", day=day), role=role, **k)


MARCH, MAY = date(2026, 3, 2), date(2026, 5, 4)


def about(r, topic="short sale"):
    return [q.text for q in r.questions if q.topic == topic]


@pytest.mark.parametrize("lots", ["average", "fifo"])
def test_a_short_sale_is_matched_with_the_purchase_that_closes_it(lots):
    for paid, gains, losses in ((800, 200, 0), (1300, 0, 300)):
        r = run(choices={"lots": lots}, trades=[opens(-10, 1000, MARCH), opens(10, -paid, MAY, "close")])
        assert (r.totals["gains"], r.totals["losses"]) == (gains, losses) and not r.purchases_left and not about(r) and not about(r, "missing purchase")
        assert [(m["day"], m["quantity"], m["amount"]) for m in r.sales[0].matches] == [(MAY, 10, paid)]
    # The first sale is bought back first.
    r = run(choices={"lots": lots}, trades=[opens(-10, 1000, MARCH), opens(-10, 500, date(2026, 4, 1)), opens(15, -900, MAY, "close")])
    assert [s.cost for s in r.sales] == [600, 300] and about(r)[0].startswith("5 TST, sold short on 2026-04-01")


def test_a_short_sale_in_dollars_uses_the_rate_of_each_day():
    rates = Rates([dict(date=d, base="EUR", quote="USD", units="1", rate=x) for d, x in (("2026-03-02", "1.25"), ("2026-05-04", "1.40"))])
    trades = [replace(opens(-10, 1000, MARCH), currency="USD"), replace(opens(10, -700, MAY, "close"), currency="USD", source="closing.pdf")]
    r = Engine(load_rules(2026), rates).run(Records(trades=trades))
    assert (r.sales[0].proceeds, r.sales[0].cost) == (800, 500) and r.sales[0].sources == ["closing.pdf", "test.pdf"]


def test_a_short_sale_is_closed_only_on_the_same_platform():
    r = run(trades=[opens(-10, 1000, MARCH), replace(opens(10, -800, MAY, "close"), platform="Other")])
    assert r.totals["gains"] == 1000 and len(about(r)) == 2


def test_a_purchase_that_closes_before_a_new_short_sale_on_the_same_day():
    r = run(trades=[opens(10, -800, MAY, "close", seq=TIMED), opens(-10, 1000, MAY, seq=2 * TIMED)], holdings=[Holding("TST", "DE000TEST001", "Test", D(-10), "EUR", "s")])
    assert r.totals["gains"] == 1000 and [x.split(" ")[2] for x in about(r)] == ["bought", "sold"] and not about(r, "same day")


def test_a_day_with_trades_that_close_and_open():
    """Such trades keep the order of their times."""
    day = lambda *found: [opens(q, a, MAY, role, seq=n * TIMED) for n, (q, a, role) in enumerate(found, 1)]
    r = run(trades=day((10, -800, "close"), (5, -400, "open"), (-15, 1500, "both")))
    assert r.totals["gains"] == 1100 and "bought on 2026-05-04 for 800 EUR" in about(r)[0] and about(r)[-1].startswith("10 TST, sold short")
    r = run(trades=[opens(-10, 1000, MARCH), *day((15, -1200, "both"), (-5, 450, "close"))])
    assert r.totals["gains"] == 250 and not r.purchases_left and not about(r) and not about(r, "missing purchase")


def test_short_positions_on_two_platforms():
    held = Holding("TST", "DE000TEST001", "Test", D(-10), "EUR", "s")
    r = run(trades=[opens(-10, 1000, MARCH), replace(opens(-10, 1000, MARCH), platform="Other")], holdings=[held, held])
    assert len(about(r)) == 2 and not [x for x in about(r) if "The statement shows" in x]


def test_a_split_while_two_platforms_hold_a_short_position():
    """Each buys back twice as many: 1000 - 800 and 480 - 240."""
    split = Split(date(2026, 4, 1), ("DE000TEST001", "TST"), ("DE000TEST001", "TST"), D(2), D(1), D(0), D(0), "s")
    here, there = [opens(-10, 1000, MARCH), opens(20, -800, MAY, "close")], [replace(x, platform="Other") for x in (opens(-4, 480, MARCH), opens(8, -240, MAY, "close"))]
    r = run(trades=[*here, *there], splits=[split])
    assert r.totals["gains"] == 440 and not about(r) and not r.purchases_left


def test_short_positions_on_two_platforms_that_the_trades_do_not_explain():
    held = Holding("TST", "DE000TEST001", "Test", D(-10), "EUR", "s")
    only, = [q for q in run(trades=[opens(-10, 1000, MARCH), replace(opens(-7, 700, MARCH), platform="Other")], holdings=[held, replace(held, source="o")]).questions if "The statement shows" in q.text]
    assert only.text.startswith("The statement shows 20 TST sold short on 31 December, but the trades on file leave 17 open.") and only.source == "s, o"


def test_short_positions_that_the_trades_do_not_explain():
    r = run(holdings=[Holding("TST", "DE000TEST001", "Test", D(-10), "EUR", "s")])
    assert "shows 10 TST sold short on 31 December, but the trades on file leave 0 open" in about(r)[0]
    r = run(trades=[opens(15, -1200, MARCH, "both"), sale(-5, 450, day=MAY)])
    assert "The purchase of 15 TST" in about(r)[0]


def test_a_short_sale_bought_back_around_new_year():
    r = run(trades=[opens(-10, 1000, MARCH), replace(opens(10, -800, date(2026, 12, 30), "close"), settled=date(2027, 1, 4))])
    assert "bought back on 2026-12-30" in about(r, "year end")[0]


def test_a_short_sale_still_open_on_31_december():
    r = run(trades=[opens(-10, 1000, MARCH), opens(4, -320, MAY, "close")], holdings=[Holding("TST", "DE000TEST001", "Test", D(-6), "EUR", "s")])
    assert r.totals["gains"] == 680 and "no_cost" in r.sales[0].decisions and not r.holdings and not r.purchases_left
    assert [q.topic for q in r.questions] == ["short sale", "market"] and about(r)[0].startswith("6 TST, sold short on 2026-03-02, was still open on 31 December")


def test_the_purchase_that_closes_last_years_short_sale_is_not_a_holding():
    r = run(trades=[opens(10, -800, MAY, "close")])
    assert not r.purchases_left and not r.sales and about(r)[0].startswith("10 TST, bought on 2026-05-04 for 800 EUR")


def test_written_options():
    option = dict(symbol="OPT", isin="", kind="option")
    r = run(trades=[opens(-1, 100, MARCH, **option), opens(1, -300, MAY, "close", **option)])
    assert (r.totals["gains"], r.totals["losses"]) == (0, 200) and not r.purchases_left and not r.questions
    r = run(trades=[opens(-1, 100, MARCH, **option), opens(1, 0, MAY, "close", expired=True, **option)])      # expired: the premium is the gain
    assert r.totals["gains"] == 100 and not r.questions
    assert "written on" in about(run(trades=[opens(-1, 100, MARCH, **option)]))[0]


def both_years(choices, first, second, **more):
    """The draft of 2026 with these trades, and that of the next year with their statement as an earlier document."""
    engine = lambda year: Engine(load_rules(2026) | dict(year=year), RATES, choices=choices)
    return engine(2026).run(Records(trades=first)), engine(2027).run(merge(Records(trades=second, **more), [Records(trades=first)], [], None, 2027, engine(2027)))


def test_a_short_sale_over_the_end_of_the_year_counts_once_in_either_reading():
    # Sold 10 for 1000. 4 were bought back for 320 in the same year, the other 6 for 450 in the next: 400 - 320 = 80 and 600 - 450 = 150.
    first, later = [opens(-10, 1000, MARCH), opens(4, -320, MAY, "close")], [opens(6, -450, date(2027, 2, 1), "close", source="next.pdf")]
    one, two = both_years(dict(short_sale_year="closed"), first, later)
    assert (one.totals["gains"], two.totals["gains"], two.sales[0].day, two.sales[0].quantity, two.sales[0].sources) == (80, 150, MARCH, 6, ["next.pdf", "test.pdf"])
    assert [(s.quantity, s.proceeds, s.cost, s.status) for s in one.sales] == [(4, 400, 320, "doubtful"), (6, 600, 0, "not counted")]
    assert "6 TST, sold short on 2026-03-02, was still open on 31 December. The draft leaves the sale out" in about(one)[0] and "Then choose “the year in which you sold”" in about(two)[0]
    # In its own year: 1000 - 320 = 680, and next year nothing. The other reading would add 150 to the gains there, so 150 x 0.9 x 10% = 13.50 to the tax.
    one, two = both_years({}, first, later)
    assert (one.totals["gains"], two.totals["gains"], two.sales) == (680, 0, []) and "If that return left the sale out, choose “the year in which you close it”" in about(two)[0]
    # This year the other reading takes off 600, so 600 x 0.9 x 10% = 54.
    assert [[(p["other"], p["tax_change"]) for p in r.open_points if p["name"] == "short_sale_year"] for r in (one, two)] == [[("closed", -54)], [("closed", D("13.50"))]]


def test_a_short_sale_closed_next_year_in_parts_after_a_split():
    # 6 sold for 600 became 12. 8 of them, so 4 old ones, were bought back for 300: 400 - 300. The last 4 are still open.
    split = Split(date(2027, 1, 11), ("DE000TEST001", "TST"), ("DE000TEST001", "TST"), D(2), D(1), D(0), D(0), "s")
    _, two = both_years(dict(short_sale_year="closed"), [opens(-6, 600, MARCH)], [opens(8, -300, date(2027, 2, 1), "close")], splits=[split])
    assert [(s.quantity, s.proceeds, s.cost) for s in two.sales] == [(4, 400, 300)] and [q for _, q, _ in two.short_left] == [4]


def test_a_sale_that_closes_and_opens_over_the_end_of_the_year():
    # 10 sold for 1000. 4 were owned and had cost 40, so 400 - 40 counts this year. The 6 sold short were bought back for 480 in the next: 600 - 480.
    lots, first, later = [lot(4, 40)], [opens(-10, 1000, MARCH, "both")], [opens(6, -480, date(2027, 2, 1), "close")]
    engine = lambda year: Engine(load_rules(2026) | dict(year=year), RATES, choices=dict(short_sale_year="closed"))
    one, two = engine(2026).run(Records(lots=lots, trades=first)), engine(2027).run(Records(lots=lots, earlier=first, trades=later))
    assert (one.totals["gains"], two.totals["gains"]) == (360, 120)


def test_an_option_that_was_used():
    """A call and a put that were bought, and a put and a call that were written, all for 100 shares each. One dollar is 0.80 euro on every day."""
    rates = Rates([dict(date=f"2026-{m:02d}-{d:02d}", base="EUR", quote="USD", units="1", rate="1.25") for m in range(1, 13) for d in range(1, 29)])
    records = lambda: ibkr_csv.statement(samples.text("ibkr-csv/03-options-that-were-used"), 2026, "a.csv")
    draft = lambda choice: Engine(load_rules(2026), rates, choices=dict(used_option=choice)).run(records())
    # The shares, in dollars: XYZ cost 5000 + 10500 for 300, so 100 of them cost 5166.67 and were sold for 6000. ABC cost 1230 and was sold for 12000.
    # The options: 210 and 30 were paid, 120 and 70 were received. So 833.33 + 10770 + 190 = 11793.33, which is 9434.67 euro.
    r = draft("no_loss")
    assert (r.totals["gains"], r.totals["losses"], r.purchases_left[0]["deductible"]) == (D("9434.67"), 0, D("8266.6667"))
    assert [(s.symbol, s.cost, s.reason) for s in r.sales if s.status == "not counted"] == [("XYZ 19JUN26 50 C", 168, "The option was used. That is neither a sale nor an exchange"),
                                                                                       ("ABC 16OCT26 40 P", 24, "The option was used. That is neither a sale nor an exchange")]
    # A loss of 240 dollars is 192 euro, and 192 x 0.9 x 10% = 17.28. As a part of the price, the gains are 144 lower (below), and 144 x 0.9 x 10% = 12.96.
    assert {p["other"]: p["tax_change"] for p in r.open_points if p["name"] == "used_option"} == {"loss": D("-17.28"), "price": D("-12.96")}
    r = draft("loss")
    assert (r.totals["gains"], r.totals["losses"], r.purchases_left[0]["deductible"]) == (D("9434.67"), 192, D("8266.6667"))
    # XYZ cost 5000 + 210 + 10500 - 120 = 15590 for 300, so 5196.67 for 100, sold for 6000 + 70: 873.33. ABC was sold for 12000 - 30: 10740.
    # Together 11613.33, which is 9290.67 euro. The 200 that are left cost 10393.33, which is 8314.67 euro.
    r = draft("price")
    assert (r.totals["gains"], r.totals["losses"], r.purchases_left[0]["deductible"], r.purchases_left[0]["cost"]) == (D("9290.67"), 0, D("8314.6667"), 10500)
    assert len([s for s in r.sales if s.status == "not counted"]) == 4 and not about(r)


STRIKE = "TST at 50, bought"


def test_the_premium_of_an_option_that_was_used_in_the_next_year():
    # A put written for 100 in 2026, assigned in 2027: 10 shares for 500. They are sold for 700 in the same year.
    put, bought = dict(symbol="PUT", isin="", kind="option"), date(2027, 2, 1)
    first = [opens(-1, 100, MAY, **put)]
    later = [opens(1, 0, bought, "close", used=STRIKE, **put), opens(10, -500, bought, used=STRIKE), opens(-10, 700, date(2027, 3, 1), "close")]
    gains = lambda **choices: tuple(r.totals["gains"] for r in both_years(choices, first, later))
    assert gains() == gains(used_option="price") == (100, 200)           # the premium counted when the option was sold, so it can't lower the price of the shares too
    assert gains(short_sale_year="closed") == (0, 300) == gains(short_sale_year="closed", used_option="price")         # 100 + 200 apart, or 700 - (500 - 100)
    assert "1 PUT, sold on 2026-05-04, ended on 2027-02-01 without a payment. The sale is not in the draft" in about(both_years({}, first, later)[1])[0]
    # The same shares sold a year later: with the premium in their price it's still open.
    kept = lambda **choices: both_years(choices, first, later[:2])[1]
    assert (kept(short_sale_year="closed").totals["gains"], kept(short_sale_year="closed").purchases_left[0]["deductible"]) == (100, 500)
    r = kept(short_sale_year="closed", used_option="price")
    assert (r.totals["gains"], r.purchases_left[0]["deductible"]) == (0, 400) and "counts its premium in the price of the shares now" in about(r)[0]


@pytest.mark.parametrize("lots", ["average", "fifo"])
def test_a_call_that_was_used_in_an_earlier_year(lots):
    # Bought for 60, used for 10 shares at 50, so with the premium they cost 560. Sold a year later for 700.
    call = dict(symbol="CALL", isin="", kind="option")
    first = [opens(1, -60, MARCH, **call), opens(-1, 0, MAY, "close", used=STRIKE, **call), opens(10, -500, MAY, used=STRIKE)]
    for choice, one_loses, two_gains in (("no_loss", 0, 200), ("loss", 60, 200), ("price", 0, 140)):
        one, two = both_years(dict(used_option=choice, lots=lots), first, [opens(-10, 700, date(2027, 3, 1), "close")])
        assert (one.totals["losses"], two.totals["gains"]) == (one_loses, two_gains), choice
    # The shares are still there, so the tax is the same in both readings, but not what they deduct later. That has to be said too.
    one, _ = both_years(dict(lots=lots), first, [])
    assert [(p["other"], p["tax_change"]) for p in one.open_points if p["name"] == "used_option"] == [("loss", 0), ("price", 0)]


def test_the_premium_counts_by_itself_if_the_purchase_is_not_in_the_draft():
    # 10 sold short for 700 in 2026, which is all counted then. In 2027 a put written for 100 brings 10 at 50, and they close it: only the 100 are left to count.
    put, used = dict(symbol="PUT", isin="", kind="option"), date(2027, 4, 1)
    later = [opens(-1, 100, date(2027, 2, 1), **put), opens(1, 0, used, "close", used=STRIKE, **put), opens(10, -500, used, "close", used=STRIKE)]
    for choice in ("no_loss", "loss", "price"):
        gains = lambda **choices: [r.totals["gains"] for r in both_years(dict(used_option=choice) | choices, [opens(-10, 700, MARCH)], later)]
        assert gains() == [700, 100] and gains(short_sale_year="closed") == [0, 300], choice            # 700 - 500 + 100
    # What you paid for a call isn't deducted, like the purchase itself, and that is said.
    call = [replace(t, symbol="CALL", quantity=-t.quantity, amount=t.amount and D(-60), role=role) if t.kind == "option" else t for t, role in zip(later, ("open", "close", ""))]
    two = both_years(dict(used_option="price"), [opens(-10, 700, MARCH)], call)[1]
    assert (two.totals["gains"], two.totals["losses"]) == (0, 0) and "this purchase was never deducted. What you paid for the option isn't deducted either." in about(two)[0]
    # Without the sale on file it's the same. If only 6 of the 10 close a sale, 60 count now and 40 make the other 4 cheaper: 4 x 50 - 40.
    r = both_years(dict(used_option="price"), [], later)[1]
    assert r.totals["gains"] == 100 and "this purchase was never deducted. What you got for the option counts by itself" in about(r)[0]
    r = both_years(dict(used_option="price"), [opens(-6, 420, MARCH)], [*later[:2], replace(later[2], role="both")])[1]
    assert (r.totals["gains"], [(x["quantity"], x["deductible"]) for x in r.purchases_left]) == (60, [(4, 160)])
    assert [(s.symbol, s.quantity, s.proceeds, s.status) for s in r.sales] == [("PUT", D("0.4"), 40, "not counted"), ("PUT", D("0.6"), 60, "taxable")]


def test_the_premium_counts_in_the_average_of_the_whole_day():
    # 10 owned for 300. A call for 60 brings 10 more at 50 on the day on which 10 are sold for 700, before that: (300 + 560) / 20 = 43 for each.
    call = dict(symbol="CALL", isin="", kind="option")
    trades = [opens(1, -60, MARCH, **call), opens(-10, 700, MAY, "close", seq=TIMED), opens(-1, 0, MAY, "close", used=STRIKE, seq=2 * TIMED, **call), opens(10, -500, MAY, used=STRIKE, seq=2 * TIMED)]
    for day, cost, left in (("date", 430, 430), ("time", 300, 560)):
        r = run(lots=[lot(10, 300)], trades=trades, choices=dict(used_option="price", same_day=day, lots="average"))
        assert (r.totals["cost"], sum(x["deductible"] for x in r.purchases_left)) == (cost, left), day
    # 5 are sold before it and 5 after it, and then 10 are bought for 640: (300 + 560 + 640) / 30 = 50 for each of the 10.
    trades = [trades[0], opens(-5, 350, MAY, "close", seq=TIMED), *trades[2:], opens(-5, 350, MAY, "close", seq=3 * TIMED), opens(10, -640, MAY, seq=4 * TIMED)]
    r = run(lots=[lot(10, 300)], trades=trades, choices=dict(used_option="price", same_day="date", lots="average"))
    assert r.totals["cost"] == 500 and round(sum(x["deductible"] for x in r.purchases_left), 2) == 1000


def test_a_rate_that_only_another_choice_needs_does_not_stop_the_draft():
    # Sold short in dollars in 2025, for which there is no rate. Only the year in which it's closed needs it.
    dollars, before = dict(currency="USD"), date(2025, 3, 3)
    records = lambda: Records(earlier=[opens(-10, 700, before, **dollars)], trades=[opens(10, -500, MARCH, "close", **dollars)])
    r = Engine(load_rules(2026), RATES).run(records())
    assert r.totals["gains"] == 0 and [q.text for q in r.questions if q.topic == "rate"] == ["Year of a short sale or a written option that is open at the end of the year: the draft can't show the tax with “the year in which you close it”. No BNB rate for USD on 2025-03-03."]
    with pytest.raises(MissingRate):
        Engine(load_rules(2026), RATES, choices=dict(short_sale_year="closed")).run(records())


def test_an_option_whose_shares_are_partly_gone():
    # Two calls for 60 each are used on one day. The first 10 shares are sold right away, so next year only the other 10 matter: they cost 500 + 60.
    call = dict(symbol="CALL", isin="", kind="option")
    first = [opens(2, -120, MARCH, **call), *(opens(-1, 0, MAY, "close", used=STRIKE, seq=n * TIMED, **call) for n in (1, 3)), opens(10, -500, MAY, used=STRIKE, seq=TIMED), opens(-10, 600, MAY, "close", seq=2 * TIMED), opens(10, -500, MAY, used=STRIKE, seq=3 * TIMED)]
    one, two = both_years(dict(used_option="price"), first, [opens(-10, 700, date(2027, 3, 1), "close")])
    assert (one.totals["gains"], two.totals["gains"]) == (40, 140)


def test_a_rate_that_only_one_of_three_readings_needs():
    # A put in dollars was used in 2025, before the first rate on file. Only its premium in the price of the shares needs that rate. A call for 60 was used in 2026, so its loss would save 60 x 0.9 x 10%.
    old, call, dollars = date(2025, 6, 2), dict(symbol="CALL", isin="", kind="option"), dict(currency="USD")
    put = dict(symbol="PUT", isin="", kind="option", **dollars)
    earlier = [opens(-1, 100, old, **put), opens(1, 0, old, "close", used=STRIKE, **put), opens(10, -500, old, used=STRIKE)]
    trades = [opens(1, -60, MARCH, **call), opens(-1, 0, MARCH, "close", used="ABC at 9, bought", **call), opens(-10, 700, MARCH, "close")]
    for choice, others in (("no_loss", {"loss": D("-5.40"), "price": None}), ("loss", {"no_loss": D("5.40"), "price": None})):
        r = run(earlier=earlier, trades=trades, choices=dict(used_option=choice))
        assert {p["other"]: p["tax_change"] for p in r.open_points if p["name"] == "used_option"} == others and "No BNB rate for USD on 2025-06-02." in about(r, "rate")[0]
        assert "not known" in as_html(r, load_rules(2026))


def test_shares_from_an_option_that_close_a_short_sale():
    # 10 sold short for 700. A call for 60 brings 10 at 50: 700 - 500, less 60 if the premium is a part of the price.
    call = dict(symbol="CALL", isin="", kind="option")
    trades = [opens(-10, 700, MARCH), opens(1, -60, MARCH, **call), opens(-1, 0, MAY, "close", used=STRIKE, **call), opens(10, -500, MAY, "close", used=STRIKE)]
    assert [run(trades=trades, choices=dict(used_option=c)).totals["gains"] for c in ("no_loss", "price")] == [200, 140]


def test_an_option_that_was_used_without_its_shares():
    call = dict(symbol="CALL", isin="", kind="option")
    trades = [opens(1, -60, MARCH, **call), opens(-1, 0, MAY, "close", used=STRIKE, **call)]
    r = run(trades=trades, choices=dict(used_option="price"))
    assert "1 CALL was used on 2026-05-04, but no document shows the shares" in about(r)[0] and (r.totals["gains"], r.totals["losses"]) == (0, 0)
    r = run(trades=[opens(10, -500, MAY, used=STRIKE)], choices=dict(used_option="price"))
    assert "10 TST were bought on 2026-05-04 with an option that was used, but no document shows that option" in about(r)[0]
    # The shares on another day or at another price aren't its shares, and a payment in cash is an ordinary sale.
    assert about(run(trades=[*trades, opens(10, -500, date(2026, 5, 5), used=STRIKE)], choices=dict(used_option="price")))
    paid = [trades[0], opens(-1, 90, MAY, "close", used=STRIKE, **call)]
    r = run(trades=paid, choices=dict(used_option="no_loss"))
    assert r.totals["gains"] == 30 and not about(r)
    r = run(trades=[*paid, opens(10, -500, MAY, used=STRIKE)], choices=dict(used_option="price"))
    assert r.totals["gains"] == 30 and r.purchases_left[0]["deductible"] == 500


def test_a_sale_through_an_option_next_to_an_ordinary_one():
    """Both on one day in dollars. With the premium in its price, the first is counted in euro, so they stay two lines."""
    call, dollars = dict(symbol="CALL", isin="", kind="option"), dict(currency="USD")
    trades = [opens(-1, 50, MARCH, **call, **dollars), opens(1, 0, MARCH, "close", used="TST at 70, sold", **call, **dollars), opens(-10, 700, MARCH, "close", used="TST at 70, sold", **dollars), opens(-10, 600, MARCH, "close", **dollars)]
    r = run(lots=[lot(20, 100)], trades=trades, choices=dict(used_option="price"))
    assert [(s.quantity, s.amount, s.currency, s.proceeds) for s in r.sales if s.symbol == "TST"] == [(10, 600, "EUR", 600), (10, 600, "USD", 480)]         # (700 + 50) / 1.25 and 600 / 1.25


def test_a_short_sale_leaves_shares_owned_elsewhere_alone():
    own = replace(sale(10, -100, day=date(2026, 1, 5)), platform="Other")
    r = run(trades=[own, opens(-10, 1000, MARCH), opens(10, -800, MAY, "close")])
    assert r.totals["gains"] == 200 and [(x["quantity"], x["cost"], x["deductible"]) for x in r.purchases_left] == [(10, 100, 100)]


def test_a_sale_that_closes_and_opens():
    r = run(lots=[lot(4, 40)], trades=[opens(-10, 1000, MARCH, "both"), opens(8, -640, MAY, "both")])
    assert r.totals["gains"] == 1000 - 40 - 480 and [(x["quantity"], x["cost"], x["deductible"]) for x in r.purchases_left] == [(2, 160, 160)]
    assert len(about(r)) == 1 and "cover 4 (4 without a known broker), so the app takes the other 6 as sold short" in about(r)[0]


def test_a_short_sale_closed_on_the_same_day_and_one_with_a_split():
    r = run(trades=[replace(opens(-10, 1000, MARCH), seq=1), replace(opens(10, -800, MARCH, "close"), seq=2)])
    assert r.totals["gains"] == 200 and [q.topic for q in r.questions] == ["market"]
    r = run(trades=[opens(-10, 1000, MARCH, "open"), opens(10, -900, MARCH, "")])                     # an ordinary purchase on that day
    assert about(r) and r.totals["gains"] == 1000 and [x["quantity"] for x in r.purchases_left] == [10]
    split = Split(date(2026, 4, 1), ("DE000TEST001", "TST"), ("DE000TEST001", "TST"), D(2), D(1), D(0), D(0), "s")
    r = run(trades=[opens(-10, 1000, MARCH), opens(20, -800, MAY, "close")], splits=[split])
    assert r.totals["gains"] == 200 and [q.topic for q in r.questions] == ["market"] and not r.purchases_left


def test_a_sale_without_a_code_still_asks_for_the_purchase():
    r = run(trades=[opens(-10, 1000, MARCH, ""), opens(10, -800, MAY, "")])
    assert r.totals["gains"] == 1000 and about(r, "missing purchase") and [x["quantity"] for x in r.purchases_left] == [10]


def abroad(amount, tax, country="IE", taxed=None, cur="EUR", code="603", year=2026):
    return Income("Broker", code, D(amount), cur, "a.pdf", DAY.replace(year=year), tax=D(tax), taxed=D(amount if taxed is None else taxed), country=country)


@pytest.mark.parametrize("income,treaty,full", [
    ([abroad(1000, 200)], 50, 100),                                             # 20% taken, 5% allowed, 10% due here
    ([abroad(1000, 50)], 50, 50),                                               # nothing above the treaty rate
    ([abroad(1000, 30)], 30, 30),
    ([abroad(1000, 100, taxed=500)], 25, 100),                                  # the limit counts only the interest that was taxed
    ([abroad(1000, 200), abroad(1000, 200, "LV")], 100, 200),                   # each country has its own limit
    ([abroad(1000, 200), abroad(1000, 0, "LV")], 50, 100),
    ([abroad(1000, 200), Income("Bank", "603", D(9000), "EUR", "b")], 50, 100)])
def test_foreign_tax_on_interest(income, treaty, full):
    due = sum(i.amount for i in income) / 10
    for chosen, credit in (("treaty", treaty), ("full", full)):
        r = run(income=income, choices={"interest_credit": chosen})
        assert r.totals["foreign_credit"] == credit and r.totals["tax"] == due and r.totals["left_to_pay"] == due - credit
        assert r.totals["discount"] == (due - credit) * D("0.05")
        points = {p["name"]: p["tax_change"] for p in r.open_points}
        assert points.get("interest_credit", 0) == (treaty - full) * (1 if chosen == "treaty" else -1) and ("interest_credit" in points) == (full != treaty)


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
def test_only_the_owner_picks_another_default(year):
    points = load_rules(year)["choices"]
    assert {n: (p["cautious"], p["start"]) for n, p in points.items() if "start" in p} == {"interest_credit": ("treaty", "full"), "p2p_gains": ("606", "508"), "accrued_interest": ("include", "exclude"), "fund_income": ("603", load_rules(year)["dividend_code"])}
    assert [n for n, p in points.items() if "warnings" in p] == ["interest_credit", "bond_interest", "accrued_interest", "fund_income"]


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
def test_a_source_is_named_only_next_to_an_option_of_its_own_choice(year):
    named = [(point, source, option, name) for point in load_rules(year)["choices"].values() for source in point.get("sources", []) for option, name in source.get("supports", {}).items()]
    assert len(named) > 20
    for point, source, option, name in named:
        assert option in point["options"] and name.split(" for ")[0].removeprefix("a summary from ").lower() in source["says"].lower(), (point["title"], name)


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
def test_the_full_credit_is_the_default_every_year_and_comes_with_a_warning(year):
    rules = load_rules(year)
    assert Engine(rules, RATES).choices["interest_credit"] == "full"
    assert Engine(rules, RATES, policy="cautious").choices["interest_credit"] == "treaty"
    for point in rules["choices"].values():
        assert point.get("start", point["cautious"]) in point["options"]
    # 200 withheld in Ireland on 1000: the treaty allows 5%, so 50. The Bulgarian tax is 100, and all of it is covered.
    r = Engine(rules, RATES).run(Records(income=[abroad(1000, 200, cur=rules["currency"], year=year)]))
    assert r.totals["foreign_credit"] == 100 and r.totals["left_to_pay"] == 0
    html = as_html(r, rules)
    top = html[:html.index("Questions to settle")]
    for shown in ("not the advisable way", "NAP can refuse", "20-00-219", "https://kik-info.com/forum/index.php?topic=14879.0", f"you pay 50.00 {rules['currency']} more", "interest_credit = &quot;treaty&quot;"):
        assert shown in top
    assert html.count("not the advisable way") == 2                              # and next to the table of Appendix 9
    within = as_html(Engine(rules, RATES).run(Records(income=[abroad(1000, 50, cur=rules["currency"], year=year)])), rules)
    switched = as_html(Engine(rules, RATES, choices={"interest_credit": "treaty"}).run(Records(income=[abroad(1000, 200, cur=rules["currency"], year=year)])), rules)
    assert "advisable" not in within and "advisable" not in switched


def from_treaty(country, tax, isin="0000000001", choices=None, year=2026, **more):
    cur = load_rules(year)["currency"]
    return run(year=year, choices=choices, dividends=[Dividend("TST", country + isin, "Test", date(year, 3, 2), D(100), D(tax), cur, "d.pdf", **more)])


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
@pytest.mark.parametrize("country, tax, method, allowed, credit, due, asks", [
    ("US", 10, "1", 5, 5, 0, 0),                      # 5% of 100, all of it covered by the 10
    ("QA", 5, "3", 0, 0, 5, 1), ("QA", 0, "3", 0, 0, 5, 0),                     # only Bulgaria may tax it
    ("JP", 15, "2", 0, 0, 0, 0), ("ID", 0, "2", 0, 0, 0, 0),                    # exempt here, whatever was taken there
    ("MT", 5, "3", 0, 0, 5, 0), ("MT", 0, "3", 0, 0, 5, 0)])
def test_dividends_from_countries_whose_treaty_gives_no_credit(year, country, tax, method, allowed, credit, due, asks):
    r = from_treaty(country, tax, year=year, choices={"malta_dividends": "none"})
    row = r.dividends[0]
    assert (row["method"], row["allowed_credit"], row["credit"], row["due"], r.totals["dividend_tax_due"], len(r.questions)) == (method, allowed, credit, due, due, asks)
    assert row["country"] != "?" and ("dividend_treaty" in row["decision"]) == (country != "US") != ("dividend_credit" in row["decision"])


def test_the_draft_says_why_and_leaves_the_columns_of_an_exempt_dividend_empty():
    cells = lambda r: as_html(r, load_rules(2026)).split("Appendix 8, part III)</h2>")[1].split("<tr>")[2].split("</td>")
    exempt, taxed = cells(from_treaty("JP", 15)), cells(from_treaty("QA", 5))
    assert [c.split(">")[-1] for c in exempt[3:10]] == ["2", "100.00", "", "", "", "", ""] and "освобождават от данък в България" in exempt[10]
    assert [c.split("<td class=n>")[-1].split("<small>")[-1].split("<td>")[-1] for c in taxed[3:10]] == ["3", "100.00", "", "leave column 9 empty</small>", "0", "0.00", "5.00"] and "само в тази друга държава" in taxed[10]
    assert "only Bulgaria tax them. It is not subtracted" in from_treaty("QA", 5).questions[0].text


def test_the_tax_of_malta_is_a_point_that_the_law_leaves_open():
    """The treaty names no way for dividends. 5 of the 7 that were withheld are the Bulgarian tax."""
    assert load_rules(2026)["choices"]["malta_dividends"]["cautious"] == "none"
    for chosen, due, change in (("none", 5, -5), ("credit", 0, 5)):
        r = from_treaty("MT", 7, choices={"malta_dividends": chosen})
        assert r.totals["dividend_tax_due"] == due and [(p["name"], p["tax_change"]) for p in r.open_points] == [("malta_dividends", change)]
    assert not from_treaty("MT", 0).open_points and not from_treaty("US", 7).open_points


@pytest.mark.parametrize("country", ["JP", "QA", "MT"])
@pytest.mark.parametrize("choice, code", [("dividend", "8143"), ("liquidation", "8142")])
def test_a_liquidating_payment_is_taxed_and_asked_about_where_the_treaty_has_its_own_rule(country, choice, code):
    r = from_treaty(country, 15, choices={"liquidating_payment": choice}, liquidating=True)
    assert (r.dividends[0]["code"], r.dividends[0]["method"], r.dividends[0]["due"]) == (code, "3", 5) and any("a liquidating payment is one for the treaty" in q.text for q in r.questions)


@pytest.mark.parametrize("country, says", [("US", "too high"), ("QA", "wrong")])
def test_what_an_unknown_foreign_tax_does_to_the_draft(country, says):
    """Without the credit it is too high. From Qatar there is none, and 5% of what was left is less than 5% of the full dividend."""
    r = from_treaty(country, 0, after_tax=True)
    assert f"The tax on dividends can be {says}." in as_html(r, load_rules(2026))


@pytest.mark.parametrize("country, tax, choice, due", [("JP", 15, "none", 0), ("MT", 7, "credit", 0), ("MT", 7, "none", 5), ("QA", 0, "none", 5), ("US", 10, "none", 0)])
def test_a_liquidating_payment_does_not_change_the_other_dividends(country, tax, choice, due):
    """100 like every year, and 50 as a liquidating payment without foreign tax. 5% of the 50 is 2.50."""
    pay = lambda gross, tax, **more: Dividend("TST", f"{country}0000000001", "Test", DAY, D(gross), D(tax), "EUR", "d.pdf", **more)
    r = run(dividends=[pay(100, tax), pay(50, 0, liquidating=True)], choices={"liquidating_payment": "dividend", "malta_dividends": choice})
    # The USA has no rule of its own, so there both are one line: 5% of 150 less the 10 withheld.
    assert [d["due"] for d in r.dividends] == ([0] if country == "US" else [due, D("2.50")]) and all(d["code"] == "8143" for d in r.dividends)
    assert len([q for q in r.questions if "a liquidating payment is one" in q.text]) == (country != "US")


def test_every_treaty_with_its_own_rule_for_dividends_has_its_quote():
    rows = {t["country"]: t for t in _table("dividend_treaties.csv")}
    assert {c: t["credit"] for c, t in rows.items()} == {"ID": "exempt", "JP": "exempt", "MT": "unclear", "QA": "none"}
    assert all(t["article"] and t["quote"] and t["url"].startswith("https://kik-info.com/normativna-baza/siddo/") for t in rows.values())


def pay_of(country, n, gross, tax, year=2026, **more):
    return Dividend(f"T{n}", f"{country}000000000{n}", f"Company {n}", date(year, 3, 2), D(gross), D(tax), load_rules(year)["currency"], "d.pdf", **more)


def test_every_country_has_its_name_and_the_draft_asks_where_the_isin_names_none():
    names = {t["code"]: t["name"] for t in _table("countries.csv")}
    assert len(names) == 249 and all(re.fullmatch("[A-Z]{2}", c) and re.match("[А-Яо]", n) for c, n in names.items())
    assert {t["country"]: t["name"] for t in _table("interest_treaties.csv")}.items() <= names.items()
    assert (names["US"], names["GB"], names["NO"], names["BR"]) == ("САЩ", "Великобритания", "Норвегия", "Бразилия")          # the first two as people write them in the form
    held = [Holding("T2", "XS0000000002", "Company 2", D(1), "EUR", "h.pdf"), Holding("T4", "DK0000000004", "Company 4", D(1), "EUR", "h.pdf"), Holding("T5", "", "Company 5", D(1), "EUR", "h.pdf")]
    r = run(dividends=[pay_of("NO", 1, 100, 15), pay_of("XS", 2, 100, 0), pay_of("XS", 2, 50, 0), replace(pay_of("", 3, 100, 0), isin="", source="e.pdf")], holdings=held,
            income=[Income("F", "fund", D(100), "EUR", "f.pdf", DAY)], lots=[replace(lot(1, 10), symbol=h.symbol, isin=h.isin) for h in held], choices={"fund_income": "8143"})
    asked = [q for q in r.questions if q.topic == "country"]
    assert [d["country"] for d in r.dividends] == ["Норвегия", "?", "?", "?"] and [h["country"] for h in r.holdings] == ["?", "Дания", "?"]
    assert [q.source for q in asked] == ["h.pdf, d.pdf, e.pdf, f.pdf"] and "registered: Company 2 (T2), Company 5 (T5), Company 3 (T3), F. Appendix 8" in asked[0].text


def test_the_isin_of_a_receipt_does_not_say_where_the_company_is_registered():
    """A bank in the USA issues an ADR, so its ISIN is American whatever the company is. What the statement shows about it anywhere counts for all of it."""
    isin, country = "US0000000001", lambda r: {x["country"] for x in (*r.dividends, *r.holdings)}
    def draft(name="Company 1", said=None, pay=(), held=(), **more):
        records = Records(dividends=[replace(pay_of("US", 1, 100, 10), payer=name, **dict(pay))], holdings=[Holding("T1", isin, name, D(1), "EUR", "h.pdf", **dict(held))], lots=[replace(lot(1, 10), symbol="T1", isin=isin)], **more)
        return Engine(load_rules(2026), RATES, countries=said).run(records)
    for name in ("Company 1", "ADS-TECH Company", "Gdr Company", "T1"):
        assert country(draft(name)) == {"САЩ"} and not draft(name).questions
    bought = replace(sale(1, -20, "NYSE", isin=isin, sec_type="ADR"), symbol="T1")
    for known in (dict(name="Company 1 ADR"), dict(name="COMPANY 1 - SPON ADS"), dict(name="Company 1 (GDR)"), dict(name="Company 1 American Depositary Shares"), dict(held=[("named", "?")]), dict(pay=[("named", "TW")], held=[("named", "?")]), dict(trades=[bought])):
        r = draft(**known)
        asked = [q for q in r.questions if q.topic == "country"]
        assert country(r) == {"?"} and [q.source for q in asked] == ["h.pdf, d.pdf"] and "bank that issued it" in asked[0].more and r.totals["dividend_tax_due"] == 0, known        # 10 paid abroad, 5 due here
        assert r.other_country == {isin: "TW" if "pay" in known else "?"}
        for code, its, due in (("TW", "Тайван", 0), ("JP", "Япония", 0), ("QA", "Катар", 5)):                # Qatar had no right to the 10, by the treaty
            r = draft(**known, said={isin: code})
            assert country(r) == {its} and not [q for q in r.questions if q.topic == "country"] and (r.dividends[0]["method"], r.totals["dividend_tax_due"]) == ({"TW": "1", "JP": "2", "QA": "3"}[code], due)


@pytest.mark.parametrize("isin, name, paid, asked", [
    ("US0000000001", "Company", [(100, 10)], False), ("USN000000001", "Company", [(100, 10)], True),            # a letter after US: a company outside the USA and Canada
    ("US0000000001", "COMPANY PLC", [(100, 10)], True), ("US0000000001", "Company N.V.", [(100, 10)], True), ("US0000000001", "Company NV-NY shares", [(100, 10)], True),
    ("US0000000001", "COMPANY A/S", [(100, 10)], True), ("US0000000001", "NV5 Plcs Inc", [(100, 10)], False), ("IE0000000001", "Company PLC", [(100, 0)], False),
    ("US0000000001", "Company", [(100, 0)], True), ("US0000000001", "Company", [(100, 0), (100, 10)], False), ("US0000000001", "Company", [(100, 10), (-100, -10)], False),
    ("US0000000001", "Company", [("0.09", 0), ("0.09", 0)], False), ("US0000000001", "Company", [("0.10", 0)], True)])            # 10% of 0.09 can be rounded to nothing
def test_an_american_isin_of_a_company_from_elsewhere_is_a_question(isin, name, paid, asked):
    row = replace(pay_of("US", 1, 1, 0), isin=isin, payer=name)
    r = run(dividends=[replace(row, gross=D(gross), tax=D(tax)) for gross, tax in paid])
    assert [q.topic for q in r.questions if q.topic == "country"] == ["country"] * asked and {d["country"] for d in r.dividends} == {"?" if asked else COUNTRY[isin[:2]]}


@pytest.mark.parametrize("change", [dict(after_tax=True), dict(liquidating=True)])
def test_no_american_tax_is_no_sign_if_the_statement_cannot_show_it_or_none_is_due(change):
    assert not [q for q in run(dividends=[replace(pay_of("US", 1, 100, 0), **change)]).questions if q.topic == "country"]


def test_a_receipt_stays_one_after_a_split_with_a_new_ticker_and_isin():
    """Only a trade before the split has the type. A ticker that looks like the word is no sign."""
    before = replace(sale(2, -20, "NYSE", isin="US0000TEST01", sec_type="ADR", day=date(2025, 3, 3)), symbol="OLD")
    split = Split(date(2026, 2, 2), ("US0000TEST01", "OLD"), ("US0000TEST02", "NEW"), D(1), D(1), D(2), D(2), "s.pdf")
    r = run(earlier=[before], splits=[split], holdings=[Holding("NEW", "US0000TEST02", "New Company", D(2), "EUR", "h.pdf")])
    assert [(h["symbol"], h["country"]) for h in r.holdings] == [("NEW", "?")]
    assert not run(dividends=[replace(pay_of("US", 1, 100, 10), symbol="ADS", payer="ADS")]).questions


def test_the_country_that_you_entered_has_its_own_limit():
    """Germany may take 15 of 100, so 10 of them are left for the 8 on the other German company. The USA may take 10, which would leave 5."""
    records = Records(dividends=[pay_of("US", 1, 100, 26, named="DE"), pay_of("DE", 2, 160, 0)])
    due = lambda said: [d["due"] for d in Engine(load_rules(2026), RATES, choices={"dividend_limit": "country"}, countries=said).run(records).dividends]
    assert due({"US0000000001": "DE"}) == [0, 0] and due({}) == [0, 8]


def test_a_bulgarian_company_is_not_in_appendix_8():
    """It withholds the 5% itself, and the list is for shares abroad. The purchase stays for the next year."""
    held = [Holding(f"T{n}", f"{c}000000000{n}", f"Company {n}", D(1), "EUR", "h.pdf") for n, c in ((1, "BG"), (2, "DE"))]
    r = run(dividends=[pay_of("BG", 1, 95, 5), pay_of("DE", 2, 100, 0)], holdings=held, lots=[replace(lot(1, 10), symbol=h.symbol, isin=h.isin) for h in held])
    assert [x["country"] for x in (*r.dividends, *r.holdings)] == ["Германия"] * 2 and r.totals["dividend_tax_due"] == 5 and not r.questions and {x["symbol"] for x in r.purchases_left} == {"T1", "T2"}
    assert [(n.topic, n.source, n.text.split(". ")[0]) for n in r.notes] == [("bulgarian_shares", "h.pdf", "1 T1 that you own"), ("bulgarian_dividends", "d.pdf", "95 EUR that T1 paid on 2026-03-02")]
    r2 = run(dividends=[pay_of("BG", 1, 95, 0, after_tax=True)])                 # nobody has to look up its tax
    assert not r2.questions and not r2.unknown_tax and len(r2.notes) == 1
    r3 = run(income=[Income("F", "fund", D(100), "EUR", "f.pdf", DAY, isin=f"{c}0000000001") for c in ("BG", "IE")], choices={"fund_income": "8143"})
    assert [x["country"] for x in r3.dividends] == ["Ирландия"] and r3.totals["dividend_tax_due"] == 5 and [n.topic for n in r3.notes] == ["bulgarian_dividends"]
    assert "чл. 65, ал. 2" in (html := as_html(r, load_rules(2026))) and "withholds and pays the 5% tax on its dividends itself" in html


def test_a_refund_of_foreign_tax_does_not_raise_the_tax_above_5_percent():
    r = run(dividends=[pay_of("US", 1, 100, -10)])
    assert (r.dividends[0]["credit"], r.totals["dividend_tax_due"]) == (0, 5)


def paid_by(*companies, chosen="company", year=2026):
    """Dividends of several companies, each as (start of the ISIN, dividend, foreign tax, and anything else that the statement says)."""
    return run(year=year, choices={"dividend_limit": chosen}, dividends=[
        pay_of(country, n, gross, tax, year, **(more[0] if more else {})) for n, (country, gross, tax, *more) in enumerate(companies)])


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
@pytest.mark.parametrize("companies, alone, together", [
    ([("IE", 100, 25), ("IE", 200, 0)], [0, 10], [0, 5]),                               # the treaty lets Ireland take 10 of the 25. 5 of them cover the first company, 5 are left
    ([("IE", 200, 0), ("IE", 100, 25)], [10, 0], [5, 0]),                               # in any order
    ([("AU", 100, 30), ("AU", 200, 0)], [0, 10], [0, 0]),                               # no treaty: 25 of the 30 are left
    ([("DE", 100, 26), ("DE", 60, 0), ("DE", 160, 1)], [0, 3, 7], [0, 0, 0]),           # 10 left of the 15 that Germany may take, and 3 + 7 to cover
    ([("DE", 100, 26), ("DE", 160, 0), ("DE", 160, 1)], [0, 8, 7], [0, 0, 5]),          # 10 left for 15: the last one still owes 5
    ([("IE", 100, 6), ("IE", 200, 0)], [0, 10], [0, 9]),                                # less than the treaty allows: 1 is left
    ([("IE", 100, 25), ("DE", 200, 0)], [0, 10], None),                                 # two countries
    ([("GB", 100, 15), ("GB", 200, 0)], [0, 10], None),                                 # the treaty allows 5, as much as the Bulgarian tax
    ([("US", 100, 30), ("US", 200, 0)], [0, 10], None),                                 # an American ISIN can also be a foreign company's
    ([("RU", 100, 15), ("RU", 200, 0)], [0, 10], None),                                 # nobody says if the treaty still applies
    ([("QA", 100, 15), ("QA", 200, 0)], [5, 10], None),                                 # the treaty lets Qatar take nothing
    ([("XS", 100, 15), ("XS", 200, 0)], [0, 10], None),                                 # no country
    ([("ZZ", 100, 20), ("ZZ", 200, 0)], [0, 10], None),                                 # two letters that are no country, so perhaps two countries
    ([("IE", 100, 25), ("IE", 200, 0, {"after_tax": True})], [0, 10], None),            # its foreign tax isn't known yet
    ([("IE", 100, 25), ("IE", 200, 0, {"liquidating": True})], [0, 10], None)])         # another kind of income
def test_foreign_tax_above_the_bulgarian_one_can_count_for_the_country(year, companies, alone, together):
    """Bulgaria takes 5%. The form has a row for each company, so the app starts with that limit. The law sets it for each country."""
    change = [("dividend_limit", sum(together) - sum(alone))] if together else []
    assert Engine(load_rules(year), RATES).choices["dividend_limit"] == "company"
    for chosen, due, points in (("company", alone, change), ("country", together or alone, [(n, -x) for n, x in change])):
        r = paid_by(*companies, chosen=chosen, year=year)
        assert [d["due"] for d in r.dividends] == due and r.totals["dividend_tax_due"] == sum(due)
        assert [(p["name"], p["tax_change"]) for p in r.open_points if p["name"] == "dividend_limit"] == points


def test_the_treaty_limits_each_payment_and_not_the_year():
    """Germany may take 15 of the first 100 and got nothing of the second. 10 of the 15 cover the 5% on both, so 5 are left for the 20 on the other company."""
    paid = [pay_of("DE", 0, 100, 30), pay_of("DE", 0, 100, 0), pay_of("DE", 1, 400, 0)]
    for chosen, due in (("company", [0, 20]), ("country", [0, 15])):
        assert [d["due"] for d in run(dividends=paid, choices={"dividend_limit": chosen}).dividends] == due


@pytest.mark.parametrize("country, records, due, asks", [
    ("DE", [(0, 100, 30), (0, -40, -4), (1, 400, 0)], [0, 20], 1),                      # if the 40 were part of the first payment, 9 of the 26 count, and if they weren't, 15
    ("DE", [(1, 400, 0), (0, 0, -15), (0, 100, 30)], [20, 0], 1),
    ("DE", [(0, 100, 30), (0, -40, 0), (1, 400, 0)], [0, 20], 1),                       # only a dividend below zero
    ("DE", [(0, 100, 30), (0, 50, -4), (1, 400, 0)], [0, 20], 1),                       # only a tax below zero
    ("DE", [(0, 100, 10), (0, 0, 5), (1, 400, 0)], [0, 20], 1),                         # a tax without a dividend
    ("DE", [(0, 100, 30), (0, 0, -28), (1, 400, 0)], [3, 20], 0),                       # 2 are left of the tax, less than the 5% on the 100
    ("DE", [(0, 100, 30), (0, -40, -4)], [0], 0),                                       # no other company
    ("DE", [(0, 100, 30), (0, -40, -4), (1, 100, 30), (2, 100, 0)], [0, 0, 0], 0),      # 15 of the second one's tax count, enough for it and for the third
    ("DE", [(0, 100, 0), (0, -40, 0), (1, 100, 30)], [0, 0], 0),                        # and enough for a corrected one that owes 3
    ("GB", [(0, 100, 30), (0, -40, -4), (1, 400, 0)], [0, 20], 0),                      # the treaty allows 5, which is the Bulgarian tax
    ("IE", [(0, 100, 25), (1, 200, -10)], [0, 10], 0),                                  # 10 given back: nothing is left of the 10 that count
    ("AU", [(0, 100, 30), (0, -40, -4), (1, 400, 0)], [0, 0], 0)])                      # no treaty, so all 26 count: 3 and 20
def test_a_corrected_dividend_covers_no_other_company(country, records, due, asks):
    """A statement can take back one payment and pay another in one row, so what the treaty allows for each of them isn't known."""
    paid = [pay_of(country, n, gross, tax) for n, gross, tax in records]
    asked = lambda r: len([q for q in r.questions if "was corrected later" in q.text])
    r = run(dividends=paid, choices={"dividend_limit": "country"})
    assert [d["due"] for d in r.dividends] == due and asked(r) == asks and asked(run(dividends=paid, choices={"dividend_limit": "company"})) == 0


def test_what_a_country_took_is_added_up_from_the_rounded_rows():
    """5.63 USD at 1.25 are 4.504 euro, so 4.50 in each of three rows. 80 euro each have 4.00 of Bulgarian tax, so 3 x 0.50 are left for the 40.00 on the last one."""
    r = run(dividends=[replace(pay_of("AU", n, gross, tax), currency="USD") for n, (gross, tax) in enumerate([(100, "5.63")] * 3 + [(1000, 0)])], choices={"dividend_limit": "country"})
    assert [d["due"] for d in r.dividends] == [0, 0, 0, D("38.50")]
    assert "Австралия: 13.50 was paid abroad, and 13.50 of it counts. 12.00 covers the companies that paid it, and 1.50 covers the others." in as_html(r, load_rules(2026))


def test_the_draft_says_which_row_uses_the_tax_of_another_company():
    rows = lambda r: [[c.split(">")[-1] for c in x.split("</td>")[3:10]] for x in as_html(r, load_rules(2026)).split("Appendix 8, part III)</h2>")[1].split("</table>")[0].split("<tr>")[2:]]
    irish = [("IE", 100, 25), ("IE", 200, 0)]
    alone, together = paid_by(*irish), paid_by(*irish, chosen="country")
    # Method, dividend, purchase price, paid abroad, the most that counts (5%), used, due.
    assert rows(alone) == [["1", "100.00", "", "25.00", "5.00", "5.00", "0.00"], ["3", "200.00", "", "0.00", "0", "0.00", "10.00"]]
    assert rows(together) == [["1", "100.00", "", "25.00", "5.00", "5.00", "0.00"], ["1", "200.00", "", "0.00", "10.00", "5.00", "5.00"]]
    assert [("dividend_credit" in d["decision"], "dividend_limit" in d["decision"]) for d in together.dividends] == [(True, False), (False, True)]
    said = "Ирландия: 25.00 was paid abroad, and 10.00 of it counts by the limit of the tax treaty. 5.00 covers the companies that paid it, and 5.00 covers the others."
    assert said in as_html(together, load_rules(2026)) and "covers the others" not in as_html(alone, load_rules(2026))
    assert "covers the others" not in as_html(paid_by(("GB", 100, 15), ("GB", 200, 0), chosen="country"), load_rules(2026))
    assert "Австралия: 30.00 was paid abroad, and 30.00 of it counts. 5.00 covers" in as_html(paid_by(("AU", 100, 30), ("AU", 200, 0), chosen="country"), load_rules(2026))


def test_the_limits_for_dividends_are_those_in_the_notes():
    notes = dict(re.findall(r"^\| ([A-Z]{2}) \| [^|]+ \| ([^|]+?) \|", (Path(__file__).parents[1] / "docs/law/treaties.md").read_text("utf-8"), re.M))
    rows = {t["country"]: t for t in _table("dividend_limits.csv")}
    own = {t["country"] for t in _table("dividend_treaties.csv")}
    assert rows.keys() | own == notes.keys() and not rows.keys() & own and {c for c, t in rows.items() if not t["rate"]} == {"US", "RU"}
    assert {c: t["rate"] for c, t in rows.items() if t["rate"]} == {c: notes[c].split(" to ")[0] for c, t in rows.items() if t["rate"]}
    assert all(t["url"].startswith("https://kik-info.com/normativna-baza/siddo/0X") for t in rows.values())


def test_foreign_tax_that_cannot_be_credited_is_asked_about():
    for income in (abroad(1000, 200, "XX"), abroad(1000, 200, ""), abroad(1000, 200, code="606")):
        r = run(income=[income])
        assert r.totals["foreign_credit"] == 0 and r.credits == [] and any(q.topic == "foreign tax" and "200" in q.text for q in r.questions)
    assert run(income=[abroad(1000, 0)]).questions == []


def test_the_draft_shows_the_credit():
    r = run(income=[abroad(1250, 250, cur="USD"), abroad(100, 0)], choices={"interest_credit": "treaty"})
    row = r.credits[0]
    assert (row["income"], row["foreign_tax"], row["within_treaty"], row["credit"]) == (1100, 200, 50, 50)      # 1250 USD / 1.25 + 100
    html, none = as_html(r, load_rules(2026)), as_html(run(income=[abroad(100, 0)]), load_rules(2026))
    for shown in ("Tax paid abroad (8)", "Ирландия", "<small>5%</small>", "5 на сто от брутната сума", "<b>50.00</b>"):
        assert shown in html and shown not in none


def test_appendix_9_follows_the_rule_of_the_form():
    """Column 10 is the smaller of columns 8 and 9, whatever is chosen."""
    for chosen, paid, credit in (("treaty", 50, 50), ("full", 200, 100)):
        r = run(income=[abroad(1000, 200)], choices={"interest_credit": chosen})
        c = r.credits[0]
        assert (c["counted"], c["bulgarian_tax"], c["credit"]) == (paid, 100, credit) and c["credit"] == min(c["counted"], c["bulgarian_tax"])
        assert ("not an instruction from NAP" in as_html(r, load_rules(2026))) == (chosen == "treaty")


def test_the_credit_is_never_more_than_the_tax():
    r = run(income=[abroad(1000, 200), Income("Bank", "603", D(-1000), "EUR", "b")])
    assert r.totals["foreign_credit"] == 0 and r.totals["left_to_pay"] == 0
    assert run(income=[abroad(1000, 200), Income("Bank", "603", D(-3000), "EUR", "b")]).totals["foreign_credit"] == 0


def test_no_credit_where_only_bulgaria_may_tax():
    for chosen in ("treaty", "full"):
        r = run(income=[abroad(1000, 200, "FR")], choices={"interest_credit": chosen})
        assert r.totals["foreign_credit"] == 0 and r.open_points == [] and "only Bulgaria" in r.questions[0].text


def test_treaty_rates_are_complete():
    rows = _table("interest_treaties.csv")
    assert len({t["country"] for t in rows}) == len(rows) == 69 and not {"MT", "RU"} & {t["country"] for t in rows}       # unclear and suspended
    for t in rows:
        rate = t["rate"].replace(".", ",")
        assert t["url"].startswith("https://") and t["article"] and (f" {rate} " in t["quote"] or f" {rate}%" in t["quote"] if D(t["rate"]) else "само" in t["quote"])


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
@pytest.mark.parametrize("code, row", [("603", "3"), ("601", "2"), ("606", "6")])
def test_late_fees_are_taxed_the_same_under_every_code(year, code, row):
    """100 of interest, 20 of late fees and 5 as a bonus are 125, so 12.50 of tax. Only the line of the form differs."""
    rules = load_rules(year)
    records = Records(income=[Income("P2P", c, D(n), rules["currency"], "p") for c, n in (("603", 100), ("late_fee", 20), ("606", 5))])
    r = Engine(rules, RATES, choices={"late_fees": code}).run(records)
    t, sums = r.totals, {"601": 0, "603": 100, "606": 5}
    sums[code] += 20
    assert {c: t[c] for c in sums} == sums and (t["other_income"], t["income_base"], t["tax"]) == (125, 125, D("12.50"))
    page = next(p for p in guide.pages(r, rules) if p.key == "6")
    first, second = page.tables
    assert [str(x[0]) for x in first.rows] == [n for n, c in (("2", "601"), ("3", "603"), ("6", "606")) if sums[c]] and row in [x[0] for x in first.rows]
    assert ("code 601: penalties" in as_html(r, rules)) == (code == "601")
    assert not [x for x in r.open_points if x["name"] == "late_fees" and x["tax_change"]]
