"""The Interactive Brokers CSV. Every figure, account and company is invented."""
import json
from decimal import Decimal as D

import pytest

from bgtax import cli, recognise, web
from bgtax.readers import ibkr, ibkr_csv
from bgtax.readers.pdf import UnreadableStatement
from test_page import pdf, session, state, tab  # noqa: F401
from test_readers import TRADES

CSV = """Statement,Header,Field Name,Field Value
Statement,Data,BrokerName,Interactive Brokers Ireland Limited
Statement,Data,Title,Activity Summary
Statement,Data,Period,"January 1, 2025 - December 31, 2025"
Cash Report,Header,Currency Summary,Currency,Total,Securities,Futures,
Cash Report,Data,Dividends,Base Currency Summary,18,18,0,
Cash Report,Data,Trades (Sales),EUR,85.5,85.5,0,
Cash Report,Data,Trades (Purchase),EUR,-140,-140,0,
Cash Report,Data,Dividends,USD,20,20,0,
Cash Report,Data,Withholding Tax,USD,-2,-2,0,
Cash Report,Data,Broker Interest Paid and Received,USD,3,3,0,
Cash Report,Data,Trades (Sales),USD,44,44,0,
Open Positions,Header,DataDiscriminator,Asset Category,Currency,Symbol,Quantity,Mult,Cost Price,Cost Basis,Close Price,Value,Unrealized P/L,Code
Open Positions,Data,Summary,Stocks,EUR,TST,5.5,1,10,55,11,60.5,5.5,
Open Positions,Total,,Stocks,EUR,,,,,55,,60.5,5.5,
Trades,Header,DataDiscriminator,Asset Category,Currency,Account,Symbol,Date/Time,Quantity,T. Price,C. Price,Proceeds,Comm/Fee,Basis,Realized P/L,MTM P/L,Code
Trades,Data,Order,Stocks,EUR,X1,TST,"2025-03-01, 10:00:00",10,10,10,-100,-1,101,0,0,O
Trades,Data,Order,Stocks,EUR,X2,TST,"2025-06-01, 10:00:00",-4.5,19,19,85.5,-1,-45,40.5,0,C;P
Trades,SubTotal,,Stocks,EUR,TST,,,5.5,,,-14.5,-2,56,40.5,0,
Trades,Header,DataDiscriminator,Asset Category,Currency,Account,Symbol,Date/Time,Quantity,T. Price,,Proceeds,Comm in EUR,,,MTM in EUR,Code
Trades,Data,Order,Forex,USD,X1,EUR.USD,"2025-02-01, 10:00:00",-40,1.1,,44,0,,,0,AFx
Transfers,Header,Asset Category,Currency,Account,Symbol,Date,Type,Direction,Xfer Company,Xfer Account,Qty,Xfer Price,Market Value,Realized P/L,Cash Amount,Code
Transfers,Data,Stocks,EUR,X1,TST,2025-05-04,Internal,Out,--,X2,-10,--,-100.00,0.00,0.00,
Transfers,Data,Stocks,EUR,X2,TST,2025-05-04,Internal,In,--,X1,10,--,100.00,0.00,0.00,
Transfers,Data,Total,,,,,,,,,,,-0,0,0,
Dividends,Header,Currency,Account,Date,Description,Amount
Dividends,Data,USD,X1,2025-04-05,ABC(US0000TEST02) Cash Dividend USD 1.00 per Share (Ordinary Dividend),12
Dividends,Data,USD,X2,2025-04-05,ABC(US0000TEST02) Cash Dividend USD 1.00 per Share (Ordinary Dividend),8
Dividends,Data,Total,,,,20
Withholding Tax,Header,Currency,Account,Date,Description,Amount,Code
Withholding Tax,Data,USD,X1,2025-04-05,ABC(US0000TEST02) Cash Dividend USD 1.00 per Share - US Tax,-1.2,
Withholding Tax,Data,USD,X2,2025-04-05,ABC(US0000TEST02) Cash Dividend USD 1.00 per Share - US Tax,-0.8,
Withholding Tax,Data,Total,,,,-2,
Financial Instrument Information,Header,Asset Category,Symbol,Description,Conid,Security ID,Underlying,Listing Exch,Multiplier,Type,Code
Financial Instrument Information,Data,Stocks,"TST, TSTd",TEST COMPANY,12345,DE000TEST001,TST,IBIS,1,COMMON,
Financial Instrument Information,Data,Stocks,ABC,ANOTHER ONE INC,12346,US0000TEST02,ABC,NYSE,1,COMMON,
"""
REPORT = """Trade Confirmation Report
January 1, 2025 - December 31, 2025
Trades
Stocks
EUR
X1 TST 2025-03-01, 10:00:00 2025-03-08 - BUY 10 10.0000 -100.00 -1.00 0.00 LMT O
X1 TST 2025-03-01, 10:00:00 2025-03-08 IBIS BUY 10 10.0000 -100.00 -1.00 0.00 LMT O
X2 TST 2025-06-01, 10:00:00 2025-06-07 - SELL -4.5 19.0000 85.50 -1.00 0.00 LMT C;P
X2 TST 2025-06-01, 10:00:00 2025-06-07 IBIS SELL -4.5 19.0000 85.50 -1.00 0.00 LMT C;P
Financial Instrument Information
Stocks
TST TEST COMPANY 12345 DE000TEST001 TST IBIS 1 COMMON
"""


def topics(r):
    return sorted(q.topic for q in r.questions)


def test_several_accounts_in_one_file():
    r = ibkr_csv.statement(CSV, 2025, "a.csv")
    assert [(t.symbol, t.isin, t.quantity, t.amount, t.venue, t.sec_type) for t in r.trades] == [
        ("TST", "DE000TEST001", D(10), D(-100), "", "COMMON"), ("TST", "DE000TEST001", D("-4.5"), D("85.5"), "", "COMMON")]
    assert [(d.isin, d.gross, d.tax) for d in r.dividends] == [("US0000TEST02", D(20), D(2))]      # both accounts, one payment
    assert [(i.code, i.amount) for i in r.income] == [("603", D(3))]
    assert [(h.isin, h.quantity) for h in r.holdings] == [("DE000TEST001", D("5.5"))]
    assert topics(r) == ["market report", "settlement date"]         # the transfer between the two accounts is no sale and no question


@pytest.mark.parametrize("change, topic", [
    (("Transfers,Data,Stocks,EUR,X1,TST,2025-05-04,Internal,Out,--,X2,-10,--,-100.00,0.00,0.00,\n", ""), "transfer"),
    (("Trades (Sales),EUR,85.5", "Trades (Sales),EUR,95.5"), "trade total"),
    (("Dividends,USD,20", "Dividends,USD,25"), "dividend total"),
    (("December 31, 2025", "November 28, 2025"), "period"),
    (("US0000TEST02) Cash Dividend USD 1.00 per Share (O", "US0000TEST02 Cash Dividend USD 1.00 per Share (O"), "dividend row"),
    (("Summary,Stocks,EUR,TST", "Summary,Bonds,EUR,TST"), "holding")])
def test_what_does_not_add_up_is_a_question(change, topic):
    assert topic in topics(ibkr_csv.statement(CSV.replace(*change), 2025, "a.csv"))


@pytest.mark.parametrize("change", [("January 1, 2025", "January 2, 2025"), ("Activity Summary", "Realized Summary"), ("Order,Stocks", "Order,CFDs"), (",Proceeds,", ",Something,"),
                                    ("2025 - December 31, 2025", "2025 - December 31, 2026")])
def test_a_file_that_does_not_fit_is_refused(change):
    with pytest.raises(UnreadableStatement):
        ibkr_csv.statement(CSV.replace(*change), 2025, "a.csv")


def test_corporate_actions():
    rows = ("Corporate Actions,Header,Asset Category,Currency,Account,Report Date,Date/Time,Description,Quantity,Proceeds,Value,Realized P/L,Code\n"
            'Corporate Actions,Data,Stocks,EUR,X1,2025-07-02,"2025-07-01, 20:25:00","TST(DE000TEST001) Split 1 for 10 (TST.OLD, TEST COMPANY, DE000TEST001)",-100,0,0,0,\n'
            'Corporate Actions,Data,Stocks,EUR,X1,2025-07-02,"2025-07-01, 20:25:00","TST(DE000TEST001) Split 1 for 10 (TST, TEST COMPANY, DE000TEST019)",10,0,0,0,\n'
            'Corporate Actions,Data,Total,,,,,,,0,0,0,\n')
    r = ibkr_csv.statement(CSV + rows, 2025, "a.csv")
    assert [(s.before, s.after) for s in r.splits] == [(D(100), D(10))] and "split" in topics(r)


def both(report=REPORT, csv=CSV):
    found = [("ibkr-csv", ibkr_csv.statement(csv, 2025, "a.csv")), ("ibkr-trades", ibkr.trades(report, 2025, "t.pdf"))]
    ibkr_csv.combine(found)
    return found[0][1], found[1][1]


def test_the_trade_report_adds_the_market():
    file, report = both()
    assert not file.trades and not file.questions and [t.venue for t in report.trades] == ["IBIS", "IBIS"]


def test_different_trades_are_never_added_up():
    file, report = both(REPORT.replace("SELL -4.5 19.0000", "SELL -3 28.5000"))
    assert len(file.trades) == 2 and not report.trades and "trades differ" in topics(file)


def test_the_same_statement_twice_is_refused():
    with pytest.raises(ValueError, match="Keep only one"):
        ibkr_csv.combine([("ibkr-csv", None), ("ibkr-activity", None)])


@pytest.mark.parametrize("name", ["statement.csv", "statement.plain", "statement", "statement.pdf"])
def test_known_by_its_content(session, name):  # noqa: F811
    assert session.add(name, b"\xef\xbb\xbf" + CSV.encode())["type"] == "ibkr-csv"
    assert "Not a PDF" in session.add("else.csv", b"Date,Amount\n2025-01-01,5\n")["why"]
    assert "Not a PDF" in session.add("photo.jpg", bytes(range(128, 256)) * 9)["why"]
    assert recognise.kind(CSV + TRADES) != "ibkr-trades"


def test_the_page_and_the_app_agree(session, tmp_path):  # noqa: F811
    session.files = {"st.plain": session.add("st.plain", CSV.encode())}
    html = session.draft(json.dumps(state(session.files, used=["ibkr"])))["html"]
    assert "is missing" not in html and "Add the Trade Confirmation Report too" in html
    folder = tmp_path / "in"
    (folder / "profile.toml").write_text('year = 2025\nemployment = {}\n[[documents]]\ntype = "ibkr-csv"\nfile = "st.plain"\n')
    app = cli.load(folder, folder / "profile.toml")
    assert app.draft().totals == session.case.draft().totals and app.draft().totals["due"] > 0
    made, _ = app.write(tmp_path / "out")
    assert (made / "IBKR_EN_EUR_508_8141.csv").exists()


def test_attached_on_the_page(tab):  # noqa: F811
    assert tab.locator("#statements").get_attribute("accept") is None         # Android greys out what doesn't match
    tab.get_by_label("Income year").select_option("2025")
    tab.get_by_role("button", name="Next: your files").click()
    tab.locator("#statements").set_input_files([{"name": "Statement 1.plain", "mimeType": "text/plain", "buffer": CSV.encode()}])
    tab.get_by_text("Worth adding", exact=True).wait_for(timeout=90000)
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    assert tab.get_by_text("Added", exact=True).count() == 1 and tab.get_by_text("Missing", exact=True).count() == 0
    assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
    tab.get_by_role("button", name="Next: anything else").click()
    tab.get_by_role("button", name="Work out the tax").click()
    tab.locator("#result h1").wait_for(timeout=60000)
    assert not tab.errors


__all__ = ["web", "pdf"]
