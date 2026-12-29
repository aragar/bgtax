import pytest

from bgtax import phone


@pytest.mark.skipif(not phone.browser(), reason="no Chrome or Edge")
def test_pdf_is_written_next_to_the_page(tmp_path):
    page = tmp_path / "Чернова 2026.html"
    page.write_text("<!doctype html><meta charset=utf-8><h1>Чернова</h1>", "utf-8")
    assert phone.save_pdf(page).read_bytes().startswith(b"%PDF")


def test_the_draft_does_not_depend_on_it(tmp_path, monkeypatch):
    monkeypatch.setattr(phone, "browser", lambda: None)
    assert phone.save_pdf(tmp_path / "x.html") is None
