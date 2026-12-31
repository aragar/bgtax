"""An invented statement that follows the layout of the real ones."""
from datetime import date
from decimal import Decimal as D

import pytest

import samples
from bgtax import history, readback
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
    for row in ("AAA Something new 2 €0 €0", "AAA Stock split -2 €0 €0 €0"):            # a split that takes shares away has not been seen yet
        with pytest.raises(UnreadableStatement, match=row):
            revolut.statement(TEXT + f"10 Mar 2026 10:00:00 GMT {row}\n", 2026, "r")


def splits(*rows, held=30, until="31 Dec 2026", year=2026):
    """(before, after, ratio, day) of each split of EEE, and what the app asks. held: shares at the end of the statement."""
    text = f"Account Statement\nPeriod 01 Jan 2025 - {until}\nUSD Portfolio breakdown\n" + (f"EEE Example Company US0000TEST50 {held} US$6 US$90 80%\n" if held else "") + "USD Transactions\n"
    r = revolut.statement(text + "".join(f"{day} GMT EEE {what} US$0 US$0 US$0\n" for day, what in rows) + "Revolut Securities Europe UAB\n", year, "r")
    return [(s.before, s.after, (s.new_for, s.old_for), s.day) for s in r.splits], [q.text for q in r.questions if q.topic in ("split", "corporate action")], r


BOUGHT, DOUBLED = ("02 Mar 2026 15:00:00", "Trade - Market 5 US$2 Buy"), ("01 Jun 2026 08:00:00", "Stock split 10")


def test_two_splits_and_one_after_the_year():
    """Going back from the 90 of 2027: 90 - 60 = 30, and 30 - 20 = 10. The one of 2027 isn't in this return, but it counts for the numbers."""
    rows = [("03 Mar 2025 08:00:00", "Stock split 5"), DOUBLED, ("05 Jan 2027 15:00:00", "Trade - Market 10 US$2 Buy"), ("01 Feb 2027 08:00:00", "Stock split 60")]
    found, asked, r = splits(*rows, held=90, until="28 Feb 2027")
    assert found == [(5, 10, (2, 1), date(2025, 3, 2)), (10, 20, (2, 1), date(2026, 5, 31))] and len(asked) == 1 and not r.trades
    found, asked, r = splits(*rows, ("09 Feb 2027 08:00:00", "Something new 4"), held=90, until="28 Feb 2027")
    assert not found and len(asked) == 2 and "EEE: a split on the morning of 2026-06-01 added 10 shares, but it isn't clear how many there were before it." in asked[1]


@pytest.mark.parametrize("held, before", [(20, 10), (15, 5), (10, None), (5, None), (0, None), ("a name on", None)])
def test_a_split_needs_the_number_of_shares_before_it(held, before):
    found, asked, r = splits(DOUBLED, held=held)
    assert [x[0] for x in found] == ([before] if before else []) and len(asked) == 1 and ("work out the price by hand" in asked[0]) == (not before)
    assert not splits(DOUBLED, held=20)[2].trades


def test_a_share_that_is_listed_under_a_new_ticker():
    """10 bought, 10 added and 15 sold leave 5. The list has them as NEW, so there would be 0 at the end and less than none at the start."""
    found, asked, _ = splits(BOUGHT, BOUGHT, DOUBLED, ("03 Jun 2026 15:00:00", "Trade - Market 15 US$2 Sell"), held="")
    assert not found and "it isn't clear how many there were before it" in asked[0]


@pytest.mark.parametrize("day", ["09 Jun 2025", "09 Jun 2026"])
def test_a_ratio_that_is_not_n_for_1_is_a_question_in_any_year(day):
    """3 shares and 4 more. That can be 7 for 3, or something that the statement doesn't show."""
    found, asked, r = splits((f"{day} 08:00:00", "Stock split 4"), held=7)
    assert found[0][2] == (7, 3) and [q.topic for q in r.questions if "7 for 3" in q.text] == ["corporate action"] and "Revolut doesn't print the ratio" in asked[0]


def test_the_page_shows_a_split_that_was_left_out():
    row = "01 Jun 2026 08:00:00 GMT EEE Stock split 10 US$0 US$0 US$0"
    text = f"Account Statement\nPeriod 01 Jan 2025 - 31 Dec 2026\n{{}}USD Transactions\n{row}\nRevolut Securities Europe UAB\n"
    left = lambda text: readback.card("revolut-securities", text, revolut.statement(text, 2026, "r"), 2026)["left"]
    assert left(text.format("")) == [["a split that the app asks about", [row]]] and not left(text.format("USD Portfolio breakdown\nEEE Example Company US0000TEST50 20 US$6 US$90 80%\n"))


def test_the_times_of_two_trades_on_one_day_give_their_order():
    """The rows are out of order here. The sale at 10:00 was before the purchase at 15:00."""
    rows = "01 Jun 2026 15:00:00 GMT EEE Trade - Market 5 US$2 Buy US$10 US$0 US$0\n01 Jun 2026 10:00:00 GMT EEE Trade - Market 5 US$3 Sell US$15 US$0 US$0\n"
    r = revolut.statement(f"Account Statement\nPeriod 01 Jan 2025 - 31 Dec 2026\nUSD Transactions\n{rows}Revolut Securities Europe UAB\n", 2026, "r")
    assert [t.quantity for t in sorted(r.trades, key=lambda t: t.seq)] == [-5, 5] and history.in_order(r.trades, lambda t: t.symbol) == {("EEE", date(2026, 6, 1))}


def test_a_split_without_a_list_of_shares():
    text = samples.text("revolut-securities/03-share-splits").replace("Portfolio breakdown", "")
    r = revolut.statement(text, 2026, "r")
    assert not [s for s in r.splits if s.new[1] == "GGG"] and not r.lists_owned


def test_a_trade_before_the_split_on_the_same_day_is_a_question():
    """Nobody knows then if it was in old or in new shares."""
    early, late = ("01 Jun 2026 07:59:00", "Trade - Market 5 US$2 Buy"), ("01 Jun 2026 15:00:00", "Trade - Market 5 US$2 Buy")
    assert not splits(early, DOUBLED, held=20)[0] and splits(BOUGHT, DOUBLED, late, held=25)[0] == [(10, 20, (2, 1), date(2026, 5, 31))]


@pytest.mark.parametrize("before, added, ratio", [("10", "10", (2, 1)), ("4", "2", (3, 2)), ("40", "9", None), ("0.5", "0.5", (2, 1)), ("7", "0.35", (21, 20)), ("0.03", "0.02", (5, 3)), ("0.07", "0.03", (10, 7)),
                                                  ("1.23456789", "0.61728395", (3, 2)), ("1.23456789", "0.61728393", (3, 2)), ("1.23456789", "0.61728385", None), ("0", "5", None), ("-5", "10", None), ("0.0333", "0.0001", None), ("1000", "-999.9", None)])
def test_the_ratio_of_a_split(before, added, ratio):
    """49 for 40 is not a ratio that a company would use, so it's a question."""
    assert revolut._ratio(D(before), D(added), 2) == ratio
