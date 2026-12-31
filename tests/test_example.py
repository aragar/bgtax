"""The example with an invented person's year: easy to reach, marked everywhere, and never mixed with real files."""
import io
import json
import re
import zipfile
from html import unescape

import pytest
from openpyxl import load_workbook

from bgtax import cli, example, recognise, web
from bgtax.readers.pdf import UnreadableStatement, text_of
from test_page import fits, pdf, tab  # noqa: F401

TITLE = "Example, not a return"


@pytest.fixture
def session(tmp_path):
    s = web.Session(tmp_path, "example")
    s.state = s.example()
    s.shown = s.draft(json.dumps(s.state))
    return s


def test_it_shows_the_usual_cases_and_two_questions(session):
    d = session.case.draft()
    results = {s.symbol: (s.status, s.result > 0) for s in d.sales}
    assert results == {"EXMO": ("taxable", True), "EXFO": ("taxable", False), "EXEN": ("doubtful", True)}
    assert [q.topic for q in d.questions] == ["market", "loans_given"]
    assert d.dividends[0]["foreign_tax"] > 0 and d.totals["603"] == 84 and [(h["symbol"], h["quantity"]) for h in d.holdings] == [("EXMO", 10)]
    assert "press Use" in session.shown["html"] and "esma.europa.eu" not in session.shown["html"]            # nobody can look up an invented share there
    pasted = unescape(re.search(r"<textarea [^>]*>(.*?)</textarea>", session.shown["html"])[1])
    html = session.act(json.dumps({"action": "register", "value": pasted}))["html"]
    assert "read for 1 share" in html and "press Use" not in html and "What the register shows" not in html
    assert "data-value='84.00'" in session.shown["form"] and "2 questions are still open" in session.shown["form"]
    end = session.act(json.dumps({"action": "settle", "id": d.questions[1].id, "note": "Less than that"}))
    html = end["html"]
    assert "not ready" not in end["form"] and f"data-value='{session.case.draft().totals['due']}'" in end["form"]
    after = session.case.draft()
    assert not after.questions and after.totals["due"] < d.totals["due"] and "Everything is settled" in html


def test_everything_it_makes_says_what_it_is(session, tmp_path):
    assert TITLE in session.shown["html"] and session.shown["folder"] == "2027 example"
    with zipfile.ZipFile(io.BytesIO(session.zip(json.dumps(session.state)))) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files.pop("2027 example/Чернова 2026 example.pdf", None)      # made where there is a Chrome
    assert len(files) == 12 and all(n.startswith("2027 example/") for n in files)
    for name, data in files.items():
        if name.endswith(".xlsx"):
            book = load_workbook(io.BytesIO(data))
            assert book.active.title == "EXAMPLE" and book.active["A1"].value == TITLE and len(book.sheetnames) > 1
        elif name.endswith(".pdf"):
            (tmp_path / "s.pdf").write_bytes(data)
            assert text_of(tmp_path / "s.pdf").startswith("EXAMPLE")
        elif name.endswith((".html", ".json")) and ("Чернова" in name or "Формуляр" in name):
            assert TITLE in data.decode()
        assert name.rpartition(".")[0].endswith(" example")
    assert json.loads(files["2027 example/Отговори 2026 example.json"])["example"]


def test_the_list_for_next_year_is_not_taken_from_it(session, tmp_path):
    from bgtax import history
    folder, _ = session.case.write(tmp_path / "out")
    left, = (p for p in folder.iterdir() if p.name.startswith("Покупки"))
    assert not history.LIST.fullmatch(left.name)
    with pytest.raises(ValueError, match="can't be filed"):
        cli.purchases(left, 2027)


def test_its_statements_are_refused_in_a_real_draft(session, tmp_path):
    real = web.Session(tmp_path / "real")
    for name, data in example.files().items():
        assert real.add(name, data)["type"] is None
        (tmp_path / name).write_bytes(data)
        kind = session.state["files"][name]["type"]
        (tmp_path / "profile.toml").write_text(f'year = 2026\n[[documents]]\ntype = "{kind}"\nfile = "{name}"\n')
        with pytest.raises(UnreadableStatement, match="example"):
            cli.load(tmp_path, tmp_path / "profile.toml")


def test_a_real_draft_has_no_mark(tmp_path):
    s = web.Session(tmp_path)
    shown = s.draft(json.dumps({**example.STATE, "used": [], "files": {}}))
    assert shown["folder"] == "2027" and "xample" not in shown["html"]


def test_its_securities_are_invented():
    shown = re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", example.SECURITIES)
    assert len(shown) == 3 and all("EXAMP" in isin for isin in shown)
    assert recognise.kind(example.LOANS) == "lendermarket"


def test_from_nothing_to_a_draft_and_back(tab):  # noqa: F811
    own = "Tax statement for operations on Lendermarket from 01.01.2026 - 31.12.2026\nInterest income EUR 5.00\nCampaign rewards EUR 1.00\n"
    tab.get_by_role("button", name="Files", exact=True).click()
    tab.locator("#statements").set_input_files([{"name": "mine.pdf", "mimeType": "application/pdf", "buffer": pdf(own)}])
    tab.locator("[data-remove='mine.pdf']").wait_for(state="attached")
    tab.locator("#wait").wait_for(state="hidden")
    tab.get_by_role("button", name="Try an example").click()
    tab.locator("#result h1").wait_for(timeout=60000)
    assert tab.locator("#result h1").inner_text() == "24.00 EUR" and tab.locator("#result .mark").inner_text() == TITLE
    for step in ("Files", "Other"):
        tab.get_by_role("button", name=step, exact=True).click()
        assert tab.locator("#example").is_visible() and fits(tab)
        assert not tab.get_by_text("mine.pdf").is_visible() and not tab.locator("#drop").is_visible()
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.get_by_text("Markets to confirm", exact=True).click()
    assert fits(tab)
    tab.get_by_role("button", name="Use", exact=True).first.click()
    tab.get_by_text("1 left to settle").wait_for()
    tab.get_by_text("Money you lent", exact=True).click()
    tab.get_by_role("button", name="Settled", exact=True).click()
    tab.get_by_text("Everything is settled").wait_for()
    assert tab.locator("#result h1").inner_text() == "17.00 EUR"
    with tab.expect_download() as got:
        tab.get_by_role("button", name="Download").click()
    assert got.value.suggested_filename == "2027 example.zip"
    with zipfile.ZipFile(got.value.path()) as z:
        answers = z.read("2027 example/Отговори 2026 example.json")
        assert not any("mine" in n for n in z.namelist())
    tab.get_by_role("button", name="Clear example").click()
    tab.get_by_text("Continue from an earlier draft").click()
    tab.locator("#answers").set_input_files([{"name": "a.json", "mimeType": "application/json", "buffer": answers}])
    tab.get_by_text("belongs to the example").wait_for()
    tab.get_by_role("button", name="Files", exact=True).click()
    assert tab.get_by_text("mine.pdf").is_visible() and not tab.get_by_text("Example loans.pdf").is_visible()
    tab.get_by_role("button", name="Tax", exact=True).click()
    tab.locator("#result h1").wait_for()
    assert "xample" not in tab.locator("#result").inner_text() and tab.locator("#result .bars, #result .row").count() == 2
    assert not tab.errors
