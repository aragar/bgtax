"""The foreign tax from Revolut's profit and loss statement, next to an account statement that shows only what was left. All figures are invented."""
import io
import json
import zipfile
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import openpyxl
import pytest

import samples
from bgtax import cli, readback, recognise, screen, web, withheld, words
from bgtax.model import Dividend, Withheld
from bgtax.rates import Rates
from bgtax.readers import revolut
from bgtax.readers.pdf import UnreadableStatement, text_of
from test_page import pdf, session, state, tab  # noqa: F401

START = "Account Statement\nPeriod 01 Jan 2026 - 31 Dec 2026\nUSD Portfolio breakdown\nSymbol Company ISIN Quantity Price Value % of Portfolio\nAAA Example Company US0000TEST35 2 US$6 US$12 100%\nUSD Transactions\n02 Mar 2026 09:00:00 GMT AAA Trade - Market 2 US$5 Buy US$10 US$0 US$0\n"
END = "Revolut Securities Europe UAB\n"
ROW = "{} 2026 10:00:00 GMT {} Dividend {} US$0 US$0\n"
MARCH, JUNE = ROW.format("02 Mar", "AAA", "US$85"), ROW.format("02 Jun", "AAA", "US$34")
HEAD = "Other income & fees\nDate,Symbol,Security name,ISIN,Country,Gross amount,Withholding tax,Net Amount,Currency\n"
TAXED = "2026-03-02,AAA,Example Company,US0000TEST35,US,100,$15,$85,USD\n"
LATER = "2026-06-02,AAA,Example Company,US0000TEST35,US,40,$6,$34,USD\n"
RATES = "date,base,quote,units,rate\n" + "".join(f"2026-{day},EUR,USD,1,{rate}\n" for day, rate in (("03-02", 2), ("06-02", 4), ("12-31", 2))) + "2026-03-02,EUR,PLN,1,8\n2026-03-02,EUR,RON,1,2\n"


@pytest.fixture
def case(tmp_path):
    def make(paid=MARCH, *taxes, more=""):
        """An account statement with these dividends, and profit and loss statements with these rows."""
        (tmp_path / "rates.csv").write_text(RATES)
        pdf_text = {"r.pdf": pdf(START + paid + END)} if paid else {}
        files = pdf_text | {f"t{n}.csv": (HEAD + rows).encode() for n, rows in enumerate(taxes, 1)}
        for name, data in files.items():
            (tmp_path / name).write_bytes(data)
        listed = "".join(f'[[documents]]\ntype = "{"revolut-securities" if name == "r.pdf" else "revolut-profit-loss"}"\nfile = "{name}"\n' for name in files)
        (tmp_path / "profile.toml").write_text(f'year = 2026\nrates = "rates.csv"\nemployment = {{}}\nreliefs = {{amount = 0}}\n{listed}{more}')
        return cli.load(tmp_path, tmp_path / "profile.toml")
    return make


def dividends(case):
    return [(d.symbol, d.gross, d.tax, d.after_tax) for d in case.completed().dividends]


def asked(case):
    return [q.text for q in case.draft().questions]


def test_the_tax_of_a_dividend(case):
    """85 USD are left of 100, and 15 were withheld: 50 EUR and 7.50 EUR. 5% of 50 is 2.50, all of it covered by the foreign tax. Without the file 5% of 42.50 would be due."""
    c = case(MARCH, TAXED)
    r = c.draft()
    assert dividends(c) == [("AAA", 100, 15, False)] and not r.questions
    row, = r.dividends
    assert (row["gross"], row["foreign_tax"], row["credit"], row["due"]) == (50, D("7.5"), D("2.5"), 0)
    assert case(MARCH).draft().totals["dividend_tax_due"] == D("2.13") and "Or add Revolut's profit and loss statement as a CSV" in asked(case(MARCH))[0]
    folder, _ = c.write(c.saved.parent / "out")
    assert (folder / "Revolut_Securities_PnL_2026_8143.csv").read_bytes() == (HEAD + TAXED).encode()
    sheet = openpyxl.load_workbook(folder / "Дивиденти 2026.xlsx").active
    assert [sheet.cell(9, k).value for k in (5, 6)] == [100, 15]


@pytest.mark.parametrize("taxed, gross, tax", [
    ("400,60 PLN,340 PLN,PLN", "100", "15"),            # 60 of 400 is 15%, and 85 is 85% of 100. 340 / 8 and 85 / 2 are both 42.50 EUR
    ("395.13,59.27 PLN,335.86 PLN,PLN", "100", "15"),   # 85 * 395.13 / 335.86 = 100.0001...
    ("50,€7.50,€42.50,EUR", "100", "15"),
    ("420,63 PLN,357 PLN,PLN", "100", "15"),            # 357 / 8 = 44.625, which is 5% more than 42.50
    ("127.5,42.5 RON,85 RON,RON", "127.5", "42.5")])    # a third
def test_a_file_in_another_currency_gives_only_the_share_of_the_tax(case, taxed, gross, tax):
    c = case(MARCH, f"2026-03-02,AAA,Example Company,US0000TEST35,US,{taxed}\n")
    assert dividends(c) == [("AAA", D(gross), D(tax), False)] and not asked(c)


def test_the_smallest_amounts(case):
    """0.05 USD are 0.025 EUR, and 0.17 PLN are 0.021. That is more than 5% apart, but a cent of 0.05 USD is a lot more. 0.05 * 0.20 / 0.17 = 0.06."""
    c = case(MARCH.replace("85", "0.05"), TAXED.replace("100,$15,$85,USD", "0.20,0.03 PLN,0.17 PLN,PLN"))
    assert dividends(c) == [("AAA", D("0.06"), D("0.01"), False)]


@pytest.mark.parametrize("shown", ["340,$0,340 PLN,PLN", "85,$0,$85,USD"])
def test_a_tax_of_zero_is_asked_about(case, shown):
    """It can be $0 in any currency. Public examples have it for US shares too, so it doesn't prove that no tax was withheld."""
    rows = f"2026-03-02,CCC,Example Fund,IE000TEST012,IE,{shown}\n"
    c = case(MARCH.replace("AAA", "CCC"), rows, more='[isins]\nCCC = "IE000TEST012"\n')
    text, = asked(c)
    assert dividends(c) == [("CCC", 85, 0, True)] and "Compare this with" in text and text.endswith("say so for US shares too. If the Revolut app shows none either, enter 0.")
    screen.apply(c, c.saved.parent, {"action": ["foreign_tax"], "dividends": ["CCC|85 USD on 2026-03-02"], "value": ["0"]})
    assert dividends(c) == [("CCC", 85, 0, False)] and not asked(c)


def test_a_dividend_that_was_taken_back(case):
    """100 with 15 withheld, and three months later both came back."""
    c = case(MARCH + ROW.format("02 Jun", "AAA", "-US$85"), TAXED + "2026-06-02,AAA,Example Company,US0000TEST35,US,-100,-$15,-$85,USD\n")
    assert dividends(c) == [("AAA", 100, 15, False), ("AAA", -100, -15, False)] and not asked(c)


@pytest.mark.parametrize("paid, rows, why", [
    (MARCH, LATER, "t1.csv shows no dividend of AAA on 2026-03-02."),
    (MARCH, TAXED + TAXED.replace("100,$15,$85", "10,$1,$9"), "There is more than one dividend of AAA on 2026-03-02, so the app can't tell which tax in t1.csv belongs to which."),
    (MARCH + MARCH.replace("US$85", "US$9"), TAXED, "There is more than one dividend of AAA on 2026-03-02"),
    (MARCH, TAXED.replace("US0000TEST35", "US0000TEST43"), "t1.csv gives AAA the ISIN US0000TEST43, not US0000TEST35."),
    (MARCH, TAXED.replace("100,$15,$85", "100,$14.97,$85.03"), "t1.csv shows 85.03 USD after tax on 2026-03-02, not 85."),
    (MARCH, TAXED.replace("100,$15,$85,USD", "-400,-60 PLN,-340 PLN,PLN"), "t1.csv shows -400 PLN before tax and -60 of tax on 2026-03-02."),
    (MARCH, TAXED.replace("100,$15,$85,USD", "4,4 PLN,$0,PLN"), "t1.csv shows 4 PLN before tax and 4 of tax on 2026-03-02."),
    (MARCH, TAXED.replace("100,$15,$85", "85,$0,$85"), "t1.csv shows no tax on 2026-03-02. The app doesn't rely on that"),
    (MARCH, TAXED.replace("100,$15,$85,USD", "41,9 PLN,32 PLN,PLN"), "t1.csv shows 32 PLN after tax on 2026-03-02, and that isn't 85 USD at the rate of that day."),
    (MARCH, TAXED.replace("100,$15,$85,USD", "421.18,63.18 PLN,358 PLN,PLN"), "t1.csv shows 358.00 PLN after tax"),            # 44.75 EUR is more than 5% from 42.50
    (MARCH, TAXED.replace("100,$15,$85,USD", "378.83,56.83 PLN,322 PLN,PLN"), "t1.csv shows 322.00 PLN after tax"),            # and so is 40.25
    (MARCH, TAXED.replace("100,$15,$85,USD", "2000,300 CZK,1700 CZK,CZK"), "t1.csv shows 1700 CZK after tax on 2026-03-02, and there is no exchange rate to compare it with 85 USD."),
    (MARCH, TAXED.replace("100,$15,$85,USD", "680,340 PLN,340 PLN,PLN"), "t1.csv shows 680 PLN before tax and 340 of tax on 2026-03-02. Check it."),
    (MARCH, TAXED.replace("100,$15,$85,USD", "0,$0,$0,PLN"), "t1.csv shows 0 PLN before tax and 0 of tax on 2026-03-02.")])
def test_what_is_not_clear_is_asked_and_never_worked_out(case, paid, rows, why):
    """The dividend then counts as it is in the account statement, and the tax can be entered by hand."""
    c = case(paid, rows)
    texts = [q for q in asked(c) if q.startswith("AAA:")]
    assert len(texts) == 1 and why in texts[0] and "Enter it under [foreign_tax]" in texts[0] and "Or add Revolut's" not in texts[0]
    assert all(d[2:] == (0, True) for d in dividends(c)) and dividends(c)[0][1] == 85
    c = case(paid, rows, more='[foreign_tax]\nAAA = "15%"\n')
    assert dividends(c)[0] == ("AAA", 100, 15, False) and not [q for q in asked(c) if q.startswith("AAA:")]


def test_only_what_the_file_does_not_say_is_asked(case):
    """The dividend of March has its tax from the file. The one of June is 34, which is what is left of 40 after 15%."""
    c = case(MARCH + JUNE, TAXED)
    assert dividends(c) == [("AAA", 100, 15, False), ("AAA", 34, 0, True)]
    assert len(asked(c)) == 1 and asked(c)[0].startswith("AAA: 34 USD on 2026-06-02, after foreign tax.")
    assert dividends(case(MARCH + JUNE, TAXED, more='[foreign_tax]\nAAA = "6 USD"\n')) == [("AAA", 100, 15, False), ("AAA", 40, 6, False)]
    with pytest.raises(ValueError, match="foreign_tax, AAA: the statements on file already show this tax. Delete it"):
        case(MARCH, TAXED, more='[foreign_tax]\nAAA = "10%"\n')


def test_a_dividend_that_only_this_file_has_is_a_question(case):
    """It could be from an account whose statement is missing. It isn't added to the draft."""
    c = case(MARCH, TAXED + LATER)
    text, = asked(c)
    assert text == "No account statement of Revolut has a dividend for 34 USD from AAA on 2026-06-02. So it is not in the draft. Check if a statement is missing."
    assert dividends(c) == [("AAA", 100, 15, False)]
    rows = "".join(LATER.replace("06-02", f"06-0{n}") for n in range(1, 6))
    text, = asked(case("", rows))
    assert "on 2026-06-01; 34 USD" in text and "on 2026-06-03; and 2 more. So they are not in the draft" in text


def test_a_country_that_is_not_the_one_of_the_isin_is_asked_in_the_form(case, tmp_path):
    """Canada for an American ISIN, for both dividends of the share. The list for NAP's site waits for the answer, and nothing is left to settle after it."""
    for nothing in ("-", "", "US"):
        assert {x["country"] for x in case(MARCH + JUNE, TAXED.replace(",US,", f",{nothing},")).draft().dividends} == {"САЩ"}
    c = case(MARCH + JUNE, TAXED.replace(",US,", ",CA,"))
    r = c.draft()
    assert {x["country"] for x in (*r.dividends, *r.holdings)} == {"?"} and [q.topic for q in r.questions if q.topic == "country"] == ["country"]
    page = screen.page(c, r, tmp_path)
    assert page.count("<select name='US0000TEST35'") == 1 and "The statement names Канада." in page
    screen.apply(c, tmp_path, {"action": ["country"], "US0000TEST35": ["CA"]})
    r = c.draft()
    assert {x["country"] for x in (*r.dividends, *r.holdings)} == {"Канада"} and not [q for q in r.questions if q.topic == "country"] and all(x["entered"] for x in (*r.dividends, *r.holdings)) and r.holdings


def test_a_bulgarian_company_has_no_foreign_tax_to_enter(case, tmp_path):
    c = case(MARCH)
    screen.apply(c, tmp_path, {"action": ["country"], "company": ["US0000TEST35"], "code": ["BG"]})
    r = c.draft()
    assert not r.dividends and not r.unknown_tax and not [q for q in r.questions if q.topic == "dividend tax"] and "<h3>Foreign tax on dividends" not in screen.page(c, r, tmp_path)


def test_a_country_in_the_profile_by_symbol_and_isin(case):
    with pytest.raises(ValueError, match="countries, US0000TEST35: this share is there twice, with two countries"):
        case(MARCH, TAXED, more='[countries]\nAAA = "JP"\nUS0000TEST35 = "TW"\n')
    assert case(MARCH, TAXED, more='[countries]\nAAA = "JP"\nUS0000TEST35 = "JP"\n').draft().dividends[0]["country"] == "Япония"


def test_a_share_that_was_sold_gets_its_isin_and_name(case):
    """The account statement shows them only for shares you still have at its end. Both dividends stay one row in the form: 200 USD and 80, 85% of it is left."""
    paid = (MARCH + JUNE).replace("AAA", "CCC")
    file = (TAXED + LATER).replace("AAA", "CCC").replace("US0000TEST35", "IE000TEST012").replace(",US,", ",IE,")
    c = case(paid, file)
    row, = c.draft().dividends
    assert (row["payer"], row["country"], row["gross"], row["foreign_tax"]) == ("Example Company", "Ирландия", 60, 9) and not asked(c)          # 100 / 2 + 40 / 4, and 15 / 2 + 6 / 4
    c = case(paid, file.replace(",40,$6,$34", ",40,$5,$35"))
    row, = c.draft().dividends
    assert (row["payer"], row["gross"]) == ("Example Company", D("58.5")) and len(asked(c)) == 1                # 100 / 2 + 34 / 4
    assert "gives no ISIN for CCC" in " ".join(asked(case(paid)))
    c = case(paid, file.replace("IE000TEST012", ""))
    assert dividends(c)[0] == ("CCC", 100, 15, False) and "gives no ISIN for CCC" in " ".join(asked(c))               # a row without it doesn't answer that


def test_two_files(case):
    """The same one twice counts once. Two halves of the year count together. The same dividend in dollars and in zlotys is not clear."""
    assert dividends(case(MARCH + JUNE, TAXED, LATER)) == [("AAA", 100, 15, False), ("AAA", 40, 6, False)] and not asked(case(MARCH + JUNE, TAXED, LATER))
    c = case(MARCH, TAXED, TAXED)
    assert dividends(c) == [("AAA", 100, 15, False)] and asked(c) == ["t2.csv and t1.csv show the same trades and income for 2026, so the draft counts them once."]
    c = case(MARCH + JUNE, TAXED + LATER, LATER)
    assert dividends(c) == [("AAA", 100, 15, False), ("AAA", 40, 6, False)]
    assert asked(c) == ["t2.csv and t1.csv have rows in common, and the draft counts them once. Both files show: a dividend of 40 USD from AAA on 2026-06-02."]
    c = case(MARCH, TAXED, TAXED + LATER)                   # a row that only the files have is named once
    assert [q.split(" has a dividend for ")[1] for q in asked(c) if "has a dividend for" in q] == ["34 USD from AAA on 2026-06-02. So it is not in the draft. Check if a statement is missing."]
    four = "".join(TAXED.replace("03-02", f"03-{day}") for day in ("02", "03", "04", "05"))
    assert asked(case(MARCH, four + LATER, four))[0].endswith("2026-03-03; a dividend of 100 USD from AAA on 2026-03-04; and 1 more.")
    c = case(MARCH * 2, TAXED * 2, TAXED + LATER)           # two dividends on one day stay two
    assert "There is more than one dividend of AAA on 2026-03-02" in " ".join(asked(c)) and [d[3] for d in dividends(c)] == [True, True]
    assert "which tax in t1.csv and t2.csv belongs to which" in asked(case(MARCH, TAXED, TAXED.replace("100,$15,$85,USD", "400,60 PLN,340 PLN,PLN")))[0]


@pytest.mark.parametrize("taxed, gross", [("350,10 PLN,340 PLN,PLN", None), ("350,$10,$340,USD", None), ("360,20 PLN,340 PLN,PLN", "90.00")])
def test_a_tax_too_small_to_tell_from_another_exchange_rate(case, taxed, gross):
    """85 USD are 42.50 EUR. 350 PLN are 43.75 and 340 are 42.50, so the statement could show either. 360 PLN are 45, more than 5% away."""
    c = case(MARCH, TAXED.replace("100,$15,$85,USD", taxed))
    if gross:
        assert dividends(c) == [("AAA", D(gross), D(5), False)] and not asked(c)
    else:
        why = "t1.csv shows 340 PLN after tax on 2026-03-02. Before the tax it was 350 PLN. Both are about 85 USD, so the app can't tell if the account statement shows it before or after the tax." if "PLN" in taxed else "t1.csv shows 340 USD after tax on 2026-03-02, not 85."
        assert dividends(c) == [("AAA", 85, 0, True)] and why in " ".join(asked(c))


def test_only_dividends_without_their_tax_are_matched():
    """Another broker can pay the same dividend on the same day, with its tax in the statement. The ISIN decides if the ticker has changed."""
    paid = Dividend("AAA", "US0000TEST35", "Example Company", date(2026, 3, 2), D(85), D(0), "USD", "r", after_tax=True)
    shown = replace(paid, gross=D(200), tax=D(30), after_tax=False, platform="Interactive Brokers")
    row = Withheld("NEW", "US0000TEST35", "Example Company", date(2026, 3, 2), D(100), D(15), "USD", "t")
    (one, two), asks = withheld.matched([shown, paid], [row], Rates())
    assert one == shown and (two.gross, two.tax, two.after_tax) == (100, 15, False) and not asks
    assert withheld.matched([paid], [], Rates()) == ([paid], []) and withheld.matched([shown], [row], Rates())[1]
    (other,), _ = withheld.matched([replace(paid, isin="")], [row], Rates())
    assert other.after_tax and "shows no dividend of AAA" in other.unclear              # without the ISIN nothing says that NEW is the same share


@pytest.mark.parametrize("old, new, why", [
    ("Other income & fees", "Other income", "row 1: the app doesn't know the part 'Other income'"),
    (HEAD, TAXED, "row 1: the first line should be the name of a table"),
    (",Withholding tax", "", "doesn't know the column '', and it says 'USD'"),
    ("Withholding tax", "Tax", "doesn't know the column 'Tax'"),
    ("2026-03-02", "02/03/2026", "Date: '02/03/2026' is not a date"),
    ("$15", "â‚¬15", "Withholding tax: The amount 'â‚¬15' is not in a form the app can read"),
    ("$15", "€15", "Withholding tax: The amount '€15' is not in USD"),
    ("$15", "", "Withholding tax: The amount '' is not in a form"),
    ("$15", "-", "Withholding tax: The amount '-' is not in a form"),
    ("$15", "-$15", "don't fit together"),
    ("100,$15,$85", "100,-$15,$115", "don't fit together"),
    ("100,$15,$85", "10,$15,-$5", "don't fit together"),
    ("100,$15", '"1,100",$1015', "can be 1.100 or 1100"),
    (",USD", ",dollars", "Currency: 'dollars' is not the code of a currency"),
    ("US0000TEST35", "TEST", "ISIN: 'TEST' is not an ISIN"),
    ("2026-03-02", "2025-03-02", "shows no dividends for 2026, only rows for 2025. Download one for the whole of 2026"),
    (TAXED, "", "shows no dividends for 2026. Download"),
    (HEAD.split("\n")[1] + "\n", "", "row 2: the line with the names of the columns is missing above this row"),
    (",US,100", ",US,100,,", "doesn't know the column '', and it says '\\$85'")])
def test_what_the_public_examples_do_not_show_is_refused(old, new, why):
    text = HEAD + TAXED
    assert old in text
    with pytest.raises(UnreadableStatement, match=why):
        revolut.profit_and_loss(text.replace(old, new, 1), 2026, "t.csv")


def test_a_row_is_named_by_its_line_in_the_file():
    text = samples.text("revolut-profit-loss/01-sales-dividends-and-a-fee")
    lines = text.splitlines()
    assert ["AAA" in lines[x.row - 1] and "BBB" not in lines[x.row - 1] for x in revolut.profit_and_loss(text, 2026, "t").withheld] == [True, False]


def test_the_card_of_the_file():
    text = samples.text("revolut-profit-loss/01-sales-dividends-and-a-fee")
    c = readback.card("revolut-profit-loss", text, revolut.profit_and_loss(text, 2026, "t"), 2026)
    assert c["read"] == [("Foreign tax on 2 dividends", ["15.00 USD"])] and c["rows"] == 5 and not c["unread"]
    assert [(why, len(rows)) for why, rows in c["left"]] == [("sales, which come from the account statement", 1), ("a fee or a loss that can't be deducted", 1), ("before 2026", 1)]
    text = samples.text("revolut-profit-loss/02-in-another-currency")
    assert [why for why, _ in readback.card("revolut-profit-loss", text, revolut.profit_and_loss(text, 2026, "t"), 2026)["left"]] == ["asked about in your draft"]
    text += "2026-07-02,,,,,0,$0,0 PLN,PLN,,\n"
    r = revolut.profit_and_loss(text, 2026, "t")
    assert [(why, len(rows)) for why, rows in readback.card("revolut-profit-loss", text, r, 2026)["left"]] == [("asked about in your draft", 1), ("a row without an amount", 1)] and len([q for q in r.questions if "without a share" in q.text]) == 1
    assert words.bulgarian("a row without an amount")


def test_only_the_heading_of_the_dividends_is_needed():
    """Nothing in the other table is used."""
    text = samples.text("revolut-profit-loss/01-sales-dividends-and-a-fee")
    short = "\n".join(line for line in text.split("\n") if not line.startswith("Date acquired"))
    assert short != text and [x.gross for x in revolut.profit_and_loss(short, 2026, "t").withheld] == [x.gross for x in revolut.profit_and_loss(text, 2026, "t").withheld]


def test_the_file_is_known_by_what_is_in_it(tmp_path):
    for text in (HEAD + TAXED, samples.text("revolut-profit-loss/01-sales-dividends-and-a-fee"), samples.text("revolut-profit-loss/02-in-another-currency"), (HEAD + TAXED).replace("\n", "\r\n"), "\n" + HEAD + TAXED, "Income from Sells\n\n" + HEAD + TAXED, HEAD.replace("Date,", '"Date",') + TAXED):
        (tmp_path / "x.plain").write_bytes(text.encode())
        assert recognise.kind(text) == "revolut-profit-loss" and revolut.profit_and_loss(text_of(tmp_path / "x.plain"), 2026, "x").withheld
    for title in ("fees\n", "fees" + ";" * 8 + "\n"):
        saved = HEAD.replace("fees\n", title).replace(",", ";")
        (tmp_path / "x.csv").write_text(saved)
        assert not recognise.kind(saved) and "another program saved" in recognise.other(saved)
        with pytest.raises(UnreadableStatement, match="another program saved"):
            text_of(tmp_path / "x.csv")


def test_the_page_offers_the_file_but_never_misses_it(tmp_path):
    s = web.Session(tmp_path)
    old = lambda text: text.replace("2026", "2025")
    files = {"r.pdf": s.add("r.pdf", pdf(old(START + MARCH + END))), "t.plain": s.add("t.plain", old(HEAD + TAXED).encode())}
    assert [f["type"] for f in files.values()] == ["revolut-securities", "revolut-profit-loss"] and not files["t.plain"]["why"]
    state = {"year": 2025, "used": ["revolut"], "salary": {}, "reliefs": {"none": True}, "purchases": [], "income": [], "isins": [], "review": {}}
    ask = lambda names: s.draft(json.dumps(state | {"files": {n: files[n] for n in names}})) and [q.text for q in s.case.draft().questions]
    assert not [q for q in ask(files) if "dividend" in q or "missing" in q or "AAA" in q]
    alone = ask(["r.pdf"])
    assert not [q for q in alone if "is missing" in q] and any("Or add Revolut's profit and loss statement" in q for q in alone)
    assert any("the Account Statement for 2025 is missing" in q for q in ask(["t.plain"]))
    assert "revolut-profit-loss" in web.about(2025)["extra"] and "revolut-profit-loss" in web.about(2025)["uses"]["revolut"]["files"]
    s.draft(json.dumps(state | {"files": files}))
    names = zipfile.ZipFile(io.BytesIO(s.zip(json.dumps(state | {"files": files})))).namelist()
    assert "Revolut_Securities_PnL_2025_8141.csv" in {n.rpartition("/")[2] for n in names}               # a phone can give a CSV another ending


def test_attached_on_the_page(tab):  # noqa: F811
    """The file is named as something that can be added, with the reason. The draft then has the tax without a question about it."""
    tab.get_by_label("Income year").select_option("2025")
    old = lambda text: text.replace("2026", "2025")
    tab.locator("#statements").set_input_files([{"name": "r.pdf", "mimeType": "application/pdf", "buffer": pdf(old(START + MARCH + END))}])
    offer = tab.get_by_text("You can also add: Profit and loss statement as a CSV")
    offer.wait_for(timeout=60000)
    assert tab.get_by_text("Missing", exact=True).count() == 0 and not tab.get_by_text("It shows the foreign tax on your dividends").is_visible()
    offer.click()
    assert tab.get_by_text("It shows the foreign tax on your dividends").is_visible()
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    tab.locator("#statements").set_input_files([{"name": "t.csv", "mimeType": "text/csv", "buffer": old(HEAD + TAXED).encode()}])
    tab.get_by_text("Foreign tax on 1 dividend", exact=True).wait_for(state="attached", timeout=90000)
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    assert tab.get_by_text("All read", exact=True).count() == 2 and tab.get_by_text("Missing", exact=True).count() == offer.count() == 0
    assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
    tab.get_by_role("button", name="Next: other").click()
    tab.get_by_role("button", name="Work out the tax").click()
    tab.locator("#result h1").wait_for(timeout=60000)
    assert "15%" not in tab.locator("#result").inner_text() and "after foreign tax" not in tab.locator("#result").inner_text() and not tab.errors
