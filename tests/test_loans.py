"""Lendermarket, PeerBerry, Crowdestor and a Robocash Word file. Every figure is invented."""
import zipfile
from decimal import Decimal as D

import pytest

from bgtax import recognise, web
from bgtax.readers import loans, p2p
from bgtax.readers.pdf import UnreadableStatement, text_of

LENDERMARKET = """Tax statement for operations on Lendermarket from 01.01.2026 - 31.12.2026
Payments Received 1 111.01 €
- Principal Amount 1 000.00 €
- Interest 100.00 €
- Late Payment Fees 10.00 €
- Campaign rewards and bonuses 1.00 €
"""
OLDER = "Tax statement for operations on Lendermarket from 1.01.2026 - 31.12.2026\nInterest income EUR 1 100.00\nCampaign rewards EUR 00.00\n"
PEERBERRY = "TAX STATEMENT\nTaxable income for the operations on PeerBerry for the\nperiod from 2026-01-01 to 2026-12-31 is:\nIncome: 1 200.50 EUR.\nTotal balance on 2026-12-31: 7.00 EUR.\n"
CROWDESTOR = """received the following income in the period from 01/01/2026 to 31/12/2026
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
    assert amounts(loans.lendermarket(OLDER, 2026, "l")) == [("603", 1100), ("late_fee", 0), ("606", 0)]


def test_peerberry():
    assert amounts(loans.peerberry(PEERBERRY, 2026, "p")) == [("603", D("1200.50"))]
    assert amounts(loans.peerberry("period starting 2026-01-01\nending 2026-12-31 is:\nIncome – 5.00 EUR.\n", 2026, "p")) == [("603", 5)]


def test_crowdestor():
    r = loans.crowdestor(CROWDESTOR, 2026, "c")
    assert amounts(r) == [("603", 10), ("606", 5)] and [(g.gains, g.losses) for g in r.gains] == [(5, 1)]
    r2 = loans.crowdestor(FIRST, 2026, "c")
    assert amounts(r2) == [("603", 10), ("606", 0)] and not r2.gains
    assert [q.text.split(" EUR")[0] for q in r.questions + r2.questions] == ["Crowdestor shows 4.00"] * 2     # lost principal is never deducted


@pytest.mark.parametrize("read, text", [
    (loans.lendermarket, LENDERMARKET.replace("Interest 100", "Interest 90")), (loans.lendermarket, LENDERMARKET.replace("01.01.2026", "01.02.2026")),
    (loans.peerberry, PEERBERRY.replace("to 2026-12-31 is", "to 2026-06-30 is")), (loans.peerberry, PEERBERRY.replace("Income:", "Result:")),
    (loans.crowdestor, CROWDESTOR.replace("19.00", "18.00")), (loans.crowdestor, CROWDESTOR.replace("31/12/2026", "21/03/2026")), (loans.crowdestor, CROWDESTOR.replace("2.2. Loss\n1.00\n", ""))])
def test_a_statement_that_does_not_fit_is_refused(read, text):
    with pytest.raises(UnreadableStatement):
        read(text, 2026, "x")


def test_robocash_word_file(tmp_path):
    cell = lambda t: f"<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>"
    rows = [("Gross income for period ", ""), ("The interest, received from currently closed loans", "€1,010.00"), ("Lender One", "€1,010.00 "), ("Earned bonuses", "€0.00"), ("Total ", "€1,010.00"),
            ("Deductions for period", ""), ("Principal write-offs", "€0"), ("Fees paid", "€0"), ("Total", "€0"), ("Net income", "€1,010.00")]
    body = ("<w:p><w:r><w:t>LLC Robocash</w:t></w:r></w:p><w:p><w:r><w:t>Income statement for period – 01.01.2026 –  31.12.2026</w:t></w:r></w:p><w:tbl>"
            + "".join(f"<w:tr>{cell(a)}{cell(b)}</w:tr>" for a, b in rows) + "</w:tbl>")
    path = tmp_path / "r.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    assert amounts(p2p.robocash(text_of(path), 2026, "r")) == [("603", 1010), ("606", 0)]
    session = web.Session(tmp_path)
    assert session.add("r.plain", path.read_bytes())["type"] == "robocash"
    assert session.add("else.xlsx", b"PK and nothing useful")["type"] is None
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("something.txt", "else")
    with pytest.raises(UnreadableStatement, match="Word file"):
        text_of(path)


def test_known_on_the_page():
    first = "CROWDESTOR OU hereby confirms that the investor has "
    texts = {"lendermarket": LENDERMARKET, "peerberry": PEERBERRY, "crowdestor": first + CROWDESTOR.replace("2026\n1.", "2026\nfrom investments on the CROWDESTOR platform:\n1.")}
    assert [recognise.kind(t) for t in texts.values()] == list(texts)
