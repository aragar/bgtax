"""An invented statement that follows the layout of the real ones."""
from datetime import date
from decimal import Decimal as D

import pytest

import samples
from bgtax.readers import revolut
from bgtax.readers.pdf import UnreadableStatement

TEXT = samples.text("revolut-securities/01-several-years")


def test_trades_dividends_and_earlier_purchases():
    r = revolut.statement(TEXT, 2026, "r")
    assert [(t.symbol, t.quantity, t.amount, t.currency) for t in r.trades] == [("AAA", D("-1.5"), 30, "EUR"), ("BBB", -2, 1200, "EUR"), ("CCC", 2, -10, "USD")]
    assert [(x.symbol, x.quantity, x.cost) for x in r.lots] == [("AAA", 3, 30), ("BBB", 2, 10)]      # 1 of 4 sold in 2025: 40 becomes 30
    assert [(d.symbol, d.gross, d.paid) for d in r.dividends] == [("BBB", D("0.05"), date(2026, 3, 7))]
    assert [(h.symbol, h.quantity, h.fund) for h in r.holdings] == [("AAA", D("1.5"), True), ("CCC", 2, False)]
    topics = [q.topic for q in r.questions]
    assert {"isin", "foreign tax", "fees", "holding"} <= set(topics) and "no ISIN for BBB, because" in next(q.text for q in r.questions if q.topic == "isin")


def test_it_must_cover_the_year():
    with pytest.raises(UnreadableStatement, match="whole of 2026"):
        revolut.statement(TEXT.replace("31 Dec 2026", "30 Nov 2026"), 2026, "r")


def test_an_unknown_row_is_an_error():
    with pytest.raises(UnreadableStatement, match="Stock split"):
        revolut.statement(TEXT + "10 Mar 2026 10:00:00 GMT AAA Stock split 2 €0 €0\n", 2026, "r")
