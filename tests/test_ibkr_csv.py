"""The Activity Statement of Interactive Brokers as a CSV, alone and next to other files. Every figure, account and company is invented."""
import csv
import json
import re
from decimal import Decimal as D

import pytest

import samples
from bgtax import cli, recognise
from bgtax.engine import Engine, load_rules
from bgtax.rates import Rates
from bgtax.readers import ibkr_csv
from bgtax.readers.pdf import UnreadableStatement
from test_copies import draft  # noqa: F401
from test_page import session, state, tab  # noqa: F401

CSV = samples.text("ibkr-csv/01-several-accounts")
OF = {"b.csv": ("ibkr-csv", CSV)}
REPORT = """Trade Confirmation Report
January 2, 2026 - December 31, 2026
Trades
Stocks
EUR
U0001 TST 2026-02-10, 10:00:00 2026-02-12 - BUY 10 10.0000 -100.00 -2.00 0.00 LMT O
U0001 TST 2026-02-10, 10:00:00 2026-02-12 GETTEX2 BUY 4 10.0000 -40.00 -1.00 0.00 LMT O
U0001 TST 2026-02-10, 10:00:01 2026-02-12 IBIS2 BUY 6 10.0000 -60.00 -1.00 0.00 LMT O
U0002 TST 2026-06-10, 10:00:00 2026-06-12 - SELL -4.5 19.0000 85.50 -1.00 0.00 LMT C;P
U0002 TST 2026-06-10, 10:00:00 2026-06-12 IBIS2 SELL -4.5 19.0000 85.50 -1.00 0.00 LMT C;P
USD
U0001 ABC B 2026-02-11, 15:30:00 2026-02-12 - BUY 20 2.1000 -42.00 -1.00 0.00 LMT O;P
U0001 ABC B 2026-02-11, 15:30:00 2026-02-12 NYSE BUY 20 2.1000 -42.00 -1.00 0.00 LMT O;P
Financial Instrument Information
Stocks
TST TEST COMPANY 12345 DE000TEST001 TST IBIS 1 COMMON
"""


def topics(result):
    return {q.topic for q in result.questions}


def sales(result):
    return [(s.symbol, s.venue, s.quantity, s.proceeds, s.cost) for s in result.sales]


def test_alone_it_has_everything_but_the_market(draft):  # noqa: F811
    r = draft(OF)
    assert sales(r) == [("TST", "", D("4.5"), D("85.5"), D(45))] and r.sales[0].status == "doubtful"        # 4.5 of 10 for 100
    assert {"market", "market report", "settlement date"} <= topics(r) and not topics(r) & {"transfer", "missing purchase", "holding"}
    assert any("doesn't show the market" in q.text for q in r.questions)
    assert {(h["symbol"], h["quantity"]) for h in r.holdings} == {("TST", D("5.5")), ("ABC B", D(20))}


def test_the_trade_report_adds_the_market(draft):  # noqa: F811
    r = draft(OF | {"a.pdf": ("ibkr-trades", REPORT)})
    assert sales(r) == [("TST", "IBIS2", D("4.5"), D("85.5"), D(45))]                    # each trade once
    assert not topics(r) & {"market report", "settlement date", "missing purchase", "holding", "two accounts", "copy"}
    assert r.totals["dividend_tax_due"] == draft(OF).totals["dividend_tax_due"] and [d["gross"] for d in r.dividends] == [D("13.50")]          # 27 dollars, at 2 for a euro


@pytest.mark.parametrize("old, new", [("SELL -4.5 19.0000 85.50", "SELL -4 19.0000 76.00"), ("2026-06-10", "2026-06-11")])
def test_another_trade_in_the_report_is_refused(draft, old, new):  # noqa: F811
    with pytest.raises(UnreadableStatement, match="a.pdf and b.csv don't show the same trades"):
        draft(OF | {"a.pdf": ("ibkr-trades", REPORT.replace(old, new))})


def test_a_report_of_another_account_counts_next_to_it(draft):  # noqa: F811
    r = draft(OF | {"a.pdf": ("ibkr-trades", REPORT.replace("\n", "\nAccount U0009\n", 1))})
    assert sorted(s.venue for s in r.sales) == ["", "IBIS2"] and "market report" in topics(r)


def test_the_same_statement_as_a_pdf(draft):  # noqa: F811
    activity = samples.text("ibkr-activity/02-cash-rows")
    with pytest.raises(UnreadableStatement, match="Keep only one"):
        draft(OF | {"a.pdf": ("ibkr-activity", activity.replace("\n", "\nAccount U0002\n", 1))})
    both = draft(OF | {"a.pdf": ("ibkr-activity", activity.replace("\n", "\nAccount U0009\n", 1))})
    assert [d["payer"] for d in both.dividends] == ["ANOTHER ONE INC-CL B", "TEST COMPANY"]


def test_one_account_is_already_in_the_file_of_both(draft):  # noqa: F811
    one = samples.text("ibkr-csv/02-one-account")
    with pytest.raises(UnreadableStatement, match="for the same account and year"):
        draft(OF | {"a.csv": ("ibkr-csv", one.replace("U0003", "U0002"))})
    assert len(draft(OF | {"a.csv": ("ibkr-csv", one)}).sales) == len(draft(OF).sales) + 2          # another account: the option and the delisted share


def test_both_files_of_an_earlier_year(draft):  # noqa: F811
    """The report shows the purchase of 10 in two parts, and the CSV in one. It still counts once."""
    old = {name: (kind, text.replace("2026", "2025")) for name, (kind, text) in {**OF, "a.pdf": ("ibkr-trades", REPORT.replace("January 2,", "January 1,"))}.items()}
    r = draft({}, earlier=old)
    assert [(x["symbol"], x["quantity"]) for x in r.purchases_left if x["symbol"] == "TST"] == [("TST", D("5.5"))]          # 4 and 6 bought, 4.5 sold


@pytest.mark.parametrize("old, new, topic", [
    ("Transfers,Data,Stocks,EUR,U0001,TST,2026-05-14,Internal,Out,--,U0002,-10,--,-101.00,0.00,0.00,\n", "", "transfer"),
    ("Dividends,USD,26.999999999", "Dividends,USD,28", "dividend total"),
    ("Dividends,Data,USD,U0001,2026-07-14,ABC B(US0000TEST02) Cash Dividend USD 0.30 per Share (Ordinary Dividend),7", "Dividends,Data,USD,U0001,2026-07-14,Unknown payment,7", "dividend row"),
    ("December 31, 2026", "November 30, 2026", "missing days"),
    ("Summary,Stocks,EUR,TST", "Summary,Futures,EUR,TST", "holding")])
def test_what_is_not_complete_is_a_question(draft, monkeypatch, old, new, topic):  # noqa: F811
    monkeypatch.setattr(cli, "running", lambda year: False)
    assert old in CSV and topic not in topics(draft(OF)) and topic in topics(draft({"b.csv": ("ibkr-csv", CSV.replace(old, new))}))


def test_only_moves_between_two_accounts_of_the_file_cancel_out():
    """02 has one account. 400 SPL came in from another broker. 400 go out again to someone else, so the sum is zero, and nothing about it is known."""
    says = lambda text: [q.text.split("). ")[0] + ")" for q in ibkr_csv.statement(text, 2026, "a.csv").questions if q.topic == "transfer"]
    one = samples.text("ibkr-csv/02-one-account")
    out = "Transfers,Data,Stocks,EUR,OUT,2026-03-18,FOP,Out,OTHER BROKER,12-34,-3,"
    assert out in one and says(one) == ["400 SPL came from an account that is not in this file (2026-03-17)", "3 OUT went to an account that is not in this file (2026-03-18)"]
    texts = [q.text for q in ibkr_csv.statement(one, 2026, "a.csv").questions if q.topic == "transfer"]
    assert ["the price is the value that was taxed with your salary" in x for x in texts] == [True, False]
    assert says(one.replace(out, "Transfers,Data,Stocks,EUR,SPL,2026-03-18,FOP,Out,SOMEONE ELSE,99-88,-400,")) == [
        "400 SPL came from an account that is not in this file (2026-03-17)", "400 SPL went to an account that is not in this file (2026-03-18)"]
    # 10 TST went from U0001 to U0002. Now the other half names an account that the file doesn't have.
    row = "Transfers,Data,Stocks,EUR,U0002,TST,2026-05-14,Internal,In,--,U0001,10,"
    assert row in CSV and not says(CSV) and not says(CSV.replace(row, row + "--,101.00,0.00,0.00,\n" + row).replace("Internal,Out,--,U0002,-10,--,-101.00,0.00,0.00,\n", "Internal,Out,--,U0002,-10,--,-101.00,0.00,0.00,\n"
                                                                             "Transfers,Data,Stocks,EUR,U0001,TST,2026-05-14,Internal,Out,--,U0002,-10,--,-101.00,0.00,0.00,\n"))
    assert says(CSV.replace(row, row.replace("U0001", "U0007"))) == ["10 TST went to an account that is not in this file (2026-05-14)", "10 TST came from an account that is not in this file (2026-05-14)"]


def test_moves_without_an_account_number_do_not_cancel_out():
    text = "".join(f"Transfers,Data,Stocks,EUR,SPL,2026-03-17,FOP,{way},SOMEONE,,{n},--,0,0,0,\n" for way, n in (("In", 400), ("Out", -400)))
    one = samples.text("ibkr-csv/02-one-account").replace("Transfers,Data,Total", text + "Transfers,Data,Total")
    assert sum(q.topic == "transfer" for q in ibkr_csv.statement(one, 2026, "a.csv").questions) == 3          # with the 400 and the 3 that the sample has: 800 in, 400 out, 3 out


def test_another_report_or_another_program(session, tmp_path):  # noqa: F811
    for text, says in (("Account,Header,Name\nAccount,Data,Test\n", "another report of Interactive Brokers. Download the Activity Statement as a CSV"), (CSV.replace(",", ";"), "a CSV that another program saved. Download it again"),
                       (samples.text("ibkr-csv/91-transaction-history"), 'the file "Transaction History" of Interactive Brokers')):
        assert says in session.add("a.csv", text.encode())["why"]
        (tmp_path / "b.csv").write_text(text)
        with pytest.raises(UnreadableStatement, match=f"b.csv is {says}"):
            ibkr_csv.statement(cli.text_for(tmp_path / "b.csv", "ibkr-csv", []), 2026, "b.csv")


def test_a_part_of_an_earlier_year_is_refused(draft):  # noqa: F811
    """Trades of the missing months would change what is still owned, and nothing else in the draft would show it."""
    old = CSV.replace("2026", "2025")
    draft({}, earlier={"b.csv": ("ibkr-csv", old)})
    with pytest.raises(UnreadableStatement, match="b.csv: It ends on 30 Nov 2025, so 1 Dec 2025 to 31 Dec 2025 are missing. Download one that covers the whole year."):
        draft({}, earlier={"b.csv": ("ibkr-csv", old.replace("December 31, 2025", "November 30, 2025"))})


def test_another_amount_in_the_report_is_a_question(draft):  # noqa: F811
    """4.5 shares were sold for 85.50 by the CSV. A cent more is rounding, and 95.50 is not."""
    asked = lambda amount: [q.text for q in draft(OF | {"a.pdf": ("ibkr-trades", REPORT.replace("19.0000 85.50", f"19.0000 {amount}"))}).questions if q.topic == "copy"]
    assert not asked("85.51") and asked("95.50") == ["a.pdf and b.csv show another amount for the same trades. TST sold on 2026-06-10: 95.50 or 85.5 EUR. The draft uses the first one. Check which is right."]


USED = samples.text("ibkr-csv/03-options-that-were-used")


def report_of(text, code=lambda x: x):
    """The Trade Confirmation Report with the trades of a CSV. Nobody has seen yet which codes it has for an option that was used, so `code` changes them."""
    rows = {"Stocks": [], "Equity and Index Options": []}
    for _, _, _, kind, _, symbol, when, quantity, price, _, amount, *_, codes in csv.reader(line for line in text.splitlines() if line.startswith("Trades,Data,Order")):
        for venue in ("-", "NYSE"):
            rows[kind].append(f"X000 {symbol} {when} {when[:10]} {venue} {'SELL' if quantity[0] == '-' else 'BUY'} {quantity} {price} {amount} 0.00 0.00 - {code(codes)}")
    return "\n".join(["Trade Confirmation Report\nJanuary 1, 2026 - December 31, 2026\nTrades", *(line for kind, its in rows.items() for line in (kind, "USD", *its)), "Financial Instrument Information\nStocks\n"
                      "ABC TEST COMPANY 12350 US0000TEST02 ABC NYSE 1 COMMON\nXYZ EXAMPLE COMPANY 12349 US0000TEST05 XYZ NYSE 1 COMMON\n"])


@pytest.mark.parametrize("code", [lambda x: x, lambda x: re.sub(";?(Ex|A);?", "", x) or "-", lambda x: re.sub("^(A|C);(C|Ex)$", "-", x)])
@pytest.mark.parametrize("choice", ["no_loss", "loss", "price"])
def test_the_csv_says_which_options_were_used_if_the_report_does_not(draft, choice, code):  # noqa: F811
    of = {"b.csv": ("ibkr-csv", USED)}
    one, both = (draft(files, choices={"used_option": choice}) for files in (of, of | {"a.pdf": ("ibkr-trades", report_of(USED, code))}))
    assert [both.totals[x] for x in ("gains", "losses")] == [one.totals[x] for x in ("gains", "losses")] and "copy" not in topics(both)
    # Without the CSV, a report without these codes shows no option that was used.
    assert len([s for s in both.sales if "used_option" in s.decisions]) == len([s for s in one.sales if "used_option" in s.decisions]) >= (2 if choice != "loss" else 0)


def test_another_option_that_was_used_in_the_report_is_a_question(draft):  # noqa: F811
    text = report_of(USED).replace("300 4.1 -1,230 0.00 0.00 - O", "300 4.1 -1,230 0.00 0.00 - Ex;O")
    r = draft({"b.csv": ("ibkr-csv", USED), "a.pdf": ("ibkr-trades", text)})
    assert [q.text for q in r.questions if q.topic == "copy"] == ["a.pdf and b.csv don't mark the same trades as an option that was used (exercised or assigned): ABC on 2026-03-10. The draft uses the first one. Check these trades."]


@pytest.mark.parametrize("report", [False, True])
def test_an_option_that_expired_or_was_assigned_is_a_question(draft, report):  # noqa: F811
    # 210 dollars were paid for the call. It doesn't count as a loss, but nobody has seen this code in a statement yet.
    text = USED.replace("-1,0,4,0,0,-211,0,-400,C;Ex", "-1,0,4,0,0,-211,0,-400,C;GEA")
    r = draft({"a.pdf": ("ibkr-trades", report_of(text))} if report else {"b.csv": ("ibkr-csv", text)})
    assert text != USED and [q.text.split(".")[0] for q in r.questions if q.topic == "short sale"] == ["XYZ 19JUN26 50 C ended on 2026-06-19 with the code GEA"]
    assert [s.cost for s in r.sales if s.symbol == "XYZ 19JUN26 50 C" and s.status == "not counted"] == [105]            # at 2 dollars for a euro


def test_a_pdf_that_does_not_show_its_account(draft):  # noqa: F811
    with pytest.raises(UnreadableStatement, match="one of them doesn't show its account number.*download one CSV for all accounts"):
        draft(OF | {"a.pdf": ("ibkr-activity", samples.text("ibkr-activity/02-cash-rows"))})


@pytest.mark.parametrize("old, new, says", [
    ('"2026-06-10, 10:00:00"', '"10.6.2026 г. 10:00"', "Excel, download it again"), ("2026-07-14,ABC B", "14.7.2026,ABC B", "Excel, download it again"),
    ("Cash Report,Header", 'Corporate Actions,Header,Asset Category,Currency,Report Date,Date/Time,Description,Quantity,Proceeds,Value,Realized P/L,Code\nCorporate Actions,Data,Stocks,EUR,13.8.2026,12.8.2026 20:25,TST Split,1,0,0,0,\nCash Report,Header', "Excel, download it again"),
    ("January 1, 2026", "January 2, 2026", "must start on 2026-01-01"), ("December 31, 2026", "December 31, 2027", "end in 2026"), ("Order,Stocks,EUR", "Order,CFDs,EUR", "CFDs are not supported"),
    ("C. Price,Proceeds", "C. Price,Something", "row 24: the app doesn't know the column 'Something', and it says '-100'"), ("Cash Report,", "Other Report,", "Cash Report not found"), ("Trades (Sales),USD,44", "Trades (Sales),USD,45", "add up to 44"),
    ("Activity Summary", "", "not a CSV from Interactive Brokers"), ("Data,Order,Stocks,EUR,U0001,TST,\"2026-02-10, 10:00:00\",10", "Data,Order,Stocks,EUR,U0001,TST,\"2026-02-10, 10:00:00\",\"1,5\"", "not in a form")])
def test_a_file_that_does_not_fit_is_refused(old, new, says):
    assert old in CSV
    with pytest.raises(UnreadableStatement, match=says):
        ibkr_csv.statement(CSV.replace(old, new), 2026, "a.csv")


@pytest.mark.parametrize("section", ["Open Positions", "Corporate Actions", "Transfers", "Trades", "Dividends", "Withholding Tax", "Interest"])
def test_a_column_that_the_app_does_not_know_in_each_part(section):
    """It can be a fee or a tax."""
    for name in ("ibkr-csv/01-several-accounts", "ibkr-csv/02-one-account"):
        lines = samples.text(name).splitlines()
        head = next((n for n, x in enumerate(lines) if x.startswith(f"{section},Header,")), None)
        row = next((n for n, x in enumerate(lines) if x.startswith(f"{section},Data,") and ",Total" not in x and n > (head or 0)), None)
        if head is None or row is None:
            continue
        lines[head], lines[row] = lines[head] + ",Refund", lines[row] + ",1"
        with pytest.raises(UnreadableStatement, match=f"row {row + 1}: the app doesn't know the column 'Refund', and it says '1'"):
            ibkr_csv.statement("\n".join(lines) + "\n", 2026, "a.csv")
        return
    raise AssertionError(f"no sample has {section}")


def test_a_row_or_a_column_that_the_app_does_not_know():
    """It could be a fee, a tax or a trade. The cash report can have more columns, because they are parts of its total."""
    order = next(line for line in CSV.splitlines(True) if line.startswith("Trades,Data,Order,Stocks,EUR"))
    for text, says in ((CSV.replace(order, order.replace("Data,Order", "Data,Correction")), "row 24: the app doesn't know the kind of row 'Correction'"), (CSV.replace(order, order.replace("Data", "Fee")), "the kind of row 'Fee' in Trades"),
                       (CSV.replace("Description,Amount,Code", "Description,Amount,Refund").replace(",-2.7,", ",-2.7,1"), "doesn't know the column 'Refund'")):
        assert text != CSV
        with pytest.raises(UnreadableStatement, match=says):
            ibkr_csv.statement(text, 2026, "a.csv")
    more = CSV.replace("Total,Securities,Futures,", "Total,Securities,Futures,Paxos").replace("Trades (Sales),USD,44,43,1,", "Trades (Sales),USD,44,40,1,3")
    assert "Futures,Paxos" in more and "44,40,1,3" in more and ibkr_csv.statement(more, 2026, "a.csv") == ibkr_csv.statement(CSV, 2026, "a.csv")


def test_a_time_can_be_missing_but_not_wrong():
    first = CSV.index('"2026-02-10, 10:00:00"')
    with_time = lambda new: ibkr_csv.statement(CSV[:first] + new + CSV[first + 22:], 2026, "a.csv").trades[0]
    assert with_time("2026-02-10").traded == with_time('"2026-02-10, 10:00:00"').traded and with_time("2026-02-10").seq < with_time('"2026-02-10, 10:00:00"').seq
    with pytest.raises(UnreadableStatement, match="row 24: Date/Time: '2026-02-10, 10:00 AM' is not a date as this file should write it"):
        with_time('"2026-02-10, 10:00 AM"')


def test_a_trade_knows_its_row():
    lines = CSV.splitlines()
    assert [("Order" in lines[t.row - 1], t.symbol in lines[t.row - 1]) for t in ibkr_csv.statement(CSV, 2026, "a.csv").trades] == [(True, True)] * 3


def test_a_purchase_that_closes_and_opens_in_the_second_of_a_sale():
    sale = next(line for line in CSV.splitlines(True) if line.endswith(",C;P\n"))           # the file shows the purchase above it
    text = CSV.replace(sale, 'Trades,Data,Order,Stocks,EUR,U0002,TST,"2026-06-10, 10:00:00",3,20,20.1,-60,-1,61,0,0,C;O\n' + sale).replace("Trades (Purchase),EUR,-140", "Trades (Purchase),EUR,-200")
    r = ibkr_csv.statement(text, 2026, "a.csv")
    asked = [q for q in Engine(load_rules(2026), Rates.official())._run(r).questions if q.topic == "same day"]
    assert [(q.text, q.source) for q in asked] == [("TST was bought and sold on 2026-06-10, and the report doesn't show which came first. The app assumes it was the sale. Check the order.", "a.csv")]
    assert [t.quantity for t in sorted(r.trades, key=lambda t: (t.traded, t.seq))] == [D(10), D(20), D("-4.5"), D(3)]


def test_tax_that_was_given_back_does_not_hide_other_tax():
    """0.8 is the tax on interest of this year. 0.5 of last year's came back, and 0.5 was taken from something else."""
    tax = "Withholding Tax,Data,EUR,2026-02-04,Withholding @ 20% on Credit Interest for Jan-2026,-0.8,\n"
    more = "Withholding Tax,Data,EUR,2026-02-05,Withholding @ 20% on Credit Interest for Dec-2025,0.5,\nWithholding Tax,Data,EUR,2026-02-06,Something else,-0.5,\n"
    text = samples.text("ibkr-csv/02-one-account").replace("November 30, 2026", "December 31, 2026")
    read = lambda text: ibkr_csv.statement(text, 2026, "a.csv")
    asked = lambda text: [q.text.split(" of tax ")[0] for q in read(text).questions if q.topic == "foreign tax"]
    assert tax in text and not asked(text) and asked(text.replace(tax, tax + more)) == ["0.50 EUR", "0.50 EUR"]
    assert [i.tax for i in read(text.replace(tax, tax + more)).income if i.tax] == [D("0.8")]


def test_a_row_has_the_columns_of_the_heading_above_it():
    assert ibkr_csv.sections("A,Header,X,Y\nA,Data,1,2\nA,Header,Y,X\nA,Total,9,9\nA,Data,3,4\n") == {"A": [{"X": "1", "Y": "2"}, {"Y": "3", "X": "4"}]}


@pytest.mark.parametrize("name", ["Statement 1.plain", "statement.csv", "statement.pdf"])
def test_known_by_its_content(session, name):  # noqa: F811
    assert session.add(name, b"\xef\xbb\xbf" + CSV.encode())["type"] == "ibkr-csv"
    assert '"Transaction History"' in session.add("other.csv", samples.text("ibkr-csv/91-transaction-history").encode())["why"]
    assert "Not a PDF" in session.add("else.csv", b"Date,Amount\n2026-01-01,5\n")["why"] and "Not a PDF" in session.add("photo.jpg", bytes(range(128, 256)) * 9)["why"]
    assert not recognise.other(CSV)


def test_saved_again_by_another_program(tmp_path):
    (tmp_path / "a.csv").write_bytes(CSV.replace("Testova", "Тестова").encode("cp1251"))
    with pytest.raises(UnreadableStatement, match="Download it again"):
        cli.text_for(tmp_path / "a.csv", "ibkr-csv", [])


def test_the_page_and_the_app_agree(session, tmp_path):  # noqa: F811
    text = samples.text("ibkr-csv/01-several-accounts").replace("2026", "2025")
    session.files = {"st.plain": session.add("st.plain", text.encode())}
    seen = session.check(json.dumps({"st.plain": "ibkr-csv"}), 2025)["st.plain"]
    assert seen["card"]["account"] == "002" and seen["card"]["matches"] == 2 and not seen["card"]["unread"] and not seen["notes"]
    html = session.draft(json.dumps(state(session.files, used=["ibkr"])))["html"]
    assert "is missing" not in html and "Add the Trade Confirmation Report" in html
    folder = tmp_path / "in"
    (folder / "profile.toml").write_text('year = 2025\nemployment = {}\n[[documents]]\ntype = "ibkr-csv"\nfile = "st.plain"\n')
    app = cli.load(folder, folder / "profile.toml")
    assert app.draft().totals == session.case.draft().totals and app.draft().totals["due"] > 0
    made, _ = app.write(tmp_path / "out")
    assert (made / "IBKR_EN_EUR_508_8141.csv").read_text("utf-8") == text


def test_attached_on_the_page(tab):  # noqa: F811
    assert tab.locator("#statements").get_attribute("accept") is None         # Android greys out what doesn't match
    tab.get_by_label("Income year").select_option("2025")
    tab.locator("#statements").set_input_files([{"name": "Statement 1.plain", "mimeType": "text/plain", "buffer": CSV.replace("2026", "2025").encode()}])
    tab.get_by_text("All read", exact=True).wait_for(timeout=90000)
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    assert tab.get_by_text("You can also add: Trade Confirmation Report").is_visible() and tab.get_by_text("Missing", exact=True).count() == 0
    assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
    tab.get_by_role("button", name="Next: other").click()
    tab.get_by_role("button", name="Work out the tax").click()
    tab.locator("#result h1").wait_for(timeout=60000)
    assert not tab.errors
