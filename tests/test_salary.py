"""The salary from employers' certificates. Every expected figure was worked out by hand in the comments."""
import json
import re
from dataclasses import replace
from decimal import Decimal as D

import pytest

import pdfs
import samples
from bgtax import cli, mask, recognise, web
from bgtax.readers import certificate
from bgtax.readers.pdf import UnreadableStatement
from bgtax.salary import together
from test_loans import paragraph, word

MAIN, OTHER, WORD = (samples.text(f"certificate/{name}") for name in ("01-main-employer", "02-another-employer", "03-word-file"))


def read(text, year=2026, source="a.pdf"):
    return certificate.certificate(text, year, source).salaries[0]


def refused(text, year=2026):
    with pytest.raises(UnreadableStatement) as error:
        read(text, year)
    assert str(error.value).endswith("Enter the salary by hand")
    return str(error.value)


def second(text=MAIN):
    """The certificate of the second employer that the main one lists: 6210.40 - 855.79 = 5354.61, and a tax of 535.46."""
    rows = text.splitlines()
    own = next(n for n, row in enumerate(rows) if row.startswith("1.2 101"))
    first = next(n for n, row in enumerate(rows) if row.startswith("1.1 101"))
    rows[first], rows[own] = rows[own].replace("1.2 ", "1.1 "), "1.2 101 Х"
    keep = lambda row: re.sub(r" ?\d[\d ]*\.\d\d$", "", row) if row.startswith(("2 ", "6 ", "8 ", "15 ", "16 ")) or "такова при" in row else row
    return re.sub(r"(?m) 366$", "", "\n".join(row if n == first else keep(row) for n, row in enumerate(rows))).replace("2 623.32", "535.46")


@pytest.mark.parametrize("text", [MAIN, OTHER, WORD])
def test_one_changed_amount_is_always_noticed(text):
    """The sums of the form prove every figure that counts, unless the reliefs are above the salary. Not checked are the donations in row 11 and the parts of row 12, which add nothing."""
    body = text[:re.search(certificate.END, text).start()]
    found = [m for m in re.finditer(certificate.AMOUNT, body) if not re.search(r"дарения в полза[^\n]*$", body[:m.start()])]
    assert len(found) >= 7
    for m in found:
        value = m[0].replace(" ", "").replace(",", "")
        for other in (f"{D(value) + 10:.2f}", f"{D(value) - 10:.2f}", ""):
            refused(text[:m.start()] + other + text[m.end():])


def test_the_tax_given_back_in_january_has_no_cents():
    """Row 17 is „към всяко пълно евро“, and rows 18 and 19 repeat it. 2453.86 + 535.46 - 366 = 2623.32"""
    assert read(MAIN).withheld == read(MAIN.replace("година 366\n", "година 366.00\n")).withheld == D("2623.32")
    for other in ("365", "", "3", "1 366", "36 6"):
        refused(MAIN.replace("година 366\n", f"година {other}\n"))


def low(row_8, reliefs="5 000.00"):
    """A salary of 6000.00 less 826.80, so 5173.20, and reliefs of 300.00 and 5000.00: row 15 is 0, and the 517.32 of the year come back, but for the cents."""
    text = MAIN.replace("28 460.50 3 921.86", "6 000.00 826.80").replace("2 453.86", "517.32").replace("29 893.25", "5 173.20").replace("8 600.00\nал. 1 от", f"8\nал. 1 {row_8} от").replace("3 067.75", reliefs)
    text = re.sub("(?m)^1.2 101 .*$", "1.2 101 Х", text)
    return text.replace("26 225.50", "0.00").replace("10 %) 2 622.55", "10 %) 0.00").replace("366", "517").replace("20 2 623.32", "20 0.32")


def test_reliefs_above_the_salary_are_asked():
    assert "which amount is in row 8" in refused(low("300.00"))               # also 1300.00, and row 15 is 0 with both
    its = certificate.certificate(low("").replace("8\nал. 1  от", "8 300.00\nал. 1 от"), 2026, "a.pdf")
    assert its.salaries[0].reliefs == (("8", D(300)), ("13", D(5000))) and its.salaries[0].withheld == D("0.32")
    assert [q.text.split(": ", 1)[1] for q in its.questions] == ["row 8: 300.00, row 13: 5,000.00."]
    assert not certificate.certificate(MAIN, 2026, "a.pdf").questions


def test_only_a_certificate_for_the_whole_year_and_in_its_currency():
    leva = MAIN.replace("през 2026", "през 2025")
    assert "its amounts are in euro" in refused(leva, 2025)
    assert read(leva.replace("пълно евро", "пълен лев"), 2025).base == D("29893.25")
    assert "it has 2 certificates" in refused(MAIN + OTHER)
    assert "it has no certificates" in refused(MAIN.replace("за облагаеми доходи от трудови правоотношения, изплатени", "за доходи от трудови правоотношения, изплатени"))
    assert "can't find row 2 and 20" in refused(MAIN.replace("Общ размер на удържания данък", "Общо").replace("Годишна данъчна основа за доходите с код 101", "Основа"))
    assert "can't find the income with code 101" in refused(re.sub(r"(?m)^1\.[12] 101.*$", "1.1 101", MAIN))
    assert "is negative" in refused(MAIN.replace("8 600.00", "8 -600.00"))
    assert "code 102 or 103" in refused(MAIN.replace("4.1 103 Х", "4.1 103 444555666 ПРИМЕР 940.00 129.53 Х 81.05"))
    assert read(MAIN.replace("4.1 103 Х", "4.1 103 0.00 0.00 Х 0.00 0.00").replace("4.2 103 Х", "4.2 103 0,00 0,00 Х 0,00 0,00").replace("1.3 101 Х", "1.3 101 0.00 0.00 Х 0.00 0.00").replace("\n3 102", "\n3 102 0.00")) == read(MAIN)


def test_the_name_of_an_employer_can_have_the_number_of_a_code():
    assert read(MAIN.replace("ФИРМА ЗА\n", "102 УЧИЛИЩЕ\n101 УЧИЛИЩЕ\n")).base == D("29893.25")


def test_the_tax_of_each_month_can_be_rounded():
    # Of 16320.24 - 1440.50 = 14879.74 the tax is 1487.97. Twelve or twenty-four rounded payments can add up to a little more or less.
    for tax, fits in (("1488.09", True), ("1487.86", True), ("1488.11", False), ("1487.84", False)):
        text = OTHER.replace("1487.99", tax)
        assert read(text).withheld == D(tax) if fits else "Column 9, tax of each month" in refused(text)


def test_an_empty_row_can_be_printed_as_zero():
    for zero in ("0", "0.00"):
        text = re.sub(r"(?m)^(6 .* 5\))$|^(16 .* %\))$|^(9 .* и за)$", rf"\g<0> {zero}", OTHER)
        assert text.count(f" {zero}\n") == 3 and read(text) == read(OTHER)


def test_a_certificate_from_before_the_end_of_the_year():
    asks = certificate.certificate(MAIN.replace("15.02.2027", "3.10.2026"), 2026, "a.pdf").questions
    assert [(q.topic, q.source) for q in asks] == [("employment", "a.pdf")] and "made on 3.10.2026, before the year was over" in asks[0].text


def test_the_type_is_recognised():
    assert recognise.kind(MAIN.replace("СЛУЖЕБНА БЕЛЕЖКА\n", "СЛУЖЕБНА БЕЛЕЖКА\n№ 12 / 15.02.2027 г.\n")) == "certificate"
    assert [recognise.kind(x) for x in (MAIN, OTHER, WORD)] == ["certificate"] * 3
    assert recognise.kind(MAIN.replace("за облагаеми", "за необлагаеми")) is None


FREE = "СЛУЖЕБНА БЕЛЕЖКА\nза необлагаеми доходи от трудови правоотношения, изплатени през 2026 г.\n(по чл. 45, ал. 1 от ЗДДФЛ)\n1.1 104 ПРИМЕР ЕДНО ЕООД 240.00\nДата на предоставяне: 15.02.2027\n"


def test_a_certificate_of_tax_free_income_says_so():
    """Form № 1а. Nobody should enter its income as a salary, so the message doesn't say to enter something by hand."""
    for text in (FREE, FREE.replace("БЕЛЕЖКА\nза необлагаеми", "БЕЛЕЖКА\n№ 12 / 15.02.2027 г.\nза изплатени\nнеоблагаеми"), FREE.upper()):
        assert recognise.tax_free(text) and recognise.kind(text) is None
        with pytest.raises(UnreadableStatement) as error:
            read(text)
        assert str(error.value) == "a.pdf is an employer's certificate of tax-free income (необлагаеми доходи). Nothing in it counts for the tax. If you had a salary, add the other certificate, „за облагаеми доходи“"
    assert not any(map(recognise.tax_free, (MAIN, OTHER, WORD, "")))


def test_both_certificates_in_one_file_still_count(tmp_path):
    for name, one, other in (("a.pdf", MAIN, FREE), ("b.pdf", FREE, MAIN)):
        assert recognise.kind(one + other) == "certificate" and not recognise.tax_free(one + other) and read(one + other) == read(MAIN)
        pdfs.pdf(tmp_path / name, pdfs.lines(one), pdfs.lines(other))
        assert web.Session(tmp_path).add(name, (tmp_path / name).read_bytes())["type"] == "certificate"


@pytest.mark.parametrize("old, new", [
    ("БЕЛЕЖКА\n", "БЕЛЕЖКА\n(за необлагаеми доходи се издава отделна бележка)\n"),
    ("БЕЛЕЖКА\nза облагаеми доходи от", "БЕЛЕЖКА\nза облагаеми доходи по"),
    ("за облагаеми доходи", "за облагаеми и необлагаеми доходи"),
    ("за облагаеми доходи", "за необлагаеми доходи")])          # the title is wrong, but it has code 101
def test_a_certificate_with_a_salary_is_never_called_tax_free(old, new):
    """Whatever its title is, the message says to enter the salary."""
    text = MAIN.replace(old, new) + "\nСлужебна бележка за необлагаеми доходи се издава отделно.\n"
    assert new in text and not recognise.tax_free(text)
    assert "it has no certificates of taxable income" in refused(text)


@pytest.mark.parametrize("name", ["a.pdf", "a.docx"])
def test_the_page_says_that_a_certificate_is_only_of_tax_free_income(tmp_path, name):
    path = tmp_path / name
    pdfs.pdf(path, pdfs.lines(FREE)) if name == "a.pdf" else word(path, *map(paragraph, FREE.splitlines()))
    found = web.Session(tmp_path).add(name, path.read_bytes())
    assert found["type"] is None and not found["text"]
    assert found["why"].startswith("This is an employer's certificate of tax-free income") and "за облагаеми доходи" in found["why"]


def test_a_main_employer_can_already_have_the_others():
    main, inside, other = read(MAIN, source="main.pdf"), read(second(), source="second.pdf"), read(OTHER, source="other.pdf")
    assert (inside.base, inside.withheld, inside.main) == (D("5354.61"), D("535.46"), False)
    for found in ([main, inside, other], [other, inside, main]):
        salary, less, asks = together(found, {}, "EUR")
        # 29893.25 + 16320.24 (18735.20 - 2104.71 - 310.25), and 2623.32 + 1487.99
        assert (salary["taxable"], salary["tax_withheld"]) == (D("46213.49"), D("4111.31"))
        assert less == {"amount": D("5108.25")}                 # 600 + 3067.75 and 1200 + 240.50
        assert [q.topic for q in asks] == ["reliefs"] * 3
        assert "takes off 5,108.25 EUR" in asks[0].text and "More than one employer counted" in asks[1].text and "Donations of 85.00 EUR" in asks[2].text
        assert {"source": "second.pdf", "inside": "main.pdf"} in salary["certificates"] and {"source": "main.pdf", "january": D("-366")} in salary["certificates"]


def test_two_certificates_that_cannot_both_be_right():
    with pytest.raises(ValueError, match="a.pdf and b.pdf are for the same employer. Keep only one"):          # the same during the year, but one was made after January
        together([read(MAIN), read(MAIN.replace("година 366", "година").replace("20 2 623.32", "20 2 989.32"), source="b.pdf")], {}, "EUR")
    changed = second().replace("855.79", "845.79").replace("535.46", "536.46")
    with pytest.raises(ValueError, match="a.pdf and b.pdf don't show the same sums for employer 444555666"):
        together([read(MAIN), read(changed, source="b.pdf")], {}, "EUR")


@pytest.mark.parametrize("row, number, says", [
    ("1.2 101 444555666 ПРИМЕРИ И", "444555666", ""), ("1.2 101 ПРИМЕРИ И 444555666", "444555666", ""), ("1.2 101 4445556660012 ПРИМЕРИ И", "4445556660012", ""),
    ("1.2 101 ПРИМЕРИ И", "", "it counts b.pdf as already in a.pdf"), ("1.2 101 444555666 777888999", "", "it counts b.pdf as already in a.pdf")])
def test_an_employer_in_two_certificates_counts_once(row, number, says):
    """However the main employer writes the second one, its 5354.61 is in the 29893.25 already."""
    line = next(x for x in MAIN.splitlines() if x.startswith("1.2 101 "))
    main = read(MAIN.replace(line, row + line[re.search(r" \d \d{3}\.\d\d", line).start():]))
    assert main.employers[1] == (number, D("6210.40"), D("855.79"), D("535.46"))
    for found in ([main, read(second(), source="b.pdf")], [read(second(), source="b.pdf"), main]):
        salary, _, asks = together(found, {}, "EUR")
        assert (salary["taxable"], salary["tax_withheld"]) == (D("29893.25"), D("2623.32"))
        assert [says in q.text for q in asks if q.topic == "employment"] == ([True] if says else [])


def test_an_employer_without_a_number():
    unknown = read(OTHER.replace("777888999", "7778 88999"), source="b.pdf")
    salary, _, asks = together([read(MAIN), unknown], {}, "EUR")
    assert unknown.employers[0][0] == "" and salary["taxable"] == D("46213.49") and "here it found none. Check that each salary counts once" in asks[0].text
    assert not [q for q in together([unknown], {}, "EUR")[2] if q.topic == "employment"]


def test_a_relief_of_the_whole_year_counts_once():
    """The former employer took off 1200.00 for a disability month by month, and the main one the 4049.46 of the whole year. Voluntary insurance adds up."""
    main = replace(read(MAIN), reliefs=(("7", D("4049.46")), ("8", D(600))))
    for found in ([main, read(OTHER, source="b.pdf")], [read(OTHER, source="b.pdf"), main]):
        _, less, asks = together(found, {}, "EUR")
        assert less == {"amount": D("4889.96")}          # 4049.46 + 600 + 240.50
        assert "The relief for a disability counts once" in asks[1].text
    both = [replace(read(OTHER), employers=((n, D(1), D(0), D(0)),), source=n) for n in ("a.pdf", "b.pdf")]
    assert together(both, {}, "EUR")[1] == {"amount": D("2881.00")}                # two former employers, each with its own months: 2 x 1440.50


def test_what_the_main_employer_leaves_out_of_another_one_is_kept():
    """It takes over the salary, but not insurance and donations that the other one withheld (чл. 49, ал. 3, т. 1)."""
    inside = replace(read(second(), source="b.pdf"), reliefs=(("8", D(50)),), donations=D(40))
    salary, less, asks = together([read(MAIN), inside], {}, "EUR")
    assert salary["taxable"] == D("29893.25") and less == {"amount": D("3717.75")} and "Donations of 40.00 EUR" in asks[-1].text


@pytest.mark.parametrize("typed, counts, asks", [
    (None, ("29893.25", "2623.32"), 0), ({}, ("29893.25", "2623.32"), 0), ({"taxable": "0", "tax_withheld": "0"}, ("29893.25", "2623.32"), 0), ({"taxable": "29893.25", "tax_withheld": 2623.32}, ("29893.25", "2623.32"), 0),
    ({"taxable": 40000, "tax_withheld": 3600}, (40000, 3600), 1), ({"taxable": "29893.25"}, ("29893.25", None), 1)])
def test_a_salary_that_is_also_entered(typed, counts, asks):
    salary, _, said = together([read(MAIN)], {"employment": typed} if typed is not None else {}, "EUR")
    said = [q.text for q in said if q.topic == "employment"]
    assert (salary["taxable"], salary.get("tax_withheld")) == tuple(x if typed and asks else D(x) for x in counts) and len(said) == asks
    assert not asks or "but the certificate says 29,893.25 and 2,623.32. The draft uses what you entered" in said[0]


@pytest.mark.parametrize("given, amount, says", [
    ({}, "3667.75", "The draft takes off 3,667.75 EUR of tax reliefs that your employer already counted"), ({"amount": 0}, "0", "You entered 0.00 EUR of tax reliefs, but your employer already counted 3,667.75"),
    ({"amount": "4000.00"}, "4000", ""), ({"paid_without_cash": True}, "3667.75", "The draft takes off 3,667.75 EUR")])
def test_reliefs_that_the_employer_counted(given, amount, says):
    _, less, asks = together([read(MAIN)], {"reliefs": given}, "EUR")
    assert D(str(less["amount"])) == D(amount) and less.get("paid_without_cash") is given.get("paid_without_cash")
    assert [q.text[:len(says)] for q in asks] == ([says] if says else [])


def test_a_certificate_without_reliefs():
    none = "\n".join(re.sub(r"\d ?\d*[\d ]*\.\d\d$", "", row) if row.startswith("8 ") or "такова при 3" in row else row for row in MAIN.splitlines())
    # 29893.25 is then also the base after reliefs, with a tax of 2989.33, one cent more than the 2989.32 of the months
    none = none.replace("15 26 225.50", "15 29 893.25").replace("(ред 15 х 10 %) 2 622.55", "(ред 15 х 10 %) 2 989.33").replace("година 366", "година").replace("20 2 623.32", "20 2 989.32")
    assert read(none).reliefs == ()
    _, less, asks = together([read(none)], {}, "EUR")
    assert less == {} and ["Your employer's certificate has none." in q.text for q in asks] == [True]


def test_a_whole_return(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    for name, text in (("main", MAIN), ("other", OTHER)):
        rows = text.splitlines()
        pdfs.pdf(folder / f"{name}.pdf", *(pdfs.lines("\n".join(rows[n:n + 45])) for n in range(0, len(rows), 45)))
    (folder / "profile.toml").write_text('year = 2026\n[[documents]]\ntype = "certificate"\nfile = "main.pdf"\n[[documents]]\ntype = "certificate"\nfile = "other.pdf"\n[reliefs]\namount = "6000"\n')
    assert cli.main([str(folder), "--out", str(tmp_path / "out")]) == 0
    made = next((tmp_path / "out").rglob("Чернова*.json"))
    t = {k: D(str(v)) for k, v in json.loads(made.read_text("utf-8"))["totals"].items()}
    # 46213.49 - 6000 = 40213.49, a tax of 4021.35. Of that 4111.31 was withheld, so 89.96 too much.
    assert (t["employment"], t["reliefs"], t["tax"], t["withheld"], t["left_to_pay"]) == (D("46213.49"), 6000, D("4021.35"), D("4111.31"), D("-89.96"))
    assert {"main.pdf", "other.pdf"} <= {p.name for p in made.parent.iterdir()}
    html = made.with_suffix(".html").read_text("utf-8")
    assert "Salary (Appendix 1)" in html and "<td><span translate=no>777888999</span></td><td class=n>18735.20</td><td class=n>2414.96</td><td class=n>16320.24</td><td class=n>1487.99</td><td><span translate=no>other.pdf</span></td>" in html
    assert "<td class=n>-366.00</td><td><span translate=no>main.pdf</span></td>" in html


def test_a_safe_copy_keeps_the_form_and_nothing_else():
    text = MAIN.replace("0000000000", "9912310000")
    for _ in range(20):
        copy, _ = mask.copy(text, "certificate", 2026, certificate.certificate)
        for theirs in ("Иван", "Примерен", "Образцов", "ПРИМЕР", "ФИРМА", "9912310000", "111222333", "28 460.50", "2 622.55", "3 067.75", "2 623.32"):
            assert theirs not in copy
        for form in ("за облагаеми доходи от трудови правоотношения, изплатени през 2026 г.", "Годишна данъчна основа за доходите с код 101 (сборът от сумите с код 101 в", "\n1.1 101 ", "\n3 102\n",
                     "16 Дължим годишен данък, определен по реда на чл. 49 от ЗДДФЛ (ред 15 х 10 %) "):
            assert form in copy
