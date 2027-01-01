"""The list of shares in last year's filed return. Its lines have no names, so the app suggests which share each one is. Every figure and company is invented."""
import json
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

import pdfs
import samples
from bgtax import cli, report, screen, words
from bgtax import filed as reader
from bgtax.model import Filed, Records, Split
from bgtax.readers.pdf import UnreadableStatement
from test_amundi import paid, yearly
from test_page import session, state  # noqa: F401

RETURN = samples.text("return/01-two-pages")
COUNTRY = {"US": "САЩ", "IE": "Ирландия", "PL": "Полша", "FR": "Франция"}


def filed(*rows, year=2025):
    """A filed return with these lines: (country, number, day, price in the currency, price in leva), and "Дялове" in front for units of a fund."""
    count, out = {"Акции": 0, "Дялове": 0}, []
    for row in rows:
        kind, *row = row if row[0] in count else ("Акции", *row)
        count[kind] += 1
        out.append(f"{kind} {count[kind]} {' '.join(map(str, row))}")
    head, tail = RETURN.split("Акции 1 ")[0], "Част ІI - " + RETURN.split("Част ІI - ")[1]
    return head.replace("2 0 2 5", " ".join(str(year))) + "\n".join(out) + "\n" + tail


def statement(owned, trades=()):
    """The CSV of Interactive Brokers for 2026. owned: {ISIN: shares at its end}. trades: (ISIN, day, shares, amount). The ticker is the last four letters of the ISIN."""
    symbol = {isin: isin[-5:-1] for isin in [*owned, *(t[0] for t in trades)]}
    sold, bought = (sum(abs(a) for _, _, q, a in trades if (q > 0) is up) for up in (False, True))
    return "\n".join([
        "Statement,Header,Field Name,Field Value", "Statement,Data,Title,Activity Statement", 'Statement,Data,Period,"January 1, 2026 - December 31, 2026"',
        "Account Information,Header,Field Name,Field Value", "Account Information,Data,Account,U0001",
        "Cash Report,Header,Currency Summary,Currency,Total,Securities,Futures,", "Cash Report,Data,Starting Cash,USD,5,5,0,", *[f"Cash Report,Data,Trades ({what}),USD,{x},{x},0," for what, x in (("Sales", sold), ("Purchase", -bought)) if x],
        "Open Positions,Header,DataDiscriminator,Asset Category,Currency,Symbol,Quantity,Mult,Cost Price,Cost Basis,Close Price,Value,Unrealized P/L,Code",
        *[f"Open Positions,Data,Summary,Stocks,USD,{symbol[i]},{q},1,1,1,1,1,0," for i, q in owned.items() if q],
        "Trades,Header,DataDiscriminator,Asset Category,Currency,Symbol,Date/Time,Quantity,T. Price,C. Price,Proceeds,Comm/Fee,Basis,Realized P/L,MTM P/L,Code",
        *[f'Trades,Data,Order,Stocks,USD,{symbol[i]},"{day}, 10:00:00",{q},1,1,{amount if q < 0 else -amount},0,0,0,0,{"C" if q < 0 else "O"}' for i, day, q, amount in trades],
        "Financial Instrument Information,Header,Asset Category,Symbol,Description,Conid,Security ID,Listing Exch,Multiplier,Type,Code",
        *[f"Financial Instrument Information,Data,Stocks,{s},{s} COMPANY,1,{i},NYSE,1,COMMON," for i, s in symbol.items()], ""])


AAA, BBB, CCC, PPP = "US0000AAAA01", "US0000BBBB02", "US0000CCCC03", "PL0000PPPP04"


def case(folder, returned, owned, trades=(), more="", year=2025):
    folder.mkdir(exist_ok=True)
    (folder / "s.csv").write_text(statement(owned, trades), "utf-8")
    pdfs.pdf(folder / "return.pdf", pdfs.lines(returned, step=8))
    (folder / "profile.toml").write_text(f'year = 2026\n{more}\n[employment]\ntaxable = "0"\ntax_withheld = "0"\n[[documents]]\ntype = "ibkr-csv"\nfile = "s.csv"\n'
                                         f'[[earlier_documents]]\nyear = {year}\ntype = "return"\nfile = "return.pdf"\n', "utf-8")
    return cli.load(folder, folder / "profile.toml")


def asked(result, topic="filed return"):
    return [q.text for q in result.questions if q.topic == topic]


def confirm(c, **picked):
    """What the button on the screen sends: the picked share of each line, as it's drawn, with these changes by the number of the line."""
    form = {"action": ["filed"]}
    for n, x in enumerate(c.filed.lines, 1):
        m = c.filed.matches[x]
        form[x.id] = [picked.get(f"line{n}", m.fits[0] if m.sure else "")]
    screen.apply(c, None, form)
    return c.draft()


def used(result):
    return [(h["symbol"], h["quantity"], h["cost"], h["currency"], h["cost_base"]) for h in result.holdings]


ONE = filed(("САЩ", 10, "14.03.2024", "500.00", "895.10"), ("Полша", 5, "31.12.2025", "100.00", "45.00"))


def test_a_line_counts_only_after_you_confirm_it(tmp_path):
    """10 AAA for 895.10 leva are 895.10 / 1.95583 = 457.66 euro. All are sold in 2026. The 5 of the Polish share stay, for 45.00 leva or 23.01 euro."""
    c = case(tmp_path, ONE, {PPP: 5}, [(AAA, "2026-05-05", -10, 900)])
    r = c.draft()
    assert r.sales[0].cost == 0 and not r.holdings and len(asked(r)) == 1
    assert "Акции 1 (10, САЩ) fits AAA0. Акции 2 (5, Полша) fits PPP0." in asked(r)[0] and len(asked(r, "missing purchase")) == len(asked(r, "holding")) == 1
    r = confirm(c)
    assert round(r.sales[0].cost, 2) == D("457.66") and r.sales[0].sources == ["return.pdf, Акции 1", "s.csv"]
    assert used(r) == [("PPP0", 5, D("45.00"), "BGN", D("23.01"))] and not asked(r, "missing purchase") + asked(r, "holding")
    assert len(asked(r)) == 1 and "the price in leva of Акции 1, Акции 2 in return.pdf as what sales may still deduct" in asked(r)[0]         # they can be too high after a sale
    again = cli.load(tmp_path, tmp_path / "profile.toml").draft()                 # the answers are kept
    assert again.sales[0].cost == r.sales[0].cost
    r = confirm(c, line1="none", line2="")
    assert r.sales[0].cost == 0 and not r.holdings and "Акции 1 " not in asked(r)[0] and "Акции 2 (5, Полша) fits PPP0." in asked(r)[0]


def test_the_profile_can_say_it_too(tmp_path):
    c = case(tmp_path, ONE, {PPP: 5}, [(AAA, "2026-05-05", -10, 900)], 'filed_lines = {"Акции 1" = "AAA0", "Акции 2" = "none"}')
    r = c.draft()
    assert round(r.sales[0].cost, 2) == D("457.66") and not r.holdings and len(asked(r, "holding")) == 1
    assert confirm(c, line1="none", line2=PPP).sales[0].cost == 0               # the review screen has the last word
    for says, why in (('"Акции 9" = "AAA0"', "has no line Акции 9"), ('"Акции 1" = "ZZZ"', "ZZZ, for Акции 1, is not a share in the statements on file")):
        with pytest.raises(ValueError, match=why):
            case(tmp_path / "b", ONE, {PPP: 5}, [(AAA, "2026-05-05", -10, 900)], f"filed_lines = {{{says}}}")


def test_the_number_is_the_one_when_the_year_began(tmp_path):
    """9 AAA at the end, 4 bought and 5 sold in 2026: 10 when it began. A line of 9, the number at the end, isn't suggested."""
    trades = [(AAA, "2026-03-03", 4, 400), (AAA, "2026-05-05", -5, 600)]
    r = case(tmp_path, filed(("САЩ", 9, "14.03.2024", "1.00", "9.00"), ("САЩ", 10, "31.12.2025", "1.00", "977.92")), {AAA: 9}, trades).draft()
    assert "Акции 1 (9, САЩ) fits no share on file. Акции 2 (10, САЩ) fits AAA0." in asked(r)[0]
    c = case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "977.92")), {AAA: 9}, trades)
    bought = c.rates.convert(D(400), "USD", date(2026, 3, 3), "EUR")                 # 977.92 leva are 500.00 euro. With the 4 more, the average is what 14 cost
    assert abs(confirm(c).sales[0].cost - (D("977.92") / D("1.95583") + bought) / 14 * 5) < D("0.0001")


def test_a_split_after_the_year_began(tmp_path):
    """The line has the number before a split of this year."""
    c = case(tmp_path, ONE, {AAA: 38}, [(AAA, "2026-06-01", 2, 90), (AAA, "2026-06-02", -10, 90)])
    c.records.splits.append(Split(date(2026, 6, 1), (AAA, "AAA0"), (AAA, "AAA0"), D(4), D(1), D(12), D(48), "s"))        # 10 and the 2 of that day become 48
    assert reader.owned(c.records, 2026) == {AAA: 10}


def test_several_lines_for_one_share_and_one_line_for_several(tmp_path):
    returned = filed(("САЩ", 150, "31.12.2025", "500.00", "900.00"), ("САЩ", 10, "31.12.2025", "50.00", "90.00"), ("САЩ", 12, "31.12.2025", "50.00", "99.00"))
    c = case(tmp_path, returned, {AAA: 100, CCC: 22}, [(BBB, "2026-05-05", -50, 900)])
    says = asked(c.draft())[0]
    assert "Акции 1 (150, САЩ) has the number of AAA0 and BBB0 together, but only one price. Add the statements from when you bought them, or type in what you paid for each." in says
    assert "Акции 2 (10, САЩ) fits CCC0 together with Акции 3. Акции 3 (12, САЩ) fits CCC0 together with Акции 2." in says
    r = confirm(c)
    assert used(r) == [("CCC0", 22, D("189.00"), "BGN", D("96.63"))] and r.sales[0].cost == 0 and "Акции 1 (150, САЩ)" in asked(r)[0]
    (tmp_path / "p.csv").write_text(f"symbol,acquired,quantity,cost,currency\n{AAA},2024-03-14,100,300,EUR\n{BBB},2024-03-14,50,200,EUR\n", "utf-8")
    text = (tmp_path / "profile.toml").read_text("utf-8")
    (tmp_path / "profile.toml").write_text('opening_purchases = "p.csv"\n' + text, "utf-8")
    r = cli.load(tmp_path, tmp_path / "profile.toml").draft()                      # with the price of each, nothing is missing, so the line isn't needed
    assert r.sales[0].cost == 200 and {h["symbol"]: h["cost"] for h in r.holdings} == {"AAA0": 300, "CCC0": 189} and len(asked(r)) == 1 and "Акции 1" not in asked(r)[0]


def test_what_can_be_two_things_is_not_suggested(tmp_path):
    c = case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "90.00"), ("САЩ", 10, "30.12.2025", "1.00", "80.00")), {AAA: 10, BBB: 10})
    assert "Акции 1 (10, САЩ) can be AAA0 or BBB0. Акции 2 (10, САЩ) can be AAA0 or BBB0." in asked(c.draft())[0]
    r = confirm(c)
    assert not r.holdings and len(asked(r)) == 1                         # nothing was picked in the form
    assert {h["symbol"]: h["cost"] for h in confirm(c, line1=BBB, line2=AAA).holdings} == {"AAA0": 80, "BBB0": 90}


def fits(owned, *numbers, country="САЩ"):
    """What the app says about lines with these numbers, all from one country: the picked share of each, or all that it can be."""
    lines = [Filed(f"Акции {n}", country, D(q), date(2025, 12, 31), D(1), D(1), "r") for n, q in enumerate(numbers, 1)]
    found = reader.matches(lines, {k: D(q) for k, q in owned.items()}, {k: country for k in owned if k != "no country"})
    return [m.fits[0] if m.sure else [*m.fits, *("+".join(w[1]) for w in m.ways if len(w[1]) > 1), *("+".join(x) for x in [m.together] if x)] for m in (found[x] for x in lines)]


@pytest.mark.parametrize("owned, numbers, found", [
    ({"A": 20, "B": 35}, (20, 10, 5, 10, 10), [["A", "B"], ["A", "B"], ["B"], ["A", "B"], ["A", "B"]]),            # 20 and 10+5+10+10, or 10+10 and 20+10+5
    ({"A": 21}, (21, 4, 17), [["A"]] * 3),                                          # 21, or 4+17
    ({"A": 30, "B": 10, "C": 20}, (30,), [["A", "B+C"]]),
    ({"A": 10, "B": 5, "C": 15}, (10, 5, 15), ["A", "B", "C"]),                     # one line for each share explains all, so 10+5 isn't C
    ({"A": 10, "B": 5, "C": 15}, (10, 5, 15, 99), ["A", "B", "C", []]),             # a share that this year's statements don't have
    ({"A": 10, "B": 25}, (10, 12, 13), ["A", "B", "B"]),
    ({"A": 10, "B": 15, "C": 4}, (25, 4), [["A+B"], "C"]),
    ({"A": 20, "B": 10, "C": 5}, (5, 10, 1, 4, 15), [["C", "A"], ["B", "A"], ["C", "A"], ["C", "A"], ["A", "B+C"]]),          # 5+15, 10 and 1+4, or 5+10+1+4 and 15 for the other two
    ({"A": 10, "B": 5}, (10, 10, 5), [["A"], ["A"], "B"]),
    ({"A": 10, "no country": 5}, (10, 5), ["A", ["no country"]]),
    ({f"S{n}": n for n in range(1, 21)}, range(1, 21), [f"S{n}" for n in range(1, 21)]),         # too many for all sums, but each share has its line
    ({f"S{n}": n for n in range(1, 21)}, range(1, 20), [[f"S{n}"] for n in range(1, 20)]),       # one share has none, so a line can be a part of it
])
def test_a_line_is_picked_only_if_nothing_else_fits(owned, numbers, found):
    assert fits(owned, *numbers) == found


def test_what_the_app_says_when_more_fits(tmp_path):
    c = case(tmp_path, filed(*[("САЩ", q, "31.12.2025", "1.00", "90.00") for q in (21, 4, 17, 30)]), {AAA: 21, BBB: 30, CCC: 10, "US0000DDDD05": 20})
    assert ("Акции 1 (21, САЩ) can be AAA0, but so can Акции 2, Акции 3. Акции 2 (4, САЩ) can be AAA0 together with Акции 3, but so can Акции 1. Акции 3 (17, САЩ) can be AAA0 together with Акции 2, but so can Акции 1. "
            "Акции 4 (30, САЩ) can be BBB0 or CCC0 and DDD0 together.") in asked(c.draft())[0]
    assert not confirm(c).holdings
    many = case(tmp_path / "many", filed(*[("САЩ", q, "31.12.2025", "1.00", "90.00") for q in range(1, 16)]), {AAA: 15, BBB: 99}).draft()
    assert "Акции 14 (14, САЩ) fits no share on file, but there are too many lines to see if some belong together. Акции 15 (15, САЩ) can be AAA0, but there are too many lines to see if some belong together." in asked(many)[0]


def test_the_country_of_the_line(tmp_path):
    """The share of the country comes first. Some people write the country of what a fund holds, so a share from another country is shown as well, but not picked."""
    c = case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "90.00")), {PPP: 10, AAA: 10})
    assert "Акции 1 (10, САЩ) fits AAA0." in asked(c.draft())[0]
    c = case(tmp_path, filed(("Дялове", "САЩ", 10, "31.12.2025", "1.00", "90.00")), {"IE0000FFFF05": 10, AAA: 7})
    assert "Дялове 1 (10, САЩ) has the number of FFF0, but by the ISIN the country is Ирландия." in asked(c.draft())[0]
    assert not confirm(c).holdings and used(confirm(c, line1="IE0000FFFF05"))[0][:3] == ("FFF0", 10, 90)


@pytest.mark.parametrize("written, says", [
    ("Чехия", "Акции 1 (4, Чехия) fits AAA0 together with Акции 2. Акции 2 (6, Чехия) fits AAA0 together with Акции 1."),
    ("Чешка република", "Акции 1 (4, Чешка република) can be AAA0 together with Акции 2, but no statement says its country.")])        # the form can write it in another way
def test_a_country_that_the_form_can_write_in_another_way_still_gets_a_suggestion(tmp_path, written, says):
    c = case(tmp_path, filed((written, 4, "31.12.2025", "1.00", "90.00"), (written, 6, "31.12.2025", "1.00", "90.00")), {"CZ0000AAAA01": 10})
    assert says in asked(c.draft())[0]


def test_a_receipt_fits_a_line_of_any_country_but_is_not_picked_by_itself(tmp_path):
    """Its ISIN is American, and the person can have written the country of the company or the one of the ISIN."""
    for country in ("САЩ", "Япония"):
        c = case(tmp_path, filed((country, 10, "31.12.2025", "1.00", "90.00")), {AAA: 10})
        (tmp_path / "s.csv").write_text((tmp_path / "s.csv").read_text("utf-8").replace("COMMON", "ADR"), "utf-8")
        c = cli.load(tmp_path, tmp_path / "profile.toml")
        assert f"Акции 1 (10, {country}) can be AAA0, but no statement says its country." in asked(c.draft())[0]


def test_a_line_that_would_count_shares_twice_is_not_used(tmp_path):
    c = case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "90.00"), ("САЩ", 4, "31.12.2025", "1.00", "30.00")), {AAA: 10})
    r = confirm(c, line1=AAA, line2=AAA)
    assert not r.holdings and "Акции 1, Акции 2 in return.pdf: you said that this is AAA0 (US0000AAAA01). That makes 14. But by the statements you had 10 when 2026 began. So the draft doesn't use them." in asked(r)[0]
    typed = 'opening_purchases = "p.csv"'
    (tmp_path / "p.csv").write_text(f"symbol,acquired,quantity,cost,currency\n{AAA},2024-03-14,6,60,EUR\n", "utf-8")
    c = case(tmp_path, filed(("САЩ", 9, "31.12.2025", "1.00", "90.00")), {AAA: 10}, more=typed)
    r = confirm(c, line1=AAA)
    assert used(r) == [("AAA0", 6, 60, "EUR", 60)] and "That makes 9. But by the statements you had 10 when 2026 began. What is on file from before isn't complete, so all of its lines are needed." in asked(r)[0]
    r = confirm(case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "90.00")), {AAA: 10}, more=typed))              # the line is all that there was, with the 6 in it
    assert used(r) == [("AAA0", 10, 90, "BGN", D("46.02"))] and "For AAA0 the draft counts only the lines, because what is on file from before 2026 doesn't show all purchases" in asked(r)[0]
    lines = ("САЩ", 6, "14.03.2024", "1.00", "90.00"), ("САЩ", 4, "20.12.2025", "1.00", "78.23")                  # the first one is the typed purchase
    r = confirm(case(tmp_path, filed(*lines), {AAA: 10}, more=typed), line2="")
    assert used(r) == [("AAA0", 6, 60, "EUR", 60)] and "That makes 6. But by the statements you had 10" in asked(r)[0] and "Акции 2 (4, САЩ) fits AAA0 together with Акции 1" in asked(r)[1]
    assert sorted(used(confirm(case(tmp_path, filed(*lines), {AAA: 10}, more=typed)))) == [("AAA0", 4, D("78.23"), "BGN", D("40.00")), ("AAA0", 6, 90, "BGN", D("46.02"))]
    r = confirm(case(tmp_path / "part", filed(*lines), {AAA: 10}), line2="")                          # with nothing else on file, a part is better than nothing
    assert used(r) == [("AAA0", 6, 90, "BGN", D("46.02"))] and len(asked(r, "holding")) == 1 and "Акции 2 (4, САЩ)" in asked(r)[0]


def split(day, before):
    """The rows of a 2-for-1 split of AAA in a statement."""
    return "Corporate Actions,Header,Asset Category,Currency,Report Date,Date/Time,Description,Quantity,Proceeds,Value,Realized P/L,Code\n" + "".join(
        f'Corporate Actions,Data,Stocks,USD,{day},"{day}, 20:25:00","AAA0({AAA}) Split 2 for 1 ({s}, AAA0 COMPANY, {AAA})",{q},0,0,0,\n' for s, q in (("AAA0.OLD", -before), ("AAA0", 2 * before)))


def next_to(folder, older, more="", year=2025):
    """The same case with an older statement next to the return, and all lines confirmed as AAA. older: (shares at the end of that year, its trades)."""
    (folder / "old.csv").write_text(statement({AAA: older[0]}, older[1]).replace("2026", str(year)) + more, "utf-8")
    profile = folder / "profile.toml"
    profile.write_text(profile.read_text("utf-8") + f'[[earlier_documents]]\nyear = {year}\ntype = "ibkr-csv"\nfile = "old.csv"\n', "utf-8")
    c = cli.load(folder, profile)
    return confirm(c, **{f"line{n}": AAA for n in range(1, len(c.filed.lines) + 1)})


FIFO = '[choices]\nlots = "fifo"'
LEFT = lambda r: [(h["acquired"], h["quantity"], h["cost"], h["currency"]) for h in r.holdings]


@pytest.mark.parametrize("day", ["14.03.2023", "31.12.2025"])
@pytest.mark.parametrize("trades, more", [([(AAA, "2025-06-03", -5, 700)], ""), ([], split("2025-06-03", 5)), ([], split("2025-12-31", 5)), ([(AAA, "2025-03-03", 4, 400), (AAA, "2025-06-03", -4, 500)], "")])
def test_the_day_of_a_line_changes_nothing(tmp_path, day, trades, more):
    """The line says what was left on 31 December, so a sale or a split before that, in an older statement, doesn't change it. 900 leva are 460.16 euro."""
    case(tmp_path, filed(("САЩ", 10, day, "1.00", "900.00")), {}, [(AAA, "2026-05-05", -10, 900)])
    r = next_to(tmp_path, (10, trades), more)
    assert round(r.sales[0].cost, 2) == D("460.16") and not r.holdings and not asked(r, "missing purchase") and not asked(r, "split")
    assert "For AAA0 the draft counts only the lines, because what is on file from before 2026 doesn't show all purchases and sales." in asked(r)[0]
    assert ("A sale of AAA0 from before 2026 is on file, so check that price." in asked(r)[0]) == bool(trades)


def test_a_line_for_a_share_that_had_another_isin(tmp_path):
    """2 BBB became 4 AAA in 2025, and the documents don't show the other 6. So the line counts for all 10, and nothing of BBB stays. 900 leva / 10 x 6 are 276.10 euro."""
    case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "900.00")), {AAA: 4}, [(AAA, "2026-05-05", -6, 900)])
    was = split("2025-06-03", 2).replace(f"AAA0({AAA})", f"BBB0({BBB})").replace(f"(AAA0.OLD, AAA0 COMPANY, {AAA})", f"(BBB0.OLD, BBB0 COMPANY, {BBB})")
    r = next_to(tmp_path, (10, [(BBB, "2025-03-03", 2, 400)]), was)
    assert round(r.sales[0].cost, 2) == D("276.10") and [(h["symbol"], h["quantity"]) for h in r.holdings] == [("AAA0", 4)] and not asked(r, "holding") and not asked(r, "corporate action")
    r = confirm(cli.load(tmp_path, tmp_path / "profile.toml"), line1=BBB)                             # it had that name before, but nobody owned BBB when 2026 began
    assert [(h["quantity"], h["cost"]) for h in r.holdings if h["cost"]] == [] and "There is something older about it on file too" in asked(r)[0]


@pytest.mark.parametrize("renamed, offered", [("2025-06-03", ["AAA0 (US0000AAAA01) fits"]), ("2026-06-03", ["BBB0.OLD (US0000BBBB02) fits", "AAA0 (US0000AAAA01)"])])
def test_a_name_from_before_the_year_is_not_offered(tmp_path, renamed, offered):
    """BBB became AAA. If that was in 2025, nobody owned BBB when 2026 began, so the line can't be BBB. If it was in 2026, the line is BBB."""
    early, half = renamed < "2026", 2 if renamed < "2026" else 10
    was = split(renamed, half).replace(f"AAA0({AAA})", f"BBB0({BBB})").replace(f"(AAA0.OLD, AAA0 COMPANY, {AAA})", f"(BBB0.OLD, BBB0 COMPANY, {BBB})")
    case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "900.00")), {AAA: 10 if early else 20})
    if early:
        next_to(tmp_path, (4, [(BBB, "2025-03-03", 2, 400)]), was)
    else:
        (tmp_path / "s.csv").write_text((tmp_path / "s.csv").read_text("utf-8") + was, "utf-8")
    c = cli.load(tmp_path, tmp_path / "profile.toml")
    options = re.findall("<option[^>]*>([^<]*)", screen._filed(c.filed))
    assert options == ["Choose", *offered, "Don&#x27;t use this line"]
    case(tmp_path / "same", filed(("САЩ", 3, "31.12.2025", "1.00", "900.00")), {AAA: 10})
    next_to(tmp_path / "same", (4, [(AAA, "2025-03-03", 2, 400)]), split("2025-06-03", 2))
    (tmp_path / "same" / "review.json").unlink()
    assert "AAA0 (US0000AAAA01)" in screen._filed(cli.load(tmp_path / "same", tmp_path / "same" / "profile.toml").filed)          # a split without another name
    if early:                                   # what you said before stays in the list
        confirm(c, line1=BBB)
        assert "BBB0.OLD (US0000BBBB02)" in screen._filed(c.filed)


def test_the_order_of_the_purchases_stays(tmp_path):
    """The older statement shows a sale and a later purchase. With the oldest first, the 10 of 2023 go first: 900 leva are 460.16 euro. The 4 of September are left."""
    lines = filed(("САЩ", 10, "14.03.2023", "1.00", "900.00"), ("САЩ", 4, "01.09.2025", "1.00", "740.00"))
    older = 14, [(AAA, "2025-06-03", -5, 700), (AAA, "2025-09-01", 4, 400)]
    case(tmp_path / "a", lines, {AAA: 5}, [(AAA, "2026-05-05", -9, 900)], FIFO)
    r = next_to(tmp_path / "a", older)
    assert round(r.sales[0].cost, 2) == D("414.15") and LEFT(r) == [(date(2023, 3, 14), 1, 90, "BGN"), (date(2025, 9, 1), 4, 740, "BGN")]            # 9 of the 10, 810 leva
    assert not asked(r, "broker")                               # by this year's statement, all of them were at Interactive Brokers
    case(tmp_path / "b", lines, {AAA: 10}, [(AAA, "2026-05-05", -18, 900)], FIFO)
    (tmp_path / "b" / "s.csv").write_text((tmp_path / "b" / "s.csv").read_text("utf-8") + split("2026-02-11", 14), "utf-8")
    r = next_to(tmp_path / "b", older)
    assert round(r.sales[0].cost, 2) == D("414.15") and LEFT(r) == [(date(2023, 3, 14), 2, 90, "BGN"), (date(2025, 9, 1), 8, 740, "BGN")]             # a split in between changes only the numbers


def test_an_older_sale_that_the_documents_take_from_the_wrong_purchase(tmp_path):
    """10 of 2023 aren't on file, 5 of July 2025 are, and 4 were sold in September. The return says what was left: 6 and 5. By the documents alone, 1 of the 5 was left."""
    lines, older = [("САЩ", 6, "14.09.2023", "1.00", "4592.12"), ("САЩ", 5, "18.07.2025", "1.00", "5578.72")], (11, [(AAA, "2025-07-18", 5, 3323), (AAA, "2025-09-02", -4, 900)])
    case(tmp_path / "a", filed(*lines), {AAA: 5}, [(AAA, "2026-05-05", -6, 900)])
    r = next_to(tmp_path / "a", older)
    assert round(r.sales[0].cost, 2) == D("2836.51") and not asked(r, "holding")                 # (4592.12 + 5578.72) leva / 11 x 6
    case(tmp_path / "b", filed(*lines[:1]), {AAA: 5}, [(AAA, "2026-05-05", -6, 900)])
    r = next_to(tmp_path / "b", older)                          # a line is missing, so nobody knows what the sale was taken from
    assert ("That makes 6. But by the statements you had 11 when 2026 began. What is on file from before isn't complete, so all of its lines are needed. "
            "So the draft doesn't use it.") in asked(r)[0] and round(r.sales[0].cost, 2) < D("600")
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "p.csv").write_text(f"symbol,acquired,quantity,cost,currency\n{AAA},2023-09-14,10,2000,EUR\n", "utf-8")
    case(tmp_path / "c", filed(*lines), {AAA: 5}, [(AAA, "2026-05-05", -6, 900)], 'opening_purchases = "p.csv"')
    r = next_to(tmp_path / "c", older)                          # with all purchases on file, the return isn't needed
    assert not asked(r) and not any("return.pdf" in x for x in r.sales[0].sources)


@pytest.mark.parametrize("bought", [10, 5])
def test_a_year_without_a_statement(tmp_path, bought):
    """The statement of 2024 shows a purchase, and none is there for 2025. All were sold in it and 5 bought again, so the return says 5, also if the number is the same by chance. 2600 leva / 5 x 3 are 797.62 euro."""
    case(tmp_path, filed(("САЩ", 5, "08.10.2025", "1.00", "2600.00")), {AAA: 2}, [(AAA, "2026-03-20", -3, 900)])
    r = next_to(tmp_path, (bought, [(AAA, "2024-06-25", bought, 4000)]), year=2024)
    assert round(r.sales[0].cost, 2) == D("797.62") and LEFT(r) == [(date(2025, 10, 8), 2, 1040, "BGN")]
    assert "For AAA0 the draft counts only the lines" in asked(r)[0]


def test_a_wrong_answer_about_a_share_that_the_documents_show_in_full(tmp_path):
    """10 BBB were owned and nothing is on file about them, so the line has to be BBB. A wrong answer can't end that without a word."""
    owned, sale = {AAA: 10, BBB: 7}, [(BBB, "2026-03-20", -3, 900)]
    c = case(tmp_path / "a", filed(("САЩ", 10, "30.12.2025", "1.00", "900.00")), {AAA: 10, BBB: 7}, [(AAA, "2026-01-05", 10, 300), *sale])
    assert "you said that this is AAA0 (US0000AAAA01). That makes 10. But by the statements you had 0 when 2026 began. So the draft doesn't use it." in asked(confirm(c, line1=AAA))[0]
    case(tmp_path / "b", filed(("САЩ", 10, "30.12.2025", "1.00", "900.00")), owned, sale)
    r = next_to(tmp_path / "b", (10, [(AAA, "2025-12-30", 10, 300)]))
    assert "shows all of them, so the draft doesn't need the line. But it can also be BBB0 (US0000BBBB02), and purchases of that are missing." in asked(r)[0] and len(asked(r)) == 1
    case(tmp_path / "c", filed(*[("САЩ", 10, "30.12.2025", "1.00", "900.00")] * 2), owned, sale)
    assert "That makes 20. But by the statements you had 10 when 2026 began. So the draft doesn't use them." in asked(next_to(tmp_path / "c", (10, [(AAA, "2025-12-30", 10, 300)])))[0]
    case(tmp_path / "e", filed(("САЩ", 5, "30.12.2025", "1.00", "900.00")), {AAA: 10, BBB: 2}, sale)            # 5 fit only BBB
    assert "But it can also be BBB0 (US0000BBBB02), and purchases of that are missing." in asked(next_to(tmp_path / "e", (10, [(AAA, "2025-12-30", 10, 300)])))[0]
    case(tmp_path / "d", filed(("САЩ", 10, "30.12.2025", "1.00", "900.00")), {AAA: 10})
    assert not asked(next_to(tmp_path / "d", (10, [(AAA, "2025-12-30", 10, 300)])))                      # nothing is missing


@pytest.mark.parametrize("aaa", [10, 12])
def test_a_line_that_can_also_be_two_shares_together(tmp_path, aaa):
    """7 BBB and 3 CCC were owned, and nothing is on file about them. Only both together have the 10 of the line. With 12 AAA, nothing else has that number."""
    case(tmp_path, filed(("САЩ", 10, "30.12.2025", "1.00", "900.00")), {AAA: aaa, BBB: 4}, [(BBB, "2026-03-20", -3, 900), (CCC, "2026-03-20", -3, 900)])
    r = next_to(tmp_path, (aaa, [(AAA, "2025-12-30", aaa, 300)]))
    assert asked(r)[0].endswith("But it can also be BBB0 (US0000BBBB02) and CCC0 (US0000CCCC03) together, and purchases of that are missing. Check the answer.") and len(asked(r)) == 1
    assert words.bulgarian(asked(r)[0]).endswith("Но може да е и BBB0 (US0000BBBB02) и CCC0 (US0000CCCC03) заедно, а за това липсват покупки. Проверете отговора.")


def test_a_line_that_can_also_be_a_share_on_file_and_a_missing_one(tmp_path):
    """10 AAA and 6 BBB are on file, and 4 CCC aren't."""
    case(tmp_path, filed(("САЩ", 10, "30.12.2025", "1.00", "900.00")), {AAA: 10, BBB: 3}, [(BBB, "2026-03-20", -3, 900), (CCC, "2026-03-20", -4, 900)])
    r = next_to(tmp_path, (10, [(AAA, "2025-12-30", 10, 300), (BBB, "2025-12-30", 6, 300)]))
    assert "But it can also be BBB0 (US0000BBBB02) and CCC0 (US0000CCCC03) together, and purchases of that are missing." in asked(r)[0]


def test_two_lines_with_the_day_and_the_number_of_a_purchase_on_file(tmp_path):
    """The statement of 2025 shows one of them. The other one has older purchases, under the day of the last. 1600 leva / 10 x 3 are 245.42 euro."""
    case(tmp_path, filed(("САЩ", 5, "30.12.2025", "1.00", "1000.00"), ("САЩ", 5, "30.12.2025", "1.00", "600.00")), {AAA: 7}, [(AAA, "2026-03-20", -3, 900)])
    assert round(next_to(tmp_path, (10, [(AAA, "2025-12-30", 5, 300)])).sales[0].cost, 2) == D("245.42")


def test_statements_that_do_not_say_how_many_there_were(tmp_path):
    """Without a list of what you own, nobody knows how many there were, or that all of them were at one broker."""
    c = case(tmp_path, ONE, {}, [(AAA, "2026-05-05", -10, 900)])
    c.records.lists_owned.clear()
    said = lambda parts: reader.Return(c.records, parts, c.filed.lines, {"Акции 1": AAA}, {}, c.engine, 2026)
    assert [(x.quantity, x.broker) for x in said([]).rows] == [(10, "")] and c.filed.had[AAA] == 10
    older = said([Records(earlier=[replace(c.records.trades[0], traded=date(2025, 6, 3))])])
    assert not older.rows and "There is something older about it on file too, and this year's statements don't say how many you had when 2026 began" in older.questions[0].text


def test_one_line_for_a_purchase_on_file_and_an_older_one(tmp_path):
    """The statement of 2025 shows 5 of the 25, and the line has all of them, with the day of the last purchase."""
    case(tmp_path, filed(("САЩ", 25, "30.12.2025", "1.00", "2500.00")), {AAA: 15}, [(AAA, "2026-03-20", -10, 900)])
    r = next_to(tmp_path, (25, [(AAA, "2025-12-30", 5, 300)]))
    assert round(r.sales[0].cost, 2) == D("511.29") and LEFT(r) == [(date(2025, 12, 30), 15, 1500, "BGN")]                # 1000 leva


def test_the_price_in_the_currency_counts_if_the_day_confirms_it(tmp_path):
    """The form doesn't name the currency. If the rate of the day turns the one of the statement into the price in leva, it's certain. With another day it isn't."""
    c = case(tmp_path, ONE, {AAA: 10})
    leva = round(c.rates.convert(D(500), "USD", date(2024, 3, 14), "BGN"), 2)
    for day, cost, currency in (("14.03.2024", D(500), "USD"), ("31.12.2024", leva, "BGN")):
        r = confirm(case(tmp_path / day, filed(("САЩ", 10, day, "500.00", leva)), {AAA: 10}))
        assert [(h["cost"], h["currency"]) for h in r.holdings] == [(cost, currency)] and abs(r.holdings[0]["cost_base"] - leva / D("1.95583")) < D("0.02")


def test_the_oldest_first_needs_the_price_of_each_purchase(tmp_path):
    c = case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "977.92")), {AAA: 4}, [(AAA, "2026-05-05", -6, 900)], '[choices]\nlots = "fifo"')
    assert "If a line adds several together, type those in instead." in asked(confirm(c))[0]
    c.review["choices"]["lots"] = "average"
    c.join()
    assert "type those in instead" not in asked(c.draft())[0]


def test_the_next_return_can_go_on_from_it(tmp_path):
    """What sales may still deduct goes into the list for the next year, whatever the currency of the purchase."""
    c = case(tmp_path, filed(("САЩ", 10, "31.12.2025", "1.00", "977.92")), {AAA: 4}, [(AAA, "2026-05-05", -6, 900)])
    confirm(c)
    folder, _ = c.write(tmp_path / "out")
    (row,) = cli.rows(folder / "Покупки за 2027.csv")
    assert (row["quantity"], D(row["cost"]), row["currency"], D(row["deductible"]), row["deductible_currency"]) == ("4", D("391.17"), "BGN", D("200.0010"), "EUR")


def test_units_of_an_employee_plan(tmp_path):
    """The yearly statement of 2026 lists 12 units of the plan, 10 were paid out in the year, so 22 were there when it began."""
    pdfs.pdf(tmp_path / "2026.pdf", pdfs.lines(yearly({"PLANA": "12"}, 2026)))
    c = case(tmp_path, filed(("Дялове", "Франция", 22, "31.12.2025", "1220.00", "2386.11")), {BBB: 3})
    text = (tmp_path / "profile.toml").read_text("utf-8") + '[[documents]]\ntype = "amundi"\nfile = "2026.pdf"\n' + paid()
    (tmp_path / "profile.toml").write_text(text, "utf-8")
    assert "Дялове 1 (22, Франция) fits no share on file." in asked(cli.load(tmp_path, tmp_path / "profile.toml").draft())[0]                  # the payout doesn't say from which plan it is
    (tmp_path / "profile.toml").write_text(text + 'plan = "PLANA"\n', "utf-8")
    c = cli.load(tmp_path, tmp_path / "profile.toml")
    assert "Дялове 1 (22, Франция) fits AMUNDI PLANA." in asked(c.draft())[0]
    r = confirm(c)
    assert round(r.sales[0].cost, 2) == D("554.54") and ("AMUNDI PLANA", 12) in [(h["symbol"], h["quantity"]) for h in r.holdings]              # 2386.11 leva / 22 x 10


def test_a_payout_of_an_earlier_year_is_not_taken_off_the_line(tmp_path):
    """12 units are left and 10 were paid out in 2026, so 22 were there. The line has the day of the first purchase, and 4 more were paid out in 2025, after that day. 2386.11 leva / 22 x 12 are 665.45 euro."""
    pdfs.pdf(tmp_path / "2026.pdf", pdfs.lines(yearly({"PLANA": "12"}, 2026)))
    case(tmp_path, filed(("Дялове", "Франция", 22, "15.06.2021", "1220.00", "2386.11")), {BBB: 3})
    (tmp_path / "p.csv").write_text("symbol,acquired,quantity,cost,currency\nAMUNDI PLANA,2021-06-15,10,500,EUR\n", "utf-8")
    text = 'opening_purchases = "p.csv"\n' + (tmp_path / "profile.toml").read_text("utf-8") + '[[documents]]\ntype = "amundi"\nfile = "2026.pdf"\n'
    (tmp_path / "profile.toml").write_text(text + paid() + 'plan = "PLANA"\n' + paid(day="2025-05-05", units="4", amount="200") + 'plan = "PLANA"\n', "utf-8")
    r = confirm(cli.load(tmp_path, tmp_path / "profile.toml"), line1="AMUNDI PLANA")
    assert [(h["quantity"], round(h["cost_base"], 2)) for h in r.holdings if h["symbol"] == "AMUNDI PLANA"] == [(12, D("665.45"))] and "A sale of AMUNDI PLANA from before 2026 is on file" in asked(r)[0]
    assert [q.text.split(". ")[0] for q in r.questions if "gain from" in q.text] == ["The gain from the units paid out on 2025-05-05 isn't in this draft"]           # it doesn't say that they leave the list
    (tmp_path / "p.csv").write_text("symbol,acquired,quantity,cost,currency\nAMUNDI PLANA,2021-06-15,26,1300,EUR\n", "utf-8")
    pdfs.pdf(tmp_path / "return.pdf", pdfs.lines(filed(("Дялове", "Франция", 25, "15.06.2021", "1220.00", "2386.11")), step=8))
    r = confirm(cli.load(tmp_path, tmp_path / "profile.toml"), line1="AMUNDI PLANA")                 # all 26 are on file, so the line has 3 too many
    assert "That makes 25. But by the statements you had 22 when 2026 began. So the draft doesn't use it." in asked(r)[0] and [h["cost"] for h in r.holdings if h["symbol"] == "AMUNDI PLANA"] == [600]


@pytest.mark.parametrize("before", ["6", "0"])
def test_a_plan_can_have_had_more_units(tmp_path, before):
    """12 units are left and 10 were paid out, so at least 22 were there. The line has 25, because 3 are gone without a trace. An older statement of the plan has fewer, but nobody typed in a sale."""
    for year, units in ((2024, before), (2026, "12")):
        pdfs.pdf(tmp_path / f"{year}.pdf", pdfs.lines(yearly({"PLANA": units}, year)))
    case(tmp_path, filed(("Дялове", "Франция", 25, "15.06.2021", "1.00", "2500.00")), {BBB: 3})
    (tmp_path / "p.csv").write_text("symbol,acquired,quantity,cost,currency\nAMUNDI PLANA,2021-06-15,10,500,EUR\n", "utf-8")
    text = (tmp_path / "profile.toml").read_text("utf-8") + '[[documents]]\ntype = "amundi"\nfile = "2026.pdf"\n' + paid() + 'plan = "PLANA"\n'
    (tmp_path / "profile.toml").write_text(text, "utf-8")
    r = confirm(cli.load(tmp_path, tmp_path / "profile.toml"), line1="AMUNDI PLANA")
    assert round(r.sales[0].cost, 2) == D("511.29") and "older documents" not in asked(r)[0] and asked(r, "units gone")                  # 1000 leva
    (tmp_path / "profile.toml").write_text('opening_purchases = "p.csv"\n' + text + '[[earlier_documents]]\nyear = 2024\ntype = "amundi"\nfile = "2024.pdf"\n', "utf-8")
    r = confirm(cli.load(tmp_path, tmp_path / "profile.toml"), line1="AMUNDI PLANA")
    assert round(r.sales[0].cost, 2) == D("511.29") and "from before 2026 is on file" not in asked(r)[0] and "For AMUNDI PLANA the draft counts only the lines" in asked(r)[0]


def test_the_yearly_statement_of_a_plan_says_what_was_there(tmp_path):
    """It lists 30 units for 31 December 2025. By the statement of 2026 and the payout there were only 22, but 8 can be gone without a trace."""
    for year, units in ((2025, "30"), (2026, "12")):
        pdfs.pdf(tmp_path / f"{year}.pdf", pdfs.lines(yearly({"PLANA": units}, year)))
    for number, says in ((22, "fits no share on file"), (35, "fits no share on file"), (30, "fits AMUNDI PLANA")):
        case(tmp_path, filed(("Дялове", "Франция", number, "15.06.2021", "1220.00", "2386.11")), {BBB: 3})
        text = (tmp_path / "profile.toml").read_text("utf-8") + '[[documents]]\ntype = "amundi"\nfile = "2026.pdf"\n' + paid() + 'plan = "PLANA"\n'
        (tmp_path / "profile.toml").write_text(text + '[[earlier_documents]]\nyear = 2025\ntype = "amundi"\nfile = "2025.pdf"\n', "utf-8")
        c = cli.load(tmp_path, tmp_path / "profile.toml")
        assert f"Дялове 1 ({number}, Франция) {says}." in asked(c.draft())[0]
        if number == 35:                                                         # more than the statement of the year before has
            assert "That makes 35. But by the statements you had 30 when 2026 began. So the draft doesn't use it." in asked(confirm(c, line1="AMUNDI PLANA"))[0]
    assert round(confirm(c).sales[0].cost, 2) == D("406.67")                     # 2386.11 leva / 30 x 10


@pytest.mark.parametrize("change, why", [
    (("2 0 2 5", "2 0 2 4"), "is the return for 2024, not for 2025"),
    (("Данъчна година", "Година"), "doesn't say which year"),
    (("Част І - ", "Част Х - "), "has no list of shares"),
    (("В лева", "В евро"), "doesn't give the prices in leva"),
    (("Акции 2 ", "Акции 3 "), "a line is missing"),
    (("673.40", ""), "can't read this line of the list of shares: Акции 2 Великобритания"),
    (("31.12.2025", "31.12.2026"), "the number or the day of purchase can't be right"),
    (("Акции 2 Великобритания 7.5", "Друго 2 Великобритания 7.5"), "can't read this line"),
])
def test_a_return_that_the_app_cannot_be_sure_about(change, why):
    with pytest.raises(UnreadableStatement, match=why):
        reader.read(RETURN.replace(*change), 2025, "r.pdf")


def test_only_the_return_of_last_year_and_only_one_list(tmp_path):
    with pytest.raises(ValueError, match="Only the one for 2025 says what you owned when 2026 began"):
        case(tmp_path / "a", filed(("САЩ", 1, "14.03.2023", "1.00", "1.00"), year=2024), {AAA: 1}, year=2024)
    c = case(tmp_path / "b", ONE, {AAA: 10})
    text = (tmp_path / "b/profile.toml").read_text("utf-8")
    (tmp_path / "out").mkdir()
    (tmp_path / "out/Покупки за 2026.csv").write_text("symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency\n", "utf-8")
    (tmp_path / "b/profile.toml").write_text('earlier = ["../out"]\n' + text, "utf-8")
    assert cli.load(tmp_path / "b", tmp_path / "b/profile.toml").filed.only_compare            # the app's own list counts, and the return is held against it
    (tmp_path / "b/profile.toml").write_text('earlier = ["../out"]\nfiled_lines = {"Акции 1" = "none"}\n' + text, "utf-8")
    with pytest.raises(ValueError, match="return.pdf and Покупки за 2026.csv each say what you owned when 2026 began. Keep only one"):
        cli.load(tmp_path / "b", tmp_path / "b/profile.toml")
    (tmp_path / "out/Покупки за 2026.csv").rename(tmp_path / "out/Покупки за 2025.csv")                # it says nothing about what was bought in 2025
    (tmp_path / "b/profile.toml").write_text('earlier = ["../out"]\n' + text, "utf-8")
    with pytest.raises(ValueError, match="return.pdf says what you owned when 2026 began, and Покупки за 2025.csv what you owned when 2025 began. Keep only the return, or only the list"):
        cli.load(tmp_path / "b", tmp_path / "b/profile.toml")
    (tmp_path / "b/profile.toml").write_text(text.replace("[[earlier_documents]]\nyear = 2025", "[[documents]]"), "utf-8")
    with pytest.raises(ValueError, match="Name last year's under earlier_documents"):
        cli.load(tmp_path / "b", tmp_path / "b/profile.toml")


def test_the_form_on_the_screen(tmp_path):
    c = case(tmp_path, ONE, {PPP: 5}, [(AAA, "2026-05-05", -10, 900)])
    html = screen.body(c, c.draft(), "", "", "")
    assert html.count("class=lines") == 1 and f"<option value='{AAA}' selected>AAA0 ({AAA}) fits</option>" in html and "895.10 лв." in html
    assert "Which share is each line?" in html and "profile.toml" not in html.split("class=lines")[1].split("</form>")[0]
    confirm(c)
    html = screen.body(c, c.draft(), "", "", "")
    assert html.count("class=lines") == 1 and html.index("Details") < html.index("class=lines")              # still there to change
    with pytest.raises(ValueError, match="not understood"):
        confirm(c, line1="US9999ZZZZ99")
    assert json.loads((tmp_path / "review.json").read_text("utf-8"))["filed"] == {x.id: k for x, k in zip(c.filed.lines, (AAA, PPP))}
    assert "Say which share each line is on the page." in report.on_the_page(asked(case(tmp_path / "x", ONE, {PPP: 5}, [(AAA, "2026-05-05", -10, 900)]).draft())[0])


def test_the_same_on_the_page(session, tmp_path):  # noqa: F811
    """A person adds the return to the other files. The page knows it by its first words, never offers a copy of it, and shows the same form."""
    pdfs.pdf(tmp_path / "return.pdf", pdfs.lines(ONE.replace("31.12.2025", "31.12.2024").replace("2 0 2 5", "2 0 2 4"), step=8))
    of_2025 = statement({PPP: 5}, [(AAA, "2025-05-05", -10, 900)]).replace("2026", "2025")
    files = {"my return.pdf": session.add("my return.pdf", (tmp_path / "return.pdf").read_bytes()), "s.csv": session.add("s.csv", of_2025.encode())}
    assert files["my return.pdf"]["type"] == "return" and not files["my return.pdf"]["text"]
    read = session.check(json.dumps({n: f["type"] for n, f in files.items()}), 2025)
    assert read["my return.pdf"]["card"]["read"] == [("2 lines of shares you owned", ["940.10 BGN"])] and not read["my return.pdf"]["notes"]
    page = session.draft(json.dumps(state(files, used=["ibkr"])))
    assert "class=lines" in page["html"] and "profile" not in page["html"] and session.case.draft().sales[0].cost == 0
    sent = {"action": "filed"} | {x.id: k for x, k in zip(session.case.filed.lines, (AAA, PPP))}
    page = session.act(json.dumps(sent))
    assert session.case.draft().sales[0].cost == D("895.10") and page["review"]["filed"] == {k: v for k, v in sent.items() if k != "action"}          # leva, because the year is 2025
    session.draft(json.dumps(state(files, used=["ibkr"], review=page["review"])))
    assert session.case.draft().sales[0].cost == D("895.10")
    assert "is the return for 2024, not for 2023" in session.check(json.dumps({"my return.pdf": "return"}), 2024)["my return.pdf"]["why"]


GROUPED = filed(("САЩ", 150, "31.12.2025", "500.00", "977.92"), ("Полша", 5, "31.12.2025", "100.00", "45.00"))
OLD = [(AAA, "2024-03-14", 100, 300), (BBB, "2024-05-15", 50, 250), (BBB, "2024-06-17", -10, 60)]


def older(folder, *lots):
    """The case with these purchases from before the year."""
    c = case(folder, GROUPED, {AAA: 100, PPP: 5}, [(BBB, "2026-05-05", -50, 900)])
    (folder / "p.csv").write_text("symbol,acquired,quantity,cost,currency\n" + "".join(f"{x},2024-03-14,{q},{cost},EUR\n" for x, q, cost in lots), "utf-8")
    text = (folder / "profile.toml").read_text("utf-8")
    (folder / "profile.toml").write_text('opening_purchases = "p.csv"\n' + text, "utf-8")
    return cli.load(folder, folder / "profile.toml") if lots else c


def test_a_line_with_all_shares_of_a_country(tmp_path):
    """The line of 150 is 100 AAA for 300 euro and 50 BBB for 200: 500 x 1.95583 = 977.92 leva. The documents show nothing, a part, all, or all for another price."""
    says = lambda *lots, name="a": {x.place: (x.says, x.same) for x in older(tmp_path / name, *lots).filed.by_country}
    assert says() == {"САЩ": ("When 2026 began you had 100 AAA0, 50 BBB0.", False)}            # the other line is clear
    assert says((AAA, 100, 300)) == {"САЩ": ("Your documents show 100 for 586.75 leva: 100 AAA0. When 2026 began you also had 50 BBB0.", False)}
    assert says((AAA, 100, 300), (BBB, 50, 200)) == {"САЩ": ("Your documents show the same: 100 AAA0, 50 BBB0.", True)}
    assert says((AAA, 100, 300), (BBB, 50, 201)) == {"САЩ": ("Your documents show 150 for 979.87 leva: 100 AAA0, 50 BBB0.", False)}


def test_a_line_whose_purchases_are_all_on_file_needs_no_answer(tmp_path):
    """First nothing is on file, then all of the USA, then all."""
    c = older(tmp_path / "a")
    html = screen.body(c, c.draft(), "", "", "")
    assert html.count("When 2026 began you had 100 AAA0, 50 BBB0. Add the statements from when you bought them, or type in each purchase.") == 1
    assert "САЩ: 150 for 977.92 leva in the return. When 2026 began you had 100 AAA0, 50 BBB0." == c.filed.asks.more
    c = older(tmp_path / "b", (AAA, 100, 300), (BBB, 50, 200))
    html = screen.body(c, c.draft(), "", "", "").split("class=lines")[1].split("</form>")[0]
    assert "Your documents show the same: 100 AAA0, 50 BBB0. The draft takes these purchases." in html and html.count("<select") == 1 and "PPP0" in html.split("<select")[1]
    assert c.draft().sales[0].cost == 200 and "Акции 1" not in c.filed.asks.text and "Акции 2 (5, Полша) fits PPP0." in c.filed.asks.text
    c = older(tmp_path / "c", (AAA, 100, 300), (BBB, 50, 200), (PPP, 5, 23))
    html = screen.body(c, c.draft(), "", "", "")
    assert not asked(c.draft()) and "Your documents show every purchase, so the draft doesn't need these lines." in html and "<select" not in (form := html.split("class=lines")[1].split("</form>")[0]) and "Use these" not in form


def test_a_country_with_several_lines_is_compared_as_a_whole(tmp_path):
    """Two lines, 150 in all, for 100 AAA and 50 BBB, but neither has the number of one of them."""
    c = case(tmp_path, filed(("САЩ", 90, "31.12.2025", "300.00", "500.00"), ("САЩ", 60, "31.12.2025", "200.00", "400.00")), {AAA: 100, BBB: 50})
    (x,) = c.filed.by_country
    assert (x.place, len(x.lines), x.head, x.says, x.same) == ("САЩ", 2, "150 for 900.00 leva in the return", "When 2026 began you had 100 AAA0, 50 BBB0.", False)
    assert "<b>САЩ</b><br><small>150 for 900.00 leva in the return. When 2026 began you had 100 AAA0, 50 BBB0.</small>" in screen.body(c, c.draft(), "", "", "")


FUND, OTHER = "IE0000EEEE05", "IE0000FFFF06"


def compared(folder, returned, owned, *lots, choices="", trades=()):
    """What the app says about each country of a return, with these purchases of 14 March 2024 in euro, or of another day. A leva is 1 / 1.95583 euro."""
    c = case(folder, returned, owned, trades)
    (folder / "p.csv").write_text("symbol,acquired,quantity,cost,currency\n" + "".join(f"{x},{day[0] if day else '2024-03-14'},{q},{cost},EUR\n" for x, q, cost, *day in lots), "utf-8")
    text = (folder / "profile.toml").read_text("utf-8")
    (folder / "profile.toml").write_text('opening_purchases = "p.csv"\n' + text + choices, "utf-8")
    c = cli.load(folder, folder / "profile.toml")
    return c, [(x.place, x.head, x.says, x.same) for x in c.filed.by_country]


def test_funds_that_the_return_has_under_another_country(tmp_path):
    """The return has two Irish funds as units of the USA: 30 for 300 euro and 20 for 100, so 50 for 782.33 leva. The shares of the USA are a line of their own, and 5 of them are missing."""
    returned = filed(("САЩ", 105, "31.12.2025", "300.00", "600.00"), ("Дялове", "САЩ", 50, "31.12.2025", "400.00", "782.33"))
    c, says = compared(tmp_path / "a", returned, {AAA: 105, FUND: 30, OTHER: 20}, (AAA, 100, 300), (FUND, 30, 300), (OTHER, 20, 100))
    assert says == [("САЩ", "105 for 600.00 leva in the return", "Your documents show 100 for 586.75 leva: 100 AAA0. When 2026 began you also had 5 AAA0.", False),
                    ("САЩ", "50 for 782.33 leva in the return", "Your documents show the same: 30 EEE0 (Ирландия), 20 FFF0 (Ирландия).", True)]
    assert {x.name for x in c.filed.on_file} == {"Дялове 1"}
    c, says = compared(tmp_path / "b", returned, {AAA: 105, FUND: 30, OTHER: 20}, (AAA, 105, 300), (FUND, 30, 300), (OTHER, 20, 101))         # another price
    assert says[-1] == ("Ирландия", "", "When 2026 began you had 30 EEE0, 20 FFF0. The return has no line for this country.", False) and len(says) == 2
    assert c.filed.says(c.filed.lines[1]) == "has the number of EEE0 and FFF0 together, but by the ISIN the country is Ирландия"
    one = filed(("САЩ", 150, "31.12.2025", "700.00", "1369.08"))                 # one line for the shares and the funds: 700 euro
    c, says = compared(tmp_path / "c", one, {AAA: 100, FUND: 30, OTHER: 20}, (AAA, 100, 300), (FUND, 30, 300), (OTHER, 20, 100))
    assert says == [("САЩ", "150 for 1,369.08 leva in the return", "Your documents show the same: 100 AAA0, 30 EEE0 (Ирландия), 20 FFF0 (Ирландия).", True)]


def test_a_fund_whose_purchases_are_missing_is_not_said_to_be_in_a_line(tmp_path):
    """30 of one Irish fund make up the line of the USA. The other one has no purchase on file, so nothing says that it is in there too. A third share has no ISIN, so its country isn't known."""
    returned = filed(("САЩ", 100, "31.12.2025", "1.00", "586.75"), ("Дялове", "САЩ", 30, "31.12.2025", "1.00", "586.75"))
    c, says = compared(tmp_path, returned, {AAA: 100, FUND: 30, OTHER: 20}, (AAA, 100, 300), (FUND, 30, 300))
    assert says[1:] == [("САЩ", "30 for 586.75 leva in the return", "Your documents show the same: 30 EEE0 (Ирландия).", True), ("Ирландия", "", "When 2026 began you had 20 FFF0. The return has no line for this country.", False)]


def test_many_funds_of_another_country_do_not_slow_the_app_down(tmp_path, monkeypatch):
    """14 funds have 16383 sums. The prices are compared only for a sum that has the number of a line, and here none has."""
    funds = [f"IE0000FF{n:02}06" for n in range(14)]
    owned, lines = {f: 7 + 2 ** n for n, f in enumerate(funds)}, [("САЩ", 100000 + n, "31.12.2025", "1.00", "1.00") for n in range(40)]
    tries, agree = [], reader.Return._agree
    monkeypatch.setattr(reader.Return, "_agree", lambda self, *some: tries.append(some) or agree(self, *some))
    _, says = compared(tmp_path, filed(*lines), owned, *((f, q, 10) for f, q in owned.items()))
    assert len(tries) < 20 and not any(same for *_, same in says)


def test_one_of_two_lines_is_for_what_is_from_another_country(tmp_path):
    """The USA has a line of 100 for 300 euro, or 586.75 leva, and one of 30 for 300 that is the Irish share."""
    c, says = compared(tmp_path, filed(("САЩ", 100, "31.12.2025", "1.00", "586.75"), ("САЩ", 30, "31.12.2025", "1.00", "586.75")), {AAA: 100, FUND: 30}, (AAA, 90, 200), (FUND, 30, 300))
    assert says == [("САЩ", "100 for 586.75 leva in the return", "Your documents show 90 for 391.17 leva: 90 AAA0. When 2026 began you also had 10 AAA0.", False),
                    ("САЩ", "30 for 586.75 leva in the return", "Your documents show the same: 30 EEE0 (Ирландия).", True)]


def test_the_price_after_an_earlier_sale(tmp_path):
    """100 for 300 euro and 50 for 250. 60 are sold in 2025. Of the oldest 40 are left, so the 90 cost 120 + 250 = 370, or 723.66 leva. By the average it is 550 x 90 / 150 = 330, or 645.42."""
    lots, sold = ((AAA, 100, 300), (AAA, 50, 250, "2024-05-15"), (AAA, -60, 0, "2025-06-17")), lambda leva: filed(("САЩ", 90, "31.12.2025", "1.00", leva))
    then = statement({AAA: 90}, [(AAA, "2025-06-17", -60, 400)]).replace("2026", "2025")
    for n, (leva, same, choice) in enumerate((("723.66", True, "average"), ("645.42", True, "average"), ("700.00", False, "average"), ("723.66", True, "fifo"), ("645.42", False, "fifo"))):
        folder = tmp_path / str(n)
        folder.mkdir()
        (folder / "then.csv").write_text(then, "utf-8")
        _, says = compared(folder, sold(leva), {AAA: 90}, *lots[:2], choices=f'[[earlier_documents]]\nyear = 2025\ntype = "ibkr-csv"\nfile = "then.csv"\n[choices]\nlots = "{choice}"\n')
        assert says == [("САЩ", f"90 for {leva} leva in the return", f"Your documents show {'the same' if same else '90 for 723.66 leva'}: 90 AAA0." + " When you sell them, the draft deducts 645.42 leva." * (choice == "average"), same)]


def test_a_split_that_the_return_does_not_have(tmp_path):
    """The return has 1000 for 586.75 leva. The documents have 100 for the same 300 euro."""
    c, says = compared(tmp_path, filed(("САЩ", 1000, "31.12.2025", "1.00", "586.75")), {AAA: 100}, (AAA, 100, 300))
    assert says == [("САЩ", "1000 for 586.75 leva in the return", "Your documents show 100 for 586.75 leva: 100 AAA0. A split can change the number, not the price.", False)]
    html = screen.body(c, c.draft(), "", "", "")
    assert "Your documents show every purchase, so" not in html and "It fits no share on file." in html and "<select name=" in html          # the line isn't explained


def test_a_share_that_only_an_older_document_shows(tmp_path):
    """Trading 212 lists no shares, so nothing of this year names the 9 TTT. They are from the USA by their ISIN, so they belong to its line: 100 for 300 euro and 9 for 90 are 762.77 leva."""
    c, says = compared(tmp_path, filed(("САЩ", 109, "31.12.2025", "1.00", "762.77")), {AAA: 100}, (AAA, 100, 300), ("US0000TTTT09", 9, 90))
    assert says == [("САЩ", "109 for 762.77 leva in the return", "Your documents show the same: 100 AAA0, 9 US0000TTTT09.", True)] and c.filed.on_file == {*c.filed.lines}


def test_the_saved_list_next_to_the_return(tmp_path):
    """The app's own list says what was there. The lines of the return are only held against it, and an answer from before changes nothing."""
    c = case(tmp_path, GROUPED, {AAA: 100, PPP: 5}, [(BBB, "2026-05-05", -50, 900)])
    screen.apply(c, None, {"action": ["filed"], c.filed.lines[1].id: [PPP]})
    (tmp_path / "out").mkdir()
    (tmp_path / "out/Покупки за 2026.csv").write_text("symbol,isin,acquired,quantity,cost,currency,deductible,deductible_currency,platform\n" + "".join(
        f"{isin[-5:-1]},{isin},2024-03-14,{q},{cost},EUR,{cost},EUR,Interactive Brokers\n" for isin, q, cost in ((AAA, 100, 300), (BBB, 50, 200), (PPP, 5, 24))), "utf-8")
    text = (tmp_path / "profile.toml").read_text("utf-8")
    (tmp_path / "profile.toml").write_text('earlier = ["out"]\n' + text, "utf-8")
    c = cli.load(tmp_path, tmp_path / "profile.toml")
    r = c.draft()
    assert r.sales[0].cost == 200 and [(h["symbol"], h["quantity"], h["cost"]) for h in r.holdings] == [("AAA0", 100, 300), ("PPP0", 5, 24)] and not asked(r) and not c.filed.rows
    assert [(x.place, x.says, x.same) for x in c.filed.by_country] == [("САЩ", "Your documents show the same: 100 AAA0, 50 BBB0.", True), ("Полша", "Your documents show 5 for 46.94 leva: 5 PPP0.", False)]
    html = screen.body(c, r, "", "", "")
    assert "The draft takes the purchases from the list that the app saved. This only compares the two." in html and "<select" not in html.split("class=lines")[1].split("</form>")[0]


def test_the_page_takes_the_purchases_from_older_files(session, tmp_path):  # noqa: F811
    """A statement of 2024 on the page: 100 AAA for 300 dollars, and 50 BBB for 250, of which 10 were sold. The 40 left cost 200. In 2025, 40 are sold for 900."""
    then = statement({AAA: 100, BBB: 40}, OLD).replace("2026", "2024")
    now = statement({AAA: 100}, [(BBB, "2025-05-05", -40, 900)]).replace("2026", "2025")
    files = {n: session.add(n, text.encode()) for n, text in (("then.csv", then), ("now.csv", now))}
    read = session.check(json.dumps({n: f["type"] for n, f in files.items()}), 2025)
    assert read["then.csv"]["older"] == 2024 and [what for what, _ in read["then.csv"]["card"]["read"]] == ["2 purchases", "1 sale"] and "older" not in read["now.csv"] and not read["then.csv"]["notes"]
    bare = lambda **f: {"now.csv": files["now.csv"]} | ({"then.csv": files["then.csv"] | {"type": None, "kind": "ibkr-csv", **f}} if f else {})
    html = session.draft(json.dumps(state(bare(), used=["ibkr"])))["html"]
    assert session.case.draft().sales[0].cost == 0 and "data-step=files>Add older statements" in html and "statements of 2024 and earlier, and add them to your files" in html
    session.draft(json.dumps(state(bare(older=2024), used=["ibkr"])))
    r, usd = session.case.draft(), session.case.rates
    assert r.sales[0].cost == usd.convert(D(200), "USD", date(2024, 5, 15), "BGN").quantize(D("0.01")) and len(r.sales) == 1 and [(h["symbol"], h["quantity"]) for h in r.holdings] == [("AAA0", 100)]
    assert not [q for q in r.questions if q.topic in ("missing purchase", "holding", "not_recognised")]
    assert "older" not in session.check(json.dumps({"then.csv": "ibkr-csv"}), 2024)["then.csv"]                # for its own year it is an ordinary statement
    session.add("then.csv", then.replace("January 1, 2024", "February 1, 2024").encode())
    late = session.check('{"then.csv": "ibkr-csv"}', 2025)["then.csv"]
    assert late["older"] == 2024 and "card" not in late and "is from 2024. It covers 2024-02-01" in late["why"]
    session.draft(json.dumps(state(bare(older=2024, why=late["why"]), used=["ibkr"])))
    asks = {q.topic: q.text for q in session.case.draft().questions}
    assert session.case.draft().sales[0].cost == 0 and "It covers 2024-02-01" in asks["not_recognised"]          # it is said, and not used


def test_the_page_takes_the_list_that_the_app_saved(session, tmp_path):  # noqa: F811
    """The return of 2024 was made with the app. Its list gives the 40 BBB with their price."""
    folder = tmp_path / "old"
    folder.mkdir()
    (folder / "s.csv").write_text(statement({AAA: 100, BBB: 40}, OLD).replace("2026", "2024"), "utf-8")
    (folder / "profile.toml").write_text('year = 2024\n[employment]\ntaxable = "0"\ntax_withheld = "0"\n[[documents]]\ntype = "ibkr-csv"\nfile = "s.csv"\n', "utf-8")
    saved = (cli.load(folder, folder / "profile.toml").write(tmp_path / "out") and None) or next((tmp_path / "out").rglob("Покупки за 2025.csv")).read_bytes()
    now = session.add("now.csv", statement({AAA: 100}, [(BBB, "2025-05-05", -40, 900)]).replace("2026", "2025").encode())
    name = "Покупки за 2025 (1).csv"                                         # as a phone names a second download
    found = session.add(name, saved)
    assert found["type"] == "saved-list"
    read = session.check(json.dumps({name: found["type"]}), 2025)[name]
    assert read["older"] == 2025 and read["card"]["read"][0][0] == "2 purchases"
    use = lambda **more: json.dumps(state({"now.csv": now, name: found | {"type": None, "kind": "saved-list", "older": 2025}} | more, used=["ibkr"]))
    session.draft(use())
    r = session.case.draft()
    assert r.sales[0].cost == session.case.rates.convert(D(200), "USD", date(2024, 5, 15), "BGN").quantize(D("0.01")) and not [q for q in r.questions if q.topic in ("missing purchase", "holding")]
    assert "can't be used for 2024" in session.check(json.dumps({name: "saved-list"}), 2024)[name]["why"]
    session.add("list.csv", saved)
    assert "its name doesn't say for which year" in session.check(json.dumps({"list.csv": "saved-list"}), 2025)["list.csv"]["why"]
    session.add("Покупки за 2024.csv", saved)
    with pytest.raises(ValueError, match="Keep only the newest"):
        session.draft(use(**{"Покупки за 2024.csv": found | {"type": None, "kind": "saved-list", "older": 2024}}))
    assert "another program saved" in session.add("x.csv", saved.replace(b",", b";"))["why"]


def test_the_yearly_statement_of_a_plan_from_the_year_before_on_the_page(session):  # noqa: F811
    """It prints later days too, when the units become available. Only the day it is made for counts."""
    session.add("a.pdf", pdfs.pdf(session.folder / "x.pdf", pdfs.lines(yearly({"PLANA2022": "12"}, 2024))).read_bytes())
    assert session.check(json.dumps({"a.pdf": "amundi"}), 2025)["a.pdf"]["older"] == 2024
    assert "older" not in session.check(json.dumps({"a.pdf": "amundi"}), 2024)["a.pdf"]
