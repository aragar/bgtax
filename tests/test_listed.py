"""ESMA's register of instruments: the link the app makes, and what you paste from it. Every share, day and figure here is invented."""
import json
import re
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from urllib.parse import parse_qs, urlsplit

import pytest

from bgtax import cli, listed, screen
from bgtax.engine import Engine, load_rules, sale_id, segments
from bgtax.model import Lot, Records, Trade
from bgtax.rates import Rates
from bgtax.securities import Securities

ONE, TWO = "DE000TEST001", "DE000TEST002"
READ, SOLD = date(2026, 12, 20), date(2026, 6, 10)
XETRA = segments("IBIS")


def shown(*records, isins=(ONE,), mics=XETRA, found=None, day=READ):
    """The page of the register: (segment, first day, last day, status, day the record was published, ISIN) of each record, the last four only where they matter."""
    docs, latest = [], {}
    for mic, first, last, status, published, isin in ((*r, *("", "Unchanged", "2021-01-02", ONE)[len(r) - 2:]) for r in records):
        docs.append({"isin": isin, "mic": mic, "valid_from_date": f"{published}T00:00:00Z", "status_label": status}
                    | ({"mrkt_trdng_start_date": f"{first}T07:00:00Z"} if first else {}) | ({"mrkt_trdng_trmination_date": f"{last}T21:59:59Z"} if last else {}))
    for x in sorted(docs, key=lambda x: x["valid_from_date"], reverse=True):          # an older record of a segment shows until when it was the latest
        if later := latest.get((x["isin"], x["mic"])):
            x["valid_to_date"] = later
        latest[x["isin"], x["mic"]] = x["valid_from_date"]
    params = {"q": f"isin:({' OR '.join(isins)})", "fl": listed.FIELDS, "fq": listed.ONLY + ",".join(mics).lower(), "rows": "10000", "wt": "json", "day": str(day)}
    return json.dumps({"responseHeader": {"status": 0, "params": params}, "response": {"numFound": len(docs) if found is None else found, "start": 0, "docs": docs}})


def on(day, *records, segments=("XETA", "XETB")):
    """The segments that listed it, with a ? where the records contradict each other."""
    seen = listed.on(listed.read(shown(*records), READ), ONE, segments, day)
    return seen if seen is None else [mic + "?" * (not sure) for mic, sure in seen.items()]


def test_the_link_asks_only_about_these_shares_and_their_segments():
    link = urlsplit(listed.link({TWO: {"XETA", "XETB"}, ONE: {"MUND"}}, READ))
    asked = {k: v[0] for k, v in parse_qs(link.query).items()}
    assert (link.scheme, link.hostname) == ("https", "registers.esma.europa.eu") and not re.search(r"[\s'\"<>{}]", link.query)
    assert asked["q"] == f"isin:({ONE} OR {TWO})" and asked["fq"].endswith("}mund,xeta,xetb") and (asked["wt"], asked["day"]) == ("json", "2026-12-20")
    many = parse_qs(urlsplit(listed.link({f"DE000TEST{n:03}": {"XETA"} for n in range(70)}, READ)).query)["q"][0]
    assert many.count("DE000TEST") == listed.AT_ONCE and len(listed.link({f"DE000TEST{n:03}": {*XETRA} for n in range(70)}, READ)) < 2000


def test_the_page_is_read_also_with_words_around_it():
    got = listed.read("Pretty-print\n" + shown(("XETA", "2015-05-04"), ("XETB", "2010-01-04", "2015-05-03", "Terminated"), ("XETU", "", "", "Cancelled"), isins=(ONE, TWO)) + "\n", READ)
    assert got == {ONE: {"read": "2026-12-20", "asked": XETRA, "found": [["XETA", "2015-05-04", ""], ["XETB", "2010-01-04", "2015-05-03"]], "kinds": []}, TWO: {"read": "2026-12-20", "asked": XETRA, "found": [], "kinds": []}}


@pytest.mark.parametrize("text", [
    "", "504 Gateway Time-out", "{}", "[1]", shown(("XETA", "2015-05-04"))[:-9], shown(("XETA", "2015-05-04"), found=7), shown(("XETA", "")), shown(("XETA", "2015-05-04", "", "Unchanged", "2021-01-02", TWO)),
    shown(("XETA", "2015-05-04")).replace("isin:(", "mic:("), shown(("XETA", "2015-05-04")).replace("f=mic", "f=lei"), shown(("XETA", "2015-05-04")).replace('"fq"', '"x"'), shown(("XETA", "2015-13-04")),
    shown(("XETA", "2015-05-04")).replace('"day"', '"x"'), shown(("XETA", "2015-05-04")).replace('"status": 0', '"status": 500'), shown(("XETA", "2015-05-04")).replace('"status": 0', '"status": 0, "partialResults": true'),
    shown(("XETA", "2015-05-04"), ("XETA", "2016-05-04", "", "Modified", "2022-01-02")).replace("valid_to_date\":", "x\":"), shown(("XETA", "2015-05-04"), day="soon")])
def test_a_page_that_isnt_whole_is_refused(text):
    with pytest.raises(ValueError, match="isn't a complete answer of ESMA's register"):
        listed.read(text, READ)


def test_the_day_of_the_sale_decides():
    moved = ("XETB", "2015-05-04", "2026-06-09", "Terminated"), ("XETA", "2026-06-10")
    assert [on(date(2026, 6, d), *moved) for d in (9, 10)] == [["XETB"], ["XETA"]] and on(date(2015, 5, 3), *moved) == []
    assert on(date(2026, 12, 13), *moved) == ["XETA"] and on(date(2026, 12, 14), *moved) is None          # a change can reach the register days later
    assert on(SOLD, ("XETA", "2015-05-04", "9999-12-31")) == ["XETA"]


def test_the_newest_record_that_had_begun_decides():
    again = ("XETA", "2015-05-04", "2026-04-02", "Terminated", "2026-04-03"), ("XETA", "2026-09-07", "", "Modified", "2026-09-08")
    assert [on(date(2026, m, 15), *order) for order in (again, again[::-1]) for m in (3, 6, 10)] == [["XETA"], [], ["XETA"]] * 2
    ended = ("XETA", "2020-08-05", "", "Unchanged", "2020-08-06"), ("XETA", "2020-08-05", "2026-06-09", "Terminated", "2026-06-11")
    assert on(SOLD, *ended) == on(SOLD, *ended[::-1]) == []


def test_records_that_contradict_each_other_settle_nothing():
    """The older record lists it since 2015, with no last day, the newer one only since September."""
    later = ("XETA", "2015-05-04"), ("XETA", "2026-09-07", "", "Modified", "2026-09-08")
    assert [on(date(2026, m, 15), *later) for m in (6, 10)] == [["XETA?"], ["XETA"]]
    between = ("XETA", "2015-05-04", "2026-08-01", "Terminated"), ("XETA", "2026-09-01", "", "New", "2026-09-02"), ("XETA", "2026-07-06", "", "Modified", "2026-09-10")
    assert on(SOLD, *between) == ["XETA?"]           # it ended before the second one began, but not before the third
    r = run(listed.read(shown(*later), READ), [trade()])
    assert r.sales[0].status == "doubtful" and "more than one first day for XETA" in asked(r)[0] and "If you know where it was sold" in asked(r)[0]
    assert run(listed.read(shown(*later, ("XETU", "2019-05-28")), READ), [trade()]).sales[0].status == "exempt"          # the other one lists it for sure, and both are tax-free
    assert run(listed.read(shown(*later, ("XETB", "2019-05-28")), READ), [trade()]).sales[0].status == "doubtful"


def test_a_cancelled_record_takes_the_older_ones_with_it():
    listing, cancelled = ("XETA", "2015-05-04", "", "Unchanged", "2020-01-02"), ("XETA", "", "", "Cancelled", "2026-03-01")
    assert on(SOLD, listing, cancelled) == on(SOLD, cancelled, listing) == [] and run(listed.read(shown(listing, cancelled), READ), [trade()]).totals["taxable_sales"] == 54
    assert on(SOLD, ("XETA", "", "", "Cancelled", "2020-01-02"), ("XETA", "2015-05-04", "", "New", "2020-01-03")) == ["XETA"]


def test_the_day_is_that_of_the_link_and_the_times_are_in_utc():
    old = listed.read(shown(("XETA", "2015-05-04"), day="2026-05-02"), READ)            # an answer to a link from May
    assert old[ONE]["read"] == "2026-05-02" and listed.on(old, ONE, ["XETA"], SOLD) is None and listed.read(shown(day="2027-05-02"), READ)[ONE]["read"] == str(READ)
    night = listed.read(shown(("XETA", "2026-06-10")).replace("2026-06-10T07:00", "2026-06-09T22:00"), READ)
    assert listed.on(night, ONE, ["XETA"], date(2026, 6, 9)) == {} and listed.on(night, ONE, ["XETA"], SOLD) == {"XETA": True}


def test_it_says_nothing_about_a_share_or_a_segment_that_wasnt_asked():
    register = listed.read(shown(("XETA", "2015-05-04"), mics=["XETA", "XETB"]), READ)
    assert listed.on(register, ONE, ["XETA"], SOLD) == {"XETA": True} and listed.on(register, TWO, ["XETA"], SOLD) is None
    assert listed.on(register, ONE, ["XETA", "MUND"], SOLD) is None and listed.on(register, ONE, [], SOLD) is None and listed.on({}, ONE, ["XETA"], SOLD) is None


def trade(day=SOLD, venue="IBIS", isin=ONE, got=100, sec_type="COMMON", n=0):
    return Trade("Interactive Brokers", "TST", "stock", day, day, venue, D(-1), D(got), "EUR", "s.pdf", isin, n, sec_type=sec_type)


def run(register, trades, answers=None, free=None):
    lots = [Lot("TST", date(2020, 1, 2), D(len(trades)), D(40 * len(trades)), "EUR", "old.pdf")]
    return Engine(load_rules(2026), Rates([]), answers, None, "cautious", None, free, register=register).run(Records(lots=lots, trades=trades))


def asked(result):
    return [q.text for q in result.questions if q.topic == "market"]


@pytest.mark.parametrize("records, status, rule, says", [
    ([("XETA", "2015-05-04"), ("XETU", "2019-05-28")], "exempt", "exempt_market", "XETA, XETU: Xetra regulated market. By ESMA's register, read on 2026-12-20"),
    ([("XETS", "2020-05-04")], "exempt", "growth_market", "XETS: Xetra Scale, growth market. By"),
    ([("XETA", "2015-05-04"), ("XETS", "2020-05-04")], "exempt", "exempt_market", "Xetra regulated market and Xetra Scale, growth market. By"),
    ([("XETB", "2015-05-04"), ("XETV", "2019-05-28")], "taxable", "taxable_market", "XETB, XETV: Xetra open market. By"),
    ([("XETA", "2015-05-04"), ("XETB", "2015-05-04")], "doubtful", "taxable_market", "listed it on both kinds, tax-free on XETA and taxed on XETB"),
    ([], "doubtful", "taxable_market", "listed it on none of the segments that the app knows")])
def test_a_sale_is_decided_by_all_segments_that_listed_it(records, status, rule, says):
    """100 - 40 = 60, less 10% for costs is 54, and 10% of that 5.40."""
    r = run(listed.read(shown(*records), READ), [trade()])
    sale, = r.sales
    assert (sale.status, r.totals["taxable_sales"], r.totals["tax"]) == (status, 0 if status == "exempt" else 54, 0 if status == "exempt" else D("5.40"))
    assert says in sale.reason and (rule in sale.decisions or status == "doubtful")
    assert len(asked(r)) == (status == "doubtful") and not any("open ESMA's register" in q for q in asked(r))
    if status == "doubtful":
        assert ("If you know where it was sold" if records else "Check the ISIN and the market") in asked(r)[0]


def test_two_sales_of_one_share_can_differ():
    """It moved from the open market to the regulated one on 10 June. Only the gain of the first sale, 60, is taxed."""
    register = listed.read(shown(("XETB", "2015-05-04", "2026-06-09", "Terminated"), ("XETA", "2026-06-10")), READ)
    r = run(register, [trade(date(2026, 6, 9)), trade(got=500, n=1)])
    assert [s.status for s in r.sales] == ["taxable", "exempt"] and r.totals["taxable_sales"] == 54 and not asked(r)


def test_the_register_frees_only_shares_and_funds():
    r = run(listed.read(shown(("XETA", "2015-05-04")), READ), [trade(sec_type="ETC")])
    assert r.sales[0].status == "doubtful" and "type ETC" in r.sales[0].reason and r.totals["taxable_sales"] == 54
    assert asked(run({}, [trade(sec_type="ETC")]))[0].endswith("can be exempt. Counted as taxable.")            # nothing to look up


def test_a_segment_that_you_picked_has_to_be_in_the_register():
    both, xeta = (listed.read(shown(*x), READ) for x in ([("XETA", "2015-05-04"), ("XETB", "2015-05-04")], [("XETA", "2015-05-04")]))
    pick = lambda register, mic: run(register, [trade()], {(ONE, "IBIS"): mic})
    assert [pick(both, m).sales[0].status for m in ("XETA", "XETB", "")] == ["exempt", "taxable", "doubtful"]
    wrong = pick(xeta, "XETB")
    assert wrong.sales[0].status == "doubtful" and "You picked XETB, but on the day of the sale ESMA's register listed it on XETA" in asked(wrong)[0]


def test_what_is_missing_is_said():
    """Without an ISIN there is nothing to look up. A sale after the register was read has to be looked up again."""
    assert "Enter its ISIN first" in asked(run({}, [trade(isin="")]))[0] and "open ESMA's register" in asked(run({}, [trade()]))[0]
    register = listed.read(shown(("XETA", "2015-05-04")), READ)
    r = run(register, [trade(), trade(date(2026, 12, 28), n=1)])
    assert [s.status for s in r.sales] == ["exempt", "doubtful"] and "From 7 days after the sale, open ESMA's register" in asked(r)[0]


def test_rights_are_not_tax_free_where_the_register_shows_only_a_taxed_segment():
    sale = trade(sec_type="RIGHT")
    kinds = {mic: run(listed.read(shown((mic, "2020-05-04")), READ), [sale], free={sale_id(sale): ("rights", "the confirmation")}).sales[0].status for mic in ("XETA", "XETB")}
    assert kinds["XETA"] == "exempt" and kinds["XETB"] != "exempt"


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.Case, "today", READ)
    (tmp_path / "profile.toml").write_text("year = 2026\nemployment = {}\n")
    c = cli.load(tmp_path, tmp_path / "profile.toml")
    c.records.lots += [Lot("TST", date(2020, 1, 2), D(2), D(80), "EUR", "s"), Lot("OTH", date(2020, 1, 2), D(1), D(10), "EUR", "s"), Lot("USA", date(2020, 1, 2), D(1), D(10), "EUR", "s")]
    c.records.trades += [trade(), trade(venue="GETTEX", n=1), Trade("Interactive Brokers", "OTH", "stock", SOLD, SOLD, "IBIS", D(-1), D(30), "EUR", "s", TWO, 2, sec_type="COMMON"),
                         Trade("Interactive Brokers", "USA", "stock", SOLD, SOLD, "EUDARK", D(-1), D(30), "EUR", "s", "US0000TEST01", 3, sec_type="COMMON")]
    c.records.key = Securities(c.records)
    return c


def test_one_link_and_one_paste_settle_all_of_them(case, tmp_path):
    """Gains of 60 on Xetra, 60 on gettex, 20 and 20. On gettex and for the last one, whose market nobody can look up, the tax stays: 80, less 10% is 72."""
    page = lambda: screen.page(case, case.draft(), tmp_path / "out")
    use = lambda text: screen.apply(case, tmp_path / "out", {"action": ["register"], "value": [text]})
    link, = re.findall(r"href='(https://registers\.esma[^']+)' target=_blank rel='noopener noreferrer'>Open ESMA's register for these 2 shares</a>", page())
    query = parse_qs(urlsplit(link.replace("&amp;", "&")).query)
    assert query["q"] == [f"isin:({ONE} OR {TWO})"] and {*query["fq"][0].partition("}")[2].upper().split(",")} == {*segments("IBIS"), *segments("GETTEX")}
    mics = [*segments("IBIS"), *segments("GETTEX")]
    for wrong in ("504 Gateway Time-out", shown(isins=("DE000TEST009",), mics=mics)):
        with pytest.raises(ValueError):
            use(wrong)
    assert not case.review["register"] and not case.saved.exists() and case.draft().totals["taxable_sales"] == 144          # 160 less 10%
    said = use(shown(("XETA", "2015-05-04"), ("MUND", "2014-07-04"), ("XETA", "2016-03-01", "", "Unchanged", "2021-01-02", TWO), isins=(ONE, TWO), mics=mics))
    r = case.draft()
    assert "read for 2 shares" in said and [s.status for s in r.sales] == ["exempt", "taxable", "exempt", "doubtful"] and r.totals["taxable_sales"] == 72
    assert "What the register shows" not in page() and "EUDARK" in asked(r)[0] and "tax-free <small>DE000TEST001. ESMA: XETA</small>" in page()
    again = cli.load(tmp_path, tmp_path / "profile.toml")
    assert again.review["register"] == case.review["register"] and again.engine.register[ONE]["read"] == "2026-12-20"


def test_one_share_that_you_settled_by_hand_isnt_asked_about(case, tmp_path):
    screen.apply(case, tmp_path / "out", {"action": ["segment"], "isin": [TWO], "venue": ["IBIS"], "value": ["XETA"]})
    html = screen.page(case, case.draft(), tmp_path / "out")
    assert "Open ESMA's register for this share</a>" in html and TWO not in re.search(r"href='(https://registers\.esma[^']+)'", html)[1]


def test_a_sale_that_is_too_new_isnt_in_the_link_yet(case, tmp_path):
    trades = case.records.trades
    trades[1:3] = replace(trades[1], sec_type="ETC"), replace(trades[2], traded=date(2026, 12, 14), settled=date(2026, 12, 14))
    html = screen.page(case, case.draft(), tmp_path / "out")
    assert "Open ESMA's register for this share</a>" in html and TWO not in re.search(r"href='(https://registers\.esma[^']+)'", html)[1]
    trades[0] = replace(trades[0], sec_type="ETC")           # no market makes this type tax-free
    assert "registers.esma" not in screen.page(case, case.draft(), tmp_path / "out")
