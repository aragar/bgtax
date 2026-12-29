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
    assert [(t.symbol, t.quantity, t.traded.year) for t in r.earlier] == [("AAA", 4, 2023), ("AAA", -1, 2023), ("BBB", 2, 2023)] and not r.lots
    assert [(d.symbol, d.gross, d.paid) for d in r.dividends] == [("BBB", D("0.05"), date(2026, 3, 7))]
    assert [(h.symbol, h.quantity, h.fund) for h in r.holdings] == [("AAA", D("1.5"), True), ("CCC", 2, False)]
    topics = [q.topic for q in r.questions]
    assert {"isin", "fees"} == set(topics) and r.dividends[0].after_tax and "no ISIN for BBB, because" in next(q.text for q in r.questions if q.topic == "isin")


def test_shares_that_the_statement_leaves_out_were_not_owned():
    owned = lambda text: revolut.statement(text, 2026, "r").lists_owned
    assert owned(TEXT) == ["Revolut"] and owned(TEXT.replace("Portfolio breakdown", "")) == [] and owned(TEXT.replace("- 31 Dec 2026", "- 31 Jan 2027")) == []
    assert owned(TEXT.replace("EUR Transactions", "BBB A name on\nEUR Transactions", 1)) == []      # a row that could not be read


def test_it_must_cover_the_year():
    with pytest.raises(UnreadableStatement, match="whole of 2026"):
        revolut.statement(TEXT.replace("31 Dec 2026", "30 Nov 2026"), 2026, "r")


def test_an_unknown_row_is_an_error():
    with pytest.raises(UnreadableStatement, match="Stock split"):
        revolut.statement(TEXT + "10 Mar 2026 10:00:00 GMT AAA Stock split 2 €0 €0\n", 2026, "r")
