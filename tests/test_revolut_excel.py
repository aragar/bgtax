"""Revolut's account statement as an Excel file or a CSV: what the draft makes of it, and what it refuses. Every figure and share is invented."""
import json
import re
from datetime import date, datetime
from decimal import Decimal as D

import openpyxl
import pytest

import samples
from bgtax import cli, history, readback, recognise, web
from bgtax.readers import revolut_excel
from bgtax.readers.pdf import UnreadableStatement, text_of
from test_copies import draft, shares  # noqa: F401
from test_page import session, state  # noqa: F401

KIND, PDF = "revolut-excel", "revolut-securities"
ONE, YEARS, ASKED = (samples.text(f"{KIND}/{name}") for name in ("01-one-year", "02-several-years", "03-rows-to-ask-about"))
HEAD = "Date,Ticker,Type,Quantity,Price per share,Total Amount,Currency,FX Rate\n"
PAID_IN = "2026-01-05T09:00:00.000Z,,CASH TOP-UP,,,$900,USD,1.25\n"
BUY = "2026-03-02T14:30:00.000Z,TSTA,BUY - MARKET,4,$25.00,$100,USD,1.25\n"
SELL = "2026-06-01T14:30:00.000Z,TSTA,SELL - MARKET,4,$30.00,$120,USD,1.25\n"
SPLIT = "2026-04-01T06:00:00.000Z,TSTA,STOCK SPLIT,{},,$0,USD,1.25\n"
# The same account as in ONE. There the total of the purchase of TSTB has 1.25 of costs in it, and that of the sale 0.02.
SAME = """Account Statement
Period 01 Jan 2026 - 31 Dec 2026
USD Portfolio breakdown
Symbol Company ISIN Quantity Price Value % of Portfolio
TSTA Example Company US0000TEST01 12 US$13 US$156 60%
TSTB Example World UCITS ETF IE0000TEST03 2.5 US$41.60 US$104 40%
Positions Value US$260 100%
USD Transactions
Date Symbol Type Quantity Price Side Value Fees Commission
02 Feb 2026 09:00:00 GMT Cash top-up US$700 US$0 US$0
03 Feb 2026 14:30:00 GMT TSTA Trade - Market 10 US$20 Buy US$200 US$0 US$0
04 Feb 2026 15:45:10 GMT TSTB Trade - Limit 2.5 US$48.40 Buy US$121 US$0 US$1.25
01 Apr 2026 06:00:00 GMT TSTA Stock split 10 US$0 US$0 US$0
05 May 2026 14:30:00 GMT TSTA Trade - Market 8 US$12.50 Sell US$100 US$0.02 US$0
15 Jun 2026 10:00:00 GMT TSTA Dividend US$2.55 US$0 US$0
30 Jun 2026 08:00:00 GMT Custody fee -US$0.05 US$0 US$0
30 Jul 2026 08:00:00 GMT Robo management fee -US$0.12 US$0 US$0
Revolut Securities Europe UAB
"""


def read(*rows, year=2026):
    return revolut_excel.statement(HEAD + "".join(rows), year, "t.csv")


def said(result, topic):
    return [q.text for q in result.questions if q.topic == topic]


def test_the_times_of_two_trades_on_one_day_give_their_order():
    trades = read(PAID_IN, BUY, SELL.replace("06-01T14:30:00", "03-02T14:30:01")).trades
    assert [t.quantity for t in sorted(trades, key=lambda t: t.seq)] == [4, -4] and history.in_order(trades, lambda t: t.symbol) == {("TSTA", date(2026, 3, 2))}


def test_the_draft(draft):  # noqa: F811
    """Every exchange rate is 2 for a euro. 10 for 200 USD became 20, so 8 cost 80 USD, 40 EUR. They were sold for 99.98 USD, 49.99 EUR. The market isn't known, so the gain of 9.99 is taxed.
    The dividend is 1.28 EUR, and until you say what was withheld, 5% of it is due."""
    r = draft({"t.csv": (KIND, ONE)})
    sale, = r.sales
    assert (sale.symbol, sale.quantity, sale.proceeds, sale.cost, sale.status) == ("TSTA", 8, D("49.99"), 40, "doubtful") and r.totals["gains"] == D("9.99")
    assert [(d["gross"], d["foreign_tax"], d["due"], d["tax_known"]) for d in r.dividends] == [(D("1.28"), 0, D("0.06"), False)]
    assert "The statement doesn't show the market" in said(r, "market")[0] and "2.55 USD on 2026-06-15" in said(r, "dividend tax")[0]
    assert not r.holdings and "you still own 12 TSTA, 2.5 TSTB, but no statement lists them" in " ".join(said(r, "holding"))


def test_the_isin_that_you_enter(draft):  # noqa: F811
    """With it a sale of an American share in dollars needs no market."""
    r = draft({"t.csv": (KIND, ONE)}, isins={"TSTA": "US0000TEST01", "TSTB": "IE0000TEST03"})
    assert not said(r, "isin") + said(r, "market") and r.sales[0].status == "taxable"
    assert said(draft({"t.csv": (KIND, ONE)}, isins={"TSTA": "US0000TEST01"}), "isin")


def test_purchases_of_earlier_years(draft):  # noqa: F811
    """6 for 180 EUR became 2, both sold for 190. The purchase of TSTE is missing, so all of its 40 is gain. The same file as an older document changes nothing."""
    one, two = draft({"t.csv": (KIND, YEARS)}), draft({"t.csv": (KIND, YEARS)}, earlier={"old.csv": (KIND, YEARS)})
    for r in (one, two):
        assert [(s.symbol, s.proceeds, s.cost) for s in r.sales] == [("TSTC", 190, 180), ("TSTE", 40, 0)] and "1 of the 1 TSTE sold have no purchase" in said(r, "missing purchase")[0]
    assert shares(one) == shares(two)


def test_what_an_older_file_leaves_open_is_still_asked(draft):  # noqa: F811
    old = YEARS.split("2026-01-12")[0]
    r = draft({"t.csv": (KIND, HEAD + BUY)}, earlier={"old.csv": (KIND, old)})
    assert any("Its first row is of 2024-03-04" in text for text in said(r, "period")) and any("looks like 1 for 3" in text for text in said(r, "corporate action"))


@pytest.mark.parametrize("quantity, price, total, sold, amount, costs", [
    ("4", "$25.00", "$100", False, "-100", 0),
    ("4", "$25.00", "$101", False, "-100", "1.00"),
    ("4", "$25.00", "$99.50", True, "100", "0.50"),
    ("4", "$25.00", "$100.03", False, "-100.03", 0),                # by a cent for the total and half a cent for each share, the price can be rounded
    ("4", "$25.00", "$100.04", False, "-100", "0.04"),
    ("4", "$25.00", "$99.97", False, "-99.97", 0),
    ("1000", "$0.12", "$123.40", False, "-123.4", 0),
    ("1000", "$0.1234", "$124.40", False, "-123.4", "1.00"),        # this price has more digits, so it is exact enough
    ('"0,5"', "USD 25.00", "USD 12.50", False, "-12.5", 0),
    ('"1,234.5"', "$2", "$2,469", False, "-2469", 0),
])
def test_what_revolut_took_for_a_trade(quantity, price, total, sold, amount, costs):
    row = f'2026-03-02T14:30:00Z,TSTA,{"SELL" if sold else "BUY"} - MARKET,{quantity},{price},"{total}",USD,1.25\n'
    r = read(PAID_IN, row)
    assert r.trades[0].amount == D(amount)
    assert not said(read(PAID_IN.replace("2026", "2027"), row, year=2027), "fees")               # they are of an earlier year
    assert said(r, "fees") == ([f"The totals of your trades differ from shares x price by {costs} USD. That looks like Revolut's costs, but the file has no column for them. They are not deducted."] if costs else [])


@pytest.mark.parametrize("old, new, why", [
    ("$100", "$99.96", "4 shares for 25.00 USD each don't fit the total of 99.96 USD"),
    ("$100", "$0", "don't fit the total of 0 USD"),
    (",4,", ",-4,", "-4 shares for 25.00 USD each"),
    (",4,$25.00,$100", ",0,$25.00,$0", "0 shares for 25.00 USD each"),
    (",4,$25.00,$100", ",4,$0,$0", "4 shares for 0 USD each"),
    (",4,", ",,", "Quantity: The amount '' is not in a form"),
    (",4,", ',"1,500",', "Quantity: The amount '1,500' can be 1.500 or 1500"),
    ("$25.00", "€25.00", "Price per share: The amount '€25.00' is not in USD"),
    ("$100", "EUR 100", "Total Amount: The amount 'EUR 100' is not in USD"),
    ("TSTA", "", "the ticker is missing"),
    ("2026-03-02T14:30:00.000Z", "2026-03-02", "Date: '2026-03-02' is not a time as this file should write it"),
    ("2026-03-02T14:30:00.000Z", "2026-03-02T14:30:00.000+02:00", "is not a time as this file should write it"),
    ("BUY - MARKET", "BUY-BACK", "the app doesn't know the kind of row 'BUY-BACK'"),
    ("1.25\n", "1.25,3\n", "the app doesn't know the column '', and it says '3'"),
])
def test_a_trade_that_is_not_clear_is_refused(old, new, why):
    assert read(BUY).trades[0].amount == -100
    with pytest.raises(UnreadableStatement) as error:
        read(BUY.replace(old, new, 1))
    assert str(error.value).startswith("t.csv, row 2: ") and why in str(error.value)


CLEAR, MOVED = "2026-03-03T14:30:00.000Z,TSTB,BUY - MARKET,{},$8.00,{},USD,1.25\n", "2026-03-04T06:00:00.000Z,TSTB,STOCK SPLIT,{},,$0,USD,1.25\n"


@pytest.mark.parametrize("rows, quantity, added", [
    ([CLEAR.format("1.375", "$11")], "1.375", None),                                                 # 1375 for 8 USD would be 11,000
    ([CLEAR.format('"1,375"', "$11")], "1.375", None),
    ([CLEAR.format('"1,375"', '"$11,000"')], 1375, None),
    ([CLEAR.format("1.375", "$11.50")], "1.375", None),                                             # with costs
    ([CLEAR.format("1.375", "$11"), MOVED.format("1.375")], "1.375", "1.375"),                        # the purchase says how to read the split
    ([CLEAR.format('"1,375"', "$11"), MOVED.format('"1,375"')], "1.375", "1.375"),
    ([CLEAR.format("2.25", "$18"), MOVED.format("2.250")], "2.25", "2.25"),
    ([CLEAR.format("1", "$40"), CLEAR.format("1.375", "$11")], 1, None),                              # a whole number says nothing
    ([CLEAR.format("1.375", "$24")], None, None),                                                  # neither fits
    ([CLEAR.format("1", "$8"), MOVED.format("1.375")], None, None),                                  # nothing says how to read it
    ([CLEAR.format("1.5", "$12"), CLEAR.format('"2,5"', "$20"), MOVED.format("1.375")], None, None),          # both ways in one file
])
def test_a_quantity_that_can_be_read_in_two_ways(rows, quantity, added):
    if quantity is None:
        with pytest.raises(UnreadableStatement, match="Quantity: The amount '1.375' can be 1.375 or 1375"):
            read(PAID_IN, *rows)
    else:
        r = read(PAID_IN, *rows)
        assert r.trades[0].quantity == D(quantity) and [s.after - s.before for s in r.splits] == [D(x) for x in [added] if x]


def test_a_file_without_rows_of_the_year_is_refused():
    assert read(PAID_IN).questions
    for rows in ((), (PAID_IN.replace("2026", "2025"),), (PAID_IN.replace("2026", "2027"),)):
        with pytest.raises(UnreadableStatement, match="t.csv has no rows for 2026. Download the account statement again, for all time"):
            read(*rows)


@pytest.mark.parametrize("before, rows, ratio", [
    ((BUY,), SPLIT.format(12), (4, 1)), ((BUY,), SPLIT.format(-3), (1, 4)), ((BUY,), SPLIT.format(2), (3, 2)),
    ((BUY,), SPLIT.format("3.7"), None),                                                         # no simple ratio
    ((BUY, SELL.replace("06-01", "03-05")), SPLIT.format(4), None),                             # nothing left before it
    ((BUY, SELL.replace("06-01", "03-05").replace(",4,$30.00,$120", ",5,$30.00,$150")), SPLIT.format(8), None),         # more was sold than bought, so a purchase is missing
    ((BUY, BUY.replace("03-02", "04-01").replace("14:30", "05:00")), SPLIT.format(8), None),       # a purchase before it on the same day can be in new shares or in old ones
    ((BUY, BUY.replace("03-02", "04-01")), SPLIT.format(12), (4, 1)),                             # and one after it is in new ones
])
def test_the_ratio_of_a_split(before, rows, ratio):
    r = read(PAID_IN, *before, rows)
    asked, = said(r, "corporate action")
    if ratio is None:
        assert not r.splits and "it isn't clear how many there were before it" in asked
    else:
        assert [(s.day, s.new_for, s.old_for) for s in r.splits] == [(date(2026, 3, 31), *ratio)] and f"it looks like {ratio[0]} for {ratio[1]}, and the draft uses that unless another file" in asked


@pytest.mark.parametrize("row", ["2026-03-05T06:00:00.000Z,TSTA,SPINOFF,1,,$0,USD,1.25\n", "2025-11-04T06:00:00.000Z,TSTA,REWARD,1,,$24,USD,1.25\n"])
def test_a_row_that_can_change_the_number_of_shares_makes_a_split_unclear(row):
    r = read(PAID_IN, BUY, row, SPLIT.format(4))
    assert not r.splits and len(said(r, "corporate action")) == 2 and not said(r, "other income")


@pytest.mark.parametrize("bought, taken", [("4", "-4"), ("4.0004", "-4")])
def test_a_split_that_takes_away_every_share(draft, bought, taken):  # noqa: F811
    """A few shares that don't make a new one can be paid out. The file doesn't say it."""
    r = draft({"t.csv": (KIND, HEAD + PAID_IN + BUY.replace(",4,", f",{bought},") + SPLIT.format(taken))})
    assert [x["quantity"] for x in r.purchases_left] == [D(bought)]
    assert "TSTA: a split on the morning of 2026-04-01 took away 4 shares, and by the rows before it that is all you had" in said(r, "corporate action")[0]
    with pytest.raises(UnreadableStatement, match="the split doesn't change the number of shares"):
        read(PAID_IN, BUY, SPLIT.format(0))


def test_money_from_a_split():
    row = SPLIT.format(4).replace("$0", "$3.20")
    money, ratio = said(read(PAID_IN, BUY, row), "corporate action")
    assert money.startswith("Row 4: STOCK SPLIT on 2026-04-01, TSTA, 4 shares, 3.20 USD. The money is not in the draft.") and "2 for 1" in ratio
    assert len(said(read(PAID_IN, BUY, row.replace("$3.20", "")), "corporate action")) == 1
    assert len(said(read(PAID_IN, BUY.replace("2026", "2025"), row.replace("2026", "2025")), "corporate action")) == 1            # that belongs to the return of 2025


def test_a_reward_in_money():
    assert "REWARD on 2026-03-05, 5 USD. The draft leaves it out. Check in the Revolut app what it was" in said(read(PAID_IN, "2026-03-05T06:00:00.000Z,,REWARD,,,$5,USD,1.25\n"), "other income")[0]


def test_shares_that_were_moved():
    """If more were moved than the rows before show, a purchase is missing, and the ratio of a split isn't clear either."""
    move = "2026-03-05T06:00:00.000Z,TSTA,TRANSFER FROM REVOLUT TRADING LTD TO REVOLUT SECURITIES EUROPE UAB,{},,USD 0,USD,1.25\n"
    fine, short = (read(PAID_IN, BUY, move.format(n), SPLIT.format(4)) for n in ("4", "4.5"))
    assert [s.new_for for s in fine.splits] == [2] and len(said(fine, "corporate action")) == 1 and len(fine.trades) == len(short.trades) == 1
    assert not said(read(PAID_IN, CLEAR.format("1.375", "$11"), move.format("1.375").replace("TSTA", "TSTB")), "corporate action")
    assert not short.splits and "Row 4: Revolut moved 4.5 TSTA to another of its companies on 2026-03-05, but the rows before it show 0.5 fewer" in said(short, "corporate action")[0]


def test_corrections_of_foreign_tax():
    row = "2026-05-0{}T09:00:00.000Z,{},DIVIDEND TAX (CORRECTION),,,{},USD,1.25\n"
    changed = lambda *rows: [text.split(". ")[0] for text in said(read(PAID_IN, *rows), "tax correction")]
    assert not changed(row.format(5, "TSTA", "$0.60"), row.format(5, "TSTA", "-$0.60"))
    assert changed(row.format(5, "TSTA", "$0.60"), row.format(5, "TSTB", "-$0.60")) == ["Revolut corrected the foreign tax on dividends: TSTA by 0.60 USD on 2026-05-05, TSTB by -0.60 USD on 2026-05-05"]
    assert changed(row.format(5, "TSTA", "$0.60"), row.format(6, "TSTA", "-$0.60")) == ["Revolut corrected the foreign tax on dividends: TSTA by 0.60 USD on 2026-05-05, TSTA by -0.60 USD on 2026-05-06"]          # two dividends
    assert not said(read(PAID_IN, row.format(5, "TSTA", "$0.60").replace("2026", "2025")), "tax correction")


def test_the_order_of_the_rows_changes_nothing():
    head, *rows = YEARS.splitlines()
    one, other = (revolut_excel.statement("\n".join([head, *those]), 2026, "t.csv") for those in (rows, rows[::-1]))
    plain = lambda r: [(t.traded, t.symbol, t.quantity, t.amount, t.seq) for t in [*r.trades, *r.earlier]]
    assert plain(one) == plain(other) and one.splits == other.splits and [q.topic for q in one.questions] == [q.topic for q in other.questions]


def test_together_with_the_pdf(draft):  # noqa: F811
    """The PDF is used, and the draft is the one that it gives alone. It has the ISINs, what was owned at the end, and the sale for 100 USD before costs."""
    alone, both = draft({"s.pdf": (PDF, SAME)}), draft({"s.pdf": (PDF, SAME), "t.csv": (KIND, ONE)})
    assert both.totals == alone.totals and both.sales == alone.sales and both.dividends == alone.dividends and shares(both) == shares(alone) and len(both.holdings) == 2
    assert [q for q in both.questions if q.topic != "copy"] == alone.questions
    assert said(both, "copy") == ["s.pdf and t.csv are of the same account, so what both show counts once, as the PDF shows it. They show the same trades, dividends and splits."]


def test_the_pdf_shows_something_else(draft):  # noqa: F811
    other = ONE.replace("$2.55", "$3.55").replace(",8,$12.50,$99.98", ",8,$13.50,$108")
    r = draft({"s.pdf": (PDF, SAME), "t.csv": (KIND, other)})
    assert r.totals == draft({"s.pdf": (PDF, SAME)}).totals
    assert "They don't show the same: TSTA sold on 2026-05-05, 100 or 108 USD; TSTA paid on 2026-06-15, 2.55 or 3.55 USD. The draft uses the first figure" in said(r, "copy")[0]


def test_another_amount_of_each_trade_doesnt_make_it_another_account(draft):  # noqa: F811
    """But another number of shares does, also a small one. Here the PDF has 0.04 less of one."""
    pdf = SAME.replace("Buy US$200 ", "Buy US$190 ").replace("Buy US$121 ", "Buy US$111 ").replace("Sell US$100 ", "Sell US$90 ").replace("15 Jun 2026 10:00:00 GMT TSTA Dividend US$2.55 US$0 US$0\n", "")
    text = "".join(line for line in ONE.splitlines(True) if "DIVIDEND" not in line)
    assert "TSTA bought on 2026-02-03, 190 or 200 USD; TSTB bought on 2026-02-04, 111 or 121 USD; TSTA sold on 2026-05-05, 90 or 99.98 USD" in said(draft({"s.pdf": (PDF, pdf), "t.csv": (KIND, text)}), "copy")[0]
    r = draft({"s.pdf": (PDF, SAME.replace("Limit 2.5 ", "Limit 2.46 ")), "t.csv": (KIND, ONE)})
    assert "They don't show the same: TSTB bought on 2026-02-04, 2.46 or 2.5 shares. The draft" in said(r, "copy")[0]


def test_the_excel_file_doesnt_know_what_was_owned_before(draft):  # noqa: F811
    """The PDF starts in 2025 with 2 more TSTA, so a split of 2 for 1 added 12. The Excel file starts with 10 and takes it as 11 for 5. The PDF counts."""
    pdf = SAME.replace("Period 01 Jan 2026", "Period 01 Jan 2025").replace("02 Feb 2026 09", "02 Feb 2025 14:30:00 GMT TSTA Trade - Market 2 US$30 Buy US$60 US$0 US$0\n02 Feb 2026 09").replace("Stock split 10 ", "Stock split 12 ").replace("TEST01 12 ", "TEST01 16 ")
    text = ONE.replace("STOCK SPLIT,10", "STOCK SPLIT,12")
    assert "it looks like 11 for 5" in said(revolut_excel.statement(text, 2026, "t.csv"), "corporate action")[0]
    alone, both = draft({"s.pdf": (PDF, pdf)}), draft({"s.pdf": (PDF, pdf), "t.csv": (KIND, text)})
    assert both.sales == alone.sales and shares(both) == shares(alone) and said(both, "corporate action") == said(alone, "corporate action")
    assert "They don't show the same: TSTA bought on 2025-02-02, 60 or 0 USD; TSTA bought on 2025-02-02, 2 or 0 shares." in said(both, "copy")[0]


@pytest.mark.parametrize("same_year, month", [(True, "Apr"), (True, "Jan"), (False, "Apr")])
def test_a_split_is_all_that_both_files_show(draft, same_year, month):  # noqa: F811
    """There were 2 more TSTA than the Excel file shows, so 12 became 24, 2 for 1. The Excel file takes it as 11 for 5. The 10 for 200 USD that are known became 20, once. 8 of them cost 80 USD, 40 EUR."""
    year = 2026 if same_year else 2025
    pdf = "\n".join(line for line in SAME.replace("2026", str(year)).replace("split 10 ", "split 12 ").replace("TEST01 12 ", "TEST01 24 ").splitlines() if not re.search("TSTB|Trade|Dividend", line))
    text = HEAD + PAID_IN.replace("2026", "2024") + BUY.replace("2026", "2024").replace(",4,$25.00,$100", ",10,$20.00,$200") + SPLIT.format(12).replace("2026", str(year)) + SELL.replace(",4,$30.00,$120", ",8,$12.50,$100").replace("2026", "2027" if same_year else "2026")
    pdf, text = pdf.replace("01 Apr", f"01 {month}"), text.replace("04-01T", "04-01T" if month == "Apr" else "01-01T")
    r = draft({"t.csv": (KIND, text)} | ({"s.pdf": (PDF, pdf)} if same_year else {}), earlier={} if same_year else {"s.pdf": (PDF, pdf)})
    assert [(s.proceeds, s.cost) for s in r.sales] == ([] if same_year else [(50, 40)]) and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(20, 200) if same_year else (12, 120)]
    assert "They show the same trades, dividends and splits" in said(r, "copy")[0] and "11 for 5" not in " ".join(said(r, "corporate action"))


def test_a_split_that_neither_file_explains(draft):  # noqa: F811
    """With a purchase in the hours before it, it isn't clear in both files. That makes them no less the same."""
    pdf = "\n".join(line for line in SAME.replace("01 Apr 2026 06", "03 Feb 2026 18").splitlines() if not re.search("Trade|Dividend", line) or "10 US$20" in line)
    text = "".join(line for line in ONE.replace("2026-04-01T06", "2026-02-03T18").splitlines(True) if "SELL" not in line and "TSTB" not in line and "DIVIDEND" not in line)
    alone, both = draft({"s.pdf": (PDF, pdf)}), draft({"s.pdf": (PDF, pdf), "t.csv": (KIND, text)})
    assert "They show the same trades, dividends and splits" in said(both, "copy")[0] and said(both, "corporate action") == said(alone, "corporate action") and len(said(alone, "corporate action")) == 1
    other = draft({"s.pdf": (PDF, pdf), "t.csv": (KIND, text.replace("SPLIT,10", "SPLIT,20"))})
    assert not said(other, "copy") and "show other trades, dividends or splits" in said(other, "two accounts")[0]


def test_two_accounts_with_the_same_split_and_dividend(draft):  # noqa: F811
    """Each has 10 TSTA, so the 10 more and the dividend are the same in both. Only the Excel file has a sale: 20 for 500 USD, 250 EUR."""
    left_out = "TSTB|Trade"
    more = "16 Jun 2026 10:00:00 GMT TSTA Dividend US$1.55 US$0 US$0\n30 Jun"
    pdf = "\n".join(line for line in SAME.replace("TEST01 12 ", "TEST01 20 ").replace("30 Jun", more).splitlines() if not re.search(left_out, line))
    text = HEAD + PAID_IN.replace("2026", "2025") + BUY.replace("2026", "2025").replace(",4,$25.00,$100", ",10,$20.00,$200") + "".join(x for x in ONE.splitlines(True) if "SPLIT" in x or "DIVIDEND" in x) + "2026-06-16T10:00:00.000Z,TSTA,DIVIDEND,,,$1.55,USD,1.25\n" + SELL.replace(",4,$30.00,$120", ",20,$25.00,$500")
    r = draft({"s.pdf": (PDF, pdf), "t.csv": (KIND, text)})
    assert [(s.proceeds, s.cost) for s in r.sales] == [(250, 100)] and sum(d["gross"] for d in r.dividends) == D("4.10") and said(r, "two accounts") and not said(r, "copy")


def test_two_accounts_with_one_purchase_in_common(draft):  # noqa: F811
    """Both bought 10 TSTA on 3 February. The Excel file has 30 more from the year before, so 40 more in the split and a dividend of 10 USD. 12.55 USD are 6.28 EUR."""
    text = HEAD + PAID_IN.replace("2026", "2025") + BUY.replace("2026", "2025").replace(",4,$25.00,$100", ",30,$20.00,$600") + "".join(
        x for x in ONE.replace("SPLIT,10", "SPLIT,40").replace("2.55", "10.00").splitlines(True)[1:] if "TSTA" in x and "SELL" not in x)
    r = draft({"s.pdf": (PDF, "\n".join(line for line in SAME.splitlines() if "TSTB" not in line)), "t.csv": (KIND, text)})
    assert sum(d["gross"] for d in r.dividends) == D("6.28") and said(r, "two accounts") and not said(r, "copy") and sum(x["quantity"] for x in r.purchases_left) == 92


def test_files_that_show_nothing_of_the_same_time(draft):  # noqa: F811
    r = draft({"t.csv": (KIND, HEAD + PAID_IN + BUY)}, earlier={"s.pdf": (PDF, SAME.replace("2026", "2025"))})
    assert not said(r, "copy") + said(r, "two accounts") and sum(x["quantity"] for x in r.purchases_left) == D("18.5")


def test_two_excel_files_with_a_split_at_the_same_moment(draft):  # noqa: F811
    """Revolut can book it for all accounts at once. Another number of shares shows that these are two."""
    one, two = PAID_IN + BUY + SPLIT.format(4), PAID_IN.replace("T09", "T10") + BUY.replace("T14", "T15").replace(",4,$25.00,$100", ",10,$20.00,$200") + SPLIT.format(10)
    r = draft({"a.csv": (KIND, HEAD + one), "b.csv": (KIND, HEAD + two)})
    assert sorted(x["quantity"] for x in r.purchases_left) == [8, 20] and not said(r, "split")
    with pytest.raises(UnreadableStatement, match="b.csv and a.csv seem to be for the same account"):
        draft({"a.csv": (KIND, HEAD + one), "b.csv": (KIND, HEAD + PAID_IN.replace("T09", "T10") + SPLIT.format(4))})
    with pytest.raises(UnreadableStatement, match="b.csv and a.csv seem to be for the same account"):              # the same number, written in another way
        draft({"a.csv": (KIND, HEAD + one), "b.csv": (KIND, HEAD + PAID_IN.replace("T09", "T10") + SPLIT.format("4.0"))})


@pytest.mark.parametrize("amount, gross", [("$2.55", "1.28"), ("$3.55", "3.05")])
def test_a_dividend_is_all_that_both_files_show(draft, amount, gross):  # noqa: F811
    """The same one counts once, 2.55 USD. Another one is of another account: 6.10 USD."""
    pdf = "\n".join(line for line in SAME.splitlines() if not re.search("TSTB|Trade|split", line))
    r = draft({"s.pdf": (PDF, pdf), "t.csv": (KIND, HEAD + PAID_IN + f"2026-06-15T10:00:00.000Z,TSTA,DIVIDEND,,,{amount},USD,1.25\n")})
    assert sum(d["gross"] for d in r.dividends) == D(gross) and bool(said(r, "copy")) == (amount == "$2.55") == (not said(r, "two accounts"))


@pytest.mark.parametrize("same_year", [True, False])
def test_two_accounts_with_another_ratio_for_the_same_split(draft, same_year):  # noqa: F811
    """The Excel file has 10 TSTA for 200 USD and 5 more, 3 for 2. The PDF of another account has 12 more, 2 for 1. Only one can be right.
    15 for 200 USD: 8 of them cost 106.67 USD, 53.33 EUR. With both, or with 2 for 1, it would be less."""
    year = 2026 if same_year else 2025
    pdf = "\n".join(line for line in SAME.replace("2026", str(year)).replace("split 10 ", "split 12 ").replace("TEST01 12 ", "TEST01 24 ").splitlines() if not re.search("TSTB|Trade|Dividend", line))
    text = HEAD + PAID_IN.replace("2026", "2024") + BUY.replace("2026", "2024").replace(",4,$25.00,$100", ",10,$20.00,$200") + SPLIT.format(5).replace("2026", str(year)) + SELL.replace(",4,$30.00,$120", ",8,$12.50,$100")
    r = draft({"t.csv": (KIND, text)} | ({"s.pdf": (PDF, pdf)} if same_year else {}), earlier={} if same_year else {"s.pdf": (PDF, pdf)})
    assert [(s.proceeds, round(s.cost, 2)) for s in r.sales] == [(50, D("53.33"))] and sum(x["quantity"] for x in r.purchases_left) == 7
    assert any("s.pdf shows a split of TSTA, 2 for 1" in q and "t.csv shows 3 for 2" in q and "The draft uses 3 for 2 for all shares" in q for q in said(r, "split")), said(r, "split")


def test_the_pdf_goes_on_after_the_excel_file(draft):  # noqa: F811
    """Only the time that both can show is compared."""
    pdf = SAME.replace("2026", "2025").replace("31 Dec 2025", "31 Dec 2026").replace("Revolut Securities Europe", "01 Jun 2026 14:30:00 GMT TSTB Trade - Market 1 US$50 Buy US$50 US$0 US$0\nRevolut Securities Europe")
    r = draft({"s.pdf": (PDF, pdf)}, earlier={"o.csv": (KIND, ONE.replace("2026", "2025"))})
    assert "They show the same trades, dividends and splits" in said(r, "copy")[0] and sorted(x["quantity"] for x in r.purchases_left) == [1, D("2.5"), 12]


def test_the_excel_file_has_older_purchases_than_the_pdf(draft):  # noqa: F811
    """The PDF starts on 1 January. 2 TSTA for 60 USD from the year before became 4, so the 8 sold cost 60 and 4/20 of 200 with the oldest first: 100 USD, 50 EUR."""
    old = "2025-05-05T14:30:00.000Z,TSTA,BUY - MARKET,2,$30.00,$60,USD,1.25\n2025-06-05T06:00:00.000Z,TSTC,STOCK SPLIT,2,,$0,USD,1.25\n"
    text = HEAD + PAID_IN.replace("2026", "2025") + old + ONE.split("\n", 1)[1].replace("STOCK SPLIT,10", "STOCK SPLIT,12")
    pdf = SAME.replace("Stock split 10 ", "Stock split 12 ").replace("US0000TEST01 12 ", "US0000TEST01 16 ")
    r = draft({"s.pdf": (PDF, pdf), "t.csv": (KIND, text)}, choices={"lots": "fifo"})
    assert [(s.symbol, s.proceeds, s.cost) for s in r.sales] == [("TSTA", 50, 50)] and [h["quantity"] for h in r.holdings if h["symbol"] == "TSTA"] == [16]
    assert [text for text in said(r, "corporate action") if "2026-04-01" in text] == [] and any("TSTC: a split on the morning of 2025-06-05" in text for text in said(r, "corporate action"))
    assert "They show the same trades, dividends and splits" in said(r, "copy")[0] and "all time" in said(r, "period")[0] and not said(r, "isin") + said(r, "settlement date") + said(r, "missing purchase")


def test_the_pdf_of_another_account(draft):  # noqa: F811
    """Both count, and the app asks. 4 for 50 EUR are sold for 60, so 10 more than from the PDF alone."""
    alone, both = draft({"s.pdf": (PDF, SAME)}), draft({"s.pdf": (PDF, SAME), "t.csv": (KIND, HEAD + PAID_IN + (BUY + SELL).replace("TSTA", "TSTX"))})
    assert both.totals["gains"] == alone.totals["gains"] + 10
    assert "t.csv and s.pdf show other trades, dividends or splits for the same time, so the draft counts all of them" in said(both, "two accounts")[0]
    mixed = draft({"s.pdf": (PDF, SAME), "t.csv": (KIND, HEAD + PAID_IN + (BUY + SELL).replace("TSTA", "TSTX") + ONE.splitlines(True)[2])})            # one row of three is the same
    assert said(mixed, "two accounts") and mixed.totals["gains"] > alone.totals["gains"]
    robo = SAME.replace("TSTA", "TSTX").replace("TSTB", "TSTY").replace("TEST01", "TEST35").replace("TEST03", "TEST12")
    three = draft({"r.pdf": (PDF, robo), "s.pdf": (PDF, SAME), "t.csv": (KIND, ONE)})
    assert three.totals == draft({"r.pdf": (PDF, robo), "s.pdf": (PDF, SAME)}).totals and not said(three, "two accounts") and "s.pdf and t.csv are of the same account" in said(three, "copy")[0]


@pytest.mark.parametrize("both_earlier", [True, False])
def test_both_files_of_an_earlier_year(draft, both_earlier):  # noqa: F811
    """The PDF has another cent in the purchase of TSTB, because it knows the exact price. It still counts once: 2.5 for 121.01 USD, 60.505 EUR, sold for 100. The PDF of a third account has nothing to do with it."""
    pdf, old = SAME.replace("2026", "2025").replace("Buy US$121 ", "Buy US$121.01 "), ONE.replace("2026", "2025")
    robo = pdf.replace("TSTA", "TSTX").replace("TSTB", "TSTY").replace("TEST01", "TEST35").replace("TEST03", "TEST12")
    sale = "2026-06-01T14:30:00.000Z,TSTB,SELL - MARKET,2.5,$80.00,$200,USD,1.25\n2026-06-02T14:30:00.000Z,TSTB,DIVIDEND,,,$3,USD,1.25\n"
    files, earlier = ({"t.csv": (KIND, HEAD + sale)}, {"o.csv": (KIND, old)}) if both_earlier else ({"t.csv": (KIND, old + sale)}, {})
    r = draft(files, earlier={"r.pdf": (PDF, robo), "s.pdf": (PDF, pdf)} | earlier)
    assert [(s.proceeds, s.cost) for s in r.sales] == [(100, D("60.505"))] and {x["symbol"]: x["quantity"] for x in r.purchases_left} == {"TSTA": 12, "TSTX": 12, "TSTY": D("2.5")} and len(r.purchases_left) == 3
    assert "They show the same trades, dividends and splits" in said(r, "copy")[0] and not said(r, "two accounts") + said(r, "earlier years")
    assert r.sales[0].isin == "IE0000TEST03" and not said(r, "isin")             # from the PDF
    assert [d["gross"] for d in r.dividends] == [D("1.5")] and said(r, "settlement date") and "doesn't list the shares that you own" in said(r, "holding")[0]           # the older PDF says nothing about these


def test_two_files_of_one_account(draft):  # noqa: F811
    """They have no numbers of trades, so one with a part of the rows of another is refused. Two halves of a year both count."""
    with pytest.raises(UnreadableStatement, match="b.csv and a.csv seem to be for the same account and year"):
        draft({"a.csv": (KIND, HEAD + PAID_IN + BUY), "b.csv": (KIND, HEAD + BUY.replace(",4,", ",4.0,") + SELL)})
    r = draft({"a.csv": (KIND, HEAD + PAID_IN + BUY), "b.csv": (KIND, HEAD + SELL)})
    assert [(s.proceeds, s.cost) for s in r.sales] == [(60, 50)] and not said(r, "two accounts")
    r = draft({"a.csv": (KIND, HEAD + PAID_IN + BUY), "b.csv": (KIND, HEAD + BUY.replace("14:30:00.000Z", "14:30:00.001Z") + SELL)})
    assert sum(x["quantity"] for x in r.purchases_left) == 4 and "Both files show: 4 TSTA bought on 2026-03-02 for 100 USD." in said(r, "two accounts")[0]              # two purchases, or two accounts


def excel(path, text, cells=lambda value, column: value, sheets=1):
    """The table as an Excel file. cells: what a program can write instead of a text."""
    book = openpyxl.Workbook()
    for _ in range(sheets - 1):
        book.create_sheet()["A1"] = "Notes"
    book.create_sheet()                  # an empty one doesn't matter
    names, *found = [line.split(",") for line in text.replace('"2,5"', "2.5").splitlines()]
    for row in (names, *([cells(value, column) for column, value in zip(names, row)] for row in found)):
        book.worksheets[0].append([None if x == "" else x for x in row])
    book.save(path)
    return path


def typed(value, column):
    """Numbers and dates as such, not as text."""
    if column == "Date":
        return datetime.fromisoformat(value.rstrip("Z"))
    return float(value.replace("$", "").replace("USD ", "")) if column in ("Quantity", "Price per share", "Total Amount", "FX Rate") and value else value


@pytest.mark.parametrize("cells", [lambda value, column: value, typed])
def test_an_excel_file(tmp_path, cells):
    text = text_of(excel(tmp_path / "t.xlsx", ONE, cells))
    one, other = (revolut_excel.statement(x, 2026, "t.xlsx") for x in (text, ONE))
    assert recognise.kind(text) == KIND and (one.trades, one.dividends, one.splits, [q.text for q in one.questions]) == (other.trades, other.dividends, other.splits, [q.text for q in other.questions])


def test_numbers_in_an_excel_file(tmp_path):
    """0.1 + 0.2 is 0.30000000000000004 in a computer. Excel shows 0.3, and a small one isn't written as 1.234e-05."""
    rows = text_of(excel(tmp_path / "t.xlsx", HEAD + BUY, lambda value, column: {"Quantity": 0.1 + 0.2, "FX Rate": 0.00001234}.get(column, value))).splitlines()
    assert rows[1] == "2026-03-02T14:30:00.000Z,TSTA,BUY - MARKET,0.3,$25.00,$100,USD,0.00001234"


def test_a_number_with_three_decimals_in_an_excel_file(tmp_path):
    """A cell with the number 1.375 can't be 1375, also if nothing else in the file says it."""
    r = revolut_excel.statement(text_of(excel(tmp_path / "t.xlsx", HEAD + PAID_IN + BUY + SPLIT.format("1.375"), typed)), 2026, "t.xlsx")
    assert "added 1.375 shares" in said(r, "corporate action")[0]


def test_an_excel_file_that_can_not_be_read(tmp_path):
    with pytest.raises(UnreadableStatement, match="two.xlsx has 2 sheets with something in them"):
        text_of(excel(tmp_path / "two.xlsx", ONE, sheets=2))
    openpyxl.Workbook().save(tmp_path / "none.xlsx")
    with pytest.raises(UnreadableStatement, match="none.xlsx has no sheets with something in them"):
        text_of(tmp_path / "none.xlsx")
    data = excel(tmp_path / "t.xlsx", ONE).read_bytes()
    broken = data.replace(b"[Content_Types].xml", b"[Content_Typos].xml")
    (tmp_path / "broken.xlsx").write_bytes(broken)
    with pytest.raises(UnreadableStatement, match="broken.xlsx is not an Excel file the app can read"):
        text_of(tmp_path / "broken.xlsx")


def test_files_from_the_page(session, tmp_path):  # noqa: F811
    seen = session.add("a.xlsx", excel(tmp_path / "a.xlsx", ONE).read_bytes())
    assert (seen["type"], seen["why"], seen["text"]) == (KIND, "", True)
    assert session.add("b.plain", b"\xef\xbb\xbf" + ONE.encode())["type"] == KIND and recognise.kind(YEARS) == recognise.kind(ASKED) == KIND
    assert "another program saved" in session.add("c.csv", ONE.replace(",", ";").encode())["why"]
    assert session.add("d.xlsx", excel(tmp_path / "d.xlsx", "Some,Table\n1,2\n").read_bytes())["why"] == "Not a statement the app knows"
    card = session.check(json.dumps({"a.xlsx": KIND}), 2026)["a.xlsx"]["card"]
    assert card["read"] == [("2 purchases", ["321.00 USD"]), ("1 sale", ["99.98 USD"]), ("1 dividend", ["2.55 USD"]), ("1 split", [])] and card["first"] is None
    assert {why: len(rows) for why, rows in card["left"]} == {"money you moved in or out": 1, readback.FEE: 2} and not card["unread"]
    assert web.about(2025)["csv"][KIND]["replaces"] == (PDF,) and cli.BROKERS[KIND] == cli.BROKERS[PDF]


def test_the_page_and_the_app_agree(session, tmp_path):  # noqa: F811
    session.files = {"h.plain": session.add("h.plain", excel(tmp_path / "h.xlsx", ONE.replace("2026", "2025")).read_bytes())}
    html = session.draft(json.dumps(state(session.files, used=["revolut"])))["html"]
    assert "The file gives no ISIN for TSTA, TSTB" in html
    folder = tmp_path / "in"
    (folder / "profile.toml").write_text(f'year = 2025\nemployment = {{}}\n[[documents]]\ntype = "{KIND}"\nfile = "h.plain"\n')
    app = cli.load(folder, folder / "profile.toml")
    assert app.draft().totals == session.case.draft().totals and app.draft().totals["gains"] > 0
    made, _ = app.write(tmp_path / "out")
    assert (made / "Revolut_Securities_2025_508_8141.xlsx").read_bytes() == (folder / "h.plain").read_bytes()
    (folder / "h.plain").write_text(ONE.replace("2026", "2025"), "utf-8")
    made, _ = cli.load(folder, folder / "profile.toml").write(tmp_path / "other")
    assert (made / "Revolut_Securities_2025_508_8141.csv").exists()


def test_coupons():
    row = "{},{},BOND COUPON,,,USD 19.30,USD,1.16\n"
    r = read(row.format("2026-07-15T07:00:00.000000Z", "") + row.format("2026-07-16T07:00:00.000000Z", "TSTB") + row.format("2026-12-31T23:10:00.000000Z", "US0000TESTB2"))
    assert [(i.symbol, i.isin, i.local) for i in r.income] == [("without a ticker", "", None), ("TSTB", "", None), ("US0000TESTB2", "US0000TESTB2", date(2027, 1, 1))]


def test_the_card_says_what_is_left_out():
    card = lambda text: {why: len(rows) for why, rows in readback.card(KIND, text, revolut_excel.statement(text, 2026, "t.csv"), 2026)["left"]}
    assert card(YEARS) == {"before 2026": 4, "after 2026": 1, "a correction of the foreign tax": 3}
    assert card(ASKED) == {"before 2026": 1, "asked about in your draft": 7, readback.SPLIT: 1}
    assert card(samples.text("revolut-excel/04-bonds")) == {"before 2026": 3, "asked about in your draft": 4}
    assert card(HEAD + BUY + SPLIT.format("3.7")) == {readback.SPLIT: 1} and not card(HEAD + BUY + SPLIT.format(4))
