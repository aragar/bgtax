"""The market of a sale whose statement doesn't show it, as you enter it. Every share, day and figure here is invented.

Each of the shares cost 10 EUR and was sold for 50. The gain is 40, less 10% for costs 36, and the tax on it 3.60."""
import json
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from bgtax import cli, listed, screen, web
from bgtax.engine import named_markets, sale_id, segments
from bgtax.model import Lot, Trade
from bgtax.report import on_the_page
from bgtax.securities import Securities
from bgtax.words import bulgarian
from test_listed import ONE, READ, SOLD, TWO, shown
from test_page import session, state  # noqa: F401
from test_trading212 import OLDER
from test_words import Texts, missing

T212, IBKR = "Trading 212", "Interactive Brokers"


def sold(platform=T212, venue="", day=SOLD, isin=ONE, sec_type=None, n=0):
    return Trade(platform, "TST" if isin == ONE else "TWO", "stock", day, day, venue, D(-1), D(50), "EUR", "s", isin, n, sec_type=sec_type if sec_type is not None else "COMMON" if platform == IBKR else "")


@pytest.fixture
def made(tmp_path, monkeypatch):
    """made(sales, the profile's own lines): a return with these sales"""
    monkeypatch.setattr(cli.Case, "today", READ)

    def make(*trades, **profile):
        (tmp_path / "profile.toml").write_text("year = 2026\nemployment = {}\nreliefs = {amount = 0}\n")
        case = cli.load(tmp_path, tmp_path / "profile.toml")
        case.records.lots += [Lot(s, date(2020, 1, 2), D(9), D(90), "EUR", "s") for s in ("TST", "TWO")]
        case.records.trades += trades
        case.records.key = Securities(case.records)
        case.profile |= profile
        return case
    return make


XETRA = segments("IBIS")


def register(*mics, kind="ESVUFR", isins=(ONE,), asked=XETRA):
    """What ESMA's register shows, with what it says about the type of the share."""
    page = json.loads(shown(*((mic, "2015-05-04") for mic in mics), isins=isins, mics=asked))
    for n, x in enumerate(page["response"]["docs"]):
        x |= {"gnr_cfi_code": kind.split()[n % len(kind.split())]} if kind else {}
    return json.dumps(page)


def act(case, **form):
    screen.apply(case, case.saved.parent, {k: [v] for k, v in form.items()})


def name(case, market, its=f"{ONE}|{T212}"):
    act(case, **{"action": "sold_on", its: market})


def asked(case):
    return [q.text for q in case.draft().questions if q.topic == "market"]


def status(case):
    return [s.status for s in case.draft().sales]


def page(case):
    return screen.page(case, case.draft(), case.saved.parent)


def test_a_sale_is_tax_free_once_you_name_its_market_and_the_register_shows_the_share(made):
    case = made(sold())
    text, = asked(case)
    assert text == (f"TST ({ONE}): sold on an unknown venue. The statement doesn't show the market. Counted as taxable until you say where that was. "
                    "If you know where it was, for example from your broker's confirmation of the sale, enter that market under [[sold_on]] in profile.toml.")
    assert case.draft().totals["tax"] == D("3.60") and len(screen.markable(case)) == 1 and "The statement doesn't say where these were sold, so the draft taxes them." in page(case) and "Open ESMA's register" not in page(case)
    name(case, "Xetra")
    assert status(case) == ["doubtful"] and "Xetra: tax-free on XETA, XETU, XEMA, XETS, XETW, XEMI and taxed on XETB, XETV, XEMB. Counted as taxable until the market segment is confirmed. From 7 days after" in asked(case)[0]
    assert "The statement doesn't say where" not in page(case) and "Open ESMA's register for this share" in page(case)
    act(case, action="register", value=register("XETA"))
    sale, = case.draft().sales
    assert not screen.markable(case)                 # there is no other reason to look for
    assert (sale.status, sale.reason) == ("exempt", "XETA: Xetra regulated market. By ESMA's register, read on 2026-12-20. You entered Xetra as the market") and case.draft().totals["tax"] == 0 and not asked(case)
    shows = page(case)
    assert "The markets that you entered:<form" in shows and f"{ONE}, {T212}</span><br><span class=day>2026-06-10</span></small>" in shows and "<option selected translate=no>Xetra</option>" in shows
    name(case, "")
    assert status(case) == ["doubtful"] and asked(case) == [text] and "The markets that you entered" not in page(case)


def test_the_open_market_keeps_it_taxed_without_a_question(made):
    case = made(sold())
    name(case, "Xetra")
    act(case, action="register", value=register("XETB"))
    assert status(case) == ["taxable"] and not asked(case)


def test_a_sale_outside_a_market_is_taxed_without_a_question(made):
    case = made(sold(), sold(IBKR, "EUDARK"))
    name(case, "Outside a market")
    name(case, "Outside a market", f"{ONE}|{IBKR}")
    assert status(case) == ["taxable"] * 2 and {s.reason for s in case.draft().sales} == {"You said that it wasn't sold on a market"} and not asked(case) and case.draft().totals["tax"] == D("7.20")


@pytest.mark.parametrize("kind, says", [
    ("EPNXXX", ""), ("CEOGES", ""), ("CIOGES", ""), ("EYAYMT", "The app has not confirmed that type EY can be exempt. Counted as taxable."),
    ("RWSTCA", "type RW can be exempt"), ("ESVUFR EYAYMT", "type ES and EY can be exempt"), (None, "Neither the statement nor ESMA's register says if it is a share or a fund. Counted as taxable until the market segment is confirmed.")])
def test_the_register_says_if_it_is_a_share_or_a_fund(made, kind, says):
    case = made(sold())
    name(case, "Xetra")
    act(case, action="register", value=register("XETA", "XETU", kind=kind))
    assert status(case) == ["doubtful" if says else "exempt"]
    assert says in "".join(asked(case)) and len(asked(case)) == bool(says)


def test_the_type_is_that_of_the_share_itself(made):
    """One page of the register shows both."""
    case = made(sold(), sold(isin=TWO))
    for isin in (ONE, TWO):
        name(case, "Xetra", f"{isin}|{T212}")
    both = json.loads(shown(("XETA", "2015-05-04"), ("XETA", "2015-05-04", "", "Unchanged", "2021-01-02", TWO), isins=(ONE, TWO)))
    for x in both["response"]["docs"]:
        x["gnr_cfi_code"] = "ESVUFR" if x["isin"] == ONE else "EYAYMT"
    act(case, action="register", value=json.dumps(both))
    assert {s.symbol: s.status for s in case.draft().sales} == {"TST": "exempt", "TWO": "doubtful"}


def test_the_type_in_the_statement_goes_first(made):
    """IBKR prints it, and so names a structured product itself."""
    case = made(sold(IBKR, "IBIS"), sold(IBKR, "IBIS", sec_type="ETC", n=1))
    act(case, action="register", value=register("XETA", kind="EYAYMT"))
    assert status(case) == ["exempt", "doubtful"]


def test_a_segment_that_you_pick_is_not_enough_if_nothing_says_what_it_is(made):
    case = made(sold(), sold(IBKR, "EUDARK", n=1))
    for platform in (T212, IBKR):
        name(case, "Xetra", f"{ONE}|{platform}")
    act(case, action="segment", isin=ONE, venue="Xetra", value="XETA")
    by = {s.platform: s for s in case.draft().sales}
    assert by[IBKR].status == "exempt" and by[IBKR].reason == "XETA: Xetra regulated market. You entered Xetra as the market"            # its statement says that it is a share
    assert by[T212].status == "doubtful" and "The statement doesn't say if it is a share or a fund. ESMA's register shows it. Counted as taxable until the market segment is confirmed. From 7 days after" in asked(case)[0]
    act(case, action="register", value=register("XETA"))
    assert status(case) == ["exempt"] * 2


def test_an_answer_counts_for_one_share_at_one_platform(made):
    case = made(sold(), sold(n=1, day=date(2026, 7, 6)), sold(isin=TWO), sold("Revolut"), sold(IBKR, "EUDARK"), sold(IBKR, "", n=1, day=date(2026, 7, 6)), sold(IBKR, "IBIS", n=2, day=date(2026, 8, 3)))
    forms = case.draft().unknown_market
    both = [date(2026, 6, 10), date(2026, 7, 6)]
    assert sorted(forms.values(), key=len) == [{f"{ONE}|{IBKR}": ("TST", both)}, {f"{ONE}|{IBKR}": ("TST", both), f"{ONE}|Revolut": ("TST", both[:1]), f"{ONE}|{T212}": ("TST", both), f"{TWO}|{T212}": ("TWO", both[:1])}]
    assert "One answer counts for all days of a share." in page(case) and "One answer counts" not in page(made(sold()))
    name(case, "Tradegate")
    name(case, "gettex", f"{ONE}|{IBKR}")
    at = sorted((s.symbol, s.platform, s.venue) for s in case.draft().sales)
    assert f"{ONE}, {IBKR}</span><br><span class=day>2026-06-10</span>, <span class=day>2026-07-06</span></small>" in page(case)
    assert at == [("TST", IBKR, "IBIS"), ("TST", IBKR, "gettex"), ("TST", IBKR, "gettex"), ("TST", "Revolut", ""), ("TST", T212, "Tradegate"), ("TST", T212, "Tradegate"), ("TWO", T212, "")]


def test_only_the_days_that_wait_for_it_are_named(made):
    """An American share sold for euros can have been on a market in the EU. The sale for dollars is taxed in any case."""
    euros, dollars = (replace(sold(isin="US0000TEST01", n=n, day=date(2026, 6 + n, 10)), currency=c) for n, c in enumerate(("EUR", "USD")))
    case = made(euros, dollars)
    assert [*case.draft().unknown_market.values()] == [{f"US0000TEST01|{T212}": ("TWO", [date(2026, 6, 10)])}]
    name(case, "Xetra", f"US0000TEST01|{T212}")
    assert [s.venue for s in case.draft().sales] == ["Xetra", ""]


def test_what_cant_be_a_market_or_a_sale_is_refused(made):
    """A share without an ISIN, one that was only bought, a structured product, units that a fund paid out, and an American share sold in dollars outside the markets that the app knows."""
    dollars, bought, paid_out = replace(sold("eToro", isin="US0000TEST01"), currency="USD"), replace(sold("eToro"), quantity=D(1), amount=D(-50)), replace(sold("Fund"), bought_back=True)
    case = made(sold(), sold(IBKR, "IBIS"), sold("Revolut", isin=""), sold(IBKR, "EUDARK", isin=TWO, sec_type="ETC"), dollars, bought, paid_out)
    for its, market in ((f"{ONE}|{T212}", "IBIS"), (f"{ONE}|{T212}", "Moon"), (f"{ONE}|{IBKR}", "Xetra"), (f"{TWO}|{T212}", "Xetra"), ("|Revolut", "Xetra"), (f"{TWO}|{IBKR}", "Xetra"), ("US0000TEST01|eToro", "Xetra"), (f"{ONE}|eToro", "Xetra"), (f"{ONE}|Fund", "Xetra")):
        with pytest.raises(ValueError):
            name(case, market, its)
    assert not case.review["sold_on"] and not case.saved.exists()


def test_every_market_that_you_can_name_is_known():
    assert {"Xetra", "Tradegate", "gettex", "Borsa Italiana", "Outside a market"} < {*named_markets()} and len({*named_markets()}) == len(named_markets()) and named_markets()[-1] == "Outside a market"
    assert all(segments(x) for x in named_markets()[:-1]) and segments("Borsa Italiana") == segments("BVME")


def test_in_milan_the_hour_is_the_one_of_milan(made):
    """Only the statement of Interactive Brokers prints the hour in New York."""
    case = made(sold(), sold(IBKR, "BVME"))
    name(case, "Borsa Italiana")
    texts = {("New York" in q, "MTAH opens at 18:00 in Milan." in q, "If one was later, they all stay taxed" in q) for q in asked(case)}
    assert texts == {(False, True, True), (True, True, True)}


def test_a_sale_that_you_marked_stays_marked_when_you_name_its_market(made):
    case = made(sold())
    its = sale_id(case.records.trades[0])
    act(case, action="free", sale=its, value="inherited", proof="the will")
    assert status(case) == ["exempt"] and not asked(case)
    name(case, "Xetra")
    assert status(case) == ["exempt"] and "You marked it" in case.draft().sales[0].reason and not [q for q in case.draft().questions if "changes nothing" in q.text]


def test_a_fund_doesnt_buy_back_on_a_market_that_you_entered(made):
    case = made(sold())
    act(case, action="free", sale=sale_id(case.records.trades[0]), value="fund_buyback", proof="its letter")
    assert status(case) == ["exempt"]
    name(case, "Xetra")
    assert status(case) == ["doubtful"] and any("You entered that you sold them on the market Xetra." in q.text for q in case.draft().questions)
    name(case, "Outside a market")
    assert status(case) == ["exempt"]


def test_the_profile_can_name_it(made):
    case = made(sold(), sold_on=[{"isin": ONE, "platform": T212, "market": "Xetra"}], market_segments=[])
    assert [s.venue for s in case.draft().sales] == ["Xetra"]
    name(case, "")
    assert [s.venue for s in case.draft().sales] == [""]            # what you answer on the screen goes first


@pytest.mark.parametrize("lines, why", [
    ('[sold_on]\nisin = "DE0000TEST04"\nplatform = "Trading 212"\nmarket = "Xetra"', "two pairs of brackets"), ('[[sold_on]]\nisin = "DE0000TEST04"\nmarket = "Xetra"', "each time with isin, platform and market"),
    ('[[sold_on]]\nisin = "DE0000TEST05"\nplatform = "Trading 212"\nmarket = "Xetra"', "no statement of Trading 212 has a sale of it whose market is not known"),
    ('[[sold_on]]\nisin = "DE0000TEST04"\nplatform = "Trading 212"\nmarket = "XETA"', "market is one of Athens|market is one of .*Xetra, Outside a market"), ('[[sold_on]]\nisin = "DE0000TEST04"\nplatform = "Trading 212"\nmarket = "Xetra"', "")])
def test_a_mistake_in_the_profile_stops_the_app(tmp_path, lines, why):
    (tmp_path / "t.csv").write_text(OLDER.replace("2027-01-04", "2026-12-01"), "utf-8")
    (tmp_path / "profile.toml").write_text(f'year = 2026\nemployment = {{}}\nisins = {{}}\n[[documents]]\ntype = "trading212"\nfile = "t.csv"\n{lines}\n')
    if why:
        with pytest.raises(ValueError, match=why):
            cli.load(tmp_path, tmp_path / "profile.toml")
    else:
        assert "Xetra" in {s.venue for s in cli.load(tmp_path, tmp_path / "profile.toml").draft().sales}


def test_a_segment_for_a_market_without_any_can_be_taken_back(made):
    """EUDARK names no market, so no segment can be right for it."""
    case = made(sold(IBKR, "EUDARK"), market_segments=[{"isin": ONE, "venue": "EUDARK", "segment": "XETA"}])
    case.join()
    case.records.trades.append(sold(IBKR, "EUDARK"))
    assert "XETA is not a segment of Dark venue used by IBKR's router" in asked(case)[0]
    row = re.search(r"<b translate=no>TST</b> EUDARK, taxed until confirmed <small>.*?<option value=''>Not confirmed</option></select>", page(case))
    assert row
    act(case, action="segment", isin=ONE, venue="EUDARK", value="")
    assert "XETA" not in asked(case)[0] and "Markets of your sales" not in page(case)


def test_a_segment_is_offered_only_where_it_can_change_something(made):
    """A structured product is never tax-free. What was picked for it can still be taken back."""
    product = sold(IBKR, "GETTEX2", isin=TWO, sec_type="ETC")
    case = made(sold(IBKR, "IBIS2"), product)
    rows = lambda: re.findall(r"<b translate=no>\w+</b> (\w+), [^<]+ <small>.*?<option value=''>Not confirmed</option>(.*?)</select>", page(case))
    assert [(venue, re.findall(r"value=(\w+)", options)) for venue, options in rows()] == [("IBIS2", segments("IBIS"))]
    case = made(product, market_segments=[{"isin": TWO, "venue": "GETTEX2", "segment": "XETA"}])
    assert "XETA is not a segment of gettex" in asked(case)[0] and asked(case)[0].endswith("Counted as taxable.") and [venue for venue, _ in rows()] == ["GETTEX2"]
    act(case, action="segment", isin=TWO, venue="GETTEX2", value="")
    assert "type ETC can be exempt" in asked(case)[0] and not rows()


def test_a_segment_without_an_isin_counts_for_no_sale(made):
    case = made(sold(IBKR, "IBIS", isin=""), market_segments=[{"isin": "", "venue": "IBIS", "segment": "XETA"}])
    assert status(case) == ["doubtful"] and "Enter its ISIN first" in asked(case)[0]


def test_sales_of_which_none_is_tax_free_are_called_taxed(made):
    """It was on the open market until 1 July, and then on both."""
    case = made(sold(IBKR, "IBIS"), sold(IBKR, "IBIS", date(2026, 8, 3), n=1))
    text = json.loads(shown(("XETB", "2015-05-04"), ("XETA", "2026-07-01")))
    act(case, action="register", value=json.dumps(text))
    assert status(case) == ["taxable", "doubtful"] and "<b translate=no>TST</b> IBIS, taxed <small>" in page(case)


@pytest.mark.parametrize("day, times", [(date(2026, 12, 13), 0), (date(2026, 12, 14), 1)])
def test_how_to_look_it_up_is_said_once(made, day, times):
    """The link above the questions says it. A sale of the last 7 days isn't in that link yet, so then the question says when it can be looked up."""
    case = made(sold(IBKR, "IBIS"), sold(IBKR, "IBIS", day, isin=TWO))
    assert page(case).count("From 7 days after the sale") == times and "Open ESMA's register" in page(case) and "From 7 days after the sale" in asked(case)[0]


def test_the_page_keeps_the_market_that_you_entered(session, tmp_path):  # noqa: F811
    text = OLDER.replace("2027-01-04", "2025-12-01").replace("2026", "2025")
    session.files = {"t.csv": session.add("t.csv", text.encode())}
    entered = state(session.files, used=["trading212"])
    shows = session.draft(json.dumps(entered))["html"]
    its, = session.case.draft().unknown_market.values()
    assert list(its) == ["DE0000TEST04|Trading 212"] and "profile" not in shows and "sold_on]" not in shows
    after = session.act(json.dumps({"action": "sold_on", "DE0000TEST04|Trading 212": "Xetra"}))
    assert after["review"]["sold_on"] == {"DE0000TEST04|Trading 212": "Xetra"} and "The markets that you entered" in after["html"]
    s = web.Session(tmp_path / "later")
    again = s.draft(json.dumps(entered | {"files": {"t.csv": s.add("t.csv", text.encode())}, "review": after["review"] | {"sold_on": after["review"]["sold_on"] | {"X|Y": "Moon"}}}))
    assert again["review"]["sold_on"] == after["review"]["sold_on"] and {s.venue for s in s.case.draft().sales} == {s.venue for s in session.case.draft().sales}


def test_the_texts_have_a_bulgarian_pair(made):
    case = made(sold(), sold(IBKR, "EUDARK"), sold(isin=TWO), sold(IBKR, "BVME", isin=TWO))
    name(case, "Borsa Italiana", f"{TWO}|{T212}")
    for q in case.draft().questions:
        for text in filter(None, (q.text, q.more)):
            assert bulgarian(on_the_page(text)), text
    for market, mics in (("Xetra", ["XETA"]), ("Xetra", ["XETA", "XETB"]), ("Xetra", []), ("Outside a market", [])):
        name(case, market)
        case.review["register"] = listed.read(register(*mics), READ)
        assert all(bulgarian(on_the_page(s.reason)) for s in case.draft().sales), [s.reason for s in case.draft().sales]
        forms = re.findall(r"<div class=q>(?:(?!<div class=q>)[\s\S])*value=sold_on>[\s\S]*?</form>", screen.body(case, case.draft(), "", "", "", web.ADD))
        assert len(forms) == 2 and not missing(x for form in forms for x in Texts(form).found)
