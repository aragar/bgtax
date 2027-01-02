"""Invented data only."""
import http.client
import re
import threading
import tomllib
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from hypothesis import given

from bgtax import cli, report, screen, web
from bgtax.engine import Engine, load_rules
from test_random_returns import RULES, draft, returns
from test_words import Texts, missing
from bgtax.securities import Securities
from bgtax.model import Dividend, Holding, Lot, Question, Records, Trade
from bgtax.rates import Rates
from bgtax.readers.ibkr import place


@pytest.fixture
def site(tmp_path):
    (tmp_path / "profile.toml").write_text('year = 2026\nopening_purchases = "p.csv"\nemployment = {}\nreliefs = {amount = 0}\n[[manual_income]]\nplatform = "<b>P2P</b>"\ncode = 603\namount = "1000"\n'
                                           'currency = "EUR"\nsource = "s"\n[[manual_income]]\nplatform = "F"\ncode = "fund"\namount = "1000"\ncurrency = "EUR"\nsource = "s"\n')
    (tmp_path / "p.csv").write_text("symbol,acquired,quantity,cost,currency,source\nAMUNDI,2022-06-15,5,50,EUR,typed\n")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    server, address = screen.server(case, tmp_path / "out")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, path = re.match(r"http://(.*?)(/.*)", address).groups()

    def ask(form=None, path=path, **headers):
        c = http.client.HTTPConnection(host)
        body = urlencode(form) if form else None
        c.request("POST" if form else "GET", path, body, {"Content-Type": "application/x-www-form-urlencoded"} | headers if form else headers)
        r = c.getresponse()
        return r.status, r.read().decode()
    ask.address = address
    yield ask, tmp_path
    server.shutdown()
    server.server_close()


def test_the_bars_show_the_tax(site):
    """Both kinds bring in 1000. The interest costs 10% and the dividend 5%, so half as much. A dividend whose tax was paid abroad costs nothing and has no bar."""
    ask, _ = site
    bars = lambda page: re.findall(r"<h3>([^<]+)</h3><small>[^<]+</small></span><span class=track><i style='width:(\d+)%'></i></span><b>([\d.]+)<", page)
    assert bars(ask()[1]) == [("Interest", "100", "100.00"), ("Dividends", "50", "50.00")]
    paid = Dividend("AAA", "US0000TEST01", "AAA INC", date(2026, 3, 2), D(1000), D(100), "EUR", "s")
    result = Engine(RULES, Rates()).run(Records(dividends=[paid]))
    assert bars(screen._came_from(SimpleNamespace(rules=RULES), result)) == [("Dividends", "0", "0.00")]


def test_settling_choosing_and_saving(site):
    ask, folder = site
    page = ask()[1]
    # Interest: 10% of 1000 less the 5% for paying early is 95. The fund pays a dividend of 1000, 5% is 50. As interest it would be 100, before those 5%.
    assert ">145 EUR<" in page.replace(".00", "") and "2 left to settle" in page and "<b>P2P" not in page and "you pay 50.00 EUR more" in page
    assert "Choose the country where each company is registered." in page and "<b>F</b>" in page                  # a dividend needs a country, and nothing says it
    assert "<b>Income from Revolut Flexible Cash:</b> the choice in use is not confirmed by NAP." in page
    case = cli.load(folder, folder / "profile.toml")
    for html in (page, report.as_html(case.draft(), case.rules)):         # the text of a source is no link, only the name of its site
        said = html[html.index("what is paid out to holders of units is a dividend"):]
        assert said.startswith("what is paid out to holders of units is a dividend. <a href='https://kik-info.com/stanovishta-na-nap/9a369bb72596d24073b299baea953436'>kik-info.com</a>")
        assert ">revolut.com</a>" in said and ">finoro.bg</a>" in said
    for q in re.findall(r"name='id' value='(\w+)'", page):
        assert ask({"action": "settle", "id": q, "note": "checked <i>"})[0] == 303
    assert ask({"action": "choice", "name": "fund_income", "value": "603"})[0] == 303 and ">190 EUR<" in ask()[1].replace(".00", "")
    page = ask()[1]
    assert "Everything is settled" in page and "checked &lt;i&gt;" in page
    ask({"action": "write"})
    assert "Saved to" in ask()[1]
    saved = (folder / "out" / "2027" / "Чернова 2026.html").read_text("utf-8")
    assert "<form" not in saved and "checked &lt;i&gt;" in saved
    assert len(cli.load(folder, folder / "profile.toml").draft().questions) == 0      # kept for the next run


def test_the_country_of_a_company_can_be_chosen_changed_and_taken_back(site):
    """A dividend of 1000 EUR. From Japan it is free of tax here, from Taiwan 5% of it is due."""
    ask, folder = site
    row = lambda: cli.load(folder, folder / "profile.toml").draft().dividends[0]
    part = lambda title: (page := ask()[1])[(i := page.index(f"<h3>{title}")):page.index("</form>", i)]
    form = part("Where companies are registered")
    assert "Look it up" not in form             # it has no ISIN
    assert form.count("<option") == 250 and "<option value=JP>Япония (JP)</option>" in form and " selected" not in form and "<select name='F'" not in part("Countries you entered")
    for code, country, due in (("TW", "Тайван", 50), ("JP", "Япония", 0)):
        assert ask({"action": "country", "F": code})[0] == 303 and (row()["country"], row()["due"]) == (country, due)
        assert f"<option value={code} selected>" in part("Countries you entered") and "<h3>Where companies are registered" not in ask()[1]
    for wrong in ({"F": "XX"}, {"G": "JP"}, {}):
        ask({"action": "country"} | wrong)
        assert "That change was not understood" in ask()[1] and row()["country"] == "Япония"
    assert ask({"action": "country", "F": ""})[0] == 303 and row()["country"] == "?" and "<h3>Where companies are registered" in ask()[1]


@pytest.mark.parametrize("says, found", [('F = "JP"', "Япония"), ('G = "JP"', "no statement of this year shows it"), ('F = "Japan"', "two letters, such as JP"), ('F = 1', "two letters, such as JP"), ('F = "jp"', "Япония")])
def test_a_country_in_the_profile(tmp_path, says, found):
    (tmp_path / "profile.toml").write_text(f"""year = 2026\n[countries]\n{says}\n[[manual_income]]\nplatform = "F"\ncode = "fund"\namount = "1000"\ncurrency = "EUR"\nsource = "s"\n""")
    if found == "Япония":
        case = cli.load(tmp_path, tmp_path / "profile.toml")
        assert case.draft().dividends[0]["country"] == found
        screen.apply(case, tmp_path, {"action": ["country"], "F": [""]})                # the screen can take it back
        assert case.draft().dividends[0]["country"] == "?"
    else:
        with pytest.raises(ValueError, match=f"countries, .*: .*{found}"):
            cli.load(tmp_path, tmp_path / "profile.toml")


def test_a_fund_that_is_not_a_company_can_be_left_out(site):
    """The list for the return loses its units. The purchases for the next year keep them, and so does the question about them."""
    ask, folder = site
    now = lambda: cli.load(folder, folder / "profile.toml")
    part = lambda: (page := ask()[1])[(i := page.index("<h3>Funds that aren't companies")):page.index("</details>", i)]
    before, said = now().draft(), part()
    assert ">Take it off the list<" in said and "Not on the list" not in said and "href='https://kik-info.com/stanovishta-na-nap/03448d090378a4037af91ec6ffaa0ef4'" in said
    assert [h["quantity"] for h in before.holdings] == [5] and not [n for n in before.notes if n.topic == "fund_units"]
    assert ask({"action": "fund", "fund": "AMUNDI", "value": "out"})[0] == 303
    after, other = now().draft(), part()
    assert not after.holdings and [n.text for n in after.notes] == [note := "5 units of AMUNDI. You said that this fund isn't a company"]
    assert ">Put it back on the list<" in other and ">Take it off the list<" not in other and "Not on the list" in other and not missing([*Texts(said + other).found, note, "5 units of AMUNDI PLAN A. You said that this fund isn't a company"])
    assert after.totals == before.totals and after.purchases_left == before.purchases_left and [q.id for q in after.questions if q.topic == "amundi"] == [q.id for q in before.questions if q.topic == "amundi"] != []
    ask({"action": "write"})
    assert "AMUNDI,,2022-06-15,5,50.00,EUR" in (folder / "out/2027/Покупки за 2027.csv").read_text("utf-8")
    draft = (folder / "out/2027/Чернова 2026.html").read_text("utf-8")
    rule = "<a href='https://kik-info.com/stanovishta-na-nap/03448d090378a4037af91ec6ffaa0ef4'>чл. 50, ал. 1, т. 4, НАП 17.08.2026</a>"
    assert "Left out of the draft" in draft and draft.count(rule) == 1 == report.as_html(before, now().rules).count(rule)          # also next to a fund that is on the list
    ask({"action": "fund", "fund": "AMUNDI", "value": ""})
    assert now().draft().holdings == before.holdings and part() == said
    ask({"action": "fund", "fund": "TST", "value": "out"})
    assert "That change was not understood" in ask()[1] and now().review["not_companies"] == []
    short = now()
    short.records.holdings[:] = [Holding("FUND", "", "A fund sold short", D(-5), "EUR", "s", True), Holding("SHARE", "", "A share", D(5), "EUR", "s")]
    assert "Funds that aren't companies" not in screen.page(short, short.draft(), folder)


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("isin, answers", [("IE000TEST001", {}), ("", {("EXFU at Two", "IE000TEST001"): True})])
def test_a_fund_at_two_brokers_is_left_out_as_one(tmp_path, order, isin, answers):
    """Only one of them calls it a fund, and its name there can have no ISIN. 5 + 7 = 12 units."""
    (tmp_path / "profile.toml").write_text("year = 2026\nemployment = {}\nreliefs = {amount = 0}\n")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    case.records.lots.append(Lot("EXFU", date(2025, 3, 7), D(12), D(1200), "EUR", "typed", isin="IE000TEST001"))
    case.records.holdings += [Holding("EXFU", "IE000TEST001", "Example World", D(5), "EUR", "one.pdf", platform="One"), Holding("EXFU", isin, "Example World UCITS ETF", D(7), "EUR", "two.pdf", True, platform="Two")][::order]
    case.records.key = Securities(case.records, answers)
    assert [h["quantity"] for h in case.draft().holdings] == [12]
    shown = lambda: re.findall(r"name='fund' value='(.*?)'><input type=hidden name='value' value='(.*?)'>", screen._funds(case))
    (fund, value), = shown()
    screen.apply(case, tmp_path, {"action": ["fund"], "fund": [fund], "value": [value]})
    assert not case.draft().holdings and [n.text for n in case.draft().notes] == ["12 units of EXFU. You said that this fund isn't a company"] and shown() == [(fund, "")]
    case.review["not_companies"] = ["IE000TEST001" if fund != "IE000TEST001" or isin else "EXFU at Two"]            # what an answer before that called it
    assert not case.draft().holdings and shown() == [(fund, "")]
    screen.apply(case, tmp_path, {"action": ["fund"], "fund": [fund], "value": [""]})
    assert [h["quantity"] for h in case.draft().holdings] == [12] and case.review["not_companies"] == []


def test_the_country_of_an_adr_that_nothing_marks_can_be_entered(tmp_path):
    """Its name says only the company, and tax was taken, so the draft shows the country of the ISIN. Then it says who entered the other one."""
    (tmp_path / "profile.toml").write_text("year = 2026\nemployment = {}\nreliefs = {amount = 0}\n")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    case.records.dividends.append(Dividend("TST", "US0000TEST01", "Example Motors", date(2026, 3, 2), D(100), D(1), "EUR", "d.pdf"))
    case.records.key = Securities(case.records)
    draft = lambda: (case.draft().dividends[0]["country"], case.draft().totals["dividend_tax_due"], "you entered it" in report.as_html(case.draft(), case.rules))
    assert draft() == ("САЩ", 4, False) and "<option value='US0000TEST01' translate=no>Example Motors (TST)</option>" in screen._countries(case, case.draft())
    screen.apply(case, tmp_path, {"action": ["country"], "company": ["US0000TEST01"], "code": ["JP"]})
    assert draft() == ("Япония", 0, True) and "<select name=company" not in (again := screen._countries(case, case.draft())) and "<select name='US0000TEST01'" in again
    for wrong in ({"company": ["US0000TEST02"], "code": ["JP"]}, {"company": ["US0000TEST01"]}, {"company": ["US0000TEST01"], "code": ["XX"]}):
        with pytest.raises(ValueError, match="not understood"):
            screen.apply(case, tmp_path, {"action": ["country"]} | wrong)


def test_the_question_says_what_the_link_holds(tmp_path):
    (tmp_path / "profile.toml").write_text("year = 2026\nemployment = {}\nreliefs = {amount = 0}\n")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    case.records.dividends.append(Dividend("TST", "US0000TEST01", "Test ADR", date(2026, 3, 2), D(100), D(10), "EUR", "d.pdf"))
    case.records.key = Securities(case.records)
    assert "“Look it up” opens the public register of companies. The link holds only the ISIN." in screen.page(case, case.draft(), tmp_path / "out")


def test_each_company_has_a_link_to_the_public_register():
    """The register finds the company of an ADR by the ISIN. Without an ISIN there is nothing to look up."""
    form = screen._registered({"US0000TEST01": ("Test ADR", "TST", "US0000TEST01", "", ""), "F": ("F", "F", "", "", "")})
    assert re.findall("<a href='(.*?)' target=_blank rel='noopener noreferrer'>Look it up</a>", form) == ["https://search.gleif.org/#/search/simpleSearch=US0000TEST01"] and form.count("<select") == 2


def test_the_country_stays_when_a_share_gets_another_name(tmp_path):
    """One broker shows no ISIN. Once you say that the two are the same share, the country counts for both, and the next answer replaces it."""
    (tmp_path / "profile.toml").write_text("year = 2026\nemployment = {}\nreliefs = {amount = 0}\n")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    case.records.dividends += [Dividend("TST", isin, "Test ADR", date(2026, 3, 2), D(100), D(0), "EUR", "d.pdf", platform=p) for isin, p in (("", "Two"), ("US0000TEST01", "One"))]
    countries = lambda: {d["country"] for d in case.draft().dividends}
    case.records.key = Securities(case.records, {("TST at Two", "US0000TEST01"): False})
    screen.apply(case, tmp_path, {"action": ["country"], "TST at Two": ["TW"], "US0000TEST01": [""]})
    assert countries() == {"Тайван", "?"}
    del case.review["countries"]["US0000TEST01"]
    case.records.key = Securities(case.records, {("TST at Two", "US0000TEST01"): True})
    assert countries() == {"Тайван"} and screen._countries(case, case.draft()).count("<select") == 1
    screen.apply(case, tmp_path, {"action": ["country"], "US0000TEST01": ["JP"]})
    assert countries() == {"Япония"}


def test_the_list_of_shares_left_is_shown_with_your_own_figures(site):
    ask, folder = site
    case = cli.load(folder, folder / "profile.toml")
    day = date(2026, 5, 4)
    case.records.lots += [Lot("TST", date(2020, 1, 2), D(1000), D(10000), "EUR", "s"), Lot("TST", date(2021, 1, 4), D(3000), D(37500), "EUR", "s")]
    case.records.trades.append(Trade("P", "TST", "stock", day, day, "NYSE", D(-800), D(9000), "EUR", "s"))
    case.records.holdings.append(Holding("TST", "", "<i>Test", D(3200), "EUR", "s", country="DE"))
    case.records.key = Securities(case.records)
    result = case.draft()
    for html in (screen.page(case, result, folder / "out"), report.as_html(result, case.rules)):
        assert all(x in html for x in ("38,000.00", "39,500.00", "2,400", "&lt;i&gt;Test")) and html.count("every purchase loses the same part") == 1
    card = screen._choices(case, result)
    # 800 of 4000 sold. Oldest first: 200 and 3000 are left. A part of every purchase: 800 and 2400. The longest bar is the 3000.
    assert re.findall(r"<span>(\S+)</span><span class=track><i style='width:(\d+)%'></i></span><span>([\d,]+)<", card) == [
        ("2020-01-02", "7", "200"), ("2021-01-04", "100", "3,000"), ("2020-01-02", "27", "800"), ("2021-01-04", "80", "2,400")]
    assert "The oldest first<b>Recommended. Used now</b><small style='font-weight:400'>Supported by Interactive Brokers</small>" in card and "A part of every purchase<b>Same tax</b>" in card and "&lt;i&gt;Test, shares left:" in card
    assert "38,000.00" not in card[:card.index("<details>")] and "also for" not in card
    folder, _ = case.write(folder / "out")
    [_, one, two, amundi] = (folder / "Покупки за 2027.csv").read_text("utf-8-sig").splitlines()
    # 38000 of the 47500 are not deducted yet, 11.875 for each of the 3200.
    assert one == "TST,,2020-01-02,200,2000.00,EUR,2375.0000,EUR,s,P,,? 3200" and two.startswith("TST,,2021-01-04,3000,37500.00,EUR,35625.0000")


def lines(html):
    """What a person reads under "Where the tax comes from": {name: (what is said, tax)}, what each line is made of, and the sums below."""
    part = html[html.index("Where the tax comes from"):html.index("<h2>Details")]
    kinds, inside = {}, {}
    for block in re.findall(r"class='(?:group|card) kind'>.*?(?=<details class='group kind'|<div class='card kind'|<div class=sums)", part):
        name, says, tax = re.search(r"<h3>(.*?)</h3><small>(.*?)</small>.*?<b>(.*?)</b>", block).groups()
        kinds[name], inside[name] = (says, tax), ITEM.findall(block.partition("</summary>")[2])
    return kinds, inside, ITEM.findall(part.partition("<div class=sums>")[2].partition("<h2>")[0])


ITEM = re.compile(r"<div class=item><span>(?:<b>)?(.*?)(?:</b>)?(?:<br><small>(.*?)</small>)?</span><(?:b|span)>(?:<b>)?(.*?)<")


def test_the_lines_say_where_the_tax_comes_from(tmp_path):
    """Two gains of 100 and 60 and a loss of 30, and a gain of 500 that is tax-free: 130 less 10% is 117, and the tax on it 11.70. Salary 1,000: 100. Interest 200: 20, with 8 paid abroad.
    A dividend of 40 with 1 paid abroad: 2 less 1. In all 131.70 less 8, less 90 withheld: 33.70, 5% off is 1.69 (rounded up), 32.01 left, 32 in whole euros. With the dividend 33."""
    (tmp_path / "profile.toml").write_text('year = 2026\n[employment]\ntaxable = "1000"\ntax_withheld = "90"\n[[manual_income]]\nplatform = "A & B"\ncode = 603\namount = "200"\ncurrency = "EUR"\nsource = "s"\ntax = "8"\ncountry = "IE"\n'
                                           + "".join(f'[[market_segments]]\nisin = "{isin}"\nvenue = "IBIS"\nsegment = "{segment}"\n' for isin, segment in (("DE000TEST004", "XETA"), ("US0000TEST01", "XETB"), ("US0000TEST02", "XETB"))))
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    day = date(2026, 5, 4)
    for n, (symbol, venue, paid, got) in enumerate((("ONE", "IBIS", 10, 70), ("ONE", "IBIS", 10, 50), ("TWO", "IBIS", 10, 70), ("BAD", "NYSE", 40, 10), ("FREE", "IBIS", 10, 510))):
        isin = {"ONE": "US0000TEST01", "TWO": "US0000TEST02", "BAD": "US0000TEST03", "FREE": "DE000TEST004"}[symbol]
        case.records.lots.append(Lot(symbol, date(2020, 1, 2), D(3), D(paid), "EUR", "s"))
        sold = date(2026, 5, 4 + n)
        case.records.trades.append(Trade("Interactive Brokers", symbol, "stock", sold, sold, venue, D(-3), D(got), "EUR", "s", isin, n, sec_type="COMMON"))
    case.records.dividends.append(Dividend("ONE", "US0000TEST01", "One <Inc>", day, D(40), D(1), "EUR", "s"))
    case.records.key = Securities(case.records)
    result = case.draft()
    kinds, inside, sums = lines(screen.page(case, result, tmp_path / "out"))
    assert kinds == {"Salary": ("1,000 taxed", "100.00"), "Sales": ("117.00 taxed", "11.70"), "Interest": ("200.00 taxed", "20.00"), "Dividends": ("40.00 received", "1.00")}
    name = lambda x: f"<span translate=no>{x}</span>"
    assert inside == {"Salary": [], "Interest": [(name("A &amp; B"), "", "200.00")], "Dividends": [(name("One &lt;Inc&gt;"), "40.00 received, 1.00 paid abroad", "1.00")],
                      "Sales": [("Gains", "", "+160.00"), ("Losses", "", "−30.00"), ("10% off for costs", "", "−13.00"), ("Taxed", "", "117.00"),
                                (name("FREE"), "3 in 1 sale, tax-free", "+500.00"), (name("ONE"), "6 in 2 sales", "+100.00"), (name("TWO"), "3 in 1 sale", "+60.00"), (name("BAD"), "3 in 1 sale, taxed until confirmed", "−30.00")]}
    assert sums == [("Tax on interest paid abroad", "", "−8.00"), ("Withheld by your employer", "", "−90.00"), ("5% off", "if you file online and pay by 31 March, and owe nothing else. Otherwise you pay 34.00 EUR", "−1.69"), ("Rounding", "", "−0.01"), ("To pay", "", "33.00 EUR")]


@given(returns())
def test_the_lines_add_up_to_what_is_to_be_paid(made):
    result = draft(*made[:3])
    kinds, inside, sums = lines("Where the tax comes from" + screen._came_from(SimpleNamespace(rules=RULES), result) + "<h2>Details")
    number = lambda text: D(text.split()[0].replace(",", "").replace("−", "-"))
    assert bool(kinds) == bool(sums) and sum(number(tax) for _, tax in kinds.values()) + sum(number(x[2]) for x in sums[:-1]) == (number(sums[-1][2]) if sums else 0) == result.totals["due"] + result.totals["dividend_tax_due"]
    assert all(abs(number(x[2])) < 2 for x in sums if x[0] == "Rounding")
    if "Sales" in kinds:
        gains, losses = (number(x[2]) for x in inside["Sales"][:2])
        *made, taxed = (number(x[2]) for x in inside["Sales"][:[x[0] for x in inside["Sales"]].index("Taxed") + 1])
        assert sum(made) == taxed
        assert abs(gains + losses - sum(number(value) for _, says, value in inside["Sales"][4:] if says and "tax-free" not in says)) < D("0.5")


def test_a_purchase_later_on_the_day_of_a_sale_says_what_is_recommended_and_why(site):
    """10 for 100 are sold for 150, and later that day 10 are bought for 200. The tax is 4.50 or nothing."""
    ask, folder = site
    case = cli.load(folder, folder / "profile.toml")
    day, before = date(2026, 5, 4), case.draft().totals["tax"]
    case.records.lots.append(Lot("TST", date(2020, 1, 2), D(10), D(100), "EUR", "s"))
    case.records.trades += [Trade("P", "TST", "stock", day, day, "NYSE", D(q), D(amount), "EUR", "s", seq=place(time, 1, False)) for time, q, amount in (("15:00:00", 10, -200), ("10:00:00", -10, 150))]
    case.records.key = Securities(case.records)
    result = case.draft()
    assert result.totals["tax"] - before == D("4.50")
    why = "you can&#x27;t have sold a share that you bought later"
    card = screen._choices(case, result)
    assert why in card and "you didn&#x27;t own them yet when you sold<b>Recommended. Used now</b>" in card and "the law names the date, not the time<b>-4.50 EUR tax</b>" in card
    assert why in report.as_html(result, case.rules) and "You bought more of these shares later that day." in report.as_html(result, case.rules)


def test_a_choice_between_three_is_one_card_with_the_tax_of_each():
    # Paid 60 for a call that was used. Its loss of its own saves 60 x 0.9 x 10%, and in the price of shares that are still there it saves nothing yet.
    call, day = dict(kind="option", venue="", currency="EUR", source="s"), date(2026, 5, 4)
    trades = [Trade("P", "CALL", traded=day, settled=day, quantity=D(q), amount=D(amount), role=role, used=used, seq=n, **call) for n, (q, amount, role, used) in enumerate(((1, -60, "open", ""), (-1, 0, "close", "TST at 50, bought")))]
    trades.append(Trade("P", "TST", "stock", day, day, "NYSE", D(10), D(-500), "EUR", "s", role="open", used="TST at 50, bought"))
    rules = load_rules(2026)
    result = Engine(rules, Rates()).run(Records(trades=[Trade("P", "TST", "stock", day, day, "NYSE", D(-1), D(600), "EUR", "s", role="open"), *trades]))
    card = screen._choices(SimpleNamespace(rules=rules), result)
    assert card.count("id=used_option") == 1 and card.count("value='used_option'") == 3
    assert "Tax not known" not in card and "what you got is a gain<b>Default. Used now</b><small style='font-weight:400'>Supported by redtapepayments</small>" in card and "a gain of its own<b>-5.40 EUR tax</b><small style='font-weight:400'>Supported by FinOro</small>" in card
    assert "A part of the price of the shares<b>Same tax</b></button>" in card          # redtapepayments calls it possible, but not safe


def test_the_default_is_marked_also_after_another_option_was_picked():
    points = lambda chosen, other: [dict(name="reward_price", chosen=chosen, other=other, tax_change=D(1))]
    for chosen, other, zero, value in (("zero", "value", "Default. Used now", "+1 EUR tax"), ("value", "zero", "Default. +1 EUR tax", "Used now")):
        card = screen._choices(SimpleNamespace(rules=load_rules(2026)), SimpleNamespace(open_points=points(chosen, other), currency="EUR", year=2026))
        assert f"Zero<b>{zero}</b></button>" in card and f"when you got them<b>{value}</b><small style='font-weight:400'>Supported by FinOro, redtapepayments</small></button>" in card


def test_a_choice_whose_tax_needs_a_missing_rate_says_so():
    points = [dict(name="used_option", chosen="no_loss", other=other, tax_change=change) for other, change in (("loss", D(-5)), ("price", None))]
    card = screen._choices(SimpleNamespace(rules=load_rules(2026)), SimpleNamespace(open_points=points, currency="EUR", credits=[]))
    assert "own<b>-5 EUR tax</b>" in card and "shares<b>Tax not known</b>" in card


def shares_left(purchases, others=0):
    """The question for one security, and for some others: (what is seen at once, what is behind "Why"). purchases: [(day, currency, left with a part of every purchase sold, left with the oldest first)]"""
    row = lambda q: (q, q * 10, q * 10) if q else None
    listed = [dict(acquired=day, currency=currency, **{"in": {"spread": row(some), "oldest": row(oldest)}}) for day, currency, some, oldest in purchases]
    rules = tomllib.loads((Path(cli.__file__).parent / "rules" / "2026.toml").read_text("utf-8"))
    point = dict(name="shares_left", chosen="oldest", other="spread", tax_change=D(0), lists=[dict(name=f"Share {i}", purchases=listed, total={"spread": D(540), "oldest": D(500)}) for i in range(others + 1)])
    return screen._choices(SimpleNamespace(rules=rules), SimpleNamespace(open_points=[point], currency="EUR", credits=[])).split("<details>")[:2]


BAR = r"aria-label='Bought ([^']+), (\S+) left' style='--wide:(\d+)ch'>.*?width:(\d+)%"


@pytest.mark.parametrize("more, says", [(1, "Why, and what you paid, also for another security<"), (2, "Why, and what you paid, also for 2 other securities<")])
def test_the_question_about_shares_left_stays_short(more, says):
    """Six purchases of 10 shares, 30 of the 60 sold: the newest three are left, or 5 of each. The two oldest and the two newest show that. The others are in the table."""
    short, table = shares_left([(date(2020 + i, 1, 2), "EUR", D(5), D(10) if i > 2 else None) for i in range(6)], more)
    days = ["2020-01-02", "2021-01-02", "2024-01-02", "2025-01-02"]
    assert re.findall(BAR, short) == [(d, q, "2", w) for d, q, w in zip(days, ("0", "0", "10", "10"), ("0", "0", "100", "100"))] + [(d, "5", "2", "50") for d in days]
    assert shares_left([(date(2020 + i, 1, 2), "EUR", D(5), D(5)) for i in range(5)])[0].count("1 more purchase<") == 2
    assert short.count("2 more purchases") == 2 and "Share 0" in short and "Share 1" not in short and says in table and f"Share {more}" in table and table.count("2022-01-02") == more + 1


def test_the_bars_of_the_shares_left_can_be_compared():
    """A big purchase that isn't shown doesn't make the others too small to see, every number gets the same room, and two currencies on one day are told apart."""
    big = [(date(2020 + i, 1, 2), "EUR", D(9000) if i == 2 else D("7.5"), D(10000) if i == 2 else None if i == 0 else D(10)) for i in range(5)]
    assert [(w, width) for _, _, w, width in re.findall(BAR, shares_left(big)[0])] == [("3", "0")] + [("3", "100")] * 3 + [("3", "75")] * 4
    one_day = [(date(2020, 1, 2), currency, some, oldest) for currency, some, oldest in (("EUR", D("666.66666"), D("0")), ("USD", D("1333.3333"), D("2000.00")))]
    assert re.findall(BAR, shares_left(one_day)[0]) == [("2020-01-02 EUR", "0", "10", "0"), ("2020-01-02 USD", "2,000", "10", "100"), ("2020-01-02 EUR", "666.6667", "10", "33"), ("2020-01-02 USD", "1,333.3333", "10", "67")]


def test_the_row_of_a_market_speaks_for_all_its_sales(tmp_path):
    """The segment is in the register since 25 November 2024. The sale before that day stays taxed."""
    (tmp_path / "profile.toml").write_text('year = 2024\nemployment = {}\n[[market_segments]]\nisin = "DE000TEST001"\nvenue = "IBIS"\nsegment = "XEMI"\n')
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    case.records.lots.append(Lot("TST", date(2020, 1, 2), D(2), D(20), "EUR", "s"))
    row = lambda: re.search(r"<b translate=no>TST</b> IBIS, ([^<]+?) <small>", screen.page(case, case.draft(), tmp_path / "out"))[1]
    for n, (day, says) in enumerate(((date(2024, 12, 2), "tax-free"), (date(2024, 11, 22), "not all tax-free"))):
        case.records.trades.insert(0, Trade("Interactive Brokers", "TST", "stock", day, day, "IBIS", D(-1), D(50), "EUR", "s", "DE000TEST001", n, sec_type="COMMON"))
        case.records.key = Securities(case.records)
        assert row() == says


def test_a_sale_offers_only_the_segments_of_its_own_market(tmp_path):
    (tmp_path / "profile.toml").write_text('year = 2026\nemployment = {}\n[[market_segments]]\nisin = "DE000TEST001"\nvenue = "AEB"\nsegment = "XETA"\n')
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    day = date(2026, 5, 4)
    case.records.lots.append(Lot("TST", date(2020, 1, 2), D(4), D(40), "EUR", "s"))
    case.records.trades += [Trade("Interactive Brokers", "TST", "stock", day, day, venue, D(-1), D(50), "EUR", "s", "DE000TEST001", n, sec_type="COMMON")
                            for n, venue in enumerate(("AEB", "GETTEX", "SBF", "EUDARK"))]
    case.records.key = Securities(case.records)
    offered = lambda: re.findall(r"<b translate=no>TST</b> (\w+), ([^<]+?) <small>.*?<option value=''>Not confirmed</option>(.*?)</select>", screen.page(case, case.draft(), tmp_path / "out"))
    rows = {venue: (treated, re.findall(r"value=(\w+)( selected)?>", options)) for venue, treated, options in offered()}
    assert rows == {"AEB": ("taxed until confirmed", [("XAMS", ""), ("XAMC", "")]), "GETTEX": ("taxed until confirmed", [("MUNC", ""), ("MUND", "")]),
                    "SBF": ("taxed until confirmed", [("XPAR", ""), ("XPMC", ""), ("ALXP", ""), ("XMLI", "")])}
    pick = lambda venue, value: screen.apply(case, tmp_path / "out", {"action": ["segment"], "isin": ["DE000TEST001"], "venue": [venue], "value": [value]})
    for venue, value in (("AEB", "XETA"), ("GETTEX", "MUNA"), ("SBF", "XETA"), ("EUDARK", "XAMS"), ("", "XETA"), ("AEB", "NOPE")):
        with pytest.raises(ValueError):
            pick(venue, value)
    assert not case.saved.exists() and not case.review["segments"]
    for venue, value, treated in (("AEB", "XAMS", "tax-free"), ("GETTEX", "MUND", "taxed"), ("GETTEX", "", "taxed until confirmed")):
        pick(venue, value)
        assert next(t for v, t, _ in offered() if v == venue) == treated


def test_last_years_file_replaces_older_documents(tmp_path, monkeypatch):
    """The units subscribed in earlier years are in the file, and the documents of those years may still be in the profile."""
    lots = [Lot("AMUNDI", date(y, 6, 15), D(5), D(50), "EUR", f"a.pdf, O-{y}") for y in (2024, 2026)]
    monkeypatch.setitem(cli.READERS, "amundi", lambda *a: Records(lots=list(lots)))
    monkeypatch.setattr(cli, "text_of", lambda *a, **k: "text")
    (tmp_path / "profile.toml").write_text('year = 2026\nopening_purchases = "p.csv"\nemployment = {}\n[[documents]]\ntype = "amundi"\nfile = "a.pdf"\n')
    head = "symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency,source\n"
    for file, units in ((head + 'AMUNDI,,2024-06-15,5,50,EUR,50.0000,EUR,"a.pdf, O-2024"\n', 10), (head, 10)):
        (tmp_path / "p.csv").write_text(file)
        assert [h.quantity for h in cli.load(tmp_path, tmp_path / "profile.toml").records.holdings] == [units]


def test_a_choice_asks_the_questions_about_older_years_again(tmp_path):
    """By the trade day, a purchase of 5 January can't be in the list of what was owned when the year began. By the settlement date it can."""
    (tmp_path / "p.csv").write_text("symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency,source\nTST,,2026-01-05,10,1000,EUR,1000.0000,EUR,s\n")
    (tmp_path / "profile.toml").write_text('year = 2026\nopening_purchases = "p.csv"\nemployment = {}\n')
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    asks = lambda: any("it has TST of 2026-01-05" in q.text for q in case.draft().questions)
    for value, asked in (("settled", False), ("trade", True), ("settled", False)):
        screen.apply(case, tmp_path / "out", {"action": ["choice"], "name": ["rate_date"], "value": [value]})
        assert asks() == asked, value


def test_a_question_about_what_you_typed_in_has_its_own_heading():
    questions = [Question("typed day", "one"), Question("amundi", "two")]
    html = screen._questions(SimpleNamespace(questions=questions, unknown_tax={}, unproven={}, unknown_market={}), web.ADD)
    assert re.findall(r"<h3>(.*?)</h3>.*?<button type=button data-step=(\w+)>(.*?)</button>", html) == [("Purchases that you typed in", "extra", "Add purchases"), ("Employee plan", "extra", "Add a payout")]


def test_nothing_is_overwritten_unless_asked(site):
    ask, folder = site
    ask({"action": "write"})
    ask({"action": "write"})
    assert "Not done" in ask()[1]
    ask({"action": "write", "replace": "on"})
    assert "Saved to" in ask()[1]


def test_others_cannot_reach_it(site):
    ask, _ = site
    form = {"action": "choice", "name": "fund_income", "value": "8143"}
    assert ask(path="/")[0] == 404 and ask(Host="evil.example")[0] == 404
    assert ask(form, Origin="https://evil.example")[0] == 404


def test_unknown_change_is_refused(site):
    ask, folder = site
    ask({"action": "choice", "name": "fund_income", "value": "x"})
    assert "Not done" in ask()[1] and not (folder / "review.json").exists()


def test_the_full_credit_for_foreign_tax_is_said_next_to_the_tax_and_can_be_switched(tmp_path):
    (tmp_path / "profile.toml").write_text('year = 2026\nemployment = {}\n[[manual_income]]\nplatform = "Broker"\ncode = 603\namount = "1000"\ncurrency = "EUR"\nsource = "s"\ntax = "200"\ncountry = "IE"\n')
    show = lambda: screen.page(case, case.draft(), tmp_path / "out")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    before = show()
    assert "<h1>0 EUR</h1>" in before and "<a href='#interest_credit'>" in before and "id=interest_credit>" in before
    card = before[before.index("id=interest_credit>"):before.index("<h2>Details")]
    assert "not the advisable way" in card and "topic=14879.0" in card and "you pay 50.00 EUR more" in card and "+50.00 EUR tax" in card and "Used now" in card
    screen.apply(case, tmp_path / "out", {"action": ["choice"], "name": ["interest_credit"], "value": ["treaty"]})
    after = show()
    # 100 of tax less 50, and 5% of that off for filing early: 47.50, and the form takes whole euros
    assert "<h1>47 EUR</h1>" in after and "not the advisable" not in after and "<b>Default. Not the advisable one. -50.00 EUR tax</b>" in after and "<b>Used now</b><small style='font-weight:400'>Supported by FinOro</small>" in after


def test_the_start_for_interest_that_was_only_added_is_said_next_to_the_tax(tmp_path):
    (tmp_path / "profile.toml").write_text('year = 2026\nemployment = {}\n[[manual_income]]\nplatform = "Loans"\ncode = "accrued"\namount = "1000"\ncurrency = "EUR"\nsource = "s"\n')
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    before = screen.page(case, case.draft(), tmp_path / "out")
    assert "<h1>0 EUR</h1>" in before and "<a href='#accrued_interest'>" in before and "the choice in use is not confirmed by NAP." in before and "not the advisable one" not in before
    screen.apply(case, tmp_path / "out", {"action": ["choice"], "name": ["accrued_interest"], "value": ["include"]})
    assert "<h1>95 EUR</h1>" in screen.page(case, case.draft(), tmp_path / "out")        # 100 of tax, and 5% off for filing early
