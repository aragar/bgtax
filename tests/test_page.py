"""The web page: the same draft as the installed app, and nothing sent anywhere. Invented data only."""
import functools
import http.server
import io
import json
import os
import re
import threading
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

import pdfs
import samples
from bgtax import cli, example, recognise, screen, web, words
from bgtax.engine import segments
from bgtax.rates import Rates
from tools import build_page
from test_readers import ACTIVITY, IUVO, MINTOS, TRADES

BONDORA = "Report 01/01/2026 - 12/31/2026\nGo & Grow 0€ 0€ 0€ 5.00€ 7.00€ 5.00€\nBonus income received on Bondora account* 0€\n"
FILES = {"trades.pdf": "Interactive Brokers\nTrade Confirmation Report\n" + TRADES, "activity.pdf": "Interactive Brokers\nActivity Statement\n" + ACTIVITY,
         "iuvo.pdf": IUVO + "\ngenerated on iuvo\n", "bondora.pdf": BONDORA, "other.pdf": "A letter about something else, with enough words to be read.\n"}
FILES = {n: t.replace("2026", "2025") for n, t in FILES.items()}      # the app comes with every exchange rate of 2025


def pdf(text):
    """A plain PDF with these lines, one under the other."""
    pages = [text.splitlines()[i:i + 60] for i in range(0, len(text.splitlines()), 60)]
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Count %d/Kids[%s]>>" % (len(pages), b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(len(pages)))),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
    for i, lines in enumerate(pages):
        body = b"BT /F1 6 Tf 20 800 Td 12 TL " + b"".join(b"(%s) Tj T* " % x.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") for x in lines) + b"ET"
        objects += [b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 900 840]/Resources<</Font<</F1 3 0 R>>>>/Contents %d 0 R>>" % (5 + 2 * i), b"<</Length %d>>stream\n%s\nendstream" % (len(body), body)]
    out, places = b"%PDF-1.4\n", []
    for n, o in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, o)
    start = len(out)
    return out + b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places) + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, start)


def state(files=None, **more):
    return {"year": 2025, "used": ["ibkr", "iuvo", "bondora"], "files": files or {}, "salary": {}, "purchases": [], "income": [], "isins": [], "review": {}} | more


@pytest.fixture
def session(tmp_path):
    s = web.Session(tmp_path)
    s.files = {n: s.add(n, pdf(t)) for n, t in FILES.items()}
    return s


CERTIFICATE = samples.text("certificate/02-another-employer").splitlines()
BOUGHT = [{"symbol": "TST", "acquired": "2022-06-15", "quantity": "3", "cost": "12", "currency": "EUR"}]


def test_every_statement_is_recognised(session):
    assert [f["type"] for f in session.files.values()] == ["ibkr-trades", "ibkr-activity", "iuvo", "bondora", None]
    assert recognise.kind(IUVO + "\ngenerated on iuvo\n" + BONDORA) is None      # two at once is not a guess
    assert recognise.kind("Mintos Marketplace\n" + MINTOS) == "mintos"
    assert "can't be opened" in session.add("x.pdf", b"%PDF-1.4 cut short")["why"] and "Not a PDF" in session.add("x.pdf", b"not a pdf")["why"]


def test_same_draft_as_the_installed_app(session, tmp_path):
    session.draft(json.dumps(state(session.files, purchases=BOUGHT, used=["ibkr", "iuvo", "bondora", "salary"], salary={"taxable": 1000, "tax_withheld": "100"})))
    folder = tmp_path / "in"
    (folder / "p.csv").write_text("symbol,acquired,quantity,cost,currency,source\nTST,2022-06-15,3,12,EUR,entered by you\n")
    (folder / "profile.toml").write_text('year = 2025\nopening_purchases = "p.csv"\nemployment = {taxable = "1000", tax_withheld = "100"}\n' + "".join(
        f'[[documents]]\ntype = "{f["type"]}"\nfile = "{n}"\n' for n, f in session.files.items() if f["type"]))
    app = cli.load(folder, folder / "profile.toml").draft()
    here = session.case.draft()
    assert here.totals == app.totals and here.totals["employment"] == 1000 and here.dividends == app.dividends
    assert {q.id for q in app.questions} <= {q.id for q in here.questions}


def test_tax_reliefs(session, tmp_path):
    """400 of tax. A relief of 1,500 takes 150 off it, and paying without cash 1% of the 250 that are left."""
    draft = lambda **more: session.draft(json.dumps(state(used=["salary"], salary={"taxable": 4000}, **more)))["html"]
    asked = draft()
    assert "No tax reliefs are entered" in asked and "enter their sum from Appendix 10 by hand, also if" in asked and "data-step=extra>Add reliefs" in asked and "profile" not in asked
    assert "No tax reliefs are entered" in draft(reliefs=[])
    only = draft(reliefs={"without_cash": True, "amount": " "})
    assert "Only the relief for paying without cash is entered, so the draft has no other" in only and "No tax reliefs" not in only and "−4.00" in only
    assert "No tax reliefs" not in draft(reliefs={"none": True, "amount": "7", "without_cash": True}) and session.case.draft().totals["left_to_pay"] == 400
    entered = {"amount": "1500", "without_cash": True}
    html, t = draft(reliefs=entered), session.case.draft().totals
    assert (t["tax"], t["without_cash"], t["left_to_pay"]) == (250, Decimal("2.50"), Decimal("247.50")) and "No tax reliefs" not in html
    assert "1,500.00 is not taxed" in html and "−150.00" in html and "−2.50" in html and "Rounding" in html
    assert "4,000.00 is not taxed" in draft(reliefs={"amount": "5000"}) and session.case.draft().totals["tax"] == 0
    folder = zipfile.ZipFile(io.BytesIO(session.zip(json.dumps(state(used=["salary"], salary={"taxable": 4000}, reliefs=entered)))))
    assert json.loads(folder.read(next(n for n in folder.namelist() if n.endswith(".json") and "Отговори" in n)))["reliefs"] == entered
    assert "Tax reliefs: enter an amount" in json.loads(web.call(session, "draft", json.dumps(state(reliefs={"amount": "-1"}))))["error"]


def test_your_own_health_insurance(session, tmp_path):
    """Other income of 1,000 less 30 and 50 of contributions: 92 of tax instead of 100. The 7 on sales take nothing off, because there are no sales."""
    mine = lambda **more: json.dumps(state(year=2026, used=[], income=[{"platform": "P2P", "code": "603", "amount": "1000", "currency": "EUR"}], reliefs={"none": True}, **more))
    draft = lambda **more: session.draft(mine(**more))["html"]
    entered = {"income_advance": "30", "income_final": 50, "sales_advance": "", "sales_final": " "}
    before, after = draft(), draft(health=entered)
    assert session.case.draft().totals["tax"] == 92 and "Your own health contributions" in after and "80.00 is not taxed" in after and "Your own health contributions" not in before
    folder = zipfile.ZipFile(io.BytesIO(session.zip(mine(health=entered))))
    assert json.loads(folder.read(next(n for n in folder.namelist() if n.endswith(".json") and "Отговори" in n)))["health"] == entered
    more = draft(health=entered | {"sales_final": "7"})
    assert "Your own health insurance</h3>" in more and "You entered 7.00 EUR" in more and "data-step=extra>Check what you entered" in more
    assert "Your own health insurance: enter an amount" in json.loads(web.call(session, "draft", mine(health={"sales_final": "-1"})))["error"]


@pytest.mark.parametrize("written, asks", [("", True), ("[reliefs]\npaid_without_cash = true\n", True), ('[reliefs]\namount = "0"\n', False), ("[reliefs]\namount = 3067.75\n", False)])
def test_the_installed_app_asks_for_reliefs_too(tmp_path, written, asks):
    (tmp_path / "profile.toml").write_text("year = 2025\n" + written)
    assert ("reliefs" in [q.topic for q in cli.load(tmp_path, tmp_path / "profile.toml").draft().questions]) == asks


@pytest.mark.parametrize("wrong", ["[reliefs]\namount = -5\n", '[reliefs]\namount = "5,000"\n', "[reliefs]\namount = nan\n", "[reliefs]\namount = inf\n", "[reliefs]\nchildren = 5000\n",
                                   '[reliefs]\namount = 0\npaid_without_cash = "yes"\n', "reliefs = 5000\n", 'reliefs = ""\n', "reliefs = []\n"])
def test_a_relief_that_is_not_clear_is_refused(tmp_path, wrong):
    (tmp_path / "profile.toml").write_text("year = 2025\n" + wrong)
    with pytest.raises(ValueError, match="Under .reliefs., write amount"):
        cli.load(tmp_path, tmp_path / "profile.toml")


def test_a_payout_of_an_employee_plan(session, tmp_path):
    """10 of 22 units that cost 1220 are paid out for 650: 554.55 of that is what they cost, so 95.45 EUR or 186.69 BGN are left."""
    units = [{"symbol": "AMUNDI", "acquired": f"{year}-06-15", "quantity": n, "cost": cost, "currency": "EUR"} for year, n, cost in ((2021, "10", "500"), (2022, "12", "720"))]
    entered = state(purchases=units, used=["amundi"], payouts=[{"date": "2025-06-10", "units": "10", "amount": "650", "currency": "EUR", "payslip": "no"}])
    html = session.draft(json.dumps(entered))["html"]
    assert session.case.draft().totals["gains"] == Decimal("186.69") and "enter each payout by hand: the day, the units, the amount and if it was taxed with your salary" in html and "Add a payout" in html and "profile" not in html
    folder = zipfile.ZipFile(io.BytesIO(session.zip(json.dumps(entered))))
    assert json.loads(folder.read("2026/Отговори 2025.json"))["payouts"] == entered["payouts"]
    session.draft(json.dumps(entered | {"used": []}))           # typed in, so it counts even if no file is from the plan
    assert session.case.draft().totals["gains"] == Decimal("186.69")
    for wrong, says in ((entered["payouts"][0] | {"units": ""}, "Payout, units: enter an amount"), ({"currency": "EUR"}, "Payout, units: enter an amount"), (entered["payouts"][0] | {"date": ""}, "needs a date")):
        assert says in json.loads(web.call(session, "draft", json.dumps(entered | {"payouts": [wrong]})))["error"]
    for wrong in ("Yes", "true", True):
        assert "say if it was taxed with your salary" in json.loads(web.call(session, "draft", json.dumps(entered | {"payouts": [entered["payouts"][0] | {"payslip": wrong}]})))["error"]
    for answer, amount, gains in (("yes", "", 0), ("yes", "650", 0), ("", "650", "186.69")):          # with the salary, so only the units matter. Not answered: a sale, and the tax without it too
        html = session.draft(json.dumps(entered | {"payouts": [entered["payouts"][0] | {"payslip": answer, "amount": amount}]}))["html"]
        r = session.case.draft()
        assert r.totals["gains"] == Decimal(gains) and sum(h["quantity"] for h in r.holdings) == 12 and bool(r.if_exempt) == (answer == "")
        assert ("Answer yes or no at this payout. Until then" in html) == ("data-step=extra>Answer it" in html) == (answer == "") and "profile" not in html


def test_a_payout_of_one_of_two_plans(session):
    """10 units of the plan of 2021 cost 500 and were paid out for 650. If the plan isn't named, 10 of 2022 fit as well. The yearly statement doesn't list the first plan any more, so with it the name isn't needed."""
    units = [{"symbol": f"AMUNDI PLAN A {year}", "acquired": f"{year}-06-15", "quantity": n, "cost": cost, "currency": "EUR"} for year, n, cost in ((2021, "10", "500"), (2022, "12", "720"))]
    paid = {"date": "2025-06-10", "units": "10", "amount": "650", "currency": "EUR", "payslip": "no"}
    enter = lambda payout, files={}: json.loads(web.call(session, "draft", json.dumps(state(files, purchases=units, used=["amundi"], payouts=[payout]))))
    assert "Add the name of the plan to that payout" in enter(paid)["error"]
    enter(paid | {"plan": "PLAN A 2021"})
    assert session.case.draft().totals["gains"] == Decimal("293.37")           # 150 EUR
    text = samples.text("amundi/91-statement-of-another-year").replace("11,1234 120,00€ 1334,81€", "12,0000 120,00€ 1440,00€").replace("PLANA ", "PLANA2022 ").replace("3376,39", "1440,00")
    text = "\n".join(line for line in text.splitlines() if "SAVERS" not in line)
    card = session.add("a.pdf", pdf(text))
    assert card["type"] == "amundi"
    html = enter(paid, {"a.pdf": card})["ok"]["html"]
    assert session.case.draft().totals["gains"] == Decimal("293.37") and "Units that left your employee plan" not in html
    html = json.loads(web.call(session, "draft", json.dumps(state({"a.pdf": card}, purchases=units, used=["amundi"]))))["ok"]["html"]
    assert "Units that left your employee plan" in html and "enter the payout by hand: the day, the units and the amount" in html and "data-step=extra>Add a payout" in html


def test_what_is_missing_is_said(session):
    del session.files["trades.pdf"]
    html = session.draft(json.dumps(state(session.files, used=["ibkr", "iuvo", "bondora", "salary"])))["html"]
    for part in ("the Trade Confirmation Report for 2025 is missing", "other.pdf: Not a statement the app knows", "No salary is entered"):
        assert part in html
    assert "profile.toml" not in html
    for q in session.case.draft().questions:
        html = session.act(json.dumps({"action": "settle", "id": q.id}))["html"]
    assert "No salary is entered" in html and "profile.toml" not in html
    assert "No salary" not in session.draft(json.dumps(state(session.files)))["html"]        # the person had none


def test_a_file_that_can_not_be_read_does_not_stop_the_others(session, tmp_path):
    """An eToro account in pounds has no days that the app takes. The other files are still read, and only this one says why not."""
    from test_etoro import excel
    excel(tmp_path / "etoro.xlsx", samples.text("etoro/90-account-in-pounds"))
    session.add("etoro.xlsx", (tmp_path / "etoro.xlsx").read_bytes())
    read = session.check(json.dumps({"etoro.xlsx": "etoro", "iuvo.pdf": "iuvo"}), 2025)
    assert "GBP" in read["etoro.xlsx"]["why"] and "older" not in read["etoro.xlsx"] and read["iuvo.pdf"]["card"]["read"]



@pytest.mark.parametrize("change", [{"purchases": [BOUGHT[0] | {"acquired": ""}]}, {"purchases": [BOUGHT[0] | {"quantity": "-1"}]}, {"purchases": [BOUGHT[0] | {"cost": ""}]},
                                    {"income": [{"platform": "P", "code": "fund", "amount": "1", "currency": "EUR"}]}, {"income": [{"platform": "P", "code": "603", "amount": "x", "currency": "EUR"}]}])
def test_a_wrong_entry_is_refused(session, change):
    assert "error" in json.loads(web.call(session, "draft", json.dumps(state(session.files, **change))))


TYPED = {"platform": "Bank", "code": "603", "amount": "1000", "currency": "EUR", "date": ""}


def typed(session, **change):
    """The answer of the page if this is all that the person entered."""
    return json.loads(web.call(session, "draft", json.dumps({"year": 2026, "used": [], "files": {}, "salary": {}, "purchases": [], "income": [], "isins": [], "review": {}} | change)))


@pytest.mark.parametrize("more, credit, left", [({}, 0, 100), ({"tax": "", "country": "IE"}, 0, 100), ({"tax": "30", "country": "IE"}, 30, 70), ({"tax": "200", "country": "IE"}, 100, 0)])
def test_foreign_tax_on_typed_income(session, more, credit, left):
    """10% of 1,000 is 100, less the tax that Ireland withheld, up to that 100."""
    assert "error" not in typed(session, income=[TYPED | more])
    assert [session.case.draft().totals[k] for k in ("603", "tax", "foreign_credit", "left_to_pay")] == [1000, 100, credit, left]
    assert {code for code, _ in web.about(2026)["countries"]} & {"IE", "BG"} == {"IE"}          # tax withheld in Bulgaria isn't foreign


def test_a_penalty_can_be_typed(session):
    assert "error" not in typed(session, income=[TYPED | {"code": "601"}]) and session.case.draft().totals["601"] == 1000


@pytest.mark.parametrize("change, says", [
    ({"income": [TYPED | {"tax": "30"}]}, "Income from Bank: choose the country that withheld the tax"),
    ({"income": [TYPED | {"tax": "1000.01", "country": "IE"}]}, "Income from Bank: the tax withheld abroad is more than the amount before tax"),
    ({"income": [TYPED | {"tax": "x", "country": "IE"}]}, "Income from Bank, tax withheld abroad: enter an amount, such as 1234.56"),
    ({"income": [TYPED | {"code": "604"}]}, "Income needs the code 601, 603 or 606"),
    ({"isins": [{"symbol": "TST", "isin": " "}]}, "Missing ISINs: enter the ISIN of TST, or remove the line"),
    ({"isins": [{"symbol": "", "isin": "de000test001"}]}, "Missing ISINs: enter the symbol of DE000TEST001, or remove the line")])
def test_what_is_missing_in_a_typed_line(session, change, says):
    assert typed(session, **change)["error"] == says and words.bulgarian(says) not in (None, says)


def test_an_empty_line_for_an_isin_changes_nothing(session):
    assert "error" not in typed(session, isins=[{"symbol": " ", "isin": ""}, {"symbol": "TST", "isin": "de000test001"}]) and session.case.profile["isins"] == {"TST": "DE000TEST001"}


def test_two_yearly_reports_are_refused(session):
    session.files["again.pdf"] = session.add("again.pdf", pdf(FILES["iuvo.pdf"]))
    assert "keep only one" in json.loads(web.call(session, "draft", json.dumps(state(session.files))))["error"]


def test_the_broker_of_a_typed_purchase_reaches_the_draft(session):
    asked = state(session.files, purchases=[BOUGHT[0] | {"broker": "Revolut"}, BOUGHT[0] | {"symbol": "OTH", "broker": ""}])
    session.draft(json.dumps(asked))
    assert [x.broker for x in cli.purchases(session.folder / web.PURCHASES, 2025)[0]] == ["Revolut", ""]


def test_the_download_and_the_answers_in_it(session, tmp_path):
    asked = state(session.files, purchases=BOUGHT, review={"settled": {}, "choices": {"lots": "fifo", "unknown": "x"}, "segments": {}, "not_companies": ["AMUNDI PLAN A"], "countries": {"US0000TEST01": "JP", "TST": "XX"}})
    session.draft(json.dumps(asked))
    (tmp_path / "y.zip").write_bytes(session.zip(json.dumps(asked)))
    with zipfile.ZipFile(tmp_path / "y.zip") as z:
        names, kept = z.namelist(), json.loads(z.read("2026/Отговори 2025.json"))
    assert all(n.startswith("2026/") for n in names) and len([n for n in names if n.endswith(".xlsx")]) == 4 and "2026/Чернова 2025.html" in names
    assert kept["purchases"] == BOUGHT and (kept["review"]["choices"], kept["review"]["not_companies"], kept["review"]["countries"]) == ({"lots": "fifo"}, ["AMUNDI PLAN A"], {"US0000TEST01": "JP"}) and "files" not in kept


def test_an_answer_from_before_the_form_for_2026_was_out_still_counts(session):
    """8141 was the code of dividends until then. An answer that the app doesn't know is left out."""
    choices = lambda year, code: session.draft(json.dumps(state(year=year, used=["other"], review={"choices": {"fund_income": code, "lots": "fifo"}})))["review"]["choices"]
    assert choices(2026, "8141") == choices(2026, "8143") == {"fund_income": "8143", "lots": "fifo"}
    assert choices(2025, "8141") == {"fund_income": "8141", "lots": "fifo"} and choices(2025, "8143") == {"lots": "fifo"}


def test_what_esmas_register_shows_is_kept_with_your_answers(session, tmp_path):
    first = session.draft(json.dumps(state(session.files, purchases=BOUGHT)))
    assert "Counted as taxable until the market segment is confirmed. <small>" in first["html"] and "Open ESMA's register for this share</a>" in first["html"]
    isin = re.search(r"isin:\((\w+)\)", first["html"])[1]
    after = session.act(json.dumps({"action": "register", "value": example.register({isin: {*segments("GETTEX"), *segments("IBIS")}}, date.today())}))
    assert after["review"]["register"][isin]["found"] == [["XETA", "2015-05-04", ""]] and "What the register shows" not in after["html"] and "exempt" in {s.status for s in session.case.draft().sales}
    s = web.Session(tmp_path / "later")
    again = s.draft(json.dumps(state({n: s.add(n, pdf(t)) for n, t in FILES.items()}, purchases=BOUGHT, review=after["review"])))
    assert again["review"] == after["review"] and s.case.draft().totals == session.case.draft().totals and "What the register shows" not in again["html"]


def test_a_sale_that_you_marked_stays_marked(session):
    asked = state(session.files, purchases=BOUGHT)
    session.draft(json.dumps(asked))
    sale = next(iter(screen.markable(session.case)))
    before = session.case.draft().totals["taxable_sales"]
    shown = session.act(json.dumps({"action": "free", "sale": sale, "value": "inherited", "proof": ""}))
    assert "Sales you marked as tax-free" in shown["html"] and "/api/" not in shown["html"] and session.case.draft().totals["taxable_sales"] < before
    assert "No proof yet." in shown["html"].partition("<h2>")[0]
    session.act(json.dumps({"action": "free", "sale": sale, "value": "inherited", "proof": "the will"}))
    kept = session.case.review["free"]
    assert kept == {sale: ["inherited", "the will"]} and session.case.draft().totals["taxable_sales"] < before
    session.draft(json.dumps(asked | {"review": {"free": kept | {"X|2025-01-01||": ["luck", "x"]}}}))
    assert session.case.review["free"] == kept and session.case.draft().totals["taxable_sales"] < before


def test_the_page_never_names_what_only_the_installed_app_has(session, tmp_path, monkeypatch):
    """A sale without its purchase, a share without an ISIN, no salary, and a choice that is not the advisable one."""
    session.files["mintos.pdf"] = session.add("mintos.pdf", pdf("Mintos Marketplace\n" + samples.text("mintos/01-with-income").replace("2026", "2025").replace("5% 5.00 95.00 95.00", "10% 10.00 90.00 90.00")))
    asked = json.dumps(state(session.files, used=["ibkr", "iuvo", "bondora", "mintos", "salary"], income=[{"platform": "Other", "code": "603", "amount": "5", "currency": "USD", "date": "2025-02-08"}]))
    session.draft(asked)
    isin = next(q for q in session.case.draft().questions if q.topic in ("isin", "employment"))
    after = session.act(json.dumps({"action": "settle", "id": isin.id, "note": "done"}))
    shown = after["html"]
    (tmp_path / "y.zip").write_bytes(session.zip(asked))
    with zipfile.ZipFile(tmp_path / "y.zip") as z:
        draft, figures, form = (z.read(f"2026/{name}").decode() for name in ("Чернова 2025.html", "Чернова 2025.json", "Формуляр 2025.html"))
    installed = session.case.draft()
    assert "earlier documents" in " ".join(q.text for q in installed.questions) and "To switch, open your answers on the page" in draft
    for html in (shown, draft, figures):
        assert "by hand" in html and not re.search(r"profile|toml|review screen|\[choices\]|earlier documents|market_segments", html)
    for html in (after["form"], form):
        assert "Appendix 5" in html and not re.search(r"profile|toml|review screen|\[choices\]|earlier documents|market_segments", html)
    assert build_page.python_from("in your browser and sends them nowhere. Bye", "https://example.com/py/").endswith("nowhere. Python itself is loaded from example.com. Bye")
    with pytest.raises(SystemExit):
        build_page.python_from("sends them nowhere.", "./py/")
    rates = Rates.official()
    rates.until = date(2025, 1, 31)
    monkeypatch.setattr(Rates, "official", lambda: rates)
    late = json.loads(web.call(session, "draft", json.dumps(state(income=[{"platform": "Other", "code": "603", "amount": "5", "currency": "USD", "date": "2025-02-08"}]))))
    assert late["error"].endswith("Update the app")


# 1203 bought for 12030, and 3 of them are sold, so 1200 are left: 1200 x 10 = 12000 EUR, or 23469.96 BGN
ENOUGH = [BOUGHT[0] | {"quantity": "1203", "cost": "12030"}]
LIST = "2026/Приложение 8 за НАП 2025.xlsx"


def settled(session, **more):
    """The page after every question got a note. (what it shows, the names in the download, a function that opens one)"""
    asked = json.dumps(state(**{"files": session.files, "purchases": ENOUGH} | more))
    shown = session.draft(asked)
    for q in session.case.draft().questions:
        shown = session.act(json.dumps({"action": "settle", "id": q.id, "note": "done"}))
    z = zipfile.ZipFile(io.BytesIO(session.zip(asked)))
    return shown, z.namelist(), z.read


def test_the_download_has_the_list_of_shares_for_naps_site(session, tmp_path):
    shown, names, read = settled(session)
    assert LIST in names and "your list of shares as an Excel file for NAP's site" in shown["html"] and "Columns 5 and 6 add up to 12000.00 and 23469.96" in shown["form"]
    (tmp_path / "list.xlsx").write_bytes(read(LIST))
    assert [c.value for c in openpyxl.load_workbook(tmp_path / "list.xlsx").active[2]] == ["Акции", "Германия", 1200, datetime(2022, 6, 15), 12000, 23469.96]
    # the installed app writes it too, and its screen says so
    folder, result = session.case.write(tmp_path / "installed")
    assert (folder / LIST.partition("/")[2]).exists() and "your list of shares for NAP's site" in screen.page(session.case, result, tmp_path / "installed")


@pytest.mark.parametrize("used, lacks", [("revolut", "What you own at Revolut investing"), ("flexible", "What you own at Revolut Flexible Cash"), ("mintos", None)])
def test_going_on_without_a_statement_leaves_a_gap_in_the_list(session, used, lacks):
    """The page settles the question about the file by itself, but what you own there is still missing. Loans aren't in this list."""
    kinds = {"revolut": "revolut-securities", "flexible": "revolut-flexible-cash", "mintos": "mintos"}
    shown, names, _ = settled(session, used=["ibkr", "iuvo", "bondora", used], without=[kinds[used]])
    assert (LIST in names) == (lacks is None) == ("your list of shares as an Excel file" in shown["html"])
    assert lacks is None or lacks in shown["form"]


def test_a_broker_statement_that_was_not_used_leaves_a_gap_too(session):
    session.files["r.pdf"] = {"type": None, "kind": "revolut-securities", "why": "It ends on 30 Nov 2025"}
    shown, names, _ = settled(session)
    assert LIST not in names and "What you own by r.pdf" in shown["form"]
    for changed in ({"kind": "ibkr-trades"}, {"older": 2023}):          # this one only adds markets, and an older one says nothing about 31 December
        kept = session.files["r.pdf"] | changed
        assert LIST in settled(session, files=session.files | {"r.pdf": kept})[1]


# ---- in a real browser, with the built page

SITE = Path(os.environ.get("BGTAX_SITE", "site"))


@pytest.fixture(params=[(1200, 800), (360, 740)], ids=["computer", "phone"])
def tab(request, tmp_path):
    api = pytest.importorskip("playwright.sync_api")
    if not (SITE / "index.html").exists():
        pytest.skip("build the page first: python tools/build_page.py site")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    handler.log_message = lambda *_: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with api.sync_playwright() as p:
        path = os.environ.get("BGTAX_CHROME")
        browser = p.chromium.launch(executable_path=path) if path else p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": request.param[0], "height": request.param[1]})
        page.asked, page.errors = [], []
        page.on("request", lambda r: page.asked.append((r.method, r.url)))
        page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda err: page.errors.append(str(err)))
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        yield page
        browser.close()
    server.shutdown()
    server.server_close()


def fits(page):
    return page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_the_way_to_a_file_comes_from_the_platform_itself():
    """Every guide is for a file that the page asks for, names the year, and links to a page of that platform."""
    asked = {t: name for name, files, _ in web.USES.values() for t in files}
    sites = {"Interactive Brokers": "interactivebrokers", "Revolut investing or robo-advisor": "revolut", "Revolut Flexible Cash": "revolut", "Revolut crypto": "revolut", "Bondora Go & Grow": "goandgrow", "Robocash": "robo.cash"}
    for kind, (steps, url) in web.GUIDES.items():
        site = sites.get(asked[kind], asked[kind].lower().replace(" ", ""))
        assert re.match(rf"https://[\w.]*{re.escape(site)}", url) and "{year}" in " ".join(steps) and not re.search(r"\d{4}", " ".join(steps)), kind


def test_an_excel_file_in_the_page(tab):
    """Python in the browser reads it, and the page no longer asks for the PDF."""
    book, sheet = io.BytesIO(), openpyxl.Workbook()
    for row in samples.text("revolut-excel/01-one-year").replace('"2,5"', "2.5").replace("2026", "2025").splitlines():
        sheet.active.append([x or None for x in row.split(",")])
    sheet.save(book)
    tab.get_by_label("Income year").select_option("2025")
    tab.locator("#statements").set_input_files([{"name": "r.xlsx", "mimeType": "application/octet-stream", "buffer": book.getvalue()}])
    tab.locator(".read").wait_for(timeout=90000)
    assert tab.locator(".read summary").get_by_text("2\u00a0purchases").is_visible() and tab.get_by_text("Account Statement as an Excel file or a CSV").is_visible()
    assert tab.get_by_text("Missing", exact=True).count() == 0 and fits(tab) and not tab.errors


def files(*names):
    return [{"name": n, "mimeType": "application/pdf", "buffer": pdf(FILES[n])} for n in names]


def put(tab, *names):
    tab.locator("#statements").set_input_files(files(*names))
    tab.locator(f"[data-remove='{names[-1]}']").wait_for(state="attached", timeout=90000)
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)


def test_the_files_say_what_was_used(tab):
    """Nothing is ticked. A platform comes with its first file and goes with its last one, unless an earlier draft had it."""
    needed, missing = tab.locator("#needed"), tab.locator("#needed").get_by_text("Missing", exact=True)
    tab.get_by_label("Income year").select_option("2025")
    assert tab.get_by_text("or drop them here").is_visible() and tab.get_by_text("New here?").is_visible()
    assert tab.locator("#drop").is_visible() and tab.locator("main input[type=checkbox]:visible").count() == 0 and not needed.inner_text() and not tab.locator("#more").is_visible()
    tab.get_by_text("Which files do I need?").click()
    listed = tab.locator("#platforms")
    assert listed.locator(".need").count() == len(web.USES) and listed.locator(".way").count() == len(web.GUIDES) and fits(tab)
    listed.get_by_text("Where to find it").nth(1).click()
    assert listed.get_by_text("Choose 1 January to 31 December 2025, PDF and English, and press Download.").is_visible() and fits(tab)
    put(tab, "activity.pdf")
    assert missing.count() == 1 and needed.get_by_text("Trade Confirmation Report").is_visible() and needed.locator(".way").count() == 1 and tab.locator("#more").is_visible()
    remove = lambda name: tab.locator(f"[data-remove='{name}']").evaluate("b => b.click()")
    remove("activity.pdf")
    needed.locator(".need").first.wait_for(state="detached")
    assert not needed.inner_text() and not tab.locator("#more").is_visible()
    tab.get_by_text("Continue from an earlier draft").click()
    tab.locator("#answers").set_input_files([{"name": "a.json", "mimeType": "application/json", "buffer": json.dumps({"year": 2025, "used": ["ibkr", "iuvo", "other"]}).encode()}])
    missing.nth(2).wait_for(timeout=15000)
    assert needed.get_by_role("button", name="I didn't use").count() == 2
    put(tab, "iuvo.pdf")
    assert missing.count() == 2
    remove("iuvo.pdf")
    missing.nth(2).wait_for()
    needed.get_by_role("button", name="I didn't use").first.click()
    assert missing.count() == 1 and needed.get_by_text("Yearly tax report").is_visible()
    put(tab, "activity.pdf")
    remove("activity.pdf")
    needed.get_by_text("Activity Statement").wait_for(state="detached")          # it was said not to be used, so nothing is missing
    assert missing.count() == 1
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.get_by_text("You used something the app can't read. Add its income by hand.").wait_for(state="attached", timeout=60000)      # ticked in the earlier draft
    assert not tab.errors


HOLD = """() => { const post = Worker.prototype.postMessage, kept = []; window.hold = "";
  Worker.prototype.postMessage = function (m, ...rest) { m.fn === window.hold ? kept.push(() => post.call(this, m, ...rest)) : post.call(this, m, ...rest); };
  window.release = () => { window.hold = ""; kept.splice(0).forEach(f => f()); }; }"""


def test_the_tabs_work_while_the_tax_is_worked_out(tab):
    """Only what the calculation uses is greyed out. The work is held here until the page was looked at."""
    step = lambda name: tab.get_by_role("button", name=name, exact=True).click()
    due = tab.locator("#result h1")
    tab.evaluate(HOLD)
    tab.get_by_label("Income year").select_option("2025")
    put(tab, "iuvo.pdf")
    tab.evaluate("hold = 'draft'")
    step("Tax")
    tab.get_by_text("Working out the tax").wait_for()
    step("Other")
    assert tab.get_by_label("Taxable income").is_disabled() and tab.get_by_role("button", name="Add a purchase").is_disabled() and tab.get_by_label("Income year").is_disabled()
    tab.get_by_text("Shares from your employer?").click()
    assert tab.get_by_text("enter what they were worth on the day you got them").is_visible() and fits(tab)
    tab.get_by_text("Is row 6 empty?").click()
    assert tab.get_by_text("Take the income less the contributions.").is_visible() and tab.get_by_text("Working out the tax").is_visible() and fits(tab)
    tab.get_by_role("button", name="Back", exact=True).click()
    assert tab.locator("#statements").is_disabled() and tab.locator("[data-remove]").is_disabled()
    tab.locator("details.read > summary").click()
    step("Tax")
    step("Form")
    step("Other")
    tab.evaluate("release()")
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    assert tab.locator("[data-view=extra]").is_visible() and tab.get_by_label("Taxable income").is_enabled()          # the person stays where they are
    tab.evaluate("hold = 'draft'")
    step("Tax")
    assert due.is_visible() and not tab.locator("#wait").is_visible()          # not worked out twice
    tab.evaluate("release()")
    before = due.inner_text()
    step("Other")
    tab.get_by_label("Taxable income").fill("1000")
    step("Tax")
    due.filter(has_not_text=before).wait_for(timeout=60000)
    assert not tab.errors


def test_the_other_fields_stay_open_while_files_are_read(tab):
    """What a person types isn't lost when a file is finished, and the tax they ask for meanwhile follows by itself."""
    step = lambda name: tab.get_by_role("button", name=name, exact=True).click()
    tab.evaluate(HOLD)
    tab.get_by_label("Income year").select_option("2025")
    tab.evaluate("hold = 'add'")
    tab.locator("#statements").set_input_files(files("iuvo.pdf"))
    tab.get_by_text("Reading iuvo.pdf").wait_for(timeout=90000)
    step("Other")
    tab.get_by_role("button", name="Add a purchase").click()
    symbol = tab.get_by_label("Symbol").first
    symbol.press_sequentially("EX")
    tab.evaluate("release()")
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    tab.keyboard.type("AMPLE")
    assert symbol.input_value() == "EXAMPLE"
    tab.get_by_role("button", name="Remove", exact=True).click()
    step("Tax")
    tab.locator("#result h1").wait_for(timeout=60000)
    before = tab.locator("#result").text_content()
    step("Files")
    tab.evaluate("hold = 'add'")
    tab.locator("#statements").set_input_files(files("activity.pdf"))
    tab.get_by_text("Reading activity.pdf").wait_for()
    step("Tax")
    assert tab.locator("#result").inner_text() == ""
    tab.evaluate("release()")
    tab.locator("#result h1").wait_for(timeout=90000)
    assert tab.locator("#result").text_content() != before          # the new file is in it
    assert tab.evaluate("document.activeElement.textContent") == "Tax" and not tab.errors


def test_the_salary_is_asked_until_the_person_says_there_was_none(tab):
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.get_by_text("No salary is entered").first.wait_for(timeout=90000, state="attached")
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.get_by_label("Taxable income").fill("1000")
    tab.get_by_label("I had no salary in").check()
    assert not tab.get_by_label("Taxable income").is_visible()
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.locator("#result h1").wait_for(timeout=60000)
    assert "No salary is entered" not in tab.locator("#result").text_content() and tab.locator("#result h1").inner_text() == "0 EUR"
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.get_by_label("I had no salary in").uncheck()
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.locator("#result h1", has_text="95 EUR").wait_for(timeout=60000)
    assert not tab.errors


def test_a_certificate_on_the_page(tab, tmp_path):
    """The certificate of another than the main employer: 16320.24 less 1440.50 is a tax of 1487.97, and 1487.99 was withheld."""
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.get_by_label("I had no salary in").check()
    tab.get_by_role("button", name="Files", exact=True).click()
    tab.set_input_files("#statements", str(pdfs.pdf(tmp_path / "c.pdf", *(pdfs.lines("\n".join(CERTIFICATE[n:n + 45])) for n in range(0, len(CERTIFICATE), 45)))))
    card = tab.locator("#needed .need", has_text="Your employer")
    card.get_by_text("Matches the totals in the statement").wait_for(timeout=90000, state="attached")
    assert "16,320.24" in card.text_content() and fits(tab)
    tab.get_by_role("button", name="Other", exact=True).click()
    assert tab.get_by_text("Taken from your employer's certificate").is_visible() and not tab.get_by_label("I had no salary in").is_visible() and tab.get_by_label("Taxable income").is_visible()
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.locator("#result h1", has_text="0 EUR").wait_for(timeout=60000)
    assert "16,320.24 taxed" in tab.locator("#result").text_content() and "Donations of 85.00 EUR" in tab.locator("#result").text_content()
    assert "No salary is entered" not in tab.locator("#result").text_content() and not tab.errors


def test_reliefs_on_the_page(tab):
    """A salary of 1,000 less a relief of 400: 60 of tax, 57 with the discount. 1% off is 59.40, so 56.43, which the form rounds down."""
    due = lambda sum_: (tab.get_by_role("button", name="Tax", exact=True).click(), tab.locator("#result h1", has_text=f"{sum_} EUR").wait_for(timeout=90000))
    other = lambda: tab.get_by_role("button", name="Other", exact=True).click()
    other()
    tab.get_by_label("Taxable income").fill("1000")
    due(95)
    assert tab.get_by_text("No tax reliefs are entered").count()
    tab.get_by_role("button", name="Add reliefs").click(force=True) if tab.get_by_role("button", name="Add reliefs").is_visible() else other()
    tab.get_by_label("Sum of your reliefs").fill("400")
    assert fits(tab)
    due(57)
    assert not tab.get_by_text("No tax reliefs are entered").count()
    other()
    tab.get_by_label("I spent at least 80% of it without cash").check()
    due(56)
    other()
    assert tab.get_by_label("Sum of your reliefs").input_value() == "400"
    tab.get_by_label("I use none for").check()
    assert not tab.get_by_label("Sum of your reliefs").is_visible()
    due(95)
    assert not tab.errors


def test_own_health_insurance_on_the_page(tab):
    """Interest of 1,000 less 200 of contributions: 80 of tax, 76 with the discount. Without them it is 100, so 95."""
    due = lambda sum_: (tab.get_by_role("button", name="Tax", exact=True).click(), tab.locator("#result h1", has_text=f"{sum_} EUR").wait_for(timeout=90000))
    other = lambda: tab.get_by_role("button", name="Other", exact=True).click()
    other()
    tab.get_by_label("I had no salary").check()
    tab.get_by_role("button", name="Add income").click()
    for label, value in (("Platform", "P2P"), ("Amount", "1000"), ("Date", "2026-05-05")):
        tab.locator("#income").get_by_label(label).fill(value)
    due(95)
    other()
    field = tab.get_by_label("On interest and other income: added at the yearly settlement")
    assert not field.is_visible()
    tab.get_by_text("Your own health insurance").click()
    field.fill("200")
    assert fits(tab)
    due(76)
    other()
    assert field.is_visible() and field.input_value() == "200" and not tab.errors


def test_foreign_tax_on_typed_income_on_the_page(tab):
    """Interest of 1,000, and 30 of it was withheld in Ireland: 70 of tax, 66.50 with the discount, and the form takes full euro."""
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.get_by_label("I had no salary").check()
    tab.get_by_role("button", name="Add income").click()
    for label, value in (("Platform", "P2P"), ("Amount before tax", "1000"), ("Tax withheld abroad", "30")):
        tab.locator("#income").get_by_label(label).fill(value)
    tab.get_by_role("button", name="Work out the tax").click()
    tab.get_by_text("Income from P2P: choose the country that withheld the tax").wait_for(timeout=90000)
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.locator("#income").get_by_label("In which country?").select_option("IE")
    assert fits(tab)
    tab.get_by_role("button", name="Work out the tax").click()
    tab.locator("#result h1", has_text="66 EUR").wait_for(timeout=90000)
    assert not tab.errors


def test_statements_of_earlier_years_on_the_page(tab, tmp_path):
    """Last year's return has 100 AAA and 40 BBB in one line. The statement of 2024 shows what each cost. It doesn't make the page ask for this year's files of its platform."""
    from test_filed import AAA, BBB, OLD, filed, statement
    line = filed(("САЩ", 140, "31.12.2024", "500.00", "900.00"), year=2024)
    pdfs.pdf(tmp_path / "return.pdf", pdfs.lines(line, step=8))
    for name, year, text in (("then.csv", 2024, statement({AAA: 100, BBB: 40}, OLD)), ("now.csv", 2025, statement({AAA: 100}, [(BBB, "2025-05-05", -40, 900)]))):
        (tmp_path / name).write_text(text.replace("2026", str(year)), "utf-8")
    step = lambda name: tab.get_by_role("button", name=name, exact=True).click()
    add = lambda *names: tab.locator("#statements").set_input_files([str(tmp_path / n) for n in names])
    tab.get_by_label("Income year").select_option("2025")
    add("then.csv")
    old = tab.locator("#needed .need", has_text="then.csv")
    old.get_by_text("2 purchases, 1 sale", exact=False).wait_for(timeout=90000)
    assert tab.get_by_text("From earlier years", exact=True).is_visible() and not tab.locator("#needed").get_by_text("Missing").count() and fits(tab)
    old.locator("summary").first.click()
    old.get_by_role("button", name="Remove").click()
    assert not tab.locator("#needed .need").count()
    add("return.pdf", "now.csv")
    tab.locator("#needed .need", has_text="now.csv").wait_for(timeout=60000)
    step("Tax")
    group = tab.locator("#result .group", has_text="Shares from last year's return").first
    group.locator("summary").first.click(timeout=60000)
    assert group.get_by_text("When 2025 began you had 100 AAA0, 40 BBB0.").is_visible() and fits(tab)
    group.get_by_role("button", name="Add older statements").click()
    add("then.csv")
    old.wait_for(timeout=60000)
    step("Tax")
    group.get_by_text("Your documents show every purchase").wait_for(timeout=60000, state="attached")
    step("Files")
    (tmp_path / "part.csv").write_text((tmp_path / "then.csv").read_text("utf-8").replace("January 1, 2024", "February 1, 2024"), "utf-8")
    add("part.csv")
    part = tab.locator("#needed .need", has_text="part.csv")
    part.get_by_text("It is from 2024. It covers 2024-02-01", exact=False).wait_for(timeout=60000)
    assert part.get_by_text("Not used").is_visible() and not tab.locator("#needed").get_by_text("Missing").count() and fits(tab)
    part.get_by_role("button", name="Remove").click()
    tab.get_by_label("Income year").select_option("2024")
    tab.locator("#wait").wait_for(state="hidden", timeout=60000)
    assert not tab.get_by_text("From earlier years", exact=True).count() and tab.locator("#needed .need", has_text="then.csv").get_by_text("All read").count() and not tab.errors


def test_from_files_to_download(tab, session, tmp_path):
    tab.get_by_label("Income year").select_option("2025")
    assert fits(tab)
    put(tab, *FILES)
    assert tab.get_by_text("Not a statement the app knows").is_visible()
    assert tab.locator("#needed").get_by_text("Missing", exact=True).count() == tab.locator("#needed .way").count() == 0 and tab.locator(".read").count() == 4
    card = tab.locator(".read", has_text="bondora.pdf")
    assert not card.get_by_role("button").is_visible()
    card.locator("summary").first.click()
    assert card.get_by_role("button", name="Remove bondora.pdf").is_visible()
    assert fits(tab)
    tab.get_by_role("button", name="Next: other").click()
    tab.get_by_label("Taxable income").fill("1000")
    tab.get_by_label("Tax withheld").fill("100")
    tab.get_by_role("button", name="Add a purchase").click()
    for label, value in (("Symbol", "TST"), ("Bought on", "2022-06-15"), ("Quantity", "3"), ("Total price paid", "12")):
        tab.get_by_label(label).fill(value)
    assert fits(tab)
    tab.get_by_role("button", name="Work out the tax").click()
    tab.locator("#result h1").wait_for(timeout=60000)
    session.draft(json.dumps(state(session.files, purchases=BOUGHT, used=["ibkr", "iuvo", "bondora", "salary"], salary={"taxable": 1000, "tax_withheld": "100"})))
    t = session.case.draft().totals
    assert tab.locator("#result h1").inner_text() == f"{t['due'] + t['dividend_tax_due']} BGN"
    for group in tab.locator("#result details").all():
        group.evaluate("d => d.open = true")
    assert fits(tab)
    left = tab.locator("#result .left").inner_text()
    tab.get_by_role("button", name="Settled").first.click()
    tab.locator("#result .left").filter(has_not_text=left).wait_for()
    with tab.expect_download() as got:
        tab.get_by_role("button", name="Download").click()
    with zipfile.ZipFile(got.value.path()) as z:
        assert {"2026/Чернова 2025.html", "2026/Формуляр 2025.html"} <= {*z.namelist()}
        answers = z.read("2026/Отговори 2025.json")
    # the last step: the pages of NAP's form, with the same figures
    tab.get_by_role("button", name="Next: fill in NAP's form").click()
    assert tab.locator(".sheet").count() == 6 and fits(tab) and not tab.locator("#result").is_visible()
    tab.get_by_role("button", name="Open Appendix 1").click()
    assert tab.locator("#form section:visible .wait").count() == 3 and fits(tab)        # a file that the app doesn't know can change every figure
    tab.get_by_role("button", name="Next: Appendix 5").click()
    assert tab.locator("#form section:visible > h2").inner_text() == "Appendix 5" and fits(tab)
    tab.get_by_role("button", name="All pages").click()
    assert tab.locator(".sheet:visible").count() == 6 and tab.locator(".sheet.ok").count() == 0         # nothing is ready, so nothing is done
    tab.get_by_role("button", name="Files", exact=True).click()
    tab.reload()
    tab.get_by_text("Continue from an earlier draft").click()
    tab.locator("#answers").set_input_files([{"name": "a.json", "mimeType": "application/json", "buffer": answers}])
    tab.get_by_role("button", name="Other", exact=True).click()
    assert tab.get_by_label("Symbol").first.input_value() == "TST" and tab.get_by_label("Taxable income").input_value() == "1000"
    assert not tab.errors
    assert all(m == "GET" and u.startswith(("http://127.0.0.1:", "blob:http://127.0.0.1:")) for m, u in tab.asked)


def test_payouts_of_an_employee_plan(tab):
    add = tab.get_by_role("button", name="Add a payout")
    tab.get_by_label("Income year").select_option("2025")
    tab.get_by_role("button", name="Other", exact=True).click()
    assert not add.is_visible()
    tab.get_by_text("Employee plan payouts").click()
    add.click()
    for label, value in (("Paid out on", "2025-06-10"), ("Units", "10"), ("Amount", "650")):
        tab.get_by_label(label, exact=True).fill(value)
    assert fits(tab)
    tab.get_by_role("button", name="Work out the tax").click()
    tab.locator("#result h1").wait_for(timeout=90000)
    said = tab.locator("#result").text_content()
    assert "10 of the 10 AMUNDI sold have no purchase on file" in said and "Did your employer tax the gain with your salary?" in said
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.get_by_label("Taxed with your salary?").select_option("Yes")
    tab.get_by_role("button", name="Work out the tax").click()
    tab.get_by_text("10 AMUNDI paid out on 2025-06-10: taxed with your salary").wait_for(state="attached", timeout=90000)
    assert "Did your employer" not in tab.locator("#result").text_content() and not tab.errors


def test_the_payout_button_leads_to_the_payouts_without_a_tick(tab):
    """Units typed in as a purchase bring the question about payouts too."""
    tab.get_by_label("Income year").select_option("2025")
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.get_by_role("button", name="Add a purchase").click()
    for label, value in (("Symbol", "AMUNDI PLAN A 2021"), ("Bought on", "2021-06-15"), ("Quantity", "10"), ("Total price paid", "500")):
        tab.locator("#purchases").get_by_label(label).fill(value)
    tab.get_by_role("button", name="Work out the tax").click()
    tab.get_by_text("Employee plan", exact=True).click(timeout=90000)
    tab.get_by_role("button", name="Add a payout").click()
    assert tab.locator("#plan").is_visible()
    tab.get_by_role("button", name="Add a payout").click()                       # left empty
    assert tab.locator("#payouts").get_by_label("Plan, if you have several").is_visible()
    tab.get_by_role("button", name="Add income").click()
    tab.get_by_role("button", name="Work out the tax").click()
    tab.get_by_text("Income: enter an amount").wait_for(timeout=15000)
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.locator("#income").get_by_label("Amount").fill("5")
    tab.get_by_role("button", name="Work out the tax").click()
    tab.get_by_text("Payout, units: enter an amount").wait_for(timeout=15000)
    assert not tab.errors


def test_a_report_of_the_plan_opens_the_payouts(tab):
    tab.locator("#statements").set_input_files([{"name": "a.pdf", "mimeType": "application/pdf", "buffer": pdf(samples.text("amundi/01-text"))}])
    tab.locator("details.read").wait_for(timeout=90000)
    tab.get_by_role("button", name="Other", exact=True).click()
    assert tab.get_by_role("button", name="Add a payout").is_visible() and not tab.errors


def test_a_choice_that_is_not_advisable_is_said_at_the_top(tab):
    text = "Mintos Marketplace\n" + samples.text("mintos/01-with-income").replace("5% 5.00 95.00 95.00", "10% 10.00 90.00 90.00")      # the treaty with Latvia allows 5%
    tab.locator("#statements").set_input_files([{"name": "mintos.pdf", "mimeType": "application/pdf", "buffer": pdf(text)}])
    tab.locator("details.read").wait_for(timeout=90000)
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.get_by_text("the choice in use is not the advisable one").wait_for(timeout=15000)
    tab.get_by_role("link", name="See why, and switch").click()
    card = tab.locator("#interest_credit")
    assert card.evaluate("c => c.getBoundingClientRect().top < innerHeight && c.getBoundingClientRect().bottom > 0") and "NAP can refuse" in card.inner_text()
    card.locator("button[aria-pressed=false]").click()
    tab.get_by_text("the choice in use is not the advisable one").wait_for(state="hidden")
    assert not tab.errors


def test_the_browser_blocks_sending_anything_out(tab):
    assert tab.evaluate("fetch('https://example.com/', {method: 'POST', body: 'x'}).then(() => 'sent', () => 'blocked')") == "blocked"
