"""Two files of one platform: the same statement twice, or two accounts. All figures are invented and worked out by hand in the comments."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from itertools import permutations

import pytest

import samples
from bgtax import cli, copies, history
from bgtax.model import Holding, Question, Records, Split, Trade
from test_people import account, orders

KEY = history.Securities(Records())
IUVO = samples.text("iuvo/01-with-iuvosave").split("\n", 1)[1]          # without its first line, which has the number of the account
RATES = "date,base,quote,units,rate\n" + "".join(f"{date(2024, 1, 1) + timedelta(n)},EUR,{currency},1,2\n" for n in range(1096) for currency in ("USD", "GBP"))
SPLIT = """Corporate Actions
USD
2026-08-20 2026-08-19, 20:25:00 AAA(US0000TEST01) Split 2 for 1 (AAA.OLD, AAA CORP, US0000TEST01) -{0} 0.00 0.00 0.00
2026-08-20 2026-08-19, 20:25:00 AAA(US0000TEST01) Split 2 for 1 (AAA, AAA CORP, US0000TEST19) {1} 0.00 0.00 0.00
"""


@pytest.fixture
def draft(tmp_path, monkeypatch):
    """files: {name: (type, text)}"""
    def run(files, earlier=(), **profile):
        (tmp_path / "rates.csv").write_text(RATES)
        texts = {name: text for name, (_, text) in {**files, **dict(earlier)}.items()}
        listed = lambda found, more: [{"type": kind, "file": name} | more for name, (kind, _) in found.items()]
        profile = {"year": 2026, "employment": {}, "rates": "rates.csv", "documents": listed(files, {}), "earlier_documents": listed(dict(earlier), {"year": 2025})} | profile
        monkeypatch.setattr(cli, "text_of", lambda path, *a, **k: texts[path.name])
        for name in texts:
            (tmp_path / name).write_bytes(b"invented")
        return cli.open_case(tmp_path, profile, tmp_path).draft()
    return run


def of(number, text):
    """The statement of one account at Interactive Brokers."""
    return text.replace("\n", f"\nAccount U{number}\n", 1)


def topics(result, *names):
    return [q.topic for q in result.questions if q.topic in (names or ("copy", "two accounts", "entered twice"))]


def shares(result):
    """What is owned, without the name of the file it is from."""
    return [{k: v for k, v in x.items() if k != "source"} for x in [*result.holdings, *result.purchases_left]]


@pytest.mark.parametrize("name,number", [
    ("ibkr-trades/01-order-and-executions", "U00"), ("ibkr-activity/01-accruals-only", "U00"), ("iuvo/01-with-iuvosave", "1234"), ("mintos/01-with-income", "12345678"),
    ("robocash/01-tax-report", "1234"), ("revolut-flexible-cash/01-one-currency", "0a1b2c3d-000a-4b5c-a000-a00bb000a00c"), ("bondora/01-go-and-grow", "")])
def test_the_number_of_the_account(name, number):
    assert copies.account(name.split("/")[0], samples.text(name)) == number


SAMPLES = [name for name, _, refused in samples.layouts() if not refused and not name.startswith("return/")]          # a filed return is about the year before, and only one can be there


@pytest.mark.parametrize("name", SAMPLES)
def test_a_file_under_another_name_changes_nothing(draft, name):
    kind, text = name.split("/")[0], samples.text(name)
    one, two = draft({"a.pdf": (kind, text)}), draft({"a.pdf": (kind, text), "b.pdf": (kind, text)})
    assert two.totals == one.totals and shares(two) == shares(one)
    assert [q for q in two.questions if q.topic != "copy"] == one.questions
    assert [q.text for q in two.questions if q.topic == "copy"] == ["b.pdf and a.pdf show the same trades and income for 2026, so the draft counts them once."]


@pytest.mark.parametrize("name", [n for n in SAMPLES if not n.startswith("amundi/")])
def test_the_same_statement_downloaded_again(draft, name):
    kind, text = name.split("/")[0], samples.text(name)
    other = "Made again on another day\n" + text if kind not in ("revolut-excel", "revolut-crypto", "revolut-profit-loss", "trading212", "mintos-csv") else text + "\n"            # it has nothing but tables
    one, two = draft({"a.pdf": (kind, text)}), draft({"a.pdf": (kind, text), "b.pdf": (kind, other)})
    assert two.totals == one.totals and shares(two) == shares(one)
    assert topics(two) == ["copy"]


def test_two_purchases_of_a_fund_with_a_file_each(draft):
    kind, name = "amundi", next(n for n in SAMPLES if n.startswith("amundi/"))
    one = draft({"a.pdf": (kind, samples.text(name))})
    two = draft({"a.pdf": (kind, samples.text(name)), "b.pdf": (kind, samples.text(name).replace("O-1", "O-2"))})
    held = lambda r: sum(x["quantity"] for x in r.holdings)
    assert held(two) == 2 * held(one) > 0 and not topics(two)


def test_a_file_that_is_listed_twice(draft):
    twice = [{"type": "iuvo", "file": "a.pdf"}] * 2
    assert draft({"a.pdf": ("iuvo", IUVO)}, documents=twice).totals == draft({"a.pdf": ("iuvo", IUVO)}).totals


TRADES = orders(("EUR", "AAA", "2026-03-02", "NYSE", 10, -100), ("EUR", "AAA", "2026-05-02", "NYSE", -10, 300), isins=[("AAA", "US0000TEST01")])


def test_two_accounts_with_equal_trades_both_count(draft):
    # Each account earns 300 - 100 = 200. Together 400, less 10% is 360.
    r = draft({"a.pdf": ("ibkr-trades", of(1, TRADES)), "b.pdf": ("ibkr-trades", of(2, TRADES))})
    assert r.totals["gains"] == 400 and r.totals["base"] == 360
    assert [q.text for q in r.questions if q.topic == "two accounts"] == ["b.pdf and a.pdf show the same trades and income, but not the same account number. The draft counts both. If they are one account, keep only one."]


@pytest.mark.parametrize("order", permutations(["", "1", "2"]))
@pytest.mark.parametrize("earlier", [False, True])
def test_a_copy_without_a_number_is_a_copy_of_one_account_only(draft, order, earlier):
    # Two accounts with 10 for 100 each, and a third file that is a copy of one of them. All 20 are sold for 500 or 2 x 300.
    if earlier:
        old = orders(("EUR", "AAA", "2026-03-02", "NYSE", 10, -100), isins=[("AAA", "US0000TEST01")]).replace("2026", "2025")
        sold = orders(("EUR", "AAA", "2026-05-02", "NYSE", -20, 500), isins=[("AAA", "US0000TEST01")])
        r = draft({"now.pdf": ("ibkr-trades", sold)}, {f"{n}.pdf": ("ibkr-trades", of(n, old) if n else old) for n in order})
        assert r.totals["cost"] == 200 and not topics(r, "missing purchase")
    else:
        assert draft({f"{n}.pdf": ("ibkr-trades", of(n, TRADES) if n else TRADES) for n in order}).totals["gains"] == 400


@pytest.mark.parametrize("order", permutations(["old", "new", "plain"]))
def test_the_order_of_the_files_does_not_decide_what_is_refused(draft, order):
    texts = {"old": "Investor ID 12\n" + IUVO, "plain": IUVO, "new": "Investor ID 12\n" + IUVO.replace("Late fees 1.00", "Late fees 2.00").replace("Total 111.00", "Total 112.00")}
    with pytest.raises(cli.UnreadableStatement, match="for the same account"):
        draft({f"{name}.pdf": ("iuvo", texts[name]) for name in order})
    # With the newer one in another account, the plain one is a copy of the old one: 110.05 + 111.05.
    texts["new"] = texts["new"].replace("ID 12", "ID 34")
    r = draft({f"{name}.pdf": ("iuvo", texts[name]) for name in order})
    assert r.totals["base"] == D("221.10") and topics(r) == ["copy"]


def test_two_accounts_with_nothing_in_them(draft):
    empty = "Trade Confirmation Report\nJanuary 1, 2026 - December 31, 2026\nTrades\nFinancial Instrument Information\n"
    assert not topics(draft({f"{n}.pdf": ("ibkr-trades", of(n, empty)) for n in (1, 2)}))


@pytest.mark.parametrize("swap", [False, True])
def test_a_question_that_only_one_copy_has_is_kept(draft, swap):
    old = of(1, account(held=[("AAA", 5)], isins=[("AAA", "US0000TEST01")]))
    files = {"old.pdf": ("ibkr-activity", old), "new.pdf": ("ibkr-activity", old.replace("Cash Report\nTotal Securities Futures\nUSD\n", "Cash Report\nTotal Securities Futures\nUSD\nOther Fees 25.00 25.00 0.00\n"))}
    r = draft(dict(reversed(files.items())) if swap else files)
    assert topics(r) == ["copy"] and [q.source for q in r.questions if q.topic == "other income"] == ["new.pdf"]


def test_equal_trades_in_one_file_are_all_real(draft):
    twice = orders(*[("EUR", "AAA", "2026-03-02", "NYSE", 10, -100), ("EUR", "AAA", "2026-05-02", "NYSE", -10, 300)] * 2, isins=[("AAA", "US0000TEST01")])
    assert draft({"a.pdf": ("ibkr-trades", twice), "b.pdf": ("ibkr-trades", twice + "\n")}).totals["gains"] == 400


@pytest.mark.parametrize("kind,one,two", [
    ("ibkr-trades", of(1, TRADES), of(1, TRADES).replace("300.00", "310.00").replace("30.0000", "31.0000")),
    ("iuvo", "Dear Example Person (Investor ID 12),\n" + IUVO, "Dear Example Person (Investor ID 12),\n" + IUVO.replace("Late fees 1.00", "Late fees 2.00").replace("Total 111.00", "Total 112.00")),
])
def test_one_account_with_two_different_statements_is_refused(draft, kind, one, two):
    with pytest.raises(cli.UnreadableStatement, match="b.pdf and a.pdf are for the same account"):
        draft({"a.pdf": (kind, one), "b.pdf": (kind, two)})


@pytest.mark.parametrize("order", permutations([10, 12]))
def test_one_account_can_not_own_two_different_numbers_of_shares(draft, order):
    with pytest.raises(cli.UnreadableStatement, match="for the same account"):
        draft({f"{n}.pdf": ("ibkr-activity", of(1, account(held=[("AAA", n)], isins=[("AAA", "US0000TEST01")]))) for n in order})


def test_two_statements_without_an_account_number_that_differ(draft):
    """iuvo: 110.05 + 111.05 = 221.10. Both count until you say that they are one account."""
    other = IUVO.replace("Late fees 1.00", "Late fees 2.00").replace("Total 111.00", "Total 112.00")
    r = draft({"a.pdf": ("iuvo", IUVO), "b.pdf": ("iuvo", other)})
    assert r.totals["base"] == draft({"a.pdf": ("iuvo", IUVO)}).totals["base"] * 2 + 1
    [q] = [q for q in r.questions if q.topic == "two accounts"]
    assert "Both files show: income of 103.00 EUR; " in q.text
    # The same goes for totals of which none is the same.
    text = samples.text("bondora/01-go-and-grow")
    later = text.replace("5.00€ 7.00€ 4.00€", "6.00€ 8.00€ 5.00€").replace("account* 3.00€", "account* 3.50€")
    [q] = [q for q in draft({"a.pdf": ("bondora", text), "b.pdf": ("bondora", later)}).questions if q.topic == "two accounts"]
    assert "Both files show" not in q.text


def test_one_statement_for_each_currency(draft):
    cash = samples.text("revolut-flexible-cash/01-one-currency")
    r = draft({"a.pdf": ("revolut-flexible-cash", cash), "b.pdf": ("revolut-flexible-cash", cash.replace("EUR", "USD"))})
    assert [d["gross"] for d in r.dividends] == [1234 + 617] and not topics(r)              # 1234 USD / 2


REVOLUT = """Account Statement
Period 01 Jan {} - 31 Dec 2026
EUR Portfolio breakdown
{}EUR Transactions
{}Revolut Securities Europe UAB
"""
BOUGHT = "03 Mar 2025 10:00:00 GMT AAA Trade - Market 10 €10 Buy €100 €0 €0\n"
SOLD = "05 Mar 2026 10:00:00 GMT AAA Trade - Market 4 €20 Sell €80 €0 €0\n07 Mar 2026 10:00:00 GMT AAA Dividend €2 €0 €0\n"
HELD = "AAA Example World UCITS ETF (Acc) IE000TEST012 6 €20 €120 100%\n"


@pytest.mark.parametrize("swap", [False, True])
def test_a_statement_that_begins_earlier_adds_only_the_earlier_years(draft, swap):
    # The 10 were bought for 100, so the 4 sold cost 40 and 6 for 60 are left.
    files = {"long.pdf": ("revolut-securities", REVOLUT.format(2025, HELD, BOUGHT + SOLD)), "year.pdf": ("revolut-securities", REVOLUT.format(2026, HELD, SOLD))}
    r = draft(dict(reversed(files.items())) if swap else files)
    assert (r.totals["sale_price"], r.totals["cost"]) == (80, 40) and len(r.dividends) == 1
    assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(6, 60)] and topics(r) == ["copy"]
    assert not topics(r, "missing purchase", "earlier years", "holding", "isin")


DOUBLED = "09 Jun 2025 08:00:01 GMT AAA Stock split 10 €0 €0 €0\n"


@pytest.mark.parametrize("swap", [False, True])
def test_only_the_longer_of_two_statements_shows_an_older_split(draft, swap):
    """10 for 100 became 20, so 15 of them cost 75."""
    sold, held = "05 Mar 2026 10:00:00 GMT AAA Trade - Market 15 €10 Sell €150 €0 €0\n", HELD.replace(" 6 €20 €120", " 5 €10 €50")
    files = {"long.pdf": ("revolut-securities", REVOLUT.format(2025, held, BOUGHT + DOUBLED + sold)), "year.pdf": ("revolut-securities", REVOLUT.format(2026, held, sold))}
    r = draft(dict(reversed(files.items())) if swap else files)
    assert (r.totals["sale_price"], r.totals["cost"]) == (150, 75) and topics(r) == ["copy"] and not topics(r, "missing purchase", "split")


def test_a_split_of_this_year_tells_two_statements_apart():
    eee = ("US0000TEST50", "EEE")
    found = Records(splits=[Split(date(2026, 6, 1), eee, eee, D(2), D(1), D(10), D(20), "a.pdf")])
    assert copies._same(found, found, 2026) and not copies._same(found, Records(), 2026) and copies._same(found, Records(), 2027)


def test_an_older_split_whose_isin_only_one_statement_shows(draft):
    """All 20 are sold in 2026, so only the statement of 2025 lists them with the ISIN. They cost 100."""
    sold = "05 Mar 2026 10:00:00 GMT AAA Trade - Market 20 €10 Sell €200 €0 €0\n"
    old = REVOLUT.format(2025, HELD.replace(" 6 €20 €120", " 20 €10 €200"), BOUGHT + DOUBLED).replace("31 Dec 2026", "31 Dec 2025")
    r = draft({"long.pdf": ("revolut-securities", REVOLUT.format(2025, "", BOUGHT + DOUBLED + sold))}, {"old.pdf": ("revolut-securities", old)})
    assert (r.totals["sale_price"], r.totals["cost"]) == (200, 100) and not r.holdings and not topics(r, "split", "holding", "missing purchase")


def test_what_only_one_of_two_copies_shows_is_kept(draft):
    """A statement that ends after 31 December has no list of what you owned on that day, so its rows have no ISIN."""
    late = REVOLUT.format(2025, "", BOUGHT + SOLD).replace("31 Dec 2026", "15 Jan 2027")
    r = draft({"late.pdf": ("revolut-securities", late), "year.pdf": ("revolut-securities", REVOLUT.format(2025, HELD, BOUGHT + SOLD))})
    assert r.totals["sale_price"] == 80 and [(h["quantity"], h["cost"]) for h in r.holdings] == [(6, 60)] and topics(r) == ["copy"]
    assert not any("Download one that ends on 31 December" in q.text for q in r.questions)


def test_two_revolut_accounts(draft):
    """Your own and the robo-advisor's. Both cover the whole year, so one account would show the same."""
    robo = REVOLUT.format(2026, "", "09 Mar 2026 10:00:00 GMT BBB Trade - Market 1 €50 Buy €50 €0 €0\n10 Mar 2026 10:00:00 GMT BBB Trade - Market 1 €60 Sell €60 €0 €0\n")
    mine = REVOLUT.format(2025, HELD, BOUGHT + SOLD)
    r = draft({"a.pdf": ("revolut-securities", mine), "b.pdf": ("revolut-securities", robo)})
    assert r.totals["gains"] == 80 - 40 + 60 - 50 and not topics(r)
    r = draft({"a.pdf": ("revolut-securities", mine), "b.pdf": ("revolut-securities", robo.replace("10 Mar", "07 Mar 2026 10:00:00 GMT AAA Dividend €2 €0 €0\n10 Mar"))})
    assert [d["gross"] for d in r.dividends] == [4]                      # the same fund in both can pay the same
    assert [q.text.split("Both files show: ")[1] for q in r.questions if q.topic == "two accounts"] == ["a dividend of 2 EUR from AAA on 2026-03-07."]


def test_one_split_in_two_accounts(draft):
    # 10 shares for 100 and 5 for 50 become 20 and 10. The price paid stays 150 for all 30.
    isins = [("AAA", "US0000TEST01")]
    book = lambda n, q: of(n, orders(("EUR", "AAA", "2026-03-02", "NYSE", q, -10 * q), isins=isins))
    year = lambda n, q: of(n, account(held=[("AAA", 2 * q)], isins=[("AAA", "US0000TEST19")]).replace("Corporate Actions | Glossary\n", SPLIT.format(q, 2 * q)))
    r = draft({"a.pdf": ("ibkr-trades", book(1, 10)), "b.pdf": ("ibkr-trades", book(2, 5)), "c.pdf": ("ibkr-activity", year(1, 10)), "d.pdf": ("ibkr-activity", year(2, 5))})
    assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(30, 150)] and not topics(r, "holding")


@pytest.mark.parametrize("listed", [True, False])
@pytest.mark.parametrize("order", permutations("abc"))
def test_a_copy_belongs_to_the_account_that_owns_the_same(draft, order, listed):
    """Both accounts bought 10, and 1 share became 2: 20 + 20 shares for 200. The first doesn't list what it owned, and the second not always."""
    isins = [("AAA", "US0000TEST01")]
    book = {f"{n}.pdf": ("ibkr-trades", of(n, orders(("EUR", "AAA", "2026-03-02", "NYSE", 10, -100), isins=isins))) for n in (1, 2)}
    year = lambda held: account(held=held, isins=[("AAA", "US0000TEST19")]).replace("Corporate Actions | Glossary\n", SPLIT.format(10, 20))
    files = {"a": of(1, year([])), "b": of(2, year([("AAA", 20)] if listed else [])), "c": year([("AAA", 20)])}
    r = draft(book | {f"{n}.pdf": ("ibkr-activity", files[n]) for n in order})
    assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(40, 200)]
    asked = {q.topic: q for q in r.questions}
    assert (" b.pdf " in asked["copy"].text or not listed) and "you owned 20" in asked["holding"].text


@pytest.mark.parametrize("order", permutations(["plain", "three", "four"]))
def test_the_question_about_equal_trades_does_not_depend_on_the_order(order):
    trades = [Trade("IBKR", "AAA", "stock", day, day, "", D(q), D(a), "EUR", "x") for day, q, a in ((date(2026, 3, 2), 10, -100), (date(2026, 5, 2), -9, 300))]
    held = {"plain": ("1", []), "three": ("1", [3]), "four": ("2", [4])}
    files = [("ibkr-activity", n, "", Records(trades=trades, holdings=[Holding("AAA", "", "", D(q), "EUR", "x") for q in held[n][1]], accounts={n: held[n][0]})) for n in order]
    r = copies.once(files, 2026)
    assert len(r.trades) == 4 and sorted(q.topic for q in r.questions) == ["copy", "two accounts"]


@pytest.mark.parametrize("more", [10, 5])
def test_one_split_in_two_accounts_of_an_earlier_year(draft, more):
    old, isins = lambda text: text.replace("2026", "2025"), [("AAA", "US0000TEST01")]
    book = lambda n, q: of(n, old(orders(("EUR", "AAA", "2026-03-02", "NYSE", q, -10 * q), isins=isins)))
    year = lambda n, q: of(n, old(account(isins=[("AAA", "US0000TEST19")]).replace("Corporate Actions | Glossary\n", SPLIT.format(q, 2 * q))))
    files = {"a.pdf": ("ibkr-trades", book(1, 10)), "b.pdf": ("ibkr-trades", book(2, more)), "c.pdf": ("ibkr-activity", year(1, 10)), "d.pdf": ("ibkr-activity", year(2, more))}
    held = {"e.pdf": ("ibkr-activity", account(held=[("AAA", 20 + 2 * more)], isins=[("AAA", "US0000TEST19")]))}
    plain = {"f.pdf": ("ibkr-activity", files["d.pdf"][1].replace("Account U2\n", ""))}
    out_of_date = {"f.pdf": ("ibkr-activity", year(2, more + 1))}
    for all_files in (files, files | {"f.pdf": files["d.pdf"]}, plain | files, files | plain, files | out_of_date):         # one of them given twice changes nothing
        r = draft(held, all_files)
        assert [(h["quantity"], h["cost"]) for h in r.holdings] == [(20 + 2 * more, 100 + 10 * more)] and not topics(r, "holding")


def test_equal_purchases_in_two_accounts_of_an_earlier_year(draft):
    # 10 shares for 100 in each account. All 20 are sold this year for 500.
    old = orders(("EUR", "AAA", "2026-03-02", "NYSE", 10, -100), isins=[("AAA", "US0000TEST01")]).replace("2026", "2025")
    sold = {"now.pdf": ("ibkr-trades", orders(("EUR", "AAA", "2026-05-02", "NYSE", -20, 500), isins=[("AAA", "US0000TEST01")]))}
    r = draft(sold, {"a.pdf": ("ibkr-trades", of(1, old)), "b.pdf": ("ibkr-trades", of(2, old)), "c.pdf": ("ibkr-trades", of(1, old))})
    assert r.totals["cost"] == 200 and not topics(r, "missing purchase", "earlier years")


def test_income_that_is_entered_and_on_file(draft):
    typed = lambda *amounts: [{"platform": "iuvo", "code": "603", "amount": a, "currency": "EUR", "source": "entered by you"} for a in amounts]
    base = draft({"a.pdf": ("iuvo", IUVO)}).totals["base"]
    r = draft({"a.pdf": ("iuvo", IUVO)}, manual_income=typed("103.00"))
    assert r.totals["base"] == base + 103 and topics(r) == ["entered twice"]
    r = draft({}, manual_income=typed("7", "7.00", "0", "0"))
    assert r.totals["base"] == 14 and topics(r) == ["entered twice"]
    assert not topics(draft({"a.pdf": ("iuvo", IUVO)}, manual_income=typed("12.34")))


@pytest.mark.parametrize("choice, base, asked", [("include", {"5": 12, "7": 14}, "7"), ("exclude", {"5": 10, "7": 12}, "5")])
def test_income_on_file_that_the_draft_leaves_out_is_not_counted_twice(draft, choice, base, asked):
    """5 was paid out and 7 was added. Only one of the two counts, so only that one can be the same as what you typed in."""
    report = "Report 01/01/2026 - 12/31/2026\nGo & Grow 0€ 0€ 0€ 5.00€ 7.00€ 5.00€\nBonus income received on Bondora account* 0€\n"
    for typed, total in base.items():
        r = draft({"b.pdf": ("bondora", report)}, choices={"accrued_interest": choice}, manual_income=[{"platform": "Bondora", "code": "603", "amount": typed, "currency": "EUR", "source": "entered by you"}])
        assert r.totals["base"] == total and topics(r) == ["entered twice"] * (typed == asked)


@pytest.mark.parametrize("swap", [False, True])
def test_two_copies_become_one_with_all_that_either_shows(swap):
    day, bought = date(2026, 3, 2), date(2025, 3, 3)
    trade = lambda symbol, isin, on=day: Trade("IBKR", symbol, "stock", on, on, "", D(1), D(-10), "EUR", "x", isin)
    ask = lambda topic: Question(topic, f"About the {topic}")
    full = Records(trades=[trade("AAA", ""), trade("BBB", "US0000TEST35")], holdings=[Holding("AAA", "US0000TEST01", "", D(1), "EUR", "x")], lists_owned=["IBKR"], covered=[("IBKR", 2026)],
                   names={"AAA": "First"}, accounts={"a": "1"}, questions=[ask("tax")], notes=[ask("fee")])
    # It has more ISINs, but it doesn't list what was owned at the end, so it can only ask about that.
    part = Records(trades=[trade("AAA", "US0000TEST01"), trade("BBB", "US0000TEST35")], earlier=[trade("AAA", "US0000TEST01", bought)], covered=[("IBKR", 2025)],
                   names={"BBB": "Second"}, accounts={"b": ""}, questions=[ask("holding"), ask("rate")], notes=[ask("fee"), ask("move")])
    merged = lambda one, two: copies._merged(*(two, one) if swap else (one, two))
    r = merged(full, part)
    assert [t.isin for t in r.trades] == ["US0000TEST01", "US0000TEST35"] and [t.traded for t in r.earlier] == [bought]
    assert (r.holdings, r.lists_owned, r.names, r.accounts) == (full.holdings, ["IBKR"], {"AAA": "First", "BBB": "Second"}, {"a": "1", "b": ""})
    assert set(r.covered) == {("IBKR", 2025), ("IBKR", 2026)}
    assert [q.topic for q in r.questions] == ["tax", "rate"] and [q.topic for q in r.notes] == ["fee", "move"]
    # The shares owned are kept if only one of the files has them, and a list of what was owned counts for more than the number of shares in it.
    unlisted, more_isins = replace(full, lists_owned=[], questions=[]), Records(trades=[trade("AAA", "US0000TEST01"), trade("BBB", "US0000TEST35")])
    assert merged(unlisted, more_isins).holdings == full.holdings
    empty = Records(lists_owned=["IBKR"])
    assert merged(full, empty).holdings == full.holdings and merged(unlisted, empty).lists_owned == ["IBKR"]


@pytest.mark.parametrize("order", permutations([("1", 10), ("1", 12), ("2", 5), ("", 10)]))
def test_a_split_counts_once_for_each_account(order):
    """Account 1 has a second file that is out of date, and one without a number shows the same as that: 12 + 5."""
    split = lambda had: Split(date(2025, 6, 2), ("US0000TEST01", "AAA"), ("US0000TEST19", "AAA"), D(2), D(1), D(had), D(2 * had), f"{had}.pdf")
    (found,), _ = copies.split([(number, split(had)) for number, had in order], KEY)
    assert (found.before, found.after) == (17, 34)
