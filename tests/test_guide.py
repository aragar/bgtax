"""How to fill in NAP's form: each figure in its own field, worked out by hand, and nothing to type while a question can still change it."""
import os
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from openpyxl import load_workbook

from bgtax import guide, workbooks
from bgtax.engine import Engine, load_rules, sale_id
from bgtax.guide import OPEN, SUM, TICK, TYPE, YOURS, Fill
from bgtax.model import Dividend, Gain, Holding, Income, Lot, Question, Records, Trade
from test_engine import RATES
from test_words import missing

DAY = date(2026, 5, 4)
SOURCE = Path(guide.__file__).parent


def bought(symbol, on, quantity, amount):
    return Lot(symbol, on, D(quantity), D(amount), "EUR", "old")


def sold(symbol, quantity, amount, isin):
    return Trade("Interactive Brokers", symbol, "stock", DAY, DAY, "NYSE", D(-quantity), D(amount), "EUR", "trades.pdf", isin, 0, False, "COMMON")


def records(**more):
    return Records(**dict(
        # EXMO cost 10350 / 30 = 345 each, so 10 of them 3450 and the gain is 4250 - 3450 = 800. EXFO: 450 - 600 = -150
        trades=[sold("EXMO", 10, 4250, "US0000TEST01"), sold("EXFO", 10, 450, "US0000TEST02")],
        lots=[bought("EXMO", date(2024, 2, 1), 30, 10350), bought("EXFO", date(2024, 3, 1), 10, 600), bought("EXFU", date(2025, 3, 7), "12.5", "1312.5")],
        income=[Income("Lendermarket", "603", D("212.40"), "EUR", "loans.pdf"), Income("iuvo", "606", D("18.05"), "EUR", "iuvo.pdf")],
        dividends=[Dividend("EXMO", "US0000TEST01", "Example Motors", DAY, D("120"), D("12"), "EUR", "activity.pdf"),
                   Dividend("EXFU", "IE000TEST001", "Example World Fund", DAY, D("31.50"), D(0), "EUR", "activity.pdf")],
        holdings=[Holding("EXMO", "US0000TEST01", "Example Motors", D(20), "EUR", "activity.pdf"), Holding("EXFU", "IE000TEST001", "Example World Fund", D("12.5"), "EUR", "activity.pdf", True)]) | more)


def draft(year=2026, employment={"taxable": "21000", "tax_withheld": "2100"}, asks=(), more={}, **options):  # noqa: B006
    """A return whose questions are all settled, except `asks`."""
    its = records(**more)
    its.trades = [replace(t, traded=t.traded.replace(year=year), settled=t.settled.replace(year=year)) for t in its.trades]
    its.dividends = [replace(d, paid=d.paid.replace(year=year)) for d in its.dividends]
    result = Engine(load_rules(year), RATES, employment=employment, **options).run(its)
    result.questions = [q for q in result.questions if q.topic in asks]
    return result


def shown(result, year=2026):
    """{page: {(table, row): what stands in the fields that aren't words of the form}}."""
    out = {}
    for page in guide.pages(result, load_rules(year)):
        for n, table in enumerate(page.tables):
            for i, row in enumerate(table.rows):
                out.setdefault(page.key, {})[n, i] = [(c.value, c.how) for c in (guide._cell(x)[0] for x in row) if isinstance(c, Fill)]
    return out


def test_every_figure_is_in_its_own_field():
    pages = shown(draft())
    assert [*pages] == ["ticks", "1", "5", "6", "8", "total"]
    assert pages["ticks"] == {(0, n): [("X", TICK)] for n in range(4)}
    assert pages["1"][0, 0] == [("", YOURS)] * 4 and pages["1"][1, 0] == pages["1"][1, 1] == pages["1"][1, 2] == [("", YOURS)]        # only the sums were typed in
    assert pages["1"][1, 3] == pages["1"][1, 4] == [("21000.00", SUM)] and pages["1"][2, 0] == [("2100.00", TYPE)]
    assert pages["5"] == {
        (0, 0): [("4700.00", TYPE), ("4050.00", TYPE), ("800.00", TYPE), ("150.00", TYPE)],     # 4250 + 450, 3450 + 600
        (0, 1): [("800.00", SUM), ("150.00", SUM)],
        (0, 2): [("650.00", SUM)], (0, 3): [("65.00", SUM)], (0, 4): [("585.00", SUM)],         # 10% of 650 for costs
        (1, 0): [("585.00", SUM)], (1, 1): [("585.00", SUM)]}
    assert pages["6"] == {(0, 0): [("212.40", TYPE)], (0, 1): [("18.05", TYPE)], (1, 0): [("212.40", TYPE)], (1, 1): [("18.05", TYPE)], (1, 2): [("230.45", SUM)], (1, 3): [("230.45", SUM)]}
    typed = lambda *values: [(v, TYPE) for v in values]
    assert pages["8"] == {
        (0, 0): typed("САЩ", "20", "01.02.2024", "6900.00", "6900.00"),                          # 20 of 345
        (0, 1): typed("Ирландия", "12.5", "07.03.2025", "1312.50", "1312.50"),
        (1, 0): typed("Example Motors", "САЩ", "8143", "1", "120.00", "12.00", "6.00", "6.00", "0.00"),     # 5% is 6, and more than that was paid abroad
        (1, 1): typed("Example World Fund", "Ирландия", "8143", "3", "31.50", "1.58"),            # 5% of 31.50 is 1.575
        (1, 2): [("1.58", SUM)]}
    assert [v for (v, how), in pages["total"].values()] == [
        "21815.45", "0.00", "21815.45", "2181.55",      # 21000 + 585 + 230.45, and 10% of it
        "0.00", "2100.00", "81.55", "81.55", "4.08", "77"]      # 5% of 81.55 is 4.08, and 77.47 is written as 77
    assert {how for (_, how), in pages["total"].values()} == {SUM}


def test_the_columns_are_those_of_the_form():
    """A figure one column too far would be a wrong return. The numbers are the form's own."""
    for page in guide.pages(draft(), load_rules(2026)):
        for t in page.tables:
            assert not t.numbers or len(t.numbers) == len(t.heads)
            assert all(sum(guide._cell(c)[1] for c in row) == len(t.heads) for row in t.rows), t.title
    of = {p.key: p for p in guide.pages(draft(), load_rules(2026))}
    first = of["8"].tables[1]
    assert dict(zip(first.numbers, [guide._cell(c)[0].value if isinstance(guide._cell(c)[0], Fill) else c for c in first.rows[0]])) == {
        "1": "1", "2": "Example Motors", "3": "САЩ", "4": "8143", "5": "1", "6": "120.00", "7": "", "8": "", "9": "12.00", "10": "6.00", "11": "6.00", "12": "0.00"}


@pytest.mark.parametrize("topic, open_pages", [
    ("market", {"5", "total"}), ("dividend missing", {"8"}), ("accrued_interest", {"6", "total"}), ("loan prices", {"5", "6", "total"}), ("reliefs", {"1", "total"}), ("dividend kind", {"5", "6", "8", "total"}),
    ("missing purchase", {"5", "8", "total"}), ("loans_given", set()), ("something new", {"1", "5", "6", "8", "total"})])
def test_a_figure_waits_for_the_questions_that_can_change_it(topic, open_pages):
    result = draft()
    result.questions = [Question(topic, "Which one?")]
    found = shown(result)
    pages = {p.key: p for p in guide.pages(result, load_rules(2026))}
    assert {k for k, p in pages.items() if p.open} - {"ticks"} == open_pages
    for key in open_pages - {"8"}:
        assert not {how for row in found[key].values() for _, how in row} & {TYPE, SUM}, key
    html = guide.body(result, load_rules(2026))
    assert "1 question is still open" in html and html.count("<span class=wait>Not ready</span>") == sum(p.open for p in pages.values())
    assert ("Pay by 30 April 2027: 81 EUR of income tax, or 77 if you file online and pay it by 31 March. And 1.58 EUR of tax on dividends." in html) == (not open_pages)


def test_an_appendix_that_a_question_can_take_away_is_not_ticked_yet():
    result = draft()
    result.questions = [Question("market", ""), Question("dividend missing", "")]
    assert [how for (_, how), in shown(result)["ticks"].values()] == [TICK, OPEN, TICK, TICK]     # you own shares abroad, so 8 is needed in any case


def test_every_topic_in_the_table_is_one_that_the_app_asks():
    """A topic with another name would block nothing. One that the table lacks blocks everything."""
    text = "".join(p.read_text("utf-8") for p in SOURCE.rglob("*.py") if p.name != "guide.py")
    asked = {*re.findall(r'(?:Question|ask)\("([^"]+)"', text), *re.findall(r'TOPIC(?:, NONE)? = .*?"([^"]+)"(?:, "none")?$', text, re.M)}
    assert not {*guide.TOPICS} - asked


def test_a_dividend_without_its_foreign_tax_is_not_typed_yet():
    more = dict(dividends=[Dividend("EXEN", "US0000TEST03", "Example Energy", DAY, D("45"), D(0), "EUR", "revolut.pdf", after_tax=True), *records().dividends[1:]])
    pages = shown(draft(more=more, asks=("dividend tax",)))
    assert pages["8"][1, 0] == [("Example Energy", TYPE), ("САЩ", TYPE), ("8143", TYPE), *[(x, OPEN) for x in ("3", "45.00", "0.00", "0.00", "0.00", "2.25")]]
    assert [how for _, how in pages["8"][1, 1]] == [TYPE] * 6 and pages["8"][1, 2] == [("3.83", OPEN)]       # the other row is ready, the sum isn't
    assert {how for (_, how), in pages["total"].values()} == {SUM}                                            # this tax isn't in Part IV
    html = guide.body(draft(more=more), load_rules(2026))
    assert "Example Energy: your documents show only what was left after foreign tax" in html
    assert "Pay by 30 April 2027: 81 EUR of income tax, or 77 if you file online and pay it by 31 March. And the tax on dividends, when it&#x27;s known." in html


def test_a_country_that_nobody_knows_is_not_typed():
    pages = shown(draft(more=dict(holdings=[Holding("EXMO", "", "Example Motors", D(20), "EUR", "activity.pdf")], dividends=[])))
    assert [how for _, how in pages["8"][0, 0]] == [OPEN] + [TYPE] * 4


def test_loans_whose_prices_are_not_known():
    """The platform shows gains and losses only. The form asks for the prices, so nobody is told to type the gains as a price."""
    gains = [Gain("iuvo", D("12.10"), D("3.20"), "EUR", "iuvo.pdf")]
    result = draft(more=dict(gains=gains))
    assert shown(result)["5"][0, 0] == [("", YOURS), ("", YOURS), ("812.10", TYPE), ("153.20", TYPE)]
    note, = guide.pages(result, load_rules(2026))[2].tables[0].notes
    assert "iuvo shows only the gains and losses" in note and note.endswith("sold for 4700.00, bought for 4050.00.")
    alone = draft(more=dict(gains=gains, trades=[], lots=[], holdings=[]))
    assert "Then add your shares" not in guide.pages(alone, load_rules(2026))[2].tables[0].notes[0]


def test_tax_paid_abroad_on_interest():
    """Appendix 9: 200 of interest from Latvia with 20 of tax. The Bulgarian tax on it is also 20, so all of it counts."""
    more = dict(income=[Income("Mintos", "603", D(200), "EUR", "mintos.pdf", country="LV", tax=D(20), taxed=D(200))], trades=[], lots=[], dividends=[], holdings=[])
    result = draft(more=more)
    pages = shown(result)
    assert pages["9"][0, 0] == [(v, TYPE) for v in ("Латвия", "603", "200.00", "20.00", "20.00", "20.00")]
    assert [v for (v, _), in pages["total"].values()] == ["21200.00", "0.00", "21200.00", "2120.00", "0.00", "2120.00", "0.00"]        # 2100 withheld and 20 abroad
    assert "rows 9 to 12 stay empty" in guide.body(result, load_rules(2026))
    # with reliefs there is less Bulgarian tax than was paid abroad. The form doesn't say what to write
    less = draft(more=more, employment={}, reliefs={"amount": "150"})
    assert [how for (_, how), in shown(less)["total"].values()] == [SUM] * 5 + [OPEN] * 2 and "so ask NAP" in guide.body(less, load_rules(2026))


def test_money_back():
    pages = shown(draft(employment={"taxable": "21000", "tax_withheld": "2300"}))
    assert [v for (v, _), in pages["total"].values()][5:] == ["2300.00", "-118.45", "118"]       # 2181.55 - 2300
    page = guide.pages(draft(employment={"taxable": "21000", "tax_withheld": "2300"}), load_rules(2026))[-1]
    assert [row[2] for row in page.tables[0].rows][-1] == "4012" and page.yours[1:] == ["Pay by 30 April 2027: 1.58 EUR of tax on dividends."]


def test_reliefs():
    result = draft(reliefs={"amount": "1000", "paid_without_cash": True})
    page = next(p for p in guide.pages(result, load_rules(2026)) if p.key == "10")
    assert shown(result)["10"] == {(0, 0): [("1000.00", SUM)]} and ["from your own papers" in page.yours[0], "used a relief in full" in page.yours[1], page.yours[2]] == [True, True, "Part X, for paying without cash."]
    assert [v for (v, _), in shown(result)["total"].values()][:5] == ["21815.45", "1000.00", "20815.45", "2081.55", "20.82"]


def test_your_own_health_contributions():
    """Sales: 585 less 20 and 15 is 550. Other income: 230.45 less 30.45 is 200. With the salary of 21,000 that is 21,750."""
    result = draft(own_health=dict(sales_advance="20", sales_final="15", income_final="30.45"))
    sales, income = (next(p for p in guide.pages(result, load_rules(2026)) if p.key == key) for key in "56")
    rows = lambda page: [(row[0], row[-1].value, row[-1].how) for row in page.tables[1].rows]
    assert rows(sales) == [("1", "585.00", SUM), ("2", "20.00", TYPE), ("3", "15.00", TYPE), ("4", "550.00", SUM)]
    assert rows(income)[2:] == [("2", "230.45", SUM), ("4", "30.45", TYPE), ("5", "200.00", SUM)]
    assert "авансово" in sales.tables[1].rows[1][1] and "Окончателни" in sales.tables[1].rows[2][1] and "Окончателни" in income.tables[1].rows[3][1][0]
    assert not [x for page in (sales, income) for x in page.yours if "health" in x] and [x for p in guide.pages(draft(), load_rules(2026)) for x in p.yours if "health contributions that you owe" in x]
    assert shown(result)["total"][0, 0] == [("21750.00", SUM)]


def test_your_own_health_contributions_above_the_income():
    """The form of 2025 says: „Облагаемият доход и годишната данъчна основа могат да бъдат само положителна величина или 0.“ So 585 less 700 is 0, and the page says why."""
    for own, key, last in ((dict(sales_final="700"), "5", "4"), (dict(income_final="700"), "6", "5")):
        page = next(p for p in guide.pages(draft(own_health=own), load_rules(2026)) if p.key == key)
        assert (page.tables[1].rows[-2][-1].value, page.tables[1].rows[-1][0], page.tables[1].rows[-1][-1].value) == ("700.00", last, "0.00")
        assert [x for x in page.tables[1].notes if x.startswith(f"Row {last} is 0")]
    assert not [x for p in guide.pages(draft(own_health=dict(sales_final="585")), load_rules(2026)) if p.key == "5" for x in p.tables[1].notes]


def test_a_question_about_one_part_leaves_the_other_ready():
    """The contributions are more than the income of one part. The question is about that part alone."""
    for own, open_, ready in ((dict(sales_final="700"), "5", "6"), (dict(income_final="700"), "6", "5")):
        found = {p.key: p.tables[1].rows[-1][-1].how for p in guide.pages(draft(asks=("own health, sales", "own health, income"), own_health=own), load_rules(2026)) if p.key in "56"}
        assert (found[open_], found[ready]) == (OPEN, SUM)


def test_your_own_health_contributions_and_tax_paid_abroad():
    """The form's columns 5 to 7 weren't compared with the app, so with contributions the guide leaves them to you."""
    more = dict(income=[Income("P2P", "603", D(100), "EUR", "p", tax=D(10), taxed=D(100), country="LV")])
    page = lambda **own: next(p for p in guide.pages(draft(more=more, own_health=own), load_rules(2026)) if p.key == "9")
    assert page().tables[0].heads[2] == "Columns 4 and 7: income" and len(page().yours) == 1
    with_it = page(income_final="10")
    assert with_it.tables[0].heads[2] == "Column 4: income" and with_it.yours[0].startswith("Columns 5 to 7") and with_it.tables[0].rows[0][4].value == "9.00"


def test_salary_from_certificates():
    result = draft()
    result.certificates = [dict(employer="123456789", income=D(15000), paid=D(1000), inside=False), dict(employer="", income=D(8000), paid=D(1000), inside=False)]
    first, second, income, paid, abroad, *_ = shown(result)["1"].values()
    assert first == [("123456789", TYPE), ("101", TYPE), ("15000.00", TYPE)] and second == [("101", TYPE), ("8000.00", TYPE)]
    assert income == [("23000.00", TYPE)] and paid == abroad == [("", YOURS)]          # the certificate has two columns for them, and the app only their sum
    page = guide.pages(result, load_rules(2026))[1]
    assert page.tables[1].notes == ["Row 2 is column 6 of your certificates, and row 5 is column 8, what was paid abroad. Together they are 2000.00."]
    assert page.yours == ["The name of each employer, and the number that is empty here."]


@pytest.mark.parametrize("topic, says", [("fund units", "Fund units that you owned"), ("holding", "Shares that the app left out")])
@pytest.mark.parametrize("settled", [False, True])
def test_what_the_list_of_shares_lacks_stays_visible(topic, says, settled):
    """Settling a question is only a note. The app still doesn't list these, so the person has to."""
    for more in ({}, dict(trades=[], lots=[], dividends=[], holdings=[])):
        result = draft(more=more)
        result.questions, result.settled = ([], [(Question(topic, ""), "ok")]) if settled else ([Question(topic, "")], [])
        page = next(p for p in guide.pages(result, load_rules(2026)) if p.key == "8")
        assert shown(result)["8"][0, 2 if not more else 0] == [("", YOURS)] * 5 and page.yours[0].startswith(says)
        tick, = [row[2].how for row in guide.pages(result, load_rules(2026))[0].tables[0].rows if row[0] == "8"]
        assert tick == (YOURS if more else TICK if settled or topic == "fund units" else OPEN)
    assert "8" not in shown(draft(more=more))


def test_the_payer_of_flexible_cash_is_the_fund_so_you_write_its_name():
    result = draft(more=dict(trades=[], lots=[], dividends=[], holdings=[], income=[Income("Revolut Flexible Cash", "fund", D(400), "EUR", "f.pdf", isin="IE000TEST012")]))
    assert shown(result)["8"][0, 0] == [("", YOURS)] + [(v, TYPE) for v in ("Ирландия", "8143", "3", "400.00", "20.00")]                 # 5% of 400
    page = next(p for p in guide.pages(result, load_rules(2026)) if p.key == "8")
    assert "the form asks who paid the income" in page.tables[0].notes[0] and not any("Flexible Cash" in n for p in guide.pages(draft(), load_rules(2026)) for t in p.tables for n in t.notes)
    # In another currency the rate is a question, so nothing of it is typed yet
    result.questions = [Question("dividend rate", "")]
    assert {how for _, how in shown(result)["8"][0, 0]} == {YOURS, OPEN}


def test_no_figure_outside_the_tables_while_a_question_can_change_it():
    result = draft(more=dict(gains=[Gain("iuvo", D("12.10"), D("3.20"), "EUR", "iuvo.pdf")]), reliefs={"amount": "1000"}, employment={"taxable": "21000", "tax_withheld": "1000"})
    result.certificates = [dict(employer="123456789", income=D(23000), paid=D(2000), base=D(21000), tax=D(1000), source="c.pdf", inside=False)]
    figures = {"1": "2000.00", "5": "4700.00", "total": "write "}
    said = lambda key: " ".join(x for p in guide.pages(result, load_rules(2026)) if p.key == key for x in [*p.yours, *(n for t in p.tables for n in t.notes)])
    assert all(x in said(key) for key, x in figures.items()) and "Pay by" in said("total")
    result.questions = [Question("something new", "")]
    assert not re.search(r"\d\d\.\d\d", " ".join(map(said, ("1", "5", "8", "10", "total")))) and "write row 9 without the cents in row 11" in said("total")
    assert shown(result)["10"][0, 0] == [("1000.00", OPEN)]
    assert "Pay by 30 April 2027: the income tax, when it's known. And the tax on dividends, when it's known." in said("total")
    result.questions = [Question("market", "")]             # what is known isn't all that is to be paid
    assert "Pay by 30 April 2027: the income tax, when it's known. And 1.58 EUR of tax on dividends." in said("total")
    result.questions = [Question("something new", "")]
    assert "data-done" not in guide.body(result, load_rules(2026)).replace("data-done=ticks", "")         # what isn't ready can't be ticked off


def test_the_papers_for_tax_paid_abroad():
    papers = lambda **more: any("prove the tax in column 9" in y for p in guide.pages(draft(more=more), load_rules(2026)) for y in p.yours)
    assert papers() and not papers(dividends=records().dividends[1:])
    assert not papers(dividends=[Dividend("EXJP", "JP0000TEST01", "Example Japan", DAY, D(100), D(15), "EUR", "a.pdf")])         # the treaty gives no credit, so column 9 is empty


def test_a_dividend_that_was_taken_back_has_no_row():
    twice = [Dividend("EXMO", "US0000TEST01", "Example Motors", DAY, D(x), D(y), "EUR", "a.pdf") for x, y in ((120, 12), (-120, -12))]
    pages = shown(draft(more=dict(dividends=[*twice, *records().dividends[1:]])))
    assert [v for v, _ in pages["8"][1, 0]][:1] == ["Example World Fund"] and (1, 2) not in pages["8"]
    assert "8" not in shown(draft(more=dict(dividends=twice, trades=[], lots=[], holdings=[])))


def test_nothing_to_declare():
    result = draft(employment={}, more=dict(trades=[], lots=[], income=[], dividends=[], holdings=[]))
    assert [*shown(result)] == ["total"] and "Part III" in guide.body(result, load_rules(2026))


def test_a_year_in_leva_is_paid_in_euro():
    trade = replace(sold("EXMO", 10, 4250, "US0000TEST01"), traded=date(2025, 5, 5), settled=date(2025, 5, 5))
    page = guide.pages(draft(2025, more=dict(trades=[trade], income=[], dividends=[], holdings=[])), load_rules(2025))[-1]
    assert page.yours[-1].endswith("You pay in euro, 1 for 1.95583 leva.") and "BGN of income tax" in page.yours[-1] and "30 April 2026" in page.yours[-1]


def test_only_for_a_form_that_somebody_compared():
    old, rules = draft(2024), load_rules(2024)
    assert not guide.there(rules) and "nobody has compared it" in guide.body(old, rules) and "<table" not in guide.body(old, rules)
    rules = load_rules(2026)
    assert guide.there(rules) and guide.there(rules, "example") and not guide.there(rules, "preliminary")
    assert "Make the draft again in January" in guide.body(draft(), rules, "preliminary") and "<table" not in guide.body(draft(), rules, "preliminary")


def test_an_appendix_from_the_form_of_the_year_before_says_so():
    made, rules = draft(reliefs={"amount": "1000"}), load_rules(2026)
    assert "This is the form for" not in guide.body(made, rules)
    html = guide.body(made, rules | {"guide_older": ["10"]})
    assert {"Appendix 1", "Appendix 6", "Appendix 10"} <= set(re.findall(r"<h2>(Appendix \d+)</h2>", html))
    assert re.findall(r"This is the form for 2025. Nobody has compared it with (Appendix \d+) for 2026 yet", html) == ["Appendix 10"] and html.count("<small>From the form for 2025</small>") == 1
    assert "This is the form for" not in guide.body(draft(2025), load_rules(2025))


def test_a_relief_that_the_employer_used_in_full_is_ticked():
    says = "If your main employer already used a relief in full, tick it in the table at the top"
    assert says in guide.body(draft(reliefs={"amount": "1000"}), load_rules(2026))
    assert says not in guide.body(draft(reliefs={"amount": "0", "paid_without_cash": True}), load_rules(2026))         # that one is only in the return
    assert says not in guide.body(draft(2025, reliefs={"amount": "1000"}), load_rules(2025))                            # nobody has compared that table for 2025


def test_a_name_in_a_statement_stays_text():
    more = dict(dividends=[Dividend("EXMO", "US0000TEST01", "Ex'><script>x</script>", DAY, D(120), D(12), "EUR", "a.pdf")])
    html = guide.as_html(draft(more=more), load_rules(2026), "example")
    assert "<script>x" not in html and "data-value='Ex&#x27;&gt;&lt;script&gt;x&lt;/script&gt;'" in html and "Example, not a return" in html
    assert "http" not in re.sub(r"<a href=[^>]+>|http-equiv", "", html)


@pytest.fixture(params=[(1200, 800), (360, 740)], ids=["computer", "phone"])
def tab(request, tmp_path):
    api = pytest.importorskip("playwright.sync_api")
    (tmp_path / "form.html").write_text(guide.as_html(draft(more=dict(gains=[Gain("iuvo", D("12.10"), D("3.20"), "EUR", "iuvo.pdf")])), load_rules(2026)), "utf-8")
    with api.sync_playwright() as p:
        path = os.environ.get("BGTAX_CHROME")
        browser = p.chromium.launch(executable_path=path) if path else p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": request.param[0], "height": request.param[1]})
        page.errors, page.file = [], tmp_path / "form.html"
        page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda err: page.errors.append(str(err)))
        page.goto(page.file.as_uri())
        yield page
        browser.close()


def test_the_file_in_a_browser(tab):
    fits = lambda: tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
    done = tab.locator(".sheet.ok")
    assert tab.locator("section:visible").count() == 1 and tab.locator(".sheet").count() == 6 and fits()
    tab.get_by_role("button", name="Open Appendix 6").click()
    assert tab.locator("section:visible > h2").inner_text() == "Appendix 6" and fits()
    tab.locator("section:visible [data-value='212.40']").first.click()
    assert "Copied" in tab.locator("section:visible [data-value='212.40']").first.inner_text()
    tab.evaluate("document.body.append(document.createElement('textarea'))")
    tab.locator("textarea").focus()
    tab.keyboard.press("Control+V")
    assert tab.locator("textarea").input_value() == "212.40"
    tab.get_by_role("button", name="Done, next: Appendix 8").click()
    assert tab.locator("section:visible > h2").inner_text() == "Appendix 8" and fits()
    tab.get_by_role("button", name="All pages").click()
    assert done.count() == 1 and "Appendix 6" in done.inner_text()
    tab.reload()
    tab.wait_for_function("document.querySelectorAll('.sheet.ok').length == 1")                                    # it remembers
    kept = tab.evaluate("JSON.stringify(localStorage)")
    assert "212.40" not in kept and "6" in kept                    # but not the figures
    tab.file.write_text(guide.as_html(draft(more=dict(income=[Income("iuvo", "606", D(1), "EUR", "iuvo.pdf")])), load_rules(2026)), "utf-8")
    tab.reload()
    assert done.count() == 0 and not tab.errors                 # another figure, so it's to be done again


def test_a_mark_without_a_proof_counts_and_is_said_on_the_pages():
    # EXMO, with a gain of 800, is marked as inherited. EXFO stays, with a loss of 150. Without the mark 585 more are taxed: 58.50.
    rules, sale = load_rules(2026), records().trades[0]
    result = Engine(rules, RATES, employment={"taxable": "21000"}, free={sale_id(sale): ("inherited", "")}).run(records())
    result.questions = [q for q in result.questions if q.id in result.unproven]
    assert len(result.questions) == 1 and shown(result)["5"][0, 0] == [("450.00", TYPE), ("600.00", TYPE), ("0.00", TYPE), ("150.00", TYPE)]           # it isn't one that a figure waits for
    said, html = "You marked 10 EXMO sold on 2026-05-04 as tax-free.", guide.body(result, rules)
    parts = {x.partition(" ")[0].partition(">")[0]: x.partition("<details")[0] for x in html.split("<section data-page=")[1:]}
    assert [k for k, x in parts.items() if said in x and "Without this mark the tax would be 58.50 EUR higher." in x] == ["list", "5", "total"] and "still open" not in html
    result.questions, result.sales = [], [s for s in result.sales if s.unproven]             # also if you settled it, and nothing is left for Appendix 5
    assert "5" not in shown(result) and said in guide.body(result, rules).partition("</section>")[0]
    proven = Engine(rules, RATES, free={sale_id(sale): ("inherited", "the will")}).run(records())
    assert "No proof yet" not in guide.body(proven, rules)


# ---- the list of shares as a file for NAP's site

def rows_of(path):
    return [[f"{v:%d.%m.%Y}" if hasattr(v, "year") else v for v in row] for row in load_workbook(path).active.iter_rows(values_only=True)]


def notes(result, year=2026, mark=""):
    page = next(p for p in guide.pages(result, load_rules(year), mark) if p.key == "8")
    assert not missing(page.tables[0].notes)                                  # each has its Bulgarian pair
    return " ".join(page.tables[0].notes)


def year_folder(out, result, year=2026, mark="", **options):
    return workbooks.write_year(out, [], result, records(), RATES, mark=mark, for_site=guide.list_for_site(result, load_rules(year), mark), **options)


def test_the_list_of_shares_as_a_file_has_the_rows_of_the_guide(tmp_path):
    result = draft()
    file = year_folder(tmp_path, result) / "Приложение 8 за НАП 2026.xlsx"
    # EXMO: 20 of the 30 that cost 10350 are left, 20 x 345 = 6900. The fund's units come after the shares, as in the form
    assert rows_of(file) == [["Акции", "Държава", "Брой", "дата", "цена", "цена в евро"], ["Акции", "САЩ", 20, "01.02.2024", 6900, 6900], ["Дялове", "Ирландия", 12.5, "07.03.2025", 1312.5, 1312.5]]
    table = next(p for p in guide.pages(result, load_rules(2026)) if p.key == "8").tables[0]
    typed = [[row[0], *(c.value for c in row[2:7])] for row in table.rows]
    assert typed == [[kind, country, f"{n:g}", day, f"{cost:.2f}", f"{base:.2f}"] for kind, country, n, day, cost, base in rows_of(file)[1:]]
    # 6900 + 1312.50 = 8212.50
    assert "“Приложение 8 за НАП 2026.xlsx”, with 2 rows. Columns 5 and 6 add up to 8212.50 and 8212.50." in notes(result) and "nobody has tried" in notes(result)


def test_a_fund_that_you_left_out_is_in_no_list(tmp_path):
    """Only a fund can be left out. What is bought of it next year starts with the same price."""
    result = draft(not_companies=["IE000TEST001", "US0000TEST01"])
    assert [row[1] for row in rows_of(year_folder(tmp_path, result) / "Приложение 8 за НАП 2026.xlsx")[1:]] == ["САЩ"]
    assert [row[2].value for row in next(p for p in guide.pages(result, load_rules(2026)) if p.key == "8").tables[0].rows] == ["САЩ"] and "with 1 row." in notes(result)
    assert result.purchases_left == draft().purchases_left and {x["symbol"] for x in result.purchases_left} == {"EXMO", "EXFU"}


def test_the_file_for_a_year_in_leva(tmp_path):
    # the fixed rate: 6900 x 1.95583 = 13495.227 and 1312.50 x 1.95583 = 2567.026875
    more = dict(trades=[], dividends=[], income=[], lots=[bought("EXMO", date(2024, 2, 1), 20, 6900), bought("EXFU", date(2025, 3, 7), "12.5", "1312.5")])
    file = year_folder(tmp_path, draft(2025, more=more), 2025) / "Приложение 8 за НАП 2025.xlsx"
    assert [row[-2:] for row in rows_of(file)] == [["цена", "цена в лв."], [6900, 13495.23], [1312.5, 2567.03]]


@pytest.mark.parametrize("year, mark, more", [(2026, "", {"asks": ("holding",)}), (2026, "example", {}), (2026, "preliminary", {}), (2024, "", {}),
                                              (2026, "", {"more": {"holdings": [Holding("EXMO", "", "Example Motors", D(20), "EUR", "activity.pdf")]}})],
                         ids=["a question is open", "example", "preliminary", "before NAP took it", "no country"])
def test_no_file_that_could_be_wrong(tmp_path, year, mark, more):
    if more.get("asks"):
        more = more | {"more": {"holdings": [Holding("EXMO", "US0000TEST01", "Example Motors", D(25), "EUR", "activity.pdf")]}}      # 20 of them have a purchase
    result = draft(year, **more)
    assert result.holdings and not [p for p in year_folder(tmp_path, result, year, mark).iterdir() if "НАП" in p.name]
    if year == 2026 and not mark:
        assert "The app saves one when it's sure that every share is in the table" in notes(result) and "Columns 5 and 6" not in notes(result)
    elif mark != "preliminary":
        assert "Excel" not in notes(result, year, mark)


def test_a_file_from_an_earlier_draft_does_not_stay(tmp_path):
    ready, asks = draft(), draft(more={"holdings": [Holding("EXMO", "US0000TEST01", "Example Motors", D(25), "EUR", "activity.pdf")]}, asks=("holding",))
    folder = year_folder(tmp_path, ready)
    for name in [p.name for p in folder.iterdir() if "НАП" not in p.name]:
        (folder / name).unlink()
    with pytest.raises(FileExistsError, match="Приложение 8 за НАП 2026.xlsx"):
        year_folder(tmp_path, asks)
    year_folder(tmp_path, asks, replace=True)
    assert not (folder / "Приложение 8 за НАП 2026.xlsx").exists()


@pytest.mark.parametrize("asked", [Question("holding", "5 of them have no purchase."), Question("missing days", "It ends early.", "a.pdf", lacks="What you bought later.")], ids=lambda q: q.topic)
def test_no_file_for_a_list_with_a_known_gap(tmp_path, asked):
    """Settling the question is only a note: the shares still aren't on the list."""
    result = draft()
    result.settled = [(asked, "I'll add them")]
    page = next(p for p in guide.pages(result, load_rules(2026)) if p.key == "8")
    assert [c.how for c in page.tables[0].rows[-1][2:7]] == [YOURS] * 5 and (not asked.lacks or page.yours[0] == asked.lacks)
    assert "The app saves one when it's sure that every share is in the table." in notes(result)
    assert not (year_folder(tmp_path, result) / "Приложение 8 за НАП 2026.xlsx").exists()


def test_the_file_with_fund_units_of_flexible_cash_to_add(tmp_path):
    """The app never lists these units, so without this nobody with Flexible Cash would get the file."""
    units, result = Question("fund units", "You owned units.", "fund.pdf"), draft()
    result.questions = [units]
    assert not guide.list_for_site(result, load_rules(2026)) and "sure that every share is in the table" in notes(result)
    result.questions, result.settled = [], [(units, "I'll add them")]
    assert len(rows_of(year_folder(tmp_path, result) / "Приложение 8 за НАП 2026.xlsx")) == 3
    assert "It has no fund units of Flexible Cash. If you owned some on 31 December, use the file first and add them after it" in notes(result) and "Flexible Cash" not in notes(draft())
    page = next(p for p in guide.pages(result, load_rules(2026)) if p.key == "8")
    assert [c.how for c in page.tables[0].rows[-1][2:7]] == [YOURS] * 5 and page.yours[0].startswith("Fund units that you owned")
    result.settled.append((Question("missing days", "It ends early.", "a.pdf", lacks="What you bought later."), "ok"))
    assert not guide.list_for_site(result, load_rules(2026))
