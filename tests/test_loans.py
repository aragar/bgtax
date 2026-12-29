"""Lendermarket, PeerBerry, Crowdestor and a Robocash Word file. Every figure is invented."""
import zipfile
from decimal import Decimal as D

import pytest

from bgtax.readers import loans, p2p
from bgtax.readers.pdf import UnreadableStatement, text_of

LENDERMARKET = """Tax statement for operations on Lendermarket from 01.01.2026 - 31.12.2026
Account value as of 31.12.2026 1 300.00 €
Available funds as of 31.12.2026 20.00 €
Deposits 300.00 €
Withdrawals 0.00 €
Invested funds 1 280.00 €
Payments Received 1 111.01 €
- Principal Amount 1 000.00 €
- Interest 100.00 €
- Late Payment Fees 10.00 €
- Campaign rewards and bonuses 1.00 €
"""
OLDER = "Tax statement for operations on Lendermarket from 1.01.2026 - 31.12.2026\nAll amounts are in EUR.\nInterest income EUR 1 100.00\nCampaign rewards EUR 00.00\n"
PEERBERRY = "TAX STATEMENT\nTaxable income for the operations on PeerBerry for the\nperiod from 2026-01-01 to 2026-12-31 is:\nIncome: 1 200.50 EUR.\nTotal balance on 2026-12-31: 7.00 EUR.\n"
CROWDESTOR = """received the following income in the period from 01/01/2026 to 31/12/2026
Account balance
01/01/2026 (€) 31/12/2026 (€) Change (€)
Invested funds 1 090.00 1 095.00 5.00
1. Interest received 10.00
2.1. Profit
3.00
2.2. Loss
1.00
2.3. Capital gain
2.00
2.4. Capital loss
0.00
2.5. Unreceived capital gain
50.00
3. Business capital loss
4.00
5. Cashback/referrals 5.00
6. Total income
19.00
1 + 2.1 + 2.2 + 2.3 + 2.4 + 5
"""
FIRST = """received the following income in the period from 01/01/2026 to 31/12/2026
Interest received 10.00€
Profit from secondary market
0.00€
Loss from secondary market
0.00€
Capital gains
0.00€
Applies to the Secondary Market transactions. For example, if the price of the deal was 100€
and you received 110€, then the gain is 10€
and this line of the example shows it.
Capital loss
0.00€
Cashback/referral 0.00€
Total income 10.00€
Capital loss
4.00€
"""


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
    (loans.crowdestor, FIRST, "received the following income in the period from 01/01/2026 to 31/12/2026")])
def test_a_heading_can_break_at_any_space(read, text, heading):
    whole, words = amounts(read(text, 2026, "x")), heading.split(" ")
    for n in range(1, len(words)):
        assert amounts(read(text.replace(heading, " ".join(words[:n]) + "\n" + " ".join(words[n:])), 2026, "x")) == whole


def test_crowdestor():
    r = loans.crowdestor(CROWDESTOR, 2026, "c")
    assert amounts(r) == [("603", 10), ("606", 5)] and [(g.gains, g.losses) for g in r.gains] == [(5, 1)]
    r2 = loans.crowdestor(FIRST, 2026, "c")
    assert amounts(r2) == [("603", 10), ("606", 0)] and not r2.gains
    assert [q.text.split(" EUR")[0] for q in r.questions + r2.questions] == ["Crowdestor shows 4.00"] * 2     # lost principal is never deducted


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
    (loans.crowdestor, CROWDESTOR.replace("19.00", "18.00")), (loans.crowdestor, CROWDESTOR.replace("31/12/2026", "21/03/2026")), (loans.crowdestor, CROWDESTOR.replace("2.2. Loss\n1.00\n", ""))])
def test_a_statement_that_does_not_fit_is_refused(read, text):
    with pytest.raises(UnreadableStatement):
        read(text, 2026, "x")


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ROWS = [("Gross income for period ", ""), ("The interest, received from currently closed loans", "€1,010.00"), ("Lender One", "€1,010.00 "), ("Earned bonuses", "€0.00"), ("Total ", "€1,010.00"),
        ("Deductions for period", ""), ("Principal write-offs", "€0"), ("Fees paid", "€0"), ("Total", "€0"), ("Net income", "€1,010.00")]


def paragraph(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def word(path, *blocks, names=W):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{names}"><w:body>{"".join(blocks)}</w:body></w:document>')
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


def test_a_word_file_without_text_or_nested_without_end_is_refused(tmp_path):
    for blocks in ("", "<w:sdt>" * 5000 + "</w:sdt>" * 5000):
        with pytest.raises(UnreadableStatement):
            text_of(word(tmp_path / "x.docx", blocks))


def test_a_capital_loss_on_crowdestor_is_a_question():
    r = loans.crowdestor(CROWDESTOR.replace("Capital loss\n0.00", "Capital loss\n2.00").replace("19.00", "17.00"), 2026, "c")
    assert r.gains[0].losses == 3 and "2.00 EUR of capital loss" in r.questions[0].text


@pytest.mark.parametrize("start", [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"%PDF-1.7 broken", b"just text"])
def test_a_file_that_cannot_be_opened_is_refused(tmp_path, start):
    (tmp_path / "x.pdf").write_bytes(start + b" " * 600)
    with pytest.raises(UnreadableStatement):
        text_of(tmp_path / "x.pdf")
