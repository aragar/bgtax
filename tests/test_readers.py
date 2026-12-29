"""Invented statements that follow the layout of the real ones."""
from decimal import Decimal as D

import pytest

from bgtax.readers import ibkr, p2p
from bgtax.readers.pdf import UnreadableStatement

TRADES = """Trade Confirmation Report
January 1, 2026 - December 31, 2026
Trades
Stocks
EUR
X000 TST 2026-03-02, 10:00:00 2026-03-04 - SELL -3 10.0000 30.00 -3.00 0.00 LMT C;P
X000 TST 2026-03-02, 10:00:00 2026-03-04 IBIS SELL -1 10.0000 10.00 -3.00 0.00 LMT C;P
X000 TST 2026-03-02, 10:00:01 2026-03-04 GETTEX SELL -2 10.0000 20.00 0.00 0.00 LMT C;P
Total TST (Sold) -3 10.0000 30.00 -3.00 0.00
Equity and Index Options
USD
X000 TST 18DEC26 7 C 2026-05-02, 10:00:00 2026-05-03 - BUY 2 1.5000 -300.00 -1.00 0.00 LMT O
X000 TST 18DEC26 7 C 2026-05-02, 10:00:00 2026-05-03 CBOE BUY 2 1.5000 -300.00 -1.00 0.00 LMT O
Forex
USD
X000 EUR.USD 2026-05-02, 10:00:00 2026-05-03 - BUY 5 1.1000 -5.50 0.00 0.00 MKT AFx
Financial Instrument Information
Stocks
TST, TSX TEST COMPANY 12345 DE000TEST001 TST IBIS 1 COMMON
"""

ACTIVITY = """Activity Statement
January 1, 2026 - December 31, 2026
Cash Report
Total Securities Futures
Base Currency Summary
Dividends 9.00 9.00 0.00
USD
Dividends 10.00 10.00 0.00
Broker Interest Paid and Received 2.00 2.00 0.00
Other Fees 50.00 50.00 0.00
Commissions -1.00 -1.00 0.00
Withholding Tax -1.00 -1.00 0.00
Open Positions
Symbol Quantity Mult Cost Price Cost Basis Close Price Value Unrealized P/L Code
Stocks
EUR
TST 1,200 1 10.0 12,000.00 11.0000 13,200.00 1,200.00
Forex Balances
Corporate Actions | Glossary
Withholding Tax Dividends
Change in Dividend Accruals
Stocks
USD
TST 2026-05-01 2026-05-02 2026-06-01 10 1.00 0.00 1.00 10.00 9.00 Po
TST 2026-06-01 2026-05-02 2026-06-01 10 -1.00 0.00 1.00 -10.00 -9.00 Re
Financial Instrument Information
TST TEST COMPANY 12345 DE000TEST001 TST IBIS 1 COMMON
"""

IUVO = """Your income for the period 2026-01-01 - 2026-12-31, generated on iuvo marketplace is:
Interest income 100.00 EUR
Originators from Bulgaria 100.00 EUR
Late fees 1.00 EUR
Secondary market gains 5.00 EUR
Campaign rewards
2.00 EUR
Interest income iuvoSAVE 3.00 EUR
Total 111.00 EUR
Secondary market fees -0.10 EUR
Secondary market losses -0.50 EUR
Total -0.60 EUR
"""


def test_ibkr_trades_split_by_market():
    r = ibkr.trades(TRADES, 2026, "t")
    assert [(t.venue, t.quantity, t.kind) for t in r.trades] == [("IBIS", -1, "stock"), ("GETTEX", -2, "stock"), ("CBOE", 2, "option")]
    assert r.trades[0].isin == "DE000TEST001" and r.trades[0].sec_type == "COMMON"
    assert not r.notes          # only the order row, no execution
    assert r.trades[2].symbol == "TST 18DEC26 7 C" and r.trades[2].amount == D("-300")


def test_ibkr_trades_must_add_up():
    with pytest.raises(UnreadableStatement):
        ibkr.trades(TRADES.replace("GETTEX SELL -2", "GETTEX SELL -1"), 2026, "t")


def test_ibkr_unsupported_type_stops():
    with pytest.raises(UnreadableStatement):
        ibkr.trades(TRADES.replace("\nStocks\nEUR", "\nCFDs\nEUR", 1), 2026, "t")


def test_ibkr_activity():
    r = ibkr.activity(ACTIVITY, 2026, "a")
    assert (r.dividends[0].gross, r.dividends[0].tax, r.dividends[0].currency) == (10, 1, "USD")
    assert r.income[0].amount == 2 and r.holdings[0].quantity == 1200
    assert [q.topic for q in r.questions] == ["other income"]


def test_ibkr_dividend_mismatch_is_a_question():
    r = ibkr.activity(ACTIVITY.replace("Dividends 10.00 10.00", "Dividends 12.00 12.00"), 2026, "a")
    assert "dividend total" in [q.topic for q in r.questions]


def test_wrong_year_is_refused():
    for read, text in ((ibkr.trades, TRADES), (ibkr.activity, ACTIVITY), (p2p.iuvo, IUVO)):
        with pytest.raises(UnreadableStatement):
            read(text, 2025, "x")


def test_iuvo():
    r = p2p.iuvo(IUVO, 2026, "i")
    assert [(i.code, i.amount) for i in r.income] == [("603", 103), ("late_fee", 1), ("606", 2)]
    assert (r.gains[0].gains, r.gains[0].losses) == (5, D("0.50"))
    with pytest.raises(UnreadableStatement):
        p2p.iuvo(IUVO.replace("Late fees 1.00", "Late fees 9.00"), 2026, "i")


def test_robocash():
    text = ("Tax report for the year ended 31.12.2026\nEarned interest €10.00\nEarned income from bonuses €1.00\n"
            "Total earned income 31.12.2026 €11.00\nTaxes withheld €0.00\n")
    assert [i.amount for i in p2p.robocash(text, 2026, "r").income] == [10, 1]


def test_bondora_accrued_interest_is_kept_apart():
    text = "Report 01/01/2026 - 12/31/2026\nGo & Grow 0€ 0€ 0€ 5.00€ 7.00€ 5.00€\nBonus income received on Bondora account* 0€\n"
    r = p2p.bondora(text, 2026, "b")
    assert [(i.code, i.amount) for i in r.income] == [("603", 5), ("606", 0), ("accrued", 7)]


def test_currency_conversions_are_listed_and_not_counted():
    fill = "X000 EUR.USD 2026-05-02, 10:00:00 2026-05-03 IDEALFX BUY 5 1.1000 -5.50 0.00 0.00 MKT AFx\n"
    r = ibkr.trades(TRADES.replace("Financial Instrument Information", fill + "Financial Instrument Information"), 2026, "t.pdf")
    assert [n.topic for n in r.notes] == ["currency_conversion"] and "5.50 USD" in r.notes[0].text and len(r.questions) == 0


MINTOS = """Reporting year: 2026
Interest
In the period from 01.01.2026 to 31.12.2026, the investor received the following interest:
Interest received Currency Amount Withholding tax Amount after tax EUR
From investments in
EUR 10.00 - - 10.00 10.00
Claims
Notes EUR 100.00 5% 5.00 95.00 95.00
For Claims details, see Annex No.2
Income
the investor received the following capital gains:
Income type Currency Amount EUR
Loans EUR -3.00 -3.00
Notes EUR 4.00 4.00
See detailed information in Annex No.4
the investor received the following other income:
Income type Currency Amount EUR
Bonus EUR 7.00 7.00
Expenses
the following investments were classified as bad debt:
Type Currency Amount EUR
- - - -
The amounts in the table above
Interest earned from investments in Claims:
Total 4.00 4.00
Total 10.00
This statement is prepared
"""


def test_mintos_with_income():
    r = p2p.mintos(MINTOS, 2026, "m.pdf")
    assert [(i.code, i.amount) for i in r.income] == [("603", 110), ("606", 7)] and (r.gains[0].gains, r.gains[0].losses) == (4, 3)
    assert [q.topic for q in r.questions] == ["foreign tax", "mintos", "mintos"] and "5.00" in r.questions[0].text


@pytest.mark.parametrize("change", [("\nTotal 10.00", "\nTotal 210.00"), ("Loans EUR -3.00 -3.00", "Loans EUR -3.00 abc"),
                                    ("Bonus EUR 7.00 7.00\n", ""), ("Reporting year: 2026", "Reporting year: 2025")])
def test_mintos_that_cannot_be_read_is_refused(change):
    with pytest.raises(UnreadableStatement):
        p2p.mintos(MINTOS.replace(*change), 2026, "m.pdf")
