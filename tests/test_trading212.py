"""The history of Trading 212 as a CSV: what the draft makes of it, and what it refuses. Every figure and company is invented."""
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

import samples
from bgtax import cli, readback, recognise, web
from bgtax.readers import trading212
from bgtax.readers.pdf import UnreadableStatement, text_of
from test_copies import draft  # noqa: F401
from test_page import session, state  # noqa: F401

KIND = "trading212"
CSV, OLDER, SPLITS, ASKED = (samples.text(f"trading212/{name}") for name in ("01-trades-dividends-and-interest", "02-currency-in-the-heading", "03-splits", "04-rows-to-ask-about"))
HEAD = "Action,Time,ISIN,Ticker,Name,Notes,ID,No. of shares,Price / share,Currency (Price / share),Exchange rate,Total,Currency (Total),Withholding tax,Currency (Withholding tax),Transaction fee,Currency (Transaction fee)\n"
BUY = "Market buy,2026-03-02 15:00:00,US0000TEST01,AAA,Test Alpha,,T1,10,20,USD,2,100.00,EUR,,,,\n"
PAID = "Dividend (Dividend),2026-05-04 08:00:00,US0000TEST01,AAA,Test Alpha,,,10,0.85,USD,Not available,4.25,EUR,1.50,USD,,\n"


def read(*rows, year=2026):
    return trading212.history(HEAD + "".join(rows), year, "t.csv")


def said(result, topic):
    return [q.text for q in result.questions if q.topic == topic]


def test_the_draft(draft):  # noqa: F811
    """Every exchange rate is 2 for a euro. 3 of the 8 shares are sold for 90 USD, 45 EUR, and cost 3/8 of 200 USD, 37.50 EUR. The gain is 7.50.
    The dividend is 3 USD before 0.45 of tax: 5% of 1.50 is 0.08, and the 0.23 paid abroad cover it. Of the other one, 0.50 GBP or 0.25 EUR, the file shows no tax, so 0.01 is due until you say if there was some."""
    r = draft({"t.csv": (KIND, CSV)})
    sale, = r.sales
    assert (sale.symbol, sale.quantity, sale.proceeds, sale.cost, sale.status) == ("AAA", 3, 45, D("37.5"), "taxable") and r.totals["gains"] == D("7.5")
    assert [(d["gross"], d["foreign_tax"], d["due"]) for d in r.dividends] == [(D("1.5"), D("0.23"), 0), (D("0.25"), 0, D("0.01"))]
    assert [(i["code"], i["amount"]) for i in r.income] == [("603", D("0.75"))]
    asks = [q.text for q in r.questions]
    assert "BBB: 0.50 GBP on 2026-06-22. The file shows no foreign tax. Compare this with the Trading 212 app. If some was withheld, enter it, and if there was none, enter 0 under [foreign_tax] in profile.toml. " in asks
    assert any("By the purchases on file you still own 2.5 CCC, 20 BBB, 5 AAA, but no statement lists them" in text for text in asks) and not any("Revolut" in text for text in asks)


@pytest.mark.parametrize("rows, asked", [
    ([PAID], False), ([PAID, "ADR Fee,2026-05-04 08:00:00,US0000TEST01,AAA,Test Alpha,,,,,,,0.02,EUR,,,,\n"], True), ([PAID, "ADR Fee,2026-05-04 08:00:00,US0000TEST43,BBB,Test Beta,,,,,,,0.02,EUR,,,,\n"], False),
    ([PAID, "Dividend adjustment,2026-05-04 08:00:00,US0000TEST01,AAA,Test Alpha,,,,,,,0.02,EUR,,,,\n"], False),
    ([PAID.replace("(Dividend)", "(Dividends paid by us corporations)")], False), ([PAID.replace("(Dividend)", "(Dividends paid by foreign corporations)")], True),
    ([PAID.replace("(Dividend)", "(Dividends paid by foreign corporations)").replace("US0000TEST01", "DE0000TEST04")], False)])
def test_what_shows_that_an_american_isin_is_an_adr(rows, asked):
    """A bank takes the fee for an ADR, and the kind of the dividend says who paid it."""
    assert [d.named for d in read(*rows).dividends] == ["?" * asked]


def test_the_tax_that_you_enter(draft):  # noqa: F811
    r = draft({"t.csv": (KIND, CSV)}, foreign_tax={"BBB": "0"})
    assert not [q for q in r.questions if q.topic == "dividend tax"]


def test_a_sale_in_another_currency_than_dollars_asks_for_its_market(draft):  # noqa: F811
    r = draft({"t.csv": (KIND, OLDER.replace("2027-01-04", "2026-12-01"))})
    assert {(s.symbol, s.status) for s in r.sales} == {("AAA", "taxable"), ("DDD", "doubtful")}
    assert any(q.topic == "market" and "DDD (DE0000TEST04): sold on an unknown venue. The statement doesn't show the market" in q.text for q in r.questions)


def test_a_purchase_of_an_earlier_year_counts_once(draft):  # noqa: F811
    """The file of 2026 has it too: 4 for 80 USD, 40 EUR."""
    for earlier in ({}, {"old.csv": (KIND, OLDER)}):
        r = draft({"t.csv": (KIND, OLDER)}, earlier=earlier)
        assert [(s.symbol, s.quantity, s.proceeds, s.cost) for s in r.sales] == [("AAA", 4, 44, 40)] and not said(r, "missing purchase")


def test_the_days_of_an_older_file_are_still_asked_about(draft):  # noqa: F811
    """Purchases that it lacks change the gain of this year too."""
    r = draft({"t.csv": (KIND, HEAD + BUY)}, earlier={"old.csv": (KIND, OLDER.replace("2026", "2025"))})
    assert [q.source for q in r.questions if q.topic == "period"] == ["t.csv", "old.csv"]


def test_the_price_of_a_share_after_a_split(draft):  # noqa: F811
    """5 for 300 USD became 15, so 6 of them cost 120 USD, 60 EUR. They were sold for 150 USD, 75 EUR."""
    r = draft({"t.csv": (KIND, SPLITS)})
    assert [(s.symbol, s.quantity, s.proceeds, s.cost) for s in r.sales] == [("AAA", 6, 75, 60)]
    assert {(x["symbol"], x["quantity"], x["cost"]) for x in r.purchases_left} == {("AAA", 9, 180), ("FFF", D("2.8"), 35), ("FFF", D("1.2"), 12)}


def test_a_trade_of_another_share_doesnt_move_a_split():
    other = "Market buy,2026-04-01 05:00:00.000,GB0000TEST02,BBB,Test Beta,,EOF9,1.0000000000,2.00,EUR,1.00000000,,,2.00,EUR\n"
    assert [s.day for s in trading212.history(SPLITS + other, 2026, "t.csv").splits] == [s.day for s in trading212.history(SPLITS, 2026, "t.csv").splits] == [date(2026, 3, 31), date(2026, 8, 3)]


OLD = "Market buy,{},US0000TEST01,AAA,Test Alpha,,{},{}.0000000000,40.00,EUR,1,{}.00,EUR,,,,\n"
NEW = "Market {},2026-04-01 15:00:00,US0000TEST01,AAA,Test Alpha,,{},{}.0000000000,20.00,EUR,1,{}.00,EUR,,,,\n"
TURNED = "Stock split {},2026-04-01 06:00:00,US0000TEST01,AAA,Test Alpha,,{},{},,,,,,,,,\n"
FIRST = HEAD + OLD.format("2026-01-12 15:00:00", "EOF1", 5, 200) + OLD.format("2026-04-01 05:00:00", "EOF2", 1, 40) + TURNED.format("close", "EOF3", 6) + TURNED.format("open", "EOF4", 12)
SECOND = HEAD + OLD.format("2026-01-13 15:00:00", "EOG1", 10, 400) + TURNED.format("close", "EOG2", 10) + TURNED.format("open", "EOG3", 20)


@pytest.mark.parametrize("names", [("a.csv", "b.csv"), ("b.csv", "a.csv")])
def test_a_split_in_two_accounts_with_a_trade_on_its_day(draft, names):  # noqa: F811
    """16 old shares for 40 EUR each become 32 for 20 each. One of them was bought on the morning of the split. In the afternoon the other account buys 3 more for 20 each, and sells 4 for 20 each."""
    first, second = names
    left = lambda r: (sum(x["quantity"] for x in r.purchases_left), sum(x["cost"] for x in r.purchases_left))
    r = draft({first: (KIND, FIRST), second: (KIND, SECOND)})
    assert left(r) == (32, 640)
    assert [q.source for q in r.questions if "bought on 2026-04-01, before the split of that day" in q.text] == [first]
    assert not any("are on file" in q.text for q in r.questions)
    r = draft({first: (KIND, FIRST), second: (KIND, SECOND + NEW.format("buy", "EOG4", 3, 60) + NEW.format("sell", "EOG5", 4, 80))})
    assert left(r) == (31, 620) and (r.totals["sale_price"], r.totals["cost"]) == (80, 80)


def test_a_third_account_with_only_new_shares(draft):  # noqa: F811
    """Nothing in its file says that it had shares at the split, so its 3 stay 3."""
    r = draft({"a.csv": (KIND, FIRST), "b.csv": (KIND, SECOND), "c.csv": (KIND, HEAD + NEW.format("buy", "EOH1", 3, 60))})
    assert sum(x["quantity"] for x in r.purchases_left) == 35


def test_a_trade_on_the_day_of_a_split_in_a_file_that_doesnt_show_it(draft):  # noqa: F811
    """The first account has 6 old shares, which are 12 new ones. In the third one are 3 new ones, so 15 are right.
    Then: 5 old shares for 200 were all sold in the morning, for 50 each. The 10 of the second account become 20, for 400. So 20 are right, and the sale has a cost of 200.
    The files don't say so, and the draft is wrong both times. So it asks."""
    left = lambda r: (sum(x["quantity"] for x in r.purchases_left), r.totals["cost"])
    asked = lambda r: [q.text for q in r.questions if "which only" in q.text]
    r = draft({"a.csv": (KIND, FIRST), "c.csv": (KIND, HEAD + NEW.format("buy", "EOH1", 3, 60))})
    assert left(r) == (18, 0) and len(asked(r)) == 1
    assert "c.csv shows 3 AAA bought for 20 EUR each on 2026-04-01. That is the day of a split, 2 for 1, which only a.csv shows. The draft takes them as old shares. " \
           "That is right if the price is the one from before the split." in asked(r)[0]
    gone = HEAD + OLD.format("2026-01-12 15:00:00", "EOF1", 5, 200) + OLD.format("2026-04-01 05:00:00", "EOF2", 5, 250).replace("buy", "sell").replace("40.00", "50.00")
    r = draft({"a.csv": (KIND, gone), "b.csv": (KIND, SECOND)})
    assert left(r) == (25, 100) and len(asked(r)) == 1
    assert "a.csv shows 5 AAA sold for 50 EUR each on 2026-04-01. That is the day of a split, 2 for 1, which only b.csv shows. The draft takes them as new shares." in asked(r)[0]


@pytest.mark.parametrize("time, days, kind", [("06:00:00", [date(2026, 3, 31)], "new"), ("06:00:00 and 05:00:00", [date(2026, 4, 1)], "old")])
def test_a_trade_in_the_same_second_as_a_split_is_asked_about(time, days, kind):
    """Its row can't say which came first."""
    at, *sooner = time.split(" and ")
    rows = [OLD.format("2026-01-12 15:00:00", "EOF1", 5, 200), *(OLD.format(f"2026-04-01 {x}", "EOF5", 1, 40) for x in sooner), OLD.format(f"2026-04-01 {at}", "EOF2", 1, 40)]
    r = read(*rows, TURNED.format("close", "EOF3", 6), TURNED.format("open", "EOF4", 12))
    assert [s.day for s in r.splits] == days and {t.old_shares for t in r.trades if t.traded == date(2026, 4, 1)} == {kind == "old"}
    assert f"The trade in row {len(rows) + 1} has the same time as the split. The draft takes it as {kind} shares. Check that by its price." in said(r, "split")[0]
    assert "has the same time" not in said(read(*rows[:-1], TURNED.format("close", "EOF3", 6), TURNED.format("open", "EOF4", 12)), "split")[0]


def test_a_split_between_two_trades_of_one_day_is_asked_about():
    text = SPLITS.replace("Market buy,2026-01-12 15", "Market buy,2026-04-01 05")
    r = trading212.history(text, 2026, "t.csv")
    assert [s.old[1] for s in r.splits] == ["FFF"] and "AAA: 5 shares became 15 in a split on 2026-04-01. You also bought or sold some on that day before and after it" in said(r, "corporate action")[0]
    left = dict(readback.card(KIND, text, r, 2026)["left"])["asked about in your draft"]
    assert len(left) == 2 and all("AAA" in row for row in left)


@pytest.mark.parametrize("before, after, ratio", [("10", "20", (2, 1)), ("7.5", "11.25", (3, 2)), ("200", "4", (1, 50)), ("3.3333333333", "6.6666666666", (2, 1)), ("10.1234", "0.0675", (1, 150)), ("3.1234567", "1.9", (D("1.9"), D("3.1234567")))])
def test_the_ratio_of_a_split(before, after, ratio):
    """From the two numbers of shares. If no simple ratio fits, the numbers themselves are one."""
    row = "Stock split {},2026-04-01 06:00:00,US0000TEST01,AAA,Test Alpha,,T{},{},,,,,,,,,\n"
    split, = read(row.format("close", 1, before), row.format("open", 2, after)).splits
    assert (split.new_for, split.old_for) == ratio and (split.before, split.after) == (D(before), D(after))


def test_interest_taken_back_and_a_fee_on_a_payment_are_not_lost():
    paid = "Interest on cash,2026-06-30 22:00:00,,,,,T{},,,,,{},EUR,,,,\n"
    r = read(paid.format(1, "0.40"), paid.format(2, "-1.00"), PAID.replace(",,\n", ",0.25,EUR\n"))
    assert [i.amount for i in r.income] == [D("0.4")] and "Row 3: Interest on cash on 2026-06-30, -1.00 EUR. The draft leaves it out." in said(r, "other income")[0]
    assert r.dividends[0].gross == 10 and said(r, "fees")[0].startswith("Trading 212 charged 0.25 EUR in fees")


def test_what_can_not_be_right_is_refused():
    row = "Stock split {},2026-04-01 06:00:00,US0000TEST01,AAA,Test Alpha,,T1,{},,,,,,,,,\n"
    with pytest.raises(UnreadableStatement, match="row 3: a split of 5 shares into 0"):
        read(row.format("close", 5), row.format("open", 0))
    with pytest.raises(UnreadableStatement, match="row 2: the app doesn't know a tax on interest"):
        read("Interest on cash,2026-06-30 22:00:00,,,,,T1,,,,,1.00,EUR,0.10,EUR,,\n")


def test_the_order_of_the_rows_changes_nothing():
    head, *rows = SPLITS.splitlines()
    one, other = (trading212.history("\n".join([head, *those]), 2026, "t.csv") for those in (rows, rows[::-1]))
    trades = lambda r: [replace(t, seq=0, row=0) for t in r.trades]
    assert trades(one) == trades(other) and one.splits == other.splits and one.questions == other.questions


def test_a_half_of_a_split_is_asked_about():
    row = "Stock split open,2026-04-01 06:00:00,US0000TEST01,AAA,Test Alpha,,T1,20,,,,,,,,,\n"
    for rows in ((row,), (row, row.replace("open", "close").replace("AAA", "BBB").replace("TEST01", "TEST02")), (row, row.replace("open", "close").replace("04-01", "05-01"))):
        r = read(*rows)
        assert not r.splits and len(said(r, "corporate action")) == len(rows) and "The row with the old number of shares is missing" in said(r, "corporate action")[-1]


@pytest.mark.parametrize("old, new, why", [
    (",20,USD", ",20,EUR", "10 shares for 20 EUR each don't fit the total of 100.00 EUR"),
    (",2,100.00", ",1,100.00", "10 shares for 20 USD each don't fit the total of 100.00 EUR"),
    (",2,100.00", ",0,100.00", "don't fit the total"),
    (",2,100.00", ",Not available,100.00", "Exchange rate: The amount 'Not available' is not in a form the app can read"),
    (",20,USD", ",30,GBX", "10 shares for 0.3 GBP each don't fit the total of 100.00 EUR"),
    (",2,100.00", ",200,100.00", "10 shares for 20 USD each don't fit the total of 100.00 EUR"),
    (",10,20", ",-10,20", "-10 shares for 20 USD each"),
    (",10,20,USD,2,100.00", ",0,20,USD,2,0.00", "0 shares for 20 USD each"),
    (",10,20", ',"1,5",20', "The amount '1,5' is not in a form the app can read"),
    ("Market buy", "Market short", "the app doesn't know the kind of row 'Market short'"),
    ("2026-03-02 15:00:00", "02/03/2026 15:00", "Time: '02/03/2026 15:00' is not a time as this file should write it"),
    ("2026-03-02 15:00:00", "2026-03-02 15:00:00+02:00", "is not a time as this file should write it"),
    ("US0000TEST01", "", "'' is not an ISIN"),
    (",AAA,", ",,", "the ticker is missing"),
    (",,,,\n", ",3.00,USD,,\n", "the app doesn't know a tax or a fee like this on a trade"),
    (",,,,\n", ",,,2.00,GBP\n", "the app doesn't know a tax or a fee like this on a trade"),
])
def test_a_trade_that_is_not_clear_is_refused(old, new, why):
    assert read(BUY).trades[0].amount == -200
    with pytest.raises(UnreadableStatement) as error:
        read(BUY.replace(old, new, 1))
    assert str(error.value).startswith("t.csv, row 2: ") and why in str(error.value)


def test_a_fee_explains_the_difference_to_the_total():
    """A purchase has it on top and a sale without it. In the draft it isn't deducted."""
    fee = BUY.replace(",,,,\n", ",,,2.00,EUR\n")
    for row in (fee.replace("100.00", "102.00"), fee.replace("100.00", "98.00").replace("buy", "sell")):
        r = read(row)
        assert abs(r.trades[0].amount) == 200 and said(r, "fees") == ["Trading 212 charged 2.00 EUR in fees and taxes on trades and payments. They are not deducted."]
        assert read(row.replace(",2.00,EUR", ",4.00,USD")).trades == r.trades              # in the currency of the share, at 2 for a euro
        for wrong in (row.replace(",2.00,EUR", ",1.00,EUR"), row.replace("102.00", "98.00") if "102" in row else row.replace("98.00", "102.00")):
            with pytest.raises(UnreadableStatement, match="don't fit the total"):
                read(wrong)


@pytest.mark.parametrize("old, new, why", [
    ("4.25,EUR", "7.50,USD", "10 shares with 0.85 USD each and a tax of 1.50 don't fit the total of 7.50 USD"),
    ("1.50,USD", "1.50,EUR", "a tax of 1.50 EUR on a dividend in USD"),
    ("1.50,USD", "-1.50,USD", "a tax of -1.50 USD on a dividend in USD"),
])
def test_a_dividend_that_is_not_clear_is_refused(old, new, why):
    assert (read(PAID).dividends[0].gross, read(PAID).dividends[0].tax) == (10, D("1.5"))
    with pytest.raises(UnreadableStatement) as error:
        read(PAID.replace(old, new))
    assert why in str(error.value)


def test_revoluts_file_says_nothing_about_a_dividend_of_trading_212(draft):  # noqa: F811
    """Even if it has one of the same share on the same day."""
    tax = "Other income & fees\nDate,Symbol,Security name,ISIN,Country,Gross amount,Withholding tax,Net Amount,Currency\n2026-06-22,BBB,Test Beta PLC,GB0000TEST02,GB,0.60,0.10,0.50,GBP\n"
    alone, both = draft({"t.csv": (KIND, CSV)}), draft({"t.csv": (KIND, CSV), "r.csv": ("revolut-profit-loss", tax)})
    assert both.dividends == alone.dividends and said(both, "dividend tax") == said(alone, "dividend tax") and "0.50 GBP from BBB on 2026-06-22" in said(both, "dividend missing")[0]


def test_interest_of_the_same_total_counts_twice_if_its_rows_differ(draft):  # noqa: F811
    """0.40 in March in one file and 0.40 in September in the other are 0.80. The same rows are one payment, also if the time has another shape."""
    paid = "Interest on cash,2026-0{},,,,,,,,,,{},EUR,,,,\n"
    march, september, dollars = paid.format("3-31 22:00:00", "0.40"), paid.format("9-30 22:00:00", "0.40"), paid.format("3-31 22:00:00", "0.40").replace("EUR", "USD")
    counted = lambda one, other: draft({"a.csv": (KIND, HEAD + one), "b.csv": (KIND, HEAD + other)})
    r = counted(march, september)
    assert [i["amount"] for i in r.income] == [D("0.40"), D("0.40")] and r.totals["603"] == D("0.80") and not said(r, "copy")
    for one, other in ((march, march), (march, march.replace("22:00:00", "22:00:00.000").replace("0.40", "0.4"))):
        r = counted(one, other)
        assert r.totals["603"] == D("0.40") and "count" in said(r, "copy")[0]
    assert not said(counted(march, september), "two accounts")
    # The day and the total are the same, but the second isn't: 0.40 + 0.40, or 0.20 + 0.20 in dollars. Then the app also asks.
    for one, total in ((march, "0.80"), (dollars, "0.40")):
        r = counted(one, one.replace("22:00:00", "22:00:07"))
        assert r.totals["603"] == D(total) and "Both files show: income of 0.40" in said(r, "two accounts")[0]
    # Two payments of one second can be in any order: 0.40 + 0.10.
    small = paid.format("3-31 22:00:00", "0.10")
    r = counted(march + small, small + march)
    assert r.totals["603"] == D("0.50") and "count" in said(r, "copy")[0]
    # Two rows with the total of one.
    assert counted(march, paid.format("1-31 22:00:00", "0.10") + paid.format("2-28 22:00:00", "0.30")).totals["603"] == D("0.80")
    # A row in common says that it's one account, so nobody can tell which file has all of the interest.
    with pytest.raises(UnreadableStatement, match="seem to be for the same account"):
        counted(BUY + march, BUY + september)


def test_rights_are_asked_about():
    """Their label goes on after these words."""
    r = read("Equity rights,2026-06-30 06:00:00,US0000TEST01,AAA,Test Alpha,,T1,4,,,,,,,,,\n", "Equity rights exercise,2026-07-30 06:00:00,US0000TEST01,AAA,Test Alpha,,T2,4,,,,,,,,,\n")
    assert [q.split(".")[0] for q in said(r, "corporate action")] == ["Row 2: Equity rights on 2026-06-30, AAA, 4 shares", "Row 3: Equity rights exercise on 2026-07-30, AAA, 4 shares"]


def test_two_files_of_different_days_both_count(draft):  # noqa: F811
    sale = BUY.replace("2026-03-02", "2026-06-01").replace("buy", "sell").replace("T1", "T2")
    one, other = (KIND, HEAD + BUY), (KIND, HEAD + sale)
    r = draft({"a.csv": one, "b.csv": other})
    assert [(s.quantity, s.cost) for s in r.sales] == [(10, 100)] and not said(r, "two accounts") + said(r, "missing purchase")
    with pytest.raises(UnreadableStatement, match="b.csv and a.csv seem to be for the same account and year, because they have a row in common"):          # the number of a trade is in both
        draft({"a.csv": one, "b.csv": (KIND, HEAD + BUY + sale)})
    with pytest.raises(UnreadableStatement, match="b.csv and a.csv seem to be for the same account and year, because they have a row in common"):          # another number, but the same second, shares and total
        draft({"a.csv": one, "b.csv": (KIND, HEAD + BUY.replace("T1", "T9").replace(",10,", ",10.0000,") + sale)})
    r = draft({"a.csv": one, "b.csv": (KIND, HEAD + BUY.replace("T1", "T9").replace("15:00:00", "15:00:01") + sale)})
    assert "Both files show: 10 AAA bought on 2026-03-02 for 200.00 USD." in said(r, "two accounts")[0]


@pytest.mark.parametrize("number, its", [("i1", "i1"), ("", ""), ("i1", "i9")])
def test_interest_in_two_files_never_counts_twice(draft, number, its):  # noqa: F811
    """1 euro in both files, and 2 more in one of them. The columns can have another order, and the time another shape."""
    paid = "Interest on cash,2026-0{}-31 22:00:00,,,,,{},,,,,{}.00,EUR,,,,\n"
    one, other = BUY + paid.format(5, number, 1), paid.format(5, its, 1) + paid.format(7, number and "i2", 2)
    with pytest.raises(UnreadableStatement, match="seem to be for the same account and year"):
        draft({"a.csv": (KIND, HEAD + one), "b.csv": (KIND, HEAD + other)})
    moved = "\n".join(",".join([*(cells := line.split(","))[:2], *cells[5:], *cells[2:5]]) for line in (HEAD + other).replace("22:00:00", "22:00:00.000").splitlines())
    with pytest.raises(UnreadableStatement, match="seem to be for the same account and year"):
        draft({"a.csv": (KIND, HEAD + one), "b.csv": (KIND, moved)})
    older = "Action,Time,ISIN,Ticker,Name,Notes,ID,Total (EUR)\n" + f"Interest on cash,2026-05-31 22:00:00,,,,,{number},1.00\n"
    with pytest.raises(UnreadableStatement, match="seem to be for the same account and year"):
        draft({"a.csv": (KIND, HEAD + other), "b.csv": (KIND, older)})
    for one in (BUY, BUY + paid.format(8, number and "i3", 1), BUY + paid.format(7, number and "i3", 1)):               # the same amount on another day, or another account that was paid in the same second
        r = draft({"a.csv": (KIND, HEAD + one), "b.csv": (KIND, HEAD + other)})
        assert sum(i["amount"] for i in r.income) == 3 + one.count("Interest")


def test_a_sale_in_dollars_asks_for_its_market_unless_the_share_is_american(draft):  # noqa: F811
    """A fund can be traded in dollars in the EU. If that sale was tax-free, its loss can't lower other gains."""
    sold = BUY + BUY.replace("buy", "sell").replace("03-02", "05-04").replace(",10,20,USD,2,100.00", ",10,10,USD,2,50.00").replace("T1", "T2")
    status = lambda rows: [(s.status, s.result) for s in draft({"t.csv": (KIND, HEAD + rows)}).sales]
    assert status(sold) == [("taxable", -50)] and status(sold.replace("US0000TEST01", "IE0000TEST03")) == [("doubtful", -50)]


def test_a_file_from_the_page(session, tmp_path):  # noqa: F811
    for name, text in (("a.csv", CSV), ("b.plain", OLDER)):
        assert session.add(name, b"\xef\xbb\xbf" + text.encode())["type"] == KIND
    assert recognise.kind(SPLITS) == recognise.kind(ASKED) == KIND
    assert "another program saved" in session.add("c.csv", CSV.replace(",", ";").encode())["why"]
    (tmp_path / "d.csv").write_text(CSV, "utf-8")
    assert text_of(tmp_path / "d.csv") == CSV
    seen = session.check(json.dumps({"a.csv": KIND}), 2026)["a.csv"]["card"]
    assert seen["read"] == [("3 purchases", ["100.00 EUR", "30.00 GBP", "200.00 USD"]), ("1 sale", ["90.00 USD"]), ("2 dividends", ["0.50 GBP", "3.00 USD"]), ("Tax taken from dividends", ["0.45 USD"]), ("Interest", ["0.75 EUR"])]
    assert [why for why, _ in seen["left"]] == ["money you moved in or out"] and web.about(2025)["uses"][KIND]["name"] == trading212.PLATFORM == cli.BROKERS[KIND]


def test_the_page_and_the_app_agree(session, tmp_path):  # noqa: F811
    text = CSV.replace("2026", "2025")
    session.files = {"h.plain": session.add("h.plain", text.encode())}
    html = session.draft(json.dumps(state(session.files, used=[KIND])))["html"]
    assert "Was foreign tax withheld? The file shows none." in html and "Compare this with the Trading 212 app." in html
    folder = tmp_path / "in"
    (folder / "profile.toml").write_text(f'year = 2025\nemployment = {{}}\n[[documents]]\ntype = "{KIND}"\nfile = "h.plain"\n')
    app = cli.load(folder, folder / "profile.toml")
    assert app.draft().totals == session.case.draft().totals and app.draft().totals["gains"] > 0
    made, _ = app.write(tmp_path / "out")
    assert (made / "Trading212_2025_508_8141.csv").read_text("utf-8") == text


def test_the_card_says_what_is_left_out():
    card = lambda text: {why: len(rows) for why, rows in readback.card(KIND, text, trading212.history(text, 2026, "t.csv"), 2026)["left"]}
    assert card(OLDER) == {"before 2026": 1, "after 2026": 1} and card(ASKED) == {"asked about in your draft": 5} and not card(SPLITS)
    assert card(HEAD + BUY + "Interest on cash,2026-06-30 22:00:00,,,,,T2,,,,,-1.00,EUR,,,,\n") == {"asked about in your draft": 1}
