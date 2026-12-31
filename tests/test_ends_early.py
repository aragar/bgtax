"""A statement that ends before the year does counts only if the person says so, and a file that nobody has can be left out. Invented data only."""
import json
import re
from datetime import date, datetime

import openpyxl
import pytest

import samples
from bgtax import cli, readback, web
from bgtax.readers.pdf import UnreadableStatement
from test_ibkr_csv import CSV, REPORT
from test_page import FILES, files, fits, pdf, put, state, tab  # noqa: F401
from test_profit_loss import END, MARCH, START

LAST = {"31.12.2026": "30.11.2026", "2026-12-31": "2026-11-30", "31/12/2026": "30/11/2026", "12/31/2026": "11/30/2026", "31 Dec 2026": "30 Nov 2026", "December 31, 2026": "November 30, 2026", "December 30, 2026": "November 30, 2026"}
WHOLE = [name for name, _, refused in samples.layouts() if not refused and name.split("/")[0] in cli.EARLY]


def early(text):
    """The same statement, with every last day of the year a month earlier."""
    for last, new in LAST.items():
        text = text.replace(last, new).replace("".join(c * 2 for c in last), "".join(c * 2 for c in new))          # some reports print every letter twice
    return text


def ends(kind, text):
    return readback.missing(kind, text, 2026)


@pytest.mark.parametrize("name", WHOLE)
def test_every_kind_counts_as_far_as_it_goes_if_the_person_agrees(name):
    kind, whole = name.split("/")[0], samples.text(name)
    text = early(whole)
    if not ends(kind, text):
        assert re.search(r"Tax report for the year ended|31 Jan 2027|End Date,15/01/2027", whole), "only a report without a period, or one that ends later, has no early end"
        return
    with pytest.raises(UnreadableStatement):
        cli.READERS[kind](text, 2026, "s")
    r, full = cli.READERS[kind](text, 2026, "s", partial=True), cli.READERS[kind](whole, 2026, "s")
    assert (r.income, r.gains, r.dividends, len(r.trades)) == (full.income, full.gains, full.dividends, len(full.trades))
    assert not r.lists_owned and not any("31 December" in q.text and "You held" in q.text for q in r.questions)          # it can't say what was owned when the year ended
    same = cli.READERS[kind](whole, 2026, "s", partial=True)
    assert same == full                                                          # the yes changes nothing in a whole year


def test_all_kinds_are_tried():
    assert {name.split("/")[0] for name in WHOLE if ends(name.split("/")[0], early(samples.text(name)))} == cli.EARLY


@pytest.mark.parametrize("kind, sample, change", [
    ("iuvo", "02-older", ("2026-01-01", "2026-02-01")), ("iuvo", "02-older", ("2026-11-30", "2027-11-30")), ("lendermarket", "02-older", ("1.01.2026", "1.02.2026")),
    ("peerberry", "01-income", ("2026-01-01", "2025-01-01")), ("crowdestor", "02-first", ("to 30/11/2026", "to 30/11/2027")), ("robocash", "03-income-statement", ("01.01.2026", "01.02.2026")),
    ("revolut-flexible-cash", "01-one-currency", ("30 Nov 2026", "30 Nov 2027")), ("revolut-securities", "01-several-years", ("30 Nov 2026", "30 Nov 2025")),
    ("ibkr-activity", "", ("January 1, 2026", "February 1, 2026")), ("ibkr-trades", "", ("January 1, 2026", "February 1, 2026"))])
def test_a_yes_is_only_about_the_end(kind, sample, change):
    """A statement that starts late or belongs to another year is refused as before."""
    text = early(samples.text(f"{kind}/{sample}") if sample else FILES[{"ibkr-activity": "activity.pdf", "ibkr-trades": "trades.pdf"}[kind]].replace("2025", "2026"))
    text = re.sub(r"January 2, 2026(?= - )", "January 1, 2026", text)
    cli.READERS[kind](text, 2026, "s", partial=True)
    assert change[0] in text
    with pytest.raises(UnreadableStatement):
        cli.READERS[kind](text.replace(*change), 2026, "s", partial=True)


OLD = {n: early(t.replace("2025", "2026")).replace("2026", "2025") for n, t in FILES.items()}


def visit(tmp_path, *names):
    s = web.Session(tmp_path)
    return s, {n: s.add(n, pdf(OLD[n])) for n in names}


def test_the_page_counts_it_after_a_yes(tmp_path):
    s, found = visit(tmp_path, "activity.pdf", "trades.pdf")
    kinds = json.dumps({n: f["type"] for n, f in found.items()})
    before = s.check(kinds, 2025)
    assert all(c["early"] and "card" not in c for c in before.values())
    after = s.check(kinds, 2025, '["activity.pdf"]')
    assert after["activity.pdf"]["card"]["last"] == "2025-11-30" and after["activity.pdf"]["notes"][0].startswith("It ends on 30 Nov 2025") and after["trades.pdf"]["early"]
    used = {"used": ["ibkr"]}
    refused = s.draft(json.dumps(state({n: f | {"type": None, "kind": f["type"], "why": before[n]["why"]} for n, f in found.items()}, **used)))["html"]
    assert "activity.pdf: It ends on 30 Nov 2025" in refused and "is missing" not in refused          # one question about each file, not two
    counted = s.draft(json.dumps(state({n: f | {"partial": True} for n, f in found.items()}, **used)))
    assert counted["html"].count("1 Dec 2025 to 31 Dec 2025 are missing. Download one that covers the whole year") == 2 and "not_recognised" not in counted["html"]
    whole = web.Session(tmp_path / "whole")
    s.case.draft()
    whole.draft(json.dumps(state({n: whole.add(n, pdf(FILES[n])) for n in found}, **used)))
    assert s.case.draft().totals == whole.case.draft().totals


def test_the_installed_app_takes_the_same_yes(tmp_path):
    (tmp_path / "i.pdf").write_bytes(pdf(OLD["iuvo.pdf"]))
    profile = 'year = 2025\nemployment = {}\n[[documents]]\ntype = "iuvo"\nfile = "i.pdf"\n'
    (tmp_path / "profile.toml").write_text(profile)
    with pytest.raises(UnreadableStatement, match="whole of 2025"):
        cli.load(tmp_path, tmp_path / "profile.toml")
    (tmp_path / "profile.toml").write_text(profile + "partial = true\n")
    result = cli.load(tmp_path, tmp_path / "profile.toml").draft()
    assert result.totals["due"] > 0 and [q.topic for q in result.questions if "It ends on 30 Nov 2025" in q.text] == ["missing days"]


def test_going_on_without_a_file(tmp_path):
    s, _ = visit(tmp_path)
    found = {"trades.pdf": s.add("trades.pdf", pdf(FILES["trades.pdf"]))}
    ask = lambda **more: s.draft(json.dumps(state(found, used=["ibkr"], **more)))
    gone = "the Activity Statement for 2025 is missing"
    first = ask()
    assert gone in first["html"] and first["without"] == []
    then = ask(without=["ibkr-activity"])
    assert then["without"] == ["ibkr-activity"] and then["left"] == first["left"] - 1 and "You went on without it" in then["html"]
    q = next(q for q in s.case.more if gone in q.text)
    assert s.act(json.dumps({"action": "reopen", "id": q.id}))["without"] == []                   # opened again on the tax step, so the files step asks again too
    assert s.act(json.dumps({"action": "settle", "id": q.id, "note": "none"}))["without"] == ["ibkr-activity"]
    assert ask(without=["ibkr-trades", "no such file"])["without"] == []


def test_a_file_is_suggested_only_if_it_helps(tmp_path):
    s = web.Session(tmp_path)
    for name, text, wants in (("a.pdf", START + END, []), ("b.pdf", START + MARCH + END, ["revolut-profit-loss"])):
        kind = s.add(name, pdf(text))["type"]
        assert s.check(json.dumps({name: kind}), 2026)[name]["wants"] == wants
    kind = s.add("c.csv", CSV.encode())["type"]
    assert s.check(json.dumps({"c.csv": kind}), 2026)["c.csv"]["wants"] == ["ibkr-trades"]


def test_on_the_page(tab):  # noqa: F811
    tab.get_by_label("Income year").select_option("2025")
    needed = tab.locator("#needed")
    tab.locator("#statements").set_input_files([{"name": "activity.pdf", "mimeType": "application/pdf", "buffer": pdf(OLD["activity.pdf"])}])
    yes = needed.get_by_role("button", name="Count it anyway")
    yes.wait_for(timeout=90000)
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    assert needed.get_by_text("Not counted", exact=True).count() == 1 and needed.get_by_text("Missing", exact=True).count() == 1 and fits(tab)        # the trades
    yes.click()
    needed.locator("details.read").wait_for(timeout=60000)
    needed.locator("details.read > summary:focus").wait_for(timeout=60000)          # the button is gone, so the keyboard goes on from the card
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    assert yes.count() == 0 and needed.get_by_text("Ends early", exact=True).is_visible() and not needed.get_by_text("It ends on 30 Nov 2025").is_visible()        # it isn't asked again
    needed.locator("details.read > summary").click()
    assert needed.get_by_text("It ends on 30 Nov 2025").is_visible()
    needed.get_by_role("button", name="Go on without it").click()
    assert needed.get_by_text("Missing", exact=True).count() == 0 and needed.get_by_text("Left out of the tax.").is_visible() and fits(tab)
    needed.get_by_role("button", name="Undo").click()
    assert needed.get_by_text("Missing", exact=True).count() == 1
    needed.get_by_role("button", name="Go on without it").click()
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.locator("#result h1").wait_for(timeout=60000)
    assert "Files still missing" not in tab.locator("#result").inner_text()
    tab.get_by_role("button", name="Files", exact=True).click()
    tab.get_by_label("Income year").select_option("2026")                       # the yes was about 2025
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    tab.get_by_label("Income year").select_option("2025")
    yes.wait_for(timeout=60000)
    assert needed.get_by_text("Missing", exact=True).count() == 1 and not tab.errors


def case(tmp_path, *documents, year=2025, **more):
    """documents: (file, type, text, agreed)"""
    folder = tmp_path / "in"
    folder.mkdir(exist_ok=True)
    for name, _, text, _ in documents:
        (folder / name).write_bytes(pdf(text) if name.endswith(".pdf") else text.encode())
    return cli.open_case(folder, {"year": year, "employment": {}, "documents": [{"file": n, "type": k} | ({"partial": True} if agreed else {}) for n, k, _, agreed in documents]} | more, folder)


def missing_days(c):
    return [(q.source, q.text) for q in c.draft().questions if q.topic == "missing days"]


ACCOUNT = "Account U001\n"


def test_shares_of_a_partial_file_are_not_those_of_31_december(tmp_path):
    c = case(tmp_path, ("a.pdf", "ibkr-activity", OLD["activity.pdf"], True), ("t.pdf", "ibkr-trades", FILES["trades.pdf"], False))
    assert [source for source, _ in missing_days(c)] == ["a.pdf"] and "isn't the one of 31 December" in missing_days(c)[0][1]
    assert [q.lacks for q in c.draft().questions if q.topic == "missing days"] == ["What you bought or sold after 30.11.2025, the last day of a.pdf. Correct Part I by hand."]
    assert c.held != "31 December" and str(c.until) == "2025-11-30"
    folder, _ = c.write(tmp_path / "out")
    assert [p.name for p in folder.glob("Покупки*")] == ["Покупки за 2026 до 2025-11-30.csv"]
    later = cli.open_case(tmp_path / "in", {"year": 2026, "employment": {}, "earlier": [str(folder)]}, tmp_path / "in")
    assert any("was made from a statement that ends on 2025-11-30" in q.text for q in later.draft().questions)
    whole = case(tmp_path, ("a.pdf", "ibkr-activity", FILES["activity.pdf"], False), ("t.pdf", "ibkr-trades", FILES["trades.pdf"], False))
    assert whole.held == "31 December" and not missing_days(whole)
    whole.write(tmp_path / "out", replace=True)
    later = cli.open_case(tmp_path / "in", {"year": 2026, "employment": {}, "earlier": [str(folder)]}, tmp_path / "in")
    assert not any("was made from a statement that ends" in q.text for q in later.draft().questions)              # the file of the whole year is there now


@pytest.mark.parametrize("account, ends_early, pdf_too, lacks", [("", False, False, False), ("Account U0001\n", False, False, False), ("Account U0009\n", False, False, True), ("", True, False, True), ("", False, True, True), ("Account U0001\n", False, True, False)],
                         ids=["no number", "same account", "another account", "the CSV ends early too", "no number, and the PDF of a second account has no trades", "same account, and the PDF of a second one"])
def test_a_trade_report_that_ends_early_next_to_a_csv(tmp_path, account, ends_early, pdf_too, lacks):
    """The CSV of the whole year has the same trades as the report up to 30 November. So nothing was traded after that, and the list is the one of 31 December."""
    report, table = early(REPORT).replace("\n", f"\n{account}", 1).replace("2026", "2025"), (early(CSV) if ends_early else CSV).replace("2026", "2025")
    second = [("a.pdf", "ibkr-activity", FILES["activity.pdf"].replace("\n", "\nAccount U0077\n", 1), False)] * pdf_too
    c = case(tmp_path, ("t.pdf", "ibkr-trades", report, True), ("b.csv", "ibkr-csv", table, ends_early), *second)
    asked = next(q for q in c.draft().questions if q.topic == "missing days" and q.source == "t.pdf")
    assert [bool(asked.lacks), "isn't the one of 31 December" in asked.text, c.until is not None] == [lacks] * 3


def test_a_partial_statement_says_nothing_about_the_next_year(tmp_path):
    (tmp_path / "a.pdf").write_bytes(pdf(OLD["activity.pdf"]))
    with pytest.raises(UnreadableStatement, match="a.pdf: It ends on 30 Nov 2025"):
        cli.open_case(tmp_path, {"year": 2026, "earlier_documents": [{"file": "a.pdf", "type": "ibkr-activity", "year": 2025, "partial": True}]}, tmp_path)


def test_a_newer_file_answers_the_missing_days(tmp_path):
    """The older statement shows the same as the newer one, so both count once."""
    old, whole = ACCOUNT + OLD["trades.pdf"], ACCOUNT + FILES["trades.pdf"]
    october = re.sub("November 30", "October 31", old)
    for documents, asked in (((("a.pdf", old, True), ("b.pdf", whole, False)), []), ((("b.pdf", whole, False), ("a.pdf", old, True)), []), ((("a.pdf", old, True), ("b.pdf", october, True)), ["a.pdf"])):
        c = case(tmp_path, *((n, "ibkr-trades", text, agreed) for n, text, agreed in documents))
        assert [source for source, _ in missing_days(c)] == asked
        assert c.draft().totals == case(tmp_path, ("b.pdf", "ibkr-trades", whole, False)).draft().totals


def test_halves_of_a_year_are_never_added_up(tmp_path):
    """A file that starts later in the year is refused, or asks from when on the account was used. Two that differ stop with a reason, so nothing counts twice."""
    first = samples.text("revolut-flexible-cash/01-one-currency").replace("2026", "2025").replace("31 Dec 2025", "30 Jun 2025")
    numbered = "Account Number A1\n"
    for start in ("1 Jul 2025", "1 Jun 2025"):              # one after the other, and overlapping
        second = first.replace("1 Jan 2025", start).replace("30 Jun 2025", "31 Dec 2025")
        second = re.sub(r"(Total Earned Interest\D*)(\d)", r"\g<1>9\2", second)
        with pytest.raises(UnreadableStatement, match="same account and year, but they don't show the same. Keep only the one that covers the whole year"):
            case(tmp_path, ("a.pdf", "revolut-flexible-cash", numbered + first, True), ("b.pdf", "revolut-flexible-cash", numbered + second, False))
    half = FILES["trades.pdf"].replace("January 2, 2025", "July 1, 2025").replace("January 1, 2025", "July 1, 2025")
    with pytest.raises(UnreadableStatement, match="whole of 2025"):
        case(tmp_path, ("b.pdf", "ibkr-trades", half, True))


@pytest.mark.parametrize("name, less", [("peerberry/01-income", ("1 200.50", "600.50")), ("lendermarket/02-older", ("1 100.00", "600.00")), ("bondora/01-go-and-grow", ("7.00€", "3.00€"))])
def test_a_half_next_to_the_whole_year_is_refused(tmp_path, name, less):
    """No account number and only totals: nobody can tell if the half is in the other file."""
    kind, whole = name.split("/")[0], samples.text(name)
    half = early(whole).replace(*less)
    documents = [("a.pdf", kind, whole.replace("2026", "2025"), False), ("b.pdf", kind, half.replace("2026", "2025"), True)]
    for order in (1, -1):
        with pytest.raises(UnreadableStatement, match="end on different days, and one can be a part of the other"):
            case(tmp_path, *documents[::order])
    case(tmp_path, documents[1])


def test_two_reports_that_end_on_different_days_are_asked_about(tmp_path):
    """Without an account number, other trades can mean two accounts or two versions of one."""
    text = re.sub(r"(?m)^Account U.*\n", "", OLD["trades.pdf"])
    c = case(tmp_path, ("a.pdf", "ibkr-trades", text.replace("2025-03-02", "2025-03-03"), True), ("b.pdf", "ibkr-trades", re.sub(r"(?m)^Account U.*\n", "", FILES["trades.pdf"]), False))
    assert [q.topic for q in c.draft().questions if "two accounts" in q.text] == ["two accounts"]


def test_a_day_can_have_a_zero_in_front():
    text = FILES["trades.pdf"].replace("January 1, 2025", "January 01, 2025").replace("January 2, 2025", "January 02, 2025")
    assert " 0" in re.search(r"January \S+", text)[0]
    cli.READERS["ibkr-trades"](text, 2025, "s")


def revolut(last="31 Dec 2025", rows=""):
    return (START + MARCH + END).replace("2026", "2025").replace("31 Dec 2025", last) + rows


def test_an_early_revolut_statement_lists_what_was_owned_then(tmp_path):
    c = case(tmp_path, ("r.pdf", "revolut-securities", revolut("30 Nov 2025"), True))
    whole = case(tmp_path, ("r.pdf", "revolut-securities", revolut(), False))
    assert c.held == "30 Nov 2025" and [(h["symbol"], h["quantity"]) for h in c.draft().holdings] == [(h["symbol"], h["quantity"]) for h in whole.draft().holdings] != []
    assert not c.records.lists_owned and whole.records.lists_owned


def test_an_early_pdf_and_the_excel_of_the_whole_year(tmp_path):
    """Later rows never make the Excel look like another account."""
    from test_revolut_excel import ONE, SAME
    old = lambda text: text.replace("2026", "2025")
    part = "\n".join(line for line in old(SAME).splitlines() if not re.match(r"\d\d (Jun|Jul|Aug|Sep|Oct|Nov|Dec) 2025 \d", line)).replace("31 Dec 2025", "31 May 2025") + "\n"
    more = old(ONE) + "".join(f"2025-{m:02d}-10T14:30:00.000Z,TSTB,BUY - MARKET,1,$40.00,$40,USD,1.25\n" for m in range(8, 12))
    for rows in (old(ONE), more):
        with pytest.raises(UnreadableStatement, match="r.pdf ends before t.csv"):
            case(tmp_path, ("r.pdf", "revolut-securities", part, True), ("t.csv", "revolut-excel", rows, False))


@pytest.mark.parametrize("kind, sample, last, says", [("lendermarket", "02-older", ("31.12.2026", "30/11/2026"), "30 Nov 2026"), ("peerberry", "01-income", ("2026-12-31", "30/11/2026"), "30 Nov 2026"),
                                                    ("crowdestor", "02-first", ("31/12/2026", "11/30/2026"), "30 Nov 2026"), ("crowdestor", "02-first", ("31/12/2026", "05/06/2026"), "5 Jun 2026")])
def test_the_card_and_the_reader_see_the_same_day(kind, sample, last, says):
    text = samples.text(f"{kind}/{sample}").replace(*last, 1)
    cli.READERS[kind](text, 2026, "s", partial=True)
    assert readback.missing(kind, text, 2026).startswith(f"It ends on {says}")


def test_only_the_newest_list_stays(tmp_path):
    whole = [("a.pdf", "ibkr-activity", FILES["activity.pdf"], False), ("t.pdf", "ibkr-trades", FILES["trades.pdf"], False)]
    part = [("a.pdf", "ibkr-activity", OLD["activity.pdf"], True), whole[1]]
    folder, _ = case(tmp_path, *whole).write(tmp_path / "out")
    c = case(tmp_path, *part)
    with pytest.raises(FileExistsError):
        c.write(tmp_path / "out")
    c.write(tmp_path / "out", replace=True)
    assert [p.name for p in folder.glob("Покупки*")] == ["Покупки за 2026 до 2025-11-30.csv"]
    assert "до 30.11.2025" in openpyxl.load_workbook(folder / "Притежавани Акции и Дялове 2025.xlsx").active["B2"].value


def test_partial_is_true_or_false_and_only_where_it_means_something(tmp_path):
    for kind, says in (("iuvo", "true or false"), ("mintos", "not for the type mintos")):
        with pytest.raises(ValueError, match=says):
            cli.read({"type": kind, "partial": "yes" if kind == "iuvo" else True}, tmp_path / "x.pdf", 2025, "x.pdf")


def test_a_draft_before_the_year_is_over_takes_the_newest_rate(tmp_path, monkeypatch):
    """Interest without a day counts on 31 December, which has no rate yet."""
    monkeypatch.setattr(cli, "now", lambda: datetime(2026, 11, 30))
    text = early(FILES["activity.pdf"].replace("2025", "2026"))
    assert "Broker Interest" in text or "Interest" in text
    monkeypatch.setattr(cli.Rates, "official", classmethod(lambda cls, whole=cli.Rates.official: upto(whole(), date(2026, 11, 27))))
    c = case(tmp_path, ("a.pdf", "ibkr-activity", text, True), year=2026)
    assert c.mark == "preliminary" and c.draft().totals["due"] >= 0 and not missing_days(c)
    monkeypatch.setattr(cli, "now", lambda: datetime(2027, 1, 10))
    with pytest.raises(cli.MissingRate):
        case(tmp_path, ("a.pdf", "ibkr-activity", text, True), year=2026).draft()


def upto(rates, day):
    rates.eur, rates.until = {k: v for k, v in rates.eur.items() if k[1] <= day}, day
    return rates


def test_no_day_that_does_not_exist():
    text = FILES["activity.pdf"].replace("December 31, 2025", "November 31, 2025")
    with pytest.raises(UnreadableStatement):
        cli.READERS["ibkr-activity"](text, 2025, "s", partial=True)
