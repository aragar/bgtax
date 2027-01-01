"""Can everyone read and use the pages? On a computer and on a phone, in light and in dark, in English and in Bulgarian. Invented data only."""
from decimal import Decimal as D

import pytest

pytest.importorskip("playwright.sync_api")
import readable  # noqa: E402
from test_browser import tab as review  # noqa: E402,F401
from test_guide import draft  # noqa: E402
from test_page import FILES, put, tab  # noqa: E402,F401
from test_screen import site  # noqa: E402,F401

from bgtax import guide, report, screen  # noqa: E402
from bgtax.cli import load_rules  # noqa: E402
from bgtax.model import Gain  # noqa: E402

GOOD = """<main><h1>Tax</h1><p class=soft>Some words, and <a href="#a">a link</a> in them</p><p>{}</p>
<label>Year <select><option>2026</select></label> <input aria-label="Note" placeholder="Note"> <label><input type=checkbox> Salary</label>
<button disabled style="color:#999">Save</button> <details><summary>Why</summary><p style="font-size:2px">Closed</p></details>
<div style="overflow-x:auto"><p style="width:2000px">A wide table in a box of its own</p></div></main>"""


def open_all(page):
    page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")


def check(page, *where):
    found = readable.faults(page) + readable.keyboard(page)
    assert not found, (*where, found)


@pytest.mark.parametrize("fault, says", [
    ("", None),
    # #808080 has a luminance of 0.216 and the page one of 0.901, so 0.951 / 0.266. In the dark it's 0.266 / 0.057 = 4.6
    ("<span style='color:#808080'>Grey</span>", ["contrast of 3.6: <span> Grey (light)"]),
    ("<b style='color:#808080;font-size:19px'>Grey</b>", None),          # large text needs only 3
    ("<span style='opacity:.5'>Pale</span>", ["contrast of 3.2: <span> Pale (light)"]),                   # halfway between both it is 0.248, so 0.951 / 0.298
    ("<style>.weak::placeholder{color:#808080}</style><input class=weak aria-label=Sum placeholder=Sum>", ["contrast of 3.9: <input> Sum (light)", "contrast of 4.1: <input> Sum (dark)"]),           # 1.05 / 0.266 on white
    ("<span style='font-size:11px'>Small</span>", ["text of 11 pixels: <span> Small (light and dark)"]),
    ("<button style='min-height:0;padding:0;line-height:20px;border:0'>Go</button>", ["pixels to tap: <button> Go (light and dark)"]),
    ("</p><p><a href='#b'>Alone</a>", ["pixels to tap: <a> Alone (light and dark)"]),
    ("<input id=sum>", ["no label: <input> sum (light and dark)"]),
    ("<input id=sum placeholder=Sum>", ["no label: <input> sum (light and dark)"]),
    ("<button>&nbsp;</button>", ["no label: <button>"]),
    ("<button tabindex=-1>Go</button>", ["not reached with the keyboard: <button> Go (light and dark)", "not reached with the keyboard: <button> Go"]),
    ("<span style='cursor:pointer'>Go</span>", ["only for the mouse: <span> Go (light and dark)"]),
    ("<label style='display:block;padding:9px'>Add a file<input type=file style='display:none'></label>", ["only for the mouse, because its field is hidden: <label> Add a file (light and dark)"]),
    ("<label>Add a file<input type=file style='position:absolute;width:1px;height:1px;opacity:0'></label>", ["no ring when the keyboard is on it: <input>"]),
    ("<label>Day <input type=date></label>", None),
    ("<input id=trap aria-label=Sum onkeydown='event.preventDefault()'>", ["the keyboard can't leave: <input> trap"]),
    ("<button style='outline:0'>Go</button>", ["no ring when the keyboard is on it: <button> Go"]),
    ("<span style='display:block;width:1300px'>Wide</span>", ["pixels wider than the screen: <span> Wide (light and dark)"])])
def test_it_finds_what_is_wrong_and_only_that(review, fault, says):  # noqa: F811
    review.goto("about:blank")              # the review screen runs no scripts, so neither would this page
    review.set_content(f"<!doctype html><meta name=viewport content='width=device-width'><style>{screen.CSS}body{{overflow-x:clip}}</style>" + GOOD.format(fault))
    found = readable.faults(review) + readable.keyboard(review)
    assert len(found) == len(says or []) and all(x in y for x, y in zip(says or [], found)), found


def test_the_review_screen(review):  # noqa: F811
    check(review, "as it opens")
    open_all(review)
    check(review, "all open")


def test_files_and_what_you_type(tab):  # noqa: F811
    put(tab, *FILES)
    open_all(tab)
    check(tab, "files")
    tab.locator("#steps [data-step=extra]").click()
    open_all(tab)
    for button in tab.locator("[data-add]:visible").all():
        button.click()
    check(tab, "what you type")
    tab.locator("#language").click()
    check(tab, "what you type", "bg")
    tab.locator("#steps [data-step=files]").click()
    tab.locator("[data-copy]:visible").first.click()
    tab.locator("dialog[open]").wait_for()
    check(tab, "the copy for a report")


def test_every_step_of_the_page(tab):  # noqa: F811
    switch = tab.locator("#language")
    for step in ("files", "extra", "result", "form"):
        if step == "result":
            tab.locator("#steps [data-step=files]").click()
            tab.get_by_role("button", name="Try an example").click()
            tab.locator("#result h1").wait_for(timeout=60000)
            tab.locator("#wait").wait_for(state="hidden")
        tab.locator(f"#steps [data-step={step}]").click()
        for language in ("en", "bg"):
            assert tab.evaluate("document.documentElement.lang") == language
            check(tab, step, language)
            open_all(tab)
            check(tab, step, language, "all open")
            switch.click()
    for button in tab.locator("#form [data-open]:visible").all():
        button.click()
        check(tab, "form", tab.locator("#form section:visible > h2").inner_text())
        tab.locator("#form section:visible").get_by_role("button", name="All pages").click()


@pytest.mark.parametrize("made", [report.as_html, guide.as_html], ids=["draft", "form"])
def test_the_saved_files(review, made, tmp_path):  # noqa: F811
    path = tmp_path / "saved.html"
    path.write_text(made(draft(more=dict(gains=[Gain("iuvo", D("12.10"), D("3.20"), "EUR", "iuvo.pdf")])), load_rules(2026)), "utf-8")
    review.goto(path.as_uri())
    for button in review.locator("[data-open]:visible").all() or [None]:
        if button:
            button.click()
        open_all(review)
        check(review, made.__module__)
        if button:
            review.get_by_role("button", name="All pages").locator("visible=true").click()
