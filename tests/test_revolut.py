"""An invented statement that follows the layout of the real ones."""
from datetime import date
from decimal import Decimal as D

import pytest

from bgtax.readers import revolut
from bgtax.readers.pdf import UnreadableStatement

TEXT = """Account Statement
Period 01 Mar 2023 - 31 Dec 2026
EUR Portfolio breakdown
Symbol Company ISIN Quantity Price Value % of Portfolio
AAA Example World UCITS ETF (Acc) IE000TEST012 1.5 €20 €30 60%
Positions Value €30 60%
EUR Transactions
Date Symbol Type Quantity Price Side Value Fees Commission
02 Mar 2023 10:00:00 GMT Cash top-up €1,000 €0 €0
03 Mar 2023 10:00:00 GMT AAA Trade - Market 4 €10 Buy €40 €0 €0
04 Mar 2023 10:00:00 GMT AAA Trade - Market 1 €12 Sell €12 €0 €0
05 Mar 2023 10:00:00 GMT BBB Trade - Market 2 €5 Buy €10 €0 €0
06 Mar 2023 10:00:00 GMT BBB Dividend €9 €0 €0
05 Mar 2026 10:00:00 GMT AAA Trade - Market 1.5 €20 Sell €30 €0.02 €0
06 Mar 2026 10:00:00 GMT BBB Trade - Market 2 €600 Sell €1,200 €0 €0
07 Mar 2026 10:00:00 GMT BBB Dividend €0.05 €0 €0
08 Mar 2026 10:00:00 GMT Robo management fee -€0.25 €0 €0
USD Transactions
09 Mar 2026 10:00:00 GMT CCC Trade - Limit 1 US$5 Buy US$5 US$0 US$0
Revolut Securities Europe UAB
"""


def test_trades_dividends_and_earlier_purchases():
    r = revolut.statement(TEXT, 2026, "r")
    assert [(t.symbol, t.quantity, t.amount, t.currency) for t in r.trades] == [("AAA", D("-1.5"), 30, "EUR"), ("BBB", -2, 1200, "EUR"), ("CCC", 1, -5, "USD")]
    assert [(x.symbol, x.quantity, x.cost) for x in r.lots] == [("AAA", 3, 30), ("BBB", 2, 10)]      # 1 of 4 sold in 2025: 40 becomes 30
    assert [(d.symbol, d.gross, d.paid) for d in r.dividends] == [("BBB", D("0.05"), date(2026, 3, 7))]
    assert [(h.symbol, h.quantity, h.fund) for h in r.holdings] == [("AAA", D("1.5"), True)]
    topics = [q.topic for q in r.questions]
    assert {"isin", "foreign tax", "fees", "holding"} <= set(topics) and "BBB, CCC" in next(q.text for q in r.questions if q.topic == "isin")


def test_it_must_cover_the_year():
    with pytest.raises(UnreadableStatement, match="whole of 2026"):
        revolut.statement(TEXT.replace("31 Dec 2026", "30 Nov 2026"), 2026, "r")


def test_an_unknown_row_is_an_error():
    with pytest.raises(UnreadableStatement, match="Stock split"):
        revolut.statement(TEXT + "10 Mar 2026 10:00:00 GMT AAA Stock split 2 €0 €0\n", 2026, "r")
