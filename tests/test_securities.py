"""Two companies with one ticker, and one company with two tickers or two ISINs. All figures are invented and worked out by hand in the comments."""
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from bgtax import cli, screen, web
from bgtax.model import Dividend, Holding, Records, Split
from bgtax.securities import Securities
from test_copies import draft, REVOLUT           # noqa: F401
from test_engine_details import APRIL, ISIN, MARCH, MAY, lot, trade
from test_history import asked, run
from test_page import pdf
from test_people import account, orders
from test_words import Texts, missing

TWO, IB, REV = "US0000TEST02", dict(platform="Interactive Brokers"), dict(platform="Revolut")
JANUARY, JUNE = date(2026, 1, 5), date(2026, 6, 1)


def held(quantity, isin=ISIN, name="Test Company", **more):
    return Holding("TST", isin, name, D(quantity), "EUR", "held.pdf", **more)


def cost(r):
    return r.totals["cost"], bool(asked(r, "missing purchase")), asked(r, "same ticker")


# The same ticker at two brokers, one without an ISIN

BOUGHT, SOLD = trade(10, -450, JANUARY, isin="", **REV), trade(-10, 600, MAY, **IB)
PAIR = ("TST at Revolut", ISIN)


def test_a_ticker_at_another_broker_is_a_question():
    found = lambda: Records(trades=[BOUGHT, SOLD], dividends=[Dividend("TST", ISIN, "Test Company", APRIL, D(1), D(0), "EUR", "x.pdf", platform="Interactive Brokers")])
    price, missing, (text,) = cost(run(found()))
    assert price == 0 and missing and text == ("TST: are DE000TEST001 (Test Company, EUR, Interactive Brokers, 2026-04-01 to 2026-05-04) and TST at Revolut (EUR, 2026-01-05) the same share?")
    (more,) = [q.more for q in run(found()).questions if q.topic == "same ticker"]
    assert more == "Two companies can have the same ticker. The draft keeps them apart until you answer, so what you paid for one is not deducted from a sale of the other."
    assert cost(run(found(), answers={PAIR: True})) == (450, False, [])
    assert cost(run(found(), answers={PAIR: False})) == (0, True, [])


def test_the_answer_gives_the_isin():
    r = run(Records(trades=[replace(BOUGHT, quantity=D(20), amount=D(-900)), SOLD, trade(-5, 300, MAY, isin="", **REV)]), answers={PAIR: True})
    assert {s.isin for s in r.sales} == {ISIN} and r.totals["cost"] == 675 and [x["isin"] for x in r.purchases_left] == [ISIN]


def test_a_purchase_in_an_older_statement_is_a_question_too():
    found = lambda: (Records(trades=[SOLD]), [Records(trades=[replace(BOUGHT, traded=date(2025, 2, 3), settled=date(2025, 2, 5))])])
    price, missing, asks = cost(run(*found()))
    assert price == 0 and missing and len(asks) == 1
    assert cost(run(*found(), answers={PAIR: True})) == (450, False, [])


def test_the_shares_without_a_purchase_are_counted_for_each_of_the_two():
    r = run(Records(trades=[SOLD, trade(-3, 60, MAY, isin="", **REV)]))
    assert [q.split(" have")[0] for q in asked(r, "missing purchase")] == ["10 of the 10 TST sold", "3 of the 3 TST sold"]


def test_no_question_without_a_doubt():
    same = [replace(BOUGHT, isin=ISIN), SOLD]
    one_broker = [replace(BOUGHT, isin=""), replace(SOLD, **REV)]                         # sold out in one statement, still listed in another
    for trades in same, one_broker:
        assert cost(run(Records(trades=trades))) == (450, False, [])
    r = run(Records(trades=[replace(BOUGHT, **IB), replace(BOUGHT, symbol="OTH"), SOLD]))         # other tickers
    assert cost(r) == (450, False, [])
    assert cost(run(Records(), typed=[lot(10, 100, isin=ISIN), lot(10, 700, isin=TWO)])) == (0, False, [])         # nothing of it in the statements


def test_you_can_keep_apart_what_the_app_would_join():
    assert cost(run(Records(trades=[BOUGHT, replace(SOLD, **REV)]), answers={PAIR: False})) == (0, True, [])
    assert cost(run(Records(trades=[SOLD]), typed=[lot(10, 450)], answers={("TST", ISIN): False})) == (0, True, [])


def test_a_ticker_without_an_isin_at_two_brokers():
    trades = [BOUGHT, replace(SOLD, isin="")]
    assert len(cost(run(Records(trades=list(trades))))[2]) == 1
    assert cost(run(Records(trades=list(trades)), answers={("TST at Interactive Brokers", "TST at Revolut"): True})) == (450, False, [])


def test_two_statements_of_one_broker_with_two_isins():
    """The purchase without an ISIN can be of either one."""
    trades = [BOUGHT, trade(5, -100, MARCH, **REV), trade(5, -200, MAY, isin=TWO, **REV)]
    asks = cost(run(Records(trades=list(trades))))[2]
    assert len(asks) == 3 and sum("TST at Revolut (" in q for q in asks) == 2
    assert not cost(run(Records(trades=list(trades)), answers={PAIR: True, (ISIN, TWO): False}))[2]
    r = run(Records(trades=list(trades)), answers={PAIR: False, (ISIN, TWO): True})                             # so it isn't TWO either
    assert not cost(r)[2] and sorted(x["isin"] for x in r.purchases_left) == ["", TWO, TWO]


# One ticker with two ISINs

def test_two_isins_one_after_the_other():
    trades = lambda: [trade(10, -450, JANUARY, **IB), trade(-10, 600, MAY, isin=TWO, **IB)]
    r = run(Records(trades=trades()))
    price, missing, asks = cost(r)
    (more,) = [q.more for q in r.questions if q.topic == "same ticker"]
    assert price == 0 and missing and len(asks) == 1 and more.startswith("A share can get a new ISIN, for example after a split, but its ticker can also go to another company. The draft keeps them apart")
    r = run(Records(trades=trades()), answers={(TWO, ISIN): True})
    assert cost(r) == (450, False, []) and r.sales[0].isin == TWO
    split = Split(MARCH, (ISIN, "TST"), (TWO, "TST"), D(1), D(1), D(10), D(10), "account.pdf", ("Interactive Brokers",))
    for shown in split, replace(split, new=(TWO, "TST.NEW")):          # the split shows both
        assert cost(run(Records(trades=trades(), splits=[shown]))) == (450, False, [])


def test_an_old_purchase_under_the_isin_of_today():
    """The purchase of 2020 is listed under the ISIN that the statement shows from May. That doesn't mean that both were there at the same time."""
    found = lambda: Records(trades=[trade(-5, 300, JANUARY, **IB), trade(-5, 300, MAY, isin=TWO, **IB)])
    assert cost(run(found(), typed=[lot(10, 450, isin=TWO)]))[2]
    assert cost(run(found(), typed=[lot(10, 450, isin=TWO)], answers={(ISIN, TWO): True})) == (450, False, [])
    trades = [trade(5, -200, JANUARY, isin=TWO, **IB), trade(-5, 300, MAY, isin=TWO, **IB)]
    assert cost(run(Records(trades=trades), typed=[lot(10, 450, MARCH, isin=ISIN)]))[2]


def test_an_exchange_of_one_share_for_another():
    """10 AAA for 100 and 10 BBB for 700. 5 AAA are sold before they become BBB, so they cost 50 and not 200."""
    into = Split(MARCH, (ISIN, "TST"), (TWO, "BBB"), D(1), D(1), D(5), D(5), "account.pdf", ("Interactive Brokers",))
    typed = [lot(10, 100, isin=ISIN), replace(lot(10, 700, isin=TWO), symbol="BBB")]
    sales = lambda *more: [s.cost for s in run(Records(trades=[trade(-5, 500, JANUARY, **IB), *more], splits=[into]), typed=typed).sales]
    assert sales() == [50] and sales(trade(-15, 1500, MAY, symbol="BBB", isin=TWO, **IB)) == [50, 750]


def test_two_isins_at_the_same_time_are_two_companies():
    """10 for 100 and 10 for 700, both owned at the end. 5 of the first are sold for 500, so 450 are taxed."""
    r = run(Records(trades=[trade(-5, 500, MAY, **IB)], holdings=[held(5), held(10, TWO, "Other Company")]), typed=[lot(10, 100, isin=ISIN), lot(10, 700, isin=TWO)])
    assert cost(r) == (50, False, []) and [(h["name"], h["quantity"], h["cost"]) for h in r.holdings] == [("Test Company", 5, 50), ("Other Company", 10, 700)]
    trades = [trade(10, -100, JANUARY, **IB), trade(10, -700, MARCH, isin=TWO, **IB), trade(-5, 500, APRIL, **IB)]
    assert cost(run(Records(trades=trades))) == (50, False, [])
    day_of_change = [trade(10, -100, JANUARY, **IB), trade(10, -700, MARCH, isin=TWO, **IB), trade(-5, 500, MARCH, **IB)]        # the last day of one is the first day of the other
    for rows in day_of_change, sorted(day_of_change, key=lambda t: t.isin == ISIN):
        assert cost(run(Records(trades=rows)))[2]


# What you typed in

def test_a_typed_ticker_belongs_to_the_only_security_with_it():
    for sold in SOLD, replace(SOLD, isin=""):
        assert cost(run(Records(trades=[sold]), typed=[lot(10, 450)])) == (450, False, [])
    assert cost(run(Records(trades=[SOLD]), typed=[lot(10, 450, isin=ISIN)])) == (450, False, [])
    for sold, its in (replace(SOLD, isin=TWO), TWO), (replace(SOLD, isin=""), "TST at Interactive Brokers"):
        price, missing, (text,) = cost(run(Records(trades=[sold]), typed=[lot(10, 450, isin=ISIN)]))
        assert price == 0 and missing and "DE000TEST001 (EUR, in a list of purchases)" in text
        assert cost(run(Records(trades=[sold]), typed=[lot(10, 450, isin=ISIN)], answers={(its, ISIN): True})) == (450, False, [])


def test_a_typed_ticker_of_two_securities_needs_another_name(tmp_path):
    """10 of the 15 for 675 are sold at Interactive Brokers, and 4 for 140 are at Revolut, where nothing prints the ISIN."""
    found = lambda: Records(trades=[SOLD, trade(-1, 90, MAY, isin="", **REV)], holdings=[held(5)])
    price, missing, (one, text) = cost(run(found(), typed=[lot(19, 815)]))
    assert price == 0 and missing and "the same share?" in one
    assert text == ("A list of purchases has TST, but 2 shares have that ticker: DE000TEST001 (Test Company, EUR, Interactive Brokers, 2026-05-04, owned at the end of the year) and TST at Revolut (EUR, 2026-05-04). "
                    "In the list, write DE000TEST001 or TST at Revolut instead of TST. Until then the draft doesn't use these purchases.")
    (tmp_path / "p.csv").write_text(f"symbol,acquired,quantity,cost,currency\n{ISIN},2020-01-02,15,675,EUR\nTST at Revolut,2020-01-02,4,140,EUR\n")
    typed, _, _ = cli.purchases(tmp_path / "p.csv", 2026)
    assert [(x.symbol, x.isin, x.platform) for x in typed] == [(ISIN, ISIN, ""), ("TST", "", "Revolut")]
    r = run(found(), typed=typed)
    assert sorted(s.cost for s in r.sales) == [35, 450] and len(asked(r, "same ticker")) == 1            # still a question, and nothing is mixed


def test_a_typed_purchase_is_saved_with_the_broker_that_shows_the_share():
    r = run(Records(trades=[replace(BOUGHT, quantity=D(1), amount=D(-45))]), typed=[lot(10, 450, MAY)])
    assert [(x["symbol"], x["platform"]) for x in r.purchases_left] == [("TST", "Revolut")] * 2
    r = run(Records(trades=[BOUGHT, trade(10, -450, JANUARY, **IB)]), typed=[replace(lot(1, 45, isin=ISIN), symbol="OLD"), lot(1, 45, isin=ISIN)], answers={PAIR: True})
    assert {(x["symbol"], x["platform"]) for x in r.purchases_left} == {("TST", "Interactive Brokers and Revolut")}
    r = run(Records(trades=[BOUGHT, trade(10, -450, JANUARY, isin="", **IB)]), answers={("TST at Interactive Brokers", "TST at Revolut"): True})
    assert {(x["symbol"], x["platform"]) for x in r.purchases_left} == {("TST", "Revolut")}                    # without an ISIN one name is all it has


def test_an_answer_about_what_you_typed_joins_nothing_else():
    """The 10 for 100 are those of Interactive Brokers. The 10 for 700 at Revolut stay a question."""
    found = lambda: Records(trades=[trade(10, -700, JANUARY, isin="", **REV), trade(-5, 500, MAY, **IB)])
    assert cost(run(found(), typed=[lot(10, 100)]))[:2] == (0, True)
    price, missing, asks = cost(run(found(), typed=[lot(10, 100)], answers={("TST", ISIN): True}))
    assert price == 50 and not missing and len(asks) == 1
    price, _, asks = cost(run(found(), typed=[lot(10, 100)], answers={("TST", "TST at Revolut"): True}))
    assert price == 0 and len(asks) == 1


def test_answers_that_contradict_each_other():
    """Nothing is joined against an answer or against a statement with both, and the draft says which answer it left out."""
    other = replace(BOUGHT, platform="Other")
    found = lambda: Records(trades=[replace(BOUGHT, amount=D(-300)), other, SOLD])
    price, missing, (text,) = cost(run(found(), answers={("TST at Other", "TST at Revolut"): True, ("TST at Other", ISIN): True, PAIR: False}))
    assert price == 0 and missing and text.startswith("You said that TST at Other and DE000TEST001 are the same share, but")
    trades = lambda: [trade(10, -450, JANUARY, **IB), trade(10, -300, JANUARY, isin=TWO, **IB), trade(10, -350, JANUARY, isin="", **REV), trade(-10, 600, MAY, **IB), trade(-1, 60, MAY, isin=TWO, **IB)]
    r = run(Records(trades=trades()), answers={PAIR: True, ("TST at Revolut", TWO): True})
    assert sorted(s.cost for s in r.sales) == [30, 400] and [q.startswith("You said that TST at Revolut and US0000TEST02") for q in asked(r, "same ticker")] == [True]
    r = run(Records(trades=trades()), answers={(ISIN, TWO): True})                      # you said it about these two, so it counts
    assert cost(r)[0] == D("412.5") and len(cost(r)[2]) == 1


def test_an_answer_and_an_isin_at_the_same_broker():
    """You said that Revolut's TST is the one of Interactive Brokers. A document that you add later shows another ISIN at Revolut."""
    r = run(Records(trades=[BOUGHT, SOLD], holdings=[held(3, TWO, **REV)]), answers={PAIR: True})
    assert cost(r)[0] == 450 and len(cost(r)[2]) == 1


def test_a_dividend_under_the_old_isin():
    """It can be paid after the ISIN has changed, so it doesn't show that both were there at the same time."""
    trades = [trade(10, -100, JANUARY, **IB), trade(10, -700, MARCH, isin=TWO, **IB), trade(-5, 500, MAY, isin=TWO, **IB)]
    paid = [Dividend("TST", ISIN, "Test Company", APRIL, D(1), D(0), "EUR", "x.pdf", platform="Interactive Brokers")]
    assert len(cost(run(Records(trades=trades, dividends=paid)))[2]) == 1


def test_an_isin_typed_in_the_place_of_the_ticker(tmp_path):
    (tmp_path / "p.csv").write_text(f"symbol,acquired,quantity,cost,currency\n{ISIN},2020-01-02,10,450,EUR\nTST,2020-01-02,1,1,EUR\n")
    typed, _, _ = cli.purchases(tmp_path / "p.csv", 2026)
    assert [x.isin for x in typed] == [ISIN, ""]
    r = run(Records(trades=[SOLD], holdings=[held(1, TWO)]), typed=typed[:1])
    assert r.totals["cost"] == 450


# Joined by the person

def test_a_company_that_changed_its_ticker_and_its_isin():
    trades = [trade(10, -450, JANUARY, **IB), trade(-10, 600, MAY, symbol="NEW", isin=TWO, **IB)]
    assert cost(run(Records(trades=list(trades)))) == (0, True, [])
    r = run(Records(trades=list(trades)), answers={(ISIN, TWO): True, ("GONE at Revolut", TWO): True})        # an old answer about a share that is no longer on file
    assert cost(r) == (450, False, [])


HELD = "AAA Example World UCITS ETF (Acc) IE000TEST012 6 €20 €120 100%\n"
AT_REVOLUT = REVOLUT.format(2026, "", "05 Mar 2026 10:00:00 GMT AAA Trade - Market 10 €10 Buy €100 €0 €0\n06 Mar 2026 10:00:00 GMT AAA Trade - Market 10 €20 Sell €200 €0 €0\n")
AT_IB = orders(("EUR", "AAA", "2026-03-02", "NYSE", 10, -300), ("EUR", "AAA", "2026-05-04", "NYSE", -10, 500), isins=[("AAA", "US0000TEST01")])


@pytest.fixture
def case(tmp_path, monkeypatch):
    def run(only_sale=False, **profile):
        texts = {"r.pdf": AT_REVOLUT.replace("05 Mar 2026 10:00:00 GMT AAA Trade - Market 10 €10 Buy €100 €0 €0\n", "") if only_sale else AT_REVOLUT, "i.pdf": AT_IB}
        monkeypatch.setattr(cli, "text_of", lambda path, *a, **k: texts[path.name])
        for name in texts:
            (tmp_path / name).write_bytes(b"invented")
        kinds = {"r.pdf": "revolut-securities", "i.pdf": "ibkr-trades"}
        return cli.open_case(tmp_path, {"year": 2026, "employment": {}, "documents": [{"type": t, "file": n} for n, t in kinds.items()]} | profile, tmp_path)
    return run


def test_the_answer_on_the_review_screen(case, tmp_path):
    """Apart: 100 and 300. As one share the 20 cost 400, so the 10 sold in March cost 200 and the others 200."""
    now = case()
    costs = lambda c: {s.day.month: s.cost for s in c.draft().sales}
    assert "AAA: are AAA at Revolut (EUR, 2026-03-05 to 2026-03-06) and US0000TEST01 (AAA COMPANY, EUR, Interactive Brokers, 2026-03-02 to 2026-05-04) the same share?" in next(q.text for q in now.draft().questions if q.topic == "same ticker")
    page = lambda c: screen.page(c, c.draft(), tmp_path / "out")
    answer = lambda c, value, two="US0000TEST01": screen.apply(c, tmp_path / "out", {"action": ["share"], "one": ["AAA at Revolut"], "two": [two], "value": [value]})
    assert costs(now) == {3: 100, 5: 300} and "Shares with the same ticker" in page(now) and "Same share</button>" in page(now)
    assert any(q.topic == "isin" for q in now.draft().questions)
    answer(now, "same")
    assert costs(now) == {3: 200, 5: 200} and "Shares with the same ticker" not in page(now) and "AAA at Revolut and US0000TEST01: the same share" in page(now)
    assert not any(q.topic == "isin" for q in now.draft().questions)               # the answer says which one it is
    assert costs(case()) == {3: 200, 5: 200}                                        # kept for the next run
    screen.apply(now, tmp_path / "out", {"action": ["share"], "one": ["US0000TEST01"], "two": ["AAA at Revolut"], "value": ["different"]})        # the other way round
    assert len(now.review["shares"]) == 1
    answer(now, "different")
    assert costs(now) == {3: 100, 5: 300} and "Shares with the same ticker" not in page(now) and "different shares" in page(now)
    answer(now, "")
    assert costs(now) == {3: 100, 5: 300} and "Shares with the same ticker" in page(now)
    for wrong in ("maybe",), ("same", "US0000TEST99"), ("same", "AAA at Revolut"):
        with pytest.raises(ValueError):
            answer(now, *wrong)


def test_the_list_of_shares_gives_the_isin_at_the_same_broker(tmp_path, monkeypatch):
    texts = {"i.pdf": AT_IB.replace("AAA AAA COMPANY 12345 US0000TEST01 AAA NYSE 1 COMMON\n", "").replace("SELL -10 50", "SELL -4 125"), "a.pdf": account(held=[("AAA", 6)], isins=[("AAA", "US0000TEST01")])}
    monkeypatch.setattr(cli, "text_of", lambda path, *a, **k: texts[path.name])
    for name in texts:
        (tmp_path / name).write_bytes(b"invented")
    documents = [{"type": "ibkr-trades", "file": "i.pdf"}, {"type": "ibkr-activity", "file": "a.pdf"}]
    r = cli.open_case(tmp_path, {"year": 2026, "employment": {}, "documents": documents}, tmp_path).draft()
    assert not asked(r, "same ticker") and {s.isin for s in r.sales} == {"US0000TEST01"}


def test_the_answer_in_the_profile(case):
    pair = [["US0000TEST01", "AAA at Revolut"]]
    joined, apart = case(same_share=pair), case(different_shares=pair)
    assert sorted(s.cost for s in joined.draft().sales) == [200, 200] and sorted(s.cost for s in apart.draft().sales) == [100, 300]
    assert not any(q.topic == "same ticker" for c in (joined, apart) for q in c.draft().questions)
    joined.review["shares"] = {"AAA at Revolut|US0000TEST01": "different"}              # the review screen is newer
    joined.join()
    assert sorted(s.cost for s in joined.draft().sales) == [100, 300]


def test_the_answer_on_the_page(tmp_path):
    s = web.Session(tmp_path)
    files = {name: s.add(name, pdf(text.replace("2026", "2025"))) for name, text in (("r.pdf", AT_REVOLUT), ("i.pdf", AT_IB))}
    state = {"year": 2025, "used": ["revolut", "ibkr"], "files": files, "salary": {}, "purchases": [], "income": [], "isins": [], "review": {}}
    first = s.draft(json.dumps(state))
    assert "Shares with the same ticker" in first["html"] and "missing" in first["html"]                # the questions of the page itself
    then = s.act(json.dumps({"action": "share", "one": "AAA at Revolut", "two": "US0000TEST01", "value": "same"}))
    assert "Shares with the same ticker" not in then["html"] and then["left"] == first["left"] - 2       # the ISIN is known now as well
    again = s.draft(json.dumps(state | {"review": then["review"]}))                                      # answers that were saved and opened again
    assert again["html"] == then["html"].replace("<p class=msg role=status>Saved.</p>", "")


@pytest.mark.parametrize("wrong", [dict(same_share=[["AAA"]]), dict(same_share=[["AAA", "AAA"]]), dict(same_share=[["AAA", "AAA", "BBB"]]), dict(same_share=[["AAA", 5]]), dict(same_share=[None]), dict(same_share=["AB"]), dict(same_share=[["A", "B"]], different_shares=[["B", "A"]])])
def test_a_pair_that_says_nothing_is_refused(case, wrong):
    with pytest.raises(ValueError, match="need two names in each pair, and each pair once"):
        case(**wrong)


def test_an_answer_about_a_share_that_is_no_longer_on_file(case, tmp_path):
    now = case(same_share=[["GONE at Revolut", "US0000TEST01"]])
    now.review["shares"] |= {"AAA at Revolut|LOST": "nonsense", "AAA at Revolut": "same"}
    now.join()
    assert now.answers == {("GONE at Revolut", "US0000TEST01"): True} and "GONE at Revolut and US0000TEST01: the same share" in screen.page(now, now.draft(), tmp_path / "out")
    screen.apply(now, tmp_path / "out", {"action": ["share"], "one": ["GONE at Revolut"], "two": ["US0000TEST01"], "value": [""]})
    assert now.answers == {}


def test_the_list_that_the_app_saves_says_whose_ticker_it_is(tmp_path, monkeypatch):
    """2025: 10 AAA for 700 at Interactive Brokers, without an ISIN. 2026: another AAA at Revolut, 10 for 100, and 5 are sold for 500. So they cost 50."""
    bought = orders(("EUR", "AAA", "2025-03-03", "NYSE", 10, -700), isins=[("AAA", "US0000TEST01")], year=2025).replace("AAA AAA COMPANY 12345 US0000TEST01 AAA NYSE 1 COMMON\n", "")
    texts = {"i.pdf": bought, "r.pdf": REVOLUT.format(2026, "", "05 Mar 2026 10:00:00 GMT AAA Trade - Market 10 €10 Buy €100 €0 €0\n06 Mar 2026 10:00:00 GMT AAA Trade - Market 5 €100 Sell €500 €0 €0\n")}
    monkeypatch.setattr(cli, "text_of", lambda path, *a, **k: texts[path.name])
    for name in texts:
        (tmp_path / name).write_bytes(b"invented")
    last, _ = cli.open_case(tmp_path, {"year": 2025, "employment": {}, "documents": [{"type": "ibkr-trades", "file": "i.pdf"}]}, tmp_path).write(tmp_path / "out")
    assert (last / "Покупки за 2026.csv").read_text("utf-8-sig").splitlines()[1].startswith("AAA,,2025-03-03,10,")
    now = cli.open_case(tmp_path, {"year": 2026, "employment": {}, "documents": [{"type": "revolut-securities", "file": "r.pdf"}], "earlier": [str(last)]}, tmp_path)
    r = now.draft()
    assert r.totals["cost"] == 50 and len(asked(r, "same ticker")) == 1
    now.review["shares"] = {"AAA at Interactive Brokers|AAA at Revolut": "same"}         # 20 for 800
    now.join()
    assert now.draft().totals["cost"] == 200


def saved(folder, *lines, head=",platform"):
    folder.mkdir()
    (folder / "Покупки за 2026.csv").write_text("symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency,source" + head + "\n" + "\n".join(lines) + "\n")
    return str(folder)


@pytest.mark.parametrize("both", [False, True])
def test_a_share_that_is_sold_out_in_the_next_year(case, tmp_path, both):
    """Revolut prints the ISIN only for shares that you still own. The 10 bought for 100 last year are sold for 200, while the statement of this year prints no ISIN.
    Interactive Brokers can have the same share: then 20 cost 400, and each half 200."""
    where = "Interactive Brokers and Revolut" if both else "Revolut"
    now = case(documents=[{"type": t, "file": n} for t, n in (("revolut-securities", "r.pdf"), ("ibkr-trades", "i.pdf"))[:1 + both]],
               earlier=[saved(tmp_path / "2026", f"AAA,US0000TEST01,2025-03-03,10,100,EUR,,,r.pdf,{where}")], only_sale=True)
    r = now.draft()
    assert [s.cost for s in r.sales] == ([200, 200] if both else [100]) and not asked(r, "same ticker") and not asked(r, "missing purchase")


def test_a_share_that_another_broker_had(case, tmp_path):
    """The saved ISIN is from Interactive Brokers, so it says nothing about the ticker at Revolut."""
    now = case(documents=[{"type": "revolut-securities", "file": "r.pdf"}], earlier=[saved(tmp_path / "2026", "AAA,US0000TEST01,2025-03-03,10,900,EUR,,,i.pdf,Interactive Brokers")])
    r = now.draft()
    assert r.totals["cost"] == 100 and len(asked(r, "same ticker")) == 1


def test_a_saved_list_that_does_not_say_where_the_share_was(case, tmp_path):
    """An older version of the app saved only the ticker."""
    documents = [{"type": "ibkr-trades", "file": "i.pdf"}]
    now = case(documents=documents, earlier=[saved(tmp_path / "2026", "AAA,,2025-03-03,10,900,EUR,,,r.pdf", "BBB,US0000TEST02,2025-03-03,2,18,EUR,,,i.pdf", "AMUNDI,,2025-03-03,1,9,EUR,,,a.pdf", head="")])
    r = now.draft()
    (text,) = asked(r, "same ticker")
    assert r.totals["cost"] == 300 and "AAA at an unknown platform (EUR, in a list of purchases)" in text
    assert [(x["symbol"], x["platform"]) for x in r.purchases_left] == [("AAA", "an unknown platform"), ("BBB", ""), ("AMUNDI", "")]          # the next list says the same
    now.review["shares"] = {"AAA at an unknown platform|US0000TEST01": "same"}
    now.join()
    assert now.draft().totals["cost"] == 600


def test_the_brokers_of_a_share_are_saved_once():
    """No statement of this year shows it, so the next list says the same as this one."""
    own = replace(lot(10, 100, isin=ISIN), platform="Interactive Brokers and Revolut")
    assert [x["platform"] for x in run(Records(), listed=(2026, "Покупки за 2026.csv", [own])).purchases_left] == ["Interactive Brokers and Revolut"]


def test_an_older_statement_and_a_list_that_does_not_say_where_the_share_was():
    """The list has an ISIN but no broker, and Revolut prints no ISIN. The questions name the two, so that none of them is untrue."""
    listed = (2026, "Покупки за 2026.csv", [lot(10, 100, date(2025, 3, 3), isin=ISIN)])
    old = Records(trades=[trade(10, -100, date(2025, 3, 3), isin="", **REV)])
    r = run(Records(trades=[trade(-10, 200, MAY, isin="", **REV)]), [old], listed=listed)
    assert len(asked(r, "same ticker")) == 1 and [q[:51] for q in asked(r, "earlier years")] == ["Покупки за 2026.csv doesn't have TST at Revolut, bu"]
    r = run(Records(trades=[trade(-10, 200, MAY, isin="", **REV)]), [old], listed=listed, answers={PAIR: True})
    assert r.totals["cost"] == 100 and not r.purchases_left and not asked(r, "same ticker") and not asked(r, "earlier years")
    # The other way round: the list has the ticker at Revolut, and what it lacks is the share with the ISIN.
    listed = (2026, "Покупки за 2026.csv", [replace(lot(10, 100, date(2025, 3, 3)), platform="Revolut")])
    r = run(Records(trades=[trade(-4, 500, MAY, **IB)]), [Records(trades=[trade(10, -900, date(2025, 3, 3), **IB)])], listed=listed, answers={PAIR: False})
    assert r.totals["cost"] == 360 and [q.partition(", but")[0] for q in asked(r, "earlier years")] == [f"Покупки за 2026.csv doesn't have TST ({ISIN})"]


def test_a_typed_line_that_the_older_documents_and_the_list_show_too():
    """One purchase of 10 for 100, in the saved list after a split of 2 for 1 that Revolut shows without an ISIN. It isn't one that the draft leaves out."""
    old = Records(trades=[trade(10, -100, date(2024, 2, 5), isin="", **REV)], splits=[Split(date(2024, 6, 3), ("", "TST"), ("", "TST"), D(2), D(1), D(10), D(20), "old.pdf", ("Revolut",))])
    for platform, answers in ("Revolut", None), ("", {PAIR: True}):
        listed = (2026, "Покупки за 2026.csv", [replace(lot(20, 100, date(2024, 2, 5), isin=ISIN), platform=platform)])
        r = run(Records(trades=[trade(-20, 300, MAY, isin="", **REV)]), [old], [lot(10, 100, date(2024, 2, 5), isin=ISIN)], listed=listed, answers=answers)
        assert r.totals["cost"] == 100 and not asked(r, "earlier years") and not asked(r, "same ticker")


def test_the_two_shares_stand_next_to_each_other_on_the_screen(case, tmp_path):
    """One short question, what is on file about each, and the reason in a closed line. The page translates its own words, but not the names."""
    now = case()
    page = screen.page(now, now.draft(), tmp_path / "out")
    (group,) = [x for x in page.split("<details class=group>") if x.startswith("<summary><h3>Shares with the same ticker")]
    assert "AAA: are these the same share?<div class=two><p><b>AAA at Revolut</b><br><small><span translate=no>EUR</span>, <span>2026-03-05 to 2026-03-06</span></small></p><p><b>US0000TEST01</b><br>" \
           "<small><span translate=no>AAA COMPANY</span>, <span translate=no>EUR</span>, <span translate=no>Interactive Brokers</span>, <span>2026-03-02 to 2026-05-04</span></small></p></div>" in group
    assert group.count("Two companies can have the same ticker.") == 1 == group.count("<details class=more>") and group.index("<details class=more>") < group.index("Two companies")
    assert group.count("name=action value=share") == 2 and "value=settle" not in group and not missing(x for x in Texts(group).found if x not in (",", "US0000TEST01", "1"))


def test_two_names_can_be_told_apart():
    found = Records(trades=[BOUGHT, SOLD])
    key = Securities(found)
    assert key(BOUGHT) == "TST at Revolut" and key(SOLD) == ISIN and (key.isin(key(BOUGHT)), key.isin(key(SOLD))) == ("", ISIN)


@pytest.mark.parametrize("old,new", [(ISIN, TWO), (TWO, ISIN)])
def test_the_newest_name_stands_for_all(old, new):
    trades = [trade(-1, 9, MAY, symbol="NEW", isin=new, **IB), trade(-1, 9, date(2026, 1, 2), symbol="NEW", isin=new, **IB), trade(1, -9, MARCH, isin=old, **IB), trade(1, -9, JANUARY, isin=old, **IB)]
    key = Securities(Records(trades=trades, names={"NEW": "Test Company"}), {(old, new): True})
    assert {key(t) for t in trades} == {new} and key.symbol[new] == "NEW"
    assert key.says(new) == f"{new} (Test Company, EUR, Interactive Brokers, 2026-01-02 to 2026-05-04)"


def test_a_name_that_says_nothing_is_left_out():
    """The statement prints one name for the ticker, and two securities have it."""
    trades = [trade(1, -9, JANUARY, **IB), trade(1, -9, MARCH, isin=TWO, **IB)]
    paid = [Dividend("TST", ISIN, "TST", APRIL, D(1), D(0), "EUR", "x.pdf", platform="Interactive Brokers")]
    assert "Company" not in Securities(Records(trades=trades, dividends=paid, names={"TST": "Test Company"})).says(TWO)
    assert Securities(Records(dividends=paid)).says(ISIN) == f"{ISIN} (EUR, Interactive Brokers, 2026-04-01)"
