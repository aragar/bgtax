"""Sales that are tax-free for a reason that no statement shows, so you mark them (чл. 13, ал. 1, т. 3 and 26 of ЗДДФЛ).

All names, securities and amounts here are invented. The expected figures are worked out by hand."""
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from bgtax import cli, report, screen
from bgtax.engine import FREE, Engine, load_rules, sale_id
from bgtax.model import TIMED, Lot, Records, Trade
from bgtax.rates import Rates
from bgtax.securities import Securities
from test_engine_details import ISIN, JAN, MARCH, MAY, RATES, lot, paid, split, texts, trade

ELSEWHERE = dict(venue="", platform="Fund house")           # not on a market
SOLD = trade(-10, 160, **ELSEWHERE)
PROOF = "letter of 3 March"


def run(marks, choices=None, **records):
    return Engine(load_rules(2026), RATES, None, None, "cautious", choices, marks).run(Records(**records))


def tax(r):
    return r.totals["taxable_sales"], r.totals["tax"]


@pytest.mark.parametrize("why", FREE)
def test_a_marked_sale_is_tax_free_only_with_a_proof(why):
    # Bought for 100, sold for 160: 60 - 10% = 54, and 5.40 of tax.
    records = dict(lots=[lot(10, 100)], trades=[replace(SOLD, sec_type="RIGHT" if why == "rights" else "COMMON")])
    assert tax(run({}, **records)) == (D("54.00"), D("5.40"))
    asked = run({sale_id(SOLD): (why, "")}, **records)
    (sale,), (question,) = asked.sales, texts(asked, "tax-free")
    assert sale.status == "doubtful" and tax(asked) == (D("54.00"), D("5.40")) and asked.if_exempt["tax"] == 0
    assert FREE[why][2] in question and [*asked.unproven.values()] == [(sale_id(SOLD), why)]
    free = run({sale_id(SOLD): (why, PROOF)}, **records)
    (sale,) = free.sales
    assert sale.status == "exempt" and PROOF in sale.reason and why in sale.decisions and tax(free) == (0, 0)
    assert not free.unproven and not free.if_exempt and bool(texts(free, "tax-free")) == (why == "inherited")


def test_the_loss_of_a_tax_free_sale_is_not_deducted():
    # 60 of gain and 50 of loss. Without the loss: 60 - 6 = 54.
    other = trade(-10, 50, MAY, **ELSEWHERE)
    r = run({sale_id(other): ("tender_offer", PROOF)}, lots=[lot(20, 200)], trades=[SOLD, other])
    assert (r.totals["gains"], r.totals["losses"], *tax(r)) == (60, 0, D("54.00"), D("5.40"))


@pytest.mark.parametrize("why, sold, says", [
    ("rights", dict(currency="USD", venue="NYSE"), "outside the EU venues"), ("rights", dict(venue="EUIBSILP"), "is not a regulated market"),
    ("rights", dict(venue="IBIS"), "another type of security: COMMON"),
    ("fund_buyback", dict(currency="USD", venue="NYSE"), "on the market NYSE"), ("tender_offer", dict(venue="EUIBSILP"), "on the market EUIBSILP"), ("fund_buyback", dict(venue="IBIS"), "on the market IBIS"),
    ("fund_buyback", dict(kind="option", **ELSEWHERE), "Options are not on the list"), ("inherited", dict(role="open", **ELSEWHERE), "sold them short")])
def test_a_mark_that_the_statement_contradicts_changes_nothing(why, sold, says):
    sale = trade(-10, 160, **{"platform": "Interactive Brokers"} | sold)
    records = dict(lots=[lot(10, 100)], trades=[sale])
    for proof in (PROOF, ""):
        without, marked = run({}, **records), run({sale_id(sale): (why, proof)}, **records)
        assert marked.totals == without.totals and marked.sales == without.sales and marked.purchases_left == without.purchases_left
        (question,) = texts(marked, "tax-free")
        assert says in question and "changes nothing" in question and "What proves it" not in question and not marked.unproven


def test_a_market_that_is_not_confirmed_is_still_asked_about():
    sale = trade(-10, 160, venue="IBIS", sec_type="RIGHT")
    r = run({sale_id(sale): ("rights", "")}, lots=[lot(10, 100)], trades=[sale])
    assert len(texts(r, "market")) == len(texts(r, "tax-free")) == 1 and r.if_exempt["tax"] == 0
    sale = trade(-10, 160, currency="USD", venue="NYSE")                    # no market makes this one tax-free
    r = run({sale_id(sale): ("inherited", "")}, lots=[lot(10, 100)], trades=[sale])
    assert not texts(r, "market") and len(texts(r, "tax-free")) == 1 and r.if_exempt["tax"] == 0


@pytest.mark.parametrize("sold", [dict(kind="option", platform="Fund house", venue=""), dict(currency="USD", venue="NYSE")])
def test_what_you_inherited_is_tax_free_wherever_it_was_sold(sold):
    sale = trade(-10, 160, **sold)
    assert [s.status for s in run({sale_id(sale): ("inherited", PROOF)}, trades=[sale]).sales] == ["exempt"]


@pytest.mark.parametrize("lots", ["average", "fifo"])
def test_inherited_shares_are_not_the_ones_that_you_bought(lots):
    # 10 bought for 100 in January and sold for 150 in May: 50 - 10% = 45. The 10 inherited ones, sold in March, are on no statement.
    trades = [trade(10, -100, JAN), trade(-10, 160), trade(-10, 150, MAY)]
    r = run({(trades[1].isin, str(MARCH)): ("inherited", PROOF)}, {"lots": lots}, trades=trades)
    assert [(s.status, s.cost) for s in r.sales] == [("exempt", 0), ("doubtful", 100)] and r.totals["taxable_sales"] == 45
    assert not texts(r, "missing purchase") and not r.no_purchase and "as trades.pdf shows" in texts(r, "tax-free")[0]


def test_inherited_shares_that_you_entered_leave_the_list():
    sale = trade(-10, 160)
    r = run({sale_id(sale): ("inherited", PROOF)}, lots=[lot(8, 80), lot(4, 40, broker="Revolut Securities")], trades=[sale])
    assert [(x["quantity"], x["broker"]) for x in r.purchases_left] == [(4, "Revolut Securities")]             # those are somewhere else
    assert not texts(r, "missing purchase") and "from the purchases in old.pdf" in texts(r, "tax-free")[0] and "also bought" not in texts(r, "tax-free")[0]
    assert "only decides" not in texts(r, "tax-free")[0]
    later = trade(-10, 160, MAY)            # two sales of what was inherited, one after the other
    marks = {sale_id(t): ("inherited", PROOF) for t in (sale, later)}
    for sold, status, left in (([sale], ["exempt"], [15]), ([sale, later], ["exempt", "exempt"], [5])):
        r = run(marks, lots=[lot(25, 250)], trades=sold)
        assert [s.status for s in r.sales] == status and [x["quantity"] for x in r.purchases_left] == left


def test_inherited_shares_without_a_proof_stay_as_they_are():
    records = dict(lots=[lot(4, 40)], trades=[trade(4, -80, JAN), trade(-10, 160, venue="EUIBSILP")])
    without, marked = run({}, **records), run({sale_id(records["trades"][1]): ("inherited", "")}, **records)
    assert marked.totals == without.totals and marked.no_purchase == without.no_purchase and texts(marked, "missing purchase") == texts(without, "missing purchase") != []


def test_money_that_was_paid_back_lowers_the_price_of_the_others():
    # 10 entered for 100 and 10 bought for 100. Of the 30 paid back, 15 lower what the bought ones can still deduct: 160 - 85 = 75, less 10%.
    trades = [trade(10, -100, JAN), trade(-10, 160, date(2026, 4, 1)), trade(-10, 160, MAY)]
    r = run({sale_id(trades[1]): ("inherited", PROOF)}, {"liquidating_payment": "liquidation"}, lots=[lot(10, 100)], trades=trades, dividends=[paid(30, liquidating=True)])
    assert [(s.status, s.cost) for s in r.sales] == [("exempt", 85), ("doubtful", 85)] and r.totals["taxable_sales"] == D("67.50")
    changes = lambda r: [p["tax_change"] for p in r.open_points if p["name"] == "payment_divided"]
    assert not changes(r)
    # Entered for 200, they lose 20 of the 30, and the bought ones 10. With 15 for each, the sale of these costs 85: 5 more are taxed, less 10%.
    r = run({sale_id(trades[1]): ("inherited", PROOF)}, {"liquidating_payment": "liquidation"}, lots=[lot(10, 200)], trades=trades, dividends=[paid(30, liquidating=True)])
    assert [s.cost for s in r.sales] == [180, 90] and changes(r) == [D("0.45")]
    # Without a proof both sales are taxed, together with the same cost. But the draft also shows the tax if the mark is right, and there it matters. The last sale is one in dollars, for 160 euro.
    for choices in ({}, {"lots": "fifo"}):
        r = run({sale_id(trades[1]): ("inherited", "")}, {"liquidating_payment": "liquidation"} | choices, lots=[lot(10, 200)], trades=[*trades[:2], trade(-10, 256, MAY, currency="USD")],
                dividends=[paid(30, liquidating=True)])
        assert changes(r) == [0] and r.if_exempt["taxable_sales"] == 63
    # A split in between changes only the number.
    new = ("DE000TEST009", "NEW")
    late = [trade(10, -100, JAN), *(trade(-20, 160, day, isin=new[0], symbol=new[1]) for day in (date(2026, 5, 6), date(2026, 5, 7)))]
    r = run({sale_id(late[1]): ("inherited", PROOF)}, {"liquidating_payment": "liquidation"}, lots=[lot(10, 200, isin=ISIN)], trades=late, dividends=[paid(30, liquidating=True)],
            splits=[split(before=20, after=40, new=new)])
    assert changes(r) == [D("0.45")]


def test_a_sale_of_an_earlier_year_only_decides_what_is_left():
    # 5 of 15 were sold last year. The other 10 are sold now, and all were inherited.
    old, sale = trade(-5, 80, date(2025, 3, 3)), trade(-10, 160)
    for marked in ([old, sale], [sale]):
        r = run({sale_id(t): ("inherited", PROOF) for t in marked}, lots=[lot(15, 150)], earlier=[old], trades=[sale])
        assert [s.status for s in r.sales] == ["exempt"] and not r.purchases_left and len(texts(r, "tax-free")) == len(marked)
    # 10 inherited, entered as worth 1500, and 10 bought for 1000. If last year's sale was of the inherited ones, the others keep their own price: 1600 - 1000, less 10%.
    old, records = trade(-10, 1600, date(2025, 3, 3)), dict(lots=[lot(10, 1500)], trades=[trade(-10, 1600)])
    records["earlier"] = [trade(10, -1000, date(2025, 2, 3)), old]
    assert run({}, **records).totals["taxable_sales"] == 315
    r = run({sale_id(old): ("inherited", PROOF)}, **records)
    assert r.totals["taxable_sales"] == 540 and "from the purchases in old.pdf. Check that these are the inherited ones" in texts(r, "tax-free")[0]
    for mark, says in ((("inherited", ""), "You didn't say what proves it"), *((("fund_buyback", proof), "belongs to the return of an earlier year") for proof in (PROOF, ""))):
        r = run({sale_id(old): mark}, **records)
        assert r.totals["taxable_sales"] == 315 and says in texts(r, "tax-free")[0] and not r.unproven


def test_the_sale_after_an_inherited_one_takes_the_same_purchase_as_without_the_mark():
    # 10 inherited in 2020. On one day 10 entered for 2000, 10 in the statement for 3000, and two sales. With the oldest first the second sale takes the entered ones: 5000 - 2000, less 10%.
    trades = [trade(10, -3000, seq=1), trade(-10, 1600, seq=2), trade(-10, 5000, seq=3, venue="EUIBSILP")]
    r = run({sale_id(trades[1]): ("inherited", PROOF)}, {"lots": "fifo"}, lots=[lot(10, 1500), lot(10, 2000, MARCH)], trades=trades)
    assert [s.cost for s in r.sales] == [1500, 2000]


@pytest.mark.parametrize("choice", ["time", "date"])
def test_a_purchase_later_on_the_day_of_an_inherited_sale(choice):
    # 10 inherited, entered as worth 1500, and 10 bought for 1000. The inherited ones are sold, and 10 more bought for 2000 later that day. In May 10 of the 20 bought ones are sold for 1600: 1600 - 1500, less 10%.
    trades = [trade(10, -1000, JAN), trade(-10, 1600, seq=TIMED), trade(10, -2000, seq=2 * TIMED), trade(-10, 1600, MAY)]
    r = run({sale_id(trades[1]): ("inherited", PROOF)}, {"same_day": choice}, lots=[lot(10, 1500)], trades=trades)
    assert [(s.status, s.cost) for s in r.sales] == [("exempt", 1500), ("doubtful", 1500)] and r.totals["taxable_sales"] == 90
    assert "same_day" not in r.sales[0].decisions and not texts(r, "same day") and sum(x["quantity"] for x in r.purchases_left) == 10


def test_two_inherited_sales_without_a_proof_both_ask_for_it():
    trades = [trade(-10, 160, venue="EUIBSILP"), trade(-10, 160, MAY, venue="EUIBSILP")]
    r = run({sale_id(t): ("inherited", "") for t in trades}, lots=[lot(20, 200)], trades=trades)
    assert len(r.unproven) == 2 and all("What proves it?" in q for q in texts(r, "tax-free")) and (tax(r), r.if_exempt["tax"]) == ((108, D("10.80")), 0)


def test_a_mark_on_an_earlier_sale_at_another_broker_is_said_too():
    # 10 bought at one broker for 1000, and 10 inherited ones sold at another last year. This year's sale can deduct the 1000: 600 - 10% = 540.
    old = trade(-10, 1600, date(2025, 3, 3))
    r = run({sale_id(old): ("inherited", PROOF)}, earlier=[trade(10, -1000, date(2025, 2, 3), **ELSEWHERE), old], trades=[trade(-10, 1600, **ELSEWHERE)])
    assert r.totals["taxable_sales"] == 540 and "only decides which purchases are left for this year" in texts(r, "tax-free")[0] and "2025-03-03" in texts(r, "tax-free")[0]


def test_the_other_total_is_the_one_with_a_proof():
    # The inherited ones, entered as worth 1500, are sold first, then the 10 bought for 1000. Taxed: 100 + 100 + 500 - 10%. With a proof only the bought ones are taxed: 600 - 10% = 540.
    trades = [trade(10, -1000, JAN), trade(-10, 1600, venue="EUIBSILP"), trade(-10, 1600, MAY, venue="EUIBSILP")]
    r, proven = (run({sale_id(trades[1]): ("inherited", proof)}, lots=[lot(10, 1500)], trades=trades) for proof in ("", PROOF))
    assert (r.totals["taxable_sales"], r.if_exempt["taxable_sales"], r.if_exempt["tax"]) == (630, 540, 54) and proven.totals == r.if_exempt
    other = trade(-10, 160, MAY, symbol="OTH", isin="", seq=1, **ELSEWHERE)          # its market isn't known, so it isn't in the other total either
    r = run({sale_id(trades[1]): ("inherited", "")}, lots=[lot(10, 1500), lot(10, 100, symbol="OTH")], trades=[*trades, other])
    assert (r.totals["taxable_sales"], r.if_exempt["taxable_sales"]) == (684, 540)


def test_an_inherited_share_that_its_market_makes_free_too():
    # 10 entered for 1000 and 10 bought for 1500. The mark leaves the bought ones to the second sale: 1600 - 1500, less 10%. The average price would give 315.
    trades = [trade(10, -1500, JAN), trade(-10, 1600, venue="IBIS"), trade(-10, 1600, MAY, venue="EUIBSILP")]
    go = lambda *mark: Engine(load_rules(2026), RATES, {(trades[1].isin, "IBIS"): "XETA"}, None, "cautious", None, {sale_id(trades[1]): mark}).run(Records(lots=[lot(10, 1000)], trades=trades))
    r = go("inherited", PROOF)
    assert [s.status for s in r.sales] == ["exempt", "taxable"] and r.totals["taxable_sales"] == 90 and "Check that these are the inherited ones" in texts(r, "tax-free")[0]
    for mark, says in ((("inherited", ""), "You didn't say what proves it"), (("tender_offer", PROOF), "tax-free already, because of its market")):
        r = go(*mark)
        assert r.totals["taxable_sales"] == 315 and says in texts(r, "tax-free")[0]


def test_only_the_part_that_was_sold_short_stays_as_it_is():
    trades = [trade(-10, 160, **ELSEWHERE), trade(-5, 80, seq=1, role="open", **ELSEWHERE)]
    r = run({sale_id(SOLD): ("inherited", PROOF)}, lots=[lot(10, 100)], trades=trades)
    assert [s.status for s in r.sales] == ["exempt", "doubtful"]
    free, short = texts(r, "tax-free")
    assert "the 10 TST" in free and "nothing" not in free and "the 5 TST" in short and "sold them short" in short


def test_a_sale_that_is_tax_free_or_not_counted_anyway_stays_as_it_is():
    gone = trade(-10, 0, venue="", delisted=True)
    for choice in ("no_loss", "loss"):
        records = dict(choices={"delisted": choice}, lots=[lot(10, 100)], trades=[gone])
        r = run({sale_id(gone): ("inherited", PROOF)}, **records)
        assert [s.status for s in r.sales] == [{"no_loss": "not counted", "loss": "exempt"}[choice]] and ("changes nothing" in texts(r, "tax-free")[0]) == (choice == "no_loss")


def test_a_sale_of_more_than_you_owned_is_not_what_you_inherited():
    records = dict(lots=[lot(4, 60)], trades=[trade(4, -40, JAN), trade(-10, 160, role="both")])
    without, marked = run({}, **records), run({sale_id(records["trades"][1]): ("inherited", PROOF)}, **records)
    assert marked.sales == without.sales and marked.short_left == without.short_left and "sold them short" in texts(marked, "tax-free")[0]


@pytest.mark.parametrize("choices", [{"lots": "average"}, {"lots": "average", "shares_left": "spread"}, {"lots": "fifo"}])
def test_inherited_shares_dont_change_the_price_of_the_others(choices):
    # 10 inherited, entered as worth 1500, and 10 bought for 1000. The bought ones are sold for 1600: 600 - 10% = 540. The average price of both, 1250, would give 315.
    trades = [trade(10, -1000, JAN), trade(-10, 1600), trade(-10, 1600, MAY)]
    first, second = ({sale_id(t): ("inherited", PROOF)} for t in trades[1:])
    r = run(first, choices, lots=[lot(10, 1500)], trades=trades)
    assert [(s.status, s.cost) for s in r.sales] == [("exempt", 1500), ("doubtful", 1000)] and r.totals["taxable_sales"] == 540 and not r.purchases_left
    # The other way round the first sale already counted both, so the second one stays as it is without the mark
    r, unmarked = run(second, choices, lots=[lot(10, 1500)], trades=trades), run({}, choices, lots=[lot(10, 1500)], trades=trades)
    assert tax(r) == tax(unmarked) and "the app can't tell which of them you inherited" in texts(r, "tax-free")[0] and not r.unproven
    if choices["lots"] == "fifo":                       # the first sale took the 10 that were bought before, so the inherited ones are still there
        r = run(second, choices, lots=[lot(10, 1500, date(2026, 2, 2))], trades=trades)
        assert [(s.status, s.cost) for s in r.sales] == [("doubtful", 1000), ("exempt", 1500)]
    else:                                               # the average price of the first sale has both in it, also if the bought ones leave the list
        r = run(second, choices, lots=[lot(10, 1500, date(2026, 2, 2))], trades=trades)
        assert [s.status for s in r.sales] == ["doubtful", "doubtful"]
    r = run(second, choices, trades=trades)             # none entered: only the 10 bought ones are on file, and the first sale took them
    assert [(s.status, s.cost) for s in r.sales] == [("doubtful", 1000), ("exempt", 0)] and not texts(r, "missing purchase")


@pytest.mark.parametrize("segment, says", [("XETB", "XETB: Xetra open market"), ("XPAR", "XPAR is not a segment"), ("XETA", "")])
@pytest.mark.parametrize("printed", ["RIGHT", ""])
def test_rights_are_taxed_on_a_segment_that_you_confirmed_as_not_regulated(segment, says, printed):
    sale = trade(-10, 160, venue="IBIS", sec_type=printed)
    r = Engine(load_rules(2026), RATES, {(sale.isin, "IBIS"): segment}, None, "cautious", None, {sale_id(sale): ("rights", PROOF)}).run(Records(lots=[lot(10, 100)], trades=[sale]))
    assert tax(r) == ((54, D("5.40")) if says else (0, 0)) and all(says in q and "changes nothing" in q for q in texts(r, "tax-free")) and len(texts(r, "tax-free")) == bool(says)


@pytest.mark.parametrize("name", [("TST", str(MARCH)), ("DE000TEST001", str(MARCH)), sale_id(SOLD)])
def test_a_sale_is_found_by_its_ticker_its_isin_or_exactly(name):
    records = dict(lots=[lot(20, 200)], trades=[SOLD, trade(-10, 160, MAY, **ELSEWHERE)])
    r = run({name: ("fund_buyback", PROOF)}, **records)
    assert [s.status for s in r.sales] == ["exempt", "doubtful"] and tax(r) == (D("54.00"), D("5.40"))
    assert run({name: ("fund_buyback", PROOF), sale_id(SOLD): ("", "")}, **records).totals["taxable_sales"] == 108              # taken back on the review screen


def test_a_mark_on_a_day_with_only_a_purchase_is_said():
    assert "no document shows one on that day" in texts(run({("TST", str(JAN)): ("inherited", PROOF)}, trades=[trade(10, -100, JAN)]), "tax-free")[0]


def test_a_mark_without_its_sale_is_said():
    r = run({("TST", str(MAY)): ("fund_buyback", PROOF), "TST|2026-03-09||X": ("inherited", ""), "OLD|2026-03-09||X": ("", "")}, lots=[lot(10, 100)], trades=[SOLD])
    assert [q.partition(" as ")[0] for q in texts(r, "tax-free")] == [f"You marked a sale of TST on {MAY}", "You marked a sale of TST on 2026-03-09"] and r.totals["taxable_sales"] == 54


def test_parts_of_one_sale_are_one_question():
    r = run({sale_id(SOLD): ("fund_buyback", "")}, lots=[lot(10, 100)], trades=[trade(-4, 64, **ELSEWHERE), trade(-6, 96, seq=1, **ELSEWHERE)])
    (question,) = texts(r, "tax-free")
    assert "You marked the 10 TST" in question


def test_a_payout_of_a_plan_whose_fund_is_public():
    payout = trade(-10, 160, bought_back=True, in_payslip=False, **ELSEWHERE)
    r = run({sale_id(payout): ("fund_buyback", PROOF)}, lots=[lot(10, 100)], trades=[payout])
    assert tax(r) == (0, 0) and "only employees can join isn't offered to the public" in texts(r, "tax-free")[0]
    for other, says in ((replace(payout, in_payslip=True), "taxed it with your salary"), (replace(payout, unseen=True), "No document shows this payout itself")):
        r = run({sale_id(payout): ("fund_buyback", PROOF)}, lots=[lot(10, 100)], trades=[other])
        assert not r.sales and says in texts(r, "tax-free")[0]


@pytest.mark.parametrize("year", [2023, 2024, 2025, 2026])
def test_every_reason_has_its_rule_in_every_year(year):
    assert {*FREE} <= {k for k, d in load_rules(year)["decisions"].items() if d["quote"] and d["basis"] == "law"}


def case_with(tmp_path, profile=""):
    (tmp_path / "profile.toml").write_text(f"year = 2026\nemployment = {{}}\n{profile}", "utf-8")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    case.records.lots.append(lot(20, 200))
    case.records.trades += [SOLD, trade(-10, 160, MAY, **ELSEWHERE)]
    case.records.key = Securities(case.records)
    return case


def press(case, tmp_path, **form):
    return screen.apply(case, tmp_path, {k: [v] for k, v in form.items()})


def test_marking_a_sale_on_the_review_screen(tmp_path):
    case, sale = case_with(tmp_path), sale_id(SOLD)
    page = lambda: screen.page(case, case.draft(), tmp_path)
    assert f"<option value='{sale}'>TST, 10 sold on {MARCH} (Fund house)</option>" in page()
    press(case, tmp_path, action="free", sale=sale, value="fund_buyback", proof=" ")
    assert case.draft().totals["taxable_sales"] == 108 and "What proves it?" in page() and f"<option value='{sale}'>" not in page()
    assert page().count("placeholder='What proves it'") == 2                # at the question, and where another sale can be marked
    press(case, tmp_path, action="free", sale=sale, value="fund_buyback", proof="the fund's <letter>")
    assert case.draft().totals["taxable_sales"] == 54 and "the fund&#x27;s &lt;letter&gt;" in page() and "<letter>" not in page()
    assert "the fund&#x27;s &lt;letter&gt;" in report.as_html(case.draft(), case.rules)
    assert json.loads(case.saved.read_text("utf-8"))["free"] == {sale: ["fund_buyback", "the fund's <letter>"]}
    press(case, tmp_path, action="free", sale=sale, value="", proof="")
    assert case.draft().totals["taxable_sales"] == 108 and f"<option value='{sale}'>" in page()
    for wrong in (dict(sale="TST|2026-01-01||", value="inherited"), dict(sale=sale, value="luck")):
        with pytest.raises(ValueError, match="not understood"):
            press(case, tmp_path, action="free", proof="x", **wrong)
    press(case, tmp_path, action="free", sale=sale, value="inherited", proof="the will")
    case.records.trades.remove(SOLD)                                        # its statement is gone, so the mark can still be taken back
    assert f"<b>DE000TEST001, {MARCH}</b>" in page() and "no document shows one" in page()
    press(case, tmp_path, action="free", sale=sale, value="", proof="")
    assert "no document shows one" not in page()


def test_only_sales_that_are_not_free_already_can_be_marked(tmp_path):
    case = case_with(tmp_path, '[[market_segments]]\nisin = "DE000TEST001"\nvenue = "IBIS"\nsegment = "XETA"\n')
    case.records.trades[:] = [trade(-1, 16, venue="IBIS"), trade(-2, 32, role="open", **ELSEWHERE), trade(-3, 48, in_payslip=True, bought_back=True, **ELSEWHERE), trade(4, -64, **ELSEWHERE),
                              trade(-5, 80, bought_back=True, unseen=True, **ELSEWHERE)]
    assert not screen.markable(case) and "Tax-free for another reason" not in screen.page(case, case.draft(), tmp_path)


def test_marks_in_the_profile(tmp_path):
    case = case_with(tmp_path, f'[[tax_free]]\nsale = "TST"\nday = {MARCH}\nwhy = "tender_offer"\nproof = "{PROOF}"\n')
    assert case.draft().totals["taxable_sales"] == 54 and PROOF in screen.page(case, case.draft(), tmp_path)
    press(case, tmp_path, action="free", sale=sale_id(SOLD), value="")
    assert case.draft().totals["taxable_sales"] == 108


@pytest.mark.parametrize("wrong, says", [('sale = "TST"', "needs day and why"), (None, "two pairs of brackets"), (f'sale = "TST"\nday = {MARCH}\nwhy = "luck"', "why is one of")])
def test_a_wrong_mark_in_the_profile_is_refused(tmp_path, wrong, says):
    with pytest.raises(ValueError, match=says):
        case_with(tmp_path, f"[[tax_free]]\n{wrong}\n" if wrong else f'[tax_free]\nsale = "TST"\nday = {MARCH}\nwhy = "inherited"\n')
