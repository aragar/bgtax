"""The page in Bulgarian: every text of the page has a pair, and a figure or a name is the same in both languages. Invented data only.

No test can see that a pair says the opposite, such as "more" for "less". Somebody who knows Bulgarian has to read each new one."""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from bgtax import screen, web, words
from bgtax.engine import load_rules, markets
from test_page import FILES, fits, pdf, state, tab  # noqa: F401

ROOT = Path(__file__).parent.parent
ENGLISH = re.compile(r"[A-Za-z]{3}")
SENTENCE = re.compile(r"\b[a-z]{2,} [a-z]{2,}\b")            # two small words in a row, so not a name
NUMBER = re.compile(r"\d[\d.,]*\d|\d")


class Texts(HTMLParser):
    """The texts of a page, without what the page never translates: names, the words of the law and of the form."""
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.inside, self.found = [], []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag not in ("input", "br", "meta", "img", "link"):
            self.inside.append((tag, tag in ("script", "style", "textarea") or attrs.get("translate") == "no" or attrs.get("lang") == "bg"))
        if not any(x for _, x in self.inside):
            self.found += [attrs[k] for k in ("aria-label", "placeholder") if attrs.get(k)]

    def handle_endtag(self, tag):
        while self.inside and self.inside.pop()[0] != tag:       # <option> and <li> need no end
            pass

    def handle_data(self, data):
        near = next((x for tag, x in reversed(self.inside) if x), False)
        if not near and (text := " ".join(data.split())):
            self.found.append(text)


NAMES = {"bgtax", "eToro", "iuvo", *(name for name, *_ in web.USES.values()), "Revolut"}


def missing(texts):
    """What has no pair, short texts such as a button too. Names, files and codes of a market or a share have none."""
    code = re.compile(r"[A-Z0-9 .,()/:+%−-]+|[\w ./-]+\.(pdf|csv|xlsx)|[a-z0-9.-]+\.(com|bg|eu|ie)")
    return sorted({t for t in texts if ENGLISH.search(t) and not re.search("[а-я]{3}", t) and t not in NAMES and not code.fullmatch(t) and not words.bulgarian(t)})


@pytest.fixture(scope="module")
def drafts(tmp_path_factory):
    """{name: (the case, its two pages)}: the invented example, a year with many statements and open questions, and a year with nothing."""
    made = {}
    for name in ("example", "many", "nothing"):
        session = web.Session(tmp_path_factory.mktemp(name), "example" if name == "example" else "")
        entered = session.example() if name == "example" else state({n: session.add(n, pdf(t)) for n, t in FILES.items()} if name == "many" else {}, used=["ibkr", "iuvo", "bondora", "mintos"] if name == "many" else [])
        shown = session.draft(json.dumps(entered))
        made[name] = session.case, shown["html"] + shown["form"]
    return made


def test_both_sides_have_the_same_places_and_numbers():
    for part, pairs in words.pairs().items():
        for text, other in pairs.items():
            assert words.HOLE.findall(text) == words.HOLE.findall(other), text                # in the same order, so none can change places
            assert text.strip() == text and other.strip(), text
            if part == "texts" and re.search("[a-z]{4}", text):
                assert re.search("[а-яА-Я]", other) or not SENTENCE.search(text), text
            bare = [NUMBER.findall(words.HOLE.sub("", x)) for x in (text, other)]
            assert bare[0] == bare[1], f"{text}: {bare}"


def test_every_text_of_the_page_has_a_pair():
    texts = Texts((ROOT / "web/index.html").read_text("utf-8")).found
    assert len(texts) > 40 and not missing(texts)
    said = [x for value in (web.USES, web.CSV, web.GUIDES) for x in _strings(value)] + [f"{x}. You don't need it." for x in web.EXTRA.values()]
    assert len(said) > 40 and not missing(x.replace("{year}", "2026") for x in said if not re.fullmatch("[a-z0-9]+(-[a-z0-9]+)+", x))
    assert not missing(x for pair in screen.GROUPS.values() for x in pair)


def _strings(x):
    if isinstance(x, str):
        return [] if x.startswith("http") else [x]
    return [s for v in (x.values() if isinstance(x, dict) else x if isinstance(x, (list, tuple)) else []) for s in _strings(v)]


def test_every_text_of_the_script_has_a_pair():
    script = re.sub(r"(^|\s)//.*", "", (ROOT / "web/app.js").read_text("utf-8"))
    found = {m[1].replace('\\"', '"') for m in re.finditer(r'"((?:[^"\\\n]|\\.)*)"', script)} | {m[1] for m in re.finditer(r"`([^`]*)`", script)}
    found = [x.strip() for x in found if re.search(r"[A-Za-z]{2,} [a-z]|^[A-Z][a-z]+$", x.strip()) and not re.search(r"[<#>=]", x)]
    lost = [x for x in found if not any(words.bulgarian(re.sub(r"\$\{[^{}]*\}", value, x)) for value in ("3", "2026", "x.pdf"))]
    assert len(found) > 40 and set(lost) <= PIECES, set(lost) - PIECES


# What the script puts together, or what isn't shown on the page.
PIECES = {"English", "What is", "It shows where each sale was made, which can lower the tax", "not read", "\\nThe rest is too long for a report.", "read bad", "left out", "tag no",
          "✓ Matches the total", "in the statement", "Count it anyway:", "bgtax report.txt", ". Enter its income in the next step, so that it counts.",
          '${EXTRA[n.type] ?? "It shows where each sale was made, which can lower the tax"}. You don\'t need it.'}
JOINED = ["What is a.pdf", "It shows where each sale was made, which can lower the tax. You don't need it.", "2 rows not read", "2 rows left out", "✓ Matches the total in the statement",
          "✓ Matches the totals in the statement", "Count it anyway: a.pdf", "Not a statement the app knows. Enter its income in the next step, so that it counts."]


def test_what_the_script_puts_together_has_a_pair():
    assert [x for x in JOINED if not words.bulgarian(x)] == []


# Still in English: the questions of the calculation, the reasons from the law and the names of the market segments. A new text of the page doesn't belong here, it needs a pair.
LATER = re.compile("|".join(["interest that Bondora added", "Interest added but not withdrawn", "have no purchase on file", "Commissions are not added to", "until the market segment is confirmed",
                             "No tax reliefs are entered", "^TST .* at Interactive Brokers$", "The cash report shows interest", "The method code is 1"]))


def test_every_text_of_the_draft_has_a_pair(drafts):
    for name, (case, html) in drafts.items():
        draft, texts = case.draft(), Texts(html).found
        later = " ".join([*(d["explain"] for d in case.rules["decisions"].values()), *(q.text for q in draft.questions), *(s.reason for s in draft.sales), *(f"{m['mic']}: {m['name']}" for m in markets().values())])
        assert len(texts) > 200 and [x for x in missing(texts) if x not in later and not LATER.search(x)] == [], name


def test_every_choice_has_a_pair():
    big = lambda x: x[0].upper() + x[1:]
    for year in (2023, 2024, 2025, 2026):
        for about in load_rules(year)["choices"].values():
            assert not missing([big(about["title"]), *map(big, about["options"].values()), *(x["says"] + "." for x in about.get("sources", []))]), (year, about["title"])


def test_no_text_is_half_in_english_and_no_figure_changes(drafts):
    for name, (_, html) in drafts.items():
        for text in Texts(html).found:
            if other := words.bulgarian(text):
                assert NUMBER.findall(text) == NUMBER.findall(other), (text, other)
                if re.search("[а-я]", other):
                    assert not re.search(r"\b[a-z]{2,}[ \d]+[a-z]{2,}\b", re.sub("„[^“]*“", "", other)), (text, other)


VALUES = {"n": ["7", "1,234.50", "−3.10", "10%"], "cur": ["EUR", "USD"], "d": ["2026-05-04", "31.12.2026"], "day": ["4 May 2026", "31 Dec"], "t": ["Example Motors", "4.20 EUR"], "who": ["TST", "TST, ABC and Open"], "": ["Example Inc. Class B", "my-file 3.pdf"]}


def test_a_name_that_reads_like_the_page_stays_as_it_is(tmp_path):
    """A file, a platform and a note with words that have a pair."""
    session = web.Session(tmp_path)
    files = {name: session.add(name, pdf(FILES[of])) for name, of in (("Open positions.pdf", "iuvo.pdf"), ("Next.pdf", "bondora.pdf"))}
    entered = state(files, income=[{"platform": "Open again", "code": "603", "amount": "12", "currency": "EUR", "date": "2025-05-05"}])
    session.draft(json.dumps(entered))
    question = session.case.draft().questions[0].id
    shown = session.act(json.dumps({"action": "settle", "id": question, "note": "Check"}))
    html = shown["html"] + shown["form"]
    assert words.bulgarian("Open again") and words.bulgarian("Check") and html.count("Open positions.pdf") > 1 and "translate=no>Open again<" in html and "translate=no>Check<" in html
    for text in Texts(html).found:
        for name in ("Open positions.pdf", "Next.pdf"):
            assert name not in text or name in (words.bulgarian(text) or text), text
        assert text != "Check"
    assert words.bulgarian("Older purchases of Salary, Open and Share are missing.") == "Липсват по-стари покупки на Salary, Open и Share."


def test_invented_values_come_out_as_they_went_in():
    for text, other in words.pairs()["texts"].items():
        for n in range(4):
            put = {name: (its := VALUES.get(name.rstrip("0123456789"), VALUES[""]))[(n + i) % len(its)] for i, name in enumerate(words.HOLE.findall(text))}
            if not put:
                break
            said = words.bulgarian(words.HOLE.sub(lambda m: put[m[1]], text))
            assert said, (text, put)
            assert NUMBER.findall(said) == NUMBER.findall(words.HOLE.sub(lambda m: put[m[1]], text)), (text, said)
            assert all(value in said for name, value in put.items() if not name.startswith(("day", "who"))), (text, said)


def _filled():
    """Every pair with invented values in its places."""
    for text in words.pairs()["texts"]:
        for n in range(4):
            yield words.HOLE.sub(lambda m: (its := VALUES.get(m[1].rstrip("0123456789"), VALUES[""]))[n % len(its)], text)


def test_a_text_that_is_only_partly_known_stays_in_english():
    known = next(t for t in words.pairs()["texts"] if t.endswith(".") and not words.HOLE.search(t) and " " in t)
    assert words.bulgarian(known) and words.bulgarian(f"{known} Something that nobody has translated.") is None
    assert words.bulgarian("Something that nobody has translated.") is None


def test_the_browser_looks_up_the_same_words(tab, drafts):  # noqa: F811
    texts = sorted({t for _, html in drafts.values() for t in Texts(html).found} | set(JOINED) | {*_filled(), "Reading a..", "Open this is not known", "Next: Tax Report", "Older purchases of something that nobody named are missing."})
    script = (ROOT / "web/words.js").read_text("utf-8").replace("/*pairs*/{texts: {}, values: {}, names: {}}", json.dumps(words.pairs()))
    there = tab.evaluate("([script, texts]) => new Function(script + ';return inBulgarian')() && texts.map(new Function(script + ';return inBulgarian')())", [script, texts])
    assert [(t, js) for t, js in zip(texts, there) if js != words.bulgarian(t)] == []


def test_the_page_changes_its_language_and_keeps_what_you_entered(tab):  # noqa: F811
    switch, title = tab.locator("#language"), tab.locator("h1").first
    assert title.inner_text() == "Your Bulgarian tax return" and switch.inner_text() == "Български"
    tab.locator("[data-step=extra]").first.click()
    tab.locator("[data-add=income]").click()
    field = tab.locator("#income input").first
    field.fill("Interest")                                                   # what a person types is never translated
    english = tab.locator("body").inner_text()
    switch.click()
    assert title.inner_text() == "Вашата данъчна декларация" and tab.evaluate("document.documentElement.lang") == "bg" and tab.title() == "Вашата данъчна декларация"
    assert field.input_value() == "Interest" and tab.get_by_role("button", name="Изчислете данъка").is_visible() and fits(tab)
    tab.locator("#steps [data-step=files]").click()
    tab.get_by_role("button", name="Вижте пример").click()
    tab.locator("#result h1").wait_for(timeout=60000)
    tab.locator("#wait").wait_for(state="hidden")
    assert tab.locator("#result h1").inner_text() == "24.00 EUR" and tab.locator("#result .mark").inner_text() == "Пример, а не декларация" and fits(tab)
    tab.locator("#steps [data-step=form]").click()
    assert tab.get_by_role("heading", name="Пренесете го във формуляра на НАП").is_visible() and fits(tab)
    switch.click()
    assert tab.get_by_role("heading", name="Type it into NAP's form").is_visible() and tab.evaluate("document.documentElement.lang") == "en"
    tab.get_by_role("button", name="Clear example").click()
    tab.locator("#steps [data-step=extra]").click()
    assert field.input_value() == "Interest" and tab.locator("body").inner_text() == english and not tab.errors


def test_the_page_starts_in_the_language_of_the_browser(tab):  # noqa: F811
    for locale, title in (("bg-BG", "Вашата данъчна декларация"), ("de-DE", "Your Bulgarian tax return")):
        page = tab.context.browser.new_page(locale=locale)
        page.goto(tab.url)
        assert page.locator("h1").first.inner_text() == title
        page.close()


def test_names_and_what_was_open_or_done_survive_the_change(tab):  # noqa: F811
    tab.locator("#language").click()
    tab.locator("#statements").set_input_files([{"name": "Open positions.pdf", "mimeType": "application/pdf", "buffer": pdf(FILES["iuvo.pdf"].replace("2025", "2026"))}])
    tab.locator("[data-remove='Open positions.pdf']").wait_for(state="attached")
    tab.locator("#wait").wait_for(state="hidden")
    assert "Open positions.pdf" in tab.locator("#needed").inner_text() and tab.get_by_text("Прочетен изцяло", exact=True).is_visible() and fits(tab)
    tab.locator("#steps [data-step=result]").click()
    tab.locator("#result h1").wait_for(timeout=60000)
    tab.locator("#wait").wait_for(state="hidden")
    said = tab.locator("body").evaluate("n => n.textContent")
    assert said.count("Open positions.pdf") > 2 and "Отворете positions" not in said and "Откъде идва данъкът" in said
    tab.locator("#steps [data-step=files]").click()
    tab.get_by_role("button", name="Вижте пример").click()
    tab.locator("#result .mark").wait_for(timeout=60000)
    tab.locator("#wait").wait_for(state="hidden")
    tab.locator("#steps [data-step=form]").click()
    tab.get_by_role("button", name="Отворете Приложение № 8").click()
    tab.locator("#form [data-done]:visible").click()
    tab.locator("#steps [data-step=result]").click()
    tab.get_by_text("Пазари за потвърждаване", exact=True).click()
    tab.get_by_text("Предоставени заеми", exact=True).click()
    tab.get_by_role("button", name="Изяснено", exact=True).last.click()
    tab.get_by_text("Остава да изясните: 1").wait_for()
    tab.locator("#wait").wait_for(state="hidden")
    assert tab.locator("#result details[open] > summary h3").first.inner_text() == "Пазари за потвърждаване"
    tab.locator("#language").click()
    assert tab.locator("#result details[open] > summary h3").first.inner_text() == "Markets to confirm"
    tab.locator("#steps [data-step=form]").click()
    assert "Appendix 8" in tab.locator(".sheet.ok").inner_text() and not tab.errors            # its figures are the same, so it's still done
