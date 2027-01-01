"""Invented statements that follow the layout of the real ones."""
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

import samples
from bgtax import cli
from bgtax.engine import Engine, load_rules
from bgtax.model import Dividend, Income, Lot, Records
from bgtax.rates import Rates
from bgtax.readers import ibkr, p2p
from bgtax.readers.pdf import UnreadableStatement, number, text_of

TRADES = samples.text("ibkr-trades/01-order-and-executions")

ACTIVITY = samples.text("ibkr-activity/01-accruals-only")

IUVO = samples.text("iuvo/01-with-iuvosave")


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


def on_one_day(*rows):
    lines = [f"X000 TST 2026-03-02{time and f', {time}'} 2026-03-04 {market} {'BUY' if q > 0 else 'SELL'} {q} 1.0000 {amount}.00 0.00 0.00 LMT {code}" for time, q, amount, code in rows for market in ("-", "IBIS")]
    return ibkr.trades(TRADES.split("X000", 1)[0] + "\n".join(lines) + "\nFinancial Instrument Information" + TRADES.split("Financial Instrument Information", 1)[1], 2026, "t")


def test_ibkr_trades_are_in_the_order_of_their_times():
    """The report lists all purchases of a share before its sales. 10 are sold short for 100 in the morning and bought back for 80, then 5 are bought for 45."""
    r = on_one_day(("15:30:00", 10, -80, "C"), ("16:10:00", 5, -45, "O"), ("09:30:05", -4, 40, "O"), ("09:30:05", -6, 60, "O"))
    assert [t.amount for t in sorted(r.trades, key=lambda t: t.seq)] == [40, 60, -80, -45] and len({t.seq for t in r.trades}) == 4
    out = Engine(load_rules(2026), Rates([]))._run(r)
    assert out.totals["gains"] == 20 and [(x["quantity"], x["cost"]) for x in out.purchases_left] == [(5, 45)] and not [q for q in out.questions if q.topic in ("short sale", "same day")]


@pytest.mark.parametrize("times", [("09:30:05", "09:30:05"), ("", ""), ("09:31", "09:30:05")])
def test_ibkr_a_purchase_that_closes_comes_after_the_sale_of_the_same_second(times):
    """10 cost 100. 15 are sold for 150 in two parts, 5 of them short, and these are bought back for 45. 150 - 100 - 45."""
    r = on_one_day((times[0], 5, -45, "C"), (times[1], -6, 60, "C"), (times[1], -9, 90, "C;O"))
    r.lots.append(Lot("TST", date(2025, 3, 3), D(10), D(100), "EUR", "old", isin=r.trades[0].isin))
    out = Engine(load_rules(2026), Rates([]))._run(r)
    assert out.totals["gains"] == 5 and not out.purchases_left and not [q for q in out.questions if q.topic == "same day" or "not in these documents" in q.text]


@pytest.mark.parametrize("time", ["09:30:05", ""])
@pytest.mark.parametrize("sold, code, owned", [(5, "O", 0), (15, "C;O", 10)])
def test_ibkr_a_purchase_that_closes_and_opens_in_the_second_of_a_sale(time, sold, code, owned):
    """5 are sold short for 50, next to the 10 for 100 that are owned. 8 are bought for 72: 5 of them close that, and 3 for 27 are left. 50 - 45. Only this order fits the codes."""
    r = on_one_day((time, 8, -72, "C;O"), (time, -sold, sold * 10, code))
    r.lots += [Lot("TST", date(2025, 3, 3), D(owned), D(owned * 10), "EUR", "old", isin=r.trades[0].isin)] if owned else []
    out = Engine(load_rules(2026), Rates([]))._run(r)
    assert out.totals["gains"] == 5 and [(x["quantity"], x["cost"]) for x in out.purchases_left] == [(3, 27)] and not [q for q in out.questions if "not in these documents" in q.text]
    assert not [q for q in out.questions if q.topic == "same day"]


def test_ibkr_shares_that_are_removed_go_after_the_sales_of_that_day():
    """5 for 50 and 5 for 100. The oldest first: the 5 sold cost 50, and the 5 removed later that day 100."""
    r, gone = on_one_day(("23:59:59", -5, 100, "C")), ibkr.activity(samples.text("ibkr-activity/05-delisted"), 2026, "a").trades[0]
    r.trades.append(replace(r.trades[0], amount=D(0), seq=gone.seq, delisted=gone.delisted))
    r.lots += [Lot("TST", date(year, 3, 3), D(5), D(cost), "EUR", "old", isin=r.trades[0].isin) for year, cost in ((2024, 50), (2025, 100))]
    out = Engine(load_rules(2026), Rates([]), choices={"lots": "fifo"})._run(r)
    assert [(s.amount, s.cost) for s in out.sales] == [(100, 50), (0, 100)]


def test_ibkr_activity():
    r = ibkr.activity(ACTIVITY, 2026, "a")
    assert (r.dividends[0].gross, r.dividends[0].tax, r.dividends[0].currency) == (10, 1, "USD")
    assert r.income[0].amount == 2 and r.holdings[0].quantity == 1200
    assert [q.topic for q in r.questions] == ["interest", "other income"]          # without the rows of the Interest table


def test_ibkr_dividend_mismatch_is_a_question():
    r = ibkr.activity(ACTIVITY.replace("Dividends 10.00 8.00", "Dividends 12.00 12.00"), 2026, "a")
    assert "dividend total" in [q.topic for q in r.questions]


def test_ibkr_codes_say_if_a_trade_opens_or_closes_a_position():
    assert [t.role for t in ibkr.trades(TRADES, 2026, "t").trades] == ["close", "close", "open"]
    for codes, role in (("C;O;P", "both"), ("AFx;C;P", "close"), ("IA;O", "open"), ("Ep;C", "close"), ("Ep", "close"), ("0.00", ""), ("CP", "")):
        assert ibkr._role(f"X000 TST 2026-03-02 IBIS SELL -1 10.0000 10.00 -3.00 0.00 LMT {codes}") == role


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


MINTOS = samples.text("mintos/01-with-income")


@pytest.mark.parametrize("change", [("\nTotal 10.00", "\nTotal 210.00"), ("Loans EUR -3.00 -3.00", "Loans EUR -3.00 abc"),
                                    ("Bonus EUR 7.00 7.00\n", ""), ("Reporting year: 2026", "Reporting year: 2025")])
def test_mintos_that_cannot_be_read_is_refused(change):
    with pytest.raises(UnreadableStatement):
        p2p.mintos(MINTOS.replace(*change), 2026, "m.pdf")


def rows(*lines):
    return ACTIVITY + ibkr.CASH + "\n".join("\t".join(x) for x in lines)


SHARE = "TST(DE000TEST001) Cash Dividend USD 1.00 per Share"
PAID = ("Dividends", "USD", "2026-06-01", SHARE + " (Ordinary Dividend)", "10.00")


@pytest.mark.parametrize("isin, kind, taxed, named", [
    ("US0000TEST01", "COMMON", "US", ""), ("US0000TEST01", "ADR", "US", "?"), ("US0000TEST01", "COMMON", "TW", "TW"), ("US0000TEST01", "ADR", "TW", "TW"), ("US0000TEST01", "ADR", "", "?"),
    ("IE000TEST001", "COMMON", "GB", "")])            # only an American ISIN is known to be wrong then
def test_a_receipt_is_known_by_its_type_or_by_the_country_that_taxed_it(isin, kind, taxed, named):
    share = f"TST({isin}) Cash Dividend USD 1.00 per Share"
    paid = [("Dividends", "USD", "2026-06-01", share + " (Ordinary Dividend)", "10.00")] + [("Withholding Tax", "USD", "2026-06-01", f"{share} - {taxed} Tax", "-1.00")] * bool(taxed)
    r = ibkr.activity(rows(*paid).replace("DE000TEST001 TST IBIS 1 COMMON", f"{isin} TST NYSE 1 {kind}"), 2026, "a")
    assert [(d.isin, d.named) for d in r.dividends] == [(isin, named)] and {h.named for h in r.holdings} == {"?" * (kind == "ADR")}


def test_a_corrected_accrual_is_not_a_payment():
    wrong = "TST 2026-05-01 2026-05-02 2026-06-01 10 1.10 0.00 1.00 10.00 8.90 Po\nTST 2026-05-01 2026-05-02 2026-06-01 10 -1.10 0.00 1.00 -10.00 -8.90 Re\n"
    r = ibkr.activity(ACTIVITY.replace("TST 2026-05-01", wrong + "TST 2026-05-01", 1), 2026, "a")
    assert [(d.gross, d.tax) for d in r.dividends] == [(10, 1)] and "dividend total" not in [q.topic for q in r.questions]


def test_dividends_come_from_the_cash_rows_when_they_add_up():
    r = ibkr.activity(rows(PAID, ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.20"),
                           ("Withholding Tax", "USD", "2026-06-20", SHARE + " - US Tax", "0.20")), 2026, "a")
    assert [(d.symbol, d.payer, d.gross, d.tax, d.liquidating) for d in r.dividends] == [("TST", "TEST COMPANY", 10, 1, False)]
    r = ibkr.activity(rows(PAID[:4] + ("11.00",)), 2026, "a")               # not the cash report's total: the accruals are used
    assert [(d.gross, d.tax) for d in r.dividends] == [(10, 1)]


def interest(net, *lines):
    text = rows(*(("Interest", "USD", day, what, amount) for day, what, amount in lines)) if lines else ACTIVITY
    r = ibkr.activity(text.replace("Received 2.00 1.50 0.50", f"Received {net} {net} 0.00"), 2026, "a")
    return [i.amount for i in r.income], [q.topic for q in r.questions if q.topic.startswith("interest")], " ".join(q.text for q in r.questions if q.topic.startswith("interest"))


def test_cash_in_a_currency_that_the_cash_report_leaves_out():
    """Nothing shows if the rows are complete, so none of them is in the draft, and it says so."""
    lines = ("Interest", "USD", "2026-02-04", "USD Credit Interest for Jan-2026", "2.00"), ("Interest", "CHF", "2026-02-04", "CHF Credit Interest for Jan-2026", "30.00"), ("Dividends", "GBP", "2026-03-04", "TST(GB0000TEST08) Cash Dividend GBP 1.00 per Share (Ordinary Dividend)", "4.00")
    r = ibkr.activity(rows(*lines), 2026, "a")
    francs, pounds = [q for q in r.questions if "no section for" in q.text]
    assert francs.text.startswith("The statement shows dividends, tax or interest in CHF, but its cash report has no section for CHF.") and francs.more == "In the statement: 2026-02-04, CHF Credit Interest for Jan-2026, 30.00 CHF."
    assert "in GBP" in pounds.text and "(Ordinary Dividend), 4.00 GBP." in pounds.more and [(i.amount, i.currency) for i in r.income] == [(2, "USD")]


def test_interest_paid_is_not_taken_off_the_interest_received():
    credit, debit = ("2026-02-04", "USD Credit Interest for Jan-2026", "100.00"), ("2026-02-04", "USD Debit Interest for Jan-2026", "-40.00")
    income, topics, text = interest("60.00", credit, debit)
    assert income == [100] and topics == ["interest paid"] and "40.00 USD" in text
    assert interest("-20.00", credit, debit[:2] + ("-120.00",))[:2] == ([100], ["interest paid"])           # more paid than received
    assert interest("0.00", credit, debit[:2] + ("-100.00",))[:2] == ([100], ["interest paid"])
    assert interest("-40.00", debit)[:2] == ([], ["interest paid"])
    assert interest("100.00", credit)[:2] == ([100], [])
    # A correction has the same description. A refund of interest paid isn't income.
    assert interest("70.00", credit, ("2026-03-04", credit[1], "-30.00"))[:2] == ([70], ["interest correction"])
    assert interest("65.00", credit, debit, ("2026-03-04", debit[1], "5.00"))[:2] == ([100], ["interest paid"])
    income, topics, text = interest("0.00", credit, ("2026-03-04", credit[1], "-100.00"))
    assert income == [] and topics == ["interest correction"] and "Jan-2026, 100.00 USD" in text and "then add that one" in text
    income, topics, text = interest("30.00", credit, ("2026-03-04", credit[1], "-120.00"), ("2026-03-04", "USD Credit Interest for Feb-2026", "50.00"))
    assert income == [50] and topics == ["interest paid", "interest correction"] and "20.00 USD of interest you paid" in text and "Jan-2026, 100.00 USD." in text
    assert interest("104.00", credit, ("2026-03-04", "USD borrow fees for Feb-2026", "4.00"))[:2] == ([100], ["interest paid"])
    income, topics, text = interest("5.00", debit[:2] + ("5.00",))
    assert income == [] and topics == ["interest paid"] and "5.00 USD is a refund" in text and "-5" not in text
    assert interest("97.00", credit, ("2026-03-04", "USD Borrow Fees for Feb-2026", "-7.00"), ("2026-03-04", "USD IBKR Managed Securities (SYEP) Interest for Feb-2026", "4.00"))[0] == [104]
    assert interest("99.00", credit, ("2026-03-04", "USD Credit Interest for Feb-2026", "-1.00"))[0] == [100]     # a negative rate


def test_interest_in_two_currencies():
    text = rows(*(("Interest", cur, "2026-02-04", f"{cur} {side} Interest for Jan-2026", amount) for cur, side, amount in
                  (("USD", "Credit", "100.00"), ("USD", "Debit", "-40.00"), ("PLN", "Credit", "7.00"))))
    text = text.replace("Withholding Tax -1.00 -0.60 -0.40\n", "").replace("Received 2.00 1.50 0.50", "Received 60.00 60.00 0.00").replace("Open Positions", "PLN\nBroker Interest Paid and Received 7.00 7.00 0.00\nOpen Positions", 1)
    assert [(i.currency, i.amount) for i in ibkr.activity(text, 2026, "a").income] == [("USD", 100), ("PLN", 7)]
    assert [i.country for i in ibkr.activity("Interactive Brokers Ireland Limited\n" + text, 2026, "a").income] == ["IE", "IE"]        # both count towards Ireland's limit
    r = ibkr.activity(text.replace("Dividends 10.00 8.00", "Dividends 11.00 11.00") + "\n" + "\t".join(PAID[:4] + ("11.00",)), 2026, "a")
    assert [i.amount for i in r.income] == [100, 7] and [d.gross for d in r.dividends] == [11]          # from the rows, not from the accruals


def test_shares_that_the_statement_leaves_out_were_not_owned():
    owned = lambda line: ibkr.activity(ACTIVITY.replace("Forex Balances", f"{line}\nForex Balances", 1), 2026, "a").lists_owned
    assert owned("") == ["Interactive Brokers"] and owned("TST TEST 1,200 1 10.0") == []        # a row that could not be read


def test_a_dividend_without_an_isin_is_asked_about():
    text = ACTIVITY.replace("TST TEST COMPANY 12345 DE000TEST001 TST IBIS 1 COMMON\n", "")
    asked = lambda *found: "isin" in [q.topic for q in ibkr.activity(text + ibkr.CASH + "\n".join("\t".join(x) for x in found), 2026, "a").questions]
    other = ("Interest", "USD", "2026-02-04", "USD Credit Interest for Jan-2026", "2.00")
    assert asked(other, ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.00")) and asked(("Dividends", "EUR", *PAID[2:])) and not asked(other)


def test_interest_that_cannot_be_split_is_not_declared_without_a_warning():
    credit = ("2026-02-04", "USD Credit Interest for Jan-2026", "100.00")
    for net, lines, income in (("60.00", (), [60]), ("60.00", (credit,), [60]), ("-60.00", (), []), ("-60.00", (credit,), [])):
        found, topics, text = interest(net, *lines)
        assert found == income and topics == ["interest"] and f"{net} USD" in text and "too low" in text
    assert interest("0.00")[:2] == ([], [])
    r = ibkr.activity(ACTIVITY.replace("Received 2.00 1.50 0.50", "Received 0.00 0.00 0.00") + "2026-02-04 USD Credit Interest for Jan-2026 100.00\n", 2026, "a")
    assert "interest" in [q.topic for q in r.questions]
    r = ibkr.activity(ACTIVITY.replace("Received 2.00 1.50 0.50", "Received 0.00 0.00 0.00") + "2026-02-04 USD Borrow Fees for Jan-2026 -5.00\n", 2026, "a")
    assert "interest" in [q.topic for q in r.questions]


def test_a_payment_taken_back_and_paid_again_counts_once():
    again = [("Dividends", "USD", "2026-07-01", PAID[3], a) for a in ("-10.00", "10.00")]
    r = ibkr.activity(rows(PAID, *again, ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.00")), 2026, "a")
    assert [(d.paid.isoformat(), d.gross, d.tax) for d in r.dividends] == [("2026-06-01", 10, 1)]


def test_bonus_dividend_without_an_accrual():
    text = rows(PAID, ("Dividends", "USD", "2026-08-10", "OLD(US0000TEST01) Cash Dividend USD 3.00 per Share (Bonus Dividend)", "30.00"),
                ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.00"),
                ("Withholding Tax", "USD", "2026-08-10", "OLD(US0000TEST01) Cash Dividend USD 3.00 per Share - US Tax", "-3.00"),
                ("Withholding Tax", "USD", "2026-08-10", "OLD(US0000TEST01) Cash Dividend USD 3.00 per Share - US Tax", "3.00"))
    r = ibkr.activity(text.replace("Dividends 10.00 8.00", "Dividends 40.00 40.00"), 2026, "a")
    assert [(d.symbol, d.gross, d.tax, d.liquidating) for d in r.dividends] == [("TST", 10, 1, False), ("OLD", 30, 0, True)]
    assert "liquidating payment" in [q.topic for q in r.questions]


def test_a_name_printed_around_its_line():
    text = ACTIVITY.replace("TST TEST COMPANY 12345", "A VERY LONG COMPANY-\nTST 12345").replace("1 COMMON\n", "1 COMMON\nCL A\n")
    assert ibkr.activity(text, 2026, "a").holdings[0].name == "A VERY LONG COMPANY- CL A"


def test_interest_rows_next_to_the_notes():
    def words(top, *found):
        return [dict(text=t, x0=x, x1=x + 5 * len(t), top=top) for x, t in found]
    page = (words(42, (414, "Interest")) + words(57, (412, "Date"), (482, "Description"), (730, "Amount")) + words(68, (412, "USD"))
            + words(79, (38, "Notes"), (412, "2026-02-04"), (482, "USD"), (500, "Debit"), (530, "Interest"), (730, "-40.00")) + words(95, (418, "Total"), (730, "-40.00")))
    assert ibkr.cash_rows([page]) == ["Interest\tUSD\t2026-02-04\tUSD Debit Interest\t-40.00"]


def test_cash_rows_of_two_tables_side_by_side():
    def words(top, *found):
        return [dict(text=t, x0=x, x1=x + 5 * len(t), top=top) for x, t in found]
    head = [(38, "Date"), (90, "Description"), (330, "Amount"), (412, "Date"), (482, "Description"), (730, "Amount")]
    page = (words(42, (40, "Withholding"), (100, "Tax"), (414, "Dividends")) + words(57, *head) + words(68, (38, "USD"), (412, "USD"))
            + words(79, (38, "2026-06-01"), (90, "AAA(X)"), (120, "Tax"), (335, "-1.00"), (482, "AAA(X)"), (520, "Cash"))
            + words(83, (412, "2026-06-01"), (735, "10.00")) + words(87, (482, "(Ordinary"), (530, "Dividend)")) + words(95, (44, "Total"), (335, "-1.00")))
    assert ibkr.cash_rows([page]) == ["Withholding Tax\tUSD\t2026-06-01\tAAA(X) Tax\t-1.00", "Dividends\tUSD\t2026-06-01\tAAA(X) Cash (Ordinary Dividend)\t10.00"]


def test_a_space_between_thousands_is_read_in_full_or_refused():
    cash = "Period 1 Jan 2026 - 31 Dec 2026\nValue, EUR\nTotal Earned Interest 1 234.00\nClosing Balance 12 000.50\nIE000TEST012\n"
    r = p2p.revolut_flexible_cash(cash, 2026, "f")
    assert r.income[0].amount == 1234 and "12,000.50 EUR" in r.questions[0].text
    long = IUVO.replace("Interest income 100.00", "Interest income 1 100.00").replace("Total 111.00", "Total 1 111.00")
    assert sum(i.amount for i in p2p.iuvo(long, 2026, "i").income) == 1106
    for shown in ("1\u00a0234.00", "1\t234.00", "1,234.00", "1 234.00EUR", "1 234.00€"):
        assert p2p.revolut_flexible_cash(cash.replace("1 234.00", shown), 2026, "f").income[0].amount == 1234
    for shown in ("1 234.00*", "1 234. 00", "1.234 567.00", "1,234.0 0", "1,234.5 2,414.4", "1,234.500 2,414.450", "1 234.50.", "1 234 56.00", "1\n234.00", "1 \n 234.00", "1\r\n234.00", "1\n\n234.00", "1.234,00", "1 234.00-"):
        with pytest.raises(UnreadableStatement):
            p2p.revolut_flexible_cash(cash.replace("1 234.00", shown), 2026, "f")
    for text, read in ((cash.replace("Value, EUR", ""), p2p.revolut_flexible_cash), (cash.replace("1 234", "1 23"), p2p.revolut_flexible_cash), (IUVO.replace("income 100.00", "income 1 00.00"), p2p.iuvo),
                       (IUVO.replace("Interest income 100.00", "Interest income ?"), p2p.iuvo)):
        with pytest.raises(UnreadableStatement):
            read(text, 2026, "f")


@pytest.mark.parametrize("shown", ["1,234.5000 2,414.4500", "1 234.5000 2 414.4500", "1,234.50 2,414.45", "1 234.50 2 414.45 3 000.00", "1,234.5000\t2,414.4500",
                                   "1,234.5000 EUR 2,414.4500 BGN", "1,234.50€ 2,414.45", "1,234.5000\n2 pages", "1,234.50 \n2 pages",
                                   "1,234.50 -2,414.45", "1,234.50 31 Dec 2026", "1,234.50 2", "1,234.50 .", "1,234.50000000 2,414.45000000"])
def test_the_total_in_two_currencies_side_by_side(shown):
    """The first column is in the currency of the statement."""
    text = f"Period 1 Jan 2026 - 31 Dec 2026\nValue, EUR\nTotal Earned Interest {shown}\nClosing Balance {shown}\nIE000TEST012\n"
    r = p2p.revolut_flexible_cash(text, 2026, "f")
    assert r.income[0].amount == D("1234.50") and number(r.questions[0].text.split("worth ")[1].split(" EUR")[0]) == D("1234.50")


@pytest.mark.parametrize("unclear", ["12.5 24.4", "1,234.567 2,414.450", "1,234.50*", "1\n234.00"])
def test_a_line_that_cannot_be_read_is_never_replaced_by_another(unclear):
    good = "Period 1 Jan 2026 - 31 Dec 2026\nValue, EUR\nAbout Total Earned Interest and Closing Balance\nTotal Earned Interest 5.00\nClosing Balance 5.00\n"
    assert p2p.revolut_flexible_cash(good, 2026, "f").income[0].amount == 5
    for label in ("Total Earned Interest", "Closing Balance"):
        for text in (good.replace(f"{label} 5.00", f"{label} {unclear}\n{label} 5.00"), good + f"{label} {unclear}\n", good.replace(f"{label} 5.00", f"{label} {unclear}")):
            with pytest.raises(UnreadableStatement):
                p2p.revolut_flexible_cash(text, 2026, "f")
    for label in ("Late fees", "Total"):
        with pytest.raises(UnreadableStatement):
            p2p.iuvo(IUVO.replace(f"\n{label} ", f"\n{label} {unclear} EUR\n{label} ", 1), 2026, "i")


@pytest.mark.parametrize("gap", ["\r", "\f", "\v"])
def test_a_new_line_or_page_inside_an_amount(gap):
    text = f"Period 1 Jan 2026 - 31 Dec 2026\nValue, EUR\nTotal Earned Interest 1{gap}234.00\nClosing Balance 5.00\n"
    assert p2p.revolut_flexible_cash(text.replace(gap, " "), 2026, "f").income[0].amount == 1234
    with pytest.raises(UnreadableStatement):
        p2p.revolut_flexible_cash(text, 2026, "f")


def cash(earned="5.00", left="7.00"):
    r = p2p.revolut_flexible_cash(f"Period 1 Jan 2026 - 31 Dec 2026\nValue, EUR\nTotal Earned Interest {earned}\nClosing Balance {left}\n", 2026, "f")
    return r.income[0].amount, r.questions[0].text if r.questions else ""


@pytest.mark.parametrize("before", ["€", "€ ", " ", "  €"])
def test_a_sign_or_spaces_before_the_figures_of_flexible_cash(before):
    assert cash(before + "5.00", before + "7.00") == cash() and cash()[1].startswith("You held fund units worth 7.00 EUR on 31 December.")


def test_other_closing_balances_of_flexible_cash():
    assert cash(left="0.00")[1] == "" and cash(left="7.00\nClosing Balance 7.00") == cash()
    assert cash(left="0.00\nClosing Balance 7.00")[1].startswith("You held fund units worth 0.00 or 7.00 EUR on 31 December.")
    assert cash(left="n/a")[1].startswith("The statement shows no closing balance that the app can read.")


def test_iuvo_line_in_another_currency():
    for line in ("Late fees 1.00", "Total 111.00", "Secondary market losses -0.50"):
        with pytest.raises(UnreadableStatement, match="not in a form the app can read"):
            p2p.iuvo(IUVO.replace(f"{line} EUR", f"{line} USD"), 2026, "i")


def test_iuvo_expense_without_a_name():
    fee = IUVO.replace("Total -0.60", "Early withdraw fees iuvoSAVE -2.00 EUR\nTotal -2.60")
    assert p2p.iuvo(fee, 2026, "i") == p2p.iuvo(IUVO, 2026, "i")
    with pytest.raises(UnreadableStatement, match="do not add up"):          # it could be tax
        p2p.iuvo(fee.replace("Early withdraw fees iuvoSAVE", "Tax withheld"), 2026, "i")


GO_AND_GROW = samples.text("bondora/01-go-and-grow")
FLEXIBLE = "Period 1 Jan 2026 - 31 Dec 2026\nValue, EUR\nTotal Earned Interest 5.00\nClosing Balance 0.00\n"
LOANS = [(p2p.iuvo, IUVO), (p2p.robocash, samples.text("robocash/01-tax-report")), (p2p.robocash, samples.text("robocash/02-older-tax-report")), (p2p.robocash, samples.text("robocash/03-income-statement")),
         (p2p.bondora, GO_AND_GROW), (p2p.mintos, MINTOS), (p2p.revolut_flexible_cash, FLEXIBLE)]


@pytest.mark.parametrize("read, text", LOANS)
def test_two_statements_in_one_file(read, text):
    """They can belong to two accounts, so the second one is never left out."""
    assert read(text, 2026, "x").income
    with pytest.raises(UnreadableStatement, match="x has more than one statement in it"):
        read(text + "\n" + text, 2026, "x")


@pytest.mark.parametrize("read, text", [
    (p2p.iuvo, IUVO.replace("Interest income 100.00", "Interest income -100.00").replace("Total 111.00", "Total -89.00")), (p2p.iuvo, IUVO.replace("Late fees 1.00", "Late fees -1.00").replace("Total 111.00", "Total 109.00")),
    (p2p.robocash, LOANS[1][1].replace("interest €10.00", "interest €-10.00").replace("€11.00", "€-9.00")), (p2p.robocash, LOANS[1][1].replace("bonuses €1.00", "bonuses €-1.00").replace("€11.00", "€9.00")),
    (p2p.robocash, LOANS[3][1].replace("bonuses €1.00", "bonuses €-1.00").replace("€11.00", "€9.00").replace("€8.50", "€6.50")),
    (p2p.bondora, GO_AND_GROW.replace("5.00€ 7.00€", "5.00€ -7.00€")), (p2p.bondora, GO_AND_GROW.replace("5.00€ 7.00€", "-5.00€ 7.00€")), (p2p.bondora, GO_AND_GROW.replace("account* 3.00€", "account* -3.00€")),
    (p2p.mintos, MINTOS.replace("Bonus EUR 7.00 7.00", "Bonus EUR -7.00 -7.00")), (p2p.mintos, MINTOS.replace("Notes EUR 100.00 5% 5.00 95.00 95.00", "Notes EUR -100.00 - - -100.00 -100.00").replace("Total 10.00", "Total -90.00")),
    (p2p.revolut_flexible_cash, FLEXIBLE.replace("5.00", "-5.00"))])
def test_a_negative_income_is_refused(read, text):
    assert text not in [x for _, x in LOANS]
    with pytest.raises(UnreadableStatement, match="an income is negative"):
        read(text, 2026, "x")


def test_a_bondora_report_with_more_than_go_and_grow():
    read = lambda text: p2p.bondora(text, 2026, "b")
    row, zero, more = "Go & Grow 100.00€ 50.00€ 1.00€ 5.00€ 7.00€ 4.00€\n", "Other Portfolio 0€ 0€ 0€ 0€ 0€ 0€\n", "Other Portfolio 0€ 0€ 0€ 2.00€ 0€ 2.00€\n"
    total = row.replace("Go & Grow", "Total")
    assert row in GO_AND_GROW and read(GO_AND_GROW.replace(row, zero + row + total) + "Grand Total 3.00€\n") == read(GO_AND_GROW)
    for text in (GO_AND_GROW.replace(row, more + row), GO_AND_GROW.replace(row, row + more)):
        with pytest.raises(UnreadableStatement, match="b also shows Other Portfolio, and the app reads only Go & Grow"):
            read(text)
    with pytest.raises(UnreadableStatement, match="isn't only the bonus"):
        read(GO_AND_GROW + "Referrals 2.00€\nGrand Total 5.00€\n")


def test_iuvo_with_the_amounts_in_two_currencies():
    both = re.sub(r"(-?[\d.]+) EUR$", r"\1 EUR 9.99 BGN", IUVO, flags=re.M)
    assert both != IUVO and p2p.iuvo(both, 2026, "i").income == p2p.iuvo(IUVO, 2026, "i").income
    with pytest.raises(UnreadableStatement):       # the first column has no currency, so it could be the other one
        p2p.iuvo(re.sub(r"(-?[\d.]+) EUR$", r"9.99 \1 EUR", IUVO, flags=re.M), 2026, "i")


@pytest.mark.parametrize("kind, sample, line, says", [
    ("ibkr-trades", "01-order-and-executions", "Stocks\nEUR\n", "TST on 2026-03-02"),
    ("ibkr-activity", "05-delisted", "Stocks\nEUR\n", "TST")])
def test_a_statement_that_lost_the_line_with_its_currency(monkeypatch, kind, sample, line, says):
    """The reader has no currency for what follows. That is said at once, with the file, and not later as a missing exchange rate."""
    text = samples.text(f"{kind}/{sample}")
    assert line in text and cli.read({"type": kind}, None, 2026, "a.pdf", lambda *_: text)
    with pytest.raises(UnreadableStatement, match=re.escape(f"a.pdf: the app can't find the currency of {says}") + "$"):
        cli.read({"type": kind}, None, 2026, "a.pdf", lambda *_: text.replace(line, "Stocks\n", 1))
    for lost, its in ((dict(income=[Income("Loans", "603", D(1), "", "a.pdf")]), "Loans"), (dict(dividends=[Dividend("TST", "", "Test", date(2026, 5, 6), D(1), D(0), None, "a.pdf")]), "TST on 2026-05-06")):
        monkeypatch.setitem(cli.READERS, kind, lambda *_, lost=lost: Records(**lost))
        with pytest.raises(UnreadableStatement, match=f"the currency of {its}$"):
            cli.read({"type": kind}, None, 2026, "a.pdf", lambda *_: text)


@pytest.mark.parametrize("content", [b"plain text", b"", b"{\\rtf1 text}", b"\xd0\xcf\x11\xe0old", b"%PDF-1.4\nbroken"])
def test_a_file_of_another_kind_is_refused_with_a_message(tmp_path, content):
    (tmp_path / "a.doc").write_bytes(content)
    with pytest.raises(UnreadableStatement, match="a.doc"):
        text_of(tmp_path / "a.doc")


def test_flexible_cash_account_opened_during_the_year():
    text = "Period 5 Apr 2026 - 31 Dec 2026\nValue, EUR\nTotal Earned Interest 100.00\nClosing Balance 0.00\nIE000TEST012\n"
    assert [q.topic for q in p2p.revolut_flexible_cash(text, 2026, "f").questions] == ["account start"]
    with pytest.raises(UnreadableStatement):
        p2p.revolut_flexible_cash(text.replace("5 Apr 2026", "5 Apr 2025"), 2026, "f")


ROBOCASH = samples.text("robocash/03-income-statement")


def test_robocash_income_statement():
    r = p2p.robocash(ROBOCASH, 2026, "r")
    assert [(i.code, i.amount) for i in r.income] == [("603", 10), ("606", 1)] and [q.topic for q in r.questions] == ["write-offs"]
    added = ROBOCASH.replace("€11.00", "€21.00").replace("€8.50", "€18.50")
    assert [i.amount for i in p2p.robocash(added, 2026, "r").income] == [20, 1]
    for wrong in (("€11.00", "€12.00"), ("€8.50", "€8.00"), ("Lender One €6.00\n", "Total €3.00\n")):
        with pytest.raises(UnreadableStatement):
            p2p.robocash(ROBOCASH.replace(*wrong), 2026, "r")


def test_a_trade_report_starts_and_ends_on_a_business_day():
    from datetime import date
    for year, period, fine in ((2026, "January 2, 2026 - December 31, 2026", True), (2023, "January 3, 2023 - December 29, 2023", True), (2023, "January 2, 2023 - December 29, 2023", True),
                               (2026, "January 5, 2026 - December 31, 2026", False), (2026, "January 2, 2026 - December 30, 2026", False), (2023, "January 3, 2023 - December 28, 2023", False)):
        text = TRADES.replace("January 1, 2026 - December 31, 2026", period)
        if fine:
            assert ibkr.trades(text, year, "t").trades[0].traded >= date(2026, 1, 1)
        else:
            with pytest.raises(UnreadableStatement):
                ibkr.trades(text, year, "t")


def test_an_empty_bondora_report_is_zero():
    text = "Report 01/01/2026 - 12/31/2026\nGo & Grow Interest accrued Fees\n0€ 0€\nBonus income received on Bondora account* 0€\n"
    r = p2p.bondora(text, 2026, "b")
    assert (r.income, r.questions) == ([], [])
    assert not p2p.bondora(text.replace("Interest accrued Fees", "\nIInntteerreesstt FFeeeess\nAAccccrruueedd"), 2026, "b").questions
    asked, = p2p.bondora(text.replace("Interest accrued", "Interest") + "* This is not accrued interest.\n", 2026, "b").questions       # it can hide interest that was added
    assert "lacks the column “Interest accrued”" in asked.text
    with pytest.raises(UnreadableStatement):
        p2p.bondora(text.replace("0€ 0€", "0€ 0.40€"), 2026, "b")
    assert [q.text[:36] for q in p2p.bondora(text.replace("01/01/2026", "07/15/2026"), 2026, "b").questions] == ["The statement starts on 15 Jul 2026."]


TWO, NONE = "b: it shows more than one period", "b: the period that it covers could not be read"


@pytest.mark.parametrize("period, why", [("01/01/2025 - 12/31/2025", "b is not for 2026"), ("01/01/2027 - 12/31/2027", "b is not for 2026"), ("01/01/2025 - 12/31/2026", "b covers more than 2026"),
                                         ("07/01/2026 - 06/30/2027", "b covers more than 2026"), ("01/01/2026 - 11/30/2026\nPaid out on 12/31/2026", "b does not cover the whole of 2026"),
                                         ("01/01/2026 - 12/31/2026\n07/01/2026 - 12/31/2026", TWO), ("01/01/2026 - 12/31/2026\nCampaign 03/01/2026 - 03/31/2026", TWO),
                                         ("12/31/2026", NONE), ("13/01/2026 - 12/31/2026", NONE), ("02/31/2026 - 12/31/2026", NONE)])
def test_a_bondora_report_for_another_period_is_refused(period, why):
    """Two years in one report, or two reports in one file, would count too much."""
    with pytest.raises(UnreadableStatement, match=f"^{why}"):
        p2p.bondora(f"Report {period}\nGo & Grow 100.00€ 50.00€ 1.00€ 5.00€ 7.00€ 4.00€\nBonus income received on Bondora account* 3.00€\n", 2026, "b")


@pytest.mark.parametrize("period", ["01/01/2026 –\n12/31/2026", "01/01/2026-12/31/2026", "01/01/2026 - 12/31/2026\nPage 2\n01/01/2026 - 12/31/2026"])
def test_the_period_of_a_bondora_report_can_be_printed_in_other_ways(period):
    r = p2p.bondora(f"Report {period}\nGo & Grow 100.00€ 50.00€ 1.00€ 5.00€ 7.00€ 4.00€\nBonus income received on Bondora account* 3.00€\n", 2026, "b")
    assert [(i.code, i.amount) for i in r.income] == [("accrued", 7), ("paid_out", 5), ("606", 3)] and not r.questions


OTHER = "OTH(US0000TEST01) Cash Dividend USD 1.00 per Share"


def test_a_cancelled_and_rebooked_dividend_keeps_the_others():
    text = rows(("Dividends", "USD", "2026-05-20", "OTH(0000TEST0) Cash Dividend USD 1.00 per Share (Ordinary Dividend)", "4.00"),
                ("Dividends", "USD", "2026-05-21", "Cancel " + OTHER + " (Ordinary Dividend)", "-4.00"),
                ("Dividends", "USD", "2026-05-21", OTHER + " (Ordinary Dividend)", "4.00"), PAID, ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.00"))
    r = ibkr.activity(text.replace("Dividends 10.00 8.00 2.00", "Dividends 14.00 14.00 0.00"), 2026, "a")
    assert sorted((d.isin, d.gross) for d in r.dividends) == [("DE000TEST001", 10), ("US0000TEST01", 4)]
    assert not {"dividend total", "dividend row"} & {q.topic for q in r.questions}


def test_one_unreadable_dividend_row_is_asked_about():
    text = rows(("Dividends", "USD", "2026-05-20", "Something new", "4.00"), PAID, ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.00"))
    r = ibkr.activity(text.replace("Dividends 10.00 8.00 2.00", "Dividends 14.00 14.00 0.00"), 2026, "a")
    assert [d.gross for d in r.dividends] == [10] and "Something new, 4.00 USD" in next(q.text for q in r.questions if q.topic == "dividend row")
    r = ibkr.activity(rows((*PAID[:3], "NEW(0000TEST0) Cash Dividend USD 1.00 per Share", "10.00"), ("Withholding Tax", "USD", "2026-06-01", "NEW(0000TEST0) Cash Dividend USD 1.00 per Share - US Tax", "-1.00")), 2026, "a")
    assert (r.dividends[0].isin, r.dividends[0].tax) == ("", 1) and "isin" in [q.topic for q in r.questions]


def splitted(*lines):
    return ACTIVITY.replace("Corporate Actions | Glossary\n", "Corporate Actions | Glossary\nStocks\nUSD\n" + "\n".join(
        f"2026-08-20 2026-08-19, 20:25:00 {x} 0.00 0.00 0.00" for x in lines) + "\n")


def test_reverse_split_is_one_question():
    out, into = "OLD(US0000TEST01) Split 1 for 10 (OLD.OLD, OLD CORP, US0000TEST01) {}", "OLD(US0000TEST01) Split 1 for 10 (OLD, OLD CORP, US0000TEST19) {}"
    r = ibkr.activity(splitted(out.format("-100"), into.format("10"), out.format("100"), out.format("-100")), 2026, "a")
    s, = r.splits
    assert (s.before, s.new_for, s.old_for, s.new) == (100, 1, 10, ("US0000TEST19", "OLD")) and [q.topic for q in r.questions if q.topic in ("split", "corporate action")] == ["split"]
    r = ibkr.activity(splitted(out.format("-105"), into.format("10")), 2026, "a")
    assert "fraction" in next(q.text for q in r.questions if q.topic == "split")
    r = ibkr.activity(splitted(out.format("-100"), into.format("9")), 2026, "a")         # does not follow the ratio
    assert not r.splits and [q.topic for q in r.questions].count("corporate action") == 2
    r = ibkr.activity(splitted("NEW(US0000TEST01) Split 4 for 1 (NEW, NEW CORP, US0000TEST01) 30"), 2026, "a")
    assert (r.splits[0].before, r.splits[0].new_for) == (10, 4)


def wrapped(first, middle, figures, last):
    return f"{first}\n2026-08-20 2026-08-19, 20:25:00 {middle}{figures} 0.00 0.00 0.00\n{last}\n"


def test_a_split_printed_on_three_lines():
    old, new = ("OLD(US0000TEST01) Split 1 for 10 (OLD.OLD, OLD CORP,", "OLD(US0000TEST01) Split 1 for 10 (OLD, OLD CORP,")
    rows = [wrapped(old, "", "-50", "US0000TEST01)"), wrapped(old, "", "-50", "US0000TEST01)"), wrapped(new, "", "5", "US0000TEST19)"), wrapped(new, "", "5", "US0000TEST19)")]
    text = lambda *x: ACTIVITY.replace("Corporate Actions | Glossary\n", "Corporate Actions | Glossary\nReport Date Date/Time Description Quantity\nStocks\nUSD\n" + "".join(x) + "Total 0.00 0.00 0.00\n")
    topics = lambda r: [q.topic for q in r.questions if q.topic in ("split", "corporate action")]
    r = ibkr.activity(text(*rows), 2026, "a")
    s, = r.splits
    assert (s.before, s.after, s.new, topics(r)) == (100, 10, ("US0000TEST19", "OLD"), ["split"])
    r = ibkr.activity(text(wrapped("OLD(US0000TEST01) Split 1 for 10", "(OLD.OLD, OLD ", "-100", "CORP, US0000TEST01)"), *rows[2:]), 2026, "a")
    assert len(r.splits) == 1 and topics(r) == ["split"]
    r = ibkr.activity(text(wrapped("OLD(US0000TEST01) Split 1 for 10 (OLD,", "", "-100", "something else")), 2026, "a")       # never guessed
    assert not r.splits
    cut = "EUR\n(US0000TEST01) Delisted (GONE, GONE\n2026-08-20 2026-08-19, 20:25:00 HOLDING -7 0.00 0.00 0.00\nTotal 7\nAG, US0000TEST01)\n"
    r = ibkr.activity(text(cut), 2026, "a")
    assert not r.trades and "(US0000TEST01) Delisted (GONE, GONE HOLDING … -7" in next(q.text for q in r.questions if q.topic == "corporate action")       # a line of another kind is no part of the name


@pytest.mark.parametrize("page", ["Activity Statement - January 1, 2026 - December 31, 2026 Page: 7\n", "Generated: 2027-01-05, 10:00:00 EST Page: 7\nReport Date Date/Time Description Quantity\n"])
def test_a_split_cut_by_a_new_page(page):
    text = lambda *x: ACTIVITY.replace("Corporate Actions | Glossary\n", "Corporate Actions | Glossary\nReport Date Date/Time Description Quantity\nStocks\nUSD\n" + "".join(x) + "Total 0.00 0.00 0.00\n")
    old, new = ("OLD(US0000TEST01) Split 1 for 10 (OLD.OLD, OLD CORP,", "OLD(US0000TEST01) Split 1 for 10 (OLD, OLD CORP,")
    out, into = wrapped(old, "", "-100", "US0000TEST01)"), wrapped(new, "", "10", "US0000TEST19)")
    first, middle, last = out.splitlines(True)
    for cut in (first + page + middle + last, first + middle + page + last):
        r = ibkr.activity(text(cut, into), 2026, "a")
        assert [(s.before, s.after) for s in r.splits] == [(100, 10)] and not [q for q in r.questions if q.topic == "corporate action"]
    r = ibkr.activity(text(first + middle + page, into), 2026, "a")                 # the last part is missing
    asked = [q.text for q in r.questions if q.topic == "corporate action"]
    assert not r.splits and len(asked) == 2 and all("OLD(US0000TEST01)" in x for x in asked)
    lot = "PAR(US0000TEST92) Split 10 for 1\n2026-08-20 2026-08-19, 20:25:00 45 0.00 0.00 0.00\n"                      # one of two rows can't be read
    for start in (lot, "Stocks\n" + lot.split("\n", 1)[1]):
        r = ibkr.activity(text(start, lot, "(PAR, PAIR INC, US0000TEST92)\n"), 2026, "a")
        assert not r.splits and len([q for q in r.questions if q.topic == "corporate action"]) == 2
    other = "PAR(US0000TEST92) Split 10 for 1\n2026-08-20 2026-08-19, 20:25:00 (PAR, PAIR INC, 45 0.00 0.00 0.00\nUS0000TEST92)\n"
    r = ibkr.activity(text("OLD(US0000TEST01) Split 1 for 10\n", middle, page, other, other), 2026, "a")         # the next row keeps its first line
    assert [(s.before, s.after, s.new[1]) for s in r.splits] == [(10, 100, "PAR")]
    assert ["OLD(" in q.text and "PAR" not in q.text for q in r.questions if q.topic == "corporate action"] == [True]


def test_tax_withheld_from_a_sale_is_asked_about():
    r = ibkr.activity(ACTIVITY.replace("Forex Balances", "Transaction Fees\n2026-03-03 LP US Tax Withheld @ 10% on Trade Proceeds -7.00\nForex Balances"), 2026, "a")
    assert any("Trade Proceeds -7.00" in q.text for q in r.questions)


def test_tax_withheld_from_broker_interest():
    tax = lambda what, amount: ("Withholding Tax", "USD", "2026-02-04", what, amount)
    credit = ("Interest", "USD", "2026-02-04", "USD Credit Interest for Jan-2026", "100.00")

    def read(total, *lines, company="Interactive Brokers Ireland Limited"):
        text = rows(PAID, credit, *lines).replace("Withholding Tax -1.00 -0.60 -0.40", f"Withholding Tax {total} {total} 0.00").replace("Received 2.00 1.50 0.50", "Received 100.00 100.00 0.00")
        r = ibkr.activity(company + "\n" + text, 2026, "a")
        i = r.income[0] if r.income else Income("", "", D(0), "", "")
        return (i.amount, i.tax, i.taxed, i.country), [q.text for q in r.questions if q.topic == "foreign tax"], sum(d.tax for d in r.dividends)

    dividend, interest = ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.00"), tax("Withholding @ 20% on Credit Interest for Jan-2026", "-16.00")
    assert read("-17.00", dividend, interest) == ((100, 16, 80, "IE"), [], 1)
    assert read("-13.00", dividend, interest, tax(interest[3], "4.00")) == ((100, 12, 60, "IE"), [], 1)       # part of it given back
    for found in (read("-17.00", dividend, interest, company="Another Broker"), read("-17.00", dividend, tax("Withholding on something else", "-16.00"))):
        assert found[0][:3] == (100, 0, 0) and "16.00 USD" in found[1][0] and "too high" in found[1][0]
    found = read("-19.00", dividend, interest)           # a row is missing
    assert found[0][1] == 0 and found[1]
    assert read("-17.00", dividend, interest, company="Interactive Brokers LLC, moved from Interactive Brokers Ireland Limited")[0] == (100, 0, 0, "")
    assert read("-31.00", dividend, tax("Withholding @ 30% on Credit Interest for Jan-2026", "-30.00"))[0][1] == 0       # not an Irish rate
    assert read("-26.00", dividend, tax(interest[3], "-25.00"))[:2] == ((100, 20, 100, "IE"), read("-26.00", dividend, tax(interest[3], "-25.00"))[1]) and "5.00 USD" in read("-26.00", dividend, tax(interest[3], "-25.00"))[1][0]   # 20% of 100
    assert read("-17.00", dividend, tax(interest[3].upper(), "-16.00"))[0] == (100, 16, 80, "IE")
    assert read("0.01", dividend, tax("Withholding @ 20% on Credit Interest for Jan-2026", "1.01"))[0][:3] == (100, 0, 0)       # only a refund
    found = read("-17.00", dividend, tax("Withholding @ 20% on Credit Interest for Dec-2025", "-16.00"))
    assert found[0][1] == 0 and "16.00 USD" in found[1][0]                                          # interest of that month is not in the statement
    for old in ("5.00", "3.00"):          # tax on interest of last year came back, and 5 were taken from something else: neither hides the other
        both = read(f"{D(old) - 22}", dividend, interest, tax("Withholding @ 20% on Credit Interest for Dec-2025", old), tax("Withholding on something else", "-5.00"))
        assert both[0] == (100, 16, 80, "IE") and [q.split(" of tax ")[0] for q in both[1]] == [f"{old} USD", "5.00 USD"] and "given back" in both[1][0] and "too high" in both[1][1]
    last_year = lambda amount: tax("OLD(US0000TEST09) Cash Dividend USD 1.00 per Share - US Tax", amount)
    assert [q.split(" was ")[0] for q in read("-15.00", dividend, interest, last_year("15.00"), last_year("-13.00"))[1]] == ["2.00 USD of tax withheld earlier"]       # one dividend, worked out again
    found = read("4.00", dividend, tax("Withholding @ 20% on Credit Interest for Dec-2025", "5.00"))
    assert found[0][1] == 0 and "5.00 USD" in found[1][0] and "given back" in found[1][0] and "-5" not in found[1][0]


def test_foreign_tax_without_a_dividend_names_its_rows():
    """The tax on a dividend of last year can be booked in January. 2 + 1.50 were withheld, and the 1 of another share was given back."""
    share = lambda isin, day, amount: ("Withholding Tax", "USD", day, f"OLD({isin}) Cash Dividend USD 1.00 per Share - US Tax", amount)
    text = rows(PAID, ("Withholding Tax", "USD", "2026-06-01", SHARE + " - US Tax", "-1.00"), share("US0000TEST09", "2026-01-05", "-2.00"), ("Withholding Tax", "USD", "2026-02-06", "Something else", "-1.50"), share("US0000TEST08", "2026-01-07", "1.00"))
    asked = [q for q in ibkr.activity(text.replace("Withholding Tax -1.00 -0.60 -0.40", "Withholding Tax -3.50 -3.50 0.00"), 2026, "a").questions if q.topic == "foreign tax"]
    assert [q.text.split(" of tax ")[0] for q in asked] == ["1.00 USD", "3.50 USD"] and not asked[0].more
    assert asked[1].more.startswith("In the statement: 2026-01-05, OLD(US0000TEST09) Cash Dividend USD 1.00 per Share - US Tax, -2.00; 2026-02-06, Something else, -1.50. If it is the tax on a dividend of last year")
    missing = ibkr.activity(text.replace("Withholding Tax -1.00 -0.60 -0.40", "Withholding Tax -9.00 -9.00 0.00"), 2026, "a")               # the rows don't add up, so none is named
    assert all(not q.more for q in missing.questions if q.topic == "foreign tax")


def test_tax_on_interest_that_was_taken_back_is_not_credited():
    line = lambda title, month, amount: (title, "USD", "2026-03-04", {"Interest": "USD "}.get(title, "Withholding @ 20% on ") + f"Credit Interest for {month}-2026", amount)
    text = rows(line("Interest", "Jan", "100.00"), line("Interest", "Jan", "-100.00"), line("Interest", "Feb", "50.00"), line("Withholding Tax", "Jan", "-20.00"))
    text = text.replace("Withholding Tax -1.00 -0.60 -0.40", "Withholding Tax -20.00 -20.00 0.00").replace("Received 2.00 1.50 0.50", "Received 50.00 50.00 0.00")
    r = ibkr.activity("Interactive Brokers Ireland Limited\n" + text, 2026, "a")
    assert (r.income[0].amount, r.income[0].tax, r.income[0].country) == (50, 0, "IE") and any(q.topic == "foreign tax" and "too high" in q.text for q in r.questions)


def test_mintos_tax_at_the_full_latvian_rate():
    claims, notes, _ = p2p.mintos(MINTOS.replace("5% 5.00 95.00 95.00", "25.5% 25.50 74.50 74.50"), 2026, "m.pdf").income
    assert (claims.code, claims.amount, claims.tax, claims.taxed) == ("603", 10, 0, 0)
    assert (notes.code, notes.amount, notes.tax, notes.taxed, notes.country) == ("notes", 100, D("25.50"), 100, "LV")


@pytest.mark.parametrize("row, says", [("Bonds EUR", "100.00 EUR of interest from Bonds"), ("EUR", "100.00 EUR of interest with tax withheld, but not from what")])
def test_mintos_interest_from_something_else_than_notes(row, says):
    r = p2p.mintos(MINTOS.replace("Notes EUR 100.00", f"{row} 100.00"), 2026, "m.pdf")
    assert [(i.code, i.amount) for i in r.income] == [("603", 110), ("606", 7)] and says in r.questions[0].text
    assert not any("tax-free" in q.text for q in p2p.mintos(MINTOS, 2026, "m.pdf").questions)


def test_tax_on_the_part_of_the_interest_that_is_left():
    line = lambda title, month, amount: (title, "EUR", "2026-03-04", {"Interest": "EUR "}.get(title, "Withholding @ 20% on ") + f"Credit Interest for {month}-2026", amount)
    lines = lambda *found: ibkr.CASH + "\n".join("\t".join(x) for x in found)
    paid = [line("Interest", "Jan", "100.00"), line("Interest", "Jan", "-99.00"), line("Interest", "Feb", "1000.00")]
    assert ibkr._interest_tax(lines(*paid, line("Withholding Tax", "Jan", "-20.00")), "EUR", D("-20")) == {"jan-2026": (D("0.20"), 1)}
    assert ibkr._interest_tax(lines(line("Interest", "Jan", "0.04"), line("Withholding Tax", "Jan", "-0.01")), "EUR", D("-0.01")) == {"jan-2026": (D("0.01"), D("0.04"))}      # 0.008 rounded up
    for back in ("5.00", "10.00", "15.00"):         # given back at another rate, so the taxed interest can't be told
        refund = ("Withholding Tax", "EUR", "2026-03-04", "Withholding @ 10% on Credit Interest for Jan-2026", back)
        assert ibkr._interest_tax(lines(paid[0], line("Withholding Tax", "Jan", "-20.00"), refund), "EUR", D(back) - 20) == {}
    again = [line("Withholding Tax", "Jan", x) for x in ("-20.00", "20.01")] + [("Withholding Tax", "EUR", "2026-03-04", "Withholding @ 10% on Credit Interest for Jan-2026", "-10.00")]
    assert ibkr._interest_tax(lines(paid[0], *again), "EUR", D("-9.99"))["jan-2026"][0] == D("9.99")          # all of it given back, and taken again at 10%
