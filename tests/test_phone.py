import pytest
from test_amundi import with_statements

from bgtax import phone, report
from bgtax.readers import pdf


@pytest.mark.skipif(not phone.browser(), reason="no Chrome or Edge")
def test_pdf_is_written_next_to_the_page(tmp_path):
    page = tmp_path / "Чернова 2026.html"
    page.write_text("<!doctype html><meta charset=utf-8><h1>Чернова</h1>", "utf-8")
    assert phone.save_pdf(page).read_bytes().startswith(b"%PDF")


@pytest.mark.skipif(not phone.browser(), reason="no Chrome or Edge")
def test_a_question_is_whole_in_the_pdf(tmp_path):
    """On paper nobody can open a line, so what is behind More is printed, and what to do after a No."""
    c = with_statements(tmp_path / "a", {2026: {"PLANA2022": "12"}})
    page = tmp_path / "draft.html"
    page.write_text(report.as_html(c.draft(), c.rules), "utf-8")
    said = " ".join(pdf.text_of(phone.save_pdf(page)).split())
    assert "No: If it was in 2026, enter the payout" in said and "takes them off the list of shares" in said


def test_the_draft_does_not_depend_on_it(tmp_path, monkeypatch):
    monkeypatch.setattr(phone, "browser", lambda: None)
    assert phone.save_pdf(tmp_path / "x.html") is None
