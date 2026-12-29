"""Reads pages that are only a picture, with the real text recognition. The pictures are drawn here, with invented figures.

Needs pip install ".[pictures]". Without it these tests are skipped."""
import shutil
import socket
from decimal import Decimal as D
from pathlib import Path

import pytest

from bgtax.readers import amundi, ocr, pdf

pytestmark = pytest.mark.skipif(not ocr.available(), reason="the text recognition is not installed")

PAGE = """Employee shareholding account
SUBSCRIPTION FOR CAPITAL INCREASE
+ 1,300.00 €
Launched on the June 15, 2022
Reference number of this transaction : : O-555
DONE on June 15, 2022
SUMMARY REPORT
PLAN A
06/15/2022
+ 1,200.00 €
+ 96.0000
PLAN A
06/15/2022
+ 100.00 €
+ 8.0000
1/2"""
LONGER = """SUBSCRIPTION
+ 2,468.75 €
Launched on the July 4, 2023
Reference number of this transaction : : O-777
SUMMARY REPORT
PLAN B
07/04/2023
+ 1,975.00 €
+ 79.0000
PLAN C
07/04/2023
+ 493.75 €
+ 19.7500"""


def picture(path, *pages):
    """A PDF whose pages are pictures of the text, as a scanner or a phone makes them."""
    from PIL import Image, ImageDraw, ImageFont
    font, made = ImageFont.load_default(26), []
    for text in pages:
        image = Image.new("RGB", (1654, 2339), "white")         # A4 with 200 dots per inch
        draw = ImageDraw.Draw(image)
        for n, line in enumerate(text.splitlines()):
            draw.text((160, 160 + 60 * n), line, "black", font)
        made.append(image)
    made[0].save(path, save_all=True, append_images=made[1:], resolution=200)
    return path


@pytest.fixture
def offline(monkeypatch):
    """Any try to reach the network fails the test, also when the package catches the error."""
    tried = []

    def refuse(*args, **kwargs):
        tried.append(args)
        raise OSError("The network is blocked")
    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, refuse)
    for name in ("getaddrinfo", "gethostbyname", "create_connection"):
        monkeypatch.setattr(socket, name, refuse)
    ocr.reader.cache_clear()            # so that loading the models is watched too
    yield
    assert not tried


def test_figures_from_pictures_without_the_network(tmp_path, offline):
    text = pdf.text_of(picture(tmp_path / "a.pdf", PAGE, LONGER), pictures=[], recognise=True)
    assert text.count(ocr.MARK) == 2
    r = amundi.transactions(text, 2026, "a.pdf")
    assert [(str(x.acquired), x.cost, x.quantity, x.source) for x in r.lots] == [
        ("2022-06-15", 1200, 96, "a.pdf, O-555"), ("2022-06-15", 100, 8, "a.pdf, O-555"),
        ("2023-07-04", 1975, 79, "a.pdf, O-777"), ("2023-07-04", D("493.75"), D("19.75"), "a.pdf, O-777")]


def test_an_empty_picture_has_no_lines(tmp_path):
    import pdfplumber
    with pdfplumber.open(picture(tmp_path / "a.pdf", "")) as opened:
        assert ocr.lines(opened.pages[0]) == ""


@pytest.mark.parametrize("change", ["missing", "damaged"])
def test_a_missing_or_damaged_model_is_refused_and_not_downloaded(tmp_path, monkeypatch, offline, change):
    import rapidocr
    from rapidocr import main
    models = tmp_path / "models"
    shutil.copytree(Path(rapidocr.__file__).parent / "models", models)
    model = next(models.glob("*_rec_*.onnx"))
    model.unlink() if change == "missing" else model.write_bytes(model.read_bytes()[:-1] + b"x")
    before = {p.name: p.stat().st_size for p in models.iterdir()}
    monkeypatch.setattr(main, "root_dir", tmp_path)
    with pytest.raises(OSError, match="missing or damaged"):
        pdf.text_of(picture(tmp_path / "a.pdf", PAGE), pictures=[], recognise=True)
    assert {p.name: p.stat().st_size for p in models.iterdir()} == before
    ocr.reader.cache_clear()


def test_nothing_is_printed(tmp_path, capfd, offline):
    pdf.text_of(picture(tmp_path / "a.pdf", PAGE), pictures=[], recognise=True)
    assert capfd.readouterr() == ("", "")
