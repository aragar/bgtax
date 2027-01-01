"""An employer's certificate of income under чл. 45, ал. 1 ЗДДФЛ: „Служебна бележка“, form № 1 of NAP.

Employers print it from many programs. So a row is found by the words of NAP's form, wherever it stands, and the file counts only if every
sum that the form asks for is right. That also shows that each figure was read from its own place. Only reliefs above the salary leave the
same 0 in row 15 whatever they are, so the app shows them and asks."""
import re
from decimal import Decimal
from itertools import product

from ..model import Question, Records, Salary
from ..recognise import ONLY_TAX_FREE, SIGNS, tax_free
from .pdf import UnreadableStatement, number

TITLE = SIGNS["certificate"]
# The first words of each row in the forms for 2024 and 2026, in their order.
ROWS = {
    "2": "Годишна данъчна основа за доходите с код 101", "5": "Годишна данъчна основа за доходите с код 103",
    "6": "Годишна данъчна основа по чл. 49, ал. 1 от ЗДДФЛ (ред 2",
    "7": "Данъчно облекчение за лица с намалена работоспособност", "8": "Данъчно облекчение за лични вноски за доброволно осигуряване",
    "9": "Данъчно облекчение за лични вноски за доброволно здравно осигуряване", "10": "Данъчно облекчение за лични вноски за осигурителен стаж",
    "11": "Суми за дарения, удържани", "12": "Данъчно облекчение за дарения", "13": "Данъчно облекчение за деца по", "14": "Данъчно облекчение за деца с увреждания",
    "15": "Годишна данъчна основа по чл. 49, ал. 1 от ЗДДФЛ след намаленията", "16": "Дължим годишен данък", "17": "Разлика между ред 16",
    "18": "Сума по ред 17, удържана", "19": "Сума по ред 17, възстановена", "20": "Общ размер на удържания данък",
}
END = r"Дата\s+на\s+предоставяне|Подпис\s+на|Указания\s+за\s+попълване"
CODE = r"\W*(?:\d(?:\.\d)?\W+)?{}(?![\d.,])"             # after the number of the row. The name of an employer can have such a number too
AMOUNT = r"(?<![\d.,])-?(?:[1-9]\d{0,2}(?:[ \u00a0]\d{3})+[.,]|[1-9]\d{0,2}(?:,\d{3})+\.|\d+[.,])\d\d(?![.,]?\d)"
JOINED = r"(?:чл|ал)\.\s*" + AMOUNT                      # "ал. 1 300.00" can be 1300.00 or 300.00
WHOLE = r"(?<![\d.,])(?:[1-9]\d{0,2}(?:[ \u00a0,]\d{3})+|\d+)(?![\d.,])"      # rows 18 and 19 repeat row 17, which has no cents
# A short number at the end of a line, not after a word that has one in the form. The rest of an amount could stand on the next line.
LOOSE = r"(?m)(?<![\d.,])" + "".join(f"(?<!{w} )" for w in (r"чл\.", r"ал\.", "код", "ред", "колона", "и/или", "до", "х")) + r"(?!0+\s*$)\d{1,3}\s*$"
MONTHLY, YEARLY = ("7", "8", "9", "13", "14"), ("7", "8", "9", "10", "12", "13", "14")        # reliefs: those an employer can use each month, and those of the whole year
CENT, ROUNDED = Decimal("0.01"), Decimal("0.12")          # the tax is rounded with each payment: 12 salaries, with a second payment in each month
ZERO = Decimal(0)


def _amounts(text):
    return [number(re.sub(r",(\d\d)$", r".\1", a.replace("\u00a0", " "))) for a in re.findall(AMOUNT, text)]


def _parts(text):
    """{number of the row: its text}, with the table of employers above them as "1"."""
    marks, at = [("1", 0)], 0
    for row, label in ROWS.items():
        between = rf"\s+(?:(?:{row}\s+)?{AMOUNT}\s+|{row}\s+)?"           # both can stand in the middle of the label, if that takes several lines
        if m := re.compile(rf"(?:^\W*{row}\W+)?" + between.join(map(re.escape, label.split())), re.I | re.M).search(text, at):
            marks.append((row, m.start()))
            at = m.end()
    # Without the number of the row, so that "8 600.00" in row 8 is 600.00.
    return {row: re.sub(rf"(?m)^\W*{row}(?!\.\d)(?=[\s.)|]|$)[\s.)|]*", "", text[a:b]) if a else text[:b] for (row, a), (_, b) in zip(marks, [*marks[1:], ("", len(text))], strict=True)}


def _employers(text):
    """[(its number, [amounts])] of the rows with code 101. The name can stand on several lines, but the amounts are on the one with the code."""
    out = []
    for line in text.splitlines():
        if (m := re.match(CODE.format("101") + "(.*)", line)) and any(found := _amounts(m[1])):
            numbers = re.findall(r"(?<![\d.,])\d{9,13}(?![\d.,])", m[1])
            out.append((numbers[0] if len(numbers) == 1 else "", found))
    return out


def sums(employers, rows):
    """[(what, by the app, as printed)]: the sums that the form prescribes, for one way to read the table of employers."""
    get = lambda n: rows.get(n) or ZERO
    base, tax = (sum((e[k] for e in employers), ZERO) for k in ("base", "tax"))
    out = [("Row 20, tax withheld", tax + get("18") - get("19"), rows.get("20"))]
    if not any(map(get, ("2", "6", "15", "16"))):              # another employer was the main one, so these rows are empty. The tax of each month still shows the base
        return [*out, ("Column 9, tax of each month", (base - sum(map(get, MONTHLY))) / 10, tax)]
    less = sum(map(get, YEARLY))
    return [("Row 2, yearly base", base, rows.get("2")), ("Row 6, base before reliefs", get("2"), rows.get("6")), ("Row 15, base after reliefs", max(get("6") - less, ZERO), rows.get("15")),
            ("Row 16, yearly tax", get("15") / 10, rows.get("16")), *out]


def read(text, year, source):
    """(the salary, its sums)"""
    fail = lambda why: UnreadableStatement(f"{source}: {why}. Enter the salary by hand")
    text = " \n".join(text.splitlines())
    if tax_free(text):
        raise UnreadableStatement(f"{source} is {ONLY_TAX_FREE}")
    titles = [m.start() for m in re.finditer(TITLE, text)]
    if len(titles) != 1:
        raise fail(f"it has {len(titles) or 'no'} certificates of taxable income from an employer, and the app reads one per file")
    text = re.split(END, text[titles[0]:], maxsplit=1)[0]
    years = set(re.findall(r"изплатени\s+през\s+(\d{4})", text[:400]))
    if years != {str(year)}:
        raise fail(f"it is not for {year}" + (f", but for {' and '.join(sorted(years))}" if years else ""))
    if year < 2026 and re.search(r"пълно\s+евро", text):
        raise fail(f"its amounts are in euro, but the return for {year} is in leva")
    parts = _parts(text)
    if lacks := [row for row in ("2", "6", "20") if row not in parts]:
        raise fail(f"the app can't find row {' and '.join(lacks)}")
    parts["2"], *others = re.split("(?m)^" + CODE.format("10[23]"), parts["2"])
    if any(a for its in (parts.get("5", ""), *others) for a in _amounts(its)):
        raise fail("it has an amount in the rows for code 102 or 103, which the app doesn't read")
    rows = {}
    for row, its in parts.items():
        if row not in ("1", "11", "17"):
            its = re.split(r"дарения\s+в\s+полза", its)[0]          # the parts of row 12 stand below it
            found = _amounts(its)
            if row in ("18", "19") and not found:
                found = [number(a.replace("\u00a0", " ")) for a in re.findall(WHOLE, re.sub(r"ред\s+17|31\s+януари", "", its))]
                its = ""
            if len(found) > 1 or re.search(LOOSE, its):
                raise fail(f"the app can't tell which amount is in row {row}")
            rows[row] = found[0] if found else None
    employers = _employers(parts["1"])
    if not employers or len(employers) > 9:
        raise fail("the app can't find the income with code 101")
    if any(a < 0 for a in [*(x for _, amounts in employers for x in amounts), *(a for a in rows.values() if a)]):
        raise fail("an amount in it is negative")
    # Empty cells leave no trace, so the last amount of a row is the tax, or there was none. The sums say which.
    best = None
    for taxed in product((True, False), repeat=len(employers)):
        if any(t and len(amounts) < 2 for t, (_, amounts) in zip(taxed, employers, strict=True)):
            continue
        its = [{"id": name, "income": first, "paid": sum(rest[:-1] if t else rest, ZERO), "tax": rest[-1] if t else ZERO} for t, (name, (first, *rest)) in zip(taxed, employers, strict=True)]
        its = [e | {"base": e["income"] - e["paid"]} for e in its]
        checks = sums(its, rows)
        wrong = [what for what, mine, printed in checks if printed is None or abs(mine - printed) > (ROUNDED if what.startswith("Column") else CENT)]
        if best is None or len(wrong) < len(best[0]):
            best = wrong, its, checks
    wrong, its, checks = best
    if wrong:
        raise fail(f"its sums don't add up the way the app reads them ({'; '.join(wrong)})")
    main = bool(rows["6"])
    reliefs = tuple((k, rows[k]) for k in (YEARLY if main else MONTHLY) if rows.get(k))
    if above(reliefs, sum(e["base"] for e in its)) and (row := next((k for k, _ in reliefs if re.search(JOINED, parts[k])), "")):
        raise fail(f"the app can't tell which amount is in row {row}")
    return Salary(tuple((e["id"], e["income"], e["paid"], e["tax"]) for e in its), rows["20"], reliefs, main, sum(_amounts(parts.get("11", "")), ZERO), source), checks


def above(reliefs, base):
    return sum(a for _, a in reliefs) > base


def certificate(text, year, source):
    r = Records(salaries=[its := read(text, year, source)[0]])
    if above(its.reliefs, its.base):
        r.questions.append(Question("reliefs", "The tax reliefs in this certificate are above the salary, so its sums can't show if the app read them right. Compare them with the certificate: "
                                               + ", ".join(f"row {row}: {a:,.2f}" for row, a in its.reliefs) + ".", source))
    if (made := re.search(r"Дата\s+на\s+предоставяне\W+(\d\d?[./]\d\d?[./](\d{4}))", text)) and int(made[2]) <= year:
        r.questions.append(Question("employment", f"This certificate was made on {made[1]}, before the year was over. If you got a salary there after that, ask for a new one.", source))
    return r
