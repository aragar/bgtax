"""The page in Bulgarian: every text of the page has a pair, and a figure or a name is the same in both languages. Invented data only.

No test can see that a pair says the opposite, such as "more" for "less". Somebody who knows Bulgarian has to read each new one."""
import ast
import csv
import itertools
import json
import re
import tomllib
from html.parser import HTMLParser
from pathlib import Path

import pytest

from bgtax import cli, recognise, report, screen, web, words
from bgtax.engine import FREE, markets
from bgtax.readers import loans, mintos_csv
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
    assert len(said) > 40 and not missing(x.replace("{year}", "2026") for x in said if x not in cli.READERS)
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


def test_every_text_of_the_draft_has_a_pair(drafts):
    for name, (_, html) in drafts.items():
        texts = Texts(html).found
        assert len(texts) > 200 and missing(texts) == [], name


# Files whose texts are never on the page: other programs of the installed app, and what is looked for in a statement.
ELSEWHERE = {"compare", "mask", "ocr", "example", "workbooks", "__main__"}
# The same in the other files: about the settings file, the command line and the review screen of the installed app, the words of a statement, and the downloaded files, which stay in English.
# A few are never said that way, because two choices in one sentence always go together, or are cut in another place than their pair.
NOT_SHOWN = {
    *mintos_csv.INTEREST, *(name for names in mintos_csv.KINDS.values() for name in names), *loans.DEBITUM_LINES, "Opening Investments as at", "Closing Investments as at",          # words in the file
    "A sale under tax_free needs …", "Add it, or purchases and sales of those years are missing.", "Add them, or purchases and sales of that year are missing.",
    "Also saves “…”, NAP's form with these figures in it", "Also saves “…”, NAP's form with these figures in it, and “…”, your list of shares for NAP's site", "Applies to the Secondary Market transactions.",
    "Business capital loss", "Campaign rewards and bonuses", "Early withdraw fees iuvoSAVE", "Secondary market fees", "Counted as taxable until the market segment is confirmed.…", "Counted as taxable until you say where that was.…", "Counted as taxable.…", "Currency conversion fee", "Currency conversion from amount",
    "Currency conversion to amount", "Currency: … is not the code of a currency", "Custom stock distribution", "Delete it from the profile", "Dividends paid by foreign corporations",
    "Dividends paid by us corporations", "Download one that covers the whole year.…", "Draft a Bulgarian personal tax return from statements.", "Draft written to ….", "FX rate at close (USD)",
    "FX rate at open (USD)", "For … it can be …", "French transaction tax", "ISIN: … is not an ISIN", "If it counted the sale with a purchase price of zero, this purchase was never deducted.…",
    "If it is what was left after foreign tax, enter that tax, and if there was none, enter 0", "If some was withheld, enter it, and if there was none, enter 0",
    "If you declared the sale with a purchase price of zero, this purchase was never deducted.…", "If you still owned older … after that, the purchase price in the draft are wrong.",
    "If you still owned older … after that, the units and their purchase price in the draft is wrong.", "Income statement for period (?:[-–] )?… ?[-–] ?…", "Interest for shares that you lent", "Interest on cash",
    "It can be ….", "It each say what you owned when … began.", "It is a filed return.", "It is for …", "It is listed as an earlier document, but its year … is not before …",
    "It is listed as an earlier year, but its year … is not before …", "It is …", "It uses a filed return of an even earlier year.", "Its lines are …", "Loss(?: from secondary market)?", "NAP's form for …",
    "NAP's form with its figures,", "NAP's form with its figures, your list of shares as an Excel file for NAP's site,", "Name last year's under earlier_documents",
    "Name the folder that the app saved for … instead, with the file Покупки за …….csv", "New card cost", "No. of shares", "Not in the form", "Payouts in …/profile.toml", "Price per share",
    "Profit(?: from secondary market)?", "Reference number of this transaction", "Reference number of this transaction : : O-", "Replaces the draft and workbooks in …", "Rows {} are more than {}.", "Saved to ….",
    "Saves to …", "Secondary market gains", "Secondary market losses", "Stamp duty reserve tax", "Stock split close", "Stock split open", "Take profit rate", "The app saves one", "The interest, received",
    "The law doesn't say.…", "The law only says the date of transfer.…", "The law only says the date of transfer.… So it is in the list of what you own.", "They don't show the same: …; and … more.",
    "Total earned income", "US dollar trade outside the EU venues the app knows", "Under [own_health], write sales_advance, sales_final, income_advance and income_final as sums of 0 or more",
    "Under [reliefs], write amount as a sum of 0 or more, and paid_without_cash as true or false", "Unknown choice … = …", "Unknown choice … = ….", "Unknown document type ….", "Unknown policy ….",
    "Unsupported rate row: …", "Use cautious or alternative", "Write [[sold_on]] in two pairs of brackets, each time with isin, platform and market", "Write [[tax_free]] in two pairs of brackets, once for each sale", "Write the symbol as the statement does",
    "a dividend or the foreign tax on it was corrected later, so the app can't tell how much of the tax on each payment the tax treaty allows.", "enter an amount, such as 1234.56",
    "on the day of the sale, ESMA's register listed it on none of the segments that the app knows", "partial has to be true or false", "partial is not for the type ….", "payslip of … must be true or false",
    "sold on ….", "the column now_at of … should look like Revolut 5; Interactive Brokers 3", "the … units of …", "your documents show only what was left after foreign tax.",
    "… Download one that covers the whole year.", "… added in …", "… are gone.", "… at …", "… at …, sold", "… before …", "… for …", "… for … split on ….", "… for … …", "… in … sales…", "… in … sale…",
    "… is listed as an earlier document, but its year … is not before …", "… is listed as an earlier year, but its year … is not before …", "… is …", "… of them at …", "… paid abroad",
    "… payment in the sheet … that are not a dividend from a share: ….", "… payments in the sheet … that is not a dividend from a share: ….", "… questions to settle.", "… received, …", "… units for … … on …",
    "… units of … for … … on …", "… units on …", "… uses a filed return of an even earlier year.", "… … on …, … or … …", "…, not ….", "…, number …", "…, sales of loans", "…, sheet …", "…, split … for … on …:",
    "…, “…”, with … row.", "…, “…”, with … rows.", "…can be from ….", "…… by hand.",
}
GAP = "\0"                                                         # what a text has in place of a value


def _all(x):
    """Every text that an expression can give, with a gap for each value."""
    if isinstance(x, ast.Constant):
        return [x.value if isinstance(x.value, str) else GAP]
    if isinstance(x, ast.FormattedValue):
        return _all(x.value)
    if isinstance(x, ast.JoinedStr):
        return _joined(x.values)
    if isinstance(x, ast.IfExp):
        return _all(x.body) + _all(x.orelse)
    if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add):
        return _joined([x.left, x.right])
    if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Mult) and (said := [y for y in (x.left, x.right) if isinstance(y, ast.JoinedStr) or isinstance(getattr(y, "value", None), str)]):
        return ["", *_all(said[0])]
    return [GAP]


def _joined(parts):
    out = [""]
    for part in parts:
        out = [a + b for a in out for b in _all(part)][:300]
    return out


def _outer(node, inside=False):
    """The expressions that give a text and aren't a part of a longer one."""
    gives = isinstance(node, (ast.JoinedStr, ast.IfExp, ast.BinOp)) or isinstance(getattr(node, "value", None), str)
    if gives and not inside:
        yield node
    for child in ast.iter_child_nodes(node):
        yield from _outer(child, gives or inside and isinstance(node, ast.FormattedValue))


def said_by_the_app():
    """The sentences of all texts, without the name of a file before them. A reader's `wrong` puts the file and the row there."""
    found = {}
    for path in sorted((ROOT / "src/bgtax").rglob("*.py")):
        if path.stem not in ELSEWHERE:
            tree = ast.parse(path.read_text("utf-8"))
            notes = {id(x.body[0].value) for x in ast.walk(tree) if isinstance(x, (ast.Module, ast.FunctionDef, ast.ClassDef)) and x.body and isinstance(x.body[0], ast.Expr)}
            wrong = {id(x.args[0]) for x in ast.walk(tree) if isinstance(x, ast.Call) and getattr(x.func, "attr", "") == "wrong" and x.args}
            raised = {id(y) for x in ast.walk(tree) if isinstance(x, ast.Raise) and getattr(getattr(x.exc, "func", None), "id", "") in ("UnreadableStatement", "ValueError") for y in x.exc.args}
            for x, text in ((y, t) for y in _outer(tree) if id(y) not in notes for t in _all(y)):
                if not re.search(r"[<\\\n^|]", text):
                    for s in words.SENTENCES.split(report.on_the_page(text)):
                        s = re.sub(f"^{GAP}+ (?=[A-Z])", "", s.strip(" "))
                        own = re.sub(f"^{GAP}(, (row|sheet) {GAP})*: ", "", s)
                        if id(x) in raised and s.startswith(f"{GAP} "):          # on the card of the file its name is "It"
                            found["It" + s[1:]] = path.stem
                        if own != s or id(x) in wrong or re.match(rf"[A-Z{GAP}'\"]", s):
                            found[own] = path.stem
    return {s for s in found if re.search(r"\b[a-z]{2,}[ ,]+([a-z']{2,}\b|\0)|\0 [a-z]{2,} [a-z]{2,}", s)}


def unpaired(sentences):
    """The sentences without a pair. One with values can also be cut in another place than its pair, but its own words have to stand in one pair, in this order."""
    keys = [k for part in words.pairs().values() for k in part]
    keys = list(dict.fromkeys(x.rstrip(".") for k in keys for x in (k, *words.SENTENCES.split(k))))
    letters = lambda text: len(re.sub("[^A-Za-z]", "", text))
    whole = [(letters("".join(words.HOLE.split(k)[::2])), re.compile("".join(".+?" if i % 2 else re.escape(x) for i, x in enumerate(re.split(r"['\"“]?\{(\w+)\}['\"”]?", k))), re.S | re.I)) for k in keys]
    lines = "\n".join(words.HOLE.sub("~", k) for k in keys)
    lost = []
    for s in sentences:
        plain = s.rstrip(".")
        if any(own >= .75 * letters(plain) and key.fullmatch(plain) for own, key in whole):
            continue
        parts = [p for p in re.split(f"[{GAP}]", plain) if letters(p)]
        if GAP not in plain or letters(plain) < 12 or not re.search("(?i)" + "[^\n]*?".join((r"\b" if p[0].isalpha() else "") + re.escape(p) for p in parts), lines):
            lost.append(s)
    return lost


def test_what_can_prove_a_tax_free_sale_has_a_pair():
    assert not missing(f"It can be {shows}, for example." for _, _, shows, _ in FREE.values())


def test_every_question_reason_and_message_has_a_pair():
    """What the calculation and the readers put together. Drafts from tests don't reach all of it."""
    said = said_by_the_app()
    lost = {s.replace(GAP, "…") for s in unpaired(said)}
    assert len(said) > 900 and lost - NOT_SHOWN == set(), sorted(lost - NOT_SHOWN)


def test_every_reason_from_the_law_and_every_market_has_a_pair():
    for path in sorted((ROOT / "src/bgtax/rules").glob("*.toml")):
        rules = tomllib.loads(path.read_text("utf-8"))
        said = [d["explain"] for d in rules["decisions"].values()]
        for choice in rules["choices"].values():
            said += [x for k, v in choice.items() if k not in ("cautious", "alternative", "start", "renamed", "in_use", "sources") for x in _strings(v)] + [x["says"] + "." for x in choice.get("sources", [])] + [f"the choice in use is {choice.get('in_use', 'not the advisable one')}."]
        assert len(said) > 40 and not missing(report.on_the_page(x) for x in said), path.name
    named = [f"{m['mic']}: {m['name']}" for m in markets().values() if re.search(r"\b[a-z]{2,}", m["name"])]
    with (ROOT / "src/bgtax/data/venues.csv").open(encoding="utf-8") as file:
        named += [text for row in csv.DictReader(file) if row["note"] for text in (row["note"], f"{row['name']}: {row['note']}")]
    assert len(named) > 40 and not [x for x in named if not words.bulgarian(x)]


def test_no_text_is_half_in_english_and_no_figure_changes(drafts):
    for _, html in drafts.values():
        for text in Texts(html).found:
            if other := words.bulgarian(text):
                assert NUMBER.findall(text) == NUMBER.findall(other), (text, other)
                if re.search("[а-я]", other):
                    assert not re.search(r"\b[a-z]{2,}[ \d]+[a-z]{2,}\b", re.sub("„[^“]*“", "", other)), (text, other)


VALUES = {"s": ["Cash Report not found"], "file": ["my-file 3.pdf", "b.csv, c.xlsx"], "n": ["7", "1,234.50", "−3.10", "10%"], "cur": ["EUR", "USD"], "d": ["2026-05-04", "31.12.2026"], "day": ["4 May 2026", "31 Dec"], "t": ["Example Motors", "4.20 EUR"], "who": ["TST", "TST, ABC and Open"], "": ["Example Inc. Class B", "TST"], "q": ["my-file 3.pdf", "Fund for all"]}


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
    for text in words.pairs()["texts"]:
        for n in range(4):
            put = {name: (its := VALUES.get(name.rstrip("0123456789"), VALUES[""]))[(n + i) % len(its)] for i, name in enumerate(words.HOLE.findall(text))}
            if not put:
                break
            said = words.bulgarian(words.HOLE.sub(lambda m: put[m[1]], text))
            assert said, (text, put)
            assert NUMBER.findall(said) == NUMBER.findall(words.HOLE.sub(lambda m: put[m[1]], text)), (text, said)
            assert all(value in said for name, value in put.items() if not name.startswith(("day", "who", "s"))), (text, said)


def _filled():
    """Every pair with invented values in its places."""
    for text in words.pairs()["texts"]:
        for n in range(4):
            yield words.HOLE.sub(lambda m: (its := VALUES.get(m[1].rstrip("0123456789"), VALUES[""]))[n % len(its)], text)


def test_the_full_stop_at_the_end_makes_no_difference():
    for text in ("There are no rules for 2031 yet", "It covers 2026-02-01 to 2026-12-31. It must start on 2026-01-01 and end in 2026", "Settled", "The tax is the same", "It covers more than 2026", "a.pdf: It is not for 2026"):
        said = words.bulgarian(text + ".")
        assert said.endswith(".") and ".." not in said and words.bulgarian(text) == (said if said.endswith("г.") else said[:-1])


def _about_a_file():
    """What a reader says about a file, the way its card and the draft show it: "It …", and with the name of the file before it."""
    for text in words.pairs()["texts"]:
        if text.startswith(("It ", "Its ")):
            alone = words.HOLE.sub(lambda m: VALUES.get(m[1].rstrip("0123456789"), VALUES[""])[0], text)
            yield from (alone, *(f"{file}: {alone.rstrip('.')}." for file in ("a.pdf", "my statement 2026.csv", "a.xlsx, row 7")))


def test_a_message_about_a_file_is_never_half_in_english():
    said = {text: words.bulgarian(text) for text in _about_a_file()}
    assert len(said) > 300 and {text: other for text, other in said.items() if not other or re.search(r"\bIts? ", other) or ".." in other} == {}
    for text in ("a.pdf: It is something that nobody has translated for 2026.", "It is something for 2026"):
        assert words.bulgarian(text) is None


def test_a_list_is_translated_item_by_item():
    traded = ["5 TST bought on 2025-03-04 for 100.00 EUR", "a dividend of 5.00 EUR from TST on 2025-05-04", "3 ABC sold on 2025-03-05 for 90.00 EUR"]
    differ = ["TST bought on 2025-03-04, 5 or 6 EUR", "TST sold on 2025-03-04, 5 or 6 EUR", "TST bought on 2025-03-05, 5 or 6 EUR"]
    paid = ["4.25 USD from TST on 2025-03-04", "1.00 USD from ABC on 2025-04-04", "2.00 USD from XYZ on 2025-05-04"]
    for start, items in (("Both files show", traded), ("They don't show the same", differ), ("No account statement of Revolut has a dividend for", paid)):
        for these in itertools.chain.from_iterable(itertools.permutations(items, n) for n in (1, 2, 3)):
            for more in ("", "; and 2 more"):
                said = words.bulgarian(start + (" " if start.endswith("for") else ": ") + "; ".join(these) + more + ".")
                assert said and not re.search(r"\b(from|on|for|or|bought|sold|and|more|dividend)\b", said), said
    assert words.bulgarian("Both files show: 5 TST bought on 2025-03-04 for 100.00 EUR; something that nobody has translated.") is None


def test_a_source_can_be_a_line_of_a_file_or_what_you_typed_in():
    for source in ("my return.pdf, Акции 1", "amundi.pdf, Amundi Funds Global Equity", "a.pdf, page 3", "entered by you", "a.pdf, entered by you"):
        for text in (f"5 TST of 2024-03-04 in {source} count as owned when you sold on 2025-03-04.", *(f"The app doesn't know at which broker you bought these TST: 2024-03-04 in {source}{more}." for more in ("", ", 2024-05-04 in b.csv", f", 2024-05-04 in {source}, 2024-06-04 in b.csv", ", 2024-05-04 in b.csv and 3 more"))):
            assert (said := words.bulgarian(text)) and not re.search(r"\b(in|and|more|entered)\b", said), (text, said)


def test_what_another_csv_is_has_a_pair():
    said = [recognise.other(text) for text in ("Statement\tHeader\n", "Statement,Header,Field\n", 'Statement,Header,Field\nStatement,Data,Title,"Realized Summary"\n')]
    assert len(set(said)) == 3 and all(said) and not [x for x in said if not words.bulgarian(f"This is {x}")]


def test_a_name_never_takes_words_of_the_app():
    for text in ("The draft uses my-file 3.pdf and leaves that thing out of it.", "The order can be wrong.", "It can be TST.", "It fits"):
        assert words.bulgarian(text) is None, text


def test_a_text_that_is_only_partly_known_stays_in_english():
    known = next(t for t in words.pairs()["texts"] if t.endswith(".") and not words.HOLE.search(t) and " " in t)
    assert words.bulgarian(known) and words.bulgarian(f"{known} Something that nobody has translated.") is None
    assert words.bulgarian("Something that nobody has translated.") is None


def test_the_browser_looks_up_the_same_words(tab, drafts):  # noqa: F811
    texts = sorted({t for _, html in drafts.values() for t in Texts(html).found} | set(JOINED) | {*_filled(), *_about_a_file(), "Reading a..", "Open this is not known", "Next: Tax Report", "There are no rules for 2031 yet", "There are no rules for 2031 yet.", "The tax is the same", "a.csv: Cash Report not found", "Older purchases of something that nobody named are missing.",
                    f"The app doesn't know at which broker you bought these TST: {', '.join(f'2024-0{n}-04 in {x}' for n, x in enumerate(['entered by you', 'my return.pdf, Акции 1', 'a.pdf, page 3', 'b.csv', 'entered by you'], 1))} and 3 more."})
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
