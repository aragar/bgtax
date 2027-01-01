"""Invented data only."""
from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from bgtax.engine import Engine, load_rules, sale_id
from bgtax.model import Dividend, Gain, Holding, Income, Lot, Records, Trade
from bgtax.rates import Rates
from bgtax.workbooks import dividends, p2p, sales, write_year

DAY = date(2026, 3, 2)
RATES = Rates([dict(date="2026-03-02", base="EUR", quote="USD", units="1", rate="1.25")])


def records():
    return Records(
        trades=[Trade("Interactive Brokers", "TST", "stock", DAY, DAY, "NYSE", D(-4), D(500), "USD", "t", "US0000TEST01", 0, False, "COMMON")],
        lots=[Lot("TST", DAY, D(10), D(250), "USD", "o"), Lot("FND", DAY, D(3), D(30), "EUR", "o")],
        income=[Income("P2P", "603", D(10), "EUR", "p")], gains=[Gain("P2P", D(5), D(1), "EUR", "p")],
        dividends=[Dividend("TST", "US0000TEST01", "=Test Inc", DAY, D(100), D(10), "USD", "d")],
        holdings=[Holding("TST", "US0000TEST01", "Test Inc", D(6), "USD", "h"), Holding("FND", "IE000TEST001", "Test Fund", D(3), "EUR", "h", True)])


def test_year_folder(tmp_path):
    doc = tmp_path / "my statement.PDF"
    doc.write_bytes(b"original")
    rec = records()
    result = Engine(load_rules(2026), RATES, policy="alternative").run(rec)
    args = (tmp_path / "out", [("iuvo", doc, "EUR")], result, rec, RATES)
    folder = write_year(*args)
    assert sorted(p.name for p in folder.iterdir()) == sorted([
        "P2P Обобщение.xlsx", "P2P_iuvo_EUR_603_508_606.pdf", "Дивиденти 2026.xlsx", "Капиталови Продажби 2026.xlsx",
        "Притежавани Акции и Дялове 2026.xlsx", "Покупки за 2027.csv"])
    left = (folder / "Покупки за 2027.csv").read_text("utf-8-sig").splitlines()
    assert left[0] == "symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency,source,platform,broker,now_at" and len(left) == 3
    assert folder.name == "2027"
    ws = load_workbook(folder / "Дивиденти 2026.xlsx")["Дивиденти"]
    assert [c.value for c in ws[8]][1:9] == ["Компания", "Държава", "Дата", "Дивидент", "Данък", "Курс", "EUR", "Данък EUR"]
    assert ws["B9"].data_type == "s"      # a name from a statement never becomes a formula
    with pytest.raises(FileExistsError):
        write_year(*args)
    (folder / "P2P_iuvo_EUR_603_508_606.pdf").write_bytes(b"kept")
    write_year(*args, replace=True)
    assert (folder / "P2P_iuvo_EUR_603_508_606.pdf").read_bytes() == b"kept"


def test_the_dividends_workbook_has_the_countries_of_the_draft(tmp_path):
    """The Bulgarian one isn't in the return, and the country of the ADR is the one that was entered."""
    paid = [Dividend(s, isin, name, date(2026, 3, 2), D(100), D(0), "EUR", "d.pdf") for s, isin, name in (("T1", "BG0000000001", "One"), ("T2", "US0000000002", "Two ADR"), ("T3", "US0000000003", "Three ADR"))]
    rec = Records(dividends=paid)
    result = Engine(load_rules(2026), RATES, countries={"US0000000002": "JP"}).run(rec)
    ws = load_workbook(write_year(tmp_path, [], result, rec, RATES) / "Дивиденти 2026.xlsx")["Дивиденти"]
    assert [(ws.cell(r, 2).value, ws.cell(r, 3).value) for r in range(9, 12)] == [("Three ADR", "?"), ("Two ADR", "Япония"), (None, None)]


def test_statements_of_two_accounts_get_a_copy_each(tmp_path):
    docs = [tmp_path / n for n in ("one.pdf", "two.pdf", "three.pdf")]
    for doc in docs:
        doc.write_bytes(doc.name.encode())
    result, name = Engine(load_rules(2026), RATES).run(Records()), "P2P_iuvo_EUR_603_508_606"
    save = lambda *docs: write_year(tmp_path / "out", [("iuvo", doc, "EUR") for doc in docs], result, Records(), RATES, replace=True)
    for order in (docs[:2], docs[:2], docs[1::-1], [docs[0], docs[0]]):          # again, the other way round, and one file twice
        assert {p.name: p.read_text() for p in save(*order).glob("*.pdf")} == {f"{name}.pdf": "one.pdf", f"{name} 2.pdf": "two.pdf"}
    assert (save(docs[2], *docs[:2]) / f"{name} 3.pdf").read_text() == "three.pdf" and len([*(tmp_path / "out" / "2027").glob("*.pdf")]) == 3


@pytest.mark.parametrize("choice", ["8143", "603"])
def test_the_copy_of_a_fund_statement_has_the_code_that_was_chosen(tmp_path, choice):
    doc, rec = tmp_path / "x.pdf", Records(income=[Income("Revolut Flexible Cash", "fund", D(10), "EUR", "x.pdf", isin="IE000TEST012")])
    doc.write_bytes(b"original")
    result = Engine(load_rules(2026), RATES, choices={"fund_income": choice}).run(rec)
    folder = write_year(tmp_path / "out", [("revolut-flexible-cash", doc, None)], result, rec, RATES)
    assert [p.name for p in folder.glob("*.pdf")] == [f"Revolut_FlexibleCash_2026_{choice}.pdf"]


def test_tax_free_sales_are_listed_for_both_kinds_of_market():
    trades = [Trade("Interactive Brokers", "TST", "stock", DAY, DAY, "IBIS", D(-1), D(100), "EUR", "t", "DE000TEST001", 0, False, "COMMON")]
    result = Engine(load_rules(2026), RATES, {("DE000TEST001", "IBIS"): "XETS"}).run(Records(trades=trades, lots=[Lot("TST", DAY, D(1), D(40), "EUR", "o")]))
    assert "Акции EUR (необлагаеми, регулиран пазар или пазар за растеж)" in [x.value for x in sales(result, RATES, {}).active["B"]]


def test_sales_that_you_marked_have_a_table_of_their_own():
    trades = [Trade("Fund house", name, "stock", DAY, DAY, "", D(-1), D(100), "EUR", "t", "", 0, False, "COMMON") for name in ("ONE", "TWO", "SIX")]
    marks = {sale_id(trades[0]): ("inherited", "the will"), sale_id(trades[1]): ("inherited", "")}
    column = [x.value for x in sales(Engine(load_rules(2026), RATES, free=marks).run(Records(trades=trades)), RATES, {}).active["B"] if x.value]
    heads = "Акции EUR (непотвърдени)", "Акции EUR (необлагаеми, отбелязани от вас)", "Акции EUR (необлагаеми, отбелязани от вас БЕЗ ДОКАЗАТЕЛСТВО)"
    assert [column[column.index(h) + 2] for h in heads] == ["SIX", "ONE", "TWO"]


def test_sold_loans_in_another_currency_reach_the_total():
    """Gains of 125 USD less losses of 25 USD, at 1.25: 80 euro under code 508."""
    rates = Rates([dict(date="2026-12-31", base="EUR", quote="USD", units="1", rate="1.25")])
    ws = p2p(Engine(load_rules(2026), rates).run(Records(gains=[Gain("P2P", D(125), D(25), "USD", "p")]))).active
    assert [ws["C3"].value, ws["C5"].value] == [100, 80]


def test_the_credit_limit_follows_the_treaty():
    """5% of 100, or nothing where the treaty gives no credit. The company in Malta also made a liquidating payment, which gets none."""
    pay = lambda country, gross, tax, **more: Dividend("TST", f"{country}0000000001", f"Test {country}", DAY, D(gross), D(tax), "EUR", "d", **more)
    rec = Records(dividends=[*(pay(country, 100, 7) for country in ("US", "QA", "JP", "MT")), pay("MT", 60, 0, liquidating=True)])
    ws = dividends(Engine(load_rules(2026), RATES, choices={"malta_dividends": "credit"}).run(rec), rec, RATES).active
    row = {ws.cell(r, 12).value: r for r in range(9, 18)}
    assert [ws.cell(row[f"Test {country}"], 15).value for country in ("US", "QA", "JP", "MT")] == [f"=M{row['Test US']}*0.05", 0, 0, 5]


def test_penalties_get_a_column_of_their_own():
    """100 of interest and 20 of late fees in dollars, at 1.25 for a euro, are 80 and 16. Without code 601 the sheet stays as it was."""
    for code, titles in (("601", ["603", "508", "606", "601"]), ("603", ["603", "508", "606", None])):
        r = Engine(load_rules(2026), RATES, choices={"late_fees": code}).run(Records(income=[Income("P2P", c, D(n), "USD", "p", DAY) for c, n in (("603", 100), ("late_fee", 20))]))
        sheet = p2p(r).active
        assert [sheet.cell(2, n).value for n in range(2, 6)] == titles
        assert [sheet.cell(3, n).value for n in (2, 5)] == ([100, 20] if code == "601" else [120, None])
        assert [sheet.cell(5, n).value for n in (2, 5)] == ([80, 16] if code == "601" else [96, None])
