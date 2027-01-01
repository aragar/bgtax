"""The safe copy for a report: nothing of the person is left in it, and the layout is. Every name and number here is invented."""
import csv
import io
import re
import tomllib
from pathlib import Path

import openpyxl
import pytest

import samples
from bgtax import __version__, cli, mask, recognise, web
from bgtax.readers import ibkr
from test_page import FILES, fits, pdf, tab  # noqa: F401
from test_salary import FREE

PRIVATE = {
    "names": ["Ivana Testova", "ИВАНА ТЕСТОВА", "Ива́на Тестова", "Zoë O'Neill-Test", "TESTOVA IVANA", "Price", "Mark Cash", "May Day", "JOHN SELL", "Grace Bond", "Gross", "Trade Tester", "Total Testova", "Annex Hill"],
    "places": ["12 Interest Hill Street", "бул. Тестов 15, ет. 4, ап. 27", "1504 Testgrad", "P.O. Box 7731", "Dividend Lane 48B"],
    "numbers": ["7704159281", "BG80TEST96611020345678", "U123456", "+359 88 731 9042", "ivana.t@example.org", "9,731.55", "9 731.55", "9731,55", "15.04.1977", "April 15, 1977", "15 Apr 1977", "15 April 1977", "1977-04-15", "4/15/1977", "٧٧٣١٩", "½", "ID7731-904/55"],
}
PLACES = ["{0}\n{1}", "{1}\n{0}", "Account holder: {0}\n{1}", "{1}\nTotal {0} 12.00 EUR", "{1}\nInterest income {0}", "{1}\n{0} 01 Mar 2026 10:00:00 GMT", "{1}\nInterest\t{0}\tEUR"]


def words(text):
    return re.findall(r"[^\W_]+", re.sub("\u0301", "", text).lower())


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("name", ["iuvo/01-with-iuvosave", "ibkr-trades/01-order-and-executions", "revolut-securities/01-several-years"])
def test_nothing_private_is_left(name, place):
    text = samples.text(name)
    for kind, values in PRIVATE.items():
        for value in values:
            before = place.format(value, text)
            row = next(i for i, line in enumerate(before.splitlines()) if value in line)
            for _ in range(5):                                  # random letters can make up a word of 2 or 3 letters again, but not every time
                after = mask.Mask(2026).text(before)
                line = after.splitlines()[row]
                assert value.lower() in text.lower() or value.lower() not in after.lower()
                around = place.replace("{1}", "").strip().split("{0}")
                hidden = line.removeprefix(around[0]) if line.startswith(around[0]) else line
                left = [a for a, b in zip(words(value), words(hidden)) if a == b and len(a) > 1 and not re.fullmatch(r"\d{2,3}", a)]        # short numbers can become themselves
                if not left or max(map(len, left)) > 3:         # a longer one is a leak, even if it is there only once
                    break
            assert not left, (kind, value, line)


def test_a_number_on_every_page_can_not_be_worked_out():
    m = mask.Mask(2026)
    pages = [m.text("Client number 7704159281 of 15.04.1977").split() for _ in range(30)]
    assert len({(p[2], p[4]) for p in pages}) == 1


def test_letters_with_spaces_between_them_are_no_riddle():
    out = [mask.Mask(2026).text("I v a n a T e s t o v a 7 7 0 4").split() for _ in range(40)]
    assert any(len({row[2], row[4], row[11]}) > 1 for row in out) and any(row[12] != row[13] for row in out)


@pytest.mark.parametrize("line, gone", [("Total COST (Bought) 5 -50.00 -1.00 USD", "COST"), ("ALL 1,200 1 10.0 12,000.00", "ALL"), ("Total ON (Sold) 5 1.00 EUR", "ON"), ("Total A (Bought) 5 1.00 EUR", "XX"),
                                        ("05 Mar 2026 10:00:00 GMT NET Trade - Market 3 €10 Buy €30 €0 €0", "NET"), ("Ivana\tStock", "Stock"), ("15.04. Interest income 12.00 EUR", "15.04"),
                                        ("Amount 2026 EUR", "2026"), ("Total NOK (Bought) 100 4.50 -450.00 USD", "NOK"), ("NOK 1,200 1 10.0 12,000.00", "NOK"), ("🅘🅥🅐 5.00 EUR", "🅘"), ("ⒾⓋⒶⓃⒶ 5.00 EUR", "Ⓘ"), ("5.4. Interest income 12.00 EUR", "5.4."), ("Ivana\tInterest", "Ivana")])
def test_ordinary_words_and_odd_places(line, gone):
    for _ in range(20):
        if gone not in mask.Mask(2026).text(line):
            break
    else:
        raise AssertionError(line)
    assert gone[0].isdigit() or not any(gone in mask.Mask(2026).text(line) for _ in range(20))


@pytest.mark.parametrize("line, code", [("Total HKD (Bought) 100 4.50 -450.00 USD", "HKD"), ("Total USD (Bought) 100 4.50 -450.00 EUR", "USD"), ("Total CAD (Sold) 100 4.50 450.00 EUR", "CAD"), ("USD 1,200 1 10.0 12,000.00 10.5", "USD"),
                                        ("2026-03-05, 10:00:00 AUD BUY 5 4.50", "AUD"), ("05 Mar 2026 10:00:00 GMT USD Dividend €5 €0 €0", "USD"), ("USD(TEST) Cash Dividend 0.10 per Share", "USD"),
                                        ("U" + "0" * 7 + " USD 2026-03-02, 10:00:00 2026-03-04 IBIS BUY 5 4.50", "USD"), ("U" + "0" * 7 + " USD 16JAN26 200 C 2026-03-02, 10:00:00 2026-03-04 CBOE BUY 1 4.50", "USD")])
def test_a_currency_that_stands_for_a_share_is_hidden(line, code):
    m = mask.Mask(2026)            # whole words: the random letters of a longer one can have the code in them
    assert code not in re.findall(r"\w+", m.text(line).split("Bought")[0]) and m.text(f"{line}\n{code} TESTCO") and code not in re.findall(r"\w+", m.text(f"{code} TESTCO"))
    assert " EUR 2026" in mask.Mask(2026).text("Base Currency EUR 2026-01-01, 10:00:00") and ".USD 2" in mask.Mask(2026).text("EUR.USD 2026-03-02, 10:00:00 BUY 5 4.50")
    assert mask.Mask(2026).text("Interest income 0.00 USD") == "Interest income 0.00 USD" and re.fullmatch(r"Total EUR \d\d\.\d\d", mask.Mask(2026).text("Total EUR 12.00"))


def test_figures_with_any_space_between_them_change_and_nothing_stays_nothing():
    for line in ("(0 8 8 8 1 2 3)", "0\t8\t8\t8\t1", "0  8  8  8  1  2", "0-8-8-8-1-2", "0\xa08\xa08\xa08\xa01"):
        assert len({re.sub(r"\D", "", mask.Mask(2026).text(line))[0] for _ in range(40)}) > 1, line
    assert mask.Mask(2026).text("Total 0 0 0 0") == "Total 0 0 0 0"


def test_the_year_of_the_report_stays():
    assert mask.Mask(2026).text("Reporting year: 2026") == "Reporting year: 2026" and "2025" not in mask.Mask(2026).text("Reporting year: 2025")


def test_the_layout_stays():
    text = samples.text("iuvo/01-with-iuvosave")
    copy = mask.Mask(2026).text(text)
    (hello, text), (masked, copy) = (t.split("\n", 1) for t in (text, copy))           # the first line has the name and the number of the account
    assert "Example" in hello and "1234" in hello and not re.search("Example|Person|1234", masked)
    shape = lambda t: re.sub(r"\d", "9", t.replace("Bulgaria", "X" * 8))
    for old, new in zip(shape(text).splitlines(), re.sub(r"(?<=from )\w+", "X" * 8, shape(copy)).splitlines()):
        assert old == new
    assert copy != text and "Interest income 100.00" not in copy and "2026-01-01 - 2026-12-31" in copy


TABLES = [n for n, *_ in samples.layouts() if n.split("/")[0] in mask.TABLES]
WORDS = "Currency Summary", "Currency", "DataDiscriminator", "Asset Category", "Type", "Listing Exch", "Code", "Action", "Country", "Long / Short", "Asset type"        # columns with words of the platform


@pytest.mark.parametrize("name", TABLES)
def test_the_copy_of_a_table(name):
    """Its headings and the kind of each row stay, and nothing else that isn't zero or the first or last day of the year."""
    text, kind = samples.text(name), name.split("/")[0]
    copy = mask.Mask(2026).table(text, kind)
    assert recognise.kind(copy) == recognise.kind(text) and recognise.is_csv(copy) == recognise.is_csv(text)
    hidden = [r for r in re.findall(r"[A-Z]{2}[A-Z0-9]{2,7}TEST[0-9]{1,3}|Test \w+|\d[\d,]*\.\d\d+|TST\w*", text) if re.search("[1-9A-Z]", r)]
    assert hidden and not [x for x in hidden if re.search(rf"(?<![\w.,]){re.escape(x)}(?![\w.,])", copy) and len(re.sub(r"\D", "", x)) > 3]
    rows, now = (list(csv.reader(t.lstrip("\ufeff").splitlines())) for t in (text, copy))
    heads, words_of = [], {*WORDS} - ({"Action"} if kind == "etoro" else set())           # eToro writes the name of the share there
    for row, new in zip([r for r in rows if r[:1] != ["Account Information"] or r[1] == "Header"], now):
        heads = row if row == new and set(row) & set(WORDS) else heads
        assert [c for c, h in zip(new, heads) if h in words_of] == [c for c, h in zip(row, heads) if h in words_of]
    if kind != "ibkr-csv":              # of that one, parts are left out
        assert [len(r) for r in rows] == [len(r) for r in now] and [[bool(c) for c in r] for r in rows] == [[bool(c) for c in r] for r in now]


@pytest.mark.parametrize("name", [n for n in TABLES if "/9" in n and n != "etoro/92-sheets-that-differ"])           # its invented numbers can fit by chance
def test_the_copy_of_a_table_shows_the_problem(name):
    text, kind = samples.text(name), name.split("/")[0]
    for _ in range(3):
        report, same = mask.copy(text, kind, 2026, cli.READERS[kind])
        assert same and "Every name, number and date below is invented." in report


def test_something_is_never_nothing():
    """A quantity of 2 that became 0 would be refused, so the copy would show another problem."""
    assert all(re.search("[1-9]", mask.Mask(2026).text("for 2 pieces")) for _ in range(100)) and "0.00" in mask.Mask(2026).text("for 0.00 EUR")


CELLS = {
    "ibkr-csv": ["Account Information,Data,Name,{}", "Account Information,Data,{},x", "Statement,Data,BrokerAddress,{}", "Statement,Data,{},x", "Trades,Data,Order,Stocks,USD,{},5", "Trades,Data,Order,Stocks,USD,TST,{}", "Notes,Data,{}", "{},Data,x,y",
                 "Transfers,Data,Stocks,EUR,TST,2026-03-17,FOP,In,{},x", "Dividends,Data,USD,2026-10-13,{},8", "{},x", "{}"],
    "trading212": ["Deposit,2026-01-02 10:00:00,,,{}", "Deposit,2026-01-02 10:00:00,,,,,,,,,,,,{}", "Deposit,{},", "Deposit,2026-01-02 10:00:00,{}", "Deposit,2026-01-02 10:00:00,,{}"],
    "revolut-excel": ["2026-02-03T09:00:00.000000Z,{},BUY - MARKET,1", "{},TST,SELL - MARKET,1", "2026-02-03T09:00:00.000000Z,TST,DIVIDEND,{}"],
    "revolut-crypto": ['{},Buy,1,€2.00,€2.00,€0.00,"Jan 2, 2026, 9:00:00 AM"', "AAQ,Buy,1,€2.00,€2.00,€0.00,{}", "AAQ,Buy,1,{},€2.00", "{}"],
    "revolut-profit-loss": ["2026-03-02,{},Example", "2026-03-02,TST,{}", "{}", "2026-03-02,TST,Example,{}"],
    "etoro": ["02/02/2026 09:00:00,Deposit,{},5", "{},Deposit,x", "Sheet,Account Summary\nName,{},", "Sheet,Account Summary\nUsername,{},", "Sheet,Account Summary\nDate Created,{},"],
}


@pytest.mark.parametrize("kind, cell", [(kind, cell) for kind, cells in CELLS.items() for cell in cells])
def test_nothing_private_is_left_in_a_table(kind, cell):
    """Wherever it stands, and as one cell or as several."""
    text = samples.text("ibkr-csv/02-one-account" if kind == "ibkr-csv" else next(n for n in TABLES if n.startswith(f"{kind}/01"))).rstrip("\n") + "\n"
    rows = len(mask.Mask(2026).table(text, kind).splitlines())
    for value in (v for values in PRIVATE.values() for v in values):
        for written in (value, f'"{value}"'):
            for _ in range(5):                          # random letters can make up the word again, but not every time
                after = "\n".join(mask.Mask(2026).table(text + cell.format(written) + "\n", kind).splitlines()[rows:])
                left = [w for w in words(value) if len(w) > 3 and w in words(after) and w not in words(cell)]
                if not left:
                    break
            assert not left, (value, after)


def test_the_types_of_securities_stay():
    """Without them the copy of a PDF would fail for another reason."""
    for name in ("ibkr-activity/10-bonds", "ibkr-activity/12-treasury-bills", "ibkr-trades/08-treasury-bills"):
        text = samples.text(name)
        types = lambda t: [x for x in ibkr.plain(t).splitlines() if x in ibkr.KINDS]
        copy = mask.Mask(2026).text(text)
        assert types(copy) == types(text) != [] and [copy.count(x) for x in ("TBILL MATURITY", "Bond Maturity FOR")] == [text.count(x) for x in ("TBILL MATURITY", "Bond Maturity FOR")]


def test_what_a_table_says_about_its_owner_is_left_out():
    text = samples.text("ibkr-csv/02-one-account") + "Loyalty,Header,Field Name,Field Value\nLoyalty,Data,Name,Ivana Testova\n"
    copy = mask.Mask(2026).table(text, "ibkr-csv").splitlines()
    assert "Ivana" in text and [x for x in copy if x.startswith(("Account Information", "Loyalty"))] == ["Account Information,Header,Field Name,Field Value", "Loyalty,Header,Field Name,Field Value"]
    assert "Statement,Data,BrokerName,Interactive Brokers Ireland Limited" in copy and any("Delisted (" in x for x in copy)            # the company decides which tax was withheld
    assert mask.Mask(2026).table("Sheet,Account Summary\nCurrency,USD/EUR,\nCurrency,Testova,", "etoro").splitlines()[1] == "Currency,USD/EUR," and "Testova" not in mask.Mask(2026).table("Sheet,Account Summary\nCurrency,Testova,", "etoro")


@pytest.mark.parametrize("kind, head, row", [
    ("ibkr-csv", "Statement,Header,Field Name,Field Value", "Statement,Data,BrokerAddress,{}"), ("ibkr-csv", "Trades,Header,Asset Category,Symbol,Quantity", "Trades,Data,Stocks,{},1"),
    ("trading212", "Action,Time,Ticker", "Deposit,2026-02-02 10:00:00,{}"), ("etoro", "Sheet,Account Summary", "Name,{},")])
def test_a_name_that_is_also_a_word_of_the_platform_is_hidden(kind, head, row):
    for name in ("Dividends", "Interest", "Withdrawals"):
        assert name not in mask.Mask(2026).table(f"{head}\n{row.format(name)}", kind).splitlines()[1]


def test_signs_of_the_file_itself_do_no_harm():
    """A mark at its start that no one sees, and the time zone of a day."""
    text = samples.text("ibkr-csv/02-one-account")
    assert "Statement,Data,BrokerName,Interactive Brokers Ireland Limited\n" in mask.Mask(2026).table("\ufeff" + text, "ibkr-csv")
    assert re.fullmatch(r"2026-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", mask.Mask(2026).text("2026-02-03T09:00:00.123456Z"))
    assert re.match(r"\w+\(\w+\) Split \d for \d+ \(", mask.Mask(2026).text("TST(US0000TEST43) Split 1 for 10 (TST, TEST ONE, US0000TEST43)"))


def test_a_hidden_day_with_strokes_is_a_day_in_either_order():
    for _ in range(50):
        a, b, _year = map(int, mask.Mask(2026).text("23/05/2026").split("/"))
        assert a <= 12 and b <= 12


def test_the_page_offers_a_copy_of_a_table(tmp_path):
    s = web.Session(tmp_path)
    for name in ("ibkr-csv/90-trades-missing", "trading212/91-new-tax-column", "revolut-profit-loss/90-does-not-add-up", "revolut-excel/91-unknown-row"):
        got = s.add("Ivana Testova.csv", samples.text(name).encode())
        assert (got["type"], got["text"]) == (name.split("/")[0], True)
        r = s.report("Ivana Testova.csv", got["type"], 2026)
        assert r["same"] and r["known"] and not r["headings"] and "Testova" not in r["text"]
    book = openpyxl.Workbook()
    for row in csv.reader(samples.text("revolut-excel/91-unknown-row").splitlines()):
        book.active.append(row)
    book.save(tmp_path / "x.xlsx")
    got = s.add("b.xlsx", (tmp_path / "x.xlsx").read_bytes())
    assert (got["type"], got["text"]) == ("revolut-excel", True) and s.report("b.xlsx", "revolut-excel", 2026)["same"]
    saved = s.add("Покупки за 2025.csv", b"symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency,source,platform\n")
    assert (saved["type"], saved["text"]) == (recognise.LIST, False)            # the app made that one itself


@pytest.mark.parametrize("name", [n for n, _, refused in samples.layouts() if not refused and n not in TABLES and not n.startswith("return/")])         # tables are above, and the page makes no copy of a filed return
def test_the_copy_is_still_the_same_type_of_statement(name):
    text = samples.text(name)
    assert recognise.kind(mask.Mask(2026).text(text)) == recognise.kind(text)


def test_the_same_word_stays_the_same_word():
    m = mask.Mask(2026)
    a, b = m.text("TST 5\nTst 6").split("\n")
    assert a.split()[0].lower() == b.split()[0].lower() != "tst"
    assert m.text("Balance 0.00 EUR") == "Balance 0.00 EUR"


def test_it_says_if_the_copy_shows_the_problem():
    text = samples.text("peerberry/01-income") + "\nLoyalty prize 12.00 EUR\n"
    report, same = mask.copy(text, "peerberry", 2026, cli.READERS["peerberry"], "1")
    assert same and "there is a line the app doesn't know" in report and "Loyalty" not in report and "12.00" not in report.split("\n\n")[0]
    wrong = samples.text("iuvo/01-with-iuvosave").replace("Late fees", "Late feez")
    report, same = mask.copy(wrong, "iuvo", 2026, cli.READERS["iuvo"], "1")
    assert "feez" not in report and "p2p.py, line" in report


def test_the_copy_of_a_certificate_of_tax_free_income_says_what_is_wrong():
    text = FREE.replace("ПРИМЕР ЕДНО", "ТЕСТОВА ФИРМА")
    report, same = mask.copy(text, "certificate", 2026, cli.READERS["certificate"])
    assert same and "Problem: statement is an employer's certificate of tax-free income" in report and "ТЕСТОВА" not in report and "240.00" not in report


def test_the_report_has_no_file_name(tmp_path):
    s = web.Session(tmp_path)
    got = s.add("Ivana Testova.pdf", pdf(FILES["iuvo.pdf"]))
    assert got["text"] and not s.add("x.pdf", b"%PDF cut")["text"]
    r = s.report("Ivana Testova.pdf", "iuvo", 2026)
    assert "Testova" not in r["text"] and str(tmp_path) not in r["text"] and f"bgtax {__version__}" in r["text"]
    assert not s.report("Ivana Testova.pdf", None, 2026)["known"]
    assert __version__ == tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]["version"]


def test_a_statement_that_only_ends_early_is_not_a_problem_to_report(tab):  # noqa: F811
    tab.get_by_label("Income year").select_option("2025")
    tab.locator("#statements").set_input_files([{"name": "i.pdf", "mimeType": "application/pdf", "buffer": pdf(FILES["iuvo.pdf"].replace("2025-12-31", "2025-11-14"))}])
    tab.get_by_text("It ends on 14 Nov 2025").wait_for(timeout=90000)
    assert tab.get_by_role("button", name="Report this file").count() == 0


def test_a_statement_that_ends_early_and_has_another_fault_can_be_reported(tmp_path, monkeypatch):
    s = web.Session(tmp_path)
    s.add("i.pdf", pdf(FILES["iuvo.pdf"].replace("2025-12-31", "2025-11-14")))
    assert s.check('{"i.pdf": "iuvo"}', 2025)["i.pdf"]["early"]
    s.cards.clear()

    def fails(*_):
        raise cli.UnreadableStatement("i.pdf: this row could not be read: Loyalty")
    monkeypatch.setattr(cli, "read", fails)
    seen = s.check('{"i.pdf": "iuvo"}', 2025)["i.pdf"]
    assert not seen["early"] and seen["why"].startswith("This row could not be read: Loyalty. It ends on 14 Nov 2025")


def test_the_person_reads_it_first_and_nothing_is_sent(tab):  # noqa: F811
    tab.get_by_label("Income year").select_option("2025")
    text = "Ivana Testova\n" + samples.text("peerberry/01-income").replace("2026", "2025") + "\nLoyalty prize 12.00 EUR\n"
    tab.locator("#statements").set_input_files([{"name": "p.pdf", "mimeType": "application/pdf", "buffer": pdf("Tax statement on PeerBerry\n" + text)}])
    tab.get_by_role("button", name="Report this file").click(timeout=90000)
    tab.locator("#copy").wait_for()
    shown = tab.locator("#copytext").input_value()
    assert "Testova" not in shown and "Loyalty" not in shown and "Income" in shown and fits(tab)
    assert "same way" in tab.locator("#same").inner_text()
    tab.locator("#copytext").fill(shown + "changed")
    with tab.expect_download() as got:
        tab.get_by_role("button", name="Save", exact=True).click()
    assert Path(got.value.path()).read_text("utf-8").endswith("changed")
    tab.get_by_role("button", name="Close").click()
    assert not tab.locator("#copy").is_visible() and not tab.errors
    assert all(m == "GET" and u.startswith(("http://127.0.0.1:", "blob:http://127.0.0.1:")) for m, u in tab.asked)


UNKNOWN = "Account,Ivana Testova\nOperation,Settled on,Loyalty prize,Currency\nBuy,2026-03-14,1234.56,EUR\nSell,2026-05-06,77.10,EUR\n"


def test_a_table_the_app_does_not_know(tmp_path):
    """A CSV and an Excel file are copied too. Its headings stay only if the person says so, and nothing else does."""
    book, sheet = io.BytesIO(), openpyxl.Workbook()
    for row in UNKNOWN.splitlines():
        sheet.active.append(row.split(","))
    sheet.save(book)
    s = web.Session(tmp_path)
    for name, data in {"a.csv": UNKNOWN.encode(), "b.csv": UNKNOWN.replace(",", ";").encode("utf-16"), "c.csv": UNKNOWN.replace("Ivana Testova", "Ивана Тестова").encode("cp1251"), "d.xlsx": book.getvalue()}.items():
        got = s.add(name, data)
        assert (got["type"], got["text"], got["why"]) == (None, True, "Not a statement the app knows"), name
        for keep in (False, True):
            r = s.report(name, None, 2025, keep)
            assert r["headings"].replace(";", ",").rstrip(",") == "Operation,Settled on,Loyalty prize,Currency" and not r["known"]
            assert ("Loyalty" in r["text"]) == keep and not re.search("Testova|Ivana|Тестова", r["text"]) and len(r["text"].splitlines()) == 5 + keep + 4
            # Cell by cell, because a day or a number can become one that stood in another row.
            for was, now in zip(UNKNOWN.splitlines()[2:], r["text"].splitlines()[-2:]):
                assert [a == b for a, b in zip(was.split(","), re.split("[,;]", now))] == [True, False, False, True] and was.split(",")[1][4:] not in now, now
    for data in (b"\x89PNG\r\n\x1a\n" + bytes(range(256)), b"\xd0\xcf\x11\xe0,,\x00\n,,\x00", b"a letter, to someone\nwith nothing in it", b""):
        assert not s.add("x", data)["text"]


@pytest.mark.parametrize("row", ["Ivana,Testova,Sofia,1000", "Ivana,Testova", "a@example.com,Name,Town,Day", "Name,,,", "Ivana Testova,Sofia,Bulgaria"])
def test_what_is_not_a_row_of_headings(row):
    assert mask.headings(f"{row}\n1,2,3,4\n5,6,7,8\n") is None and mask.headings("One,Two,Three\nfour,five,six\nten,ten,ten\n") is None


def test_the_row_with_the_owner_is_not_offered_as_headings():
    rows = "Statement,Data,Account Holder,Ivana Testova\nStatement,Data,Account,U12\nStatement,Data,Period,2026\nDate,Kind,Security,Amount\n2026-01-02,Buy,TST,\"1,234.56\"\n2026-01-03,Buy,TST,5\n"
    assert mask.headings(rows) == (3, "Date,Kind,Security,Amount")
    client = "Client name,Ivana Testova,Sofia\nclient number,12345,x\nClient since,2020,y\nDay,Kind,Sum\n2026-01-02,Buy,5\n2026-01-03,Buy,5\n"
    assert mask.headings(client) == (3, "Day,Kind,Sum") and mask.headings("a,b,c\n" + "x " * 70000 + ",1,2\n3,4,5\n6,7,8\n") is None
    assert mask.headings("Ivana Testova,Sofia,Bulgaria,-\n2026-01-02,5,EUR,-\n2026-01-03,5,EUR,-\n") is None
    report, _ = mask.copy(rows, None, 2026, keep=3)
    assert "Testova" not in report and "The row of headings is as in the file." in report


def test_only_the_first_rows_of_an_unknown_statement():
    text = "A,B,C\n" + "".join(f"{n},{n},{n}\n" for n in range(1000, 1500))
    report, _ = mask.copy(text, None, 2025, keep=0)
    assert "first 200 rows" in report and len(report.splitlines()) == 6 + 1 + 199 + 1 and "A,B,C" in report.splitlines()



def test_a_csv_that_cannot_be_read_can_be_reported(tab):  # noqa: F811
    tab.get_by_label("Income year").select_option("2026")
    text = samples.text("ibkr-csv/90-trades-missing").replace("Statement,Data,Title", "Statement,Data,BrokerAddress,Ivana Testova\nStatement,Data,Title", 1)
    assert "Testova" in text
    tab.locator("#statements").set_input_files([{"name": "Testova.csv", "mimeType": "text/csv", "buffer": text.encode()}])
    tab.get_by_role("button", name="Report this file").click(timeout=90000)
    tab.locator("#copy").wait_for()
    shown = tab.locator("#copytext").input_value()
    assert "Testova" not in shown and "Statement,Data,BrokerAddress," in shown and fits(tab) and "same way" in tab.locator("#same").inner_text()
    assert not tab.locator("#heads").is_visible() and not tab.errors


def test_a_report_in_a_few_taps(tab):  # noqa: F811
    """The person reads the copy, and one button copies it and opens the form. Nothing of it is in the address, and the page itself sends nothing."""
    tab.locator("#statements").set_input_files([{"name": "Testova.csv", "mimeType": "text/csv", "buffer": (UNKNOWN + "~~~~~~\n").encode()}])
    tab.get_by_role("button", name="Report this file").click(timeout=90000)
    tab.locator("#copy").wait_for()
    shown = tab.locator("#copytext").input_value()
    assert "Testova" not in shown and "Loyalty" not in shown and fits(tab)
    tab.get_by_label("Keep the headings").check()
    tab.locator("#wait").wait_for(state="hidden")
    shown = tab.locator("#copytext").input_value()
    assert re.search(r"^Buy,2026-\d\d-\d\d,\d{4}\.\d\d,EUR$", shown, re.M) and "Operation,Settled on,Loyalty prize,Currency" in shown and "Testova" not in shown and tab.get_by_label("Keep the headings").is_checked()
    tab.evaluate("addEventListener('copy', e => { window.got = e.clipboardData.getData('text/plain'); })")
    tab.context.route("https://github.com/**", lambda r: r.fulfill(body="form"))
    with tab.context.expect_page() as opened:
        tab.get_by_role("link", name="Copy and report").click()
    assert opened.value.url == "https://github.com/aragar/bgtax/issues/new?template=problem.yml"
    assert tab.evaluate("window.got") == f"~~~~~~~\n{shown.rstrip()}\n~~~~~~~\n" and "Copied" in tab.locator("#copied").inner_text()
    assert not tab.errors and all(m == "GET" and u.startswith(("http://127.0.0.1:", "blob:http://127.0.0.1:")) for m, u in tab.asked)
