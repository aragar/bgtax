"""Yearly statements of lending platforms and Revolut Flexible Cash."""
import re
from datetime import date, datetime
from decimal import Decimal

from ..model import Gain, Income, Question, Records
from .pdf import UnreadableStatement, covers, none_negative, number, one, one_statement

NUM = r"(-?[\d,]+(?:\.\d+)?)"
EUROS = r"(-?\d[\d, ]*(?:\.[\d,]+)?)"      # alone on its line, so a space can only stand between thousands


# One amount in full, so that `number` sees "1 234.00" and refuses what it can't read. Never a part of an amount.
# With 2 or more decimals (not 3, which can be thousands) the amount is complete, and what follows is something else, such as the
# same total in another currency. Otherwise no figure may follow, because it could belong to the amount.
_COMPLETE = "|".join(rf"(?<=\.\d{{{n}}})" for n in (2, 4, 5, 6, 7, 8))
LONG = rf"((?>-?(?:\d[\d,]*[^\S\n\r\f\v]+)*\d[\d.,]*))(?=€|[A-Z]{{3}}\b|\s|$)(?:(?!\s*[\d.,])|{_COMPLETE})"


def amounts(label, text, after=""):
    """Every amount printed after a label. If one of them can't be read, the statement is refused, so no other line can take its place."""
    found = []
    for start in re.finditer(rf"{label}(?=-?\d)", text, re.M):
        m = re.compile(LONG + after).match(text, start.end())
        if not m:
            line = text[start.start():].split("\n")[0]
            raise UnreadableStatement(f"The amount in {line!r} is not in a form the app can read")
        found.append(number(m[1]))
    return found


def amount(label, text, name, after=""):
    values = set(amounts(label, text, after))
    if len(values) != 1:
        raise UnreadableStatement(f"Expected one value for {name}, found {len(values)}")
    return values.pop()


def once(text):
    """Bold letters can be printed twice: "TToottaall 1100€€"."""
    return "\n".join(re.sub(r"(\S)\1", r"\1", line) if re.fullmatch(r"(?:(\S)\1|\s)+", line) else line for line in text.splitlines())


def starts_later(day, year, source):
    """A statement can begin on the day the account was opened, or leave out income from before."""
    return Question("account start", f"The statement starts on {day} {year}. Confirm that you opened the account that day. If it is older, get the statement from 1 January.", source)


def year_check(year, found, name):
    if str(year) not in found:
        raise UnreadableStatement(f"{name} is not for {year}")


def _day(text, form="%Y-%m-%d"):
    """A printed day, or None if it doesn't exist."""
    try:
        return datetime.strptime(text, form).date()
    except ValueError:
        return None


def iuvo(text, year, source, partial=False):
    heading = r"for the period (\d{4}-\d\d-\d\d) - (\d{4}-\d\d-\d\d), generated on iuvo"
    period = re.search(heading, text)
    one_statement(heading, text, source)
    if not period or not covers(*map(_day, period.groups()), year, partial):
        raise UnreadableStatement(f"{source} does not cover the whole of {year}")
    cur = re.search(rf"^Interest income {LONG} ([A-Z]{{3}})\b", text, re.M)
    if not cur:
        raise UnreadableStatement(f"{source}: no readable line for Interest income")
    cur = cur[2]
    get = lambda label: amount(rf"^{label}\s+", text, label, rf" {cur}\b")
    # An older statement can lack a kind of income. The printed total shows if that is really zero.
    maybe = lambda label: get(label) if re.search(rf"^{label}\s", text, re.M) else Decimal(0)
    r = Records(lent=[("iuvo", source)])
    interest = get("Interest income") + maybe("Interest income iuvoSAVE")
    late, rewards = maybe("Late fees"), maybe("Campaign rewards")
    gains, losses = get("Secondary market gains"), abs(get("Secondary market losses"))
    total = amounts(r"^Total\s+", text, rf" {cur}\b")       # the first one. A second total is for expenses
    costs = maybe("Secondary market fees"), losses, maybe("Early withdraw fees iuvoSAVE")
    if not total or interest + late + rewards + gains != total[0] or len(total) > 1 and sum(map(abs, costs)) != abs(total[1]):
        raise UnreadableStatement(f"{source}: the parts do not add up to the printed total")
    none_negative((interest, late, rewards, gains), source)
    r.income += [Income("iuvo", "603", interest, cur, source), Income("iuvo", "late_fee", late, cur, source),
                 Income("iuvo", "606", rewards, cur, source)]
    r.gains.append(Gain("iuvo", gains, losses, cur, source))
    return r


def robocash(text, year, source, partial=False):
    day = r"(\d\d\.\d\d\.\d{4})"
    whole = [pair for pair in re.findall(rf"Income statement for period (?:[-–] )?{day} ?[-–] ?{day}", text) if covers(*(_day(x, "%d.%m.%Y") for x in pair), year, partial)]
    year_check(year, re.findall(r"Tax report for the year ended 31\.12\.(\d{4})", text) + [str(year)] * bool(whole), source)
    if whole and re.search(r"^Gross income for period", text, re.M):
        return _robocash_statement(text, source)
    one_statement(r"^Earned interest €", text, source)
    r = Records(lent=[("Robocash", source)])
    interest = one(rf"^Earned interest €{EUROS}$", text, "Earned interest")
    bonus = one(rf"^Earned income from bonuses €{EUROS}$", text, "bonuses")
    if one(rf"^Total earned income \S+ €{EUROS}$", text, "Total earned income") != interest + bonus:
        raise UnreadableStatement(f"{source}: the parts do not add up to the printed total")
    if one(rf"^Taxes withheld €{EUROS}$", text, "Taxes withheld"):
        r.questions.append(Question("foreign tax", "Robocash withheld tax, but the statement doesn't say from which income. It is not credited, so the tax in the draft may be too high.", source))
    none_negative((interest, bonus), source)
    r.income += [Income("Robocash", "603", interest, "EUR", source), Income("Robocash", "606", bonus, "EUR", source)]
    return r


def _robocash_statement(text, source):
    """The "Income statement for period" layout. It has no line for withheld tax."""
    one_statement(r"^Gross income for period", text, source)
    parts = re.search(r"^Gross income for period(.*?)^Deductions for period(.*?)^Net income €" + EUROS + "$", text, re.S | re.M)
    if not parts:
        raise UnreadableStatement(f"{source}: the income statement could not be read")
    income, less, net = parts[1], parts[2], number(parts[3])
    closed = one(rf"^The interest, received from currently closed loans €{EUROS}$", income, "interest")
    bonus = one(rf"^Earned bonuses €{EUROS}$", income, "bonuses")
    total, taken = one(rf"^Total €{EUROS}$", income, "Total"), one(rf"^Total €{EUROS}$", less, "Total deductions")
    lost, fees = one(rf"^Principal write-offs €{EUROS}$", less, "write-offs"), one(rf"^Fees paid €{EUROS}$", less, "fees")
    named = ("The interest, received", "Earned bonuses", "Total")
    lenders = sum((number(v) for name, v in re.findall(rf"^(.+?) €{EUROS}$", income, re.M) if not name.startswith(named)), Decimal(0))
    # The lines per loan originator either explain the interest above them or add to it. The printed total tells which.
    if total not in (closed + bonus, closed + bonus + lenders) or lost + fees != taken or total - taken != net:
        raise UnreadableStatement(f"{source}: the parts do not add up to the printed totals")
    r = Records(lent=[("Robocash", source)])
    none_negative((total - bonus, bonus), source)
    r.income += [Income("Robocash", "603", total - bonus, "EUR", source), Income("Robocash", "606", bonus, "EUR", source)]
    if taken:
        r.questions.append(Question("write-offs", f"Robocash shows {lost} EUR of write-offs and {fees} EUR of fees. They are not deducted, "
                                    "because the app has no rule that allows it.", source))
    return r


def bondora_periods(text):
    """The first and last day of each period in a Bondora report, or none if one of the days doesn't exist."""
    day = lambda x: datetime.strptime(x, "%m/%d/%Y").date()
    try:
        return {(day(a), day(b)) for a, b in re.findall(r"(\d\d/\d\d/\d{4})\s*[-–]\s*(\d\d/\d\d/\d{4})", once(text))}
    except ValueError:
        return set()


def bondora(text, year, source, partial=False):
    periods = bondora_periods(text)
    if len(periods) != 1:
        raise UnreadableStatement(f"{source}: " + ("it shows more than one period, so it isn't clear what the amounts cover" if periods else "the period that it covers could not be read"))
    first, last = periods.pop()
    if first.year > year or last.year < year:
        raise UnreadableStatement(f"{source} is not for {year}")
    if first.year < year or last.year > year:
        raise UnreadableStatement(f"{source} covers more than {year}")
    if not covers(date(year, 1, 1), last, year, partial):
        raise UnreadableStatement(f"{source} does not cover the whole of {year}")
    r = Records()
    if first != date(year, 1, 1):
        r.questions.append(starts_later(f"{first.day} {first:%b}", year, source))
    amounts = [a or b for a, b in re.findall(rf"{NUM} ?€|€ ?{NUM}", text)]
    if "Go & Grow" in text and amounts and not any(map(number, amounts)):       # an empty report: every amount in it is zero
        if "accrued" not in once(text).split("€")[0].lower():
            r.questions.append(Question("accrued_interest", f"Every amount in this Bondora report is zero, but it lacks the column “Interest accrued”. If you had money in Go & Grow in {year}, interest was added that it doesn't show. "
                                        "Make the tax report again and see if it has that column now. If not, enter the interest yourself, with code 603.", source))
        return r
    # A row for each portfolio, and their total. The app knows what the columns mean for Go & Grow only.
    rows = [(m[1], [number(x) for x in m.groups()[1:]]) for m in re.finditer(r"^([^\d\n]*?) " + " ".join([rf"{NUM}€"] * 6), text, re.M)]
    if "Go & Grow" not in dict(rows):
        raise UnreadableStatement(f"{source}: Go & Grow row not found")
    one_statement(r"^Go & Grow -?\d", text, source)
    if other := next((name for name, row in rows if name not in ("Go & Grow", "Total") and any(row)), None):
        raise UnreadableStatement(f"{source} also shows {other}, and the app reads only Go & Grow")
    r.lent.append(("Bondora", source))
    *_, realized, accrued, _ = dict(rows)["Go & Grow"]
    bonus = one(rf"^Bonus income received on Bondora account\*? {NUM}€", text, "bonus")
    total = re.search(rf"^Grand Total {NUM}€", text, re.M)
    if total and number(total[1]) != bonus:
        raise UnreadableStatement(f"{source}: its other income isn't only the bonus that the app knows")
    none_negative((realized, accrued, bonus), source)
    r.income += [Income("Bondora", "accrued", accrued, "EUR", source), Income("Bondora", "paid_out", realized, "EUR", source), Income("Bondora", "606", bonus, "EUR", source)]
    return r


MINTOS = {"interest": (r"received (?:the )?[^:\n]*\binterest\b[^:\n]*:", r"^(?:Please see|For Claims details|For Interest earned from investments in Claims detailed)"),
          "capital gains": (r"received the (?:below|following) capital gains:", r"^(?:Please see|See detailed)"),
          "other income": (r"received the (?:below|following) other income:", r"^(?:Expenses|EExxppeennsseess)$"),
          "write-offs": (r"^(?:Amounts below have been written-off|.*were classified as bad debt).*:$", r"^The amounts in the table")}


def _mintos_rows(text, topic, source):
    """(label, currency, amount, tax, amount in euro) per row. A single row of dashes is an empty section."""
    start, end = MINTOS[topic]
    part = re.search(rf"{start}(.*?){end}", text, re.S | re.M)
    if not part:
        raise UnreadableStatement(f"{source}: section for {topic} not found")
    middle = rf" {NUM} (?:-|{NUM} ?%?) (?:-|{NUM}) {NUM}" if topic == "interest" else rf" {NUM}"
    rows, empty = [], False
    for line in part.group(1).splitlines():
        if re.fullmatch(r"-(?: -)+", line.strip()):
            empty = True
        elif m := re.fullmatch(rf"(.*?) ?\b([A-Z]{{3}}){middle} {NUM}", line.strip()):
            v = m.groups()
            rows.append((v[0].strip(), v[1], number(v[2]), number(v[4] or "0") if topic == "interest" else 0, number(v[-1])))
        elif re.search(r"\d\.\d\d\b", line):
            raise UnreadableStatement(f"{source}: a row of {topic} could not be read: {line.strip()}")
    if empty == bool(rows):
        raise UnreadableStatement(f"{source}: section for {topic} could not be read")
    return rows


def mintos(text, year, source):
    year_check(year, re.findall(r"Reporting year: (\d{4})", text), source)
    one_statement(MINTOS["interest"][0], text, source)
    interest, gains, other, lost = (_mintos_rows(text, topic, source) for topic in MINTOS)
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    if any(x[3] and x[1] != "EUR" for x in interest):
        raise UnreadableStatement(f"{source}: taxed interest in another currency can't be read yet")
    # The euro column can be after tax, so the amount before tax is used where they are in the same currency.
    before_tax = lambda rows: sum((x[2] if x[1] == "EUR" else x[4] for x in rows), Decimal(0))
    r, euro = Records(lent=[("Mintos", source)]), before_tax(interest)
    claims = re.search(r"^Interest earned from investments in Claims.*?:$(.*?)^This statement is prepared", text, re.S | re.M)
    totals = re.findall(rf"^Total {NUM}$", claims.group(1), re.M) if claims else []
    if totals and number(totals[-1]) > euro:
        raise UnreadableStatement(f"{source}: the interest does not add up to Annex 2")
    for label, currency, amount, tax, _ in interest:
        if label not in ("", "Claims", "Loans", "Notes") or tax and not label:        # the name of a row can stand on another line. That was seen only for claims, which aren't taxed
            ask("mintos", f"Mintos shows {amount} {currency} of interest {f'from {label}' if label else 'with tax withheld, but not from what'}. The draft taxes it as interest (603). If it's from Notes or bonds, it can be tax-free. Check what it is.")
    for code in ("603", "notes"):
        rows = [x for x in interest if (code == "notes") == (x[0] == "Notes")]
        if amount := before_tax(rows):
            # Mintos withholds under Latvian law. Taxed interest is in euro here: any other currency was refused above.
            r.income.append(Income("Mintos", code, amount, "EUR", source, tax=sum((x[3] for x in rows), Decimal(0)), taxed=sum((x[2] for x in rows if x[3]), Decimal(0)), country="LV"))
    if any(x[4] for x in gains):
        r.gains.append(Gain("Mintos", sum((x[4] for x in gains if x[4] > 0), Decimal(0)), -sum((x[4] for x in gains if x[4] < 0), Decimal(0)), "EUR", source))
        ask("mintos", "Mintos shows gains or losses from sales. Compare them with the statement: this part was built without a real example.")
    for label, _, _, _, amount in other:
        if amount:
            r.income.append(Income("Mintos", "606", amount, "EUR", source))
            ask("mintos", f"Mintos shows {amount} EUR of other income ({label or 'no label'}). It is entered under code 606. Confirm what it is.")
    none_negative([x.amount for x in r.income], source)
    if bad := sum(x[4] for x in lost):
        ask("write-offs", f"Mintos wrote off {bad} EUR. It is not deducted, because the app has no rule that allows it.")
    return r


def revolut_flexible_cash(text, year, source, partial=False):
    period = re.search(r"Period (\d{1,2} [A-Z][a-z]{2}) (\d{4}) - (\d{1,2} [A-Z][a-z]{2}) (\d{4})", text)
    if not period or {period[2], period[4]} != {str(year)} or not covers(date(year, 1, 1), _day(f"{period[3]} {year}", "%d %b %Y"), year, partial):
        raise UnreadableStatement(f"{source} does not cover the whole of {year}")
    cur = re.search(r"Value, ([A-Z]{3})", text)
    if not cur:
        raise UnreadableStatement(f"{source} doesn't show its currency")
    cur = cur[1]
    after = r"[^\S\n\r\f\v]+(?:[€$£][^\S\n\r\f\v]*)?"            # a sign of the currency can stand before the figure
    earned = amount(f"Total Earned Interest{after}", text, "Total Earned Interest")
    one_statement(rf"Total Earned Interest{after}-?\d", text, source)
    none_negative((earned,), source)
    isin = re.search(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", text)
    r = Records()
    r.income.append(Income("Revolut Flexible Cash", "fund", earned, cur, source, isin=isin.group() if isin else ""))
    if period[1] != "1 Jan":
        r.questions.append(starts_later(period[1], year, source))
    left = list(dict.fromkeys(amounts(f"Closing Balance{after}", text)))
    if not left:
        r.questions.append(Question("fund units", "The statement shows no closing balance that the app can read. Check if you held fund units on 31 December.", source))
    elif any(left):
        r.questions.append(Question("fund units", f"You held fund units worth {' or '.join(f'{x:,}' for x in left)} {cur} on {'31 December' if period[3] == '31 Dec' else period[3]}{f' ({isin.group()})' if isin else ''}. Units of a foreign "
                                    "fund belong in Appendix 8, part I. The app doesn't list them yet, so add them by hand.", source))
    return r
