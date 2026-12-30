"""Invented data only."""
from datetime import date
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from bgtax.engine import Engine, country_of, load_rules
from bgtax.model import Dividend, Gain, Holding, Income, Lot, Records, Trade
from bgtax.rates import Rates
from bgtax.workbooks import p2p, write_year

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
    args = (tmp_path / "out", [("iuvo", doc, "EUR")], result, rec, RATES, country_of)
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


def test_sold_loans_in_another_currency_reach_the_total():
    """Gains of 125 USD less losses of 25 USD, at 1.25: 80 euro under code 508."""
    rates = Rates([dict(date="2026-12-31", base="EUR", quote="USD", units="1", rate="1.25")])
    ws = p2p(Engine(load_rules(2026), rates).run(Records(gains=[Gain("P2P", D(125), D(25), "USD", "p")]))).active
    assert [ws["C3"].value, ws["C5"].value] == [100, 80]
