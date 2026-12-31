"""The review screen in a real browser. Skipped where Playwright isn't installed. Invented data only."""
import os

import pytest

playwright = pytest.importorskip("playwright.sync_api")
from test_screen import site  # noqa: E402,F401


@pytest.fixture(params=[(1200, 800), (360, 740)], ids=["computer", "phone"])
def tab(request, site):  # noqa: F811
    with playwright.sync_playwright() as p:
        path = os.environ.get("BGTAX_CHROME")
        browser = p.chromium.launch(executable_path=path) if path else p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": request.param[0], "height": request.param[1]})
        page.asked, page.errors = [], []
        page.on("request", lambda r: page.asked.append(r.url))
        page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" else None)
        page.goto(site[0].address)
        yield page
        browser.close()


def test_settle_choose_and_save(tab):
    assert tab.locator("h1").inner_text() == "145.00 EUR"         # 95 of income tax and 50 on the dividend
    tab.get_by_text("Employee plan", exact=True).click()
    tab.get_by_role("button", name="Settled").locator("visible=true").click()
    tab.get_by_role("button", name="interest (603)").click()       # the other question is only about the country of the dividend
    assert tab.locator("h1").inner_text() == "190 EUR" and tab.get_by_text("Everything is settled").is_visible()
    tab.get_by_role("button", name="Save", exact=True).click()
    assert "Saved to" in tab.get_by_role("status").inner_text()
    tab.get_by_role("button", name="Save again").click()
    assert "Saved to" in tab.get_by_role("status").inner_text()
    assert not tab.errors


def test_it_fits_and_loads_nothing_from_outside(tab):
    for group in tab.locator("details").all():
        group.evaluate("d => d.open = true")
    assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert all(u.startswith("http://127.0.0.1:") for u in tab.asked)
