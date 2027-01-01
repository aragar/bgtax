"""Foreign tax on dividends whose statement shows only what was left after it. All figures are invented and worked out by hand in the comments."""
import json
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import openpyxl
import pytest

import samples
from bgtax import cli, screen, web, withheld
from test_page import pdf
from test_words import Texts, missing

START = "Account Statement\nPeriod 01 Jan 2026 - 31 Dec 2026\n{0} Portfolio breakdown\nSymbol Company ISIN Quantity Price Value % of Portfolio\nAAA Example Company US0000TEST35 2 US$6 US$12 50%\nBBB Example Fund IE000TEST012 2 US$6 US$12 50%\n{0} Transactions\n"
END = "Revolut Securities Europe UAB\n"
ROW = "{} 2026 10:00:00 GMT {} Dividend {} US$0 US$0\n"
PAID = START.format("USD") + ROW.format("02 Mar", "AAA", "US$51") + ROW.format("02 Jun", "AAA", "US$34") + ROW.format("02 Jun", "BBB", "US$20") + END
AAA = "AAA|51 USD on 2026-03-02, 34 USD on 2026-06-02"              # what an answer belongs to
RATES = "date,base,quote,units,rate\n" + "".join(f"2026-{day},EUR,USD,1,{rate}\n" for day, rate in (("03-02", 2), ("06-02", 4), ("12-31", 2)))


@pytest.fixture
def case(tmp_path, monkeypatch):
    def make(text=PAID, more=""):
        monkeypatch.setattr(cli, "text_of", lambda *a, **k: text)
        (tmp_path / "r.pdf").write_bytes(b"invented")
        (tmp_path / "rates.csv").write_text(RATES)
        (tmp_path / "profile.toml").write_text('year = 2026\nrates = "rates.csv"\nemployment = {}\n[[documents]]\ntype = "revolut-securities"\nfile = "r.pdf"\n' + more)
        return cli.load(tmp_path, tmp_path / "profile.toml")
    return make


def row(result, payer="Example Company"):
    return next({k: d[k] for k in ("gross", "foreign_tax", "allowed_credit", "credit", "due", "method")} for d in result.dividends if d["payer"] == payer)


def dividends(*paid):
    return cli.READERS["revolut-securities"](START.format("USD") + "".join(ROW.format("02 Mar", "AAA", f"US${p}") for p in paid) + END, 2026, "r").dividends


def asked(result):
    return [q.text for q in result.questions if q.topic == "dividend tax"]


def test_until_the_tax_is_entered_the_draft_says_that_it_is_missing(case):
    """51 / 2 + 34 / 4 = 34 EUR, and 5% of it is 1.70. For the fund 20 / 4 = 5 EUR and 0.25."""
    c = case()
    r = c.draft()
    assert r.totals["dividend_tax_due"] == D("1.95")
    assert asked(r)[0].startswith("AAA: 51 USD on 2026-03-02, 34 USD on 2026-06-02, after foreign tax. The Revolut app shows the tax")
    assert asked(r)[1].startswith("BBB: 20 USD on 2026-06-02. Compare this with")          # only for US shares it's certain that the statement shows it after tax
    folder, _ = c.write(c.saved.parent / "out")
    html = (folder / "Чернова 2026.html").read_text("utf-8")
    assert html.count("The foreign tax on AAA and BBB is not known, so the full dividend and the credit are missing in Appendix 8, part III.") == 2 and html.count("not known</td>") == 2
    sheet = openpyxl.load_workbook(folder / "Дивиденти 2026.xlsx").active
    assert [[sheet.cell(n, k).value for k in (5, 6, 9)] for n in (9, 10, 11)] == [[51, "неизвестен", None], [34, "неизвестен", None], [20, "неизвестен", None]]
    assert "не е известен: Example Company, Example Fund." in sheet.cell(6, 2).value


@pytest.mark.parametrize("says", ["15%", "15 %", "15,0%", "9 + 6 USD", "9.00 USD + 6 USD", "15% + 15%"])
def test_the_full_dividend_and_the_credit(case, says):
    """85 is left of 100: 60 with 9 withheld and 40 with 6. 60 / 2 + 40 / 4 = 40 EUR, tax 4.50 + 1.50 = 6, due 2 less a credit of 2."""
    c = case(more=f'[foreign_tax]\nAAA = "{says}"\nBBB = 0\n')
    r = c.draft()
    assert row(r) == {"gross": 40, "foreign_tax": 6, "allowed_credit": 2, "credit": 2, "due": 0, "method": "1"}
    assert row(r, "Example Fund") == {"gross": 5, "foreign_tax": 0, "allowed_credit": 0, "credit": 0, "due": D("0.25"), "method": "3"}
    assert not asked(r) and not r.unknown_tax and "not known" not in screen.page(c, r, c.saved.parent)
    folder, _ = c.write(c.saved.parent / "out")
    sheet = openpyxl.load_workbook(folder / "Дивиденти 2026.xlsx").active
    assert sorted([sheet.cell(n, k).value for k in (5, 6, 9)] for n in (9, 10, 11)) == [[20, 0, "=F11*G11"], [40, 6, "=F10*G10"], [60, 9, "=F9*G9"]] and not sheet.cell(6, 2).value


def test_dividends_with_different_foreign_tax(case):
    """Only the second had tax: 51 / 2 + 40 / 4 = 35.50 EUR and 6 / 4 = 1.50. 5% is 1.78, so 0.28 is due."""
    r = row(case(more='[foreign_tax]\nAAA = "0 + 6 USD"\n').draft())
    assert (r["gross"], r["foreign_tax"], r["due"]) == (D("35.5"), D("1.5"), D("0.28"))


def test_a_rate_gives_whole_cents():
    """0.46 / 0.9 = 0.511, and a broker pays in cents: 0.51 with 0.05 withheld."""
    d, = dividends("0.46")
    assert withheld.entered([d], {"AAA": "10%"}, {}) == [replace(d, gross=D("0.51"), tax=D("0.05"), after_tax=False)]


def test_a_dividend_that_was_taken_back(case):
    """Paid and taken back later at another rate: 100 / 2 - 100 / 4 = 25, tax 15 / 2 - 15 / 4 = 3.75. The other way round nothing is due, and nothing is credited."""
    text = lambda first, second: START.format("USD") + ROW.format("02 Mar", "AAA", first) + ROW.format("02 Jun", "AAA", second) + END
    for says in ("15%", "15 + 15 USD"):
        r = row(case(text("US$85", "-US$85"), f'[foreign_tax]\nAAA = "{says}"\n').draft())
        assert (r["gross"], r["foreign_tax"], r["credit"], r["due"]) == (25, D("3.75"), D("1.25"), 0)
        r = row(case(text("-US$85", "US$85"), f'[foreign_tax]\nAAA = "{says}"\n').draft())
        assert (r["gross"], r["foreign_tax"], r["credit"], r["due"]) == (-25, D("-3.75"), 0, 0)


@pytest.mark.parametrize("says,why", [
    ("", "enter a rate"), ("ten", "enter a rate"), ("-1 USD", "enter a rate"), ("1,234 + 1 USD", "enter a rate"), ("1.2.3%", "enter a rate"), ("nan", "enter a rate"), ("10%+", "enter a rate"),
    ("15 USD", "an amount for each of the 2 dividends"), ("1 + 2 + 3 USD", "an amount for each of the 2 dividends"), ("9 + 6", "is 9 an amount or a rate"), ("9 + 6 EUR", "is in USD, not in EUR"),
    ("50%", "half of the dividend"), ("9 + 6%", "is 9 an amount or a rate"), ("51 + 1 USD", "half of the dividend"), ("1 + 34 USD", "half of the dividend")])
def test_what_can_not_be_right_is_refused(case, says, why):
    c = case()
    with pytest.raises(ValueError, match=f"Foreign tax of AAA: .*{why}"):
        screen.apply(c, c.saved.parent, {"action": ["foreign_tax"], "dividends": [AAA], "value": [says]})
    assert not c.review["foreign_tax"] and not c.saved.exists()
    with pytest.raises(ValueError, match=f"Foreign tax of AAA: .*{why}"):
        case(more=f'[foreign_tax]\nAAA = "{says}"\n')


def test_a_symbol_without_such_dividends_is_refused(case):
    with pytest.raises(ValueError, match="foreign_tax, US0000TEST35: no statement"):
        case(more='[foreign_tax]\nUS0000TEST35 = "10%"\nAAA = "10%"\n')


def test_dividends_in_two_currencies(case):
    """51 USD + 9 and 34 USD + 6 as before, and 9 EUR + 1: 40 + 10 EUR."""
    text = PAID.replace(END, "EUR Transactions\n" + ROW.format("02 Mar", "AAA", "€9").replace("US$0", "€0") + END)
    for says in ("1 EUR + 9 + 6 USD", "10% + 15% + 15%"):
        assert row(case(text, f'[foreign_tax]\nAAA = "{says}"\n').draft())["gross"] == 50


def test_entering_it_on_the_review_screen(case):
    c = case()
    page = lambda: screen.page(c, c.draft(), c.saved.parent)
    send = lambda key, value: screen.apply(c, c.saved.parent, {"action": ["foreign_tax"], "dividends": [key], "value": [value]})
    before = page()
    assert "The tax on dividends can be too high." in before and f"value='{AAA}'" in before and "No tax was withheld outside the USA" not in before
    assert "placeholder='10%, 1.50 + 2.10 USD or 0'" in before and "placeholder='10%, 1.50 USD or 0'" in before
    assert before.count("placeholder='Note") == before.count("value=settle")          # it can't be settled without an answer
    assert send(AAA, " 15% ") == "Saved. AAA: 100.00 USD before tax, with 15.00 USD withheld."
    after = page()
    assert row(c.draft())["credit"] == 2 and "The foreign tax on BBB is not known" in after
    assert re.search(r"<b translate=no>AAA</b> 100.00 USD before tax, with 15.00 USD withheld<form.*?value='15%'", after)
    assert send("BBB|20 USD on 2026-06-02", "0") == "Saved. BBB: 20 USD, without foreign tax."
    assert row(c.draft())["credit"] == 2 and "<b translate=no>BBB</b> 20 USD, without foreign tax" in page() and not asked(c.draft())
    with pytest.raises(ValueError, match="not understood"):
        send("CCC|1 USD", "0")
    assert row(case().draft())["credit"] == 2 == row(case(more='[foreign_tax]\nAAA = "0"\n').draft())["credit"]       # kept for the next run, and newer than the profile
    changed = case(PAID.replace("US$34", "US$35")).draft()                        # the answer was about other dividends
    assert len(asked(changed)) == 1 and "35 USD" in asked(changed)[0]


def group(c):
    """What the review screen asks about the foreign tax on dividends."""
    (its,) = [x for x in screen.page(c, c.draft(), c.saved.parent).split("<details class=group>") if x.startswith("<summary><h3>Foreign tax on dividends</h3><span class=count>")]
    return its


def test_the_screen_asks_once_for_all_dividends_of_a_kind(case):
    """Three US shares and a fund: two short questions, and under each the dividends with a field for each share. Where to find the tax is in a closed line."""
    own = START.replace("BBB Example", "CCC Third Company US0000TEST43 2 US$6 US$12 50%\nBBB Example").format("USD") + ROW.format("02 Mar", "AAA", "US$51") + ROW.format("02 Jun", "BBB", "US$20") + ROW.format("02 Jun", "AAA", "US$34") + ROW.format("02 Mar", "CCC", "US$8.50") + END
    html = group(case(own))
    assert html.count("How much foreign tax was withheld? The statement shows only what was left.") == 1 == html.count("Was foreign tax withheld?") and html.count("<summary>Where to find it</summary>") == 2
    assert html.index("How much") < html.index(">AAA<") < html.index(">CCC<") < html.index("Was foreign tax") < html.index(">BBB<")
    assert "<b translate=no>AAA</b> <small><span translate=no>r.pdf</span></small><br><span class=day>51 USD on 2026-03-02</span>, <span class=day>34 USD on 2026-06-02</span><form" in html
    assert html.count("name=value") == 3 and html.count(" profit and loss statement as a CSV, which has the tax.") == 2 and "profile" not in html and "still asks" not in html
    assert not missing(x for x in Texts(html).found if x not in (",", "3"))


def test_why_the_app_still_asks_next_to_a_file_with_the_tax(case):
    """The file has no dividend of AAA on these days. So it doesn't help to add that file, and the draft and the screen say why."""
    c = case()
    c.records.dividends = [replace(d, unclear="pl.csv shows no dividend of AAA on 2026-03-02.") if d.symbol == "AAA" else d for d in c.records.dividends]
    html = group(c)
    first, second = html.split("Was foreign tax withheld?")
    assert "<summary>Why the app still asks</summary><p><small>pl.csv shows no dividend of AAA on 2026-03-02.</small>" in first and "Or add" not in first and "still asks" not in second and "Or add" in second


def test_a_file_that_shows_no_foreign_tax(case):
    """It has a place for the tax, so the app names the platform to compare with, and no other file."""
    c = case()
    c.records.dividends = [replace(d, says_none=True, platform="eToro" if d.symbol == "AAA" else "Trading 212") for d in c.records.dividends]
    html = group(c)
    assert html.count("Was foreign tax withheld? The file shows none.") == 2 and "Or add" not in html and "How much" not in html
    for platform in ("eToro", "Trading 212"):
        assert html.count(f"Compare this with the {platform} app. If some was withheld, enter it. If there was none, enter 0.") == 1
    assert not missing(x for x in Texts(html).found if x not in (",", "2"))


def test_one_button_for_the_funds_that_paid_no_foreign_tax(case):
    """Not for the US share, and not for one whose country isn't known."""
    more = lambda symbol: ROW.format("02 Jun", symbol, "US$20")
    c = case(PAID.replace("BBB Example Fund IE000TEST012 2 US$6 US$12 50%\n", "BBB Example Fund IE000TEST012 2 US$6 US$12 20%\nCCC Example Fund LU0000TEST01 2 US$6 US$12 20%\n").replace(END, more("CCC") + more("DDD") + END))
    assert "No tax was withheld outside the USA" in screen.page(c, c.draft(), c.saved.parent)
    said = screen.apply(c, c.saved.parent, {"action": ["foreign_tax"], "dividends": ["elsewhere"], "value": ["0"]})
    assert said == "Saved. BBB: 20 USD, without foreign tax; CCC: 20 USD, without foreign tax."
    assert [x[:4] for x in asked(c.draft())] == ["AAA:", "DDD:"] and "outside the USA" not in screen.page(c, c.draft(), c.saved.parent)


def test_an_answer_counts_only_for_the_same_dividends():
    """The order of the files doesn't matter. Three dividends with the same sum as one are asked about again."""
    one, two = (replace(d, paid=date(2026, m, 2)) for d, m in zip(dividends(51, 34), (3, 6)))
    for order in ([one, two], [two, one]):
        assert {d.paid.month: d.tax for d in withheld.entered(order, {}, {AAA: "9 + 6 USD"})} == {3: 9, 6: 6}
    paid = dividends(85)
    (symbol, key), = withheld.left(paid)
    again = dividends(85, -85, 85)
    assert withheld.entered(paid, {}, {f"{symbol}|{key}": "15 USD"})[0].tax == 15 and withheld.entered(again, {}, {f"{symbol}|{key}": "15 USD"}) == again


def test_entering_it_on_the_page(tmp_path):
    s, text = web.Session(tmp_path), PAID.replace("2026", "2025")
    files = {"r.pdf": s.add("r.pdf", pdf(text))}
    asked = {"year": 2025, "used": ["revolut"], "files": files, "salary": {}, "purchases": [], "income": [], "isins": [], "review": {}}
    html = s.draft(json.dumps(asked))["html"]
    assert "The tax on dividends can be too high." in html and "The Revolut app shows the tax in the details of each dividend." in html and "profile" not in html
    review = s.act(json.dumps({"action": "foreign_tax", "dividends": AAA.replace("2026", "2025"), "value": "15%"}))["review"]
    assert review["foreign_tax"] == {AAA.replace("2026", "2025"): "15%"}
    s.draft(json.dumps(asked | {"review": review}))                               # answers that were saved and opened again
    assert row(s.case.draft())["credit"] == row(s.case.draft())["allowed_credit"] > 0


def test_a_statement_that_shows_the_tax_is_left_alone():
    d = cli.READERS["ibkr-activity"](samples.text("ibkr-activity/" + next(n for k, n in (x[0].split("/") for x in samples.layouts()) if k == "ibkr-activity")), 2026, "a").dividends
    assert not any(x.after_tax for x in d) and withheld.entered(d, {}, {f"{x.symbol}|{x.gross} {x.currency} on {x.paid}": "10%" for x in d}) == d
