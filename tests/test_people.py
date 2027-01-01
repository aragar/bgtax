"""Whole returns of invented people. Every expected figure was worked out by hand in the comments."""
import json
from decimal import Decimal as D

import pytest

from bgtax import cli
from test_loans import CROWDESTOR, LENDERMARKET, PEERBERRY
from test_readers import IUVO

# Each trade settles on a day with a rate of 2, so that the rate of the wrong day changes every figure.
RATES = "date,base,quote,units,rate\n2026-03-04,EUR,USD,1,2\n2026-05-06,EUR,USD,1,2\n2026-06-03,EUR,USD,1,2\n2026-03-02,EUR,USD,1,1.28\n2026-05-04,EUR,USD,1,1.20\n2026-06-01,EUR,USD,1,1.25\n2026-12-31,EUR,USD,1,1.60\n"


def orders(*rows, isins=(), year=2026):
    """rows: currency, symbol, day, market, quantity, amount. A sale has a negative quantity and a positive amount."""
    lines = []
    for currency, symbol, day, market, quantity, amount in rows:
        settled = day[:-1] + str(int(day[-1]) + 2)
        side, end = ("BUY" if quantity > 0 else "SELL"), f"{abs(amount / quantity):.4f} {amount}.00 -1.00 0.00 LMT {'O' if quantity > 0 else 'C'}"
        lines += [currency, f"X000 {symbol} {day}, 10:00:00 {settled} - {side} {quantity} {end}", f"X000 {symbol} {day}, 10:00:00 {settled} {market} {side} {quantity} {end}"]
    return (f"Trade Confirmation Report\nJanuary 1, {year} - December 31, {year}\nTrades\nStocks\n" + "\n".join(lines) + "\nFinancial Instrument Information\nStocks\n"
            + "\n".join(f"{s} {s} COMPANY 12345 {i} {s} NYSE 1 COMMON" for s, i in isins) + "\n")


def account(cash="", dividends=(), held=(), isins=(), year=2026):
    """dividends: symbol, day, gross, tax, in dollars. held: symbol and quantity, in dollars."""
    return (f"Activity Statement\nJanuary 1, {year} - December 31, {year}\nCash Report\nTotal Securities Futures\nUSD\n" + cash + "Open Positions\nStocks\nUSD\n"
            + "".join(f"{s} {q} 1 1.0 1.00 1.0000 1.00 0.00\n" for s, q in held) + "Forex Balances\nCorporate Actions | Glossary\nWithholding Tax Dividends\n"
            "Change in Dividend Accruals\nStocks\nUSD\n" + "".join(f"{s} {day} {day} {day} 10 -{tax}.00 0.00 1.00 -{gross}.00 -{gross - tax}.00 Re\n" for s, day, gross, tax in dividends)
            + "Financial Instrument Information\n" + "\n".join(f"{s} {s} COMPANY 12345 {i} {s} NYSE 1 COMMON" for s, i in isins) + "\n")


@pytest.fixture
def draft(tmp_path, monkeypatch):
    def run(documents, purchases="", salary=None, year=2026, extra=""):
        monkeypatch.setattr(cli, "text_of", lambda path, *a, **k: documents[path.stem])
        folder = tmp_path / "in"
        folder.mkdir()
        for kind in documents:
            (folder / f"{kind}.pdf").write_bytes(b"invented")
        (folder / "rates.csv").write_text(RATES)
        (folder / "p.csv").write_text("symbol,acquired,quantity,cost,currency,source\n" + purchases)
        (folder / "profile.toml").write_text(
            f'year = {year}\nrates = "rates.csv"\nopening_purchases = "p.csv"\n' + "".join(f'[[documents]]\ntype = "{k}"\nfile = "{k}.pdf"\n' for k in documents)
            + extra + "[employment]\n" + ('taxable = "{}"\ntax_withheld = "{}"\n'.format(*salary) if salary else ""))
        assert cli.main([str(folder), "--out", str(tmp_path / "out")]) == 0
        made = json.loads((tmp_path / "out" / str(year + 1) / f"Чернова {year}.json").read_text("utf-8"))
        return {k: D(str(v)) for k, v in made["totals"].items()}, made
    return run


def test_your_own_file_with_rates_has_to_have_each_day(draft, capsys):
    """RATES has 4 March, and not the Thursday after it."""
    buy = lambda day: {"ibkr-trades": orders(("USD", "ABC", day, "NYSE", 10, -128), isins=[("ABC", "US0000TEST01")])}
    with pytest.raises(AssertionError):
        draft(buy("2026-03-05"))
    assert "none for USD on 2026-03-05, but the BNB published one. Add it" in capsys.readouterr().err


def test_a_new_investor_without_a_salary(draft):
    isins = [("ABC", "US0000TEST01"), ("DEF", "IE000TEST012")]
    t, made = draft({
        "ibkr-trades": orders(("USD", "ABC", "2026-03-02", "NYSE", 1000, -12800), ("USD", "ABC", "2026-05-04", "NYSE", 3000, -45000),
                              ("USD", "ABC", "2026-06-01", "NYSE", -800, 16000), isins=isins),
        "ibkr-activity": account("Dividends 150.00 150.00 0.00\nWithholding Tax -10.00 -10.00 0.00\n", [("ABC", "2026-06-01", 100, 10), ("DEF", "2026-06-01", 50, 0)],
                                 [("ABC", "3,200")], isins)})
    # Bought for 12800 / 1.28 = 10000 and 45000 / 1.20 = 37500, so 47500 for 4000 shares, 11.875 each on average.
    assert t["sale_price"] == 12800                 # 16000 / 1.25
    assert t["cost"] == 9500                        # 800 x 11.875
    assert t["gains"] == 3300 and t["losses"] == 0
    assert t["taxable_sales"] == 2970               # less 10% costs
    assert t["base"] == 2970 and t["tax"] == 297
    assert t["discount"] == D("14.85") and t["due"] == 282          # 282.15. Rounding down is still to be compared with the official form
    # ABC: 80.00 with 8.00 withheld, 5% is 4.00 and all of it is credited. DEF: 40.00 with nothing withheld, so 2.00 is due.
    assert sorted(D(str(d["due"])) for d in made["dividends"]) == [0, 2] and t["dividend_tax_due"] == 2
    assert {d["payer"]: (d["gross"], d["foreign_tax"], d["credit"]) for d in made["dividends"]} == {
        "ABC COMPANY": ("80.00", "8.00", "4.00"), "DEF COMPANY": ("40.00", "0.00", "0.00")}
    # The 800 sold are the oldest, so 200 of the first 1000 are left, for 10 each.
    assert [(h["quantity"], h["acquired"], h["cost_base"]) for h in made["holdings"]] == [
        ("200", "2026-03-02", "2000.00"), ("3000", "2026-05-04", "37500.00")]
    assert not [q for q in made["questions"] if q["topic"] in ("missing purchase", "holding", "market")]


def test_a_lender_on_four_platforms(draft):
    t, made = draft({"lendermarket": LENDERMARKET, "peerberry": PEERBERRY, "crowdestor": CROWDESTOR, "iuvo": IUVO}, salary=(20000, 2000))
    # Late fees count as interest, and sold loans as sales.
    assert t["603"] == D("1424.50")                 # Lendermarket 100 + 10, PeerBerry 1200.50, Crowdestor 10, iuvo 103 + 1
    assert t["606"] == 8                            # Lendermarket 1, Crowdestor 5, iuvo 2
    assert (t["gains"], t["losses"]) == (10, D("1.50"))             # Crowdestor 3 + 2 and 1, iuvo 5 and 0.50
    assert t["taxable_sales"] == D("7.65")          # 8.50 less 10% costs
    assert t["base"] == D("21440.15")
    assert t["tax"] == D("2144.02") and t["left_to_pay"] == D("144.02")
    assert t["discount"] == D("7.20") and t["due"] == 136           # 136.82 in whole euro
    assert any("4.00 EUR of lost principal" in q["text"] for q in made["questions"])


def test_someone_who_sold_at_a_loss(draft):
    isins = [("LOS", "US0000TEST02"), ("WIN", "US0000TEST03"), ("EXM", "DE000TEST001")]
    t, made = draft({
        "ibkr-trades": orders(("USD", "LOS", "2026-03-02", "NYSE", -100, 2560), ("USD", "WIN", "2026-06-01", "NYSE", -10, 1375), ("EUR", "EXM", "2026-06-01", "IBIS", -1, 10), isins=isins),
        "ibkr-activity": account("Broker Interest Paid and Received 100.00 100.00 0.00\n", isins=isins)},
        purchases="LOS,2024-02-03,100,5000,EUR,typed\nWIN,2024-02-03,10,100,EUR,typed\nEXM,2024-02-03,1,100,EUR,typed\n", salary=(10000, 1000),
        extra='[[market_segments]]\nisin = "DE000TEST001"\nvenue = "IBIS"\nsegment = "XETA"\n')
    assert t["gains"] == 1000                       # 1375 / 1.25 = 1100, less 100
    assert t["losses"] == 3000                      # 2560 / 1.28 = 2000, less 5000. The loss of 90 on the regulated market stays out
    assert t["taxable_sales"] == 0                  # a yearly loss is not taxed, and it doesn't lower other income
    assert t["603"] == D("62.50")                   # 100 / 1.60. The report gives no day of receipt, so the app takes 31 December and asks
    assert [q for q in made["questions"] if q["topic"] == "rate"]
    assert t["base"] == D("10062.50")
    assert t["tax"] == D("1006.25") and t["left_to_pay"] == D("6.25")
    assert t["discount"] == D("0.31") and t["due"] == 5             # 5.94 in whole euro


def test_a_year_in_leva(draft):
    bondora = "Report 01/01/2025 - 12/31/2025\nGo & Grow 0€ 0€ 0€ 1,000.00€ 0€ 0€\nBonus income received on Bondora account* 0€\n"
    t, _ = draft({"bondora": bondora}, year=2025)
    assert t["603"] == D("1955.83")                 # 1000 euro at the fixed rate
    assert t["tax"] == D("195.58") and t["discount"] == D("9.78")
    assert t["due"] == 185                          # 185.80 in whole leva


def test_the_discount_has_a_limit(draft):
    bondora = "Report 01/01/2026 - 12/31/2026\nGo & Grow 0€ 0€ 0€ 60,000.00€ 0€ 0€\nBonus income received on Bondora account* 0€\n"
    t, _ = draft({"bondora": bondora})
    assert t["tax"] == 6000 and t["discount"] == D("255.65")        # 5% would be 300, but the law stops at 500 leva
    assert t["due"] == 5744                         # 5744.35 in whole euro


@pytest.mark.parametrize("extra, credit", [("", 100), ('policy = "cautious"\n', 50), ('choices = {interest_credit = "treaty"}\n', 50)])
def test_foreign_tax_typed_by_hand(draft, extra, credit):
    typed = '[[manual_income]]\nplatform = "Bank"\ncode = 603\namount = "1000"\ncurrency = "EUR"\nsource = "letter"\ncountry = "ie"\ntax = "{}"\n'
    t = draft({}, extra=extra + typed.format("200"))[0]
    assert t["603"] == 1000 and t["tax"] == 100 and t["foreign_credit"] == credit and t["left_to_pay"] == 100 - credit


ON = '[[manual_income]]\nplatform = "Bank"\ncode = 603\namount = "10"\ncurrency = "USD"\nsource = "letter"\ndate = {}\n'


@pytest.mark.parametrize("day", ["2026-05-04", '"2026-05-04"'])
def test_the_day_of_typed_income_with_and_without_quotation_marks(draft, day):
    assert draft({}, extra=ON.format(day))[0]["603"] == D("8.33")             # 10 / 1.20


@pytest.mark.parametrize("day, says", [("2026-05-04T10:00:00", "manual_income, Bank: 2026-05-04 10:00:00 isn't a day such as 2026-05-04"), ('"4 May"', "4 May isn't a day such as"), ("2025-05-05", "letter: Bank on 2025-05-05 belongs in the return for 2025, not 2026")])
def test_a_day_of_typed_income_that_cannot_be_right_is_refused(draft, capsys, day, says):
    with pytest.raises(AssertionError):
        draft({}, extra=ON.format(day))
    assert says in capsys.readouterr().err


TYPED = '[[manual_income]]\nplatform = "Landlord"\ncode = {}\namount = "100"\ncurrency = "EUR"\nsource = "letter"\n'


@pytest.mark.parametrize("code, where", [(601, "601"), ('"late_fee"', "603"), ('"bond"', "603")])
def test_a_penalty_or_an_open_point_typed_by_hand(draft, code, where):
    t = draft({}, extra=TYPED.format(code))[0]
    assert (t[where], t["base"], t["tax"]) == (100, 100, 10)


@pytest.mark.parametrize("code", [604, 508, '"bond_price"', '"6O3"'])
def test_income_with_a_code_that_the_app_does_not_know_is_refused(draft, capsys, code):
    """The app stopped with an error that didn't say why."""
    with pytest.raises(AssertionError):
        draft({}, extra=TYPED.format(code))
    assert "manual_income, Landlord: the app knows only the codes 601, 603, 606" in "".join(capsys.readouterr())


@pytest.mark.parametrize("tax", ["-50", "1001"])
def test_a_foreign_tax_that_cannot_be_right_is_refused(draft, tax, capsys):
    typed = f'[[manual_income]]\nplatform = "Bank"\ncode = 603\namount = "1000"\ncurrency = "EUR"\nsource = "letter"\ncountry = "IE"\ntax = "{tax}"\n'
    with pytest.raises(AssertionError):
        draft({}, extra=typed)
    assert "tax must be between 0 and the amount" in "".join(capsys.readouterr())
