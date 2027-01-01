"""What the year starts with, from statements and folders of earlier years. Invented data only."""
import csv
import json
import random
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from bgtax import cli, history, report, screen, words
from bgtax.engine import Engine, cents, load_rules
from bgtax.model import Dividend, Holding, Lot, Question, Records, Split, Trade
from bgtax.rates import Rates
from bgtax.readers.ibkr import place
from test_people import account, orders

ISIN = "US0000TEST01"
HEAD = "symbol,acquired,quantity,cost,currency,source"
RATES = "date,base,quote,units,rate\n2023-05-04,EUR,USD,1,1.25\n2023-05-06,EUR,USD,1,3\n2024-06-03,EUR,USD,1,1.60\n2024-06-05,EUR,USD,1,3\n2025-03-03,EUR,USD,1,1.10\n2025-03-05,EUR,USD,1,3\n2026-05-04,EUR,USD,1,1.20\n2026-05-06,EUR,USD,1,3\n"
# 10 bought for 200 dollars and 30 for 1440, 8 sold, 16 sold: 16 are left.
YEARS = {2023: [("2023-05-04", 10, -200)], 2024: [("2024-06-03", 30, -1440)], 2025: [("2025-03-03", -8, 500)], 2026: [("2026-05-04", -16, 1200)]}
OWNED = {2023: 10, 2024: 40, 2025: 32, 2026: 16}


class Archive:
    """One folder of statements per year, with its own profile. The texts take the place of the PDF files."""

    def __init__(self, path, monkeypatch):
        self.path, self.texts, self.trades, self.owned = path, {}, None, None
        monkeypatch.setattr(cli, "text_of", lambda p, *a, **k: self.texts[p.resolve()])

    def year(self, year, extra="", rates=RATES):
        folder = self.path / f"in{year}"
        folder.mkdir()
        isins = [("TST", ISIN)]
        trades = [("USD", "TST", day, "NYSE", q, amount) for day, q, amount in self.trades or YEARS[year]]
        texts = {"ibkr-trades": orders(*trades, isins=isins, year=year), "ibkr-activity": account(held=[("TST", OWNED[year] if self.owned is None else self.owned)], isins=isins, year=year)}
        for kind, text in texts.items():
            self.texts[(folder / f"{kind}.pdf").resolve()] = text
            (folder / f"{kind}.pdf").write_bytes(b"invented")
        (folder / "rates.csv").write_text(rates)
        (folder / "profile.toml").write_text(f'year = {year}\nrates = "rates.csv"\n{extra}\n' + "".join(f'[[documents]]\ntype = "{k}"\nfile = "{k}.pdf"\n' for k in texts))
        return folder

    def draft(self, folder):
        return cli.load(folder, folder / "profile.toml").draft()

    def write(self, folder):
        assert cli.main([str(folder), "--out", str(self.path / "out")]) == 0


@pytest.fixture
def archive(tmp_path, monkeypatch):
    return Archive(tmp_path, monkeypatch)


def right(r):
    """Paid 200 / 1.25 = 160 and 1440 / 1.60 = 900 euros, so 1060 for 40, 26.50 each. 16 sold for 1200 / 1.20 = 1000, so 1000 - 424 = 576."""
    assert abs(r.totals["cost"] - 424) < D("0.02") and r.totals["sale_price"] == 1000 and abs(r.totals["gains"] - 576) < D("0.02")
    # The two sales took 24 of the 40, first the 10 of 2023. So 16 of the 30 are left, for 48 dollars each.
    assert [(h["acquired"], round(h["quantity"], 4), h["cost"]) for h in r.holdings] == [(date(2024, 6, 3), 16, 768)]
    assert not r.no_purchase and not [q.text for q in r.questions if q.topic in ("holding", "missing purchase", "earlier years")]


def documents(*years):
    return "".join(f'[[earlier_documents]]\nyear = {y}\ntype = "ibkr-trades"\nfile = "../in{y}/ibkr-trades.pdf"\n' for y in years)


def test_shares_bought_two_years_earlier_from_statements(archive):
    for y in (2023, 2024, 2025):
        archive.year(y)
    folder = archive.year(2026, documents(2025, 2023, 2024))
    right(archive.draft(folder))


def test_shares_bought_two_years_earlier_from_the_folders_of_the_statements(archive):
    """Each folder brings its own exchange rates, and can name an older one."""
    rates = lambda year: "\n".join(r for r in RATES.splitlines() if r.startswith(("date", str(year))))
    archive.year(2023, rates=rates(2023))
    archive.year(2024, 'earlier = ["../in2023"]', rates(2024))
    archive.year(2025, 'earlier = ["../in2024"]', rates(2025))
    right(archive.draft(archive.year(2026, 'earlier = ["../in2025", "../in2023"]', rates(2026))))


def test_shares_bought_two_years_earlier_from_the_saved_folders(archive):
    archive.write(archive.year(2023))
    archive.write(archive.year(2024, 'earlier = ["../out/2024"]'))
    archive.write(archive.year(2025, 'earlier = ["../out/2025"]'))
    for y in (2023, 2024, 2025):        # nothing older is read any more
        archive.texts.pop((archive.path / f"in{y}" / "ibkr-trades.pdf").resolve())
    folder = archive.year(2026, 'earlier = ["../out/2026"]')
    right(archive.draft(folder))


def test_a_saved_folder_and_the_year_after_it(archive):
    """The folder of 2024 says what was owned when 2025 began. The statement of 2025 is missing at first."""
    archive.write(archive.year(2023))
    archive.write(archive.year(2024, 'earlier = ["../out/2024"]'))
    archive.year(2025)
    folder = archive.year(2026, 'earlier = ["../out/2025"]')
    assert ["Add the statements of 2025" in q.text for q in archive.draft(folder).questions if q.topic == "earlier years"] == [True]
    profile = (folder / "profile.toml").read_text()
    (folder / "profile.toml").write_text(profile.replace('"../out/2025"', '"../out/2025", "../in2025"'))
    right(archive.draft(folder))


def test_a_missing_purchase_is_named_next_to_the_tax(archive):
    """Only the 30 of 2024 are on file. The 10 bought in 2023 show as missing in the list, with the years to look in."""
    archive.year(2024)
    archive.year(2025)
    folder = archive.year(2026, documents(2024, 2025))
    r = archive.draft(folder)
    assert [q.text for q in r.questions if q.topic == "holding"] == ["10 of the 16 TST owned on 31 December have no purchase on file, so the list of shares leaves them out. "
                                                                    "Look in the Interactive Brokers statements of 2023 and earlier, and add them as earlier documents."]
    assert sum(h["quantity"] for h in r.holdings) == 6 and not r.no_purchase

    (folder / "profile.toml").write_text((folder / "profile.toml").read_text().replace(documents(2024, 2025), documents(2025)))
    case = cli.load(folder, folder / "profile.toml")
    r = case.draft()
    ask = next(q for q in r.questions if q.topic == "missing purchase")
    assert ask.text.startswith("16 of the 16 TST sold have no purchase on file.") and "Interactive Brokers statements of 2024 and earlier" in ask.text
    case.review["settled"][ask.id] = "I looked"         # a note doesn't bring the purchase back
    r = case.draft()
    assert r.no_purchase == {"TST": 16} and ask not in r.questions
    for page in (report.as_html(r, case.rules), screen.page(case, r, archive.path / "out")):
        assert "<b>The tax is probably too high.</b> 16 TST were sold without a purchase on file." in page
        assert page.index("The tax is probably too high") < page.index("Sales")


def test_a_year_without_statements(archive):
    for y in (2023, 2025):
        archive.year(y)
    folder = archive.year(2026, documents(2023, 2025))
    assert any("No Interactive Brokers statement of 2024 is on file" in q.text for q in archive.draft(folder).questions)


@pytest.mark.parametrize("extra, says", [
    (documents(2026), "its year 2026 is not before 2026"),
    ('[[earlier_documents]]\nyear = 2025\ntype = "iuvo"\nfile = "a.pdf"\n', "only documents that show purchases of shares"),
    ('earlier = ["../empty"]', "is not a folder of an earlier year"), ('earlier = ["../in2026"]', "its year 2026 is not before 2026"),
    ('opening_purchases = "Покупки за 2027.csv"', "what you owned when 2027 began")])
def test_what_is_no_earlier_year(archive, extra, says):
    (archive.path / "empty").mkdir()
    folder = archive.year(2026, extra)
    (folder / "Покупки за 2027.csv").write_text(f"{HEAD},deductible\nTST,2023-05-08,1,1,EUR,x,1\n", "utf-8")
    with pytest.raises(ValueError, match=says):
        archive.draft(folder)


# ---- without files

def trade(quantity, amount, day, symbol="TST", isin=ISIN, source="", **more):
    return Trade("Broker", symbol, "stock", day, more.pop("settled", day), "NYSE", D(quantity), D(amount), "EUR", source or f"trades {day.year}", isin, more.pop("seq", 0), False, "COMMON", **more)


def bought(quantity, cost, day, symbol="TST", isin="", source="typed", **more):
    return Lot(symbol, day, D(quantity), D(cost), "EUR", source, isin=isin, **more)


def owned(quantity, symbol="TST", isin=ISIN):
    return Holding(symbol, isin, symbol, D(quantity), "EUR", "statement")


def run(records, parts=(), typed=(), separate=(), listed=None, year=2026, answers=None, **choices):
    engine = Engine(load_rules(year), Rates(), choices=choices)
    return engine._run(history.merge(records, list(parts), [("typed.csv", list(typed), list(separate))], listed, year, engine, answers))


def quiet(r, *but):
    return [q.text for q in r.questions if q.topic != "market"] == list(but)


def asked(r, topic="earlier years"):
    return [q.text for q in r.questions if q.topic == topic]


BUY, SELL = trade(10, -100, date(2024, 5, 6)), trade(-4, 90, date(2026, 5, 6))


def test_a_number_of_shares_after_a_split_with_thirds():
    """A whole number stays as it is, without zeros at the end. A real part of a share keeps eight digits."""
    assert [str(history.rounded(D(x))) for x in ("100", "4.9999999999", "100.00000001", "0.123456789")] == ["100", "5", "100", "0.12345679"]


def test_a_purchase_in_two_documents_counts_once():
    more = trade(5, -80, date(2025, 2, 3))
    whole = Records(earlier=[replace(BUY, source="all"), replace(more, source="all")], trades=[SELL], holdings=[owned(11)])
    r = run(whole, [Records(trades=[BUY]), Records(trades=[more])])
    assert r.totals["cost"] == 48 and not asked(r) and not asked(r, "holding")          # 180 for 15, 12 each
    # Two equal purchases on one day in one document are two purchases.
    assert run(Records(trades=[SELL], holdings=[owned(16)]), [Records(trades=[BUY, replace(BUY, seq=1)])]).totals["cost"] == 40
    # A document that lacks a purchase between the ones it shares with another is not complete.
    late = trade(1, -20, date(2025, 6, 2), source="all")
    whole.earlier += [late]
    r = run(whole, [Records(trades=[replace(x, source="one year") for x in (BUY, late)])])
    assert len(asked(r)) == 1 and "all and one year show some of the same purchases and sales, but not all" in asked(r)[0]


def test_a_purchase_that_you_entered_and_a_statement_shows():
    r = lambda *a, **k: run(Records(trades=[SELL], holdings=[owned(k.pop("left", 6))]), [Records(trades=[BUY])], *a, **k)
    day = date(2024, 5, 6)
    assert r([bought(10, 100, day)]).totals["cost"] == 40 and not asked(r([bought(10, "100.50", day)]))
    fewer = r([bought(4, 40, day)], left=10)            # what a sale left, or a purchase at another broker
    assert fewer.totals["cost"] == 40 and "you entered 4 for 40 EUR, but trades 2024 shows 10 for 100 EUR" in asked(fewer)[0]
    other = r([bought(10, 160, day)])
    assert other.totals["cost"] == 40 and asked(other) == ["TST bought on 2024-05-06: you entered 10 for 160 EUR, but trades 2024 shows 10 for 100 EUR. The draft uses the document and leaves out "
                                                          "your line. If yours is another purchase, add a column named separate with yes in that line."]
    assert asked(r([bought(12, 120, day)])) and asked(r([replace(bought(10, 100, day), currency="USD")]))
    both = r([], [bought(10, 160, day)], left=16)
    assert both.totals["cost"] == 52 and not asked(both) and not asked(both, "holding")      # 260 for 20
    assert r([bought(10, 160, date(2024, 5, 7))], left=16).totals["cost"] == 52              # another day
    settled = replace(BUY, settled=date(2024, 5, 8))
    assert run(Records(trades=[SELL]), [Records(trades=[settled])], [bought(10, 100, date(2024, 5, 8))]).totals["cost"] == 40
    # Two files with purchases can both hold it, too.
    merged = history.merge(Records(trades=[SELL]), [], [("old.csv", [bought(10, 100, day)], [bought(3, 30, day)]), ("new.csv", [bought(10, 100, day)], [bought(3, 30, day)])], None, 2026, None)
    assert sorted(x.quantity for x in merged.lots) == [3, 10] and not merged.questions


def test_a_purchase_added_to_the_saved_file_by_hand(archive):
    """10 more, bought in 2022 for 300 dollars and never entered before. The line has no price to deduct, so its whole price counts."""
    for year in (2023, 2024, 2025):
        archive.write(archive.year(year, f'earlier = ["../out/{year}"]' if year > 2023 else ""))
    saved = archive.path / "out" / "2026" / "Покупки за 2026.csv"
    saved.write_text(saved.read_text("utf-8-sig") + f"TST,{ISIN},2023-05-04,10,300,USD,,,found later\n", "utf-8")
    r = archive.draft(archive.year(2026, 'earlier = ["../out/2026"]'))
    # 32 were left for 848 euros. With 10 for 240 they are 42 for 1088, and 16 of them cost 414.48.
    assert abs(r.totals["cost"] - D("414.48")) < D("0.02") and not asked(r)
    saved.write_text("\n".join(x for n, x in enumerate(saved.read_text("utf-8").splitlines()) if not n or "found later" in x), "utf-8")
    assert cli.purchases(saved, 2026)[2][0] == 2026


def test_the_broker_of_a_purchase_that_you_typed_in(tmp_path):
    """The app's own file can name several places where a share is known in `platform`, so that isn't where it was bought."""
    path, head = tmp_path / "p.csv", "symbol,acquired,quantity,cost,currency,platform,broker"
    path.write_text(head + "\nTST,2020-01-02,1,1,EUR,,ibkr\nTST,2020-01-02,1,1,EUR,,REVOLUT\nTST,2020-01-02,1,1,EUR,,Third\nTST,2020-01-02,1,1,EUR,Revolut,\nTST at Revolut,2020-01-02,1,1,EUR,,\nTST,2020-01-02,1,1,EUR,,\n")
    assert [x.broker for x in cli.purchases(path, 2026)[0]] == ["Interactive Brokers", "Revolut", "Third", "Revolut", "Revolut", ""]
    path.write_text(head + ",deductible\nTST,2020-01-02,1,1,EUR,Revolut,,1\nTST,2020-01-02,1,1,EUR,Interactive Brokers and Revolut,Revolut,1\n")
    assert [x.broker for x in cli.purchases(path, 2026)[2][2]] == ["", "Revolut"]


def test_a_column_named_separate(tmp_path):
    (tmp_path / "p.csv").write_text(f"{HEAD},separate\nTST,2024-05-06,1,10,EUR,x,\nTST,2024-05-06,2,20,EUR,x,yes\n")
    rows, separate, saved = cli.purchases(tmp_path / "p.csv", 2026)
    assert ([x.quantity for x in rows], [x.quantity for x in separate], saved) == ([1], [2], None)


def test_the_saved_file_wins_over_older_documents():
    """It already took off what was sold. A document that shows something else is named."""
    listed = (2026, "saved.csv", [bought(6, 60, date(2024, 5, 6), isin=ISIN, deductible=D(60), deductible_currency="EUR")])
    sold = trade(-4, 90, date(2025, 5, 6))
    now = lambda: Records(trades=[replace(SELL, quantity=D(-3))], holdings=[owned(3)])
    old = [Records(trades=[BUY]), Records(trades=[sold])]
    r = run(now(), old, listed=listed)
    assert r.totals["cost"] == 30 and not asked(r) and not asked(r, "holding")
    r = run(now(), old[:1], listed=listed)
    assert r.totals["cost"] == 30 and asked(r)[0].startswith("saved.csv has 6 TST, but the older documents leave 10.")
    r = run(now(), [*old, Records(trades=[trade(2, -50, date(2025, 7, 1), source="new")])], listed=listed)
    assert r.totals["cost"] == 30 and asked(r)[0].startswith("new shows a purchase of TST on 2025-07-01 that is not in saved.csv.")
    r = run(now(), [Records(trades=[trade(5, -50, date(2025, 7, 1), "OTH", "US0000TEST02")])], listed=listed)
    assert asked(r)[0].startswith("saved.csv doesn't have OTH (US0000TEST02), but the older documents leave 5 of them.") and "5 OTH" in asked(r, "holding")[0]
    dearer = (2026, "saved.csv", [bought(6, 90, date(2024, 5, 6), isin=ISIN)])
    assert asked(run(now(), old, listed=dearer)) == ["saved.csv says that you paid 90 EUR for 6 TST bought on 2024-05-06, but by the older documents it was 60 EUR. "
                                                         "The draft uses saved.csv. Check which one is right."]
    dollars = [Records(trades=[replace(t, currency="USD") for t in p.trades]) for p in old]
    assert "it was 60 USD." in asked(run(now(), dollars, listed=listed))[0]


def test_purchases_that_you_entered_next_to_the_saved_file():
    """Last year's own list of purchases is still in the profile. The saved file already dealt with them, also with those that count separately."""
    saved = replace(bought(10, 100, date(2024, 5, 6), isin=ISIN, deductible=D(80), deductible_currency="EUR"), source="trades")
    listed = (2026, "saved.csv", [saved])
    typed = [bought(4, 20, date(2023, 5, 8)), bought(12, 120, date(2024, 5, 6)), bought(5, 50, date(2023, 6, 8), "OTH")]
    r = run(Records(trades=[SELL], holdings=[owned(6)]), typed=typed, listed=listed)
    assert r.totals["cost"] == 32 and not asked(r, "holding")
    assert asked(r) == ["saved.csv says what was left of all your purchases when 2026 began, so the draft doesn't count these lines of typed.csv: TST of 2023-05-08, TST of 2024-05-06, OTH of 2023-06-08. "
                        "saved.csv has TST of 2024-05-06 too, but with another number or another price. Check which one is right. If they are in an earlier return, delete them from your file. If one is new, add what was left of it to saved.csv."]
    r = run(Records(trades=[SELL], holdings=[owned(7)]), separate=typed[:1], typed=[bought(1, 20, date(2026, 1, 5))], listed=listed)
    assert r.totals["cost"] == cents(D(100) / 11 * 4) and [h["acquired"].year for h in r.holdings] == [2024, 2026]
    assert len(asked(r)) == 1 and "these lines of typed.csv: TST of 2023-05-08. If they are" in asked(r)[0]


@pytest.mark.parametrize("typed, saved, known", [
    ([(10, 100, "x")], [(10, 100, "trades")], True),                        # the statement of last year won
    ([(10, 100, "x")], [(4, 40, "x")], True),                               # a sale took a part
    ([(10, 100, "x")], [(4, 40, "trades")], False),                         # that can be another purchase
    ([(2, 24, "x")], [("0.03", "0.37", "x")], True),                        # cents
    ([(10, 100, "x")], [(20, 100, "x")], True),                             # a split
    ([(10, 100, "x")], [(10, 130, "x")], False),
    ([(4, 40, "x")], [(10, 100, "x")], False),
    ([(10, 100, "x"), (5, 50, "x")], [(10, 100, "trades"), (5, 50, "x")], True),
    ([(10, 100, "x"), (5, 50, "x")], [(10, 100, "trades")], False),         # only one of the two is in it
    ([(10, 100, "x"), (5, 50, "x")], [(15, 150, "trades")], True),
    ([(10, 100, "x"), (10, 100, "x")], [(10, 100, "x")], False),
])
def test_which_typed_lines_the_saved_file_shows(typed, saved, known):
    lots = lambda rows: [replace(bought(q, cost, date(2024, 5, 6)), source=source) for q, cost, source in rows]
    r = history.merge(Records(), [], [("typed.csv", lots(typed), [])], (2026, "saved.csv", lots(saved)), 2026, Engine(load_rules(2026), Rates()))
    assert [(x.quantity, x.cost) for x in r.lots] == [(D(q), D(cost)) for q, cost, _ in saved]
    assert (not r.questions) == known


@pytest.mark.parametrize("lots", ["fifo", "average"])
def test_a_typed_line_that_counts_separately_stays_in_the_profile(archive, lots):
    """It is copied from year to year, next to the folder of the year before. Bought 10 + 5, sold 15, bought 10 for 3000, sold 5: these cost 1500 dollars."""
    line = f"{HEAD},separate\nTST,2023-05-04,5,500,USD,mine,yes\n"
    years = {2023: [("2023-05-04", 10, -1000)], 2024: [("2024-06-03", -15, 3000)], 2025: [("2025-03-03", 10, -3000)], 2026: [("2026-05-04", -5, 2000)]}
    for year, trades in years.items():
        archive.trades, archive.owned = trades, {2023: 15, 2024: 0, 2025: 10, 2026: 5}[year]
        folder = archive.year(year, f'opening_purchases = "p.csv"\nchoices = {{lots = "{lots}"}}\n' + (f'earlier = ["../out/{year}"]' if year > 2023 else ""))
        (folder / "p.csv").write_text(line)
        archive.write(folder)
    r = archive.draft(folder)
    assert abs(r.totals["cost"] - cents(1500 / D("1.10"))) < D("0.02") and [(h["acquired"], h["quantity"], h["cost"]) for h in r.holdings] == [(date(2025, 3, 3), 5, 1500)]
    assert ["these lines of p.csv: TST of 2023-05-04. If they are in an earlier return, delete them" in q for q in asked(r)] == [True] and not asked(r, "holding")


@pytest.mark.parametrize("lots", ["fifo", "average"])
@pytest.mark.parametrize("separate", ["", "yes"])
def test_a_typed_purchase_of_the_next_year_waits_for_its_own_return(archive, lots, separate):
    """10 TST cost 500 in 2024, and 2 cost 100 and were sold in 2025. The 10 left were sold on 5 January. The 10 bought for 1000 after that are not part of either sale."""
    more = f'opening_purchases = "p.csv"\nemployment = {{}}\nchoices = {{lots = "{lots}"}}\n[isins]\nTST = "{ISIN}"\n'
    list_of = f"{HEAD},separate\nTST,2024-03-04,10,500,EUR,mine,\nTST,2026-01-08,10,1000,EUR,mine,{separate}\n"
    years = {2025: [("2025-03-03", 2, -100), ("2025-05-05", -2, 130)], 2026: [("2026-01-05", -10, 1100)]}
    for year, trades in years.items():
        folder = archive.path / f"in{year}"
        folder.mkdir()
        archive.texts[(folder / "t.pdf").resolve()] = orders(*(("EUR", "TST", day, "NYSE", q, amount) for day, q, amount in trades), isins=[("TST", ISIN)], year=year)
        (folder / "t.pdf").write_bytes(b"invented")
        (folder / "p.csv").write_text(list_of)
        (folder / "profile.toml").write_text(f"year = {year}\n" + ('earlier = ["../out/2026"]\n' if year == 2026 else "") + more + '[[documents]]\ntype = "ibkr-trades"\nfile = "t.pdf"\n')
        r = archive.draft(folder)
        assert asked(r, "typed day") == (["10 TST of 2026-01-08 in mine were bought after 2025, so the draft leaves them out. Check the day. If it's right, keep them for the next return."] if year == 2025 else [])
        archive.write(folder)
    assert "2026-01-08" not in (archive.path / "out/2026/Покупки за 2026.csv").read_text("utf-8")
    assert r.totals["cost"] == 500 and [(x["acquired"], x["quantity"], x["cost"]) for x in r.purchases_left] == [(date(2026, 1, 8), 10, 1000)]


def used_up(document, day):
    return (f"{document} shows a purchase of TST on {day} that saved.csv doesn't list, because later sales used it up. It still counts for the average price. saved.csv already has that if the "
            "return it comes from was made with this document. If not, make that return again with it, or the tax can be wrong.")


def test_an_older_purchase_that_is_not_in_the_saved_file():
    """The file was made with a purchase that is not on file any more, so the documents alone don't add up to it."""
    buy = [trade(4, -40, date(2023, 1, 10)), trade(3, -60, date(2023, 3, 1))]
    old = lambda sold, *more, **k: [Records(trades=[*buy, *more]), Records(trades=[trade(-sold, 90, date(2024, 5, 6))], **k)]
    saved = lambda *lots: (2026, "saved.csv", [bought(q, cost, day, isin=ISIN) for q, cost, day in lots])
    now = lambda n: Records(trades=[trade(-2, 90, date(2026, 5, 6))], holdings=[owned(n)])
    typed, whole = (4, 80, date(2023, 2, 1)), (3, 60, date(2023, 3, 1))
    named = "trades 2023 shows a purchase of TST on 2023-01-10 that is not in saved.csv. The draft uses saved.csv and leaves that purchase out. If you still had some of these shares when 2026 began, add them to saved.csv."
    r = run(now(5), old(5), listed=saved(typed, whole), lots="fifo")
    assert r.totals["cost"] == 40 and not asked(r)              # the oldest were sold first, and more were sold than it had
    # The list takes the oldest first, but the price is the average of all, so the file can be right or wrong.
    assert asked(run(now(5), old(5), listed=saved(typed, whole))) == [used_up("trades 2023", "2023-01-10")]
    assert not asked(run(now(0), old(8), listed=saved((2, 40, whole[2])), lots="fifo"))         # the sale went on into the next purchase
    assert asked(run(now(5), old(5), listed=saved(typed, whole), shares_left="spread")) == [named]          # with a part of each sold, some of it would still be in the file
    assert asked(run(now(5), old(3), listed=saved(typed, whole), lots="fifo")) == [named]       # fewer were sold than it had
    late = asked(run(now(5), old(5, trade(1, -20, date(2023, 4, 1))), listed=saved(typed, whole), lots="fifo"))
    assert len(late) == 1 and "a purchase of TST on 2023-04-01" in late[0]
    # More was sold than the documents have, and a later purchase is not in the file.
    over = [Records(trades=[trade(-5, 90, date(2023, 1, 6)), trade(2, -40, date(2023, 1, 20)), trade(3, -60, date(2023, 3, 1))])]
    assert "shows a purchase of TST on 2023-01-20" in asked(run(now(1), over, listed=saved(whole)))[0]
    split = Split(date(2024, 1, 5), (ISIN, "TST"), (ISIN, "TST"), D(2), D(1), D(7), D(14), "account 2024")
    after = saved(typed, (6, 60, whole[2]))
    assert not asked(run(now(4), old(9, splits=[split]), listed=after, lots="fifo")) and asked(run(now(4), old(5, splits=[split]), listed=after, lots="fifo")) == [named]


def test_a_saved_list_from_a_return_with_the_other_choice_about_the_shares_left():
    """10 for 100 and 10 for 200, then 10 sold: 10 are left, and 150 to deduct. A list with 5 of each says the same as one with the second 10, and so does one with 3 and 7 after a change of mind."""
    first, second = date(2024, 2, 1), date(2024, 3, 1)
    old = lambda: [Records(trades=[trade(10, -100, first), trade(10, -200, second), trade(-10, 400, date(2024, 6, 3))])]
    saved = lambda *lots: (2026, "saved.csv", [replace(bought(q, cost, day, isin=ISIN), deductible=D(left), deductible_currency="EUR") for q, cost, day, left in lots])
    now = lambda n=8: Records(trades=[trade(-2, 90, date(2026, 5, 6))], holdings=[owned(n)])
    for listed in (saved((5, 50, first, 75), (5, 100, second, 75)), saved((10, 200, second, 150)), saved((3, 30, first, 45), (7, 140, second, 105))):
        for how in ("oldest", "spread"):
            r = run(now(), old(), listed=listed, shares_left=how)
            assert r.totals["cost"] == 30 and not asked(r) and sum(h["quantity"] for h in r.holdings) == 8
    assert asked(run(now(), old(), listed=saved((5, 50, first, 75), (5, 100, second, 75)), lots="fifo"))           # then it matters which ones are left
    # More still to deduct, more shares, another day, another price.
    for wrong in (saved((10, 200, second, 200)), saved((6, 60, first, 90), (5, 100, second, 75)), saved((5, 50, date(2024, 2, 2), 75), (5, 100, second, 75))):
        assert asked(run(now(), old(), listed=wrong)), wrong
    assert asked(run(now(), old(), listed=saved((5, 90, first, 75), (5, 100, second, 75)), shares_left="spread"))


def test_a_saved_list_with_more_shares_of_one_day_than_were_bought_that_day():
    """10 for 100, and a month later 10 for 200. The list has the second purchase twice, so its days, prices and number of shares each look right."""
    old = Records(trades=[trade(10, -100, date(2024, 5, 6)), trade(10, -200, date(2024, 6, 3))])
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6))])
    line = bought(10, 200, date(2024, 6, 3), isin=ISIN, deductible=D(150), deductible_currency="EUR")
    for choice in ({}, {"shares_left": "oldest"}, {"shares_left": "spread"}):
        r = run(now(), [old], listed=(2026, "saved.csv", [line, line]), **choice)
        assert r.totals["cost"] == 60 and "saved.csv has 20 TST bought on 2024-06-03, but the older documents show only 10. The draft uses saved.csv. Check which one is right." in asked(r)
    right = [bought(10, 100, date(2024, 5, 6), isin=ISIN, deductible=D(150), deductible_currency="EUR"), line]
    assert not asked(run(now(), [old], listed=(2026, "saved.csv", right)))
    two = Records(trades=[*old.trades, trade(10, -200, date(2024, 6, 3), seq=1)])       # bought twice that day, and the 10 of May were sold
    two.trades.append(trade(-10, 150, date(2025, 3, 3)))
    assert not asked(run(now(), [two], listed=(2026, "saved.csv", [replace(line, deductible=D("166.67"))] * 2)))


def test_a_wrong_price_of_a_purchase_that_was_used_up():
    """10 for 100 and 10 for 200, then 10 sold. The list has a part of each, as a return with "spread" leaves it, but 90 for 5 that cost 50."""
    old = Records(trades=[trade(10, -100, date(2024, 5, 6)), trade(10, -200, date(2024, 6, 3)), trade(-10, 250, date(2025, 3, 3))])
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6))])
    lines = lambda paid: (2026, "saved.csv", [bought(5, paid, date(2024, 5, 6), isin=ISIN, deductible=D(75), deductible_currency="EUR"),
                                              bought(5, 100, date(2024, 6, 3), isin=ISIN, deductible=D(75), deductible_currency="EUR")])
    for choice in ("oldest", "spread"):
        r = run(now(), [old], listed=lines(90), shares_left=choice)
        assert r.totals["cost"] == 60 and asked(r) == ["saved.csv says that you paid 90 EUR for 5 TST bought on 2024-05-06, but by the older documents it was 50 EUR. The draft uses saved.csv. Check which one is right."]
        assert not asked(run(now(), [old], listed=lines(50), shares_left=choice))


def test_a_wrong_sum_that_later_sales_can_deduct():
    """10 for 100 and 10 for 200, then 10 sold at the average of 15, so 150 is left to deduct. The list says 175."""
    old = Records(trades=[trade(10, -100, date(2024, 5, 6)), trade(10, -200, date(2024, 6, 3)), trade(-10, 250, date(2025, 3, 3))])
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6))])
    lines = lambda first: (2026, "saved.csv", [bought(5, 50, date(2024, 5, 6), isin=ISIN, deductible=D(first), deductible_currency="EUR"),
                                               bought(5, 100, date(2024, 6, 3), isin=ISIN, deductible=D(75), deductible_currency="EUR")])
    for choice in ("oldest", "spread"):
        r = run(now(), [old], listed=lines(100), shares_left=choice)
        assert r.totals["cost"] == 70 and asked(r) == [         # 4 of 10 that cost 175
            "By saved.csv, later sales of TST can still deduct 175.00 EUR, but by the other files it's 150.00. The draft uses saved.csv. "
            "That is right if the return it comes from had other choices or more documents. If not, make that return again with all of these files, or the tax can be wrong."]
        assert not asked(run(now(), [old], listed=lines(75), shares_left=choice))
    # The list of a return that counted the oldest first has only the ones of June. With the average they deduct 150, with their own price 200.
    june = lambda deducts: (2026, "saved.csv", [bought(10, 200, date(2024, 6, 3), isin=ISIN, deductible=D(deducts), deductible_currency="EUR")])
    for choices, right, start in (({"shares_left": "oldest"}, 150, "trades 2024 shows a purchase of TST on 2024-05-06 that saved.csv doesn't list, because later sales used it up. It still counts for the average price. By saved.csv, later sales of TST "),
                                  ({"shares_left": "spread"}, 150, "trades 2024 shows a purchase of TST on 2024-05-06 that is not in saved.csv. By saved.csv, later sales of TST "),
                                  ({"lots": "fifo"}, 200, "By saved.csv, sales of the TST bought on 2024-06-03 ")):
        r = run(now(), [old], listed=june(175), **choices)
        assert r.totals["cost"] == 70 and len(asked(r)) == 1 and asked(r)[0].startswith(start + f"can still deduct 175.00 EUR, but by the other files it's {right}.00. The draft uses saved.csv."), choices
        assert not asked(run(now(), [old], listed=june(right), **choices))
    # A purchase that only the list has: no document says how much of it was deducted.
    assert not asked(run(now(), [Records(trades=old.trades[1:2])], listed=lines(100)))
    # The same purchases, typed in and not on a statement.
    typed = [bought(10, 100, date(2024, 5, 6)), bought(10, 200, date(2024, 6, 3))]
    assert [x for x in asked(run(now(), [Records(trades=old.trades[2:])], typed, listed=lines(100))) if "can still deduct 175.00 EUR, but by the other files it's 150.00" in x]


def test_a_wrong_sum_of_one_purchase_when_the_oldest_counts_first():
    """10 for 100 and 10 for 200, nothing sold. The list lets the first ones deduct 120 and the others 180, which is 300 again."""
    old = Records(trades=[trade(10, -100, date(2024, 5, 6)), trade(10, -200, date(2024, 6, 3))])
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6))])
    lines = lambda *deducts: (2026, "saved.csv", [bought(10, paid, day, isin=ISIN, deductible=D(x), deductible_currency="EUR") for paid, day, x in zip((100, 200), (date(2024, 5, 6), date(2024, 6, 3)), deducts)])
    r = run(now(), [old], listed=lines(120, 180), lots="fifo")
    assert r.totals["cost"] == 48 and len(asked(r)) == 1 and "sales of the TST bought on 2024-05-06 can still deduct 120.00 EUR, but by the other files it's 100.00." in asked(r)[0]
    assert not asked(run(now(), [old], listed=lines(100, 200), lots="fifo"))
    assert not asked(run(now(), [old], listed=lines(120, 180)))         # with the average price only the sum counts
    # A list with the average price has a question of its own, and an older line that you typed in and sold since isn't named next to it.
    typed = [bought(5, 90, date(2023, 5, 4))]
    sold = Records(trades=[*old.trades, trade(-7, 90, date(2025, 3, 3))])       # 390 for 25, so 280.80 for the 18 that are left: 8 for 80 and 10 for 200
    average = (2026, "saved.csv", [bought(8, 80, date(2024, 5, 6), isin=ISIN, deductible=D("124.80"), deductible_currency="EUR"), bought(10, 200, date(2024, 6, 3), isin=ISIN, deductible=D(156), deductible_currency="EUR")])
    r = [q.text for q in run(now(), [sold], typed, listed=average, lots="fifo").questions if "saved" in q.text]
    assert len(r) == 1 and "has the average price for TST. You chose the oldest purchase first" in r[0]
    assert not asked(run(now(), [sold], typed, listed=average, shares_left="oldest"))


def test_a_saved_list_that_does_not_know_a_liquidating_payment():
    """10 for 100, and 30 paid by the company that can count as a liquidation share. The payment has a question of its own, so 100 and 70 are both right next to it."""
    old = Records(trades=[trade(10, -100, date(2024, 5, 6))], dividends=[Dividend("TST", ISIN, "Test", date(2024, 12, 18), D(30), D(0), "EUR", "old", liquidating=True)])
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6))])
    lines = lambda deducts: (2026, "saved.csv", [bought(10, 100, date(2024, 5, 6), isin=ISIN, deductible=D(deducts), deductible_currency="EUR")])
    for choice, deducts, asks in (("liquidation", 100, 0), ("liquidation", 70, 0), ("liquidation", 140, 1), ("liquidation", 50, 1), ("dividend", 100, 0), ("dividend", 70, 1)):
        r = asked(run(now(), [old], listed=lines(deducts), liquidating_payment=choice))
        assert len([x for x in r if "that can be a liquidation share" in x]) == 1 and len([x for x in r if "by the other files" in x]) == asks, (choice, deducts)


def test_a_wrong_line_when_an_older_sale_has_no_purchase_on_file():
    """10 typed in for an earlier return and deleted since. The statement shows 4 of them sold, and 10 more bought. The day of the others can still be checked."""
    old = Records(trades=[trade(-4, 60, date(2025, 3, 3)), trade(10, -200, date(2025, 6, 2))])
    now = lambda: Records(trades=[trade(-8, 200, date(2026, 5, 6))])
    first = bought(6, 60, date(2024, 5, 6), isin=ISIN, deductible=D("97.50"), deductible_currency="EUR")
    line = bought(10, 200, date(2025, 6, 2), isin=ISIN, deductible=D("162.50"), deductible_currency="EUR")
    for typed in ([], [bought(10, 100, date(2024, 5, 6))]):
        for own, text in (([line], ""), ([line, line], "saved.csv has 20 TST bought on 2025-06-02, but the older documents show only 10."),
                          ([replace(line, cost=D(290))], "saved.csv says that you paid 290 EUR for 10 TST bought on 2025-06-02, but by the older documents it was 200 EUR.")):
            r = asked(run(now(), [old], typed, listed=(2026, "saved.csv", [first, *own])))
            assert [x.split(" The draft uses")[0] for x in r] == [text] * bool(text)


def test_a_wrong_sum_after_a_sale_without_a_purchase():
    """5 sold in 2023 that no file shows as bought, so nothing was left. Then 10 for 100 and 10 for 200, and 10 sold: 150 is left to deduct."""
    old = Records(trades=[trade(-5, 60, date(2023, 2, 1)), trade(10, -100, date(2024, 5, 6)), trade(10, -200, date(2024, 6, 3)), trade(-10, 250, date(2025, 3, 3))])
    for deducts, asks in ((150, 0), (175, 1)):
        r = asked(run(Records(trades=[trade(-4, 90, date(2026, 5, 6))]), [old], listed=(2026, "saved.csv", [bought(10, 200, date(2024, 6, 3), isin=ISIN, deductible=D(deducts), deductible_currency="EUR")])))
        assert len([x for x in r if "can still deduct 175.00 EUR, but by the other files it's 150.00." in x]) == asks and len(r) == asks


def test_all_shares_of_a_day_with_two_prices():
    """10 for 100 and 10 for 300 on one day. All 20 cost 400, a part of them anything between 10 and 30 each."""
    old = Records(trades=[trade(10, -100, date(2024, 5, 6)), trade(10, -300, date(2024, 5, 6), seq=1)])
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6))])
    lines = lambda paid: (2026, "saved.csv", [bought(20, paid, date(2024, 5, 6), isin=ISIN, deductible=D(400), deductible_currency="EUR")])
    assert not asked(run(now(), [old], listed=lines(400)))
    assert ["you paid 250 EUR for 20 TST bought on 2024-05-06, but by the older documents it was 400 EUR" in x for x in asked(run(now(), [old], listed=lines(250)))] == [True]


def test_a_wrong_line_that_the_other_lines_of_its_day_hide():
    """10 for 100 and 10 for 300 on one day, then 10 sold. The list has 5 for 20 (really 50) and 5 for 150, and 170 for 10 could be a mix of the two prices."""
    old = Records(trades=[trade(10, -100, date(2024, 5, 6)), trade(10, -300, date(2024, 5, 6), seq=1), trade(-10, 250, date(2025, 3, 3))])
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6))])
    lines = lambda *paid: (2026, "saved.csv", [bought(5, x, date(2024, 5, 6), isin=ISIN, deductible=D(100), deductible_currency="EUR") for x in paid])
    for paid, text in (((50, 150), ""), ((20, 150), "you paid 170 EUR for 10 TST bought on 2024-05-06, but by the older documents it was 200 EUR."), ((50, 240), "you paid 290 EUR for 10 TST bought on 2024-05-06, but by the older documents it was 200 EUR.")):
        r = asked(run(now(), [old], listed=lines(*paid), shares_left="spread"))
        assert len(r) == bool(text) and all(text in x for x in r)


def test_a_right_list_from_a_return_that_counted_the_oldest_first():
    """5 for 100, then 10 for 100 and 10 for 300 on one day, then 9 sold. With the oldest first 6 for 60 and 10 for 300 are left. The average price leaves 16 of 25 that cost 500, so 320."""
    old = Records(trades=[trade(5, -100, date(2023, 11, 2)), trade(10, -100, date(2024, 2, 8)), trade(10, -300, date(2024, 2, 8), seq=1), trade(-9, 250, date(2025, 3, 3))])
    line = lambda n, paid: bought(n, paid, date(2024, 2, 8), isin=ISIN, deductible=D(paid), deductible_currency="EUR")
    for choice in ("oldest", "spread"):
        r = asked(run(Records(trades=[trade(-4, 90, date(2026, 5, 6))]), [old], listed=(2026, "saved.csv", [line(6, 60), line(10, 300)]), shares_left=choice))
        assert len(r) == 1 and "shows a purchase of TST on 2023-11-02 that" in r[0] and "can still deduct 360.00 EUR, but by the other files it's 320.00." in r[0] and "had other choices" in r[0]


def test_older_lines_that_were_deleted_after_the_file_was_saved():
    """10 typed in and 12 on a statement, 10 sold. Oldest first, the file lists the 12, and without the typed lines the statement leaves 2."""
    documents = lambda: Records(trades=[trade(12, -120, date(2024, 6, 3), source="old"), trade(-10, 300, date(2025, 3, 3), source="old")])
    now = lambda: Records(trades=[trade(-4, 100, date(2026, 5, 4), source="now")], holdings=[owned(8)])
    listed = (2026, "saved.csv", [bought(12, 120, date(2024, 6, 3), source="old")])
    r = run(now(), [documents()], listed=listed, shares_left="oldest")
    assert r.totals["cost"] == 40 and asked(r) == [
        "saved.csv has 12 TST, but the older documents leave 2. The draft uses saved.csv. Check if a purchase, a sale or an older statement is missing. "
        "If you deleted lines with older purchases from your own file, that can explain it."]
    typed = [bought(10, 80, date(2023, 5, 4))]
    right = (2026, "saved.csv", [replace(listed[2][0], deductible=D("109.09"), deductible_currency="EUR")])         # 200 for 22, so 109.09 for 12
    assert not asked(run(now(), [documents()], typed, listed=right, shares_left="oldest")) and not asked(run(now(), [documents()], typed, listed=listed, lots="fifo"))
    dearer = asked(run(now(), [documents()], [replace(typed[0], cost=D(800))], listed=right, shares_left="oldest"))
    assert len(dearer) == 1 and "these lines of typed.csv: TST of 2023-05-04." in dearer[0]
    assert "deleted" not in asked(run(now(), [documents()], listed=listed, shares_left="spread"))[0]         # a part of each purchase: an older one would still be in the file
    unsold = Records(trades=documents().trades[:1])
    more = (2026, "saved.csv", [bought(15, 150, date(2024, 6, 3), source="old")])
    assert "deleted" not in asked(run(now(), [unsold], listed=more, lots="fifo"))[0]    # nothing was sold, so nothing can be missing from the list
    paid = (2026, "saved.csv", [bought(12, 500, date(2024, 6, 3), source="old")])
    r = asked(run(now(), [documents()], listed=paid, lots="fifo"))
    assert len(r) == 2 and r[0].startswith("saved.csv says that you paid 500 EUR for 12 TST bought on 2024-06-03, but by the older documents it was 120 EUR.") and "deleted" not in r[1]


def test_an_older_statement_that_the_saved_file_was_made_without():
    """10 typed in last year. A statement added now shows 5 more, bought before them, and 5 sold after both."""
    old = [Records(trades=[trade(5, -50, date(2024, 1, 10)), trade(-5, 100, date(2024, 6, 3))])]
    typed = [bought(10, 300, date(2024, 3, 1))]
    listed = (2026, "saved.csv", [bought(10, 300, date(2024, 3, 1), isin=ISIN)])
    now = lambda: Records(trades=[trade(-3, 90, date(2026, 5, 6))], holdings=[owned(7)])
    for lines in (typed, []):
        r = run(now(), old, lines, listed=listed, shares_left="spread")
        assert r.totals["cost"] == 90 and "shows a purchase of TST on 2024-01-10 that is not in saved.csv" in asked(r)[0]
        assert not asked(run(now(), old, lines, listed=listed, lots="fifo"))
        # Oldest first in the list, average price: 350 for 15, so the 10 left cost 233.33 and not 300. The list alone doesn't show that.
        r = asked(run(now(), old, lines, listed=listed, shares_left="oldest"))
        assert r == [used_up("trades 2024", "2024-01-10")] if not lines else len(r) == 1 and r[0].startswith(used_up("trades 2024", "2024-01-10").split(" saved.csv already")[0]) and \
            "By saved.csv, later sales of TST can still deduct 300.00 EUR, but by the other files it's 233.33." in r[0]         # without the typed line nothing says what the 10 can deduct
        known = (2026, "saved.csv", [replace(listed[2][0], deductible=D("233.33"), deductible_currency="EUR")])
        r = run(now(), old, lines, listed=known, shares_left="oldest")
        assert r.totals["cost"] == 70 and not asked(r)
        dollars = [Records(trades=[replace(t, currency="USD") for t in old[0].trades])]         # without an exchange rate nobody can tell
        assert asked(run(now(), dollars, lines, listed=known, shares_left="oldest")) == [used_up("trades 2024", "2024-01-10")]


def test_a_new_isin_between_the_purchases_and_the_saved_file():
    """4 typed in for 80 and 10 on a statement for 100, 5 sold, then 2 for 1 under a new ISIN: 18 are left. By average price they cost 180 / 14 x 9 = 115.71."""
    split = Split(date(2025, 3, 3), (ISIN, "TST"), ("US0000TEST02", "NEW"), D(2), D(1), D(9), D(18), "account 2025")
    old = [Records(trades=[BUY, trade(-5, 100, date(2024, 6, 3))]), Records(splits=[split])]
    lot = lambda q, cost, day, deductible: bought(q, cost, day, "NEW", "US0000TEST02", deductible=D(deductible), deductible_currency="EUR")
    now = lambda: Records(trades=[trade(-4, 90, date(2026, 5, 6), "NEW", "US0000TEST02")], holdings=[owned(14, "NEW", "US0000TEST02")])
    typed = [bought(4, 80, date(2023, 5, 4))]
    r = run(now(), old, typed, listed=(2026, "saved.csv", [lot(18, 90, BUY.traded, "115.71")]), shares_left="oldest")
    assert r.totals["cost"] == D("25.71") and quiet(r)
    part = [lot("5.1428", "51.43", typed[0].acquired, "33.06"), lot("12.8572", "64.29", BUY.traded, "82.65")]        # a part of each sold
    r = run(now(), old, typed, listed=(2026, "saved.csv", part))
    assert r.totals["cost"] == D("25.71") and quiet(r)


@pytest.mark.parametrize("choices, cost", [({}, 35), ({"shares_left": "spread"}, 35), ({"lots": "fifo"}, 30), ({"rate_date": "settled"}, 35)])
def test_a_purchase_on_the_day_when_another_one_is_settled(choices, cost):
    """10 for 100 and 5 for 75 a day later, so 11.67 each on average."""
    buys = [trade(10, -100, date(2024, 3, 6), settled=date(2024, 3, 7), seq=1), trade(5, -75, date(2024, 3, 7), settled=date(2024, 3, 8), seq=2)]
    days = [t.settled if "rate_date" in choices else t.traded for t in buys]
    for listed in days, [t.traded for t in buys]:           # also if last year's return counted another day
        file = (2026, "saved.csv", [bought(10, 100, listed[0], isin=ISIN), bought(5, 75, listed[1], isin=ISIN)])
        r = run(Records(trades=[trade(-3, 90, date(2026, 5, 6))], holdings=[owned(12)]), [Records(trades=buys)], listed=file, **choices)
        assert r.totals["cost"] == cost and not asked(r)


def test_a_wrong_price_in_a_file_that_lists_the_days_when_purchases_were_settled():
    """Each purchase is settled on the day of the next one. Only the second price is wrong."""
    buys = [trade(q, -cost, date(2024, 3, day), settled=date(2024, 3, day + 1), seq=day) for q, cost, day in ((10, 100, 5), (5, 75, 6), (4, 80, 7))]
    file = [bought(q, cost, date(2024, 3, day), isin=ISIN) for q, cost, day in ((10, 100, 6), (5, 95, 7), (4, 80, 8))]
    r = run(Records(trades=[trade(-19, 900, date(2026, 5, 6))]), [Records(trades=buys)], listed=(2026, "saved.csv", file))
    assert r.totals["cost"] == 275 and len(asked(r)) == 1 and "you paid 95 EUR for 5 TST bought on 2024-03-07, but by the older documents it was 75 EUR" in asked(r)[0]


@pytest.mark.parametrize("lacks", [0, 1, 2])
@pytest.mark.parametrize("settled", [True, False])
def test_a_line_that_is_missing_in_a_file_is_the_only_thing_asked_about(settled, lacks):
    """Each purchase is settled on the day of the next one. Without the last line, the days that are left fit the trades too, but not their prices."""
    buys = [trade(q, -cost, date(2024, 3, day), settled=date(2024, 3, day + 1), seq=day) for q, cost, day in ((10, 100, 5), (5, 75, 6), (4, 80, 7))]
    file = [bought(q, cost, date(2024, 3, day + settled), isin=ISIN) for q, cost, day in ((10, 100, 5), (5, 75, 6), (4, 80, 7))]
    gone = file.pop(lacks)
    r = run(Records(trades=[trade(-4, 90, date(2026, 5, 6))]), [Records(trades=buys)], listed=(2026, "saved.csv", file))
    only, = asked(r)
    assert only.startswith((f"saved.csv has {19 - gone.quantity} TST, but the older documents leave 19.", f"trades 2024 shows a purchase of TST on 2024-03-0{5 + lacks} that is not in saved.csv."))


@pytest.mark.parametrize("paid, says", [((130, 75), "130 EUR for 10 TST bought on 2024-03-05, but by the older documents it was 100 EUR."),
                                        ((100, 95), "95 EUR for 5 TST bought on 2024-03-13, but by the older documents it was 75 EUR.")])
def test_a_wrong_price_in_a_file_that_lists_one_purchase_by_its_trade_and_one_by_its_settlement(paid, says):
    """Also if the line with the right price has only 2 of the shares."""
    buys = [trade(10, -100, date(2024, 3, 5), settled=date(2024, 3, 6)), trade(5, -75, date(2024, 3, 12), settled=date(2024, 3, 13))]
    file = [bought(10, paid[0], date(2024, 3, 5), isin=ISIN), bought(5, paid[1], date(2024, 3, 13), isin=ISIN)]
    now = lambda file: asked(run(Records(trades=[trade(-4, 90, date(2026, 5, 6))]), [Records(trades=buys)], listed=(2026, "saved.csv", file)))
    only, = now(file)
    price, number = now([replace(x, quantity=D(2), cost=2 * x.cost / x.quantity) if x.cost in (75, 100) else x for x in file])
    assert price == only and only.startswith(f"saved.csv says that you paid {says}") and number.startswith("saved.csv has ") and "but the older documents leave 15." in number


@pytest.mark.parametrize("typed", [True, False])
def test_a_wrong_price_next_to_a_line_that_you_typed_in(typed):
    """The list has 2 for 30, which no statement shows, and 5 for 95. The statement says 75 for them."""
    lines = lambda paid: (2026, "saved.csv", [bought(2, 30, date(2023, 5, 4), isin=ISIN), bought(5, paid, date(2024, 5, 6), isin=ISIN, source="trades 2024")])
    now = lambda paid: run(Records(trades=[trade(-4, 90, date(2026, 5, 6))]), [Records(trades=[trade(5, -75, date(2024, 5, 6))])], [bought(2, 30, date(2023, 5, 4))] * typed, listed=lines(paid))
    assert asked(now(95)) == ["saved.csv says that you paid 95 EUR for 5 TST bought on 2024-05-06, but by the older documents it was 75 EUR. The draft uses saved.csv. Check which one is right."]
    assert not asked(now(75))


@pytest.mark.parametrize("choices", [{}, {"lots": "fifo"}])
@pytest.mark.parametrize("quantity, symbol, isin", [(10, "TST", ""), (10, "TST", ISIN), (20, "NEW", ""), (20, "NEW", "US0000TEST02")])
def test_a_typed_purchase_on_the_day_of_a_split_with_a_new_ticker_and_isin(choices, quantity, symbol, isin):
    """10 TST for 1000 became 20 NEW that evening, and 8 of them were sold: 400 of cost, and 12 for 600 are left. Typed in as 20 NEW, the draft says that it didn't split them again."""
    split = Split(date(2025, 3, 3), (ISIN, "TST"), ("US0000TEST02", "NEW"), D(2), D(1), D(10), D(20), "account 2025")
    now = Records(trades=[trade(-8, 900, date(2026, 5, 6), "NEW", "US0000TEST02")], holdings=[owned(12, "NEW", "US0000TEST02")])
    r = run(now, [Records(splits=[split])], [bought(quantity, 1000, split.day, symbol, isin)], **choices)
    assert r.totals["cost"] == 400 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(12, 600)] and [q.topic for q in r.questions if q.topic != "market"] == ["split"] * (symbol == "NEW")


def test_a_sale_that_the_saved_file_lacks_next_to_a_purchase_that_was_used_up():
    old = [Records(trades=[trade(5, -50, date(2024, 1, 10)), trade(10, -300, date(2024, 3, 1)), trade(-5, 100, date(2024, 6, 3)), trade(-3, 90, date(2025, 4, 1))])]
    file = (2026, "saved.csv", [bought(10, 300, date(2024, 3, 1), isin=ISIN, deductible=D("233.33"), deductible_currency="EUR")])
    r = run(Records(trades=[trade(-3, 90, date(2026, 5, 6))]), old, listed=file, shares_left="oldest")
    assert len(asked(r)) == 1 and "saved.csv has 10 TST, but the older documents leave 7." in asked(r)[0]


@pytest.mark.parametrize("choices", [{}, {"lots": "fifo"}])
@pytest.mark.parametrize("role", ["close", "both"])
@pytest.mark.parametrize("when", ["this year", "this year, without a line for it", "the year before", "the day of the short sale"])
def test_a_short_position_in_the_older_documents_and_a_new_isin(choices, role, when):
    """2 sold short in 2025 and bought back for 50 in 2026. Then 5 bought for 100 and sold. The ticker stays, the ISIN is new from 2026 or 2025 on."""
    first, then = (ISIN, "TST"), ("US0000TEST02", "TST")
    past = when in ("the year before", "the day of the short sale")
    day = {"the year before": date(2025, 12, 8), "the day of the short sale": date(2025, 10, 6)}.get(when, date(2026, 7, 7))
    split = Split(day, first, then, D(1), D(1), D(-2 if past else 5), D(-2 if past else 5), f"account {day.year}")
    old = Records(trades=[trade(-2, 60, date(2025, 10, 6), role="open", isin=ISIN)], splits=[split] if past else [])
    bought_as = then[0] if past else ISIN
    now = Records(trades=[trade(2, -50, date(2026, 2, 5), role=role, isin=bought_as), trade(5, -100, date(2026, 3, 6), isin=bought_as), trade(-5, 150, date(2026, 9, 3), isin=then[0])],
                  splits=[split] if when == "this year" else [])
    undocumented = when == "this year, without a line for it"
    assert len(asked(run(now.copy(), [old], listed=(2026, "saved.csv", []), **choices), "same ticker")) == undocumented
    r = run(now, [old], listed=(2026, "saved.csv", []), answers={(ISIN, "US0000TEST02"): True} if undocumented else None, **choices)
    assert r.totals["cost"] == 100 and not r.holdings and not r.no_purchase and not asked(r) and not asked(r, "holding")
    assert len(asked(r, "short sale")) == 1 and "2 TST, bought on 2026-02-05 for 50 EUR, closed a position whose sale was on 2025-10-06" in asked(r, "short sale")[0]


def test_a_security_that_was_sold_more_than_bought_before_it_got_a_new_isin():
    """2 bought, 5 sold: a purchase is missing. Then 4 more bought, which became 4 NEW. The saved file doesn't have them, so they don't count."""
    new = ("US0000TEST02", "NEW")
    old = Records(trades=[trade(2, -20, date(2024, 1, 10)), trade(-5, 100, date(2024, 2, 6)), trade(4, -80, date(2024, 3, 6))],
                  splits=[Split(date(2025, 3, 5), (ISIN, "TST"), new, D(1), D(1), D(4), D(4), "account 2025")])
    r = run(Records(trades=[trade(-4, 120, date(2026, 5, 6), new[1], new[0])]), [old], listed=(2026, "saved.csv", []))
    assert r.totals["cost"] == 0 and r.no_purchase == {"NEW": 4}
    assert len(asked(r)) == 1 and "They also show more sold than bought, so the draft uses saved.csv and leaves them out." in asked(r)[0]


@pytest.mark.parametrize("choices", [{"lots": "fifo"}, {"shares_left": "oldest"}])
def test_two_lines_of_one_day_of_which_one_is_marked_separate(choices):
    """Oldest first takes the separate line first, so the file that the app saved has the other one."""
    typed, separate = [bought(5, 50, date(2024, 3, 6), isin=ISIN)], [bought(5, 100, date(2024, 3, 6), isin=ISIN)]
    sold = Records(trades=[trade(-5, 150, date(2025, 4, 1))], covered=[("Broker", 2025)])
    before = run(sold, typed=typed, separate=separate, year=2025, **choices)
    file = [bought(x["quantity"], x["cost"], x["acquired"], isin=ISIN, deductible=x["deductible"], deductible_currency=x["deductible_currency"]) for x in before.purchases_left]
    assert [(x.quantity, x.cost) for x in file] == [(5, 50)]
    r = run(Records(trades=[trade(-2, 60, date(2026, 5, 6))], holdings=[owned(3)]), [Records(earlier=[trade(-5, 150, date(2025, 4, 1))])], typed, separate, (2026, "saved.csv", file), **choices)
    assert r.totals["cost"] == (20 if "lots" in choices else 30) and not asked(r)


@pytest.mark.parametrize("split", [False, True])
def test_a_short_position_that_was_open_when_the_saved_file_was_made(split):
    """6 sold short in 2025. In 2026, 8 bought for 160: 6 of them close it, and 2 for 40 are yours. The file only lists shares that you own."""
    new = ("US0000TEST02", "NEW") if split else (ISIN, "TST")
    old = Records(trades=[trade(-3 if split else -6, 150, date(2025, 12, 1), role="open")])
    if split:
        old.splits.append(Split(date(2025, 12, 5), (ISIN, "TST"), new, D(2), D(1), D(-3), D(-6), "account 2025"))
    for file in ([], [bought(4, 40, date(2024, 5, 6), new[1], new[0])]):
        now = Records(trades=[trade(8, -160, date(2026, 5, 6), new[1], new[0], role="both")], holdings=[owned(2 + sum(x.quantity for x in file), new[1], new[0])])
        r = run(now, [old], listed=(2026, "saved.csv", file))
        assert [(h["quantity"], h["cost"]) for h in r.holdings] == [*((4, 40) for _ in file), (2, 40)] and not asked(r) and not asked(r, "holding")
        assert len(asked(r, "short sale")) == 1 and "6 NEW" in asked(r, "short sale")[0].replace("6 TST", "6 NEW") and "closed a position whose sale was on 2025-12-01" in asked(r, "short sale")[0]


@pytest.mark.parametrize("choice", ['lots = "fifo"', 'shares_left = "oldest"'])
def test_the_saved_file_is_checked_with_your_own_choices(archive, choice):
    """Oldest first, the 10 of 2023 were all sold in 2025, so the file doesn't list them. The statements of those years are given next to it, with the exchange rates."""
    trades = {2023: YEARS[2023], 2024: YEARS[2024], 2025: [("2025-03-03", -10, 500)], 2026: [("2026-05-04", -12, 1200)]}
    for year in trades:
        archive.trades, archive.owned = trades[year], {2023: 10, 2024: 40, 2025: 30, 2026: 18}[year]
        older = {2026: ["../out/2026", "../in2023", "../in2024", "../in2025"]}.get(year, [f"../out/{year}"] if year > 2023 else [])
        folder = archive.year(year, f'choices = {{{choice}}}\nearlier = {json.dumps(older)}')
        if year < 2026:
            archive.write(folder)
    r = archive.draft(folder)
    # 12 of the 30, which cost 900 euros. By average, 1060 euros for 40.
    assert r.totals["cost"] == (360 if "fifo" in choice else 318) and not asked(r) and not asked(r, "holding")


@pytest.mark.parametrize("choices", [{}, {"shares_left": "spread"}, {"lots": "fifo"}])
def test_short_sales_in_older_documents_next_to_the_saved_file(choices):
    now = lambda: Records(trades=[trade(-2, 80, date(2026, 5, 6))], holdings=[owned(1)])
    # Sold 5 short, then bought 8 for 240: 3 of them, for 90, are yours.
    old = [Records(trades=[trade(-5, 150, date(2024, 5, 6), role="open")]), Records(trades=[trade(8, -240, date(2025, 5, 6), role="both")])]
    r = run(now(), old, listed=(2026, "saved.csv", [bought(3, 90, date(2025, 5, 6), isin=ISIN)]), **choices)
    assert r.totals["cost"] == 60 and not asked(r)
    # Bought 4, sold 6, bought 5 for 100: 2 of them close the short sale, and 3 for 60 are yours.
    old = [Records(trades=[trade(4, -40, date(2024, 2, 6)), trade(-6, 150, date(2024, 5, 6), role="both")]), Records(trades=[trade(5, -100, date(2025, 5, 6), role="both")])]
    r = run(now(), old, listed=(2026, "saved.csv", [bought(3, 60, date(2025, 5, 6), isin=ISIN)]), **choices)
    assert r.totals["cost"] == 40 and not asked(r)


@pytest.mark.parametrize("choices", [{}, {"shares_left": "spread"}, {"lots": "fifo"}])
def test_new_shares_after_a_short_sale_on_one_day_of_an_earlier_year(choices):
    """10 for 100, then on one day: 15 sold, 5 bought back for 45, and 5 bought for 40. These 5 are left, and they are sold this year."""
    day = date(2025, 5, 6)
    old = [Records(trades=[trade(10, -100, date(2025, 2, 6)), trade(-15, 150, day, role="both", seq=1), trade(5, -45, day, role="close", seq=2), trade(5, -40, day, role="open", seq=3)])]
    for listed in (None, (2026, "saved.csv", [bought(5, 40, day, isin=ISIN)])):
        r = run(Records(trades=[trade(-5, 80, date(2026, 5, 6))]), old, listed=listed, **choices)
        assert r.totals["cost"] == 40 and not r.purchases_left and not asked(r) and not asked(r, "missing purchase")


@pytest.mark.parametrize("choice, cost, other", [("time", 200, 150), ("date", 150, 200)])
def test_a_purchase_later_on_the_day_that_everything_was_sold_in_an_earlier_year(choice, cost, other):
    """10 for 100 were sold in 2025, and later that day 10 were bought for 200. These are sold this year. By the time, last year's sale took the 100. By the date it took half of the 300."""
    day, at = date(2025, 6, 2), lambda time, quantity, amount: trade(quantity, amount, day, seq=place(time, 1, False))
    old = [Records(trades=[trade(10, -100, date(2025, 3, 3)), at("15:00:00", 10, -200), at("10:00:00", -10, 150)])]
    now = lambda: Records(trades=[trade(-10, 300, date(2026, 6, 1))])
    r = run(now(), old, same_day=choice)
    assert r.totals["cost"] == cost and not r.purchases_left and quiet(r)
    # The draft shows what the other way would cost: 50 more or less, less 10%, and 10% of that.
    engine = Engine(load_rules(2026), Rates(), choices={"same_day": choice})
    point, = [p for p in engine.run(history.merge(now(), old, [], None, 2026, engine)).open_points if p["name"] == "same_day"]
    assert point["tax_change"] == D("0.09") * (cost - other)
    # The list that the app saved with that return says the same.
    saved = bought(10, 200, day, isin=ISIN, source="saved.csv", deductible=D(cost), deductible_currency="EUR")
    r = run(now(), old, listed=(2026, "saved.csv", [saved]), same_day=choice)
    assert r.totals["cost"] == cost and quiet(r)


def test_a_saved_list_from_a_return_that_counted_the_same_day_the_other_way():
    """The list decides, because that return already deducted the rest. By the date, the purchase of March would still count, so the app says that the list leaves it out."""
    day, at = date(2025, 6, 2), lambda time, quantity, amount: trade(quantity, amount, day, seq=place(time, 1, False))
    old = [Records(trades=[trade(10, -100, date(2025, 3, 3)), at("15:00:00", 10, -200), at("10:00:00", -10, 150)])]
    for choice, cost in (("date", 200), ("time", 150)):
        saved = bought(10, 200, day, isin=ISIN, source="saved.csv", deductible=D(cost), deductible_currency="EUR")
        r = run(Records(trades=[trade(-10, 300, date(2026, 6, 1))]), old, listed=(2026, "saved.csv", [saved]), same_day=choice)
        # With "time" the documents leave 200 to deduct and the list 150. That is right, because the return it comes from had the other choice.
        assert r.totals["cost"] == cost and [x for x in asked(r) if "because later sales used it up" in x or "can still deduct 150.00 EUR, but by the other files it's 200.00." in x] == asked(r) and len(asked(r)) == 1
    # A list without the share: the documents decide, and the app asks about it.
    for choice, cost in (("time", 200), ("date", 150)):
        r = run(Records(trades=[trade(-10, 300, date(2026, 6, 1))]), old, listed=(2026, "saved.csv", [bought(1, 5, day, symbol="OTH", isin="US0000TEST02")]), same_day=choice)
        assert r.totals["cost"] == cost and "saved.csv doesn't have TST" in asked(r)[0]


def test_a_saved_list_and_the_statements_of_that_year_agree_about_the_order_of_a_day():
    """1 for 24, then on one day 3 for 36, 1 sold, and 6 for 84. By the time, that sale took 15 of the 60, so 129 are left for 9 shares. The list has the oldest sold first: 3 for 36 and 6 for 84."""
    day, at = date(2025, 6, 3), lambda time, quantity, amount: trade(quantity, amount, day, seq=place(time, 1, False))
    old = [Records(trades=[trade(1, -24, date(2025, 3, 3)), at("09:11:00", 3, -36), at("09:39:00", -1, 14), at("13:24:00", 6, -84)])]
    listed = (2026, "saved.csv", [bought(q, cost, day, isin=ISIN, source="saved.csv", deductible=D(left), deductible_currency="EUR") for q, cost, left in ((3, 36, "38.7"), (6, 84, "90.3"))])
    r = run(Records(trades=[trade(-9, 200, date(2026, 6, 1))]), old, listed=listed)
    assert r.totals["cost"] == 129 and quiet(r)


@pytest.mark.parametrize("names", [("one.csv", "two.csv"), ("T, O-1.csv", "T, O-2.csv")])
def test_a_day_of_an_earlier_year_in_two_documents(names):
    """10 for 100 are sold, and later that day 10 are bought for 200. If one document shows the whole day, its times decide, whichever comes first: these 10 cost 200. If each shows a part, the purchase
    counts first, so they cost half of the 300, and the app asks."""
    day, (one, two) = date(2025, 6, 2), names
    first, sold, last = trade(10, -100, date(2025, 3, 3)), trade(-10, 150, day, seq=place("10:00:00", 1, False)), trade(10, -200, day, seq=place("15:00:00", 1, False))
    document = lambda name, *trades: Records(trades=[replace(t, source=name) for t in trades])
    ask = "TST was bought and sold on 2025-06-02, and your documents don't show which came first. The app assumes it was the purchase. Check the order."
    for whole, cost, questions in ((True, 200, []), (False, 150, [ask])):
        parts = [document(one, first, sold), document(two, first, sold, last) if whole else document(two, last)]
        for old in (parts, parts[::-1]):
            r = run(Records(trades=[trade(-10, 300, date(2026, 6, 1))]), old)
            assert r.totals["cost"] == cost and asked(r, "same day") == questions


def test_shares_sold_out_twice_on_one_day_of_an_earlier_year_are_gone():
    """10 are sold, 10 are bought, and these are sold too. What was bought a month later has nothing to do with that day."""
    day, at = date(2025, 6, 2), lambda time, quantity, amount: trade(quantity, amount, day, seq=place(time, 1, False))
    old = [Records(trades=[trade(10, -100, date(2025, 3, 3)), at("10:00:00", -10, 150), at("11:00:00", 10, -200), at("12:00:00", -10, 210), trade(10, -500, date(2025, 7, 1))])]
    for choice in ("time", "date"):
        records = history.merge(Records(trades=[trade(-10, 300, date(2026, 6, 1))]), old, [], None, 2026, Engine(load_rules(2026), Rates(), choices={"same_day": choice}))
        assert [t.amount for t in records.earlier] == [-500]


# Bought for 1000 on 31 December and settled on 5 January. Sold on 2 January, and that was settled on 6 January.
LATER = "saved.csv says what you owned when 2026 began, but it has TST of 2026-01-{:02}. The draft counts that as owned from the start. " \
        "If you bought it later, the prices in that file can be wrong. Add it to your own list of purchases, make the return for 2025 again, and use the new file."
SETTLED, EARLY = date(2026, 1, 5), dict(day=date(2026, 1, 2), settled=date(2026, 1, 6))


@pytest.mark.parametrize("choice", ["trade", "settled"])
def test_a_purchase_in_the_saved_file_that_was_settled_after_new_year(choice):
    """The file says what was owned when the year began, whatever day it lists. If trades count on their own day, a day in January needs a look."""
    says = [LATER.format(5)] if choice == "trade" else []
    listed = (2026, "saved.csv", [bought(10, 1000, SETTLED, isin=ISIN, deductible=D(1000), deductible_currency="EUR")])
    r = run(Records(trades=[trade(-10, 1100, **EARLY)]), listed=listed, rate_date=choice)
    assert r.totals["cost"] == 1000 and quiet(r, *says)
    # 4 are sold for 400 of the price. On the next day the other 6 become 12, and 8 of these cost another 400.
    split = Split(date(2026, 1, 3), (ISIN, "TST"), (ISIN, "TST"), D(2), D(1), D(6), D(12), "split.pdf", ("Broker",))
    r = run(Records(trades=[trade(-4, 600, **EARLY), trade(-8, 1100, date(2026, 5, 6))], splits=[split], holdings=[owned(4)]), listed=listed, rate_date=choice)
    assert r.totals["cost"] == 800 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(4, 200)] and quiet(r, *says)


def test_a_line_added_to_the_saved_file_that_was_settled_after_a_split():
    """10 shares became 20 on 3 January. The added line can have either number, and the broker's 10 tells which. 5 of the 20 cost 250."""
    split = Split(date(2026, 1, 3), (ISIN, "TST"), (ISIN, "TST"), D(2), D(1), D(10), D(20), "split.pdf", ("Broker",))
    draft = lambda quantity: run(Records(trades=[trade(-5, 600, date(2026, 5, 6))], splits=[split], holdings=[owned(15)]),
                                 listed=(2026, "saved.csv", [bought(quantity, 1000, SETTLED, isin=ISIN)]))
    for quantity in (10, 20):
        r = draft(quantity)
        assert r.totals["cost"] == 250 and [x["quantity"] for x in r.purchases_left] == [15]
    assert "split.pdf shows it for 10 shares, but 9 are on file" in asked(draft(9), "split")[0]


def test_a_typed_purchase_with_the_day_when_it_was_settled():
    """It counts for the sale if nothing else covers that, and the app says so."""
    sale, late = trade(-10, 1100, **EARLY), bought(10, 1000, SETTLED)
    draft = lambda *typed, choice="settled", sale=sale: run(Records(trades=[sale]), typed=typed, rate_date=choice)
    r = draft(late)
    assert r.totals["cost"] == 1000 and not r.purchases_left and not asked(r, "missing purchase") and asked(r, "typed day") == [
        "10 TST of 2026-01-05 in typed count as owned when you sold on 2026-01-02. That sale was settled on 2026-01-06, and no other purchase covers all of it. "
        "If you bought them after the sale, an older purchase is missing. Add it."]
    r = draft(late, bought(10, 900, date(2024, 5, 6)))          # the older purchase covers it
    assert r.totals["cost"] == 900 and not asked(r, "typed day") and not asked(r, "missing purchase")
    assert draft(late, sale=replace(sale, settled=SETTLED)).totals["cost"] == 1000
    for typed, cost, lacks in ((bought(10, 1000, SETTLED, "OTH"), 0, 10), (bought(4, 400, date(2024, 5, 6)), 400, 6)):          # another share, and too few that were bought long before
        r = draft(typed)
        assert r.totals["cost"] == cost and [q[:44] for q in asked(r, "missing purchase")] == [f"{lacks} of the 10 TST sold have no purchase on file"[:44]]
    for more in (dict(choice="trade"), dict(sale=replace(sale, settled=date(2026, 1, 2)))):         # bought after the sale
        r = draft(late, **more)
        assert r.totals["cost"] == 0 and asked(r, "missing purchase")[0].startswith("10 of the 10 TST sold have no purchase on file.")


@pytest.mark.parametrize("lots", ["average", "fifo"])
def test_shares_from_an_employer_of_which_some_were_sold_for_the_tax(lots):
    """40 shares worth 1000 when they came, 25 each. 15 were sold for 384 on the same day to pay the tax: 384 - 375 = 9. The other 25 cost 625."""
    came = date(2026, 3, 2)
    r = run(Records(trades=[trade(-15, 384, came)], holdings=[owned(25)]), typed=[bought(40, 1000, came)], lots=lots)
    assert (r.totals["cost"], r.totals["gains"]) == (375, 9) and [(x["quantity"], x["cost"], x["acquired"]) for x in r.purchases_left] == [(25, 625, came)]
    assert [q.topic for q in r.questions] == ["same day", "market"] and "The app assumes it was before the sale" in asked(r, "same day")[0]


@pytest.mark.parametrize("choices", [{}, {"lots": "fifo"}])
def test_only_as_many_typed_purchases_as_the_sale_needs_count_sooner(choices):
    """10 are sold on 2 January. The first purchase of 10 covers them, so the second is new. A first one of 4 leaves 6 for the second: 160 + 600, or 14 for 1160."""
    second, sale = bought(10, 1000, date(2026, 1, 6)), trade(-10, 1100, **EARLY)
    r = run(Records(trades=[sale], holdings=[owned(10)]), typed=[second, bought(10, 400, SETTLED)], rate_date="settled", **choices)
    assert r.totals["cost"] == 400 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(10, 1000)] and len(asked(r, "typed day")) == 1
    r = run(Records(trades=[sale], holdings=[owned(4)]), typed=[second, bought(4, 160, SETTLED)], rate_date="settled", **choices)
    assert r.totals["cost"] == (760 if choices else D("828.57")) and len(asked(r, "typed day")) == 2


@pytest.mark.parametrize("choices, cost", [({}, 1240 / D(13) * 3), ({"lots": "fifo"}, D(300))])
@pytest.mark.parametrize("name", ["TST", "NEW", "OLD"])
def test_a_typed_purchase_that_counts_sooner_is_deducted_once(choices, cost, name):
    """2025 begins with 3 for 240 and has a sale of 10 on 2 January. 10 for 1000 were typed in with the day when they were settled. So 3 of these 13 are left, and are sold in 2026.
    The share can have another name then, or when the first 3 were bought."""
    sale, late = trade(-10, 1100, date(2025, 1, 2), settled=date(2025, 1, 10)), bought(10, 1000, date(2025, 1, 5))
    other, now, renamed = ("US0000TEST02", name), (ISIN, "TST"), []
    if name != "TST":
        renamed = [Split(date(2025, 6, 2), now, other, D(1), D(1), D(3), D(3), "s") if name == "NEW" else Split(date(2024, 6, 3), other, now, D(1), D(1), D(3), D(3), "s")]
    before, after = (other if name == "OLD" else now), (other if name == "NEW" else now)
    old = Records(trades=[trade(3, -240, date(2024, 5, 6), *before[::-1]), sale], splits=renamed)
    now = Records(trades=[trade(-3, 600, date(2026, 5, 6), *after[::-1])])
    r = run(now.copy(), [old], [late], rate_date="settled", **choices)
    assert r.totals["cost"] == round(cost, 2) and not r.purchases_left and [q[:30] for q in asked(r, "typed day")] == ["10 TST of 2025-01-05 in typed "] and not asked(r, "missing purchase")
    # By the trade day they were bought after that sale, which used up the 3 and lacks 7. So these are 3 of the 10.
    r = run(now.copy(), [old], [late], rate_date="trade", **choices)
    assert r.totals["cost"] == 300 and [x["quantity"] for x in r.purchases_left] == [7]
    if name != "NEW":
        assert asked(r, "missing purchase")[0].startswith("7 TST, sold by 2025-01-02, have no purchase on file.")


def test_a_typed_purchase_that_covers_a_part_of_an_earlier_sale():
    """10 were sold on 2 January 2025. The 4 that you typed in are among them, so 6 had no purchase on file, and none is left for the sale of 2026."""
    old = Records(trades=[trade(-10, 1100, date(2025, 1, 2), settled=date(2025, 1, 10))])
    r = run(Records(trades=[trade(-4, 600, date(2026, 5, 6))]), [old], [bought(4, 400, date(2025, 1, 5))], rate_date="settled")
    assert r.totals["cost"] == 0 and [q.split(",")[0].split(" have")[0] for q in asked(r, "missing purchase")] == ["4 of the 4 TST sold", "6 TST"] and len(asked(r, "typed day")) == 1


def test_a_typed_purchase_settled_after_a_split():
    """Sold on 2 January: 4 of 10 that cost 1000. On the 3rd the other 6 become 12, and 8 are sold in May. You can have typed in the 10, or the 20 that they are now."""
    split = Split(date(2026, 1, 3), (ISIN, "TST"), (ISIN, "TST"), D(2), D(1), D(6), D(12), "split.pdf", ("Broker",))
    for quantity in (10, 20):
        r = run(Records(trades=[trade(-4, 600, **EARLY), trade(-8, 1100, date(2026, 5, 6))], splits=[split], holdings=[owned(4)]), typed=[bought(quantity, 1000, SETTLED)], rate_date="settled")
        assert r.totals["cost"] == 800 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(4, 200)] and len(asked(r, "split")) == (quantity == 20)


def test_the_oldest_purchase_after_a_split():
    """The list has 10 for 1000 that were settled on 5 January. 10 for 1500 were bought on the 2nd. A split doubles both, and the 20 sold in May are the ones from the list."""
    split = Split(date(2026, 1, 10), (ISIN, "TST"), (ISIN, "TST"), D(2), D(1), D(20), D(40), "split.pdf", ("Broker",))
    now = Records(trades=[trade(10, -1500, **EARLY), trade(-20, 3000, date(2026, 5, 6))], splits=[split], holdings=[owned(20)])
    r = run(now.copy(), listed=(2026, "saved.csv", [bought(10, 1000, SETTLED, isin=ISIN, broker="Broker")]), lots="fifo")
    assert r.totals["cost"] == 1000 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(20, 1500)] and quiet(r, LATER.format(5))
    # Both bought this year, and the first one was settled last.
    now.trades.append(trade(10, -1000, date(2026, 1, 2), settled=date(2026, 1, 9)))
    now.trades[0] = trade(10, -1500, date(2026, 1, 5), settled=date(2026, 1, 6))
    assert run(now, lots="fifo", rate_date="settled").totals["cost"] == 1000


@pytest.mark.parametrize("choice, day, asks", [("settled", 15, False), ("settled", 16, True), ("trade", 1, True)])
def test_a_line_in_the_saved_file_that_is_too_late_for_a_settlement(choice, day, asks):
    r = run(Records(trades=[trade(-10, 1100, date(2026, 5, 6))]), listed=(2026, "saved.csv", [bought(10, 1000, date(2026, 1, day), isin=ISIN)]), rate_date=choice)
    assert r.totals["cost"] == 1000 and asked(r) == [LATER.format(day)] * asks


def test_a_typed_purchase_that_was_settled_after_new_year_covers_a_sale_of_december():
    """4 sold on 30 December and settled on 2 January, like the purchase of 10 for 500. They cost 200, and 6 are left. A purchase that no sale needs waits for the next return."""
    sale = trade(-4, 300, date(2025, 12, 30), settled=date(2026, 1, 2))
    r = run(Records(trades=[sale]), year=2025, typed=[bought(10, 500, date(2026, 1, 2)), bought(1, 90, date(2026, 1, 2)), bought(2, 180, date(2026, 1, 2))], rate_date="settled")
    left, said = [(x["quantity"], x["cost"]) for x in r.purchases_left], asked(r, "typed day")
    assert left == [(6, 300)] and r.totals["cost"] == D("391.17") and not asked(r, "missing purchase")      # 200 EUR in leva
    assert len(said) == 2 and "count as owned when you sold on 2025-12-30" in said[0] and said[1].startswith("3 TST of 2026-01-02 in typed were bought after 2025, so the draft leaves them out.")


@pytest.mark.parametrize("typed, named", [
    ([(10, 300, date(2023, 5, 4))], ""),
    ([(10, 200, date(2023, 5, 4))], "TST of 2023-05-04"),
    ([(10, 300, date(2023, 6, 5))], "TST of 2023-06-05"),
    ([(10, 300, date(2023, 5, 4)), (5, 100, date(2023, 7, 7))], "TST of 2023-07-07"),
])
def test_a_typed_line_that_was_changed_and_became_another_security(typed, named):
    """10 for 300 became 20 of a new ISIN and ticker in 2024."""
    split = Split(date(2024, 1, 5), (ISIN, "TST"), ("US0000TEST02", "NEW"), D(2), D(1), D(10), D(20), "account 2024")
    listed = (2026, "saved.csv", [bought(20, 300, date(2023, 5, 4), "NEW", "US0000TEST02")])
    r = run(Records(trades=[trade(-4, 90, date(2026, 5, 6), "NEW", "US0000TEST02")]), [Records(splits=[split])], [bought(*x) for x in typed], listed=listed)
    assert r.totals["cost"] == 60 and [f"these lines of typed.csv: {named}." in q for q in asked(r)] == ([True] if named else [])


@pytest.mark.parametrize("typed", [[(10, 200, date(2024, 4, 2))], [(10, 300, date(2024, 4, 2))], [(4, 40, date(2024, 3, 1)), (6, 400, date(2024, 3, 1))], [(10, 200, date(2024, 3, 1))]])
def test_a_typed_line_that_was_changed_after_last_years_return_is_named(typed):
    listed = (2026, "saved.csv", [bought(10, 300, date(2024, 3, 1), isin=ISIN)])
    r = run(Records(trades=[trade(-3, 90, date(2026, 5, 6))], holdings=[owned(7)]), typed=[bought(*x) for x in typed], listed=listed)
    assert r.totals["cost"] == 90 and len(asked(r)) == 1 and f"these lines of typed.csv: TST of {typed[0][2]}" in asked(r)[0]


def test_a_typed_line_whose_currency_was_changed_is_named():
    listed = (2026, "saved.csv", [bought(10, 300, date(2024, 3, 1), isin=ISIN)])
    line = replace(bought(10, 300, date(2024, 3, 1)), currency="USD")
    assert "these lines of typed.csv: TST of 2024-03-01" in asked(run(Records(trades=[trade(-3, 90, date(2026, 5, 6))], holdings=[owned(7)]), typed=[line], listed=listed))[0]


@pytest.mark.parametrize("renamed, sold_as", [(date(2025, 6, 2), "NEW"), (date(2026, 3, 2), "NEW"), (date(2026, 7, 1), "TST"), (date(2026, 5, 7), "TST")])
def test_an_old_sale_without_a_purchase_after_the_share_changed_its_name(renamed, sold_as):
    """10 TST were sold in January 2025 without a purchase on file. 3 bought later for 300 are sold in May 2026, before or after TST became NEW. 300 is right only if none of the older ones was left."""
    new = "DE000TEST002"
    change = Split(renamed, (ISIN, "TST"), (new, "NEW"), D(1), D(1), D(3), D(3), "s")
    sale = trade(-3, 600, date(2026, 5, 6), sold_as, new if sold_as == "NEW" else ISIN, settled=date(2026, 5, 8))
    before = Records(trades=[trade(-10, 1100, date(2025, 1, 2)), trade(3, -300, date(2025, 3, 3))], splits=[change] if renamed.year == 2025 else [])
    now = Records(trades=[sale], splits=[change] if renamed.year == 2026 else [])
    for choices in ({}, {"rate_date": "settled"}):
        r = run(now.copy(), [before], **choices)
        assert r.totals["cost"] == 300 and r.unsure_price == [sold_as]            # as the draft shows it
        assert asked(r, "missing purchase")[0].startswith(f"10 TST, sold by 2025-01-02, have no purchase on file. If you still owned older TST after that, the purchase price {'of NEW ' * (sold_as == 'NEW')}in the draft is wrong.")
    left = Records(trades=[replace(sale, quantity=D(-2), amount=D(400))], splits=now.splits, holdings=[owned(1, "NEW", new)])
    assert not asked(run(left, [before]), "missing purchase")                 # the statement confirms that only one of the three is left
    left.holdings = [owned(2, "NEW", new)]
    assert run(left, [before]).unsure_price == [sold_as]
    other = Records(trades=[trade(-3, 600, date(2026, 5, 6), "OTH", "DE000TEST003")], lots=[bought(3, 300, date(2025, 3, 3), "OTH", "DE000TEST003")], splits=now.splits)
    assert run(other, [Records(trades=before.trades[:1], splits=before.splits)]).unsure_price == []       # nothing of the renamed share is left or sold


def test_old_sales_under_both_names_of_a_share():
    """2 TST and 3 NEW were sold without a purchase on file."""
    new = "DE000TEST002"
    before = Records(trades=[trade(-2, 200, date(2025, 1, 2)), trade(-3, 300, date(2025, 8, 1), "NEW", new), trade(4, -400, date(2025, 9, 1), "NEW", new)],
                     splits=[Split(date(2025, 6, 2), (ISIN, "TST"), (new, "NEW"), D(1), D(1), D(2), D(2), "s")])
    r = run(Records(trades=[trade(-4, 600, date(2026, 5, 6), "NEW", new)]), [before])
    says, = asked(r, "missing purchase")
    assert says.startswith("2 TST and 3 NEW, sold by 2025-08-01, have no purchase on file. If you still owned older TST and NEW after that, the purchase price of NEW in the draft is wrong.")
    assert words.bulgarian(says.split(" Look in ")[0]) == "За 2 TST и 3 NEW, продадени до 2025-08-01, няма данни за покупка. Ако след това още сте притежавали по-стари TST и NEW, цената на придобиване на NEW в черновата е грешна."


def test_more_was_sold_in_an_earlier_year_than_the_statements_show():
    """4 bought and 6 sold: 2 came from a purchase that is not on file, and nobody knows how many of those were left."""
    old = lambda: [Records(trades=[trade(4, -40, date(2024, 3, 4))], covered=[("Broker", 2024)]), Records(trades=[trade(-6, 72, date(2025, 3, 6)), trade(8, -160, date(2025, 3, 7))], covered=[("Broker", 2025)])]
    sell = trade(-6, 240, date(2026, 5, 6))
    r = run(Records(trades=[sell]), old())
    assert r.totals["cost"] == 120 and r.unsure_price == ["TST"] and "<b>The tax can be wrong.</b> Older purchases of TST are missing." in report.as_html(r, load_rules(2026))
    assert asked(r, "missing purchase") == ["2 TST, sold by 2025-03-06, have no purchase on file. If you still owned older TST after that, the purchase price in the draft is wrong. "
                                           "Look in the Broker statements of 2023 and earlier, and add them as earlier documents."]
    r = run(Records(trades=[sell], holdings=[owned(2)]), old())         # the statement confirms that none of the older ones was left
    assert not asked(r, "missing purchase") and not r.unsure_price
    r = run(Records(trades=[sell], holdings=[owned(5)]), old())
    assert asked(r, "missing purchase") and r.unsure_price == ["TST"]
    all_sold = replace(sell, quantity=D(-8))
    assert run(Records(trades=[all_sold]), old()).unsure_price == ["TST"]
    r = run(Records(trades=[all_sold], lists_owned=["Broker"]), old())          # its statement lists other shares, but none of these
    assert r.totals["cost"] == 160 and not asked(r, "missing purchase") and not r.unsure_price
    assert run(Records(trades=[sell], lists_owned=["Broker"]), old()).unsure_price == ["TST"]
    assert run(Records(trades=[all_sold], lists_owned=["Other"]), old()).unsure_price == ["TST"]
    r = run(Records(trades=[replace(sell, quantity=D(-1), symbol="OTH", isin="US0000TEST02")]), [Records(trades=[trade(-6, 72, date(2025, 3, 6))])])
    assert "TST" not in asked(r, "missing purchase")[0] and not r.unsure_price          # it plays no part this year
    listed = (2026, "saved.csv", [bought(8, 160, date(2025, 3, 7), isin=ISIN)])
    assert not run(Records(trades=[sell]), old(), listed=listed).unsure_price           # the file says what was left after it


def test_older_documents_typed_lines_and_the_saved_file_that_agree():
    """Bought 4 by the statement and 8 typed in, sold 6: 6 are left. Each source alone doesn't add up to that."""
    old = [Records(trades=[trade(4, -40, date(2024, 3, 4))]), Records(trades=[trade(-6, 72, date(2025, 3, 6))])]
    typed = [bought(4, 40, date(2024, 3, 4)), bought(8, 160, date(2024, 4, 4)), bought(3, 30, date(2024, 4, 5), "OTH")]
    old[1].trades.append(trade(-3, 60, date(2025, 3, 7), "OTH", "US0000TEST02"))
    listed = lambda price=80: (2026, "saved.csv", [bought(2, 20, date(2024, 3, 4), isin=ISIN), bought(4, price, date(2024, 4, 4), isin=ISIN)])
    now = Records(trades=[trade(-3, 90, date(2026, 5, 6))], holdings=[owned(3)])
    r = run(replace(now), old, typed, listed=listed())
    assert r.totals["cost"] == 50 and quiet(r)
    more = run(replace(now), old, [*typed, bought(1, 10, date(2024, 6, 4))], listed=listed())       # this line is new
    assert more.totals["cost"] == 50 and "these lines of typed.csv: TST of 2024-06-04." in asked(more)[-1]


def test_older_documents_that_leave_shares_after_too_large_a_sale():
    """The saved file has none of them, and the documents can't be complete. So the file decides."""
    old = [Records(trades=[trade(4, -40, date(2024, 3, 4))]), Records(trades=[trade(-6, 72, date(2025, 3, 6)), trade(1, -20, date(2025, 3, 7))])]
    r = run(Records(trades=[trade(3, -90, date(2026, 2, 3)), trade(-2, 90, date(2026, 5, 6))], holdings=[owned(1)]), old, listed=(2026, "saved.csv", []))
    assert r.totals["cost"] == 60 and not asked(r, "holding") and not r.unsure_price
    assert asked(r) == ["saved.csv doesn't have TST (US0000TEST01), but the older documents leave 1 of them. They also show more sold than bought, so the draft uses saved.csv and leaves them out. "
                        "If you still owned them when 2026 began, add them to saved.csv."]


def test_the_saved_file_after_a_new_isin_and_a_new_ticker():
    """What turned into a listed security is not counted next to it."""
    split = Split(date(2025, 3, 3), (ISIN, "TST"), ("US0000TEST02", "NEW"), D(1), D(5), D(10), D(2), "account 2025")
    now = lambda: Records(trades=[trade(-1, 90, date(2026, 5, 6), "NEW", "US0000TEST02")], holdings=[owned(1, "NEW", "US0000TEST02")])
    old = lambda: [Records(trades=[BUY]), Records(splits=[split])]
    r = run(now(), old())
    assert r.totals["cost"] == 50 and quiet(r)
    r = run(now(), old(), listed=(2026, "saved.csv", [bought(2, 100, date(2024, 5, 6), "NEW", "US0000TEST02")]))
    assert r.totals["cost"] == 50 and quiet(r)
    # The same ticker under a new ISIN, with today's ISIN on the old purchase and no document of the change.
    r = run(Records(trades=[replace(SELL, isin="US0000TEST02")], holdings=[owned(6, isin="US0000TEST02")]), [Records(trades=[BUY])], listed=(2026, "saved.csv", [bought(10, 100, date(2024, 5, 6), isin="US0000TEST02")]),
            answers={("US0000TEST02", ISIN): True})
    assert r.totals["cost"] == 40 and quiet(r)


def test_two_securities_with_one_ticker():
    other = trade(10, -900, date(2024, 5, 7), isin="DE000TEST001")
    now = Records(trades=[SELL, replace(SELL, isin="DE000TEST001", quantity=D(-1))], holdings=[owned(6), owned(9, isin="DE000TEST001")])
    r = run(now, [Records(trades=[BUY, other])])
    assert r.totals["cost"] == 130 and not asked(r, "holding") and len(r.holdings) == 2


def test_a_split_and_a_sale_in_an_earlier_year():
    split = Split(date(2025, 3, 3), (ISIN, "TST"), (ISIN, "TST"), D(1), D(3), D(10), D(3), "account 2025")
    r = run(Records(trades=[replace(SELL, quantity=D(-1))], holdings=[owned(1)]), [Records(trades=[BUY]), Records(trades=[trade(-1, 90, date(2025, 5, 6))], splits=[split])])
    # 10 become 3 and a third, and the third leaves with its 10 euros. One of the 3 is sold in 2025.
    assert r.totals["cost"] == 30 and [h["quantity"] for h in r.holdings] == [1] and not asked(r, "holding")


def test_an_earlier_year_stays_out_of_this_one():
    """Its sales, its income and its questions belong to its own return."""
    old = Records(trades=[BUY, trade(-2, 900, date(2025, 5, 6))], questions=[Question("fees", "old", "x"), Question("corporate action", "A spin-off of TST(US0000TEST01).", "x"),
                                                                            Question("corporate action", "A spin-off of OTH(US0000TEST02).", "x"), Question("picture", "Not read.", "x")],
                  dividends=[Dividend("TST", ISIN, "Test", date(2025, 6, 2), D(50), D(5), "EUR", "x"), Dividend("TST", ISIN, "Test", date(2025, 6, 7), D(7), D(0), "EUR", "x", True)])
    r = run(Records(trades=[SELL], holdings=[owned(4)]), [old])
    assert len(r.sales) == 1 and r.totals["cost"] == 40 and not r.dividends and not asked(r, "fees")
    assert asked(r, "corporate action") == ["A spin-off of TST(US0000TEST01)."] and asked(r, "picture") and "Test paid 7 EUR on 2025-06-07, and that can be a liquidation share" in asked(r)[0]
    new_year = trade(-2, 90, date(2025, 12, 30), settled=date(2026, 1, 2))
    r = run(Records(trades=[SELL], holdings=[owned(4)]), [Records(trades=[BUY, new_year])])
    assert len(r.sales) == 1 and "The draft leaves it to the earlier year" in asked(r, "year end")[0]


def test_what_was_sold_out_long_ago_needs_no_exchange_rate():
    usd = [replace(t, currency="USD") for t in (trade(5, -50, date(2023, 5, 8)), trade(-5, 60, date(2023, 6, 8)))]
    assert run(Records(trades=[SELL], holdings=[owned(6)]), [Records(trades=usd), Records(trades=[BUY])]).totals["cost"] == 40


def test_a_position_sold_short_in_an_earlier_year():
    opened, closed = trade(-3, 90, date(2025, 5, 6), role="open"), trade(3, -60, date(2026, 5, 6), role="close")
    r = run(Records(trades=[closed]), [Records(trades=[opened])])
    assert not r.sales and not r.holdings and asked(r, "short sale")[0].startswith("3 TST, bought on 2026-05-06 for 60 EUR, closed a position whose sale was on 2025-05-06.")
    r = run(Records(holdings=[owned(-3)]), [Records(trades=[opened])])
    assert not asked(r, "short sale")
    r = run(Records(holdings=[owned(-3)]), [Records(trades=[opened, trade(1, -20, date(2025, 7, 1), role="close")])])
    assert "3 TST sold short on 31 December, but the trades on file leave 2 open" in asked(r, "short sale")[0]


def test_a_purchase_after_the_sale_doesn_t_cover_it():
    r = run(Records(trades=[SELL], lots=[bought(10, 100, date(2026, 6, 1))], holdings=[owned(6)]))
    assert r.no_purchase == {"TST": 4} and "The purchases on file leave 10 TST, but you owned 6" in asked(r, "holding")[0]


def test_shares_that_no_statement_lists():
    r = run(Records(holdings=[owned(1, "OTH", "US0000TEST02")]), [Records(trades=[BUY])])
    assert any("you still own 10 TST, but no statement lists them on 31 December" in x for x in asked(r, "holding"))


def test_one_security_at_two_brokers():
    r = run(Records(holdings=[owned(4), replace(owned(6), source="other broker")]), [Records(trades=[BUY])])
    assert not asked(r, "holding") and [h["quantity"] for h in r.holdings] == [10]


# ---- many invented histories: the statements of all years, and the file saved each year, must lead to the same return

class SomeRates(Rates):
    def convert(self, amount, currency, day, to):
        euro = amount * D(80 + day.toordinal() * 7 % 40) / 100 if currency == "USD" else super().convert(amount, currency, day, "EUR")
        return super().convert(euro, "EUR", day, to)


def life(rng, years):
    """Purchases, sales and splits of two securities, and what is owned when each year ends. A split can change the ISIN and the ticker."""
    names, held, records, day, n = {"A": ("A", "US0000TEST01"), "B": ("B", "US0000TEST02")}, {"A": 0, "B": 0}, {y: Records(covered=[("Broker", y)]) for y in years}, date(years[0], 1, 3), 10
    while day.year <= years[-1]:
        which, r = rng.choice("AB"), records[day.year]
        (symbol, isin), have, dice = names[which], held[which], rng.random()
        if dice < .15 and have >= 2:
            new_for, old_for = rng.choice([(2, 1), (3, 1), (1, 2), (1, 5), (3, 2)])
            if after := have * new_for // old_for:
                names[which] = rng.choice([(symbol, isin), (symbol, f"US0000TEST{n}"), (symbol + "X", f"US0000TEST{n}")])
                r.splits.append(Split(day, (isin, symbol), names[which][::-1], D(new_for), D(old_for), D(have), D(after), "account"))
                held[which], n = after, n + 1
        else:
            q = -(have if rng.random() < .3 else rng.randint(1, have)) if dice < .5 and have else rng.randint(1, 20)
            held[which] += q
            r.trades.append(replace(trade(q, -q * rng.randint(5, 30), day, symbol, isin), currency="USD"))
        r.holdings = [replace(owned(q, *names[k]), currency="USD") for k, q in held.items() if q]
        after = day + timedelta(rng.randint(5, 70))
        for y in range(day.year + 1, min(after.year, years[-1]) + 1):
            records[y].holdings = list(r.holdings)
        day = after
    return records


def ledger(years):
    """The average price worked out apart from the app: what the sales of the last year cost."""
    books, total = {}, 0
    for y, r in sorted(years.items()):
        for x in sorted([*r.trades, *r.splits], key=lambda x: x.traded if isinstance(x, Trade) else x.day):
            if isinstance(x, Split):
                quantity, cost = books.pop(x.old[0])
                books[x.new[0]] = [x.after, cost * x.after * x.old_for / (quantity * x.new_for)]
                continue
            book = books.setdefault(x.isin, [D(0), D(0)])
            cost = SomeRates().convert(-x.amount, "USD", x.traded, "EUR") if x.quantity > 0 else book[1] * x.quantity / book[0]
            total -= cost if x.quantity < 0 and y == max(years) else 0
            book[0], book[1] = book[0] + x.quantity, book[1] + cost
    return total


@pytest.mark.parametrize("choices", [{}, {"shares_left": "spread"}, {"lots": "fifo"}])
def test_statements_and_saved_files_lead_to_the_same_return(choices):
    copy = lambda r: Records(trades=list(r.trades), splits=list(r.splits), holdings=list(r.holdings), covered=list(r.covered))
    for seed in range(60):
        years, saved = life(random.Random(seed), [2023, 2024, 2025, 2026]), None
        merged = history.merge(copy(years[2026]), [copy(years[y]) for y in (2025, 2023, 2024)], [], None, 2026, None)
        one = Engine(load_rules(2026), SomeRates(), choices=choices)._run(merged)
        assert "lots" in choices or abs(one.totals["cost"] - ledger(years)) < D("0.05"), seed
        for y in (2023, 2024, 2025, 2026):
            older = [copy(years[x]) for x in range(2023, y)] if seed % 2 else []        # older statements next to the file change nothing
            engine = Engine(load_rules(y), SomeRates(), choices=choices)
            two = engine._run(history.merge(copy(years[y]), older, [], saved, y, engine))
            rows = [Lot(p["symbol"], p["acquired"], p["quantity"], p["cost"], p["currency"], p["source"], p["deductible"], p["deductible_currency"], p["isin"]) for p in two.purchases_left]
            saved = (y + 1, "saved.csv", rows) if rows else None
        assert all(abs(one.totals[k] - two.totals[k]) < D("0.05") for k in one.totals), seed
        assert not [q.text for r in (one, two) for q in r.questions if q.topic in ("holding", "missing purchase", "earlier years")], seed
        lists = [[(h["symbol"], h["acquired"], round(h["quantity"], 2), round(h["cost"])) for h in sorted(r.holdings, key=lambda h: (h["symbol"], h["acquired"]))] for r in (one, two)]
        assert [x[:2] for x in lists[0]] == [x[:2] for x in lists[1]] and all(abs(a - b) <= 1 for x, y in zip(*lists) for a, b in zip(x[2:], y[2:])), seed


# ---- a sale that closes a position and opens another one

REVOLUT, SHORT = dict(platform="Revolut"), "closed what you owned at Broker and opened a short position"


def saved(result, year, path):
    """The list for `year`, written and read as in a real folder."""
    with open(file := path / f"Покупки за {year}.csv", "w", encoding="utf-8", newline="") as f:
        (rows := csv.DictWriter(f, [*result.purchases_left[0]] if result.purchases_left else HEAD.split(","))).writeheader()
        rows.writerows(result.purchases_left)
    return cli.purchases(file, year)[2]


@pytest.mark.parametrize("choice, cost", [("average", 65), ("fifo", 70)])
def test_a_sale_that_closes_and_opens_after_a_year_with_an_ordinary_sale(choice, cost, tmp_path):
    """2025: 5 for 50 at Revolut and 5 for 100 at the other broker, where 4 are sold, so 5 and 1 are left. 2026: 3 sold there. 1 closes the position and costs the average of 15, or its own 20. 2 are sold short and bought back for 50."""
    old = [replace(trade(5, -50, date(2025, 2, 3)), **REVOLUT), trade(5, -100, date(2025, 3, 3)), trade(-4, 100, date(2025, 4, 1))]
    now = [trade(-3, 90, date(2026, 2, 3), role="both"), trade(2, -50, date(2026, 3, 3), role="close")]
    before = run(Records(trades=list(old)), year=2025, lots=choice)
    assert {x["now_at"] for x in before.purchases_left} == {"Revolut 5; Broker 1"}
    for r in (run(Records(trades=list(now)), [Records(trades=list(old))], lots=choice), run(Records(trades=list(now)), listed=saved(before, 2026, tmp_path), lots=choice)):
        assert r.totals["cost"] == cost and ["cover 1, so the app takes the other 2 as sold short" in q for q in asked(r, "short sale")] == [True]


@pytest.mark.parametrize("choice, cost", [("fifo", 50), ("average", 75)])
def test_a_sale_that_closes_and_opens_leaves_the_shares_at_another_broker(choice, cost, tmp_path):
    """2025: 5 for 50 at Revolut and 5 for 100 at the other broker, who sells 10. That closes its 5 and opens 5, which are bought back. In 2026 Revolut sells its 5. They cost 50, or 75 with the average price of 15."""
    old = [replace(trade(5, -50, date(2025, 2, 3)), **REVOLUT), trade(5, -100, date(2025, 3, 3)), trade(-10, 300, date(2025, 4, 1), role="both"), trade(5, -120, date(2025, 5, 6), role="close")]
    now = [replace(trade(-5, 200, date(2026, 6, 1)), **REVOLUT)]
    one = Engine(load_rules(2026), Rates(), choices={"lots": choice})._run(Records(earlier=old, trades=now))
    before = run(Records(trades=list(old)), year=2025, lots=choice)
    left = [(x["quantity"], x["cost"], x["broker"]) for x in before.purchases_left]
    for r in (one, run(Records(trades=list(now)), [Records(trades=list(old))], lots=choice), run(Records(trades=list(now)), listed=saved(before, 2026, tmp_path), lots=choice)):
        assert r.totals["cost"] == cost and not r.purchases_left and not asked(r, "missing purchase")
    assert sum(q for q, *_ in left) == 5 and (choice == "average" or left == [(5, 50, "Revolut")])
    assert ["The purchases on file cover 5, so the app takes the other 5 as sold short." in q for q in asked(before, "short sale")] == [True]


@pytest.mark.parametrize("back, gain", [(0, 300), (4, 180)])
def test_what_an_option_brought_for_shares_that_are_still_sold_short(back, gain, tmp_path):
    """2025: a call is written for 100 and used by the other side, which sells 10 short for 700. In 2026 they are bought back for 50 each: 700 + 100 - 500. If 4 were bought back in 2025, 6 are left: 480 - 300.
    The saved list says nothing about them, so the statement has to, also if you have the same share at another broker."""
    call, day = dict(symbol="CALL", isin="", role="open"), date(2025, 5, 6)
    old = [replace(trade(-1, 100, date(2025, 3, 3), **call), kind="option"), replace(trade(1, 0, day, **call | dict(role="close")), kind="option", used="TST at 70, sold"), trade(-10, 700, day, role="open", used="TST at 70, sold")]
    old += [trade(back, -50 * back, date(2025, 6, 3), role="close")] * bool(back)
    now, choices = [trade(10 - back, -50 * (10 - back), date(2026, 2, 3), role="close")], dict(used_option="price", short_sale_year="closed")
    for other in ([], [replace(trade(5, -100, date(2025, 2, 3)), **REVOLUT)], [trade(5, -100, date(2025, 2, 3), symbol="OTH", isin="US0000TEST02")]):
        before = run(Records(trades=[*old, *other]), year=2025, **choices)
        listed = [None] + [saved(before, 2026, tmp_path)] * bool(other)
        assert [run(Records(trades=list(now)), [Records(trades=[*old, *other])], listed=x, **choices).totals["gains"] for x in listed] == [gain] * len(listed)


def test_what_an_option_brought_for_shares_that_split_while_they_are_sold_short(tmp_path):
    """2025: a call written for 80 is used, which sells 20 short for 120. One becomes two, so 40 are short. In 2026 half of them are bought back for 380: (120 + 80) / 2 - 380."""
    call, day, split = dict(symbol="CALL", isin="", role="open"), date(2025, 5, 6), Split(date(2025, 6, 2), (ISIN, "TST"), (ISIN, "TST"), D(2), D(1), D(25), D(50), "split")
    old = [replace(trade(-1, 80, date(2025, 3, 3), **call), kind="option"), replace(trade(1, 0, day, **call | dict(role="close")), kind="option", used="TST at 6, sold"), trade(-20, 120, day, role="open", used="TST at 6, sold"), replace(trade(5, -100, date(2025, 2, 3)), **REVOLUT)]
    choices = dict(used_option="price", short_sale_year="closed")
    before = run(Records(trades=list(old), splits=[split]), year=2025, **choices)
    for listed in (None, saved(before, 2026, tmp_path)):
        r = run(Records(trades=[trade(20, -380, date(2026, 2, 3), role="close")]), [Records(trades=list(old), splits=[split])], listed=listed, **choices)
        assert (r.totals["gains"], r.totals["losses"]) == (0, 280)


def test_where_shares_were_is_listed_in_the_order_of_purchase(tmp_path):
    """The other broker buys 5 for 50, Revolut 5 for 100, the other broker 5 for 150 and sells 5, its oldest. In 2026 a third one sells 5 that it never bought: those of Revolut are the oldest now.
    So the sale of 8 closes 5 and opens 3. With the average price the 10 sold cost 200."""
    old = [trade(5, -50, date(2025, 1, 3)), replace(trade(5, -100, date(2025, 2, 3)), **REVOLUT), trade(5, -150, date(2025, 3, 3)), trade(-5, 100, date(2025, 4, 1), role="close")]
    now = [replace(trade(-5, 200, date(2026, 1, 6)), platform="Third"), trade(-8, 400, date(2026, 3, 3), role="both")]
    before = run(Records(trades=list(old)), year=2025)
    assert {x["now_at"] for x in before.purchases_left} == {"Revolut 5; Broker 5"}
    for r in (run(Records(trades=list(now)), [Records(trades=list(old))]), run(Records(trades=list(now)), listed=saved(before, 2026, tmp_path))):
        assert r.totals["cost"] == 200 and not r.purchases_left and ["cover 5, so the app takes the other 3 as sold short" in q for q in asked(r, "short sale") if SHORT in q] == [True]


@pytest.mark.parametrize("choice", ["average", "fifo"])
def test_shares_moved_to_a_third_broker_after_the_saved_list(choice, tmp_path):
    """2025: 5 for 50 at Revolut, 1 for 20 at the other broker, who buys 5 for 150 in 2026. A third one sells 5 that it never bought: the oldest, from Revolut. So the sale of 8 closes 6, and 2 are sold short.
    The oldest first: 50 + 20 + 150 = 220. With the average price all 11 cost 220 too."""
    old = [replace(trade(5, -50, date(2025, 1, 3)), **REVOLUT), trade(1, -20, date(2025, 2, 3))]
    now = [trade(5, -150, date(2026, 1, 6)), replace(trade(-5, 200, date(2026, 2, 3)), platform="Third"), trade(-8, 400, date(2026, 3, 3), role="both")]
    before = run(Records(trades=list(old)), year=2025, lots=choice)
    for r in (run(Records(trades=list(now)), [Records(trades=list(old))], lots=choice), run(Records(trades=list(now)), listed=saved(before, 2026, tmp_path), lots=choice)):
        assert r.totals["cost"] == 220 and ["cover 6, so the app takes the other 2 as sold short" in q for q in asked(r, "short sale") if SHORT in q] == [True]


def test_an_older_list_does_not_say_how_many_were_at_each_broker(tmp_path):
    (file := tmp_path / "Покупки за 2026.csv").write_text("symbol,isin,acquired,quantity,cost,currency,deductible,source,broker\nTST,US0000TEST01,2025-02-03,3,30,EUR,45,x,Revolut\nTST,US0000TEST01,2025-03-03,3,60,EUR,45,x,Broker\n", "utf-8")
    r = run(Records(trades=[trade(-3, 90, date(2026, 2, 3), role="both")]), listed=cli.purchases(file, 2026)[2])
    assert "Make that return again, and use its new list." in asked(r, "short sale")[0]


@pytest.mark.parametrize("now_at, places", [("Revolut 5; Broker 1", (("Revolut", 5), ("Broker", 1))), ("ibkr 2;? 3; Revolut 1;", (("Interactive Brokers", 2), ("", 3), ("Revolut", 1))), ("", ()), ("Revolut 5", ()), ("Revolut 5, Broker 1", ()), ("Bank 212, UK 6", (("Bank 212, UK", 6),)), ("Revolut 5,5", None), ("Revolut .", None), ("5", None)])
def test_the_column_that_says_where_the_shares_are(tmp_path, now_at, places):
    (file := tmp_path / "Покупки за 2026.csv").write_text(f'symbol,acquired,quantity,cost,currency,deductible,now_at\nTST,2025-02-03,6,30,EUR,45,"{now_at}"\n', "utf-8")
    if places is None:
        with pytest.raises(ValueError, match="the column now_at of TST should look like"):
            cli.purchases(file, 2026)
    else:
        assert cli.purchases(file, 2026)[2][2][0].now_at == places


def test_a_line_that_says_only_where_its_own_shares_are_does_not_count(tmp_path):
    """The column says where all shares of the security are, the same in each line."""
    (file := tmp_path / "Покупки за 2026.csv").write_text("symbol,acquired,quantity,cost,currency,deductible,now_at\nTST,2025-02-03,5,50,EUR,50,Revolut 5\nTST,2025-03-03,5,100,EUR,100,Broker 5\n", "utf-8")
    assert [x.now_at for x in cli.purchases(file, 2026)[2][2]] == [(), ()]


@pytest.mark.parametrize("choice", ["average", "fifo"])
def test_thirds_of_a_share_leave_no_trace_in_the_saved_list(choice, tmp_path):
    """5 and 10 shares become 3 and 6 with a fraction in cash, then 6 and 12."""
    def split(day, platform, before, after, new_for, old_for):
        return Split(day, (ISIN, "TST"), (ISIN, "TST"), D(new_for), D(old_for), D(before), D(after), platform, (platform,))
    trades = [replace(trade(5, -50, date(2025, 1, 3)), **REVOLUT), trade(10, -200, date(2025, 2, 3)), replace(trade(6, -90, date(2025, 9, 3)), **REVOLUT), replace(trade(-6, 120, date(2025, 10, 3)), **REVOLUT)]
    april, june = date(2025, 4, 3), date(2025, 6, 3)
    splits = [split(april, "Revolut", 5, 3, 2, 3), split(april, "Broker", 10, 6, 2, 3), split(june, "Revolut", 3, 6, 2, 1), split(june, "Broker", 6, 12, 2, 1)]
    r = run(Records(trades=trades, splits=splits), year=2025, lots=choice)
    assert {x["now_at"] for x in r.purchases_left} == {"Broker 12; Revolut 6"} and saved(r, 2026, tmp_path)


@pytest.mark.parametrize("choice", ["average", "fifo"])
def test_how_many_were_at_the_broker_of_a_sale_that_closes_and_opens(choice):
    day, both = lambda m: date(2026, m, 4), trade(-8, 240, date(2026, 9, 4), role="both")
    there = lambda q, m: replace(trade(q, -10 * q, day(m)), **REVOLUT)

    def short(trades, **more):
        r = run(Records(trades=[*trades, both], **more), lots=choice)
        [text] = [q for q in asked(r, "short sale") if SHORT in q]
        return text.split("The purchases on file ")[1].split(" Check")[0], sum(x["quantity"] for x in r.purchases_left)

    assert short([there(10, 1), trade(5, -50, day(2))]) == ("cover 5, so the app takes the other 3 as sold short.", 10)
    # 4 of the 10 had been moved here and were sold, so they're gone at the other broker. Then 5 were bought here.
    assert short([there(10, 1), trade(-4, 50, day(2)), trade(5, -50, day(3))]) == ("cover 5, so the app takes the other 3 as sold short.", 6)
    assert short([], lots=[bought(3, 30, date(2025, 1, 3), isin=ISIN, broker="Broker"), bought(9, 90, date(2025, 1, 3), isin=ISIN, broker="Revolut")]) == ("cover 3, so the app takes the other 5 as sold short.", 9)
    assert short([], lots=[bought(3, 30, date(2025, 1, 3), isin=ISIN), bought(9, 90, date(2025, 1, 3), isin=ISIN, broker="Revolut")]) == ("cover 3 (3 without a known broker), so the app takes the other 5 as sold short.", 9)
    assert short([there(10, 1), trade(9, -90, day(2))]) == ("cover 8, so the app takes none as sold short. That can't be right, because the sale opened a short position too.", 11)
    # A third broker sells 5 that it never bought. They are the oldest of the others: the 1 bought here in January and 4 of the 5 of February. So 5 are left here.
    assert short([trade(1, -10, day(1)), there(5, 2), trade(5, -150, day(3)), replace(trade(-5, 200, day(4)), platform="Third")]) == ("cover 5, so the app takes the other 3 as sold short.", 1)
    # 3 for 2: 5 became 7 here and the half was paid in cash. 10 became 15 there.
    split = Split(day(5), (ISIN, "TST"), (ISIN, "TST"), D(3), D(2), D(15), D(22), "split.pdf", ("Revolut", "Broker"))
    assert short([there(10, 1), trade(5, -50, day(2))], splits=[split]) == ("cover 7, so the app takes the other 1 as sold short.", 15)


@pytest.mark.parametrize("choice", ["average", "fifo"])
def test_what_to_do_about_shares_without_a_known_broker_in_a_sale_that_closes_and_opens(choice, tmp_path):
    """10 bought for 100 without a broker, and 4 bought at Revolut. 10 sold for 300 at Broker, which closed and opened, and 4 of them bought back for 36. So 6 had been there."""
    both, back = trade(-10, 300, date(2026, 5, 6), role="both"), trade(4, -36, date(2026, 6, 2), role="close")
    mine = [bought(10, 100, date(2025, 2, 3), isin=ISIN), bought(4, 80, date(2025, 3, 3), isin=ISIN, broker="Revolut")]
    now = lambda: Records(trades=[both, back])
    first, second = asked(run(now(), typed=mine, lots=choice), "short sale")
    assert "cover 10 (10 without a known broker), so the app takes none as sold short. That can't be right, because the sale opened a short position too. Check that number" in first
    assert ("If you know where the 10 without a known broker were, say it in the field or column broker of each purchase." in first) == (choice == "average")      # else the question "broker" says it
    assert second == "4 TST, bought on 2026-06-02 for 36 EUR, closed more than the app took as sold short on 2026-05-06. The purchase is not in the draft. First settle the question about that sale."
    # In the list that the app saved, the column now_at counts, so the question names that one.
    before = run(Records(), typed=mine, year=2025, lots=choice)
    listed = saved(before, 2026, tmp_path)
    assert {x["now_at"] for x in before.purchases_left} == {"? 10; Revolut 4"}
    [first, _] = asked(run(now(), listed=listed, lots=choice), "short sale")
    assert "If you know where the 10 without a known broker were, write that broker instead of ? in the column now_at of the list that the app saved, in each line of TST." in first
    # Also if the share got a new ticker before the sale. The list has the old one.
    renamed = Split(date(2026, 3, 20), (ISIN, "TST"), ("US0000TEST02", "NEW"), D(1), D(1), D(14), D(14), "account 2026")
    new = [replace(x, symbol="NEW", isin="US0000TEST02") for x in (both, back)]
    [first, _] = asked(run(Records(trades=new, splits=[renamed]), listed=listed, lots=choice), "short sale")
    assert "One sale of NEW" in first and "in the column now_at of the list that the app saved, in each line of TST." in first
    (file := tmp_path / "Покупки за 2026.csv").write_text(file.read_text("utf-8").replace("? 10; Revolut 4", "Broker 6; Revolut 8"), "utf-8")
    r = run(now(), listed=cli.purchases(file, 2026)[2], lots=choice)
    [first] = asked(r, "short sale")
    assert "cover 6, so the app takes the other 4 as sold short. Check that number" in first and "known broker" not in first and "can't be right" not in first
    # 180 for 14 is 12.86 on average, or 10 each with the oldest first. The 4 sold short cost 36.
    assert r.totals["cost"] == (D("77.14") if choice == "average" else 60) + 36


def test_shares_at_another_broker_when_a_sale_closes_and_opens():
    """5 at Broker and 10 at Revolut, 8 sold at Broker."""
    now = lambda *more: Records(trades=[trade(5, -50, date(2026, 2, 3)), *more, trade(-8, 240, date(2026, 5, 6), role="both")])
    there = replace(trade(10, -100, date(2026, 1, 6)), **REVOLUT)
    text = "You also had 10 at other brokers. If you had moved some of them to Broker before that sale, fewer were sold short. The app can't know that, so work it out by hand then."
    assert f"were at another broker. {text}" in asked(run(now(there)), "short sale")[0] and "You also had" not in asked(run(now()), "short sale")[0]


CLOSED = ("closed a short position and bought more. By the purchases on file, nothing that was sold short on 2026-05-06 was still open, so the app counts all of them as shares you own. "
          "That is too many. First settle the question about that sale.")


def test_a_purchase_that_closes_more_than_was_sold_short():
    """8 sold where 5 are on file, so 3 count as sold short. What is bought back after that depends on this number, also under a new ticker."""
    both, name = trade(-8, 240, date(2026, 5, 6), role="both"), "closed more than the app took as sold short on 2026-05-06."
    now = lambda *more, **kinds: asked(run(Records(trades=[trade(5, -50, date(2026, 2, 3)), both, *more], **kinds)), "short sale")[1:]
    assert not now(trade(3, -30, date(2026, 6, 2), role="close"))
    assert [name in x and x.startswith("1 TST") for x in now(trade(4, -40, date(2026, 6, 2), role="close"))] == [True]
    renamed = Split(date(2026, 5, 20), (ISIN, "TST"), ("US0000TEST02", "NEW"), D(1), D(1), D(-3), D(-3), "account 2026")
    assert [name in x and x.startswith("1 NEW") for x in now(trade(4, -40, date(2026, 6, 2), "NEW", "US0000TEST02", role="close"), splits=[renamed])] == [True]
    # After a purchase that opens a position, nothing links a later one to that sale.
    after = now(trade(3, -30, date(2026, 6, 2), role="close"), trade(2, -20, date(2026, 7, 1), role="open"), trade(-2, 30, date(2026, 8, 3), role="close"), trade(1, -10, date(2026, 9, 1), role="close"))
    assert len(after) == 1 and "whose sale is not in these documents" in after[0]
    # Nothing sold short by the purchases on file, and then a purchase that closes and opens.
    more = asked(run(Records(trades=[trade(8, -80, date(2026, 2, 3)), both, trade(4, -40, date(2026, 6, 2), role="both")])), "short sale")
    assert [CLOSED in x for x in more] == [False, True]
    # The same after the 3 that count as sold short were bought back.
    both_ways = now(trade(3, -30, date(2026, 6, 2), role="close"), trade(4, -40, date(2026, 7, 1), role="both"))
    assert [CLOSED in x for x in both_ways] == [True]


def test_splits_with_thirds_leave_no_trace_of_a_share():
    """5 for 50 and 5 for 60, 1 for 3 and then 3 for 1, and 5 sold. 5 are left, not 4.99999998 and 0.00000001 of the older ones."""
    split = lambda day, new, old, before, after: Split(day, (ISIN, "TST"), (ISIN, "TST"), D(new), D(old), D(before), D(after), "account 2026")
    splits = [split(date(2026, 3, 2), 1, 3, 10, D(10) / 3), split(date(2026, 4, 2), 3, 1, D(10) / 3, 10)]
    trades = [trade(5, -50, date(2026, 1, 5)), trade(5, -60, date(2026, 1, 6)), trade(-5, 100, date(2026, 5, 6))]
    for choices in ({}, {"lots": "fifo"}):
        r = run(Records(trades=list(trades), splits=splits, holdings=[owned(5)]), **choices)
        for rows in (r.purchases_left, r.holdings):
            assert [(x["acquired"], x["quantity"], x["cost"]) for x in rows] == [(date(2026, 1, 6), 5, 60)]
    # A real part of a share keeps all its digits.
    part = D("0.1234567891")
    r = run(Records(trades=[trade(part, -5, date(2026, 1, 5))], holdings=[owned(part)]))
    assert [x["quantity"] for x in (*r.purchases_left, *r.holdings)] == [part, part]


@pytest.mark.parametrize("choice", ["average", "fifo"])
def test_two_brokers_with_short_positions_leave_what_each_had(choice, tmp_path):
    """Each broker's own count, kept apart from the app, against what is left in one run, from older statements and from the saved lists."""
    compared = 0
    for seed in range(40):
        rng, own, years, day, n = random.Random(seed), {"Broker": 0, "Revolut": 0}, {y: Records(covered=[("Broker", y), ("Revolut", y)]) for y in (2024, 2025, 2026)}, date(2024, 1, 3), 0
        while day.year < 2027:
            where = rng.choice(list(own))
            have, q = own[where], rng.choice([-9, -5, -2, 3, 6, 10])
            turns = where == "Broker"                       # Revolut has no short positions
            q = q if turns or q > 0 or have + q >= 0 else 4
            role = "" if not turns else ("open" if have * q >= 0 else "both" if abs(q) > abs(have) else "close")
            years[day.year].trades.append(replace(trade(q, -10 * q, day, role=role, seq=n), platform=where))
            own[where], day, n = have + q, day + timedelta(rng.randint(5, 40)), n + 1
        copy = lambda y: Records(trades=list(years[y].trades), covered=list(years[y].covered))
        one = Engine(load_rules(2026), Rates(), choices={"lots": choice})._run(Records(earlier=[*years[2024].trades, *years[2025].trades], trades=list(years[2026].trades)))
        for r in (one, run(copy(2026), [copy(2025), copy(2024)], lots=choice)):
            assert sum(x["quantity"] for x in r.purchases_left) == sum(max(x, 0) for x in own.values()) and sum(x[1] for x in r.short_left) == max(-own["Broker"], 0), seed
            assert choice == "average" or {b: sum(x["quantity"] for x in r.purchases_left if x["broker"] == b) for b in own} == {b: max(x, 0) for b, x in own.items()}, seed
            assert not asked(r, "missing purchase"), seed
        lists, listed = [], None
        for y in (2024, 2025, 2026):
            lists.append(run(copy(y), listed=listed, year=y, lots=choice))
            listed = saved(lists[-1], y + 1, tmp_path) if lists[-1].purchases_left else None
        if any(r.short_left for r in lists[:-1]):
            continue                                    # the list doesn't say what was sold short, so without the statements of that year the app asks
        compared += 1
        there = Counter()
        for part in lists[-1].purchases_left[0]["now_at"].split("; ") if lists[-1].purchases_left else ():
            there[part.rsplit(" ", 1)[0]] += D(part.rsplit(" ", 1)[1])
        assert {b: there[b] for b in own} == {b: max(x, 0) for b, x in own.items()} and sum(x["quantity"] for x in lists[-1].purchases_left) == sum(max(x, 0) for x in own.values()), seed
    assert compared > 10
