"""Crypto: Revolut's account statement for it, and what the draft makes of coins. Every figure and coin is invented, and worked out by hand in the comments."""
import csv
import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import openpyxl
import pytest

import samples
from bgtax import cli, guide, mask, readback, recognise
from bgtax.engine import load_rules
from bgtax.model import COIN, Records
from bgtax.rates import Rates
from bgtax.report import as_html
from bgtax.readers import revolut_crypto
from bgtax.readers.pdf import UnreadableStatement, text_of
from bgtax.workbooks import write_year
from test_copies import RATES, draft  # noqa: F401
from test_engine import lot, run, sale
from test_page import session, state  # noqa: F401

KIND = "revolut-crypto"
ONE, TWO = (samples.text(f"{KIND}/{name}") for name in ("01-bought-staked-and-sold", "02-newest-first-with-gaps"))
HEAD = ONE.splitlines(True)[0]


def file(*rows):
    """(symbol, kind, quantity, price, value, day), with a time at noon"""
    return HEAD + "".join(f'{coin},{kind},{quantity},{price},{value},€0.00,"{d:%b} {d.day}, {d.year}, 12:00:00 PM"\n' for coin, kind, quantity, price, value, d in rows)


def read(*rows, year=2026):
    return revolut_crypto.statement(file(*rows), year, "c.csv")


def said(result, topic):
    return [q.text for q in result.questions if q.topic == topic]


BUY, SELL = ("AAQ", "Buy", 2, "€10.00", "€20.00", date(2025, 3, 4)), ("AAQ", "Sell", 1, "€15.00", "€15.00", date(2026, 3, 4))


def test_the_draft(draft):  # noqa: F811
    """AAQ: 2 for 2000 and 1 for 1600, so 1.5 cost 3600 / 3 x 1.5 = 1800. They were sold for 2250, a gain of 450.
    ZZT: 500 for 400 and 10 as rewards for nothing, so 255 cost 400 / 510 x 255 = 200. They were sold for 153, a loss of 47.
    The fees of 42.50 aren't deducted. 403 less 10% is 362.70. The rewards were worth 3.60, 6.60 and 2.50."""
    r = draft({"c.csv": (KIND, ONE)})
    t = r.totals
    assert [t[k] for k in ("crypto_price", "crypto_cost", "crypto_gains", "crypto_losses")] == [2403, 2000, 450, 47]
    assert (t["net_sales"], t["sale_costs"], t["taxable_sales"], t["606"]) == (403, D("40.3"), D("362.7"), D("12.7"))
    assert [t[k] for k in ("sale_price", "cost", "gains", "losses")] == [0, 0, 0, 0] and not r.holdings
    assert {s.reason for s in r.sales} == {"Crypto is not on the list of exempt instruments"}
    assert all("crypto" in s.decisions for s in r.sales)
    assert [("reward_price" in s.decisions) for s in sorted(r.sales, key=lambda s: s.symbol)] == [False, True]
    assert not said(r, "holding") and not said(r, "missing purchase")


@pytest.mark.parametrize("choices, zzt, income", [
    ({}, 200, {"606": D("12.7")}),
    ({"reward_price": "value"}, D("205.1"), {"606": D("12.7")}),                      # (400 + 3.60 + 6.60) / 510 x 255
    ({"staking": "603"}, 200, {"603": D("10.2"), "606": D("2.5")}),
    ({"free_coins": "sale"}, 200, {"606": D("10.2")}),
    ({"reward_price": "value", "lots": "fifo"}, 204, {"606": D("12.7")}),             # the oldest 255 are of those that cost 0.80 each
])
def test_what_you_can_choose(draft, choices, zzt, income):  # noqa: F811
    r = draft({"c.csv": (KIND, ONE)}, choices=choices)
    cost, = [s.cost for s in r.sales if s.symbol == f"ZZT{COIN}"]
    assert cost == zzt and {k: r.totals[k] for k in ("603", "606") if r.totals[k]} == income


def test_coins_for_nothing_that_are_taxed_only_when_you_sell_them(draft):  # noqa: F811
    """10 worth 2.50 were sold for 5. If they weren't income, all of the 5 is a gain, whatever the choice about the price of rewards is."""
    rows = file(("QKL", "Learn reward", 10, "€0.25", "€2.50", date(2026, 5, 4)), ("QKL", "Sell", 10, "€0.50", "€5.00", date(2026, 6, 4)))
    for choices, gain, income in (({}, 5, "2.5"), ({"reward_price": "value"}, D("2.5"), "2.5"), ({"free_coins": "sale", "reward_price": "value"}, 5, "0")):
        r = draft({"c.csv": (KIND, rows)}, choices=choices)
        assert (r.totals["crypto_gains"], r.totals["606"]) == (gain, D(income))
        assert [n.topic for n in r.notes if n.topic == "free_coins"] == ["free_coins"] * (income == "0")


def test_shares_and_coins_have_a_row_each_and_one_sum():
    """Shares: 500 for 300, a gain of 200. Coins: 80 for 110, a loss of 30. 200 - 30 = 170, less 10% is 153. The loss of one lowers the gain of the other."""
    bought, sold = (replace(sale(q, amount, "", "crypto", isin="", day=day), symbol=f"TST{COIN}") for q, amount, day in ((10, -110, date(2025, 3, 2)), (-10, 80, date(2026, 3, 2))))
    t = run(trades=[sale(-10, 500, "NYSE"), sold], earlier=[bought], lots=[lot(10, 300)]).totals
    assert [t[k] for k in ("sale_price", "cost", "gains", "losses")] == [500, 300, 200, 0]
    assert [t[k] for k in ("crypto_price", "crypto_cost", "crypto_gains", "crypto_losses")] == [80, 110, 0, 30]
    assert (t["all_gains"], t["all_losses"], t["net_sales"], t["taxable_sales"]) == (200, 30, 170, 153)


def test_a_share_with_the_symbol_of_a_coin_is_something_else(draft):  # noqa: F811
    stock = samples.text("revolut-excel/01-one-year").replace("TSTB", "AAQ")
    both, coins, shares = draft({"s.csv": ("revolut-excel", stock), "c.csv": (KIND, ONE)}), draft({"c.csv": (KIND, ONE)}), draft({"s.csv": ("revolut-excel", stock)})
    assert {k: both.totals[k] for k in ("crypto_cost", "crypto_gains")} == {k: coins.totals[k] for k in ("crypto_cost", "crypto_gains")} and both.totals["gains"] == shares.totals["gains"]
    assert {x["symbol"] for x in both.purchases_left} == {x["symbol"] for x in [*coins.purchases_left, *shares.purchases_left]}


def test_tiny_rewards_are_neither_lost_nor_missing(draft):  # noqa: F811
    """300 rewards of 0.0000008 at 2000 each are worth 0.0016, and the file writes 0.00. 214 of them are of 2025. The 86 of 2026 are 0.1376 of income.
    0.01 were bought for 20. All 0.01024 are sold for 30.72. By the value, they had cost 20 + 300 x 0.0016 = 20.48."""
    days = [date(2025, 6, 1) + timedelta(n) for n in range(300)]
    rows = file(("AAQ", "Buy", "0.01", '"€2,000.00"', "€20.00", date(2025, 1, 5)), *(("AAQ", "Staking reward", "0.0000008", '"€2,000.00"', "€0.00", d) for d in days),
                ("AAQ", "Sell", "0.01024", '"€3,000.00"', "€30.72", date(2026, 9, 1)))
    assert sum(d.year == 2026 for d in days) == 86
    for lots in ("average", "fifo"):
        r = draft({"c.csv": (KIND, rows)}, choices={"reward_price": "value", "lots": lots})
        assert (r.totals["crypto_cost"], r.totals["606"]) == (D("20.48"), D("0.14")) and not r.purchases_left and not said(r, "missing purchase")


def test_a_purchase_that_you_typed_in(draft, tmp_path):  # noqa: F811
    """40 ZZT came from elsewhere. Without their purchase, 100 of the 140 sold had cost 101.30. With it, all 140 cost 101.30 + 30."""
    sold = TWO.replace(HEAD, HEAD + 'ZZT,Sell,146.25,£2.00,£292.50,,"Dec 1, 2026, 9:00:00 AM"\n')
    (tmp_path / "old.csv").write_text(f"symbol,acquired,quantity,cost,currency\nZZT{COIN},2024-03-01,40,30,GBP\n")
    without, with_it = draft({"c.csv": (KIND, sold)}), draft({"c.csv": (KIND, sold)}, opening_purchases="old.csv")
    cost = lambda r: [round(s.cost, 6) for s in r.sales if s.symbol == f"ZZT{COIN}"]
    assert cost(without) == [D("50.65")] and said(without, "missing purchase")[0].startswith("40 of the 146.25 ZZT (crypto) sold have no purchase on file.") and "enter that purchase with the symbol ZZT (crypto)" in said(without, "missing purchase")[0]            # 2 GBP are 1 EUR
    assert cost(with_it) == [D("65.65")] and not said(with_it, "missing purchase")


def test_the_files_for_next_year(draft, tmp_path):  # noqa: F811
    """The list of purchases has no coins, because their file has all of them since the first one. Next year the two are used together."""
    sold = file(BUY, ("AAQ", "Sell", 1, "€12.00", "€12.00", date(2025, 5, 5)))
    r = draft({"c.csv": (KIND, sold), "s.csv": ("revolut-excel", samples.text("revolut-excel/01-one-year").replace("2026-", "2025-"))}, year=2025)
    assert f"AAQ{COIN}" in {x["symbol"] for x in r.purchases_left}
    folder = write_year(tmp_path / "out", [], r, Records(), Rates(csv.DictReader(RATES.splitlines())))
    saved = (folder / "Покупки за 2026.csv").read_text("utf-8")
    assert "TSTA" in saved and "AAQ" not in saved
    book = openpyxl.load_workbook(folder / "Капиталови Продажби 2025.xlsx")
    assert "Криптоактиви EUR" in {cell for sheet in book for row in sheet.values for cell in row}
    assert {c.number_format for row in book.active.iter_rows(min_col=3, max_col=3) for c in row if isinstance(c.value, int | float | D)} == {"#,##0.####", "#,##0.########"}          # 0.00012345 of a coin is worth something
    (tmp_path / "Покупки за 2026.csv").write_text(saved, "utf-8")
    r = draft({"c.csv": (KIND, sold + file(SELL).split("\n", 1)[1])}, opening_purchases="Покупки за 2026.csv")
    assert (r.totals["crypto_price"], r.totals["crypto_cost"]) == (15, 10) and "TSTA" in {x["symbol"] for x in r.purchases_left} and not said(r, "missing purchase")


def test_an_older_file_of_the_same_account(draft):  # noqa: F811
    """The newer one has all of its rows, so the older one isn't needed."""
    early = "QKL", "Buy", 1, "€1.00", "€1.00", date(2026, 1, 20)
    with pytest.raises(UnreadableStatement, match="because they have a row in common, but they don't show the same. Keep only"):
        draft({"c.csv": (KIND, file(BUY, early, SELL)), "d.csv": (KIND, file(BUY, early))})


def test_two_accounts(draft):  # noqa: F811
    other = file(("AAQ", "Buy", 1, "€40.00", "€40.00", date(2025, 4, 4)), ("ZZT", "Buy", 1, "€1.00", "€1.00", date(2026, 4, 4)))
    assert draft({"c.csv": (KIND, file(BUY, SELL)), "d.csv": (KIND, other)}).totals["crypto_cost"] == 20           # (20 + 40) / 3


def test_the_order_of_the_rows_changes_nothing(draft):  # noqa: F811
    head, *rows = TWO.splitlines(True)
    there, back = (draft({"c.csv": (KIND, text)}) for text in (TWO, head + "".join(rows[::-1])))
    assert there.totals == back.totals and [q.text for q in there.questions] == [q.text for q in back.questions]


@pytest.mark.parametrize("old, new, says", [
    ("Staking reward", "Airdrop", "the app doesn't know the kind of row 'Airdrop'"),
    ("AAQ,Buy,2", ",Buy,2", "the symbol or the quantity is missing"),
    ("AAQ,Buy,2", "AAQ,Buy,0", "the symbol or the quantity is missing"),
    ("AAQ,Buy,2", "AAQ,Buy,-2", "the symbol or the quantity is missing"),
    ('"€1,000.00","€2,000.00"', ",", "the value is missing"),
    ('"€2,000.00",€20.00', "-€2000.00,€20.00", "can't both be right"),
    ('"€2,000.00",€20.00', "£2000.00,€20.00", "can't both be right"),
    ("Nov 3, 2025", "03/11/2025", "is not a time as this file should write it"),
    ("Nov 3, 2025", "Nov 31, 2025", "is not a time as this file should write it"),
    ("Fees,Date\n", "Fees,Date,Tax\n", "the app doesn't know the column 'Tax', and it says '5'"),
])
def test_what_is_refused(old, new, says):
    text = ONE.replace(old, new, 1)
    if "Tax" in new:
        text = text.replace('AM"\n', 'AM",5\n', 1)
    assert text != ONE
    with pytest.raises(UnreadableStatement, match=says):
        revolut_crypto.statement(text, 2026, "c.csv")


def test_other_years():
    with pytest.raises(UnreadableStatement, match="only from 2025 on"):
        read(BUY, year=2024)
    with pytest.raises(UnreadableStatement, match="no rows for 2026. Download"):
        read(BUY)
    with pytest.raises(UnreadableStatement, match="no rows for 2025. Download"):
        read(SELL, year=2025)
    r = read(BUY, SELL, year=2025)
    assert [t.quantity for t in r.trades] == [2] and not r.earlier


@pytest.mark.parametrize("value, asked", [("€60.00", 0), ("€60.01", 0), ("€59.99", 0), ("€60.02", 0), ("€60.03", 1), ("€59.90", 1)])
def test_a_value_that_is_rounded_is_no_question(value, asked):
    """2 x 30.00. The price can be up to 0.005 off and the value a cent, so 0.02 are fine."""
    r = read(("AAQ", "Buy", 2, "€30.00", value, date(2026, 3, 4)))
    assert len(said(r, "crypto")) == asked and r.trades[0].amount == -D(value[1:])


def test_a_question_only_when_there_is_something_to_ask():
    assert not said(read(BUY, SELL), "crypto") and not said(read(BUY, SELL), "fees")
    sent = lambda kind, year: said(read(BUY, SELL, ("AAQ", kind, "0.5", "€10.00", "€5.00", date(year, 2, 2))), "crypto")
    assert not sent("Send", 2025) and "You sent 0.5 AAQ in 2026" in sent("Send", 2026)[0]            # what you sent a year ago was a question of that year
    assert "You received 0.5 AAQ" in sent("Receive", 2025)[0] and not sent("Stake", 2026) and not sent("Unstake", 2026)


@pytest.mark.parametrize("day, time, asked", [("Dec 31, 2025", "9:30:00 PM", 1), ("Dec 31, 2025", "8:30:00 PM", 0), ("Jan 1, 2026", "2:59:00 AM", 1), ("Jan 1, 2026", "3:01:00 AM", 0), ("Dec 31, 2026", "11:00:00 PM", 1), ("Jan 1, 2027", "12:30:00 AM", 1)])
def test_a_sale_around_new_year(day, time, asked):
    text = file(BUY, SELL) + f'AAQ,Sell,0.5,€15.00,€7.50,€0.00,"{day}, {time}"\n'
    assert len([x for x in said(revolut_crypto.statement(text, 2026, "c.csv"), "crypto") if "time zone" in x]) == asked


def test_a_reward_around_new_year():
    text = file(BUY, SELL) + 'AAQ,Staking reward,0.5,€15.00,€7.50,€0.00,"Jan 1, 2026, 1:00:00 AM"\n'
    assert "Staking reward 0.5 AAQ (2026-01-01, 01:00)" in said(revolut_crypto.statement(text, 2026, "c.csv"), "crypto")[0]


def test_what_you_bought_after_the_sale_does_not_count_for_it(draft):  # noqa: F811
    """1 for 10 a year ago. On the day of the sale another one for 30, an hour after it. Before it, the average price would be 20."""
    rows = file(("AAQ", "Buy", 1, "€10.00", "€10.00", date(2025, 3, 4)), SELL, ("AAQ", "Buy", 1, "€30.00", "€30.00", date(2026, 3, 4)))
    after, before = rows.replace("2026, 12:00:00 PM", "2026, 9:00:00 AM", 1), HEAD + "".join(rows.replace("2026, 12:00:00 PM", "2026, 9:00:00 PM", 1).splitlines(True)[1:])
    assert [draft({"c.csv": (KIND, x)}).totals["crypto_cost"] for x in (after, before)] == [10, 20]


def test_rewards_of_an_earlier_year(draft):  # noqa: F811
    """1 for 10 and 1 as a reward worth 6 in 2025. Of the 2, one is sold. Its price is 10 / 2, or 16 / 2. The income was that of 2025."""
    rows = file(("AAQ", "Buy", 1, "€10.00", "€10.00", date(2025, 3, 4)), ("AAQ", "Staking reward", 1, "€6.00", "€6.00", date(2025, 4, 4)), SELL)
    for price, cost in (("zero", 5), ("value", 8)):
        r = draft({"c.csv": (KIND, rows)}, choices={"reward_price": price})
        assert (r.totals["crypto_cost"], r.totals["606"]) == (cost, 0)


def test_coins_that_you_own_are_not_asked_about(draft, tmp_path):  # noqa: F811
    """The return has no list for them, also not for those that you typed in."""
    (tmp_path / "old.csv").write_text(f"symbol,acquired,quantity,cost,currency\nQKL{COIN},2024-03-01,40,30,EUR\nTSTZ,2024-03-01,4,30,EUR\n")
    r = draft({"c.csv": (KIND, file(BUY, SELL))}, opening_purchases="old.csv")
    asked = " ".join(said(r, "holding"))
    assert "TSTZ" in asked and "QKL" not in asked and "AAQ" not in asked


def test_a_sale_of_an_earlier_year_without_a_purchase(draft):  # noqa: F811
    rows = file(("AAQ", "Sell", 3, "€10.00", "€30.00", date(2025, 2, 4)), BUY, SELL)
    r = draft({"c.csv": (KIND, rows)})
    text, = said(r, "missing purchase")
    assert r.totals["crypto_cost"] == 10
    assert "3 AAQ (crypto), sold by 2025-02-04, have no purchase on file" in text and text.endswith("If you got them from somewhere else, enter that purchase with the symbol AAQ (crypto).")


@pytest.mark.parametrize("typed, sold, asked", [
    ("2024-01-02,3", "3", ""),                  # all 3 had a purchase
    ("2024-01-02,2.5", "3", "0.5 AAQ"),
    ("2025-02-04,3", "3", ""),                  # on one day the purchase counts first
    ("2025-02-05,3", "3", "3 AAQ"),             # it was later than the sale
    ("2024-01-02,3", "3.0000000001", ""),       # a trace of rounding
])
def test_a_typed_purchase_covers_an_older_sale(draft, tmp_path, typed, sold, asked):  # noqa: F811
    (tmp_path / "old.csv").write_text(f"symbol,acquired,quantity,cost,currency\nAAQ{COIN},{typed},30,EUR\n")
    r = draft({"c.csv": (KIND, file(("AAQ", "Sell", sold, "€10.00", "€30.00", date(2025, 2, 4)), BUY, SELL))}, opening_purchases="old.csv")
    assert [q.split(" (crypto)")[0] for q in said(r, "missing purchase")] == [asked] * bool(asked)


def test_an_older_sale_and_purchase_of_one_day(draft):  # noqa: F811
    """Without their order the purchase counts first, so nothing is missing."""
    rows = file(("AAQ", "Sell", 2, "€10.00", "€20.00", date(2025, 2, 4)), ("AAQ", "Buy", 2, "€9.00", "€18.00", date(2025, 2, 4)), BUY, SELL)
    assert not said(draft({"c.csv": (KIND, rows)}), "missing purchase")


def test_an_older_sale_without_a_purchase_matters_only_for_a_sale_of_this_year(draft):  # noqa: F811
    rows = file(("AAQ", "Sell", 3, "€10.00", "€30.00", date(2025, 2, 4)), BUY, ("ZZT", "Buy", 1, "€1.00", "€1.00", date(2026, 4, 4)))
    assert not said(draft({"c.csv": (KIND, rows)}), "missing purchase")


def test_a_typed_purchase_counts_next_to_the_saved_list(tmp_path, monkeypatch):
    """The list that the app saved has no coins. So a purchase of coins that you type in each year isn't one that the list had left out: 2 for 20 and 2 for 60, so 1 cost 20."""
    (tmp_path / "2026").mkdir()
    (tmp_path / "2026" / "Покупки за 2026.csv").write_text("symbol,isin,acquired,quantity,cost,currency,deductible,source\nTSTA,US0000TEST01,2025-02-03,3,30,EUR,30,x\n", "utf-8")
    (tmp_path / "mine.csv").write_text(f"symbol,acquired,quantity,cost,currency\nAAQ{COIN},2024-03-01,2,60,EUR\n")
    (tmp_path / "rates.csv").write_text(RATES)
    (tmp_path / "c.csv").write_bytes(b"invented")
    monkeypatch.setattr(cli, "text_of", lambda *a, **k: file(BUY, SELL))
    r = cli.open_case(tmp_path, {"year": 2026, "employment": {}, "rates": "rates.csv", "documents": [{"type": KIND, "file": "c.csv"}], "earlier": ["2026"], "opening_purchases": "mine.csv"}, tmp_path).draft()
    assert r.totals["crypto_cost"] == 20 and not said(r, "earlier years")


def test_a_purchase_that_you_typed_in_and_the_file_has_too(draft, tmp_path):  # noqa: F811
    (tmp_path / "old.csv").write_text(f"symbol,acquired,quantity,cost,currency\nAAQ{COIN},2025-03-04,2,20,EUR\n")
    r = draft({"c.csv": (KIND, file(BUY, SELL))}, opening_purchases="old.csv")
    assert r.totals["crypto_cost"] == 10 and [x["quantity"] for x in r.purchases_left] == [1]


def test_which_file_it_is(tmp_path):
    assert recognise.kind(ONE) == KIND and recognise.is_csv(ONE) and recognise.kind(samples.text("revolut-excel/01-one-year")) == "revolut-excel"
    book = openpyxl.Workbook()
    for row in (line.split(",") for line in file(BUY, SELL).replace('"', "").replace(", ", "|").splitlines()):
        book.active.append([cell.replace("|", ", ") for cell in row])
    book.save(tmp_path / "c.xlsx")
    text = text_of(tmp_path / "c.xlsx")
    assert recognise.kind(text) == KIND and [t.quantity for t in revolut_crypto.statement(text, 2026, "c").trades] == [-1]


def test_its_card_on_the_page(session):  # noqa: F811
    assert session.add("c.csv", ONE.encode())["type"] == KIND
    shown = session.draft(json.dumps(state({"c.csv": {"type": KIND}}, year=2026, used=["crypto"])))["html"]
    assert "5082" in shown and "is missing" not in shown


def test_every_row_has_a_name_on_the_card():
    c = readback.card(KIND, ONE, revolut_crypto.statement(ONE, 2026, "c"), 2026)
    assert not c["unread"] and not c["differs"] and dict(map(tuple, c["read"]))["Rewards for staking"] == ["10.20 EUR"] and dict(map(tuple, c["read"]))["2 sales of crypto"] == ["2,403.00 EUR"]
    c = readback.card(KIND, ONE.replace("Learn reward", "Invented"), revolut_crypto.statement(ONE, 2026, "c"), 2026)
    assert len(c["unread"]) == 1
    left = dict(readback.card(KIND, TWO, revolut_crypto.statement(TWO, 2026, "c"), 2026)["left"])
    assert {k: len(v) for k, v in left.items()} == {"after 2026": 1, "before 2026": 2, "asked about in your draft": 3}          # a transfer to you is asked about whenever it was


def test_the_rows_of_the_form(draft):  # noqa: F811
    """Row 2 of table 2 is for crypto, with code 5082. The row for shares is there only if you sold some."""
    rules = load_rules(2026)
    stock = "revolut-excel", samples.text("revolut-excel/01-one-year")
    only, both, shares = draft({"c.csv": (KIND, ONE)}), draft({"c.csv": (KIND, ONE), "s.csv": stock}), draft({"s.csv": stock})
    assert "5082" in as_html(both, rules) and "5082" not in as_html(shares, rules)
    made = draft({"c.csv": (KIND, TWO)})
    made.questions = [q for q in made.questions if q.topic == "crypto"]
    assert {*guide.waits_for(made)} == {"sales", "income"}
    for made, rows, lead in ((only, [["2", "5082", "2403.00", "2000.00", "450.00", "47.00"]], "Sales of crypto"),
                             (shares, [["1", "508"]], "Sales of shares and loans"),
                             (both, [["1", "508"], ["2", "5082", "2403.00", "2000.00", "450.00", "47.00"]], "Sales of shares, loans and crypto")):
        page, = [p for p in guide.pages(made, rules) if p.key == "5"]
        found = [[getattr(c, "value", c) for c in r] for t in page.tables for r in t.rows if "508" in r[1]]
        assert page.lead == lead and [r[:len(x)] for r, x in zip(found, rows, strict=True)] == rows


def test_the_safe_copy_reads_the_same():
    """Its numbers are invented, but the kind of each row, AM or PM and the currency stay."""
    shape = lambda text: [(row["Type"], row["Date"][-2:], row["Value"][:1], bool(row["Price"])) for row in (r for _, r in sorted(revolut_crypto.table(text), key=lambda x: x[1].n))]
    for text in (ONE, TWO):
        copied = mask.Mask(2026).table(text, KIND)
        assert shape(copied) == shape(text) and "AAQ" not in copied and "ZZT" not in copied
