"""Lendermarket, PeerBerry, Crowdestor, Debitum and a Robocash Word file. Every figure is invented."""
import re
import zipfile
from decimal import Decimal as D

import pytest

import pdfs
import samples
from bgtax import recognise
from bgtax.readers import loans, p2p
from bgtax.readers.pdf import UnreadableStatement, text_of

LENDERMARKET = samples.text("lendermarket/01-itemised")
OLDER = samples.text("lendermarket/02-older")
PEERBERRY = samples.text("peerberry/01-income")
CROWDESTOR = samples.text("crowdestor/01-numbered")
FIRST = samples.text("crowdestor/02-first")
DEBITUM, PENALTIES = (samples.text(f"debitum/{name}") for name in ("01-interest-with-tax", "02-penalties-and-other-changes"))


def amounts(r):
    return [(i.code, i.amount) for i in r.income]


def test_lendermarket():
    assert amounts(loans.lendermarket(LENDERMARKET, 2026, "l")) == [("603", 100), ("late_fee", 10), ("606", 1)]
    assert amounts(loans.lendermarket(OLDER, 2026, "l")) == [("603", 1100), ("606", 0)] == amounts(loans.lendermarket(OLDER.replace("31.12.2026", "31.12.2026. "), 2026, "l"))


def test_peerberry():
    assert amounts(loans.peerberry(PEERBERRY, 2026, "p")) == [("603", D("1200.50"))]
    assert amounts(loans.peerberry("period starting 2026-01-01\nending 2026-12-31 is:\nIncome – 5.00 EUR.\n", 2026, "p")) == [("603", 5)]
    assert amounts(loans.peerberry(PEERBERRY.replace("the\nperiod from", "the period\nfrom").replace("Income:", "Interest income:"), 2026, "p")) == [("603", D("1200.50"))]


@pytest.mark.parametrize("read, text, heading", [
    (loans.lendermarket, LENDERMARKET, "operations on Lendermarket from 01.01.2026 - 31.12.2026"), (loans.lendermarket, OLDER, "operations on Lendermarket from 1.01.2026 - 31.12.2026"),
    (loans.peerberry, PEERBERRY, "period from 2026-01-01 to 2026-12-31"), (loans.crowdestor, CROWDESTOR, "received the following income in the period from 01/01/2026 to 31/12/2026"),
    (loans.crowdestor, FIRST, "received the following income in the period from 01/01/2026 to 31/12/2026"), (loans.debitum, DEBITUM, "Report date from (inclusive): 2026-01-01"), (loans.debitum, DEBITUM, "Report date to (inclusive): 2026-12-31")])
def test_a_heading_can_break_at_any_space(read, text, heading):
    whole, words = amounts(read(text, 2026, "x")), heading.split(" ")
    for n in range(1, len(words)):
        assert amounts(read(text.replace(heading, " ".join(words[:n]) + "\n" + " ".join(words[n:])), 2026, "x")) == whole


def test_crowdestor():
    r = loans.crowdestor(CROWDESTOR, 2026, "c")
    assert amounts(r) == [("603", 10), ("606", 5)] and [(g.gains, g.losses) for g in r.gains] == [(5, 1)]
    r2 = loans.crowdestor(FIRST, 2026, "c")
    assert amounts(r2) == [("603", 10), ("606", 5)] and r2.gains == r.gains
    assert [q.text.split(" EUR")[0] for q in r.questions + r2.questions] == ["Crowdestor shows 4.00"] * 2     # lost principal is never deducted


@pytest.mark.parametrize("old, new, says", [
    ("Paid interest** 36.4", "Paid interest** 46.4", "do not add up"), ("withheld -1.82", "withheld 1.82", "do not add up"), ("period: 50.0", "period: 51.0", "do not add up"), ("increases during reporting period: 0.0", "increases during reporting period: 1.0", "do not add up"),
    ("withheld -1.82\n", "withheld -1.82\nSolidarity tax withheld -3\n", "a line the app doesn't know: Solidarity tax withheld -3"), ("Income tax withheld -1.82\n", "", "Expected one value for Income tax withheld, found 0"),
    ("withheld -1.82\n", "withheld -1.82\nIncome tax withheld -2.0\n", "Expected one value for Income tax withheld, found 2"), ("-1.82", "-1,82", "not in a form"), ("2014/65/EU shall", "2014/65/EU shall tax 12", "a line the app doesn't know"),
    ("Balance on 2026-12-31", "Balance on 2026-12-30", "Expected one value for Balance on, found 0"), ("Balance on 2026-01-01", "Balance on 2026-01-02", "Expected one value for Balance on, found 0"), ("to (inclusive): 2026-12-31", "to (inclusive): 2026-11-30", "does not cover the whole of 2026"),
    ("from (inclusive): 2026-01-01", "from (inclusive): 2025-12-31", "does not cover the whole of 2026"), (DEBITUM, DEBITUM * 2, "more than one statement"),
    ("Paid interest** 36.4", "Paid interest** -36.4", "add up"), ("increases during reporting period: 0.0\n", "increases during reporting period: -1.0\n", "add up")])
def test_debitum_refuses(old, new, says):
    assert old in DEBITUM
    with pytest.raises(UnreadableStatement, match=re.escape(says)):
        loans.debitum(DEBITUM.replace(old, new), 2026, "d")


def test_debitum_refuses_what_makes_no_sense_although_it_adds_up():
    for changes, says in (({"interest** 36.4": "interest** 0.0", "2026-12-31 194.58": "2026-12-31 158.18"}, "it shows tax, but no interest"), ({"interest** 36.4": "interest** -36.4", "2026-12-31 194.58": "2026-12-31 121.78"}, "an income is negative"),
                          ({"-1.82": "1.82", "2026-12-31 194.58": "2026-12-31 198.22"}, "an income is negative"), ({"increases during reporting period: 0.0": "increases during reporting period: -5.0", "2026-12-31 194.58": "2026-12-31 189.58"}, "an income is negative")):
        text = DEBITUM
        for old, new in changes.items():
            assert old in text
            text = text.replace(old, new)
        with pytest.raises(UnreadableStatement, match=says):
            loans.debitum(text, 2026, "d")


def test_debitum_without_tax_or_income():
    """Zero is a figure too: nothing is taxed, and nothing is asked but to compare the file."""
    free = loans.debitum(DEBITUM.replace("-1.82", "0.0").replace("194.58", "196.4"), 2026, "d")
    assert recognise.kind(DEBITUM) == "debitum"
    assert [(i.code, i.amount, i.tax, i.taxed) for i in free.income] == [("notes", D("36.4"), 0, 0)]
    late = loans.debitum(PENALTIES.replace("-1.5", "0.0").replace("114.2", "115.7"), 2026, "d")
    assert [(i.code, i.tax, i.country) for i in late.income] == [("notes", 0, "LV"), ("late_fee", 0, ""), ("606", 0, "")] and "foreign tax" not in [q.topic for q in late.questions]
    none = loans.debitum(DEBITUM.replace("-1.82", "0.0").replace("36.4", "0.0").replace("194.58", "160.0"), 2026, "d")
    assert none.income == [] and [q.topic for q in free.questions] == [q.topic for q in none.questions] == ["new file"]


@pytest.mark.parametrize("closing, says", [("1110.02", None), ("1110.03", "0.03 EUR higher than"), ("1109.97", "0.03 EUR lower than"), ("1200.0", "90.00 EUR higher than")])
def test_debitum_when_the_investments_change_by_themselves(closing, says):
    """800 + 400 - 90 = 1110. Each figure is rounded by itself, so up to two cents are nothing."""
    asked = [q.text for q in loans.debitum(DEBITUM.replace("1110.0", closing), 2026, "d").questions if q.topic == "write-offs"]
    assert says in asked[0] if says else asked == []


def test_debitum_on_part_of_a_year():
    """Only if the person says so, and the balances have to be of its own days."""
    early = DEBITUM.replace("2026-12-31", "2026-11-30")
    assert loans.debitum(early, 2026, "d", partial=True).income == loans.debitum(DEBITUM, 2026, "d").income


def test_debitum_rounds_the_parts_of_the_tax_to_its_sum():
    """1 on 24 + 7: 24 / 31 of it is 0.774, so 0.77 and 0.23."""
    parts = loans.debitum(PENALTIES.replace("penalty** 6.0", "penalty** 7.0").replace("-1.5", "-1.0").replace("114.2", "115.7"), 2026, "d").income
    assert [(i.code, i.tax) for i in parts[:2]] == [("notes", D("0.77")), ("late_fee", D("0.23"))]


@pytest.mark.parametrize("read, text", [
    (loans.lendermarket, LENDERMARKET.replace("Interest 100", "Interest 90")), (loans.lendermarket, LENDERMARKET.replace("01.01.2026", "01.02.2026")),
    (loans.peerberry, PEERBERRY.replace("to 2026-12-31 is", "to 2026-06-30 is")), (loans.peerberry, PEERBERRY.replace("Income:", "Result:")),
    (loans.lendermarket, LENDERMARKET + "- Tax withheld 15.00 €\n"), (loans.lendermarket, LENDERMARKET.replace("100.00 €", "100.00 € 200.00 €")),
    (loans.lendermarket, OLDER + "Late payment fees 12.00\n"), (loans.lendermarket, OLDER + "Late payment fees USD 12\n"), (loans.lendermarket, OLDER + "Late payment fees EUR\n12\n"),
    *[(loans.peerberry, PEERBERRY + line + "\n") for line in ("Tax withheld: 3.00 EUR.", "Income tax withheld: 3.00 EUR.", "Income from bonuses: 9.00 EUR.", "Tax withheld: 3 EUR.", "Tax withheld: EUR 3.00.")],
    *[(loans.lendermarket, LENDERMARKET + line + "\n") for line in ("- Interest tax withheld 15.00 €", "Deposits bonus income 15.00 €", "- Tax withheld 15 €")],
    *[(loans.lendermarket, OLDER + line + "\n") for line in ("Late payment fees 12", "Late payment fees GBP 12")],
    *[(loans.crowdestor, FIRST.replace("Cashback", line + "\nCashback")) for line in ("Tax withheld\n3.00€", "Tax withheld 3.00 EUR", "Tax withheld €3.00", "Tax withheld $3", "Tax withheld 3.00€ (5%)", "Tax withheld 3.00€*", "Tax withheld (3.00€)", "Tax withheld 3.00 CHF", "Tax withheld\n+ 3.00", "Tax withheld\n3.00 3.00")],
    (loans.crowdestor, FIRST.replace("shows it.\n", "shows it.\nTax withheld 3.00€\n")), (loans.crowdestor, FIRST.replace("100€\nand", "100€\nTax withheld 3.00€\nand")),
    (loans.crowdestor, CROWDESTOR.replace("5. Cash", "4.3. Tax withheld 3.00\n5. Cash")), (loans.crowdestor, CROWDESTOR.replace("5. Cash", "4.3. Tax withheld\n3.00\n5. Cash")), (loans.peerberry, PEERBERRY.replace("1 200.50", "-3.00")), (loans.peerberry, PEERBERRY.replace("1 200.50", "0,125")),
    (loans.peerberry, PEERBERRY + PEERBERRY.replace("2026", "2025")), (loans.peerberry, PEERBERRY + "Interest income: 5.00 EUR.\n"), (loans.peerberry, PEERBERRY + "Interest income: 1 200.50 EUR.\n"),
    (loans.peerberry, "period from 2026-03-01 to 2026-06-30 is:\nTax withheld: 3.00 EUR.\n" + PEERBERRY), (loans.crowdestor, CROWDESTOR.split("\n")[0].replace("01/01", "01/03") + "\nTax withheld 3.00\n" + CROWDESTOR),
    (loans.lendermarket, LENDERMARKET.split("\n")[0].replace("31.12", "30.11") + "\n" + LENDERMARKET), (loans.crowdestor, CROWDESTOR.replace("Profit\n3.00", "Profit\n-3.00").replace("19.00", "13.00")),
    (loans.crowdestor, CROWDESTOR.replace("19.00", "18.00")), (loans.crowdestor, CROWDESTOR.replace("31/12/2026", "21/03/2026")), (loans.crowdestor, CROWDESTOR.replace("2.2. Loss\n-1.00\n", ""))])
def test_a_statement_that_does_not_fit_is_refused(read, text):
    with pytest.raises(UnreadableStatement):
        read(text, 2026, "x")


ABOVE = "Example Street 12, 1000 Example\nInvestor ID: 1234567\nVAT No. 12.34.56, made on 04.01.2027 at 10.15.30\n"


@pytest.mark.parametrize("read, text", [(loans.lendermarket, LENDERMARKET), (loans.lendermarket, OLDER), (loans.peerberry, PEERBERRY), (loans.crowdestor, CROWDESTOR), (loans.crowdestor, FIRST), (loans.debitum, DEBITUM)])
def test_an_amount_above_the_heading(read, text):
    """An address and numbers stand there, but an amount could be tax or another income."""
    assert read(ABOVE + text, 2026, "x") == read(text, 2026, "x")
    for amount in ("12.00", "1 012.00 EUR", "EUR 12", "€12", "12 €"):
        with pytest.raises(UnreadableStatement, match="a line the app doesn't know: Tax withheld"):
            read(f"{ABOVE}Tax withheld {amount}\n{text}", 2026, "x")


@pytest.mark.parametrize("hides", ["", "Tax withheld on your interest by law is 12.34\n"])
def test_an_explanation_that_does_not_end(hides):
    """A long line after it would look like a part of it."""
    with pytest.raises(UnreadableStatement, match="where the explanation of secondary market transactions ends"):
        loans.crowdestor(FIRST.replace("shows it.\n", f"shows it\n{hides}"), 2026, "c")


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ROWS = [("Gross income for period ", ""), ("The interest, received from currently closed loans", "€1,010.00"), ("Lender One", "€1,010.00 "), ("Earned bonuses", "€0.00"), ("Total ", "€1,010.00"),
        ("Deductions for period", ""), ("Principal write-offs", "€0"), ("Fees paid", "€0"), ("Total", "€0"), ("Net income", "€1,010.00")]


def paragraph(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def word(path, *blocks, names=W, **parts):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{names}"><w:body>{"".join(blocks)}</w:body></w:document>')
        for part, its in parts.items():
            z.writestr(f"word/{part}.xml", f'<w:{part} xmlns:w="{names}">{its}</w:{part}>')
    return path


def table(rows):
    return "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{paragraph(c)}</w:tc>" for c in row) + "</w:tr>" for row in rows) + "</w:tbl>"


def robocash(path, amount="€1,010.00", names=W):
    rows = [(a, b.replace("€1,010.00", amount)) for a, b in ROWS]
    return word(path, paragraph("Income statement for period – 01.01.2026 –  31.12.2026"), table(rows), names=names)


@pytest.mark.parametrize("amount, names", [("€1,010.00", W), ("€1 010.00", W), ("€1\u00a0010.00", W), ("€1010.00", "http://purl.oclc.org/ooxml/wordprocessingml/main")])
def test_robocash_word_file(tmp_path, amount, names):
    assert amounts(p2p.robocash(text_of(robocash(tmp_path / "r.docx", amount, names)), 2026, "r")) == [("603", 1010), ("606", 0)]


def test_a_decimal_comma_is_never_guessed(tmp_path):
    for read, text in ((p2p.robocash, text_of(robocash(tmp_path / "r.docx", "€100,50"))), (loans.peerberry, PEERBERRY.replace("1 200.50", "31,40")),
                       (loans.lendermarket, OLDER.replace("1 100.00", "110,50")), (loans.peerberry, PEERBERRY.replace("1 200.50", "1 20 0.50"))):
        with pytest.raises(UnreadableStatement):
            read(text, 2026, "x")
    assert amounts(loans.crowdestor(CROWDESTOR.replace("received 10.00", "received 1 010.00").replace("19.00", "1 019.00"), 2026, "c"))[0] == ("603", 1010)
    for line in ("Late payment fees EUR 12.00", "Late payment fees 12.00 EUR", "Late payment fees € 12.00"):
        with pytest.raises(UnreadableStatement):
            loans.lendermarket(OLDER + line + "\n", 2026, "l")


@pytest.mark.parametrize("body", ["<w:p><w:r><w:t>Income: 12</w:t><w:br/><w:t>50.00 EUR.</w:t></w:r></w:p>", "<w:p><w:r><w:t>Income: 12</w:t><w:tab/><w:t>500.00 EUR.</w:t></w:r></w:p>",
                                  table([("Income:", "12", "500.00 EUR.")]), table([("Income:", "12 ", "\u00a0500.00 EUR.")]),
                                  "<w:p><w:r><w:t>Income: 12</w:t></w:r><w:r><w:pict><w:txbxContent>" + paragraph("500.00 EUR.") + "</w:txbxContent></w:pict></w:r></w:p>",
                                  paragraph("Income: 5.00 EUR.") + "<w:p><w:r><w:pict><w:txbxContent>" + table([("Tax withheld:", "3.00 EUR.")]) + "</w:txbxContent></w:pict></w:r></w:p>",
                                  paragraph("Income: 5.00 EUR.") + "<w:AlternateContent><w:Choice>" + paragraph("Tax withheld: 3.00 EUR.") + "</w:Choice><w:Fallback/></w:AlternateContent>",
                                  "<w:p><w:r><w:t>Income: 12</w:t><w:ptab/><w:t>500.00 EUR.</w:t></w:r></w:p>", '<w:p><w:r><w:t>Income: 12.00</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>1</w:t></w:r><w:r><w:t> EUR.</w:t></w:r></w:p>',
                                  "<w:p><w:r><w:t>Income: </w:t><w:sym/><w:t>12.00 EUR.</w:t></w:r></w:p>", paragraph("Income: 5.00 EUR.") + "<w:customXml>" + paragraph("Income: 99.00 EUR.") + "</w:customXml>",
                                  "<w:tbl><w:tr><w:tc>" + paragraph("Income: 12") + paragraph("500.00 EUR.") + "</w:tc></w:tr></w:tbl>"])
def test_two_figures_in_word_never_become_one(tmp_path, body):
    text = text_of(word(tmp_path / "p.docx", paragraph("period from 2026-01-01 to 2026-12-31 is:"), body))
    with pytest.raises(UnreadableStatement):
        loans.peerberry(text, 2026, "p")


@pytest.mark.parametrize("amount", ["€12</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>500.00", "€1</w:t><w:br/><w:t>010.00", "€1</w:t></w:r></w:p><w:p><w:r><w:t>010.00", "€1'010.50"])
def test_robocash_never_takes_half_a_figure(tmp_path, amount):
    with pytest.raises(UnreadableStatement):
        p2p.robocash(text_of(robocash(tmp_path / "r.docx", amount)), 2026, "r")


def test_a_pdf_with_a_damaged_page(tmp_path):
    path = pdfs.pdf(tmp_path / "p.pdf", *[pdfs.lines(PEERBERRY)] * 2)
    assert text_of(path).count("Income: 1 200.50 EUR.") == 2
    page = b"/MediaBox[0 0 842 595]"
    path.write_bytes(path.read_bytes()[::-1].replace(page[::-1], b"/MediaBox[0 0 842    ]"[::-1], 1)[::-1])            # only in the last page
    with pytest.raises(UnreadableStatement, match="p.pdf has a page that can't be read"):
        text_of(path)


def test_what_is_not_a_word_file(tmp_path):
    path = tmp_path / "x.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("something.txt", "else")
    with pytest.raises(UnreadableStatement, match="Word file"):
        text_of(path)


def test_hidden_text_is_left_out_and_wrapped_rows_are_read(tmp_path):
    hidden = "<w:r><w:rPr><w:vanish/></w:rPr><w:t>9</w:t></w:r>"
    row = "<w:tr><w:tc>" + paragraph("Income:") + f"</w:tc><w:tc><w:p>{hidden}<w:r><w:t>5.00 EUR.</w:t></w:r></w:p></w:tc></w:tr>"
    path = word(tmp_path / "p.docx", paragraph("period from 2026-01-01 to 2026-12-31 is:"), f"<w:tbl><w:sdt><w:sdtContent>{row}</w:sdtContent></w:sdt></w:tbl>")
    assert amounts(loans.peerberry(text_of(path), 2026, "p")) == [("603", 5)]


STYLES = """<w:style w:styleId="Plain"/><w:style w:styleId="Gone"><w:rPr><w:vanish/></w:rPr></w:style><w:style w:styleId="Child"><w:basedOn w:val="Gone"/></w:style>
<w:style w:styleId="Back"><w:basedOn w:val="Gone"/><w:rPr><w:vanish w:val="0"/></w:rPr></w:style><w:style w:styleId="Round"><w:basedOn w:val="Round"/></w:style>"""


@pytest.mark.parametrize("style, own, shown", [("Gone", "", False), ("Child", "", False), ("Gone", '<w:vanish w:val="0"/>', True), ("Back", "", True), ("Plain", "", True), ("Round", "", True), ("Unknown", "", True), ("Plain", "<w:vanish/>", False)])
def test_text_that_a_style_hides(tmp_path, style, own, shown):
    """In the style of its paragraph or of the letters themselves, also inside a link."""
    for mark, inside, before, after in (("<w:pPr><w:pStyle w:val=%r/></w:pPr>", own, "", ""), ("", f"<w:rStyle w:val='{style}'/>{own}", "", ""), ("<w:pPr><w:pStyle w:val=%r/></w:pPr>", own, "<w:hyperlink>", "</w:hyperlink>")):
        line = f"<w:p>{mark % style if mark else ''}{before}<w:r><w:rPr>{inside}</w:rPr><w:t>Income: 5.00 EUR.</w:t></w:r>{after}</w:p>"
        text = text_of(word(tmp_path / "p.docx", paragraph("The period from 2026-01-01 to 2026-12-31, as the statement says, is:"), line, paragraph("Thank you"), styles=STYLES))
        assert ("Income: 5.00 EUR." in text) is shown and "Thank you" in text


@pytest.mark.parametrize("part", ["header1", "footer2", "footnotes", "endnotes"])
def test_an_amount_in_a_part_of_a_word_file_that_is_not_read(tmp_path, part):
    body = paragraph("period from 2026-01-01 to 2026-12-31 is:"), paragraph("Income: 5.00 EUR.")
    page = word(tmp_path / "p.docx", *body, **{part: paragraph("Page 1 of 2, registration number 40012345")})
    assert amounts(loans.peerberry(text_of(page), 2026, "p")) == [("603", 5)]
    with pytest.raises(UnreadableStatement, match="p.docx has an amount in a header, a footer or a note"):
        text_of(word(tmp_path / "p.docx", *body, **{part: paragraph("Tax withheld: 3.00 EUR")}))


def test_a_word_file_without_text_or_nested_without_end_is_refused(tmp_path):
    for blocks in ("", "<w:sdt>" * 5000 + "</w:sdt>" * 5000):
        with pytest.raises(UnreadableStatement):
            text_of(word(tmp_path / "x.docx", blocks))


def test_a_capital_loss_on_crowdestor_is_a_question():
    r = loans.crowdestor(CROWDESTOR.replace("Capital loss\n0.00", "Capital loss\n2.00").replace("19.00", "17.00"), 2026, "c")
    assert r.gains[0].losses == 1                   # it can be lost principal, so it is part of the printed total but isn't deducted
    assert "2.00 EUR of capital loss. The app doesn't deduct it" in r.questions[0].text


@pytest.mark.parametrize("start", [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"%PDF-1.7 broken", b"just text"])
def test_a_file_that_cannot_be_opened_is_refused(tmp_path, start):
    (tmp_path / "x.pdf").write_bytes(start + b" " * 600)
    with pytest.raises(UnreadableStatement):
        text_of(tmp_path / "x.pdf")
