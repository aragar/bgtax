"""One whole return from invented statements. Every expected figure was worked out by hand in the comments."""
import json
from decimal import Decimal as D

import pytest

from bgtax import cli
from test_readers import ACTIVITY, IUVO, TRADES

TEXTS = {
    "trades.pdf": TRADES, "activity.pdf": ACTIVITY, "iuvo.pdf": IUVO,
    "robocash.pdf": "Tax report for the year ended 31.12.2026\nEarned interest €10.00\nEarned income from bonuses €1.00\n"
                    "Total earned income 31.12.2026 €11.00\nTaxes withheld €0.00\n",
    "bondora.pdf": "Report 01/01/2026 - 12/31/2026\nGo & Grow 0€ 0€ 0€ 5.00€ 7.00€ 5.00€\nBonus income received on Bondora account* 0€\n",
    "flexible.pdf": "Flexible Cash Funds Statement\nPeriod 1 Jan 2026 - 31 Dec 2026\nValue, EUR\nTotal Earned Interest 100.00\nClosing Balance 2,500.00\nIE000TEST012\n",
}
TYPES = {"trades.pdf": "ibkr-trades", "activity.pdf": "ibkr-activity", "iuvo.pdf": "iuvo", "robocash.pdf": "robocash",
         "bondora.pdf": "bondora", "flexible.pdf": "revolut-flexible-cash"}


@pytest.fixture
def draft(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "text_of", lambda path, *a, **k: TEXTS[path.name])
    (tmp_path / "in").mkdir()
    for name in TEXTS:
        (tmp_path / "in" / name).write_bytes(b"invented")
    documents = "".join(f'[[documents]]\ntype = "{t}"\nfile = "{n}"\n' for n, t in TYPES.items())
    (tmp_path / "in" / "profile.toml").write_text(
        'year = 2026\nrates = "rates.csv"\nopening_purchases = "p.csv"\n' + documents +
        '[[market_segments]]\nisin = "DE000TEST001"\nvenue = "IBIS"\nsegment = "XETA"\n'
        '[employment]\ntaxable = "1000"\ntax_withheld = "100"\n')
    (tmp_path / "in" / "rates.csv").write_text("date,base,quote,units,rate\n2026-05-01,EUR,USD,1,1.25\n2026-05-29,EUR,USD,1,1.25\n2026-06-01,EUR,USD,1,1.25\n2026-12-31,EUR,USD,1,1.25\n")
    (tmp_path / "in" / "p.csv").write_text("symbol,acquired,quantity,cost,currency,source\nTST,2022-06-15,3,12,EUR,typed\n")
    assert cli.main([str(tmp_path / "in"), "--out", str(tmp_path / "out")]) == 0
    year = tmp_path / "out" / "2027"
    return json.loads((year / "Чернова 2026.json").read_text("utf-8")), year


def test_every_line_of_the_return(draft):
    t = {k: D(str(v)) for k, v in draft[0]["totals"].items()}
    assert t["gains"] == 17                     # 2 sold on gettex for 20, bought for 4 each. The one sold on Xetra is exempt. And 5 from loans sold on iuvo
    assert t["losses"] == D("0.50")             # iuvo
    assert (t["net_sales"], t["sale_costs"]) == (D("16.50"), D("1.65"))      # 17 - 0.50, and 10% costs
    assert t["taxable_sales"] == D("14.85")     # 16.50 - 1.65
    assert t["603"] == D("120.60")              # iuvo 103 + 1 late fees, Robocash 10, Bondora 5 that were paid out (7 were only added), broker 2 USD = 1.60
    assert t["606"] == 3                        # iuvo rewards 2, Robocash bonus 1
    assert t["base"] == D("1138.45")            # salary 1000 + 14.85 + 120.60 + 3
    assert t["tax"] == D("113.85")
    assert t["left_to_pay"] == D("13.85")       # 100 already withheld
    assert t["discount"] == D("0.69")           # 5%
    assert t["due"] == 13                       # 13.85 - 0.69, in whole euro
    assert t["dividend_tax_due"] == 5          # Flexible Cash: 5% of 100


def test_dividend_credit(draft):
    d, _ = draft[0]["dividends"]                # 10 USD = 8.00, 1 USD withheld = 0.80, 5% of 8.00 = 0.40
    assert [D(str(d[k])) for k in ("gross", "foreign_tax", "allowed_credit", "credit", "due")] == [8, D("0.80"), D("0.40"), D("0.40"), 0]


def test_nothing_is_dropped_quietly(draft):
    asked = " ".join(q["text"] for q in draft[0]["questions"])
    for part in ("50.00 USD", "TST", "2,500.00 EUR"):       # other fees, the unconfirmed market and holdings, fund units on 31 December
        assert part in asked


def test_the_year_folder(draft):
    names = {p.name for p in draft[1].iterdir()}
    assert len([n for n in names if n.endswith(".xlsx")]) == 4 and len([n for n in names if n.endswith(".pdf") and not n.startswith("Чернова")]) == len(TEXTS)
