"""eToro's account statement as an Excel file: what the draft makes of it, and what it refuses. Every figure and share is invented."""
import csv
import json
from datetime import datetime
from decimal import Decimal as D

import openpyxl
import pytest

import samples
from bgtax import cli, readback, recognise, web
from bgtax.readers import etoro
from bgtax.readers.pdf import UnreadableStatement, text_of
from test_copies import RATES, draft, shares  # noqa: F401
from test_page import session, state  # noqa: F401

KIND = "etoro"
ONE, OLDER, SPLITS, ASKED = (samples.text(f"{KIND}/{name}") for name in ("01-shares-dividends-and-a-cfd", "02-older-columns-and-purchases-of-other-years", "03-splits", "04-rows-to-ask-about"))
CLOSED = "Position ID,Action,Long / Short,Amount,Units / Contracts,Open Date,Close Date,Leverage,Profit(USD),Type,ISIN\n"
ACTIVITY = "Date,Type,Details,Amount,Units / Contracts,Position ID,Asset type\n"
PAID = "Date of Payment,Instrument Name,Net Dividend Received (USD),Withholding Tax Rate (%),Withholding Tax Amount (USD),Position ID,Type,ISIN\n"
# 4 shares bought for 100 and sold for 120
BUY, SELL = "03/02/2026 15:30:00,Open Position,TSTA/USD,100.00,4,1,Stocks\n", "05/05/2026 15:30:00,Position closed,TSTA/USD,120.00,4,1,Stocks\n"
BOTH = "1,Buy Test Alpha Inc,Long,100.00,4,03/02/2026 15:30:00,05/05/2026 15:30:00,1,20.00,Stocks,US000TEST001\n"


def file(closed=BOTH, activity=BUY + SELL, paid="", first="02/01/2026", made="02/01/2026", last="31/12/2026", more=""):
    return (f"Sheet,Account Summary\nCurrency,USD\nDate Created,{made} 10:00:00\nStart Date,{first} 00:00:00\nEnd Date,{last} 23:59:59\n{more}"
            f"Sheet,Closed Positions\n{CLOSED}{closed}Sheet,Account Activity\n{ACTIVITY}{activity}Sheet,Dividends\n{PAID}{paid}")


def read(*args, year=2026, partial=False, **parts):
    return etoro.statement(file(*args, **parts), year, "t.xlsx", partial)


def said(result, topic):
    return [q.text for q in result.questions if q.topic == topic]


def sales(result):
    return [(s.symbol, s.quantity, s.proceeds, s.cost, s.status) for s in result.sales]


def test_the_draft(draft):  # noqa: F811
    """Every exchange rate is 2 for a euro. 4 TSTA for 100 USD were sold for 120, so 60 less 50 EUR. 32.5 of the fund cost 1300 USD, 20 EUR each, and 1.5 of them were sold for 57 USD, 28.50 EUR.
    The dividend is 1.00 USD with 0.15 of tax: 0.50 EUR and 0.08. The CFD is not in it. The list for next year starts with the
    oldest shares sold, so the 31 are left."""
    r = draft({"t.xlsx": (KIND, ONE)})
    assert sales(r) == [("TSTA", 4, 60, 50, "taxable"), ("TSTB.DE", D("1.5"), D("28.50"), 30, "doubtful")]
    assert [(d["gross"], d["foreign_tax"], d["due"], d["tax_known"]) for d in r.dividends] == [(D("0.50"), D("0.08"), 0, True)] and r.totals["603"] == D("0.55")
    assert "TSTB.DE (IE000TEST003): sold on an unknown venue" in said(r, "market")[0] and "9000000002 (Sell Test Index (TIDX), -10.00 USD)" in said(r, "other income")[0]
    assert [(x["symbol"], x["quantity"], x["cost"]) for x in r.purchases_left] == [("TSTB.DE", 31, 1240)]


def test_purchases_of_earlier_years(draft):  # noqa: F811
    """TSTA from before the file starts: 3 for 90 USD, 45 EUR, sold for 96.30, 48.15 EUR. 10 TSTB for 500 USD are 25 EUR each, also for the part with its own number: 3 sold for 137.50 and 1 for 54.40 USD.
    2 were sold the year before, so 4 of 10 are left. The same file as an older document changes nothing."""
    one, two = draft({"t.xlsx": (KIND, OLDER)}), draft({"t.xlsx": (KIND, OLDER)}, earlier={"old.xlsx": (KIND, OLDER.replace("Start Date,01/01/2025", "Start Date,07/11/2024"))})
    for r in (one, two):
        assert [x[:4] for x in sales(r)] == [("TSTA", 3, D("48.15"), 45), ("TSTB.L", 3, D("68.75"), 75), ("TSTB.L", 1, D("27.20"), 25)] and not said(r, "missing purchase")
        assert "TSTB.L" in said(r, "dividend tax")[0] and "1.75 USD on 2026-09-02" in said(r, "dividend tax")[0]
    assert [(x["symbol"], x["quantity"]) for x in one.purchases_left] == [("TSTB.L", 4)] and shares(one) == shares(two)


def test_splits(draft):  # noqa: F811
    """3 TSTA for 330 USD became 12, 13.75 EUR each, and 3 were sold for 90 USD. TSTB is already in new shares: 1 of 4 that cost 400 USD, sold for 92. 6 TSTC became 9."""
    r = draft({"t.xlsx": (KIND, SPLITS)})
    assert [x[:4] for x in sales(r)] == [("TSTA", 3, 45, D("41.25")), ("TSTB", 1, 46, 50)] and not said(r, "missing purchase")
    left = {}
    for x in r.purchases_left:
        left[x["symbol"]] = left.get(x["symbol"], 0) + x["quantity"]
    assert left == {"TSTA": 9, "TSTB": 3, "TSTC": 9}


def test_a_split_of_shares_from_before_the_file(draft):  # noqa: F811
    """Position 1 was bought before the file starts, so only its sale shows it: 1 new share for 10 USD, which was a third of an old one. Position 2 is 1 old share for 36 USD.
    Together 4 new ones for 46 USD, 5.75 EUR each. 1 was sold for 16 USD and 3 for 45."""
    closed = "1,Buy Test Alpha Inc,Long,10.00,1,03/02/2025 15:30:00,05/05/2026 15:30:00,1,6.00,Stocks,US000TEST001\n2,Buy Test Alpha Inc,Long,36.00,3,04/02/2026 15:30:00,06/05/2026 15:30:00,1,9.00,Stocks,US000TEST001\n"
    activity = ("04/02/2026 15:30:00,Open Position,TSTA/USD,36.00,1,2,Stocks\n02/03/2026 08:00:00,corp action: Split,TSTA/USD 3:1,0.00,-,1,Stocks\n02/03/2026 08:00:00,corp action: Split,TSTA/USD 3:1,0.00,-,2,Stocks\n"
                "05/05/2026 15:30:00,Position closed,TSTA/USD,16.00,1,1,Stocks\n06/05/2026 15:30:00,Position closed,TSTA/USD,45.00,3,2,Stocks\n")
    r = draft({"t.xlsx": (KIND, file(closed, activity, first="01/01/2026", made="05/01/2025"))})
    assert [x[:4] for x in sales(r)] == [("TSTA", 1, 8, D("5.75")), ("TSTA", 3, D("22.50"), D("17.25"))] and not said(r, "missing purchase") and not r.purchases_left
    assert "you opened the account on 2025-01-05" in said(r, "period")[0]


SPLIT = "02/03/2026 {}:00:00,corp action: Split,TSTA/USD {},0.00,-,1,Stocks\n"


def test_trades_on_the_day_of_a_split():
    """What was traded that morning before the split gets the new number: 1 bought is 2, and 1 of the old ones sold is 2. 4 were owned the evening before."""
    closed = BOTH.replace("100.00,4,", "25.00,1,").replace("05/05/2026 15:30:00", "02/03/2026 07:30:00").replace(",20.00,", ",5.00,")
    r = read(closed, BUY + "02/03/2026 07:00:00,Open Position,TSTA/USD,25.00,1,2,Stocks\n02/03/2026 07:30:00,Position closed,TSTA/USD,30.00,1,1,Stocks\n" + SPLIT.format("08", "2:1")
             + "02/03/2026 09:00:00,Open Position,TSTA/USD,13.00,1,3,Stocks\n")
    assert [(t.quantity, t.amount) for t in r.trades] == [(4, -100), (2, -25), (-2, 30), (1, -13)] and [(str(s.day), s.before, s.after) for s in r.splits] == [("2026-03-01", 4, 8)]
    assert "TSTA: the file has a split on 2026-03-02. Nothing in it shows if" in said(r, etoro.UNPROVEN)[0]


def test_a_split_of_shares_that_the_file_does_not_show():
    """They can be in another file. Or the file shows that all of them were sold before it."""
    gone = BUY + "04/02/2026 10:00:00,Position closed,TSTA/USD,120.00,4,1,Stocks\n" + SPLIT.format("08", "2:1")
    for closed, activity in (("", SPLIT.format("08", "2:1")), (BOTH.replace("05/05/2026 15:30:00", "04/02/2026 10:00:00"), gone)):
        r = read(closed, activity)
        assert [(s.new_for, s.old_for, s.before, s.after, s.counted) for s in r.splits] == [(2, 1, 0, 0, True)] and "By this file you had none before it. The price" in said(r, "split")[0]


def test_two_splits_of_one_share():
    """1 for 60 USD became 2 and then 6. 5 of them, for 50 USD, were sold."""
    r = read("1,Buy Test Alpha Inc,Long,50.00,5,03/02/2026 15:30:00,05/05/2026 15:30:00,1,5.00,Stocks,US000TEST001\n", BUY.replace("100.00,4", "60.00,1") + SPLIT.format("08", "2:1") + SPLIT.format("08", "3:1").replace("02/03", "09/04") + SELL.replace("120.00,4", "55.00,5"))
    assert [(str(s.day), s.new_for, s.old_for, s.before, s.after) for s in r.splits] == [("2026-03-01", 2, 1, 1, 2), ("2026-04-08", 3, 1, 2, 6)] and [t.quantity for t in r.trades] == [1, -5]


SHORT = BOTH.replace("Long", "Short")
DIVIDEND = "15/04/2026,Test Alpha Inc,{},{},{},1,Stocks,US000TEST001\n"


@pytest.mark.parametrize("parts,why", [
    (dict(closed=SHORT), "sheet Closed Positions, row 2: position 1 has the type CFD here, but it is a share in the sheet Account Activity"),
    (dict(closed=BOTH.replace("15:30:00,1,20", "15:30:00,2,20")), "position 1 has the type CFD here"),
    (dict(closed=""), "sheet Account Activity, row 3: position 1 was closed, but the sheet Closed Positions doesn't have it"),
    (dict(activity=BUY), "of position 1, 0 shares were sold for 0 USD by the sheet Account Activity, but 4 for 120.00 by Closed Positions"),
    (dict(activity=BUY.replace("100.00", "90.00") + SELL), "position 1 had cost 100.00 USD, but the purchase in the sheet Account Activity has another price: 90.00 for 4 TSTA"),
    (dict(activity=BUY.replace("100.00,4", "50.00,2") + SELL), "more TSTA were sold than the sheet Account Activity shows as bought on 2026-02-03"),
    (dict(activity=BUY.replace("Stocks", "Bonds") + SELL), "row 2: the app doesn't know the type 'Bonds'"),
    (dict(activity=BUY.replace("Stocks", "-") + SELL), "row 2: the app doesn't know the type ''"),
    (dict(activity=BUY.replace("03/02/2026 15:30:00", "02/03/26") + SELL), "'02/03/26' is not a time as this file should write it"),
    (dict(activity=BUY.replace(",4,", ",0,") + SELL), "row 2: 0 shares for 100.00 USD"),
    (dict(activity=BUY + SPLIT.format("08", "?") + SELL), "doesn't show the ratio of the split"),
    (dict(closed=BOTH.replace("100.00,4,", "90.00,6,").replace(",20.00,", ",30.00,"), activity=BUY + SPLIT.format("08", "2:1") + SELL.replace(",4,", ",6,")), "position 1 had cost 90.00 USD, but the purchase in the sheet Account Activity has another price: 100.00 for 4 TSTA"),
    (dict(closed=BOTH.replace("US000TEST001", "TEST")), "'TEST' is not an ISIN"),
    (dict(paid=DIVIDEND.format("0.85", "25 %", "0.15")), "sheet Dividends, row 2: a tax of 0.15 on 1.00 USD doesn't fit the rate of 25 %"),
    (dict(paid=DIVIDEND.format("0.85", "15 %", "-")), "a tax of nothing on 0.85 USD doesn't fit the rate of 15 %"),
    (dict(paid=DIVIDEND.format("9.00", "-", "(1.00)")), "a tax of -1.00 USD"),
    (dict(first="02/01/2026", made="05/01/2025"), "is for 2026-01-02 to 2026-12-31, not for the whole of 2026. Download one from the day you opened the account to 31 December 2026"),
    (dict(first="02/01/2026", last="01/01/2026", partial=True), "is for 2026-01-02 to 2026-01-01, not for the whole of 2026"),
    (dict(first="01/01/2027", made="01/01/2027", last="31/12/2027"), "is for 2027-01-01 to 2027-12-31, not for the whole of 2026"),
    (dict(more="Sheet,New Sheet\nTest,1\n"), "doesn't know the sheet New Sheet")])
def test_what_is_refused(parts, why):
    with pytest.raises(UnreadableStatement) as error:
        read(**parts)
    assert why in str(error.value)


def test_a_file_without_what_it_needs():
    for cut, why in (("Sheet,Dividends\n" + PAID, "has no sheet Dividends"), ("Start Date,02/01/2026 00:00:00\n", "doesn't show the Start Date"), ("Currency,USD\n", "a currency that it does not name")):
        assert cut in file()
        with pytest.raises(UnreadableStatement, match=why):
            etoro.statement(file().replace(cut, ""), 2026, "t.xlsx")
    r = etoro.statement(file(first="01/01/2026").replace("Date Created,02/01/2026 10:00:00\n", ""), 2026, "t.xlsx")
    assert "doesn't say when you opened the account" in said(r, "period")[0] and r.covered == [("eToro", 2026)]


def test_dividends():
    """Two positions of one share were paid on one day, 0.85 + 1.70 after a tax of 0.15 + 0.30. A payment of the year before doesn't count."""
    paid = DIVIDEND.format("0.85", "15 %", "0.15") + DIVIDEND.format("1.70", "15 %", "0.30").replace(",1,Stocks", ",2,Stocks") + DIVIDEND.format("5.00", "0 %", "0").replace("2026", "2025") + DIVIDEND.format("-0.40", "-", "-")
    r = read(paid=paid)
    assert [(d.symbol, d.gross, d.tax, d.after_tax) for d in r.dividends] == [("TSTA", 3, D("0.45"), False)]
    assert "Test Alpha Inc (Stocks) on 2026-04-15, -0.40 USD" in said(r, "other income")[0] and "has 7.15 USD in all, but the dividends in Account Activity add up to 0." in said(r, "dividends differ")[0]


def test_a_dividend_of_a_position_that_was_not_a_share():
    """The sheet of the dividends calls it a share, but Closed Positions shows that it was leveraged."""
    r = read(BOTH.replace("15:30:00,1,20", "15:30:00,2,20"), (BUY + SELL).replace("Stocks", "CFD"), DIVIDEND.format("0.85", "15 %", "0.15"))
    assert not r.dividends and "Test Alpha Inc (CFD) on 2026-04-15, 0.85 USD" in said(r, "other income")[1]


def test_a_share_that_the_file_names_in_one_place_only():
    """A dividend of a share that was bought before the file starts, and is still owned. The rows with its position have its ticker, or no row has it."""
    paid = DIVIDEND.format("0.85", "15 %", "0.15").replace(",1,Stocks,US000TEST001", ",7,Stocks,US000TEST009")
    row = "15/04/2026 02:00:00,Dividend,{}/USD,0.85,-,7,Stocks\n"
    one, other = read(paid=paid, activity=BUY + SELL + row.format("TSTB")), read(paid=paid)
    assert [(d.symbol, d.isin) for d in (*one.dividends, *other.dividends)] == [("TSTB", "US000TEST009"), ("Test Alpha Inc", "US000TEST009")] and not said(one, "dividends differ")


def test_two_files_of_one_account(draft):  # noqa: F811
    r = draft({"a.xlsx": (KIND, file()), "b.xlsx": (KIND, file())})
    assert len(r.sales) == 1 and "show the same trades and income for 2026" in said(r, "copy")[0]
    with pytest.raises(UnreadableStatement, match="b.xlsx and a.xlsx seem to be for the same account and year"):
        draft({"a.xlsx": (KIND, file()), "b.xlsx": (KIND, file(paid=DIVIDEND.format("0.85", "15 %", "0.15")))})


OPENED = dict(first="05/01/2025", made="05/01/2025", last="31/12/2025")         # the first year of an account, and a file with only the second one
LATE = dict(first="01/01/2026", made="05/01/2025")
TWO = "03/02/2025 15:30:00,Open Position,TSTA/USD,1000.00,10,1,Stocks\n04/03/2025 15:30:00,Open Position,TSTA/USD,300.00,5,2,Stocks\n"
SOLD = "1,Buy Test Alpha Inc,Long,400.00,4,03/02/2025 15:30:00,05/05/2026 10:00:00,1,80.00,Stocks,US000TEST001\n", "05/05/2026 10:00:00,Position closed,TSTA/USD,480.00,4,1,Stocks\n"
SPLIT_LATER = "02/03/2026 08:00:00,corp action: Split,TSTA/USD 2:1,0.00,-,1,Stocks\n"


def left(result):
    return sum(x["quantity"] for x in result.purchases_left), sum(x["cost"] for x in result.purchases_left)


def test_a_purchase_that_one_file_shows_whole_and_another_in_part(draft):  # noqa: F811
    """15 for 1300 USD, 43.33 EUR each. 4 of the first 10 were sold for 480 USD, and the second file shows only those 4. So they cost 173.33, and 6 of 1000 and 5 of 300 USD are left."""
    bought = "02/02/2025 10:00:00,Deposit,-,2000.00,-,-,-\n" + TWO
    old, late, both = file("", bought, **OPENED), file(*SOLD, **LATE), file(SOLD[0], bought + SOLD[1], first="05/01/2025", made="05/01/2025")
    own_number = late.replace("\n1,Buy", "\n7,Buy").replace(",4,1,Stocks", ",4,7,Stocks")
    for files, earlier in (({"n.xlsx": late}, {"o.xlsx": old}), ({"n.xlsx": own_number}, {"o.xlsx": old}), ({"n.xlsx": late, "o.xlsx": both}, {}), ({"n.xlsx": both, "o.xlsx": late}, {})):
        r = draft({n: (KIND, t) for n, t in files.items()}, earlier={n: (KIND, t) for n, t in earlier.items()})
        assert [(x[0], x[1], x[2], round(x[3], 2)) for x in sales(r)] == [("TSTA", 4, 240, D("173.33"))] and left(r) == (11, 900) and not said(r, "earlier years")


def test_such_a_part_after_a_split(draft):  # noqa: F811
    """1 for 60 USD and 2 for 100 became 9. The second file shows 3 of them for 60 USD, and not that they were 1. They cost a third of 80 EUR."""
    old = file("", TWO.replace("1000.00,10", "60.00,1").replace("300.00,5", "100.00,2").replace("04/03", "04/02") + SPLIT_LATER.replace("2026", "2025").replace("2:1", "3:1"), **OPENED)
    late = file(SOLD[0].replace("400.00,4", "60.00,3").replace("80.00", "30.00"), SOLD[1].replace("480.00,4", "90.00,3"), **LATE)
    r = draft({"n.xlsx": (KIND, late)}, earlier={"o.xlsx": (KIND, old)})
    assert [(x[1], x[2], round(x[3], 2)) for x in sales(r)] == [(3, 45, D("26.67"))] and left(r) == (6, 100)
    assert ["2025-03-02" in q for q in said(r, etoro.UNPROVEN)] == [True]           # only the older file can say it
    assert not said(r, "earlier years")


@pytest.mark.parametrize("bought,part,asked", [("60.00,1", "60.00,3", "shows 1 for 60 USD, but by n.xlsx you sold a part of that, 3 for 60 USD"), ("500.00,100", "200.00,4", "shows 100 for 500 USD, but by n.xlsx you sold a part of that, 4 for 200 USD"),
                                               ("60.00,1", "180.00,3", "shows 1 for 60 USD, but by n.xlsx you sold a part of that, 3 for 180 USD"),
                                               ("1000.00,3", "333.33,1", None), ("1000.00,3", "1000.00,3.0004", None)])
def test_such_a_part_after_a_split_that_no_file_shows(draft, bought, part, asked):  # noqa: F811
    """The number of shares or the price of one can't be right in both files, so the draft asks. A price or a part of a share that was rounded is no sign of a split."""
    old = file("", TWO.replace("1000.00,10", bought), **OPENED)
    late = file(SOLD[0].replace("400.00,4", part), SOLD[1].replace("480.00,4", f"{D(part.split(',')[0]) + 80},{part.split(',')[1]}"), **LATE)
    asks = said(draft({"n.xlsx": (KIND, late)}, earlier={"o.xlsx": (KIND, old)}), "earlier years")
    assert len(asks) == bool(asked) and all(asked in q and "That doesn't fit, and no file shows why. It can be a split. Add a file for the time between them" in q for q in asks)


def test_two_files_that_show_other_parts(draft):  # noqa: F811
    """6 for 600 USD were bought before both files start, and 5 for 300 later. 2 were sold in 2025 and 4 in 2026, so only the second file shows those 4. That is no sign that one lacks something.
    11 cost 450 EUR, so the 4 cost 163.64."""
    since, bought, older = dict(first="01/01/2025", made="05/01/2024"), TWO.splitlines(True)[1], SOLD[0].replace("03/02/2025", "03/02/2024")
    sooner = older.replace("400.00,4", "200.00,2").replace("2026", "2025"), SOLD[1].replace("480.00,4", "280.00,2").replace("2026", "2025")
    r = draft({"n.xlsx": (KIND, file(sooner[0] + older, bought + sooner[1] + SOLD[1], **since))}, earlier={"o.xlsx": (KIND, file(sooner[0], bought + sooner[1], **since, last="31/12/2025"))})
    assert [(x[1], round(x[3], 2)) for x in sales(r)] == [(4, D("163.64"))] and left(r) == (5, 300) and not said(r, "earlier years")


@pytest.mark.parametrize("split,parts,cost", [("", ("50.00,5", "50.00,5"), 25), (SPLIT_LATER.replace("2026", "2025"), ("40.00,4", "60.00,6"), 30)])
def test_two_parts_of_one_purchase(draft, split, parts, cost):  # noqa: F811
    """Two files, both from after the purchase, each show what was sold in its year. Parts of the same size are still two. In the second case 5 for 100 USD became 10 before both sales."""
    one, two = (SOLD[0].replace("2025", "2024").replace("2026", year).replace("400.00,4", part) for year, part in zip(("2025", "2026"), parts))
    close = lambda part: SOLD[1].replace("480.00,4", f"{D(part.split(',')[0]) + 80},{part.split(',')[1]}")
    r = draft({"n.xlsx": (KIND, file(two, close(parts[1]), first="01/01/2026", made="05/01/2024"))},
              earlier={"o.xlsx": (KIND, file(one, split + close(parts[0]).replace("2026", "2025"), first="01/01/2025", made="05/01/2024", last="31/12/2025"))})
    assert [x[3] for x in sales(r)] == [cost] and not r.purchases_left and not said(r, "missing purchase") and not said(r, "split")


def test_a_purchase_that_you_entered(draft, tmp_path):  # noqa: F811
    """The whole purchase counts, not only the part in the file. A line with fewer shares than were sold can't be the whole."""
    def run(lines):
        (tmp_path / "mine.csv").write_text("symbol,acquired,quantity,cost,currency\n" + lines)
        return draft({"n.xlsx": (KIND, file(*SOLD, **LATE))}, opening_purchases="mine.csv")
    r = run("US000TEST001,2025-02-03,10,1000,USD\nUS000TEST001,2025-03-04,5,300,USD\n")
    assert round(sales(r)[0][3], 2) == D("173.33") and left(r) == (11, 900)
    assert "you entered 10 for 1000 USD, and n.xlsx shows only what you sold of it, 4 for 400 USD. The draft takes yours as the whole purchase" in said(r, "earlier years")[0]
    r = run("US000TEST001,2025-02-03,2,200,USD\n")
    assert sales(r)[0][3] == 200 and left(r) == (0, 0) and "you entered 2 for 200 USD, but n.xlsx shows 4 for 400 USD" in said(r, "earlier years")[0]


def next_year(tmp_path, monkeypatch, old, new, again=""):
    """The draft for 2026 that starts with what the return for 2025 saved. again: a file of 2025 that is added too."""
    folder, texts = None, {"o.xlsx": old, "e.xlsx": new, "a.xlsx": again}
    (tmp_path / "a.xlsx").write_bytes(b"invented")
    monkeypatch.setattr(cli, "text_of", lambda path, *a, **k: texts[path.name])
    (tmp_path / "rates.csv").write_text(RATES)
    for year, name in ((2025, "o.xlsx"), (2026, "e.xlsx")):
        (tmp_path / name).write_bytes(b"invented")
        case = cli.open_case(tmp_path, {"year": year, "employment": {}, "rates": "rates.csv", "documents": [{"type": KIND, "file": name}], "earlier": [str(folder)] if folder else [],
                                        "earlier_documents": [{"type": KIND, "file": "a.xlsx", "year": 2025}] if again and folder else []}, tmp_path)
        folder = folder or case.write(tmp_path / "out")[0]
    return case.draft()


@pytest.mark.parametrize("closed,activity,cost,rest", [
    (*SOLD, D("173.33"), (11, 900)), (SOLD[0].replace("400.00", "200.00"), SPLIT_LATER + SOLD[1].replace("480", "280"), D("86.67"), (26, 1100)), ("", SPLIT_LATER, None, (30, 1300))])
def test_the_year_after(tmp_path, monkeypatch, closed, activity, cost, rest):
    """The first return saves the 10 and the 5 that were bought. The next one starts with them, also if the file of that year only has their split."""
    paid = "01/06/2025,Test Alpha Inc,1.00,0 %,0.00,1,Stocks,US000TEST001\n"
    r = next_year(tmp_path, monkeypatch, file("", TWO + "01/06/2025 01:00:00,Dividend,TSTA/USD,1.00,-,1,Stocks\n", paid, **OPENED), file(closed, activity, **LATE))
    assert [round(x[3], 2) for x in sales(r)] == [cost] * bool(closed) and left(r) == rest
    assert not said(r, "earlier years") and [q for q in said(r, "split") if "By this file you had" not in q] == []


THAT_YEAR = SPLIT_LATER.replace("2026", "2025")


@pytest.mark.parametrize("split,again,asked", [
    ("", "", "Покупки за 2026.csv"), ("", file("", TWO, **OPENED), "a.xlsx"), (THAT_YEAR, "", ""), (THAT_YEAR, file("", TWO + THAT_YEAR, **OPENED), ""),
    (THAT_YEAR, file("", THAT_YEAR, first="01/01/2025", made="05/01/2024", last="31/12/2025"), "")])
def test_a_saved_list_from_before_a_split_that_no_file_shows(tmp_path, monkeypatch, split, again, asked):
    """By the list 10 cost 1000 USD, but 4 of them for 200 were sold, so 10 had become 20. If the file of the first year has that split, the list has the 20. With the 5 from after it they are 25 for 650 EUR."""
    r = next_year(tmp_path, monkeypatch, file("", TWO + split, **OPENED), file(SOLD[0].replace("400.00", "200.00"), SOLD[1].replace("480", "280"), **LATE), again)
    asks = said(r, "earlier years")
    if asked:
        assert [f"{asked} shows 10 for 1000 USD, but by e.xlsx you sold a part of that, 4 for 200 USD. That doesn't fit, and no file shows why. It can be a split" in q for q in asks] == [True]
    else:
        assert left(r) == (21, 1100) and sales(r)[0][3] == 104 and not asks


def test_a_saved_list_that_counted_other_shares_as_sold(tmp_path, monkeypatch):
    """10 of the 15 were sold: 5 from the second purchase and 5 from the first. The list counts the oldest as sold first, so the second purchase is left. The next year eToro sells the rest of the first one."""
    part = lambda n, cost, day, sold, year: f"{n},Buy Test Alpha Inc,Long,{cost},5,{day}/2025 10:00:00,{sold}/{year} 15:30:00,1,0.00,Stocks,US000TEST001\n"
    sell = lambda n, cost, day, year: f"{day}/{year} 15:30:00,Position closed,TSTA/USD,{cost},5,{n},Stocks\n"
    r = next_year(tmp_path, monkeypatch, file(part(1, "500.00", "03/02", "05/05", 2025) + part(2, "300.00", "04/03", "06/05", 2025), TWO + sell(1, "500.00", "05/05", 2025) + sell(2, "300.00", "06/05", 2025), **OPENED),
                  file(part(1, "500.00", "03/02", "05/05", 2026), sell(1, "500.00", "05/05", 2026), **LATE))
    assert [round(x[3], 2) for x in sales(r)] == [D("216.67")] and left(r) == (0, 0)            # 5 of 15 for 650 EUR
    assert ["That is right if the 5 TSTA in Покупки за 2026.csv are all that you had when 2026 began, because the oldest shares can count as sold first" in q for q in said(r, "earlier years")] == [True]


def test_a_split_that_another_broker_shows_too(draft):  # noqa: F811
    """eToro shows the 8 for 100 USD in new shares: they cost as much each as the 8 sold later. So they were 4. At the other broker 5 for 75 EUR became 10. All 18 cost 125 EUR, and 8 of them 55.56."""
    other = ("Action,Time,ISIN,Ticker,Name,Notes,ID,No. of shares,Price / share,Currency (Price / share),Exchange rate,Result,Currency (Result),Total,Currency (Total)\n"
             "Market buy,2026-02-10 14:30:01.000,US000TEST001,TSTA,Test Alpha,,T1,5,30.00,USD,2,,,75.00,EUR\nStock split close,2026-03-02 06:00:00.000,US000TEST001,TSTA,Test Alpha,,T2,5,30.00,USD,2,0.00,EUR,75.00,EUR\n"
             "Stock split open,2026-03-02 06:00:01.000,US000TEST001,TSTA,Test Alpha,,T3,10,15.00,USD,2,,,75.00,EUR\n")
    r = draft({"t.xlsx": (KIND, file(BOTH.replace(",4,", ",8,"), BUY.replace(",4,", ",8,") + SPLIT.format("08", "2:1") + SELL.replace(",4,", ",8,"))), "o.csv": ("trading212", other)})
    assert [(x[1], x[2], round(x[3], 2)) for x in sales(r)] == [(8, 60, D("55.56"))] and left(r) == (10, 150) and not said(r, etoro.UNPROVEN)


def typed(value, column):
    """Numbers and dates as such, not as text. A program can write them in this way."""
    if "Date" in column and value[2:3] == "/":
        return datetime.strptime(value, "%d/%m/%Y %H:%M:%S" if " " in value else "%d/%m/%Y")
    try:
        return float(value.replace(",", "")) if column != "Position ID" else int(value)
    except ValueError:
        return value


def excel(path, text, cells=lambda value, column: value, names=lambda name: name):
    book, sheet = openpyxl.Workbook(), None
    book.remove(book.active)
    for row in csv.reader(text.splitlines()):
        if row[0] == "Sheet":
            sheet, head = book.create_sheet(names(row[1])), []
            continue
        head = head or row
        sheet.append([None if value == "" else cells(value, row[0] if sheet.title == "Account Summary" else column) for value, column in zip(row, head)])
    book.save(path)
    return path


@pytest.mark.parametrize("cells", [lambda value, column: value, typed])
@pytest.mark.parametrize("text", [ONE, OLDER, SPLITS, ASKED])
def test_an_excel_file(tmp_path, text, cells):
    found = text_of(excel(tmp_path / "t.xlsx", text, cells))
    one, other = (etoro.statement(x, 2026, "t.xlsx") for x in (found, text))
    assert recognise.kind(found) == KIND and (one.trades, one.earlier, one.dividends, one.income, one.splits, [q.topic for q in one.questions]) == (other.trades, other.earlier, other.dividends, other.income, other.splits, [q.topic for q in other.questions])


def test_a_file_in_another_language(tmp_path):
    with pytest.raises(UnreadableStatement, match="has 5 sheets with something in them. The app reads only files with one, and the account statement of eToro in English"):
        text_of(excel(tmp_path / "t.xlsx", ONE, names=lambda name: f"Hoja {len(name)}{name[0]}"))


def test_the_page(session, tmp_path):  # noqa: F811
    seen = session.add("a.xlsx", excel(tmp_path / "a.xlsx", ONE).read_bytes())
    assert (seen["type"], seen["why"], seen["text"]) == (KIND, "", False)
    card = session.check(json.dumps({"a.xlsx": KIND}), 2026)["a.xlsx"]["card"]
    assert card["read"] == [("3 purchases", ["1,400.00 USD"]), ("2 sales", ["177.00 USD"]), ("1 dividend", ["1.00 USD"]), ("Tax taken from dividends", ["0.15 USD"]), ("Interest", ["1.10 USD"])]
    assert (card["first"], card["last"]) == ("2026-02-02", "2026-12-31") and not card["unread"]
    assert {why: len(rows) for why, rows in card["left"]} == {readback.MOVED: 2, readback.FEE: 3, "asked about in your draft": 2, "dividends, which come from their own sheet": 1}
    assert web.USES[KIND][1].keys() == {KIND} and cli.BROKERS[KIND] == "eToro"


def test_the_page_reads_rows_without_an_amount():
    text = file("", "01/04/2026 01:00:00,Interest Payment,-,-,-,-,-\n01/05/2026 01:00:00,Stocks Lending,-,-,-,-,-\n01/05/2026 02:00:00,Deposit/Withdrawal Conversion Fee,-,1.00,-,-,-\n")
    r = etoro.statement(text, 2026, "t.xlsx")
    assert not r.income and readback.card(KIND, text, r, 2026)["unread"] == []


def test_the_page_and_the_app_agree(session, tmp_path):  # noqa: F811
    text = ONE.replace("2026", "2025")
    session.files = {"h.plain": session.add("h.plain", excel(tmp_path / "h.xlsx", text).read_bytes())}
    html = session.draft(json.dumps(state(session.files, used=[KIND])))["html"]
    assert "9000000002 (Sell Test Index (TIDX), -10.00 USD)" in html
    folder = tmp_path / "in"
    (folder / "profile.toml").write_text(f'year = 2025\nemployment = {{}}\n[[documents]]\ntype = "{KIND}"\nfile = "h.plain"\n')
    app = cli.load(folder, folder / "profile.toml")
    assert app.draft().totals == session.case.draft().totals and app.draft().totals["gains"] > 0
    made, _ = app.write(tmp_path / "out")
    assert (made / "eToro_2025_508_8141.xlsx").read_bytes() == (folder / "h.plain").read_bytes()
