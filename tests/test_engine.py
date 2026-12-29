"""All names, securities and amounts here are invented."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from bgtax import report
from bgtax.engine import Engine, load_rules
from bgtax.model import Dividend, Gain, Holding, Income, Lot, Records, Trade, Split
from bgtax.rates import MissingRate, Rates

RATES = Rates([dict(date="2026-03-02", base="EUR", quote="USD", units="1", rate="1.25"),
               dict(date="2025-08-09", base="USD", quote="BGN", units="1", rate="1.80")])
DAY = date(2026, 3, 2)


def sale(qty, amount, venue="IBIS", kind="stock", cur="EUR", isin="DE000TEST001", sec_type="COMMON", day=DAY):
    return Trade("Interactive Brokers", "TST", kind, day, day, venue, D(qty), D(amount), cur, "test.pdf", isin, 0, False, sec_type)


def lot(qty, cost, day=date(2020, 1, 2), cur="EUR"):
    return Lot("TST", day, D(qty), D(cost), cur, "old.pdf")


def run(answers=None, employment=None, year=2026, choices=None, **records):
    return Engine(load_rules(year), RATES, answers, employment, "alternative", choices).run(Records(**records))


def test_gains_minus_losses_then_ten_percent_costs():
    r = run(trades=[sale(-10, 500, "NYSE", cur="USD")], lots=[lot(10, 100)], gains=[Gain("P2P", D(0), D(100), "EUR", "p")])
    assert r.totals["gains"] == D("300.00")          # 500 USD / 1.25 - 100
    assert r.totals["taxable_sales"] == D("180.00")  # (300 - 100) less 10%
    assert r.totals["tax"] == D("18.00")


def test_net_loss_does_not_reduce_other_income():
    r = run(trades=[sale(-1, 10)], lots=[lot(1, 90)], income=[Income("P2P", "603", D(50), "EUR", "p")])
    assert r.totals["taxable_sales"] == 0 and r.totals["base"] == D(50)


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


def test_rates_use_last_published_day_and_never_guess():
    assert RATES.convert(D(125), "USD", date(2026, 3, 4), "EUR") == 100
    assert RATES.convert(D(10), "USD", date(2025, 8, 9), "BGN") == pytest.approx(D(18))
    assert RATES.convert(D(1), "EUR", DAY, "BGN") == D("1.95583")
    with pytest.raises(MissingRate):
        RATES.convert(D(1), "USD", date(2026, 6, 1), "EUR")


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


FIRST, LATER = lot(1000, 10000), lot(3000, 37500, date(2021, 1, 4))


def owned(n):
    return [Holding("TST", "DE000TEST001", "Test", D(n), "EUR", "s.pdf")]


def test_the_list_of_shares_left_is_a_choice():
    r = run(choices={"lots": "average"}, trades=[sale(-800, 9000)], lots=[FIRST, LATER], holdings=owned(3200))
    assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(200, 2000), (3000, 37500)]
    point = next(p for p in r.open_points if p["name"] == "shares_left")
    assert (point["chosen"], point["other"], point["tax_change"]) == ("oldest", "spread", 0)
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
        r = run(lots=[Lot("TST", date(2020, 1, 2), D(5), D(50), "EUR", "s", D(40), "EUR", "DE000TEST001")], holdings=[Holding(symbol, isin, "Test", D(5), "EUR", "s")])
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


def test_expired_option_and_other_open_points():
    t = Trade("Interactive Brokers", "OPT", "option", DAY, DAY, "", D(-1), D(0), "EUR", "t", expired=True)
    records = dict(trades=[t], lots=[Lot("OPT", DAY, D(1), D(200), "EUR", "o")], gains=[Gain("P2P", D(100), D(40), "EUR", "p")],
                   income=[Income("P2P", "accrued", D(30), "EUR", "p"), Income("F", "fund", D(1000), "EUR", "f", isin="IE000TEST001")])
    r = Engine(load_rules(2026), RATES).run(Records(**records))
    assert r.totals["losses"] == 0 and r.totals["606"] == 100 and r.totals["603"] == 1030
    r = Engine(load_rules(2026), RATES, policy="alternative", choices={"fund_income": "8141"}).run(Records(**records))
    assert (r.totals["losses"], r.totals["606"], r.totals["603"], r.totals["dividend_tax_due"]) == (240, 0, 0, 50)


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
    assert (r.totals["losses"], r.totals["dividend_tax_due"], r.dividends[0]["code"]) == (0, 6, "8141")        # 5% of 120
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
