"""A draft that is made before the year is over can't be mistaken for the one to file. Invented data only."""
import io
import json
import zipfile
from datetime import date, datetime, timezone

import pytest
from openpyxl import load_workbook

from bgtax import cli, example, readback, web
from test_page import FILES, fits, pdf, state, tab  # noqa: F401

TITLE = "Preliminary, don&#x27;t file it"


@pytest.fixture
def november(monkeypatch):
    monkeypatch.setattr(cli, "now", lambda: datetime(2025, 11, 22))


def session(path):
    s = web.Session(path)
    s.files = {n: s.add(n, pdf(t)) for n, t in FILES.items()}
    return s


def test_it_says_so_everywhere(november, tmp_path):
    s = session(tmp_path)
    asked = json.dumps(state(s.files))
    shown = s.draft(asked)
    assert TITLE in shown["html"] and "again in January" in shown["html"] and shown["folder"] == "2026 preliminary"
    with zipfile.ZipFile(io.BytesIO(s.zip(asked))) as z:
        files = {n: z.read(n) for n in z.namelist()}
    made = {n: d for n, d in files.items() if n.endswith((".xlsx", ".html", ".json", ".csv"))}
    assert len(made) == 8 and all(n.startswith("2026 preliminary/") and n.rpartition(".")[0].endswith(" preliminary") for n in made)
    for name, data in made.items():
        if name.endswith(".xlsx"):
            first = load_workbook(io.BytesIO(data)).worksheets[0]
            assert first.title == "PRELIMINARY" and "don't file" in first["A1"].value and "held on 31 Dec 2025" in first["A2"].value
        elif "Чернова" in name:
            assert "don't file it" in data.decode().replace("&#x27;", "'") and "31 Dec 2025" in data.decode() and "31 December (App" not in data.decode()


def test_a_year_that_is_over_has_no_mark(tmp_path):
    s = session(tmp_path)
    shown = s.draft(json.dumps(state(s.files)))
    assert "reliminary" not in shown["html"] and shown["folder"] == "2026" and "Foreign holdings on 31 December" in shown["html"]


@pytest.mark.parametrize("when, still", [((2025, 12, 31, 21, 59), True), ((2025, 12, 31, 22, 0), False)])
def test_the_year_ends_at_midnight_in_bulgaria(monkeypatch, when, still):
    from datetime import timezone
    monkeypatch.undo()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(*when, tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(cli, "datetime", Clock)
    assert cli.running(2025) is still


def test_the_example_stays_an_example(november, tmp_path):
    s = web.Session(tmp_path, "example")
    shown = s.draft(json.dumps(s.example()))
    assert shown["folder"] == "2027 example" and "reliminary" not in shown["html"]


def test_the_list_of_shares_has_the_day_of_the_statements(november):
    assert cli.held_on([]) == "22 Nov 2025" and cli.held_on([date(2025, 11, 14)] * 2) == "14 Nov 2025"
    assert cli.held_on([date(2025, 11, 14), date(2025, 10, 1)]) == "the last day of each statement"


def test_the_missing_days_are_named(november, tmp_path):
    short = FILES["iuvo.pdf"].replace("2025-12-31", "2025-11-14")
    assert readback.missing("iuvo", short, 2025) == "It ends on 14 Nov 2025, so 15 Nov 2025 to 31 Dec 2025 are missing."
    assert not readback.missing("iuvo", FILES["iuvo.pdf"], 2025) and not readback.missing("iuvo", short, 2026)
    assert not readback.missing("ibkr-trades", "January 3, 2022 - December 30, 2022", 2022) and "31 Dec 2025 is missing" in readback.missing("ibkr-trades", "January 2, 2025 - December 30, 2025", 2025)
    s = web.Session(tmp_path)
    kind = s.add("iuvo.pdf", pdf(short))["type"]
    assert s.check(json.dumps({"iuvo.pdf": kind}), 2025)["iuvo.pdf"]["why"].endswith("are missing. Download it again in January.")


def test_a_bondora_report_that_ends_early_has_only_that_wrong(november, tmp_path):
    s, gone = web.Session(tmp_path), "It ends on 30 Nov 2025, so 1 Dec 2025 to 31 Dec 2025 are missing. Download it again in January."
    for start, why, early in (("01/01/2025", gone, True), ("07/01/2024", f"It covers more than 2025. {gone}", False)):
        name = f"{start[-4:]}.pdf"
        s.add(name, pdf(FILES["bondora.pdf"].replace("01/01/2025 - 12/31/2025", f"{start} - 11/30/2025")))
        got = s.check(json.dumps({name: "bondora"}), 2025)[name]
        assert (got["why"], got["early"]) == (why, early)


def test_a_statement_that_is_read_although_it_ends_early_says_so(november, tmp_path, monkeypatch):
    short = FILES["iuvo.pdf"].replace("2025-12-31", "2025-11-14")
    monkeypatch.setitem(cli.READERS, "iuvo", lambda text, year, source, read=cli.READERS["iuvo"]: read(text.replace("2025-11-14", "2025-12-31"), year, source))
    s = web.Session(tmp_path)
    s.add("iuvo.pdf", pdf(short))
    got = s.check('{"iuvo.pdf": "iuvo"}', 2025)["iuvo.pdf"]
    assert got["card"]["last"] == "2025-11-14" and got["notes"] == ["It ends on 14 Nov 2025, so 15 Nov 2025 to 31 Dec 2025 are missing. Download it again in January."]


def test_after_the_year_a_statement_that_ends_early_is_a_question(tmp_path):
    import samples
    s = web.Session(tmp_path)
    short = "Mintos Marketplace\n" + samples.text("mintos/01-with-income").replace("2026", "2025").replace("31.12.2025", "14.11.2025")
    kind = s.add("m.pdf", pdf(short))
    shown = s.draft(json.dumps(state({"m.pdf": kind}, used=["mintos"])))
    assert shown["folder"] == "2026" and "15 Nov 2025 to 31 Dec 2025 are missing. Download one that covers the whole year" in shown["html"]


def test_a_question_settled_in_november_is_asked_again_in_january(november, monkeypatch, tmp_path):
    s, asked = web.Session(tmp_path), state(used=["mintos"], review={"choices": {"lots": "fifo"}, "segments": {}, "settled": {}})
    s.draft(json.dumps(asked))
    for q in s.case.draft().questions:
        s.act(json.dumps({"action": "settle", "id": q.id}))
    assert not s.case.draft().questions
    with zipfile.ZipFile(io.BytesIO(s.zip(json.dumps(asked)))) as z:
        kept = json.loads(z.read("2026 preliminary/Отговори 2025 preliminary.json"))
    monkeypatch.setattr(cli, "now", lambda: datetime(2026, 1, 10))
    shown = web.Session(tmp_path / "later").draft(json.dumps(kept | {"files": {}}))
    assert shown["folder"] == "2026" and "Mintos: the Yearly tax report for 2025 is missing" in shown["html"] and shown["review"]["choices"] == {"lots": "fifo"}


def test_the_installed_app_asks_again_too(november, monkeypatch, tmp_path):
    (tmp_path / "profile.toml").write_text("year = 2025\n")
    early = cli.load(tmp_path, tmp_path / "profile.toml")
    early.saved.write_text(json.dumps({"choices": {"lots": "fifo"}, "segments": {}, "settled": {q.id: "ok" for q in early.draft().questions}}), "utf-8")
    assert not cli.load(tmp_path, tmp_path / "profile.toml").draft().questions
    monkeypatch.setattr(cli, "now", lambda: datetime(2026, 1, 10))
    final = cli.load(tmp_path, tmp_path / "profile.toml")
    assert final.draft().questions and final.review["choices"] == {"lots": "fifo"} and final.saved.name == "review.json"


def test_the_installed_app_keeps_the_choices_of_an_answer_file_without_the_mark(november, tmp_path):
    """Written by a version of the app that had no preliminary draft yet."""
    (tmp_path / "profile.toml").write_text("year = 2025\n")
    (tmp_path / "review.json").write_text(json.dumps({"choices": {"lots": "fifo"}, "segments": {}, "settled": {"x": "ok"}}))
    early = cli.load(tmp_path, tmp_path / "profile.toml")
    assert early.mark == "preliminary" and early.review == {"choices": {"lots": "fifo"}, "segments": {}, "foreign_tax": {}, "shares": {}, "filed": {}, "free": {}, "register": {}, "sold_on": {}, "not_companies": [], "countries": {}, "settled": {}}


def test_a_preliminary_list_is_not_taken_next_year(november, tmp_path):
    s = web.Session(tmp_path)
    s.draft(json.dumps(state()))
    folder, _ = s.case.write(tmp_path / "out")
    left, = (p for p in folder.iterdir() if p.name.startswith("Покупки"))
    with pytest.raises(ValueError, match="can't be filed"):
        cli.purchases(left, 2026)


def test_the_page_says_it_before_any_file(tab):  # noqa: F811
    year = max(int(o) for o in tab.locator("#year option").all_inner_texts())
    pick = lambda y: tab.get_by_label("Income year").select_option(str(y))          # the page looks at the clock each time
    for now, early in ((datetime(year, 11, 22, 12), True), (datetime(year, 12, 31, 21, 59), True), (datetime(year, 12, 31, 22, 1), False)):         # it's midnight in Bulgaria at 22:00 UTC
        tab.clock.set_fixed_time(now.replace(tzinfo=timezone.utc))
        pick(year - 1)
        assert not tab.locator("#early").is_visible()
        pick(year)
        assert tab.locator("#early").is_visible() == early and (not early or str(year) in tab.locator("#early").inner_text() and fits(tab))
    assert example.YEAR == year
